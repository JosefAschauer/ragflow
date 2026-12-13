# Handover 2026-12-13e (lab session): A6 and A8 run; RC-710 diagnosis next

This replaces 13d. The next free register number is **RC-711**. The 12c rules still apply: scripted steps,
`python3 ~/.claude/tools/daily_budget.py` at start, fan-outs and breaks (on exit 2: commit the handover, no handoff
tool, tell the operator), Sonnet for coding agents when good enough, Terra r1 and Neon r2 for reviews.

## Done this session (13e)

- **A6/A8 scenario** `audits/rc649_acceptance_20261212/a6_a8_scenario.md`; Terra r1 APPROVE WITH FIXES, F1-F3
  folded. Scripts `a6.sh`, `a8.sh`, `snap.py` (W snapshot and comparison on the merged rows).
- **A8 PASS.** 8 U6 data points, plus cancels and positive controls (README row A8).
- **A6:**
  - The A6b discriminator passes in both cells, so the U5 status read is proven at runtime.
  - **S-1 fails** and is registered as **RC-710**. After E, D, E, D, E on d2, the merged `wiki_page` rows lack d2
    while entities and relations have it. The last two batches logged `mergeStructureDataset entry products: 0`.
    Evidence: `res/a6/` (`cmp_s1.txt`, `ingestor_log.txt`, snapshots).
- Records: README rows A6 and A8, a ledger entry, and register RC-710.

## Next

1. **RC-710 diagnosis unit**, in a fresh context.
   1. Reproduce S-1 on the lab. `a6.sh` steps 0-2 are enough; references can be re-taken.
   2. Read why the enable path's product load returns 0. Start at `mergeStructureDataset` and
      `LoadDocProductsByDocs`, `kc/reader.go` and `wiki_contribution.go`.
   3. Weigh RC-709's `wiki_contribution_state` row and the status read at claim time.
   4. Decide whether base (the event-type rule) behaves the same: a U5 regression or pre-existing. That sets the class
      and whether RC-649's A6 can close.
2. U7 stays blocked (OQ11). RC-673 waits on prod's RC-643.

## State notes

- Fixture: W `completed`/0. d1-d5 are enabled and compiled, so W's merged rows now carry d5 as well. d2 equals
  `E_REF` (it was taken before d5 existed, so re-take the references). No stub run is active.
- Main checkout `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` is the operator's change:
  leave it unstaged.
- Worktree `/home/jo/rf/ragflow_go-rc649` (`rc649/u5`): keep it until RC-710 decides whether U5 needs a fix.
- MySQL root (performance_schema) probes were refused by the permission layer; ask the operator before relying on
  them.
