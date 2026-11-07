# RC-120 reset-retry design: review r1 (2026-11-06)

Reviewer: codex gpt-6.1-sol (profile: default), every finding re-checked against the code by the invoking reviewer agent.
Scope: `rc120_reset_retry_design.md` at `0c358517e` (branch `fix/rc120-reset-retry`), judged against this worktree and
`/home/jo/rf/ragflow_p1` at `dc0f8ec53` (read-only). Round 1 of max 2. Neither tree changed (`git status`; the two
modified files in ragflow_p1 date from 2026-09-28 and 2026-10-29).

## Impact checked

- CodeGraph CLI (impact, callers, callees) in the worktree; Serena `find_referencing_symbols` for the Gin handler
  callback and the config-writer interface (Codex).
- Go: `UpdateDatasetDocument` → `UpdateForkDocument` (`fork_document_update.go:74`) → `PlanDocumentPatch` /
  `Precheck` / `Execute` (`forksettings/document.go:347-386`) → `forkPatchEffects.CheckReset` :280, `recheckWritten`
  :332, `Reset` :375, `resetForkDocument` :419, `WriteParserConfig` :452. `Execute` also serves the two golden runners
  (`golden_test.go:716-750`). `checkRename` / `applyDocumentRename` (`document_dataset_update.go:878,915`).
  `EnginePurger.PurgeDocument` / `BumpPurgeTokenUnderFence` (`ingestion/forkrun/purge.go:72,166`), sweep
  `purgeForkDocument` (`ingestion/service/fork_document.go:370`, takes the run lease, so it cannot interleave a PATCH).
- Other `UpdateDocumentConfig` writers (dataset propagation, dataset-config apply, `applyForkKB`, ingest vision
  toggle): contract unchanged by the design (PATCH caller order only).
- Prod: `update_document` (`document_api.py:274-415`) → `reset_document_for_reparse` (`document_api_service.py:140`)
  directly or via `update_chunk_method` (:89); parse path `_run_sync` (`document_api.py:1612-1685`):
  snapshot read :1622, `run=RUNNING` :1669, delete cleanup :1670-1672 (not DONE-gated), dispatch from the snapshot
  :1683; `TaskService.get_task` re-reads Document fields at execution (`task_service.py:201`).
- Fields: `parser_config` (Go: planner, `configAfterWrites`, admission, `recheckWritten`, parse; prod: merge/change
  detection, `update_chunk_method` defaults, parse dispatch); `meta_fields` (written by the route, deleted by the reset /
  purge; **not read by any planner**, it is in the rule for RC-121); `parser_id`/`pipeline_id` (planner, admission,
  dispatch).

## Findings

### F1 — High — prod race protection does not cover the config write (Q3)
- UNIT: §3 prod bullet (2), §2 state-table row "prod / any / parse starts between R1 and the final write", §5 step 2.
- VERDICT: FAIL (claim "race-free" is wrong; partial regression).
- REASON: the lock-and-check runs only when `planner_fields` is non-empty, so the C shape (config-triggered reset, the
  RC-120 shape itself) has no check at all; for every shape the route's `update_parser_config` (:377) now runs after
  the reset and outside the locked transaction. A parse started after R1's `run=UNSTART` reads the old config (and,
  for M/P, the new parser with the old config); the PATCH then writes the new config and answers 200: the RC-120 stuck
  state again, silently. Today the config is written before R1, so such a parse reads the new config: this window is a
  **regression**. Separately, `_run_sync` reads its snapshot unlocked (:1622) before stamping RUNNING (:1669) and
  dispatches from it (:1683), so a FOR UPDATE on the PATCH side cannot order a parse whose read preceded it: that
  mixed queue-time state is **pre-existing**.
- EVIDENCE: design :147-155; `document_api.py:377,1622,1669,1683`; Codex executed the proposed reset body in memory with
  a parse injected during text deletion: reset returned None, the route stored `scan_policy=force` with
  `run=RUNNING` and the parse snapshot holding `scan_policy=auto`.
