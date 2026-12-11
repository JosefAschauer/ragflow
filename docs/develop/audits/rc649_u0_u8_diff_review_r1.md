# RC-649 U0 + U8 diff review, round 1 (2026-12-11)

Reviewer: codex gpt-6.2-sol (profile: default), TIER regular; every finding re-verified against the code by the reviewing agent.
Scope: `git -C /home/jo/rf/ragflow_go-rc649 diff def92a9830..8cbcbbd398` (593be807c6 U0, 8cbcbbd398 U8).
Design: `rc649_fix_design_20261211.md` §2.0 (102-129), §2.8 (580-608). Tests not run (docker + build lock); judged from code.

Process note: during the review the worktree changed under it. `internal/ingestion/knowledge_compile/scheduler.go` gained an uncommitted `ErrAckIncomplete` block (U2 work, mtime 16:07Z) and `.serena/` appeared (16:03Z). Neither came from this review (Codex ran `-s read-only`). Codex's scheduler.go line numbers are +5 from the committed file. The reviewed hunks are unaffected. Before staging anything, check `.serena/project.yml` (md5 rule).

## Impact checked

- `mysqlScheduler.publishEntry` (codegraph callers/impact, worktree index): callers are `Publish` and `publish`; `publish` has no callers. `FakeScheduler.publishEntry` is unchanged.
- `mysqlScheduler.notify` (codegraph callers): `publishEntry` is the only caller.
- `Publisher.Publish` (grep `.Publish(`): the four helpers at `event.go:118/131/140/150`, and `consumer.go:456` (`RebuildDataset`, no in-tree caller). Neither grep nor Codex found a method-value use.
- Helper callers (codegraph callers): `PublishCompleted` <- `wiring:452`, `ingestion_service.go:1675`; `PublishDeleted` <- `document_crud.go:655`, `user_delete.go:301`, `document_parse.go:529`; `PublishEnabled`/`PublishDisabled` <- `knowledge_compile_status.go:49-51`. These match the caller table in design §2.8.
- Writers of the global publisher/claimer (grep): `SetScheduler`/`InitializePublisher` at `cmd/ragflow_server.go:616` and `service.go:126/162`, plus tests. The only reader of `DefaultClaimer()` is `internal/ingestion/service/ingestion_service.go:571`; no docsvc file reads it.

## Findings

### F1
- UNIT: U8 / N1b
- VERDICT: MINOR (Codex rated it MAJOR; downgraded, see REASON)
- REASON: The cleanup restores the publisher only. `SetScheduler(nil)` does not reset `defaultClaimer`, and `SetScheduler(previous)` with a nil `previous` does not either. After N1b, `defaultClaimer` still points at the test scheduler, whose sqlite pool cleanup has closed. It is inert in this binary: no docsvc file reads `DefaultClaimer()`. A later docsvc test that does would get a closed-DB claimer.
- EVIDENCE: `internal/service/document/rc649_notify_test.go:55-58`; `internal/ingestion/knowledge_compile/event.go:95-100`.
- SCOPE: test only. Save and restore `DefaultClaimer()` as well (that needs a setter, or a cleanup `SetScheduler` of a value that also restores the claimer), or record the residue in a comment.

### F2
- UNIT: U0 / P0 harness
- VERDICT: MINOR
- REASON: Neither standard runner sets both env pairs. `docker/go-lab-mysql-it.sh:67-70` exports `FORKQUERY_*` but not `U7IT_*`. `docker/go-lab-qdrant-it.sh` sets `U7IT_RUN` but not `FORKQUERY_*`. The P0 run needs both, and a missing pair `t.Skip`s (`rc644_qdrant_integration_test.go:53-54`, `mysqltest.go:30-31`), which prints `ok`. The green-after-U2 (P0a) and green-after-U1+U2 (P0c) evidence can therefore be a silent skip. The two-service invocation the implementer used is recorded nowhere in the diff or the design.
- EVIDENCE: `internal/ingestion/knowledge_compile/rc649_p0_integration_test.go:35-39` (the header names the env, not the command); the runner scripts above.
- SCOPE: docs/test header. Record the exact command. In U1/U2 DONE, require `-v` output showing `--- PASS` (not `SKIP`) for P0a and P0c.

