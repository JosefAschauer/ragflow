# Handover 2026-12-09g (lab session): C2 done; U3 diff review r1 back; next is the fix batch (Phase A round 3)

Supersedes the "Next" section of 09f. The 09a-09f facts and operator decisions still hold:
- The U3 reviewer is sol, plus one astra pass (done).
- This line is the only lab writer and the only register writer.
- **Next free register number: RC-584.**
- Operator instruction (binding): finish U3 through the merge commit on `wp17/merge-v110`, and keep the seam tight.

## Done this session
- **C2:**
  - B0's conditions hold on T3 `3e38ece76`.
  - `refs/wp17/u3-end` = `e18f828b2` (create-only; parents `72032afa8`, `43ee1ef65`).
  - Log `build-wp17/u3-work/end/c2.log` (copy `inputs/u3/review/c2_check.txt`).
  - No code reads the two C1 doc paths, so rows 1-9 carry T2→T3.
  - `u3_end_gate_status.md` rev 3 (`eafe514b2`); it leads with row 3b (RC-583).
- **Diff review set-up** (`inputs/u3/u3_diff_review_brief.md`, `inputs/u3/review/`; `d82fb61a6`):
  - The remerge-diff of `refs/wp17/u3-end` covers 378 paths. The 117-path control holds.
  - It was split in code (`split.awk`) into S1 service, S2 platform, S3 ingest/agent/engine and S4 web; the two C1 doc paths are excluded.
  - Astra list: 23 production files (lock/tx literal in the HEAD..T3 diff, and lab-touched or with a remerge hunk).
  - **Seam check** (lead): `forkquery`/`forksettings` 6 files +10/−9, comment-only, forced by upstream buildguard. `vision_sidecar/` unchanged.
  - **Row 12 closed:** upstream `fae8c42b0` (#23073).
- **Review r1:** S1-S4 sol and the astra pass. Files `review_u3diff_{s1,s2,s3,s4}_sol_r1.md`, `review_u3diff_astra_r1.md` (wp17 plan dir).
- **Lead dispositions:** `inputs/u3/u3_diff_review_dispositions.md`:
  - a fix batch of 10 items (S2-F1 High; S3-C1/C2; S1-F2/F4/F3; tests S1-F6, S4-1, S2-F3, S2-F4);
  - pin gaps P1-P7 (P6 strengthen);
  - 8 register items;
  - recorded notes.

## Next, in order
1. **Lead reads first:**
   - S1-F3 (`sync_document.go:93-101`, `:435-448`, vs `go_lab_rebase_prompt.md:2786-2788`): fix or rule.
   - S2-F3 and S2-F4 at the code.
   - The astra out-of-scope item: upstream's retry branch no longer clears the Redis cancel flag. Is it a lab regression?
   - Then the advisor, on the fix batch's scope.
2. **Register:** RC-584 onward for the 8 register rows. Use the class rule in `feedback_fix_all_branch_bugs`; the prod-side reach line per memory.
3. **Fix plan** (units per CLAUDE.md first-shot rules; each fix carries a pin and a mutant by read-only overlay, never by editing the worktree; plan §0 index-danger rules apply: stage by name only, never reset/checkout/stash/add -A):
   - CodeGraph impact for each changed symbol.
   - A sol review of the plan.
   - One implementer in `/home/jo/rf/ragflow_go-wp17`, staging named paths.
4. **Freeze 3:**
   - `refs/wp17/u3-end-code-3`.
   - A3 rerun for any new dropped rows, then A5 if web changed (S4-1 does).
   - **All of Phase B on the new tree** (B1-B7, `bcheck.sh` with `T=<new>`).
   - The final snapshot needs a **new name** (`refs/wp17/u3-end` cannot move): `refs/wp17/u3-end-2`.
   - Gate status rev 4.
5. **Review round 2 (cap):** sol on the fix diff only (`git diff <T3> <new tree>`), not the whole merge again.
6. **Merge:** remove the `web/node_modules` symlink, then make the merge commit.

## Facts for the next steps
- The two S2 named-question gaps: P6 (`return err` with a nil `err` exits 0 on a standalone start under fork mode) is the only one with a real-behaviour effect.
- U13: the migrate lock name changed between HEAD and T3. Run `--migrate` once, with the old app stopped (PLAN §6 step 6).
- The raw Codex logs are in this session's scratchpad (temporary); the review files hold the findings.

## Not committed here
- `AGENTS.md` in the main checkout was already modified before these sessions; it is not ours.
