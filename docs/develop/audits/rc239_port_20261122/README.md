# RC-239 lab port: a chunk-method switch keeps the method-independent fork keys (record, 2026-11-22)

Register RC-239. Prod fixed it in fork `540a3fffb` (invariant 255), not live in prod yet. Plan `plan.md` (sol r1
APPROVE WITH CHANGES, `review_plan_sol_r1.md`, folded). Branch `lab/rc239-port` in the worktree
`/home/jo/rf/ragflow_go-rc239`, commits `f580812c4` (change) and `e437de7f5` (evidence), merged as `774f04996`.

## Change

- Go: `methodIndependentForkKeys` (`internal/forksettings/parser_config.go`, the fork's 25
  `METHOD_INDEPENDENT_FORK_KEYS`). `DatasetChunkMethodBlock` carries the stored keys of
  `visionParserConfigKeys | methodIndependentForkKeys` with `deepCopy`, as stored: no fill, no truthiness filter.
  `visionParserConfigKeys` is unchanged (it also drives propagation and `ApplyKB`).
- `golden_test.go`: new digests (chunk-method block, the new constant) and runners for both constant helpers.
- `TestUpdateForkDatasetChunkMethodSwitch`: stores `symbol_domain`, `visual_graph_enabled: false` and
  `visual_graph_align_k`; asserts they are carried through the book and audio switches and that no
  `visual_graph_due` marker is written (plan F2: a switch no longer changes a `visual_graph_*` key).
- Vendor:
  - `dataset_api_service.py`: the two `540a3fffb` hunks applied on the RC-119 lab bytes (the constant after
    `_STRUCTURE_INDEX_TYPES`, and `carried = set(VISION_PARSER_CONFIG_KEYS) | METHOD_INDEPENDENT_FORK_KEYS`). The
    fork blob at `540a3fffb` is not taken: it also carries `c05eedf06`'s `_delete_datasets_sync` hunk, which calls
    `FileService.release_document_file`, absent from the vendored `file_service.py`. Lab change re-recorded: register
    `["RC-119", "RC-239"]`, `commit` `22bb64331` and `fork_sha256 1ed9258b…` kept (true for the base), sha
    `ae207af3…`, 242806 bytes. Prod confirmed the split.
  - `test/unit_test/api/apps/services/test_dataset_api_service.py`: vendored whole at `540a3fffb` (sha `0f08fced…`;
    only `540a3fffb` touched it since `22bb64331`).
  - `test_vendor.py`: `RC239_COMMIT`, the `LAB_CHANGES` register list, the test file in `PER_FILE_COMMITS`.
- Golden generator (`harness/gen_fork_settings_golden.py`): `define("METHOD_INDEPENDENT_FORK_KEYS", …)` as a source
  of the chunk-method block, a new helper `METHOD_INDEPENDENT_FORK_KEYS`, and 4 new cells:
  - every method-independent key stored (with reset keys, nested `ocr`, `ocr_override: null`, false values);
  - the same with `parser_config: null`;
  - a switch to `tag` (no method defaults);
  - only some keys stored, with `""` and `None`: none filled.
- Golden diff (plan F5/C3): the new helper and cells; the header's `extracted` and `sources`; the block's sources.
  9 existing cells changed, each only by added carried keys (0 removed, 0 altered): `production KB shape` 12, 13,
  14, 15, 17, 18, 19, 21, 22 (naive → book). Their stored configs already held A keys.
- `test_fork_settings_golden.py`: `test_method_independent_fork_keys` (25 keys, disjoint from the vision set, each
  carried as stored in the all-keys cell; an absent sentinel makes a dropped key fail).
- `embedding_check_golden.json`: only `source_sha256` changes, to the new vendored sha (plan F1).

## Evidence

| Check | Result | File |
|---|---|---|
| `vendor_tool.py verify` | verified, 1370 files | — |
| Host pytest `test_vendor.py test_canonical.py` | 104 passed, 8 skipped (baseline) | — |
| Host pytest golden and embedding-check files | 34 passed | — |
| `go-lab-test.sh` `--test` forksettings/..., service/dataset/... | ok | `go_test.txt` |
| Mutant a: old predicate (vision keys only) | killed (golden cells and the route test) | `go_mutant_a_old_predicate.txt` |
| Mutant b: one key dropped from the Go set | killed (golden cells; the route test pins 3 keys only) | `go_mutant_b_key_dropped.txt` |
| Mutant c: carries only truthy values | killed | `go_mutant_c_truthy_only.txt` |
| `forktest.sh`, before (main checkout) and after (worktree), this update's `tests_required` | 18 failed / 178 passed → 18 failed / 182 passed; failure set identical; +4 = the RC-239 pins | `forktest_*.txt`, `forktest_*.failed` |
| Sidecar lab-runtime suite (`rc144_lab_port_20261118/run_sidecar_wt.sh`, worktree) | per module equal to RC-233's except `test_fork_settings_golden` 27 → 28 tests OK (the new test); only `test_q1e_window` fails (19, pre-existing) | `sidecar_suite/`, `sidecar_suite_summary.txt` |
| pyright (lab config), worktree | 6 errors, 10 warnings; equal to baseline | `pyright.txt` |

