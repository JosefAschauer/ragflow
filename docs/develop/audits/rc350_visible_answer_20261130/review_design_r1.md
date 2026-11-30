# RC-350 design review r1 (codex gpt-6.2-sol + own verification of every finding)

Reviewer: codex gpt-6.2-sol (profile: default), binary 0.172.0. Raw output:
/tmp/claude-1000/-home-jo-rf-ragflow-go/233b32c6-0824-4745-b596-58e8e4563587/scratchpad/codex_rc350_design.out
Tree untouched (git status: only pre-existing untracked files).

## Impact checked
- ExtractVisibleAnswer: 6 prod sites (grep + codegraph): chat_pipeline.go:1417 (via wrapper :3320), :1842, chat_session.go:1447,
  openai_chat.go:393, :482, ask_service.go:276.
- decorateAnswer: 2 callers, chat_pipeline.go:1420 (stream), :1459 (non-stream).
- agentSessionMessageContent (codegraph callers): agentic_pipeline.go:340, agent.go:2837, test agent_persistence_test.go:110.
- AskService.StreamWithOptions (codegraph + grep): handler/search.go:398, handler/searchbot.go:323, Stream ask_service.go:140, 3 tests.
- runToolLoop / ChatWithTools: only chat_pipeline.go:1428 (non-stream AsyncChat). Tool binding chat_pipeline.go:418-426 needs a
  Go modelModule.ToolCallSession in kwargs; openai_chat.go:600 passes nil; chat_fork.go:355-357 refuses tools.
- Consumers read: chat_session.go:1398-1460 (save guard, legacy), :1503-1530 (native final), :1607-1615 (non-stream),
  bot_completion.go:520-560, openai_chat.go:390-454, web/src/utils/chat.ts:86-104.

## Verified
- Q2: python3 -I copy of fork _extract_visible_answer on S0-S7: all expected strings match; idempotent on every shape.
- F1, F2, F3, F5, F6, F8 hold (F3/F5 path is internal/entity/models/chat_tools.go, not models/). F4 lines 67/80/180/387 right.

## Findings (UNIT / VERDICT / REASON / EVIDENCE / SCOPE)
see handback report (same text)

R1 U5 FAIL High. Reasoning-only inline Ask does NOT error today: ask_service.go:254-256 appends only ThinkDeltaText, so
  `<think>T</think>` -> fullAnswer "T" -> passes :277 guard -> final "T". Fork (dialog_service.py:5253-5258) yields a final
  `<think>T</think>\n\n`. D2 guard would add a new error on both Ask endpoints. Also marker reassembly is lossy: stray close
  `T</think>A` in one short chunk -> answer "T" buffered (think_tag.go:111-117), close marker emitted first (:266-268), "TA"
  after -> reassembled `</think>TA` -> "TA"; fork `<think>T</think>\n\nA`. SCOPE: U5 input (raw text, not markers+deltas),
  drop or justify the reasoning-only error, P-U5 S2 expectation, add S6 pin.
R2 U2 FAIL Medium. Raw input makes the think part reach decorateAnswer's citation logic: :3098 RepairBadCitationFormats(think),
  :3100 normalizedOutput=think+ans, :3108 hydration skipped when only think has markers, :3149-3155 citation idx -> doc_aggs from
  think+ans, :3082 stripCitations(think) when !quote. Fork reads body only (dialog_service.py:3625,3629; upstream rc2 :541 too).
  Upstream-Go behaviour (02a8d8fd6, #19899) pinned by TestDecorateAnswer_CitesThinkBlock (chat_pipeline_test.go:386).
  Unreachable on the stream path today (input pre-stripped). SCOPE: decide fork vs upstream-Go, pin [ID:n]-in-think case.
R3 U2 FAIL Medium. Reasoning now inside result.Answer meets strings.Contains("**ERROR**") at chat_session.go:1398 (skip save),
  :1424 and :1505 (error frame). Reasoning quoting the literal flips a good turn to failed. SCOPE: classify on body, pin.
R4 U4 FAIL Medium. Unlisted pin changes: chat_session_stream_audio_test.go:262-265 "final without answer" expects "Hello world!"
  from `<think>thinking</think>Hello world!`; U4 gives `<think>thinking</think>\n\nHello world!`. SCOPE: test inventory.
R5 U2/U7 FAIL Medium. Tool path has no production reach: chat_pipeline.go:418-426 binds only a Go ToolCallSession;
  openai_chat.go:600 nil; chat_fork.go:355-357 refuses; JSON can't produce the interface. "Fixes citations, legacy, OpenAI
  final_content" and the smoke cannot exercise it. SCOPE: state reach, pin via injected session (or scope down).
R6 U7 FAIL Medium. ExtractVisibleAnswer != _remove_reasoning_content (llm_service.py:528-547): fork keeps text unchanged when no
  <think>, or last </think> precedes first <think>, and does not strip tags in the tail. `T</think>A` fork whole / Go "A";
  `<think>T` fork whole / Go "T". SCOPE: dedicated helper or narrowed claim + pins.
R7 U6/C4 FAIL Medium. Fork OpenAI never runs rag_agent (openai_api.py:334,351 async_chat), so C4/C5 "unchanged by decision" has no
  fork analogue. Impact omits native non-stream: chat_session.go:1608 forwards the authoritative answer with think; fork
  chat_api.py:1919 rag_agent(False) -> bundle-stripped A (dialog_service.py:5761-5766). SCOPE: impact + decision wording.
R8 U3/F4 FAIL Low. Fallback also fires for `A<think>T</think>` (returns tagged raw, not untagged reasoning); short reasoning-only
  stays buffered and never reaches fullAnswer (chat_pipeline.go:1802-1817 flush not appended) -> no leak there. Deleting the
  fallback stays right; fix premise, pin both shapes.
R9 U1 FAIL Low. Python str.strip() strips U+001C-U+001F, Go TrimSpace does not; TrimLeft in D1 must be TrimLeftFunc(unicode.IsSpace)
  plus the 4 separators. SCOPE: helper + 1 pin.
R10 F7 FAIL Low. Fork native SSE normalizes before structure_answer persists (chat_api.py:1857-1858 -> conversation_service.py:213-217),
  so stored native turn is normalized; "un-normalized" holds for legacy only. SCOPE: F7/O2 wording.
Verdict: NEEDS CHANGES.
