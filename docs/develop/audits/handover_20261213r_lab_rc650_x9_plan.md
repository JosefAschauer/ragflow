# Handover 2026-12-13r (lab session): X9 planned and reviewed, ready to implement

This replaces 13q. The next free register number is still **RC-718**. The 12c rules still apply: scripted steps;
`python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13r: day 1, ok); Sonnet for coding
agents.

## State

| Unit | Where | State |
|---|---|---|
| X9 read routes | worktree `/home/jo/rf/ragflow_go-rc650x9`, branch `rc650/x9` at spike `968aa94193` (codegraph indexed; `wt_setup.sh` anchors 32/32) | **ready to implement.** Cell table `audits/rc650_x9_cell_table.md` (binding, K1-K5, C1-C6, pins, P9.3, mutants); brief `audits/rc650_x9_implementer_brief.md`; gate `scripted_steps_20261212/x9_gate.sh`; Terra brief r1 SHIP WITH FIXES, all folded (one round used; next review is the diff review) |
| X5/X6 | `audits/rc650_x5x6_preread_20261213.md` | pre-reads: item 3 closed; items 1, 2, 4-7 open (template kinds, model fallback, X4 F2 race, dirty-worker lease, INFERRED re-reads, P2.4) |
| X3 admission | `rc650/x3` `9f6c2f99fc` | unchanged: merges with or after X5 |
| Spike binary | `build-wp17/bin-rc650x1a/` | unchanged, not deployed |

## Next

1. Launch the X9 implementer (`implementer` agent, Sonnet) with the brief file as its brief (point it at the three
   files; it runs the fixed command list). Then: lead rerun of the gate (`unit`, `qdrant`, `mutants`) in the worktree,
   Terra diff review (regular tier, forbid Serena MCP and CLI), fold, merge to spike, ledger + rebase-doc line.
2. X9 merges before X5 (both edit `compile_sites.tsv`).
3. X5: close the pre-read items (item 1 needs the lead's ruling; check that the template `mode` reaches the Go
   Compiler), then the clear-site enumeration as its own reviewed deliverable, then the X5 cell table and brief. X5's
   diff review is complex tier (lease and settle paths).
4. Carried over from 13o item 5 unchanged.

## State notes

- P14 has been red on spike since X1a (ledger 13r). X9 deletes it; until X9 merges, a whole-package `da` integration
  run on spike shows that one red test. Two ES-only tests are skipped by name in the X9 gate (`TestDatasetNav_
  AvailableIntZero_Isolation`, `TestFetchScopedIgnoreAbove_ES`).
- Base dry runs of the X9 gate (CHECK_NAMES=0) passed for unit `nv ar at` and integration `nl aq ws`; `unit en` and
  `unit nl` were not dry-run (the implementer's steps 6 and 8 run them).
- Worktrees: `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x4` merged and removable; `-rc650x3` waits for X5;
  `/home/jo/rf/ragflow_go-rc710` removable. Main checkout: `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`;
  `AGENTS.md` holds the operator's change and stays unstaged.
- Lead lessons 13r: run whole packages in every gate (named-pin runs hid P14 for a whole unit); a design page written
  before an earlier unit merged gets re-checked against HEAD before its table (four X9 premises had moved); a mutant
  that flips a production caller is killed only by a cell that drives that caller, so wiring flips belong to the
  inventory pin (X1P2), behaviour to the planted-row cells.
- Trial numbers 13r (lead): about 75 turns for the X9 table, gate, anchors, brief, explorer enumeration, base runs and
  one brief review; the explorer used 47 tool calls, Terra 22.
