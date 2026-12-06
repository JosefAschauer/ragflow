# Review r1: U0-G producer enumeration (`u0g_producers.md`)

Reviewer: codex gpt-6.2-sol (profile: default; Codex app binary 0.174.0, `-s read-only`), each finding re-verified in-model against source.
Scope: `docs/develop/audits/u0_revendor_20261206/u0g_producers.md` at HEAD `e7dde84b8`; `git diff 57ca88bd9 e7dde84b8 --stat -- internal/` is empty.
Read-only review. Nothing else was edited.

## Impact checked

| Symbol | Tool | Result |
|---|---|---|
| `NextThinkDelta` | `codegraph callers` (worktree) | `StreamThinkTagDelta` (think_tag.go:390), `Emit` (service/agent.go:236), `sender` (chat_pipeline.go:5059, 5067), plus 9 test functions. Matches the doc. |
| `StreamThinkTagDelta` | `codegraph callers` | `run` (ask_service.go:289), plus 4 tests. Matches. |
| `NextThinkDelta` | `codegraph impact` | 20 symbols: `StreamThinkTagDelta`, `AskService.run`, `Emit`, `sender`, `AsyncChat`, `AsyncChatSolo`, plus tests. Matches; the method-value hop `service/agent.go:2356-2357` is not shown by codegraph and was read directly. |
| `EmitAgentMessage` | `codegraph callers` | `component/agent.go:476, 596, 1219, 1221, 1229`; `agentic_rag/agent.go:872`; tests. Matches. |
| `HandleStreamingResponse` | `codegraph callers --limit 60` (Codex) + grep | 50 non-test driver files. Matches. |
| `ChatStreamlyWithSender` implementers | grep `func (.*) ChatStreamlyWithSender(` | 70 non-test methods = 50 HSR + 8 own-stream (anthropic, bedrock, cohere, google, jina, novita, ollama, replicate) + 11 error stubs + `ChatModel` (types.go). Complete; no file defines two. |
| `SuppressAgentMessageEvents` | grep (literal) + read | Set only at `canvas/scheduler.go:927` (`isAgent && !deferToMessage`); read at `runtime/context.go:260`. Not considered by the doc (finding F1). |
| `WithComponentExecutionOptions` / `resolveComponentExecutionOptions` | grep + read | `canvas/node_body.go:311`, `scheduler.go:572`, `loop_subgraph.go:257`: every canvas component invocation gets these options. |
| Serena `find_referencing_symbols` | not run | Gap. Serena MCP tools are not in this reviewer's toolset, and the `serena` CLI (`serena tools --help`) offers only `list`/`description`, no tool invocation. Mitigation: a non-test grep of `NextThinkDelta|StreamThinkTagDelta` returns only the four call sites plus definitions/comments, with no function-value use. Also, `diff -q` shows `think_tag.go`, `chat_pipeline.go`, `ask_service.go`, `service/agent.go`, `component/agent.go`, `runtime/context.go` byte-identical between the main checkout (Serena's root) and the worktree, so the doc's Serena results apply. The one method-value site (`emitter.Emit`, service/agent.go:2356-2357) was read directly. Its bound values `agentMessageEmit/Finalize/Reset` have no other use in `service/agent.go`. The post-run fallback (`service/agent.go:2552-2580`, `emitAgentMessageEvents` at :167) writes through raw `emit`, not the parser. |
| `sender(` clusters in openai.go / ragcon.go / xiaomi.go / aliyun.go | read enclosing funcs | All in `TranscribeAudioWithSender`, `AudioSpeechWithSender`, `readOpenAITTS*`, `readXiaomiASR/TTSStream`. Doc's "outside chat streaming" claim holds. |

## Findings

