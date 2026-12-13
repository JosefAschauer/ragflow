# Handover 2026-12-13s (lab session): X9 merged; X5 pre-reads 1, 2, 6, 7; RC-718

This replaces 13r. The next free register number is **RC-719**. The 12c rules still apply: scripted steps;
`python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13s: day 1, ok, 0.0 of 16.7); Sonnet
for coding agents.

## State

| Unit | Where | State |
|---|---|---|
| X9 read routes | merged `93f43a937b` (`rc650/x9` `114c90ae23`) | **done.** Lead gate rerun green (whole packages, 18/18 mutants); Terra diff r1 SHIP, F1 folded and mutant-proven; rebase L112; ledger 13s; cell-table "After implementation" notes. Worktree `/home/jo/rf/ragflow_go-rc650x9` removable |
| X5/X6 | `audits/rc650_x5x6_preread_20261213.md` | item 1 CLOSED (ruling a, **RC-718** rides X5: map `config.mode` onto `Plan`); item 2 CLOSED (model fallback: pass the document's `parser_config.llm_id` as DSL `llm_id`); item 3 closed earlier; item 6 enumeration `audits/rc650_x5_clear_sites_20261213.md` written, **review pending**; item 7 → unit X2b; items 4, 5 open |
| X2b alteration eligibility | not started | `GetWikiAlteration` (`datasetartifact/service.go:1515-1531`) via `forkprofile.ReadCompileBinding` filtered to wiki kinds, pin P2.4 (4 cells). Small unit; X9 has merged, so it can go now; re-read HEAD before its table |
| X3 admission | `rc650/x3` `9f6c2f99fc` | unchanged: merges with or after X5 |
| Spike binary | `build-wp17/bin-rc650x1a/` | unchanged, not deployed |

## Next

1. Regular-tier review of the clear-site enumeration (`rc650_x5_clear_sites_20261213.md`; lead note at its top:
   B1 is READ-MATCH). One noted fact to verify before the X5 table: a fork run stages no compile event at HEAD
   (`forkPipelineResult` sets no `CompiledVariants`, `fork_document.go:309-320`, explorer INFERRED); if true, X5 must
   add the staging.
2. X5 items 4 and 5 (writers during `runForkDocument`; the dirty worker takes no fork lease), then the X5 cell table
   and brief (C-rows include RC-718's mode mapping and the mode-change reset statement: prod resets wiki state at
   `dataset_wiki_generator.py:1046-1070`; read Go's equivalent). X5 diff review is complex tier.
3. X2b (can run in parallel with X5 planning; disjoint files from X5's `ingestion_service.go`).
4. Carried over from 13o item 5 unchanged.

## State notes

- Main checkout: `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee` (checked before the X9 merge);
  `AGENTS.md` holds the operator's change and stays unstaged.
- Worktrees removable: `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x4`, `-rc650x9`, `/home/jo/rf/ragflow_go-rc710`;
  `-rc650x3` waits for X5.
- `TestMain` now exists in `internal/service/nlp/rc650_x9_test.go` and `internal/agentic_rag/rc650_x9_test.go` (fork
  mode off per package). A later unit adding a `TestMain` there merges into these.
- Lead lessons 13s: an explorer may misread a design claim's scope (B1: "skips the clear" read as "skips fork
  documents"); check each READ-DIFF against the claim's own words. Explorers write only to the scratchpad; copy their
  report in. Doc edits go through Edit/Write, not shell appends.
- Trial numbers 13s: X9 implementer about 62-68 tool calls, about 24 min agent time, 14 pins, 18 mutants all killed
  first run, STOPs only in `da` and `ws` (within 3 cycles); Terra diff review 30 tool calls; explorer 23. Lead:
  about 70 turns for launch, pre-reads 1/2/7, gate rerun, fold, merge, docs.
