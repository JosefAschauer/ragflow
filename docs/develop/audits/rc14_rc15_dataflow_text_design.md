# RC-14 / RC-15 / RC-17 — dataflow text shape, selector, email body (design, 2026-10-18; reviews r1, r2 gpt-6.1-sol folded in)

Register: `docs/develop/production_bug_register.md` RC-14, RC-15. Both pre-existing in the fork (750acf7cb); the lab
carries the vendored copy under `vision_sidecar/vendor/` (bind-mounted live into the lab app containers; lab reach
today: none, the lab does not run dataflow through the sidecar). Production stays untouched.

## RC-14 verified in the lab image (2026-10-18)

Probe in `ragflow-go-lab-app:local` (network none, read-only, `RAG_PROJECT_BASE=/lab-assets` for the bundled
`cl100k_base` table): `EmbeddingUtils.truncate_texts` on the selector's text of `{"text": ["# Title\nbody"]}` raises
`TypeError: argument 'text': 'list' object cannot be converted to 'PyString'`; the same for list or int `questions`.
`dataflow_chunk_content({"text": ["# Title\nbody"]})` returns `"['# Title\\nbody']"` (the Python repr is what
processing would store as `content_with_weight`). List or int `questions` raise `AttributeError` in
`dataflow_chunk_questions` (`.split`).

Reach: both executors' normalization of a pipeline whose output is `markdown`, `text` or `html` builds
`[{"text": [payload]}]` (refactored `DataflowService._normalize_chunks`, `dataflow_service.py:247-252`; legacy
`run_dataflow`, `task_executor.py:2301-2309`). Every such document fails embedding (caught: progress -1, no insert).
Upstream fixed the legacy copy in `db7481154` (#18921, "preserve scalar text output shape"): `[{"text": payload}]`;
the fork's vendored code predates it, and upstream has no refactored executor.

Second producer (review r1, verified): the email parser's `.msg` branch (`rag/flow/parser/parser.py:1354-1356`) sets
`text` to `msg.htmlBody` when the plain body is empty, and extract_msg 0.55.0 (lab image) types it `Optional[bytes]`.
In json output the executors then store `"b'...'"` and `truncate` raises TypeError; with a Tokenizer,
`rag_tokenizer.tokenize(bytes)` fails in the component; in markdown/text output the body is silently dropped (only
`str` values are joined). The `.eml` branch decodes its payloads (`_decode_payload`, nested at `parser.py:1285`); the
fork has the same `.msg` lines (`parser.py:1355-1356`).

No other producer of non-string `text`/`questions` in `chunks`/`json` output: the extractor writes the LLM's string
(`rag/flow/extractor/extractor.py:118`; the UI offers `field_name` summary/keywords/questions/metadata,
`web/src/pages/agent/constant/pipeline.tsx:76-81`); parser boxes take a string or the first list item
(`parser/parser.py:517-519`); the compiler forces strings (`compiler/compiler.py:298`, `:329`). No coercion in the
executors: it would be defensive code for shapes nothing else produces.

## RC-15

`EmbeddingUtils.prepare_texts_for_dataflow_embedding` (`embedding_utils.py:152`, the selector of both executors since
RC-13) takes `questions` first even when markup only (and likewise `summary` before `text`, review r1 finding 3:
`{"summary": "<td></td>", "text": "Real"}` is encoded from the markup), while the single rule `chunk_embedding_text`
(`common/string_utils.py:134`) skips questions without text once markup is stripped. `{"questions": "<td></td>",
"text": "Real"}` takes a vector (its content has evidence text) and is encoded from `"<td></td>"`.

## Impact checked

- CodeGraph `callers`: `DataflowService._normalize_chunks` ← `run_dataflow` and eight vendored tests
  (`test/unit_test/rag/svr/task_executor_refactor/test_dataflow_service.py:196-235`, three of which assert the list
  shape, :209/:214/:219); the legacy normalization is inline in `run_dataflow` (← `do_handle_task`).
  `prepare_texts_for_dataflow_embedding` ← `DataflowService._embed_chunks`, legacy `embed_dataflow_chunks`, four vendored
  tests in `test_embedding_utils.py:107-144` (none has markup-only questions), and pins B17 S5/S5b.
- Serena cannot see this tree (gopls only; it ignores `vendor/`).
- Readers of the normalized `text` after the change: `dataflow_chunk_content`, `dataflow_chunk_takes_vectors` (via the
  stored view), the selector, processing (`_process_chunks` / legacy loop). All read a string afterwards; the flow
  tokenizer (W1) never sees these rows (the output is not `chunks`).
- No guard is added; no writer list needed. The store guards are unchanged.

## Change

1. Both normalizations wrap the payload as a string, as upstream does: `[{"text": payload}]` for `markdown`, `text`,
   `html`; empty payload stays `[]`; `chunks`/`json` unchanged. In place in each executor (no shared helper: the two
   blocks are small and upstream keeps the legacy one in `task_executor.py`).
2. The selector takes the first of `questions`, `summary`, `text`, `content_with_weight` that has evidence text
   (`has_evidence_text(None, value)`: the single rule, applied to that one string as content; the argument order
   matters, the first parameter iterates its value). When none has evidence text it keeps today's choice, the first
   truthy one (or `""`), exactly today's `or` chain, so a row that takes a vector without evidence text is encoded as before and no new `""`
   reaches a provider. The encoded text stays the raw field (markup not stripped), as today. A non-string value is
   still selected (`strip_markup` takes `str(value)`) and still fails in `truncate` or earlier in
   `dataflow_chunk_questions`: a caught embedding error, as today (S9).
2b. The `.msg` branch decodes a bytes body: the `.eml` branch's decoder (`_decode_payload`'s charset-then-fallback
   chain) moves to module level as `_decode_email_bytes(payload, charset)`, used by both branches; `.msg` passes
   `"utf-8"` (extract_msg gives no body charset). Its other values (headers, attachments) are unchanged. The helper
   returns the string; each `.eml` call site appends it exactly once. It does not accept None.
