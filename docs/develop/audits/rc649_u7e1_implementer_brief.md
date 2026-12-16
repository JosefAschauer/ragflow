# RC-649 U7e1 implementer brief (lead, 2026-12-15, session 15d): the kc row last in admin user delete, and ranked

The work builds unit **U7e1** of `audits/rc649_u7_enumeration_20261215.md` §4: design B5 (user-delete part) and the L1
user-delete cell of `audits/rc649_u7_design_20261214.md` (A4 `:120-143`, B5 `:392-400`, B7 L1 `:480`). **The design is
the specification. This brief adds the hard facts, the placement choices, the cells and the commands.** U7e1 is a
lock-order change and a test-support rank entry. It calls nothing of U7a's seam. It runs after U7a by choice, on the
U7a commit.

The work runs under the scripted-steps workflow. Run the fixed command list in order. Each gate command prints `ok`
lines or one `STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then open only
the log it names.

**Challenge the brief.** Say so under "Brief challenges" in two cases: a hard fact below does not match the code, or a
prescribed assertion would still let a plausible wrong implementation pass. Fix it if the fix stays inside SCOPE;
otherwise stop and report it. An empty section is a valid answer.

**Code lookup rules.**
- CodeGraph first: `codegraph explore/node/callers/impact`, run in the worktree, which is indexed.
- Serena `find_referencing_symbols` for callbacks and method values. **Implementation step 1:** run it on
  `deleteDatabaseRows` (`internal/service/user_delete.go`) and on `locktest.Record`, and list every caller in the
  report. The lead's list is in the hard facts; a difference is a brief challenge.
- Grep and Read for literals.

## Hard facts (verified by the lead this session on `ce24ad0e3f`; U7a's allowlist touches none of the files below)

- **Worktree.** `/home/jo/rf/ragflow_go-u7`, branch `rc649/u7`. Base: **`c0d2d99842`**: the reviewed U7a commit
  `f7fd9ea5a7` plus the lead's RC-763 test fix. It is set as `BASE` in the gate. CodeGraph-indexed. Not bind-mounted anywhere. U7e1 ends at **one
  commit** on `rc649/u7`. The lead merges; U7e1 is deployed with the rest of U7.
- **The transaction.** `deleteDatabaseRows` (`user_delete.go:959-1398`) runs inside `DeleteTx`'s row transaction
  (retried on 1213/1205). Its helpers:
  - `selectIDs` (`:960-964`) plucks **`id`**. The kc table has no `id` column: its primary key is `dataset_id`
    (`entity/knowledge_compile_doc.go:41`). The owner read needs its own `Pluck("dataset_id", …)`.
  - `remove` (`:965-974`) deletes by an arbitrary condition. `removeIDs` (`:975-989`) deletes by `column IN ?` in
    chunks of 1000, in list order, and appends one `DeletedDetails` line per call.
- **The two kc deletes today.**
  - `:1226`: `removeIDs("knowledge compile records", &entity.KnowledgeCompileDataset{}, "dataset_id", data.datasetIDs)`,
    before the wiki rows, pipeline logs, `knowledgebase` (`:1243`, `:1268`), the fork rows (`:1278-1292`) and `task`
    (`:1308-1313`).
  - `:1350`: the owner loop's list entry, deleted by `remove(…, "tenant_id = ?", owner)` (`:1354`).
    `knowledge_compile_docs.tenant_id` leads no index, so on MySQL under REPEATABLE READ that delete next-key locks
    every kc row of every tenant.
- **The end of the transaction.** The `users` delete (`:1392-1396`) is the last statement; `return nil` at `:1397`.
- **`data.datasetIDs`** (`loadUserDeletionData` `:350-361`) comes from an unordered `Find`: it is **not sorted**. It
  holds every dataset `created_by` the user, and with an owned tenant every dataset of that tenant.
- **`locktest`** (`internal/dao/locktest/locktest.go`, test support):
  - `rank` (`:23-31`) has seven tables, `task` at 6. No `knowledge_compile_docs`.
  - `Record` records, per transaction, the ranked table of every create/update/delete and of every locking query;
    `sequences()` collapses **consecutive repeats**. Unranked tables are not recorded at all.
  - Consequence: the rank entry alone cannot see the owner-loop delete. On base it already sits after the last `task`
    statement, and everything after it (API tokens through `users`) is unranked. Three wrong placements record the
    same `…, task, knowledge_compile_docs` sequence. The cells below therefore add a statement recorder.
- **`locktest` users** (grep, 2026-12-15; all unit tier, no build tag): `internal/service` (`user_delete_lockorder_test.go`,
  `ingestion_task_gate_test.go`), `internal/service/document` (`fork_snapshot_test.go`, `fork_reset_test.go`,
  `fork_apply_parser_config_test.go`), `internal/service/dataset` (`crud_delete_lockorder_test.go`,
  `fork_routes_lockorder_test.go`), `internal/dao` (`connector_lockorder_test.go`, `fork_settings_test.go`,
  `fork_profile_record_at_test.go`), and `locktest`'s own tests (`internal/dao/locktest/locktest_test.go`; gate key
  `ltu`, Terra r1 F4).
- **Rank-only probe** (lead, 2026-12-15, a throwaway worktree at `ce24ad0e3f` plus the one-line rank entry; the four
  `locktest` packages whole, unit tier). Exactly one red test, `TestDeleteUserRowsFollowTheLockOrder`: `transactions
  locked tables in order [[document ingestion_task knowledge_compile_docs knowledgebase … task
  knowledge_compile_docs]]`. That is the `:1226` delete and the owner loop's, in one transaction. No second
  transaction group appeared in any package. `internal/service/document`, `internal/service/dataset` and
  `internal/dao` are whole-package ok. The probe ran on the pre-U7a base. After U7a, `publishEntry` takes the kc row
  inside its own transaction, so a test that publishes on the recorded db would show an extra `[knowledge_compile_docs]`
  group. That would be a re-map (a scheduler, not a lock-order holder), not a production change. The lead's dry run on
  the U7a commit settles it (below); a STOP of that shape is reported, not fixed.
- **The precedent for a statement capture**: `TestDeleteUserLocksRowsInIdOrder`
  (`user_delete_refusal_test.go:~290-345`) registers `After("gorm:delete")` and `After("gorm:query")` callbacks and
  reads `tx.Statement.Table`, `tx.Statement.SQL` and `tx.Statement.Vars`. Its helpers `refusalData` (`:56`) and
  `deleteRowsInTx` (`:80`) are reusable. The kc table is in the fixture's table list (`user_delete_test.go:133`).
- **`DeletedDetails`**: no test asserts the position of the "knowledge compile records" line
  (`admin/user_delete_test.go:86` scans only for the warning and the done marker; `user_delete_keep_test.go:344` for
  the kept line).
- **Backlog and inflight rows (lead addition LA, flagged for review).**
  - Today user delete removes the kc row and leaves the deleted datasets' `knowledge_compile_docs_backlog` and
    `_inflight` rows. No other writer removes them.
  - `publishEntry` (`kc/scheduler.go:313-340`) recreates a missing kc row with `FirstOrCreate`.
  - After U7a the recreated row starts at counter 0, and `requireQueueCounter` refuses a server start while any row's
    counter is below its backlog's `MAX(queue_position)`.
  - So one late publish for a deleted dataset that had a pending backlog stops the next server start. Before U7a the
    allocator read `MAX` and the orphans were inert.
  - U7e1 removes the queue rows with the kc rows. Lock order: every scheduler transaction (`publishEntry`,
    `claimRow` `:414-500`, `Ack` `:533-560`) locks the kc row `FOR UPDATE` first and then the queue rows, so kc →
    backlog → inflight at the end of `DeleteTx` matches. Both queue tables lead with `dataset_id` (composite index
    `queue`, `entity/knowledge_compile_doc.go:76-78`).
  - **Fixtures (Terra r1 F1).** No user-delete fixture creates the queue tables. `userDeletionTables`
    (`internal/service/user_delete_test.go:121-138`) is used by 13 test files and AutoMigrated by the MySQL test
    (`user_delete_mysql_integration_test.go:58`). The admin fixture has its own list
    (`internal/admin/user_delete_test.go:55-69`). Add `&entity.KnowledgeCompileBacklog{}` and
    `&entity.KnowledgeCompileInflight{}` next to `&entity.KnowledgeCompileDataset{}` in both lists. That is the only
    edit allowed in those two files.
  - **Older orphans (Terra r1 F5).** Queue rows orphaned by earlier user deletes are in neither `datasetIDs` nor the
    owner's kc read; the queue tables have no tenant column. U7e1 does not reach them. The lead checks the lab DB at
    the U7 deploy, before `--migrate`: queue rows whose `dataset_id` has no kc row and no knowledgebase row are
    counted and, after a backup, deleted.
  - **Lock cycles (Terra r1 F7, static only).** No new cycle found; no test covers a publish on a neighbouring dataset
    racing the queue deletes. Recorded as a residual.
- **MySQL tier.** `internal/service/user_delete_mysql_integration_test.go` (tag `integration`):
  `TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL` (`:67`) and
  `TestConcurrentUserDeletesRetryAGapDeadlockOnMySQL` (`:195`) run the real `DeleteTx` on a throwaway MySQL database.
  They are the gate's cited `it` tests.
  - Until RC-763 (`c0d2d99842`, lead, test-only) they skipped on the lab runner, which grants one database. Since
    then they open through `mysqltest.Open` and call `userDeletionTables()`, so the queue tables added for F1 reach
    them too. The lines cited here are those of `c0d2d99842`.
  - The file's own `lockOrderRanked` (`:29`) is the pause trigger of the run-creation pin: the delete pauses after its
    first statement on a listed table (`:93`). U7e1 does not edit it. The kc tables are not in it, so a kc rank does
    not move the pause point (the first `document` delete in the base run). The file is not in ALLOW; a red there is a
    STOP to report.
- **L18 prose.** `docs/develop/go_lab_rebase_prompt.md` §L18 names the admin user-delete order (`:963-967`) and the
  pinning tests (`:1003-1014`). The rebase doc changes in the same commit as the pins (standing rule).
- **X8 follow-up.** `dropDatasetStoresAfterDelete`'s doc comment (`user_delete.go:695-704`) says the fork dataset's
  "missing chunks_ collection drops as success". Since X8 the pre-stage drops the compile store (the dataset's own
  `chunks_` collection) on the view (`:259-273`), so the post-commit drop is the backstop for a recreate, not the
  drop of a missing collection. The fix is a one-comment change; the text is prescribed below.

## Prescribed change

1. **`locktest.rank`**: add `"knowledge_compile_docs": 7` after `task`. Extend the `rank` doc comment: "… then task
   rows (…), and the knowledge-compile scheduling row last (RC-649 U7e1: no holder of the kc row waits for a row
   lock of a ranked table)."
2. **`deleteDatabaseRows`**:
   1. Delete the `:1226` call and the `:1350` list entry.
   2. In the read block, next to the owner's other reads (`:1002-1012`): with an owner, a **plain** read (no locking
      clause) of the owner's kc dataset ids: `tx.WithContext(ctx).Model(&entity.KnowledgeCompileDataset{}).Where("tenant_id = ?", owner).Pluck("dataset_id", &ownerCompileIDs)`.
      Without an owner, no read.
   3. After the `users` delete (`:1392-1396`) and before `return nil`: build the union of `data.datasetIDs` and the
      owner's kc ids, deduplicated and **sorted**, and delete it with **one** `removeIDs("knowledge compile records",
      &entity.KnowledgeCompileDataset{}, "dataset_id", ids)` call. Skip the call when the union is empty.
   4. A short comment at the delete: the kc row is the last lock of every transaction that takes it with other rows
      (design A4). The owner's rows are deleted by primary key, because `tenant_id` leads no index. A kc row committed
      after the read belongs to a dataset this delete has already removed; it is an orphan that nothing reads.
   5. **LA**: right after the kc delete, the same union deleted from `knowledge_compile_docs_backlog` and then from
      `knowledge_compile_docs_inflight` (`removeIDs` with `&entity.KnowledgeCompileBacklog{}` /
      `&entity.KnowledgeCompileInflight{}`, column `dataset_id`, labels "knowledge compile queue entries" and
      "knowledge compile in-flight entries"). In the comment, one sentence: a kc row of these datasets recreated by a late
      publish then starts over an empty queue.
3. **The X8 comment** (`user_delete.go:695-704`). Replace the sentence "With the profile rows gone … drops as
   success)." with: "With the profile rows gone every dataset routes to the upstream store here, which names only
   chunks_ collections: the dataset's own collection, its compile store, which the pre-stage already dropped (on the
   router through the compile view) and a write in flight may have recreated. A fork dataset's tenant collection is
   never touched." Keep the rest.
4. **Re-map** `TestDeleteUserRowsFollowTheLockOrder` (`user_delete_lockorder_test.go`):
   - seed one kc row for `own-kb` (tenant `user-1`);
   - append `"knowledge_compile_docs"` to the `AssertSequence` call;
   - extend its doc comment by one clause: "… and the knowledge-compile rows after the user row (RC-649 U7e1)".
   The probe found no other re-map.
5. **L18** (`go_lab_rebase_prompt.md`):
   - in the rank sentence (`:951-954`), after "`task` rows (…)", add: ", then the `knowledge_compile_docs` row (RC-649
     U7e1; the kc row is the last lock of every transaction that takes it with other rows)";
   - in the admin user-delete parenthetical (`:963-967`), after "the surviving datasets' due markers", add: "; after the
     user row, the `knowledge_compile_docs` rows of the deleted datasets and of the owner's earlier datasets, by
     primary key";
   - add `TestRC649U7e1*` to the pinning list (`:1003-1014`).

## Cells (one pin per cell; test names `TestRC649U7e1<cell>_<Words>`; new file `internal/service/rc649_u7e1_user_delete_test.go`)

Every cell runs `deleteDatabaseRows` inside one `db.Transaction` on `setupUserDeletionDB` (sqlite), with fork mode as
`TestDeleteUserRowsFollowTheLockOrder` has it. Unless a row says otherwise, the seed is the **owner seed**:
- the owner `user-1` (`ownedTenantID` "user-1") owns `own-kb` (`data.datasetIDs = ["own-kb"]`);
- kc rows:
  - `own-kb` (tenant `user-1`);
  - `aaa-old-kb` (tenant `user-1`; a dataset of the owner deleted earlier, **not** in `datasetIDs`; its id sorts
    before `own-kb`, so an unsorted union differs from the sorted one);
  - `team-kb` (tenant `team`);
  - `blank-kb` (tenant `''`);
- backlog rows: one each for `own-kb` (position 3), `aaa-old-kb` (position 2) and `team-kb` (position 1); inflight
  rows: one each for `own-kb`, `aaa-old-kb` and `team-kb` (Terra r1 F3);
- a `user` row for `user-1`, and one `user_tenant` row.

The statement recorder: `After("gorm:create")`, `After("gorm:update")`, `After("gorm:delete")` and `After("gorm:query")`
callbacks on the test db. Each records `(kind, table, SQL, Vars, locking)`, where `locking` is whether
`Statement.Clauses["FOR"]` is present. The callbacks are removed in `t.Cleanup`. Writes are recorded on every table,
reads only on `knowledge_compile_docs`.

| Cell | Input | Expected | Label |
|---|---|---|---|
| L1u | owner seed plus `TestDeleteUserRowsFollowTheLockOrder`'s document/kb/fork/task rows (copy the fixture), `locktest.Record` | `AssertSequence(t, "document", "ingestion_task", "knowledgebase", "fork_dataset_profile", "fork_object_inventory", "fork_document_config", "task", "knowledge_compile_docs")` | FLIPS (on base kc is not ranked, so it is not recorded; and on base the `:1226` delete precedes `knowledgebase`) |
| E1 | owner seed, statement recorder | (i) at least one write on `user` precedes the first write on `knowledge_compile_docs`; (ii) the writes after the last write on `user` are **exactly** one DELETE on each of `knowledge_compile_docs`, `knowledge_compile_docs_backlog` and `knowledge_compile_docs_inflight`, in that order (Terra r1 F2) | NEW |
| E2 | owner seed, statement recorder | exactly **one** DELETE on `knowledge_compile_docs`; its SQL contains `dataset_id IN` and not `tenant_id`; its string Vars equal `["aaa-old-kb", "own-kb"]` in that order | NEW |
| E3 | owner seed, statement recorder | exactly one query on `knowledge_compile_docs`; it carries no locking clause, and its SQL contains `tenant_id` | NEW |
| E4 | owner seed | after the commit the kc rows `own-kb` and `aaa-old-kb` are gone; `team-kb` and `blank-kb` remain. Backlog and inflight: no row of `own-kb` or `aaa-old-kb` remains; `team-kb`'s backlog and inflight rows remain (LA) | NEW |
| E5 | member: `ownedTenantID` "", `data.datasetIDs = ["mine-kb", "amine-kb"]` (two datasets the member created in `team`, **out of sorted order**; diff review F1), kc rows `mine-kb`, `amine-kb` (tenant `team`), `team-kb` (tenant `team`) and `blank-kb` (tenant `''`); one backlog and one inflight row each for `mine-kb`, `amine-kb` and `team-kb` (Terra r1 F3); a `user` row for the member; statement recorder | no query on `knowledge_compile_docs`; the writes after the last write on `user` are **exactly** one DELETE on each of `knowledge_compile_docs`, `knowledge_compile_docs_backlog` and `knowledge_compile_docs_inflight`, in that order (as E1); the kc DELETE's string Vars equal `["amine-kb", "mine-kb"]`; `team-kb` and `blank-kb` remain; the queue rows of `mine-kb` and `amine-kb` are gone, `team-kb`'s remain | NEW |

The re-mapped `TestDeleteUserRowsFollowTheLockOrder` and `TestDeleteUserLocksRowsInIdOrder` are cited tests (gate
`CITED`): they must PASS by name.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-u7`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/u7e1-evidence`, `G="bash $S/u7e1_gate.sh"`, `B=<BASE in the gate>`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT $B $S/u7e1_anchors.txt`; then Serena `find_referencing_symbols` on `deleteDatabaseRows` and `locktest.Record` (report the list) | no `DONE` line |
| 2 | Write the cells only (no production change, no rank entry, no re-map). `$G unit su`: expect RED on L1u, E1, E2, E3 and E4, and E5 GREEN or RED as base gives it (on base, E5's member path deletes `mine-kb` at `:1226`, before the `user` write, so E5 is RED by its order clause). Copy the FAIL lines | an existing test fails: fix (three cycles at most), then stop |
| 3 | The rank entry, the production change, the re-map, the X8 comment and the L18 edits; then `$G go`, `$G unit` (all keys), `$G it` | any STOP: fix, rerun 3 |
| 4 | Commit, staged by name: "fix(service): RC-649 U7e1 the kc rows last in admin user delete, and ranked". The body names the moved deletes, the owner read by primary key, the rank entry and the X8 comment. Trailers below | the worktree is not clean after the commit |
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
- `$G mutants` needs a clean HEAD. Amending the U7e1 commit is allowed.
- The mutants subcommand runs `git clean -fq -- internal` after each patch, so every pin file must be committed first.

## Mutants (ids are the gate's `MUT_CELLS`; each must make every listed cell fail)

| id | Mutation | Cells |
|---|---|---|
| `su-u7e1-dataset-delete-early` | the delete of `data.datasetIDs` stays at today's `:1226` place; only the owner's ids are deleted at the end | L1u, E1 |
| `su-u7e1-tenant-delete-in-loop` | the owner's kc rows deleted by `tenant_id = ?` in the owner loop (today's `:1350` entry kept); `data.datasetIDs` deleted at the end | E1, E2 |
| `su-u7e1-before-owner-loop` | the one union delete placed right after the visual-graph rows (`:1327`), before the models and the owner loop | E1 |
| `su-u7e1-tenant-predicate-at-end` | at the end, `remove(…, "tenant_id = ?", owner)` plus `removeIDs` of `data.datasetIDs`, instead of the union by primary key | E2 |
| `su-u7e1-no-owner-read` | the owner read dropped; only `data.datasetIDs` deleted at the end | E2, E4 |
| `su-u7e1-unsorted` | the union is not sorted (`datasetIDs` then owner ids) | E2 |
| `su-u7e1-locking-owner-read` | the owner read takes `clause.Locking{Strength: "UPDATE"}` | E3 |
| `su-u7e1-unguarded-owner-read` | the owner read runs also without an owner (`tenant_id = ''`) | E5 |
| `su-u7e1-no-rank` | the `rank` entry removed | L1u |
| `su-u7e1-keeps-queue-rows` | the two queue deletes (LA) removed | E4 |
| `su-u7e1-queue-before-kc` | the two queue deletes placed between the `users` delete and the kc delete | E1 |
| `su-u7e1-queue-owner-only` | the queue deletes run only with an owner | E5 |
| `su-u7e1-inflight-datasetids-only` | the inflight delete uses `data.datasetIDs` instead of the union | E4 |
| `su-u7e1-member-queue-before-kc` | without an owner, the two queue deletes run before the kc delete (owner path unchanged) | E5 |
| `su-u7e1-member-unsorted` | without an owner, the union is not sorted (owner path unchanged) | E5 |

