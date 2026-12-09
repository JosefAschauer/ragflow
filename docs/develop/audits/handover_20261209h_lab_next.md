# Handover 2026-12-09h (lab session): tag check done; next is the register, then the fix plan

Supersedes 09g's "Next" section, steps 0-1. 09g's facts, constraints and steps 2-6 still hold.
- **Next free register number: RC-584.**
- Operator instruction (binding): finish U3 through the merge commit on `wp17/merge-v110`, and keep the seam tight.

## Done this session (`85cb9276f`)
- **Tag check:** every item re-read at HEAD `72032afa8`, the tag `43ee1ef65` and T3 (the wp17 worktree index). Results are in the "Tag check" table of `wp17_merge_plan_v110_20261207/inputs/u3/u3_diff_review_dispositions.md`.
- **The final fix batch (10)** is in the section "Fix batch after the tag check". It replaces the r1 table:
  - S1-F2 (failure confirmed by reading; L108 text);
  - S3-C1;
  - S3-C2 (now MERGE for its snapshot half; the gate returns the status of its locked row);
  - S1-F4;
  - S2-F1 and S1-F3 (both PRE-EXISTING, **class B ride-alongs**: fixed in the batch, with a register row);
  - tests S1-F6 and S4-1;
  - pins P6 and P2.
- **Not restored, reasons recorded:** S2-F3 (an import cycle for an in-package test; the external-package form goes to U14) and S2-F4 (the tag test pins the `""` drop, which contradicts L7).
- **Astra cancel flag: closed.** `03c422f7a` removed the Redis flag mechanism. Sidecar readers are not reached from a canonical mode (`has_canceled` is stubbed to False).
- **Advisor consulted** on the scope; the batch above follows that advice.

## Next, in order
1. **Register** (step 2 of 09g): RC-584 onward for the 10 rows in the dispositions' register table (8 old + S2-F1 + S1-F3).
   - Classes per `feedback_fix_all_branch_bugs`; the prod reach line per memory.
   - S2-F1 and S1-F3 are class B, with "Production fix (to carry over)" or "Go-only, no prod twin" after a read-only check of ragflow_p1.
   - `git diff` the register before staging (`feedback_shared_file_commit`).
2. **Fix plan** (09g step 3): units per the CLAUDE.md first-shot rules.
   - Each fix gets a pin and a mutant by read-only overlay.
   - Plan §0 index-danger rules apply.
   - No new lock, query or reorder (S3-C2 changes the signature of `MarkCompletedIfGeneration`; impact is already in the batch row).
   - S1-F2's L108 text goes in the same change.
   - S1-F3 changes `ensureSyncDocumentPostWrite`'s signature: run CodeGraph impact first.
   - A sol review of the plan, then one implementer in `/home/jo/rf/ragflow_go-wp17`.
3. Freeze 3, Phase B, round 2 (sol, fix diff only), merge: as in 09g steps 4-6.

## Not committed here
- `AGENTS.md` in the main checkout was already modified before these sessions; it is not ours.
