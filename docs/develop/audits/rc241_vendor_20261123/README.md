# RC-241 lab port: vendor fork `c6a22f151` (invariant 256), 2026-11-23

Register RC-241 "Lab". Prod fixed it in fork `c6a22f151` (prod message, 2026-11-23); not live in prod yet (the
`ragflow_test` restart awaits the operator's OK). Branch `lab/rc241-vendor` in the worktree
`/home/jo/rf/ragflow_go-rc241`, commit `6e4170b57` (change).

## Unit

- `vendor_tool.py update --commit c6a22f151` with 4 paths (`update_c6a22f151.json`):
  - updated: `api/db/services/dialog_service.py`, `api/db/services/vision_toggles.py`,
    `test/unit_test/api/db/services/test_dialog_service_final_answer.py`,
    `test/unit_test/api/db/services/test_vision_toggles.py`;
  - new 0; closure: introduced 0, resolved 0, residue unchanged; `tests_required`: 84 files.
- Between each file's previous vendored commit (`ef1a26db7`, `606afdaa5`, `22bb64331`) and `c6a22f151`, the fork's
  only commit on the 4 files is `c6a22f151`. All 4 vendored blobs are sha256-equal to `git show c6a22f151:<path>`.
- `test_vendor.py`: new `RC241_COMMIT`. `PER_FILE_COMMITS` moves `dialog_service.py`, `vision_toggles.py` (from
  `RC230_COMMIT`) and `test_dialog_service_final_answer.py` (from `RC232A_COMMIT`), and adds `test_vision_toggles.py`.
- Lab reach:
  - The vendored `async_chat` runs on the lab's fork chat route (`canonical_answer.py:645` passes the stored dialog
    through and never reads the key).
  - No lab Go code reads `structured_citation_attribution`. The lab web writes only booleans
    (`chat-llm-setting-schema.ts:32`, `z.boolean()`).
  - No lab-owned sidecar or harness code constructs `VisionToggleState` or calls `load_toggle_state`.
  - The Go chat create/PUT/PATCH paths store any JSON value for this key (`validateChatLLMSetting`,
    `internal/service/chat.go:1126`, checks only the numeric fields). A stored non-bool, non-string value (e.g. `1`)
    now resolves to the default (False): the fork's deliberate contract (invariant 256). No lab writer, seed or default
    stores one.
  - Prod's gate lines (invariants 21, 256) live in prod's `scripts/verify_vision_rebase.sh`, which the lab does not
    carry.
- Failure state: if any check below fails, nothing is merged; if the recreate or verify fails, the merge is reverted
  and the services are recreated on the previous tree.

## Evidence

| Check | Result | File |
|---|---|---|
| `vendor_tool.py verify` | verified, 1370 files | — |
| `vendor_tool.py provenance --source ragflow_p1` | 1370 checked; 4 files at `c6a22f151` | `provenance.txt` |
| Host pytest `test_canonical.py test_vendor.py` | 104 passed, 8 skipped (baseline) | `host_pytest.txt` |
| `forktest.sh`, before (main checkout; 77 files) | 7 failed, 1701 passed | `forktest_before.txt` |
| `forktest.sh`, after (worktree; 77 files) | 7 failed, 1722 passed; failure set identical | `forktest_after.txt`, `forktest_*.failed` |
| Sidecar lab-runtime suite (`rc144_lab_port_20261118/run_sidecar_wt.sh`, worktree) | 41 modules, test counts identical to RC-239's per module; only `test_q1e_window` fails (19, pre-existing) | `sidecar_suite/`, `sidecar_suite_summary.txt` |
| pyright (lab config), worktree | 6 errors, 10 warnings; diagnostics identical to RC-230's worktree run (unresolved imports in untouched files) | `pyright.txt` |

Notes:

