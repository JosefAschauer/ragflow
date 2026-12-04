# RC-344 lab sidecar twin: deploy record (2026-12-04)

Unit: the vendored `_chars_text` geometric gap guard is `_has_unspaced_script` (fork `a05090c0f`, invariant 296,
D1 (a)) on both glyphs; D1 decision pins on the sidecar and Go sides. Register RC-344 (now DONE in the lab), rebase
prompt L96.

## Branch and review
- `p-parsers/rc344` in `/home/jo/rf/ragflow_go-p-parsers`: `3e7cae753` (fix, pins, manifest), `2ae8daf04` (sol r1
  F2 and F3 pins), `9f78e6a4a` (Go comment: the fork pins the right-side comma since `1d9c712e9`).
- One sol pass (`codex-code-reviewer`, TIER regular): APPROVE WITH CHANGES. F1 (register text) done at the merge, F2
  (`A`+`，` cell, both sides) and F3 (dropped-space `suppress` cell) fixed. No runtime finding.
- Mutants, each killed by a named cell: sidecar M1 (`_CJK_PATTERN` only), M2 left-only, M3 right-only, M4
  wide-punctuation skip, M5 CJK half dropped, M6 over-guard, M7 right-only comma over-guard, M8 `not suppress`
  removed; Go G1 left-only, G2 wide-punctuation skip, G3 over-guard, G4 `IsCJK` only, G5 right-only comma.
- Lead re-runs on the branch: `test_rc344_gap_guard` 7 OK; Go `TestLineToTextBoxGapGuardByScript` PASS; vendor verify
  true.

## Before the window
- The full lab-image module loop on the deployed checkout (before the merge, `93a836bac`..`2b2982cb7`, docs-only
  changes): 44/45 modules OK, 1,673 tests; `test_q1e_window` fails 19 tests because the image has no `docker` binary
  (the known exception, as in T1). The T2 oracle (`../oracle_t2/`) finished before the merge, so it ran on the old
  parser bytes throughout.
- Preflight 09:42Z: `ingestion_task` COMPLETED 187, FAILED 16, STOPPED 4, nothing queued or running; open `task` rows
  31 `artifact_enrichment` at -1 (lane-capped) and 3 `visual_graph_due`.

## Window (09:42:41 to 09:43:04Z)
- `docker compose -p ragflow-go-app -f docker/compose.go-app.yml stop api ingestor admin`.
- `git merge --no-ff p-parsers/rc344` → `dc630a3e3`. `vendor_tool.py verify`: true. No binary change (the Go change
  is test-only), no schema change.
- `up -d --no-deps --pull never --force-recreate api ingestor admin` (the manifest changed: the Go ingestor computes
  its sha once per process).

## After
- api, ingestor, admin running, 0 restarts; `/sidecar/manifest.json` (md5 `d900b1e4`) and
  `/sidecar/vendor/deepdoc/parser/pdf_parser.py` (md5 `ab767163`) equal the repo in all three.
- Retrieval smoke (`smoke_retrieval.txt`): Psychology, music and TCM http 200, 30 chunks each.
- Log scan from 09:42:50Z (`logs_*.txt`): 0 hits for `byte drift|traceback|panic|stack overflow`, 0 error lines.
- Affected sidecar modules on main against the live mount: see "Post-merge modules" below.
- Not part of this unit, noted: two old host `__pycache__` directories (`vision_sidecar/`, `vision_sidecar/harness/`,
  cpython-310 files from October, gitignored) sit outside `vendor/`; the lab runs Python 3.13 and `vendor_tool verify`
  passes. Left as found.

## Post-merge modules

On main `dc630a3e3`, lab image, the running ingestor's mounts (the live `/sidecar`), one module per process:

| Module | Result |
|---|---|
| `test_rc344_gap_guard` | 7 OK |
| `test_rc329_boundary_space` | 25 OK |
| `test_text_layer_space` | 3 OK |
| `test_pdf_text_layer` | 31 OK |
| `test_vendor` | 58 OK (4 skipped) |
| `test_canonical` | 80 OK (1 skipped) |
