# Handover 2026-12-13q (lab session): X1b merged, RC-717 found and fixed

This replaces 13p. The next free register number is **RC-718** (RC-717 registered 13q). The 12c rules still apply:
scripted steps; `python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13q: day 1, ok);
Sonnet for coding agents.

## State

| Unit | Branch / commit | State | Where |
|---|---|---|---|
| Spike binary | `c5ce6f8265` (prod code = X1a merge) | built, LLD 20.1.8, `--help` for api/ingestor/admin/migrate observed. **Not deployed.** Spike's Go code has moved since (RC-717) | `build-wp17/bin-rc650x1a/ragflow_server` sha256 `29f6c545…b241b` |
| X1b pins + RC-717 | **MERGED** to spike `cd5946406e` (`rc650/x1b`: fix `755de43abb`, pins `c3161c0704`, F1 `73e9aa228c`) | lead-rerun at `c3161c0704`: scope ok, 15 pins PASS on qdrant-go in five packages, 14/14 mutants KILLED by every listed cell; lead mutants: RC-717 line removed → A54c FAIL, wrong `doc_id` → A54c FAIL (after F1). Terra diff r1 SHIP WITH FIXES: F1 folded; F2 (NIT: `plantC` has no read-back) recorded, not folded: every delete cell's mutant kill shows its row was planted. Rebase L110 (X1b pins) and L111 (RC-717) | `build-wp17/rc650x1b-evidence/`; reviews `audits/rc650_x1b_brief_review_terra_r1.md`, `audits/rc650_x1b_review_terra_r1.md` |
| RC-717 | register, class A, fixed | `maybeSplitCluster` inserted split clusters without `doc_id`; Qdrant/ES skip such rows. Prod not affected (`_make_nav_cluster_row`). Nav insert sites in `datasetnav.go` all carry `doc_id` now (Terra impact table); `knowledge_compile/writer.go:498` insert rows not traced | register entry after RC-716 |
| X3 admission | `rc650/x3` `9f6c2f99fc` | unchanged from 13p: review closed, merges with or after X5 (full lab-runtime sidecar suite first; register prose at 7774, 11574, 11984, 13193) | `build-wp17/rc650x3-evidence/` |

## Next

1. X5 and X6 (after X1, X2, X4: all merged now), with the bindings of 13o "Next" item 4. X5's brief says where its view
   is built (R6) and adds its rows to `internal/engine/testdata/compile_sites.tsv`; every later unit that adds or moves
   a site edits that table in its own commit.
2. X9 merges before or with X5 (the NavService retrieval-side readers reach the compile store since X1a).
3. Optional, small: trace `knowledge_compile/writer.go:498`'s inserted rows for `doc_id` (RC-717's class of defect).
4. Carried over from 13o item 5 unchanged.

## State notes

- Worktrees: `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x4` merged and removable; `-rc650x3` (X3, waits for X5);
  `/home/jo/rf/ragflow_go-rc710` with `rc710/diag`, `rc710/fix` removable. Untracked `.serena/` in `-rc650x1` and
  `-rc650x1b` (both reviews' Codex runs started Serena over MCP): never stage it. Next reviewer brief: forbid Serena
  MCP explicitly.
- Main checkout: `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` holds the operator's change
  and stays unstaged.
- `x1b_gate.sh` runs with `BASE=755de43abb` (its scope check admits only the new test files).
- Lead lessons 13q: the A-cells in `knowledge_compile` cannot reach E2 (P2-only, named limit). Planting compiled rows
  through the router before the profile row exists keeps the plant independent of the view. A planted-row pin with
  a same-id decoy found a silent-skip production defect (RC-717) that unit fakes had not.
- Trial numbers (scripted steps), X1b: implementer about 100 tool calls, about 70 min, 1 STOP (RC-717, a real
  defect), 0 fix cycles, 14/14 mutants; lead about 90 turns for the table, brief, gate, two reviews and the merge.
