# Handover 2026-12-12g (lab session): RC-649 A7 and A2 pass; RC-699 merged

This handover replaces 12f. The next free register number is **RC-700**. The 12c rules still apply:

- Scripted steps are adopted.
- Daily budget: run `python3 ~/.claude/tools/daily_budget.py` at start, at fan-outs and at breaks. On exit 2,
  write and commit the handover, do **not** call the handoff tool, and tell the operator. The last reading was day
  0, 10.0 of 16.7 points.

## Done this session

The ledger entry is at the top of `go_migration_execution.md`. Per-scenario evidence is in
`audits/rc649_acceptance_20261212/README.md`.

- **A7 PASS.** Three graceful stops (`docker stop -t 60`, about 0.6 s each, exit 0) during one held batch.
  - After each stop, `claim_attempts` was 0 and the lease ended at the stop.
  - Each re-claim came about 3 s after the start. The row was never `failed`.
- **A2 PASS, third ordering.** d1's parse finished before the claim.
  - The killed batch was `doc_enabled(d2)`, `doc_deleted(d1)`, `doc_completed(d1)`.
  - The first claim after the dead lease expired carried those three plus `doc_disabled(d3)`, with
    `claim_attempts` 2, then 0 after the ack.
  - d1's source chunks equal `chunk_num`. `pending` was observed directly in step 2.
- **The hold technique** works without a stub change. The stub fails replies 0-2 (the wiki "final editor") with
  HTTP 500, and a gate before each stop or kill checks three things: no ack or fail line, a live token, and 500s in
  the transcript. The stub run is swapped only while the ingestor is down (`a7.sh`, `a2.sh`).
- **RC-699** is fixed and merged to spike `543c08ae8e`, **not deployed**.
  - The new log is `claim folded unacked inflight entries to the backlog head`.
  - Terra r1 said FIX on docs and harness only, and F1-F3 were folded.
  - The register entry is updated.
- **Fixture:** W and S are kept. All four W documents are enabled. W is `completed`/0 with empty queues. No stub run
  is open.

## Next

1. **U4b (RC-672):** design first. The trace is in `rc672_trace_20261212.md`. RC-699 ships with U4b's deploy.
   - **Required in that deploy's DONE:** re-run `a2.sh` and the §4 log scan on the fixed binary. Expect zero
     old-literal lines, and exactly one `claim folded…` line with `claim_attempts` 1. A2 (ii) was scored only on the
     old literal, and the scripts' new check has not run yet.
   - RC-699 test logs are in `audits/rc699_evidence/`.
2. **Then U6 and U5.** A6 and A8 follow them.
3. **Blocked:** U7 stays blocked, and RC-673 waits on prod's RC-643 fix.
4. **Operator note** (carried from 12d item 4): U4 is weak evidence on credits. The operator decides whether the
   scripted-steps trial needs a larger stage.

## State notes

- **DB dump before A7/A2:** `ragflow-go-lab/backups/ragflow_go.pre-rc649a7a2-20261212T132246Z.sql.gz`.
- **Main checkout:** the md5 of `.serena/project.yml` is `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` is the
  operator's change; leave it unstaged.
- **Worktree** `/home/jo/rf/ragflow_go-rc649` is on branch `rc699/fold-log`, already merged into spike. It can be
  reused for U4b once it is fast-forwarded to spike.
