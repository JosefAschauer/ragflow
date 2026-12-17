# Handover 2026-12-17k (lab session): RC-787 U1 closed; launch U2 and U3 next

This replaces 17j. The next free register number is **RC-803**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `python3 ~/.claude/tools/daily_budget.py` before every launch. At 17k: weekly 84 %, exit 0.

## Done this session

- **U1 is closed at `12b7d425a4`** on `rc787/u1` (worktree `/home/jo/rf/ragflow_go-rc787`). That commit stacks on
  `22f86d6575`. Use `12b7d425a4` as `<U1>` in both briefs.
  - **Sol r1 review:** SHIP WITH FIXES (`review_u1_diff_r1.md`).
    - All six deviations are accepted.
    - The `CheckDatasetLeaseTx` and `LockWikiDirtyForDeleteTx` contracts that U2/U3 rely on are spelled out there.
  - **Lead closures** (`u1_lead_closures.md`):
    - the `build.sh --go` build;
    - `--api`, `--admin` and `--ingestor` help;
    - LLD 20.1.8;
    - the Serena pass (no extra callback or method-value site).
  - **Fix round 1** (brief `brief_u1_fix_r1.md`; report section "Fix round 1" in `u1_impl_report.md`):
    - F1: the keeper's `expire` checks `stopped` under `k.mu`, with new cell K7 and mutant `ku-u1-expiry-ignores-stopped`.
    - F2: the G6 rival's errors are now asserted.
    - F3: W9's worker subtest snapshots the real publish state.
    - F5 and F6 are comments; the plan wording is corrected too.
    - F4 was not taken.
    - Gate green; mutants 28/28 KILLED (lead-checked `mutants.tsv`). Round-0 evidence is kept in
      `build-wp17/rc787u1-evidence-r0`.
  - **Neon r2:** SHIP, all six resolved, nothing new (`review_u1_diff_r2_neon.md`).
  - The gate (`rc787u1_gate.sh`) now carries K7 and its mutant.
- **Register:** RC-802 (prod C, lab D: a dataset delete leaves page-history bodies; Go keeps one bucket per dataset,
  and both delete paths remove it), commit `1bdef96332`. Prod has been told.
- Prod B1 build map r1 is FINAL (`f0dcc1192c` + §10): `rc788/b1` is stacked on `rc788/b4`, invariant 341.
- `Mythos_session` was still not listed at 17k, so the RC-798 plan request is still unsent.

## Next

1. **Launch U2 and U3 in parallel** (step 3 of 17j).
   - Create the worktrees `/home/jo/rf/ragflow_go-rc787u2` (`rc787/u2`) and `-rc787u3` (`rc787/u3`) from
     `12b7d425a4`. Run `codegraph init` and `index` in each.
   - Fill `<U1>` = `12b7d425a4` into `brief_u2.md` and `brief_u3.md`, set the gate's BASE, and commit.
   - Run the base dry run: `U=u2 BASE=12b7d425a4 CHECK_NAMES=0 bash rc787u23_gate.sh unit|it`. Skip the `go`
     step. Fill KNOWN_FAIL if anything is red.
   - Then launch two Sonnet implementers.
   - From Sol r1 for the U2/U3 fixtures: `CheckDatasetLeaseTx` with an empty token always refuses, so the fixtures
     need `dao.DB` set. The DC refusal under a live lease is the intended F6 path.
2. One Astra pass on the U2/U3 diff, on the narrow questions: the state machine, R3-3, and R3-4/R3-5 on populated
   tables.
3. **U4:** the register and the ledger.
   - Candidates: R2, R6, R8, R11, R12, R13 (operator OK) and the 3-timeout R10 correction. Check for duplicates
     first.
4. Optional, carried: a Sol review of the RC-783/796/797/798 and RC-777/334 entry text.

## Carried (unchanged)

- The K3, K4 and D10b timing margins (~200 ms) are not stress-tested.
- From 17j: RC-334 (e); RC-68's deferred live checks; RC-748/749's prod classes; RC-771's lab residual; the U7d D3
  mutant; RC-775's trigger items; RC-767's measurement (needs the operator's OK).
- The operator's `AGENTS.md` change stays unstaged.
