# RC-787 U4 register record: review r1 (docs diff `1686e28ce4..0adf39715d`)

Reviewer: codex gpt-6.1-terra (profile: default; regular tier per the invoker's memory rule), partial run (it did
not finish the citation inventory); completed and verified in-model. Read-only; tree unchanged by Codex.

## Impact checked

CodeGraph indexes HEAD only; the cited code is on unmerged commits, so every read is `git show <commit>:<path>`.

- Q1 citations: `user_delete.go` :326, :1014, :1186, :1189, :1240 at `12b7d425a4`; :850-858, :1146 at `1597ecc188`;
  `knowledge_compile/event.go` :128-136 at `12b7d425a4`; `engine/compile_store.go` :17-27; `admin/handler.go`
  :336-350 (unchanged base..U3); `admin/service.go` :324-330 at U3; `dataset/crud.go` :60-72, :608-616, :818-835 at U2;
  `engine/nats/nats.go` :340-358; `scheduler.go` :480-548 at U1 and U2; `ingestion_service.go` :630-700, :1100-1145,
  :1184-1214, :1230-1384, :1384-1477 at U1; `ingestion_task_service.go` :730-882 at U1. `ingestion_service.go`,
  `scheduler.go`, `nats.go`, `ingestion_task_service.go` are byte-identical U1..U3 (`git diff --stat` empty).
- Q2 RC-803: callers of the completion hook (`runTask` -> `completeTask` -> `completeOrSettle` ->
  `MarkCompleted`/`transitionTx` and `MarkCompletedIfGeneration`), settlement (`settleMessage`, `safeGetTerminal`,
  `ackOrNack`), redelivery entry (`handleAndExecute`, `TransitionTaskToRunning`), producers of compile variants
  (`pipeline_executor.go:574`, `fork_document.go:318-323`).
- Q3: plan.md §4 rows S10, S10e (~406-411), N5 (~242-245), R3-1 (~327-333).
- Q4: tally table register :483-492.

## Findings

### F1
- UNIT: RC-803 entry (register ~14955-14988) and its 17n summary line
- VERDICT: FIX (Medium)
- REASON: The record states the effect for every late ingestion completion on a deleted dataset; the code reaches it
  only for unstamped tasks (not a fork run) that staged compile variants, i.e. the `PipelineExecutor` result
  (`pipeline_executor.go:574`).
  - A task with no compile variants gets no hook (`runTask` :1116-1118 at `12b7d425a4`) and completes normally.
  - A fork run is stamped (`fork_document.go:323`) and completes through `MarkCompletedIfGeneration`, which reads
    the knowledgebase row before the hook and returns `ErrVisionGenerationChanged` when it is gone
    (`ingestion_task_service.go:842-843`); `completeOrSettle` makes it permanent (:1307-1308), `runTask` calls
    `failVisionGenerationChanged` (:1132-1133), which marks FAILED (:1194) and the message is acked. Only a lost
    fork run lease (:1187-1189) returns false there.
  - So the worst case "up to 16 pipeline runs" and "Before U1 the completion committed and left an orphan kc row"
    hold only for unstamped tasks with staged compile variants.
- EVIDENCE: `git show 12b7d425a4:internal/service/ingestion_task_service.go | sed -n 815,868p`;
  `git show 12b7d425a4:internal/ingestion/service/ingestion_service.go | sed -n 1114,1139p;1184,1199p;1296,1318p`.
- SCOPE: RC-803 title, mechanism and effect lines; the 17n summary/ledger wording may add "unstamped (non-fork-run)
  task with staged compile variants". No class change needed (narrower reach).

### F2
- UNIT: RC-803 "Per route: Dataset delete" and "Reach" line
- VERDICT: NOTE (Low)
- REASON: On the dataset route RC-803's hook-error path is not reached. U2 deletes the task rows in the same row
  transaction as the knowledgebase row (`crud.go:824-835` at `4f0e056e2a`). A completion after the commit fails at
  `MarkCompleted`'s first `GetTask` (`ingestion_task_service.go:743`, not found, retried 3x; a row that vanishes
  between that read and the CAS ends in the CAS miss -> `settleToTerminal` not found), before the hook, which runs
  only after a won CAS (`transitionTx` :777-781), not on `errDatasetNotScheduled`; `safeGetTerminal` returns ok=false and the in-memory false nacks; the next delivery acks
  at `handleAndExecute` :660-665. The "at most one redelivery" outcome is right, but it is the pre-existing
  missing-task path, so "The dataset route is bounded to one redelivery" under Reach reads as RC-803 reach that does
  not exist.
- EVIDENCE: as cited; `git show 4f0e056e2a:internal/service/dataset/crud.go | sed -n 818,835p`.
- SCOPE: rephrase the dataset-route bullet as "not reached (task row gone first); one pre-existing nack".

