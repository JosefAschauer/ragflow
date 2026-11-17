# Unit 4 enumeration: lab counterpart of RC-154 and RC-155 (2026-11-17, r2)

Scope: read-only. Repo `spike/go-qdrant-rc1` at `6e85fada2`. Claims are marked
**[read]** (by reading source) or **[obs]** (observed in the lab on 2026-11-17:
DB SELECTs, `docker exec ps`, `nvidia-smi`). No code changed.

r2 applies sol review r1 (`enumeration_review_r1_sol.md`, ACCEPT WITH FIXES). I
checked each finding against the code before applying it; all seven hold.

## Summary

- **RC-154's mechanism exists in the lab, but the sweep side is bounded.**
  - A transient failure of an enrichment run is classified `retryable`.
  - The sweep re-queues the same row up to `MaxEnrichmentRetries = 3` times.
    That number counts *sweep retries*, not executions: broker redelivery of a
    claimed row runs it again without counting (A.2).
  - Each run restarts enrichment from discovery. That is the same thing RC-154
    describes in production (register `:3228`), which restarts enrichment
    discovery, not the parse.
  - The sweep applies **no back-off** (30 s tick). Retries inside one run happen
    in other layers: embedding batches and the VLM adapter (A.1 item 4).
  - A failed run can leave partial GROUP state behind (A.2).
- **RC-155: by architecture, not expected in the lab.** No lab process held CUDA
  memory at one idle probe [obs]. Only the ingestor container gets GPU devices,
  and its Python children are per-call processes killed by process group on exit
  [read]. Release after an OCR-heavy run was not measured (Q7).
- Defects found (lab): L1 to L6 in section C. No unbounded loop was established.

## A. RC-154 counterpart: a transient failure during enrichment

### A.1 Path, step by step [read]

1. **Row creation.** After a parse run, `createEnrichmentRow`
   (`internal/ingestion/service/fork_enrichment.go:26-45`) creates the `task` row
   (`task_type = artifact_enrichment`, progress 0, unpublished). It is published
   after `completeTask` (`:55-68`, `EnrichmentRows.PublishUnpublished`,
   `internal/ingestion/forkrun/enrichment.go:291-322`).
   - The row's identity is the parse generation plus a digest of the expected
     version (`enrichment.go:86`).
2. **Other writers of enrichment state** (added in r2 from the review's impact
   check):
   - Document PATCH marks the document due: `MarkEnrichmentDue` at
     `internal/service/document/fork_document_update.go:526`.
   - Dataset vision-settings updates mark documents due: `MarkEnrichmentDue` at
     `internal/service/dataset/fork_vision_settings.go:494`.
   - Parse reset sets `artifact_enrichment_version = ""`:
     `internal/service/ingestion_task_service.go:345`.
   - Purge deletes enrichment rows and `ForkEnrichmentDecision` rows:
     `internal/ingestion/forkrun/purge.go:149`.
   - The marker pass (`ResolveMarker`, `enrichment_marker.go:132-190`) calls
     `Create`/`rearmRow`.
3. **Delivery.** `handleForkEnrichment` (`fork_enrichment.go:78-152`) takes the
   document's run lease. `Claim` (`enrichment.go:428-456`) accepts a queued row
   or a row already at 0.01 (`:415`). It moves the row to 0.01 without changing
   `retry_count` (`:435`). It abandons the row unless the parse is COMPLETED, of
   the same generation, and `document.progress = 1`.
4. **Run.** `runForkEnrichment` (`fork_enrichment.go:157-172`) calls
   `Runner.Enrich` (`internal/ingestion/forkrun/enrich.go:87-204`). That spawns a
   sidecar child in mode `fork-enrich.v1` (`vision_sidecar/canonical_enrich.py`).
   - The child runs the vendored `TaskHandler._run_artifact_enrichment`
     (`vision_sidecar/vendor/rag/svr/task_executor_refactor/task_handler.py:690-964`).
   - Go supplies the boundaries: Qdrant writes go through the gateway, and VLM
     decisions go through the decision store (`canonical_enrich.py:462-488`).
   - The run's budget is `EnrichBudget = 3h1m` (`enrich.go:25`).
