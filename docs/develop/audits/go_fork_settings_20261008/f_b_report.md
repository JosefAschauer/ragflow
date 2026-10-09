# Gate F slice F-b — fork-settings validator worker (report, 2026-10-09)

Plan: `gate_f_plan_v2.md` §F1, §Acceptance, §Slices, amended by `gate_f_plan_v2_1.md`, `gate_f_plan_v2_2.md`,
`gate_f_plan_v2_3.md`. Contract: `vision_sidecar/VALIDATE.md` (`fork-validate.v1`). Not wired into any route (F-d/F-e).
Not committed; not reviewed by gpt-6.1-sol yet (Acceptance 4 is open for this slice).

## What was built, per plan item

| Plan item | Built | Where |
|---|---|---|
| F1 long-lived `validate` worker on Q1's framework | `canonical_validate.py`: start frame `{"type":"start"}`, ready frame (protocol, import time, RSS, provenance, `executed`), one request at a time, `fatal` + exit 1 on protocol errors, EOF = exit 0; QUERY.md's frames, `encode_frame`/`read_frame`/`error_frame` imported from `canonical_query` (stdlib-only imports, unchanged) | `vision_sidecar/canonical_validate.py` |
| `api.utils.validation_utils` imported standalone | imported after `lab_imports.activate` (manifest check) with an origin check; nothing else of `api.apps` is imported | same |
| Request `{kind, route, raw_body_bytes, path_ids}` | `{type, request_id, kind, content_type, body (base64 of the raw bytes), path}`; `route` is implied by `kind` (one route per kind); `content_type` added so the fork's own content-type and form handling run | VALIDATE.md "validate" |
| Raw bytes decoded in Python (F9) | a real `quart` Request is built from the header and the bytes; the dataset kinds call the vendored `validate_and_parse_json_request` itself, the document kind runs the vendored `_coerce_request_data` (cut by `ast`). `512.0` is refused with the fork's `int_type` text | tests `test_strict_types_see_the_raw_bytes`, Go `TestRequestFrame` (bytes untouched end to end) |
| Path `dataset_id` injected and stripped (F8) | via the route's own `extras` argument; a body `dataset_id` is overwritten; an invalid path id gets the fork's `Invalid UUID format` message | `test_update_path_id` |
| Create → full dump (`by_alias`, `exclude_unset=False`) | yes (aliases `parser_id`/`embd_id`, all `ParserConfig` defaults, `language` dropped by `exclude_if`) | `test_create_full_dump_with_aliases_and_defaults` |
| Update → partial dump (`exclude_unset=True`), partial model validator mirrored (F-SET-3) | yes; `{"parser_config":{"enable_vision_rag":true}}` gets the fork's model-selection message | `test_update_partial_dump`, `test_update_partial_model_validator_mirrored` |
| Document PATCH → model attributes the route reads + ok (fork stores the raw body) | answer `body` = the raw body after the vendored `_normalize_legacy_raptor_config`; `model` = `name, chunk_method, pipeline_id, enabled, chunk_count, token_count, progress, meta_fields, parser_config_reset_keys, parser_config: null \| {ext}`; the route's explicit null-name refusal is stage `name` (102 before ownership), the model's message stage `model` (102 after ownership) | `test_document_*` |
| Errors return the formatted message only; Go assigns code/status (F7) | `{ok:false, stage, message}`; stage tells Go where the fork answers it (`request` → 101; `name`/`model` → 102 before/after ownership). Exceptions the route does not catch (undecodable body, recursion limit, non-object PATCH body, malformed PATCH JSON) come back in QUERY.md's `error` shape for Go to map like `server_error_response` | VALIDATE.md "result" |
| Top-level `ext` (v2.2 N1/N3/N4, v2.3 V22-5/V22-7) | in the worker after decoding; only after the fork's own validation succeeded; admitted = model fields minus `ext`, `dataset_id`, `chunk_method`, `embedding_model`, `auto_metadata_config`; any other key refused by name (`unknown_field`/`reserved_field`); second build = body with `ext` overlaid (+ path id) with the kind's `exclude_unset`; only the `ext` keys taken from its dump; the main dump never carries `ext`, the validated values travel in `ext` for Go to apply after its `auto_metadata_config` mapping (ext wins) | `test_ext_*`, `test_fork_validation_comes_before_the_ext_rule` |
| Version pin (F25) | `pydantic` 2.12.5, `pydantic_core` 2.41.5, `quart` 0.20.0 read from production (`docker exec ragflow_test /ragflow/.venv/bin/python`, read-only, 2026-10-09: 2.12.5 / 2.41.5 / 0.20.0 / werkzeug 3.1.7) and pinned: other versions stop the worker at start-up (`dependency_versions`); ready frame reports all four | `test_ready_frame`, `test_other_dependency_versions_refuse_to_start` |
| F24 (creates fail named while the worker is down) | the pool's named errors (`worker.ErrNotStarted`, `ErrBusy`, `ErrDeadline`, `ErrCrashed`, `ErrProtocol`, `ErrMemory`) and `validate.BoundaryError` reach the caller; the route's named refusal is F-e | `internal/forksettings/validate` |
| Sidecar unit tests in the lab runtime, pinned to the F-a golden where it applies | 28 tests; the golden's `validated` flags for all 242 route-path cases (`DOCUMENT_REQUEST_HELPERS` + `DATASET_REQUEST_HELPERS`) are reproduced through the worker, and for every accepted document case the answer body equals the golden input after the normaliser; the golden's `_normalize_legacy_raptor_config` cases are reproduced; the normaliser's extraction digest equals the golden header's | `vision_sidecar/test_canonical_validate.py` |
| Go caller | `validate.Client.Validate(ctx, Request) (*Answer, error)`, `validate.NewPool(worker.Config)`, `validate.Contract`, `validate.CheckAnswer` (whole-shape check per outcome; the pool ends a worker whose frame it rejects) | `internal/forksettings/validate/validate.go` |
| Go unit tests (fake worker from the test binary) | request frame bytes/header/path, local refusals, every outcome, malformed answers end the worker, `CheckAnswer` table, contract | `validate_test.go` |
| `integration` test with the real worker | env-gated (`FORK_VALIDATE_PYTHON`, `FORK_VALIDATE_SIDECAR`), executed in the lab runtime (see results) | `validate_integration_test.go` |

