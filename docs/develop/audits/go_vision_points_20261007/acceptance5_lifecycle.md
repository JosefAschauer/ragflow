# Gate V acceptance 5, vision lifecycle live - 2026-10-07

Verdict: 7 of 8 checks PASS. Check 6 (and the "by name" half of check 8) PASSES the observable end state but FAILS the
"named reason" criterion for gateway refusals (defect D-1 below). No product, vendor or harness code was changed. Not committed.
Binary and lab server as left by acceptance 3 (b261b0749 line, containers up 16 min at start). Production untouched.
The three gv-o2-* datasets and the Gate D documents were not touched. One vision range at a time throughout (runs were strictly serial;
`fork_vision_runtime` lease key absent and zero non-terminal `ingestion_task` rows at the end).

Scratch (all drivers and raw outputs): `/tmp/claude-1000/-home-jo-rf-ragflow-go/06dd5f99-6e6d-479d-ae7f-eae824cfe474/scratchpad/a5/`
(`a5ctl.py` API driver on top of `d6_lab.py`, `a5state.sh` per-document readback, `qs.py`, `ds_state.sh`, `legacy.py`, `cancel_mid.py`,
`flip.sh`, `poll.py`, `c*.txt` raw evidence, `mkcfg.py` = acceptance-3 `mkcfg2.py` plus task_page_size/quantization/vision-off parameters).

## Setup (same for every run)

Real path: API (`d6_lab.py`-style login/upload/parse) -> NATS -> ingestor -> sidecar -> gateway -> Qdrant/MinIO. Conquest PDF (41237184 bytes,
sha as acceptance 3), Docling, pages `[[97,101]]` = one range (96,100] (4 pages: 6 chunks, 10 vision units) unless noted. Configs written by
SQL exactly as acceptance 3 (`fork_dataset_profile.parser_config`, `fork_document_config`): the vision settings listed in
`acceptance3_o2_docling.md`, `vision_search_stages` 2, `vision_quantization` int8 unless noted. Tenant `b6d5c4fe0e4445399d07b8102c27d857`.
Readback per step: MySQL (document, ingestion_task, ledger = `task` rows, `fork_object_inventory`, `fork_document_config`,
`fork_dataset_profile.vision_settings`, kb counters), Qdrant (text `ragflow_<tenant>`, per-dataset `..._<kb>_vision`, legacy
`ragflow_<tenant>_vision`, `ragflow_doc_meta_<tenant>`), MinIO (`ragflow-go/<kb>/`).

Datasets created (all deleted at the end, see Cleanup): `gv-a5-text` 8e1ec4c6..., `gv-a5-life` 09c972b9..., `gv-a5-cancel` 4472f564...,
`gv-a5-bin` 1c2ed520..., `gv-a5-fail2` a4878ffd..., `gv-a5-badmodel` 27a77b21....

## Results

| # | Check | Result |
|---|---|---|
| 1 | Ingest with vision | PASS |
| 2 | Rerun with delete | PASS |
| 3 | Status toggle (single and batch) | PASS (per-dataset and a lab-built legacy collection) |
| 4 | Document delete | PASS (also with legacy points) |
| 5 | Cancel mid-vision | PASS |
| 6a | Forced failure, first range of a 2-range document | end state PASS; reason not named (D-1) |
| 6b | Forced failure, later range of a 2-range document | end state PASS; reason not named (D-1) |
| 6c | Invalid `vision_retrieval_id` (extra, Go-side refusal) | PASS, reason named |
| 7 | Dataset delete | PASS |
| 8 | Settings record, changed `vision_quantization` | refused (end state PASS), not named in the failure message (D-1) |

### 1. Ingest with vision (dataset gv-a5-life, doc 56713b02...)

Text-only baseline first (`gv-a5-text`, same config with `enable_vision_rag` false, doc 8f7616aa...): COMPLETED, chunk_num 6, token_num 1313,
kb counters 1/6/1313, 6 inventory rows, bucket 7 objects (source + 6 canonical), no vision collection, `vision_settings` NULL; 130.1 s.

Vision run (`c1_run.txt`, `c1_state.txt`): `parse` 12:13:25, COMPLETED 141.3 s (parse 86 s, index+vision 54 s; log "Page(97~100): 6 chunks" 12:14:53,
"indexed 6 chunks" 12:15:47, "Task completed" 12:15:48).
- document: status 1, progress 1, chunk_num 6, token_num 1313; kb counters 1/6/1313 -> equal to the text-only counts.
- Qdrant text 6 points (available_int 1); vision collection `ragflow_b6d5c4fe_09c972b9_vision` holds 10 points of the document, all `available_int` 1
  (scope: 4 page, 6 region), 10 distinct `img_id`s; legacy collection absent.
