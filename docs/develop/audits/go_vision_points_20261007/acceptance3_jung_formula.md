# Gate V acceptance 3, Jung formula range (pages 154-158, Docling) - 2026-10-07

Verdict: **EQUAL**, with 2 `formula` and 4 `caption` structural units on both sides (the first live `formula` units). Binary and lab server at b261b0749 (not rebuilt). Not committed. No product code, vendor tree or harness touched; production read-only.

Scratch root: `/tmp/claude-1000/-home-jo-rf-ragflow-go/06dd5f99-6e6d-479d-ae7f-eae824cfe474/scratchpad/jung/` (copies of `mkcfg2.py`, `rt2.sh`, `replay2.sh`, `labexport2.sh`, `kinds.py`, `labsqlw.sh`; `models.json` = the lab rows of the Docling run).

## Run identity

| Item | Value |
|---|---|
| lab dataset (label `gv-jung-formula`) | `9bed36853e9e462e9930f03acfabb8a5` |
| lab document | `1b8ac26372c84476b1f9bff032e4d43e` |
| tenant | `b6d5c4fe0e4445399d07b8102c27d857` |
| ingestion_task id / generation | `4972c3206e9c3bfd672aa5f6efba7747` / `1ee601eb1f84a6dd4620c2efb43fe2fa` (picked, not DB rows) |
| range | ordinal 0, (153,158]; fork task id `e71bb70dda16dfc01b30923eae4ead01` (oracle and replay agree) |
| production source | KB `119fa2d4b2a511f181271de208d4ec14`, document `e3fd735ab32c11f181271de208d4ec14`, Docling, `chunk_num` 431, size 64662740 |

## Source (production read-only)

Production document row (`prod_ro.sh`, SELECT): `size` 64662740, `layout_recognize` "Docling", `parser_id` naive, name = location =
`Jung, C. G_/Collected Papers on Analytical Psyc (1439)/Collected Papers on Analytical  - Jung, C. G_.pdf`.
MinIO read (`rf-minio-1`, bucket `ragflow`, key `<kb>/<location>`, `stat_object` + `get_object` only, via the a4 `run.sh` read-only container):
```
stat 64662740 713b20e0542b038dea37e025d523a19b-13 2026-09-18 06:48:01+00:00
sha256 b3f7c82b3898f5ce233f792e7245d7803ab00cb6f075d455a1ad2c0e2bd75815
```
Size equals the row. The document row holds no hash; production's own vision points of this document carry `source_pdf_sha256` =
`b3f7c82b3898f5ce233f792e7245d7803ab00cb6f075d455a1ad2c0e2bd75815` (300 of 300 scrolled points), equal to the downloaded file. Local `sha256sum in/source.pdf` identical.

## Lab setup (lab writes only)

```
labpy.sh /audit/d6_lab.py dataset gv-jung-formula        -> 9bed3685...
labpy.sh /audit/d6_lab.py upload gv-jung-formula /oracle/source.pdf "<production name>"  -> uploaded 1b8ac263...
python3 mkcfg2.py $W 9bed3685... 1b8ac263... Docling 154 159 2 ; labsqlw.sh < in/cfg.sql ; rt2.sh $W <kb> <doc>
   doc_config roundtrip True / kb_config roundtrip True
```
- **Document name deviation**: the lab API stores the basename only. Uploaded under the production name (with its directories); the lab row has
  `name` = `location` = `Collected Papers on Analytical  - Jung, C. G_.pdf` (size 64662740, parser_id `general`). The oracle seed uses this stored name/location
  (`make_spec.py --doc-name/--location`), so `docnm_kwd` equals on both sides; it differs from production's full path name (not gated).
- First `dataset` call created the dataset but failed writing its state file (permission on the scratch copy of `lab-state.json`); the existing dataset was
  registered in the state copy instead of creating a second one (`knowledgebase` has exactly one `gv-jung%` row). No further lab side effects.
- Configs: `mkcfg2.py` output, identical settings to `acceptance3_o2_docling.md` (int8, SPLADE v3 distilbert, `vision_search_stages` 2, `vision_batch_size` 8, `vision_page_dpi` 144, autocrop, rrf 60 / 0.25,0.10,0.65, refused stages off) with `layout_recognize` Docling,
  `pages [[154,159]]`; language English. `make_spec.py --from-page 153 --to-page 158 --instance-name jina-runtime --kb-embd-id jinaai/jina-embeddings-v4@jina-runtime@HuggingFace --language English --parser-id general`,
  models.json: the lab rows (instance `jina-runtime`, `max_tokens` 32768), as the Docling run.

## Oracle

