# U0-G producer enumeration: what feeds Go `NextThinkDelta` (RC-369 mirror)

Read-only enumeration, 2026-12-06. Worktree `/home/jo/rf/ragflow_go-u0`, branch `u0/revendor`, HEAD `57ca88bd9`.
No code changed. This record does not design the fix. r2: sol r1 APPROVE WITH CHANGES (`review_sol_u0g_r1.md`),
F1-F5 applied; the lead re-checked F1 at `scheduler.go:924-928` and `runtime/context.go:255-266`.

Classes: **DELTA** means each chunk is only new text. **CUMULATIVE** means each chunk is the whole text so far.
**ERROR-TAIL** means an error string is sent in-band as content. Its shape is given in NOTES.
**SINGLE** means the whole text is sent as one chunk into a parser state that has received nothing before it,
so it behaves like DELTA.

## Parser recap (verified)

- `internal/service/think_tag.go:200-206`: a chunk that starts with `state.lastModelFull` is treated as a
  cumulative snapshot, and only its suffix is kept. Any other chunk is appended as a delta.
- `think_tag.go:88-95` (`EnterReasoning`) and `:108-109` (`ExitReasoning`) append `<think>` and `</think>` to
  `lastModelFull`. Why, per the comment at `:89-93`: the fork's driver yields these tags as stream chunks, so they
  are part of the fork's `last_model_full`. Without them, a content chunk that starts with the reasoning so far
  would pass the prefix check and be cut. These lines exist only to keep the prefix check faithful. If the check
  and `lastModelFull` are dropped, the lines have no remaining purpose. Only `chat_pipeline.go:5056/5085` calls
  them; codegraph shows no other callers.
- The final flush (`FlushRemaining`, `think_tag.go:328`) emits buffered parser state only. It takes no producer
  string.

## Entry sites (the four in the brief, plus method-value and wrapper reach)

| Entry | Reached from | Strings fed to the parser |
|---|---|---|
| E1 `think_tag.go:390` in `StreamThinkTagDelta` | `ask_service.go:289` only (codegraph callers) | Each `string` on `ch` from `llm.ChatStream`. The only non-test `StreamingLLM` is `TenantStreamAdapter` (`model_chat.go:75`), built at `handler/search.go:394` and `handler/searchbot.go:322`. It calls `chatStreamWithContext` (`model_chat.go:37`), whose sender forwards only `*delta`: reasoning is dropped (`_ *string`, `model_chat.go:44`), and `"[DONE]"` ends the loop (`:48-49`). Driver errors go to `errCh` (`:62`), and Ask reports them as a separate `AskDeltaError` (`ask_service.go:300-311`), not through the parser. |
| E2 `agent.go:236` `agentMessageDeltaEmitter.Emit` (content only; `thinkingDelta` bypasses the parser, `:224-228`) | Method value `emitter.Emit` (`agent.go:262`). It is installed once, at `agent.go:2356-2357` (`WithAgentMessageEmitterControl`), and called through `state.emit` in `runtime.EmitAgentMessage` (`runtime/context.go:268`). The second method-value constructor, `makeAgentMessageDeltaEmitter` (`agent.go:256`), is test-only (Serena; its project root is the main checkout, whose `internal/service/agent.go` is byte-identical to the worktree file, `diff -q`). One more path reaches `state.emit`: the `EmitCanvasMessage` fallback (`context.go:369`). It runs only when no `CanvasMessageEmitter` is installed, and `agent.go:2358` installs one at the same and only install site, so it is not reached in production (grep: the only installers are `agent.go:2357/2358/2361`). | The `contentDelta` of each `EmitAgentMessage` call whose ctx has neither a deferred sink (`context.go:239-254`: with a sink, `sink` receives the deltas instead of `state.emit`) nor `SuppressAgentMessageEvents` (`context.go:260-266`: it returns before `state.emit`). **No production canvas path builds such a ctx** (sol r1 F1): every component runs with `resolveComponentExecutionOptions` (`canvas/scheduler.go:572`, `loop_subgraph.go:257`; `node_body.go:311` is the only component `Invoke`), and an Agent node gets either `DeferAgentToMessage` (sink) or `SuppressAgentMessageEvents: isAgent && !deferToMessage` (`scheduler.go:924-928`). So E2 is reached only by tests. That sub-agent tools (`component/agent.go:916`) inherit one of the two contexts is INFERRED. The rows below that end at E2 are kept as over-inclusion; they cannot hide a producer. |
| E3 `chat_pipeline.go:5059` (reason) | `plainThinkStream.sender`, passed as the `ChatStreamlyWithSender` callback at `chat_pipeline.go:1291` (`AsyncChat`, no-tool branch) and `:1625` (`AsyncChatSolo`) | `*reason` from the driver's second sender argument, bracketed by `EnterReasoning` (`:5056`) |
| E4 `chat_pipeline.go:5067` (answer) | same as E3 | `*answer`, filtered by `isContentDelta` (`openai_chat.go:573-584`: nil, `""` and `"[DONE]"` are dropped) |