### F3
- UNIT: RC-697 line update (register ~12817)
- VERDICT: FIX (Low)
- REASON: `event.go:130-132` misses the cited `return nil`. In `internal/ingestion/knowledge_compile/event.go` at
  `12b7d425a4`, line 132 is `if defaultPublisher == nil || len(variants) == 0 {` and line 133 is `return nil`
  (plan R6 cites `:132`). Codex finding, verified.
- EVIDENCE: `git show 12b7d425a4:internal/ingestion/knowledge_compile/event.go | nl -ba | sed -n 128,136p`.
- SCOPE: change to `event.go:132-133`.

### F4
- UNIT: RC-803 dataset-route bullet
- VERDICT: FIX (Low, precision)
- REASON: "`stopDatasetIngestionTasks` runs first (`crud.go:613`)" is conditional: `if forkProfile == nil`
  (`crud.go:612` at U2); a fork-profile dataset has no stop phase and relies on the run-lease guard. The conclusion
  (task rows deleted in the row transaction) holds for both. Codex finding, verified.
- EVIDENCE: `git show 4f0e056e2a:internal/service/dataset/crud.go | sed -n 608,616p`.
- SCOPE: add "for a non-fork dataset" or cite `:612-616`.

### F5
- UNIT: RC-777 R8, RC-751 R10, RC-697/RC-715, RC-792 R2 line citations
- VERDICT: NOTE (Low, optional)
- REASON: Each is correct at the commit it names (`12b7d425a4`), but the user-route fix that these residuals ride on
  is U3, where the lines shift: :326 -> :423, :1014 -> :1111, :1186 -> :1283, :1189 -> :1286, :1240 -> :1345. RC-751's
  update header names `rc787/u3@1597ecc188` while its line correction is at U1, which is labelled but easy to misread.
- EVIDENCE: `git show 1597ecc188:internal/service/user_delete.go | grep -nF` on each statement.
- SCOPE: optionally add the U3 line in parentheses.

Killed: Codex "Medium: at most one redelivery assumes the missing-task Ack succeeds". A failed Ack is a generic
transport event that applies to every ack in the system; not a defect of this record.

## Verified clean

- Q1, all other citations correct at the named commit: `scheduler.go:518-548` (EnsureScheduled), `:492`
  (errDatasetNotScheduled); `ingestion_service.go:1122-1126`, `:1279`, `:1250-1257` (3 tries), `:1135-1139`, `:1384`,
  `:1437-1440`, `:1464-1476`, `:660-665`; `nats.go:354` (MaxDeliver 16; 16 total deliveries = 16 runs is consistent);
  `user_delete.go:1146`, `:850-858` at U3; `:1014`, `:1186`, `:1189`, `:1240`, `:326` at U1; `compile_store.go:19-27`
  (non-qdrant returns the raw engine); `handler.go:346` (CodeServerError, unchanged base..U3); `service.go:328` at U3;
  `crud.go:66-72` at U2 (`deleteDatasetErrorCode`, the three refusals -> CodeConflict). "Lines identical at
  `12b7d425a4` and `4f0e056e2a`" holds (and at U3).
- Q2: a hook error inside `transitionTx` rolls back the CAS, so the task stays RUNNING; `completeOrSettle` returns it
  as non-terminal, `backoff.Retry` tries 3 times, `runTask` returns false, `safeGetTerminal` reads RUNNING, nack. On
  the user route, a RUNNING task is re-entered on redelivery (`TransitionTaskToRunning` returns RUNNING as is) and
  re-run up to MaxDeliver, subject to F1's precondition: at `1597ecc188` `handleAndExecute` :708-786 validates the
  run identity (`ReloadAndValidateRunIdentity`, `ingestion_task_service.go:1031-1056`; a missing pipeline log is
  `pipeline_log_not_found` -> FAILED + ack, :712-716), claims the task, `PrepareValidatedRun`, then
  `executeTaskWithHeartbeat`. "At most one redelivery" for the dataset route is correct
  (F2 for attribution).
- Q3: accurate. S10: "409 (dataset) / the refusal (user)"; S10e: "busy lease on the dataset route -> CodeConflict",
  user column "—". The admin 500 is a plan residual, not a U3 defect.
- Q4: consistent. 172+3+9+176+117+2+2 = 481; one new C (provisional) record, no class moves in this diff.
- RC-792 "no `PipelineOperationLog` reference in `crud.go`": 0 matches at `4f0e056e2a`.
- RC-751 G4u wording matches `u3_impl_report.md:89-93` (3 attempts, 1205, before the kc check). R12 matches plan
  R3-8. The R10 line correction (commit_id :1186, file_id :1189) is right; plan R10's `:1189` for commit_id is the
  stale one.

## Tests touched

None (docs-only diff).

## Verdict

SHIP WITH FIXES: F1 (scope precondition on RC-803) before the record is relied on for the merge decision; F2-F4 are
wording/citation fixes; F5 optional.
