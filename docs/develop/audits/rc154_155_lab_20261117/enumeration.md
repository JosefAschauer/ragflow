# Unit 4 enumeration: lab counterpart of RC-154 and RC-155 (2026-11-17)

Scope: read-only. Repo `spike/go-qdrant-rc1` at `6e85fada2`. Claims are marked
**[read]** (by reading source) or **[obs]** (observed now in the lab: DB SELECTs,
`docker exec ps`, `nvidia-smi`). No code changed.

## Summary

- **RC-154 does not reproduce in the lab's shape.** A transient failure of an
  enrichment run is classified `retryable` and re-queued by the sweep, but the
  re-queue is bounded (`MaxEnrichmentRetries = 3`, so 4 runs at most), and the row
  is re-run in place. The lab never restarts the document's parse. It does re-run
  the whole enrichment (discovery, lane, GROUP writing) on every retry, and it does
  so with **no back-off**: the sweep ticks every 30 s.
- **RC-155 has no lab counterpart.** No lab process holds CUDA memory now [obs].
  Only the ingestor container gets GPU devices, and its Python children are
  per-call processes that are killed by process group when they exit [read].
- Defects found (lab): L1 to L4 in section C. None is a loop.

## A. RC-154 counterpart: a transient failure during enrichment

### A.1 Path, step by step [read]

1. Row creation. After a parse run, `createEnrichmentRow` creates the
   `task` row (`task_type = artifact_enrichment`, progress 0, unpublished):
   `internal/ingestion/service/fork_enrichment.go:26-45`. It is published after
   `completeTask` (`:55-68`, `forkrun.EnrichmentRows.PublishUnpublished`,
   `internal/ingestion/forkrun/enrichment.go:291-322`).
2. Delivery. `handleForkEnrichment` (`fork_enrichment.go:78-152`) takes the
   document's run lease, then `Claim` (`enrichment.go:428-456`) moves the row to
   0.01. `Claim` abandons the row unless the parse is COMPLETED, of the same
   generation, and `document.progress = 1`.
3. Run. `runForkEnrichment` (`fork_enrichment.go:157-172`) calls
   `Runner.Enrich` (`internal/ingestion/forkrun/enrich.go:87-204`), which spawns a
   sidecar child in mode `fork-enrich.v1` (`vision_sidecar/canonical_enrich.py`).
   The child runs the vendored `TaskHandler._run_artifact_enrichment`
   (`vision_sidecar/vendor/rag/svr/task_executor_refactor/task_handler.py:690-964`)
   with Go-side boundaries: Qdrant writes go through the gateway, VLM decisions
   through the decision store (`canonical_enrich.py:462-488`). Its budget is
   `EnrichBudget = 3h1m` (`enrich.go:25`).
4. Where an encode can fail inside the run:
   - text embeddings: the ordinary GROUP writer (`task_handler.py:836-845`), the
     OCR fallback groups (`:857-866`) and the heading-prefix re-embed (`:911-918`);
   - vision: `resolve_vision_runtime` + `build_and_index_vision_groups`
     (`:847-855`; `artifact_enrichment.py:1740`, which pools stored late vectors,
     `:1803 pool_group_vectors`).
   None of these is wrapped. Only the VLM lane catches its exceptions
   (`task_handler.py:814-821`). An encode exception (timeout, HTTP 5xx, CUDA OOM
   from the runtime) leaves `_run_artifact_enrichment`, and the child ends with a
   failure code (`vision_sidecar/canonical.py:410, :533`).
5. Classification. `ClassifyEnrichment` (`enrich.go:414-485`):
   - a lost lease writes nothing (the message is nacked and the row resumes at 0.01);
   - `ErrChildTooLarge` and gateway refusals → `refused` (terminal);
   - a `document_stale` code → `abandoned`;
   - **every other setup error, child error, or gateway backend failure →
     `retryable`** (`:427-456`). There is no distinction between a resource
     failure and a deterministic one;
   - a lane failure → `lane`, with cause `error`, `capped` or `unresolvable_model`
     (`:468-479`).
6. Terminal write. `Finish` → `writeTerminal` (`enrichment.go`), and the message
   is acked (`fork_enrichment.go:139-151`). No document stamp is written on a
   failure: only the gateway's W8 writes `artifact_enrichment_version`
   (`enrichment.go:406-413`).
7. Sweep. `sweepForkEnrichment` (`fork_enrichment.go:181-207`) runs on the purge
   sweep's ticker, `forkSweepInterval = 30 * time.Second`
   (`internal/ingestion/service/fork_document.go:290`).
   `SweepCandidates` (`enrichment.go:518-560`) selects `retryable` rows, `capped`
   lane rows, unpublished rows, and stale published rows.
   `SweepRow` (`enrichment.go:623-690`):
   - abandons the row if the document is no longer that parse;
   - supersedes it if the version is already stamped;
   - marks a retryable row `exhausted` once `retry_count >= MaxEnrichmentRetries`
     (`MaxEnrichmentRetries = 3`, `enrichment.go:470`);
   - otherwise re-publishes the **same row** at progress 0 with `retry_count + 1`.
   No wait or delay is applied between retries, and the runtime's health is not
   checked.
