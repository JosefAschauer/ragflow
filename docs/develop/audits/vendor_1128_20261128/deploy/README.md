# Lab deploy 2026-11-28 15:35Z — vendor 1128 (fork `317a1ee02`): RC-127/265, RC-131, RC-284, RC-263/264, RC-259 graphrag, RC-269, R-10

Source: `spike/go-qdrant-rc1` merge `ee4d944a8` of `lab/vendor-1128` (units A, B, C; plan `../plan.md`, review record
there). Binary `7ffbd6af` (`../binary/`).

## Gates (before the merge, on `lab/vendor-1128`)

- `vendor_tool.py verify` true; provenance clean. Host pytest of the named sidecar files; forktest r3 over the
  285-file `tests_required` union: the same 43 failures before and after, `--lab-services` per-file runs identical
  (`../forktest_*`). B mutants 6 killed; unit C mutants and review mutants killed (`../mutants_b/`, `../unit_c/`).
- Go unit tier on the merged tree: 47 packages ok (`../go_test_merged.txt`).
- Sidecar lab-runtime suite (`../sidecar_suite_run.txt`): every module OK except `test_q1e_window` (19 failures, docker
  absent in the image), the same count as the rc244, rc251 and rc247 baselines.
- Reviews: sol on A/B (SHIP WITH FIXES, folded), astra on C's cache and wire diff and sol on the listing port (SHIP WITH
  FIXES, folded, pinned); astra N1 accepted (plan).

## Deploy

- Preflight: 0 active `ingestion_task`; `task` progress < 1 = 3 `visual_graph_due` (idle markers); no
  `artifact_enrichment` row open. RC-269 data check (`fork_dataset_profile`): every dataset that sets
  `vision_search_stages` also sets `vision_use_toolkit` (Psychology, music, TCM, the gv-* sets); the rest set neither.
- Stop api/ingestor/admin → backup `ragflow-go-lab/backups/ragflow_server.pre-vendor1128-20261128T153426`
  (`06dbb076`) → merge → `vendor_tool.py verify` true (the two known missing local imports `dla_cli`, `jina_server`)
  → `.new` + `mv -f` → `up -d --no-deps --pull never --force-recreate`.
- All three containers: binary `7ffbd6af`, `/sidecar/manifest.json` `d59c4327…` (= repo), RestartCount 0;
  `vendor_tool.py verify` true inside api.

## Live checks

- Retrieval (`retrieval_smoke.txt`): Psychology, music, TCM code 0, 30 chunks each, text + vision.
- `smoke_rc247.py` reused (`smoke_vision_log.txt`, `smoke_vision/`), 0 FAILS: stage-2 throwaway on `seam-mixed.pdf`
  parsed, collection without `vision_global`, raise to 3 refused; stage-3 throwaway carries `vision_global`; stub
  chat non-stream turn answered (RC-127/265 `dialog_service` path), the turn line admits `vision_query_S23s`,
  refuses nothing; datasets and collections removed.
- R-10 (`smoke_r3_symbol_maps.txt`, `smoke_r2_auto.txt`): `GET /symbol_maps` lists the 7 maps; R3 Auto on TCM first
  answers `auto_ready false` (probe worker not yet ready after the recreate), then `symbol_map tcm`; music `music`;
  Psychology the zero-candidate reason without `auto_ready`; R2 Auto on Psychology → 102 with that reason, no job.
- Logs since 15:35Z (`logs_*.txt`): 0 `byte drift|traceback|panic`, no error lines.

## Not exercised live

- A failing symbol-map listing (R-10's READ_FAILURE answers): the operator directories are healthy; covered by the
  Python and Go pins only. R2 Auto with a resolving map (starts a real coverage job over a production-sized map; not
  run). RC-131's vendored half (Go owns feedback), RC-284/263/264/259 (no lab reach).

Rollback: restore the backup binary, `git revert -m 1 ee4d944a8`, recreate api/ingestor/admin.