- ledger `(96,100)=1`; `fork_dataset_profile.vision_settings` =
  `{"vision_quantization":"int8","vision_retrieval_id":"jinaai/jina-embeddings-v4@jina-runtime@HuggingFace","vision_sparse_mode":"sentence_transformers","vision_sparse_model_id":"naver/splade-v3-distilbert"}`.
- MinIO bucket 13 objects = source + 12 inventoried keys; the 12 inventory keys equal the 12 non-source bucket keys exactly (6 canonical,
  6 vision JPEGs, 2254 B to 128058 B); every vision `img_id` (`<kb>-<key>`) resolves to a stored object.
(Same counts and ids on the later runs of gv-a5-life doc A, gv-a5-bin, gv-a5-fail2 range 1.)

### 2. Rerun with delete (`POST /api/v1/documents/ingest {"run":"1","delete":true}`, same document)

Before: 13 objects, vision keys' mtimes 12:15:39, canonical 12:14:52. Immediately after the call (+4 s, run RUNNING): document chunk_num 0/token_num 0,
kb counters 1/0/0, text 0, vision points 0 (collection kept, total 0), inventory 0, ledger NULL, bucket 1 object (the source only, mtime 12:13:20 unchanged).
After COMPLETED (129 s): chunk_num 6, token_num 1313, text 6, vision 10 (`available_int` 1), inventory 12, bucket 13 objects with all 12 derived keys
re-stored (mtimes 12:17:29-12:18:16, newer than before), kb counters 1/6/1313, text collection total 311 (no duplicates), vision collection total 10.
Keys and ids are deterministic, so "old gone" is proven by the empty intermediate state and the new mtimes. PASS.

### 3. Status toggle (`c3.txt`, `c3_legacy.txt`)

Single (`PATCH /datasets/{id}/documents/{doc} {"enabled":N}`) and batch (`POST .../documents/batch-update-status`), each direction, 2-3 s apart:
SQL status 1 -> 0 -> 1 -> 0 -> 1; text points `available_int` follow 1/0/1/0/1 and the 10 per-dataset vision points follow identically (all 10 flip each time,
no partial state). The fork-profile lab had no legacy collection, so a legacy collection `ragflow_<tenant>_vision` was created by hand for this
check (3 points: A1 with `doc_id` + `kb_id`, A2 with `doc_id` only, B1 another document and kb): A1 and A2 flip with the document in both APIs and both directions,
B1 stays 1 throughout. (Legacy collection dropped at the end.) PASS.

### 4. Document delete (`c4.txt`, `c4_legacy.txt`)

Doc 56713b02...: before: text 6, vision 10, inventory 12, ledger 1 row, doc_config 1, bucket 13. `DELETE .../documents` -> `{"deleted":1}`; at +5 s and at +45 s: document row gone,
text 0, vision 0 (collection kept and empty, total 0), inventory 0, ledger NULL, `fork_document_config` 0, doc meta points 0 (checked by `id`), kb counters 0/0/0,
bucket 0 objects (source included). The dataset's `vision_settings` record is kept with the profile (collection still exists). Everything was already
gone at +5 s (the purge is synchronous on delete; no sweep needed). With legacy points (C1 with kb, C2 without kb, B1 of another document): both of the document's legacy
points deleted, B1 untouched; text 0, vision 0, inventory 0, bucket 0 at +40 s. PASS.

### 5. Cancel mid-vision (gv-a5-cancel, doc d8b4bf2c...; `c5_run.txt`, `c5_t0.txt`, `c5_sweep.txt`)

`cancel_mid.py` started the run and watched the dataset vision collection every 0.25 s: first points seen at 135.5 s after start with `points_count` 8 (first encode batch
written; the 10-unit range was therefore in its vision step, index call not returned). `DELETE /datasets/{id}/chunks` (stop) was sent; by the time the same process re-read Qdrant
the collection held 10 points (the vision step had just finished its second batch), and the document reached STOPPED 1.0 s after the stop returned.
- right after stop (12:22:48): document status 1/progress -1/chunk_num 0, ingestion_task STOPPED, task log "Task stopped by user." (12:22:47), text 0, vision 0 (compensated
  within the second), ledger `(96,100)=0` and 12 inventory rows still present, bucket 7 objects (source + 6 canonical; the 6 vision JPEGs already removed).
