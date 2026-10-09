# Validate mode wire contract (`fork-validate.v1`)

The fork's own request validators for its settings routes in a long-lived worker (Gate F slice F-b,
`docs/develop/audits/go_fork_settings_20261008/gate_f_plan_v2*.md` §F1). Go owns the route shell of
`POST /api/v1/datasets`, `PUT /api/v1/datasets/<dataset_id>` and `PATCH /api/v1/datasets/<dataset_id>/documents/<document_id>`
on fork datasets (authentication, ownership, codes, order, storage); the worker decodes the raw body as the fork
does, runs the fork's request model and answers its message or the validated dump. It reads no store and writes
nothing.

## Process

- Start: `/lab-python/bin/python -B /sidecar/canonical_validate.py`, cwd `/sidecar`, clean environment, the same
  read-only mounts as the other modes. One request at a time per worker. Go side: `internal/forksettings/validate`
  on the worker pool of `internal/forkquery/worker` (contract `validate.Contract`).
- Isolation: `canonical_bootstrap.isolate("validate")`: the audit hook, cleared environment, `RLIMIT_CORE` 0,
  `RLIMIT_FSIZE` as the other modes, `oom_score_adj` 1000, no process-lifetime alarm and no `RLIMIT_CPU` (long-lived,
  like query mode). No endpoint is admitted (every socket is denied) and no file beyond the shared allow list is
  readable (not the rerank key).
- Imports: `lab_imports.activate` (the manifest check), then `api.utils.validation_utils` standalone (stdlib,
  `pydantic`, `quart`, `werkzeug`, `api.constants`, `api.db`, `api.utils.pagination_utils`, `common.constants`).
  Three route helpers run as the fork's own source, cut by `ast` from the manifest-verified files:
  `get_request_json` and `_coerce_request_data` (`api/utils/api_utils.py`) and `_normalize_legacy_raptor_config`
  (`api/apps/restful_apis/document_api.py`; its digest equals the F-a golden's `header.extracted` entry).
  The route functions the worker stands for are pinned whole (`ROUTE_FUNCTIONS`: `create` and `update` in
  `dataset_api.py`, `update_document` in `document_api.py`), so a statement inserted anywhere in them, including
  between the statements the worker runs, is drift; the mirrored null-name refusal text must occur in the pinned
  PATCH route. The names the routes and helpers resolve at call time and the worker hard-wires (`ROUTE_BINDINGS`:
  `CreateDatasetReq`, `UpdateDatasetReq`, `validate_and_parse_json_request` in `dataset_api.py`; `UpdateDocumentReq`,
  `get_request_json`, `_normalize_legacy_raptor_config` in `document_api.py`; `request`, `get_request_json`,
  `_coerce_request_data` in `api_utils.py`) must each have exactly one binding anywhere in their module: a top-level
  `from api.utils.validation_utils | api.utils.api_utils | quart import <name>` without alias, or the module's own
  top-level `def`; any other binding (an alias, an assignment, a nested import, a `global`, a star import) is
  `route_drift`. A drifted helper, route or binding stops the worker at start-up (`extract_drift`, `route_drift`); a
  re-vendor that changes one is a reviewed event that re-pins it. Not pinned: the route decorators' implementations
  (`login_required`, `add_tenant_id_to_kwargs`, `manager.route`), whose work (authentication, tenant) is Go's route
  shell, and dynamic rebinding (`globals()`, `setattr` on the module), which the manifest check of the vendored files
  leaves to the re-vendor review.
- Digest rule (helpers and routes): SHA-256 of the dedented source of the top-level definition from its first
  decorator (the `def` line when it has none) to its last line, as `ast` locates it. Decorators are inside the
  digest, so a re-vendor that decorates a pinned helper is drift instead of the worker running the undecorated
  function. No pinned helper has a decorator today, so their digests equal the F-a golden's rule (which starts at the
  `def` line); the F-a generator should adopt the same start before a decorated helper is ever pinned there.
