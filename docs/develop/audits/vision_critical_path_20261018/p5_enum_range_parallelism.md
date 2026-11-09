# Enumeration: running one fork document's ranges concurrently (P5, 2026-11-09)

Enumeration only (no design). Read-only sweep of `lab/p5-bounds` (now merged, `e7f122f31`) by the explorer agent,
saved by the main agent. "(~)" marks lines placed by reading order; INFERRED marks code-shape inferences.

Context: `fb0d696d` (1,006 pages, 168 ranges of 6 pages) took about 6.6 h in the lab, ranges in order in one worker;
production parsed it in 4,190 s, each range its own task (`run2/run.md`, "The parse's tail").

## Impact checked

- CodeGraph: `callers Run` (only non-test caller `service/fork_document.go:241`), `callees Runner.run`,
  `callers HoldRunLease` (7), `callers HoldLease` (4), `callers holdLargeSource` (Run, Queue).
- Method values and closures by grep (Serena not run): `GetObject: r.Store.GetObject`, `Get/Set: r.LLMCache.*`,
  the `Status` and `CurrentGeneration` closures in `indexRange`, `CollectionLock`/`VisionLock`/`LargeSourceLock`
  closures (`fork_document.go:104-130`), `kvrocksLLMCache{}`.
- Production read: `rag/svr/task_executor.py`, `task_executor_limiter.py`, `api/db/services/task_service.py`,
  `document_service.py`. The Python canonical and index code and the Jina runtime were not read.

## 1. Run flow

Once per document: run identity and profile checks, tenant defaults (`runner.go:240-257`); large-source gate
(`:258-263`); one source read and size check (`:274-281`); one sha256 + base64 (`:284`); DocumentConfig (`:285`);
one plan call (`:291`); runOnlyChecks (`:296`); admitModels (`:306-313`); ledger read and purge of any prior run
(`:318-332`); zero ranges → `ErrNothingToParse` (`:334-342`); all ledger rows created before any range
(`:345-353`); `progress.Total(2 × ranges)` (`:355-357`); Output init with the enrichment verdict and settings
generation (`:359`).

Per range, in order, interleaved (`for i, rng := range plan.Ranges`, `:360`): forkTask (`:361`); canonicalRange — a
Canonical child with the full request (base64 source included), then RecordObject then PutObject per object
(`:362, 398-449`); Step "canonical a-b"; indexRange (`:369, 618-669`; vision ranges carry Source, ObjectKeys,
VisionModelConfig; TOC ranges the chat model; live Status reader); Index (`sidecar.go:173-270`); CompleteRange
(`:373`); Step "index a-b"; ChunkCount/TokenCount sums plus TOC counts (`:383-389`); `foldMetadata` in range order
(`:391-393`, `metadata.go:22-33`).

After the loop (outside forkrun): `createEnrichmentRow` once with the plan's verdict; `forkPipelineResult`; one
`docState.apply` (merge metadata, absolute counts; `doc_state.go:59-88`).

Values carried between ranges: ChunkCount/TokenCount (commutative); Metadata (ordered fold, not commutative; L21,
`metadata.go:9-19`); ledger rows (completed one at a time); per-range DocEnabled via the live Status reader
(`TestRunnerReadsAvailabilityPerRange` depends on call order); the settings generation (read once, fenced per index
call under the tenant lock); the shared Kvrocks LLM cache; the vision settings record (written by the first vision
range under an exclusive tenant hold while the collection is not ready, `sidecar.go:324-340, 464-486`); model
configs (once); object inventory (per range). No range reads a later or earlier range's output (INFERRED for the
Python side).

## 2. Locks and leases