- first sweep read, 12:23:16 (+29 s): ledger NULL, inventory 0, bucket 1 object (source only), text 0, vision 0, doc meta 0; same at +50/+70/+90 s. `fork_document_config` row kept
  (document still exists). Nothing of the document remains except the source and its config, which belong to the surviving document. PASS.
Caveat: the stop landed at the tail of the vision step (8 -> 10 points), so a stop earlier in the step (before any upsert) was not separately sampled.

### 6/8. Settings record refusal and forced failures

Method: the code-defined settings-record refusal (`sidecar.go` `visionSettingsGate` -> `VisionSettingsMismatch`, R3-4) against a vision collection that exists. No product change.

**6a + 8 (gv-a5-life, 2-range doc B 60afa32c..., `c8_*.txt`, `c68_poll.txt`):** doc A (int8, 1 range) COMPLETED first (collection exists, record int8, 10 vision points).
Then the dataset profile and doc B were set to `vision_quantization` binary, pages `[[97,105]]`, `task_page_size` 4 (ranges (96,100], (100,104]).
- Control: binary on a fresh dataset (`gv-a5-bin`, doc fa6ce9a2...) COMPLETED with 6 chunks/1313 tokens/10 vision points and record `binary`, so binary itself is supported and the failure
  below is the record mismatch, not the value.
