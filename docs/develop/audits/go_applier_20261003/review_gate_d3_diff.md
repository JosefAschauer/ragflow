Reviewer: codex gpt-6.1-sol (profile: default), plus in-model verification of every finding and 4 additional verified findings

Scope: working tree on c1d6ce142 (git diff + staged deletions/rename + untracked forkrun/, fork_document*, visioncanonical plan/index, fork_sidecar_config, canonical_plan.py + tests). Patch: /tmp/ragflow-go-review.patch.
Tree note: docker/Dockerfile.go-lab-app, docker/compose.go-app.yml, docs/.../d6_lab.py and docker/config_go/service_conf.go-lab.yaml.tmpl appeared or changed during the review. Codex ran with -s read-only, so these are most likely concurrent D6 work by the caller. They were excluded from the review.

## Findings
| # | Sev | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | internal/ingestion/forkrun/runner.go:267-270 (+ :280 DocEnabled) | Availability comes from the Doc.Status snapshot taken at task load. Plan v3.1 D3 (line 64, V14) requires a live read at insert time. If a document is disabled mid-run, later ranges are inserted available. | Read status through a gateway endpoint at insert, or at minimum re-read the document row per range immediately before Index. Fix CANONICAL.md:67 wording. | VERIFIED |
| 2 | High | internal/ingestion/forkrun/sidecar.go:58 + service/fork_document.go:102-105 | The tenant collection lock is held for the whole CallIndex, embedding included (up to 1260s), and AcquireWithin blocks for only 30s. A second document of the same tenant gets ErrLeaseUnavailable and the task ends FAILED. | Take the lock only around schema/state mutations (as plan D5 already prescribes), or treat contention as retryable, never FAILED. | VERIFIED |
| 3 | Medium | internal/ingestion/forkrun/lease.go:33,51 → visioncanonical/caller.go:77 → service/ingestion_service.go:848-858 | Lease loss cancels `held` with cause errLeaseLost, but runProcess returns ctx.Err()=context.Canceled. runTask then marks the task STOPPED with "Task stopped by user." A lease loss is reported as a user cancel. | In Index, map context.Cause(held)==errLeaseLost to a non-Canceled error (e.g. return errLeaseLost unwrapped from Canceled). Pin it in a test. | VERIFIED |
| 4 | Medium | internal/ingestion/forkrun/runner.go:182 (+ forkTask :307-311) | The runner resolves the embedding only from kb.EmbdID and ignores kb.TenantEmbdID. The fork (_bind_embedding_model, task_handler.py:375) and Go's datasetEmbeddingID (knowledge_compiler_wiring.go:443) prefer the bound id. forkTask omits tenant_embd_id. | Use the bound id first, with the same fallback as datasetEmbeddingID. Carry tenant_embd_id/tenant_llm_id in the task. | VERIFIED |
| 5 | Medium | internal/ingestion/forkrun/runner.go:176,316-318 | ledgerID hashes (task, generation, from_page) only. With parser_config.pages overlapping (e.g. [[1,13],[1,7]]), queue_tasks emits [0,12] and [0,6], the ids collide and CreateLedger fails with a PK error. | Include to_page (or the range index) in the hash. | VERIFIED (logic + Codex in-memory repro) |
| 6 | Low | internal/ingestion/forkrun/metadata.go:11-22; go_lab_rebase_prompt.md L21 | The claim "fold once == apply each delta in turn" is false. The fork applies E_i = U(delta_i, E_{i-1}) (task_executor.py:1723), so existing values win and the last range's structured value wins. Go folds U(fold, delta), so the first range's structured value wins and scalars are inverted. It is unobservable today because the only producer is the whole-file outline, which is identical per range. The pin feeds the same outline to both ranges and cannot discriminate. | Fold as fold = U(delta_i, fold) (matching the fork's direction), or correct the L21 text. Add a pin with differing per-range deltas. | VERIFIED |
| 7 | Low | internal/ingestion/forkrun/sidecar.go:86 | The server.Shutdown error is discarded. A handler blocked reading a body (no body-read timeout) outlives Index. It cannot mutate, because beginMutation refuses after Stop (gateway.go:155-162, state.go:60/125/165), so the effect is only a goroutine/connection leak. Codex rated this Medium; downgraded. | On Shutdown error call server.Close(). Set ReadTimeout. | VERIFIED (impact downgraded) |
| 8 | Low | internal/ingestion/forkrun/runner.go:168-171 | An unreadable or 0-page PDF plans zero ranges and the task completes DONE with 0 chunks. CANONICAL.md:152 documents it, but it hides a corrupt upload as success. The fork's end state for zero tasks was not checked. | Decide explicitly: FAILED for an unparseable source vs DONE for a true 0-page file. | SUSPECTED (divergence unconfirmed) |

## D5/D6-scope gaps (not counted)
- No failure/stop purge. A FAILED/STOPPED fork run leaves earlier ranges' points (searchable) and objects; ApplyDocCounts is not applied, so chunk_num=0 while points exist. The fork's _purge_document_chunks runs on FAIL.
- No per-document run lease or generation fence before object Put (plan D3 "generation re-checked", D5 K1). Concurrent redelivery can interleave purge and ranges.
- Upstream delete/rerun/parser-change/dataset-delete paths do not call the fork purge. The rerun barrier on ledger rows is missing.
- Vision points/derived Qdrant ownership are not purged (vision is refused, so this is consistent for now).
- The model_config mapping (ProviderName/ModelName → fork llm_factory/llm_name, MaxTokens) has not been exercised against the real fork LLMBundle. D6 must prove it.
- The loopback gateway is unauthenticated. Any local process can call it during an attempt, limited to the admitted ids/objects.
- Other upstream task kinds on fork datasets (RAPTOR/GraphRAG/compile tasks via other handlers) do not go through the selector.

## Verified clean
- Selector placement (ingestion_service.go:1186-1192): runs after LoadFromIngestionTask, propagates errors, and bypasses canvas. Cancel → Canceled → STOPPED and timeouts → FAILED flow unchanged. The sink is bound, closed before apply, and Close is idempotent.
- Inventory before Put (runner.go:237-251), with the pin non-vacuous (fixture has 6 objects). CreateLedger is transactional and runs before any object write.
- Purge order matches _purge_document_chunks (images → text → metadata → ledger last, only on success). The kb-prefix CutPrefix image parsing is correct for "<bucket>-<key>". The Qdrant Search scrolls fully (docengine.go:385+).
- Accounting: ApplyDocCounts is absolute with a KB delta (document_crud.go:163). Per-range sums match the fork's per-task increments.
- Plan mode: queue_tasks adapters are scoped and Closed. Reuse/delete branches stay denied (tested). The digest equals a direct fork call (tested). MAX_SOURCE/MAX_INPUT match Go forkMaxRequest.
- caller.go refactor: the processCtx.Err() check is preserved inside runProcess.
- No dead references after the fork_canonical*.go deletions or the objectPut removal.

## Verdict
SHIP WITH FIXES. Fix 1–5 before D6 runs live. Fix 2 can be the D5 lock rescope if D6 runs a single document per tenant at a time, but then state that explicitly.
