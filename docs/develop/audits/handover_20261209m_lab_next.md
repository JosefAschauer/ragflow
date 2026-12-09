# Handover 2026-12-09m (lab session): U4 in progress: step 1 done, enumeration r1 dispositioned

Supersedes 09l. 09l's "Not verified / carried" items still hold (RC-603 open; web jest symlink; `AGENTS.md` not ours).
- **Next free register number: RC-609** (none used this session).
- Neon is out of quota until about 2026-12-12 23:00Z, so reviews use codex sol (`codex-code-reviewer`, TIER regular).
- Lab Neon/sol run count: one sol run this session (enum r1). Its quality was good: 13 findings, the 4 load-bearing ones
  lead-verified, no false claims found.

## Done this session (all records in `docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u4/`)
- **U4 step 1** (`step1_m3_at_tag.md`):
  - M3 at the tag breaks 0 upstream tests.
  - Owner-path and listing-arm reach controls are both red, so the tests exercise both hunks.
  - The merged tree with M3 overlaid passes: 189 `ok`, 0 FAIL.
  - **M3 stays a lab check.** The hunks are in `build-wp17/u4-work/step1/m3.diff` and `policy.m3.go`.
- **Enumeration** `enum_u4.md` (r1), reviewed by sol: REVISE (`../../review_u4enum_sol_r1.md`).
- **Dispositions** `review_enum_dispositions_r1.md`, advisor-checked. Key rulings:
  - **F1:** C3/C4 (tenant-to-tenant model-provider checks) keep `IsJoinedTenant` as lab code. This is the third D8
    exception, now in PLAN §1 D8. Prod has the admission; CE upstream refuses it.
  - **Deletion list:** `KnowledgebaseDAO.Accessible`/`AccessibleE` and `GetJoinedTenantIDsByUserID` only.
  - **The probe red list** (callers on the checker, overlaid): 1 golden case (`team dataset, tenant disabled`, M4) and
    7 tests whose fixtures lack the tenant-owner row (M6 path, fixture fix). Nothing is unmapped, so D8's flip
    condition is not hit. The probe files are `build-wp17/u4-work/probe/{store,registry}.go`; the
    `forkquery.DatasetReadable` helper is there.
  - F3-F13 are accepted, with the changes listed in the file. F9 drops the `Upstream` attach as a PLAN-text deviation;
    the `Shell.serve` attach stays. F8: M2 is not a deviation in `!ee` (pin it as "denied").
- PLAN §7 U4 row points at these records.
- Throwaway worktree `/home/jo/rf/ragflow_go-u4tag` (detached at the tag, M3 edit plus an untracked script). Remove it
  with `git worktree remove --force` once nothing needs it.

## Next, in order
1. **Revise `enum_u4.md` to r2** per the dispositions (§2 columns, §3 blank id, §4 replaced by the F1 ruling, §5
   F5/F6/F7/F9, §6 pins F7/F8/F10/F11/F12/F13). Then **sol r2 (the cap)** with the same brief shape
   (`review_enum_brief.md`), scoped to the r1→r2 delta.
2. **In parallel (advisor):** brief the implementer for **M3 alone** in `/home/jo/rf/ragflow_go-wp17`:
   - the two hunks (`m3.diff`);
   - pins M3-a (by id, private), M3-b (in `permission` against `QueryScope`), M3-c (document kind) and M3-ctl, each
     with a mutant, in lab-only test files;
   - the L29 text in the same commit.

   Runner: `inputs/u3/wp17run.sh` (root `build-wp17`). The brief needs the hard-facts block (CLAUDE.md first-shot
   rules). Don't run overlay probes on that worktree while the implementer edits it.
3. Then the callers/RV unit from the r2 enumeration. After that: U10, U11, U12 (reindex needs the operator), U14, U13a,
   U13, U15.
