# RC-649 U7a implementer brief (lead, 2026-12-15, session 15c): the transactional enqueue seam and the position counter

The work builds unit **U7a** of `audits/rc649_u7_enumeration_20261215.md` §4: design B1 of `audits/rc649_u7_design_20261214.md`
(r2, final; Sol r1 and Neon r2). **The design is the specification. This brief adds the hard facts, the placement
choices the design leaves open, the cells and the commands.** U7a adds the seam and the counter. No cause path calls
`EnqueueTx` or `EnsureScheduled` yet; U7b-U7d do.

The work runs under the scripted-steps workflow. Run the fixed command list in order. Each gate command prints `ok`
lines or one `STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then open only
the log it names.

**Challenge the brief.** Say so under "Brief challenges" in two cases: a hard fact below does not match the code, or a
prescribed assertion would still let a plausible wrong implementation pass. Fix it if the fix stays inside SCOPE;
otherwise stop and report it. An empty section is a valid answer.

**Code lookup rules.**
- CodeGraph first: `codegraph explore/node/callers/impact`, run in the worktree, which is indexed.
- Serena `find_referencing_symbols` for callbacks and method values. **Implementation step 1:** run it on `Publisher`
  (`kc/scheduler.go`) and on `SetScheduler`, and list every implementer and installer in the report. The lead's list
  is in the hard facts; a difference is a brief challenge.
- Grep and Read for literals.

## Hard facts (verified by the lead this session at `6d086f9bc5`; `internal/` unchanged since `d4249544de`)

- **Worktree.** `/home/jo/rf/ragflow_go-u7`, branch `rc649/u7`, at `ce24ad0e3f`: `6d086f9bc5` plus the lead's test-only
  RC-762 fix, which makes the dao integration tier build. It is CodeGraph-indexed, anchors 36/36
  (`scripted_steps_20261212/u7a_anchors.txt`). It is not bind-mounted anywhere. U7a ends at **one commit** on
  `rc649/u7`. The lead merges; U7a is not deployed alone. `kc/` below is `internal/ingestion/knowledge_compile/`.
- **Publisher seam** (`kc/event.go`):
  - `defaultPublisher` and `defaultClaimer` are set only by `SetScheduler` (`:98-101`).
  - The package helpers (`PublishCompleted` etc.) return nil when no publisher is installed.
  - `failedRetrier` (`:157-176`) is the precedent for a role asserted on the installed publisher. Its miss is an
    error naming `%T`.
- **Publisher implementers** (lead grep, 2026-12-15):
  - Production: `*mysqlScheduler`. Its installers are `InitializePublisher` (`cmd/ragflow_server.go:616`, every
    server mode) and `Provision` (`kc/service.go:158`), both through `newScheduler`.
  - Test support: `*FakeScheduler` (`kc/scheduler.go:951`).
  - Test fakes: `x5Publisher`, `failingPublisher` and `rc653Publisher` embed `FakeScheduler` and override `Publish`.
    `rc649Publisher` and `dirtyWikiReconcilePublisher` implement `Publish` only.
  - **U7a does not touch any of these fakes.** Once `FakeScheduler` gains `EnqueueTx`, the three embedding fakes
    inherit it and their `Publish` override is bypassed. That matters only when a cause path calls `EnqueueTx`, which
    happens in U7b and U7c, and their briefs handle it (enumeration §3). Report the inheritance; do not change those
    files.
- **Scheduler** (`kc/scheduler.go`):
  - `appendQueueEntries(tx, table, datasetID, entries)` (`:237-251`) allocates `COALESCE(MAX(queue_position),0) + i + 1`
    with a plain read (`:243`). It has two callers: `publishEntry` (`:340`, backlog) and `claimRow` (`:478`,
    inflight).
  - `foldInflightToHead` (`:261-293`) moves inflight below the backlog head. Its comment (`:257`) names
    `appendQueueEntries` allocating `MAX + 1`; update the comment.
  - `publishEntry` (`:313-373`):
    - It returns nil when `s.db == nil`.
    - Its transaction: `FirstOrCreate` with `FOR UPDATE`, the append, then the state switch. A failed row re-arms only
      when `rearmsFailed(type)` (`:73-80`), setting state pending and `claim_attempts` 0. A row not running becomes
      pending.
    - Then `Save`, then the "published backlog entry" Info log, then `s.notify(ctx, datasetID)` with its error ignored.
  - `notify` (`:880-892`) is a no-op when `s.mq == nil`.
  - `claimRow` deletes the claimed backlog by `queue_position IN` (`:481`). A duplicate position split by the claim
    limit therefore loses the unclaimed entry (design B1, F2). That is why P7c exists.
  - `FakeScheduler.publishEntry` (`:987-1015`) mirrors the state switch, appends to `r.backlog` and pushes a notify
    into `notifyCh`.
- **Backlog writers outside tests** (lead grep): `publishEntry` (append) and `foldInflightToHead` (positions below
  the head). Nothing else inserts backlog rows. Every whole-row `Save` of the kc row follows a `FOR UPDATE` read in
  the same transaction (design A3 writer list), so none writes back a stale counter.
- **Migration** (`internal/dao`):
  - `MigrateForkSteps` (`fork_steps.go:19-35`) runs `migrateClaimAttempts` at `:26`.
  - `ForkStepsReady` (`:42-55`) runs the `require…` list at `:43`. A sentinel listed in the `errors.Is` clause at
    `:45-46` is logged as "Lab migrate step pending" and answers `(false, nil)`. Any other error is returned.
    `migration.forkStepsReady` (`runner.go:68`) refuses a server start on `!ready`.
  - Precedent: `knowledge_compile_claim_attempts_migration.go` (`requireClaimAttempts` `:22`, `migrateClaimAttempts`
    `:35`). Both return nil when the kc table is absent. ALTER errors pass through `isDuplicateColumnErr`.
  - Its MySQL pin is `TestRC649T23ClaimAttemptsMigrationOnMySQL`
    (`knowledge_compile_claim_attempts_mysql_integration_test.go:15`), with `openLayoutMySQL` and `migrateHandle`.
  - The queue migration (`migrateKnowledgeCompileQueues`, called from `database.go:794` in the baseline) runs
    **before** `migrateForkSteps` (`runner.go:85-88`). So the backfill sees the migrated backlog.
- **Entity**: `entity.KnowledgeCompileDataset` (`entity/knowledge_compile_doc.go:40`), with `ClaimAttempts` at `:62`.
  - `error_msg` and `progress_msg` are `TEXT NOT NULL` with **no default**. An insert must set them; a GORM `Create`
    of the struct does.
  - The table is Go-only: no `vision_sidecar` model.
  - No test pins the kc DDL except the claim-attempts MySQL test. `migration_integration_test.go:298` creates a legacy
    kc table by raw DDL for the queue migration only.
- **sqlite test handle.** `newSQLTestScheduler` (`kc/scheduler_sql_test.go:15`) opens `:memory:` without
  `SetMaxOpenConns(1)`. While a transaction holds the pool's connection, a read on `db` opens a second connection,
  which is a fresh, empty database. Unit cells therefore read through `db` only after their transaction ends. A cell
  that needs both at once uses a named shared-cache DSN, as `rc649_exit_test.go:136` does.
- **Lab MySQL facts** (design probe 2026-12-14): `REPEATABLE-READ`, `innodb_lock_wait_timeout` 50, deadlock detection
  on.
- **P7d probe (lead, 2026-12-15, lab MySQL scratch tables, dropped afterwards;
  `scripted_steps_20261212/u7a_p7d_probe.sh`).** Two sessions, datasets A and B. Each session locks its own kc row `FOR UPDATE`, then
  appends one backlog row. The second session runs with `innodb_lock_wait_timeout=3` while the first stays open.
  - **Counter allocator** (no locking read on the backlog): the second session commits at once, in both orders (A
    then B, B then A).
  - **Locking-MAX allocator** (`SELECT MAX … FOR UPDATE` on the empty backlog range): the second session gets
    **ERROR 1205**, in both orders.
  - So P7d is deterministic without goroutine races: A enqueues and stays open; B's enqueue must commit before A
    commits.
- **Fixtures that seed the backlog directly and then append through a real scheduler** (explorer sweep, 2026-12-15,
  every package that installs a scheduler; `audits/rc649_u7a_seed_sweep_20261215.md`):
  - `TestRC649O3FoldKeepsOrderAgainstLowerBacklog` (`rc649_order_test.go:367`, sqlite). It survives the counter
    because its first claim empties the backlog.
  - `TestRC649O4FoldPositionsBelowZeroOnMySQL` (`rc649_order_mysql_integration_test.go:49`). It **goes red**, as the
    lead walked through:
    1. `seedExpiredLease` leaves the counter at 0; the backlog is seeded at 3 and 4.
    2. After the first claim of 3, `publish("n1")` gets position 1, ahead of b1 and b2.
  - Both use the package-local helpers `seedQueue` (`:310`) and `seedOrdered` (`:346`). No test outside `kc/` seeds the
    backlog directly.
  - `TestRC649O9PublishDuringTheClaimWindowOnMySQL` calls `appendQueueEntries(holder, backlog, …)` directly (`:157`)
    under the held row lock.

## Prescribed change (design B1, with the placement choices)

1. **Entity.** Add `LastQueuePosition int64` with
   `gorm:"column:last_queue_position;not null;default:0" json:"last_queue_position"`, after `ClaimAttempts`, with a
   comment.
2. **`kc/event.go`.**
   - `EnqueueOptions{OnlyIfScheduled, NoRearm bool}` and
     `EnqueueTx(tx *gorm.DB, tenantID, datasetID string, entries []BacklogEntry, opts EnqueueOptions) (after func(), err error)`,
     as written in design B1.
   - The unexported role:
     ```go
     type txEnqueuer interface {
         EnqueueTx(tx *gorm.DB, tenantID, datasetID string, entries []BacklogEntry, opts EnqueueOptions) (func(), error)
         EnsureScheduled(ctx context.Context, tenantID, datasetID string) error
     }
     ```
   - The package function `EnsureScheduled(ctx, tenantID, datasetID) error` follows the same three branches as
     `EnqueueTx`:
     - no publisher installed → nil (for `EnqueueTx`: a no-op `after`, nil);
     - a publisher without the role → an error naming `%T`, like `RetryFailed`;
     - otherwise → the role's method.
   - **`after` is never nil** on any return path, including errors (R2-6).
3. **`mysqlScheduler`.**
   - **`appendLocked(tx, row *entity.KnowledgeCompileDataset, entries []BacklogEntry, rearm bool) error`** is the one
     backlog allocator.
     - It numbers the entries `row.LastQueuePosition + 1 … + n` in order and inserts them into the backlog.
     - State switch, the same as today's for every entry:
       - a failed row is re-armed (pending, `claim_attempts` 0) only when `rearm` is set **and** some entry's type
         re-arms;
       - a failed row that is not re-armed **stays failed** (with `NoRearm`, or with no re-arming type);
       - any other row that is not running becomes pending. This is today's `switch` (`scheduler.go:344-357`)
         unchanged: the failed case comes first (Terra r1 F1).
     - It sets `row.TenantID` when empty, sets `row.LastQueuePosition += n`, and calls `tx.Save(row)`.
     - **It never reads `MAX(queue_position)` of the backlog, plain or locking, and never takes the larger of counter
       and MAX.** The counter is the only source; the migration and the fixtures keep it at or above every backlog
       position. A `max(counter, MAX)` guard would hide a broken invariant: P7c and the mutants would still pass.
   - `publishEntry` keeps its `FirstOrCreate … FOR UPDATE` and calls `appendLocked(tx, &row, []BacklogEntry{entry}, true)`.
     The log and notify after the commit are unchanged.
   - **Narrow `appendQueueEntries` to the inflight table** by signature: `appendInflightEntries(tx, datasetID, entries)`.
     The backlog call at O9 `:157` then fails to compile, which forces the re-map below. The claim path keeps today's
     MAX allocation for inflight: its transaction starts with the row lock, and the fold has emptied inflight first.
   - **`EnqueueTx`** (method) runs on `tx`, never on `s.db`.
     - It reads the row `FOR UPDATE` with `First` on `tx`.
     - Missing row with `OnlyIfScheduled`: a no-op `after`, nil, no row created.
     - Missing row without it: an error wrapping a sentinel `errDatasetNotScheduled` (unexported), no row created,
       **never `FirstOrCreate`**.
     - Otherwise it calls `appendLocked(tx, &row, entries, !opts.NoRearm)`.
     - The returned `after` writes the "published backlog entry" log, one line per entry, and then calls `s.notify`
       once, on `tx.Statement.Context`. Its error is ignored, as today. **Nothing notifies before `after` runs.**
   - **`EnsureScheduled`** (method): one autocommit
     `s.db.WithContext(ctx).Clauses(clause.OnConflict{Columns: []clause.Column{{Name: "dataset_id"}}, DoNothing: true}).Create(&row)`
     of `{DatasetID, TenantID}`.
     - An existing row is not changed: no state, counter, tenant or claim field is written.
     - `s.db == nil` → nil.
4. **`FakeScheduler`.**
   - `EnqueueTx` ignores `tx`. It applies the same missing-row rule (`OnlyIfScheduled` → no-op; otherwise an error),
     appends the entries to `r.backlog` with the same state switch and `rearm`, and returns an `after` that pushes the
     notify.
   - `EnsureScheduled` creates the `fakeRow` when it is missing and leaves an existing one unchanged.
   - Share the state switch with `publishEntry` rather than copying it.
5. **Migration** (new file `dao/knowledge_compile_queue_counter_migration.go`; called from `MigrateForkSteps` right
   after `migrateClaimAttempts`; its check joins the `ForkStepsReady` list and its sentinels join the `errors.Is`
   clause).
   - `migrateQueueCounter`:
     1. Kc table absent → nil.
     2. Column absent → `ALTER TABLE knowledge_compile_docs ADD COLUMN last_queue_position bigint NOT NULL DEFAULT 0`
        (duplicate-column tolerated, as the precedent).
     3. **Always**, when the backlog table exists, run one idempotent statement that raises the counter to
        `max(COALESCE(MAX(backlog.queue_position), 0), 0)` per dataset wherever it is lower. It never lowers a counter.
   - `requireQueueCounter`:
     - kc table absent → nil;
     - column absent → `errQueueCounterMissing`;
     - any row with `last_queue_position < 0` → `errQueueCounterBehind`. This holds whether or not the backlog
       table exists (design `:210`; Terra r1 F5);
     - backlog table present and any row with `last_queue_position < max(COALESCE(MAX(backlog.queue_position), 0), 0)`
       → `errQueueCounterBehind`.
     - The backfill also raises a negative counter to 0 when the backlog table is absent.
   - **Both statements are single, dialect-neutral SQL**: a correlated subquery with `CASE WHEN … > 0 THEN … ELSE 0
     END`. Do not use `GREATEST`, which does not exist in SQLite, or an `UPDATE … JOIN`. The same text runs in the
     sqlite cells (P9a-e) and the MySQL cell (P9m); otherwise the sqlite pins test a sibling of what the lab runs. The
     UPDATE reads only the backlog in its subquery, so MySQL's error 1093 does not apply.
6. **Re-maps** (the only edits to existing tests):
   - `seedQueue` and `seedOrdered` (`rc649_order_test.go`): after seeding **backlog** rows, raise the row's
     `last_queue_position` to the largest seeded backlog position when the row exists, as the migration does. This
     fixes O4 and keeps O3.
     - `seedExpiredLease` runs before them in every user; check this in each user and name any exception.
     - Inflight seeding does not touch the counter.
   - O9 `:157`: replace the direct backlog append with `appendLocked(holder, &row, …, false)` on the row the holder
     already locked. The assertion (`[del1, comp1]`) is unchanged.
   - Any other existing test that goes red → STOP. It is a re-map the lead has not seen, not a production change.

## Cells (one pin per cell; test names `TestRC649U7a<cell>_<Words>`; new files `rc649_u7a_*_test.go`)

The input shapes of the seam against its code paths. Unit cells use `newSQLTestScheduler` (sqlite `:memory:`)
installed with `SetScheduler` and restored in `t.Cleanup`, unless the row says otherwise. Integration files start with
`//go:build integration` and are named `rc649_u7a_*_integration_test.go`.

