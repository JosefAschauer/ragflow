# Handover 2026-12-13b (lab session): U5 brief committed, implementer spawn next

This handover replaces 13a. The next free register number is **RC-710**. The 12c rules still apply:

- Scripted steps are adopted.
- Daily budget: run `python3 ~/.claude/tools/daily_budget.py` at start, at fan-outs and at breaks (13b start: day 1,
  0.0 of 16.7). On exit 2, write and commit the handover, do **not** call the handoff tool, and tell the operator.
- **Model rule (operator 2026-12-12, both sessions):** coding agents use Sonnet when it is good enough, Opus only for
  real judgment or after a failed Sonnet attempt; say in one line why before each spawn. Reviews: Terra round 1,
  Neon round 2.

## Done this session (13b)

- **U5 setup.** Worktree `/home/jo/rf/ragflow_go-rc649` on new branch `rc649/u5` at `75a9a9654e` (clean). Anchors
  `scripted_steps_20261212/rc649u5_anchors.txt` 29/29. Gate `scripted_steps_20261212/u5_gate.sh` (`ds`, `go`,
  `qdrant`, `mutants`; pin names `TestRC653S<id>_*`). Dry run on base, `CHECK_NAMES=0 go`: both unit tiers ok.
- **Brief** `audits/rc653_u5_implementer_brief.md`, committed `46c55e3aa5` with the delta addendum (§5 A1-A4) and
  the register entries. It prescribes the `revertStatusToggle` exit shape and the consumer classification, two
  commits (publisher first, then consumer), 18 pins and 18 mutants. Advisor reviewed the approach twice; its points
  are folded (attempts vs appends in the publisher double, S10b in the step-4 FAIL list, `EventTypeEnabled` for a
  reclassified entry, the one existing test in reach: `TestRC649O13b`).
- **Enumerations (delta §1 row 4 + test reach)**, haiku explorer, report in the scratchpad (not durable; facts folded
  into the delta §5 and the brief). The `compile_kwd` writer stop condition fired literally (zero-chunk run,
  `pipeline_executor.go:437-449`, lead-verified) but is **not a U5 stop**: the consumer's load is a subset of the rows
  the success-path lookup counts (lead-read `reader.go:188-236`, `:282-324` vs `knowledge_compile_status.go:59-99`),
  so base already routes them. The diff reviewer is asked to challenge this (A4).
- **Register:** RC-708 (zero-chunk run keeps earlier compiled rows, C), RC-709 (`wiki_contribution_state` row after a
  re-parse with no variants, C, explorer reading).

## Next

1. **Spawn the U5 implementer**: `implementer` agent, **Sonnet** (reason: the brief prescribes the revert exit shape
   and the classification, and the pin and mutant tables are complete; escalate to Opus after a failed Sonnet
   attempt). Prompt: "Execute `/home/jo/rf/ragflow_go/docs/develop/audits/rc653_u5_implementer_brief.md`; worktree
   `/home/jo/rf/ragflow_go-rc649`, branch `rc649/u5`", plus the repository code-lookup rules (CodeGraph first,
   Serena for method values, `.codegraph/`/`.serena/` never staged). Run it in the background; verify its report
   (re-run `u5_gate.sh go`, `qdrant` and read `mutants.tsv` yourself) before review.
2. **Diff review:** TIER complex, Terra r1 (Neon r2). Narrow question: delta §4 plus §5 A4.
3. Merge to spike, then **deploy U5 and U6 together** (api and ingestor; check whether a migration is needed), then
   A6 and A8. U7 stays blocked. RC-673 waits on prod's RC-643.

## State notes

- **Main checkout:** `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` is the operator's
  change; leave it unstaged.
- **Fixture:** unchanged from 12l. Do not re-run `r672.sh`.
- **Evidence dir:** `/home/jo/rf/ragflow-go-lab/build-wp17/rc649u5-evidence/` (`base/` holds the dry run).