5. **Where a runtime call can fail inside the run, and which layer retries it:**
   - **Text embedding** (ordinary GROUP writer `task_handler.py:836-845`, OCR
     fallback groups `:857-866`, heading-prefix re-embed `:911-918`):
     - content batches retry 3 times with 2 s and 8 s delays
       (`vendor/rag/svr/task_executor.py:2386`);
     - title encoding takes a separate direct path with no such retry (`:2375`).
   - **Vision groups** (`resolve_vision_runtime` + `build_and_index_vision_groups`,
     `task_handler.py:847-855`; `artifact_enrichment.py:1740`) pool stored late
     vectors (`:1803`).
   - **VLM lane:** the base chat adapter retries transient errors with exponential
     back-off. The default is `LLM_MAX_RETRIES = 5` and base delay 2 s
     (`vendor/rag/llm/chat_model.py:437`, `:447`, `_get_delay`; loop `:1087`, async
     `:616`). After that it returns an `**ERROR**` reply, which the lane counts as
     `error` (`artifact_enrichment.py:1082-1091`).
     - The lane's `error` cause also covers malformed replies and crop failures,
       not only exhausted provider retries.
   - Outside the lane nothing catches the exception: only the lane catches
     (`task_handler.py:814-821`). An encode exception that survives its layer's
     retries leaves `_run_artifact_enrichment`, and the child ends with a failure
     code (`vision_sidecar/canonical.py:410, :533`).
   - **Heading-prefix write refusal (deterministic):** an eligible heading
     re-embed encodes, then re-upserts an existing child
     (`artifact_enrichment.py:908`, `:923`, insert `:952`). The gateway rejects
     that upsert (W10, `internal/ingestion/forkindex/enrichment.go:193`).
     - Result: terminal `refused` (`enrich.go:433`), possibly after GROUP writes
       and GC.
     - Already recorded as a gap in
       `audits/vision_critical_path_20261018/artifact_enrichment/design.md:623`.
6. **Classification.** `ClassifyEnrichment` (`enrich.go:414-485`):
   - a lost lease writes nothing; the message is nacked and the row resumes at
     0.01;
   - `ErrChildTooLarge` → `refused` (terminal). An OOM becomes `ErrChildTooLarge`
     only when the admission proves the child cannot fit the cgroup alone
     (`admission.go:680-691`: cold, durable, cgroup OOM, no other known tenant,
     live, not foreign, resident ≤ floor);
   - gateway refusals → `refused` (terminal);
   - `document_stale` → `abandoned`;
   - **every other setup error, child error (including a global or shared OOM and
     ordinary process death), or gateway backend failure → `retryable`**
     (`:427-456`). Transient and deterministic causes are not told apart;
   - a lane failure → `lane`, with cause `error`, `capped` or
     `unresolvable_model` (`:468-479`).
7. **Version stamp versus terminal write.**
   - The gateway's W8 commits `artifact_enrichment_version`
     (`forkindex/enrichment.go:578`) when Python stamps (`task_handler.py:950`).
   - Final progress (`:959`), result serialization (`canonical_enrich.py:755`),
     process exit, classification (process errors take priority,
     `enrich.go:440`) and the Go terminal write (`Finish`,
     `fork_enrichment.go:137`) all happen **after** that commit.
   - A failure in that window leaves a committed stamp on a row that ends
     `retryable`, or that is nacked and never finished.
   - A failure before W8 leaves no stamp.
8. **Sweep.** `sweepForkEnrichment` (`fork_enrichment.go:181-207`) runs on the
   purge sweep's ticker, `forkSweepInterval = 30 s`
   (`internal/ingestion/service/fork_document.go:290`).
   - `SweepCandidates` (`enrichment.go:518-560`) selects retryable, capped lane,
     unpublished, and stale published rows.
   - `SweepRow` (`enrichment.go:623-690`) abandons the row if the document is no
     longer that parse, and supersedes it if the document already carries the
     expected version.
   - It marks a retryable row `exhausted` once `retry_count >= 3`
     (`enrichment.go:470`).
   - Otherwise it re-publishes the **same row** at progress 0 with
     `retry_count + 1`, with no delay and no check of the runtime's health.
9. **Exhausted and lane-error rows.** Neither is re-queued by the sweep.
   - A marker that plans the **same** expected version maps to the same row.
     `rearmRow` re-arms only a row that is done (1) or `superseded`
     (`enrichment.go:216`), and the marker is then cleared
     (`enrichment_marker.go:164`).
   - The unit tests pin this: `enrichment_marker_test.go:552`.
   - So such a row recovers only through a **new parse generation**, or a
     configuration change that produces a **different expected version** (a
     different row). Changing a setting away and back again lands on the same
     failed row.

### A.2 Answers

