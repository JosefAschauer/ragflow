# RC-649 U7e1 diff review, Terra round 1

Range: f7fd9ea5a7..a319e65117 in /home/jo/rf/ragflow_go-u7 (c0d2d99842 RC-763, a319e65117 U7e1).
Reviewer: codex gpt-6.1-terra, reasoning high (profile: default, binary 0.177.4). The codex-code-reviewer agent checked
the findings against the code. Codex left the worktree clean (only the untracked .codegraph/ and .serena/ remain). No
tests and no gate were run.

## Impact checked
- deleteDatabaseRows: CodeGraph (Codex). Its one production caller is DeleteTx (user_delete.go:194), inside
  RetryLockConflicts. Tests also call it directly. removeIDs is a closure, so the agent read it (user_delete.go:976-990):
  chunks of 1000, in list order.
- locktest.Record: grep. 14 qualified calls in 11 files, plus 2 unqualified calls in locktest_test.go. With the new pin
  that is 13 pre-existing calls in 10 files. The lead's "11 sites" undercounts because fork_apply_parser_config_test.go
  has 3 calls and connector_lockorder_test.go has 2. Every file is in a gated package: service, service/document,
  service/dataset, dao and locktest.
- mysqltest.AwaitLockWait: CodeGraph (Codex). Neither RC-763 pin calls it (see N1).
- kc holders, read by the agent:
  - publishEntry (scheduler.go:370-388): kc FOR UPDATE/FirstOrCreate, then the backlog insert.
  - EnqueueTx (:412-431): kc FOR UPDATE, then appendLocked. Its only production caller is the package wrapper
    event.go:225.
  - claimRow (:499-...): kc FOR UPDATE, then foldInflightToHead (:308-336: plain reads, INSERT..SELECT inflight to
    backlog, then the inflight delete, all for its own dataset), then appendInflightEntries (:240-254).
  - Ack (:618-...): kc FOR UPDATE, then the inflight delete.
  - WithDatasetLock (:473-488): kc FOR UPDATE/FirstOrCreate, then fn. Callers: consumer.go:444 and :506, and
    restore_state.go:58 and :63.
  - The closures and the restore lease were not re-traced by the agent. The agent relied on the design A4 table
    (rc649_u7_design_20261214.md:115-125). By that table the closures S1-S11 take no locking read or write of a ranked
    table or a queue table, the restore lease locks only the kc row, and RC-751 (file_commit_item, cross-connection) is
    the recorded pre-existing cycle.

## Findings
F1. Severity: Medium. VERDICT: PLAUSIBLE. This is a coverage gap in the pins, not a defect in the current code.
- UNIT: U7e1 pins, cell E5 (internal/service/rc649_u7e1_user_delete_test.go:293-340).
- REASON: on the member path, E5 pins only two things: the kc delete comes after the user write, and the row counts.
  - (a) (Codex) The kc -> backlog -> inflight order of the tail is pinned exactly only for the owner (E1, :190-219).
  - (b) (agent addition) The sort of a member union with more than one id is not pinned: E5 seeds only ["mine-kb"].
  - A tail that branches on owner passes every cell if its member branch deletes the queue rows before kc, or does not
    sort. The su-u7e1-queue-owner-only mutant already uses that branching shape.
- EVIDENCE: today one tail serves both paths (user_delete.go:1405-1417), so the current behaviour is right. The failure
  for (a) is a 1213 deadlock between the user delete and a publisher:
  - the publisher holds the kc row (scheduler.go:379) and waits for an insert intention into the deleter's backlog gap;
  - the deleter holds that gap and waits for the same kc row.
- SCOPE: rc649_u7e1_user_delete_test.go only.
  - E5 asserts the exact tail after the last user write, as E1 does.
  - E5 seeds two member datasets whose datasetIDs order is unsorted.
  - Optional mutants: member-queue-before-kc and member-unsorted.
  - The brief's E5 cell prescribed exactly what was built, so the brief carries the gap.

## Notes (no defect)
- N1. Hard-fact correction. The brief says user_delete_mysql_integration_test.go polls through
  mysqltest.AwaitLockWait. It does not.
  - TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL polls with its own loop (:146-158): 200 x 50 ms, on
    performance_schema with OBJECT_SCHEMA = schema, and no processlist fallback.
  - The gap pin does not poll.
  - A missing grant, or a wait the query cannot see, fails the test loudly (t.Fatal, or "never waited"). Neither case
    can pass silently.
- Q1. No loss of strength found.
  - The poll uses db's pool. mysqltest.Open sets no MaxOpenConns, so the poll cannot take a connection the race needs.
  - The delete pauses in a callback, which is not a lock wait.
  - Neither test calls t.Parallel. The one-package-at-a-time rule (-p 1) comes from mysqltest.Open's doc comment
    (mysqltest.go:24-26); the runner was not checked. Under it, the only wait in the per-run database is the run
    request's.
  - The pin's outcome checks do not depend on which wait met the rendezvous: no 1213, the run gets
    ErrRecordNotFound, and the delete succeeds.
  - The gap pin deletes members whose datasets were created by "owner". Their compile union is empty, so U7e1 adds no
    statement to it.
- Q2. No new cycle found (static).
  - The tail is the last statement group on both paths: the users delete (:1392), then kc, backlog and inflight
    (:1405-1417), then return. DeleteTx runs nothing else inside the transaction (:194-196).
  - The owner read (:1013) is a plain consistent read.
  - The deleter takes X locks only on rows of compileIDs, plus gap-only locks on the next record. Gap-only requests
    never wait.
  - Every holder of another dataset's queue rows took that dataset's kc row first. Its inserts into the deleter's gaps
    wait on the deleter, but the deleter waits on nothing that holder has. That holds for publishEntry's backlog insert
    and for claimRow's fold and inflight insert.
  - A holder of a compileIDs dataset's kc row makes the deleter wait at the kc delete, before the deleter takes any
    queue lock. Such a holder takes no ranked row or user row after the kc row.
  - Rank 7: no gated package records knowledge_compile_docs before a ranked table. The agent relies on the reported
    gate result for this and did not re-run it.

## Verdict
REWORK (small, test-only): F1. The production change, the rank entry, RC-763, the re-map, the X8 comment and L18 are
clean.
