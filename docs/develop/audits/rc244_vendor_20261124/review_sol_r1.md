# RC-244 vendor port, review r1 (TIER regular)

Scope: the uncommitted diff in /home/jo/rf/ragflow_go-rc244 (manifest.json, six vendored files, test_vendor.py)
against fork 395392803. Codex gpt-6.2-sol running; in-model checks below are written first.

## In-model checks (written incrementally)

- Q1: each of the six vendored files is sha256-equal to `395392803:<path>` (prefixes afb84789, 25f78afd,
  692882e2, 8df894b0, 3a05c7cd, 154fb9e2); manifest entries (commit 395392803, sha256, bytes) and
  PER_FILE_COMMITS (RC244_COMMIT x6; dialog_service.py removed from the RC242 group) match. No lab_change on any
  of the six. The commit's other four paths are docs plus scripts/verify_vision_rebase.sh.
- Q2: the changed `rag_agent` finally is in the stream branch only (dialog_service.py:5726-5735, inside
  `if stream:`). The lab calls `rag_agent` with stream=False only (canonical_answer.py:694); the vendored
  chat_api.py:1909 is the only other caller, also stream=False; `async_chat` does not call `rag_agent`. So S2 is
  not on the lab path (correction to the brief).
- Q2: TurnTasks.unclean skips `task.cancelled()` (canonical_answer.py:985); a cancelled thread_pool_exec task
  now settles later but still cancelled, so the classification is unchanged. `drain` gathers without cancelling.
  Frames.alive returns once `closed` (set by `draining`/`terminal`), so a draining worker cannot emit frames
  after the turn's draining frame; `event` is only reached through run_turn's `out`.
- Q3: lab-side `thread_pool_exec` caller outside vendor/: canonical_answer.py:598 (setup get_by_id, never
  cancelled by the lab); test_canonical_answer.py:1311 (import only); canonical_index.py:734 is a comment and its
  TOC thread uses asyncio.to_thread. No lab caller of cancel_and_wait. No lab stub of common.misc_utils.

## Codex gpt-6.2-sol (profile: default), exit 0

Raw output: /tmp/ragflow-go-codex-review-rc244.out (final report from line 7099). CodeGraph was initialized in the
worktree; callers/impact run for thread_pool_exec, cancel_and_wait, rag_agent, async_chat, _RenewingLockLease.
Findings: none in scope. Q1 equal; Q2 no dependence (rag_agent stream=False bypasses the changed finally; draining
closes alive under the same lock; unclean treats cancelled as clean; Go stops the silence clock on draining and the
decoder rejects activity after it: chat_fork_stream.go:125, forkanswer/contract.go:447); Q3 no lab caller needs a
change. It ran named host unittest cases only (test_vendor two pins, test_canonical_answer FrameStream/RunTurn/
RouteCopyDrift: 8 passed, 13 skipped) and one read-only probe. Tree left unchanged (git status: same 8 files; a
`.serena/` config dir appeared, untracked; no new __pycache__ under vision_sidecar).

## Verdict

SHIP. Brief correction: S2 (the rag_agent stream finally) is not on the lab path; the lab calls rag_agent only
with stream=False (canonical_answer.py:694), which takes the else branch at dialog_service.py:5743.
