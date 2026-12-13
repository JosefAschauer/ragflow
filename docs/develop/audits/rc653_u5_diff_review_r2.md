# RC-653 U5 review, round 2 (final): fix 292e78662a for r1 F1

Reviewer: agy gemini-4-neon-high (headless, read-only, default mode + allowlist; 2026-12-13), cross-checked in-model by the codex-code-reviewer agent (Claude) against the code. Tree unchanged after the run (`git status --short` before and after: only untracked `.codegraph/`, `.serena/`; the captured files differ only by a trailing newline).
Scope: `git -C /home/jo/rf/ragflow_go-rc649 diff 2edfe68419 292e78662a` (1 file, `internal/ingestion/knowledge_compile/rc653_u5_qdrant_integration_test.go`). Tier: regular.
Question: does 292e78662a close F1? (a) is the empty-queue assertion a valid proof the batch was acknowledged and did not fail; (b) does the seed batch put d's rows on Qdrant through the same consumer, so the status "0" cell proves a retraction; (c) any new nondeterminism or a way a cell can still pass on a wrong implementation.

## Impact checked

The CodeGraph runs below are Neon's. The agent spot-checked `codegraph callers processClaim` (11 callers, matches) and read `foldInflightToHead`, `Ack`, `SetError`, `ReleaseClaim` and every non-test inflight/backlog delete itself.

| Symbol | Tool | Callers / readers |
|---|---|---|
| `Consumer.processClaim` (consumer.go:287) | codegraph callers/impact/explore | `claimAndProcess` (199), `tryClaimAndProcess` (209), `rc653QdrantCell`, 8 tests in rc649_exit/fence/terminal_test.go |
| `Consumer.recordClaimFailure` (consumer.go:406) | codegraph callers | `processClaim` only (exitBatchError 394, exitAckFailed 398) |
| `mysqlScheduler.Ack` (scheduler.go:533) | codegraph callers | `processClaim` (353) in production; 6 scheduler/rc649 tests |
| `mysqlScheduler.Claim` / `claimRow` (513 / 414) | codegraph callers/impact | `Claim`, `TryClaim`; `rc653QdrantCell` |
| `mysqlScheduler.SetError` (616) | codegraph callers | `recordClaimFailure`; 2 tests. Updates `error_msg` only |
| `mysqlScheduler.ReleaseClaim` (779) | codegraph callers | `releaseClaim` (272), 1 test. Decrements attempts, expires lease; queue untouched |
| `CancelInflight` / `foldInflightToHead` (694 / 261) | codegraph callers | `RebuildDataset`, `WithDatasetRewriteLock`, `BeginRestoreLease`, `claimRow`; fold moves inflight back to backlog (never deletes) |
| `assertSQLQueueCounts` (scheduler_sql_test.go:33) | codegraph callers | 6 scheduler tests + `rc653QdrantCell` |
| `rc653QdrantCell` | codegraph impact | `TestRC653S8_StatusEventsReconcileOnQdrant` only |

## Findings

UNIT: (a) empty-queue assertion. VERDICT: PASS. REASON: `claimRow` moves the claimed backlog rows to inflight in the claim transaction. The only path that deletes inflight rows without re-inserting them in the backlog is a committed `Ack`, and `Ack` rolls back with `ErrAckIncomplete` if any inflight row remains. Non-test code deletes inflight rows only in `Ack` (scheduler.go:553) and in `foldInflightToHead` (scheduler.go:286), which first copies them back to the backlog head (270-285). The only non-test backlog delete is the claim move (482). Every non-ack exit of `processClaim` (batch error -> `recordClaimFailure` -> `SetError`; ack failure; shutdown -> `ReleaseClaim`; lost heartbeat; superseded) leaves the inflight rows in place. So backlog 0 / inflight 0 after `processClaim` proves `processBatch` returned nil and `Ack` committed. EVIDENCE: scheduler.go:478-484 (claim move), 533-604 (Ack), 616-632 (SetError), 779-802 (ReleaseClaim); consumer.go:350-401. SCOPE: none.

UNIT: (b) seed proves the retraction in the status "0" cell. VERDICT: PASS. REASON: `run("seed", EventTypeCompleted)` publishes `doc_completed` with the `structure` variant through the same `sched`/`c`. That event is not a status event, so it takes the `EventTypeCompleted` arm, loads `fakeReader`'s product and merges it through `env.writer()` onto qdrant-go (writes with `wait=true`). The cell then asserts d's row is present before it sets status "0" and runs the toggle batch. An absence after an acknowledged toggle batch is therefore a real retraction. Lead mutant `qd-status0-no-retract` is killed only by this cell, which agrees. F1 is closed. EVIDENCE: rc653_u5_qdrant_integration_test.go:68-95; consumer.go:814-850; mutants.tsv line 20. SCOPE: none.

