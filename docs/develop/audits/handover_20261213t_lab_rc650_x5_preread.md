# Handover 2026-12-13t (lab session): X5 clear sites reviewed; concurrent-writer enumeration; RC-719

This replaces 13s. The next free register number is **RC-720**. The 12c rules still apply: scripted steps;
`python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13t: day 1, ok); Sonnet for coding
agents; Terra for routine reviews (state `model: gpt-6.1-terra` in the codex-code-reviewer brief).

## State

| Unit | Where | State |
|---|---|---|
| X5 clear-site enumeration | `audits/rc650_x5_clear_sites_20261213.md` + `..._review_terra_r1.md` | **closed.** Terra r1 ACCEPT-WITH-EDITS; 7 findings lead-verified and folded (rows A6, A7; A3 covers FAILED; B3 corrected); lead table "Context reaching a discard at each site" |
| X5 pre-read | `audits/rc650_x5x6_preread_20261213.md` | items 1, 2, 3, 6 closed; "13t lead reads" section: fork staging fact READ (design already adds it), Go mode-change behaviour READ, RC-718 reach (not fork-scoped; lab has 0 topic templates), RC-718 C-row cells listed |
| Concurrent writers (item 4/5) | `audits/rc650_x5_concurrent_writers_20261213.md` | **written, review pending.** Explorer, lead spot-checked F-1..F-3 |
| RC-719 | register, after RC-718 | **new, C**: a wiki mode change does not reset wiki state (prod resets, `dataset_wiki_generator.py:1046-1070`) |
| X2b | not started | HEAD re-read done 13t: `GetWikiAlteration` loop `service.go:1515-1531` unchanged; `forkprofile.ReadCompileBinding` (`internal/forkprofile/compile_binding.go:38`) returns template ids only, zero binding for a non-fork dataset. Table next |
| X3 | `rc650/x3` `9f6c2f99fc` | unchanged: merges with or after X5 |

## Next

1. Regular-tier (Terra) review of `rc650_x5_concurrent_writers_20261213.md`. Ask specifically: F-1 (`SwitchChunks`
   `internal/service/chunk/chunk.go:1322`, `RemoveChunks` `:1784`), F-2 (enabled-only fork PATCH, nil guard,
   `fork_document_update.go:198-212`, `:298-308`; `forksettings/document.go:540-587`), F-3
   (`BatchUpdateDocumentStatus`, `document_dataset_update.go:41-160`), and the 7 "could not settle" items.
2. F-1..F-3: read the prod twins (do prod's chunk switch/remove and status routes take the run lease or refuse fork
   documents during a run?), assign a class each, register as RC-720+. These are pre-existing, not X5 scope; X5's
   brief names the residual (a balanced insert+delete during the paged source read can skip a row).
3. Item 5 rule for X6 (dirty worker: take `forkrun_<D>` and re-pend when held, or name the interleaving), then the X5
   cell table and brief. The table carries: the staging C-row (variants set on the result before
   `fork_document.go:297`), RC-718's C-row cells (preread "13t lead reads"), RC-719 as a named difference, the
   discard-context rule (A5 uses `taskCtx.Ctx`; fence check before `WithoutCancel`), rows A6/A7 as residual (b).
   X5 diff review: complex tier.
4. X2b table (four cells: bound wiki, bound non-wiki, unbound, disabled) can run in parallel.

## State notes

- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee` (re-check before staging: Terra's Codex run used
  Serena). `AGENTS.md` holds the operator's change and stays unstaged.
- Worktrees removable: `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x4`, `-rc650x9`, `/home/jo/rf/ragflow_go-rc710`;
  `-rc650x3` waits for X5.
- Lead lessons 13t: the advisor caught that a mapping fix (RC-718) is itself the mode switch and is not
  fork-scoped; count the reach (lab DB) before calling a gap "known difference". `LeaseLost` reads
  `context.Cause`, which a `WithoutCancel` copy hides.
- Trial numbers 13t: Terra review 19 tool calls / 3 min, 7 findings all valid; explorer 54 tool calls / 5.5 min,
  26 rows, 3 unfenced-writer findings (spot-checked valid). Lead about 60 turns.
