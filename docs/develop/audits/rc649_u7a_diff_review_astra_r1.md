# RC-649 U7a diff review, astra round 1

Reviewer: codex gpt-6-astra (profile: default; Codex 0.177.4, read-only, exit 0), plus an independent in-model trace that checked each claim against the code.
Scope: `/home/jo/rf/ragflow_go-u7`, `git diff ce24ad0e3f..6964d5ac25` (6964d5ac25, 12 files). Source review only: no build, tests or containers were run.

## Overall verdict: ACCEPT

There are no defects. One Low forward note for U7b-U7d (F1) and one optional fixture tightening (F2).

## Findings

### F1: a missing-row EnqueueTx keeps a PK gap lock until the caller's tx ends (forward note, Low)
- UNIT: U7a seam, `mysqlScheduler.EnqueueTx` (consumed by U7b-U7d)
- VERDICT: PLAUSIBLE. This is standard InnoDB REPEATABLE-READ behaviour and was not probed on lab MySQL.
- REASON: when `EnqueueTx` misses the row, `SELECT ... FOR UPDATE` on the `dataset_id` PRIMARY KEY takes a gap lock. This happens with `OnlyIfScheduled` (no-op) and also on the error path if the caller does not roll back at once. The lock is held until the caller's transaction ends. An `EnsureScheduled` (autocommit INSERT) or a `publishEntry`/`WithDatasetLock` `FirstOrCreate` for any dataset id that falls into that gap waits until then. If the caller transaction is long, that wait can end in 1205. There is no inversion, so no deadlock cycle. No caller exists in U7a.
- EVIDENCE: `internal/ingestion/knowledge_compile/scheduler.go:417` (FOR UPDATE First on the PK, then return noAfter with OnlyIfScheduled); `scheduler.go:448-457` (EnsureScheduled INSERT ... ON CONFLICT DO NOTHING).
- SCOPE: no U7a change needed. U7b-U7d briefs: keep transactions that call `EnqueueTx(OnlyIfScheduled)` short. Call `EnsureScheduled` before opening the caller tx and never inside it: it uses `s.db`, a different connection, so calling it inside a tx that holds the same row would self-block until 1205.

### F2: the O4 final-state check is looser; negative positions are still pinned (Low, optional)
- UNIT: U7a tests, `TestRC649O4FoldPositionsBelowZeroOnMySQL`
- VERDICT: CONFIRMED (traced by hand; Codex reached the same numbers on its own)
- REASON: the first claim's fold (P=10, m=3) maps inflight 5,9,10 to **-3**,1,2. That claim then orders those entries (del1 first is asserted) and deletes them with `IN (-3,1,2)`, and later exact-batch assertions would catch a leftover negative row. Signed insert, negative ORDER BY and negative IN-delete therefore stay pinned on MySQL. Only the final stored backlog no longer goes below zero (its minimum is now 0). The test name and the `> 0` fixture message overstate what the final state shows.
- EVIDENCE: `kc/rc649_order_mysql_integration_test.go:52-53` (seed inflight {5,9,10}, backlog {3,4}); `:76-99`. Trace: counter 4 → n1=5 → cancel fold (last 3, head 3) gives 0..2 → claim all → n2=6 → cancel fold (last 6, head 6) gives 0..5 → n3=7, final min 0.
- SCOPE (optional): one test file. Seed the backlog at `{1: "b1/doc_completed", 2: "b2/doc_completed"}` instead of `{3,4}` and restore `rows[0].QueuePosition >= 0` as the fixture rejection. Trace: first fold gives -5,-1,0. After the n1 cancel the backlog is -2..3, n2=4, and the final cancel fold gives -2..3. Final minimum -2, and the expected order is unchanged.

## Answers

