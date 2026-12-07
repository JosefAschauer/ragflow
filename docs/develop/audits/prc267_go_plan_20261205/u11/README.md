# P-RC267 U11 records (2026-12-07)

## U8's deferred smoke item: the in-place quantization converge with points (live lab)

U8's deploy was deferred to U12, and its smoke items went onto U12's list (`u8_implementation.md`, "Deploy: deferred
to U12"). U12's smoke was three count-only retrievals (`../u12_deploy/README.md`). U11b changed the quantization
only on 0 points, which takes the bump arm (`../u11b/README.md` step 3). So the item "a dataset settings save with a
vision-quantization change, on a dataset where `forkVisionStoreOf` finds a vision store, with the converge outcome"
had no live run. This run closes it.

Script `u8_converge_smoke.py`, run 1 (`run1/out.txt`), 17:08:32Z to 17:10:28Z, against the U12 deploy
(`dc7968e27`, binary `52c0f452`). It used a throwaway dataset `093775d2…` and the same page and model as U11b.
Preflight at 17:08:28Z: 0 active ingestion tasks, `MAX(vision_generation)` 0.

| step | observed |
|---|---|
| 0 | `MAX(knowledgebase.vision_generation)` 0; 16 collections |
| 1 g0 ingest | parse COMPLETED, 1 chunk; `ragflow_{t}_{kb}_vision` 1 point; no `quantization_config` on either vector (`run1/g0_config_before.json`); no `_g1_vision` |
| 2 `PUT` `vision_quantization` none→int8 with 1 point | code 0, answered in 0.1 s; the row stays at `vision_generation` 0, `settings_generation` 0→1; no g1 collection; g0 count 1 → 1; `vision_dense` and `vision_late` both carry `quantization_config.scalar.type = int8` (`run1/g0_config_after.json`) |
| 3 retrieval | code 0, 1 chunk with `vision_hit` (`run1/retrieval.json`) |
| 4 dataset delete | g0 dropped, no owned collection left, every other collection's exact count equal to step 0's, `MAX(vision_generation)` 0, kb row gone |

Logs from 17:08:30Z (`run1/logs_*.txt`): api / ingestor / admin have 24 / 14 / 4 lines. There are 0 `RC-357` lines
and 0 `byte drift|traceback|panic`, `error` or `warn` lines. The converge logs only an end other than CONVERGED
(`fork_vision_converge.go:88-96`), so the absence of an `RC-357` line together with the int8 config read is the
CONVERGED outcome. Positive control: the api log has the `PUT` request line.

What this run does not show: the UNCONVERGED, deadline and UNKNOWN ends, and RC-377's PageRank store failure. Those
are pinned only (`u8_implementation.md`).

Rollback validity: `MAX(vision_generation)` is still 0, so U12's rollback stays available.
