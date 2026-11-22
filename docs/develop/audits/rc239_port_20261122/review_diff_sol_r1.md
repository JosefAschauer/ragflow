# RC-239 diff review, sol r1

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.171.0, `-s read-only`; findings re-verified in-model.
Scope: `git show f580812c4` (lab/rc239-port). Codex left the tree unchanged (no tracked modifications).

## Impact checked

| Symbol | Tool | Callers / readers |
|---|---|---|
| `DatasetChunkMethodBlock` | `codegraph callers` + `codegraph impact` | `planForkDatasetConfig` (fork_routes.go:778) <- `updateForkDatasetPass` (fork_routes.go:511); `goldenRunners`/`TestGoldenCases` (golden_test.go). No other writer of the switch config. |
| `methodIndependentForkKeys` | grep (literal; new symbol) | only the carry loop dataset.go:423 and the golden runner. Not read by propagation (dataset.go:453 reads `visionParserConfigKeys` only) or ApplyKB: matches the fork's "not folded into VISION_PARSER_CONFIG_KEYS". |
| `visionParserConfigKeys` | codex: codegraph + literal | carry loop, VisionKeysChanged, propagation (dataset.go:450), ApplyKB (apply_dataset.go:53): unchanged. |
| `VisualGraphKeysChanged` -> `MarkVisualGraphDue` | read | fork_routes.go:570 compares stored vs next per visual_graph_* key (absent = None); the carry makes a switch a no-change. |

## Findings

None. No defect found by Codex or by the in-model verification.

## Answers

- Q1 YES. Go carries stored keys of `visionParserConfigKeys | methodIndependentForkKeys` only (dataset.go:422-426), no fill, no truthiness filter (false, "", null kept), `deepCopy` per value (the fork shares references; output contents identical). Request `parser_config` absent/null -> `truthy` false -> switch path, same as `not req.get("parser_config")`; stored config nil -> empty range, same as `(kb.parser_config or {})`. The 25 Go keys equal the fork's set (parser_config.go:210-236 vs fork 540a3fffb hunk 1; also pinned by the METHOD_INDEPENDENT_FORK_KEYS golden cell).
- Q2 YES. Vendored service sha ae207af3 / 242806 bytes match manifest; fork_sha256 1ed9258b = sha of the fork blob at 22bb64331 (verified); register [RC-119, RC-239]; LAB_CHANGES updated. The vendored service differs from the fork 540a3fffb blob only by the RC-119 hunk and the c05eedf06 `_delete_datasets_sync` hunk (diff checked); fork commits touching the file in 22bb64331..540a3fffb are exactly c05eedf06 and 540a3fffb. Test file 0f08fced / 63707 bytes = fork blob at 540a3fffb; only 540a3fffb touched it since 22bb64331, and it does not reference `release_document_file`.
- Q3 YES. `define("METHOD_INDEPENDENT_FORK_KEYS", ...)` (gen:334) records the piece and execs into NS before `wrap` of the chunk-method block (gen:375); the wrapped block resolves it from NS at call time. Piece sha registered in golden_test.go portedPieces. The four cells cover all 25 keys stored (omitted request config), the same with `parser_config: None`, a `tag` switch, and a sparse stored config with "" and None (no fill). Python pin (test_fork_settings_golden.py:162) checks len 25, disjointness from VISION_PARSER_CONFIG_KEYS, and per-key equality to stored for the all-keys cell (uses an "absent" sentinel, so a dropped key fails).
- Q4 YES. The route test stores symbol_domain, visual_graph_enabled=false, visual_graph_align_k=8, reads the persisted profile and counts `visual_graph_due` task rows. Pre-fix the carry assertion fails (mutant a: fork_routes_test.go:384 FAIL, go_mutant_a_old_predicate.txt:1604), and the marker assertion is independently discriminating: dropping false/8 makes `VisualGraphKeysChanged` non-empty (pyEqual(false, nil) is false) and `MarkVisualGraphDue` writes for the fork profile kb-f.

## Observations (no action in this diff)

- O1: forktest_before.failed and forktest_after.failed list the same two collection errors (test_ingest_prodbug_fixes.py, test_vision_settings_propagation.py: `KeyError: 'hosts'` in es_conn_pool at import). Identical before/after, so not a regression of this diff; it means those two files give no RC-239 evidence in the host forktest run. Confirm they run in the lab-runtime sidecar suite.
- O2: mutant b (one key dropped) is killed only by the golden cells; the route test passed under it (go_mutant_b_key_dropped.txt:50). Expected: the route test pins three keys, the golden pins all 25.

## Tests touched

internal/forksettings/golden_test.go, internal/service/dataset/fork_routes_test.go, vision_sidecar/test_fork_settings_golden.py, vision_sidecar/test_vendor.py, vendored test_dataset_api_service.py (fork blob). Not run by the reviewer (read-only brief).

## Verdict

SHIP
