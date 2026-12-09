# Handover 2026-12-09i (lab session): register done; next is the U3 fix plan

Supersedes 09h's "Next" step 1. 09h's step 2 onward and 09g's facts, constraints and steps 4-6 still hold.
- **Next free register number: RC-594.**
- Operator instruction (binding): finish U3 through the merge commit on `wp17/merge-v110`, and keep the seam tight.

## Done this session
- **Register** (`dcd987690`, plus a correction commit): RC-584 to RC-593.
  - The id map is at the top of the dispositions' "Bug register" table
    (`wp17_merge_plan_v110_20261207/inputs/u3/u3_diff_review_dispositions.md`).
  - Classes: RC-584 to RC-591 are C. RC-592 (S2-F1) and RC-593 (S1-F3) are B, in fix batch #5 and #6.
- **Prod reads** (read-only, under `timeout`):
  - RC-585: 7 `connector2kb` links, 0 cross-tenant.
  - RC-586: all 22 dialogs have `quote = true`.
  - RC-584 is the **same defect in prod** (the hook is identical, and the cap is 100).
  - RC-592 and RC-593 have no prod twin. Every `get_kb_folder` caller in prod goes through the typed `dataset_folder`. Prod's sync batches run one after another.
- **S2-F1 tag corrected** in the dispositions (tag-check row, batch #5 row, register row): the code is PRE-EXISTING, but the reach comes from the merge. HEAD's `InitDatasetDocs` returned once `.knowledgebase` existed, and the merge runs the per-dataset dedup on every listing.
- **Not sent to prod:** the protocol requires no lab→prod notice for new RCs. Prod reads the register. RC-584 is the prod-relevant one, so mention it if prod asks.

## Next, in order
1. **Fix plan** (09g step 3) for the 10-item batch in the dispositions' "Fix batch after the tag check", in units per the CLAUDE.md first-shot rules.
   - Impact analysis first:
     - CodeGraph for `MarkCompletedIfGeneration`, `completeOrSettle`, `ensureSyncDocumentPostWrite`, `newAFileFromDataset`, `mergeDuplicateFoldersTx` and `failVisionGenerationChanged`;
     - Serena for callbacks.
   - Batch #5 adds a **refusing type check in `mergeDuplicateFoldersTx`**. The plan lists every caller it reaches (`MergeDuplicateFolders` from the container-level dedup in `InitDatasetDocs` included), and each caller is in scope or the guard is narrowed.
   - Each fix gets a pin and a killed mutant by read-only overlay.
   - Plan §0 index-danger rules apply. No new lock, query or reorder.
   - S1-F2's L108 text goes in the same change.
2. **Sol review of the plan**, then one implementer in `/home/jo/rf/ragflow_go-wp17`.
   - The review brief names RC-592 and RC-593 each as its own question (ride-along rule).
3. **Fix unit DONE** includes:
   - RC-592 and RC-593 flipped to FIXED, each with its rebase-prompt entry;
   - RC-593 closing `go_lab_rebase_prompt.md:2786-2788`.
4. Freeze 3, Phase B, round 2 (sol, fix diff only), merge: as in 09g steps 4-6.

## Not committed here
- `AGENTS.md` in the main checkout was already modified before these sessions; it is not ours.
