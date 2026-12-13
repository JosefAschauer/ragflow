# Handover 2026-12-13zc (lab session): X7 and X2b cell tables reviewed and folded; next: X7 r2 (Neon), briefs, implementers

This replaces 13zb. The next free register number is **RC-726** (RC-725 added in 13zc: Infinity re-enable keeps rows
hidden, lab C, not folded). The 12c rules still apply: scripted steps; `python3 ~/.claude/tools/daily_budget.py` at
start, fan-outs and breaks (13zc: day 1, ok, 37 %); Sonnet for coding agents; Terra/Astra for round-1 reviews; round-2
reviews to Neon.

## State

| Unit | Where | State |
|---|---|---|
| X7 | table `audits/rc650_x7_cell_table.md` (committed `0dc8448c47`); worktree `/home/jo/rf/ragflow_go-rc650x7`, branch `rc650/x7` at `f879595af8`, CodeGraph-indexed | Terra r1 APPROVE WITH CHANGES (F1-F10), all verified and folded (K6 rewritten: stores by handle identity, then profile; K11 wrapper placement; K12 two resets per PATCH; K13 → RC-725; pins P7.2d, P7.4p, P7.6b, P7.9u, P7.10p, P7.11t added). **Next: Neon r2 on the fold only** (K6, K11, K12, the new pins, STORE-SET-FAILED wording), then the brief and a Sonnet implementer |
| X2b | table `audits/rc650_x2b_cell_table.md` (committed) | Terra r1 APPROVE WITH CHANGES (F1-F7), verified and folded (kind by `Kind` column as X5 compiles; batched `ReadCompileBindings`; row-wins fallback split; tenant filter pin; per-read-site error pins; involved/unbound/mixed/kind-conflict cells). Fold is mechanical: **no r2 planned**; next the brief, worktree `/home/jo/rf/ragflow_go-rc650x2b` from spike HEAD (+ `codegraph init`), Sonnet implementer. Runs in parallel with X7 |
| X3 | `rc650/x3` `9f6c2f99fc` | merges after X7 (DONE list gains the deploy-time `wikiMapVectorSizeResolver` check) |
| Spike binary | `build-wp17/bin-rc650x5/ragflow_server` | built at X5 merge, not deployed |

## Notes for the briefs

- X7 brief: the table supersedes the design page. Name the unit fixture `newReparseFixture` (SQLite, fork datasets) and
  the integration seam `NewQdrantEngineForIntegrationFenced` (K10). Fork mode is unset (= enabled) in the unit tier.
  TSV rows 133-146 change (C10). Gate: whole `service/document` and `engine` unit packages, the integration pins on
  `qdrant-go` + MySQL (service/document integration also pulls deepdoc native: mount goldens via `BUILDER_EXTRA` or
  expect that environmental red), one killed mutant per pin.
- X2b brief: unit tier only; `ReadCompileBinding` keeps signature (X2 pins and X5's `CompileForkDocument` caller).
- Both diffs get a Terra r1 diff review.

## State notes

- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged). `AGENTS.md` operator change stays unstaged.
- Worktrees removable (merged): `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x4`, `-rc650x5`, `-rc650x9`. Keep
  `-rc650x3`, `-rc650x7`.