| Lock | Key, scope | Slots, wait | Where |
|---|---|---|---|
| Run lease (L24) | `forkrun_<doc_id>`, whole run | single; TTL 5 min, renew 1 min, wait 1 s | `fork_document.go:280-298`, `lease.go:28-45` |
| Large-source gate | `fork_large_source`, lab-wide, docs > 128 MiB | 1; wait 48 h | `large_source.go`, `runner.go:258` |
| Vision runtime lease | `fork_vision_runtime`, per vision index call | `vision_slots` (default 1); wait IndexBudget | `sidecar.go:173-199` |
| Tenant index lock | `forkindex_ragflow_<tenant>`, every index call | `index_slots` (default 1); shared only when > 1 and the collection is ready; exclusive = intent + 8 slots | `sidecar.go:313-345`, `slot_lock.go` |

Order: run lease → gate → vision lease → tenant lock. Canonical takes no lock (only the index stage and the vision
render are serialized). A fresh dataset's first ranges take the exclusive path and serialize until the collection is
ready (INFERRED). Several vision waiters can starve one into `ErrVisionRuntimeBusy` (`sidecar.go:82-87`).

## 3. Ledger rows (`entity.Task`, task_type '')

CreateLedger (all rows, one transaction, `runner.go:350`); CompleteRange after the range's index (`:373`); no write on
failure; Ledger() read at run start only for "any prior row → purge" (`:318-332`); purge sweep candidates
(`fork_document.go:335-349`); purge deletes the rows (`purge.go:146-153`). No range-level resume: any prior row
purges and restarts from range 0; a lost lease ends the run for redelivery. The digest is written, never read.

## 4. Progress

`Total` = 2 × ranges; one Step per canonical and per index, named by bounds; the sink is safe for parallel callbacks
and keyed by name (`progress_sink.go:53-54, 78-79, 161-186`). Overlapping ranges with equal bounds would collide on a
name (INFERRED: marked done early).

## 5. Resources per call

Plan, Canonical and Index are each a fresh child process (`caller.go:66-85`, `process_linux.go:10-29`); Index also
serves a loopback gateway (stop timeout 150 s). Each canonical request carries its own base64 copy of the source
(~1.33 × source, INFERRED), vision index requests again. Budgets: plan 170 s, canonical 81 min, index 3 h 1 min.
Ingestor workers: 5 in the lab (one document per worker). The Jina runtime is out of process (production's
jina-hf-runtime).

## 6. Production

Ranges: PDF page windows, `page_size` default 12 (`task_service.py:665-702`); one row per window, bulk insert, each
its own Redis message (`:704-848`); non-vision documents reuse finished rows with a matching digest
(`:779-800`). Per executor `MAX_CONCURRENT_TASKS` default 5 (`task_executor_limiter.py:20-24`); chunk/embed limiter
1. Per-task progress "Page(a~b)"; a hard failure cancels the siblings (`task_executor.py:268-301`). Chunk credit
per task; TOC per task; metadata merged per task under a document lock in finish order (`:2112-2131`). Document
progress is the mean over rows; finished when all rows ≥ 1, DONE when all complete (`document_service.py:1685-1771`);
any bad row purges the document (`:1786-1806`); enrichment queued after DONE.

## 7. Tests that pin order

`TestRunnerIndexesEachRangeAndFoldsMetadata` (`runner_test.go:348-388`), `TestRunnerReadsAvailabilityPerRange`
(`:428-436`, fake statuses consumed per call), `TestFoldEqualsApplyingEachRangeInTurn` (`:463-485`), purge/ledger
order tests (`:527-568`, `:577`), TOC per-range tests (`toc_test.go:143-264`), vision per-range tests
(`vision_test.go:50, 201, 630-660`), `TestVisionSlotsAdmitConcurrentRanges` (the only concurrent-range test, at the
Index level, `index_slots_test.go:303-334`), `TestForkRedeliveryAfterCountsDoesNotDoubleCount`
(`fork_redelivery_test.go:228-236`), `TestLostForkLeaseLeavesTheTaskForRedelivery` (`fork_document_test.go:257`).

## Open questions

