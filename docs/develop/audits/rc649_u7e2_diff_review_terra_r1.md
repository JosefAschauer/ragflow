# RC-649 U7e2 diff review, Terra r1 (2026-12-15)

Scope: `git -C /home/jo/rf/ragflow_go-u7 show 9200dab107` (base b96c53e068), one new test file
`internal/service/document/rc649_u7e2_user_delete_race_mysql_integration_test.go`.
Reviewer: codex gpt-6.1-terra (effort high), verified by the codex-code-reviewer agent.

Status: FINAL. Codex verdict REWORK (2 Medium); after verification both are Low, agent verdict APPROVE.

## Agent pre-read (while Codex runs)

- mysqltest.Open (internal/dao/mysqltest/mysqltest.go:27) is a fresh gorm.Open per test with closeOnCleanup, so the
  pause and recorder callbacks live on this test's *gorm.DB only; other tests of the package do not see them.
- Cleanup order is LIFO: the goroutine-wait cleanup (test :201-213) runs before the storage factory, publisher and
  dao.DB restores and before the db close. Publisher restore is the D10m shape (rc649_u7d_delete_mysql_integration_test.go:36-38).
- AwaitLockWait (mysqltest.go:97) is bounded at 20 s and returns false on done; a false or wrong-wait outcome
  fails the cell (t.Errorf at test :239 / :295), never passes it.

## Codex output (gpt-6.1-terra, high, profile default, exit 0; raw /tmp/claude-1000/s/055301482125/scratchpad/codex.out)

Impact checked (codegraph CLI, in the worktree): DeleteTx <- admin.Service.DeleteUser; deleteDocumentFull <-
DeleteDocument, deleteDocuments; MarkCompletedIfGeneration <- completeOrSettle; SetStorage/SetScheduler globals
saved and restored; callbacks on the per-test DB. No production symbol changed.

## Findings (verified by the agent; file lines are the test file's, not the patch's)

F1. UNIT: both cells, item (iv) result bound. VERDICT: deviation from the brief, Low (Codex: Medium). REASON: the
result loop (:245-254) starts a new 60 s timer per receive, so M may return up to ~120 s after the release while the
brief says within 60 s. No plausible wrong implementation passes because of it: a lock wait long enough to matter
ends in 1205, which the recorder fails (SUSPECTED for the lab's innodb_lock_wait_timeout value, not read here).
EVIDENCE: test :245-254; brief :125. SCOPE: one deadline (`deadline := time.After(60*time.Second)`) before the loop.

F2. UNIT: failure-path cleanup. VERDICT: Low, precedent-shaped (Codex: Medium). REASON: the cleanup (:201-213) waits
60 s for the goroutines, then gives up without cancelling the actors' context.Background(); if an actor is still
blocked in MySQL past that, the later cleanups restore dao.DB/storage/publisher and close the DB under it, and a
pause reached afterwards would t.Logf after the test ended (a panic that aborts the package run). Only reachable
after the cell has already failed, and bounded in practice by InnoDB's lock wait timeout. Same shape as the D10m
precedent the brief names (rc649_u7d_delete_mysql_integration_test.go:58-61). EVIDENCE: test :196, :201-213, :149-158.
SCOPE: optional: a cancellable context for both actors, cancelled in the cleanup before the wait. Codex's "probe
queries have no deadline" part is dropped: performance_schema reads do not take row locks.

## Verified clean
- Q1: (i) missed P-A/P-B fail by name (:215-231, t.Fatal on the test goroutine); (ii) the wait check needs a waiting
  knowledgebase RECORD lock in the cell's mode and that waiter holding a GRANTED record X on document/ingestion_task
  (:275-298); (iii) :261-263; (iv) P7bd: non-nil, !IsLockConflict, text (:335-339); P7bc: errors.Is on the plain
  sentinel ErrVisionGenerationChanged (ingestion_task_service.go:796), so a lock conflict cannot satisfy it; (v) the
  recorder fails on any 1213/1205 on any statement (:267-269); no path in user_delete.go, document_crud.go or
  ingestion_task_service.go bypasses GORM callbacks (no ConnPool/.DB()/ExecContext), so DeleteTx's
  RetryLockConflicts (lock_conflict.go:49) cannot hide one; (vi) :312-327, :341-343, :367-374.
- Q2: P-B only on the Delete processor with table knowledge_compile_docs and marker+tx (:166-170, :174); P-A
  marker+tx on Query; recorder on create/update/delete/query/row/raw with no marker filter (:173-180). Every wait is
  bounded (pauses 60 s, P-A/P-B 60 s, AwaitLockWait 20 s, results 60 s per receive, cleanup 60 s). Callbacks live on a
  per-test gorm.Open closed at cleanup (mysqltest.go:27); LIFO cleanup joins the goroutines before restoring globals;
  no t.Parallel in internal/service/document.
- Q3: the t.Errorf deviation (:239, :295) is sound; nothing clears a failure, so a wait-check miss cannot pass. The
  remaining t.Fatal calls in u7e2WaitCheck run on the test goroutine.
- Codex left both trees unchanged; .serena/project.yml md5 unchanged in both.

## Verdict
APPROVE (F1 is a one-line optional tighten to match the brief literally; F2 optional).

## Lead fold (session 15m)
Both findings verified against the test file and folded into the amended U7e2 commit `3890c2615b` (was `9200dab107`):
- F1: one `resultsDeadline := time.After(60 * time.Second)` before the result loop, so both results must arrive within 60 s of the release.
- F2: `actorCtx, cancelActors := context.WithCancel(context.Background())`; DeleteTx's context derives from it, `start` takes the context and both cells pass it to M6 / M1; the cleanup calls `release()` then `cancelActors()` before waiting.
Gate on `3890c2615b`: `ok step=scope+gofmt 1 files`; `ok step=it-di whole package ok (tag integration, mysql runner), cells PASS: P7bd P7bc, 3 SKIP` (0 recorder lines); `di-u7e2-kc-delete-early KILLED (failing: P7bc P7bd ; 1213 recorded)`, `ok step=mutants 1/1 killed by every listed cell`.