All four entries end at a `*modelModule.ChatModel`, through one of these chains:
- E3 and E4: `ChatModel.ChatStreamlyWithSender` (`types.go:848-860`) calls `ModelDriver.ChatStreamlyWithSender`
  with the callback unchanged.
- E1: `chatStreamWithContext` calls the same `ChatModel.ChatStreamlyWithSender`.
- E2: an agent call goes through `EinoChatModel.Stream` (`models/llm.go:845-990`). Its sender drops `"[DONE]"`
  (`:853-855`) and wraps each call into one `schema.Message`. Driver errors go to `sw.Send(nil, err)`
  (`:877`, `:908`, `:969`, `:990`), never into content. Its tool-bound branch (`:805-817`) sends one whole
  `Generate` result instead: new text for that turn, SINGLE-shaped, not cumulative.
- A non-test grep finds no other `ChatStreamlyWithSender` implementer outside `internal/entity/models/`. Inside it,
  28 driver types embed another driver: 24 `*OpenAIAPICompatibleModel`, 1 `*VllmModel`, 1 `*DummyModel` and
  2 `*MinerULocalModel`. Three of them declare their own method and are among the 50 HSR files: `GreenPTModel`
  (`greenpt.go:109`), `OpenAIAPICompatibleModel` (the `*VllmModel` embedder, `openai_api_compatible.go:110`) and
  `MWSModel` (the `*DummyModel` embedder, `mws.go:188`, HSR at `:204`). So 23 types get the HSR path through the
  promoted method, 2 get the `MinerULocalModel` error stub, and none inherits the Dummy stub.
- Interface seams, checked by implementer grep:
  - `StreamingLLM.ChatStream` (`ask_service.go:95-96`) has one non-test implementer, `TenantStreamAdapter`.
    `StreamWithOptions` is called only from `handler/search.go:398` and `handler/searchbot.go:323`, both with
    that adapter.
  - `chat.StreamingInvoker` (`agent/chat/chat.go:46`) has three non-test implementers:
    - `einoChatInvoker` (`llm.go:373`) and `resolvedModelInvoker` (`llm.go:616`), which both go to
      `streamEinoChat`. `NewResolvedInvoker` (`llm.go:530`) has no non-test caller;
    - `retryInvoker` (`llm_retry.go:141`), which wraps one of the other two in the LLM component
      (`llm.go:955-969`), whose deferred stream feeds the Message sink, not the parser.
  - `chat.SetDefaultInvoker` has one non-test installer, `InstallDefaultChatInvoker`, which installs
    `einoChatInvoker` (`llm.go:189`, called at `server/api/server.go:354`). `SetDefaultChatInvoker` has no
    non-test caller.

## Producer table

### Driver layer: every `ModelDriver.ChatStreamlyWithSender` implementation (`internal/entity/models/`)

