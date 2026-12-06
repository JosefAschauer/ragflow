# U0-X review (sol r1)

Reviewer: codex gpt-6.2-sol (profile: default), findings verified by Claude against the cited files and raw logs.
Scope: caf0b9cb7, 6f9e03087, 4f8278d8d. Raw Codex output: /tmp/claude-1000/s/326946751973/scratchpad/u0x-codex.out

## Impact checked
- No code changed: `git diff --stat caf0b9cb7~1 4f8278d8d` = u0x* audit files + vision_sidecar/CANONICAL.md.
- CANONICAL.md is numbers-only: both whole blobs with digit runs/ranges replaced by N diff empty.
- Go sparse wipe still present: interface method `DeleteSparseVectorsByDataset` (codegraph callers:
  fork_vision_settings.go:43, qdrant/vision.go:27, storage.go:390) called at fork_vision_settings.go:497.

## Findings
| # | Sev | Where | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | u0x_record.md:172-180; classes.tsv:152,185 | (f) is defined by byte-equality to the de13f98db blob, which every after file meets by provenance, so it cannot tell a test edit from a behaviour change. Two vanished ids pin real vendor-behaviour changes with no owner named per id: `test_update_dataset_clears_sparse_vectors_...` (6a21c9db9, RC-267: route sparse wipe -> generation bump; Go still wipes, prc267 PLAN D1) and `test_page_img_ids_stops_at_guard_and_logs_warning` (5013a4380, inv 318: cap now raises; reach_trace.md:55 NO GO CHANGE). Neither is a hidden (d): both have an owner. | Redefine (f) as: byte-equal AND the removing fork commit plus the owner of its behaviour change (PLAN row, reach_trace row, U7/U8 binding) cited per vanished id/file. | VERIFIED |
| 2 | Low | u0x_record.md:183, :245-251 | DESIGN §5 says every new id is classed; 879 added passing forktest ids have no class rows and the narrowing to "added failure" is not among the listed deviations. (The 24 unpredicted missing-fixture rows are already disclosed.) | Add a pass class (e.g. "new fork test, passes") to classes.tsv or list the narrowing as a deviation. | VERIFIED |
| 3 | Low | u0x_record.md:213-214 | "In the batch, all 15 pass on both sides" is wrong: the before batch has 3 ids (3 PASSED), the after batch 15 PASSED. | Reword: 3 before / 15 after, all pass in the batch. | VERIFIED |

## Q1: classes (r), (f), environment
- (r) RC-270: sound. Pin and server.py byte-equal to de13f98db; MODEL_KWARGS gone, dtype passed via
  `load_jina_v4(..., dtype=DTYPE)` at server.py:103; predicted with cause in u0x_triggers.md:33 before the run.
  Stale pin, not a runtime dtype regression. The lab does not run the vendored server.py (vendor_tool/test_vendor only list it;
  `jina_v4_native` is an external import root). The RC-189/RC-378 prediction did not occur; no outcome changed, so nothing to class; triggers rows :35-36 corrected.
- (f): all five files byte-equal to de13f98db (rc247_stage_guard, settings_prodbug_fixes, gaussdb_conn,
  storage_artifact_gc, dataset_api_service). See finding 1.
- environment: every sampled env row fails before vendored behaviour: FileNotFoundError on
  test/testcases/configs.py and scripts/*.py, KeyError 'hosts' (rc262 at setup, passes under --lab-services; inv303 aftermath r1/r2).

## Q2: 8 classes.tsv rows vs raw logs -- all match
plan cli_isolated_round_trip (side_effect_denied, a); effective_config (vision_quantization added, c RC-357);
enrichment_golden_sources (digest, b blocked by a); t8_children (boundary kb_field, KbRow.__getattr__ canonical_query.py:445-448, U4 adds vision_generation to KB_FIELDS);
validate route_functions_are_pinned (route_drift) and protocol_error ('fatal' != 'ready') (c); env configs.py; env KeyError 'hosts'; (r) RC-270; (f) gaussdb get-args4 -> get-args5.

## Q3: anchors -- 10 sampled rows correct at HEAD
Claude: 96, 236, 390, 398, 497. Codex: 37/125, 121/171, 254, 270, 411.

## Verdict: APPROVE WITH CHANGES
No row hides an unowned vendor-behaviour change; the gate's "no (d)" holds. Fixes 1-3 are record text.
(Codex said REVISE on findings 1-3; all three are text and class-definition fixes with no reclassification to (d).)
