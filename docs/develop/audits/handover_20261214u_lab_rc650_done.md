# Handover 2026-12-14u (lab session): RC-650 DONE (R713 + R714 merged, smoke green)

This replaces 14t. Next free register number: **RC-745**.

The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## State

| Item | State | Next |
|---|---|---|
| Lab binary | `1110a8b4…` unchanged (R713/R714 are test only) | — |
| RC-650 | **DONE.** R713 + R714 merged in `9a4f1b1e12`; live smoke 11/11 checks (`build-wp17/rc650r713-evidence/smoke/`). Ledger 14u has the facts | — |
| RC-713, RC-714 | DONE with RC-650 | — |
| Open A | none | — |
| Open B | RC-68 (P-SYNC); RC-383 and RC-411 (P-PARSERS); RC-649 U7, RC-652 and RC-654's second half (blocked on operator OQ11); RC-653's residual | Pick by census route |
| X8 follow-up | The stale comment in `dropDatasetStoresAfterDelete` (`user_delete.go`) | Fold it into the next unit that touches that file |

## Next steps

1. `daily_budget.py`.
2. Rank the open B list by census route (RC-383 and RC-411 sit on PDF parsing; RC-68 on sync). Pick one, re-read its
   entry against HEAD, then write the cell table → Terra r1 → Sonnet implementer, as for R713.

## Notes

- Merged worktrees that can still be removed: `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x2b`, `-rc650x3`, `-rc650x4`,
  `-rc650x5`, `-rc650x7`, `-rc650x8`, `-rc650x9`, `-rc731xsw` (from 14f; not re-checked this session).
- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
- Neon r2 made one web query that named repo symbols ("StorageID qdrant UpdateChunks processWikiDirty"), which breaks the
  scoped-search line. It is reported in the 14u session's final report to the operator.
