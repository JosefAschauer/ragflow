# RC-16 / RC-18 — extractor TOC None, email attachments and date (design, 2026-10-18; reviews r1, r2 gpt-6.1-sol folded in; date facts corrected after the implementer's probes)

Register: `docs/develop/production_bug_register.md` RC-16, RC-18. Both pre-existing in the fork (750acf7cb); the lab
carries the vendored copy under `vision_sidecar/vendor/` (bind-mounted live into the lab app containers; lab reach
today: none, the lab does not run dataflow through the sidecar). Production stays untouched. Operator 2026-10-18:
"surgical".

## Facts (verified 2026-10-18)

- RC-16: `rag/flow/extractor/extractor.py:107-108` (`field_name == "toc"`) appends `await self._build_TOC(chunks)`,
  which returns None when the model's TOC is empty (`:76`). The flow tokenizer drops None items
  (vendored `tokenizer.py:133`, fork `:131`), but when the extractor is the last component both executors receive None:
  `dataflow_stored_view` fails on `"content_with_weight" in None` (caught embedding error, document not indexed).
  Upstream's last Python extractor (`git show 670e68872^:rag/flow/extractor/extractor.py:105-106`, the same two lines) has the same lines.
- RC-18, attachments: the `.eml` branch decodes every attachment as `part.get_payload(decode=True).decode(
  part.get_content_charset())` (`parser.py:1321`): a binary attachment has no charset, so `decode(None)` raises
  TypeError and the whole parse fails; a text attachment without a declared charset fails the same way. The `.msg`
  branch decodes `t.data.decode("utf-8")` (`:1364`): a binary attachment raises UnicodeDecodeError; an embedded-message
  attachment (`t.data` not bytes) raises AttributeError. Upstream fixed both in `16b8f9bf8` (#19406): `.eml` decodes
  only `text/*` attachments, `.msg` keeps a payload only when it is valid UTF-8; otherwise the payload is `""` and the
  filename is kept.
- RC-18, `date` (review r1 finding 1, corrected by the implementer's probes 2026-10-18): the `.msg` branch stores
  `msg.date`, a datetime (`date` is in the email parser's default fields, `parser.py:230`). It does NOT fail
  `Pipeline.run`: `api/utils/api_utils.py:54` (fork and upstream) sets `requests.models.complexjson.dumps =
  partial(json.dumps, cls=CustomJSONEncoder)`, and without simplejson `requests.compat.json` is the stdlib `json`
  module, so every process that imports the fork (`rag.flow.pipeline` does, through `knowledgebase_service`) has a
  `json.dumps` that writes datetimes as `"%Y-%m-%d %H:%M:%S"`, dropping the timezone (production checked read-only: no
  simplejson, same line). The datetime reaches both executors and the store raw (pydantic serializes it on the REST
  path; the gRPC path is not verified). The text output silently drops it (a datetime is not str/dict/list,
  `parser.py:1374-1389`). The `.eml` branch stores the raw `Date` header, an RFC 2822 string. Upstream's last parser
  (`670e68872^` `parser.py:1338`) has the same raw `msg.date`: this part of the fix is lab-original. Severity low:
  consistency and the lost timezone/text line, not a failure.
- Upstream `16b8f9bf8` also fixed RC-17 (the multipart `.eml` body) with a decoder that returns `""` for an empty or
  absent payload and skips a missing charset: `_decode_payload(payload, charset)`, nested at the top of `_email`. The
  lab's RC-17 fix (`3d4bae995`) uses a module-level `_decode_email_bytes` that refuses None. Upstream does not decode
  the `.msg` HTML bytes body (RC-14 b); that part stays lab-only.

## Impact checked

- CodeGraph `callers`: `Extractor._build_TOC` ← `Extractor._invoke` only; `Parser._email` ← `Parser._invoke` and the
  B18 helper; `_decode_email_bytes` ← `_email` (`.msg` body) and `_add_content` (`.eml` parts). Mutants M96-M100
  anchor on `_decode_email_bytes` lines (`harness/q1e3_prodbug_mutation_check.py`).
- Serena cannot see this tree (gopls only).
- No guard is added; no writer list.

## Change

1. `extractor.py`: append the TOC only when `_build_TOC` returns one (`if toc: chunks.append(toc)`).
2. `parser.py`, converge on upstream `16b8f9bf8`: the decoder becomes upstream's `_decode_payload(payload, charset)`
   (empty or absent payload → `""`; the declared charset first when there is one, then utf-8, gb2312, gbk, gb18030,
   latin1; then utf-8 ignoring errors), nested at the top of `_email` as upstream has it; `_decode_email_bytes` is
   deleted. The `.eml` body parts call it as upstream does; `.eml` attachments: `""` unless
   `part.get_content_maintype() == "text"`, then decoded; `.msg` attachments: `t.data.decode("utf-8")` when `t.data`
   is bytes and valid UTF-8, else `""`; `t.data` is read inside the same try, which also catches
   `NotImplementedError` (extract_msg's `WebAttachment.data` raises it, `extract_msg/attachments/web_att.py:37-41`;
   lab-original, upstream reads it outside any try). The `.msg` HTML bytes body (RC-14 b) is decoded with `_decode_payload(...,
   "utf-8")`. The `.msg` `date` becomes `email.utils.format_datetime(msg.date)` (RFC 2822, the `.eml` header's format)
   when it is a datetime; None stays None.
3. Records: `lab_change` reasons of `extractor.py` (new record) and `parser.py` gain the RC-16/RC-18 text and
   `register` `RC-16` / `RC-18`; manifest sha256/bytes; `test_vendor.py` pins; register entries RC-16 and RC-18
   (status plus the production fix to carry over), RC-17's production fix pointing at the upstream shape.

Not changed: the text-output join (an empty attachment payload
gives a `filename:` line, as upstream).

## Input shapes × paths (one pin per cell)

| # | Input | Before | After |
|---|---|---|---|
| T1 | extractor `field_name=toc`, model TOC empty (`_build_TOC` → None), extractor last; through each executor | None in chunks; caught embedding error, no insert | chunks unchanged, no None; inserted |
| T2 | same, TOC present | TOC row appended | unchanged |
| A1 | `.eml` text/plain attachment, declared charset (koi8-r) | decoded | unchanged |
| A2 | `.eml` text/plain attachment, no charset, utf-8 bytes | TypeError, parse fails | decoded |
| A3 | `.eml` application/pdf attachment | TypeError, parse fails | payload `""`, filename kept |
| A4 | `.msg` attachment, valid UTF-8 bytes | decoded | unchanged |
| A5 | `.msg` attachment, binary (invalid UTF-8) | UnicodeDecodeError, parse fails | payload `""`, filename kept |
| A6 | `.msg` attachment whose `data` is not bytes: an embedded message (`MSGFile`); None only as a defensive stub (Broken/Unsupported attachments are never built under `extract_msg.Message`'s default `ErrorBehavior.THROW`, they raise at load, pre-existing, out of scope) | AttributeError, parse fails | payload `""` |
| A8 | `.msg` web-reference (cloud) attachment, `WebAttachment` (attach method 7): `.data` raises `NotImplementedError` | parse fails | payload `""`, filename kept (lab-original) |
| A7 | `.eml` `message/rfc822` attachment (payload None) | AttributeError, parse fails | payload `""` (maintype is not text) |
| M1 | `.msg` json output with the default fields, stub `date = datetime(2026, 10, 1, 12, 0, tzinfo=timezone(timedelta(hours=2)))`, through the real `Pipeline.run` (File → Parser last) | completes; `date` a raw datetime in the output and at the executors; the END log drops the timezone | `out["json"][0]["date"] == "Thu, 01 Oct 2026 12:00:00 +0200"` |
| M2 | `.msg` text output | date line dropped | `date:<RFC 2822>` line |
| M3 | `.msg` without a date (`msg.date` None) | None | unchanged |
| D1 | `.eml` single-part text/plain with an empty body | `""` | unchanged (the decoder's `if not payload` arm for None is unreachable at the lab's call sites: `text/*` parts give `b""`, `message/rfc822` is excluded by the maintype check; a mutant removing the guard is equivalent and not listed) |
| E1-E7 | B18 email cells (RC-14 b, RC-17) | — | unchanged (pins kept) |

## Pins and mutants

Pins (B19 in `vision_sidecar/test_prodbug_index_writers.py`; lab-only like B18): T1/T2 through the extractor with a
stubbed `_build_TOC`, T1 also through each executor (B17/B18 drivers, raw `{"chunks": ...}` output); A1-A8 and M1-M3
through `Parser._email`, every json-output cell also asserting that the stock encoder `json.JSONEncoder().encode(output)`
succeeds (plain `json.dumps` is replaced process-wide once the fork is imported and never refuses a datetime), and M1
once through the real `Pipeline.run` with the parser as the last component (DSL File → Parser with an email-only
`setups`; stubs for `REDIS_CONN`, `has_canceled`, `FileService.get_blob`, `settings.STORAGE_IMPL`,
`TaskService.update_progress`, `extract_msg.Message`); A3 and A5 also
text output; D1. B18 E-pins stay.

Mutants: drop the `if toc` guard (T1); decode every `.eml` attachment (A3; A7 cannot kill it, the decoder gives `""` for a None payload either way); drop the `text` maintype check's
decode (A1/A2); `.msg` decode without the UnicodeDecodeError catch (A5); without the bytes check (A6); `t.data` read outside the try
or without the `NotImplementedError` catch (A8); keep the `.msg`
date raw (M1/M2). Re-target M96-M100 to the new decoder lines, same mutations (no `.msg` body decode, no append per
`.eml` part, `msg` for `m`, ignore the declared charset).

## Found while implementing, out of scope (register candidate)

- `api/utils/api_utils.py:54` (fork and upstream) replaces the stdlib `json.dumps` for the whole process as an import
  side effect (`requests.models.complexjson` is the `json` module without simplejson); `CustomJSONEncoder` writes
  datetimes without their timezone. Any code that relies on `json.dumps` refusing a non-JSON value is silently
  changed by importing the fork.

## Production fix to record in the register

RC-16: `rag/flow/extractor/extractor.py:107-108` (fork 750acf7cb), `if toc:` before the append. RC-18: take upstream
`16b8f9bf8`'s attachment handling into `rag/flow/parser/parser.py` (fork `.eml` attachments `:1324`, `.msg`
attachments `:1364`), together with its decoder and the RC-17 body fix (fork `:1285-1304`); the RC-14 b decode of the
`.msg` HTML bytes body is added after fork `:1356` with the same decoder; the `.msg` `date` conversion (fork `.msg`
header block, `"date": msg.date`) is lab-original, not from upstream.
