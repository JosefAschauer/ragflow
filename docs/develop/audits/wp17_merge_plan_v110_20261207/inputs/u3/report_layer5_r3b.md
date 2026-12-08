# U3 layer 5, round 3b: `ingestion/service` + Q-TT (fresh implementer, saved by the lead)

Brief: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l5/r3b/brief.md` (advisor pass before launch). Logs, mutants
(`mut/<id>/run.log`), notes: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l5/r3b/`. The implementer's reply is
saved here condensed (facts and citations kept).

**Outcome.** All six items are staged, with no commit. Tree `8f4b32441`; 9 paths, +442/−23 against `f7dd760d8`. One
production change (C17, `fork_document.go:298-300`); the rest are tests. Every pin passes, and every brief mutant goes
red with its pin's own message. The `ingestion/service` panic and its 4 FAILs are gone; `agent/tool` and
`server/bootstrap` are ok; buildguard still shows the same 14 rows, byte-identical to r3a.

## Lead pre-launch decisions (brief facts, 2026-12-08)
- **DR nil-DB:** a finding only. In CE `dropped` is always empty: `recordParseVersion`'s only id source is
  `chunkversion.OpenChunkIDs`, whose `!ee` stub returns `nil, nil` (`service/chunkversion/stub.go:51-53`). Production
  `removeDroppedChunks` returns at its first check. `nil_database_guard_test.go` never reaches it. The panic was a tag
  test calling it directly with no DB (now under `forkmodetest.Off`). The implementer confirmed both reads.
- **Q-C17 condition re-keyed.** r1 assumed redelivery. In fact `runTask` sends the run error to `markFailed`
  (`ingestion_service.go:1064-1099`) after clearing the slots, and the purge sweep removes a FAILED fork run's
  output. The condition became "a fork run failing after `createEnrichmentRow`/`stagePendingCompileEvent` leaves the
  slots empty, is FAILED and is swept". Two cells cover it: `TestRunSlotsAreEmptyAfterEveryEnd` "run failure" and
  `TestForkPurgeSweepPurgesFailedAndStoppedRuns`.
- **Mutants on production subjects** for R3-4 and R3-5 (those tests were never green on the merged tree, so
  reverting the fixture would only re-prove the baseline).