## Design decisions

- **Worker framework reuse: generalised `internal/forkquery/worker`, no new pool.** The pool was generic over
  request/result frames but hard-wired three query facts: the start frame type (`Start` with gateway/allow/qdrant),
  the ready protocol `fork-query.v1` and the stderr grammar `canonical-query: …`. `Config.Start` is now an interface
  `Contract{Frame(), Protocol(), Name()}`; the existing `Start` struct implements it (protocol `fork-query.v1`,
  name `canonical-query`), so `cmd/fork_retrieval.go`'s `worker.Config{Start: worker.Start{…}}` and the route
  package compile unchanged (`cmd/` and `route/` are not touched). The stderr grammar is derived from `Name()`, the
  ready check from `Protocol()`; `NewPool` refuses a nil or malformed contract. Log lines say `fork worker …` with a
  `worker` field; `ErrBusy`/`ErrNotStarted` texts dropped "query" (callers use `errors.Is`; no text dependents in
  the tree). A separate pool would have duplicated ~400 lines of process supervision (reaping, group kill,
  deadlines, RSS bound, replacement) for one difference in the handshake. Moving the package out of `forkquery/`
  would touch `cmd/` and `route/`, so it stays; the client lives in a new `internal/forksettings/validate`.
  Note: `pool.go` and `pool_test.go` already carried uncommitted Q1-d3 changes (`ErrNotStarted`, `everReady`, the
  start-up test) from another session when this slice began; they are preserved and the F-b edits sit on top.
- **The fork's own code paths, not re-implementations.** Dataset kinds call `validate_and_parse_json_request`
  itself (content-type message, `Malformed JSON …`, `get_json() or {}`, `extras`, dump options, extras stripped).
  The document kind runs `_coerce_request_data` and `_normalize_legacy_raptor_config` as vendored source cut by
  `ast` (their modules import the whole service layer), pinned by digest; the four route call sites the worker
  stands for must occur verbatim in the vendored routes (`ROUTE_STATEMENTS`). Drift stops the worker at start-up.
  The only mirrored route line is the PATCH null-name refusal (its text is part of the checked statement).
- **Order of the lab `ext` rule:** after the fork's own validation, so a body the fork refuses always gets the
  fork's message; then key refusal; then the second build. Recorded under F-SET-8.
- **Answers keep raw JSON on the Go side** (`json.RawMessage`, `json.Number`): `8.0` and integers beyond int64
  survive for the storage slices.
- **`validate` isolation mode** in `canonical_bootstrap.isolate`: long-lived like `query` (no alarm, no
  `RLIMIT_CPU`), no endpoints, no mode reads (the rerank key stays query-only). Edited in place after the
  `RUNNING` count check returned 0.

## Files

New: `vision_sidecar/canonical_validate.py`, `vision_sidecar/VALIDATE.md`, `vision_sidecar/test_canonical_validate.py`,
`internal/forksettings/validate/{validate.go, validate_test.go, validate_integration_test.go}`, this report.
Changed: `vision_sidecar/canonical_bootstrap.py` (+7/-3: `VALIDATE_MODE`, `LONG_LIVED_MODES`),
`internal/forkquery/worker/{pool.go, process.go, frame.go, pool_test.go}` (Contract; test
`TestContractSelectsTheWorkerKind`; the fake worker takes `FAKE_PROTOCOL`/`FAKE_NAME` and waits 200 ms after its
crash line so the stderr code is read before stdout ends).

