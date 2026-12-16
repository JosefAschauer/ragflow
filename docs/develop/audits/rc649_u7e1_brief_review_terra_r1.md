# RC-649 U7e1 implementer brief: review, round 1 (Terra)

Reviewer: codex gpt-6.1-terra, effort high (profile: default; tier regular, model and effort set by the invoker's brief)
Scope: docs/develop/audits/rc649_u7e1_implementer_brief.md, docs/develop/audits/scripted_steps_20261212/u7e1_gate.sh, at HEAD db8c50dcc7. Read-only: no build, test or container was run. After the Codex run, `git status --short` was unchanged and the `.serena/project.yml` md5 matched its value before the run.
Codex reported five findings. The agent checked each one against the code. It adjusted F4 and F5 and added the admin fixture to F1. It added F6 (the X8 sentence) and F7 (the lock-cycle analysis).

## Findings

### F1. BLOCKER, FIX (VERIFIED): LA breaks every existing user-delete fixture, and the gate allowlist forbids the fix
- REASON: none of the sqlite fixtures creates `knowledge_compile_docs_backlog` or `_inflight`. After LA, every `deleteDatabaseRows` run with a non-empty union issues `DELETE FROM knowledge_compile_docs_backlog …`. On those fixtures it fails with "no such table". The re-mapped cited test is one of those runs. So are the user-delete tests in `internal/service`, the admin route test (`adu`) and the MySQL integration test (`si`, which AutoMigrates the same list). The fix is to add `&entity.KnowledgeCompileBacklog{}` and `&entity.KnowledgeCompileInflight{}` to both table lists. Both files are outside `ALLOW`, so step 3 STOPs on scope or on the `unit`/`it` keys.
- EVIDENCE: `internal/service/user_delete_test.go:121-138` (`userDeletionTables`, kc table only, `:133`); it is used by 13 test files, including `user_delete_mysql_integration_test.go:75` (`db.AutoMigrate(userDeletionTables()...)`). `internal/admin/user_delete_test.go:55-69` has its own list (kc only at `:63`). Brief `:112-116`, gate `ALLOW` `:36-40`. The lead's rank-only probe predates LA, so it could not see this.
- SCOPE: the brief's hard facts and Scope, and the gate's `ALLOW`: add `internal/service/user_delete_test.go` and `internal/admin/user_delete_test.go`, limited to the two-entity table-list additions. Alternatively, drop LA from U7e1 (see Q2).

### F2. MAJOR, FIX (VERIFIED): E1 does not kill `su-u7e1-queue-before-kc`, and that placement passes every cell
- REASON: E1(i) requires only that a `user` write precedes the first kc write. E1(ii) constrains only the writes *after* the first kc write. Suppose the backlog and inflight deletes run between the `users` delete and the kc delete. Then (i) holds, and after the kc write nothing else follows, so (ii) holds. E2 to E5 check kc statements and final rows, so none of them notices either. The mutant SURVIVES, and the step-5 guard loops.
- EVIDENCE: brief `:157` (E1 text), `:210` (mutant row, cell E1).
- SCOPE: the E1 assertion in the brief: every write on `knowledge_compile_docs_backlog`/`_inflight` comes after the kc DELETE, and backlog comes before inflight. For example: the tail after the first `user` write is exactly `[kc DELETE, backlog DELETE, inflight DELETE]` by table.

### F3. MAJOR, FIX (VERIFIED): the LA pins miss the member path and the earlier dataset's inflight rows
- REASON: E5 (member) seeds no queue rows, so an implementation that runs the queue deletes only `if owner != ""` passes every cell. On a member delete it leaves the queue of `mine-kb` behind, which is the same hazard LA exists to remove. The owner seed has no inflight row for `aaa-old-kb`. A wrong implementation that deletes inflight only for `data.datasetIDs` (and backlog for the union) therefore passes E4.
- EVIDENCE: brief `:145-146` (seed), `:160` (E4), `:161` (E5).
- SCOPE: the cells only. In E5, seed backlog and inflight for `mine-kb` and `team-kb` and assert that `mine-kb`'s are gone and `team-kb`'s remain. In the owner seed, add an inflight row for `aaa-old-kb` and assert that it is gone in E4. Optionally add the two mutants (`su-u7e1-queue-owner-only`, `su-u7e1-inflight-datasetids-only`).

### F4. MINOR, FIX (VERIFIED): the gate does not run `internal/dao/locktest`'s own tests
- REASON: the package that U7e1 edits has its own tests (`TestRecorderGroupsByTransaction` `:38`, `TestRecorderFirstTouchesDropTheRetouch` `:75`). The `au` key runs `./internal/dao/`, which does not include subpackages. The brief's list of `locktest` users (`:52-56`) also omits the package itself. The risk is low, because a new rank entry is unlikely to break those tests, but the brief says the regression keys run every package that uses `locktest`, and they do not. (Codex rated this MAJOR; the agent rated it MINOR on that risk.)
- EVIDENCE: `internal/dao/locktest/locktest_test.go:38,75`; gate `PKGDIR` `:41-43`, `unit_run` `:99-101` (`./${PKGDIR[$key]}/`, no `...`).
- SCOPE: the gate. Add a key such as `ltu=internal/dao/locktest` to `PKGDIR`/`CELLS`/`CITED`, the `unit` key list and the `case`. Brief `:52-56`.

### F5. MINOR, NOTE (VERIFIED premise, SUSPECTED prevalence): LA's guarantee covers only the datasets this delete reaches
- REASON: the union is `data.datasetIDs` plus the owner's *existing* kc ids. An earlier user delete, before U7e1, removed kc rows and left their backlog. The resulting orphan queues are in neither set: the queue tables have no tenant column, so nothing can recover their ownership. A later publish for such a dataset still recreates a kc row over the old backlog. The comment sentence prescribed at `:115-116` ("a kc row recreated by a late publish then starts over an empty queue") is true only for the datasets of this delete. Dataset delete (service/dataset) keeps both the kc row and the queue, so it does not cause this case; only a pre-U7e1 user delete does. (Codex rated this MAJOR. The agent rated it MINOR because it concerns pre-existing data and the lab is a fresh deployment. Whether the lab DB holds such rows was not checked, because the review was read-only.)
- EVIDENCE: `user_delete.go:350-361`, `:1226`, `:1350`; `entity/knowledge_compile_doc.go:72-78` (the queue rows have no tenant or PK); the only kc deleters are `user_delete.go:1226,1350` (grep of non-test `internal/`).
- SCOPE: the comment wording, bounded to this delete's datasets. Existing orphans go to the bug register or to U7a's migration, not to U7e1.

### F6. MINOR, FIX (VERIFIED): the X8 replacement sentence drops the qualification on the view
- REASON: the pre-stage drops the compile store on the view only when `compileStoreOf(docEngine)` is a different handle (`!sameEngine`). That is the case on the lab's qdrant router, but not on a plain engine, where `docEngine.DropChunkStore` drops the `chunks_` collection directly. "which the pre-stage dropped on the view" is therefore true on the router only. The premise is otherwise correct: the old "(its missing chunks_ collection drops as success)" is stale on the router.
- EVIDENCE: `user_delete.go:259-273` (`if view := compileStoreOf(docEngine); !sameEngine(view, docEngine)`), `:53-68` (`compileStoreOf` and `sameEngine` doc), `:695-704`.
- SCOPE: brief `:117-120`. For example: "… its compile store, which the pre-stage already dropped (on the router through the compile view) and a write in flight may have recreated."

### F7. NOTE (SUSPECTED, static reasoning only): kc → backlog → inflight adds no lock cycle that this analysis can find, but nothing tests it
- REASON: every scheduler transaction (`publishEntry` `:313-340`, `claimRow` `:414-500`, `Ack` `:533-560`, and `foldInflightToHead`, which runs under the row lock) takes the kc row `FOR UPDATE` before touching either queue. For a dataset in the union, DeleteTx already holds the kc row, so the scheduler waits on it, never the other way round. For a dataset outside the union, the queue DELETEs by `dataset_id IN` take next-key locks on the matching index entries and a gap-only lock on the next entry. A gap-only request never waits, so DeleteTx does not wait on a scheduler's records. A scheduler insert may wait on DeleteTx's gap, but only in one direction. Two concurrent user deletes have disjoint unions and take only gap locks against each other's ranges. The cited `si` tests predate the queue writes and do not cover this. DeleteTx retries 1213/1205.
- EVIDENCE: `scheduler.go:313-340`, `:414-500`, `:533-560`, `:261-289`; `entity/knowledge_compile_doc.go:72-78` (composite index `queue(dataset_id, queue_position)`, no PK).
- SCOPE: none required. If LA stays, optionally add a MySQL `it` cell that races `Publish` for a neighbouring dataset against a user delete.

## Answers

- Q1. Not every mutant is killed by its listed cells. The others are, by static reading, provided the cells assert literally what the brief says.
  - F2: `queue-before-kc` survives.
  - `dataset-delete-early`: L1u (kc before knowledgebase) and E1(i) fail.
  - `tenant-delete-in-loop`: two kc DELETEs fail E2, and the later owner-loop writes fail E1(ii).
  - `before-owner-loop`: owner-loop `remove` statements always run with an owner, so E1 fails.
  - `tenant-predicate-at-end`: E2 fails on the SQL and the count.
  - `no-owner-read`: E2's Vars and E4's `aaa-old-kb` fail.
  - `unsorted`: E2 fails. `[own-kb, aaa-old-kb]`; the seed inserts `own-kb` first, so owner-first unsorted also fails.
  - `locking-owner-read`: E3 fails. `Clauses["FOR"]` is set even on sqlite, as `locktest.Record` relies on.
  - `unguarded-owner-read`: E5 fails.
  - `no-rank`: L1u fails, because AssertSequence rejects an unranked want.
  - `keeps-queue-rows`: E4 fails.
  - Wrong implementations that pass every cell: the F2 placement, and the F3 owner-only or datasetIDs-only queue deletes. No cell has an empty union. A missing skip there is harmless, because `removeIDs` with no ids issues no statement.
- Q2.
  - Premise: correct. `publishEntry` recreates the kc row via `FirstOrCreate` (`scheduler.go:313-332`). U7a's `requireQueueCounter` compares every kc row's counter against its backlog `MAX(queue_position)` (U7a brief `:181-184`), so an orphan backlog under a recreated row refuses the start. Before U7a, the allocator read `MAX`, and the orphans were inert.
  - Order: no new cycle found (F7, SUSPECTED, untested).
  - Scope: LA changes the durable queue lifecycle. The design's B5 and enumeration §4 do not list it, and as written it cannot pass its own gate (F1). Codex recommends a separate unit. The agent's view is that it can stay in U7e1 if the allowlist gains the two fixture files and F2, F3 and F5 are folded in. Either choice is the lead's; both are coherent.
- Q3. The hard facts match the code:
  - `selectIDs` plucks `id` (`user_delete.go:960-964`), and the kc PK is `dataset_id` (`entity/knowledge_compile_doc.go:41`);
  - the `:1226` and `:1350` deletes and the `users` delete at `:1392-1396` / `return nil` at `:1397` are where the brief says;
  - `datasetIDs` comes from an unordered `Find` (`:350-361`);
  - `sequences()` collapses consecutive repeats (`locktest.go` `sequences`);
  - the `locktest` user packages are right apart from F4.
  
  The X8 premise is right. The replacement sentence needs the qualification on the view (F6).
- Q4.
  - Key set: it covers `internal/service`, `/dataset`, `/document`, `internal/dao` and `internal/admin`. The only out-of-package caller of `DeleteTx` is `internal/admin/service.go:328`. It misses `internal/dao/locktest` (F4).
  - `pins_check`, `cells_re` and the failing-name extraction (`${PFX}[A-Za-z0-9]*_`) handle `L1u` and `E1` correctly, and the `^--- PASS: ${PFX}${id}_` prefix match cannot confuse `E1` with `E1x`.
  - As written, `adu` and `si` STOP on F1.

## Verdict

REWORK (small): fix F1 (allowlist and fixtures, or drop LA), F2 (E1 assertion) and F3 (cells) before launch; F4 and F6 are one-line edits; F5 is wording plus a register note.

## Impact checked

- `deleteDatabaseRows`: checked with CodeGraph explore/callers/impact and Serena `find_referencing_symbols`. Callers are `DeleteTx` (`user_delete.go:171`), `TestDeleteUserRowsFollowTheLockOrder` and `deleteRowsInTx` (refusal test). `DeleteTx` is reached from `internal/admin/service.go:328` and from the service test harness `userDelete.DeleteUser` (`user_delete_test.go`). The two `DeleteTx` calls in `internal/service/agent.go` are canvas/version DAOs, unrelated.
- `locktest.Record`: checked with CodeGraph callers and Serena. There are 15 test callers across `internal/service`, `internal/service/dataset`, `internal/service/document`, `internal/dao`, and 2 in `internal/dao/locktest` itself (F4).
- `locktest.rank`: checked with CodeGraph node/explore. It is read by `Record`'s filter and by the `AssertSequence(s)` rank check.
- `publishEntry`: checked with CodeGraph explore/callers/impact. It is called by `mysqlScheduler.Publish`, and its order is kc `FOR UPDATE`/`FirstOrCreate`, then the backlog append, then the row save.
- `claimRow`: checked with CodeGraph explore/callees/impact. It is reached from `Claim`/`TryClaim`, with kc `FOR UPDATE` first, then the fold, inflight insert and backlog delete.
- `Ack`: checked with CodeGraph explore/callers. It is the MySQL scheduler implementation, with kc `FOR UPDATE` first, then the inflight delete and backlog count.
- Queue-table writers (grep of literals in non-test `internal/`): only `knowledge_compile/scheduler.go` and `restore_lease.go`. No deleter exists outside the scheduler. The kc row is deleted only at `user_delete.go:1226,1350`.
- Fixtures reached by LA (grep): `userDeletionTables` (13 service test files, including MySQL `it`) and `internal/admin/user_delete_test.go:55-69` (F1).
