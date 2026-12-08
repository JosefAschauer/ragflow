# Handover 2026-12-08e (lab session): WP17 U3 layer 4 green; next is U3 layer 5

## State
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (branch `wp17/merge-v110`, HEAD `72032afa8`,
  `MERGE_HEAD` `43ee1ef65`).
  - The working tree equals the index.
  - The index is layer 4's result (tree `d31e6c512`).
- **Snapshots** (`write-tree` + `commit-tree`, parents `72032afa8` and `v1.1.0`; none of them is the merge commit):
  - `u2-snapshot`;
  - `u3-l1`, `u3-l2`, `u3-l3pre`, `u3-l3`;
  - `u3-l4a`, `u3-l4b-pre`, `u3-l4b-unit`;
  - **`refs/wp17/u3-l4` = `1d6344cd9`, the current one.**
- **Index danger, unchanged:** never run `merge --abort`, `reset`, `checkout`, `restore`, `stash` or `add -A` in the
  worktree. To recover: `git read-tree <snapshot>`.
- **Environment:** plan §8 "U3 environment". Every run goes through
  `docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh` (`build` | `test` | `mysql`).
- **Work area (durable, outside the repo):** `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/`.
  - `mutate.sh` is the overlay mutant runner; `MUT_ROOT` sets the output directory.
  - Logs and mutant copies for layer 4 are in `l4/`.
  - Layers 1-3 evidence stays in `u3-evidence/`.
- **CodeGraph:** `codegraph init` does **not** rebuild an existing index. Use `codegraph index <path>` (a full rebuild,
  about 50 s) or `codegraph sync <path>`. The worktree index was synced after round 2; run `sync` again before
  layer 5's impact checks.
- **Records** (`inputs/u3/`): `brief_u3.md` (binding; its scratchpad path is dead, so use `u3-work/l5/`),
  `lead_log.md`, `report_layer{1,2,3}.md`, `report_layer4_r1.md`, `report_layer4a.md`, `report_layer4b_r{3,4,5,6}.md`.
- **Ledger:** checkpoint at the top of `docs/develop/go_migration_execution.md`.

## Next, in order
1. **U3 layer 5:** `ingestion`, `syncer`, `agent`, `agentic_rag`, `handler`, `router`, `admin` and the other leaf
   packages.
   - Use a fresh `implementer`, and run round 1 as enumeration only, as layer 4 did.
   - Brief: `brief_u3.md` with the overrides stated in the prompt (work dir, report as reply text, current snapshot),
     plus this handover and the layer reports.
   - **Carried into layer 5:**
     - the C23 handler half (`forkBody = nil` on `channel_context`, `handler/chat_session.go`, both calls);
     - the admin compile and run, including the edited `admin/user_delete_test.go`;
     - `handler/chat_session.go:254` keeps mapping the channel refusal;
     - C1 (the `datasetOwner` check before `checkDocumentGraphWrite`);
     - C16 (helper `dataset.go:369-391`, `:544`);
     - C17 (the `apply` error at `fork_document.go:298`);
     - the C19/C20 pins;
     - C40 (`deep_read_paging_test.go:140`);
     - C41 (`nil_database_guard_test.go:62`);
     - C42 (`chunkcache.Store.DeleteMany` on the lab kvrocks client);
     - the C46 router wiring (`router.go:487`);
     - the 5a items: the DZ (a)/(b), DL, C20 and DR pins with mutants; E-e;
     - DR (`removeDroppedChunks`, `ingestion/service/doc_state.go`);
     - RV-4's fork PATCH pin (`handler/document.go` early return; the fork value outside the set is still refused).
   - **This list is not exhaustive.** The binding C-row table (`inputs/u2/report_u2_done.md`, "§4 C-row status after
     U2") governs layer 5's enumeration. For example, C6 (`vision_replay_manual_test.go:315`) and C32 (reword
     `errForkSettingsNotBackfilled`) are open there.
   - **New from layer 4:** expect latent failures in lab tests that call without an identity
     (`documentTestContext`-style), or on fixtures whose files or documents lack `UserID`/`CreatedBy`. These come from
     the tag's D4/D8 permission path. Enumerate before fixing.
2. **Layer 6:**
   - C2, C4, C8;
   - P-M6c: `runServer --migrate` must call `Migrate` unconditionally (`cmd/ragflow_server.go:536-549`);
   - `ServerTypeStandalone` in `checkForkMode`;
   - the heartbeat starter (untagged lab file in `server/bootstrap`, 4 call sites, pin);
   - layer 6's items.