## Test results

Go (all via `builder-test.sh … -count=1`):

```
ok  	ragflow/internal/forkquery/worker	13.396s
ok  	ragflow/internal/forksettings/validate	0.023s
ok  	ragflow/internal/forkquery/route	9.754s
ok  	ragflow/cmd	0.047s
```

Integration tier: compiled with `builder-test.sh -tags cgo,static,integration -c -o /build/tmp/forksettings_validate.test
./internal/forksettings/validate`, run in `ragflow-go-lab-app:local` with `--volumes-from ragflow-go-app-ingestor-1
--network none --cap-drop ALL` and `FORK_VALIDATE_PYTHON=/lab-python/bin/python FORK_VALIDATE_SIDECAR=/sidecar`:

```
--- PASS: TestIntegrationRealValidator (4.32s)
(and the six unit tests) PASS
```

Sidecar (lab image, the prescribed `docker run … -m unittest`):

```
test_canonical_validate: Ran 28 tests in 17.401s  OK
test_canonical_plan (alone): Ran 34 tests in 61.865s  OK
test_canonical test_canonical_query test_fork_settings_golden test_canonical_plan test_canonical_index (one process):
  Ran 145 tests in 405.030s  FAILED (errors=1, skipped=1)
```

The one error is `test_canonical_plan.ForkPlanTests.setUpClass`: `RuntimeError: Foreign project base:
RAG_PROJECT_BASE` from `lab_imports.activate`, because an earlier module in the same process
(`test_fork_settings_golden.ForkValidatorTests` calls `lab_imports.activate()` without `resource_base`) set
`RAG_PROJECT_BASE` to the vendor tree. It is test-order pollution between existing modules, independent of this
slice (no F-b file is involved; `test_canonical_plan` alone passes, and the pair
`test_fork_settings_golden test_canonical_plan` reproduces the error: Ran 37 tests, FAILED (errors=1)). Not fixed (outside scope; files of F-a).
`test_canonical_query.ProtocolTests.test_isolation_of_query_mode` (query/index isolation after the bootstrap edit)
passed in that run.

## Mutation table

Every mutation was applied to a scratch copy bound read-only over `/sidecar/<file>` (sidecar; the live tree was
never mutated) or in place and restored with a digest check (Go). Each targeted test failed, then passed again.

| # | Mutation | Targeted test | Result |
|---|---|---|---|
| S1 | update dumped with `exclude_unset=False` | `test_update_partial_dump` | FAILED (failures=1) |
| S2 | path id not injected (`extras=None`) | `test_update_path_id` | FAILED (errors=1: no dump, fork message) |
| S3 | PATCH normaliser not run | `test_document_normaliser_equals_the_golden` | FAILED (failures=4) |
| S4 | null-name refusal removed | `test_document_messages` | FAILED (failures=1) |
| S5 | `dataset_id` not reserved for `ext` | `test_ext_refused_keys` | FAILED (failures=1) |
| S6 | raw `ext` values returned (no second build) | `test_ext_admitted_keys_are_validated` | FAILED (failures=1) |
| S8 | NaN result not turned into a boundary | `test_non_finite_number_is_a_boundary` | FAILED (errors=1: worker fatal) |
| S9 | pinned pydantic version changed | `test_ready_frame` | FAILED (errors=1: fatal instead of ready) |
| S11 | `validate` not a long-lived mode in `isolate` | `test_isolation_of_validate_mode` | FAILED (failures=1) |
| S12 | route-statement drift check disabled | `test_route_statements_occur_in_the_vendored_routes` | FAILED (failures=1) |
| S13 | extraction digest check disabled | `test_extraction_is_pinned` | FAILED (failures=2) |
| S14 | versions dropped from the ready provenance | `test_ready_frame` | FAILED (errors=1) |
| S15 | document model refusal labelled stage `request` | `test_golden_validated_flags` | FAILED (failures=2) |
| G1 | ready protocol compared with `fork-query.v1` | `TestContractSelectsTheWorkerKind` | FAIL |
| G2 | stderr grammar fixed to `canonical-query` | `TestContractSelectsTheWorkerKind` | FAIL |
| G3 | contract validation in `Config.validate` removed | `TestContractSelectsTheWorkerKind` | FAIL (nil contract panics) |
| G4 | update path id not sent | `TestRequestFrame` | FAIL |
| G5 | body re-encoded through `json.Unmarshal`/`Marshal` | `TestRequestFrame` | FAIL |
| G6 | stage-per-kind check removed from `CheckAnswer` | `TestCheckAnswer`, `TestMalformedAnswers` | FAIL |
| G7 | answer kind not compared with the request's | `TestMalformedAnswers` | FAIL |
| G8 | ok-vs-outcome check removed from `CheckAnswer` | `TestCheckAnswer` | FAIL |

