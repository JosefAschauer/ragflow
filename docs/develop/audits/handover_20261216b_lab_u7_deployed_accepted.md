# Handover 2026-12-16b (lab session): RC-649 U7 deployed and accepted; next V8 records

This replaces 16a. The next free register number is **RC-775**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `daily_budget.py` before every launch. At 07:31Z it said ok: weekly 67 %, headroom +14.8.

## Done this session (record: `audits/rc649_u7_deploy_20261216/results.md`)

- **Review cap:** defaulted per the cap rule, with no third round; the gaps bind V8. **The operator has not been told
  yet: say it in the first report.**
- **Rollback premise checked:** `migrateQueueCounter` is a fork step with no version bump; the column is `NOT NULL
  DEFAULT 0`. Binary-only rollback is sound.
- **V4:**
  - M2 `1fdd1c106b` (trunk merged into `rc649/u7` again); the non-docs diffs to `3890c2615b` and to `4f5afaead1` are
    both empty. Trunk was fast-forwarded to M2; `f2f7bf762c` and `e8e068dbea` are docs on top.
  - Binary `bc9f9f71…`: LLD 20.1.8, help ok for 4 modes.
- **V5 window** (07:31:43Z-07:32:19Z):
  - dump `backups/ragflow_go.pre-rc649u7-20261216T073143Z.sql.gz`;
  - migrate added `last_queue_position`, behind=0;
  - api, ingestor and admin each run `bc9f9f71…`, RestartCount 0;
  - old binary `1110a8b4…` in `backups/ragflow_server.pre-rc649u7-20261216T073143Z`.
- **V6:**
  - **A-T PASS 13/13, A-D PASS 9/9, A-F PASS 8/8** (completion side only; the stale-repair pair is pin-only).
  - Smoke and the log scan are clean.
  - Terra review r1: SUPPORTS WITH CAVEATS, folded (`v6_review_r1.md`).
- **The A-D harness bug was fixed.** Under `pipefail`, `kclines` failed on an empty api window. The second A-D run
  reused d6 `16f12e7c…`, which is now deleted.
- **V7:** max hold hi 1.11 s, far below 25 s, so the trigger does not fire. This is a lower bound from stub fixtures.

## Next, in order

1. **V7 final.** Once the sampler process is gone (it ended about 08:07Z), run
   `python3 -I audits/rc649_u7_deploy_20261216/v7_holds.py <evidence>/v7/holds_v6.tsv > <evidence>/v7/holds_v6_final.txt`.
   Confirm max hi < 25 s and put the final line into results.md.
2. **V8 register** (`git diff` before staging; a separate commit). Each item:
   - **RC-649:** U7 FIXED in lab (deployed `bc9f9f71`, M2 `1fdd1c106b`, acceptance in results.md).
     - The stale-repair `D, C` pair is pin-only (U7b P2/P6/P8a-e): it is unreachable by an API re-parse (R2-F1).
     - A-T, A-D and A-F show the effects visible at return. The in-transaction property rests on the pins.
     - Update the "State 2026-12-13" line (register ~:12099), and the Open B lists (~:319, :327, :342) for RC-649
       U7, RC-652, RC-654's second half and RC-653's residual. Read each entry before moving it.
   - **RC-762 and RC-763:** they say "DONE when `rc649/u7` merges" (register ~:13493 and :13505), and it has now
     merged.
   - **RC-767:** add the V7 result as a lower bound. The trigger stays armed. **Ask the operator** whether to measure
     on `music`: its compile uses real, paid models.
   - **RC-775 candidate (review F1, lead-verified):** after the hard delete of d6, two MAP rows
     (`wiki_map_cache:<doc>` and `wiki_map_active:<doc>`, `available_int` 0, `source_doc_ids=[doc]`) remain in W's
     collection (`v6/ad/snap_after.json`).
     - Find the writer and the delete path: `wiki_map_store.go:85/:296`, and the document delete in `document_crud.go`.
     - Decide whether they are intended residue, a leak, or pre-existing. A-D's plan checks did not cover them.
     - Then check prod, and give it a class.
3. **Design record:** correct OQ-U7-1 and B8 in `rc649_u7_design_20261214.md`. Fork completions with stale rows are
   not "the common case": on the API re-parse they cannot occur (16a "Checked after the commit").
4. **Ledger** (`go_migration_execution.md`, latest first): a 16b checkpoint. Then RC-383 is next.

## Carried

- RC-68's deferred live checks at P-SYNC.
- RC-748 and RC-749: their prod classes.
- RC-771's lab residual.
- The optional U7d D3 mutant.
- Worktree cleanup: the 14u list, `-rc68r1` and now `-u7` (merged).
- MEMORY.md compaction is due.
- The operator's `AGENTS.md` change stays unstaged.
- Script hardening that was not folded: review F5, F6, F8, F10.

## Notes

- **setsid detaches:** `setsid nohup … ; echo EXIT` records setsid's own exit. Watch the script's pid instead.
- **Evidence:** `/home/jo/rf/ragflow-go-lab/build-wp17/u7deploy-evidence/`. The A-F samples, the claim lines and the
  stub ends are under `v6/`.