### F3
- UNIT: U8 / `Publisher` contract comment
- VERDICT: MINOR
- REASON: "A nil error means the event is enqueued" is stated unconditionally, but nil is also returned when nothing is enqueued. That happens with a nil scheduler DB (`scheduler.go:255`), with no installed publisher (`event.go:115-117`, `:128-130`, `:137`, `:147`), and for an unscoped delete (`event.go:128`). U1's publish-first ordering rests on this sentence. Behaviour is unchanged from base (no publisher means no events), but the contract overstates it.
- EVIDENCE: `internal/ingestion/knowledge_compile/scheduler.go:100-101` (commit 8cbcbbd398), `:255-256`; `event.go:114-150`.
- SCOPE: comment wording only, e.g. "from a configured scheduler, nil means enqueued". U1 should not treat a helper's nil as proof of enqueue.

### F4
- UNIT: U8 / N1c
- VERDICT: MINOR
- REASON: N1c asserts only that some error comes back. It does not assert `queue.calls == 0`, so a mutant that calls notify after a failed append and returns notify's error would still pass. M2 (swallowing the append error) is killed, as reported.
- EVIDENCE: `internal/ingestion/knowledge_compile/rc649_notify_test.go:75-77`.
- SCOPE: test only. Add `queue.calls != 0` -> fail, or `errors.Is`/message check for "publish backlog".

### F5
- UNIT: U8 / N1b
- VERDICT: MINOR
- REASON: The task-reset assertion discards the DAO error. `GetByDocumentID` returns `(nil, err)` on a query failure, so a DB error reads as "task reset".
- EVIDENCE: `internal/service/document/rc649_notify_test.go:84`; `internal/dao/ingestion_task.go:247-261`.
- SCOPE: test only. Fail on a non-nil error.

### Noted, not counted
- `rc644Setup` never closes its in-memory sqlite pool (Codex MINOR). The defect is in the pre-existing helper `rc644_qdrant_integration_test.go:62-70`, outside this diff. It is inert (in-memory, process-scoped). Not counted.

## Verified clean (agent read)

- P0a on base: `TryClaim` -> `findClaimableID` (backlog present, lease expired) -> `claimRow` moves only the backlog, giving `[d1/doc_completed]` (`scheduler.go:638-690`, `:344-404`). This is the design's named reason. On U2 the inflight fold yields `[deleted, completed]` (`defaultClaimBatch` 32), and no test edit is needed.
- P0b on base: `Ack([completed])` leaves the inflight delete, and the claim stays stamped (`scheduler.go:426-470`). `waitLease` -> `reclaimOne` -> replay; `DeleteDocLevelForDocs` filters on `doc_id` only (`writer.go:1340-1352`). On fixed code it is vacuous, as the design states.
- P0c: `prepareWikiContributionDiff` runs before the delete (`consumer.go` processBatch, before the `deleting` phase). The surviving hidden wiki row on fixed code therefore does not change `affectedKeys`, and (i) stays on the delete-only return. Nav `RemoveDoc` deletes only `type_kwd=nav_doc` rows (`datasetnav.go:1812-1842`). The fence is token-only (design §2.4), so the 1 s lease expiring mid-batch (the consumer heartbeat is 20 s) cannot fail Ack or the fence with no competing worker.
- Lease timing: `waitLease` uses the stored `claim_expires_at` (DATETIME(3), `parseTime`, UTC on both sides) plus 100 ms. Claim and find compare that stored value to a Go `now`. No flake source found.
- Cleanup: the Qdrant store is dropped (`rc644Setup` cleanup), and the qdrant runner sweeps leftover run-prefixed collections. Engine, nav service and forkmode are restored LIFO. `mysqltest.Open` drops all tables at open. The scheduler is not installed globally.
- U8: append failure still returns the wrapped error (`scheduler.go:291-293`). `notify` runs after the transaction commits, outside it. The transaction boundary and retry behaviour are unchanged. N1a and N1b guard their fixtures (`calls == 1`, one `doc_deleted` backlog row), so neither passes vacuously. N1b drives `InitializePublisher` -> `newScheduler` through `PublishDeleted`.

## Verdicts

- Q1 (U0): PASS. The three red results fail for the reasons the design names, not because of a fixture artefact. With correct U2, P0a goes green, and with U1+U2, P0c does, without test edits. P0b is base-only, as documented. No timing flake found. No leak in scope. F2 is the one gap: the run command is not recorded, and a skip looks like a pass.
- Q2 (U8): PASS. No caller in the §2.8 table relied on the notify error. `wiring:452` stops re-running a compile that is already enqueued, and the toggle, delete and pipeline-end paths lose a misleading Warn. The append-failure path is unchanged. Each of N1a, N1b and N1c bites. F1, F4 and F5 are pin-hardening points.
- Q3: PASS. No change to the transaction boundary or the retry behaviour. `notify` runs outside the transaction.

Counts: BLOCKER 0, MAJOR 0, MINOR 5. Overall: SHIP WITH FIXES (all test or comment hardening; none blocks U1).
