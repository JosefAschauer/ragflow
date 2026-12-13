# Handover 2026-12-13q (lab session): spike binary observed, X1b table/brief/gate under Terra r1

This replaces 13p. The next free register number is **RC-718** (RC-717 registered 13q). The 12c rules still apply: scripted steps;
`python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13q: day 1, ok); Sonnet for coding
agents.

## State

| Unit | Branch / commit | State | Where |
|---|---|---|---|
| Spike binary | `c5ce6f8265` (prod code = X1a merge) | built, LLD 20.1.8, `--help` for api/ingestor/admin/migrate observed. **Not deployed** | `build-wp17/bin-rc650x1a/ragflow_server` sha256 `29f6c545…b241b` |
| X3 admission | `rc650/x3` `9f6c2f99fc` | unchanged from 13p: review closed, merges with or after X5 (full lab-runtime sidecar suite first; register prose at 7774, 11574, 11984, 13193) | `build-wp17/rc650x3-evidence/` |
| X1b pins | spike `0bf5ff513f` (docs); worktree `/home/jo/rf/ragflow_go-rc650x1b`, branch `rc650/x1b` at `c5ce6f8265`, codegraph built | table, brief, gate, anchors (45/45) written; gate dry run green on all five packages. Terra r1 (`audits/rc650_x1b_brief_review_terra_r1.md`) SHIP WITH FIXES, all seven folded, dry run re-run green. **Implementer started** (see Next 2) | `audits/rc650_x1b_cell_table.md`, `audits/rc650_x1b_implementer_brief.md`, `scripted_steps_20261212/x1b_gate.sh`, `rc650x1b_anchors.txt` |

## Next

1. Done: Terra r1 folded.
2. Running: the implementer (Sonnet, `implementer` agent) on the brief in the X1b worktree. It first fast-forwards the
   worktree to spike (`wt_setup.sh` step 1; the delta is docs only).
3. Lead verification after the report: rerun `x1b_gate.sh qdrant` and `mutants` yourself, compare `mutants.tsv`; then a
   Terra diff review (tests only, TIER regular), then merge `rc650/x1b` to spike.
4. Then X5 and X6 (after X1, X2, X4), with the 13o bindings; X9 before or with X5 (13p item 5).
5. Carried over from 13o item 5 unchanged.

## State notes

- Worktrees: `-rc650x1` (X1a, merged, removable), `-rc650x1b` (new), `-rc650x2`, `-rc650x3`, `-rc650x4` (X2 and X4
  merged, removable); `/home/jo/rf/ragflow_go-rc710` with `rc710/diag`, `rc710/fix` removable. `.serena/` untracked in
  `-rc650x1` from the X1a review: never stage it.
- Main checkout: `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` holds the operator's change
  and stays unstaged.
- Lead lesson 13q: the A-cells in `knowledge_compile` cannot reach E2; E2 stays P2-only (named limit in the table).
  Planting compiled rows through the router before the profile row exists keeps the plant independent of the view.