### F1. E2 has no production reach; the eager-mode side finding describes an unreachable state
- UNIT: Entry E2 row, agent-layer table, Jina NOTES ("agent sends it as `msg.Content` through E2"), side finding on `agent.go:463`.
- VERDICT: FAIL (accuracy). Does not change the safety conclusion.
- SEVERITY: Medium.
- STATUS: VERIFIED (sub-agent sentence INFERRED).
- REASON: The doc says E2 receives every `EmitAgentMessage` whose ctx has no deferred sink. It misses the suppression branch. Every canvas component runs with `resolveComponentExecutionOptions`; an Agent node gets either `DeferAgentToMessage` (its deltas go to the Message sink) or `SuppressAgentMessageEvents` (`isAgent && !deferToMessage`). The suppression branch returns before `state.emit` and does not set `state.emitted`. A deferred Agent runs under the Message node's ctx (options all false) with a sink installed, so it takes the sink branch. Premise check: Agent nodes are built only through `buildNodeBodyWithOptions` with resolved options (`scheduler.go:572-573`, `loop_subgraph.go:257-258`; the Parallel item workflow reuses `buildSubWorkflow`). `node_body.go:311` is the only component `Invoke` in `canvas/`. `isAgent` uses `EqualFold(name, "Agent")`, and `Agent` is the only registered name for the factory (`component/agent.go:2165`). INFERRED: sub-agent tools (`agent.go:916`) inherit one of the two contexts through the eino tool ctx. So no production canvas path reaches `agentMessageDeltaEmitter.Emit` -> `NextThinkDelta`; E2 is exercised only by tests. Consequences: (a) the "streams only the first delta" side finding needs an emitter ctx with neither sink nor suppression, which production does not build (under suppression `AgentMessageEventsEmitted` stays false, so the guard never trips); (b) Jina's tail does not reach the parser through E2 in production. Over-inclusion is conservative, so "None found" still stands.
- EVIDENCE: `internal/agent/canvas/scheduler.go:905-928` (`SuppressAgentMessageEvents: isAgent && !deferToMessage` at :927); `internal/agent/canvas/node_body.go:311`; `internal/agent/canvas/loop_subgraph.go:257`; `internal/agent/runtime/context.go:239-254` (sink), `:260-266` (suppress returns before emit, no `emitted`); `internal/agent/component/agent.go:1003-1021` (deferred Open under `openCtx` + sink); `internal/agent/component/message.go:449` (only Open caller); `internal/agent/component/agent.go:916` (sub-agent tool).
- SCOPE: Doc text only: E2 entry row (add the suppression branch and the option source), agent-table NOTES, Jina NOTES, side finding (restate as "reachable only with an emitter ctx lacking both sink and suppression; no production builder found"). The DESIGN §4 plan may note that E2's change is test-observable only.

### F2. Retry-wrapper and resolved-invoker reach is misattributed to citation grounding
- UNIT: Interface seams list; retry table row `retryInvoker.Stream`; agent table row `applyCitationGrounding`.
- VERDICT: FAIL (accuracy). Conclusion ("no replay after partial output") unaffected.
- SEVERITY: Low.
- STATUS: VERIFIED.
- REASON: `applyCitationGrounding` uses `getDefaultChatInvoker()` (agent.go:566), which is the installed `einoChatInvoker` or the same type as fallback. The `retryInvoker` re-wrap at `llm.go:955-969` belongs to the LLM component, whose deferred stream writes to the Message sink, not to the grounding path. `NewResolvedInvoker` (`llm.go:530`) has no non-test caller, so `resolvedModelInvoker.Stream` is not on the grounding path either. Additionally (both paths moot per F1), the E2 statement "each message is one driver `sender` call (`llm.go:845-868`)" omits `EinoChatModel.Stream`'s tool-bound branch (`llm.go:805-817`), which sends one whole `Generate` result; that turn is new text, so it is SINGLE/DELTA-shaped, not cumulative.
- EVIDENCE: `internal/agent/component/agent.go:566`; `internal/agent/component/llm.go:177-182`, `:530-534`, `:955-969`; grep `NewResolvedInvoker(` -> definition only; `internal/entity/models/llm.go:805-817`.
- SCOPE: Doc text: retry table, seams list, grounding row, E2 chain note.

### F3. Promoted-method counts are wrong
- UNIT: Entry-sites chain note "28 driver types embed another driver ...".
- VERDICT: FAIL (accuracy). Classification unaffected.
- SEVERITY: Low.
- STATUS: VERIFIED.
- REASON: Of the 28 embedding types, three declare their own `ChatStreamlyWithSender` and are already among the 50 HSR files: `GreenPTModel` (embeds `*OpenAIAPICompatibleModel`, own method at greenpt.go:109), `OpenAIAPICompatibleModel` (the single `*VllmModel` embedder, own method at openai_api_compatible.go:110) and `MWSModel` (the single `*DummyModel` embedder, own method at mws.go:188 using HSR at :204). So promotion yields 23 HSR types and 2 `MinerULocalModel` error stubs; no type inherits the Dummy stub.
- EVIDENCE: `internal/entity/models/greenpt.go:35-36,109`; `openai_api_compatible.go:38-39,110`; `mws.go:31-33,188,204`.
- SCOPE: Doc counts only.

