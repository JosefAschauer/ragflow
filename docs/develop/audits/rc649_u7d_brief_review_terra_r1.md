# RC-649 U7d implementer brief review, round 1 (2026-12-15)

Reviewer: codex gpt-6.1-terra, reasoning effort high (profile: default). The invoker named Terra per the operator's
12-11 rule; this agent's tier table would have picked gpt-6.2-sol. Codex binary 0.177.4, `-s read-only`, cwd
`/home/jo/rf/ragflow_go-u7` at `d918ad8d5a`; the tree was unchanged afterwards. Each Codex finding was re-read against the
code by the Claude agent. The agent added findings 6-8 from its own reading. Raw Codex output:
`/tmp/claude-1000/s/410467211237/scratchpad/u7d_terra.out`.

Scope: `audits/rc649_u7d_implementer_brief.md`, `scripted_steps_20261212/u7d_gate.sh` and `u7d_anchors.txt`, checked
against design B4/B5/B7 (`audits/rc649_u7_design_20261214.md`). The design itself was not re-reviewed.

## Impact checked

CodeGraph was initialized in the worktree; Codex used the `codegraph` CLI and grep for the literal interface sites.
- `deleteDocRecordWithCounters` (callers): `deleteDocumentFull`, `RemoveDocumentKeepFile`, `rollbackAddFileFromKBError`,
  `rollbackSyncInsert`. Tests call it from `document_test.go`, `document_delete_order_test.go:126`,
  `fork_snapshot_test.go:198` and **`cleanup_file_key_test.go:49`**. The brief's list does not include the last one.
- `deleteDocEngineData` (impact): `deleteDocumentFull` and `RemoveDocumentKeepFile`.
- `publishDocumentCleanup` (callers): `deleteDocEngineData` and `deleteCompiledProducts`.
- `PublishDeleted` (callers): `publishDocumentCleanup`, `CleanupUserExternal`, and scheduler tests.
- `RemoveDocumentKeepFile`: called directly by `convertFiles` (`file2document.go:242`). `deleteSingleFileRecords` reaches it
  through `DocRemover` (`file/file_delete.go:181`, found by grep; CodeGraph has an interface-dispatch gap here).
- `DeleteDocument`: called by the handler. `SyncPruneService.DeleteStale` reaches it through `SyncDocumentDeleter`
  (`sync_prune_service.go:62`, found by grep).
- No reviewer ran Serena `find_referencing_symbols`. Method-value references are therefore not covered beyond the
  greps above.

## Answers

- **Q1. Yes.** The prescribed shape matches B4 on:
  - the event placement, last in the row-delete tx;
  - `removed` taken before `result` is reassigned;
  - `OnlyIfScheduled`;
  - empty snapshots allowed;
  - the fork-mode restructure;
  - the best effort on the fence exit, the metadata exit and the row-tx error in both callers;
  - no best effort on any pre-S exit.

  No production exit after a successful first sweep keeps the row without reaching one of those paths. After the
  row delete, `RemoveDocumentKeepFile` can still fail in `recordDeleteVersion`, but the row is gone by then and D has
  already committed.
- **Q2. The listed rows are right in substance; two need wording fixes (findings 6 and 7).** The table is complete
  except for one direct caller with no publisher (finding 1). The Claude agent swept the whole worktree:
  - `deleteDocRecordWithCounters(` has 13 call sites across all files and tags. Only `cleanup_file_key_test.go:49` is
    missing from the brief.
  - Tests that install a kc publisher (`SetScheduler`/`InitializePublisher`) are in 21 files. The 12 outside
    `internal/service/document` (ingestion/service, ingestion/task, service/dataset, service root) do not reach
    `DeleteDocument`, `RemoveDocumentKeepFile`, `deleteDocumentFull`, `DeleteStale`, `DeleteFiles`,
    `deleteSingleFileRecords` or `convertFiles`, so the gate not running those packages loses nothing.
  - Inside the document package, the publisher-installed delete tests are R7, F1a, F1b and F1d (`rc649_cleanup_test.go`),
    P74o, P74p, P74s, P710p and P711 (`rc650_x7_test.go`), P72d, P73 and P74 (`rc650_x7_qdrant_integration_test.go`), and
    F1c (real scheduler). That set is exactly the brief's table.
  - Both doubles in use (`rc649Publisher`, `FakeScheduler`) carry the `EnqueueTx` role, so no test flips to a role
    error. `publisher_init_test.go` restores its publisher, and the package has no `TestMain`, so no install leaks
    into other tests.
