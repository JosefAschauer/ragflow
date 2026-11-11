# Design: a scripted, streaming, body-recording chat stub (WP9 U13 prerequisite, 2026-11-11, v2)

v2 folds in the sol review r1 (`review_u13_stub_design_r1.md`, SHIP WITH FIXES, F1-F7).

The chat stub (`vision_sidecar/harness/chat_stub.py`) is a prerequisite for both WP9 U13 (A-mem, A-r9, A-abstain) and
WP3's open A-search cell. Today it serves only TOC fixtures keyed by the hash of the request body. WP3 A-search failed
with "fixture miss" (`wp3_acceptance.md`, "A-search: NOT RUNNABLE"). The stub also replies with one JSON body even when
the request asks for a stream, and it records only a request's hash and size.

## Hard facts

- The stub runs in its own compose project (`docker/compose.chat-stub.yml`, container
  `ragflow-go-chat-stub-chat-stub-1`). `chat_stub.py` is bind-mounted read-only, single file, at `/stub/chat_stub.py`.
  The file is read once at process start, so a change takes effect only after the stub container is recreated.
  Transcripts go to `.runtime/chat-stub/transcripts` (rw bind).
- The stub is used by:
  - Gate T and V (TOC fixtures, strict mode, non-streaming);
  - the lab ingestor's sidecar (`chat_stub_url`);
  - the fork answer worker (`fork_sidecar.answer.endpoints`);
  - the abstain commands (`fork_sidecar.abstain.endpoints`);
  - the tenant model `lab-chat-stub@chat-stub@OpenAI-API-Compatible` (Go chat and Ask).
  The whole `vision_sidecar` directory, this file included, is also bind-mounted read-only at `/sidecar` in the api,
  ingestor and admin containers (`docker/compose.go-app.yml:33,89,133`). No worker imports the stub, but the repo
  rule still applies to the edit itself: the work happens in the worktree `/home/jo/rf/ragflow_go-stub`, and the
  merge into the main checkout waits until no ingestion task or enrichment row is active (F5).
- The api and ingestor join the chat-stub network (`compose.go-app.yml:79,124`).
- The fork answer worker streams through `AsyncOpenAI`: `canonical_answer.py:645/679` → `async_chat(stream=True)` →
  `Base._async_chat_streamly` (vendored `chat_model.py:480-545`). It sends no `stream_options` and skips chunks whose
  `choices` is empty. The openai SDK's `SSEDecoder` emits an event only at a blank line (F1).
- Go streams through `OpenAIAPICompatibleModel.ChatStreamlyWithSender` (`internal/entity/models/openai_api_compatible.go:110-138`):
  - the request carries `stream: true` and `stream_options.include_usage: true`;
  - a non-200 status fails before parsing;
  - `HandleStreamingResponse` (`response_handler.go:79-160`) reads `data:` events, takes `choices[0].delta.content`,
    and needs `data: [DONE]` or a `finish_reason` to end cleanly.
- The tests are in `vision_sidecar/test_chat_stub.py`. They are a real `ThreadingHTTPServer` on `chat_stub.Handler`
  and run in the lab image as one README module.

## Change (one file plus its test)

1. **A new run mode, `script`.** `PUT /_run/<run>` takes the body
   `{"mode": "script", "replies": [{"contains": str, "text": str}, ...], "default": str|null, "fail": [...]}`.
   - Selection: the first reply whose `contains` is a substring of the request's message text wins. The message text
     is every message's string content, plus the `text` of list-content parts, joined with `\n`, in message order.
     It covers the system prompt and earlier turns, not only the last user message: the existing `user_text()`
     (`chat_stub.py:76-81`) is not reused (F2a). Otherwise `default`
     answers. With neither, the request is a recorded miss and gets HTTP 500, as in strict mode.
   - Validation at begin: `replies` is a list of objects with a non-empty string `contains` and a string `text`;
     `default` is a string or null. Anything else → 400 `replies`.
   - Precedence (F3): an adjudication request (`adjudication_members` not None) is still answered by `adjudications`
     before any mode, as today (`chat_stub.py:223-227`).
   - The record line gains `"reply": <index>|"default"|null`.
   - `fail` rules (F3): the record's `kind` is `kind_of(body)`, which is `batch` for every script request that is
     neither a levels call nor an adjudication. A rule may also carry `"reply": <index>|"default"`, which matches only
     requests answered by that reply. A rule without `reply` matches as today, so `{"kind": "batch", "action":
     "http500"}` fails every such script request.
2. **Full request bodies in every mode.** Each request's parsed body is appended to `<run>.bodies.jsonl` as
   `{"seq": n, "body": {...}}`, under the same lock as the transcript line. `summary()` names the file. The line is
   built from the canonical body string that `decide()` already computes for the hash, so no second serialisation of
   a body up to `MAX_BODY` is made (F6; the container has 512 MiB). Requests
   outside a run stay hash-only in `_unscoped.jsonl`. Bodies can carry base64 images (the abstain A/B). `MAX_BODY`
   still bounds each one, and the directory is the existing host bind.