- Versions (plan F25): `pydantic` 2.12.5, `pydantic_core` 2.41.5, `quart` 0.20.0 and `werkzeug` 3.1.8 are the
  versions of production's API process (`ragflow_test`, `api/ragflow_server.py` under
  `VIRTUAL_ENV=/ragflow-src/.venv`, read-only probe 2026-10-09; `/ragflow/.venv` in the same container has
  werkzeug 3.1.7 but is not the server's interpreter). werkzeug supplies `BadRequest`, `RequestEntityTooLarge`,
  `parse_options_header` and the form parsers on the answer path. Any other version is a start-up failure
  (`dependency_versions`).
- Budgets are the parent's (start-up budget, request deadline, resident size bound), as in QUERY.md. Measured in the
  lab image: ready after about 4 s, about 65 MiB RSS.
- stdout carries frames only; fork logs go to `/dev/null`. stderr carries one line at `ready`
  (`canonical-validate: ready import_seconds=… rss_mib=… max_rss_mib=…`) and, on exit 1,
  `canonical-validate: <code>`. EOF on stdin ends the worker with exit 0.

## Frames

QUERY.md's frames: a 4-byte big-endian length and UTF-8 JSON (one object); request frames at most 16 MiB, result
frames at most 64 MiB. The worker refuses a frame it reads (start, validate) with duplicate keys, `NaN`/`Infinity`
or depth over 64. Result frames are bounded by size only: neither the worker's `encode_frame` nor the Go pool
checks their depth, because a fork body may legitimately nest (`connectors`, `parser_config.ext`, keys the PATCH
model ignores) and the answer echoes it. A result frame never carries `NaN`/`Infinity` (`output_nonfinite`, below)
or a lone surrogate, which has no UTF-8 form (`output_encoding`, below).

### start (parent → worker, once)

`{"type": "start"}` exactly; anything else is `fatal`.

### ready (worker → parent, once)

`{"type": "ready", "protocol": "fork-validate.v1", "import_seconds": …, "rss_bytes": …, "max_rss_bytes": …,
"provenance": {"fork_commit": …, "manifest_sha256": …, "versions": {"pydantic": …, "pydantic_core": …, "quart": …,
"werkzeug": …}, "extracted": {"<helper>": "<sha256>", …}}, "executed": []}`

### validate (parent → worker)

```json
{"type": "validate", "request_id": "v-1", "kind": "dataset_create | dataset_update | document_update",
 "content_type": "<the Latin-1 decoding of the raw Content-Type header bytes> | null", "body": "<base64 of the raw body bytes>",
 "path": {"dataset_id": "<path segment>"} | {}}
```

- `body`: the request body exactly as received (at most 12 570 624 bytes decoded, a lab deviation below). It is
  decoded in Python as the fork's route does, so strict typing sees `8.0` as a float (plan F9), duplicate keys keep
  the last value and `NaN` is admitted by the decoder.
- `content_type`: the header (null when absent) as the Latin-1 decoding of its raw bytes, one character
  (U+0000–U+00FF) per byte, as the fork's Quart decodes header bytes (`quart/asgi.py:78`, `value.decode("latin1")`)
  and as the fork's message echoes it (`… got {request.content_type}`). At most 1024 characters, which are the
  1024 raw bytes Go bounds before it converts them byte by byte (`validate.Validate`); a character above U+00FF is
  refused (`content_type`). The worker builds a real `quart` Request from it and the body with the fork app's
  request limits: `MAX_CONTENT_LENGTH` 1 000 000 000
  (`api/apps/__init__.py:88` reads it from the environment, default 1 GiB; production's API process runs with
  `MAX_CONTENT_LENGTH=1000000000`) and Quart's defaults `MAX_FORM_PARTS` 1000 and `MAX_FORM_MEMORY_SIZE` 500 000
  (the fork sets neither). A PATCH form body over them gets the fork's `RequestEntityTooLarge` (413) as an
  `error` answer, before any model message.
- `path`: `dataset_update` carries the path's `dataset_id` (at most 512 characters, Go: bytes; injected into `UpdateDatasetReq` over any body value
  and stripped from the dump, as the route's `extras` do, F8); the other kinds carry `{}` (the document PATCH model
  reads no path id).

