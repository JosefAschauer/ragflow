# Handover 2026-12-12e (lab session): U4 merged and deployed

This handover replaces 12d. The next free register number is **RC-699**. The 12c rules still apply:

- Scripted steps are adopted.
- Daily budget: run `python3 ~/.claude/tools/daily_budget.py` at start, before fan-outs and at breaks. On exit 2,
  write and commit the handover, do **not** call the handoff tool, and tell the operator. The last reading was day
  0, 8.0 of 16.7 points, early this session. The day ends around 01:40Z.

## Done this session

The ledger entry is at the top of `go_migration_execution.md`.

**Reviews**

- **U4 Astra r1** (`rc649_u4_diff_review_r1.md`): SHIP, two Low findings.
  - F1: no pin covered the `:1294` exclusion. Folded by the lead as K5c (`82a40fd791`, test only). K5b and K5c now
    share `claimWaitsForCommit`.
  - F2: registered as **RC-698** (lab C). The heartbeat and the publishes wait on the dataset row lock; the lab's
    `innodb_lock_wait_timeout` is 50 s.
- **K5c Sol r1** (`rc649_u4_k5c_review_r1.md`): SHIP. Its F1 is covered by K1. Its observation that
  "`UpdateProgress` expires the lease" was refuted (the line is in `ReleaseClaim`).

**Gates, merge and deploy**

- **Gates** on `82a40fd791`:
  - go: the unit tier and 4/4 fake pins pass;
  - mysql: 6/6 MySQL pins pass;
  - mutants: 9/9 killed. The gate's `MY_PINS` now includes K5c.
- **Merge:** spike merged into `rc649/build` as `d544d1887b`, then `spike/go-qdrant-rc1` fast-forwarded to it. Not
  pushed.
- **Deploy:**
  - binary `2956b9f6…`;
  - backups `ragflow-go-lab/backups/*pre-rc649u4-20261212T123433Z*`;
  - smoke 3/3;
  - log scan clean.
- **Trial record:** `trial_record.md` "U4 result" now has the review cost and the findings by origin.

## Next

1. **Tell the operator** (12d item 4, not done yet): U4 is weak evidence on credits. The stage is small and the
   fixtures are heavy (see the size note). They decide whether a larger stage is needed for the trial.
2. **Open acceptance items** (design §4):
   - A1, A2, A3, A4, A5, A5b and A7 can now run on the deployed lab.
   - A3, A5 and A5b need a deliberately broken model config. A3 writes to the lab: back up first and use a
     throwaway dataset.
   - A6 waits for U5, and A8 for U6.
   - The U4 fence path is unexercised at runtime until then.
3. **Remaining units:**
   - U4b (RC-672): design first; the trace is in `rc672_trace_20261212.md`.
   - Then U6 and U5.
   - U7 stays blocked, and RC-673 waits on prod's RC-643 fix.

## State notes

- `.serena/project.yml` md5 in the main checkout is `26876eb1f0c84ef9a0595b7e492d5eee`.
- `AGENTS.md` is the operator's change; leave it unstaged.
- Worktree `/home/jo/rf/ragflow_go-rc649` (`rc649/build`) equals spike and can be reused for U4b.
