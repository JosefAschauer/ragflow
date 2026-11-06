# RC-120 reset-retry design: review r2 (2026-11-06, round 2 of 2, the cap)

Reviewer: codex gpt-6.1-sol (profile: default). Codex reported no new defect (F1-F7 resolved, OK WITH RECORDED GAPS);
the invoking reviewer agent re-checked every claim against the code and found the six gaps G1-G6 below, which Codex
missed. Scope: the delta `0c358517e..833ad5caf` of `rc120_reset_retry_design.md` (design v2), judged against this
worktree and `/home/jo/rf/ragflow_p1` at `dc0f8ec53` (read-only). Neither tree changed (`git status`: only the
untracked `.codegraph/`, `.serena/`). No tests, builds, lab or datastore operations were run.

## Impact checked

- CodeGraph CLI (`callers`) in the worktree; Codex also ran CodeGraph explore/impact and Serena for the handler callback.
- `UpdateForkDocument`: `handler/document.go:1656` (via `documentServiceIface`) + handler fake. `DocumentPlan.Precheck`:
  route `fork_document_update.go:155`, `Execute` `forksettings/document.go:369`, `reset_config_test.go:64`,
  `ports_test.go:111-126`. `Execute`: route `:190` + the two golden runners. `DocumentEffects.WriteParserConfig`:
  `Execute` `:375` only (prod impl `fork_document_update.go:452`, recorder `golden_test.go:391`).
  `resetForkDocument`: `Reset` `:392` + `TestForkResetFollowsTheL18LockOrder`. `replaceDocumentMetadata`: fork route
  `:181`, `UpdateDatasetDocument` `document_dataset_update.go:441` (non-fork, unchanged), 2 lock tests; it takes the
  metadata lock (`document_metadata.go:542`), not the run lease, so moving it under the held run lease nests nothing.
  `applyDocumentRename`: fork route `:186`, `updateDocumentNameOnly` `:907` (unchanged).
- Lab parse boundary: `leaseForkRun` `ingestion_service.go:584` before `TransitionTaskToRunning` `:595`, task context
  on `runCtx` `:648`, row load `LoadFromIngestionTask` `:1283`, config read `runner.go:265`. `Guard.Context`
  `forkrun/purge.go:497-502`.
- Prod (not indexed; read directly): every `reset_document_for_reparse` caller: `document_api.py:390, 400, 403`,
  `document_api_service.py:108, 114` (via `update_chunk_method` at `document_api.py:394`); no other non-test caller
  (grep over the tree, `.worktrees/h-dry` is a copy). `update_parser_config` `document_service.py:1423-1455`.
  `_run_sync` `document_api.py:1601-1685`. `process_begin_at` writers: `begin2parse` `document_service.py:1468` and the
  progress-sync fallback `:1786-1790` (both parse-only); `db_models.py:1345` `null=True`.

## Q1: r1 findings

| r1 | Verdict | Evidence |
|---|---|---|
| F1 prod lock-and-check | RESOLVED for the window r1 named (every shape, zero fields included, one locked UPDATE); G1 and G2 are spec gaps in the new transaction's inputs | design :132-152, :198-220 |
| F2 repair selector | RESOLVED (`process_begin_at IS NOT NULL` excludes never-parsed uploads; per-candidate evidence; operator approval) | design :228-255; `db_models.py:1345`; `document_service.py:1468,1790` |
| F3 one executor | RESOLVED (route calls `plan.Execute` only; M1 is a plan-order flip on the one path) | design :119-124, :181 |
| F4 P2 purger | RESOLVED (purger must delete from the same metadata fake; M2 confirmation required) | design :182 |
| F5 M + parser_config cell | RESOLVED | design :106, :184 |
| F6 comment list | RESOLVED | design :164-175 |
| F7 re-vendor harness | RESOLVED | design :256-265; `gen_fork_settings_golden.py:425-431,503-511,899-905` |

## Findings

### G1 — Medium — `update_chunk_method` has no channel for the route's `remove_keys` (Q2)
- UNIT: §5 step 1 / §3 Prod "Every caller that resets passes the config write".
- VERDICT: FAIL (spec gap; a literal implementation regresses F-SET-6/F-SET-12 for the M shape).
- REASON: today the M shape with a submitted `parser_config` or `parser_config_reset_keys` gets its config written by
  the route's :377 with `remove_keys=parser_config_remove_keys` (the reset enrichment-override keys and a legacy
  `ext`). v2 skips :377 when `reparse_needed` and has `update_chunk_method` pass `req.get("parser_config")` into its
  reset, but `update_chunk_method(req, doc, tenant_id)` never sees `parser_config_remove_keys` (a route local, :317).
  The merge only adds/overwrites, so a "inherit dataset" reset key or a legacy `ext` envelope sent with a method
  switch stays on the row after a 200.
