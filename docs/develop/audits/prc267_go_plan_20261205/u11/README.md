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
and 0 `byte drift|traceback|panic`, `error` or `warn` lines. The converge logs `RC-357:` at ERROR only for an end
other than CONVERGED (`fork_vision_converge.go:89-97`), and at WARN for a failed write it then reads again (`:152`).
So the absence of any `RC-357` line, together with the int8 config read, is a CONVERGED outcome on the first write. Positive control: the api log has the `PUT` request line.

What this run does not show: the UNCONVERGED, deadline and UNKNOWN ends, and RC-377's PageRank store failure. Those
are pinned only (`u8_implementation.md`).

Rollback validity: `MAX(vision_generation)` is still 0, so U12's rollback stays available.

## Review of the U11 records (Neon r1, 2026-12-07)

Brief `neon_r1_brief.md`, review `neon_r1.md`: agy `gemini-4-neon-high`, read-only, 511 s, tree unchanged. The diff
was `a5beead36..61e15f8f4`, docs only. Verdict **SHIP WITH CHANGES**: 5 problems, and RC-555/556/557 and the writer
list were judged ok. The lead checked every problem against the code, and all 5 are valid and fixed in the next
commit:
- RC-554 was B, not C. It moves under "B → DONE", and its status says DONE and pinned only.
- L81 and L107: the stage raise and the bump test the current generation only. Legacy points count only for the
  model and sparse refusals (`forksettings/vision.go:212-231`).
- L107's DONE gate: a mismatch emits the "failed" event, skips FAILED when the lease was lost, and makes no purge
  in the ingestor; the sweep purges (`ingestion_service.go:1015-1029`). The converge also logs a WARN on a failed
  write that it retries.
- L31: stale wording ("the state the steps act on", the old record arms, the F13 "store step") and a deleted
  integration pin. The record arms are rewritten from `planForkVision` (`fork_vision_settings.go:319-366`).
- L27: two deleted pins are replaced with the current ones. Every cited `Test…` name in L27 and L31 was checked to
  exist. The purge also deletes at the dataset's current generation (`purge.go:89-99`), now stated in L27, L107 and
  the RC-267 writer list.
- Minor: the line range in this README is corrected.

Remaining risk: the fixes are unreviewed (one round, docs only). They are regressions of nothing: each fix moves the
text toward the code it cites.
