# Handover 2026-12-08c (lab session): WP17 step 2 U2 done; next is U3

## State
- **U2 is done.** The v1.1.0 merge is resolved and staged in `/home/jo/rf/ragflow_go-wp17` (branch
  `wp17/merge-v110`, HEAD `72032afa8`). It is **not committed**: the merge commit is U3's.
  - DONE check (lead): 0 unmerged paths, 0 marker lines, `git diff --cached --check` clean, 117/117 checklist rows.
  - The worktree's CodeGraph index was re-initialised after the markers were gone.
- **Records:**
  - plan §8 "U2 done" (`docs/develop/audits/wp17_merge_plan_v110_20261207/PLAN.md`);
  - `inputs/u2/`: `overrides.md`, `checklist.tsv`, the nine `report_layer*.md` files, and `report_u2_done.md`, which
    holds the consolidated U3 order.
- Ledger checkpoint at the top of `docs/develop/go_migration_execution.md`.
- **DANGER:** the edits made outside the hunks exist only in the git index. They include the G1-a hook, the G1-b
  lock, the DZ sweep, the DC helpers, the user-delete pre-stage, `runServer`, and the D3b web files and locales.
  `git rerere` does not record them.
  - Never run `git merge --abort`, `reset`, `checkout`, `restore` or `stash` in the worktree.
  - When U3 needs a checkpoint, commit the merge (a WIP merge commit is fine) rather than risk the index.
  - **Recovery point:** `refs/wp17/u2-snapshot` = `0a16d9d0f`, the resolved tree with parents `72032afa8` and
    `v1.1.0`. It is not the merge commit; HEAD, the index and `MERGE_HEAD` are unchanged. The restore steps are in
    `report_u2_done.md` "Recovery point".
- **The out-of-hunk edits are audited** against `--remerge-diff`: all 34 extra files are named in the layer reports.
  The non-content paths were checked against the index (6 = HEAD, 5 absent).
- **`report_u2_done.md` holds the §4 C-row status table** (done, partial or open for each row) and the deduped U3
  items. **U3 works from that table, not from §4 directly.** C30 (DS) is done: re-applying it would put a second lock
  on a non-reentrant mutex.

## Next, in order
1. **U3** (plan §7 U3). Its inputs:
   - the §4 C-rows;
   - the "U3 items" of every layer report;
   - the U1 items (`handover_20261207zzzzzzzzz_lab_next.md` "Next" 3);
   - the RV-4 L34 hunk, with the `document_dataset_update_test.go` rows going to the tag's;
   - the U0 compile breaks (P-M2b `ownerUserID`, P-M6c retarget);
   - the layer-6 ruling: `ServerTypeStandalone` joins `checkForkMode`.

   Follow the order in `report_u2_done.md`. The MySQL tier must run. Every new pin gets a mutant. **First open item:**
   C10, `user_delete.go` h5. It dropped the document-object probe, citing res and L104. Verify it against HEAD's
   `TestDeleteUserStopsOnStorageCheckError`/RC-507 before declaring that test obsolete.
2. **Diff review** (§8 binding): Neon reviews the hand-resolved delta (`git show --remerge-diff` once committed), and
   astra makes one pass on the lock and transaction files. Those are: crud, user delete, `addFileFromKB`,
   `ensureKBFolder`, `ingestion_service` + `fork_document.go` (DZ/DL), and `migration/lock.go` + `fork_steps.go`.
3. **U4**, as in the previous handover.

## Binding carried forward
- Everything in the previous three handovers' "Binding carried forward" and "Operator items" sections.
- The recorded behaviour changes for U14, listed in plan §8 "U2 done".
- Implementer facts:
  - Its scratch resolver and specs are in the old session's scratchpad, which is not durable.
  - Subagents cannot Write report files there; the lead saves each report.

## Process notes
- One `implementer` worked layer by layer through SendMessage, and the lead checked each layer itself. This worked
  without a stop.
- Use `/usr/bin/git` and `/usr/bin/grep` for evidence. Stage named paths only. `AGENTS.md` in the main checkout is
  not ours.