| Cell | Key | Input | Expected | Label |
|---|---|---|---|---|
| A1 | ku | no publisher installed (`SetScheduler(nil)`): `EnqueueTx` inside a sqlite tx, and `EnsureScheduled` | `after` non-nil, nil error, no backlog row, no kc row | GUARD |
| P10 | ku | a publish-only fake installed (a local type with `Publish` only). (i) `EnqueueTx` inside a `db.Transaction` whose closure first inserts a cause row (any small table the test migrates), then returns `EnqueueTx`'s error. (ii) `EnsureScheduled` | (i) an error naming the fake's type; the cause row is absent after the transaction (rolled back); (ii) an error | NEW |
| A2 | ku | `OnlyIfScheduled`, no kc row | no kc row created, no backlog row, `after` non-nil, nil error | NEW |
| A3 | ku | no `OnlyIfScheduled`, no kc row | error (`errors.Is` the sentinel), no kc row created, no backlog row | NEW |
| A4 | ku | (i) a row seeded with counter 5, empty backlog: `EnqueueTx` with 3 entries (d1, d2, d3) → commit; then `Publish` d4. (ii) `Publish`, `EnqueueTx`, `Publish` on a fresh row | (i) positions 6, 7, 8 in entry order, counter 8; d4 at 9, counter 9. (ii) positions strictly increasing and contiguous from 1, in call order. (iii) the stored rows of (i) keep each entry's `EventType`, `Variants` and `TaskTypes` (non-empty, different per entry), compared field by field, not through `pairs()` (Terra r1 F4) | NEW |
| A5 | ku | failed row (`state` failed, `claim_attempts` 3): (i) `doc_deleted` with `NoRearm`; (ii) `doc_deleted` without; (iii) `doc_completed` without | (i) stays failed, attempts 3; (ii) pending, attempts 0; (iii) stays failed, attempts 3 | NEW |
| A6 | ku | a recording `engine.MessageQueue` fake on the scheduler (only `PublishKnowledgeCompile` needs to record; the other methods may panic). (i) `EnqueueTx` in a tx, commit, then `after()`. (ii) `EnqueueTx` in a tx that rolls back | (i) no notify recorded before `after()`, exactly one after it; (ii) no backlog row and the counter unchanged (re-read from the DB) | NEW |
| A7 | ku | `FakeScheduler`: `EnqueueTx` with `OnlyIfScheduled` before and after `EnsureScheduled`, then without it on a missing dataset | before: `PublishedCount` 0; after: the entries recorded in order and `after()` pushes one notify (`SubscribeNotify` channel or `notifyCh`); missing without the option: error. Plus a failed fake row (state set in the test): `doc_deleted` with `NoRearm` stays failed; without it, pending (Terra r1 R2) | NEW |
| A8 | ku | `EnsureScheduled` on sqlite: (i) a missing row; (ii) an existing row with state failed, counter 7, attempts 2, tenant t1, called with tenant t2; (iii) twice in a row | (i) row with the tenant, counter 0, state `idle`; (ii) row unchanged in every column; (iii) no error | NEW |
| P7c | ki | MySQL (`openOrderMySQL`-shaped throwaway database; real `newScheduler` installed). Seed: `Publish` d0 (position 1). Tx T: begin and a plain read of the backlog (opens T's read view). On `db`: `Publish` d1, committed. In T: `EnqueueTx` d2, commit, `after()`. Then claims with `claimBatchSize = 1`, acking each | distinct positions 1, 2, 3; the three claims return d0, d1, d2 in that order; nothing lost | NEW |
| P7d | ki | MySQL; rows for datasets A and B created through **`EnsureScheduled`** (called twice for A: idempotent on MySQL). Tx A: `EnqueueTx` A, kept open. Tx B (another connection, `SET SESSION innodb_lock_wait_timeout = 3` on it): `EnqueueTx` B, commit. Then A commits | B commits while A is open (no 1205, no 1213); both backlog rows present at position 1 of their dataset. Then the same with B first and A second | NEW |
| P9a | au | sqlite: kc table created **without** the column (raw DDL or AutoMigrate then drop), backlog rows for ds1 (max 4) and ds2 (max 9) | `MigrateForkSteps`-level step (call `migrateQueueCounter` or `MigrateForkSteps` on a sqlite db that has the other steps' tables, whichever the precedent allows; name it): column added, counters 4 and 9 | NEW |
| P9b | au | sqlite: column present at 0 over the same backlog (the AutoMigrate-first or interrupted-backfill shape), step run twice | counters 4 and 9 after each run | NEW |
| P9c | au | sqlite: ds3 with only negative backlog positions and counter 0; ds4 with counter -2 and no backlog; **ds6 with counter -5 over a backlog max of -1** (Terra r1 F3: without ds6 the no-clamp mutant survives); ds7 with counter -3 and the backlog table dropped, through `requireQueueCounter` before the step | ds3, ds4, ds6 counters 0 after the step; ds7: the check refuses before the step, and after it the counter is 0 | NEW |
| P9d | au | sqlite: (i) column absent; (ii) column present, ds1 counter 0 under a backlog max of 4; each through **`ForkStepsReady`**. If the other checks cannot pass on sqlite, call the list's checks through one exported seam or test `requireQueueCounter` plus the `errors.Is` clause separately: name the choice | `(false, nil)` in both; after the step, the counter check passes | NEW |
| P9e | au | sqlite: ds5 counter 12 over a backlog max of 7 | stays 12 | NEW |
| P9m | ai | MySQL, `openLayoutMySQL` + fresh migrate (as T23): seed backlog rows for two datasets, drop the column, `ForkStepsReady` false; `MigrateForkSteps` twice; DDL line converged to `` `last_queue_position` bigint NOT NULL DEFAULT '0' ``; counters = MAX per dataset; `ForkStepsReady` true. Then set one counter below its MAX: `ForkStepsReady` false | as written | NEW |

**Deferred (pinned by a later unit, by design B7):**
- the cause rollback through a real member path: T2, D4a and P2;
- `OnlyIfScheduled` on the status and delete paths: T3 and D7;
- `NoRearm` on the `D, C` pair: P8d;
- the embedding fakes' bypass: the U7b and U7c re-maps.

The cited tests that must stay green are in the gate's `CITED`: O3, O4 and O9 (the re-maps) and T23.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-u7`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/u7a-evidence`, `G="bash $S/u7a_gate.sh"`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT ce24ad0e3f $S/u7a_anchors.txt`; then Serena `find_referencing_symbols` on `Publisher` and `SetScheduler` (report the list) | no `DONE` line |
| 2 | Write the entity field, the types, the role and stub methods (`EnqueueTx` returning a no-op `after` and nil; `EnsureScheduled` nil; migration step and check as no-ops), then every cell. Run `$G unit ku`, `$G unit au`, `$G it ki` and `$G it ai`: expect RED on the cells except A1. Copy the FAIL lines | an existing test fails: fix (three cycles at most), then stop |
| 3 | The production change and the two re-maps; then `$G go`, `$G unit` (all seven keys), `$G it` | any STOP: fix, rerun 3 |
| 4 | Commit, staged by name: "fix(kc): RC-649 U7a a transactional enqueue seam and a backlog position counter". The body names the counter migration (`--migrate` needed at deploy), the inflight-only `appendInflightEntries`, and the O4/O9 re-maps. Trailers below | the worktree is not clean after the commit |
| 5 | Write the mutants (table below; `git -C $WT diff > $EV/mutants/<id>.patch; git -C $WT checkout -- .`). `$G mutants` | SURVIVED or PARTIAL: strengthen the pin, amend, rerun 3-5 |
| 6 | Report | none |

Every commit ends with these trailers:

```
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3
```

**Stop rule.**
- Make at most three fix-and-rerun cycles on one step. Then stop and report in the fixed shape: UNIT, VERDICT, REASON,
  EVIDENCE (log lines), SCOPE.
- Never edit the gate script.
- Never merge or push.
- Never touch the main checkout, the production containers, the lab app containers or `localhost:6333`.
- `$G mutants` needs a clean HEAD. Amending the U7a commit is allowed.
- The mutants subcommand runs `git clean -fq -- internal` after each patch, so every pin file must be committed first.

## Mutants (ids are the gate's `MUT_CELLS`; each must make every listed cell fail)

| id | Mutation |
|---|---|
| `ku-u7a-nopub-error` | no publisher installed → `EnqueueTx` returns an error |
| `ku-u7a-role-miss-as-nopub` | a publisher without the role → no-op `after`, nil |
| `ku-u7a-onlyif-creates-row` | `OnlyIfScheduled` path uses `FirstOrCreate` |
| `ku-u7a-missing-row-created` | without `OnlyIfScheduled`, a missing row is created instead of an error |
| `ku-u7a-counter-not-stored` | `appendLocked` assigns positions but does not store the new counter |
| `ku-u7a-position-offbyone` | positions start at `last` instead of `last + 1` |
| `ku-u7a-norearm-ignored` / `ku-u7a-rearm-any-type` | `rearm` ignored (always true) / a failed row re-armed by any type when `rearm` is set |
| `ku-u7a-notify-before-commit` / `ku-u7a-rollback-keeps-counter` | `s.notify` called inside `EnqueueTx` / the counter written on `s.db` instead of `tx` (on the pooled sqlite `:memory:` handle that write fails with "no such table", so A6 kills it through the error rather than through the rollback assertion; on MySQL it would wait on its own row lock; recorded, Terra r1 R1) |
| `ku-u7a-fake-no-record` | `FakeScheduler.EnqueueTx` records nothing |
| `ku-u7a-ensure-overwrites` | `EnsureScheduled` as an upsert that updates the tenant and state |
| `ki-u7a-plain-max` | `appendLocked` allocates from a plain `MAX(queue_position)` (today's allocator) |
| `ki-u7a-locking-max` | `appendLocked` allocates from `MAX(queue_position) … FOR UPDATE` |
| `au-u7a-gated-on-absence` | the backfill runs only when the column was just added |
| `au-u7a-no-clamp` | the clamp at 0 removed (counter set to the negative MAX) |
| `au-u7a-negative-needs-backlog` | the `< 0` refusal and the raise to 0 run only when the backlog table exists |
| `au-u7a-column-only-check` | the start check tests the column only |
| `au-u7a-not-in-errors-is` | `errQueueCounterBehind` missing from the `errors.Is` clause |
| `au-u7a-lowers-counter` | the backfill sets the counter to the clamped MAX unconditionally (no `WHERE … <`) |
| `ai-u7a-no-column-add` | the `ALTER TABLE … ADD COLUMN` removed |

## Scope

The gate's `ALLOW` list (`u7a_gate.sh`): `kc/event.go`, `kc/scheduler.go`, `kc/rc649_u7a_*_test.go`, the two order
test files (re-maps only), the entity file, `dao/fork_steps.go`, `dao/knowledge_compile_queue_counter_migration.go`
and `dao/rc649_u7a_*_test.go`. One more file must change (`AGENTS.md:103`; Terra r1 F2): add the counter step to
`docs/administrator/upgrade_and_migration/database_change_log.md`, in the fork-steps paragraph (next to
`migrateClaimAttempts`, `:65`) and as a "Version overview" row (as `:86`). The gate's scope check skips `docs/`. Every
other file stays unchanged; a needed change elsewhere is a design change: stop
and report it. The regression keys (`mu`, `su`, `tu`, `dsu`, `du`) run whole packages that install a real or fake
scheduler or call the start check. A red test there is a STOP, not a fix.

## Report

- Fixed shape per failure.
- Otherwise:
  - the commit id;
  - the Serena list of step 1;
  - the RED lines of step 2;
  - the gate's `ok` lines of step 3, verbatim;
  - the mutant table;
  - the P9a/P9d placement choices;
  - "Brief challenges";
  - trial numbers: tool calls, wall time, pins and cells, mutants, STOPs.

## Dry run

Lead dry run, 2026-12-15, `CHECK_NAMES=0`. Logs are under `$EV/`.
- `go`: touched none.
- `unit`: ku (O3 cited, PASS), au, mu, su, tu, dsu and du are whole-package ok, with no known failure. RC-740's
  `TestForkDocumentConfigHasOneCreator` passes on base, so the gate's `KNOWN_FAIL` is empty.
- `it ki`: whole-package ok, 45 SKIP (pre-existing). O4 and O9 (cited) PASS.
- `it ai`:
  - On `6d086f9bc5` it **did not build**: `ptr redeclared` between `rc736_fork_vision_generation_test.go:57` and
    `vastbase_meta_integration_test.go:36`. That is **RC-762**, our regression from RC-736 U2.
  - The lead fixed it test-only (`ce24ad0e3f`).
  - Rerun on `ce24ad0e3f`: `it ai` whole-package ok, 24 SKIP, T23 PASS; `unit au` whole-package ok.

## Review record

Terra r1 (`audits/rc649_u7a_brief_review_terra_r1.md`), SHIP WITH CHANGES. Codex gpt-6.1-terra high, through the
`codex-code-reviewer` agent. The lead verified every finding against the code before folding it:
- F1: the state-switch wording.
- F2: the change-log edit (`AGENTS.md:103`, precedent `database_change_log.md:65,86`).
- F3: the ds6 cell.
- F4: the payload round trip in A4.
- F5: the negative-counter refusal independent of the backlog table, with the ds7 cell.
- R1: recorded at the mutant.
- R2: the fake re-arm case in A7.

Q5's placement choices were confirmed. The reviewer's CodeGraph could not open the worktree index from the Codex
sandbox, so it used the main index, whose `internal/` is identical apart from the test-only RC-762 fix.
