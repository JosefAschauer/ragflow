# RC-239 lab port: a chunk-method switch keeps the method-independent fork keys (plan, 2026-11-22)

Register RC-239. Prod fixed it in fork `540a3fffb` (invariant 255; enumeration
`ragflow_p1:docs/develop/audits/prodbug_round4_20261025/rc239_enumeration_20261122.md`), not live in prod yet.
Worktree `/home/jo/rf/ragflow_go-rc239`, branch `lab/rc239-port`.

## Hard facts

- The lab's dataset update route is Go: `updateForkDatasetPass` → `planForkDatasetConfig` →
  `forksettings.DatasetChunkMethodBlock` (`internal/service/dataset/fork_routes.go:778`). `stored` is the whole fork
  profile config (`ForkProfileDAO.UpdateConfig`), and `next = work["parser_config"]` is written back whole
  (`fork_routes.go:543-575`). The vendored `update_dataset` is not served; it feeds the golden generator only.
- `DatasetChunkMethodBlock` has one production caller (`fork_routes.go:778`) and one test runner
  (`golden_test.go:503-507`). `visionParserConfigKeys` also drives propagation (`dataset.go:196`, `:451`) and
  `ApplyKB` (`apply_dataset.go:53`, `:59`): it stays unchanged, as prod's `VISION_PARSER_CONFIG_KEYS` does.
- The vendored `api/apps/services/dataset_api_service.py` is a lab change (RC-119) on fork base `22bb64331`
  (`fork_sha256 1ed9258b…`). The fork touched the file twice since: `c05eedf06` (RC-146/147, `_delete_datasets_sync`
  calls `FileService.release_document_file`) and `540a3fffb` (RC-239). The vendored `file_service.py` has no
  `release_document_file`, so taking the fork blob at `540a3fffb` would leave a call to a missing function.
  `vendor_tool.py update` refuses a moved fork blob under a lab change unless it is retired (`:987-1004`), and
  retiring would drop RC-119, which prod has not taken.
- The fork's `test_dataset_api_service.py` changed only in `540a3fffb` since `22bb64331` (+92 lines, the RC-239 pins).
- `validation_utils.py` and `api_utils.py` are unchanged in the fork since `22bb64331`. `vision_rag.py` changed only in
  `c4ac83413` (a new resolver, no key change), so the completeness pin's inputs hold against the vendor tree.
- `harness/gen_fork_settings_golden.py` reproduces the committed golden byte for byte on the host
  (`PYTHONHASHSEED=0`, checked 2026-11-22). The chunk-method block is cut by statement (`:372-374`). After the
  change it reads the module global `METHOD_INDEPENDENT_FORK_KEYS`, which the generator must `define`.

## Units

U1 (vendor) and U2 (generator) are sequential: U2 reads U1's bytes. U3 (Go) reads U2's golden.

- **U1, vendor.**
  - `vendor_tool.py update --commit 540a3fffb --path test/unit_test/api/apps/services/test_dataset_api_service.py`
    (plain entry).
  - On the lab bytes of `dataset_api_service.py`, apply exactly the two `540a3fffb` hunks: the constant after
    `_STRUCTURE_INDEX_TYPES`, and the `carried` line in the switch branch. Re-record with
    `vendor_tool.record_lab_changes`:
    - `register ["RC-119", "RC-239"]`, plan = this file;
    - the reason states that the RC-239 hunk is fork `540a3fffb`'s, applied on base `22bb64331`, and why
      (`c05eedf06` not taken);
    - `fork_sha256` stays `1ed9258b…` and `commit` stays `22bb64331`, both truthful for the base.
  - `test_vendor.py`: `LAB_CHANGES` register list; `PER_FILE_COMMITS` gets the test file at a new `RC239_COMMIT`.
  - Failure state: `vendor_tool.py verify` or `test_vendor.py` red. Then nothing is committed.
- **U2, golden generator.**
  - `define("METHOD_INDEPENDENT_FORK_KEYS", dataset_service, ...)`, and add it to the block helper's sources.
  - Add a helper `METHOD_INDEPENDENT_FORK_KEYS` (value, sorted), like `VISION_PARSER_CONFIG_KEYS`.
  - New chunk-method cells (sol flagged that no current cell seeds an A key):
    1. A keys stored with reset keys: `symbol_domain`, `visual_graph_enabled: false`, `visual_graph_neighbor_k`,
       `vision_autocrop: false`, `vision_score_threshold`, `ocr` as a nested dict, `ocr_override: null`,
       `mineru_lang`, `tag_kb_ids`, `chunk_token_num`.
    2. The same with `parser_config: null` in the request.
    3. A switch to `tag` (no method defaults).
  - Regenerate the golden. Its diff is limited to the new helper and cells, the block's source digest, and
    existing cells whose stored config already holds an A key (each one listed in the record).
  - Failure state: generator exit ≠ 0, or a diff outside that list.