- **Does a failure restart from discovery?**
  - The parse is not restarted (the ingestion task stays COMPLETED).
  - Enrichment is restarted whole on each run: discovery, the lane (VLM answers
    reused through the decision store), GROUP writing, every encode.
  - This matches RC-154's production description (`production_bug_register.md:3228`).
    Not restarting the parse does **not** distinguish the lab from production.
  - No completed GROUP is resumed. [read]
- **Back-off:** none at the sweep level. A retryable row is eligible again at the
  next 30 s pass. Inside one run, embedding batches and the VLM adapter have their
  own bounded retries (A.1 item 5). [read]
- **Can it loop? How many executions per row?** 3 is a bound on sweep retries
  only. Executions can go higher [read]:
  - Broker redelivery of a claimed 0.01 row re-runs it without counting
    (`enrichment.go:415, :435`).
  - A terminal write that fails is nacked (`fork_enrichment.go:137`), so a run
    whose sidecar work already completed can run again.
  - The NATS consumer has `MaxDeliver: 16` and `AckWait: 60s`
    (`internal/engine/nats/nats.go:281`), and every sweep re-publish is a new
    message.
  - After an ingestor crash, the row can be re-run by broker redelivery before
    the stale rule (`EnrichBudget` + 15 min) ever applies.
  - The stale rule re-sends a queued row without counting a retry
    (`enrichment.go:633-637, :673-674`).
  - Conclusion: there is no proven fixed ceiling on executions. No unbounded loop
    was established either.
- **Partial state after a failed run** [read]:
  - Ordinary GROUP: the parent point is inserted (`artifact_enrichment.py:1637`),
    then members are stamped one by one (`:1644`). A failure in between leaves a
    retrievable parent with only some members stamped.
  - Vision GROUP: insert (`:1831`), delete the text twin (`:1836`), then stamp
    members (`:1838`).
  - These mutations survive the failure. No cleanup follows the child call in Go
    (`enrich.go:315`).
  - The next run re-writes the groups. The gateway only admits a member stamp
    that names a group written **by this attempt** (`forkindex/enrichment.go:338`),
    so resuming over an existing parent needs an admission decision (Q9).
- **Interaction with the shared jina runtime:** each sweep retry repeats every
  encode against `jina-hf-runtime` (through `ragflow-go-egress-jina-egress-1`),
  on top of the per-batch retries, without waiting between runs. Production uses
  the same single-request runtime. [read; the egress timeout value was not traced]

### A.3 Lab evidence [obs]

`task` rows in `ragflow_go` (lab MySQL, SELECT only):

| task_type | progress | retry_count | rows |
|---|---|---|---|
| artifact_enrichment | 1 | 0 | 30 |
| artifact_enrichment | -1 | 0 | 7 (lane `capped` with cap 0, and similar) |
| artifact_enrichment | -1 | 3 | 26 |
| visual_graph | 1 | 0 | 1 |
| visual_graph_due | 0 | 0 | 3 |

- Every enrichment document has exactly one row. No loop is visible. The row
  shape cannot show executions that were not counted (A.2).
- **All 26 exhausted rows share one deterministic cause**:
  - The message is `retries exhausted: setup: enrich: the document has N
    inventoried objects, over the sidecar request's bound of 2048`.
  - The rows date from 2026-11-07 22:14 to 2026-11-09 12:35Z.
  - The bound was removed by `e1e2071fe` (2026-11-08 14:05Z).
  - This is defect L1: a deterministic error burnt 3 retries per document.
- **All 26 documents now carry an `artifact_enrichment_version`, while their only
  row is still -1 `exhausted`.**
  - A.1 item 7 shows one possible path (stamp committed, terminal write failed),
    but that is not verified for these rows.
  - Stamp presence alone does not prove current completion. It must be compared
    with each row's expected version and parse generation (Q5).
- **Ingestor logs:** the container restarted about 5 minutes before the probe,
  and there are 0 `fork enrichment ended -1` lines. No transient jina failure has
  been recorded in the lab.

## B. RC-155 counterpart: VRAM held after work ends

### B.1 Measurement, 2026-11-17, one idle probe [obs]

`nvidia-smi --query-compute-apps` (24 576 MiB total, 16 826 MiB used), PIDs mapped
to containers by cgroup:

