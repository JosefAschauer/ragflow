# Durable applier gate — October 3, 2026

Scope: the ledger's next gate, which is to apply fork canonical results durably through Go with
explicit metadata/outline intents. This audit records each verified step. It authorizes no
production action. Production (`/home/jo/rf/ragflow_p1` and its containers) was not touched. Its
docker config and `~/rf/config` were only grepped, read-only, for `TE_RUN_MODE`.

## Decisions (operator, 2026-10-03)

- Follow upstream rc1 Go mechanisms. Keep the seam between upstream and `vision_sidecar/` narrow.
  Diverge only by operator decision. Record every invariant in
  [`go_lab_rebase_prompt.md`](../go_lab_rebase_prompt.md).
- Fork rows join upstream at `chunkIndexWriter.Write`. The outline goes through upstream
  `mergeDocMetadata`, which stores it in the doc engine, the same place upstream keeps document
  metadata.
- D1: port the fork's `update_metadata_to` semantics into upstream `utility.UpdateMetadataTo`.
- D2: the fork's metadata lock policy, on an extended upstream Kvrocks lock. It covers every
  metadata writer.
- D3: upstream delimiter parent/child is not used and is cleared by fork grouping. Such rows fail
  closed. The fork's enrichment GROUP parent/child stays in the structural-child/GROUP gate.
- Admit Docling in this gate, so the outline path is proven through a real parse.

The plan went through four gpt-6.1-sol reviews (v1 DO NOT SHIP, v2 DO NOT SHIP, v3 DO NOT SHIP,
v4 SHIP WITH FIXES). Each finding was checked against the code before it was accepted. v1 proposed
a bespoke SQL fence and metadata store. It was dropped for the upstream path.

## Step A0+A1 — sidecar runs the live fork path; contract v2

**Defect found in the Oct 2 milestone.** The fork worker defaults to `TE_RUN_MODE="0"`
(`vendor/rag/svr/task_executor.py:3263-3277`), which runs the refactored
`ChunkService.build_chunks` (`task_executor_refactor/chunk_service.py:139-225`). That path applies
the dataset Element-grouping config (`chunk_builder.py:99`, fork invariant 147f). The sidecar
instead called the original `task_executor.build_chunks`, which skips the grouping config.
`TE_RUN_MODE` is set nowhere in production's docker config or `~/rf/config`. The Oct 2 round trip
compared against a fixture produced on the same original path, so it did not establish parity with
the live worker for grouping datasets.

**Change.**
- `canonical_bootstrap.load_chunk_service` builds `TaskContext`/`ChunkService` the way
  `TaskManager.run_refactored_task` does: the executor's five limiters, `NullRecordingContext`
  from the active recording context, and no write interceptor. It stops at `build_chunks`.
- `progress` has the fork's exact `set_progress` signature. A negative progress value means parser
  failure and fails closed.
- `MetadataCapture` is bound on `chunk_builder.DocMetadataService`. It records the fork's outline
  write as the optional result field `document_metadata`, an exact delta from an empty read base.
- Schema is `fork-canonical.v2`, and v1 is removed.
- Both boundaries reject `mom`/`mom_with_weight` rows with `delimiter_child`.
- Go keeps `document_metadata` as raw JSON. It rejects `null`, non-object values and duplicate
  keys.

**Observed.** Every run used the pinned image `sha256:765e899a…`, network `none`, read-only
mounts, capabilities dropped, and no production mounts.

| Run | Result |
|---|---|
| Retained Oct 2 fixture through Go `Call`, v2 | PASS in 41.35s. Canonical fields and image bytes identical to Oct 2, timestamps aside ([comparison](go_applier_20261003/fixture-comparison.json), [result](go_applier_20261003/result-fixture-v2.json)). |
| Public outline PDF (SHA256 `a6ddce95…`), grouping on, document delimiter `\n` | PASS in 42.01s. 1 chunk, no parent/child rows, no `document_metadata`. |
| Same PDF, grouping off | Processor failure with `canonical: delimiter_child`. The code was confirmed by a direct isolated run. |
| [L9 pin](go_applier_20261003/entrypoint_pin.py) | PASS. With the entry point reverted to the original `build_chunks`, the pin fails with `delimiter_child` ([log](go_applier_20261003/entrypoint-pin.log)). |

