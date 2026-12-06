# R1 re-vendor at fork `de13f98db` (2026-12-06)

Unit R1 of `../revendor_enum_20261205/ENUMERATION.md` §3: the parser component P (RC-129 c1, RC-389/393/394, RC-344,
RC-408), RC-410 and RC-417. Branch `r1/revendor`, worktree `/home/jo/rf/ragflow_go-r1`, off `spike/go-qdrant-rc1`
`787650f7f`. The enumeration (sol r2 SHIP WITH FIXES, at its review cap) is the plan. This record holds the delta
since it was written and the evidence. Fork source: `/home/jo/rf/ragflow_p1` at **`de13f98db`**, read with
`git show` only.

## 1. Delta against the enumeration (pinned at `55f918263`)

- **Prod moved 50 commits** (`55f918263..de13f98db`). Across the R1 files, plus `task_executor.py`, `vision_rag.py`
  and `scripts/backfill_vision_frames.py`, only three files changed: `rag/utils/page_orientation.py` (`cbc680fa2`,
  RC-417, invariant 316), `deepdoc/parser/landscape.py` (`8188b2d27`, docstring only) and
  `scripts/backfill_vision_frames.py` (`cbc680fa2`). The 17 component-P files, `chunk_service.py` and `sections.py`
  are byte-identical to `55f918263`.
- **The vendor did not move either.** `git diff b0b924664 HEAD -- vision_sidecar/vendor vision_sidecar/manifest.json`
  (the enumeration's dry-run commit up to the branch base) is empty. The three-way merges of `pdf_parser.py`,
  `naive.py` and `test_pdf_garbled_detection.py` at `de13f98db` are identical to the enumeration's `lab/*.merged`
  (conflict labels aside), and `check_f1_resolution.py` passes on the regenerated `pdf_parser.py` merge.
- **The backfill script stays in R2 (handover 06f corrected).** Handover 06f said that R1 also carries
  `scripts/backfill_vision_frames.py`. The enumeration's §9 "Lab call" says the opposite, and the code agrees:
  - The lab entry sits at `121177aa2`, and `6a21c9db9` (RC-267 step 4, generation-aware collections) lies between
    it and `cbc680fa2`.
  - A whole-file move would take step-4 code. The 23-path dry run (`dryrun_r1b_de13.json`) shows
    `introduced []`, but §2 records that the static closure misses method-call coupling, so a clean check does
    not clear the file.
  - The file therefore moves with R2, together with its pin `test_backfill_turned_at_parse_inv316.py` (as prod
    assigned it). No lab path runs the script (§9).
- **Path set (22, `r1_paths.txt`):** `split_r1min.txt` (19), plus `page_orientation.py`, `landscape.py` and the
  prod pin `test_sideways_detector_inv316.py`. `test_rc410_chunk_order.py` was added after the carries (§2).
- **Dry run at `de13f98db` (`dryrun_r1_de13.json`):** 13 updated, 6 new, 3 retired (`pdf_parser.py`, `naive.py`,
  `test_pdf_garbled_detection.py`). The closure shows introduced `[]` and resolved `[]`. `missing_local_imports` is
  the recorded residue (`dla_cli`, `rag.svr.jina_server`). There are 302 `tests_required`: the enumeration's 299 plus
  `test_sideways_detector_inv316.py`, `test_vision_frame_inv208.py` and `test_structural_vision_ocr.py`. The last
  two exist already and are listed because `page_orientation.py` moves.
- **Settled in the enumeration's §10, not re-opened:** the chunk-order consumers (`oracle_run.py`,
  `forkrun/runner.go:978-985`) and the Go twin of RC-389/393/394 (none). Handover 06f still listed them as open.

## 2. What was applied (commits on `r1/revendor`)

1. `0c3f0f3b4`: `vendor_tool.py update --commit de13f98db`, 22 `--path`, 3 `--retire-lab-change`; output
   `update_de13f98db.json`, which matches the dry run.
