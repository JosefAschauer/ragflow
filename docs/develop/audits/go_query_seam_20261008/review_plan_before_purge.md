# Review — plan-before-purge plan v1 (2026-10-09)

Reviewer: codex gpt-6.1-sol (profile: default)
Verified and extended by: Claude (codex-code-reviewer agent). Every Codex claim was re-checked against the code; every
row below carries the verifier's status.

Scope: `docs/develop/audits/go_query_seam_20261008/plan_before_purge_plan.md` (uncommitted), branch
`spike/go-qdrant-rc1` at `e5c98bb5b`. Codex raw output: `/tmp/ragflow-go-codex-review-pbp-7640e619.out` (exit 0,
read-only sandbox; `git status --short` after the run shows only the plan file, `.codegraph/` and `.serena/` untracked).
Lab DB read-only SELECTs (2026-10-09, `ragflow_go`): 24 fork profiles, 0 with `visual_graph_enabled`; 25 fork
documents, 0 with a `pipeline_id`, 0 non-naive/non-PDF; 22 `fork_document_config` rows; 0 connectors. No syncer
service exists in `docker/compose.go-app.yml`.

## Findings

| # | Severity | Plan section / File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium (Codex: High) | §2.2 E3 bullet (plan:148), §5.1 L32 open deviations (plan:269); `internal/service/document/sync_document.go:78-101`, `:160-170`; `internal/syncer/sync_runner.go:406` | A refused connector sync does not "keep the old output under the new source": `Upsert` stages the new blob with a deferred `Remove` that stays armed when `updateSyncDocument` fails, and `updateSyncDocument` already published the new `location`/`content_hash` (`publishSyncDocument`, :160) before `afterSyncDocumentUpsert` → `StartParseDocuments` returns the refusal. Result: the row points at a deleted object, the old chunks stay, and the next sync with the same fingerprint is skipped (`Upsert` :68-74, `ensureSyncDocumentPostWrite` returns nil because a task row exists), so the state is permanent. A later UI re-parse is admitted, purges, and fails reading the source. | Either admit before the row update/publish (admission inputs are the incoming name/type plus the stored configs) and return with the old row and blob untouched, or define a "published, parse refused" outcome that disarms the blob cleanup and leaves a retryable state. Pin through `Upsert`, asserting the persisted location resolves. Correct the L32 deviation text. Downgraded from High: unreachable in the lab today (no syncer service, 0 connectors), and the same blob cleanup already follows any existing auto-parse error (busy lease, RUNNING task); but the plan adds a deterministic, permanent trigger and records the end state wrongly. | VERIFIED (Codex + Claude) |
| 2 | Medium | §2.2 wiring bullet (plan:107-113); `cmd/ragflow_server.go:547-566`, `:889-892`; `internal/syncer/syncer.go:61` | `forkrun.Admitters` is set only in API mode, but E3 runs in the syncer process (`runSyncer` → `syncer.NewSyncer` → `documentservice.NewDocumentService()` → `Upsert` locally). There the hook keeps its default and fails closed, so every changed fork-profile document with `auto_parse` is refused, which with #1 deletes its new source blob. | Wire the admitter in syncer mode too (the syncer service would need the `/sidecar`, `/lab-python`, `/lab-assets`, `/lab-hf` mounts), or state that fork-profile auto-parse sync is refused by design until it is wired and fix #1 first. Add `--syncer --help` to §4.4. | VERIFIED |
| 3 | Medium | §1 "Refusal" definition (plan:17-18), §2.1 model checks (plan:88-95), §2.2 `AdmitDocuments` (plan:125-129); `internal/ingestion/service/fork_document.go:195-197`; L19 (`go_lab_rebase_prompt.md:479-486`) | The plan's refusal set misses L19's custom-pipeline refusal: `runForkDocument` refuses a non-empty `pipeline_id` before `Runner.Run`, i.e. after the request purged and after `resetDocumentForRun`. `admission()` never sees `pipeline_id`, `planRequest` does not carry it, and `admitModels` does not check it. A PATCH with `parse_type` pipeline sets it (`document_dataset_update.go:291-294`). Pinned today by `fork_document_test.go:123-129`. | Put one Go check in `forkrun` (Go-owned, not in Python; `forkrun` cannot import `ingestion/service`, which imports it at `fork_document.go:21`): e.g. a helper called at the top of `Runner.Run` (it has `in.Doc.PipelineID`, which `resolvePipelineID` trims) and by `AdmitDocuments`, same message; `runForkDocument`'s copy then goes. The existing pin (`sidecar.planned` stays 1 after the refusal) still holds if the check precedes `Plan`. Add a request-side pin (refusal leaves the document untouched) and a mutation. | VERIFIED |
| 4 | Medium | §2.1 options table (plan:75-86), §2.2 budget/concurrency bullet (plan:117-121), §6 Q1 | The options analysis omits the existing long-lived worker framework: the API already runs `internal/forkquery/worker` pools (`cmd/fork_retrieval.go:104`; `worker.Contract` per worker kind, `pool.go:56-59`; queue, RSS bound, restart, deadlines) and the sidecar already has `LONG_LIVED_MODES` (`canonical_bootstrap.py:161`). D1 as written starts one Python process per request and adds a second concurrency mechanism (a process-wide semaphore) beside the pool's. Per-request cost is dominated by `load_plan_modules` (fork imports), which is what a long-lived worker amortizes; the plan says the cost is "Not measured". | Add the option "admit mode as a long-lived worker kind on `forkquery/worker`" (same `load_plan_modules` ORM denial, `isolate` long-lived); step 0 must measure cold import time and RSS separately from the admission call. Use the pool unless cold start is negligible; do not add a parallel semaphore. | VERIFIED (design gap) |
| 5 | Medium | §2.2 batch-first bullet (plan:142-147), §5.1 L32 "under the run lease" (plan:259-260), L24 amendment (plan:284-285); `internal/service/document/document_parse.go:151`, `internal/service/chunk/chunk.go:777-792` | The batch verdict is taken before any guard is held, and the in-clear check trusts `Admission.Admits(doc.ID)` without re-checking inputs. L32 and the L24 amendment claim admission runs under the run lease, which holds only for the token-less E3 path. Consequences: (a) a verdict-to-purge window inside the request (not only §2.4's verdict-to-run window); (b) a CREATED/SCHEDULED task (E2 path) can go RUNNING during the now multi-second batch admission, so a later document's clear refuses after earlier ones were purged and enqueued (pre-existing race, widened from milliseconds to the admission time). | Cheap closure: take one guard for all fork documents of the request before admission (`HoldGuard` + `Purgers`), admit under it, pass `forkrun.WithGuard(ctx, g)` into the loop so each clear's `GuardForkDocuments` reuses the leases (`purge.go:238-242`). A delivery that meets a held lease only renews and is redelivered (`ingestion_service.go:554-558`), so holding leases across the loop is safe; its cost is that early documents start only after the request returns plus one redelivery interval. Alternative: a fingerprint of the admission inputs in the token, re-checked under each clear's lease. Otherwise correct the L32/L24 text and record both windows. | VERIFIED (Codex + Claude) |
| 6 | Low (Codex: Medium) | §2.2 budget bullet (plan:117-121); `cmd/ragflow_server.go:1252-1262`; `internal/service/document/document_ingest.go:58-71` | The admission deadline is per call, while `Ingest` can span several datasets (one sidecar call each) and `WriteTimeout` does not cancel the handler context. Several in-budget calls can exceed 180 s; the handler then purges and enqueues admitted documents while the client already lost the connection. | One absolute admission deadline per request, set before grouping and semaphore/pool waits, covering every dataset call and model check; check `ctx.Err()` before the first mutation. Downgraded: no data loss — admitted documents are processed per their verdict and refused ones are untouched; only the answer is lost. | VERIFIED |
| 7 | Low (Codex: Medium) | §2.1 model checks (plan:88-95), §2.3 (plan:155-157), pin `TestAdmitModelsIsSharedByRunAndRequest` (plan:219) | The request runs `admitModels` for every admitted document, the runner only when ranges > 0 (`runner.go:248-256` today, kept by the reorder). A zero-range document with an unresolvable model is refused at the request (output kept) but would purge and end "Nothing to parse" at run. More generally, request-time model resolution is stricter than the fork, which deletes and then fails at execution on a bad model ref; the plan presents it as a fork-order refusal. | Record both as lab deviations in L32 (output-preserving direction), and make the shared-function pin state the condition it differs on; or skip request-side model checks when the verdict cannot rule out zero ranges. Downgraded: needs zero ranges and a bad model ref together; the deviation errs on keeping data. | VERIFIED |
| 8 | Low | §2.4 run-only refusals (plan:175-176), §6 Q3; `vision_sidecar/canonical_plan.py:40-96`, `canonical.py:146-166`; `vendor/api/db/services/task_service.py:622-652` | Plan-time failures outside `admission()` that D1 skips are not all listed: `read_plan_request` refuses `doc_type`/`doc_parser`/`doc_config`/`doc_location`/`chunking_*` shapes and `read_source` refuses names over 255 bytes or with `/`, `\`, control characters; `queue_tasks` raises on malformed `task_page_size` or `pages` (Codex harness: `admission=[]`, then `TypeError`; consistent with `range(s, e, page_size)`). All happen at run after the request purged. The config-driven ones match the fork (delete, then `queue_tasks` fails). | Admit mode applies the same `DOC_FIELDS`/chunking validation and the name check of `read_source` (shared helpers, not copies), and L32 names the remaining source- and config-driven planning failures as residuals. | VERIFIED (code); `TypeError` from Codex's harness SUSPECTED (not re-run) |
| 9 | Low | §2.4 run-only refusals (plan:175-176); `internal/ingestion/forkrun/runner.go:214-221`, `sidecar.go:33` | "Source read or size errors" are recorded as residual although the cheap part can be closed now without D2: a storage stat (object exists, size == `doc.Size`, 0 < size ≤ 128 MiB) before the purge. Today `StartParseDocuments` checks only the address (`document_parse.go:85`). | Add the stat to `AdmitDocuments` (or record why not). | VERIFIED |
| 10 | Low | §2.3 (plan:154-161), D4 "Against" (2) (plan:82) | For E4 (retry after FAILED/STOPPED not yet swept, redelivery after a lost lease), `resetDocumentForRun` zeroes the counts at run start and the prior run's points now stay searchable until after the plan (up to `PlanBudget` 170 s) instead of being purged first. This is the effect the plan cites against D4, bounded here by the plan time. | Record it in the L20/L23 amendment; no code change needed. | VERIFIED |
| 11 | Low | §5.1 amendments (plan:274-287); `go_lab_rebase_prompt.md` L24 run side ("the next owner's pre-run purge (or the sweep)") | The run-side L24 text still describes a pre-run purge after the reorder; only the `clearDocumentParseResults` bullet is amended. | Amend L24's lost-lease paragraph to "the next owner's purge after its plan admitted the document (or the sweep)". | VERIFIED |
| 12 | Low | §5.1 L32 open deviations (plan:266-269), §6 Q4 | E5 (PATCH parser change purges, then any re-parse is refused on an empty document) is the same defect class but is not listed among L32's open deviations; it appears only in §6. | List E5 in L32 as open until Gate F-e. | VERIFIED |
| 13 | Low | §1.1 (plan:46-48), §5.3 batch deviation (plan:307-309); `ragflow_p1 api/apps/restful_apis/document_api.py:1581-1648`, `:1752-1762` | Two record corrections: (a) the `/datasets/<id>/documents/parse` route deletes indexes and tasks before `update_by_id` (:1757-1759), not "in the same order" as `_run_sync`; (b) the fork's `/documents/ingest` `_run_sync` returns `DATA_ERROR` at the first failing precondition after earlier documents were already deleted and queued, so the whole-batch refusal deviates from both fork routes, not only `/parse`. | Fix the two sentences; record the batch deviation for both routes. | VERIFIED |
| 14 | Low | §3 (plan:183-184), §4.1; `internal/service/chunk/chunk_test.go:1628-1636`, `:2299-2312` | The batch pre-check in `ChunkService.Parse` will read `fork_dataset_profile`, which `setupChunkTestDB` does not migrate, so the existing `TestChunkServiceParse_*` tests fail unless the pre-check is an injectable seam (like `startParseDocumentsFunc`) or the fixtures change; §3's "existing tests pass unmodified" names only the document tests. Also mirror `GuardForkDocuments`' `dao.DB == nil` no-op. | Make the pre-check injectable on `ChunkService`, or list the chunk fixture change explicitly. | VERIFIED |
| 15 | Low | §2.4 inputs list (plan:165-170); `internal/service/document/document_crud.go:118-152` | The rename path (`PUT /api/v1/documents/:id`, `updateDocumentNameOnly`, no guard) changes `doc.name`, which `admission()` reads (`.pdf` suffix); it is missing from the verdict-to-run inputs. | Add it to the §2.4 list as a recorded window input (rename takes no guard, so #5's batch guard does not close it). | VERIFIED |

Out of scope, pre-existing upstream defect (independent of this plan): `DocumentService.Upsert` deletes the newly
staged blob whenever `updateSyncDocument` fails after `publishSyncDocument` (`sync_document.go:78-101`, `:160`), e.g.
on any existing `StartParseDocuments` error (busy fork lease, RUNNING task); the row keeps pointing at the deleted
object and the next sync with the same fingerprint is skipped (`:68-74`, `ensureSyncDocumentPostWrite`). Same root as #1.

## Verified clean

Codex's eight "checked out" claims are all VERIFIED and folded into the bullets below (its §1.1 order correction is #13;
its planning-failure note is #8).

- E1–E6 are complete. Callers of `GuardForkDocuments`, `PurgeDocument`, `HoldGuard`, `StartParseDocuments`,
  `clearDocumentParseResults`, `IngestDocuments`, `CreateForDocuments` and `resetDocumentForReparse` (grep, non-test)
  are exactly the plan's entries plus the deletion paths (document/dataset/file/folder/user delete, connector rebuild)
  and the sweep. `sync_document.go:222` is the unchanged-document path without delete. No admin re-parse route;
  `resume-failed-sync` reaches E3. All cited routes and lines (`router.go:324/415/423/425/655`, `document_parse.go:85-211`,
  `document_ingest.go:58-118`, `chunk.go:777-792`, `ingestion_task_service.go:597-640/315`, `runner.go:187-283`) match.
- `admission()` and `toc_requested()` are pure config predicates (`vision_rag.is_*`, `vision_adaptive_scope`,
  `requests_model_capability`, `_parser_config_compilation_template_group_ids`, the merge helpers); DB access is
  denied before any fork import (`canonical_bootstrap.py:465-472`), so a hidden DB read would fail closed, not pass.
  `admission()` deep-copies its inputs and does not read recorder state, so it does not depend on `queue_tasks`
  having run.
- Fork order §1.1: both routes check the active/unsettled precondition first and delete afterwards
  (`document_api.py:1594-1599` → `:1625-1648`; `:1739-1746` → `:1752-1762`); `_delete_document_indexes_for_reparse`
  `:87-102` as cited; the fork has no stage refusals. §5.3's observation is correctly not filed as a defect.
- D4's three rejection reasons hold (`forkPurgeCandidates` has no run identity; `PrepareValidatedRun` →
  `resetDocumentForRun` precedes `runForkDocument`; the request cannot answer).
- Runner reorder: L16 is unaffected (reset stays at run start); a refused retry ends FAILED with the prior ledger and
  the sweep purges it within 30 s (same end state as today); a refused E1 after the fix keeps its COMPLETED task, so
  the sweep never touches it; "Nothing to parse" after the purge matches the fork (delete, then `queue_tasks` marks
  the document failed); moving `EmbeddingConfig` before `CreateLedger` is correct; recorder `get_tasks → None` keeps
  reuse unreachable.
- The in-clear placement (after the RUNNING/STOPPING refusal and `GuardForkDocuments`, before `Purge`) is under the
  run lease and before the CREATED/SCHEDULED supersede.
- Upstream documents: a dataset without a profile gets `&Guard{}` and no admission; the only new operation on
  upstream paths is one profile read per dataset in the batch pre-check (see #14 for tests).
- Import graph claims: `internal/service/connector.go` imports `forkrun`; `ingestion/service` imports
  `service/document` (`fork_document.go:29`); `cmd` imports `ingestion/service`. The API container already mounts
  `/sidecar`, `/lab-python`, `/lab-assets`, `/lab-hf` read-only (`compose.go-app.yml` `x-app`), which `isolate()`
  requires.
- `WriteTimeout` 180 s (`ragflow_server.go:1262`), `PlanBudget` 170 s (`sidecar.go:41`), 128 MiB source cap, `pids_limit`
  512 and 12 GiB `mem_limit` are as stated.
- Records: L30 is Gate Q1, L31 reserved for Gate F (`gate_q1_plan_v2_2.md:8`, `gate_f_plan_v2_1.md:4`), L32 is free.
  The L19, L20 and L23 texts quoted by the plan match `go_lab_rebase_prompt.md:491`, `:526-527` and the L23 section.
  Ledger checkpoints 2026-10-09 are at lines 133 and 162; the top "Latest checkpoint — October 3" header is stale.
- Cited tests exist: `TestRunnerPurgesAPriorRunFirst` (`runner_test.go:395`),
  `TestRunnerFailsWithTheForksMessageWhenItPlansNoTask` (`:311`), `TestFileAndFolderDeleteRemoveForkDocumentsUnderOneGuard`
  (`document_test.go:4564`), `setupServiceTestDB` (`:509`), `TestManualPlanThroughTheRealSidecar` (`plan_manual_test.go:24`).

## Tests touched

None run (plan review). Pins to add on top of §4: request-side `pipeline_id` refusal (#3); `Upsert`-level refused
sync keeps a resolvable source (#1); batch guard held across admission and clears (#5); multi-dataset cumulative
deadline (#6); zero-range + model error behaviour pinned as the recorded deviation (#7); admit reader refuses the
same doc/chunking/name shapes as plan mode (#8).

## Open questions — recommendations

1. D1 vs D2: D1's verdict (admission-only, no source) on a long-lived worker kind of `forkquery/worker`, unless step 0
   shows the cold import is negligible; not D2 (it reads every source into the API process). Close the source residual
   with a storage stat (#9), not by reading the source. (Codex prefers an actual-plan preflight on the worker pool; that
   resolves #7 but brings D2's source reads back.)
2. Batch: whole-batch refusal. Upstream Go already refuses whole requests for its own preconditions (`Ingest` first
   pass, `AssertIngestionTasksTerminal`); record the deviation for both fork routes (#13).
3. Window: record now; Gate F-f's fence should cover every key `admission()` reads plus `pipeline_id` and the name;
   close the in-request part now with the batch guard (#5).
4. E5: defer to Gate F-e (admit the proposed parser/config before its purge, through `AdmitDocuments`), list it in
   L32 now (#12). The `pipeline_id` check (#3) belongs to this slice.
5. E3: keep the old output, but only after #1 is fixed (no deleted blob, no permanent fingerprint skip) and #2 is
   wired or explicitly refused by design.
6. Fork observation: leave it unfiled; it is a failure mode with a stop/recovery path, not a refusal. File only after a
   reproduction of the post-exception state.

## Verdict

SHIP WITH FIXES. The core design holds: an admission verdict in the fork's own predicates before the purge, and the
runner purges only after its plan admits. Before step 1, fix #1–#5 in the plan: the E3 end state and wiring, the
`pipeline_id` refusal, the long-lived worker option in step 0, and the batch-lease claim. #6–#15 are record or test
amendments.
