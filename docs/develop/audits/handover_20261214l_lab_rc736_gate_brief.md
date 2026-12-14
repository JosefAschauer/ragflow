# Handover 2026-12-14l (lab session): RC-736 gate and brief reviewed; implementer next

This replaces 14k. Ledger 14l has the facts. Next free register number: **RC-741**.
- RC-739 is still reserved for the U1 keyword interim. Register it when U1 lands, together with the three register
  candidates at the end of `rc736_design.md`.
- RC-740 is registered (class A, test-only creator-scan pin).

The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## State

| Unit | State | Next |
|---|---|---|
| RC-736 design | Closed. The U2 bucket check is narrowed to the fork bounded read (`62275e8b0f`); the narrowing was confirmed by Terra r1 T13 | — |
| RC-736 gate `scripted_steps_20261212/rc736_gate.sh` | Written; base dry run ok on every key (au tolerates RC-740 by exact message). Keys: unit eu/qu/cu/du/hu/au/fu, it qi/ei/di/hi; `UNITS` per-unit filter; 55 mutants | Do not edit while a gate run is live |
| RC-736 brief `audits/rc736_implementer_brief.md` | Terra r1 folded (T1–T15); no r2 (X8 precedent) | Launch the implementer |
| Worktree `/home/jo/rf/ragflow_go-rc736` (branch `rc736/reads`) | At `62275e8b0f` (code = the spike), indexed | Brief step 1 fast-forwards it |
| RC-740 | Registered A; fix direction in the entry | A separate small unit after RC-736 |
| RC-738, RC-737, RC-732/734, X10, X8 follow-up | Unchanged from 14i | — |

## Next steps, in order

1. `daily_budget.py`.
2. Launch one **Sonnet** `implementer` (background) on `audits/rc736_implementer_brief.md`. Its prompt opens with the
   hard-facts pointer: the brief's "Hard facts" are verified at `62275e8b0f`, plus the code lookup rules (CodeGraph,
   Serena, Grep). It names the worktree, the gate and `$EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc736-evidence`.
3. On its report:
   - verify the gate's `ok` lines and the mutant tables yourself;
   - re-run `bash rc736_gate.sh go` and one `unit`/`it` key.
4. Diff review, round 1: Sol (TIER complex, because of the bucket check and the router). The brief names the bucket
   guard, the legacy generation query and the R11 signature constraint as explicit questions. Round 2: Neon.
5. Merge to the spike, then deploy per `reference_lab_go_binary_deploy.md`. Then the DONE smoke from the design:
   - one retrieval per test dataset;
   - a log scan;
   - an operator click on a fork chunk page and an image.
   Register RC-736 FIXED (B1 plain, B2, B3), and register RC-739.

## Notes

- `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
- `qdrant-go` is at `172.20.0.2:6333` (container IP only). Lab MySQL is reached via `docker exec
  ragflow-go-stack-mysql-go-1` with the golab secret.
- A Terra reviewer run takes about 10 min. Codex's verdict was BLOCK, and the reviewer agent moderated it to SHIP
  WITH CHANGES; every finding was real.