3. **Layer 7 (web):** stage the lock from `/home/jo/rf/ragflow-go-lab/web/deps-e0aeecf4/package-lock.json`; jest uses
   that directory's `node_modules`.
4. **The rest of U3:**
   - the full unit tier, every tagged tier, the MySQL tier;
   - web: oxfmt, jest, tsc (baseline 66), lint;
   - help for each mode and `ld.lld`;
   - `dropped_lines.py` with the `splitlines` fix;
   - the `go_lab_rebase_prompt.md` updates;
   - **C45-init pin:** retrieval (`nlp/retrieval.go:584,939,1024`), `citation.go:65` and `chunk.go:1063` use the
     global `GetQueryBuilder()`, so the unpinned `InitQueryBuilder` site is the one retrieval relies on. Add a pin
     that reads the global's field boosts (`^10`/`^5`) or a source-shape pin, with the C45-init mutant;
   - the merge commit.
5. **Diff review** (§8 binding): Neon on `git show --remerge-diff`, plus one astra pass on the lock and transaction
   files. Layer 4 adds `dataset/crud.go` (DX order), `document/document_upload.go` (DK, C12-b) and
   `document/document_metadata.go` (C13-b). **Named question for Neon:** the Q3 ruling
   (`report_layer4_r1.md`) keeps `document_dataset_update_test.go:156` in the lab's form, which deviates from the
   reviewed RV-4 row ("the tag's test passes unmodified").
6. **RC-564 (register, class A provisional):** the batch metadata update reads by search and replaces wholesale. Prod
   re-reads by id inside the lock, so this is FORK-LOST in Go. Decide the class with the advisor or operator and name
   the fix unit (a by-id metadata read on the Go `Engine`). It is not part of the merge commit.

## For U14 (collected in layer 4; also in the round reports)
- **D4:** the fork dataset update no longer re-reads the KB or locks `user_tenant` (upstream `6a449a876`).
- **L34:**
  - an unknown `chunk_method` on the upstream PATCH is answered by the tag's registry (`unknown builtin
    parser_id: X`) and no longer joins the multi-field message;
  - a padded known name is accepted and stored trimmed;
  - RV-4's "the tag's test passes unmodified" holds except `document_dataset_update_test.go:156` (the lab's
    visual/presentation check answers first).
- **D8:** a tenant owner no longer deletes a member's file through these routes.
- **The tag's `IngestDocuments` check:** a connector owner outside the tenant is refused at auto-parse.
- **DK/C12-b:** a mapped upload whose dataset folder is gone fails with `ErrParentFolderGone` (service half; the DAO
  half was already in layer 2).
- **The lab's `setupServiceTestDB`** deviates from the tag's in its per-call DSN counter: a re-migrate of `user` on a
  shared SQLite DSN truncates the table (glebarez; tab in the `timezone` default, INFERRED).
- **Recorded gaps:**
  - C45-init has no pin;
  - docToRawMap `:580` (web upload) has no pin;
  - the C21 and sync-version pins are source-shape only (CE stubs are no-ops);
  - R4's EXPLAIN (`PLAN.md:272`) is still open;
  - documents with neither `user_id` nor `created_by` answer 500 on permission checks. Lab data has none
    (`inputs/u1/u1_lead_db_and_verification.md:50`: 116 document rows, `created_by` empty 0). The remaining risk is
    the sync writer, which sets `CreatedBy` only when `kb.CreatedBy` is set.

## Binding carried forward
- Everything in the earlier handovers' "Binding carried forward" sections.
- **Lead process that worked in layer 4:**
  - enumerate before fixing (one round lists every error or failure with its root cause, the lead rules, then fix
    rounds run);
  - stop a round at a clean staged point when a scope finding appears;
  - a fresh implementer when the last one's context is spent, briefed from the saved reports;
  - the lead re-runs every gate, takes a snapshot, saves the report with the rulings, and commits the docs.
- **Read per-package `ok`/`FAIL` lines:** `integration`, `manual` and `mysql` runs always return rc 1 from
  `internal/deepdoc/native`.
- **Known tier gap:** MySQL pins that need CREATE DATABASE skip on this tier (dao, service user-delete). Report this in
  the U3 DONE. `service/document` and `service/file` have no such skips.

## Process notes
- Use `/usr/bin/git` and `/usr/bin/grep` for evidence.
- Stage named paths only. `AGENTS.md` in the main checkout is not ours.
