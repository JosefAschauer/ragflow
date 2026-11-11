Reviewer: codex gpt-6.1-sol (profile: default), every finding checked against the code; F3-F7 added in-model

# Review r1: WP9 U13 chat stub design (docs/develop/audits/readiness_20261107/wp9_u13_stub_design.md)

## Impact checked
- ParseSSEStream (base_model.go:419): codegraph callers = HandleStreamingResponse plus 9 other provider stream paths. Reads lines, skips lines that do not start with `data:`, returns done on `[DONE]`, Scanner max line 1 MiB, returns scanner.Err() at EOF.
- HandleStreamingResponse (response_handler.go:79-160): 52 callers, including OpenAIAPICompatibleModel.ChatStreamlyWithSender. Usage chunk with `choices: []` is handled (`len(choices)==0 -> return nil`). finish_reason sets sawTerminal but reading continues to [DONE] or EOF, and EOF is clean only with sawTerminal.
- doStreamRequest (base_model.go:290-315): status check comes first, JSON 500 becomes APIStatusError. 50+ callers.
- Fork answer worker: canonical_answer.py:645/679 -> dialog_service.async_chat(stream=True) -> OpenAI_APIChat (chat_model.py:1393, `_FACTORY_NAME` includes OpenAI-API-Compatible) -> Base._async_chat_streamly (chat_model.py:480-545) on AsyncOpenAI (chat_model.py:434). It skips `not resp.choices` (usage chunk is safe) and sends no stream_options, so no usage chunk is emitted for the fork.
- Stub transcript and summary consumers: f_h_acceptance.py:699-724 compares only the EXPECTED_STUB subset (requests/hits/misses/multiset) and copies <run>.jsonl verbatim, so new record keys and a new summary key are additive. render_toc_fixtures.py shares answer_for/kind_of and is not changed.
- Network reach: compose.go-app.yml api (l.79) and ingestor (l.124) join ragflow-go-lab_chat-stub, so the Go probe can reach the stub.

## Findings

