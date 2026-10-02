# Bounded Python oracle trial (Phase 2 evidence only)

## Vendored-source update — 2026-10-02

The current harness uses contained `/sidecar/vendor` source, an independently
reviewed `/lab-python` environment and `/lab-assets` resources. It no longer
imports `/oracle`. See [the sidecar README](../../../vision_sidecar/README.md)
for current mounts and exact command; the historical snapshot commands below
describe prior runs and must not be used with the current harness.

An exact fixture now intercepts only
`TenantModelService.get_by_id("DeepDOC") -> (False, None)`, leaving the actual
composite resolver's documented `LookupError` fallback and naive/DeepDOC parser
unchanged. It records the lookup, refuses every other ID and restores the method
after parsing. SQL and network guards remain active. Offline fixture tests do not
establish Trial B completion; no container trial was run by this implementation
worker. Previous d/e/f outcomes remain historical evidence only.

This standalone harness is opt-in. In reported run d, Trial A completed actual
`run_vision_sidecar` on the recorded Go rows: one real page render with the
deterministic 8-dimensional fake embedding and one image/object-put plus one
vision-point insertion intent. Trial B remained **partial**, failing with
`RuntimeError: no context` before parsing. These observations establish **no
parity**; mutation intents do not establish datastore persistence. Runs e/f
also completed A. After context and recorder-signature corrections, run f
reached the real naive parser, whose tenant-model lookup attempted SQL;
the guard rejected it with `RuntimeError: Unapproved side-effect interface`.
No parser baseline was produced and no SQL guard was relaxed.
It imports the actual snapshot's
`task_executor` using the unit test module's explicit optional import stubs via
`runpy`; it never calls those tests, extracts functions, or replaces canonical
rendering, provenance, region selection, chunk identities, or `image2id`.

Reviewer-fix validation: AST parsing passed. Host Pyright remains failed with
two missing-import errors (`numpy`, `pdfplumber`) and one missing-module-source
warning (`peewee`). The report dictionary has an explicit heterogeneous type.
Those host checks did not run the fork; the advisor separately executed the
bounded container trials d/e/f described above.

INTENT: the existing spike contains proposed transport contracts and Go insertion captures; this task expects isolated actual-fork computation and recorded mutation attempts; OWNERSHIP.md requires recorded canonical evidence before product seam implementation.

## Reviewed container prerequisites

The main agent must review this harness before execution. No host invocation of
the fork is permitted. Use a container with network disabled, read-only root,
CPU/memory/PID limits, an external timeout, writable bounded `/tmp`, and no
production environment, configuration, sockets, services, or credentials.

- Mount the authoritative source snapshot read-only at `/oracle` and the existing
  Python environment read-only at `/oracle/.venv`. Its interpreter and native
  dependencies must work at these container paths.
- Mount actual `mixed_pdf.json` and `seam-mixed.pdf` from the same capture directory
  read-only at `/capture`. These are the only capture filenames read.
- Mount `rag/res` and `ragflow_deps/nltk_data` read-only under their corresponding
  `/oracle` paths, and provide existing `/root/nltk_data` read-only. `NLTK_DATA`
  searches `/root/nltk_data` then `/oracle/ragflow_deps/nltk_data`.
  DeepDOC's local models and tokenizer data must be complete;
  the harness never downloads replacements.
- Mount a fresh writable results directory at `/output`. The named JSON target
  must not exist. The harness reserves it with exclusive creation before imports.
- Available packages must include numpy, Pillow, pdfplumber, pytest, torch,
  peewee, the fork's remaining import dependencies, and its renderer/native
  dependencies. Docling being installed does not prove DeepDOC readiness.

Inside that reviewed container, the intended command is:

```sh
/oracle/.venv/bin/python -B /capture/python_oracle_trial.py \
  --allow-isolated-oracle-trial --trial-b \
  --language English --chunk-tokens 128 \
  --output-name python-oracle-trial.json
```

Mount the harness itself separately read-only at `/capture/python_oracle_trial.py`.
This note deliberately does not launch Docker or assert a working container setup.

## What each trial computes

Trial A passes the captured `insert_batches` rows and the exact saved PDF to
unchanged `run_vision_sidecar`, which invokes unchanged `build_vision_points`.
The supplied capture has one text row with its original document/chunk identity,
positions and tokens; it has no captured image objects. Incoming `img_id` is
therefore refused rather than furnished with fabricated pixels or IDs. No row
metadata is synthesized to make structural-child selection succeed.