1. Are canonical chunk ids range-scoped and independent of earlier ranges (Python side not read)?
2. Does canonical for range k need anything from range k-1 (Go passes only the task map and source)?
3. Step-name uniqueness for overlapping configured ranges.
4. Failure semantics: Go stops at the first range error; production cancels siblings. In-flight calls on failure?
5. Memory: each concurrent call carries its own base64 source copy (up to ~683 MiB at the 512 MiB bound).
6. Vision-lease starvation with several vision ranges waiting.
7. Object inventory `task_id` is first-wins; matters only if a purge keys on it (not checked).
8. Production's executor count (5 processes observed in `ragflow_test`, 2026-11-09).
9. Whether `vision_slots` > 1 is safe for the Jina runtime's own concurrency.

## Finding outside this enumeration (main agent, 2026-11-09)

Per-range parse time is dominated by OCR on English pages that have a text layer: `pdf_parser.py:1722` passes no page
characters when the document is mostly English (`chars = self.page_chars[i] if not self.is_english else []`), so
every detected box (76-85 per page on `fb0d696d` pages 600-603) goes to text recognition; OCR was 37 of 43 s for
pages 600-606. Same line in production (upstream, 2025-03). Pending an operator decision.

Correction (2026-11-09): that profile forced DeepDOC; `fb0d696d` and every TCM PDF parse with Docling, which never
reaches `__ocr`. RC-128 is fixed for DeepDOC PDFs (register). Docling range time (read-only production `task` rows,
`run2/run.md`): production at most 125 s per range on average (4,188 × 5 / 168; per-range split not measured), the lab about 140 s; the gap is
range parallelism, which this enumeration serves.

## Corrections after sol review r1 (2026-11-09, `p5_review_enum_range_par_r1.md`; NEEDS FIXES, all findings verified)

These supersede the sections above where they differ.

- **Canonical shared filesystem (§1, §5, Q2; High).** Every canonical child writes the source to
  `DOCLING_OUTPUT_DIR=/tmp/docling/<source file name>` and deletes it in `finally` (`canonical_bootstrap.py:224,
  292-307`; `docling_parser.py:1363-1374, 1528-1536`; `naive.py:416`). `/tmp` is one 1 GiB tmpfs shared by every
  child of the ingestor. Two ranges of one document running at once write and unlink the same path; large sources
  can fill the tmpfs. Two same-named documents in different workers share the path today (pre-existing).
- **Ledger rows (§3; High).** The index gateway reads and replaces each row's `chunk_ids` (checkpoint path and TOC
  append), keyed by the row's own task id; compensation restores the prior value, SQL NULL included
  (`forkindex/state.go:128-184, 277-284`; `forkindex/sql.go:47-75`; wired `fork_document.go:98`). "No write on
  failure" is wrong.
- **Index failure path (§1-§3, Q4; High).** On failure an Index call stops the gateway and drains in-flight writes,
  then compensates: deletes the point ids it journalled (text and vision collections), removes objects it put,
  restores the checkpoint. Compensation is skipped when the drain fails or a lease is lost; the document purge then
  owns cleanup. The sidecar's rollback route can delete the attempt's canonical objects (`sidecar.go:245-308`;
  `forkindex/state.go:188-210, 252-331`).
- **Shared identities across ranges (§1, Q1; Medium).** Chunk ids hash content, doc, positions and
  `"<from_page>:<index>"`: independent of earlier ranges, but equal for repeated ranges with the same start page
  (production emits overlapping ranges such as [0,12] and [0,6], `runner_test.go:439`). Vision page-unit ids depend
  on doc and page only; the TOC point id on TOC content and doc_id; object keys repeat when a chunk id repeats
  (`chunk_service.py:244, 283-285`; `chunk_identity.py:22-37`; `task_executor.py:1495-1498, 2343`;
  `forkindex/toc.go:63`; `store.go:73-77`). Sequentially last-writer-wins is deterministic; concurrently it is not,
  and one range's compensation can delete another range's points or objects.