- Q1 Allocator: yes. `appendLocked` (`scheduler.go:281-297`) assigns counter+1..counter+n from the row read FOR UPDATE in the same tx and saves the advanced counter. The locking read returns the latest committed row whatever the RR snapshot. Every whole-row kc `Save` follows a FOR UPDATE read in the same tx: `scheduler.go:297, 547, 584, 675, 771, 811, 847, 885`, `restore_lease.go:133`. None saves a row value read before an append in the same tx. Column-wise `Updates`/`Update` (`restore_lease.go:163, 204, 218`, `scheduler.go:708, 895`) do not name the counter. The backlog writers are `appendLocked`, the fold (below the head, `scheduler.go:~326`) and the offline legacy split (`internal/dao/knowledge_compile_queue_migration.go`, which runs before `migrateQueueCounter`). None bypasses the counter.
- Q2 Lock order: there is no inversion. Every queue writer (publishEntry, EnqueueTx, claimRow, CancelInflight, BeginRestoreLease, WithDatasetLock users) takes the kc row first. `EnsureScheduled` on an existing row (MySQL `ON DUPLICATE KEY UPDATE pk=pk`) waits behind a holder of that row but creates no reverse dependency. The backlog index is non-unique and the counter allocator does no locking read on the backlog, which matches the P7d probe. The missing-row gap lock is F1. The deferred notify is safe: `notify` (`scheduler.go:965`) never uses ctx (`PublishKnowledgeCompile(subject, payload)`), and the closure does not touch tx.
- Q3 Migration: the correlated subquery reads only `knowledge_compile_docs_backlog` and correlates to the target, so MySQL 1093 does not apply. The aggregate CASE is valid on MySQL and SQLite. The empty, zero-only and negative-only cases all give a floor of 0 (NULL>0 is false). `WHERE last_queue_position < target` makes the update idempotent and it never lowers a counter. `requireQueueCounter` uses the same floor, so an interrupted backfill blocks start. With the app stopped during `--migrate` and no runtime writer that bypasses the counter, there is no window where the counter is behind. The entity tag `int64 not null;default:0` and the raw `bigint NOT NULL DEFAULT 0` agree.
- Q4: see F2. Negative-position behaviour is not unpinned. The optional fixture change is listed there.
- Q5: fine. An empty list has nothing to persist or re-arm, so skipping the missing-row rule loses no event, and the U7b-U7d design does not rely on an error for an empty list.

## Impact checked
CodeGraph is initialized in the worktree. Codex used the codegraph CLI (`explore`, `callers`) and Serena (references for `WithDatasetRewriteLock`), with grep for literals. The in-model pass used grep/read for the Save/Updates and backlog-writer literal sweeps.

| Symbol | Callers / writers / readers |
|---|---|
| appendLocked | publishEntry, mysqlScheduler.EnqueueTx, O9 fixture |
| appendInflightEntries | claimRow (inflight only, after the fold empties it) |
| applyEnqueueState | appendLocked, appendFakeEntries |
| foldInflightToHead | claimRow, CancelInflight, BeginRestoreLease |
| claimRow | Claim, TryClaim |
| publishEntry | Publish (and wrappers) |
| EnqueueTx / EnsureScheduled | package wrappers, SQL and fake implementations, tests; no cause-path caller |
| migrateQueueCounter / requireQueueCounter | MigrateForkSteps / ForkStepsReady, dao tests |
| WithDatasetLock | consumer write callbacks, rebuild clearing, rewrite-lock wrapper |

The whole-row kc writers and the backlog-position writers are listed under Q1.

## Side effect of the review
Codex's Serena activation created an untracked `/home/jo/rf/ragflow_go-u7/.serena/` (project.yml md5 cfe3994db2eb6347059e0aed064f2145). No tracked file changed (`git status --short`: `?? .codegraph/`, `?? .serena/`). Do not stage it.

## Lead verification and disposition (session 15e)
- F2 re-traced by hand against the test and `foldInflightToHead`. With seed {3,4}: the first fold gives -3, 1, 2, and the final minimum is 0. With seed {1,2} (`seedQueue` raises the counter to the seeded max): the first fold gives -5, -1, 0, and the final backlog runs from -2 to 5 (n2 at 4, n3 at 5). The expected order is unchanged. **Folded**: backlog seed {1,2}, fixture check back to `>= 0` with the "below zero" message. The guard bites: the old seed's final minimum of 0 fails it (the implementer's STOP).
  - The U7a commit was amended to `f7fd9ea5a7`.
  - `u7a_gate.sh go` → `ok step=scope+gofmt 11 files`.
  - `u7a_gate.sh it ki` → `ok step=it-ki`, with `--- PASS: TestRC649O4FoldPositionsBelowZeroOnMySQL` and 0 FAIL.
- F1 accepted as a constraint for U7b-U7d. Keep a transaction that calls `EnqueueTx(OnlyIfScheduled)` short; it holds a gap lock on a missing row. Call `EnsureScheduled` before the caller's transaction, never inside it: it uses `s.db` and self-blocks until 1205. Each U7b-U7d brief names this.
- Q5 accepted: an empty `entries` is a no-op.
- Lead re-gate on `f7fd9ea5a7`:
  - `u7a_gate.sh unit`: all 7 keys ok, cells PASS.
  - `it ai`: ok, P9m PASS.
  - `mutants`: 21/21 killed. No kill depends on O4.
- No round 2.
