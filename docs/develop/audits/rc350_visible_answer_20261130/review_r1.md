# RC-350 enumeration review: final (codex gpt-6.2-sol + own verification)

Verdict: INCOMPLETE. Site list complete (6 sites). Rows C1, C5, C6, P1 and consumer facts L41-46 have errors.

E1 C6 High: Go input untagged T+A (ask_service.go:249-258 markers not accumulated) -> output T+A, not A; InsertCitations never runs (server.go:323 nil embedder); Go Thinking:false (:234); consumers search.go:408 + searchbot.go:333.
E2 C1 Medium: fork native final IS normalized (chat_api.py:1855-1857) -> <think>T</think>\n\nA; "no normalization" only for OpenAI. Go tool path (chat_pipeline.go:1213-1277) never feeds thinkState -> visibleAnswer "".
E3 C5/Q5 Medium: fork non-stream LLMBundle.async_chat strips reasoning (llm_service.py:668, :536-545) -> fork content = A; Go tool-loop non-stream can carry <think>R</think> (chat_tools.go:155).
E4 L46/C4 Medium: Go OpenAI stream routes only result.Reasoning to reasoning_content (openai_chat.go:415-425); regular no-tool (chat_pipeline.go:1295-1305) and solo (:1725-1738) send reasoning as Answer -> content. No marker routing in openai_chat.go.
E5 P1 Low-Medium: fork column cites lab relay; fork rag_agent final has answer "" (dialog_service.py:5746-5749).
E6 C3 Low: ":1857 non-fork path" is the non-legacy (native) path.
E7 C2 Low: fallback fullAnswer = untagged reasoning + raw content.
E8 L41-45 Low: persistence also uses result.Answer when accumulated text empty (chat_session.go:1402-1404); web merge only when final non-empty and has no tags.
E9 P2 Low: Go TrimSpaces the body (chat_pipeline.go:3077), fork does not.
E10 Low: C1 consumers omit bot_completion.go:449 (final data empty after deltas; persists rawAnswer) and chat_channel.go:462-468 (strips think from final; fork channel path non-stream, reasoning stripped).

## Post-advisor verification
- Full </think> sweep (internal/service, handler, entity/models, agent): no further final-answer stripper the fork keeps. splitInlineThink (agent.go:290) re-wraps; normalizeSQL, deep_researcher chatOnce, extractThinkContent (driver split, matches fork _remove_reasoning_content) are not final-answer strippers.
- E1 qualified: T+A only for inline <think> in content; reasoning-channel text dropped by adapter (model_chat.go:44) -> A. No other embedder setter (ask_service.go:116,131 only). Severity Medium.
- E3 verified both halves: llm_service.py:536-547 returns tail after last </think>; chat_tools.go:155 in runToolLoop.
- E4 verified: send/emit (chat_pipeline.go:1177-1200) do not reroute.
- E5 verified: conversation_service.py:374 relays rag_agent frames.
- C4: final_content gated on need_reference on both sides (openai_api.py:203-211, openai_chat.go:885) - row omits gate, Low.