`bash vision_sidecar/harness/oracle.sh $W/in $W/out`; preflight `lab ingestion tasks RUNNING: 0 (2026-10-07T12:51:14Z)`; exit 0, task progress 1.0, run 42.0 s, total 90.5 s.
Peak RSS (self and children): **4221 MiB** (limit 12 GiB). Oracle network internal=true, no published ports, Qdrant 1.19.0, teardown observed.
Log: "Docling Sections: 43, Tables: 7", "Generate 9 chunks", "Vision multivector encoding: 18 units in 3 batches (size=8)".

## Replay

Preflight RUNNING 0 (`replay2.sh` check), `bash replay2.sh jung` verbatim:
```
=== RUN   TestManualReplayTheOracleRange
    vision_replay_manual_test.go:188: index e71bb70dda16dfc01b30923eae4ead01: 9 chunks, 9 vision objects allowed, 1m7s, err=<nil>
    vision_replay_manual_test.go:370: replayed 1 range(s): 9 chunks, 858 tokens, 1m35s
--- PASS: TestManualReplayTheOracleRange (95.62s)
PASS
exit=0 oom=false
```
(First invocation failed before starting: the scratch `replay-out` bind directory did not exist; created, re-run. No lab write occurred in the failed call.)

## Counts

| Kind | Oracle | Lab |
|---|---|---|
| canonical chunks / text points | 9 / 9 | 9 / 9 |
| vision points | 18 | 18 |
| by `doc_type_kwd` | vision_page 5, image 5, table 2, caption 4, formula 2 | same |
| by `vision_scope_kwd` | page 5, region 13 | same |
| **structural units** (`::` in `vision_region_chunk_id_kwd`) | **6: formula 2, caption 4** | **same** |
| objects | canonical 9, vision 11, source 1 (21) | 21, equal |

Structural units (oracle; the lab's ids are identical):
```
formula 2e3128632beb207b::block-41::154
formula 2e3128632beb207b::block-42::154
caption 2a11dc82ed798145::block-25::156
caption 2e3128632beb207b::block-34::157
caption 2e3128632beb207b::block-36::157
caption 2e3128632beb207b::block-38::158
```
Production's window (`structural_candidates.md`): 2 formulas p154, captions p156, p157 x2, p158 - the same pages and kinds; Docling 2.107.0 reproduced production's structure here (class "Docling version drift" not triggered).
The 5 page, 5 image and 2 table units correspond to production's 16 page / 9 image / 3 table over the wider 150-165 span (not a like-for-like window; not compared).

## Compare

Without `--ignore-collections` the report is `ok: false` solely on `collections.only_b` = the three other gv-o2 datasets' vision collections (0 points each of this document; `lab_export.py` lists every collection under the tenant prefix):
`...17ba796b...` (gv-o2-deepdoc), `...556143a3...` (gv-o2-docling), `...a23e8bff...` (gv-o2-stages3); all other sections ok (`compare0.json`).
Final command (host python3), excluding exactly those three collections:
```
python3 -I vision_sidecar/harness/oracle_compare.py $W/out/export $W/lab-final/export --ignore-payload create_time,create_timestamp_flt \
  --ignore-collections ragflow_b6d5c4fe0e4445399d07b8102c27d857_17ba796baf8645e88ee2798c1a63ae2d_vision,ragflow_b6d5c4fe0e4445399d07b8102c27d857_556143a3c88448c38f59de71c8000e62_vision,ragflow_b6d5c4fe0e4445399d07b8102c27d857_a23e8bffb6184957b7a96696d1bdd321_vision
```
Output verbatim (exit 0):
```
{"ok": true, "text_points": 9, "vision_points": {"ragflow_b6d5c4fe0e4445399d07b8102c27d857_9bed36853e9e462e9930f03acfabb8a5_vision": 18}, "objects": 21, "vectors_checked": 81}
```
`vectors_checked` 81 = text 27 (9 dense + 18 sparse) + vision 54 (36 `vision_dense`/`vision_late` + 18 sparse); no `vision_global` (stages 2, as production). Full report: `jung/compare.json`.

## Verdict

**EQUAL**: 9 text points, 18 vision points (6 structural: 2 formula + 4 caption), 21 objects, 81 vectors exactly equal; excluded only the two volatile text timestamps and the three unrelated gv-o2 collections. The gateway refused nothing: the Go unit-id admission and the region-page rule held for the formula units.

## Not done

Recommendation 2 (Yang pages [[179,191]], caption density) was not run. Production sha256 comparison relies on the vision payload `source_pdf_sha256`, since the document row stores none.

## Harness changes

None.
