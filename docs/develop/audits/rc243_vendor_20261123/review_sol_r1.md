# RC-243 vendor review r1 (f6cfce7be)

Reviewer: codex gpt-6.2-sol (profile: default). Exit 0, verdict SHIP, no findings. Every cited line was re-checked by the
Claude reviewer agent.

## Findings

None. Every unit passed.

- UNIT Q1 vendored set and pins. VERDICT: PASS.
  - REASON: both vendored blobs equal the fork's c3b07bc96 blobs. The manifest and test_vendor.py agree on commit and sha.
  - EVIDENCE: sha256 of vendor/rag/llm/chat_model.py and test/unit_test/rag/llm/test_rc243_guarded_liveness.py equals
    `git -C ragflow_p1 show c3b07bc96:<path>` (3888a8fc..., aaf17905...). `git log 1d2360ebc..c3b07bc96` on both paths
    shows only c3b07bc96. manifest.json:3202-3205 and :6308-6311 match. test_vendor.py:45 and :350-353 match; the RC211
    entry was removed (old :182-183). Codex ran
    `python3 -B -m unittest test_vendor.VendorTests.test_per_file_commits_are_exactly_the_recorded_ones` and it passed.
  - SCOPE: none.
- UNIT Q1 exclusions. VERDICT: PASS.
  - REASON: the c3b07bc96 hunks in chat_api.py (docstring, L117-123), llm_service.py (`#` comment, L624-625) and
    common/liveness.py (module docstring, L17-25) change no code. Codex also confirmed this with an AST comparison.
    The vision_section_panel_max_pages default comes from c4ac83413, which stays held at base.
    scripts/verify_vision_rebase.sh and the two docs/ files from c3b07bc96 are not in the manifest.
  - EVIDENCE: `git -C /home/jo/rf/ragflow_p1 show c3b07bc96 -- <3 paths>`.
  - SCOPE: none.
  - Recorded drift (not a defect): the vendored common/liveness.py docstring still says "each such unit reports here
    when it ends". That no longer describes chat_model.py. Keeping the fork-equal blob is the accepted trade-off.
- UNIT Q2 reporter cadence and threads. VERDICT: PASS.
  - REASON: the lab installs exactly one reporter, canonical_answer.py:872 `liveness_reporter(self.alive)`, after the
    bound frame is written (:869-871). Frames.alive (:875-888) uses a non-blocking try-lock, a closed check and a
    1 s throttle (ALIVE_MIN_INTERVAL, :519), so a per-chunk call costs one try-acquire and one clock read, and at most
    one frame is written per second. After draining sets `closed` (:893), no further alive frame is written, so the Go
    rule "frame after draining" cannot trigger (contract.go:456-457). An alive frame before bound cannot happen either,
    because the reporter is installed after bound.
    Go handles `alive` only as touch() (chat_fork_stream.go:139-140 -> forkSilence.touch :407-414). It counts nothing,
    and the Go stream code has no frame-count limit. The vendored chat_api.py:1868 install is the fork's REST path and
    is not on the lab runtime path.
    Lab tests drive scripted async_chat stubs, not the real chat_model. test_canonical_answer.py:1408-1441 already
    covers bursts of 50 reports and reports from worker threads, and no lab or Go test pins an exact alive count.
  - EVIDENCE: the file:line references above. Codex ran
    `FrameStreamTests.test_alive_is_throttled_dropped_when_the_lock_is_held_and_after_close` and a pipe check with
    worker-thread bursts; both passed.
  - SCOPE: none.
- UNIT Q3 no reporter. VERDICT: PASS.
  - REASON: report_liveness returns when the ContextVar is None (vendor/common/liveness.py:34-38). That covers
    non-stream turns (the reporter is installed only on the stream_mode branch, canonical_answer.py:643-646) and
    ingestion. report_liveness was already imported (chat_model.py:39).
  - EVIDENCE: the source above.
  - SCOPE: none.

## Recorded gaps (do not block)

- The 10 RC-243 pins cannot collect in the lab forktest harness, because they import api.apps at module level
  (RC-142 class). Prod ran them on the identical blob.
- A live run from Go through the sidecar was not exercised. Codex's own asyncio host check timed out inside its sandbox,
  while the direct worker-thread check passed.
- The sidecar lab-runtime suite was still running separately. sidecar_suite/test_canonical_abstain.txt is shown as
  modified in the worktree; that comes from the suite run, not from this review.

## Verdict

SHIP

## Impact checked

- Tool: the `codegraph` CLI in /home/jo/rf/ragflow_go-rc243 (own index). Grep was used for literals and for method-value
  sites that CodeGraph misses.
- report_liveness, 15 callers, all in vendor: liveness.wrapper; chat_model `_stream_give_up`; `_exceptions`;
  `_exceptions_async` x2; `async_chat_with_tools`; the new guarded and qwq sites; the vendor tests.
- liveness_reporter install sites: vendor chat_api.py:1868 (fork REST) and canonical_answer.py:872, which CodeGraph
  misses as a method-value site; grep found it. Everything else is in vendor tests.
- Frames.alive: referenced by Frames.reporting (:872) and test_canonical_answer.py:1229-1238. Frames.reporting is
  referenced by handle (:370).
- _async_chat_guarded: caller _async_chat (chat_model.py:1261).
- Base and LiteLLMBase async_chat_with_tools: no static callers. They are reached dynamically through
  LLMBundle.async_chat, which Codex checked in source (llm_service.py:625).
- Go consumers of `alive`: forkanswer/contract.go:468-471 (decode, ordering rules), service/chat_fork_stream.go:139
  (touch), and the forkSilence callers forkRelay (:92), startForkKeepalive (:460) and the test idleClock.
