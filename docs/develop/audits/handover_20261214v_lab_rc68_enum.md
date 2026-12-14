# Handover 2026-12-14v (lab session): RC-68 R1 enumeration approved; RC-745 registered

This replaces 14u. Next free register number: **RC-746**.

The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## State

| Item | State | Next |
|---|---|---|
| Lab binary | `1110a8b4…` unchanged | — |
| RC-68 R1 | Enumeration `audits/rc68_sync_20261214/ENUMERATION.md`. Terra r1 APPROVE WITH CHANGES, all folded. Commit `09896e65f2` | Write the design cell table from the "Pins" section → Terra r1 → Sonnet implementer (worktree `/home/jo/rf/ragflow_go-rc68r1`, `codegraph init` it) |
| RC-745 | Registered, B, rides with R1 (`gmail.go:857-861` empty switch case) | In the R1 table |
| RC-383 | Blocked: no lab MinerU endpoint. Operator question OQ-R383 (in the enumeration and the ledger 14v) | Operator answer |
| RC-411 | Not census-used | Last; a measurement only |
| RC-649 U7, RC-652, RC-654 second half, RC-653 residual | Blocked on OQ11 | — |
| X8 follow-up | The stale comment in `dropDatasetStoresAfterDelete` (`user_delete.go`) | Fold it into the next unit that touches that file |

## R1 design inputs (settled)

- WebDAV `OpenSync` stops downloading. Each document carries a `FetchRef` and an empty `Fingerprint`, and the session
  implements `Fetcher`. The sink's `contentHashHex` keeps the content skip.
- When listing: drop zero-size files, and accept a file only up to `min(sizeThreshold, maxWebDAVResponseSize)`.
- `Fetch`:
  - a 404 skips the document. The runner has no "skip" result today, so the design must decide how: a sentinel
    error the runner maps to Skipped, or something else. Check `processDocument` and `DocumentActionSkipped`;
  - an empty body with size > 0 is an error;
  - any other error is a per-document error.
- The resume anchor now covers every listed in-window file.
- G3: `return true` in the parsed-reason case. Cells for the list, folder-children and prune paths.
- Deferred to P-SYNC's syncer deploy (carried into DONE): a live WebDAV sync with one failing file, and one prune run.

## Notes

- A relay went to the prod session (`Ragflow Prod fixes`): the RC-68 prod notes and the RC-745 prod analogue. If it
  answers with a class and reach, register them.
- Merged worktrees that can still be removed: the 14u list (`-rc650x*`, `-rc731xsw`).
- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