| SITE | PRODUCER (file:line, symbol) | YIELDS | EVIDENCE | NOTES |
|---|---|---|---|---|
| E1-E4 | 50 driver files (plus the 23 promoting types above) via the shared `HandleStreamingResponse` (`response_handler.go:79`): 302ai:168, aliyun:147, astraflow:123, avian:129, azure_openai:228, baichuan:92, baidu:182, cometapi:211, deepinfra:132, deepseek:139, futurmix:126, gitee:132, gpustack:111, greenpt:146, groq:160, huaweicloud:235, huggingface:119, hunyuan:120, jiekouai:162, lmstudio:138, localai:124, longcat:136, minimax:321 (through an error-checking pipe, :271-320), mistral:184, modelscope:107, moonshot:161, mws:204, n1n:161, nvidia:153, openai_api_compatible:136, openai:137, openrouter:125 (`OpenRouterParserConfig`), orcarouter:103, perplexity:123, ppio:114, qiniu:192, ragcon:127, siliconflow:121, stepfun:102, togetherai:136, tokenhub:107, tokenpony:99, upstage:117, vllm:150, volcengine:232, xai:109, xiaomi:149, xinference:113, xunfei:126, zhipu-ai:129 | DELTA (code); wire semantics INFERRED | `response_handler.go:134` sends `choices[0].delta.<reasoning>`; `:140` sends `choices[0].delta.content`; final `:171-172` sends `"[DONE]"` | Each call forwards one SSE event's `delta` field with no accumulation in Go. That the provider's `delta` is incremental is INFERRED from the OpenAI `chat.completion.chunk` contract. No request parameter switches a provider to cumulative mode: grep finds no `incremental_output` in the drivers, and Aliyun uses the OpenAI-compatible `choices[].delta` (`aliyun.go:123-147`). Error paths `return fmt.Errorf(...)` (`:98`, `:152`, `:160`), never through `sender`. `sender` is passed to HSR unchanged at every call site: a grep for HSR calls without `, sender)` returns nothing, and `sender =`/`sender :=` rebinding exists only at `llm.go:845`. |
| E1-E4 | `AnthropicModel.ChatStreamlyWithSender` (`anthropic.go:622`) | DELTA | `anthropic.go:728` (`text_delta.text`), `:734` (`thinking_delta.thinking`), `:806-807` `"[DONE]"` | Stream `error` events return an error (`:786`). |
| E1-E4 | `BedrockModel.ChatStreamlyWithSender` (`bedrock.go:690`) and `decodeBedrockEventStream` | DELTA (wire INFERRED) | `bedrock.go:815` (`contentBlockDelta` text); `:767-768` `"[DONE]"` | Exception frames return an error (`bedrock.go:804`). No reasoning channel. |
| E1-E4 | `CoHereModel.ChatStreamlyWithSender` (`cohere.go:231`) | DELTA (wire INFERRED) | `cohere.go:332` (thinking), `:338` (text), `:354-355` `"[DONE]"` | `content-delta` events only. |
| E1-E4 | `GoogleModel.ChatStreamlyWithSender` (`google.go:521`) | DELTA (wire INFERRED: per-chunk `GenerateContentStream` responses) | `google.go:572` `content := response.Text()`, sent at `:592`; reasoning `:579` `Parts[0].Text`, sent at `:585` | Error: `:566-567` `return err`, which is out of band. No `"[DONE]"` is sent. FINDING (not investigated further): with `Thinking=true`, `Parts[0].Text` is sent as reasoning without checking `Part.Thought` (`:576-580`). genai v1.54.0 `Text()` skips `Thought` parts (`genai@v1.54.0/types.go:3393-3397`). No Go code sets `ThinkingConfig`/`IncludeThoughts` (grep over `internal/`), and Gemini returns thought parts only when thoughts are requested (API contract, INFERRED). So with `Thinking=true` part 0 is normally an answer part, and the same text goes out on both channels on essentially every text chunk (sol r1 F4). That is a duplicate, not a cumulative chunk. The Go Google driver has no in-band error tail, so there is no Go analogue of prod's GeminiCV C5. |
| E1-E4 | `JinaModel.ChatStreamlyWithSender` (`jina.go:130`) and `handleJinaStreamingResponse` (`:239`) | DELTA on the normal path; **ERROR-TAIL on the error path** | Normal: `emit` sends `text` (`jina.go:252-260`) built from `delta.content`, split by `</think>` (`:262-304`). Error: `jina.go:168-178` sends `errorChunk := "**ERROR**: " + err.Error()` through `sender(&errorChunk, nil)`, then `"[DONE]"`, then returns **nil** | This is the only driver that sends an error in-band as content. The tail is the error alone. It holds no accumulated text in either timing: before the first delta (the HTTP status error from `doStreamRequest`, `base_model.go:306-312`), and mid-stream (`"failed to scan Jina response body: %w"` `:337`, `"upstream stream error: %v"` `:317`, `"Jina stream contained no JSON events"` `:345`, or a sender error). Because the driver returns nil, callers treat the call as a success: Ask stops at the `"[DONE]"` sentinel with no `errCh` entry, so the error text becomes the answer; chat sends it as answer content through E4. An agent call would carry it as `msg.Content` toward E2, which production does not reach (E2 row). With the current prefix rule, a tail that does not start with the text so far is appended as a delta. It is cut only if everything sent so far is a prefix of `"**ERROR**: …"`, which is a degenerate case. Under "every chunk is a delta", it is appended unchanged. |
| E1-E4 | `novitaHandleStream` (`novita.go:205`, called at `:124`) | DELTA (wire INFERRED) | `novita.go:244` (`reasoning_content`); `:253/:259` (segments from `novitaThinkSplitter.feed(delta.content)`); flush `:281-292`; `:295-296` `"[DONE]"` | The splitter re-routes inline `<think>` blocks to reasoning and does not accumulate. |
| E1-E4 | `handleOllamaStreamingResponse` (`ollama.go:256`) | DELTA (wire INFERRED: Ollama `/api/chat` stream `message.content` pieces) | `ollama.go:277` (thinking), `:282` (content), `:303-304` `"[DONE]"` | `event.Error` returns an error (`:273-274`). |
| E1-E4 | `ReplicateModel.ChatStreamlyWithSender` (`replicate.go:363`) and `dispatchReplicateSSEEvent` | DELTA on the stream path (wire INFERRED: `output` events); SINGLE on the no-stream-URL fallback | Stream: `replicate.go:488` `sender(&event.data, nil)`, `:478-479` `"[DONE]"`. Fallback: `:390-407` sends the whole `answer` once, then `"[DONE]"` | The `error` event returns an error (`:489-490`). The fallback's whole-text chunk is the first and only content chunk of that call. |
| none | builtin:51, dummy:54, fishaudio:61, funasr:61, mineru:55, mineru_local:68, minicpm_ocr:83, paddleocr:62, paddleocr_local:60, somark:79, voyage:274 | none (error only) | Each body is a single `return fmt.Errorf(...)` (`builtin.go:52`, `dummy.go:55`, `fishaudio.go:62`, …) | No content reaches the parser. |