Per kind the worker runs:

| kind | the fork's code | dump |
|---|---|---|
| `dataset_create` | `validate_and_parse_json_request(request, CreateDatasetReq)` (dataset_api.py:148) | `by_alias`, `exclude_unset=False`: every default filled |
| `dataset_update` | `validate_and_parse_json_request(request, UpdateDatasetReq, extras={"dataset_id": …}, exclude_unset=True)` (dataset_api.py:301-302) | `by_alias`, `exclude_unset=True`; the model validators run on the partial request (F-SET-3) |
| `document_update` | `get_request_json()` (`_coerce_request_data`), `_normalize_legacy_raptor_config(req)`, the null-name refusal, `UpdateDocumentReq(**req)` (document_api.py:274-297) | the raw body after the normaliser (the route stores and reads it), plus the model's attributes the route reads |

Top-level `ext` on the dataset kinds (lab rule for F-SET-8, plan v2.2/v2.3), after the fork's validation succeeded
(a body the fork refuses always gets the fork's message first):

- Each `ext` key must be a field of the kind's request model other than `ext`, `dataset_id`, `chunk_method`,
  `embedding_model` and `auto_metadata_config`; the first key that is not is refused (`reason`: `unknown_field`
  for a name the model does not define, such as `tenant_id`, `parser_id`, `embd_id`; `reserved_field` for the five
  named fields).
- The admitted keys are validated by building the model a second time from the body with the `ext` keys overlaid
  (`ext` wins) plus the path id on an update, with the kind's `exclude_unset`; only the `ext` keys are taken from
  that dump (by alias). A refusal there is a message with stage `ext`.
- The answer's `dump` never carries `ext`; the validated values travel in `ext`. Go applies them after its
  `auto_metadata_config` mapping, where the fork merges the raw `ext` (`dataset_api_service.py:326-348, 585-607`),
  so an `ext` value wins over the body's.

### result (worker → parent, one per validate)

Every result frame carries `type: "result"`, `request_id`, `kind` (the request's kind; `null` only on a boundary
answer to a frame whose fields failed validation) and `ok`, plus exactly one of:

| outcome | fields | Go |
|---|---|---|
| dataset success | `ok: true`, `dump` (object), `ext` (object, `{}` when none) | continue the route with the dump |
| document success | `ok: true`, `body` (object), `model` `{name, chunk_method, pipeline_id, enabled, chunk_count, token_count, progress, meta_fields, parser_config_reset_keys, parser_config: null \| {ext}}` | continue the route; `parser_config` null = the body set none |
| fork message | `ok: false`, `stage`, `message` (the fork's text) | `request` (dataset kinds): code 101 before any store read; `name` (document): 102 before the ownership checks; `model` (document): 102 after them; `ext`: the lab rule's validation message |
| ext refusal | `ok: false`, `stage: "ext"`, `refused_key`, `reason` (`unknown_field` \| `reserved_field`) | a named lab refusal |
| exception | `ok: false`, `error: {type, repr, str, code}` (QUERY.md's shape) | an exception the route does not catch: the fork's app handler maps it (`server_error_response`: code 100 with `repr`, the 401 and `not_found` rules). Examples: an undecodable body (`UnicodeDecodeError`), a body nested past the decoder's limit (`RecursionError`), a malformed or non-object PATCH body (`BadRequest`, `AttributeError`, `TypeError`), a PATCH form body over the form limits (`RequestEntityTooLarge`, code 413) |
| lab boundary | `ok: false`, `boundary: "<code>"` | never a fork answer: the request fails by name. `output_nonfinite` (a `NaN`/`Infinity` the decoder admitted reached the answer: "Lab deviations"), `output_encoding` (a lone surrogate the decoder admitted reached the answer or an echoed message: "Lab deviations"), or a request-frame code (`envelope_fields`, `kind`, `content_type`, `body`, `path`) |

Numbers keep Python's JSON spelling (`8.0` stays a float, large integers stay exact): decode with
`json.Decoder.UseNumber`. A frame that is not a `validate` with a valid `request_id`, a malformed frame or a
start-up failure is answered with `{"type": "fatal", "code": "<code>"}` and exit 1. No request content ends the
worker.

Go (`validate.CheckAnswer`, run by the pool on every result frame) checks each outcome's exact key set and each
value's JSON type: `ok` a boolean; `stage`, `message`, `refused_key`, `reason`, `boundary` and the error's `type`,
`repr`, `str` strings; the error's `code` null, a number, a string or a boolean; `dump`, `ext`, `body` objects; the
model's `name`, `chunk_method`, `pipeline_id` string or null, `enabled`, `chunk_count`, `token_count`, `progress`
number or null, `meta_fields` object or null, `parser_config_reset_keys` an array of strings or null,
`parser_config` null or `{ext: object}`. A frame it rejects ends the worker.

Known exception: an answer whose `kind` differs from the request's is an `ErrProtocol` for the caller but does not
end the worker, because the pool's check sees the answer, not the request. An honest worker cannot emit it (the
answer's `kind` is the request frame's own, validated against the three kinds); closing it needs a pool API that
passes the request to the check (`internal/forkquery/worker`, outside this slice).

## Lab deviations

- Body bound: the fork admits bodies up to its `MAX_CONTENT_LENGTH` (1 000 000 000 in production); the lab admits
  12 570 624 bytes (`validate.MaxBody` = `(worker.MaxRequestFrame - 16 KiB) / 4 * 3`: the body's base64 plus a
  16 KiB envelope reserve, which covers the fixed keys and the content type and path id at their bounds under
  JSON's widest escape, fills the 16 MiB request frame). The settings fields are capped by the fork's own models
  at 65 535 characters (`parser_config` as JSON, names, descriptions); only `connectors`, `ext`, `meta_fields` and
  keys the models ignore are unbounded there. The Go client refuses a larger body, a content type over 1024 bytes
  or a path id over 512 bytes with `validate.ErrRequest` before the pool; the route (F-e) must read at most
  `MaxBody + 1` bytes and refuse a larger body by name.
- Non-finite numbers: the fork's decoder admits `NaN`, `Infinity` and `-Infinity` and production stores them; a
  result frame cannot carry them, so the worker answers `boundary: output_nonfinite` whenever one reaches the
  answer: anywhere in a document PATCH body (the answer echoes the whole body, so this includes keys the fork
  ignores, such as `{"x": NaN, "name": "a.pdf"}`, which the fork accepts) and anywhere in a dataset dump or `ext`.
  A value the model refuses is answered with the fork's message instead (`… Value: <nan>`). Keys the model ignores
  are not dropped to narrow this: the PATCH route reads some of them from the raw body (`"parser_id" in req`).
- Lone surrogates: the fork's decoder admits a `\ud800`-style escape that pairs with nothing; UTF-8 has no form for
  it, so a result frame cannot carry it (and `ensure_ascii` would not help: Go's decoder turns the escape into
  U+FFFD). The worker answers `boundary: output_encoding` whenever one reaches the answer: anywhere in a document
  PATCH body (including keys the fork ignores, such as `{"x": "\ud800", "name": "a.pdf"}`, which the fork accepts),
  anywhere in a dataset dump or `ext` (a `name` or `description` the model admits), and in a fork message that
  echoes the value (`{"name": "x", "language": "\ud800…"}` over 32 characters, where the fork answers its
  `request` message). Query mode answers the same code (QUERY.md).

## Tests

`test_canonical_validate.py`: frames and bounds, the extraction digests, decorated-helper, route-function and
route-binding drift anywhere; in the lab runtime a worker process: the fork's literal messages (strict types, partial update, path id,
decoding, form limits), the lab `ext` rule, the document body and model, the F-a golden's `validated` flags (every
validated case `ok` except the three the `ext` rule refuses) and normaliser cases, versions, protocol errors and
the isolation of validate mode. Go: `internal/forksettings/validate` (a fake worker from the
test binary; an `integration` test against the real worker in the lab runtime).
