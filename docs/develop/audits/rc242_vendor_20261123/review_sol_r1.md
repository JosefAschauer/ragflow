# RC-242 vendor review, sol r1 (commit 4446ecdc3 on 5c2c9f1c7)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.171.0, read-only sandbox, exit 0; findings re-verified in-model.
Raw Codex output: /tmp/ragflow-go-codex-review-rc242.out (not retained in the tree).

## Impact checked

CodeGraph is initialized in /home/jo/rf/ragflow_go-rc242. Codex ran the `codegraph` CLI (impact, callers, callees) for each symbol. The reviewer re-ran `codegraph callers` for forkRefusals and forkTurn. Grep was used only for literal sweeps: TTS names in the vendor tree, monkeypatches of `dialog_service.tts`, and `audio_binary`/RefuseTTS in internal/.

| Symbol | Callers / readers |
|---|---|
| clean_tts_text (dialog_service) | dialog_service.tts; test_rc230_revision_stream.py:235 (unchanged, fork-equal at e71a89ee4). Canvas.tts uses its own nested cleaner. |
| split_tts_sentences, TTS_SENTENCE_END | synthesize_text; Canvas streaming scheduler; test_rc242_tts_sentences.py |
| synthesize_text | dialog_service.tts, Canvas.tts, RC-242 tests; calls synthesize_with_cache (still exported) |
| _tts_async | the 10 await sites in async_chat_solo / async_chat / rag_agent helpers (dialog_service.py:569,592,2244,4187,4191,4264,5648,5673,5691,5757) |
| dialog_service.tts | _tts_async only (runtime); monkeypatched by 5 untouched test files plus test_gaussdb_dialog_sql. _tts_async resolves `tts` as a module global at call time, so the patches still apply. |
| Canvas.tts | Canvas._tts_worker and RC-242 tests. Lab agents are Go-owned (internal/agent/component/message.go:296). |
| async_chat | vendored REST routes, conversation_service, rag_agent; lab: canonical_answer.run_turn, reached from Go forkTurn (sole caller: ChatCompletions, chat_session.go:1272) and from harness/w2a_step0.py:950 |
| forkRefusals (Go) | only forkTurn (chat_fork.go:160), the single user of s.forkAnswer |

## Findings

No defect introduced by 4446ecdc3. One pre-existing boundary gap:

| # | UNIT | VERDICT | REASON | EVIDENCE | SCOPE | Severity | Status |
|---|---|---|---|---|---|---|---|
| 1 | Fork-chat TTS refusal | Pre-existing gap (not a regression) | Go checks prompt_config.tts on its dialog snapshot, but the worker reloads the dialog by id and resolves a TTS model from the fresh row without repeating the refusal. A chat-config write landing between the two reads lets a TTS turn reach Python. After this commit that turn would make one provider call per sentence on a to_thread worker. Model construction is still gated by the worker's endpoint check. | internal/service/chat_fork.go:351; internal/service/chat.go:1065 (UpdateByID); vision_sidecar/canonical_answer.py:594 (get_by_id reread); vision_sidecar/vendor/api/db/services/dialog_service.py:685; endpoint check canonical_answer.py:234 | Go/sidecar boundary (refusal re-check in the sidecar, or Go passing the snapshot). Not this vendor commit; belongs in the bug register. | Low-Medium (Codex: Medium) | VERIFIED from source; no live race exercised |

## Q1 vendor completeness and parity: confirmed

- All 9 vendored blobs sha256-equal `git -C ragflow_p1 show e71a89ee4:<path>` (reviewer recomputed all 9).
- The 9 manifest entries carry commit e71a89ee4 with sha and bytes matching. The only non-hash manifest change is the new test entry. source_head is unchanged (22bb64331), as in earlier per-file updates.
- The PER_FILE_COMMITS digests in test_vendor.py equal the fork blobs.
- Fork e71a89ee4 touches 14 paths. The 5 not vendored are 4 docs plus scripts/verify_vision_rebase.sh, none of them in the manifest.
- No untouched vendored file imports a removed or renamed name. The sync `tts` keeps its shape. test_rc230_revision_stream.py (monkeypatches tts, calls clean_tts_text) is fork-equal and unchanged at e71a89ee4. Its "within the TTS cut" assertion still holds without the cap.

## Q2 lab runtime reach: "no lab runtime reach" is slightly too strong

The changed generator and `_tts_async` ARE on the lab path (canonical_answer -> async_chat). For every Go-served turn, prompt_config.tts is falsy (refused at chat_fork.go:351), so tts_mdl is None. `_tts_async` then returns `tts(None, text)` = None inline, with no await suspension or thread hop. Event order and audio_binary (None) are unchanged at all 10 sites. The Go relay (chat_fork_stream.go onEvent) forwards events without inspecting audio_binary. The only exceptions are finding 1 (pre-existing race) and the harness, which calls run_turn directly without the Go refusal, gated by the endpoint check. No lab-owned Python depends on the sync call shape. Agents are Go-owned; Canvas.tts is not a lab runtime path.

## Q3 asyncio.to_thread vs the lab loop: no interaction

The worker uses plain asyncio.new_event_loop() (canonical_answer.py:1030) with a task factory (:934) and drain(). It never calls set_default_executor. lab_imports.py controls import origins only. to_thread uses the loop's default executor and copies contextvars, so a worker would keep the turn binding. On lab-served turns the to_thread branch is never taken (tts_mdl None). A cancelled await does not block on the worker, which is the fork's stated RC-244 rationale.

## Tests touched

Only vendored fork tests: test_rc242_tts_sentences.py (new) plus 5 stub updates; test_vendor.py pins. No lab-owned test changed.

## Verdict

SHIP. Record finding 1 in the production bug register as a pre-existing lab-boundary gap. It is not a fix for this commit.
