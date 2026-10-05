# Review: Gate D5 fix round (a814a577d) + Gate D6 plan

Reviewer: codex gpt-6.1-sol (profile: default), run scratchpad/codex_d6.out (16:04-16:10 UTC, HEAD a814a577d, plan unchanged since 14:42), every finding re-verified against code by Claude; findings marked (C) added by Claude.

## Part A — a814a577d fix round

G2 FIXED (file_delete.go:64-77 single file, :147-158 folder: GuardDocumentsByID + WithGuard before removeFileObject / removeFolderObjectsRecursive; release deferred past record deletion).
G4 FIXED (document_ingest.go: clearDocumentParseResults before progress=0).
G5 FIXED (purge.go:183 "busy (a parse run or a purge holds it); stop any running parse and retry").
Nested guard: covers() only matches docIDs the outer holds and requires release!=nil; nested guard reuses outer.ctx/purger, its Release is a no-op; tenant/kb come from the nested caller's resolveDocAndKB (= kb.tenant_id the outer JOIN used). No wrong-tenant path found. Multi-dataset files: JOIN resolves each doc's kb/tenant. Non-fork docs: dropped by the JOIN; nested GuardForkDocuments returns a no-op guard.

| # | Sev | Where | Issue | Status |
|---|---|---|---|---|
| A1 | Medium | file_delete.go:77,158 (pins) | (C) No unit test runs a successful fork-profile file or folder delete through the nested guard. Removing either WithGuard line leaves TestFileDeleteRemovesLinkedDocument (no profile -> no-op guard) and TestFileDeleteRefusesALiveForkRunBeforeTheSourceGoes (busy lock -> outer refusal) green, while every real fork-doc file delete would refuse itself (nested HoldRunLease with a new owner waits 1 s, then ErrLeaseUnavailable). Folder path has no pin at all. Add: exclusive-lock fork-profile DeleteFiles success for a file and a nested folder, mutation-checked by dropping WithGuard | VERIFIED by reading (not mutation-run) |
| A2 | Low | document/file2document.go:191-193 | (C) convertFiles (replace mode) swallows RemoveDocumentKeepFile errors with Warn+continue, so an L24 refusal now returns success while the fork doc stays in the KB the user removed it from | VERIFIED (warn-and-continue pre-dates; refusal source is this commit) |
| A3 | Low | purge.go:231-235 | GuardDocumentsByID sends all IDs in one IN list; no interpolateParams/PrepareStmt config found, so >65,535 docs in a folder delete hits MySQL's placeholder limit; it also holds one lease + renewal goroutine per doc (G6, recorded) | VERIFIED code; scale realistic only for very large folders |
| A4 | Low | file_delete.go DeleteFiles loop | (C) Guards are per file, so a multi-file delete where a later file is refused leaves earlier files deleted and returns failure. Pre-existing non-atomic loop; refusal now a new trigger | VERIFIED |
| — | recorded | purge.go:189 | G1 (lease loss does not stop caller's own-ctx deletes) is a recorded L24 deviation (go_lab_rebase_prompt.md ~606) — not new | VERIFIED |
| — | out of scope | document_crud.go:326-379 | RemoveDocumentKeepFile never deletes doc-engine chunks for non-fork documents (upstream 965590ccb/bdfc3ada4); file/folder delete of a non-fork-dataset doc orphans its chunks. Upstream defect, not this commit | VERIFIED |

Part A verdict: SHIP WITH FIXES (A1 pins; A2 surface the refusal). A3/A4 follow-ups.

## Part B — Gate D6 plan

Verified: queue_tasks (vendor/api/db/services/task_service.py:637-649) is invoked unchanged by canonical_plan.py:335; default task_page_size 12 (:619). page_num_int is absolute and 1-based (pdf_parser.py:1430 pn+page_from; rag/nlp/__init__.py:1651 pn+1; docling uses page_range and absolute page_no, docling_parser.py:661-668,1471ff). Lab-SQL fork_document_config: acceptable fixture prep (gate_d_plan_v3.1.md:23-24 "the admin call and the lab bootstrap set them"), not API evidence.

| # | Sev | Where | Issue | Status |
|---|---|---|---|---|
| B1 | High | plan:24-25 | pages [[97,132]] yields [96,108),[108,120),[120,131): e = min(e-1, pages) drops page 132. Use [[97,133]] and assert the ledger ranges = [96,108),[108,120),[120,132) | VERIFIED |
| B2 | High | plan:24, runner.go:152-155 | (C) fork_document_config REPLACES the profile parser_config (no merge). A row holding only `pages` (and only `raptor` in S8, only Docling in S1) parses with fork defaults, not the profile/production config. Plan must write the complete config and list each inferred production key (layout_recognize, chunk_token_num, delimiter, toc_extraction, OCR/grouping/table flags, enable_vision_rag) with its evidence | VERIFIED code |
| B3 | High | plan:47-49 vs v2 D6 (7) | Approved scenario 7 is "kill after ApplyDocCounts, before ack"; the plan substitutes a mid-range kill and records the gap. That is the double-count window D4 exists for. Needs deterministic injection (lab-only hook or tagged integration test) or an explicit operator waiver | VERIFIED |
| B4 | Medium | plan:26-28, 40 | (C) No pass criterion for scenario 2: no rule for lab-only / production-only points, match rate, or per-field equality → "comparison table" cannot fail | VERIFIED |
| B5 | Medium | plan:29-31 | (C) If the production KB had vision RAG on, VLM expansion is authoritative over text-chunk content (fork dual-pass merge), so production text points may differ for reasons the lab (vision refused) cannot reproduce. Check production vision collection / point fields for this doc read-only and classify | SUSPECTED (production config not visible) |
| B6 | Medium | plan:10-13, 28 | img_id presence + object existence does not prove the right image or bytes; compare reference resolution and MinIO size/SHA-256 against canonical intents (CANONICAL.md:25) | VERIFIED |
| B7 | Low | plan:32-35 | Classification forces lab/drift/config attribution; add UNRESOLVED (historical config/version unknown) leaving parity open | VERIFIED |
| B8 | Low | plan:9-13 | (C) Audit omits Kvrocks lease key forkrun_<doc> (absent after terminal states; lease.go:38) and NATS consumer state (redelivery count, no pending) for S3/S7 | VERIFIED |
| B9 | Low | plan:5 vs v2 D6 | (C) v2 required integration/e2e-tagged tests; plan has only a Python driver (AGENTS.md: no new Python code; prior audit .py precedent exists) — operator call | VERIFIED |
| B10 | Low | plan:21,26 | (C) Export has no vectors and the lab embeds via local Jina: embeddings/model id are not compared; state that explicitly | VERIFIED |

Part B verdict: REVISE (B1-B3 before running; B4-B6 into the plan text).
