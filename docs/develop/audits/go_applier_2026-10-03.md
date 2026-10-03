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

## Open in this gate

- Docling admission: provisioning model weights into the lab runtime, then the outline through a
  real parse.
- D1 merge port, including split alignment.
- D2 lock, including existence-aware reads and lock coverage of every writer.
- The Go apply stage, including availability stamping, object puts and `chunkIndexWriter`.
- Rebase entries L4–L7.
