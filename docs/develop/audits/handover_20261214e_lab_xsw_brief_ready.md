# Handover 2026-12-14e (lab session): X-SW brief ready; X6 page revision 3

Replaces 14d. Next free register number: **RC-736**. The 12c rules still apply: scripted steps, `daily_budget.py`
at start, fan-outs and breaks, Sonnet for coding agents, Terra/Sol for round 1, Neon for round 2. Ledger 14e has the
facts.

## State

| Unit | State | Next |
|---|---|---|
| X-SW | Design revision 3 (Neon r2 folded; round cap). Gate `scripted_steps_20261212/xsw_gate.sh` (35 mutants, 17 ALLOW entries, KEEP counts 1/2, untracked check before mutants; `bash -n` ok, KEEP passes on base). Brief `audits/rc731_xsw_implementer_brief.md` (Terra brief r1 folded). Base dry run green for all five keys | 1. Launch one Sonnet `implementer` (background) with the brief path, the worktree `/home/jo/rf/ragflow_go-rc731xsw` and the code-lookup rules. It runs the fixed command list (step 1 fast-forwards the worktree). 2. Lead verify: rerun `xsw_gate.sh unit`, `go` and `mutants` and read the diff. 3. Diff review (Terra; the brief names no strong pass). 4. Merge and deploy (lab), then the deploy smoke in design §3: `rc731-evidence/repro_switch.sh` should return 200, plus the vision 0→1 check |
| X6 | Page revision 3 (`249ee0caf0`); all Neon r2 findings folded. Step 3.2 (MAP base compare, which replaces the X5 bump) is new at the round cap: it is the **binding narrow question of X6's diff review** (strong reviewer, concurrency) | Brief after X-SW merges |
| RC-732/733/734/735, X10, X8 follow-up | unchanged from 14d | — |

## Notes

- Neon allowlist: this session copied it to `/tmp/claude-1000/s/419258607119/scratchpad/neon_settings.json`; the
  14d copy is at `/tmp/claude-1000/s/368548778405/scratchpad/`. The X-SW r2 run took about 12 minutes and left the
  tree unchanged.
- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
- Unchanged: the orphan collection `…_d1dedb1d…` on qdrant-go (the operator's call); removable merged worktrees
  `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x2b`, `-rc650x3`, `-rc650x4`, `-rc650x5`, `-rc650x7`, `-rc650x8`,
  `-rc650x9`.
