# Gate F slice F-b — review (uncommitted, 2026-10-09)

Reviewer: codex gpt-6.1-sol (profile: default; `model: gpt-6.1-sol` in its output header, exit 0, read-only sandbox,
output `/tmp/ragflow-go-codex-review-fb-85e652c2.out`). Every Codex finding was re-verified against the code by the
Claude reviewer agent, which also added findings 4, 5, 6, 9 and 10 (findings 1-3 were found by both). Probes ran in the lab runtime (`ragflow-go-lab-app:local`,
`--network none`, `--cap-drop ALL`, the ingestor's read-only mounts; scripts outside the tree) and, read-only, in
production (`docker exec ragflow_test`). `git status` before and after Codex differed only by this file and an
unrelated `review_q1d3_impl.md` from another session: Codex changed no files. Its log has one `ERROR` line (a shell
command it tried was refused in exec mode, line 4332); it continued and returned five findings and a verdict.

Scope: uncommitted `vision_sidecar/canonical_validate.py`, `VALIDATE.md`, `test_canonical_validate.py`,
`internal/forksettings/validate/` and the F-b part of `vision_sidecar/canonical_bootstrap.py` and
`internal/forkquery/worker/{pool,process,frame,pool_test}.go` (Contract generalisation; Q1-d3's
`ErrNotStarted`/`everReady` excluded). Report `f_b_report.md`; plans v2 §F1/Acceptance/Slices, v2.1, v2.2, v2.3.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | `vision_sidecar/canonical_validate.py:116-127` | `make_request` builds the Quart `Request` outside any app, so `max_form_parts`, `max_form_memory_size` and `max_content_length` are `None` (quart `wrappers/request.py:195-231` read them from `current_app` only). The fork's app has Quart's defaults `MAX_FORM_PARTS` 1000 and `MAX_FORM_MEMORY_SIZE` 500 000 (`quart/app.py:251-252`; nothing in the vendored tree overrides them) and `MAX_CONTENT_LENGTH` 1 GiB (`api/apps/__init__.py:88`). The document PATCH's form branch (`_coerce_request_data` → `request.form`) therefore admits bodies the fork refuses. Probe: `application/x-www-form-urlencoded` with 1001 fields, and `multipart/form-data` with one 600 000-byte field: the fork's Quart raises `RequestEntityTooLarge` (413, reaches `server_error_response`); the worker answers `ok: true`. A 600 000-byte `name` part gets the model's message (`String should have at most 65535 characters`, stage `model`) instead of the 413 (probed). | Set the three limits on the Request from `quart.Quart.default_config` plus the fork's `MAX_CONTENT_LENGTH` (or run the call under a `Quart` app context configured as the fork's), and pin both probes in `test_document_body_decoding`. | VERIFIED (probe; Codex finding 1) — FIXED: the Request carries the fork app's limits (MAX_CONTENT_LENGTH 1 000 000 000, Quart's MAX_FORM_PARTS/MAX_FORM_MEMORY_SIZE); `test_document_form_limits_are_the_forks` pins 1001 fields, 600 KB `note` and `name` parts → 413 `error` (S16, S17) |
| 2 | Medium | `internal/forksettings/validate/validate.go:26-28, 189-197`; `vision_sidecar/canonical_validate.py:33-36, 100` | `MaxBody` (12 MiB) is not what fits a request frame: base64 of 12 MiB is exactly 16 777 216 bytes = `worker.MaxRequestFrame`, so with the envelope (~120 bytes, plus a content type Go does not bound) any body in roughly the last 120 bytes below `MaxBody` passes the client's check and fails in `Pool.Call` with the unexported `errFrameSize` (`pool.go:251-252`), not `ErrRequest` and not a named refusal. The worker's own bound (`(MAX_BODY + 2) // 3 * 4`) has the same off-by-envelope. Go also leaves the content type (worker: 1024) and path id (worker: 512) unbounded, which come back as `BoundaryError` instead of `ErrRequest`. | Derive the body bound from the frame with a fixed envelope reserve (e.g. `MaxBody = (MaxRequestFrame - 8<<10) / 4 * 3`), bound `ContentType` and `DatasetID` in `Validate` with the worker's limits, keep the Python constants equal; test a body at exactly `MaxBody`. | VERIFIED (arithmetic, code; Codex finding 2) — FIXED: `MaxBody = (MaxRequestFrame - 16 KiB) / 4 * 3` = 12 570 624 on both sides, `ContentType` ≤ 1024 and `DatasetID` ≤ 512 bytes → `ErrRequest`; MaxBody fits through the pool, MaxBody+1 is `ErrRequest` (G9-G12, S18); recorded as a lab deviation in VALIDATE.md |
| 3 | Low | `vision_sidecar/test_canonical_validate.py:363-386` | `test_golden_validated_flags` only checks that `validated: false` cases are refused (stage `request`/`model`); for the other cases any answer that is not that stage passes, including a `boundary` or an `ext` refusal. Tally through the worker: 242 cases, 4 `validated: false` (2 dataset, 2 document, all refused correctly), 235 answered `ok`, and 3 `validated: true` dataset cases answered `stage: ext` (the lab rule: `ext parser_id wins over the body's chunk_method` → `parser_id` unknown_field, `ext carries auto_metadata_config` → reserved_field, `nested ext` → reserved_field). A worker that answered every accepted body with a boundary would pass this test (other tests would still catch it). | For `validated` cases assert `ok: true`, except the three named `ext` cases, for which assert the exact refusal (the F-SET-8 lab rule). | VERIFIED (probe tally; Codex finding 5 reproduced the mutation) — FIXED: validated cases must be `ok: true`, the three named `ext` cases the exact refusal (S19, S20) |
| 4 | Low | `vision_sidecar/canonical_validate.py:45-76, 148-153` | The drift check pins two helper definitions and asserts each route statement occurs somewhere in the file, but (a) the document route calls `get_request_json()` (`api_utils.py:94-95`), whose body is not pinned: a re-vendor that makes it normalise or wrap the payload changes the fork's input while the worker keeps running `_coerce_request_data`; (b) statements inserted between the pinned blocks (e.g. a new `req` mutation between the null-name refusal and `UpdateDocumentReq(**req)`, where today only the ownership checks sit, or before `validate_and_parse_json_request` in the dataset routes) are not detected. | Add `get_request_json` to `EXTRACTED` (digest of its definition), and pin each route function by the `ast` digest of its body up to the model call (or record the full route-function digest and regenerate on change), as review F-a finding 9 recommended for the golden. | VERIFIED — FIXED: `get_request_json` digest-pinned and called; `ROUTE_FUNCTIONS` pins the three route functions whole (source digest from the first decorator) (S21-S23) |
| 5 | Low | `vision_sidecar/VALIDATE.md:28-30`; `canonical_validate.py:37`; `f_b_report.md` open question 1 | The version record names the wrong production interpreter. The production API process (`ragflow_test` pid 57, `api/ragflow_server.py`) runs with `VIRTUAL_ENV=/ragflow-src/.venv`, whose versions are pydantic 2.12.5, pydantic_core 2.41.5, quart 0.20.0, **werkzeug 3.1.8** (read-only probe 2026-10-09); `/ragflow/.venv` (the comment's source) has werkzeug 3.1.7 but is not what the server imports. VALIDATE.md still says production has 3.1.7 and calls werkzeug an open question; the main-session note in the report resolved it. werkzeug supplies `BadRequest`, `RequestEntityTooLarge`, `parse_options_header` and the multipart parser, all on the worker's answer path. | Correct the interpreter path in the comment and VALIDATE.md, and pin `werkzeug` 3.1.8 in `PRODUCTION_VERSIONS` (now equal, so the pin is free); extend `test_ready_frame`. | VERIFIED (probe) — FIXED: interpreter `/ragflow-src/.venv` recorded; werkzeug 3.1.8 pinned; 3.1.7 refuses to start (S24) |
| 6 | Low | `vision_sidecar/canonical_validate.py:248, 272-276`; `f_b_report.md` open question 3 | The `output_nonfinite` refusal is wider than the report states ("production stores them"): the document answer echoes the whole raw body, so a `NaN` in a key the fork ignores (`UpdateDocumentReq` has `extra="ignore"`, the route never reads unknown keys) refuses a PATCH the fork accepts. Probe: `{"x": NaN, "name": "a.pdf"}` → `boundary: output_nonfinite`. | Record the limit precisely in VALIDATE.md and the F-e deviation entry (any non-finite number anywhere in a document body, any in a dataset dump). Do not narrow it by dropping keys the model ignores: the route reads some of them from the raw body (`"parser_id" in req`, `document_api.py:321`). | VERIFIED (probe) — FIXED: limit recorded exactly in VALIDATE.md "Lab deviations"; ignored-key NaN pinned (S25) |
| 7 | Low | `vision_sidecar/canonical_validate.py:131-145` | `_segment` cuts from `node.lineno` (the `def` line), so decorators are outside the digest. A re-vendor that decorates `_normalize_legacy_raptor_config` or `_coerce_request_data` changes the fork's behaviour while the pinned digest still matches, and the worker runs the undecorated function (Codex demonstrated a no-op decorator: the fork leaves `threshold`, the worker rewrites it). Same rule as the F-a golden's `header.extracted`. | Refuse a definition with a non-empty `decorator_list` (`extract_drift`), or start the segment at the first decorator's line; apply the same rule in the F-a generator. | VERIFIED (Codex finding 4; `ast` check) — FIXED: digest starts at the first decorator (chosen, recorded); `test_a_decorated_helper_is_drift` (S26); F-a generator follow-up recorded |
| 8 | Low | `internal/forksettings/validate/validate.go:262-357` | `CheckAnswer` checks key sets but not every value type: `ok: null` decodes as false (`json.Unmarshal` leaves the bool), `error: {type: null, repr: null, str: null, code: null}` passes and becomes empty strings, `refused_key: null` passes, `model.meta_fields` (a `json.RawMessage`) admits any JSON (`[]`, a string), and `*json.Number` admits quoted numbers (`"enabled": "1"`, checked with Go's decoder). The pool would keep a worker that emits these. Today's worker cannot emit them (values come from pydantic-typed fields), so this is contract strictness, not a live failure. | Require `ok` to be a JSON boolean, the error fields and `refused_key` to be strings (`code`: null, number, string or bool, as `_typed_code` emits), `meta_fields` an object or null, and the numeric model fields JSON numbers (check the raw token's first byte); add the cases to `TestCheckAnswer`. | VERIFIED (Codex finding 3; Go decoder check) — FIXED: every value's JSON type checked; 25 new `TestCheckAnswer` rows (G13-G18) |
| 9 | Low | `internal/forksettings/validate/validate.go:211-213`; `f_b_report.md` open question 5 | An answer for another kind is an `ErrProtocol` for the caller but leaves the worker running, unlike every other malformed answer (QUERY.md: a protocol error ends the worker). The report records it as acceptable. | Optional: echo the request's kind check into the pool (e.g. `Pool.CallChecked(ctx, req, check func([]byte) error)`) so a wrong-kind answer ends the worker too; otherwise record the exception in VALIDATE.md. | VERIFIED — FIXED (recorded): known exception in VALIDATE.md; a pool API change is out of this slice's scope |
| 10 | Low | `vision_sidecar/VALIDATE.md:39-40` | "depth over 64 refused" holds only for frames the worker reads (`decode_frame` → `finite_tree`). Result frames are not depth-checked by `encode_frame` nor by the Go pool (`frame.go` reads bytes; `json.Unmarshal` has no such bound): a dataset dump nested 995 levels came back as an ordinary answer in the probe. Fork bodies may legitimately nest (`connectors`, `parser_config.ext`, ignored PATCH keys), so the answer must not be refused; the contract text is wrong. | State that the depth bound applies to request frames only (result frames: size bound only). | VERIFIED (probe) — FIXED: VALIDATE.md states the depth bound for request frames only |

Codex rated finding 7 Medium and finding 8 Medium; both are lowered here: 7 needs a re-vendor that adds a decorator (the
manifest gate makes every re-vendor a reviewed event), 8 needs the lab's own worker to emit a wrongly typed value.
Finding 2 is Medium as Codex rated it: an in-bounds body gets an unnamed pool error.

## Body cap: 12 MiB versus the fork's 1 GiB (decision)

Keep a lab bound; it is not a parity defect worth a bigger frame. The fork's `MAX_CONTENT_LENGTH` is 1 GiB
(`api/apps/__init__.py:88`), but the fields that carry settings are small or capped (`parser_config` JSON at most
65 535 characters, names and descriptions at most 65 535); only `connectors`, `ext`, `meta_fields` and keys the model
ignores are unbounded, and no fork client sends megabytes there. Conditions: (a) finding 2 (the bound must fit the
frame, and every over-bound request must be `ErrRequest`); (b) F-e reads at most `MaxBody + 1` bytes from the HTTP
body and refuses larger bodies by name before calling the worker (never buffering up to 1 GiB); (c) the refusal is
recorded as a lab deviation next to the `output_nonfinite` one (finding 6). Result size is already bounded:
`encode_frame` answers `output_limit` above 64 MiB (= `worker.MaxResultFrame`), so an echoed body that escapes to more
than 64 MiB is a named boundary, not a killed worker.

## Verified clean

- Dataset kinds call the vendored `validate_and_parse_json_request` itself (`validation_utils.py:46-122`): content-type
  message, `Malformed JSON …`, `get_json() or {}`, the non-object message, `extras` injected and stripped,
  `by_alias` with `exclude_unset` per route (`dataset_api.py:148, 301-302`). Path id: the route's `extras` (body
  `dataset_id` overwritten, `validate_uuid1_hex` message). Strict types see Python's decoding of the raw bytes
  (`512.0` refused, int admitted for float). Quart's `get_json` with no app uses `json.loads`, the fork's
  `DefaultJSONProvider.loads` (QuartSchema overrides only `default`, `quart_schema/extension.py:127-139`), and raises a
  bare `BadRequest` as production's `debug=False` does.
- Document kind: `_coerce_request_data` and `_normalize_legacy_raptor_config` run as digest-pinned vendored source with
  `request` bound per call; the null-name refusal text is part of a checked route statement; `UpdateDocumentReq(**req)`
  runs on the normalised body. The `model` projection covers every attribute the route and
  `validate_document_update_fields` read (`name, chunk_method, pipeline_id, enabled, chunk_count, token_count, progress,
  meta_fields, parser_config_reset_keys, parser_config.ext`; truthiness of `parser_config` = non-null). Exceptions the
  route does not catch come back in QUERY.md's error shape; `SideEffectDenied` is a `BaseException`, so a denied side
  effect ends the worker (`fatal`) instead of posing as a fork exception.
- Top-level `ext` (v2.2/v2.3): after the fork's validation succeeded; keys admitted by field name minus the five
  reserved; second build = body with `ext` overlaid plus the path id, the kind's `exclude_unset`, `ext` keys read by
  alias; `ext` never in `dump`. Probes: `ext: {name: "  y "}` → `"y"`; an `ext` value that breaks the model validator
  (`parse_type: 2` with no `pipeline_id`) is refused at stage `ext`. Go applies the values after its
  `auto_metadata_config` mapping (the fork's order, `dataset_api_service.py:326-348, 585-607`); note for F-e that on
  create the fork merges `ext` after `_flatten_parser_config_ext`, so an `ext.parser_config` is not flattened.
- Deep nesting: bodies nested 100-995 levels (dataset `connectors`, document unknown key) are answered without a worker
  crash; deeper bodies give the fork's `RecursionError` as an error answer (test).
- Versions: production's server interpreter (`/ragflow-src/.venv`) has pydantic 2.12.5, pydantic_core 2.41.5,
  quart 0.20.0, equal to the lab's pin (finding 5 covers werkzeug and the recorded path).
- Isolation: `isolate("validate")` takes the long-lived branch (no alarm after the start frame, no `RLIMIT_CPU`), keeps
  `RLIMIT_CORE` 0, `RLIMIT_FSIZE`, `oom_score_adj` 1000, the cleared environment, the audit hook with no endpoint
  admitted and `_MODE_READS` empty (the rerank key is query-only). The start frame is read under
  `arm_input_deadline`; isolation precedes every fork import. Query and index modes are unchanged
  (`test_isolation_of_query_mode` passed per the report).
- Worker-pool generalisation: the query worker's start frame bytes (`Start.Frame`), ready protocol (`QueryProtocol` =
  `fork-query.v1`) and stderr grammar (`regexp.QuoteMeta("canonical-query")` gives the former literal) are identical;
  `Config.validate` refuses a nil or malformed contract before `Frame()` runs; `cmd/fork_retrieval.go` still passes
  `worker.Start{…}`; the removed `worker.Protocol` and the reworded `ErrBusy` and log texts have no dependents in the
  tree. The fake worker's 200 ms sleep after its crash line only makes the stderr code observable in the new test; the
  pool reads the code best-effort when stdout ends, as before.
- JSON decoding: the fork's app JSON provider is Flask's `DefaultJSONProvider` (QuartSchema subclasses it for
  `default` only), whose `loads` is `json.loads(s, **kwargs)` (`flask/json/provider.py:181-187`); with no app, Quart's
  `loads` calls `json.loads` directly (`quart/json/__init__.py:32-36`). No hook differs, so `8.0`, `NaN` and duplicate
  keys decode the same.
- Go client: request frame carries the raw bytes untouched (base64), the header or null, the path id only on update;
  every outcome's key set is exact; a stage is checked against the kind; malformed answers end the worker; numbers stay
  raw (`json.RawMessage`, `json.Number`).

## Tests touched

Ran by this reviewer: `test_canonical_validate` in the lab runtime (prescribed command): 28 tests OK in 16.7 s; Go
unit tests in the pinned offline builder (`build.sh --test -count=1 ./internal/forkquery/worker/...
./internal/forksettings/validate/...`): `ok worker 10.4s`, `ok validate 0.02s`. Not re-run here: the `integration`
test against the real worker (the report's run). Codex also ran the Go tests (passed) and reproduced the finding-3 mutation (every success
replaced by a boundary still passes `test_golden_validated_flags`). Probes (not in the tree): form limits (finding 1),
the 242-case outcome tally (finding 3), `NaN` in an ignored key (finding 6), nesting depth, `ext` edge cases. The pins
do not cover findings 1, 2, 3, 6, 7, 8 and 10; the report's mutation table is otherwise consistent with the tests read.

## Verdict

**SHIP WITH FIXES.** The worker runs the fork's own validators faithfully on the JSON paths, isolation and the
start/ready contract hold, and the pool generalisation leaves the query worker unchanged. Before commit: finding 1
(form limits; a real parity gap on the document PATCH form path) and finding 2 (the body bound must fit the frame).
Findings 3-10 are small hardening and record fixes; 5 and 6 are text plus a free pin.