- **forktest file list** (`tests_run.txt`): `tests_required` minus the 8 files that import `api.apps` (RC-230's
  `tests_run_services.txt`; RC-142 class, they cannot collect in this harness), plus
  `test_openai_stream_no_duplicate.py`, as in RC-230. Against RC-230's list, `tests_required` adds
  `test_coverage_rc233_237.py` (collects and passes, as in RC-233).
- **forktest after.** +21 passes: `test_dialog_service_final_answer.py` 90 → 97 (the 7
  `test_rc241_stage2_claim_anchor_mode_follows_the_coerced_setting` cells) and `test_vision_toggles.py` 32 → 46 (the
  14 `test_rc241_structured_citation_attribution_is_coerced` cells); none in the failure set.
- **The 7 failures** are RC-230's pre-existing environmental set: `test_vision_toggles` ×2 (read the fork's `web/`,
  not vendored), `test_settings_prodbug_fixes` ×3, `test_text_sparse_inv172` ×2.

## Stub end-to-end (`e2e_rc241.py`, nothing paid)

Chat `966f337e` (TCM, answer and grounding model `lab-chat-stub`, script mode), the grounded Stage-2 route. Each case
writes `llm_setting.structured_citation_attribution` into the lab `dialog` row (`JSON_SET`), runs one non-stream turn
and reads the `claim_anchor_mode=` line of the Stage-2 request the stub received (`vision_grounded_answer.md:129`).
The value is restored to bool `false` afterwards.

| Case | stored | before (`e2e_before/`) | after (`e2e_after/`) |
|---|---|---|---|
| B0 | `false` (bool) | `False` | `False` |
| S0 | `"false"` (string) | **`True`** (RC-241 reproduced) | **`False`** (fixed) |
| B1 | `true` (bool) | `True` | `True` |

All six turns: http 200, api `fork answer turn` outcome `final`. The stored value reads `false` (bool) after each run.

## Review

sol r1 (`review_sol_r1.md`, Codex gpt-6.2-sol): SHIP, no findings. Q1 (vendored set complete and fork-equal; manifest
and `PER_FILE_COMMITS` consistent; no closure file missed), Q2 (no lab path depends on the raw `bool()` or builds
`VisionToggleState` positionally; the new field has a default) and Q3 (no lab writer stores a non-bool; the Go API can,
recorded above as the fork's intended contract) PASS. Impact checked with the `codegraph` CLI on the worktree.

## Deploy

2026-11-23 08:53Z.

- Preflight at 08:53:50Z: 0 active `ingestion_task` rows (COMPLETED 142, FAILED 14, STOPPED 4). `task` rows below 1:
  31 `artifact_enrichment` at progress -1 (failed, not running) and the 3 idle `visual_graph_due` markers.
- Merge `c0efb9fd1` into the main checkout (08:53:57Z), then at once api, ingestor and admin recreated with
  `docker compose -p ragflow-go-app -f docker/compose.go-app.yml up -d --no-deps --pull never --force-recreate`
  (started by 08:54:08Z). No Go change, so no binary build: the binary stays `11955eef`.
- In each container: binary `11955eef`, `/sidecar/manifest.json` sha256 equal to the repo's (`b45aea1c1231e603`),
  `vendor_tool.py verify` → verified, 1370 files, 0 restarts.
- Stub turns after the deploy: the table above (`e2e_after/`).
- Retrieval smoke 3/3 (Psychology, music, TCM; `w6_f2_gap_20261120/g9_smoke/smoke_retrieval.sh`): http 200, code 0,
  30 chunks each (`deploy/retrieval_smoke.txt`).
- Logs since the recreate (`deploy/logs_*.txt`): api 72, ingestor 53, admin 42 lines; 0 `byte drift|traceback|panic`,
  0 error lines.
- Rollback: revert the merge and recreate the three services the same way.

## Gaps

- G1: the 8 `api.apps` files of `tests_required` cannot run in the forktest harness (RC-142 class), as in RC-230.
- G2: the lab runs RC-241 ahead of prod's runtime until prod's `ragflow_test` restart (operator OK pending).
