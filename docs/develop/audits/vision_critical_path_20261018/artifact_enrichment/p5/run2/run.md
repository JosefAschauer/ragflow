# P5 run 2 (2026-11-07): TCM switched; 51 of 55 documents re-parsing at cap 0

Plan `../p5_run2_plan.md` (amending `../../tcm_grouping_plan.md` P5). Operator go 2026-11-07 ("All approved", which
also covers step 5's calls and tokens and the deletion of the `vgflag01` tokens). Binary `13059044`, merge tip
`ace809416`, config md5 `0103b9d1…` (`chat_model: stub`, no cap, no `visual_graph_sweep`). Timeline: `timeline.txt`.

## Step 0 and A0

- Step 0, the neighbour gap, is closed without a paid call (`../vg_flag_on/unit7_build_end.md`): a stub copy of the
  TCM dialog with grounding off admitted `vision_neighbours` 2.
- `vg1` P5 baseline at 12:57: 338,166 (relation 267,534, entity 70,632).
- Preflight: 0 active ingestion tasks, 0 `artifact_enrichment` task rows, sweep off, no cloud forwarder.
- Retrieval baseline `../baseline/pre_r2/` at 12:59-13:03: 13/13 code 0, 30 chunks each.
- **Admission probe re-run after the source-name deploy.** The throwaway was `a3f83fef…` in TCM's tenant, with the
  P5 profile. The Zhou copy `75fef792…` (4,563,432 B) was renamed by SQL to `1d68adfb…`'s WebDAV path. It was
  admitted at 12:58:43 and was **COMPLETED** at 15:27:30: 7,754 chunks, ingestor log 0 errors. The dataset was then
  deleted through the API. Afterwards there were 0 points, no vision collection, no MySQL rows and no MinIO prefix.
- The `vgflag01` tokens were deleted after that: 2 `api_token` rows. The API answers them with 401.
- Backups `*_20261107_pre_p5r2` in `ragflow-go-lab/backups/`, all taken at one quiescent point with the ingestor
  stopped at 15:29:50:
  - MySQL dump: complete, 1.5 MB.
  - Config: md5 `0103b9d1`.
  - Qdrant: the doc-meta, tenant text and TCM vision snapshots, downloaded. Size and sha256 equal Qdrant's for each
    (see the timeline).
  - MinIO: the TCM prefix, 75,290 files and 7,640,587,656 B, equal to the source.
  - Script: `backup_pre_p5r2.sh`.

## Steps 2-3

- **Dataset update (15:32, ingestor stopped):** body `update_body.json`, built from the current profile with
  `parent_child` and `enable_children` removed. Code 0.
  - Exactly `chunk_token_num` 512 → 0 and `artifact_enrichment_vlm_model` 62812a38… → 2c389cc2… changed
    (`profile_before.json` / `profile_after.json`; the raw MySQL `fork_dataset_profile.parser_config` equals the API's).
  - 55 `artifact_enrichment_backfill` markers, one per TCM document.
  - `fork_document_config`: 55 rows, none updated, none carrying an enrichment key.
- **Admission (`POST /api/v1/documents/ingest`, `run: 1, delete: true`):**
  - Admitted: b1 (`1d68adfb…`), b2 (the Yang PDF and the Seem EPUB), r0, r1, r2b, r3b, r4b and r5b. The calls took
    3-144 s. r3b took 144 s and was admitted, so the time includes the purge inside the call, not only the 60 s
    admission budget.
  - Refused, all-or-nothing and without a purge: r2, r3, r4 and r5. Each refusal named one document. Re-sent without
    them.
  - **51 of 55 SCHEDULED; the ingestor started at 15:38.** 2 RUNNING and 49 SCHEDULED after 90 s, ingestor log 0
    errors.
- **Not re-parsed: 4 PDFs over the 128 MiB source limit** ("the source object's N bytes are outside 1-134217728").
  The limit is `maxSource` in `internal/ingestion/forkrun/sidecar.go:33` and `MAX_SOURCE` in `vision_sidecar/canonical.py:21`.

  | doc | size | chunks (512-token, kept) |
  |---|---|---|
  | `f9478b05` Bensky, Materia Medica | 270,257,515 | 2,603 |
  | `69f1d25c` Bensky, Materia Medica (1) | 270,257,515 | 3,318 |
  | `c804462f` Chang, Chinese Materia Medica | 227,171,922 | 1,787 |
  | `99569ec4` Scheid/Bensky, Formulas & Strategies | 198,069,993 | 2,967 |

  They keep their 512-token index and their VG nodes until a code fix lets them through. Their four markers hit the
  same limit in the marker pass ("fork enrichment backfill … canonical transport: resource limit exceeded", 15:38-15:39)
  and ended "attempts exhausted". No enrichment row exists for them, so A3's cap raise cannot re-publish them. TCM is
  mixed-granularity meanwhile. Production parsed all four, so in the lab this is a parity gap and not a data
  property. It needs its own enumeration, review and fix (the limit sits on both sides of the seam), followed by a
  re-parse of the four.

## Stop, ingestor recreate and re-admission (2026-11-07 22:05-22:15 UTC)

- Two documents failed with `runtime_failure:RuntimeError:threading` while the ingestor was at its cgroup
  `pids.max` 512: `16c0ee6c` (range 120-132, 19:52, `pids.events` 100) and `0870d1fe` (range 588-600, 22:05,
  `pids.events` 123). Operator rule (2026-11-07): after a second such failure, stop the parse, deploy the fix, and
  re-admit the rest including the failed ones.
- Stop API on the 43 active documents (`stop_response.json`): 42 at once. One task moved SCHEDULED → RUNNING between
  the read and the write ("status conflict"); a second call stopped it (`stop_response_2.json`). 0 active at 22:06:52:
  6 COMPLETED, 2 FAILED, 43 STOPPED.
- With the workers free, the 6 completed documents' enrichment rows ran at cap 0 (`enrich_rows_pre_recreate.tsv`):
  `4dcff8ae` and `116af3f5` done with 0 groups, `0285b39d` done with 167 groups (0 VLM-formed), `1c50b25c` `lane:
  capped` (A3's work). **`f177f224` (2,997) and `1d68adfb` (8,047) are refused: "inventoried objects, over the sidecar
  request's bound of 2048"** (`MaxObjects` in `forkrun/sidecar.go` `SidecarLimits`, `MAX_OBJECTS` in `canonical.py`).
  That is a third lab bound to enumerate with `maxSource` and the pids limit.
- 22:14:22: ingestor recreated with `pids_limit: 4096` (`4a3e80608`, reviewed sol SHIP): `pids.max` 4096,
  `pids.events` 0, 2 workers started, log scan 0.
- Re-admission (`readmit/`, `run: 1, delete: true`): the 2 FAILED (22:14:52) and the 43 STOPPED (22:15:02-03), all
  code 0. 45 new tasks: 2 RUNNING, 43 SCHEDULED. The calls took 0-1 s, because these documents' old index had been
  purged at their first admission. The 6 COMPLETED documents stay; the 4 over `maxSource` stay out.

## Stop for the D16 deploy (2026-11-08 08:41 UTC)

- From 22:14 to 08:38: 4 documents completed (`0870d1fe` 01:05, `16c0ee6c` 01:13, `20fd2866` 06:16, `5f6a4a59`
  06:24), 0 FAILED, `pids.events` 0 throughout. Both thread-start failures re-parsed clean under `pids_limit: 4096`.
  The pace (about 4 documents in 10 h) projects about 100 h for the remaining 41 documents.
- Operator decision (2026-11-08): deploy D16 (upstream v1.0.0, `handover_r73_d16_deploy.md`) now and resume the parse
  after it, rather than wait for the parse to drain.
- `d16_stop/`: `pre_stop_status.tsv` (4 COMPLETED, 2 RUNNING, 39 SCHEDULED), `active_ids.txt` (41), and
  `stop_response.json` (`success_count` 41, 08:41:07). At 08:41:12: 4 COMPLETED, 41 STOPPED. The last sidecar exited at
  08:42:15. The two RUNNING documents (`1ea7cf83`, `967f553e`) restart from range 0 on re-admission.
- Enrichment of the completed documents is refused by `MaxObjects` 2048 for `0870d1fe` (19,162 objects),
  `16c0ee6c` (14,925) and `20fd2866` (8,410), in addition to `f177f224` and `1d68adfb`. Most TCM documents will exceed
  this bound, so it gates A3, not just two documents.

## Re-admission after the D16 deploy (2026-11-08 08:56-08:57 UTC)

- D16 is deployed (binary `bcd086eb`, marker `v1.0.0.1`, ledger checkpoint "D16"; smoke and the 10-min log scan are
  clean). The ingestor runs with `pids.max` 4096.
- `d16_stop/readmit/` (`run: 1, delete: true`): one document first (08:56:58, code 0, new task RUNNING), then 40 in
  batches `b00..b04`, all code 0. 41 new tasks: 2 RUNNING, 39 SCHEDULED. For status queries, the run window now starts
  at `create_date >= '2026-11-08 08:56'`.

## Throughput: production reranker stopped, sidecar GPU (2026-11-08 10:48 UTC on)

- Operator (2026-11-08): "100h is not acceptable"; "Stop the reranker container and run it on gpu along with fixes
  you propose".
- **10:48:54 UTC: production's `jina-reranker-m0` stopped** (`docker stop`; compose project `rf`,
  `/home/jo/rf/docker-compose.yml`, `restart: unless-stopped`, so it stays down). It had 0 requests in the 30 min
  before. While it is down, production chat rerank and the lab's `answer-rerank` forwarder fail, and so does any rerank
  smoke. GPU memory used went from 15.8 to 8.7 GiB of 24.6. **Restore: `docker start jina-reranker-m0` when the parse
  drains.**
- Where the time goes (task log, 2 workers): parse about 1 min per range, index about 2.5-3.4 min per range. Index
  calls finish back to back, about one every 2.5 min across the lab. Two locks serialize them: the vision runtime lease
  (`fork_vision_runtime`, one range lab-wide, operator decision 2026-10-07) and the tenant lock
  `forkindex_<collection>` over the whole index call (`internal/ingestion/forkrun/sidecar.go:205`). All TCM documents
  share one collection. Production instead runs up to 5 range tasks at once (`MAX_CONCURRENT_TASKS` default 5). Its
  TCM `1ea7cf83` took 2 h 50 min for 167 ranges (read-only `task` query).
- Per vision unit, the index makes one remote `/pooling` call (jina-hf-runtime: a single uvicorn worker,
  `HF_RUNTIME_MAX_BATCH_SIZE=1`, about 0.36 s on the GPU) and then a local sparse encode (`naver/splade-v3-distilbert`).
  The sparse encode takes 247 ms on CPU and 7 ms on the GPU (throwaway lab container); under `isolate("index")` it takes
  5 ms. Both production's and the lab's TCM profiles use `vision_batch_size` 1.

- Phase 1, sidecar GPU: `canonical_bootstrap.isolate` shows the GPU to the canonical and index modes only, and only
  when `/dev/nvidiactl` exists. The ingestor gets the CDI device `nvidia.com/gpu=all`, with memory 20g. Pinned by
  `test_canonical.ResourceLimitTests.test_isolate_shows_the_gpu_only_to_parse_and_index_modes_with_the_device` (lab
  runtime: Ran 51, OK). Two mutants each fail it. Sol review: SHIP WITH FIXES (`review_gpu.md`). Gaps, binding on the
  next steps:
  - F1/F4: GPU memory and host RSS of a CUDA parse are not measured. Workers stay at 2 until live peaks are read; the
    worker count for phase 2 is sized from them. When the reranker returns (about 7 GiB), the headroom shrinks.
  - F2: the Gate V oracle (`harness/oracle_common.py:34-39`, `oracle_compare.py:13-15`) still records on CPU with exact
    sparse equality. Before the next Gate V smoke, give it the same device or use `--sparse bounded`.
  - F3: with `DEVICE=cuda`, the fork's `ocr.py` `load_model` tries `pip install torch`. It fails (the lab venv has no
    pip), OCR stays on CPU, and an `executed` inventory entry remains.
- Phase 1 deployed 11:25 UTC (stop and re-admission in `gpu_deploy/`, 39 documents, all code 0). Sidecars use
  0.6-1.65 GiB of GPU memory and peak at about 3.5 GiB RSS. Throughput 11:27-12:04: 1,966 indexed chunks in
  36.7 min, about 53.6 per minute. The CPU window 10:10-10:40 indexed about 52.8 per minute, so the totals are
  unchanged. Inside an index burst the Jina rate rose from about 60 to about 97 requests per minute, but at 2 workers
  every other minute has no index call (both workers parsing). The vision lease is idle about half the time, so more
  workers would fill it.
- Phase 2 (more than one index call per collection): design v2 `p5_index_concurrency_design.md` (sol BLOCK on v1,
  F1-F7 folded in), implemented in `/home/jo/rf/ragflow_go-p5conc` `4529811e2` (824 PASS, every rule mutation-killed).
  The TCM migration-state row exists with phase `complete`, so ranges qualify for a shared hold. Astra: SHIP
  (`review_slotlock_astra.md`). One Low gap, binding on the next change to `collectionReady`: the shared-schema
  refusal says a re-run escalates to exclusive, but `collectionReady` never compares the text index schema. A drifted
  text index would fail every shared call by name. It does not fire on today's lab collections.
- Phase 2 deployed 12:08-12:10 UTC (`conc_deploy/`): merge `90ed8cd62`; binary `76de98e8` in api, ingestor and admin
  (old binary `ragflow_server.bak-20261108-bcd086eb`); `concurrent_workers: 5`, `index_slots: 3`,
  `vision_slots: 3` (config backup `service_conf.go-lab.yaml.bak-20261108-pre-slots`). Smoke: TCM retrieval code 0,
  30 chunks; log scan 0. 39 documents re-admitted at 12:09:59, all code 0.
- First reading, 12:12:47-12:29:54: 18 index calls, 2,945 indexed chunks in 17.1 min, about 172 per minute. That is
  3.2x the 53 per minute before. 3 documents completed in the first 20 min. Jina reached 171-214 requests per minute;
  GPU 11.0 GiB used, 69% busy. Ingestor 6.1 CPUs, 10.3 of 20 GiB. 0 errors, 0 shared-schema refusals, 0 out-of-memory
  errors.
- 10:54 UTC: I edited `canonical_bootstrap.py` while ranges were RUNNING (rule slip). Without the GPU device, the
  environment stayed identical, and ranges kept indexing.

## Work during the parse (2026-11-08, branch `lab/p5-bounds`, worktree `/home/jo/rf/ragflow_go-p5bounds`)

- RC-124 fixed: `21018c7df` + `9c37b000e` (sol r1 BLOCK: the `cpu` arena-shrink entry fails every CPU run once the
  options apply; r2 SHIP). Reviews `p5_review_rc124_r1.md`, `_r2.md`.
- U1 (`p5_bounds_design.md`): enrich mode has no object-count bound, `e1e2071fe`, sol SHIP (`p5_review_u1_diff.md`).
  forkrun and visioncanonical ok; `test_canonical_enrich` 75 OK; the three mutants killed.
- U2 (source bound): operator chose the admission gate (2026-11-09). Design `p5_u2_gate_design.md` v3 (sol r1 BLOCK,
  r2 SHIP with fixes); code `a1f53ff1c` + `c4338c4e4` (sol SHIP with fixes, astra SHIP on the lock lifecycle).
  Large-source gate above 128 MiB, bound 512 MiB. M (memory measurement) runs after the deploy.
- The parse's tail (2026-11-09): `fb0d696d` ("International Complete Collection", 3.9 MB) has 1,006 pages, 168
  ranges of 6 pages, run one after another in one worker: about 100 s canonical + 40 s index per range, about 6.6 h
  in all, one core busy, GPU 0 %, host load 1.2 on 16 cores. Production parsed it in 4,190 s (2026-10-10), each
  range its own task over 5 executors. The lab runs a document's ranges in order (`runner.go:326, 340`); phase 2 made
  documents run in parallel, not ranges. Operator (2026-11-09): range parallelism within a document is the next
  throughput unit (enumeration, design, review), after the deploy and before the re-admission of the four large
  PDFs.
- After the parse drains (no RUNNING task), in order:
  1. Merge `lab/p5-bounds` into the main checkout (`git diff` the register first; another session edits it).
  2. Build the binary from the merged tree; run each changed mode's help; install by `cp` to `.new` then `mv`;
     recreate api, ingestor and admin together.
  3. Lab-runtime sidecar suite (36 modules); smoke one retrieval per test dataset; log scan.
  4. RC-124 parse-time measurement: one document parsed before (old tree) and after.
  5. Restart production's reranker (`docker start jina-reranker-m0`).
  6. Re-run enrichment of the completed TCM documents (U1), then A3.
  7. U2's measurement M with the 270 MB PDF; range parallelism (enumeration → design → review → code); then the
     other three large PDFs, one at a time.

## Parse drained, P5 bounds deployed (2026-11-09)

- Parse drained 12:3x UTC: 39 of 39 COMPLETED, 0 failed, 0 RUNNING anywhere; the TCM dataset has 55 parsed documents,
  260,162 chunks.
- OCR diagnosis (`fb0d696d` pages 600-606, lab image, one process, scratchpad `prof/`): 43 s, OCR 37 s; every detected
  box recognised although the pages carry a text layer (RC-128, `pdf_parser.py:1722`). With RC-124's options applied
  (default 2 threads) the same range took 65 s: RC-124 was reverted on the branch (`4f950971a`, `fd421a026`) and the
  thread count goes into its measurement (register RC-124).
- Merge `e7f122f31` (U1, U2). Binary `7d78f807…` built from the merged tree (`build-p5conc`, `build.sh --go`); help
  for ingestor, api, admin (usage, exit 1); previous binary `76de98e8…` kept as
  `backups/ragflow_server.pre-p5bounds-20261109`; installed by `cp .new` + `mv`; api, ingestor, admin recreated; all
  three run `7d78f807…`, 0 restarts.
- Production's `jina-reranker-m0` started again (`docker start`).
- Smoke 4/4: TCM 10.2 s, Psychology 3.8 s, music 1.4 s, 30 chunks each; TCM reranked 33.9 s, top 0.996, no fallback.
  Log scan (15 min, all three): `byte drift|traceback|panic` 0, `error` 0.
- Range-parallelism enumeration: `p5_enum_range_parallelism.md` (for review).
- Lab-image sidecar suite (35 modules, 3 containers at a time): 33 OK; `test_q1e_window` 19 failures (no docker in
  the container, expected as at D16); `test_q1e_servers` 1 failure (window drain `inflight` 1 vs 0) that passed alone
  twice (OK, skipped=2): a timing flake under parallel load, not a regression.
- RC-128 comparison (6 born-digital TCM books, 6 middle pages each; scratchpad `prof/cmp_*.json`, `score.py`): the
  one-line flip (pass the page characters for English) halves the time but loses 20-27 % of the words on three books
  (DeepDOC fits the text layer into OCR-detected boxes and drops characters outside them, `lefted_chars`), while it
  removes OCR's lost-space errors on the others (Sun 12 % → 0 %). Operator (2026-11-09): born-digital pages use their
  own text layer, pages carrying an OCR layer are re-OCRed, and every PDF parsed under the English rule is reparsed.
  A3 and the enrichment re-run wait for that reparse.
- **RC-128 fixed and deployed (2026-11-09, `d8bec8312`; `../../rc128/`):** design v3 (sol rounds 1-2), code review
  SHIP WITH FIXES (fixed), pins 30, mutants 26/26, measured 100 % layer recall and 4-9× faster on seven born-digital
  books under DeepDOC.
- **Correction:** the comparison above and the `fb0d696d` OCR profile forced `layout_recognize: DeepDOC`. Every TCM and
  Psychology PDF is configured for Docling (lab `fork_document_config`, production `document.parser_config`), and
  `DoclingParser` never reaches the DeepDOC OCR path. RC-128 therefore does not explain the TCM parse time, and TCM
  and Psychology need no RC-128 reparse; A3 and the enrichment re-run no longer wait for it. The lab's DeepDOC PDFs
  are the 7 in music. What makes Docling ranges slow is open (measure on the real Docling path first).
- **RC-128 music reparse (2026-11-09, `../../rc128/reparse/record.md`):** 7/7 COMPLETED after the word-space fix
  `0b75f3e2e`; 640 → 681 chunks; smoke 4/4; sidecar suite 35/36 (`test_q1e_window` needs the docker CLI).
- **Docling range time vs production (2026-11-09, read-only `task` query, production `rf-mysql-1`):** production
  finished `fb0d696d`'s 168 ranges 4,188 s after admission with at most 5 executors, so at most 4,188 × 5 / 168 ≈
  125 s per range end to end (parse, embed, index); completions 22-35 s apart. The lab took about 140 s per range
  (100 s canonical + 40 s index). Per range the lab is within about 12 % of production's upper bound; the 6.6 h
  against 70 min is the lab running a document's ranges one after another. The TCM slowness is therefore range
  parallelism (the next throughput unit, `p5_enum_range_parallelism.md`), not a Docling regression. Not measured:
  the per-range split inside production (its tasks carry the document's admission time as `begin_at`).

- **Range look-ahead deployed (2026-11-09, merge `1433c17c7`; design `../../p5_range_parallel_design.md` v3):** sol
  design r1-r2; code review sol r1 + astra concurrency pass + sol r2, all findings fixed; mutants killed
  (`p5_range_parallel_mutation.md`). Binary `f3c5c140…` built from the merged tree (`build-rangepar`, `build.sh --go`);
  help for api, ingestor, admin (usage, exit 1); previous binary kept as `backups/ragflow_server.pre-rangepar-20261109-*`;
  installed by `cp .new` + `mv`; api, ingestor, admin recreated, 0 restarts, all on `f3c5c140…`. Smoke 4/4 (TCM
  reranked 20.7 s, top 0.996), log scan 0. Defaults `fork_sidecar.canonical_parallel` 1 and
  `canonical_lookahead_slots` 0: runs stay sequential until measurement M sets them. Two forkrun `-race` failures
  (`TestIndexReturnsTheGatewayCacheRefusals`, `TestIndexChecksTheResultsTOCAgainstTheAdmittedPoint`, "lease lost")
  fail identically before the change (lab test defect, open).

## Next

- The re-parse runs on v1.0.0. The watcher stops on the first FAILED document, which then gets a per-document fix (OCR
  language, after P1).
- Before A3: enumerate, review and fix the `maxSource` 128 MiB and `MaxObjects` 2048 bounds, then re-run enrichment.
- Enrichment re-run gap (2026-11-09, operator: handle inside A3): 26 TCM enrichment rows ended `retries exhausted`
  on the old 2,048-object bound that U1 removed (`0870d1fe 16c0ee6c 1d68adfb 1ea7cf83 20fd2866 406660ae 40a0dbb2
  40c7f184 5dac3976 65cc3947 69087513 77c108b5 80b4955b 81f98549 967f553e 98f51b90 9a20eeb8 9af98282 a55fc4cc
  cc353c52 d1364529 db153a21 f177f224 f437e7c3 f6cb7139 fb0d696d`). Nothing re-runs them except a re-parse or an
  enrichment-key change (`forksettings.EnrichmentKeysChanged`: enabled, VLM model, heading prefix); A3's call cap is a
  server setting and marks nothing. A3 gets its own reviewed re-run step for them.
- Then A3: the dry run, the capped-row listing, the P4 cloud setup with the raised cap (the operator's go is
  given), the revert checklist, smoke, and the first gold-set comparison against `pre_r2`.
- Then the sweep on, the one TCM build, and the second comparison (P5's result).
- 2026-11-10 measurement M (`p5_range_parallel_measurement.md`, raw `p5_measurement_m/`): look-ahead takes the index
  idle time from 41 s to 0 per range (24 ranges 2,210 s → 1,314 s at K=2, C=1; K=3/4 add memory, no speed). Docling
  canonical children use up to 1.6 GiB GPU memory each, which the design did not count: with five documents (3,2)
  failed two documents on CUDA OOM and (2,1) left under 140 MiB free. Deployed stays K=1, C=0; K=2, C=1 waits for a
  GPU-memory bound on look-ahead slots.
- 2026-11-10 child budget deployed (merge `ec50787d8`, design `p5_lookahead_gpu_bound_design.md` v3): binary
  `40983357…` in api, ingestor, admin (0 restarts; backup `backups/ragflow_server.pre-budget-20261110-f3c5c140`);
  smoke 4/4 (TCM reranked 20.7 s, top 0.996), `byte drift|traceback|panic` 0. Config unchanged: K=1, C=0 (sequential),
  B default 5. Next: M2 at K=2, C=1.
- 2026-11-10 M2 (K=2, C=1, B=5; `p5_lookahead_budget_m2.md`): 9/11 gates pass, every document COMPLETED, no CUDA OOM,
  1 preemption reran cleanly (G-e not hit). Fails as written: staggered 6 children for 31 s (the 6th is a plan call,
  outside the budget by design, no GPU memory: gap G-f); loaded one 1 s sample 23,379 MiB > 23,089 with no look-ahead
  running (5 runs fill B; gap G-a); loaded per-range +0.1 to +0.7 s vs M's control. Config restored byte-exact,
  dataset deleted (0 rows/points/objects). Still K=1, C=0 pending the operator.
- 2026-11-10 13:14Z look-ahead enabled (operator, after M2): lab config `fork_sidecar` canonical_parallel 2,
  canonical_lookahead_slots 1, canonical_lookahead_children 5 (sha `88bf101e…`, backup
  `service_conf.go-lab.yaml.pre-lookahead-20261110` = `502ce27e…`); ingestor recreated with 0 active tasks, startup dump
  shows the three keys, in-container sha equal; smoke 4/4 (TCM reranked 20.4 s, top 0.996), `byte drift|traceback|panic` 0.