2c. RC-17 (review r2, verified; same lines): the `.eml` `_add_content(m, content_type)` reads the outer `msg`
   (`parser.py:1298`, `:1302`) instead of the part `m`. For a multipart mail `msg.get_payload(decode=True)` is None and
   `None.decode` raises an uncaught AttributeError, so the parser fails on most real mail with the body field. Read
   `m`. The fork has the same lines.
3. Vendored tests: the three `_normalize_chunks` list-shape asserts become the string shape (obsolete behaviour).
4. Records: `lab_change` reasons of `dataflow_service.py`, `task_executor.py`, `embedding_utils.py`,
   `rag/flow/parser/parser.py` and `test_dataflow_service.py` get the RC-14/RC-15/RC-17 text, `register` gains `"RC-14"` / `"RC-15"` / `"RC-17"` where it applies
   (new records for `parser.py` and `test_dataflow_service.py`, plan = this design); manifest sha256/bytes; register
   entries RC-14 and RC-15 (status plus the production fix to carry over), new RC-16 (`toc` None), RC-17 (multipart
   `.eml`, fixed here), RC-18 (`.msg` non-string json values, suspected).

Not changed: chunks/json item shapes (no producer of non-string text found); `dataflow_chunk_content`'s `str()`
fallback; the summary/text/content order; markup inside questions that do have text (encoded as before).

## Input shapes × paths (W2 = refactored executor, W3 = legacy; one pin per cell)

| # | Pipeline output / chunk | Before (W2 / W3) | After (W2 / W3) |
|---|---|---|---|
| N1 | `{"markdown": "# T\nbody"}` | TypeError caught, no insert / same | encoded `"# T\nbody"`, `content_with_weight == "# T\nbody"`, inserts |
| N2 | `{"text": "plain"}` | same as N1 | same as N1 |
| N3 | `{"html": "<p>c</p>"}` | same as N1 | encoded `"<p>c</p>"` (selector does not strip markup; unchanged rule), inserts |
| N4 | `{"markdown": ""}` (and text/html) | no chunks | unchanged |
| N5 | `{"chunks": [...]}` / `{"json": [...]}` | deep copy | unchanged, not pinned (the stand-in already copies) |
| Q1 | `{"questions": "<td></td>", "text": "Real"}` | encodes `"<td></td>"` | encodes `"Real"` |
| Q2 | `{"questions": "<td></td>", "summary": "S", "text": "T"}` | encodes `"<td></td>"` | encodes `"S"` |
| Q3 | `{"questions": "Why?", "text": "T"}` | encodes `"Why?"` | unchanged |
| Q4 | `{"questions": "<b>Why?</b>", "text": "T"}` | encodes `"<b>Why?</b>"` | unchanged (has text once stripped) |
| Q5 | `{"questions": "<td></td>", "content_with_weight": "x"}`, no text/summary | encodes `"<td></td>"` | encodes `"x"` |
| Q6 | `{"questions": "<td></td>"}` alone (no content_ltks/summary: not a chunk row, takes a vector) | encodes `"<td></td>"`, inserts | unchanged (no candidate has evidence: first non-empty) |
| Q6b | `{"questions": "<td></td>", "content_ltks": ""}` (chunk row without evidence text) | no vector, stored `{}` | unchanged |
| Q6c | `{"questions": "<td></td>", "summary": ""}` (chunk row via summary) | no vector, stored `{}` | unchanged |
| Q7 | `{"summary": "<td></td>", "text": "Real"}` | encodes `"<td></td>"` | encodes `"Real"` |
| Q8 | B17 row `l` `{"text": "<td></td>"}` | encodes `"<td></td>"` | unchanged |
| E1 | `.msg` json output, empty plain body, bytes `htmlBody` | stores `"b'...'"`, TypeError caught, no insert | `text` is the decoded str; encoded and inserted |
| E2 | `.msg` markdown/text output, same mail | body dropped | body included |
| E3 | `.msg` with a str plain body | str | unchanged |
| E4 | single-part `.eml` text/plain, declared charset (e.g. iso-8859-1) | decoded | unchanged |
| E5 | single-part `.eml` text/html, undeclared charset, non-utf-8 bytes (fallback chain) | decoded by fallback | unchanged |
| E6 | multipart/alternative `.eml` (plain + html parts) | AttributeError, parser fails | `text` = plain part, `text_html` = html part |
| E7 | multipart/mixed `.eml` with a nested multipart/alternative | AttributeError | both nested parts decoded |

