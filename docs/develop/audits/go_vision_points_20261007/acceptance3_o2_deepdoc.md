# Gate V acceptance 3, O2 DeepDOC range (Conquest pages 97-108) - 2026-10-07

Verdict: **EQUAL.** Binary and lab server at b261b0749 (not rebuilt). Not committed. Vendor tree, product code, harness and production
untouched (no harness changes). Same pipeline as the Docling run in `acceptance3_o2_docling.md` (Resumed section).

Scratch root: `/tmp/claude-1000/-home-jo-rf-ragflow-go/06dd5f99-6e6d-479d-ae7f-eae824cfe474/scratchpad/deepdoc/` (`in/`, `out/`, `replay-out/`, `lab-final/`, `compare*.json`); parameterised copies `mkcfg2.py`, `rt2.sh`, `replay2.sh`, `labexport2.sh`, `kinds.py` beside it.
The Docling run's `out/`, `lab-final/`, `replay-out/` were not touched.

## Run identity

| Item | Value |
|---|---|
| lab dataset (label `gv-o2-deepdoc`) | `17ba796baf8645e88ee2798c1a63ae2d` |
| lab document | `f21f833aaaa64f7493c4270622afe256`, name = location = the Docling run's name (`Anna’s Archive.pdf`, U+2019), size 41237184, sha256 `b932e06e...7d1b` (same bytes) |
| tenant | `b6d5c4fe0e4445399d07b8102c27d857` |
| ingestion_task id / pipeline_log_id (generation) | `717b36c36c968246a9b25d230183d431` / `c8f2080f169de9ad50d6cfccc5319511` (fresh) |
| range | ordinal 0, (96,108]; fork task id (= ledger id, checked by the replay test) `e9e03e79aedfa5208f2382009003791d` |

## Setup

```
labpy.sh /audit/d6_lab.py dataset gv-o2-deepdoc ; upload gv-o2-deepdoc /oracle/conquest.pdf "<name>"
python3 mkcfg2.py deepdoc <kb> <doc> DeepDOC 97 109 2        # same vision/off keys as the Docling run, layout DeepDOC, vision_search_stages 2
labsqlw.sh < deepdoc/in/cfg.sql                             # lab writes: profile parser_config, fork_document_config
rt2.sh                                                      # doc_config roundtrip True, kb_config roundtrip True
make_spec.py --from-page 96 --to-page 108 --instance-name jina-runtime --kb-embd-id jinaai/jina-embeddings-v4@jina-runtime@HuggingFace  (stored configs unchanged)
```
models.json: the Docling run's lab rows (`in/models.json`). No ingestion_task row, no parse call. Configs differ from the Docling run only in
`layout_recognize` DeepDOC and the new ids.

## Oracle

`bash vision_sidecar/harness/oracle.sh deepdoc/in deepdoc/out`: preflight RUNNING 0 (2026-10-07T11:56:30Z); exit 0, task progress 1.0, failure null,
run 96.0 s, total 144.0 s (wall 2m31s). Network internal=true, no published ports, Qdrant 1.19.0, teardown observed (no oracle containers left).
Peak RSS (`run_log.json`, self and children): **4245 MiB**. OCR 49.6 s, layout 7.2 s; "27 units in 4 batches (size=8)".
DeepDOC consistency: the oracle's recording is internally consistent (15 chunks recorded by `build_chunks`, 15 text points, 15 canonical objects); the
oracle is recorded once, the replay feeds those chunks, so run-to-run DeepDOC variance (F-D6-2) cannot enter the comparison. A second DeepDOC parse was not made.

## Counts

| Kind | Oracle | Lab |
|---|---|---|
| text points / canonical chunks | 15 / 15 | 15 / 15 |
| vision points | 27 = 12 `vision_page` + 15 `image` | 27 = 12 `vision_page` + 15 `image` |
| `vision_scope_kwd` | 12 page, 15 region | 12 page, 15 region |
| objects | canonical 15, vision 12, source 1 | same |
| structural units | **0** (no `structural`/group scope, no table/caption kinds in this range) | 0 |

Collection `ragflow_b6d5c4fe..._17ba796b..._vision`; no `vision_global` vector (stages 2), as production.

## Replay

`bash replay2.sh deepdoc` (same container shape as the Docling run, binary `forkrun-record.test` at b261b0749):
```
=== RUN   TestManualReplayTheOracleRange
    vision_replay_manual_test.go:188: index e9e03e79aedfa5208f2382009003791d: 15 chunks, 15 vision objects allowed, 1m27s, err=<nil>
    vision_replay_manual_test.go:370: replayed 1 range(s): 15 chunks, 4080 tokens, 1m57s
--- PASS: TestManualReplayTheOracleRange (116.68s)
PASS
exit=0 oom=false
```
`replay_result.json`: only `task_field_differences` is `tenant_llm_id` lab "" vs oracle null (same as before; report-only key).
The gateway refused nothing.

## Compare

`labexport2.sh deepdoc <kb> <doc> lab-final`, then `python3 -I oracle_compare.py deepdoc/out/export deepdoc/lab-final/export --ignore-payload create_time,create_timestamp_flt`.

First comparison (no collection exclusion) exit 1, solely because of the collections check:
```
"collections": {"config_differs": [], "ok": false, "only_a": [],
  "only_b": ["ragflow_b6d5c4fe0e4445399d07b8102c27d857_556143a3c88448c38f59de71c8000e62_vision"]}
```
Everything else in that report was ok: text points 15/15, 45 vectors, vision collection 27/27, 81 vectors, objects 28/28. The extra collection is the
`gv-o2-docling` dataset's vision collection: `lab_export.py` enumerates every collection under the tenant prefix (`oracle_export.py:87-88`) and keeps this
document's points, so it appears with 0 points (`lab-final/export/manifest.json`: that collection 0). It holds none of this document's data. It is an artifact of a second
dataset in the same tenant, not a mismatch; it is excluded with `--ignore-collections` for that name only. Comparison with it excluded (exit 0), verbatim:
```
{"ok": true, "text_points": 15, "vision_points": {"ragflow_b6d5c4fe0e4445399d07b8102c27d857_17ba796baf8645e88ee2798c1a63ae2d_vision": 27}, "objects": 28, "vectors_checked": 126}
```
Full first report: `deepdoc/compare.json`.

**Verdict: EQUAL.** 15 text points, 27 vision points, 28 objects (bytes), 126 vectors (text dense/sparse 45; vision multi/sparse 81) exactly equal; excluded only the text-point
`create_time`/`create_timestamp_flt` and the empty cross-dataset collection above. Collection configs equal.

## Harness changes

None. Suggested follow-up (not made): `lab_export.py` could restrict to the document's dataset collections so the exclusion is unnecessary.
