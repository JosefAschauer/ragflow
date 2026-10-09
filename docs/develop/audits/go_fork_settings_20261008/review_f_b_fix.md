# Gate F slice F-b fix round — review (commit 780bf8385, 2026-10-09)

Reviewer: codex gpt-6.1-sol (profile: default; `model: gpt-6.1-sol` in its output header, exit 0, `-s read-only`, no
`ERROR:` line, output `/tmp/ragflow-go-codex-review-fbfix-7640e619.out`). `git status --short` was identical before and
after the Codex run (only the untracked `.codegraph/`, `.serena/` and the other session's `internal/forkquery/labdata/`
files): Codex changed no file. The Claude reviewer agent re-verified every Codex claim against the code, found
findings 1 and 2 independently with its own worker probes before reading the Codex answer, and added finding 3 and
the message variant of finding 1.

Scope: commit 780bf8385 (F-b with its fix round): `vision_sidecar/{canonical_validate.py, VALIDATE.md,
test_canonical_validate.py, canonical_bootstrap.py}`, `internal/forksettings/validate/{validate.go, validate_test.go}`;
the worker pool `internal/forkquery/worker/` as of 4cfee9aa2 (unchanged by 780bf8385). Inputs: `review_f_b.md` (rows
"— FIXED"), `f_b_report.md` section "Fix round (review_f_b.md)".