## Scope

The gate's `ALLOW` list (`u7e1_gate.sh`): `internal/service/user_delete.go`, `internal/dao/locktest/locktest.go`,
`internal/service/user_delete_lockorder_test.go` (re-map only), `internal/service/rc649_u7e1_*_test.go`, and the two
fixture lists `internal/service/user_delete_test.go` and `internal/admin/user_delete_test.go` (the two queue entities
only; Terra r1 F1).
One docs file changes as well: `docs/develop/go_lab_rebase_prompt.md` (§L18 only); the gate's scope check skips
`docs/`. Every other file stays unchanged; a needed change elsewhere is a design change: stop and report it. The
regression keys (`dsu`, `du`, `au`, `ltu`, `adu`) run whole packages that use `locktest` or call the user delete. A red
test there is a STOP, not a fix.

## Report

- Fixed shape per failure.
- Otherwise:
  - the commit id;
  - the Serena list of step 1;
  - the RED lines of step 2;
  - the gate's `ok` lines of step 3, verbatim;
  - the mutant table;
  - "Brief challenges";
  - trial numbers: tool calls, wall time, pins and cells, mutants, STOPs.

## Dry run

Done (lead, session 15e). Base `c0d2d99842` = U7a `f7fd9ea5a7` (Astra r1 ACCEPT, F2 folded) + the RC-763 test fix.
`BASE` is set in the gate. `CHECK_NAMES=0`, evidence under `build-wp17/u7e1-dryrun/`:
- `go`: `ok step=touched none (dry run)`.
- `unit`, on `f7fd9ea5a7`: `ok` for su, dsu, du, au, ltu and adu. RC-763 changes only an `integration`-tagged
  file, so these results carry to the base.
