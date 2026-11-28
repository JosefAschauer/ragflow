# RC-276 astra review (1762db17b..e59dc3e85, worktree /home/jo/rf/ragflow_go-rc276)
Reviewer: codex gpt-6-astra (profile: default), raw output scratchpad/codex-rc276-astra.out; findings verified in-model.

F1 Medium VERIFIED legacy stream final drops audio_binary
- chat_session.go:1423 finalLegacyAnswer = structureAnswer(...) (audio nil, chat_session.go:2179); result.AudioBinary never copied; final chunk emitted at :1555-1560.
- Producer with final-only audio: chat_pipeline.go:952-963 (empty_response: delta via sendResult w/o TTS, final with synthesizeTTS).
- Python: chat_api.py:1845-1851 final_chunk = {**final_answer} keeps audio; dialog_service.py:2255 final audio.
- Test pins the loss: chat_session_stream_audio_test.go:483-489 "legacy/final with audio" -> nil.
- Pre-existing (before diff legacy carried no audio at all), but the diff's own test pins it.
- Fix: finalLegacyAnswer["audio_binary"] = result.AudioBinary after :1423; flip the test expectation.

F2 Low SUSPECTED web shared/widget path has no per-segment audio buffer
- logic-hooks.ts:363-372 setAnswer({...d}) newest-wins audio_binary; batched frames lose segments. Main chat has mergePendingChunk (chat-stream/utils.ts:17-25). Pre-existing web, now reachable since chatbot frames carry audio. Register candidate, not in diff scope.

Q2 chatbot marker split: correct. mergeAnswerChunk appends tag after frame text (chat.ts:110-117); marker frame "" then text frame gives "...</think>\n\nHello". Persisted rawAnswer order marker-then-text (bot_completion.go:567-604), unchanged for marker-only results.
Verdict: SHIP WITH FIXES (F1).
