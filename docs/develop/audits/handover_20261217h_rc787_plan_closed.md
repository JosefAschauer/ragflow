# Handover 2026-12-17h (lab session): RC-787 plan closed at r2.1, U1 next

This replaces 17g. The next free register number is still **RC-799**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `python3 ~/.claude/tools/daily_budget.py` before every launch. At 17h: weekly 81 %, exit 0.

## Done this session

- **Neon round 2** on plan r1: REWORK, findings N1-N8, all lead-verified (`review_r2.md`, `c16d528bb6`).
- The operator chose **(b)**: fold N1-N8, then one narrow round 3.
- **Plan r2** (`47a3a9ce18`), plus lead and advisor fixes (`80c1f22bde`):
  - `touchDatasetLease`, which does not re-arm a lapsed lease and does not rely on `RowsAffected`;
  - primary-key locking for the dirty reads (lab EXPLAIN on an empty table proves nothing);
  - a lease check in the dirty-write fence;
  - the two-phase creation guard;
  - the keeper's `Add`/`Finish`/`Release`.
- **Neon round 3**, an attack brief: SHIP WITH FIXES, R3-1 to R3-9, all lead-verified. Folded as plan §2.5 (binding)
  → **plan r2.1** with `review_r3.md` (`ecbacfca1a`). The review rounds are closed.
- Neon runs: r2 568 s and r3 726 s. Both had 0 denials and 0 web searches, and left the tree unchanged. Every
  finding was valid. r3's unique finds were the import cycle on `ErrDatasetChanged` (R3-1) and the raw-ctx steps
  (R3-2).

## Next

1. **U1.** The Sonnet `implementer` builds U1 in the new worktree `/home/jo/rf/ragflow_go-rc787`. Do NOT use
   `isolation: worktree`; run `codegraph init` there first.
   - Brief: plan §2.1 + §2.5 (R3-1, R3-3, R3-5, R3-7, R3-8), pins per §3/§4 U1 row.
   - Files: `knowledge_compile` (restore_lease, keeper, wiki_dirty revoke/skip, scheduler publishEntry/EnsureScheduled),
     `internal/ingestion/task/knowledge_compiler_wiring.go` (fence lease check), and fixtures.
   - Test: `--test` on `./internal/ingestion/knowledge_compile/...` and `./internal/ingestion/task/...`, then
     `--test-integration` for the MySQL pins.
   - Every pin gets one mutant.
   - Scripted steps, stop on failure.
2. Then U2 and U3 in parallel (disjoint files), then one Astra pass on the U2/U3 diff. Its narrow questions are the
   state machine, R3-3 (the keeper under lock waits) and R3-4/R3-5 on populated tables.
3. U4: register and ledger, including R2, R6, R8, R11 and R12 as register candidates (check for duplicates first).
4. Optional, carried: a Sol review of the RC-783/796/797/798 and RC-777/334 entry text.

## Open question for the operator (carried)

- **RC-798:** fix it before go-live (A), or leave it at C? A fix plan routes to `Mythos_session`.

## Carried (unchanged)

- RC-334 (e).
- RC-68's deferred live checks.
- RC-748/749's prod classes.
- RC-771's lab residual.
- The U7d D3 mutant.
- RC-775's trigger items.
- RC-767's measurement (needs the operator's OK).
- The operator's `AGENTS.md` change stays unstaged.