**Outline finding.** The fork's DeepDOC naive path never sets `pdf_parser.outlines`, because
`naive.Pdf.__call__` (`rag/app/naive.py:893`) only runs `__images__`. The following parsers do set
it:
- Docling, MinerU, PaddleOCR, TCADP, Somark, OpenDataLoader and Mistral;
- `PlainParser`/`VisionParser`;
- `RAGFlowPdfParser.__call__`/`parse_into_bboxes`.

An isolated diagnostic showed the fork's own `extract_pdf_outlines` reads all three bookmarks of
the fixture. The outline intent therefore cannot be reached with DeepDOC. The operator chose to
admit Docling in this gate.

**Checks.**
- [38 Python tests](go_applier_20261003/python-tests.log) pass.
- Pyright reports [0 errors](go_applier_20261003/pyright.log). Ruff is clean.
- [Go race tests](go_applier_20261003/go-race-tests.log) pass with `-tags manual`, and Go vet is
  clean.
- Mutation checks: disabling the delimiter rejection, the metadata object check or the unweighted
  `mom` check each fails `TestResultRejections`.
- `bash build.sh --test` is still blocked on the host because `office_oxide` is absent, as
  recorded before. The native gate is not cleared.

**Review.** gpt-6.1-sol verdict SHIP, with no defects in the diff. The independent pass added
three findings: stale docs, a missing L9 pin, and `**kwargs` on `progress`. All three are fixed
above.

## Step A1b — Docling admitted; processes allowed and recorded

**Weights.** The operator approved a host download of the public weights plus a read-only hash
check of production's cache.
- Production caches `docling-layout-heron@main → 8f39ad3c…` and `docling-models@v2.3.0 →
  fc0f2d45…` under `/home/jo/rf/.hf-cache`.
- The same commits were fetched into `.runtime/vision/hf-cache`, which git ignores, and the same
  refs were written.
- All 14 resolved files are byte-identical to production's ([hashes](go_applier_20261003/docling-weights.txt)).
  An earlier hashing attempt used an invalid `sha256sum -L` flag and produced empty hashes. It was
  corrected before comparing.

**Failures retained, in order.** All were found with a diagnostic observer that is not part of the
acceptance runs:
1. `[Errno 30] Read-only file system: /sidecar/vendor/.docling_tmp`. The fork writes its Docling
   working copy into the current directory. Fixed by setting the fork's own
   `DOCLING_OUTPUT_DIR=/tmp/docling`.
