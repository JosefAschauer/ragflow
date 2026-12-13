# Handover 2026-12-13zb (lab session): X5 merged; next: X7 (not started), then X3; X2b in parallel

This replaces 13za. The next free register number is **RC-725** (none added in 13zb). The 12c rules still apply:
- scripted steps;
- `python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13zb: day 1, ok);
- Sonnet for coding agents;
- Terra/Astra for round-1 reviews;
- round-2 reviews go to Neon.

## State

| Unit | Where | State |
|---|---|---|
| X5 | merged into `spike/go-qdrant-rc1` as `ffe6751380` (`rc650/x5` `7fa19cc347`) | **done**. Lead gate at D and the extra service integration run are in the ledger (13zb). Rebase L113 |
| Spike binary | `build-wp17/bin-rc650x5/ragflow_server` (sha256 `2210e284…0ee792`, LLD 20.1.8) | built at the merge, help ok for 4 modes, **not deployed** |
| X7 document passes | design `audits/rc650_fix_design_20261213.md` (X7 rows) | **next**, not started: no worktree, no cell table, no brief |
| X3 | `rc650/x3` `9f6c2f99fc` | merges after X7. Its DONE list gains the deploy-time `wikiMapVectorSizeResolver` check (13y #3) |
| X2b | not started | as 13t, in parallel |

## Notes

- The service package's integration run pulls in `internal/deepdoc/native`, which goes red without the golden PNGs
  mounted (environmental). A later whole-package integration run of `internal/ingestion/service` should expect it
  or mount the goldens via `BUILDER_EXTRA`.
- RC-724 (panic after a lost lease settles FAILED) is registered and open. It is pre-existing and not an X5 row.

## Next

1. X7: read the design's X7 rows and the register entries it closes, then do impact analysis (codegraph) on the
   re-parse and delete passes, then the cell table, its review (Terra r1), the brief and the implementer, as for X5.
   Create the worktree `/home/jo/rf/ragflow_go-rc650x7` from the spike HEAD and run `codegraph init` on it.
2. X2b in parallel.
3. X3 merges after X7.

## State notes

- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee` (main checkout, unchanged).
- `AGENTS.md` holds the operator's change and stays unstaged.
- Worktrees removable (merged): `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x4`, `-rc650x9`, and now `-rc650x5`.
  `-rc650x3` is kept until its merge.