2. `9e5c6d85d`: the re-ports and carries, recorded as lab changes (`scripts/record_lab_changes.py`, specs
   `spec_r1.json`).
   - `deepdoc/parser/pdf_parser.py`: the resolution rule of §3, in code. Take the lab side of each of the 3
     conflicts, then drop the 3 fork-placed AST-equal duplicates (`check_f1_resolution.resolve_lab_side` +
     `drop_equal_duplicates`). `check_f1_resolution.py` passes on the vendored file, and all 18 lines that
     `43ec98994` adds (RC-389/W3) are present. The lab delta over fork HEAD is 306 lines; it was 343 over the base.
   - `rag/app/naive.py` and `test_pdf_garbled_detection.py`: clean merges (0 conflicts).
   - `rag/svr/task_executor.py` and `rag/utils/vision_rag.py`: `git diff 5166002f3^ 5166002f3` for those two files,
     `git apply` onto the lab bytes. It applied without fuzz: 14 and 43 changed lines, exactly the commit's. The
     entries keep commit `22bb64331` and their fork digest; their register lists gain RC-410.
3. The last commit holds the pins and bookkeeping:
   - **`test_rc410_chunk_order.py`** comes from a second named-file `update` (`update_rc410_pin.json`, introduced
     `[]`). It becomes a lab change: the resync case patches `KnowledgebaseService.get_by_id`, which the lab
     `sync_vision_points_to_chunk` reads, instead of `get_vision_state`/`get_vision_generation`. Those two come
     from RC-267 and are held.
   - **`test_rc344_geometric_word_space.py`** becomes a lab change. The cells run through `_chars_text`. The
     call-site check names `__ocr`'s `self._chars_text(box_chars, page_chars=chars)`, the only production caller.
   - **`test_text_layer_space_rc129c1.py`** becomes a lab change. The call-site check asserts
     `if cls._keeps_text_layer_space(text):` in `_chars_text`.
   - **`test_sideways_detector_inv316.py`** stays the fork blob (no lab change). Its P1 cell reads
     `fixtures/rc408_wraps.pdf`, which the vendor allowlist cannot take, so P1 fails in `forktest.sh` with
     `FileNotFoundError`. That is recorded, not hidden: P1 runs in the lab module below against the lab copy of the
     fixture (§11 "RC-417 fixture", option (i)).
   - **New lab module `vision_sidecar/test_rc417_sideways_detector.py`** with the fixture at
     `vision_sidecar/testdata/rc417/rc408_wraps.pdf` (md5 `05f44159…`, the fork pin's `_FIXTURE_MD5`; not
     gitignored). It covers:
     - P1 in both callers, plus the frame probe `_page_geometry`;
     - **RC-478:** the decision and its two components at 216 and 648 dpi, upright and turned by 90 and by 270
       degrees. All six cells are upright and agree. The edge ratio is resolution-dependent (0.144/0.202 at 216,
       0.076/0.085 at 648), but its direction does not change.
   - **Bookkeeping:**
     - `test_vendor.py`: `R1_COMMIT`, 23 `PER_FILE_COMMITS` rows and 8 `LAB_CHANGES` rows (3 new; 5 with a changed
       digest or register).
     - The two goldens that pin the `vision_rag.py` digest: `fork_settings_golden.json` regenerated (only the
       digest changes) and `plan_enrichment_golden.json` (digest).
     - README: 48 modules.
     - Rebase prompt L105.

## 3. Evidence

| Check | Result | File |
|---|---|---|
| `vendor_tool.py verify` | verified, 1393 files | (command output) |
| `vendor_tool.py provenance` | 1393 checked, 20 lab changes, 23 entries at `de13f98db` | `provenance.txt` |
| Runtime path, RC-417 (control `rc417_control/control.py`, R1 tree mounted at `/tree`, one-off lab container, network none) | `SIDEWAYS (1786, 2526) False`; `page_sources` `text`/`visible_text_layer`; the chunk (content and positions) equals the control's bypass run `live3_nosideways.json` byte for byte | `runtime/rc417_control_r1.json` |
| `test_rc417_sideways_detector` (lab runtime) | Ran 4, OK | |
| `test_vendor` (lab runtime) | Ran 58, OK (skipped 4) | |
| Go packages reading the two goldens (`forksettings`, `visioncanonical`, `service/dataset`) | ok | `go_golden_tests.txt` |
| forktest, deepdoc files alone (before 16 files / after 20) | before 1 failed, 276 passed; after 1 failed, 444 passed. The failure is the same both times: `test_paddleocr_ppocrv6` reads the unvendored `conf/models/paddleocr.json` | §4 |
| forktest, the other files in one run, and the `api.apps` files one by one with `--lab-services` | §4 | §4 |
| Sidecar suite, before 47 modules / after 48 | §4 | §4 |
| pyright (lab config) on the new module | 0 errors | |