- **Object inventory (§1; Medium).** Also written by the vision `PutObject` closure during index
  (`runner.go:672-690`), read by `GetObject`; the vision settings record is read by `collectionReady` and
  `earlySettingsCheck` (`sidecar.go:198-210`). Inventory is unique on (doc_id, bucket, object_key);
  `task_id` is not in the key and no reader keys on it (Q7: purge by doc_id `purge.go:75-80, 146`; forkquery by
  kb/bucket/key `forkquery/gateway.go:719-722`; user delete `admin/user_delete.go:1043-1046`).
- **Locks inside the run, outside the range path (§2; Medium).** Prior-run purge: publication fence and detach mutex
  (`purge.go:166, 224`). `docState.apply`: document metadata lock `doc_metadata_<doc_id>` (fail-open, 60 s lease,
  30 s wait; `doc_state.go:90-96`, `metadata_lock.go:18-24`). Count write: the document row `FOR UPDATE`
  (`document_crud.go:158`). The large-source gate is released before `docState.apply`.
- **Progress (§4, Q3; Low, pre-existing).** Steps are keyed by name; ranges with equal bounds under-count (two equal
  ranges stay at 50 %), not "done early" (`progress_tracker.go:57-62, 97-111`). Every step also writes a lifecycle
  row and a flusher mirrors progress into the document row (`progress_sink.go:127, 168-171`).
- **Tests that pin order (§7; Medium).** Add `TestRunnerReadsASmallSourceWithoutTheGate` and
  `TestRunnerHoldsTheGateAroundALargeSource` (`large_source_test.go:112-147`, exact canonical/index interleaving, no
  second canonical after a failure), the record/put pairing in `TestRunnerIndexesEachRangeAndFoldsMetadata`
  (`runner_test.go:366-370`), `TestRunCarriesTheSettingsGeneration` (`settings_fence_test.go:74-92`), the manual
  `recordingStore.PutObject` (`record_manual_test.go:110-120`). The shared fakes `fakeSidecar`/`fakeStore` mutate
  slices and maps without a mutex (`runner_test.go:71-125, 173-209`): a concurrent test races. Not range-order pins:
  `TestLostForkLeaseLeavesTheTaskForRedelivery`; `runner_test.go:505-577` pins purge-before-ledger.
- **Production (§6; Low).** A document is settled when no row is in progress [0,1); a failed row (-1) counts as
  settled; the purge decision is `document_service.py:1723-1785`.
- **Resources (§5; Low).** Canonical children may use the GPU and load parser models, share the ingestor cgroup and
  the tmpfs; the large-source gate bounds documents, not the ranges inside the gated document.

### Open questions answered

1. Chunk ids: range-independent, not unique per range task (above).
2. Range k needs nothing from k-1: the metadata base read returns `{}` (`canonical.py:288-304`), the task map is per
   range (`runner.go:755-766`); only the shared Docling file couples them.
3. Step names collide only for equal bounds; ledger ids differ by ordinal (`runner.go:779-781`).
4. Today no siblings exist: first error returns (`runner.go:360-375`); Index drains and compensates (above);
   cancellation kills the child's process group (`process_linux.go:10-29`); the FAILED run is purged by the sweep
   (`fork_document.go:335-349`). Sibling policy is a design decision.
5. One base64 string per run (`runner.go:284`), but each canonical and vision index request marshals its own copy
   (`runner.go:403-405, 646-653`): ~683 MiB per call at the 512 MiB bound, plus the child's decoded copy. Peak RSS
   not measured.
6. Vision-lease starvation possible: slot acquisition polls, not fair (`slot_lock.go:52-115`); after `VisionWait`
   the range fails with `ErrVisionRuntimeBusy` before any index write, canonical objects possibly already stored.
7. Inventory `task_id`: no reader keys on it (above).
8. Production executors: not answerable from code; `MAX_CONCURRENT_TASKS` 5 is per executor process; read-only
   `docker top ragflow_test` showed one common, one graphrag and one visual-graph executor.
9. `vision_slots` > 1: the Jina runtime serializes forward passes (one uvicorn worker, sync encoders,
   `ragflow_p1 docker/jina_runtime/server.py:273-279`), so more slots queue; throughput and memory unmeasured.
