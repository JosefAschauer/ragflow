# Re-vendor r34 step 1 evidence: inv-205 (RC-29) and inv-195 taken early (2026-10-26)

Plan: `revendor_r34_plan.md` step 1 (v3; reviews r1, r2). Operator OK for the by-hand re-copy, 2026-10-25.
Branch `revendor/r34` in worktree `/home/jo/rf/ragflow_go-revendor-r34`, commit `b3f5cf17f`.

## Change

- `vendor/api/db/services/vision_pipeline.py` = fork `45395f75a` blob (`git hash-object` `70d176c4…`, the same blob
  at fork `8d064d14a` and `e2261192e`): inv-195 (`_llm_generation_config` skips a setting whose stored
  `<key>_enabled` is false) and inv-205 (no derived page-context id for a document whose type is not PDF/VISUAL;
  such a region is its own `stored` image).
- Manifest: `record_lab_changes` (one-off `python3 -B -c`, manifest written with `render_manifest`). The record keeps
  fork digest `80d86769…`; registers RC-24, RC-25, RC-29; reason names `45395f75a`. `test_vendor.py` `LAB_CHANGES`:
  register list only.

## Gates (worktree)

- `vendor_tool.py verify`: verified, 1,234 files, the same 3 pre-existing missing local imports.
- Host pytest `test_canonical.py test_vendor.py`: 52 passed, 3 skipped.
- `pyright --project vision_sidecar/pyrightconfig.lab.json`: 0 errors (with the main checkout's untracked `.runtime/`
  linked in; without it, 6 import errors from the missing site-packages only).
- Lab-image unittest suite (the README module list; mounts as the ingestor's, `/sidecar` from the tree under test):
  worktree and main checkout both `Ran 943`, `failures=19, skipped=15`, the identical 19 failures, all in
  `test_q1e_window` (`docker` cannot run inside the test container). `lab_suite_step1.log`, `lab_suite_main.log`.
- Pins in the lab image (`--network none`, the inert config of `test_vendored_inv171.py`, scratch copies of the
  vendor): `test_vision_page_image_docs_inv205.py` (12) +
  `test_llm_setting_penalties_round3.py::test_dialog_generation_config_honours_a_stored_disabled_flag`:
  step-1 tree 13 passed; main tree (pre-change, the mutant) 13 failed.

## Behavioural acceptance (S3b step-0 harness, free stub topology)

`s3b/compose.record.yml` with `/sidecar` (and the vendor conf/prompts mounts) from the tree under test, all 13 TCM
turns of `w2a/cases.json`. Control = the same harness on the unchanged main tree the same day.

| | 2026-10-24 baseline | control (main tree, today) | step-1 tree |
|---|---|---|---|
| result | PASS 13/13 | PASS 13/13 | PASS 13/13 |
| "skipped image load failure" | 20 | 20 | 16 |
| RC-29 keys `a0844ae4…`, `53b8fcc7…`, `27794ce5…`, `4edefb06…` in the worker log | 5 lines | 5 lines | 0 (0 in every output file) |
| "page-image document lookup failed" | - | - | 0 |

- The 16 remaining skips are the 8 earlier-parse keys replayed from the production conversation (`s3e_enumeration.md`
  §3), unchanged: 2 each.
- The worker ran the new `SELECT t1.id, t1.type FROM document …` 26 times.
- Persisted `multimodal_prompt_image_specs`: `insomnia_acupoints` identical in all three runs (the 4 derived keys
  failed to load in the baseline and were not persisted). Run-to-run retrieval drift with unchanged code: baseline vs
  control differ in 5 of 13 turns; control vs step 1 in 1 (`citri_semen`), so that difference is within drift.
- `step1/`, `control/`: `step0_summary.txt` and the extracted skip lines.

The deploy is recorded in the ledger checkpoint.