3. **Streaming in every mode.** With a 200 status and `body.get("stream") is True` (so `"stream": false` does not
   stream), the reply is `text/event-stream`. Every event is `data: <json>\n\n`: a blank line ends each event, and
   `data: [DONE]\n\n` ends the stream (F1). Every chunk carries `id` (the JSON reply's `stub-<hash12>`), `object:
   "chat.completion.chunk"`, `created: 0`, `model`, and `choices[0].index: 0` (F7). The sequence is:
   - `Connection: close`, no `Content-Length`, and `close_connection = True`;
   - a role chunk (`delta: {"role": "assistant"}`);
   - the text cut into about 8 pieces at whitespace boundaries, keeping every character (the pieces concatenate to
     the exact text, repeated whitespace and newlines included; a text without whitespace is one piece; an empty text
     sends no content chunk), each with `delta.content`;
   - a final chunk with an empty delta and `finish_reason: "stop"`;
   - if `stream_options.include_usage` is true, a usage chunk (`choices: []`, zero usage);
   - then `data: [DONE]`.

   Errors (500) stay JSON, which matches Go's status-first check. That covers a miss and an `http500` rule. An
   `error_text` rule streams `ERROR_TEXT` (F4). The record line gains `"stream": bool`. Without
   `stream`, the reply is the JSON reply of today, byte for byte, so the Gate T and V fixture runs are unchanged.

Not changed: the hash, the fixtures, record and strict selection, adjudications, the control routes, and the compose
file.

## Failure states

- Implementation: the unit fails on a red test. Only `chat_stub.py` and `test_chat_stub.py` may change.
- Stub recreate: if the new stub does not answer `/healthz`, the old file is restored from git and the container
  recreated. The container is recreated only when no stub run is active (`GET /_run` → `active: null`) and no
  ingestion or enrichment row is active, because the ingestor's TOC calls use the stub.

## Pins (one per cell)

| Cell | Input | Expect |
|---|---|---|
| S1 | script, `contains` matches a user message | its `text`; record `reply: 0`, `hit: true` |
| S2 | script, two replies both match | the first one |
| S3 | script, no match, `default` set | `default`; `reply: "default"` |
| S4 | script, no match, no default | 500 and a recorded miss |
| S5 | script, list-content message (`[{"type":"text","text":...}, {"type":"image_url",...}]`) | matched on the text part |
| S5b | script, `contains` matches only the system prompt (an earlier message), not the last user message | matched |
| S6 | begin with `replies` a non-list; `contains` empty in an otherwise valid object; `text` not a string; `default` neither string nor null | 400 each |
| S6b | script, adjudication-shaped request with `adjudications` given | answered by `adjudications`, not by `replies` |
| S7 | `stream: true` and `include_usage` | event-stream decoded with the openai SDK's `SSEDecoder` (lab image): concatenated `delta.content` equals the text, one `finish_reason: "stop"`, one usage chunk, the last event `[DONE]`; one chunk's envelope (`id`, `object`, `created`, `model`, `index`) checked; record `stream: true` |
| S7b | `stream: true` without `stream_options` (the fork's shape) | as S7, no usage chunk |
| S7c | streamed texts: repeated spaces and newlines; no whitespace; `default: ""` | concatenation equals the exact text; the empty text has no content chunk and still ends with `finish_reason` and `[DONE]` |
| S7d | `"stream": false` | today's JSON reply |
| S8 | `stream: true` on a strict-mode fixture hit | streamed fixture answer (streaming applies in every mode) |
| S9 | `stream: true` with a 500 (miss) | JSON error body, status 500 |
| S9b | `stream: true` with an `http500` rule | JSON error body, status 500 |
| S9c | `stream: true` with an `error_text` rule | `ERROR_TEXT` streamed |
| S10 | no `stream` on a strict hit | byte-equal to today's JSON reply (existing hit test, extended to bytes) |
| S11 | any run | `<run>.bodies.jsonl` holds one line per request with the parsed body; summary names it |
| S12 | script, rule `{"kind": "batch", "action": "http500"}` | 500 for every script request, record `action: "http500"` |
| S12b | script, rule `{"kind": "batch", "reply": 1, "action": "http500"}`, two requests answered by replies 0 and 1 | only the reply-1 request fails |

Mutants (each must turn a pin red):
- skip the `[DONE]` line (S7);
- drop the blank line after each event (S7, through `SSEDecoder`);
- select on the last user message only (S5b);
- treat a present `"stream": false` as streaming (S7d);
- strip whitespace when cutting pieces (S7c);
- ignore a rule's `reply` key (S12b);
- drop the final `finish_reason` (S7);
- choose the last match instead of the first (S2);
- drop the body write (S11);
- stream on a 500 (S9);
- ignore list-content parts (S5).

## Verification

- The lab-image unittest run of `test_chat_stub` (the README recipe).
- `pyright --project vision_sidecar/pyrightconfig.lab.json` on the file.
- `python3 -B vision_sidecar/vendor_tool.py verify`.
- After the recreate:
  - `chat_stub.py ctl state`;
  - one Go-side probe: the throwaway A-search Ask stream answered by a `script` run, with the body file showing the
    system prompt with the chunk text.

## Implementation and review (2026-11-11)

- `760fef10a` (S1-S12b, 11 mutants red), `18ec56c7e` (`kind_of`/`user_text` no longer raise on a list-content
  system prompt or a non-dict message entry; pinned), `4bac47e2d` (sol code review r1 F1-F4: stream pieces cut by
  escaped size, 256 KiB, below Go's 1 MiB scanner line; body lines escape lone surrogates and U+0085/U+2028/U+2029;
  fail-rule `reply` validated at begin and compared by type). Lab image: 34 tests OK. Review:
  `review_u13_stub_code_r1.md` (SHIP WITH FIXES, all Low).
- Known stub defects, pre-existing, not fixed here (lab harness only, so not production-register entries):
  - `do_DELETE` closes the transcript and body files outside `LOCK`; a request in flight at the end of a run can
    leave a transcript line without its body line (review F5). Readers key on `seq`.
  - A JSON body that is not an object (`[]`, `"s"`) raises in `decide` after `seq` is taken: the connection drops
    and no line is written. Record mode's `batch_chunks`/`levels_titles` still assume TOC prompt shapes (review F6).
