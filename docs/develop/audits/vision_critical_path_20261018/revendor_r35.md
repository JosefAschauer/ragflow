# Re-vendor r35 (fork inv-207 + inv-208): implementation evidence

Status: 2026-10-27, done: merged (fast-forward, `13f1e3e83`) and deployed 15:33 UTC. Branch `revendor/r35`, worktree `/home/jo/rf/ragflow_go-revendor-r35` (from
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
| `85de799ab`, `a71c5b8ea` | Evidence and raw logs (gates 1-6, mutants, gate-8 overrides) |
| `06fd06ebe`, `5a008216c` | Diff review r1 F2 (C3 cell wording), gofmt |
| `13f1e3e83` | Gate 8 evidence (merged and deployed at this commit) |
| `cfa17941f` (main) | Records: ledger, register, rebase prompt, handover |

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
| 8 13 TCM stub turns, worktree vs main control; classifier replay | **PASS** (§6) |

## 6. Gate 8 (2026-10-27, stub chat, no paid call; `revendor_r35/gate8/`)

Preflight: 0 RUNNING `ingestion_task`. The host had 12 GiB available (production `ragflow_test` holds 23.7 GiB since
its 13:31 deploy), so a watchdog stopped the harness below 3 GiB; the minimum was 6.6 GiB (worktree) and 10.4 GiB
(control). Overrides `gate8/compose.r35_g8tcm_{wt,main}.yml` (r34's, retargeted).

- **13 TCM turns:** worktree PASS 13/13, main control PASS 13/13. Call counts are equal on 12 turns. On
  `stomach_meridian_chart` the worktree made 151 calls, the control 106. The first log line that differs in that turn is a
  vision dense candidate score (point `a550a4cc…`, 25.7459 vs 26.0783); everything before it is identical, so the query
  embedding differed. That embedding comes from the live jina-embeddings-v4 runtime, shared with production. Alternating
  single-turn reruns (wt, main, wt, main) gave 106/105/105/106 calls and 26.0783 on all four
  (`gate8/rerun/rerun_results.txt`): a one-off variance of the live embedding, not r35. r34's runs of this turn on the
  same tree: 106, 106.
- **Reader effect of inv-208 on unframed lab data:** prompt image specs over the 13 turns, main → worktree: `page-crop`
  54 → 0, `stored` 450 → 490, `page` 465 → 460. No positional crop is cut from a page image without a frame, as
  designed (RC-28 §16); lab points carry no `vision_frame` until re-ingested or backfilled (B1/B2, not in r35).
- **Replay through the gateway checks (`s3b/classify.sh`, review F3):** worktree 1,567 requests, control 1,498, **0
  refusals** in both. Vision S25 by-id reads 11 → 36 and vision `exists` 64 → 113: the new `_fetch_page_frames` reads,
  all admitted (`gate8/replay/`).
- **Logs:** 16 tracebacks in each run, all `RuntimeError: object read failed: HTTP 404` before a `skipped image load
  failure` (the same 16 in the control and in r34's control: TCM page images missing in lab MinIO, pre-existing); 0
  `byte drift`; the known shutdown `Task was destroyed` / tracemalloc lines.

## 7. Diff review

`review_revendor_r35_diff_r1.md` (codex gpt-6-astra): SHIP WITH FIXES. F1 (records) is written at the deploy. F2: the
C3 unrestricted cell compared against a canonically encoded fake, so it proves an unchanged frame, not a verbatim
relay; the cell is renamed and its comment says so (`06fd06ebe`). Vendor provenance: all 1,297 manifest entries equal
the fork blobs at `9b5b74784`.

## 8. Deploy (2026-10-27 15:33 UTC; lab restarts pre-cleared, no Go change)

- **Preflight:** `ingestion_task` COMPLETED 115 / FAILED 9 / STOPPED 2, 0 RUNNING; 26 GiB available. Backup
  `/home/jo/rf/ragflow-go-lab/backups/ragflow_go_20261027_pre_r35.sql.gz` (dump completed 15:33:11). No Qdrant snapshot:
  r35 applies no lab-data step, and the r34 reader ignores the two new payload keys, so rollback is `git revert` of the
  r35 commits in `vision_sidecar/` plus the same recreates.
- **Deploy:** main fast-forwarded `53180f79f` → `13f1e3e83`; `vendor_tool verify` true (1,297 files, 0 `.pyc` under
  `vendor/`); api, admin, ingestor recreated (`--no-deps --pull never --force-recreate`).
- **Smoke** (`revendor_r34_step3a/datastep/smoke.sh`): 4 workers ready; TCM 4.9 s, Psychology 3.8 s, music 1.3 s, 30
  chunks each, code 0; TCM reranked 18.1 s, top 0.8947/0.8406/0.8359 (as r34); log scan 0 in all three services
  (`deploy/deploy_smoke.txt`).
- **Writer acceptance (throwaway, Jina encodes allowed):** dataset `68b1f3d3…`, r34's deploy settings (Docling, Yang PDF
  pp. 29-43, sha256 `93ac4dcd…`), COMPLETED 15:39:48. 7 vision points on pages 41-42 (`deploy/vision_points.json`):
  - page 41: `vision_frame` `{v 1, scale 2.0, render [1072, 1395], rotate 0, crop [129, 0, 1072, 1356], pad [0, 0]}`,
    stored 943×1356 = the cropped content;
  - structural crop `…::block-8::41`: `vision_crop_v` 1;
  - page 42: no frame. Reproduced offline on the same PDF in the lab image: `page_frame_support` = "sideways raster
    (DeepDoc uprights it before OCR)", the fork's rule.
  - The fork's own log lines do not reach the container log (the worker discards fork stdout/stderr), so the frame
    reason was reproduced rather than read.
  - Deleted through the Go API (code 0, `success_count` 1): GET 404, vision collection absent, 0 text points of the kb,
    0 `knowledgebase`/`document` rows, 0 RUNNING.
- **Observed, pre-existing, not r35:** the ingestor logs "Admin server is unavailable" every 3 s: it dials
  `0.0.0.0:9381` in its own network namespace (`ragflow-go-lab_chat-stub`), while the admin shares api's namespace and
  answers api's reports (200). r35 changed no compose file.
- **Not run:** `w1/l14_probes.sh` (no binary, compose or egress change in r35). The two main-only gate-4 failures were
  attributed to load and not re-run in isolation; the deployed tree passed both.