Not mutation-checked separately: the ext-after-fork-validation order (pinned by
`test_fork_validation_comes_before_the_ext_rule`; no single-line mutation reorders it).

## Open questions and findings

1. **werkzeug differs:** lab 3.1.8, production 3.1.7 (`BadRequest`, `parse_options_header` and form parsing come
   from it). The plan pins three packages; werkzeug is reported in the ready frame but not pinned. Pin the lab's
   runtime to 3.1.7, or accept and record?
2. **Body size:** the worker admits 12 MiB decoded (frame bound); the fork's `MAX_CONTENT_LENGTH` is 1 GiB. Go must
   refuse larger settings bodies by name before the call (F-e).
3. **NaN/Infinity:** the fork's decoder admits them and production stores them (e.g. in `connectors` or
   `meta_fields`); the worker answers `boundary: output_nonfinite` when one reaches the answer. Lab limit, to be
   recorded with F-e's refusal text.
4. **Exceptions the route does not catch** (undecodable body, recursion limit, non-object/malformed PATCH body,
   `text/plain` PATCH): answered as `error` frames; F-e applies `server_error_response`'s mapping (100 + `repr`,
   the 401/`not_found` rules). Quart's `BadRequest` repr assumes production's `debug=False`
   (`api/ragflow_server.py:187`).
5. **A wrong-kind answer** is detected by the client (`ErrProtocol`) but cannot end the worker: `CheckAnswer` sees
   only the answer. Acceptable (an echoed `kind` from the same request id); a stricter pool API would pass the
   request to the check.
6. **Unrelated:** the combined sidecar run's `RAG_PROJECT_BASE` pollution (above); `internal/forkquery/labdata`
   (untracked, another session) fails `TestLabTargetsVerifyAcceptsTheLab` in the default unit run (it needs lab
   address lists) — not touched.
7. **Review:** this slice has not been through `codex-code-reviewer` (gpt-6.1-sol); required before commit
   (Acceptance 4).

## Main session note (2026-10-09): werkzeug version
Resolved, no pin needed: production's runtime (`docker exec ragflow_test python -c "importlib.metadata.version('werkzeug')"`,
read-only) reports **3.1.8**, the lab's version, and the production venv `/home/jo/rf/ragflow_p1/.venv` and the lab's
`.runtime/vision/site-packages` hold byte-identical `werkzeug/` sources (`diff -rq`, no difference). The 3.1.7 reading
above came from a different interpreter.

## Fix round (review_f_b.md), 2026-10-09

All ten findings are fixed or recorded as the main session decided. Files changed: `vision_sidecar/canonical_validate.py`,
`vision_sidecar/VALIDATE.md`, `vision_sidecar/test_canonical_validate.py`, `internal/forksettings/validate/validate.go`,
`validate_test.go`. Nothing else was touched: not the worker pool, `canonical_query.py`, `canonical_bootstrap.py` or the
F-a generator. The rows above (F25 versions, open questions 1, 2, 3 and 5) are superseded as follows.

