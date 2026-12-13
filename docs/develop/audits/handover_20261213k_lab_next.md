# Handover 2026-12-13k (lab session): RC-710 merged, deployed, A6 S-1 PASS; RC-649 §4 acceptance complete

This replaces 13j. The next free register number is still **RC-713**. The 12c rules still apply:
- scripted steps;
- `python3 ~/.claude/tools/daily_budget.py` at start, fan-outs and breaks (on exit 2: commit the handover, no
  handoff tool, tell the operator). At 13k it read day 1, 0.0 of 16.7.
- Sonnet for coding agents when good enough;
- Terra r1 and Neon r2 for reviews.

## Done this session (13k)

- **Merge:** `rc710/fix` merged into `spike/go-qdrant-rc1` as `66f6fa23e4` (3 commits: diag matrix, diag cells, fix
  `03efb6dfd8`).
- **Lab deploy:** binary `08827df0…` in api, ingestor and admin, 0 restarts.
  - Previous binary: `ragflow-go-lab/backups/ragflow_server.pre-rc710-20261213T115228Z` (`98d8478a…`).
  - DB dump: `ragflow_go.pre-rc710-20261213T115217Z.sql.gz`.
  - Smoke: 3/3 datasets, HTTP 200 with 30 chunks each. Log scan clean.
- **A6 re-run in full on `08827df0`:** PASS.
  - `a6_s1.sh` ran S-0 and S-1. In S-1 a disable was published inside the first enable batch, the failing run's
    timing shape; this is one sample, and the pins are the deterministic proof.
  - `a6_ov.sh` ran the overlap rounds and A6b, both cells.
  - README row "A6 (re-run, RC-710 fix)". RC-710 is registered FIXED. Ledger checkpoint written.
  - RC-649 §4 rows A1-A8 (and A5b) all pass now.
- **Void first attempt:** the stub `begin` line had lost its space after an Edit, so no stub run was active. It was
  stopped after `D_REF` and the fixture was healed under stub run `rc649a6r_heal`. Output:
  `res/a6_rc710_aborted1/`. Lesson: after editing a script line, `diff` it against its source before running it.

## Next

1. **Pick the next lab unit.** U7 stays blocked (OQ11). RC-673 waits on prod's RC-643.
   - Candidates found by the RC-710 work: RC-712 (C) and RC-709 (D) wait for their triggers; RC-711 (C).
   - Otherwise scan the ledger's "Remaining" lines and the register for open lab A/B entries, then choose by the
     vision critical path.
2. **Enterprise sync:** check whether the enterprise repository's `*_ee.go` sets the removed `engineReader.db`.

## State notes

- **Main checkout:** `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` (the operator's change)
  stays unstaged.
- The worktree `/home/jo/rf/ragflow_go-rc710` and the branches `rc710/diag` and `rc710/fix` are merged and can be
  removed.