- EVIDENCE: `document_api.py:317,328-333,377,394`; `document_api_service.py:90,106-116`; design :141-142, :199-201.
- SCOPE: §5.1 text and prod pin 3: `update_chunk_method` takes `remove_keys` (or the route's `parser_config` and
  `remove_keys` as explicit arguments) and passes both into the reset it makes; add the pin cell "M +
  parser_config_reset_keys: the reset key is gone after the PATCH". Its own defaults path keeps its own
  `remove_keys=["ext"] if "ext" in ...` (:122).

### G2 — Low — the transaction's guard is not the :1430 early return, and the pure function's contract is undefined (Q2)
- UNIT: §5 step 2 snippet and §3 implementer note (:129-130).
- VERDICT: FAIL (behaviour not identical; one reading writes NULL).
- REASON: :1430 skips when `not config and not remove_keys`; the snippet writes when `parser_config is not None or
  remove_keys`, so `parser_config == {}` writes (a no-op merge, an extra write) where `update_parser_config` did
  nothing. Worse, the note says `merge_parser_config` "keeps the :1430 early return": a pure function that keeps a bare
  `return` answers `None` for `{}`, and the snippet then stores `parser_config = None`. `{}` is reachable only in edge
  cases (`update_chunk_method` defaults `deep_merge(get_parser_config(...) or {}, flatten(doc.parser_config))` with both
  empty), so impact is small.
- EVIDENCE: `document_service.py:1430-1432`; design :129-130, :214-215.
- SCOPE: §5.2: guard `if parser_config or remove_keys:` (the :1430 condition), `merge_parser_config` always returns a
  dict, the early return (and the `get_by_id`/`LookupError`) stay in the `update_parser_config` wrapper.

### G3 — Low — the double-reset shape gets the config write from whichever reset runs first (Q2)
- UNIT: §5 step 1 "Each reset call passes parser_config=...".
- VERDICT: FAIL (ambiguous carrier; harmless in practice).
- REASON: same method on a pipeline document with a config trigger resets twice: `update_chunk_method` :114
  (`pipeline_id=""`), then the route :400. If both carry the config, the first transaction lands it before the
  second reset's fallible R4/R5; if that second cleanup fails the retry sees no trigger. The first reset already
  emptied the document, so nothing stale remains, and the merge is idempotent; still, the rule "after every fallible
  step" is only met if the last reset carries the write.
- EVIDENCE: `document_api.py:393-401`; `document_api_service.py:111-116`; design :199-202 (lab cell
  `[Reset{Pipeline}, Reset, Write]`, :184, already orders it last).
- SCOPE: §5.1: name the carrier: the last reset of the PATCH (route :400 when it runs, else the chunk-method reset).

### G4 — Low — lab post-reset writes run on the request context, not the lease context (Q5)
- UNIT: §1 "The lab has no mixed-state race" / §3 Lab.
- VERDICT: PASS WITH GAP (the proof holds while the lease is held; nothing makes the post-reset writes stop when it
  is lost).
- REASON: `Reset` runs under `e.guard.Context(e.ctx)` so a lost lease stops it, but `WriteParserConfig` (and, after
  v2, `BeforeWrites`) use `e.ctx`. If the lease is lost after `resetForkDocument` and before the write, an ingestor can
  take the lease, load row and old config and run; the PATCH then writes the new config and answers 200: the RC-120
  stuck state. Today the write precedes the reset, so this ordering is new (a narrow regression window that needs a
  lease loss; likelihood not measured).
- EVIDENCE: `fork_document_update.go:380-392` (lease ctx), `:452-453` (`e.ctx`); `forkrun/purge.go:497-502`.
- SCOPE: §3 Lab: after a reset ran, `BeforeWrites` and `WriteParserConfig` run on `e.guard.Context(e.ctx)` (a no-op
  for plans without a guard); optional pin: a cancelled lease context fails the write.

