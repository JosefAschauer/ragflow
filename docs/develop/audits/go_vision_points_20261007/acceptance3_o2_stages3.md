# Gate V acceptance 3, stages-3 range (R3-5; Conquest pages 97-100, Docling) - 2026-10-07

Verdict: **EQUAL**, `vision_global` included. Binary and lab server at b261b0749 (not rebuilt). Not committed. Vendor tree, product code, harness and production untouched.

Scratch root: `/tmp/claude-1000/-home-jo-rf-ragflow-go/06dd5f99-6e6d-479d-ae7f-eae824cfe474/scratchpad/stages3/` (same layout as the DeepDOC run).

## Run identity

| Item | Value |
|---|---|
| lab dataset (label `gv-o2-stages3`) | `a23e8bffb6184957b7a96696d1bdd321` |
| lab document | `bcc094c919d54547b25432689d2325c6` (same name/location/bytes as the Docling run) |
| tenant | `b6d5c4fe0e4445399d07b8102c27d857` |
| ingestion_task id / generation | `8f64526fbf30e5541f6ad3bf104802b5` / `7b5c5e4e6fc38d16b9170e2c43a065bf` (fresh) |
| range | ordinal 0, (96,100]; fork task id `6290ff089d9c23f90845e5c2f296097f` |

## Setup

`python3 mkcfg2.py stages3 <kb> <doc> Docling 97 101 3`: identical to the Docling run's configs except `pages [[97,101]]` and `vision_search_stages 3` in both
the dataset profile and the document config. Stored configs round-trip equal (`rt2.sh`: both True). `make_spec.py --from-page 96 --to-page 100`, models as before.

## Oracle

Preflight RUNNING 0 (2026-10-07T12:02:21Z); exit 0, progress 1.0, failure null, run 33.6 s, total 81.4 s. Peak RSS (self and children): **4202 MiB**.
"10 units in 2 batches (size=8)". Internal network, no published ports, Qdrant 1.19.0, teardown observed.
Oracle vision collection `ragflow_b6d5c4fe..._a23e8bff..._vision` config has vectors `vision_dense`, `vision_global` (size 128, cosine, hnsw m 16), `vision_late`;
the lab's collection has the same three, and the two collection configs are equal (`config_differs: []`). All 10 oracle points carry a `vision_global` array (128).

## Counts

| Kind | Oracle | Lab |
|---|---|---|
| text points / canonical chunks | 6 / 6 | 6 / 6 |
| vision points | 10 = 4 `vision_page` + 4 `image` + 2 `caption` | same |
| `vision_scope_kwd` | 4 page, 6 region | same |
| objects | canonical 6, vision 6, source 1 | same |
| structural units | **0** | 0 |

## Replay

`bash replay2.sh stages3`:
```
=== RUN   TestManualReplayTheOracleRange
    vision_replay_manual_test.go:188: index 6290ff089d9c23f90845e5c2f296097f: 6 chunks, 6 vision objects allowed, 57s, err=<nil>
    vision_replay_manual_test.go:370: replayed 1 range(s): 6 chunks, 1327 tokens, 1m25s
--- PASS: TestManualReplayTheOracleRange (85.07s)
PASS
exit=0 oom=false
```
Only report-only task field difference: `tenant_llm_id` lab "" vs oracle null. The gateway (settings record, create PUT with `vision_global`) refused nothing.

## Compare

First comparison without exclusions exit 1 solely for the collections check: `only_b` = the `gv-o2-docling` and `gv-o2-deepdoc` vision collections (0 points of this document each;
`lab_export.py` enumerates all tenant collections, see the DeepDOC note). Excluding exactly those two names (`--ignore-collections`), exit 0, verbatim:
```
{"ok": true, "text_points": 6, "vision_points": {"ragflow_b6d5c4fe0e4445399d07b8102c27d857_a23e8bffb6184957b7a96696d1bdd321_vision": 10}, "objects": 13, "vectors_checked": 58}
```
`vectors_checked` 58 = text 18 (6 dense + 12 sparse) + vision 40; the vision breakdown from `compare.json`: `{"checked": 40, "kinds": {"dense": 10, "multi": 20, "sparse": 10}, "mismatch": []}`,
where `dense` is the 10 `vision_global` vectors, `multi` the 10 `vision_dense` + 10 `vision_late`. Full first report: `stages3/compare.json`.

**Verdict: EQUAL**: 6 text points, 10 vision points, 13 objects, 58 vectors exactly equal, `vision_global` included; excluded only text `create_time`/`create_timestamp_flt` and the two empty cross-dataset collections.

## Harness changes

None.
