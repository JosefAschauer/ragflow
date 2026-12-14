# Handover 2026-12-14c (lab session): X8 deployed; X6 fold and RC-731 next

Replaces 14b. Next free register number: **RC-733**. The 12c rules still apply (scripted steps, `daily_budget.py` at
start/fan-outs/breaks, Sonnet for coding agents, Terra/Sol round 1, Neon round 2). Ledger 14c has the facts.

## State

| Unit | State | Next |
|---|---|---|
| X8 | Merged `3a042e02d0`, deployed (binary `097cf47c`), smoke PASS. Record `rc650_x8_deploy_20261214/README.md` | done |
| X6 | Fence design `rc650_x6_fence_design.md` (option C). Sol r1 `rc650_x6_fence_review_sol_r1.md`: approach holds, page DO NOT SHIP | Fold F1, F3, F4, F10, F11 (record F5-F9 as accepted residuals or pins), then a Neon r2 of the page (round 2 → Neon; Sol if Neon has no quota) before any X6 brief. Decide the order with RC-731 first |
| RC-731 | Registered (B provisional): the bounded engine refuses a fork chunk switch, so it never marks dirty | Decide: fix it before X6 (X6's trigger and P6.1/P6.2 depend on it), or fold it into X6. Lead's leaning: fix it first as its own small unit, because X6's pins need a real switch |
| X10 | `rc650_x10_pin_map.md`: only P10.5 is new (one unit pin, `internal/ingestion/service`) | Small Sonnet unit, or fold it into the next ingestion/service brief |
| RC-732 | Registered (C provisional): an admitted create can orphan a `chunks_` collection after a delete. Chunk-add/insert path by code read; compile path SUSPECTED | Open check: does the delete's row transaction (or `stopDatasetIngestionTasks`) take or remove the `knowledge_compile_dataset` row that `WithDatasetLock` locks (`scheduler.go:376-400`)? If yes, the compile path is fenced; update the entry |
| X8 follow-up | Deferred from 14b challenge 4: `dropDatasetStoresAfterDelete`'s comment in `user_delete.go` ("missing chunks_ collection drops as success") is stale backstop wording | One-comment fix; fold it into the next unit touching `user_delete.go` |

## Fold notes for the X6 page (unchanged from 14b; lead's reading of Sol r1, verify before writing)

- F1: the unbound, disabled and empty branches never load sources, so I11's "digest of the empty selection" is wrong.
  Either those branches load the selection too, or their write window compares the binding/doc state instead.
- F3: three writers change the selection without taking L: the status toggle (`wiki_refresh.go:42-71`),
  `DELETE /chunk-store` (`tenant.go:244`) and chunk remove (marks after the delete and skips the mark on error,
  `chunk.go:1834-1875`). A change after W's re-check is fenced by neither mechanism. Options: those writers bump
  before writing, or they take L.
- F4: the digest must include the binding (template ids) and the prior active MAP state, or W must read those under L.
- F10: add pins for: re-load before L, ids-only digest, unordered digest, parent ctx re-load, variant B.
- F11: RemoveChunks marks (does not bump); "large-source" is not an L holder; "held" means after a 1 s wait.

## State notes

- `.serena/project.yml` md5 in the main checkout: `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md`
  change stays unstaged.
- Orphan collection `chunks_ragflow_18ae692a…_d1dedb1d005346749921afc26b934320` on qdrant-go (no knowledgebase row,
  the X3 PDF smoke dataset, deleted before X8). Left in place; deleting it is the operator's call.
- Removable merged worktrees: `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x2b`, `-rc650x3`, `-rc650x4`, `-rc650x5`,
  `-rc650x7`, `-rc650x8`, `-rc650x9`.
