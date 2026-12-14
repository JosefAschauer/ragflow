# Handover 2026-12-14d (lab session): X-SW designed and reviewed; X6 page r2 reviewed by Neon

Replaces 14c. Next free register number: **RC-736**. The 12c rules still apply: scripted steps, `daily_budget.py`
at start, fan-outs and breaks, Sonnet for coding agents, Terra/Sol for round 1, Neon for round 2. Ledger 14d has the
facts.

## Decision taken

RC-731 goes first as its own unit **X-SW**, which also carries RC-733 (the per-chunk vision mirror). X6 is based on
X-SW. The decision is recorded in ledger 14d.

## State

| Unit | State | Next |
|---|---|---|
| X-SW | Design r2 `audits/rc731_switch_fix_design.md` (`8b224b50d0`), Terra r1 folded (DO NOT SHIP → all F1-F7 folded). Gate `scripted_steps_20261212/xsw_gate.sh`; base dry run green for qd/en/fr/ch (`/home/jo/rf/ragflow-go-lab/build-wp17/rc731-evidence/dryrun/`); `is` key added after it, so run `CHECK_NAMES=0 EV=…/dryrun bash xsw_gate.sh unit is` once. Worktree `/home/jo/rf/ragflow_go-rc731xsw` (branch `rc731/xsw` at `67393f783d`; codegraph indexed). Fast-forward it to the spike tip with `wt_setup.sh` | 1. Round 2 of the design (Neon, scoped to the revision-2 changes: C0, the new pins, §4). 2. Write the implementer brief `audits/rc731_xsw_implementer_brief.md` (hard-facts block, design, gate commands, mutant table = the gate's `MUT_CELLS`). 3. Launch a Sonnet implementer. Deploy smoke: `rc731-evidence/repro_switch.sh` (pre-fix result: HTTP 500 in `pre_fix/`) and the vision 0→1 check in design §3 |
| X6 | Page revision 2 `audits/rc650_x6_fence_design.md` (`f79ddc2fee`). Neon r2 `audits/rc650_x6_fence_review_neon_r2.md`: DO NOT SHIP (R2-1 blocker: the step 6 bump's failure mode and DB handle; R2-2 the impossible P6.7e pin; R2-3 the source loader is `loadForkSourceChunks`, not `loadActiveSourceChunks`; R2-4 surviving mutants; R2-5 step 7 can drop `SourceVersion`; R2-6/R2-7 minor) | Lead-verify each R2 finding against the code, then fold it. This was round 2 (the cap): any further review round needs the operator's decision, or the gaps are recorded as binding on the X6 brief. X6's brief waits for X-SW to merge |
| RC-732 | Compile path checked: NOT fenced (register entry updated) | C provisional, unchanged |
| RC-733 | Registered, B, rides X-SW | — |
| RC-734 | Registered, C (a dataset delete leaves `knowledge_compile_docs` behind; the lock re-creates it) | trigger as in the entry |
| RC-735 | Registered, B, rides X6 (remove skips the mark on a stats/version error) | X6 step 7 / P6.13 (and R2-5) |
| X10 | Unchanged: P10.5 only | small Sonnet unit, or fold it into an ingestion/service brief |
| X8 follow-up | Unchanged: the stale comment in `dropDatasetStoresAfterDelete` (`user_delete.go`) | fold into the next unit touching it |

## Notes

- The Neon allowlist for headless runs is at `/tmp/claude-1000/s/368548778405/scratchpad/neon_settings.json` (it may
  be gone after a reboot; the reference memory lists the entries). The working invocation is the `agy … --model
  gemini-4-neon-high --sandbox --print-timeout 1400s --output-format stream-json --settings "$(cat …)"` form. The X6 r2
  run took about 14 minutes and left the tree unchanged; the review text is `.result.response` of the last line.
- `.serena/project.yml` md5 in the main checkout: `26876eb1f0c84ef9a0595b7e492d5eee` (checked before every commit
  this session). The operator's `AGENTS.md` change stays unstaged.
- Unchanged from 14c: the orphan collection `…_d1dedb1d…` on qdrant-go (the operator's call), and the removable
  merged worktrees `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x2b`, `-rc650x3`, `-rc650x4`, `-rc650x5`, `-rc650x7`,
  `-rc650x8` and `-rc650x9`.
