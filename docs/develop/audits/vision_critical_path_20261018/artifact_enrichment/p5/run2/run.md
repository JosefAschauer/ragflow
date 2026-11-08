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

## Next

- The re-parse runs on v1.0.0. The watcher stops on the first FAILED document, which then gets a per-document fix (OCR
  language, after P1).
- Before A3: enumerate, review and fix the `maxSource` 128 MiB and `MaxObjects` 2048 bounds, then re-run enrichment.
- Then A3: the dry run, the capped-row listing, the P4 cloud setup with the raised cap (the operator's go is
  given), the revert checklist, smoke, and the first gold-set comparison against `pre_r2`.
- Then the sweep on, the one TCM build, and the second comparison (P5's result).