- Doc B: FAILED at 12:29:51, progress 0.25, log "Task failed: fork profile: range 96-100: index: canonical transport: processor failed: runtime_failure:Exception:rag.svr.task_executor".
  Timeline (Qdrant poll): range-1 text rows appeared 12:29:34-35 (4 then 6), vision(doc) stayed 0 and the vision collection total stayed 10 (doc A's) throughout, text went back to 0 at 12:29:51.
- After: text 0, vision(doc B) 0, collection total still 10 (doc A's points untouched, `available_int` 1), inventory 0, ledger NULL, bucket = doc A's 13 objects + doc B's source; doc A unchanged.
  No vision point was written (observed every second). Objects put mid-run were not sampled during the run; none remain.
- Not met: the failure message does not name the setting (D-1).

**6b (gv-a5-fail2, 2-range doc 565056f2..., int8, fresh dataset; `c6b_*.txt`):** `flip.sh` waited for ledger `(96,100)=1` (seen 12:36:08.468) and 148 ms later changed the recorded
`vision_quantization` int8 -> binary in `fork_dataset_profile.vision_settings`. Range 1: text 6, vision 10, inventory 12 (12:36:04-06). Range 2: text 14 at 12:37:41, then FAILED 12:38:01 ("range 100-104: ...
runtime_failure:Exception:rag.svr.task_executor"), range-2 text rolled back at once (12:37:59, 6 left), progress 0.75, chunk_num 0. Right after (12:38:06): range 1 still present (text 6, vision 10, ledger `(96,100)=1 (100,104)=0`,
inventory 26, bucket 21 objects). Sweep read at 12:38:27 (+26 s): ledger NULL, inventory 0, text 0, vision 0, bucket 1 (source only); same at +42/+58 s. Range 2's vision step never wrote a point (collection total stayed 10).
End state PASS; reason not named (D-1). Total run 250 s.

**6c (gv-a5-badmodel, doc 14dd4df9..., `vision_retrieval_id` `...@no-such-instance@HuggingFace`, 2-range config; `c6c_*.txt`):** FAILED after 30 s with
"fork profile: vision model: vision model "jinaai/jina-embeddings-v4@no-such-instance@HuggingFace": instance "no-such-instance": record not found". It fails before the ledger: text 0, vision collection never created,
ledger NULL, inventory 0, bucket source only. Reason named. PASS.

### 7. Dataset delete (gv-a5-life: doc A completed + doc B failed + lab legacy collection; `c7.txt`)

Before: kb row 1, documents 2, profile 1, inventory 12, doc_config 2, ledger 1; vision collections in lab 8 (incl. this dataset's and the legacy one); bucket 14 entries; legacy points A1 (kb), A2 (no kb), B1 (other).
`DELETE /datasets {"ids":[kb]}` -> `{"errors":[],"success_count":1}`. At +6 s and +48 s: kb/documents/profile/inventory/doc_config/ledger 0; the dataset's vision collection dropped (7 left; the three gv-o2-* and
the other test collections intact); text points by `kb_id` 0; bucket 0 entries; legacy collection kept with only B1 (A1 and A2 removed: A1 by the dataset step, A2 by the document purges that run first). Other datasets untouched. PASS.
Observed in addition: dataset deletes of the cancel/bin/fail2/badmodel/text datasets each cleaned SQL, bucket and (where present) the vision collection and left the 3 gv-o2 collections (cleanup.txt).

## Defects

**D-1 (gap vs plan V2/R2-8, "naming the setting"): a refusal by the gateway reaches the document only as `runtime_failure:Exception:rag.svr.task_executor`.**
Observed in 6a, 6b, 8; the typed `VisionSettingsMismatch` (`internal/ingestion/forkrun/sidecar.go:88-94`, error text names key, recorded and requested value) is created in the settings gate
(`sidecar.go:279`) but only reaches the HTTP body of the 403 (`internal/ingestion/forkindex/gateway.go:471-475`, `refuse(w, StatusForbidden, err.Error())`); the sidecar's fork code turns it into an exception and
`vision_sidecar/canonical.py:324-346` (`failure_code`) deliberately reduces every failure to class and module, with no message. Go's `Index` (`sidecar.go:174,198,203`) returns that generic `callErr`, and the gateway logs
nothing (no `log` calls in `forkindex/*.go`, `sidecar.go`), so neither the task log, the ingestor log (`Task ... failed, fork profile: range 96-100: ... runtime_failure:Exception:rag.svr.task_executor`) nor any store names
the setting. The cause was established by A/B (same value on a fresh dataset succeeds) and by the flip timing in 6b, not by a message. Fix direction (not applied): the gateway keeps its first refusal reason (or the Go side keeps
the gate's error) and `Index` returns it joined with `callErr`. The same applies to every other gateway refusal (unit-id, object, vision-scope checks), which are currently anonymous at the document.
Also noteworthy for 6a/8 "before any write": the refusal comes at the vision step's first create/upsert, after the range's text rows were inserted and after about 16 s of vision work (render + encode); the
text rows are compensated, the vision store and objects are not written.

## Observations (not defects)
- Legacy `ragflow_<tenant>_vision` did not exist in the lab; it was created by hand (3 or 5 points, payload-only) for checks 3, 4, 7 and dropped at the end, so the lab again holds only the per-dataset collections of
  the three gv-o2 datasets.
- A deleted document/dataset leaves the per-dataset vision collection (empty) and the `vision_settings` record while the dataset lives; this is why a settings change is refused until the dataset is deleted.
- Stop sampled once, at the end of the vision step (check 5); the failure paths 6a/6b exercise the earlier compensation path (text rolled back, vision never written).

## Timings

Text-only 1 range 130.1 s; vision 1 range 141.3 s (first), 129 s (rerun), 140.1 s (doc A, gv-a5-bin); vision step of a 4-page range about 50 s of the index call (12:14:53 -> 12:15:47);
2-range vision document through range-2 failure 250 s; refused vision model 30 s; purge sweep after failure/cancel finished within 26-29 s of the terminal state; document and dataset deletes synchronous (clean at the first read 3-5 s later).
Peak memory not measured here.

## Cleanup
All six `gv-a5-*` datasets deleted through the API (state verified: no SQL rows, no bucket prefix, no vision collection, no text points for them), the hand-made legacy collection dropped,
`fork_vision_runtime` key absent, zero non-terminal ingestion tasks. `lab-state.json` still lists the labels (harmless).

## D-1 live re-check (93aa2fec5) - 2026-10-07

Verdict: PASS (checks 8 and 6b, plus the normal-document control). Not committed; no code changed. Lab containers (api, admin, ingestor) were started 13:15 on the
binary at `/ragflow-go/bin/ragflow_server` (contains the string "gateway refused"). Datasets `gv-d1-a` 973fbdcb... and `gv-d1-b` fcd6f150... (both deleted at the end);
gv-o2-*, gv-jung-formula and Gate D datasets untouched, production untouched, runs strictly serial (one vision range at a time). Drivers and raw outputs in the a5 scratchpad
(`d1_*.txt`); setup as above (`setup.sh`/`adddoc.sh`/`flip.sh`/`poll.py`/`a5state.sh`), Docling, Conquest, stages 2, task log read from `ingestion_task_log`, ingestor log from `docker logs`.

### Control: normal vision document still completes (gv-d1-a doc A fbd9a7de..., int8, pages `[[97,101]]`)
`setup.sh gv-d1-a Docling 97 101 2 0 int8 on`, then `a5ctl.py parse` + `wait`: COMPLETED in 142 s, chunk_num 6, token_num 1313, kb counters 1/6/1313, text 6, vision 10 (`available_int` 1, 4 page + 6 region),
ledger `(96,100)=1`, inventory 12, bucket 13 objects, recorded `vision_quantization` `int8`. Task log: `Task is queued...`, `Task is running...`, `Page(97~100): 6 chunks` 13:18:11, `Page(97~100): indexed 6 chunks` 13:19:05, `Task completed.` 13:19:06. PASS.

### Check 8: recorded int8, document requests binary (doc B 045fc847..., same dataset, `adddoc.sh ... Docling 97 101 2 0 binary on`)
Run 13:19:25; `poll.py` sampled the text collection and the dataset vision collection every second for the whole run.
- Result: FAILED 81 s after parse (13:20:47), document progress 0.5, chunk_num 0. The failure came the second the parse produced its 6 chunks; no index phase ran.
- Task/pipeline log row 246 (`ingestion_task_log`, event_type 2), verbatim:
  `Task failed: fork profile: range 96-100: index: vision range refused before any write: fork profile: vision setting vision_quantization is "binary", the dataset's vision collection was created with "int8"`
- Ingestor log, verbatim:
  `2026-10-07 13:20:47.517+00:00	error	ingestor_server	Task e8710c9ac2c74a91a9c6da6d70f33b35 failed, fork profile: range 96-100: index: vision range refused before any write: fork profile: vision setting vision_quantization is "binary", the dataset's vision collection was created with "int8"	{"pid": 1}`
  (names the setting and both values; the early check, `VisionSettingsMismatch`, not a gateway 403, and no "gateway refused" warn line, as expected since the gateway was never called.)
- No text point ever written: poll printed one line only, `13:19:25 text 0 vision(doc) 0 vision(coll total) 10` (10 = doc A's points), no change through the failure; text collection total 314 before and after.
  After: ledger rows NULL (never created), inventory 0, bucket = doc A's 13 objects + doc B's source (14; no canonical or vision object stored), vision collection total still 10, `vision_settings` record still int8, doc A unchanged.
- Compared with 6a/8 before the fix (`runtime_failure:Exception:rag.svr.task_executor`, text rows written for 17 s then rolled back, ~16 s of render/encode work): now named, and no write.
PASS.

### Check 6b: 2-range document, recorded setting flipped after range 1 (gv-d1-b doc 46a93778..., int8, `[[97,105]]`, `task_page_size` 4)
`flip.sh` saw ledger `(96,100)=1` at 13:23:32.518 and changed the recorded `vision_quantization` int8 -> binary 157 ms later (13:23:32.676). Run 13:21:19 -> FAILED 13:24:30, 192 s total.
- Range 1: text 4 then 6 at 13:23:16-17, vision 0 -> 8 -> 10 at 13:23:28-30, `indexed 6 chunks` 13:23:32. Range 2: parsed 8 chunks 13:24:29, then refused at 13:24:30.
- Task/pipeline log row 252, verbatim:
  `Task failed: fork profile: range 100-104: index: vision range refused before any write: fork profile: vision setting vision_quantization is "int8", the dataset's vision collection was created with "binary"`
- Ingestor log, verbatim:
  `2026-10-07 13:24:30.039+00:00	error	ingestor_server	Task 85fa0e1c98894b0d8de329ad31326570 failed, fork profile: range 100-104: index: vision range refused before any write: fork profile: vision setting vision_quantization is "int8", the dataset's vision collection was created with "binary"	{"pid": 1}`
- Range 2 wrote nothing: the poll shows text stuck at 6 and vision at 10 from 13:23:30 until the purge; range 2's 8 text rows never appeared (before the fix they appeared and were compensated). Progress 0.75, chunk_num 0.
- Right after (13:24:37): ledger `(96,100)=1 (100,104)=0`, inventory 20, text 6, vision 10, bucket 21 objects (range 1 intact). Sweep: first read 13:24:58 (+28 s) ledger NULL, inventory 0, text 0, vision 0 (collection total 0), bucket 1 (source only); same at 13:25:19. Poll saw text and vision reach 0 at 13:24:51 (+21 s). Range 1 purged. PASS.

### Timings
Normal doc 142 s; check 8 refusal 81 s (all of it the parse; refusal immediate); 6b 192 s with the refusal at +1 s after range-2 parse; purge sweep 21-28 s after the terminal state.

### Cleanup
`gv-d1-a` and `gv-d1-b` deleted via the API (`success_count` 1 each); verified: kb/documents/profile/inventory/doc_config/tasks 0, bucket prefixes 0 entries, text points by `kb_id` 0, their vision collections dropped (lab holds the 4 other vision collections: three gv-o2-* and gv-jung-formula), zero non-terminal ingestion tasks, no `gv-d1*` knowledge base left.
