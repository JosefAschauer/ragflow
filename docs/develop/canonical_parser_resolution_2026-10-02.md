# Canonical parser resolution evidence — 2026-10-02

Status: attribution in progress; no parser ownership change approved or applied.
Scope: capture harness and this document only. Vendored fork `3ce39fb67` remains untouched.

## Early causal findings for the advisor

1. **Different identity contracts, independently of whitespace.** Go `internal/common/format.go:199-200` hashes only `text + docID`; fork `vision_sidecar/vendor/rag/utils/chunk_identity.py:23-44` includes integer geometry and an ordinal. Fork `rag/svr/task_executor.py:1743,1797-1799` calls that helper with `from_page:index`. Matching whitespace alone cannot establish identity parity. Do not map observed IDs or change the global Go helper without reviewing API/manual chunk identities and crop object keys.
2. **Leading newline is source-owned chunk construction.** Fork `rag/nlp/__init__.py:2072-2132` prefixes every paragraph with `\n`, including the single short PDF paragraph, before tokenization. Go `internal/ingestion/component/chunker/general.go:899-936,1103-1130` clones the first text unit and joins later units with a newline; it does not add that first prefix. Fork `rag/app/naive.py:1544-1567` invokes the former path and attaches original source blocks. This is not an observed serialization defect.
3. **Text images are conditional but supported by both implementations.** Fork `rag/nlp/__init__.py:948-968` crops positioned PDF text and removes inline tags; executor `rag/svr/task_executor.py:1771-1775` materializes that crop into storage. Go `internal/ingestion/component/chunker/general.go:259-266` opens the PDF and calls `cropImageChunks`; `pdfcrop_cgo.go:98-127,252-261` includes positioned text. Go's missing preview needs capture of engine availability, positions, crop result and upload behavior; it does not by itself prove incapability.
4. **The original comparison did not match settings.** The checked-in general DSL has 512 tokens and eight delimiters; Trial B explicitly selected 128 and `\n`. This is source evidence of configured differences, not a recovered resolved snapshot of the historical Go run. Neither matching `DeepDOC` labels nor equal page pixels establishes parser equivalence.
5. **An omitted field matters beyond the originally listed differences.** Trial B contains `source_blocks_json`; A does not. The fork attaches those blocks before tokenization (`rag/app/naive.py:1545-1565`), and the seam RFC requires them for conditional structural child computation. A page-only result cannot cover GROUP/structural ownership fidelity.

## Work checklist

- [x] Trace explicit source owners for content, identity and image construction.
- [x] Implement immutable intermediate fork output/settings observation without modifying vendor (container execution pending).
- [x] Add bounded exact field comparison and offline diagnostic tests.
- [x] Prepare capture instructions for the main agent and record verification.
- [ ] Main: execute enhanced isolated trial, fresh Go capture and architecture decision.

INTENT: the capture records final proposed rows without enough intermediate attribution; the task expects comparable resolved settings and raw parser/chunk construction evidence; rfc_go_vision_seam.md requires preserving canonical fields without normalization before deciding parser ownership.

## Architecture decision remains open

The current evidence proves source contract divergence, not universal Go parser incapability. Preserving the full fork requires its position/ordinal identity and structural metadata semantics, plus genuine parser pixels/geometry. A fork canonical-parser stage is a concrete candidate, but enabling it transfers ownership and therefore requires the advisor's explicit decision. No canonical stage, production code, runtime mount or deployment changed in this worker.

## Further attribution and limits

Both final position converters truncate coordinates: Go `internal/ingestion/task/indexdoc/position.go:38-44` uses `int`, and fork `rag/nlp/__init__.py:1644-1658` does likewise. Both inline tag formatters retain one decimal place: Go `internal/deepdoc/parser/pdf/util/position.go:107-110`, fork `deepdoc/parser/pdf_parser.py:1526-1539`. Therefore the observed 52 versus 51 is **not yet attributed to a final rounding bug**. Capture the fork's raw `_line_tag` box input and output, and Go's emitted parser position before construction, then inspect their native/OCR extraction owners. Equal page vision pixels are not evidence of equal OCR boxes or canonical text preview pixels.

The exact offline comparator reports ten differences in Trial B: `chunk_order_int`, content, both creation time fields, `doc_type_kwd`, ID, image reference, `kb_id`, bottom coordinate and source blocks. They remain visible, including fields whose difference has a known boundary owner. Go intentionally defers `kb_id` to its engine (`indexdoc/process.go:64-68`); do not classify that pre-insert omission as lost persisted data without readback. Creation times also reflect different runs. Neither difference is silently filtered from the report.

The real fork pure identity helper reproduced B's recorded ID using its captured content/positions/document and ordinal `0:0`. Changing only position or ordinal changes that ID. This test imports the complete untouched helper, uses its real xxhash dependency, and performs no fork initialization or model/SQL/network operations. It does not supply a test-side ID map.

## Executable capture changes

`spikes/visioncontract/capture/python_oracle_trial.py` now observes the real fork calls to `Pdf.__call__`, `_line_tag`, inherited `crop`, `naive_merge`, `normalize_source_blocks`, `tokenize_chunks` and `parse_chunk_id`. Wrappers return the original object and restore original/inherited attributes even on failure. `CaptureContext` subclasses the real no-op context and freezes `chunk_config`, `parser_config_after_merge`, `raw_chunks` and `docs_after_prep` at their actual recording hooks. PIL images are described by mode, dimensions and raw-pixel SHA-256; binary inputs by byte count/digest. Unsupported objects are explicitly typed as unrecorded. Lists, nesting, string/binary/image size, call count and final report are bounded; overflow aborts rather than silently truncating evidence. Vendor files are not patched.

