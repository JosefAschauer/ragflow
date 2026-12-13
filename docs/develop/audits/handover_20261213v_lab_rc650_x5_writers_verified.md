# Handover 2026-12-13v (lab session): Terra's X5 writers verified; RC-722, RC-723

This replaces 13u. The next free register number is **RC-724**. The 12c rules still apply: scripted steps;
`python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13v: day 1, ok); Sonnet for coding
agents; Terra for routine reviews (state `model: gpt-6.1-terra` in the codex-code-reviewer brief).

## State

| Unit | Where | State |
|---|---|---|
| Concurrent writers | `audits/rc650_x5_concurrent_writers_20261213.md`, lead note 13v + rows 27-32 | **Lead-verified.** Terra's R-7, R-8, R-9 pagerank, C-2 and C-3 hold; the R-9 converge writes collection config only; C-1 is a parity defect (RC-722), not an overlap; C-3 is a Go-only divergence (RC-723). Could-not-settle answers 1-3 and 5 hold. Table cells (rows 3, 7, 13, 16, 17, 21, 24), the lock-facts bullet and the Answer list are corrected. "No X5 fix row" is a ruling to confirm at the table (Next 2) |
| Dirty revision (X6 item 5) | same file, 13v "Item-5 premise"; pointer in `rc650_x5x6_preread_20261213.md` row 5 | Premise re-derived: the run bumps nothing. The rule choice belongs to the X6 brief (lead leans: the run bumps D's revision at its source commit) |
| RC-722 | register, after RC-721 | **new, C provisional**: the structure-graph delete filters on `compiled_graph_kwd` (no writer sets it) and ignores `template_id` |
| RC-723 | register, after RC-722 | **new, C provisional**: the run's prior-output purge deletes the user's metadata (prod's executor never deletes metadata) |
| RC-720 / RC-721 | register | unchanged from 13u |
| X2b | not started | as 13t: HEAD re-read done, four-cell table next |
| X3 | `rc650/x3` `9f6c2f99fc` | unchanged: merges with or after X5 |

## Next

1. Optional and cheap: a runtime check of RC-720 (one chunk-switch PATCH to a lab fork document; capture the error
   body), and optionally of RC-722 (one DELETE with `template_id`, expect `{deleted: 0}`).
2. Open dispositions from 13v: the prod twin of R-7 (PATCH config write with no reset; nearest class RC-122) and of
   C-2's batch metadata route; RC-723's restart trigger (does a FAILED/STOPPED restart with `delete=false` reach the
   runner purge?). At the X5 table, confirm the ruling that none of R-7..C-3 is an X5 fix row (it rests on the
   clear-sites header, not the X5 design), and check whether the discard-context rule leans on the run-start purge
   for a redelivered attempt (clear-sites A1a has no discard).
3. The X5 cell table and brief, as 13t item 3: staging C-row, RC-718 C-row cells, RC-719 named difference,
   discard-context rule, rows A6/A7 residual (b), and row 3 "NO today; YES after RC-720". The 13v rows are context
   for the brief, not cells. The X5 diff review is complex tier.
4. X2b table can run in parallel.

## State notes

- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee` (nothing ran Serena in 13v). `AGENTS.md` holds the
  operator's change and stays unstaged.
- Named gaps carried forward: whether the sidecar writes D's vision points outside the lease (enumeration item 6);
  nothing in the enumeration was executed (item 7). Prod twins of R-8 and R-9 were read and match (no entry);
  the R-7 and C-2 batch twins are open (Next 2).
- Worktrees removable as 13t: `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x4`, `-rc650x9`,
  `/home/jo/rf/ragflow_go-rc710`; `-rc650x3` waits for X5.
- Lead lessons 13v: twice a "writer" dissolved when its body was read: C-1 matched no field any writer sets, and the
  sync's object retirement already checks the run (`checkRun`). Read the guard parameters and the filter fields before
  calling a path an overlap. The advisor caught that `CancelDocParse` passes for every active status and for STOPPED,
  not only RUNNING.
- Trial numbers 13v: lead about 60 turns, no agents, two advisor calls (the second found four undisposed items,
  an unsupported RC-121 mapping and stale table cells).