A row with no field carrying evidence text that still takes a vector (not a chunk row) is encoded as today from its
first non-empty field (Q6, Q8); its vector carries markup. Recorded, not changed: it is the PB-3 boundary for non-chunk
rows, which the store requires to have a dense vector.

## Pins and mutants

Pins (B18 in `vision_sidecar/test_prodbug_index_writers.py`, using B17's `refactored`/`legacy` drivers with a new
raw-output pipeline stand-in, since `FakePipeline` always wraps its output in `{"chunks": ...}` and B17 depends on that):
- N1-N3 per executor (parametrized over the three output types): encoded text equals the payload, inserted row's
  `content_with_weight` equals the payload, the batch inserts through the store.
- N4 per executor: nothing encoded, nothing inserted.
- Q1-Q8 through the selector (one test); Q1, Q6, Q6b, Q6c and Q7 through each executor end to end (encoded text,
  vector attached or absent, store accepts the batch).
- E4-E7: the parser's `.eml` branch on real MIME bytes built with `email.message.EmailMessage`, json output.
- E1-E3: the parser's `.msg` branch with an extract_msg stand-in (bytes `htmlBody`, empty `body`; str `body`), json
  and markdown output; E1 then through each executor.
- Vendored `test_dataflow_service.py` normalization asserts updated.

Mutants (in `vision_sidecar/harness/q1e3_prodbug_mutation_check.py`): restore `[payload]` for each output type in each
executor (6); drop the evidence check in the selector (first non-empty again); swap the `has_evidence_text`
arguments; drop the first-non-empty fallback (Q6/Q8 encode `""`); remove the `.msg` decode (E1/E2); drop the
append at the `.eml` text/plain call site (E4) and at the text/html one (E5); read `msg` instead of `m` again (E6/E7). Each must be killed by a
named pin.

## Found while reviewing, out of scope (register candidates)

- `.msg` json output carries non-string values into stored rows: `date` is a datetime, and unknown keys pass through
  `_process_chunks` to the store unchanged; `t.data.decode("utf-8")` on attachments raises on binary attachments.
  Suspected; store serialization not traced. E1's stand-in uses the real types for the fields it sets (`body` None or
  str, `htmlBody` bytes) and leaves `date` None and no attachments.

- `rag/flow/extractor/extractor.py:107-108` appends `toc` even when `_build_TOC` returns None. The tokenizer drops None
  items (`tokenizer.py:129`), but a pipeline ending at the Extractor with `field_name=toc` hands None to both executors:
  `dataflow_stored_view` fails on `"content_with_weight" in None` (caught embedding error). Reach suspected, not run.

## Production fix to record in the register

RC-14: decode the `.msg` bytes body in the fork's `rag/flow/parser/parser.py:1355-1356`; the fork's `rag/svr/task_executor_refactor/dataflow_service.py:250-254` and `rag/svr/task_executor.py:2262-2268`
wrap the payload as a list; take upstream `db7481154` (legacy) and the same change in the refactored executor. RC-15:
the fork's refactored selector (`embedding_utils.py:90`) and its legacy inline selector (`task_executor.py:2304`,
`o.get("questions", o.get("summary", o["text"]))`) both take questions first; the same evidence check applies to
both (the fork's legacy selector is replaced together with RC-13's production fix).
