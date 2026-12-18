# Handover 2026-12-18f (lab session): RC-798 plan accepted, implementation next

This replaces 18e. **The next free register number is RC-814.** The 12c rules still apply. Run
`python3 ~/.claude/tools/daily_budget.py` before every launch (18f: weekly 93 %, exit 0).

## Done this session

- Prod relay 18d (RC-807 reach update) is in the register (`53ad7e5790`). Prod C is proposed; lab D stands. Acked.
- Prod relay 18f is registered as **RC-812**, the GaussDB/Infinity delete swallowing its failures (`3bce5826b5`):
  - prod C, lab D;
  - the Go Infinity `DeleteChunks` twin is latent (`internal/engine/infinity/chunk.go:863-867`). Acked.
- **Operator 18e: RC-798 is planned in the lab session**, not by `Mythos_session`. Plan
  `docs/develop/audits/rc798_deactivation_revocation_20261218/plan.md`, **r2 accepted** (`81d6b00731`). The Sol r1
  review is ACCEPT-WITH-FIXES, all six findings applied; the record is `review_r1.md` next to the plan.
  - F1: `resolveAPITokenIdentity` refuses `IsActive != "1"`.
  - F2: the forkquery `DBStore.authUsers` query adds `is_active = '1'`.
  - F3: the `completePasswordLogin` WHERE adds `is_active`.
  - F4: the admin writers W1–W3 become column-scoped `Updates`. W4 (unrouted) and `UserDAO.Update` (`Save`) are
    deleted, and `admin.GetUserByToken` (0 callers) is deleted.
  - F5: `ResolveAccessToken` also refuses inactive users.
  - The pins are P1–P5, P7a–c, P8 and P9, each mutation-tested, plus controls. P7 and P8 need a read/write seam.
- **RC-813** was registered (lab C): the full-row `Save` in the admin user writers can re-activate a deactivated
  user. It is fixed in RC-798's unit as F4.

## Next (in this order)

1. RC-798 implementation:
   - Brief the `implementer` agent (Sonnet by default). Give it the hard-facts block from the plan and a worktree
     `/home/jo/rf/ragflow_go-rc798` (no `isolation: worktree`), then run `codegraph init` on the worktree.
   - Name the `production-change` skill, the AGENTS.md digest and the scripted-steps form (setup script and
     stop-on-failure command list).
   - Record F1–F5 in `docs/develop/go_lab_rebase_prompt.md` in the same commit as the code.
   - Then a Sol code-diff review (TIER regular; one narrow Astra pass only if the F3/F4 race code warrants it),
     merge to spike, and the `--api`/`--admin` help.
   - Run the pre-deploy read-only count:
     `SELECT COUNT(*) FROM user WHERE is_active <> '1' AND access_token NOT LIKE 'INVALID_%'`.
   - Deploy and push need the operator's OK.
2. After RC-798 lands, relay its shape to prod (prod has RC-798 latent B in its security plan, and RC-813's
   prod twin is the `user.save()` re-activation already recorded under RC-798).
3. Then 18e's item 2 onward: the K3/K4/D10b timing margins (delay overlay), the phase-2 first-take deadlock pin and
   the RC-804 handler twin (needs an `engine.Get()` test seam); the 17j list re-check; and the carried nits and the
   `forkrun` flake.

## Standing

- Prod's next item is RC-807 (its fix unit). Expect relays.
- The operator's `AGENTS.md` change stays unstaged.
- Test runner: `WT=<tree> bash docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh test …`.