- **U3, Go.**
  - `methodIndependentForkKeys` in `parser_config.go` (the 25 keys). `DatasetChunkMethodBlock` carries
    `visionParserConfigKeys[k] || methodIndependentForkKeys[k]` with `deepCopy`.
  - `golden_test.go`: new digests (the block, the new constant helper) and a runner for the constant helper.
  - Mutants, each must fail `build.sh --test ./internal/forksettings/...`: (a) the old predicate (vision keys only);
    (b) one key dropped from the Go set.
  - Failure state: a test red, or a surviving mutant.

## Review r1 folded (sol, `review_plan_sol_r1.md`: APPROVE WITH CHANGES)

- **F1 (High):** `embedding_check_golden.json` pins the vendored file's sha (`test_fork_embedding_check.py:86-87`).
  Regenerate it with `harness/gen_embedding_check_golden.py`; only `source_sha256` changes. Its test runs in the
  sidecar suite.
- **F2:** after the port, a switch no longer drops `visual_graph_*`. So `VisualGraphKeysChanged`
  (`fork_routes.go:570`) no longer marks the graph due on a switch alone.
  - Decision: correct. The graph's inputs are unchanged, and the fork has no such marker.
  - Pin: `TestUpdateForkDatasetChunkMethodSwitch` stores `symbol_domain` and `visual_graph_enabled: false`. It asserts
    both are carried and that no due marker is written. Its doc comment is updated.
- **F3:** forktest runs `test_dataset_api_service.py` explicitly. Use this update's `tests_required` for both the
  before and after runs.
- **F4:** run the lab-runtime sidecar suite (`rc144_lab_port_20261118/run_sidecar_wt.sh`) and compare it per module
  with RC-233's.
- **F5/C3:** the allowed golden diff also covers the whole-file sha in `header.sources` and the `lines` ranges of
  every piece below the constant. Changed existing cells are listed in the record, not presumed absent.
- **C5:** the unit route test runs through a fake validator, so it covers the absent shape. The null shape is a
  golden cell. The live check also reads the profile row and the due marker.
- **F7 / C4:** add mutant (c), which carries only truthy values. Cell 1 seeds all 25 keys, so a missing key fails.
- **F8:** `lab_change.plan` keeps `rc119_parent_child_design.md`, and the reason names RC-119 and RC-239 with this
  plan's path. Run the `vendor_tool update` of the test file before the hand edit (update runs `verify` first).

## Verification

- `bash build.sh --test ./internal/forksettings/... ./internal/service/dataset/...`.
- Host: `python3 -B vision_sidecar/vendor_tool.py verify`; pytest of the named files `test_vendor.py`,
  `test_canonical.py` and `test_fork_settings_golden.py` (named files only).
- The vendored pin file runs in the lab image (`forktest.sh`, the RC-233 file list plus nothing new). The four new
  RC-239 tests must pass, and the failure set must stay equal to RC-233's (2 × `test_text_sparse_inv172`).
- pyright (lab config): equal to the baseline.
- Review: sol r1 on this plan, sol r1 on the diff.

## Deploy and live check

- Merge, build (`build.sh --go`, offline builder `build-u2adm`, LLD 20), back up the binary, write and rename it, then
  recreate api, ingestor and admin, as in the RC-233 record. The manifest changes, so the recreate is required.
- Preflight: 0 RUNNING ingestion tasks.
- Live: a throwaway dataset with `symbol_domain`, `visual_graph_enabled: false` and `vision_autocrop: false`. PUT
  `{"chunk_method": "book"}` alone, then GET: the three keys are kept and the method defaults apply. Delete the
  dataset. Then smoke retrieval on the three test datasets and scan the logs.
- After the deploy, the lab runs RC-239 ahead of prod's runtime (prod's restart is pending). The register records it.

## Register (same session, after the deploy)

- RC-239: lab FIXED and DEPLOYED (merge, binary); prod FIXED in code `540a3fffb`, not live.
- New, from prod's enumeration:
  - RC-246 (C1): upstream-owned keys are reset on a switch.
  - RC-247 (C2): six vision ingestion keys outside `VISION_PARSER_CONFIG_KEYS`, with the lab reach checked in Go.
  - RC-248 (C4): fork-only, the upstream HTTP switch assertions.
- `image_table_context_window`: no entry (prod's note).
