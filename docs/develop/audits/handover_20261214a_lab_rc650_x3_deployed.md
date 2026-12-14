# Handover 2026-12-14a (lab session): X3 merged and deployed with the spike-tip binary

This replaces 13zg. The next free register number is still **RC-731**. The 12c rules still apply (scripted steps,
`daily_budget.py` at start/fan-outs/breaks, Sonnet for coding agents, Terra/Astra round 1, Neon round 2).

## State

| Unit | State |
|---|---|
| X3 | **Done and live.** Merged `e3b93efbee`. Deployed in one window with spike-tip binary `d05c623c…` (all RC-650 Go units now live; the live binary had been RC-710's, and X3 may not land before X5). Record `audits/rc650_x3_deploy_20261214/README.md`, ledger 13zh. |
| X7 recorded gaps | **Closed** (caller-package integration tier all PASS; four-mode help rc 0). |
| X6, X8, X10 | Not started. X6's run/worker fence (§2.14 #11, ledger 13v "X6 item 5") is open for its brief. Order is the lead's choice; read design §X6/§X8/§X10 and the ledger first. |

## Recorded, not acted on

- A `.txt` document on a fork-profile dataset is refused at admission: `fork profile: stage not admitted:
  parser:naive/DeepDOC`, bound or not (deploy record, "Observation"). Not investigated; decide whether it is a known
  temporary refusal or a register entry.
- Build-from-worktree recipe: `wp17run.sh build` needs `.cache/`, `deps/cl100k_base.tiktoken` (empty file) and
  `internal/binding/cpp/cmake-build-release/` present in the worktree (read-only source mount points). Without them
  docker fails and the stale `build-wp17/bin/ragflow_server` stays. Check the mtime before copying it.
- The mode-help recipe mounts the bin **directory** at `/b`, not the file.

## State notes

- `.serena/project.yml` md5 in the main checkout: `26876eb1f0c84ef9a0595b7e492d5eee`; the operator's `AGENTS.md` change
  stays unstaged.
- Removable merged worktrees: `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x2b`, `-rc650x3`, `-rc650x4`, `-rc650x5`,
  `-rc650x7`, `-rc650x9`.
- Backups of this window: `backups/ragflow_go.pre-rc650x3-20261214T004259Z.sql.gz`,
  `backups/ragflow_server.pre-rc650x3-20261214T004259Z`.