Notes:

- **forktest.** This update's `tests_required` differs from RC-233's file list, so its failure set does too: the 18
  failures (`test_settings_prodbug_fixes.py` ×3, `test_dataset_structure_merger.py` ×6,
  `test_structure_rows_excluded_inv229.py` ×8, `test_graphrag_pause_contract.py` ×1) are the same before and after.
  They are environmental and pre-existing:
  - 17 are in RC-209's recorded pre-existing set (`rc209_232a_vendor_20261121/forktest_after.failed`); the log shows
    `KeyError: 'hosts'` (RC-142 class, no doc-store config in the forktest runtime);
  - `test_graphrag_pause_contract.py` (not in RC-209's run) reads `web/src/pages/dataset/dataset/generate-button/
    hook.ts`, which the vendor tree does not carry (`FileNotFoundError`).
- **Collection errors (O1).** `test_ingest_prodbug_fixes.py` and `test_vision_settings_propagation.py` fail collection
  with `KeyError 'hosts'` (RC-142 class) and are left out of both runs (`collection_errors.txt`). They give no RC-239
  evidence (gap G1).

## Review

- Plan: sol r1 APPROVE WITH CHANGES (`review_plan_sol_r1.md`); F1-F8 folded into `plan.md`.
- Diff: sol r1 (`review_diff_sol_r1.md`) on `f580812c4`: no findings; Q1-Q4 YES. O1 (the two collection errors) and
  O2 (mutant b is killed by the golden only) are recorded above.

## Deploy

2026-11-22 22:16Z.

- Preflight at 22:16:15Z: 0 active `ingestion_task` rows (COMPLETED 142, FAILED 14, STOPPED 4). `task` rows: 31
  `artifact_enrichment` at progress -1 (failed, not running), the 3 idle `visual_graph_due` markers, and the
  rest completed (progress 1).
- Binary: sha256 `11955eef73b0e680`, built with `build.sh --go` in the offline builder (root `build-u2adm`), linker
  Ubuntu LLD 20.1.8, from the worktree at `f580812c4`. Its `internal/` and `cmd/` trees equal the merge's
  (`a5a01683…`, `7fc507d9…`). `--api`, `--ingestor` and `--admin --help` print usage inside
  `ragflow-go-lab-app:local` (`deploy/help--*.txt`).
- Merge `774f04996` into the main checkout, then at once:
  - the previous binary backed up as `ragflow-go-lab/backups/ragflow_server.pre-rc239-20261122T221626`
    (`809bdef7`);
  - the new binary written and renamed into `build/bin`;
  - api, ingestor and admin recreated with `--no-deps --pull never --force-recreate` (22:16:28Z).
- In each container: binary `11955eef`, `/sidecar/manifest.json` sha256 equal to the repo's (`19899df315bbccc4`),
  `vendor_tool.py verify` → verified, 1370 files, 0 restarts.
- Live check (`smoke_rc239.py`, output `deploy/smoke_out.txt`): 11/11 PASS.
  - A throwaway fork dataset (naive) with `symbol_domain: music`, `visual_graph_enabled: false`,
    `vision_autocrop: false` and `chunk_token_num: 777`; `PUT {"chunk_method": "book"}` alone.
  - GET: `chunk_method` book; `fork_parser_config` keeps the three keys as stored; `chunk_token_num` reset.
  - The `fork_dataset_profile` row holds the same; 0 `visual_graph_due` markers; the dataset deleted (GET 404).
  - The first run read the upstream `parser_config` field instead of `fork_parser_config` and failed that one check
    (`deploy/smoke_out_r1_wrong_field.txt`: the PUT and GET bodies there already show the keys kept in
    `fork_parser_config`). The script was corrected and the whole check rerun on a fresh dataset.
- Retrieval smoke 3/3 (Psychology, music, TCM): http 200, code 0, 30 chunks each (`deploy/retrieval_smoke.txt`).
- Logs since the recreate (`deploy/logs_*.txt`): api 95, ingestor 53, admin 39 lines; 0 `byte drift|traceback|
  panic`, 0 error lines.
- Rollback: restore the backup into `build/bin` (write and rename), revert the merge, recreate the three services.

## Gaps

- G1: the two collection-error files (O1) give no RC-239 evidence in forktest.
- G2: the 18 forktest failures under this `tests_required` are environmental (above); they give no evidence for the
  code they cover in this runtime.
- G3: the lab runs RC-239 ahead of prod's runtime until prod's `ragflow_test` restart (operator OK pending).
- Register: RC-239 updated; C1, C2 and C4 filed as RC-246, RC-247 and RC-248.