F1 (Codex, confirmed)
UNIT: change 3 (streaming) + pin S7
VERDICT: FIX
REASON: The design never specifies SSE event framing, meaning `data: <json>` followed by a blank line. Go is line-based and accepts a single `\n`. The openai SDK's SSEDecoder dispatches an event only on the blank line, so with single newlines the fork answer worker gets 0 events: an empty answer, no error. S7 as worded ("last line [DONE]", concatenated deltas) passes either way.
EVIDENCE: design:44-51,76; base_model.go:419-442 (line parser); chat_model.py:434,499 (AsyncOpenAI stream). Codex ran the installed SSEDecoder: 3 events with blank lines, 0 without.
SCOPE: design text + S7 (parse with the openai SDK's stream decoder or an event splitter in the lab image) + a mutant "drop the blank line".

F2 (Codex, confirmed): pin cells missing
UNIT: Pins
VERDICT: FIX
REASON: Some promised input-shape cells have no pin of their own:
 (a) selection over every message: today's user_text() reads only the last user message (chat_stub.py:76-81). Reusing it passes S1-S5. Add a pin where `contains` matches only the system prompt or an earlier message, which is exactly the A-search probe's "system prompt with the chunk text".
 (b) S6 must test empty `contains` with an otherwise valid object, plus non-string `text` and a non-string, non-null `default`.
 (c) `stream: false` or absent, against a key-presence check. S10 covers absent but not `"stream": false`.
 (d) the usage chunk only when include_usage is set: a pin with stream true and no stream_options, which is the fork's real shape.
 (e) text preservation: repeated whitespace and newlines, text without whitespace, and empty text (`default: ""`). The concatenation must be equal in each.
EVIDENCE: design:36-37,47,50,70-81; chat_stub.py:76-81
SCOPE: pins and mutants only

F3: script mode vs. the adjudication-first branch and fail rules (not stated)
UNIT: change 1
VERDICT: FIX (design text + one pin)
REASON: decide() checks adjudication_members before any mode (chat_stub.py:223-227). In script mode, a request whose last user text is a {"member_ids","reason"} JSON is answered from `adjudications` or becomes a miss, and `replies` never see it. The design does not say whether this precedence holds. Fail rules: in script mode first_chunk is None, so a rule with first_chunk N never matches. kind_of() returns "batch" for every non-levels, non-adjudication body (chat_stub.py:104-110), so `{"kind":"batch","action":"http500"}` fails every script request: Go Ask, answer worker and abstain alike. No rule can target a single reply. S12 does not name the rule's kind.
EVIDENCE: chat_stub.py:200-204,223-245
SCOPE: design text: state the precedence and what script-mode kind/first_chunk mean for fail rules; S12 names `kind: "batch"`. Optionally a per-reply rule key, if U13's fail cases need one.

F4: the streaming × injected-failure cells are unpinned
UNIT: Pins
VERDICT: FIX (Low)
REASON: The `error_text` action under stream must stream ERROR_TEXT, and an `http500` rule under stream must stay JSON 500. S9 covers only the miss path (chat_stub.py:242-244). The http500 rule is a separate return (chat_stub.py:247-249), and S12 does not say stream.
EVIDENCE: chat_stub.py:242-251; design:78,81
SCOPE: pins

F5: the hard fact "not mounted into the app containers" is false
UNIT: Hard facts / Failure states
VERDICT: FIX (Low, doc accuracy)
REASON: The whole vision_sidecar directory, including harness/chat_stub.py and test_chat_stub.py, is bind-mounted read-only into the api, ingestor and admin containers at /sidecar. The workers do not import the stub, so runtime is unaffected. The repo rule still applies: check that no ingestion task is RUNNING before editing vision_sidecar files in the main checkout, and run the host and lab test commands with `python3 -B`. The design's gate covers only the container recreate, not the edit.
EVIDENCE: docker/compose.go-app.yml:33,89,133; design:20
SCOPE: design hard-facts line + failure-state gate

F6: body recording adds a copy in a 512 MiB container
UNIT: change 2
VERDICT: SUSPECTED, Low
REASON: Every request already holds raw bytes, the decoded str, the parsed dict and the canonical string plus its UTF-8 encoding (request_hash). A second json.dumps for bodies.jsonl adds one more copy of each body, up to MAX_BODY = 64 MiB. Abstain A/B bodies carry base64 images, and ThreadingHTTPServer serves requests concurrently under mem_limit 512m. Reusing canonical_body(body), which decide() already computes, costs nothing extra.
EVIDENCE: chat_stub.py:63,66-73,219,302; compose.chat-stub.yml mem_limit
SCOPE: implementation note in the design

F7: chunk shape for the Python client
UNIT: change 3
VERDICT: FIX (Low, specification)
REASON: The design lists delta and finish_reason but not the envelope fields. The openai SDK builds ChatCompletionChunk without validation, so missing fields do not crash today. To match the JSON reply, each chunk should still carry id, object "chat.completion.chunk", created, model, and choices[0].index. S7 should check this on one chunk.
EVIDENCE: chat_stub.py:321-323; design:46-50
SCOPE: design text

## Verified clean
- HTTP/1.1 close-delimited body (no Content-Length, Connection: close) is accepted by Go net/http and by httpx/h11. BaseHTTPRequestHandler.send_header already sets close_connection on `Connection: close`, so setting it explicitly is redundant but harmless. wfile is unbuffered (wbufsize=0).
- Go: the role chunk (no content), the content chunks, the finish_reason chunk, the usage chunk with `choices: []` and [DONE] all end cleanly (response_handler.go:94-160). A JSON 500 is rejected before parsing (base_model.go:306-312).
- Fork answer worker: the usage chunk is skipped (`if not resp.choices: continue`). The fork sends no stream_options, so it gets no usage chunk.
- "Unchanged without stream": the hash, fixtures and the strict/record branches are untouched, and the `is True` check keeps a non-stream reply on today's reply() path. Additive transcript and summary keys break no consumer (f_h_acceptance.py:82,706-724 compares a key subset).
- Gate T/V: strict, non-streaming. No design-mandated break found beyond F5's edit-time gate.

## Tests touched
None (design review). The planned tests are vision_sidecar/test_chat_stub.py.

## Verdict
SHIP WITH FIXES: F1 and F2 before implementation. F3 and F4 are design text plus pins. F5-F7 are Low.