- `it si`: the first run on `f7fd9ea5a7` gave `STOP step=it-si: missing=` both cited tests (skipped: "needs CREATE
  DATABASE …", the U3-carried tier gap). After RC-763 on `c0d2d99842` it gives `ok step=it-si whole package ok`, with
  both cited tests `--- PASS` (`rc763_si.log`: 0.96 s, 1.15 s) and 12 SKIP. The rank-only probe (hard facts) covered `su`, `du`, `dsu` and
`au` on the pre-U7a base.

## Review record

Diff review Terra r1 (`audits/rc649_u7e1_diff_review_terra_r1.md`), REWORK (test-only): F1 (Medium, PLAUSIBLE), E5 pinned neither the member path's exact tail nor its sort; the gap was the brief's. Folded: E5 above and two mutants (`su-u7e1-member-queue-before-kc`, `su-u7e1-member-unsorted`). N1: the RC-763 pins poll `performance_schema` in their own loop (`user_delete_mysql_integration_test.go:146-158`), not through `mysqltest.AwaitLockWait`; Q1 found no loss of strength, Q2 no new lock cycle (static).


Terra r1 (`audits/rc649_u7e1_brief_review_terra_r1.md`), REWORK (small). Codex gpt-6.1-terra high, through the
`codex-code-reviewer` agent. The lead checked F1 against both fixture lists before folding:
- F1: the queue entities added to the two fixtures, which are now in ALLOW.
- F2: E1 pins the exact tail.
- F3: queue seeds in E4 and E5, with two new mutants.
- F4: the `ltu` key.
- F5: the comment narrowed; older orphans become a deploy check.
- F6: the X8 sentence qualified.
- F7: recorded as a residual.

LA stays in U7e1 (lead decision): it is the same tail of the same transaction, and U7a's start check makes the orphans
a hazard.