8. Exhausted. The row stays -1 `exhausted`. Nothing re-queues it until a re-parse
   or an enrichment config change (log text `fork_enrichment.go:201-203`).
   The marker path (`enrichment_marker.go:132-190`) has the same bound of 3.

### A.2 Answers

- **Does a failure restart the whole document from discovery?** The parse is not
  restarted: the ingestion task stays COMPLETED and only the enrichment row is
  re-run. The enrichment run itself is restarted whole on each retry: discovery,
  then the lane (VLM answers are reused through the decision store), then GROUP
  writing and every encode. No completed GROUP is resumed. [read]
- **Back-off:** none. A retryable row becomes eligible at the next 30 s sweep pass.
  The fork's RC-154 symptom ("re-created within minutes") is therefore *faster* in
  the lab, but bounded. [read]
- **Can it loop?** Not unboundedly: at most 1 + 3 runs per row. Two bounded
  re-entries exist [read]:
  - the stale rule re-sends a queued row without counting a retry
    (`enrichment.go:633-637, :673-674`);
  - a lost lease nacks without a terminal write.
  Neither re-runs a failed row. A new row needs a new parse generation or a marker.
- **Interaction with the shared jina runtime:** each retry repeats every encode
  against `jina-hf-runtime` (through `ragflow-go-egress-jina-egress-1`) without
  waiting. Up to 4 full encode passes per document land on the single-request
  runtime that production shares. [read; the egress timeout value was not traced]

### A.3 Lab evidence [obs]

`task` rows in `ragflow_go` (lab MySQL, SELECT only):

| task_type | progress | retry_count | rows |
|---|---|---|---|
| artifact_enrichment | 1 | 0 | 30 |
| artifact_enrichment | -1 | 0 | 7 (lane `capped` with cap 0, and similar) |
| artifact_enrichment | -1 | 3 | 26 |
| visual_graph | 1 | 0 | 1 |
| visual_graph_due | 0 | 0 | 3 |

- Every enrichment document has exactly one row (max 1 row per `doc_id`). No loop:
  the bound held.
- All 26 exhausted rows carry the same deterministic cause:
  `retries exhausted: setup: enrich: the document has N inventoried objects, over
  the sidecar request's bound of 2048`. They date from 2026-11-07 22:14 to
  2026-11-09 12:35Z. That bound was removed by `e1e2071fe`
  (`fix(P5 U1): enrich mode has no object-count bound`, 2026-11-08 14:05Z).
  This is the misclassification defect L1: a non-transient error burnt 3 retries
  for each of 26 documents.
- All 26 documents now carry an `artifact_enrichment_version`, while their only
  row is still -1 `exhausted`. Which path stamped them was not traced (open
  question Q5).
- Ingestor logs: the container restarted about 5 minutes before the probe, and
  there are 0 `fork enrichment ended -1` lines in its logs. No transient jina
  failure has been recorded in the lab.

## B. RC-155 counterpart: VRAM held after work ends

### B.1 Measurement, 2026-11-17 [obs]

`nvidia-smi --query-compute-apps` (24 576 MiB total, 16 826 MiB used), with each
PID mapped to its container by cgroup:

| pid | MiB | container | process |
|---|---|---|---|
| 1614719 | 8536 | `jina-hf-runtime` (prod, shared) | uvicorn server:app, up 18 d |
| 4137267 | 7116 | `jina-reranker-m0` (prod) | VLLM EngineCore |
| 935281 | 600 | `ragflow_test` (prod) | `api/ragflow_server.py` |
| 935289 | 548 | `ragflow_test` (prod) | `task_executor.py -t common` (restarted about 16.7 h ago; now 548 MiB, not 6.5 GB) |

**No lab process holds CUDA memory.**

### B.2 Lab processes that could hold CUDA

| Process | GPU device | Lifetime | Can it hold VRAM when idle? |
|---|---|---|---|
| Go ingestor (`ragflow_server --ingestor`) | yes: CDI `nvidia.com/gpu=all`, `/dev/nvidia0` [obs] | long-lived | No: no CUDA or ONNX GPU use in Go `internal/` [read: no match for `CUDA`/`cuda` in non-test Go code] |
| Ingestor Python children (plan, canonical, index, ordinary, enrich, VG) | inherited from the ingestor [obs] | one process per call. `configureProcess` sets `Setpgid`, and `cleanupProcess` SIGKILLs the whole group on exit (`internal/visioncanonical/process_linux.go:10-30`) [read]. No Python process in the ingestor when probed [obs] | No. They can use CUDA while running: the vendored `deepdoc/vision/ocr.py`, `vision_retrieval_model.py` and `vision_sparse.py` reference CUDA providers [read]. The memory is freed when the process exits |
| API Python workers (`canonical_query/probe/validate/admit/answer.py`, the "fork worker ready" pool, `internal/forkquery/worker/pool.go:249`) | **no**: no `DeviceRequests`, no `/dev/nvidia0` [obs] | long-lived | No: they have no device |
| Admin, egress containers | no DeviceRequests [obs] | long-lived | No |

