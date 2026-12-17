# Handover 2026-12-17q (lab session): RC-805 registered; fix design closed at Astra r1

This replaces 17p. **The next free register number is RC-806.** The 12c rules still apply: scripted steps, Sonnet
for coding agents, Terra or Sol for round 1, Neon for round 2. Run `python3 ~/.claude/tools/daily_budget.py`
before every launch (at 17q: weekly 88 %, exit 0).

## Done this session

- **RC-805 is registered**, class A, with the tally re-counted: A 4, all 483. The entry is in
  `production_bug_register.md`, after RC-804.
  - The create without a knowledgebase check was already in the shared lease body at `6bcf7caf16`, but that body
    had no route caller in this tree (`BeginRestoreLease` has no non-test caller). RC-787's `crud.go:656` and
    `user_delete.go:322` made it reachable.
  - Prod: n/a. Prod has no compile scheduler rows and no delete lease, so no relay is needed.
- **Fix design:** `audits/rc787_kc_delete_fence_20261217/rc805_design.md`.
  - The take gets two phases, mirroring `publishEntry`. A miss triggers a new transaction that reads the
    knowledgebase row `FOR SHARE`, then inserts the kc row, locks it and re-checks the takeover.
    - If the knowledgebase row is gone, the take returns the new sentinel `ErrDatasetGone` and writes nothing.
  - The dataset route answers `nil, nil` (a success), and the user route skips the gone id.
  - The design has a consumer table (§3), cells L6, L6m, L7m and X5, five mutants, a blast-radius step for the
    test fixtures (§5), and a landing order on the owning branches (§6).
- **Astra r1** (`review_rc805_design_r1.md`): SHIP WITH FIXES, with no lock cycle found and the gone answer judged
  sound. The lead verified F1-F3 against u5 and folded them into the design: the `LockWikiDirtyForDeleteTx`
  consumer row, L7m with a phase-2 test hook, and two more mutants. The review is closed at r1.
- `m0_shape_table.md` §3.1 and §6 now point to the design. X3/X4 outcomes are unchanged, but their mechanism text
  describes the tree before the fix.
- Commits on spike: `b69fdd0445` (register, design, table pointer) and this handover's commit (r1 fold, the
  review file and this handover).

## Next

1. **Implementer brief for RC-805** (Sonnet, scripted steps) per design §6:
   1. **u1:** the API change, L6, L6m and L7m, the §5 fixture seeds, and the three `kc-u1-…` mutants. The
      blast-radius list is measured first: apply the change, run the kc and task packages, and list the failures.
      A failure that needs an assertion change stops the unit.
   2. **u2 and u3:** merge the new u1, then add the consumers. The gate's `BASE` moves to the new u1 head.
   3. **u5:** re-merge u2 and u3, then add X5 and the two `di-u5-…` mutants.

   Then the implementer review: Terra.
2. **Gate edits** per table §6 (lead), with X5 and the new mutants included. Then the u5 base dry run
   (`CHECK_NAMES=0`, full `unit` and `it`) and `KNOWN_FAIL`.
3. M0 implementer (X1-X4 + A1 + the two M0 mutants). It can share the u5 step with item 1.3, or run after it.
4. Then M1-M5 per `merge_plan.md`, and the lab deploy after that. Before the deploy, run a read-only lab count of
   kc rows that have no knowledgebase row (pre-existing orphans; design §7). Push only with the operator's OK.

## Carried (unchanged from 17p)

- The K3/K4/D10b timing margins are not stress-tested; the populated-table lock plans are not measured; the U11c
  fork-guard release has no pin.
- `codegraph sync` in `-rc787u3`. Keep the untracked `.serena/` in the rc787 worktrees out of staging.
- The 17j carried list: RC-334 (e), RC-68, RC-748/749, RC-771, the U7d D3 mutant, RC-775 and RC-767.
- `Mythos_session` was not checked, and the RC-798 plan request is still unsent.
- `BeginRestoreLease` and `TouchRestoreLease` have no non-test caller in this tree. Whether they are dead API is
  open and outside RC-805.
- The operator's `AGENTS.md` change stays unstaged.
