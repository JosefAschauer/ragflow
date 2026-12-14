# Handover 2026-12-14zc (lab session): budget checker fixed, OQ-U7-1/2 answered, RC-747 widened

This replaces 14zb. Next free register number: **RC-762** (RC-753..761 registered in the follow-up round, see below). The 12c rules still apply (scripted steps, Sonnet for
coding agents, Terra/Sol round 1, Neon round 2).

## Budget: STOP today after ONE more round (operator 2026-12-14)

- `~/.claude/tools/daily_budget.py` was broken: it compared only the spend within a day, against a baseline taken at the
  first call and rewritten mid-day. Days 0-1 spent about 53 weekly points (allowance 33.3) while it printed "ok".
- Fixed: the allowance is now **cumulative**, `(d+1) × 16.7` by the end of budget day d, shared by **all ragflow
  sessions**. No state file (the old `~/.claude/state/daily_budget.json` is deleted). At 13:0xZ it printed: day 2,
  weekly 55% against an allowance of 50, stop line 48.5 → **exit 2, STOP**. Sustainable rate to the Sat 02:00Z reset:
  about 9.9 points a day.
- Operator: "we do another round before we stop for today". So the next session runs **one small round** (below), then
  commits its handover and does **not** call auto-handoff. It tells the operator that the day is done and that the
  allowance grows by 16.7 at about 02:00Z.
- Memory: `feedback_daily_weekly_share.md` and its MEMORY.md line are updated. Prod was told by message (it is the
  "other session"). MEMORY.md is 19.6 KB, close to its read limit: compacting it is due (not this round).

## U7 (RC-649)

- The operator answered: **OQ-U7-1 (b′)**, **OQ-U7-2 (a)**. Recorded at the top of `rc649_u7_design_20261214.md`.
  The design is final.
- Next (a later day, budget permitting): the U7 implementer brief, as listed in 14zb "Next" 1 (Sonnet implementer,
  worktree `/home/jo/rf/ragflow_go-u7`, `codegraph init` first, hard-facts block, B7 pins plus the re-map list, Serena
  on `Publisher` / `txEnqueuer`, diff review at TIER complex). Lab acceptance is gated on RC-644's fix.

## Register: RC-747 (done this session) and the prod relay still owed

- RC-747 entry updated: prod's widening is folded in as C3-C6 (the C4 agent run without access, the C5 `/v1/canvas`
  completion, the C6 agentbot session not bound). Prod: **FIXED, LIVE** (abbb57a68a, invariant 332). Lab: **D** for
  C3-C6, lead-read:
  - `RunAgent` → `loadCanvasForUser(OperationRun)` (`service/agent.go:1797`, `:1168`);
  - the session lookup is bound `(id, dialog_id)`, then `checkAgentSessionRunPermission` (`:2268`);
  - the agentbot route goes through `loadCanvas(OperationRun)` and `RunAgent` / `runReleasedAgent` (`service/bot.go:156`);
  - Go has no `/v1/canvas` routes.
- **Owed to prod (the round to do next):** register **RC-753..RC-759** for prod's N1-N7 and **RC-760** for the
  webhook unit stub red set (`test_agents_webhook_unit.py` api.apps stub lacks `AUTH_JWT`, 17 red cells, not
  gated). Then the next free number is RC-761. Lab classes from the lead's read this session (one line each, light
  treatment; the agent routes are not census go-live routes):
  - N1 (agentbot visitors share the beta token's tenant and can continue each other's sessions): the Go twin has the
    same shape. The session is private to its `user_id` (`permission/database_source.go` `agentSessionResource`), but
    every visitor of a beta token is the same principal. **C proposed**; not read further.
  - N2 (C1 session-existence oracle): **D**. Go `RunAgent` wraps both missing and foreign sessions as
    `ErrUserCanvasNotFound` (`agent.go:1821-1827`).
  - N3 (duplicate-keyword TypeError) and N4 (non-dict metadata 500): **D**. Python kwargs and dict handling; Go binds
    typed structs.
  - N5 (case-sensitive binding compare): **D**. Go binds in SQL (`id = ? AND dialog_id = ?`), with one collation on
    both sides.
  - N6 (C5 `release=true` with no published version, mid-stream): **D**. There is no C5 route; agentbot
    `runReleasedAgent` fails before the stream.
  - N7 (refusal timing from the full-row decode): **D**. There is one bound query; a foreign row never loads.
  - Webhook red set: **D** (prod test harness only).
  - Prod classes are prod's to set (it asked the lab to "give each a class": give the lab class, and propose
    prod A/C where obvious: N1 C, the rest prod's call).
- Then reply to prod with the numbers (copy the `from` address of its last message:
  `uds:/run/user/1000/cc-socks/3423301.sock`, "Ragflow Prod fixes").

- **Follow-up round DONE (2026-12-14):** RC-753..759 (N1-N7), RC-760 (webhook stub) and RC-761 (message-routes stub,
  lab D: file not in the lab tree) are registered and sent to prod. Day closed at budget STOP; no auto-handoff.
- Prod relay received after this handover (now registered as RC-761):
  - New candidate, pre-existing, prod proposes D (test-only):
    `test/testcases/test_web_api/test_message_app/test_message_routes_unit.py::test_search_message_rejects_top_n_above_rest_api_max`
    fails on prod main at `c7954e87d8`: `AttributeError: _DummyMemoryApiService has no attribute 'search_message'`
    (stale test stub). Found by the RC-643 existing-pin baseline; not in the gate. Give it an RC number, lab class
    after a reach check, and include it in the reply with the N1-N7 numbers.
  - RC-643 heads-up: U-A2 adds nullable `task.flow_id VARCHAR(32)` (OP1 a); queue message unchanged; the lab
    mirrors it only if it adopts RC-643. Prod's proper relay follows after its U-A1 review.

## Carried (unchanged from 14zb)

- RC-68's deferred live checks at the P-SYNC syncer deploy.
- RC-748/749: prod classes to come.
- The X8 stale comment in `dropDatasetStoresAfterDelete` (U7 touches `user_delete.go`).
- Merged worktrees that can be removed: the 14u list and `-rc68r1`.
- RC-383's stub-oracle design.

## Housekeeping

- `.serena/project.yml` md5 in the main tree: `26876eb1f0c84ef9a0595b7e492d5eee`.
- The operator's `AGENTS.md` change stays unstaged.
