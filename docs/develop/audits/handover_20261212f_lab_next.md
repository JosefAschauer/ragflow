# Handover 2026-12-12f (lab session): RC-649 §4 acceptance run

This handover replaces 12e. The next free register number is **RC-700**. The 12c rules still apply:

- Scripted steps are adopted.
- Daily budget: run `python3 ~/.claude/tools/daily_budget.py` at start, before fan-outs and at breaks. On exit 2,
  write and commit the handover, do **not** call the handoff tool, and tell the operator. The last reading was day
  0, 9.0 of 16.7 points.

## Done this session

The ledger entry is at the top of `go_migration_execution.md`. Evidence is in `audits/rc649_acceptance_20261212/`;
the README there has the per-scenario table.

- **Pass:** A1, A3, A5, A4 and A5b, run on the deployed U4 binary.
  - A1 is the first runtime pass through U4's fenced commit.
  - The tenant default chat model (`user_tenant.llm_id` of tcm-copy) was broken and then restored. It reads back
    equal to before.
- **Blocked:** A2 and A7. The stub has no delay action, and a merge takes about 1 s.
- **Registered RC-699** (lab C): the U2 fold logs the removed sweeper's message. §4's "zero reclaimed" scan item
  and A2 criterion (ii) are wrong as written.
- **Operator note (12d item 4):** given in this session's reply. U4 is weak evidence on credits; the operator
  decides whether the trial needs a larger stage.

## Next

1. **RC-699** (small, lab C).
   - Give the fold a distinct log message (`scheduler.go:432-437`).
   - Correct design §4: the scan item, and A2 (ii) counting only the old literal.
   - It goes before A2 is run, because A2 (ii) depends on it.
2. **Stub delay action.** A design for a per-reply delay (for example `"action":"delay:30"`) in the lab chat stub.
   It unblocks A2 and A7.
   - Find the stub source on the host first. The container's `/stub/chat_stub.py` is a mount; its failure
     actions are near `:333` and `:395-401`.
3. **Then run A2 and A7** on the kept fixture (`res/ids.env`; W `119e1c20…` with d1-d4, S `c6bad93d…`).
   - Start a fresh stub run with `stub_script_v2.json`.
   - A2: drive the kill from a log follower. The ingestor's restart policy is `no`.
4. **Remaining units:**
   - U4b (RC-672): design first; the trace is in `rc672_trace_20261212.md`.
   - Then U6 and U5; A6 and A8 follow them.
   - U7 stays blocked, and RC-673 waits on prod's RC-643 fix.

## State notes

- **Fixture left in the lab:** W, S, two template groups, two canvases (ids in `res/ids.env`). S's document is
  disabled. No stub run is open (both ended).
- `.serena/project.yml` md5 in the main checkout is `26876eb1f0c84ef9a0595b7e492d5eee`.
- `AGENTS.md` is the operator's change; leave it unstaged.
- Worktree `/home/jo/rf/ragflow_go-rc649` (`rc649/build`) equals spike and can be reused for U4b or RC-699.