2. The fork's OCR language probe (`deepdoc/parser/ocr_language.py:360`) runs `tesseract stdin
   stdout`, which the subprocess ban denied. The operator first approved a Tesseract-only
   allowlist.
3. Docling's own Tesseract OCR call uses a different argument shape, so the allowlist denied it.
   The operator then decided that process creation is allowed and recorded, with the container as
   the boundary. The import-phase `PermissionError` handling and the threadpoolctl warm-up are
   removed.

**Observed.** These are actual runs with no observer:

| Run | Result |
|---|---|
| Docling outline PDF, grouping on, sidecar direct | PASS in 43.4s. 6 atomic chunks, 6 objects. `document_metadata` = three-entry outline (Introduction/Method/Results, pages 1–3). `executed`: tesseract ×5, ldconfig ×2, fc-list ×2, uname ×1. |
| Same, through the Go caller ([runner](go_applier_20261003/run-go-python.sh), [prep](go_applier_20261003/prepare_go_trials.py)) | PASS in 43.15s ([result](go_applier_20261003/result-go-docling1003.json)). |
| Retained fixture through the Go caller, processes now allowed | PASS in 40.26s. Canonical fields and object bytes still identical to Oct 2 ([result](go_applier_20261003/result-go-fixture1003.json)). |
| L9 + L10 pin | PASS ([log](go_applier_20261003/entrypoint-pin-l10.log)). |

This is not a production parity comparison. There is no production Docling output for this
fixture, and running production is out of bounds. The evidence is the identical vendored code and
the identical weights.

**Review of A1b.** gpt-6.1-sol said DO NOT SHIP; after verification the independent verdict was
SHIP WITH FIXES, with all findings confirmed against the code:
1. The Go-caller runner's trial directory is writable to child processes. This is now documented
   precisely. The helper reads its inputs before the processor starts and creates its result
   exclusively, so tampering fails the run.
2. The audit-hook guarantees were overstated for child processes. They are now scoped to the
   Python process in the README, CANONICAL.md and L3.
3. The inventory counter had a race. It is now under a lock. The new
   `test_process_inventory_is_thread_safe` test fails when the lock is removed.
4. The inventory wording was overstated. It now says "started directly by Python, as named".
5. The open list still said Docling was pending. That entry is removed.

The rerun gave 37 Python tests, Pyright 0 and Ruff clean.

## Step D1 — fork metadata merge and split ported into upstream Go

`utility.UpdateMetadataTo` and `common.SplitCombinedMetadataValues` now follow the fork's Python
exactly (rebase invariant L7):
- the fork's own `test_update_metadata_to.py` is transcribed, plus every remaining branch;
- deduplication uses Python `str()` identity through `common.PythonStr`;
- one splitter, applied once in `SetDocumentMetadata`; the duplicate and the second split are
  removed.

Upstream had dropped stored bools, numbers, dicts and outlines on every merge. Mutation checks
(dropping structured lists, bool/None scalars or Python-str deduplication) each fail a pin. The
first bool/None case survived a mutation, and that pin was added.

The gpt-6.1-sol review gave SHIP WITH FIXES with six Low findings, all applied:
- the float and dict-order limits of Go JSON decoding are documented;
- Python-style escaping of non-printable characters is added;
- the unported string-input branch is removed;
- `dedupeStrings` is unexported again.

## Step D2 — fork metadata lock and lease policy

Implemented as described in rebase invariant L6. Evidence:
- The [builder race tests](go_applier_20261003/gate-a-builder-race-tests.log) pass under the offline
  `build.sh --test -race`, covering `common`, `utility`, `service/document`, `ingestion/service`,
  `ingestion/component`, `ingestion/task/...` and `engine/kvrocks`.
- The [real lab Kvrocks 2.16 lock test](go_applier_20261003/kvrocks-lock-integration.log) passes.
  The builder was attached only to the internal lab network, with the password file mounted
  read-only. It wrote one random lock key, which the test deletes.

Three mutations are each caught. One wrapper defect was found and fixed along the way: an
unquoted `-run` regex had been parsed as a shell pipe, so the first mutation runs executed no
tests. Test fixtures that ran a nil metadata engine now give the existence read an engine.

**D2 review** (gpt-6.1-sol): SHIP WITH FIXES, both findings verified.
1. Delete-all was unlocked. It now holds the lock without needing a lease (L6).
2. Lock sites were unpinned. New tests cover the merge read and write inside the lock, the batch
   update inside the lock, delete-all serialisation and the key string. Two more mutations
   (reading outside the lock in each site) are caught.

The audit's earlier "wrong lock key" wording described per-call identities and is corrected in L6.

## Step A2 — the fork canonical apply stage

`ApplyForkCanonical` (rebase invariant L4) uses upstream's own pieces: the storage `Put`, the
availability stamp (moved into a shared helper), and `chunkIndexWriter` with its compensation.
Evidence:
- The stage tests pass under the builder's `-race` run.
- Three mutations are each caught.
- The chain test (rebase invariant L5) runs the real retained Docling result through validation,
  the stage and the locked finalizer. The outline lands next to the stored fields, and no write
  happens outside the lock.

This is not yet persistence in a real engine. The stage is not dispatched, rows carry no
embeddings, and the lab Qdrant `DocEngine` does not exist yet. Those are gates B and C.

## Fork invariant 161 ported (L12)

Upstream Go rendered every document-metadata key, including the PDF outline, into evidence and
citation cards. The fork's attribute filter is now applied at both of its sites. The service tests
pass under the builder's `-race` run, and the mutation is caught.

The fork parity inventory draft is in [`fork_parity_inventory.md`](../fork_parity_inventory.md).
A read-only Sonnet agent built it from the fork's 5126-line rebase prompt, its routes and its
code. It captures 168 invariants (#1–#169; #159 is undefined in the source) and 10 fork-only
routes. The main agent spot-checked six rows.

## Open after Gate A

- Gate B is a sub-step: register the Qdrant `DocEngine` with the chunk and metadata operations
  this path calls, and prove real persistence and readback in `qdrant-go` and `minio-go`
  (including the pgsty/minio driver calls). The full vision connector surface remains required
  for the connector milestone.
- Gate C: embeddings. The fork computes them in Python, while upstream Go has its own embedder.
  This is an operator decision.
- Gate D: dispatch and lifecycle. That covers the dispatch selector, the `Execute`
  responsibilities, and cancel, rerun, delete and restart through upstream task paths.
- Run the fork feature parity inventory (L11).