### G5 — Low — the final prod UPDATE bypasses `update_by_id`'s timestamps (Q2)
- UNIT: §5 step 2 snippet.
- VERDICT: FAIL (minor behaviour drift).
- REASON: `Document.update(**fields)` does not set `update_time`/`update_date` (nor take the GaussDB
  `replace_update_by_id` hook) that `update_parser_config` → `update_by_id` sets today, so the config write leaves the
  row's time at R1's stamp. The §5.4 inventory orders by `update_time`. Precedent for the raw form exists
  (`release_reparse_counters`).
- EVIDENCE: `common_service.py:282-297`; `document_counter_service.py:48-55`; design :217.
- SCOPE: §5.2: add `update_time=current_timestamp(), update_date=datetime_format(datetime.now())` to `fields`.

### G6 — Low — pre-existing; RC-122 understates the snapshot race: `_run_sync` writes the stale config back (register)
- UNIT: §1 (iii), state-table row "parse snapshot :1622 before the locked write", register RC-122.
- VERDICT: FAIL (incomplete record of a pre-existing defect; not caused by v2).
- REASON: with `enable_vision_rag` in the request, `_run_sync` stores `info["parser_config"]` built from the unlocked
  snapshot (:1663-1669); with `apply_kb` it merges the stale snapshot via `update_parser_config` (:1675-1682). A PATCH
  write (today's :377 or v2's locked write) committed between :1622 and :1669 is therefore **overwritten**: the
  PATCH answers 200 and the new settings are lost, not merely run against a mismatched split.
- EVIDENCE: `document_api.py:1622,1663-1669,1675-1682`; register `production_bug_register.md:2529-2543`.
- SCOPE: register RC-122 text (and design (iii)): add the lost-update consequence; the solution direction (lock and
  re-read in `_run_sync`, dispatch and write back from the locked read) already covers it.

## Q3: repair inventory (verified clean apart from recorded gaps)

`process_begin_at` is written only by parse paths (`document_service.py:1468`, `:1790`) and is NULL by default
(`db_models.py:1345`); the reset does not clear it (`document_api_service.py:161-172`). A never-parsed upload is
excluded. A cleanly reset document awaiting a parse is a step-1 candidate but has neither vision points nor (unless
a later meta PATCH) doc-meta, so step 2 excludes it. Recorded gap: an R5-failure victim (vision delete succeeded,
metadata delete failed) shows weak evidence only and defaults to "leave alone"; that is conservative (no data lost by
leaving it; it shows as unparsed) and the operator decides per document. The step-3 snapshot is audit evidence only;
no restore step is defined, consistent with a normal reset deleting doc-meta.

## Q4: lab executor and pins (verified clean)

`BeforeWrites` before the first `StepWriteConfig` (or last) keeps every no-reset shape's order (meta, rename, write,
trigger), meta-only/rename-only plans (no steps) and `enabled` (after `Execute`). Reset shapes change only as
intended. Error class is unchanged if the meta_fields JSON decode stays in the route before `Execute`
(`fork_document_update.go:174-180`, `validate.Failure`); moving the decode into `BeforeWrites` would turn it into a
`forkDocumentRefusal` after the reset (implementer note). P1/P4 catch M1 through the one executor; P2 (with the
deleting purger) and P5 catch M2; P3's GORM callback hits `WriteParserConfig` first (`resetForkDocument` updates
`document` and task rows, not `fork_document_config`), and M3 bites. Mutation kills not yet observed.

## Q5: lab race proof

Holds: the ingestor takes the run lease before the task transition, the row load and the config read
(`ingestion_service.go:584,595,648,1283`; `runner.go:265`), and the PATCH holds it to its end. Gap G4: the post-reset
writes are not bound to the lease context.

## Remaining risk

| Item | Regression or pre-existing |
|---|---|
| G1 M + reset_keys/legacy `ext` not removed if implemented as written | regression (spec gap; fix before implementation) |
| G2 `{}` write / NULL reading of the pure function | regression (spec gap, edge case) |
| G3 config carried by a non-last reset | regression in the rule only; no stale data in practice |
| G4 lease loss between the lab reset and the write | regression (new ordering), narrow, needs a lease loss |
| G5 `update_time` not stamped by the final write | regression (minor) |
| G6 / RC-122 snapshot TOCTOU incl. stale config write-back; pre-R1 RUNNING clobber | pre-existing (register) |
| Pins, golden count, `applyDocumentRename` on zero chunks, InnoDB row-lock ordering | unverified (implementation step) |

## Verdict

OK WITH RECORDED GAPS. G1-G5 are binding on the implementation (one-line spec corrections, no redesign); G6 goes to
the register's RC-122 entry.
