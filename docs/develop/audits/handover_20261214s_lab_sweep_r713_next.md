# Handover 2026-12-14s (lab session): register sweep done; next unit RC-650 R713 + R714

This replaces 14r. Ledger 14s has the facts. Next free register number: **RC-745**.

The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## State

| Item | State | Next |
|---|---|---|
| Lab binary | `1110a8b4…` unchanged (api, ingestor, admin) | Rollback: `backups/ragflow_server.pre-rc737-740-20261214T062842Z` |
| Register | 14s sweep paragraph in the triage section. RC-720 and RC-718 → DONE; RC-266 and RC-342 confirmed DONE | — |
| Open A | RC-650 only: R713 and R714 are not built | This unit |
| Open B | RC-68 (P-SYNC); RC-383 and RC-411 (P-PARSERS); RC-649 U7, RC-652 and RC-654's second half (blocked on operator OQ11); RC-653's residual; RC-713 and RC-714 (close with R713/R714) | After R713/R714 |
| UNSETTLED | RC-97 and RC-328 | Operator or lab question, not a unit |
| X8 follow-up | The stale comment in `dropDatasetStoresAfterDelete` (`user_delete.go`) | Fold it into the next unit that touches that file |

## Next steps, in order

1. `daily_budget.py`.
2. R713 + R714 (`audits/rc650_fix_design_20261213.md`, §"R713 and R714" and the §1.2 rows). They are pin-only on
   the integration tier: P713.1-3 and P714.1-4, with the control on the base commit red.
   - First re-trace the design's batch table (`consumer.go` batches a-d, `wiki_dirty.go:263-266`,
     `replaceLockedDirtyWikiProducts`) at HEAD. X5 and X6 changed both paths after the design was written (12-13).
     X6 now compiles bound fork documents, so P713.3 overlaps X6 P6.2: check that before adding a cell.
   - Cheap design input: RC-731 made the switch leg reachable in the lab (the X-SW repro switched a chunk on the
     music fork dataset). Count the lab `wiki_document_dirty` rows and scan the ingestor log for a 20 s Warn loop. That
     shows whether P713.1's behaviour already holds on the live binary.
   - Write a cell table (input shape × path, one pin per cell), get a Terra review, then write the Sonnet
     implementer brief.
   - If a pin is red on HEAD, that is a production fix on the same page (`EMPTY-BATCH-FAILS`), not a test edit.
   - Landing R713 and R714 closes RC-650, RC-713 and RC-714 (update the register then).
3. Then pick from the open B list by census route (RC-383/RC-411 are on PDF parsing).

## Notes

- Test runner: `WT=/home/jo/rf/ragflow_go bash docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
  test ./internal/<pkg>/ -run '^Name$' -v`. The integration tier takes one package per prefix (memory
  `reference_go_lab_test_from_worktree.md`).
- `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