`canonical_diagnostics.py` compares every preserved JSON field, with absence, empty value, null, numeric type, ordering and string bytes all significant. Array ordinal alignment is explicitly diagnostic, not identity equivalence; even identical rows cannot set `paired_parser_parity` true. Run the offline comparator with a fresh output path:

```bash
rtk proxy python3 -B spikes/visioncontract/capture/canonical_diagnostics.py \
  docs/develop/audits/vision_copy_20261002/trial-b.json /tmp/canonical-comparison-new.json
```

`prepare_go_capture.py` generates a **test-only Go overlay** in a fresh directory, never editing upstream code. It changes only the opt-in recorder: explicitly supplies English/run identity metadata, selects 128 tokens plus the newline delimiter, records the complete declared DSL and emitted Parser/GeneralChunker outputs before `processOutput`, and retains proposed insertion rows. It checks exact source anchors and records source/overlay digests. Declared settings are explicitly marked `internal_defaults_resolved=false` and `resource_equivalence=false`; this preparation does not pretend to capture internal resolved model/default state.

Main should review the generated source, then generate/run it **inside the existing reviewed Go builder** so overlay absolute paths are valid there. No new mounts or Go runtime changes are required by this worker. Example commands in that builder, using its existing native resources/configuration:

```bash
rtk proxy python3 -B spikes/visioncontract/capture/prepare_go_capture.py --output /tmp/canonical-go-overlay-new
rtk proxy env GOFLAGS=-overlay=/tmp/canonical-go-overlay-new/overlay.json \
  RAGFLOW_VISION_CAPTURE_DIR=/tmp/canonical-go-capture-new \
  RAGFLOW_VISION_CAPTURE_PDF=1 \
  bash build.sh --test ./internal/ingestion/task -run TestVisionSeamCapture -count=1 -v
```

The existing `run-trial-b.sh` launcher requires a fresh output filename; main must review the enhanced harness and execute the same isolated network-none limits using a fresh recorded launch command. First rerun against the historical capture for causal fork instrumentation, then against the new Go capture. Main alone handles Docker/deployments. No container run or Go compile is claimed here.

## Owning patch proposals after matched capture

The clear source divergence is ingestion identity: introduce an ingestion-scoped helper implementing the fork's complete text/document/integer-position/ordinal contract, then use it consistently before crop upload and insertion. Preserve supplied canonical IDs at `indexdoc` (the current path already reuses them). Do **not** change `common.ChunkID` globally; it also owns directly created API chunks. Tests must exercise repeated equal text at distinct positions, children sharing positions with distinct ordinals, identical reruns, and uploaded object-key/index-ID agreement. This is a proposal, not an applied production patch.

Changing just that helper would still leave content, parser geometry and source blocks divergent. Adding a leading newline at the seam, synthesizing blocks from geometry, or remapping IDs would fake parity. If a fork canonical stage is chosen, execute its actual `build_chunks` with immutable settings and intercepted object writes, return original chunks plus actual object bytes as intents, and let Go authorize/apply mutations once. Reusing the observed fork stage avoids rewriting its capability, but the processor/transport/applier and lifecycle must still be implemented and verified after ownership approval.

## Verification and remaining acceptance gates

- Observed: `python3 -B -m unittest discover -s spikes/visioncontract/capture -p 'test_*.py' -v`: **16 passed**, including observer restoration/immutability/limits, exact recorded divergence and real fork identity reproduction.
- Observed: all six capture Python files parse with `ast.parse`; generated overlay passes `gofmt -d` with no diff. Overlay generation/refusal of reuse and unchanged original-file SHA are tested.
- Observed: all **298** source hashes in Trial B's `fork_source_sha256` match the corresponding vendored local files. This verifies the trial-imported subset; main retains the full provenance manifest gate.
- Observed: offline comparison against original Trial B produced ten unfiltered field differences, `exact_equal=false`, `paired_parser_parity=false`.
- Pending main: enhanced container trial, Go overlay compilation/capture, genuinely resolved Go parser/native/OCR settings and model-resource digests, discriminating geometry/crop observations, structural child/GROUP corpus, and architecture approval.
- Pending product: canonical stage/Go processor wire, actual object intents/bytes, isolated persistence/readback, single mutation applier lifecycle, query/fusion/grounding/citations and settings/UI/rf-chat gates from the RFC. Page-only stub embedding trials do not close these.

No commit, Docker command, production mutation, vendor edit or upstream parser change was performed by this implementation worker.

## Advisor runtime follow-up

Main executed the enhanced fork trial and fresh Go test overlay after the worker handoff. Both fork trials completed; the Go capture and native unit packages passed. The fresh Go parser emitted bottom52.666666666666664 before final integer conversion, while the fork emitted a51.3tag. This locates the divergence upstream of integer rounding but does not yet identify the deeper native/OCR cause.

The new Go capture **does** carry `img_id`: the overlay supplies dataset/tenant context absent from the old harness. `pdfcrop_cgo.go:202` gates upload on nonempty dataset identity and describes the debug-mode behavior. The old missing image therefore does not demonstrate a Go product capability failure. Source-block, text-construction and ID-contract differences remain genuine. The new capture records in-memory object references and proposed rows, not durable readback or equal image bytes. See [runtime audit and retained captures](audits/go_lab_2026-10-02_startup.md).

Main independently confirmed21probe and16capture tests, expanded Pyright0errors/0warnings, and the complete vendor hash manifest. The architecture recommendation is pure copied-fork canonical computation with Go remaining sole mutation applier; a user decision is pending. No production behavior change or full canonical-parity acceptance occurred.