- SCOPE: §3/§5.2 and the state-table row. Fix: run the lock-and-check for every reset shape (also C), and make the
  post-reset planner-read writes (the route's `update_parser_config`, `parser_id`/`pipeline_id`) one locked
  transaction that checks `run == UNSTART` (pass the config write into it or do the check route-side before :377);
  record the `_run_sync` snapshot TOCTOU as pre-existing remaining risk (register), not as closed.

### F2 — High — §5.4 repair selector includes healthy documents and destroys their metadata (Q5)
- UNIT: §5 step 4.
- VERDICT: FAIL (new defect in the proposed repair).
- REASON: a never-parsed upload is `run=UNSTART`, `chunk_num=0`; a metadata-only PATCH (:361-367) gives it a doc-meta
  row without any reset. It matches "UNSTART, chunk_num 0, doc-meta holds rows", and the repair's parse with
  `delete: true` deletes that user metadata (`_delete_document_indexes_for_reparse` :101-102) and starts a paid parse.
  For true RC-120 documents the mechanism itself is right: the delete cleanup at :1670-1672 runs whatever the run state.
- EVIDENCE: design :165-167; `document_api.py:88-103,361-367,1670-1672`; `doc_metadata_service.py:637`;
  `db_models.py:1342` (defaults).
- SCOPE: §5.4. Fix: select on vision points only (an unparsed doc has none), or require evidence of a prior parse
  (prior tasks / `process_begin_at`), snapshot the doc-meta rows of each candidate before the parse, and list the
  candidates for the operator before any parse.

### F3 — Medium — P1's mutation M1 does not bite the route as designed (Q4)
- UNIT: §4 P1 (and P4's role).
- VERDICT: FAIL (pin design).
- REASON: §3 has the route run "the plan's reset steps, then meta_fields, the rename, then the plan's write steps". A
  route that selects steps by kind ignores `plan.Steps` order, so M1 (config write back before the resets in the plan)
  leaves P1 green; only P4 sees it, and P4 then pins `Execute` (golden only), not the route.
- EVIDENCE: design :93-96, :125, :128; `forksettings/document.go:368-386`.
- SCOPE: §4. Fix: P1's mutation is "the route runs the write steps before the reset steps"; better, give the route and
  `Execute` one ordered executor (e.g. `ExecuteResets` + `ExecuteWrites`, `Execute` = both) so P4 guards the route too
  (one path, AGENTS.md).

### F4 — Medium — P2 needs the purge to delete metadata, not just a metadata-capable engine (Q4)
- UNIT: §4 P2.
- VERDICT: FAIL (mutation survives as specified).
- REASON: `forkPatchFixture`'s purger only records the call (`reparsePurger.PurgeDocument`), so with the metadata
  engine fake wired only into `replaceDocumentMetadata`, M2 (meta before resets) still reads `{"a":"b"}`.
- EVIDENCE: `internal/service/document/document_reparse_test.go:97-113`; design :126.
- SCOPE: P2. Fix: the fixture's purger deletes `{"id": docID}` from the same metadata fake (or P2 uses `EnginePurger`
  over it); confirm M2 turns P2 red.

### F5 — Low — P4 says "M unchanged", but the rule and the pin-5 flip change M + parser_config (Q2/Q4)
- UNIT: §4 P4.
- VERDICT: FAIL (inconsistent cell).
- REASON: today the parser_config block's write precedes `chunkMethodSteps` (`document.go:506-507` then :527), so M with
  a submitted parser_config is write-first; the rule moves it, and pin 5 (that exact shape) flips because of it. Only M
  without parser_config is unchanged (reset, then the defaults write).
- EVIDENCE: `forksettings/document.go:506-507,527,562-580`; `ragflow_go-fencetests` `fork_reset_test.go:283-296`.
- SCOPE: P4 table. Fix: add the cell "M + parser_config: [Reset, WriteConfig]"; keep "M without parser_config unchanged".

### F6 — Low — more doc comments become false than the three listed (Q2)
- UNIT: §3 lab bullet.
- VERDICT: FAIL (incomplete list).
- REASON/EVIDENCE: besides `recheckWritten` (:324-331) and `Reset` (:368-374): `UpdateForkDocument` header
  (`fork_document_update.go:64-72`, "then meta_fields, the rename, the config path (write, enrichment trigger, reset)"),
  `DocumentPlan` (`document.go:317-321`, "only then writes meta_fields and the name and runs Execute"), `Step` (:305,
  "in the fork's order"), `Execute` (:366-367, the comment the design attributes to `DocumentPlan`),
  `PlanDocumentPatch` (:389-397, "in its order"); pin 5's doc comment (fencetests `fork_reset_test.go:274-283`, "Only
  this method-switch shape converges"). Prod: `document_api.py:382-384` ("resets the document below: the doc is still
  DONE here") is wrong after the move.
- SCOPE: comments only.

### F7 — Low — §5.5 understates the re-vendor: the golden harness hard-fails on the prod reorder (Q4)
- UNIT: §5 step 5.
- VERDICT: FAIL (missing step).
- REASON: `gen_fork_settings_golden.py` cuts `update_document` by statement position and exits when the meta/rename
  writes no longer stand between the precondition and the config write, or the reparse block is not right after the
  config write. The prod fix breaks both checks, so the re-vendor needs harness edits, not only a digest update and a
  regeneration.
- EVIDENCE: `vision_sidecar/harness/gen_fork_settings_golden.py:503-511`.
- SCOPE: §5.5 text. (The same wrapped blocks, `update_document_reparse_block` / `..._parser_config_write`, are what the
  lab RC-120 rule calls in reverse order; this matches the retired F-SET-10 rule's pattern at `c322dc332^`.)

## Verified clean

- Q1: the rule is right and minimal for sequential retries: every fallible reset step precedes every write a re-plan
  reads, so a failed reset leaves the trigger intact (C), `parser_id` old (M), or re-plans anyway (P). `meta_fields` is
  in the rule for RC-121, not because a planner reads it. RC-59: every refusal (validation, `reparse_blocked`, the
  RC-59 stop, lab `Precheck`/`checkRename`) still precedes the first write; the lab fence refusal joins them (the
  Kvrocks bump-pending count is taken back, `purge.go:166-185`; the DB bump is the first write and comes after the
  refusal). RC-67: the trigger still fires only when no reset (`document.go:411-433`; prod `if not reparse_needed`).
- Q2: no-reset, enrichment-only, rename-only and `pipeline_id` (empty) shapes keep their order; `ports_test.go:210`
  (`Steps[0]==StepWriteConfig`) is a no-reset shape; `document_patch_rc67_test.go:36` is order-agnostic.
  `checkRename` stays before the first write (design :97-98; keep it before the resets: after the purge
  `DocumentChunksIndexed` would answer false). The lease is held to the end of the PATCH, so the lab config write is
  covered against a queued parse (sweep and ingestor both need the lease).
- `recheckWritten` folds `e.writes[e.written:]`; with the writes after the reset, `written == 0` and the re-admitted
  config equals `plan.Config`.
- Q3: keeping `run=UNSTART` first is justified (a failure must not leave DONE with 0 chunks and released counters;
  `reparse_blocked` passes UNSTART, so the retry runs). It gives visibility, not exclusion (see F1). Prod
  `update_chunk_method` keeps its inner order; its defaults merge reads the in-memory `doc.parser_config`.
- P3: `releaseDocumentCounters` returns nil on zero counters (`document_parse.go:590-591`), task reset and purge are
  idempotent, so M3 bites. Pin 5 flip: M + parser_config adds no defaults write, so the refused attempt leaves
  `{"chunk_token_num":7}`.
- Golden DEVIATIONS: per the repo's mechanism (`gen_fork_settings_golden.py:40-43,1048-1058`, precedent F-SET-1/10/11/12/13);
  Go asserts `lab_output` when present (`golden_test.go:225-228`). Codex reproduced the committed JSON on the host. The
  28/122 count was not re-derived: take it from the rule's actual delta.
- `MarkEnrichmentDue`'s marker type is not purged, so its timing relative to the purge changes nothing.

## Remaining risk

- F1 window (parse started during a reset PATCH): regression for the C/M config write until fixed; the `_run_sync`
  snapshot TOCTOU is pre-existing (register candidate).
- F2: data loss in the repair if run as written (new, in the proposal).
- F3-F7: pin and prose gaps in the proposal; no runtime effect.
- Not run: any live concurrency or datastore test; the pins do not exist yet.

## Verdict

OK WITH FIXES. The ordering rule and the lab moves stand. F1 and F2 change §3/§5 (prod transaction scope and repair
selector) but not the rule; F3-F7 are local edits. A round 2 can check F1/F2 only.
