# RC-356 design r1 review (final)
Reviewer: codex gpt-6.2-sol (profile: default), each finding re-checked against the code by Claude.
Design at f5f786a52 (byte-identical to the reviewed snapshot); service code = 3c003dad0.

F-A Medium VERIFIED  solo stream: fork stores the accumulated deltas (no final event), but the design stores Go's normalized solo final.
  Evidence: ragflow_p1 dialog_service.py:562-575 (solo stream yields only final:False); chat_pipeline.go:1641; fork_visible_answer_test.go:259 (S8 A<think>T</think> -> <think>AT</think>\n\n).
F-B Medium VERIFIED  legacy stream: fork stores the raw decorated final (think+answer, dialog_service.py:4171) via _format_answer before the visible extraction (chat_api.py:1816-1818 vs :1848); design stores the visible form. Design's "what the fork stores" holds for native only.
F-C High (plan completeness) VERIFIED  edit list misses chat_session_stream_audio_test.go:270, fork_visible_answer_test.go:433 (compile break) and the assertion chat_session_test.go:1500 (TestChatCompletionsStreamFinalCarriesDecoratedReference expects the accumulated tagged form). Fixture line is :371 not :369.
F-D Low VERIFIED  row chat_pipeline.go:968: a non-final emptyResp delta precedes the final (:960-963). Outcome unchanged.
F-E Medium  pins: missing solo cell, legacy stored-form cell, rewrite of :1500 pin; P4 redundant once flag deleted (same shape as P1/P2) and lacks the real agentic \n\n form.
Enumeration of non-error finals otherwise complete; quote=false final has citations stripped (chat_pipeline.go:2872-2874), so no stored-marker gain.
Verdict: FIX-THEN-SHIP
