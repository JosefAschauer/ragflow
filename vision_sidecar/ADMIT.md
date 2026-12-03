# Admit mode wire contract (`fork-admit.v1`)

The fork's admission predicates for a re-parse with delete, decided before anything is purged (plan-before-purge,
`docs/develop/audits/go_query_seam_20261008/plan_before_purge_plan_v2.md` §2.2, amended by `…_v2_1.md` A2/A5 and
`…_v2_2.md` #8). Per document the worker answers the functions plan mode calls (`canonical_plan.py` `admission()` and
`figure_verdict()`, `canonical_index.py` `toc_requested()`), on the same `doc`, `kb_parser_config` and `chunking_config` records Go builds
for plan mode, checked by the same functions as plan mode's reader. It reads no source and no store, does not call
`queue_tasks`, and writes nothing. Go adds its own checks (custom pipeline, models, the source object's size) and
decides; the run's own plan stays authoritative for the run.

## Process

- Start: `/lab-python/bin/python -B /sidecar/canonical_admit.py`, cwd `/sidecar`, clean environment, the same
  read-only mounts as the other modes (`/sidecar`, `/lab-python`, `/lab-assets`, `/lab-hf`). One request at a time per
  worker. Go side: `internal/visioncanonical` (`AdmitContract`, `NewAdmitPool`, `CallAdmit`, `CheckAdmitResult`) on
  the worker pool of `internal/forkquery/worker`.
- Isolation: `canonical_bootstrap.isolate("admit")`: `admit` is in `LONG_LIVED_MODES` (no process-lifetime alarm, no
  `RLIMIT_CPU`; the input deadline the start frame was read under is cancelled), the audit hook, cleared environment,
  `RLIMIT_CORE` 0, `RLIMIT_FSIZE` as the other modes, `oom_score_adj` 1000. No endpoint is admitted (every socket is
  denied) and no file beyond the shared allow list is readable.
- Imports: `load_plan_modules()` (plan mode's: the ORM denial — `peewee.Database.connect` and `execute_sql` — before
  any fork import, `lab_imports.activate` with the manifest check, the `PLAN_MODULES` with their origin checks). No
  `PlanRecorder` is installed: there is no `queue_tasks` call, so `SourceStorage`, `DeniedDocStore` and the task
  adapters stay unreachable. A predicate that reaches a store raises `SideEffectDenied`, which ends the worker
  (`fatal`), never an answer.
- Budgets are the parent's (start-up budget, request deadline, resident size bound), as in QUERY.md. Measured in the
  lab image (`docs/develop/audits/go_query_seam_20261008/measurements.md` M4): ready after about 27 s (the plan
  modules import torch), about 1,475 MiB RSS; a 256-document frame takes about 0.04 s. Sizing from M4:
  `max_rss_bytes` 2,240 MiB, `startup_budget` 81 s, one call's timeout 10 s.
- The ready frame's `max_rss_bytes` is `ru_maxrss`, which a child inherits from its parent's resident size at the
  fork and keeps across the exec (M5: a 63 MiB validator spawned from a 1.4 GiB parent reported 1,476 MiB). Under the
  Go API it can report the API process's size; size the bound from M4, not from this field. The pool's bound reads
  VmRSS, which this does not affect.
- stdout carries frames only; fork logs go to `/dev/null`. stderr carries one line at `ready`
  (`canonical-admit: ready import_seconds=… rss_mib=… max_rss_mib=…`) and, on exit 1, `canonical-admit: <code>`.
  EOF on stdin ends the worker with exit 0.

## Frames

QUERY.md's frames: a 4-byte big-endian length and UTF-8 JSON (one object); request frames at most 16 MiB, result
frames at most 64 MiB. A frame with duplicate keys, `NaN`/`Infinity` or depth over 64 is refused (`fatal`).

### start (parent → worker, once)

`{"type": "start"}` exactly; anything else is `fatal`.

### ready (worker → parent, once)

`{"type": "ready", "protocol": "fork-admit.v1", "import_seconds": …, "rss_bytes": …, "max_rss_bytes": …,
"provenance": {"fork_commit": …, "manifest_sha256": …}, "executed": [{"program": …, "count": …}, …]}`

### admit (parent → worker)

```json
{"type": "admit", "request_id": "a-1", "profile": "fork-python-v1",
 "documents": [{"scope": {"tenant_id": "…", "kb_id": "…", "doc_id": "…"},
                "doc": {"id", "kb_id", "name", "type", "parser_id", "parser_config", "size", "location"},
                "kb_parser_config": {…},
                "chunking_config": {"id", "kb_id", "parser_id", "parser_config", "size", "content_hash", "language",
                                    "embd_id", "tenant_id", "img2txt_id", "asr_id", "llm_id"}}]}
```

- `documents`: 1 to `MAX_ADMIT_DOCUMENTS` (256) entries, all of one `tenant_id` and `kb_id` (one dataset per frame;
  the Go caller splits a larger batch), `doc_id` unique. No `source` key anywhere: the source is not sent.
- `doc`, `kb_parser_config`, `chunking_config`: exactly plan mode's records (`fork-plan.v1`, CANONICAL.md), built by
  the same Go builder.

### Checks: the frame (fatal) and each document (answered)

Frame-level protocol errors, which only a Go caller defect can produce, are answered `{"type": "fatal", "code"}`
(a fixed code, never exception text) and the worker exits 1; the pool replaces it:

| code | cause |
|---|---|
| `frame_type` | not an `admit` frame |
| `envelope_fields` | unknown or missing frame keys (a `source` key included), a document entry that is not an object with exactly `scope`, `doc`, `kb_parser_config`, `chunking_config` (a `source` key included), a `scope` that is not exactly `tenant_id`, `kb_id`, `doc_id` |
| `identifier` | a `request_id` or scope value outside `[A-Za-z0-9_.:-]{1,128}` |
| `schema_profile` | `profile` is not `fork-python-v1` |
| `documents` | `documents` is not a list of 1-256 entries |
| `mixed_dataset` | entries of more than one `tenant_id`/`kb_id` |
| `duplicate_document` | a repeated `doc_id` |

Each document's records are checked by plan mode's own functions: `canonical_plan.check_doc` (the `DOC_FIELDS` set,
`doc_scope`, `doc_type`, `doc_parser`, `doc_config`, `doc_location`, `kb_config`), `canonical.check_source_name` on
`doc.name` (1-255 UTF-8 bytes, not `.`/`..`, no `/`, `\`, NUL or control character: `source_name`) and
`canonical_plan.check_chunking` (`CHUNKING_FIELDS`, `chunking_scope`, `chunking_document`, `chunking_config`). Plan
mode's `doc_source` (name and size equal the source) has no source here: the name gets the source-name rule and Go
checks the size against the stored object. A violation is answered for that document as `invalid: "<code>"`, and the
other documents get their verdicts: the name and the configs are user data (a rename through
`PUT /api/v1/documents/:id` validates nothing), so a violation is a property of the document, like a refusal. An
exception the fork's predicates raise for one document is answered `invalid: "admission_error"` (no text);
`SideEffectDenied` is not an exception of that kind and ends the worker.

### result (worker → parent, one per admit)

```json
{"type": "result", "request_id": "a-1",
 "verdicts": [{"doc_id": "…", "invalid": null, "refused": ["raptor"], "vision": true,
               "vision_settings": {"vision_quantization": "none", "vision_sparse_mode": "off",
                                   "vision_sparse_model_id": "", "vision_retrieval_id": "m@i@p"},
               "toc": false, "figure_description": true, "llm_extras": true,
               "chat_llm_id": "chat@default@OpenAI-API-Compatible"}]}
```

- One verdict per requested document, in request order, each with exactly `doc_id`, `invalid`, `refused`, `vision`,
  `vision_settings`, `toc`, `figure_description`, `llm_extras`, `chat_llm_id`.
- `invalid` null: the document was judged. `refused` is `admission()`'s list (unique labels, in its fixed order);
  `vision_settings` is null or exactly the four `VISION_SETTING_KEYS` with string values, and `vision` is true exactly
  when it is non-null, as in plan mode (`serialize_plan_result`). `refused` may be non-empty beside non-null settings:
  `admission()` keeps the vision stage's settings when another stage refuses. `toc` is `toc_requested(doc)`.
  `figure_description` is `figure_verdict()` (`canonical.describes_figures` on the records: not an EPUB, layout
  `DeepDOC` by default, a truthy `chunking_config.img2txt_id`, never stripped): the fork asks for the tenant's VISION
  default on this document, and Go resolves the tenant's image model for it before any purge (P-PARSERS T1). It is
  meaningful only for an admitted document. `llm_extras` and `chat_llm_id` are plan mode's (P-PARSERS T2,
  `extras_verdict`): whether the document runs a chat extra, and its effective chat id as a string of at most 512
  characters (`""` otherwise); Go resolves that model before any purge.
- `invalid` a code: the document was not judged: `refused` `[]`, `vision` false, `vision_settings` null, `toc` false,
  `figure_description` false, `llm_extras` false, `chat_llm_id` `""`.
- The worker checks each verdict's shape before it answers (`admit_result`, fatal: a worker defect).

Go (`visioncanonical.CheckAdmitAnswer`, run by the pool on every result frame) checks the frame's exact keys and each
verdict's exact keys and types: `doc_id` an identifier; `invalid` null or `[a-z_]{1,64}`, with the not-judged shape;
`refused` unique labels; `vision` ⇔ non-null `vision_settings`, which are exactly the four keys and pass plan mode's
`validVisionSettings`; `toc`, `figure_description` and `llm_extras` booleans, `chat_llm_id` a string of at most 512
characters, none true or non-empty beside an `invalid` code. A frame it rejects ends the worker. `CheckAdmitResult` then checks the answer
against the request: one verdict per requested `doc_id`, the same ids in the same order. Go reads `vision_settings`
only for an admitted document (`invalid` null and `refused` empty).

Known exception (as VALIDATE.md's): an answer whose verdict ids differ from the request's is an `ErrProtocol` for the
caller but does not end the worker, because the pool's check sees the answer, not the request. An honest worker cannot
emit it (each verdict's `doc_id` is its entry's own, in order).

## Tests

`test_canonical_admit.py`: the frame reader's fatal set, the shared record and name checks against
`read_plan_request` (same codes), per-document `invalid` answers, the verdict self-check anywhere; in the lab runtime
a worker process: the ready frame, verdicts equal to `plan()`'s over the predicate corpus in one frame (refusals,
vision admitted and refused, `raptor` beside vision settings, `visual_graph_enabled` admitted, TOC, figure
description) and the cases of `testdata/figure_verdict_cases.json` (written by `harness/gen_figure_verdict.py`, read by
Go's `admit_test.go` too), invalid names answered
with the worker serving on, a fork exception as `admission_error`, a store read as `fatal`, a protocol error, and the
isolation of admit mode. Go: `internal/visioncanonical` (`admit_test.go`; `admit_integration_test.go` against the
real worker in the lab runtime).