**Mutants (each on a scratch copy of the sidecar with the manifest re-recorded, so `verify` passes and the pin is
what fails):**

| Mutant | Killed by |
|---|---|
| M1 `page_orientation.py`: the variance test alone | lab module P1 and RC-478 cells (216/0, 648/0); vendored inv316 P1, P3, P5 |
| M2 `_chars_text`: drop `not _has_unspaced_script(t)` | `test_rc344_geometric_word_space` 14 cells |
| M3 `_chars_text`: `_keeps_text_layer_space(text) or True` | `test_text_layer_space_rc129c1::test_the_box_text_loop_uses_the_rule` |
| M4 `__ocr`: `self._chars_text(box_chars)` | `test_rc344_geometric_word_space::test_the_ocr_path_calls_the_writer` |
| M5 `vision_page_order`: return the input order | `test_rc410_chunk_order` 12 tests |

## 4. Test runs before and after (per test id)

The baseline ran on the main checkout (the pre-R1 tree). The after-run ran on the worktree. `run_forktest.sh` and
`run_suite.sh` are in `scripts/`.

- **One pytest run mixing `rag/` and `deepdoc/` files stubs the PDF parser.** `test/unit_test/rag/conftest.py`
  installs `_StubPdfParser` at conftest import whenever a `rag/` path is among the arguments. Then:
  - in that run every deepdoc test imports the stub (the RC-407 shape);
  - `test_text_layer_space_rc129c1.py` does not even collect (a module-level attribute of the stub).
  So the deepdoc files run in their own pass (table above). The mixed default list keeps the same composition
  before and after, so the two runs stay comparable.

| Run | Before (pre-R1) | After (R1) | New failure ids |
|---|---|---|---|
| forktest, deepdoc files alone (16 / 20 files) | 1 failed, 276 passed | 1 failed, 444 passed | none (`test_paddleocr_ppocrv6` in both: unvendored `conf/models/paddleocr.json`) |
| forktest, the other files in one run | 27 failed, 5155 passed | 28 failed, 5232 passed | one: `test_sideways_detector_inv316.py` P1, `FileNotFoundError` for `fixtures/rc408_wraps.pdf` (by design, §2; P1 runs in the lab module) |
| forktest `--lab-services`, the 17 `api.apps` files one by one | failure ids per file | identical per file | none (7 files fail collection on both sides) |
| forktest, `test_pdf_garbled_detection.py` alone (RC-302) | collection error | 75 passed | n/a |
| Sidecar suite (lab image, one module per process) | 47 modules: 46 OK, `test_q1e_window` 19 failures | 48 modules: 47 OK, `test_q1e_window` 19 failures | none. The `FAIL:`/`ERROR:` id lists of `test_q1e_window` are byte-identical (md5 `788a551b…`); its window cells need docker inside the container (README). `test_rc417_sideways_detector`: Ran 4, OK |

## 5. Register triggers handled in the unit (§5 of the enumeration)

- **RC-417:** the lab half is fixed by R1. Evidence: the runtime path (§3) and the pins.
- **RC-478:** the parity is pinned on the RC-417 fixture (§2). It holds; no split decision was observed.
  - **Premise corrected (sol r1 finding 1, verified):** the 648 dpi retry cannot fire for a document with pages.
    `__images__` sets `self.boxes = [[] for _ in self.page_images]` (vendored `pdf_parser.py:2014`; fork `:865`/`:962`),
    so the guard `len(self.boxes) == 0` (`:2028`, fork `:1852`) holds only for an empty window. That is RC-130's
    finding. RC-478 has no reachable parse path in the lab or the fork; the register entry gets this note. The 648
    dpi cells stay as a detector property.
