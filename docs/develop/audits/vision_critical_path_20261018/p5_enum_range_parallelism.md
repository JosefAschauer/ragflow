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
`run2/run.md`): production ≤ 125 s per range end to end over at most 5 executors, the lab about 140 s; the gap is
range parallelism, which this enumeration serves.