| # | Fix |
|---|---|
| 1 | `make_request` gives the Request the fork app's limits: `max_content_length` 1 000 000 000 (constructor and property; production's API process runs with env `MAX_CONTENT_LENGTH=1000000000`, read-only probe of `ragflow_test` pid 57; the fork's code default is 1 GiB), and `max_form_parts`/`max_form_memory_size` from `quart.Quart.default_config` (1000 / 500 000). Pinned in `test_document_form_limits_are_the_forks`: 1000 urlencoded fields are answered `ok`, 1001 fields, a 600 000-byte multipart `note` part and a 600 000-byte `name` part get the fork's `RequestEntityTooLarge` (`code` 413, repr `<RequestEntityTooLarge '413: Request Entity Too Large'>`) as an `error` answer. A small multipart body is answered `ok` (`{"name": "a.pdf"}`), so the multipart parser does run. |
| 2 | `validate.MaxBody = (worker.MaxRequestFrame - 16 KiB) / 4 * 3` = 12 570 624 (a multiple of 3), `MaxContentType` 1024, `MaxDatasetID` 512 (bytes). Above any of them `Validate` returns `ErrRequest` before the pool; a defensive frame-size check also returns `ErrRequest`. The worker's `MAX_BODY` has the same formula. Both sides pin the literal numbers (`TestBodyBoundFitsTheFrame`, `test_bounds_equal_the_go_client`). A body of exactly `MaxBody`, sent with a 1024-byte `<` content type and a 512-byte NUL dataset id (each byte escaped to 6 by JSON), goes through the real pool (fake worker) answered `ok`, and `MaxBody + 1` is `ErrRequest`. The worst-case envelope measured 9 331 bytes (mutation G10: the frame at the old 12 MiB bound was 16 786 547 bytes), so the review's suggested 8 KiB reserve would have been too small. VALIDATE.md "Lab deviations" records the bound next to the non-finite limit, with the fork's 65 535-character caps on the settings fields. |
| 3 | `test_golden_validated_flags`: a `validated: false` case must be exactly a fork message of stage `request` (dataset) or `model` (document). Every other case must be `ok: true` (document: the body equals the golden input after the normaliser), except the three named `ext` cases, which must be the exact refusal: `parser_id`/`unknown_field`, `auto_metadata_config`/`reserved_field`, `ext`/`reserved_field`. The set of `ext`-refused cases seen must equal those three. |
| 4 | `get_request_json` added to `EXTRACTED` (digest `21a4c38d…`). The document kind now calls the exec'd `get_request_json()`, which is the route's own statement. `ROUTE_STATEMENTS` (substrings) is replaced by `ROUTE_FUNCTIONS`, which pins `dataset_api.create`, `dataset_api.update` and `document_api.update_document` whole: the SHA-256 of the `ast`-located, dedented source from the first decorator to the last line, the same rule as the helpers. A text digest was chosen over `ast.dump` because it does not depend on the Python version (`ast.dump` output differs between 3.12 and 3.13), and it also covers comments and decorators. The mirrored null-name text must also occur in the pinned PATCH route, so re-pinning a route whose message changed is still drift. Digests were computed under the lab interpreter (Python 3.13.11). |
| 5 | Comment and VALIDATE.md name production's server interpreter: `api/ragflow_server.py` under `VIRTUAL_ENV=/ragflow-src/.venv`. Probed again 2026-10-09: pydantic 2.12.5, pydantic_core 2.41.5, quart 0.20.0, werkzeug 3.1.8. `/ragflow/.venv` (werkzeug 3.1.7) is recorded as not the server's. `werkzeug` 3.1.8 is pinned in `PRODUCTION_VERSIONS`. `test_ready_frame` asserts all four versions, and `test_other_dependency_versions_refuse_to_start` now also checks that werkzeug 3.1.7 gives `dependency_versions`, the check that actually discriminates the pin. |
| 6 | VALIDATE.md "Lab deviations": `output_nonfinite` applies to any non-finite number anywhere in a document PATCH body, including keys the fork ignores, and anywhere in a dataset dump or `ext`. Ignored keys are not dropped, because the route reads some of them from the raw body. Pinned: `{"x": NaN, "name": "a.pdf"}` → `boundary: output_nonfinite`. The F-e deviation entry should copy this text when F-e is written. |
| 7 | Chosen: the digest starts at the first decorator (the `def` line when there is none). One rule then covers helpers and routes, and routes always carry decorators. No pinned helper is decorated, so the helper digests and the F-a golden's `header.extracted` entry are unchanged. Pinned: `test_a_decorated_helper_is_drift` (each helper with a decorator added → `extract_drift`). Follow-up for F-a, outside this slice's files: the golden generator should adopt the same start. |
| 8 | `CheckAnswer` checks the JSON type of every value: `ok` boolean; `stage`, `message`, `refused_key`, `reason`, `boundary` and the error's `type`/`repr`/`str` strings; error `code` null, number, string or boolean; model `name`/`chunk_method`/`pipeline_id` string or null; `enabled`/`chunk_count`/`token_count`/`progress` number or null (a quoted number is refused); `meta_fields` object or null; `parser_config_reset_keys` null or an array of strings; `parser_config` null or `{ext: object}`. There are 25 new `TestCheckAnswer` rows. |
| 9 | Recorded in VALIDATE.md as a known exception: a wrong-kind answer is `ErrProtocol` for the caller but does not end the worker. An honest worker cannot emit it, and closing it needs a pool API change in `internal/forkquery/worker` (out of scope). |
| 10 | VALIDATE.md "Frames": the duplicate-key, non-finite and depth-64 refusals apply to frames the worker reads. Result frames are bounded by size only, and neither side checks their depth. |

### Test results (fix round)

```
Go (builder-test.sh ./internal/forksettings/... ./internal/forkquery/worker/ -count=1):
ok  	ragflow/internal/forksettings/validate	0.237s
ok  	ragflow/internal/forkquery/worker	8.499s
Go integration (builder-test.sh -tags cgo,static,integration -c, run in ragflow-go-lab-app:local with
--volumes-from ragflow-go-app-ingestor-1 --user 0:1000 --network none --cap-drop ALL):
--- PASS: TestIntegrationRealValidator (4.45s)   (and the seven unit tests) PASS
Sidecar (prescribed docker run … -m unittest test_canonical_validate):
Ran 31 tests in 22.653s  OK
Sidecar test_fork_settings_golden (same runtime; shares the extraction rule):
Ran 25 tests in 9.622s  OK
```

The integration run needs `--user 0:1000`. Without it the container's root, with every capability dropped, cannot
read `/lab-python`, and the test fails with `worker: no worker has started` after 120 s. That is an environment
fact, not a code fault.

### Mutation table (fix round)