| pid | MiB | container | process |
|---|---|---|---|
| 1614719 | 8536 | `jina-hf-runtime` (prod, shared) | uvicorn server:app, up 18 d |
| 4137267 | 7116 | `jina-reranker-m0` (prod) | VLLM EngineCore |
| 935281 | 600 | `ragflow_test` (prod) | `api/ragflow_server.py` |
| 935289 | 548 | `ragflow_test` (prod) | `task_executor.py -t common`, restarted about 16.7 h earlier |

No lab process held CUDA memory **at this probe**. The ingestor was idle and had
restarted about 5 minutes earlier. The review did not reproduce this measurement.

### B.2 Lab processes that could hold CUDA

| Process | GPU device | Lifetime | Can it hold VRAM when idle? |
|---|---|---|---|
| Go ingestor (`ragflow_server --ingestor`) | yes: CDI `nvidia.com/gpu=all`, `/dev/nvidia0` [obs] | long-lived | Not by reading: no CUDA or ONNX GPU use in non-test Go code under `internal/` |
| Ingestor Python children (plan, canonical, index, ordinary, enrich, VG) | inherited [obs] | one process per call; `Setpgid` plus a process-group SIGKILL on exit (`internal/visioncanonical/process_linux.go:10-30`) [read]; none present at the probe [obs] | They can use CUDA while running (the vendored `deepdoc/vision/ocr.py`, `vision_retrieval_model.py` and `vision_sidecar/vendor/rag/utils/vision_sparse.py` reference CUDA providers). Release on exit is expected by architecture. **Not verified after an OCR-heavy run** (Q7) |
| API Python workers (`canonical_query/probe/validate/admit/answer.py`, "fork worker ready", `internal/forkquery/worker/pool.go:249`) | **no** device [obs] | long-lived | No |
| Admin and egress containers | no DeviceRequests [obs] | long-lived | No |

Assessment: RC-155's shape (a long-lived executor keeping models loaded) is not
present by architecture. One idle probe is consistent with that. Release right
after GPU work is unverified.

## C. Input shapes × paths: what the lab does today

The paths are the enrichment run (E: `handleForkEnrichment`), the sweep (S:
`SweepRow`), and the marker backfill (M: `ResolveMarker`).

| # | Failure kind | Where it surfaces | Lab behaviour today | Defect? |
|---|---|---|---|---|
| 1 | jina timeout or HTTP 5xx during a GROUP / heading encode, after the batch retries (3×, 2 s/8 s) | child exception → `call.Err` → `retryable` | S re-runs the whole enrichment at the next 30 s tick; after 3 sweep retries, `exhausted` | **L2**: no sweep back-off, no health hold |
| 2 | jina CUDA OOM (seen as a 5xx or timeout) | same as 1 | same as 1 | L2 |
| 3 | jina still down after the sweep retries | `exhausted` | Recovers only with a new parse generation or a config change that yields a different expected version; same-version markers do not re-arm it | **L3** |
| 4 | Deterministic setup error (a bound, bad input) | setup → `retryable` | Burns 3 retries, then `exhausted` [obs: 26 rows] | **L1** |
| 5 | VLM failure after the adapter's 5 retries with back-off, or a malformed reply / crop failure | lane → `lane_failed`, cause `error` | Terminal; the sweep re-queues only `capped`; same recovery as row 3 | **L4** (the cause also mixes deterministic errors) |
| 6 | VLM lane cap reached | lane `capped` | Re-queued once the configured cap exceeds the cap used | no (by design) |
| 7 | Qdrant or gateway backend failure | `call.Backend` → `retryable` | Same as 1 | L2 |
| 8a | Child OOM proven alone in its cgroup (`admission.go:691` conditions) | `ErrChildTooLarge` → `refused` | Terminal, no retry | no |
| 8b | Global or shared OOM, other process death | child error → `retryable` | Same as 1 | L2 (and L1 if the cause is deterministic) |
| 9 | Lease lost or ingestor shutdown | nil terminal → nack | Broker redelivers; the 0.01 row is re-claimed, no retry counted | **L5** (executions not counted) |
| 10 | Re-parse during the run | `document_stale` / abandon | Terminal; the new parse creates its own row | no |
| 11 | Ingestor crash mid-run | row left at 0.01 | Broker redelivery re-runs it, uncounted; otherwise S re-queues after `EnrichBudget` + 15 min as a counted retry | L5 |
| 12 | Heading-prefix re-upsert of an existing chunk | gateway W10 refusal → `refused` | Terminal, possibly after GROUP writes and GC | **L6** (pre-recorded design gap) |
| 13 | Failure after the W8 stamp commits (final progress, serialization, exit, `Finish`) | process error → `retryable`, or nack | Stamp committed; the row ends retryable/exhausted or stays unfinished; S may then supersede it on the version match | L5 / Q11 |
| 14 | Failure partway through a GROUP write | any of 1, 2, 7 | Parent inserted with some members stamped (vision: text twin already deleted) until a later run rewrites it | L2 / Q9 |
| 15 | VRAM held by an idle lab process | n/a | None at one idle probe; not measured after OCR | not established (Q7) |

