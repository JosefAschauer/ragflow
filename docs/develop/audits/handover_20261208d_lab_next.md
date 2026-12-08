# Handover 2026-12-08d (lab session): WP17 U3 layers 1-3 green; next is U3 layer 4

## State
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (branch `wp17/merge-v110`, HEAD `72032afa8`,
  `MERGE_HEAD` `43ee1ef65`).
  - The working tree equals the index.
  - The index is layer 3's result (tree `56df6f025`).
- **Snapshots** (`write-tree` + `commit-tree`, parents `72032afa8` and `v1.1.0`; none is the merge commit):
  - `refs/wp17/u2-snapshot`;
  - `refs/wp17/u3-l1`, `u3-l2`, `u3-l3pre`;
  - `refs/wp17/u3-l3` = `6ae905cb6`, **the current one**.
- **Index danger, unchanged:** never run `merge --abort`, `reset`, `checkout`, `restore`, `stash` or `add -A` in the
  worktree. To recover: `git read-tree <snapshot>`.
- **Build environment:** plan §8 "U3 environment". Every Go build, test and MySQL run goes through
  `docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh` (`build` | `test` | `mysql`):
  - root `build-wp17`;
  - the Go 1.27.4 toolchain module on `PATH`;
  - a `flock`.

  `--cpp` is already built there.
- **Records in `inputs/u3/`:**
  - `brief_u3.md` (implementer brief; binding);
  - `lead_log.md`: the environment, the C10 ruling and the web lockfile;
  - `report_layer1.md`, `report_layer2.md`, `report_layer3.md`: each with the lead check, the rulings, the mutant
    tables and the layer debts.
- **Evidence:** logs, mutant copies and `mutate.sh` for layers 1-3 are in
  `/home/jo/rf/ragflow-go-lab/build-wp17/u3-evidence/`.
- **Ledger:** checkpoint at the top of `docs/develop/go_migration_execution.md`.

## Next, in order
1. **U3 layer 4:** `service/{dataset,document,file,chunk,nlp,datasetartifact}` and the rest of `service/*`.
   - Spawn a **fresh** `implementer`. The old one's context was spent.
   - Brief: `brief_u3.md` plus this handover, the three layer reports (debts, rulings) and the C-row table in
     `inputs/u2/report_u2_done.md`.
   - **Carried debts into layer 4:**
     - `chunk_image_restore_test.go` (C26);
     - the `service/document` and `service/dataset/search.go:303` compile errors;
     - C12's service half (`kbFileRows` `ownerUserID`, DK);
     - C13 (`common.SplitCombinedMetadataValues`, the `patchDocumentMetadata` lease check);
     - C14 (`storage.RemoveBlob`);
     - C15 (`file_move_unique_test.go`, `file_delete_toctou_test.go`);
     - C21; C38; C39; C45; C9 (confirm at compile);
     - C46 `file_commit_page_test.go` (`newPageCommitTestDB`);
     - `failingObjectCheckStorage`;
     - the RV-4/L34 hunk, with the `document_dataset_update_test.go` rows taking the tag's form;
     - the layer 4a/4b items in `report_u2_done.md`, including `markWikiDirty`'s 5-argument call sites (U1).
   - Then layer 5:
     - the C23 handler half (`forkBody = nil`, `handler/chat_session.go`);
     - the admin compile and run, including the edited `admin/user_delete_test.go`;
     - `handler/chat_session.go:254` keeps mapping the channel refusal;
     - C1, C16, C17, C19/C20 pins, C40, C41, C42 (`chunkcache`), the C46 router wiring.
   - Then layer 6:
     - C2;
     - C4;
     - C8;
     - the P-M6c cmd half: `runServer --migrate` must call `Migrate` unconditionally (now gated by `NeedsMigration`,
       `cmd/ragflow_server.go:536-549`);
     - `ServerTypeStandalone` in `checkForkMode`;
     - the heartbeat starter (untagged lab file in `server/bootstrap`, 4 call sites, pin);
     - layer 6's items.
   - Then layer 7 (web): stage the lock from `/home/jo/rf/ragflow-go-lab/web/deps-e0aeecf4/package-lock.json`, and use
     that dir's `node_modules` for jest.
2. **The rest of U3:**
   - the full unit tier, every tagged tier (`-run '^$'`), the MySQL tier;
   - web oxfmt, jest, tsc (baseline 66) and lint;
   - help for each mode, and `ld.lld`;
   - `dropped_lines.py` with the `splitlines` fix;
   - the `go_lab_rebase_prompt.md` updates;
   - the merge commit.
3. **Diff review** (§8 binding): Neon on `git show --remerge-diff`, plus one astra pass on the lock and transaction
   files.

## Binding carried forward
- Everything in the earlier handovers' "Binding carried forward" sections.
- **Lead process that worked:** one implementer, one layer per round, through SendMessage.
  - The implementer reports as reply text. The Write tool refuses subagent report files, so the lead saves each report.
  - The lead re-runs the layer's tests, then cuts a snapshot ref, then commits the docs.
- **Read per-package `ok`/`FAIL` lines.** The `integration`/`manual` runs and the `mysql` runner always return rc 1
  from `internal/deepdoc/native` (missing gitignored fixtures).
- **Known tier gap:** MySQL pins that need CREATE DATABASE always skip on this tier. Among them are
  `TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL` and `TestConcurrentUserDeletesRetryAGapDeadlockOnMySQL`.
  Report this in the U3 DONE.
- **U14 items found in U3:**
  - `go_lab_rebase_prompt.md:996-1053,2862,2897` name the old migrate-lock symbols and pins (map in
    `report_layer2.md`);
  - `migration/README.md` needs the lab hook;
  - the behaviour changes in plan §8 "U2 done".

## Process notes
- Use `/usr/bin/git` and `/usr/bin/grep` for evidence.
- Stage named paths only. `AGENTS.md` in the main checkout is not ours.