- **Q3. Most mutants are killed.** D4a, D2, D2n, D5, D7, D9, D12 and the best-effort exit mutants are killed as
  described. D8 takes a different exit from the one the brief states (finding 2). D10m as written does not kill its
  mutant (finding 3). The L1d cell has the issues in finding 4.
- **Q4. Mostly yes.** `CELLS`, `CITED` and `MUT_CELLS` match the brief. All 19 `CITED` names exist at HEAD, and all 26
  lines of `u7d_anchors.txt` match HEAD (Claude agent, checked by script). `ALLOW` is missing
  `cleanup_file_key_test.go` (finding 1). The `it` key's Qdrant environment (`U7IT_QDRANT_URL`, `U7IT_RUN` 10 chars,
  `QDRANT_CONFORMANCE_ENDPOINT/PREFIX`, the private-network endpoint, the EXIT sweep) matches `x7_gate.sh`.
- **Q5. Neither choice is wrong.** Running `after()` right after the commit satisfies B4's "after() after commit". The
  best effort on a row-tx error with a nil engine adds a harmless idempotent retraction; it is a stated choice that B4
  does not forbid.

## Findings

1. **UNIT:** signature change vs gate scope. **VERDICT:** BLOCKER (VERIFIED).
   - **REASON:** `cleanup_file_key_test.go:49` calls `deleteDocRecordWithCounters(f.t.Context(), doc, "kb-b", true)`.
     The new fifth parameter breaks the package build unless that call changes. The file is neither in `ALLOW` nor in
     the re-map table, so `$G go` stops on scope.
   - **EVIDENCE:** `internal/service/document/cleanup_file_key_test.go:49`; brief `:125`, `:193`, `:316`;
     `u7d_gate.sh:38-44`.
   - **SCOPE:** brief re-map row and Scope list, plus the gate's `ALLOW`. Pass `nil` at that call.
2. **UNIT:** D8. **VERDICT:** MINOR (VERIFIED; Codex rated it MAJOR).
   - **REASON:** `rc649DocDeleteEngine.DeleteMetadata` returns `ctx.Err()`. With the request ctx cancelled at the first
     sweep, the delete exits at the metadata exit. It never reaches the row-delete tx, so the brief's "the row-delete
     tx then fails on it" is false.
   - **Why only MINOR:** the mutants `besteffort-request-ctx` and `besteffort-unbounded` are still killed, because the
     ctx is built inside the one `enqueueDeletedBestEffort` that every site calls. The row-tx-exit ctx is not
     exercised, though.
   - **EVIDENCE:** `rc649_cleanup_test.go:565-570`; `document_crud.go:670-673`; brief `:222`.
   - **SCOPE:** D8's fixture and text. Either set `metadataSvc = nil` (F1d precedent) so the row tx is reached, or
     state the metadata exit and add a row-tx-exit subtest. Either way, assert which exit was taken (for example the
     metadata log line).
3. **UNIT:** D10m and its mutant `di-u7d-kc-before-document`. **VERDICT:** MAJOR (VERIFIED).
   - **REASON:** `AwaitLockWait` only shows that some wait exists. `DumpLockState` only `t.Logf`s; it asserts
     nothing.
   - **How the mutant survives:** under the mutant, the delete waits on the kc row before it locks `document` and
     `knowledgebase`. After the holder commits it finishes with one `doc_deleted`. Every stated observation passes, so
     the mutant survives unless the test itself queries `performance_schema.data_locks` and fails.
   - **EVIDENCE:** `internal/dao/mysqltest/mysqltest.go:97-115`, `:137-175`; brief `:227`, `:301`.
   - **SCOPE:** D10m's text. Copy the U7b P7 precedent
     (`internal/service/rc649_u7b_completion_mysql_integration_test.go:66-78`): after `AwaitLockWait`, count the
     GRANTED `RECORD` `X%` locks that the waiting transaction (`data_lock_waits.REQUESTING_ENGINE_TRANSACTION_ID`) holds
     on `document` and on `knowledgebase`. Fail when either count is 0, and call `DumpLockState` only on that failure.