Severity, for the lab:

- **L2 (medium):** no sweep-level back-off or health hold. Every retry repeats all
  encodes against the production-shared jina runtime during an outage.
- **L3 (medium):** an exhausted row is not recovered at the same expected
  version. The documents stay silently unenriched.
- **L5 (medium):** real executions are not counted. Broker redelivery (up to
  `MaxDeliver` 16 per message) and nacked terminal writes re-run sidecar work
  outside the retry budget.
- **L1 (low to medium):** deterministic errors are labelled retryable. Observed
  26 times (historic bound).
- **L4 (low to medium):** a lane `error` is never retried. The cause does not
  separate exhausted provider retries from deterministic errors. This is an
  existing design choice, not a regression.
- **L6 (medium):** the heading-prefix write refusal. It is pre-existing and
  already recorded in the design (`design.md:623`).

L3 and L4 are existing design choices, pinned by tests. None of L1 to L6 is shown
to be a regression.

## D. Open questions for a design (one-line directions only)

- Q1. Classify the cause: split `retryable` into transient-resource and
  deterministic, using a structured failure code from the child. Keep enough cause
  detail to tell "provider retries exhausted" from "deterministic lane error".
- Q2. Back-off: gate re-queues on row age growing with `retry_count`, or hold them
  while an egress health probe fails. Which fits the "no numeric caps" rule?
- Q3. Same-version recovery: should a recovered runtime, or a same-version
  marker, re-arm `exhausted` rows with a transient cause? Today `rearmRow`
  refuses (`enrichment.go:216`).
- Q4. Should lane `error` rows join the sweep's re-queue kinds when the cause is
  transient (needs Q1)?
- Q5. Compare each of the 26 rows' expected version and parse generation with the
  stored stamp before relying on "exhausted = unenriched". The stamp-after-W8
  path (A.1 item 7) is a candidate cause, not verified.
- Q6. Resume instead of restart: should a retry skip **complete** GROUPs only?
  "Complete" means the parent point, every member stamp, the twin deletion, and
  the remaining GC; whether the point exists is not enough.
- Q7. RC-155: measure VRAM right after an OCR-heavy lab parse to confirm that
  child exit frees it.
- Q8. Execution accounting: count real executions across broker redelivery and
  nacked terminal writes (for example, a per-claim attempt counter), not only
  sweep re-queues.
- Q9. Partial GROUPs: define completeness, and decide how the gateway admits
  member stamps for a parent written by an earlier attempt
  (`forkindex/enrichment.go:338`); otherwise clean up on failure.
- Q10. Same-version recovery path (with Q3): which actor re-arms a failed row at
  an unchanged expected version, and under which lease.
- Q11. Reconciliation when the stamp commits but the terminal write fails or the
  process errors afterwards: should the handler or the sweep finish the row as
  done when the live stamp equals the row's expected version and generation?

## Review response (sol r1)

All seven findings and the impact additions were verified against the code and
applied. None is disputed. Spot checks:

- `nats.go:281` `MaxDeliver: 16`;
- `enrichment.go:216` re-arm restriction;
- `enrichment_marker.go:164` marker clear;
- `admission.go:691` `alone` conditions;
- `artifact_enrichment.py:1637-1644` insert before member stamps;
- `forkindex/enrichment.go:338` attempt-local member stamps, `:193` W10 refusal,
  `:578` W8;
- `task_executor.py:2386` batch retry;
- `chat_model.py:437/447` VLM retry defaults;
- `artifact_enrichment.py:1082-1091` lane error mapping;
- writers at `fork_document_update.go:526`, `fork_vision_settings.go:494`,
  `ingestion_task_service.go:345`, `purge.go:149`.

One refinement, not a dispute: an exception raised inside a single adjudication
(`artifact_enrichment.py:1091-1093`, `except Exception`) also returns `error`,
although its log line says "abstain". So `error` merges the `**ERROR**` replies
(provider retries exhausted) with arbitrary local exceptions. Q1 and Q4 must tell
these apart.
