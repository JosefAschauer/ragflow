# Handover 2026-12-13u (lab session): X5 concurrent-writer review; RC-720, RC-721

This replaces 13t. The next free register number is **RC-722**. The 12c rules still apply: scripted steps;
`python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13u: day 1, ok); Sonnet for coding
agents; Terra for routine reviews (state `model: gpt-6.1-terra` in the codex-code-reviewer brief).

## State

| Unit | Where | State |
|---|---|---|
| Concurrent writers (pre-read items 4/5) | `audits/rc650_x5_concurrent_writers_20261213.md` + `..._review_terra_r1.md` | Terra r1 ACCEPT-WITH-EDITS (Codex said REJECT on the same facts). F-1..F-3 mapped and registered (lead note "13u" at the top of the enumeration). **Terra's added writers are not lead-verified** |
| RC-720 | register, after RC-719 | **new, A provisional**: the bounded engine refuses every chunk switch on a fork dataset (`docengine.go:640-641`; the condition would fail next at `:239-240`). Against rebase decision DC/R03, which says the switch still works. Code read, not reproduced |
| RC-721 | register, after RC-720 | **new, C provisional**: chat feedback `{id}`+`{pagerank_fea}` is refused, and the caller only Warns (`chat_session.go:1016-1017`). Prod's Qdrant update accepts it |
| RC-713 | register | corrected in place: the switch leg is not reached today; the fix of RC-720 re-opens it |
| RC-430 / RC-431 | register | unchanged; they already cover F-3 and F-2's enabled leg (lease-free status toggles) and RemoveChunks during a fork parse |
| X2b | not started | as 13t: HEAD re-read done, four-cell table next |
| X3 | `rc650/x3` `9f6c2f99fc` | unchanged: merges with or after X5 |

## Next

1. Lead-verify Terra's R-7 (parser_config-only fork PATCH on the nil-guard ctx), R-8 (ingest cancel branch writes
   `progress` and the vision toggle on a RUNNING doc; toggleOnly on COMPLETED), R-9 (fork dataset PATCH pagerank over
   all source rows; vision-converge submit SUSPECTED), C-1 (structure-graph delete route), C-2 (batch metadata routes,
   connector sync) and C-3 (the run's own purge deletes D's metadata without `doc_metadata_<D>`). For each: maps to
   RC-430/431, new RC-722+, or X5 scope. C-3 and R-8 are X5-scope candidates. Also verify Terra's could-not-settle
   answers 1-3 and 5 (review file).
2. Verify the corrected dirty-revision bump sites (`document_crud.go:634`, `:641`; `wiki_dirty.go:139` via
   `chunk.go:2305`), then re-derive the item-5 rule for X6. It was premised on "only clearParseResults bumps".
3. Optional, cheap: one runtime check of RC-720. Send one chunk-switch PATCH to a lab fork document through the lab
   API, capture the error body (expected: the bounded engine's `unsupported chunk update`), and update the entry.
4. Then the X5 cell table and brief, as 13t item 3 (staging C-row, RC-718 C-row cells, RC-719 named difference,
   discard-context rule, rows A6/A7 residual (b)), plus row 3 "NO today; YES after RC-720". X5 diff review: complex tier.
5. X2b table can run in parallel.

## State notes

- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged after Terra's run). `AGENTS.md` holds the
  operator's change and stays unstaged.
- Named gaps carried forward: whether the sidecar writes D's vision points outside the lease (enumeration item 6);
  nothing in the enumeration was executed (item 7).
- RC-720 census: prod Qdrant main text collection, 404,203 of 693,047 points have `available_int = 0`, which a count
  cannot separate from fork-internal rows. A payload breakdown would settle whether prod users switch chunks.
- Worktrees removable as 13t: `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x4`, `-rc650x9`,
  `/home/jo/rf/ragflow_go-rc710`; `-rc650x3` waits for X5.
- Lead lessons 13u: a writer the bounded engine refuses is not an overlap, it is a parity defect. Check the engine's
  admitted shapes (`docengine.go` comments at `:600-605`) before calling an unfenced writer a race. The advisor caught
  that I had told the user "switch left open on purpose, matches prod" before reading the engine; the rebase record
  (R03) settled the intent.
- Trial numbers 13u: Terra review 60 tool calls / 5 min, 3 corrections to F-rows, 6 added writers (unverified); lead
  about 35 turns.