4. **UNIT:** L1 document cells. **VERDICT:** MINOR (VERIFIED; Codex rated it MAJOR).
   - **REASON:** design B7 L1 places the document cells in `fork_snapshot_test.go:198` (`locktest`) and
     `document_delete_order_test.go:126` (`recordTxStatements`, including the `alreadyGone` case), with a
     `DeletedEvent`, a sqlite scheduler and a seeded kc row. The brief re-maps both to "pass `nil`; nothing else" and
     adds L1d in a new file.
   - **Why only MINOR:** coverage is equivalent. L1d (a)-(c) pins the kc tail in both modes and the already-gone row,
     and the locktest groups statements by transaction, so a kc statement outside the row-delete tx also fails. The
     defect is that the brief departs from the specification without saying so.
   - **Multi-transaction check (resolved, no defect):** the agent checked whether `full` opens another transaction
     that locks ranked tables, which `AssertSequence`'s one-transaction rule would reject. It does not in this
     fixture. The fixture task has no pipeline log id, so `settleTaskRun` returns at once. The dataset has no fork
     profile, so the fork purge's transaction does not run. The task delete is autocommit, which the recorder ignores.
   - **EVIDENCE:** design `:484`; brief `:193`, `:225`; `ingestion_task_service.go:1527-1530`;
     `rc649_cleanup_test.go:272-278`; `forkrun/purge.go:183-191`.
   - **SCOPE:** brief text. Either state the deviation and its reason, or move L1d (a)/(c) into the two existing pins
     (both files are already in `ALLOW`).
5. **UNIT:** D3 dataset-log half. **VERDICT:** MINOR (VERIFIED; Codex rated it MAJOR).
   - **REASON:** the design contradicts itself. B7's D3 row lists "Separately: the unscoped batch writes no
     dataset-log row, the scoped one does" under Expected, but B4 says "D3 pins the artifacts; the log and counter
     expectations are stated separately". The brief picks the B4 reading and routes it to "Brief challenges". That
     is defensible, but the operator should decide it, not the implementer.
   - **EVIDENCE:** design `:474` vs B4 (`:384-387`); brief `:229-231`.
   - **SCOPE:** brief D3 row (`kcu`), or a recorded decision that the log half stays out.
6. **UNIT:** F1d re-map. **VERDICT:** MINOR (VERIFIED, Claude agent).
   - **REASON:** F1d compares the whole log, and its `want` ends in `"publish doc_deleted"`. The re-map row says only
     "expect zero events". Without a line telling the implementer to drop the publish entry, the STOP rule on
     whole-log mismatches can fire.
   - **EVIDENCE:** `rc649_cleanup_test.go:736-738`; brief `:186`, `:195`.
   - **SCOPE:** brief F1d row: drop `publish doc_deleted` from `want` and expect zero events.
7. **UNIT:** P74s re-map. **VERDICT:** MINOR (VERIFIED).
   - **REASON:** P74s filters the log through `x7With(..., "bump", "R.delete", "C.delete", "publish")`. The new
     `enqueue doc_deleted` line is filtered out unless the prefix list gains `"enqueue"`. The row says only "expected
     order: the final sweep, then `enqueue doc_deleted`".
   - **EVIDENCE:** `rc650_x7_test.go:471-472`; brief `:188`.
   - **SCOPE:** brief P74s row: replace the `"publish"` prefix with `"enqueue"`.
8. **UNIT:** design pin labels. **VERDICT:** MINOR (VERIFIED, informational).
   - **REASON:** the brief labels D6 RED (design: GUARD) and D8 NEW (design: GUARD). Both are stronger or equivalent
     because of the added `obs` and ctx assertions. No defect; record it so the reviewer of the diff does not flag it.
   - **EVIDENCE:** design `:477`, `:479`; brief `:220`, `:222`.
   - **SCOPE:** none, or a one-line note in the brief.

## Verdict

REWORK, in the U7b/U7c house sense: fix the brief and gate before the implementer runs. Every fix is text in the brief
or one line in the gate; the prescribed production shape is correct (Q1) and stays as it is.
- Must fix first: finding 1 (the build/scope blocker: add `cleanup_file_key_test.go` to the re-maps and to `ALLOW`)
  and finding 3 (D10m's mutant survives as written: use the P7 `data_locks` assertion).
- One-line text fixes: findings 2, 4, 6 and 7.
- Operator call: finding 5 (the design's own D3 wording).