## Items
| Item | Change | Pins | Mutants (all red) |
|---|---|---|---|
| Q-TT | `forkmodetest.Off(t)` first in `retrieval_batch_test.go:102`, `bootstrap/retrieval_test.go:84`, `doc_state_test.go:92` | the three tag tests | `qtt-batch` (per-dataset `CheckResources`) `:123`; `qtt-wf2` (skip `f.authorize`) `:190/:197`; `qtt-dr` (index name) `:104` |
| DR | two lab cells in the tag file `doc_state_test.go` | `…DeletesForADatasetWithoutAProfile` `:141` (On, no profile → delete); `…KeepsRowsWhenTheProfileIsUnreadable` `:159` (table dropped on a real handle → no delete + warning); existing `:123` | `dr-b` `:149`; `dr-c` `:171`; `dr-d` `:134` |
| R3-4 | `fork_admission_test.go:257-261` `created_by` on the test's own kb (`permission/database_source.go:1002-1006`, `policy.go:520-521`) | `TestForkBatchReparseKeepsAQueuedDeliveryWaiting` passes for its original reason (B's delivery meets the run lease, only renews) | `r34-held` (run unleased at `ingestion_service.go:667-669`) `:307`, `:330`; record: no owner → `Parse = 500` |
| R3-5 | `onTaskReads` counts only locking reads inside `(*IngestionTaskService).MarkCompletedIfGeneration` (stack frame; the SQL is identical to `insertEventOnDB`'s) | trace (`i4_trace.log`): the extra lock is `insertEventOnDB` (`ingestion_task_service.go:1679`) via `recordTerminalPipelineLog`; counts back to 0/1/3; `n<=2` hits gate locks #1-#2 | `r35-unstamped` `:271`; `r35-once` `:292`; `r35-lasttry` `:319` |
| DZ-a | new `fork_run_lease_context_test.go` | `TestStoppingRecoveryLeavesALeasedForkTaskAlone` `:70` | `dz-a` `:99` |
| DZ-b | same file | `TestForkSweepFinalizesAStoppingTaskOnceTheLeaseIsFree` `:113` | `dz-b` `:154` |
| DL-1 | same file (`testing/synctest`, real `HoldRunLease`) | `TestLostRunLeaseCancelsTheRunningAttempt` `:169` (lease-lost cause + NATS queue value on the leased ctx) | `dl1-run` `:191/:199`; `dl1-bg` `:199` |
| DL-2 | none (covered) | tag `TestHandleAndExecute_PipelineContextCarriesMessageSubject` (`queue_identity_test.go:96`) | `dl2-bg` `:111` |
| C20 | rewrite of `TestLostForkLeaseLeavesTheTaskForRedelivery` (`fork_document_test.go:297`): 4 cells, each branch made deterministic | lease lost before / during the run → RUNNING, no terminal log; user stop before / during → STOPPED (controls) | `c20-pre` `:357`; `c20-post` `:357` |
| C17 | `fork_document.go:298-300` returns `apply`'s error before `setPendingVisionStamp` | `TestForkRunReturnsTheDocumentStateError` (`fork_document_shape_test.go:15`, go/ast) | `c17-discard` `:54`; `c17-order` `:57` |

Staged trees per item: Q-TT `d0c55d0d1`, DR `607e38ea6`, R3-4 `7f0fc1fd0`, R3-5 `6bb06ed4b`, DZ/DL/C20 `782f3748f`,
C17 `8f4b32441`. DL-1 and the C20 cells are stable at `-count=10` (`i5_x10.log`, 50/50).

**Q-TT question.** (i) Agent retrieval, fork mode on and a dataset without a profile: covered by
`TestAgentPlainSetTakesTheUpstreamPath` (`agent/tool/retrieval_fork_served_test.go:107`), with the mode unset (=
`Enabled()` true). (ii) The same case through `InitializeRetrievalServices`: no cell. The adapter is the same
`NLPRetrievalAdapter` (`bootstrap/retrieval.go:48-65`), so the dispatch is covered by (i).

**Impact checked (implementer).** `runForkDocument` ← `defaultRunDocumentTask:1516` only. That is reached only through
the func field `runDocumentTask` (`:271`, called `:1064`; 16 test files replace it). The new error's only writer is
`markFailed` via `runTask`. Read-only subjects: `removeDroppedChunks`, `finalizeStoppingTask`,
`recoverStoppingTasks`, `sweepForkStoppingTasks`, `leaseForkRun`, `runTask` (14 callers) and `handleAndExecute`
(42 callers). Their callers were listed with codegraph plus an uncut grep.

## Gate (implementer)
- No tag, compile-only, `pkgs.txt` + `service/...` + `server/...` + `cmd/...` (`g1_notag.log`): 161 ok; only FAIL
  `cmd` with the known `fork_abstain_test.go:41:87`.
- `integration`/`manual`/`e2e` compile-only for the 3 packages: ok. `deepdoc/native` FAILs under
  integration/manual (gitignored fixtures, known).
- Unit `-v` (`g3_unit.log`): `ingestion/service`, `agent/tool`, `server/bootstrap` ok; `tools/buildguard` FAILs on the
  same 14 rows (`bg_before.txt` = `bg_after.txt`).

## Open risks (implementer)
- Unpinned: `leaseForkRun`'s `dao.DB == nil` return, and `finalizeStoppingTask`'s other-lease-error return.
- No own mutant: the DR-c warning count, and DZ-b's "once".
- DL-2 and Q-TT (i) run under an unset mode, not under `forkmodetest.On`.
- R3-5's counter keys on a method name: a rename drops the count to 0 and turns two tests red. The unstamped test
  would then still pass, but `r35-unstamped` is also red on its status assertion.
- `qtt-wf` (`refs[:0]`) survived, because `CheckCanvasDependencies` denies first; `qtt-wf2` is the red one.
- Not run: binary `--help` / `ld.lld` (no build this round), `go vet`.

## Lead check (2026-12-08)
- `git write-tree` = `8f4b32441`; `git diff --quiet` rc 0; only `?? .codegraph/`; `git diff --cached --stat
  f7dd760d8`: 9 files, +442/−23. Production diff read: only the C17 hunk.
- Unit re-run of `ingestion/service`, `agent/tool`, `server/bootstrap` (`r3b/lead_unit.log`): rc 0, all three `ok`.
- Lead mutant `lead-c20-pre` (`r3b/lead/mut/`): only the "lost lease before the run" cell goes red; the other three
  cells pass, so the cell is branch-specific.
- **Snapshot:** `refs/wp17/u3-l5r3b` = `47846d666` (tree `8f4b32441`, parents `72032afa8`, `43ee1ef65` = `v1.1.0`).

## Lead rulings (2026-12-08)
- **Q-TT, DR, R3-4, R3-5, DZ-a/b, DL ×2, C20, C17: accepted** as staged.
- **C17 consequence (record):** in ee, a version-write failure now fails a fork parse and the sweep purges it, as
  upstream fails a non-fork run at `ingestion_service.go:1607`. In CE it is unreachable.
- **DR nil-DB panic:** a finding, closed (no production reach in CE; see the pre-launch decision).
- **Implementer open risks: recorded, no further cells.**
  - The two unpinned returns are fail-closed error paths. Neither changed in this merge.
  - The unset mode is the fail-closed equivalent of On (`forkmode.go:40-44`).
  - Q-TT (ii) dispatch is the same adapter as (i). The `f1-c` API smoke at U3 end exercises the bootstrap wiring.
- **R3-5 stack-frame counter: accepted.** The SQL of the two locks is identical, and the alternative would be a
  production seam for a test.
- **Record for U14:** `doc_state_test.go` (tag file) carries three lab cells and `forkmodetest.Off`;
  `retrieval_batch_test.go` and `bootstrap/retrieval_test.go` (tag files) carry `forkmodetest.Off`.
