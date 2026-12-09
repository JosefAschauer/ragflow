# Review brief: WP17 U4 enumeration, round 2 (the cap) (TIER: regular, gpt-6.2-sol, read-only)

## Hard facts (lead-verified this session)
- Repository: `/home/jo/rf/ragflow_go` (docs). Code lives in the worktree `/home/jo/rf/ragflow_go-wp17`, branch
  `wp17/merge-v110`, base `4d904b8ed` (the v1.1.0 merge commit, not pushed).
- **An implementer is committing M3 in that worktree while you review.** It changes
  `internal/permission/policy.go`, adds `internal/permission/m3_lab_test.go`, and edits L29 in
  `docs/develop/go_lab_rebase_prompt.md`. Read every file as `git -C /home/jo/rf/ragflow_go-wp17 show 4d904b8ed:<path>`,
  never from the working tree. At `4d904b8ed`, `internal/permission` is byte-identical to tag `v1.1.0`.
- CodeGraph: the worktree has its own index (`codegraph callers|impact`, run from the worktree). The index may show
  the M3 edits. Confirm line numbers with `git show`.
- Round 1: `docs/develop/audits/wp17_merge_plan_v110_20261207/review_u4enum_sol_r1.md` (REVISE, F1-F13). Dispositions:
  `inputs/u4/review_enum_dispositions_r1.md`.
- **Fixed rulings; do not re-litigate them:**
  - PLAN §1 D8 (line 74), including the F1 ruling: C3/C4 keep `IsJoinedTenant` as lab code, the third D8 exception;
  - PLAN §7 U4 (line 333);
  - PLAN §8 "RV review r1";
  - the dispositions file.
- r2 diff: `git -C /home/jo/rf/ragflow_go diff 84c0ab38c ea84fc41f -- docs/develop/audits/wp17_merge_plan_v110_20261207/`
  (`enum_u4.md` r1→r2, plus four PLAN text amendments marked "U4 enum r2").
- Neither you nor the lead may edit files in either tree. You write only your findings file.

## Your task (scoped to the r1→r2 delta)
1. **Dispositions applied:** is each of F1-F13 applied in r2 as the dispositions file says? List each F with
   APPLIED / NOT APPLIED / WRONG.
2. **Mutants (§6):** for each row, does the named mutant edit shipped code and actually turn that pin red? Trace each
   one at the cited code. Round 1 found four mutants that could not go red. Report any that still cannot.
3. **§5 placement (F5/F6):**
   - Does one scope value reach `params.DocIDs`, `Register`, the frame and `checkScope` (`route.go:658-669, 678,
     723-730, 782`)?
   - Does answering the empty 200 inside `retrieve`, after `:698-721` and before `Register`, change any answer other
     than the one RV-1 rules on?
4. **§3 blank inputs (F4):** is the blank-`kbID` guard placed so that `Shell.serve`, `Handler.Upstream` and C5 each keep
   their former answer?
5. **New claims in r2:**
   - only the MCP read scope reads the ctx tenant (`policy.go:310`);
   - the `update_test.go` correction;
   - the test lists in §2.
   Verify each.

## Rules
- Impact first: `codegraph callers` for `DatasetReadable`'s future call sites (`DBStore.Accessible`,
  `Registry.Recheck`) and for `Shell.retrieve`. Add an "Impact checked" section.
- Verify every claim against code with file:line. No finding without evidence.
- Report each finding as UNIT, VERDICT (BLOCKER / CHANGE / NIT), REASON, EVIDENCE, SCOPE.
- Write findings incrementally to `docs/develop/audits/wp17_merge_plan_v110_20261207/review_u4enum_sol_r2.md`. This is
  the last round. End with ACCEPT / ACCEPT-WITH-CHANGES / REVISE, and give the remaining risk, each item marked as a
  regression or pre-existing.
