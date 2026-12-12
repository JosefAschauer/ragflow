# Handover 2026-12-12f (lab session): RC-649 §4 acceptance, first run

This handover replaces 12e. The next free register number is **RC-700**. The 12c rules still apply:

- Scripted steps are adopted.
- Daily budget: run `python3 ~/.claude/tools/daily_budget.py` at start, before fan-outs and at breaks. On exit 2,
  write and commit the handover, do **not** call the handoff tool, and tell the operator. The last reading was day
  0, 9.0 of 16.7 points.

## Done this session

The ledger entry is at the top of `go_migration_execution.md`. Evidence is in `audits/rc649_acceptance_20261212/`;
the README there has the per-scenario table.

- **Pass:** A1, A3, A5, A4 and A5b, run on the deployed U4 binary.
  - The tenant default chat model (`user_tenant.llm_id` of tcm-copy) was broken by SQL for A3/A5b and restored.
    It reads back equal to before.
- **Registered RC-699** (lab C): the fold's log, restored by U2 review fold `000e12d8f1`, reuses the removed
  sweeper's message. §4's "zero reclaimed" scan item and A2 criterion (ii) are wrong as written.
- **Operator note (12d item 4):** given at the start of this session and again in its final report. U4 is weak
  evidence on credits; the operator decides whether the trial needs a larger stage.

## Next

1. **Run A7, then A2,** on the kept fixture (`res/ids.env`; W `119e1c20…` with d1-d4, S `c6bad93d…`). No stub
   change is needed.
   - **Hold window:** start a stub run from `stub_script_v2.json` plus a fail rule `{"kind":"batch","reply":<index
     of an editor reply>,"action":"http500"}` (the stub doc, `chat_stub.py:12-41`). The editor's retries then
     hold the claimed batch for about 62 s (fixture incident: claim 12:46:55.9, failure 12:47:58.6).
   - **Finish:** end the run and begin a clean one from `stub_script_v2.json` before the restart that must
     complete, or the batch burns attempts.
   - **A7:** three graceful restarts, each about 20-30 s after a claim line.
   - **A2:** drive the kill from a log follower. The ingestor's restart policy is `no`. Observe A5b's `pending`
     directly in step 2 while the ingestor is down. Score criterion (ii) against RC-699.
   - **Preflight first:** group `ingestion_task` by `status`; this run's filter used guessed status strings.
     Take a new DB dump.
2. **RC-699** (small, lab C).
   - Give the fold a distinct message (`scheduler.go:432-437`).
   - Correct design §4: the scan item, and A2 (ii) counting only the old literal.
3. **Remaining units:**
   - U4b (RC-672): design first; the trace is in `rc672_trace_20261212.md`.
   - Then U6 and U5; A6 and A8 follow them.
   - U7 stays blocked, and RC-673 waits on prod's RC-643 fix.

## State notes

- **Fixture left in the lab:** W, S, two template groups, two canvases (ids in `res/ids.env`). S's document is
  disabled; d3 is enabled. No stub run is open (both ended).
- `.serena/project.yml` md5 in the main checkout is `26876eb1f0c84ef9a0595b7e492d5eee`.
- `AGENTS.md` is the operator's change; leave it unstaged.
- Worktree `/home/jo/rf/ragflow_go-rc649` (`rc649/build`) equals spike and can be reused for U4b or RC-699.