### F4. Google side finding understates its trigger
- UNIT: Google row FINDING.
- VERDICT: PASS with correction.
- SEVERITY: Low.
- STATUS: VERIFIED (code); trigger breadth INFERRED from the Gemini API default.
- REASON: Accurate as stated (`google.go:576-580` reads `Parts[0].Text` without `Part.Thought`; genai v1.54.0 `Text()` skips thought parts, `types.go:3393-3397`). But no Go code sets `ThinkingConfig`/`IncludeThoughts` (grep over `internal/`), and Gemini returns thought parts only when thoughts are requested (API contract, INFERRED). So with `Thinking=true` part 0 is normally an answer part, and the duplicate fires on essentially every text chunk, not only "when part 0 is a non-thought answer part". Still a duplicate, not cumulative; RC-369 conclusion unaffected.
- EVIDENCE: `internal/entity/models/google.go:572-596`; `/home/jo/go/pkg/mod/google.golang.org/genai@v1.54.0/types.go:3380-3397`; grep `IncludeThoughts|ThinkingConfig` in `internal/` -> no Google hit.
- SCOPE: Doc side-finding wording; candidate register entry (lab register writer's call).

### F5. Citation and wording corrections
- UNIT: Various evidence cells.
- VERDICT: FAIL (evidence precision).
- SEVERITY: Low.
- STATUS: VERIFIED.
- REASON / EVIDENCE:
  - `handleJinaStreamingResponse` starts at `jina.go:239`, not `:257`; `emit` closure is `:252-260`.
  - `handleOllamaStreamingResponse` starts at `ollama.go:256`, not `:255`.
  - Message deferred `**ERROR**` text is built at `message.go:491` (doc: `:490`).
  - `invokeNow :1219` SINGLE is correct, but the evidence omits the guard that makes it so when `Cite` and `OutputStructure` are both set: grounding deltas are dropped at `component/agent.go:611-613`. Without citing it, the row reads as if grounding deltas plus the whole `:1219` chunk could both reach the state.
  - `ModelCallService.ChatToModelStreamWithSender` forwards its caller's callback (`model_call.go:68-82`); it does not "use its own". The exclusion holds because its sole non-test caller passes an SSE-writing callback (`handler/providers.go:1057-1058`, call at `:1088`).
- SCOPE: Doc evidence cells only.

## Answers to the brief's three questions

1. Is the enumeration complete, with no cumulative producer missed? Yes. All 70 `ChatStreamlyWithSender` methods, the failover and retry wrappers, the five `EmitAgentMessage` call sites plus `agentic_rag`, and the single method-value install are covered. None yields cumulative text or a cumulative error tail. The defects are over-inclusions and counts (F1-F3, F5); none hides a producer.
2. Are the "Not reached" claims backed by call path? Yes for every listed item. One clarification is needed: `ChatToModelStreamWithSender` is excluded by its sole caller's callback, not by an own callback (F5). The doc should add one "Not reached" item: E2 itself in production canvas runs (F1).
3. Are the two side findings accurate as stated?
   - Google duplicate: accurate, but understated. It fires on essentially every text chunk when `Thinking=true` (F4).
   - Eager-mode guard (`agent.go:463`): not accurate as a production behaviour. The code reading is right: with an emitter, no sink and no suppression, only the first delta passes. Production canvas never builds that ctx, because eager Agent nodes are always suppressed (F1). It is reachable only from tests or a future non-canvas caller.

## Verified clean

- Driver layer: all 70 `ChatStreamlyWithSender` methods enumerated and classed; no driver builds a cumulative chunk. HSR (`response_handler.go`) forwards per-event deltas; `sender` is passed unchanged.
- Jina in-band tail: `jina.go:168-178` sends `"**ERROR**: " + err` only, then `"[DONE]"`, returns nil. Delta-shaped. In Ask, the `[DONE]` send returns `errStreamDone`, wrapped with `%w`, which `chatStreamWithContext` matches (`model_chat.go:58`) so no `errCh` entry: the doc's description holds.
- E1 (`model_chat.go:37-66`), E3/E4 (`chat_pipeline.go:5053-5072`, call sites :1291, :1625) and `ChatModel.ChatStreamlyWithSender` (`types.go:848-860`) add no accumulation, retry or replay.
- `EinoChatModel.Stream` failover (`llm.go:885-976`) never replays after a delta.
- `retryInvoker.Stream` retries only when nothing was emitted (`llm_retry.go:173-193`).
- Not-reached claims: deferred sink -> Message -> `EmitCanvasMessageEvent` (no parser); chat tool path own callback; mindmap; agentic_rag (`OnDelta` always set, sole `Run` caller `agentic_pipeline.go:261`); chat `**ERROR**` results; `[DONE]` handling per entry; sidecar CV tails cannot reach Go `NextThinkDelta`.
- eino v0.10.0-alpha.33 `react/option.go:295-303` converts the model callback stream one-to-one.
- Unmapped `sender(` clusters (openai, ragcon, xiaomi, aliyun) are audio/TTS/ASR only.

## Process notes

- `git status --short` in the worktree after Codex exited showed modified `vision_sidecar/{ANSWER.md,canonical_answer.py,fork_embedding_check.py,test_*.py,testdata/embedding_check_golden.json}`. Their mtimes (20:07) are after Codex finished (20:06:30) and Codex ran `-s read-only`; they are not from this review. Presumably concurrent work in this worktree; the caller should confirm.

## Verdict

APPROVE WITH CHANGES. The central conclusion holds: no Go producer that reaches `NextThinkDelta` yields cumulative text or a cumulative error tail, so the RC-369 Go mirror is safe on the producer side. F1 (E2 is not reached in production; the eager-guard side finding describes a state production does not build) and F2-F5 are accuracy fixes to the record. None of them changes the mirror decision. Codex's own verdict was REVISE, driven by F1/F2; I downgrade because both are over-inclusions of reach, which cannot hide a cumulative producer.