Sidecar mutations ran on scratch copies of `canonical_validate.py` bound read-only over `/sidecar/canonical_validate.py`.
The live file's digest was `ccd47181…` before and after. Go mutations were made in place and restored, and the digests
of `validate.go` (`6aec7ac0…`) and `validate_test.go` (`dd480e2c…`) were checked after the run. Each targeted test
failed under its mutation and passes on the restored tree.

| # | Finding | Mutation | Targeted test | Result |
|---|---|---|---|---|
| S16 | 1 | `max_form_parts` not set | `test_document_form_limits_are_the_forks` | FAILED (failures=1: 1001 fields answered `ok`) |
| S17 | 1 | `max_form_memory_size` not set | same | FAILED (failures=2: `note` part `ok`, `name` part the model's message) |
| S18 | 2 | `MAX_BODY = 12 MiB` | `test_bounds_equal_the_go_client` | FAILED (failures=1) |
| S19 | 3 | every success answered as a boundary (Codex's mutation) | `test_golden_validated_flags` | FAILED (failures=235) |
| S20 | 3 | `description` reserved for `ext` (a fourth ext refusal) | `test_golden_validated_flags` | FAILED (failures=1) |
| S21 | 4 | `get_request_json` digest not checked | `test_extraction_is_pinned` | FAILED (failures=1) |
| S22 | 4 | route-function digest not checked | `test_route_functions_are_pinned` | FAILED (failures=3) |
| S23 | 4 | mirrored null-name text not checked in the pinned route | `test_route_functions_are_pinned` | FAILED (failures=1) |
| S24 | 5 | werkzeug left out of the version check | `test_other_dependency_versions_refuse_to_start` | FAILED (failures=1: ready instead of fatal) |
| S25 | 6 | ignored keys dropped from the document answer body | `test_non_finite_number_is_a_boundary` | FAILED (failures=1) |
| S26 | 7 | digest cut from the `def` line again | `test_a_decorated_helper_is_drift` | FAILED (failures=3) |
| G9 | 2 | `MaxBody = MaxRequestFrame / 4 * 3` (the old 12 MiB) | `TestBodyBoundFitsTheFrame` | FAIL (bound pin) |
| G10 | 2 | G9 plus the test's literal check removed | `TestBodyBoundFitsTheFrame` | FAIL (frame of 16 786 547 bytes, refused) |
| G11 | 2 | content-type bound not checked | `TestRequestRefusedLocally` | FAIL (pool called) |
| G12 | 2 | dataset-id bound not checked | `TestRequestRefusedLocally` | FAIL (pool called) |
| G13 | 8 | `ok` type not checked | `TestCheckAnswer` | FAIL (`ok: null` admitted) |
| G14 | 8 | error `type`/`repr`/`str` types not checked | `TestCheckAnswer` | FAIL |
| G15 | 8 | refusal field types not checked | `TestCheckAnswer` | FAIL (`refused_key: null` admitted) |
| G16 | 8 | model value types not checked | `TestCheckAnswer` | FAIL (`meta_fields: []`, `"1"`, …) |
| G17 | 8 | null admitted in `parser_config_reset_keys` | `TestCheckAnswer` | FAIL |
| G18 | 8 | error `code` admits objects and arrays | `TestCheckAnswer` | FAIL |

Not mutation-checked separately:
- The `stage`/`message` string checks: a null there already fails the stage-value and non-empty-message checks.
- The unreachable frame-size guard in `Validate`.
- The call through `get_request_json` instead of `_coerce_request_data`: the behaviour is identical, and its digest is pinned (S21).

Findings 9 and 10 are text only.

### Remaining

- F-a follow-up (finding 7): the golden generator's `header.extracted` should cut from the first decorator.
- F-e: copy the "Lab deviations" text (body bound, non-finite numbers) into its deviation entry; read at most `MaxBody + 1` bytes.
- Finding 9 stays open until a pool API passes the request to the answer check.
- Not reviewed again by gpt-6.1-sol after this round.

## Fix round 2 (review_f_b_fix.md), 2026-10-09

All three findings are fixed. Files changed: `vision_sidecar/{canonical_query.py, canonical_validate.py, QUERY.md,
VALIDATE.md, test_canonical_query.py, test_canonical_validate.py}` and
`internal/forksettings/validate/{validate.go, validate_test.go}`. No Go code outside `forksettings` was changed: Go
consumes boundary codes generically. `validate.Validate` returns `&BoundaryError{Code}` for any code that matches
`^[a-z_]{1,64}$` (`CheckAnswer`), and the query route maps every non-empty `boundary` to `FailBoundary`
(`internal/forkquery/route/route.go:668`). No list of codes exists to extend. Before the sidecar files were edited,
the lab had no running ingestion: `ragflow_go.ingestion_task` held COMPLETED 15, FAILED 8 and STOPPED 2, and
`ragflow_go.task` had 0 rows with 0 < progress < 1. Both were read-only queries; the database is `ragflow_go`, not
`rag_flow`.

| # | Fix |
|---|---|
| 1 | `encode_frame` (`canonical_query.py`) now catches `UnicodeEncodeError` before `ValueError` (its base class) and raises `output_encoding`. Validate mode and query mode both use the shared encoder, and both fall back to a boundary frame that carries only `base` (the validated `request_id`, plus `kind` for validate). `ensure_ascii` is unchanged. VALIDATE.md "Frames", the lab-boundary row and a new "Lab deviations" bullet now cover a lone surrogate anywhere in a PATCH body (keys the fork ignores included), in a dataset dump or `ext`, or in an echoed fork message. The QUERY.md lab-boundary row names the encoder's codes (`output_nonfinite`, `output_encoding`, `output_type`, `output_limit`), and the `BoundaryError` doc in Go names the class. Pins: the reviewer's probes, `document_update {"x":"\ud800","name":"a.pdf"}`, `dataset_create {"name":"\ud800"}`, `{"name":"x","description":"\ud800"}` and `{"name":"x","language":"\ud800"+40×"a"}`, each answer `boundary: output_encoding` through the real worker. The same `language` body with `é` gets the fork's `request` message. In query mode, `encode_frame` refuses three surrogate shapes, and `Worker.encode` answers an error repr that echoes a surrogate with `boundary: output_encoding`. On the Go side, the fake worker returns `output_encoding`, which arrives as `BoundaryError{"output_encoding"}`. |
| 2 | The frame's `content_type` is now the Latin-1 decoding of the raw header bytes (one rune U+0000–U+00FF per byte), which is how Quart decodes header bytes (`quart/asgi.py:78`). `Validate` bounds the raw bytes (1024) and then converts them (`latin1`). The worker refuses a character above U+00FF (`content_type`), so 1024 bytes are 1024 characters on both sides, and VALIDATE.md no longer describes a bytes-versus-characters split for the content type. The 16 KiB reserve still holds, because each raw byte becomes at most 2 UTF-8 bytes or a 6-byte escape. Pins: Go `TestRequestFrame` checks that raw `text/pl\xe9` crosses as `"text/plé"`, `text/pl\xc3\xa9` as `"text/plÃ©"`, `a\x00<\x7f\x80\xff` as `"a\u0000\u003c\x7f\u0080ÿ"`, and 1024 bytes of `\xff` as 1024 `ÿ` (admitted, not `ErrRequest`). In the worker, `test_body_decoding` returns the fork's message `… got text/plÃ©` and `… got text/plé`, and `test_request_frame` refuses `text/plĀ` and admits 1024 `ÿ`. |
| 3 | Implemented. `ROUTE_BINDINGS` and `check_routes` now require each name the routes and helpers resolve at call time, and the worker hard-wires, to have exactly one binding anywhere in its module. That binding must be a top-level `from <module> import <name>` without alias, or the module's own top-level `def`. The names are `CreateDatasetReq`, `UpdateDatasetReq` and `validate_and_parse_json_request` in `dataset_api.py`; `UpdateDocumentReq`, `get_request_json` and `_normalize_legacy_raptor_config` in `document_api.py`; `request`, `get_request_json` and `_coerce_request_data` in `api_utils.py`. Every other binding is `route_drift`: an import, def, class, store or delete target, `global`/`nonlocal`, except/match name, or star import, at any depth. The check fails closed: a local of the same name also counts. The current vendor tree has exactly one binding for each of the nine names. VALIDATE.md "Imports" records what the check does not cover: the decorators' implementations (Go's route shell) and dynamic rebinding (`globals()`, `setattr`). Pin: `test_route_bindings_are_pinned` (11 edits). |

### Test results (fix round 2)

```
Go (builder-test.sh ./internal/forksettings/... ./internal/forkquery/ ./internal/forkquery/worker/ -count=1; fbfix2-go.log):
ok  	ragflow/internal/forksettings/validate	0.254s
ok  	ragflow/internal/forkquery	2.221s
ok  	ragflow/internal/forkquery/worker	8.505s
gofmt -l internal/forksettings internal/forkquery/worker: clean
Sidecar (prescribed docker run … -m unittest test_canonical_validate test_fork_settings_golden; fbfix2-sidecar-validate-final.log):
Ran 58 tests in 30.830s  OK
Sidecar (… test_canonical_validate test_fork_settings_golden test_canonical_query; fbfix2-sidecar-all.log):
Ran 115 tests in 321.288s  OK
(this run started before the `only binding nested` and `helper imported` edits were added to
test_route_bindings_are_pinned; the final validate run above includes them; test_canonical_query was unchanged since)
```

### Mutation table (fix round 2)

Sidecar mutations ran on scratch copies bound read-only over `/sidecar/<file>`. Each run printed the SHA-256 of the
mounted file to confirm the copy was the one executed; S1's copy hashes to the pre-round `canonical_query.py`
`a1dfcf85…`, as expected. The live digests are `canonical_query.py` `94cfbd2e…` and `canonical_validate.py`
`7a58f9ac…`, the same before and after the runs. The Go mutations were made in place, and `validate.go` was restored
from a backup (`1ea1aeb4…`, checked).

| # | Finding | Mutation | Targeted test | Result |
|---|---|---|---|---|
| S1 | 1 | `except UnicodeEncodeError` removed from `encode_frame` | `test_lone_surrogate_is_a_boundary`, `test_canonical_query…test_output_is_finite_json` | FAILED (failures=8: all four worker probes `output_nonfinite`, three encoder shapes, `Worker.encode`) |
| S2 | 2 | worker's U+00FF check removed | `FrameTests.test_request_frame` | FAILED (`content_type_not_latin1`) |
| S9 | 2 | worker re-reads the content type as UTF-8 (`encode("latin-1").decode("utf-8", "replace")`) | `test_body_decoding` | FAILED (`got text/plé` instead of `got text/plÃ©`) |
| G1 | 2 | `Validate` sends the raw header string (no `latin1`) | `TestRequestFrame` | FAIL (4 rows: `text/pl�`, `text/plé` for `\xc3\xa9`, `\xff` → `�`) |
| G2 | 2 | bound applied to the converted string's UTF-8 length | `TestRequestFrame` | FAIL (`content type of 1024 bytes over 1024` for 1024 × `\xff`) |
| S3 | 3 | binding loop skipped | `test_route_bindings_are_pinned` | FAILED (failures=11, every edit) |
| S4 | 3 | top-level requirement dropped | same | FAILED (`only binding nested`) |
| S5 | 3 | source-module check dropped | same | FAILED (`re-pointed`) |
| S6 | 3 | `global`/`nonlocal` not counted | same | FAILED (`global in a function`) |
| S7 | 3 | star import not counted | same | FAILED (`star import`) |
| S8 | 3 | store targets not counted | same | FAILED (`rebound`, `helper rebound`) |
| S10 | 3 | a `def`-bound name accepts any single binding | same | FAILED (`helper imported`) |

Not mutation-checked separately: the alias `asname is None` condition (an `X as X` self-alias is harmless), and the
except/match-name branches of `bindings` (no current or test edit uses them). The Go fake worker's `output_encoding`
case is a test double only: Go's handling of boundary codes is generic and is already pinned by `TestOutcomes`.

### Remaining

- The query and validate pools running in the lab keep the old `canonical_query.py`/`canonical_validate.py` until
  their next restart. No container was restarted.
- Not probed: whether production stores a surrogate in `name`, `description` or `parser_config` (that needs a write),
  and whether production's Hypercorn/h11 admits header bytes ≥ 0x80 end to end. Both stay SUSPECTED, as the review
  states.
- F-e: copy the new "Lab deviations" bullet (lone surrogates) along with the non-finite one.
- Not reviewed again by gpt-6.1-sol after this round.

## Fix round 3 (review_round2_fixes.md)

B1 fixed in the working tree (no commit, push or stash; no container restarted). Before editing the live-mounted
`vision_sidecar/`, the lab had no running ingestion task (`ingestion_task`: COMPLETED 15, FAILED 8, STOPPED 2; the
root password read from `MYSQL_ROOT_PASSWORD_FILE`, the container sets no `MYSQL_ROOT_PASSWORD`).

- `canonical_validate.py` `bindings()`: an import counts once per alias that binds the name (`found.extend(node for
  alias in node.names if …)`), so `from api.utils.validation_utils import UpdateDatasetReq, CreateDatasetReq as
  UpdateDatasetReq` is two bindings and `route_drift`. `check_routes` requires exactly one plain (unaliased) alias of
  the name in the accepted `ImportFrom` (`sum(...) == 1`).
- Pin: `test_route_bindings_are_pinned` subtest "aliased in the same import" (the dataset route's `UpdateDatasetReq`
  moved out of the parenthesised import into that line).

| # | mutation (scratch copy mounted read-only over `/sidecar/canonical_validate.py`) | result |
|---|---|---|
| S11 | `bindings()` back to one node per import statement | FAILED (failures=1: `[aliased in the same import]` BoundaryError not raised; log `scratchpad/round3-mut-b1.log`) |
| S12 | `sum(...) == 1` back to `any(...)` | passes (equivalent mutant: with per-alias counting and `len(found) == 1`, the accepted statement has exactly one matching alias, so the two conditions agree; kept as the stated requirement) |

Verification: sidecar `test_canonical_validate` in the lab image (`--network none`, `--volumes-from
ragflow-go-app-ingestor-1`): Ran 33, OK (log `scratchpad/round3-sidecar.log`). The validate pool running in the lab
keeps the old `canonical_validate.py` until its next restart.
