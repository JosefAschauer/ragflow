# Handover 2026-12-13o (lab session): RC-650 X1 inventory, X2/X3/X4 implementers

This replaces 13n. The next free register number is **RC-717**. The 12c rules still apply:
- scripted steps;
- `python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks. At 13o it read day 1, ok;
- Sonnet for coding agents; Fable for hard designs.

## State (see the ledger, 13o checkpoint)

**Update (end of 13o):** X2 and X4 are MERGED to spike (`6ad270e0fd`, `a50942c692`; gates green on spike). The X1 inventory r2 is reviewed and committed (`11253e4a17`). **X3** is committed on `rc650/x3` as `1552e2d1df`:
- 3/3 mutants killed; the X3 pins were RED first; lab, host, pyright and vendor checks are green
  (`build-wp17/rc650x3-evidence/report.md`).
- The lead accepts one deviation: the pins compare the whole plan result **except `digest`**. Prod's range digest
  hashes the chunking config, `parser_config` included (`task_service.py:794-807`).
- Open item for the X3 review fold: `CANONICAL.md` and some comments have stale `canonical_plan.py` line references
  after the 6-line deletion.
- The Terra review is running and writes to `/home/jo/rf/ragflow-go-lab/build-wp17/rc650x3-evidence/review_terra_r1.md`.
  Read it, verify, and fold through a fix round (resume a new implementer on the same worktree).
- X3 still merges only with or after X5. **Next unit: the X1 code brief.** The rows below describe the state before the merges.


| Unit | Branch / commit | State | Where the result is |
|---|---|---|---|
| X4 source loader | `rc650/x4` `69c3784fe3` | Terra r1: SHIP WITH FIXES (`audits/rc650_x4_review_terra_r1.md`); fix round 1 (F1, F2 Total-change restart and dedupe, F4, F5, F3 wording) sent to the implementer | `build-wp17/rc650x4-evidence/report_r1.md`, `mutants.tsv`; new commit on `rc650/x4` |
| X2 binding read | `rc650/x2` `fbdd105a27` | 14/14 mutants killed; Terra review running | `/tmp/claude-1000/s/324482266355/scratchpad/x2_review_terra.md` (copy to `audits/rc650_x2_review_terra_r1.md`) |
| X3 admission | `rc650/x3` | implementer running; **merge only with or after X5** (merging deploys the live-mounted sidecar; RUNNING-task check at merge) | `build-wp17/rc650x3-evidence/report.md`, `mutants.tsv` |
| X1 inventory | `audits/rc650_x1_site_inventory_20261213.md` (+ §7 lead rulings R1-R10) | amendment pass running; output to `/tmp/claude-1000/s/324482266355/scratchpad/rc650_x1_site_inventory_20261213_r2.md` | then Terra review of the table, then the X1 code brief |

If the scratchpad is gone, re-run the missing step: the X2 review brief is the X4 one with the X2 facts; the amendment
pass is "apply §7 R1/R4/R7/R8/R5 to the table, recount".

## Next

1. Collect the four results above. Verify every review finding against the code, then fold it: a fix round goes to the
   same implementer, at most two review rounds.
2. Merge X2 and X4 to spike once their reviews close. They are disjoint from each other and from X1's files. X3 waits
   for X5.
3. X1 code brief from the reviewed table. Binding on it:
   - the §7 rulings;
   - `structureSourceOrder` stays on the router until X9;
   - the pin table in testdata with `::` keys;
   - the X4 row enters when both X1 and X4 are merged.
4. Then X5 and X6 (after X1, X2, X4). Binding on their briefs:
   - which template kinds Go compiles for a fork document (prod's per-document compile skips `wiki` and `artifacts`,
     `knowlege_compile/runner.py:140`);
   - the model fallback (`ReadCompileBinding` returns only the config's `llm_id`);
   - X4 review F2: the source read can race a writer of the same `doc_id`;
   - §2.14 #11 and #12;
   - the `datasetartifact/service.go:1518` alteration eligibility follow-up (P2.4), after X1.
5. Carried over: the enterprise sync on the removed `engineReader.db`; RC-97 and RC-331 have no lab class; RC-649 U7 is
   blocked (OQ11); RC-673 waits on prod's RC-643; N4 and F39 are reported only.

## State notes

- Worktrees: `/home/jo/rf/ragflow_go-rc650x2`, `-rc650x3`, `-rc650x4` (each with `codegraph init`). The X3 worktree has a
  gitignored `.runtime/vision/site-packages` link that `x3_gate.sh host` creates.
- Main checkout: `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`; `AGENTS.md` holds the operator's change and
  stays unstaged.
- Still removable (not done): `/home/jo/rf/ragflow_go-rc710`, branches `rc710/diag` and `rc710/fix`.
- Trial numbers (scripted steps):
  - X4: 21 tool calls, 76k tokens, 13 mutants.
  - X2: 32 tool calls, 111k tokens, 14 mutants.
  - The inventory pass: 59 tool calls, 223k tokens.