Trial B is requested separately with `--trial-b`. It calls unchanged
`build_chunks` with `parser_id=naive`, explicit `layout_recognize=DeepDOC`, the
same PDF/document identity and the same trial settings, then feeds its output to
the same sidecar. It never substitutes PlainText or Docling. Failed setup or
execution produces a partial result and **does not claim paired parser parity**.
Before `build_chunks`, the harness now binds the fork's real
`NullRecordingContext` through `recording_context_manager`, restoring the prior
context afterwards. This follows production `do_handle_task` initialization;
`get_recording_context` is not mocked. Trial B error diagnostics include only
the last eight traceback frames to locate any subsequent setup failure. This
correction was runtime-verified in e/f; the later SQL dependency keeps B partial.
Each trial records an independent `chunks_pre_sidecar` snapshot before the
sidecar can mutate provenance, alongside `chunks` containing the resulting state
(including partial mutations on failure). Trial B's snapshot is its actual
parser output, and exists only if parsing succeeds and passes the input checks.

The capture does not record the original Go settings snapshot. Language, token
budget, newline delimiter, page interval [0,8), 144 DPI, disabled adaptive scope,
two search stages, and disabled optional embedding toolkit are explicit **trial
choices**, not recovered Go/fork production settings. Both trials use them;
comparison cannot establish matched production parser configuration.

Only embedding runtime and side-effect interfaces are replaced. The deterministic
8-dimensional toy encoder hashes actual image pixels; trial-tagged
`embedding.input` events record image mode, dimensions (`size`), pixel byte count,
and SHA-256 of `image.tobytes()` without changing the encoder calculation.
These events share the bounded event budget. Sparse embeddings are
absent. It establishes no model quality, ranking, grounding, or citation result.
The actual image helper encodes JPEG, records bytes in memory, and assigns its
actual `{bucket}-{object_key}` identifier. Summaries contain byte hashes, sizes,
canonical point IDs, source-chunk links, positions, provenance, complete point
payloads, collection creation, object puts, inserts, progress and cancellation
reads. Bytes are not written as image files. Outline metadata writes use an
in-memory SQL-interface recorder; other SQL calls and unknown recorder operations
fail closed. Cleanup requests are recorded without live deletion.
Each trial-tagged `vision.insert` event records zero-based `start` and `count`
into the shared `vision_points` array, so each insert's complete payloads can be
attributed to A or B even when point IDs coincide.

The harness clears inherited environment except for preserving the exact
inherited `HOME` value when set; it does not set `HOME` when absent. Specific
cache settings and `TMPDIR` remain disposable. It supplies a nonproduction
SQL configuration in `/tmp`, blocks network audit events, and blocks Peewee SQL
execution/connections. Actual fork rendering subprocesses remain intact; container
network isolation and read-only mounts are essential outer controls.

## Bounds and interpretation

Each PDF/JSON input is at most 1 MiB; PDF inputs have 1–8 pages and at most 2000
points per page dimension. The run allows at most 32 recorded vision points and
32 unique image objects **across both trials**, 1 MiB per object, 8 MiB total
object memory, 256 events, a 150-second alarm, and a 1 MiB JSON summary. Overflow
fails rather than truncating evidence; summary overflow leaves the reserved
target empty. An outer timeout and memory limit are still required because
native work/threads may not stop immediately on a Python alarm.
Both pre-sidecar and resulting chunk snapshots count toward the same 1 MiB
summary limit; there is no truncation to accommodate the extra evidence.

The summary records PDF/capture hashes, actual imported fork Python source hashes,
task fields, effective merged settings and the embedding stub flag. Import
failure still produces a failed summary when possible. Trial A failure returns
exit status 1; Trial B partial status may accompany exit status 0, so inspect
both trial statuses. Even two completed trials retain `paired_parser_parity=false`:
this harness records evidence, it does not implement a parity comparison gate.

Remaining gates: an explicit isolated tenant-model lookup fixture, completed
Trial B parser execution, parser prerequisite readiness, pixel/object
comparison, exact parser/settings equivalence, bounded meaningful mixed evidence,
datastore persistence/readback, and downstream query/citation parity. Proposed Go
insertion rows do not prove persisted rows. No production fork or Go runtime is
modified by this spike.
