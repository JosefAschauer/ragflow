# RC-230 vendor unit — review r1

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.171.0, read-only sandbox; findings verified against the code by the reviewer agent.
Scope: `git diff 54dbca5b7 c2918b2dc` in /home/jo/rf/ragflow_go-rc230 (branch lab/rc230-vendor). Codex left the tree clean (git status: only this file and the sidecar_suite outputs untracked).

## Impact checked

- CodeGraph: `codegraph callers/impact` returned **not initialized** for the worktree /home/jo/rf/ragflow_go-rc230 (run `codegraph init /home/jo/rf/ragflow_go-rc230` before the next brief). Impact below is a literal search plus reading of the paths; it is a gap, not a CodeGraph substitute.
- VisionToggleState / load_toggle_state: lab-owned constructor sites none (only vendored test_dialog_service_prompt_sanitization.py:790, keyword construction, new field has a default). Reader in dialog_service.py:1332 (async_chat), field read at :3953 (decorate_answer closure) and :4239.
- suppress_stream_for_verifier: one site, dialog_service.py:4235-4241; consumer path = canonical_answer.py:679-682 (native stream route, stream=True) -> Go relay internal/service/chat_fork_stream.go.
- _finished_answer_events: dialog_service.py:4165; `spoken` only feeds `tts(...)`; frame shape unchanged.
- answer_revision_enabled / revised_answer: lab Go (internal/) none; web only web/src/pages/next-chats/chat/app-settings/__tests__/chat-settings-save.test.tsx; `revised_answer` already existed in the reference trace before this diff (3 occurrences at 54dbca5b7).

## Q1 vendored set — PASS

- 3 files sha256-equal to `git show ef1a26db7:<path>`; manifest bytes/sha/commit match.
- Closure of the new test (test_dialog_service_final_answer, conftest, answer_faithfulness, vision_pipeline, apps/restful_apis/test_openai_stream_no_duplicate.py loaded by path; openai_api.py, llm_service.py) all vendored and byte-equal to ef1a26db7. Import sets of the two service files unchanged.
- test_vendor.py: dialog_service removed from RC232A group, 3 RC230_COMMIT entries, no duplicate keys (Codex: 84 entries agree with manifest).
- No later fork commit touches the 3 paths; ef1a26db7's other files (docs, scripts) are not vendored.

## Q2 lab reach — no break

- Suppressed branch yields the existing invariant-194 shape (one content delta + final) already used by the multimodal suppression; canonical_answer.py:679-682 relays it unchanged; Go relays `data` raw and persists the worker's snapshot. U3 changes only TTS input. Stub harnesses: answer_stub classifies by prompt template (F2 revision) and accepts both response modes.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low (accepted fork design) | vendor/api/db/services/dialog_service.py:4239; vendor/api/db/services/llm_service.py:623-626; internal/service/chat_fork_stream.go:181-187 | With faithfulness+revision on, a text-only stream turn now runs one non-stream `LLMBundle.async_chat`, which reports liveness only on return; a generation longer than the silence bound ends the lab stream as `silent` and the answer is not persisted. | None in this unit: it is fork behaviour documented in design_RC230.md (lines 109-112, 172) and accepted by D-1 (a); record it as a known lab limit. | VERIFIED |
| 2 | Low | vision_sidecar/harness/chat_stub.py:355-365; vendor/rag/llm/chat_model.py:1279-1280 | In strict replay mode a fixture recorded before RC-230 for a text turn with both flags on misses (the guarded non-stream request adds `stream`/`stream_options`), answering HTTP 500. | Re-record such fixtures if any are used; none found under harness/ (default revision is off). | VERIFIED (code); impact on existing fixtures SUSPECTED nil |
| 3 | Low (evidence gap, pre-existing pattern) | docs/develop/audits/rc230_vendor_20261122/tests_required.txt vs tests_run_after.txt | 8 vendored required files were not run before or after, including test_sse_keepalive.py, test_sse_producer_liveness.py, test_sse_response_timeout.py, which bear on U2; no reason is recorded in the RC-230 evidence (the RC-209/232a unit recorded "minus those that fail collection without services"). | Record the exclusion reason in the audit README, or cover these in the lab-runtime suite run. | VERIFIED (omission); reason SUSPECTED |

## Q3 forktest — consistent with no regression

Failed sets identical (7, pre-existing); 1620 -> 1634 passed; test_rc230_revision_stream collected 14, all pass; tests_run differs only by the new file.

## Verdict

SHIP WITH FIXES — evidence only: record the reason for the 8 omitted required tests (finding 3). No code change; findings 1-2 are notes. Codex's own verdict: SHIP WITH FIXES.