- **RC-477:** no residual fire on the fixture at either dpi.
- **RC-420 and RC-421 (the RC-408 fixture re-run):** the bypass is no longer needed, because the detector leaves
  the page upright. The R1 chunk keeps the Thai paragraph and every Latin word space. The lab cells hold
  unchanged.
- **RC-419:** persists (`sunrise .`, and `。` dropped at the chunker), as in `live3_nosideways`.
- **RC-302:** the vendored `test_pdf_garbled_detection.py` now collects and passes alone in `forktest.sh` (75 passed).
  Before R1 it failed collection with `'common' is not a package`. The fork's `a05090c0f` import guard is the
  change.
- **RC-414:** the reach note becomes live. R1 carries RC-410's D1 mirror, so lab vision pages without full ordinals
  now keep emit order, not completion order.
- **RC-389 T1 oracle:** re-run after the deploy. It reads the deployed lab, so it is recorded in §6.
- **RC-327:** see §4.
- **RC-343:** `_chars_text` is unchanged. `check_f1_resolution.py` (c) checks that its AST equals the pre-R1 lab
  bytes.

## 6. Deploy

- Merge: `spike/go-qdrant-rc1` fast-forwarded `787650f7f` → `69bbc96e3` (`r1/revendor`) in the main checkout, with
  api, ingestor and admin stopped. The foreign `AGENTS.md` change stays unstaged.
- Preflight: 0 active `ingestion_task` rows. `task` rows with progress in [0,1): only 3 idle `visual_graph_due`
  markers.
- `vendor_tool.py verify` on the main checkout: verified, 1393 files.
- Recreate: `compose.go-app.yml up -d --force-recreate --no-deps api ingestor admin`, all three started at
  14:46:26Z, RestartCount 0. The Go binary is unchanged.
- In-container md5 (`/sidecar`, all three containers) equals the repo for `manifest.json`, `pdf_parser.py`,
  `page_orientation.py`, `task_executor.py` and `vision_rag.py`.
- Smoke (`deploy/smoke.py`, result `deploy/smoke/result.txt`): **12/12 PASS**.
  - Retrieval on Psychology, music and TCM: 30 chunks each.
  - **RC-417 on the deployed path:** a throwaway fork-profile dataset parsed `rc408_wraps.pdf` through the deployed
    ingestor (COMPLETED, 1 chunk). The chunk holds the Latin sentence with every word space, the Han paragraph and
    the Thai paragraph (`deploy/smoke/parse_chunks.json`). The throwaway dataset was deleted.
  - Against the control's `live3_nosideways` text it differs by one insertion only: `。\n` at the Han wrap
    (`空气里\n。\n充满了`). The control dropped the `。` (RC-419); the deployed path keeps it but places it at the line
    wrap, not after `味道`. Recorded under RC-419. Same 297/295 chars otherwise.
  - The first run (`deploy/smoke_run1_listing_unsupported/`) read the chunks through
    `GET …/documents/{id}/chunks`, which answers 500 for fork datasets by contract ("fork datasets are retrieved
    through POST /api/v1/retrieval"). The script now reads back through `/retrieval`; the parse itself passed in
    both runs.
- Logs since 14:46Z (`deploy/logs_*.txt`): no `byte drift`, `traceback` or `panic`. The only error line is that
  contract 500 of run 1.
- **RC-389 T1 oracle re-run** (`p_parsers_20261202/oracle_t1/`): done 2026-12-06 15:00-15:45Z as its own unit.
  Record: `t1_rerun/README.md`.
  - The fix holds on the deployed path: the beta figure lands on page 2, gets its own context and its own crop.
  - The lab equals the fork oracle on O1-O3.
  - O4 fails without a hang, and the bite checks bite.
  - RC-477: no residual fire.
- Rollback: ff back is not possible after later commits; revert the R1 commits on the spike branch with the app
  stopped, then recreate the three services.