UNIT: F2, status "1" Qdrant cell lost its discrimination (regression introduced by 292e78662a). VERDICT: DEFECT, Medium, VERIFIED (test-only). REASON: Before the fix the status "1" cell started from an empty store (document created at `finalStatus`, no seed; `git show 2edfe68419:...:40`), so "present" proved the toggle batch merged d on Qdrant (absent -> present). The fix runs the seed unconditionally, so the status "1" cell now goes present -> present. Suppose the status-"1" winner is dropped (consumer.go:824 not appended), or its enable-path write (`Variants: nil`) fails to write on Qdrant without an error. The toggle batch then hits the empty-batch early return (consumer.go:875-878) and acks, the queue assertion passes, and the seed's leftover row satisfies `present == true`. The cell passes on that wrong implementation. Mitigation that keeps this Medium, not High: the classification half is pinned at unit level. S13 `TestRC653S13_EnabledWinnerRoutesAllProducts` (rc653_u5_test.go:380-387) requires `h.merged("d")` for an enabled winner, so dropping line 824 would fail it. This was established by reading the code; no mutant for it was run. The gap is the Qdrant S8 pin's own coverage of the enable path. `qd-classify-by-event` is still killed by both cells, because a doc_disabled-last classifier retracts the seeded row. EVIDENCE: rc653_u5_qdrant_integration_test.go:88-95 (unconditional seed), 98-102 (status "1" assertion); consumer.go:823-831, 875-878. SCOPE: rc653_u5_qdrant_integration_test.go only. Fix: for the status "1" cell, assert d is absent before the toggle batch, which in practice means seeding only when `finalStatus == "0"`. A fresh store per run is guaranteed: `rc644Setup` fails if the store exists (rc644_qdrant_integration_test.go:88-94) and the tenant is run-scoped. Making the precondition an assertion keeps it from silently going vacuous. Add a mutant that drops the status-"1" winner (dual of `qd-status0-no-retract`) and confirm the status "1" cell kills it.

UNIT: (c) nondeterminism. VERDICT: PASS. REASON: Qdrant upserts and deletes on this path use `wait=true`, so the post-batch `env.entities()` read is read-after-write consistent. The seed and the toggle run sequentially on one consumer with no goroutines added by the diff. Each cell gets its own fresh store (rc644_qdrant_integration_test.go:88-94). EVIDENCE: internal/engine/qdrant/chunkstore.go:393, chunkstore_update.go:45, docengine.go:760, 921 (all four read). SCOPE: none.

Pre-existing note (outside this diff, not a finding; SUSPECTED, raised by Neon): `newSQLTestScheduler` (scheduler_sql_test.go:17) opens SQLite `:memory:` without `SetMaxOpenConns(1)`. A second pooled connection (for example the heartbeat `TouchClaim`, which first fires after 20 s, consumer.go:121/309, running during a batch longer than that) would see an empty database. This is latent only (there is no evidence of it on the S8 run). It is a candidate for the bug register if it ever flakes. It was not introduced by 292e78662a.

## Verdict

REQUEST CHANGES (test-only, F2). F1 is closed. The empty-queue assertion is a sound ack proof. The fix made the status "1" cell vacuous on Qdrant, and a one-line conditional seed plus one mutant restores it. Round 2 is the cap: the operator decides between a test-only fix commit (no re-review needed beyond the mutant run) and merging with F2 recorded as a gap. F2 is a regression of this fix, not pre-existing.

## Lead resolution (2026-12-13, session 13c)

- F2 fixed in `c2f5e2a90c` (test-only, as scoped): only the status "0" cell seeds; the status "1" cell asserts no row
  of d before the toggles (fixture check) and so proves a merge. The first cut of the fix did not compile (closure
  shadowed the named return); amended before any run counted.
- Evidence at `c2f5e2a90c` (fixed gate): `u5_gate.sh qdrant` S8 1/1 PASS; `mutants` 21/21 KILLED. New mirror mutant
  `qd-status1-no-merge` (status "1" winner not appended to completed) is killed by the status "1" cell only;
  `qd-status0-no-retract` by the status "0" cell only.
- Not re-reviewed (round cap). Remaining risk: the F2 fix itself is unreviewed; it is test-only and mutant-proven.
- Pre-existing note (SQLite `:memory:` pool in `newSQLTestScheduler`): latent, no flake seen; register only if it flakes.
