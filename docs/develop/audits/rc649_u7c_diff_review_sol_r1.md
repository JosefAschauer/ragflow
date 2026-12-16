# RC-649 U7c diff review, round 1 (TIER: regular)

Reviewer: codex gpt-6.2-sol (profile: default), findings verified in-model against the code.
Scope: `/home/jo/rf/ragflow_go-u7`, `git diff 39d1fa0c27 a4b71ec221` (one commit, 11 files).
Spec: `audits/rc649_u7c_implementer_brief.md` (binding); design `audits/rc649_u7_design_20261214.md` B3, B5, B7.
Read-only. No build, test or mutant was run. The worktree was clean after Codex ran (only `.codegraph/` and `.serena/` untracked).

## Impact checked

CodeGraph is initialized in the worktree. Codex and the reviewer ran `codegraph callers`, `callees`, `impact` and `explore` there. Deleted symbols were traced on the base revision.

| Symbol | Tool | Callers, writers, readers |
|---|---|---|
| `writeStatusTx` (new) | codegraph callers | `BatchUpdateDocumentStatus` (document_dataset_update.go:126) and `updateDocumentStatusOnly` (document_parse.go:1175). Callees: `DocumentDAO.UpdateByID` (on `tx`, dao/document.go:87), `knowledge_compile.EnqueueTx` |
| `updateDocumentStatusOnly` | codegraph callers + grep | `UpdateDatasetDocument` (document_dataset_update.go:655), `UpdateForkDocument` (fork_document_update.go:210, leased ctx, after `commitReset`'s tx has committed), and tests |
| `revertStatusToggle` | codegraph callers | batch: :136 (nil engine), :147 (text), :169 (vision); single: document_parse.go:1183 (text) and :1191 (vision); tests (L1t, u7cRevert) |
| `EnqueueTx` / `mysqlScheduler.EnqueueTx` / `appendLocked` | codegraph callees + read | scheduler.go:412-443: `FOR UPDATE` on `knowledge_compile_docs`, then `appendLocked` (backlog insert, row save) all on `tx`. Missing row + `OnlyIfScheduled` is a no-op. `after` captures `tx.Statement.Context`, but `notify` (scheduler.go:965) ignores ctx |
| `PublishEnabled`/`PublishDisabled`, `publishKnowledgeCompileStatusChange`/`Event`, `publishRevertedStatus`, `statusRevertPublishTimeout` (deleted) | grep (literal) + base trace | no remaining reference. `documentKnowledgeCompileTypes` keeps live callers (delete, keep-file removal, generated-product cleanup) |
| `document.status` writers (invariant reach) | grep literals in `internal/service/document` | only `writeStatusTx` :241 and the revert's `restore` :292. `parserUpdates` (:551-609) never carries `status`. EE restore: covered by the rebase-prompt note (by contract) |

## Named questions

1. **Status write and enqueue in one tx per document, `after` after commit and the store writes: YES.** Batch :126 opens one tx per document. A failed tx returns a no-op `after` (:251-252). Every committed exit runs `after()` once and last: :139, :148, :172, :178 (batch) and document_parse.go:1184, :1192, :1196 (single, and the fork route through it).
2. **Revert state machine matches B3 (:326-347).** In every case below, the event lands in the right tx:
   - Restore tx with rows > 0: the restore and the previous status's event commit together (:298-313).
   - Restore tx with rows == 0: no event, no store restore (:304, :332).
   - Restore tx fails: the tx rolls back with its event, and `rows`/`after` are reset (:318). The autocommit fallback runs on a fresh bound (:321). Rows > 0 restores the stores (:337-354), then the best-effort event goes in its own tx (:356-371). Its failure is logged as REVERT-EVENT-FAILED (B3's named exception). Rows == 0: nothing.
   - Both forms fail: the error is returned, the status stays new with only the toggle's committed event, and no store restore runs (:324-327).
   - No path leaves an event recorded after a rollback, or a committed status without its event, apart from B3's named exception.
   - The per-step bounds (30+30+30+10 s) are prescribed by B3 :328-340. They are also what lets the fallback outlive a dead restore tx's document-row lock: lock wait 50 s < 30 + 30. Not a defect.
3. **Gap-lock binding: clean.** Inside `writeStatusTx` and the restore tx there is only the document `UPDATE` (on `tx`) and `EnqueueTx` (FOR UPDATE + `appendLocked`, all on `tx`). No `dao.DB`, no `EnsureScheduled`, no other statement. No GORM hook on `entity.Document`.
4. **Pins assert their brief cells.** Three Low gaps are below: plausible wrong implementations that still pass.

## Findings

### F1 (Low, VERIFIED): T4m and S10e do not catch store restores that run on the restore tx's expired context
- UNIT: RC-649 U7c, T4m (rc649_u7c_toggle_mysql_integration_test.go:162-249) and S10e (rc653_u5_timeout_test.go:30).
- VERDICT: pin gap. The production code is correct (document_dataset_update.go:338 takes a fresh `sctx`).
- REASON: mutant `di-u7c-shared-restore-ctx` reuses the restore ctx for the fallback **and** the stores. It is killed only because the fallback fails. A narrower mutant that gives the fallback a fresh ctx but runs the store restores on `rctx` still passes:
  - The T4m store double ignores ctx and is only counted (`eng.calls == 2`).
  - In S10e, an already-expired ctx still sets `restoreExpired`.
- EVIDENCE: rc649_u7c_toggle_mysql_integration_test.go:245; document_test.go:389 and :403 (`Search` and `UpdateChunks` of the double ignore ctx); design B3 :332 ("A store restore no longer inherits a context the lock wait used up").
- SCOPE: test only. Make T4m's text double record `ctx.Err()` at the restore write and assert it is nil.

### F2 (Low, VERIFIED): T7 covers 2 of the 8 `after()` sites; notify-order mutants at the others survive
- UNIT: RC-649 U7c, T7 (rc649_u7c_toggle_test.go:526-557).
- VERDICT: pin gap. The production code is correct at every site.
- REASON: T7 runs batch success and the single text-failure revert. Moving `after()` before the store writes or the revert at any of these sites passes every pin, because T1, T2 and S10 do not observe the notify:
  - single success: document_parse.go:1196
  - single vision revert: :1192
  - batch revert sites: :139, :148, :172
  The brief's T7 cell names only (a) and (b), so the pin matches the brief. The gap is in the cell.
- EVIDENCE: rc649_u7c_toggle_test.go:534 (batch only), :549 (single only); implementer brief :266.
- SCOPE: test only. Run T7 (a) on both paths, and (b) on both paths and both failure stores, or parametrize over `rc653Paths`.

### F3 (Low, VERIFIED): T5 cannot see a retraction of the product-less document
- UNIT: RC-649 U7c, T5 (knowledge_compile/rc649_u7c_status_test.go:9-21).
- VERDICT: pin gap. The pin is a GUARD with no named mutant.
- REASON: T5 checks `merged("d1")` and the contribution store. A consumer regression that routes an enabled, product-less status winner into `StripMergedSources` still passes. The harness already exposes `retracted()` / `untouched()` (rc653_u5_test.go:122, :153). "batch acked" is asserted through `processBatch`, not `Ack`.
- EVIDENCE: rc649_u7c_status_test.go:15-20; rc653_u5_test.go:113-157.
- SCOPE: test only. Add `!h.retracted("d1")` (and the structure-strip check). `untouched()` cannot be used as-is if the graph projection or contribution commit may run (B7 T5).

### Killed / not findings
- Codex "T3m does not observe the completion being processed at the new status": the binding brief's T3m cell (brief :268) narrows B7 to the backlog and the status. The test matches it, and the consumer's status reconcile is pinned by U5 (S1/S2). Not a defect of this diff.
- Codex "T4m accepts any non-deadlock restore failure": the fixture forces the kc wait, so no other restore failure is reachable in that cell. The useful half is folded into F1.
- `after` notifies on a cancelled `rctx`/`ectx` (cancel at :314 and :366, before `after()` at :373): `notify` ignores ctx (scheduler.go:965-977).
- Ambiguous commit (the server commits but the client sees an error): the fallback sees 0 rows, so the stores are not restored. Same shape as the base autocommit restore's error exit, not a regression of this diff.

## Verdict

ACCEPT WITH FIXES. Production code: no defect found. Q1-Q3 hold on every path. The fixes are three Low pin-strength gaps (F1-F3), all test-only and non-blocking.

## Lead disposition (2026-12-15, session 15i)

- Lead re-gate on `a4b71ec221` (`build-wp17/u7c-lead/lead_gate.out`): `go`, `unit` du/kcu and `it di` ok. Serena
  `find_referencing_symbols` on the seven step-1 symbols: every caller is in the diff, no method values; no deleted name
  remains. Main-tree `.serena/project.yml` md5 unchanged.
- F1, F2, F3: accepted and folded by the implementer as test-only changes: commit **`d918ad8d5a`**, which replaces
  `a4b71ec221`. Lead re-gate on `d918ad8d5a` (`build-wp17/u7c-lead2/`): all ok, mutants **21/21 killed**. The batch
  nil-engine notify order stays unpinnable (no store writes there). Each has a new mutant
  added to `u7c_gate.sh` `MUT_CELLS`: `di-u7c-stores-on-expired-ctx` (T4m), `du-u7c-single-notify-before-stores` and
  `du-u7c-batch-vision-revert-notify-before-stores` (T7), and `kcu-u7c-enabled-no-products-strips` (T5). Each must
  survive the old pins and be killed by the folded ones.
- The reviewer's rejections of Codex's T3m and T4m points stand: the brief cells are narrowed on purpose, and U5 S1/S2
  cover the consumer.
- Implementer open risk (per-step revert timeouts): the reviewer confirmed this is B3's prescription. No action.