Probes ran in the lab runtime (`ragflow-go-lab-app:local`, `--network none`, `--cap-drop ALL`, `--user 0:1000`, the
ingestor's read-only mounts, probe scripts mounted read-only from the session scratchpad, driving the real
`canonical_validate.py` through the test module's `WorkerProcess`), and read-only in production (`docker exec
ragflow_test`: process environment of the API process filtered to two variables, package versions, Quart defaults,
digests of the pinned definitions in `/ragflow-src`). No credential was printed.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low (Codex: Medium) | `vision_sidecar/canonical_query.py:104-109` (via `canonical_validate.py:286-290`); `vision_sidecar/VALIDATE.md:52, 119, 148-153` | A lone surrogate the fork's decoder admits (`"\ud800"` in the JSON body) makes `json.dumps(ensure_ascii=False).encode("utf-8")` raise `UnicodeEncodeError`, a `ValueError`, which `encode_frame` reports as `boundary: output_nonfinite`. The code is wrong (no non-finite number is involved) and the case is not in "Lab deviations". Probed through the worker: PATCH `{"x":"\ud800","name":"a.pdf"}` → `output_nonfinite`; dataset create `{"name":"\ud800"}` and `{"name":"x","description":"\ud800"}` → `output_nonfinite` (the model admits them); and a fork **refusal message** that echoes the value, `{"name":"x","language":"\ud800aaaa…"}` (over 32 characters), → `output_nonfinite` instead of the fork's `request` message (the same body with `é` gets the message). The PATCH route never reads or stores an unknown key (traced `document_api.py:274-385`, `validate_document_update_fields`, `update_chunk_method`: only named keys and `parser_config` reach storage), so the fork accepts the ignored-key body; the worker refuses it under a misleading name. | Give the encoding failure its own code (catch `UnicodeEncodeError` before `ValueError` in `encode_frame`, e.g. `output_encoding`), list it in VALIDATE.md "lab boundary" and "Lab deviations" (any lone surrogate anywhere in a document body, a dataset dump/`ext`, or an echoed message value), and pin the three probes in `test_canonical_validate`. `encode_frame` lives in `canonical_query.py`, outside F-b's files, so QUERY.md must list the new code too; the in-slice alternative (pre-scan the answer in `Worker.handle`) duplicates the encoder. Refusal by a correct name is the right shape: `ensure_ascii=True` would transport `\ud800`, but Go's decoder turns it into U+FFFD, so the value cannot cross faithfully. | FIXED (`test_canonical_validate.ValidateWorkerTests.test_lone_surrogate_is_a_boundary`, `test_canonical_query.FrameTests.test_output_is_finite_json`, `validate.TestOutcomes`; f_b_report.md "Fix round 2"). Review: VERIFIED (worker probes, encoder and route code read). The fork's storage outcome for a surrogate in a stored field (`name`, `description`, `parser_config`) was not probed (it needs a write); for the echoed message, that the fork's JSON response escapes the surrogate (Flask `DefaultJSONProvider.ensure_ascii`) is SUSPECTED. Severity: Low, the same consequence class as `review_f_b.md` finding 6 (a named refusal of a body the fork accepts), here with a wrong code and no record; Codex's Medium is noted. |
| 2 | Low | `internal/forksettings/validate/validate.go:89-90, 207-214`; `vision_sidecar/VALIDATE.md:68, 75`; `canonical_validate.py:121-122` | The frame's `content_type` has no defined byte-to-text mapping. The fork's Quart decodes header bytes as Latin-1 (`quart/asgi.py:78`: `value.decode("latin1")`) and `validate_and_parse_json_request` echoes `request.content_type` into its message (`validation_utils.py`: `"… got {request.content_type}"`). Go's `json.Marshal` treats the Go header string as UTF-8. Probed through the worker: raw bytes `text/pl\xc3\xa9` arrive as `text/plé` (the fork sees `text/plÃ©`), raw `text/pl\xe9` arrives as `text/pl�` (the fork sees `text/plé`); the messages differ. | Define the frame's `content_type` as the Latin-1 decoding of the raw header bytes (one rune per byte) in VALIDATE.md and `Request.ContentType`'s doc, and convert in `Validate` after the byte bound (bound the raw bytes; the converted string is at most 2 UTF-8 bytes and 6 escaped bytes per raw byte, so the 16 KiB reserve still holds). This also removes the documented bytes-versus-characters asymmetry for the content type (1 byte = 1 character), so VALIDATE.md:75 changes. Pin with a Go test (a `\xe9` header crosses as U+00E9) and a worker test (the echoed message). Dataset-id path decoding is F-e's. | FIXED (`validate.TestRequestFrame`, `test_canonical_validate.ValidateWorkerTests.test_body_decoding`, `FrameTests.test_request_frame`; f_b_report.md "Fix round 2"). Review: VERIFIED for the frame contract (Quart source, worker probe, Go encoder behaviour; Codex reproduced it with Quart's ASGI constructor). SUSPECTED: that production's Hypercorn/h11 admits bytes ≥ 0x80 in a header value end to end (not probed; no request was sent to production). |
| 3 | Low | `vision_sidecar/canonical_validate.py:61-74, 160-167, 209, 247, 254` | The route digests pin each function's text, not the names it resolves: the worker hard-wires `self.vu.CreateDatasetReq`, `UpdateDatasetReq`, `validate_and_parse_json_request`, `UpdateDocumentReq` (from `api.utils.validation_utils`) and the exec'd `get_request_json` (`api/utils/api_utils.py`), while the routes bind those names by module-level imports (`dataset_api.py:23-32`, `document_api.py:55-70`) that no digest covers; nor are the decorators' implementations (`login_required`, `add_tenant_id_to_kwargs`) pinned. A re-vendor that re-points one import keeps every digest. VALIDATE.md's text is accurate (it claims statements inside the functions), and the manifest check of `lab_imports.activate` stops unreviewed drift, so this is a limit, not a live defect. | Optional and cheap: in `check_routes`, assert by `ast` that `dataset_api.py` imports the three dataset names from `api.utils.validation_utils` and `document_api.py` imports `get_request_json` from `api.utils.api_utils` and `UpdateDocumentReq` from `api.utils.validation_utils` (no later rebinding); otherwise record the limit in VALIDATE.md's digest rule. | FIXED (`test_canonical_validate.ExtractionTests.test_route_bindings_are_pinned`; decorators and dynamic rebinding recorded in VALIDATE.md "Imports"; f_b_report.md "Fix round 2"). Review: VERIFIED (code read; Codex states the same limit) |

## Answers to the questions

1. **Form limits.** The values are production's: the API process (`ragflow_test` pid 57, cwd `/ragflow-src`,
   `VIRTUAL_ENV=/ragflow-src/.venv`) has `MAX_CONTENT_LENGTH=1000000000`; production's Quart 0.20.0 has
   `default_config` `MAX_FORM_PARTS` 1000 and `MAX_FORM_MEMORY_SIZE` 500 000; `api/apps/__init__.py` sets neither form
   limit (vendored file identical to ragflow_p1's). Application point: in the fork, Quart's ASGI layer passes
   `max_content_length` to the `Request` constructor (into `Body`) and the properties read `current_app.config`; the
   worker passes the constructor argument and sets the three properties, which `make_form_data_parser` reads when the
   form is first parsed — the same values at the same call. `_coerce_request_data` awaits the whole body
   (`get_data`) before `request.form`, so the multipart parser receives one chunk in both runtimes. Not reproduced:
   the worker's `Request` has no `Content-Length` header, so `Body.__init__`'s declared-length precheck
   (`expected_content_length > max_content_length` → 413 before any read) does not run; unreachable under the 12.5 MB
   bound unless a client declares a length over 1e9 (an F-e concern). Within the bound the answers match, except
   finding 2 (the content type echoed in a message).
2. **Frame reserve.** Proven: Go's `encoding/json` writes at most 6 bytes per input byte (`\u00XX` for controls and
   `<`/`>`/`&`, `�` per invalid UTF-8 byte, ` `/` ` from 3 bytes), so content type 1024 × 6 = 6 144,
   dataset id 512 × 6 = 3 072, the rest of the envelope with a 20-digit request id about 134: about 9 350 bytes,
   against a 16 384-byte reserve (MaxBody's base64 is 16 760 832; the frame at most 16 770 182 < 16 777 216). Go's test
   uses the 6-byte escapes (`<`, NUL). Boundaries agree: `MaxBody` admitted and `MaxBody+1` refused on both sides
   (Python's base64-length check equals `MaxBody/3*4`); ASCII 1024/1025 and 512/513 agree; multi-byte text is
   refused earlier by Go (bytes) than by Python (characters), documented and harmless (Go is the only sender).
3. **Digests.** The pinned digests of all six definitions equal production's `/ragflow-src` source and the lab's
   vendor tree (computed with the same rule under production's Python and the host's), so they are stable across
   runtimes; `read_text` normalises CRLF (the byte manifest still sees it); decorators, defaults and annotations are
   inside the cut. Gap: finding 3.
4. **NaN/Infinity and CheckAnswer.** Request frames refuse `NaN`/`Infinity` tokens and overflowing numbers
   (`parse_constant`, `finite_tree`); result frames refuse non-finite floats (`allow_nan=False`), as documented.
   Gap: lone surrogates (finding 1). `CheckAnswer`'s type sets match the models: `UpdateDocumentReq` is strict
   (`enabled`, `chunk_count`, `token_count` int, so never a JSON boolean; `progress` float/int; `meta_fields` dict
   default `{}`; `parser_config_reset_keys` `list[str]`; `ParserConfig.ext` a dict default `{}`, never null), and
   `_typed_code` emits only null, bool, string, int or finite float. No legitimate answer is refused (242-case golden
   and the probes answered normally); no wrongly typed value passes.
5. **Finding 9.** Acceptable. The pool kills a worker on a non-`result` frame or a wrong `request_id`
   (`pool.go:294-306`), so a wrong-kind answer leaves the stream in step (one frame consumed per call); the only
   consequence is that a faulty worker is reused. No reachable failure.
6. **Regressions.** None found: Go unit tests and the sidecar suites pass (below); `canonical_bootstrap` only widens
   the query-mode branches to `LONG_LIVED_MODES` (query isolation test passes); the helper digests (undecorated) still
   equal the F-a golden's `header.extracted`; the integration test carries the `integration` tag.

## Verified clean

- Form-path parity beyond the limits: `_parse_urlencoded`'s `RequestEntityTooLarge` (an `HTTPException`, not a
  `ValueError`) propagates as in the fork; a multipart `fail()` (`ValueError`, e.g. a missing boundary) is swallowed
  by the parser's `silent=True`, giving an empty form and `TypeError("Request body is not a valid form payload.")` in
  both runtimes; file parts spool through `SpooledTemporaryFile` and do not count against `MAX_FORM_MEMORY_SIZE`.
  Probe: a 600 000-byte file part plus a `name` field → `ok`, body `{"name":"a.pdf"}`, and the next request is
  answered (the rollover to `/tmp` is admitted by the audit hook; the worker survives).
- Unknown PATCH keys are never stored or read by the route (named keys and `parser_config` only), which is what
  makes finding 1's ignored-key case a clean parity gap.
- The fix-round rows of `review_f_b.md` (1-8, 10) are implemented as the report states; finding 9 is recorded in
  VALIDATE.md "Known exception".

## Tests touched

Ran by this reviewer: `builder-test.sh ./internal/forksettings/... ./internal/forkquery/worker/ -count=1`: `ok
validate 0.212s`, `ok worker 9.630s`. Sidecar (prescribed runtime): `test_canonical_validate test_fork_settings_golden`
Ran 56 tests OK; `test_canonical_query.ProtocolTests.test_isolation_of_query_mode` and
`test_canonical.ResourceLimitTests.test_isolate_sets_no_address_space_limit_raises_oom_score_and_seeds_no_rng` OK.
Codex ran 48 Python checks and its own probes; it did not rerun the Go tests. Neither new finding has a pinning test
(findings 1 and 2 need one each; see Fix). Probe scripts stayed in the session scratchpad.

## Verdict

**SHIP WITH FIXES.** The fix round holds: the form limits are production's and applied at the equivalent point, the
16 KiB reserve is a proven bound with Go and Python agreeing at every ASCII boundary, the digests are stable and match
production, and `CheckAnswer` is complete for the worker's real outputs. Before F-e builds on it: finding 1 (name the
surrogate refusal and record it) and finding 2 (Latin-1 content type). Finding 3 is optional hardening.
