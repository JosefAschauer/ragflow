# Fork canonical computation v2

Status: implementation gate approved October 2, 2026; not an exposed product API.

INTENT: the lab compares two different canonical parsers; the approved task requires the copied fork to compute canonical chunks; the RFC now assigns computation to Python and all durable writes and authorization to Go.

## Frozen initial transport

One JSON request and one JSON result over stdin/stdout per subprocess. JSON field names below are the transport envelope, never replacements for canonical chunk field names. No server route, credentials, Docker socket or production source mount is implied. The parent supplies executable/arguments as trusted configuration, never from request data. Logs must not pollute stdout or leak input/credentials. Failures return nonzero without a success envelope. Input/output/resource limits are explicit fail-closed limits, never truncation.

Request required fields:

- `schema`: exact `fork-canonical.v2` (v1 removed 2026-10-03).
- `request_id`: nonempty bounded identifier.
- `scope`: `tenant_id`, `kb_id`, `doc_id`, `generation` (nonempty strings).
- `profile`: exact `fork-python-v1`; persisted parser selection, not a chat toggle.
- `source`: `name` (plain filename), `sha256`, `bytes_b64` (original binary).
- `task`: original fork task/settings object; its document, tenant, dataset and name must agree with the envelope. Keep original parser configuration, not a reduced vision-only settings projection. Any unsupported dependency/model capability must fail explicitly.

Result required fields:

- Same `schema`, `request_id`, `scope`, `profile`.
- `source_sha256`: original source digest.
- `provenance`: `fork_commit`, `manifest_sha256` identifying the actually verified vendored source.
- `chunks`: original complete fork-produced JSON objects, requiring original `id`, `doc_id`, `kb_id` and string `content_with_weight` (including empty strings), preserving all present fields, absence, IDs, numeric values, content bytes, geometry, source blocks and display companions. Do not use JSON float64 conversion in Go; use raw JSON/number-preserving decoding. Fork-produced wall-clock fields remain data, not evidence of repeat-run nondeterminism in canonical IDs.
- `objects`: original object intents, each with `bucket`, `key`, `bytes_b64`, `sha256`, `size`. Preserve original canonical/display keys and actual encoded bytes. No synthetic backing objects. Object duplicates may be identical, never conflicting. Every returned image reference must resolve against returned objects or an explicitly authorized read snapshot; initial fresh-document mode has no pre-existing snapshot.

Optional result field:

- `executed`: present when the processor ran external programs; an array of `{program, count}` with distinct nonempty programs and positive counts. Audit data, never an instruction to Go.
- `document_metadata`: present only when the fork wrote document metadata during chunking (the PDF outline write in `chunk_builder.extract_outline`). A JSON object holding the fork's delta (`update_metadata_to({"outline": [...]}, {})`). Go keeps its raw JSON and applies it through the upstream metadata merge under the Kvrocks lock; it is never interpreted at this boundary. `null` and non-object values reject.

Computation path: the fork worker's default `TE_RUN_MODE` "0" refactored `ChunkService(TaskContext).build_chunks`, which applies the dataset Element-grouping config before parsing. Chunks carrying `mom` or `mom_with_weight` (a non-empty effective `children_delimiter`) reject on both sides; their parent rows are not ported.

Go validates the complete result against independently trusted request scope and expected provenance before making it available to a mutation applier. Unknown envelope fields/schema, duplicate JSON keys, duplicate/conflicting IDs or objects, foreign scope, missing image objects, malformed/nonfinite numbers, invalid hashes/base64/lengths and cancellation fail closed. Geometry/image/source-block fields are conditional; never require them on every text chunk or synthesize them from neighboring data. A digest is integrity, not authentication. The process boundary and trusted coordinator own authorization; this initial contract does not claim a complete authentication system.

Python may compute and capture object puts in memory; it must not contact SQL, Qdrant, Redis, object storage or external model endpoints. Since 2026-10-03 (operator decision) process creation is allowed and recorded rather than denied: the fork's own tools (Tesseract under Docling, native capability probes) run unchanged. The audit-hook denials govern the Python process only; children are bounded by the container (network none, read-only root/sources/resources, no capabilities, PID limit; writable tmpfs `/tmp`, plus the trial directory in the Go-caller acceptance runner). The optional `executed` inventory lists programs the Python process starts directly, as named in their arguments. No production/test fake parser or imported unit-test bootstrap may be used to claim a deployed processor. If direct source imports need unavailable optional dependencies, fail honestly and isolate the missing prerequisite; do not replace an algorithm with a stub. Single-job subprocess execution prevents global adapter state leaking between concurrent jobs. Vendored algorithms and lockfiles remain byte-identical.

Ownership and image-reference checks apply to known top-level task/chunk fields, not arbitrary metadata keys that happen to share their names. Preserve nested open dictionaries unchanged. Resolve an image name against complete authorized `(bucket, key)` identities, never split on the first hyphen; reject ambiguous concatenations. Actual authorization still belongs to the trusted coordinator.

Process creation is recorded, not denied (see above); the former import-phase `PermissionError` denial and eager threadpoolctl initialization are removed.

## Acceptance checklist

- [x] Real copied-fork parser entrypoint with deny-by-default side-effect adapters; initial DeepDOC PDF path observed, not all parser modes.
- [x] Go request/result validation and bounded cancellable subprocess caller, independently race-tested offline; actual parser round-trip gate remains separate.
- [x] Actual mixed-PDF Go→Python round trip, 41.61s: original canonical fields and actual encoded image bytes match the recorded fork fixture; natural creation timestamps remain present and differ between runs. No test bootstrap or diagnostic observer in the accepted run.
- [x] Negative scope/provenance/schema/object/cancellation tests, including required content, hyphenated image identities and open metadata preservation.
- [x] Independent Astra reviews and main-agent verification, with failures and evidence retained in the [dated audit](../docs/develop/audits/go_canonical_transport_2026-10-02.md).
- [x] 2026-10-03 v2: the Oct 2 run used the original `task_executor.build_chunks`, not the live worker's default refactored path. The sidecar now runs `ChunkService.build_chunks`; the retained fixture reproduces Oct 2 canonical fields and object bytes exactly (timestamps aside). Entry-path pin L9 (grouping clears the delimiter; without grouping `delimiter_child`) passes and fails when the old entry is restored. See the [Oct 3 audit](../docs/develop/audits/go_applier_2026-10-03.md).
- [x] Outline → `document_metadata` through a real Docling parse (lab weights byte-identical to production's cached revisions): three-entry outline delta, 6 atomic chunks, through the actual Go caller (L10 pin).

Following gates remain required: durable single-writer application, real persistence/readback, document lifecycle and restart fencing, all parser modes and structural child/GROUP corpus, models/fusion/grounding/citations, full settings/frontend/rf-chat parity, dependency/resource reconstruction and production migration approval. A passing initial transport test does not close these gates.
