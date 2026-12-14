# Handover 2026-12-14b (lab session): X8 implementing, X6 fence reviewed, X10 mapped, RC-731

Replaces 14a. Next free register number: **RC-732**. The 12c rules still apply (scripted steps, `daily_budget.py` at
start/fan-outs/breaks, Sonnet for coding agents, Terra/Sol round 1, Neon round 2). Ledger 14b has the facts.

## State

| Unit | State | Next |
|---|---|---|
| X8 | Brief + gate committed (`e61a9f420c`), Terra r1 folded. Sonnet implementer ran in `/home/jo/rf/ragflow_go-rc650x8` (`rc650/x8`); outcome below under "X8 result" | Lead verification: rerun `x8_gate.sh go`, `unit`, `it` on the commit, read `$EV/mutants.tsv`; then a Terra diff review (one Astra pass is not needed: no concurrency change); merge + deploy (no migration) |
| X6 | Fence design `rc650_x6_fence_design.md` (option C). Sol r1 `rc650_x6_fence_review_sol_r1.md`: approach holds, page DO NOT SHIP | Fold F1, F3, F4, F10, F11 (and record F5-F9 as accepted residuals or pins), then a Neon r2 of the page (round 2 → Neon, 12-12 rule; Neon quota permitting, else Sol) before any X6 brief. Decide the order with RC-731 (below) |
| RC-731 | Registered (B provisional): fork chunk switch refused by the bounded engine, so it never marks dirty | Decide: fix RC-731 before X6 (X6's trigger and P6.1/P6.2 depend on it), or fold it into X6 |
| X10 | `rc650_x10_pin_map.md`: only P10.5 is new (one unit pin, `internal/ingestion/service`) | Small Sonnet unit, or fold into the next ingestion/service brief |

## X8 result

(Filled by the lead below when the implementer reported; if empty, the implementer's report was not received in
14b: read `git -C /home/jo/rf/ragflow_go-rc650x8 log --oneline -3` and `$EV` =
`/home/jo/rf/ragflow-go-lab/build-wp17/rc650x8-evidence/` (`mutants.tsv`, `unit_*.log`, `it_*.log`).)

## Fold notes for the X6 page (lead's reading of Sol r1; verify before writing)

- F1: the unbound/disabled/empty branches never load sources; I11's "digest of the empty selection" is wrong. Either
  those branches load the selection too, or their write window compares the binding/doc state instead.
- F3: writers changing the selection with no L: status toggle (`wiki_refresh.go:42-71`), `DELETE /chunk-store`
  (`tenant.go:244`), chunk remove (marks after the delete, skips the mark on error, `chunk.go:1834-1875`). A change
  after W's re-check is fenced by neither. Options: those writers bump before writing, or take L.
- F4: the digest must include the binding (template ids) and the prior active MAP state, or W must read those under L.
- F10: add pins for: re-load before L, ids-only digest, unordered digest, parent ctx re-load, variant B.
- F11: RemoveChunks marks (not bumps); "large-source" is not an L holder; "held" = after a 1 s wait.

## State notes

- `.serena/project.yml` md5 in the main checkout: `26876eb1f0c84ef9a0595b7e492d5eee`; the operator's `AGENTS.md` change
  stays unstaged. The X8 worktree has an untracked `.serena/` (created by a Codex run); never `git add -A` there.
- Removable merged worktrees (unchanged from 14a): `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x2b`, `-rc650x3`,
  `-rc650x4`, `-rc650x5`, `-rc650x7`, `-rc650x9`.
- Terra r1 F5 (X8): admission is an unlocked row read, so a create racing the post-commit drop can orphan a
  collection; pre-existing for upstream datasets, not yet registered: register it (lab C provisional) if confirmed.