The lab therefore has the structure that RC-155's fix direction asks for (GPU work
in short-lived subprocesses). The lab only adds load to the GPU through
`jina-hf-runtime` (via the egress) and, while a run is active, through its OCR
children.

Caveat: the probe ran with the ingestor idle (restarted about 5 minutes earlier).
VRAM held during or right after an active OCR run was not measured.

## C. Input shapes × paths: what the lab does today

The paths are the enrichment run (E: `handleForkEnrichment`), the sweep (S:
`SweepRow`), and the marker backfill (M: `ResolveMarker`).

| # | Failure kind | Where it surfaces | Lab behaviour today | Defect? |
|---|---|---|---|---|
| 1 | jina timeout or HTTP 5xx during a GROUP / heading encode | child exception → `call.Err` → `retryable` | S re-runs the whole enrichment at the next 30 s tick, up to 3 times, then `exhausted` | **L2**: no back-off and no health hold (the RC-154 shape, bounded) |
| 2 | jina CUDA OOM (returned as 5xx or a timeout) | same as 1 | same as 1 | L2 |
| 3 | jina still down after 4 runs | `exhausted` | Stays unenriched until a re-parse or config change. Nothing recovers when the runtime comes back | **L3** |
| 4 | Deterministic setup error (a bound, bad input) | setup error → `retryable` | Burns 3 retries, then `exhausted` [obs: 26 rows] | **L1** misclassification |
| 5 | VLM call errors (transient provider 5xx) in the lane | lane catches → `lane_failed`, cause `error` | Terminal; the sweep never re-queues lane `error` (only `capped`, `enrichment.go:509-511`) | **L4**: the inverse of RC-154, a transient lane error is never retried |
| 6 | VLM lane cap reached | `lane` `capped` | Re-queued only once the configured cap exceeds the cap used | no (by design) |
| 7 | Qdrant / gateway backend failure | `call.Backend` → `retryable` | Same as 1 | L2 (bounded) |
| 8 | Child OOM or too large | `ErrChildTooLarge` → `refused` | Terminal, no retry | no |
| 9 | Lease lost or ingestor shutdown | `ClassifyEnrichment` returns nil → nack | Resumes the same 0.01 row, no retry counted | no |
| 10 | Re-parse during the run | `document_stale` / abandon | Terminal; the new parse creates its own row | no |
| 11 | Ingestor crash mid-run | row at 0.01, stale after `EnrichBudget` + 15 min | S re-queues as a retry (counted) | no |
| 12 | VRAM held by an idle lab process | n/a | none observed; children exit | no (RC-155 not present) |

Severity, for the lab:

- **L2: medium.** It is the RC-154 mechanism, bounded to 4 runs. It still adds
  repeated full encode passes to the production-shared single-request jina
  runtime during an outage.
- **L3: medium.** Documents stay silently unenriched after an outage, with no
  automatic recovery.
- **L1: low to medium.** Wasted runs; observed 26 times (historic bound, now
  removed). The class remains for any future deterministic setup error.
- **L4: low to medium.** A transient VLM failure permanently leaves the lane
  undone until a config change or re-parse.

## D. Open questions for a design (one-line directions only)

- Q1. Classify the cause: split `retryable` into `transient_resource` (timeout,
  5xx, OOM from the encode or VLM runtime) and `deterministic` (setup or bound
  errors), and make the deterministic ones terminal. The direction is to have the
  child report a structured failure code for runtime errors.
- Q2. Back-off: gate the re-queue on the row's age since its last terminal write,
  growing with `retry_count`, or hold every re-queue while a runtime health probe
  (the egress) fails. Which one fits the "no numeric caps" rule?
- Q3. Exhausted after a transient outage: should a recovered runtime re-arm
  `exhausted` rows whose cause was transient (a health-edge re-arm), instead of
  waiting for a re-parse?
- Q4. Should a lane `error` (transient VLM failure) join the sweep's re-queue
  kinds under the same transient classification as Q1?
- Q5. How did the 26 exhausted documents get their version stamp without a done
  row? Trace it before relying on "exhausted = unenriched".
- Q6. Resume instead of restart: should GROUP writing skip groups whose points
  already exist for this generation, so a retry repeats only the failed encodes?
- Q7. RC-155: measure VRAM right after an OCR-heavy lab parse to confirm that
  child exit frees it (the evidence today is by reading plus one idle probe).
