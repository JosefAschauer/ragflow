# Re-vendor r35 (fork inv-207 + inv-208): implementation evidence

Status: 2026-10-27, in progress. Branch `revendor/r35`, worktree `/home/jo/rf/ragflow_go-revendor-r35` (from
`53180f79f`). Plan: `revendor_r35_enumeration.md` v2 (review r1 applied). Raw outputs: `revendor_r35/` (gates,
mutants, gate 8 overrides).

## 1. Impact checked

Go symbols touched: none outside tests. The changed Go files are `internal/forksettings/golden_test.go` (one
`portedPieces` hash), `internal/forkquery/gateway_test.go` (new `TestPageFrameReachesTheWorker`) and
`internal/ingestion/forkindex/visiongateway_test.go` (two admit cells in `TestVisionUpsertChecks`). The gateways under
test (`checkVisionPoint`, `serveNeighbours`, `checkNeighbourFetch`, `checkScroll`/`hydrationLeaf`) were read for the
enumeration and in review r1 (CodeGraph explore). The deployed Go binary does not change in r35.

## 2. Commits

| commit | step |
|---|---|
| `c4bbfe206` | V: `vendor_tool.py update --commit 9b5b74784…` with 25 `--path`; 1,297 files, `source_head` = target, closure unchanged (2 missing local imports), 0 `lab_change` records |
| `0ae05e0c1` | S/G: `fork_settings_golden.json` and `q1_retrieval_goldens.json` regenerated in the lab image (`revendor_r34/core/gen_run.sh`, `--network none`); `portedPieces["ParserConfig (validation, F-b)"]` → `4950c2fb…` |
| `eb8291bce` | Pins: C1, C3 (two cells), C2 |

## 3. Results against the enumeration

- **C7 settings golden:** 715 cases, **0 changed**. Only `ParserConfig`'s piece hash moved; six other validation pieces
  moved only their line spans (one inserted line). Review F2's expectation that created-dataset outputs gain
  `vision_patch_snap: false` did not hold: the generator hashes the request-model classes and does not run them
  (`gen_fork_settings_golden.py:389-391`, "hashed, not run"). The lab validator worker runs the vendored class itself,
  so the new field is validated there without a Go port. Correction to the enumeration: the corpus
  (`fork_settings_corpus.json`) is a fixed generator input of production data shapes, not regenerated.
- **C8 retrieval golden:** the enumeration expected no case change; 53 vision chunks now carry the target's empty
  defaults `grounded_image_id: ""` and `vision_crop_v: null` (`_apply_vision_payload`'s reset list); nothing else moved
  except `vendored_source_head`.
- **C5 snap read:** pinned by the existing recorded S21 hydration body. The snap call (`search.py:1044`) passes the same
  condition, kb ids and offset arguments as `_fetch_text_chunks_by_ids` (`search.py` S21); its field list is applied
  client-side (every admitted query sends `with_payload: true`). No separate cell.
- **Go after the regeneration:** `forksettings`, `forksettings/validate`, `forkquery` (+`labdata`, `route`, `worker`),
  `ingestion/forkindex` all `ok`.

## 4. Pins and mutants

| pin | mutant | result |
|---|---|---|
| `TestGoldenPiecesMatchThePorts` (ParserConfig hash) | old hash `ed41e74d…` restored | FAIL "golden piece … moved" |
| C1 page point + `vision_frame` admitted | gateway refuses a payload with `vision_frame` (M1) | FAIL |
| C1 structural point + `vision_crop_v` admitted | gateway refuses `vision_crop_v` (M4) | FAIL |
| C3 restricted: frame intact, other documents removed | answer drops `vision_frame` (M2) | FAIL |
| C3 unrestricted: unchanged (byte-equal to the backend answer; the fake encodes canonically, so this proves the frame arrives unchanged, not a verbatim relay; review F2) | relay alters the bytes (M3) | FAIL |
| C2 `with_geometry=True` under `isolate()` (lab image, 43.8 s) | none: the cell pins the lab runtime (isolate + container bounds) around fork code; the fork's own writer pins cover the function | n/a |
| fork inv-208 writer pins (`test_vision_frame_writer_inv208.py`) | `_positions_bbox` without `* scale` (scratch vendor copy) | 3 failed, 4 passed |
| fork inv-207 grounded image id | `_ground_page_candidates` drops the `grounded_image_id` write | killed by `test_page_grounding_inv206.py` (1 failed); `test_grounded_image_id_inv207.py` does not cover the write (it pins `_apply_vision_payload` and hydration) — the enumeration named the wrong file |

Logs: `revendor_r35/mutants/`, `revendor_r35/gates/go_new_cells.log`, `revendor_r35/gates/c2_isolate.log`.

## 5. Gates

| gate | result |
|---|---|
| 1 `vendor_tool.py verify` | verified, 1,297 files (`gates/gate1_verify.json`) |
| 2 host pytest, named files (r34's 13) | 243 passed, 228 skipped (r34: the same) |
| 3 `pyright --project vision_sidecar/pyrightconfig.lab.json` | 0 errors (first run 6 import errors: the worktree had no `.runtime/vision`, which `extraPaths` names; linked to main's, gitignored) |
| 5 vendored pins (14 files: 6 new, 8 changed; lab image, scratch vendor, inert config) | 14/14 green, 590 passed (`gates/gate5/`) |
| 4 lab-image unittest, one module per process, worktree vs main (32 modules each, run concurrently) | worktree: 30 OK; 2 fail, both also on main and environmental: `test_q1e_window` 19 (no `docker` in the `--network none` suite container, as in r34) and `test_q1e3_prodbug` n8a (reads `/internal/forkquery/labdata/textvectors_test.go`, which the suite container does not mount). Main additionally failed `test_retrieval_goldens` (child exit −9, SIGKILL under the concurrent load) and `test_canonical_answer` a14 (timing-sensitive `late_fallback`); both pass on the worktree in the same run (`gates/gate4/`) |
| 6 Go all-unit `build.sh --test ./...` | **EXIT 0, 147 packages ok** — the first green all-unit run since `66c4076a9` (F5 build tag, `53180f79f`) (`gates/gate6_all_unit.log`) |
| 8 13 TCM stub turns, worktree vs main control; classifier replay | pending |