Every other `sender(` in `internal/entity/models/` is outside chat streaming. They are `TranscribeAudioWithSender`,
`AudioSpeechWithSender` and the TTS/ASR readers (aliyun:722/1062, deepinfra:580, fishaudio:315, minimax:572,
openai:398-438/721/743, ragcon:465-505, siliconflow:752, stepfun:329, togetherai:618, xiaomi:231/390/465/581,
zhipu-ai:648), plus the `chat_tools.go` tool loop (not reached, see below).

### Retry, failover and replay layers between a driver and the parser

| Layer | Evidence | Replays after partial output? |
|---|---|---|
| `BaseModel.doStreamRequest` | `base_model.go:290-315`: one HTTP request, then `handler(resp.Body)` | No retry. |
| `EinoChatModel.Stream` failover chain (E2) | `llm.go:885-976`: it fails over only when `sentAny` did not change. After deltas: "Deltas already reached the client … fail as-is" (`:966-970`) | No. |
| `retryInvoker.Stream` (the LLM component's invoker when a param override wraps it, `llm.go:955-969`; its deferred stream feeds the Message sink, not E2. Citation grounding uses `getDefaultChatInvoker()`, `component/agent.go:566`, sol r1 F2) | `llm_retry.go:173-193`: the retry predicate is `callbackErr == nil && !emitted` | No: it retries only before the first non-empty delta. Its non-streaming fallback (`:149-166`) sends `resp.Content` once (SINGLE). |
| `ChatStreamlyWithTools` retry (`chat_tools.go:241-256`) | tool path only | Not reached (see below). |

### Agent layer: callers of `runtime.EmitAgentMessage` that reach E2

| SITE | PRODUCER (file:line, symbol) | YIELDS | EVIDENCE | NOTES |
|---|---|---|---|---|
| E2 | `emitAgentModelStreams` (`component/agent.go:417`), fed by the eino ReAct `MessageFuture` streams from `EinoChatModel` (`agent.go:1334` `NewEinoChatModel`) | DELTA | `agent.go:434-476`: each `msgStream.Recv()` message gives `msg.Content`, passed once at `:476`. Each message is one driver `sender` call (`llm.go:845-868`) | Stream errors go to `firstErr` (`:440-444`), not into content. With `cite`, everything is held (`:460-462`). With `holdContent`, content is blanked (`:467-472`). Multi-turn ReAct content shares one state per invocation, and each turn's text is new. The eino v0.10.0-alpha.33 `MessageFuture` converts the model's callback stream one-to-one, `output.Message` per chunk (`flow/agent/react/option.go:295-303`), with no merging. A non-streamed model turn (`onChatModelEnd`, `:287-290`) arrives as one whole message (SINGLE for that turn). Side note (sol r1 F1): the guard at `:463` skips a message once `AgentMessageEventsEmitted(ctx)` is true, and `EmitAgentMessage` sets that flag after the first non-empty delta (`context.go:273-276`). With an emitter ctx that has neither sink nor suppression, only the first delta would pass. Production canvas never builds that ctx (E2 row; under suppression the flag stays false), so it is reachable only from tests or a future non-canvas caller. Not a production finding. |
| E2 | `applyCitationGrounding` (`component/agent.go:566`), through `getDefaultChatInvoker()`: the installed `einoChatInvoker` (`einoChatInvoker.Stream` `llm.go:373` → `streamEinoChat` `llm.go:425`) | DELTA | `streamEinoChat` forwards `chunk.Content` per chunk (`llm.go:487-493`). `citationMarkerStreamFilter.Push` (`citation_sources.go:122-133`) holds a possible marker tail and releases it later, with no overlap. Leading whitespace is buffered and sent once with the first visible text (`agent.go:582-597`). Final `Flush` at `:617` | Reasoning (`isThink`) is dropped (`:605`). Before this call, first-pass content was held because `cite` is set (`:460-462`), so the grounding deltas are the first content in this invocation's state. All `emitContent` calls are at `:614` (per Push) and `:617` (Flush). The non-streaming branch (`:622`) emits nothing here, and the marker-only and empty fallbacks (`:633-646`) return `content` without emitting. After a partial emission, a grounding error makes `invokeNow` return the error (`agent.go:1177-1178`) without re-emitting. A grounding error before any emission falls through to `:1221` (SINGLE into a still-empty state). |
| E2 | `invokeNow` single-shot emits (`component/agent.go:1219`, `:1221`, `:1229`) | SINGLE (1219, 1221); DELTA (1229) | `:1219` `content+artifactMD` when `structuredHeld`: content deltas were blanked at `:467-472`, grounding deltas are dropped when `Cite` and `OutputStructure` are both set (`:611-613`), and thinking does not touch the parser (`service/agent.go:224-228`). `:1221` only when `!streamed` (`:1214`, `:1220`). `:1229` `artifactMD` = `"\n\n![name](url)"`/`"\n\n[Download …](url)"` entries (`formatArtifactMarkdown`, `agent.go:1523-1541`), after the streamed content | The state is fresh per invocation: `ResetAgentMessageEmission` at `agent.go:1028` calls `reset` and so `Reset` (`service/agent.go:249-254`), which installs a new `ThinkStreamState`. |
| none | `agentic_rag` `emit` (`agentic_rag/agent.go:863-873`), called at `:429`, `:628`, `:682` | not reached | `emit` falls back to `runtime.EmitAgentMessage` only when `onDelta == nil` (`:868-872`). The only `agentic_rag.Run` caller (`service/agentic_pipeline.go:261`) sets `OnDelta` (`:275`), and `consumeAgentEvents` receives `in.OnDelta` (`agent.go:555`) | Its `OnDelta` emits `AsyncChatResult`s directly and does not call the parser (`agentic_pipeline.go:275-300`). |

## Producers that block the mirror (yield cumulative text or a cumulative error tail)

**None found.** No Go producer reaching `NextThinkDelta` yields cumulative text. None yields an error tail that
contains already-sent text.

- The one in-band error tail is Jina's, `jina.go:168-178`: the error alone, followed by `"[DONE]"` and a nil
  return. It is the Go counterpart of the fork's CV `**ERROR**` tails, but in the shape that D-A already
  requires. It is delta-shaped, so "every chunk is a delta" leaves it unchanged (see the NOTES in its row).
- Prod's C5, the GeminiCV tail of accumulated text plus the error, has no Go equivalent. The Go Google driver
  returns the error out of band (`google.go:566-567`). Chat then emits a separate final `"**ERROR**: %s"` result
  that bypasses the parser (`chat_pipeline.go:1292-1300`, `:1626-1635`). Ask emits `AskDeltaError`
  (`ask_service.go:300-311`). Agent passes the error back through `sw.Send(nil, err)`.
- Prod's C6, the error tail that re-sends the last delta, has no Go equivalent either: no Go driver re-sends
  text on error.
- No layer replays a stream after partial output (see the retry table).

INFERRED caveat: the DELTA verdicts for the pass-through drivers rest on provider wire contracts. Go forwards each
event's delta field without accumulating, but it cannot prove that a provider sends incremental pieces.

## Not reached (by call path, with evidence)

- Deferred-sink path: `runtime.EmitAgentMessage` diverts to the sink when one is installed (`context.go:239-254`).
  The sink is the Message component callback (`component/message.go:449-468`), which calls
  `runtime.EmitCanvasMessageEvent`. That reaches the service's `CanvasMessageEventEmitter` (`service/agent.go:2361`)
  and does not reach the parser. Producers that feed only this sink: the `LLMComponent` deferred stream
  (`component/llm.go:721`) and the deferred Agent (`agent.go:1016`). The Message component's `**ERROR**` text
  (`message.go:491`) is returned as a `DeferredStreamError` and does not reach the parser.
- Chat tool path: `chat_pipeline.go:1227` `ChatStreamlyWithTools` uses its own callback, which accumulates
  `fullAnswer` and routes literal tags (`:1228-1287`). The `chat_tools.go` producers (`:313-345`, `:557`) reach
  only that callback.
- `ModelCallService.ChatToModelStreamWithSender` (`model_call.go:68-82`) forwards its caller's callback; its only
  non-test caller passes one that writes SSE directly (`handler/providers.go:1057-1058`, call at `:1088`).
  `handler/mindmap.go:104` uses its own callback. Neither reaches `NextThinkDelta` or `StreamThinkTagDelta`, whose
  only callers are E1-E4 (codegraph callers, plus impact on `NextThinkDelta`).
- E2 itself in production canvas runs (sol r1 F1): every Agent node is either deferred to the Message sink or
  suppressed (`scheduler.go:924-928`, `context.go:255-266`). The RC-369 mirror's E2 change is therefore
  test-observable only.
- Chat pipeline `**ERROR**` results (`chat_pipeline.go:1298`, `:1631`, and the setup errors at `:379`, `:420`,
  `:1094`, `:1117`, `:1136`, …) are sent as `AsyncChatResult`s and never enter the parser.
- `"[DONE]"` per path:
  - E1: `model_chat.go:48-49` ends the stream.
  - E2: `llm.go:853-855` drops it.
  - E4: `isContentDelta` drops it (`openai_chat.go:580`).
  - E3: no driver sends `"[DONE]"` on the reasoning argument (all sentinel sends above use `sender(&x, nil)`).
- Vision sidecar Python producers (`cv_model.py`, `dialog_service.py`): all chains into E1-E4 end at a Go
  `ModelDriver` in `internal/entity/models/` (the chain list under "Entry sites"). No other `ChatStreamlyWithSender`
  implementer exists. A raw grep of `internal/entity/models/*.go` (non-test) for
  `sidecar|vision_sidecar|:9[0-9]{3}/` has one hit, a comment about the embedding runtime endpoints
  (`huggingface_runtime.go:236`), not a chat path. So the fork CV tails (C5, C6) cannot reach
  Go `NextThinkDelta`. They are the U0 re-vendor's Python side.

## Not traced

- Provider wire semantics, i.e. whether each upstream API's streamed `delta`/`text`/`output` field is truly
  incremental. This needs live provider traffic, which this read-only enumeration does not use.
- eino internals below the `MessageFuture` callback, i.e. how compose copies the model stream to callbacks.
  Only `react/option.go:287-306` was read.
- The Google reasoning duplicate (FINDING in its row): recorded only, out of scope; a register candidate. The
  `:463` guard is not a production finding (sol r1 F1).

## Impact checked

- `codegraph callers NextThinkDelta`: test functions, plus `StreamThinkTagDelta` (think_tag.go:390),
  `Emit` (agent.go:236), `sender` (chat_pipeline.go:5059, 5067).
- `codegraph callers StreamThinkTagDelta`: tests, plus `run` (ask_service.go:289).
- `codegraph impact NextThinkDelta`: `StreamThinkTagDelta`, `run` (ask_service), `Emit` (agent.go), `sender`,
  `AsyncChat`, `AsyncChatSolo`, plus tests. The method-value reach through `agent.go:262/2356` is not shown.
- `codegraph callers EnterReasoning` / `ExitReasoning`: only `chat_pipeline.go:5056` / `:5085`.
- `codegraph callers FlushRemaining`: `think_tag.go:381`, `chat_pipeline.go:5081/5100`, `agent.go:241`.
- `codegraph callers EmitAgentMessage`: `component/agent.go:476, 596, 1219, 1221, 1229`; `agentic_rag/agent.go:872`.
- `codegraph callers chatStreamWithContext`: `model_chat.go:83` only.
- `codegraph callers HandleStreamingResponse --limit 60`: 51 distinct files, the 50 driver files plus
  `response_handler_test.go`. This matches the raw grep, which finds 50 call sites, all passing `sender`
  unchanged.
- Serena `find_referencing_symbols Emit` (`internal/service/agent.go`): `makeAgentMessageDeltaEmitter`
  (reference line 256) and `makeAgentMessageDeltaEmitterWithFinalizer` (261); Serena's own lines are 0-based.
  Serena `find_referencing_symbols makeAgentMessageDeltaEmitter`: test-only (`agent_test.go`). Serena's project
  root is the main checkout `/home/jo/rf/ragflow_go`. `diff -q` shows its `internal/service/agent.go` is
  identical to the worktree file.
- Raw implementer greps: `ChatStream(ctx` implementers, `Stream(ctx, *gorm.DB, ChatInvokeRequest, onDelta)`
  implementers, `SetDefaultInvoker`/`SetDefaultChatInvoker`/`InstallDefaultChatInvoker` callers,
  `StreamWithOptions` callers, and driver-embedding struct fields (results under "Entry sites").
- Raw verification of every cited line in the entry and agent tables, with
  `rtk proxy grep -n <literal>` (2026-12-06).
- Grep, raw via `rtk proxy`:
  - entry-point names in `internal/service` and `internal/agent`;
  - `ChatStreamlyWithSender(` across the repository (no implementer outside `entity/models`);
  - every `sender(` in `entity/models`, mapped to its enclosing function;
  - `sender =`/`sender :=` rebinding;
  - the `WithAgentMessageEmitter*`/`WithCanvasMessage*` installers (only `service/agent.go:2357/2358/2361`);
  - `state.emit` uses (`context.go:233, 268, 349/369`);
  - `ChatStreamlyWithTools(` (only `chat_pipeline.go:1227`);
  - `agentic_rag.Run(` (only `agentic_pipeline.go:261`);
  - retry and `incremental_output` sweeps.
