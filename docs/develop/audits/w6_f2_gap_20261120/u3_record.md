# W6 f2 U3 record: corpus gaps page (2026-11-20)

- **Design:** `u3_design.md`, gpt-6.2-sol review r1 (`review_u3_design_r1.out`): SHIP WITH FIXES. F1-F8 and F10 were
  applied; F9 became RC-233.
- **Code:** branch `lab/w6f2-u3` (worktree `/home/jo/rf/ragflow_go-u3gaps`), merged into `spike/go-qdrant-rc1` as
  `27ece5fab`. Commits:
  - `9966339ad`: U3a, the Go goldens;
  - `c528e7b82`: U3b, the web;
  - `f93a9c457`: the literal-key pin;
  - `b30ae025d`: astra F1 and F2.
- **Lab web:** deployed as `dist-27ece5fab`.

## Changes

- **Go, tests and testdata only (no production Go change).**
  - `TestCoverageResultGolden` writes G-a, `internal/forkeval/jobs/testdata/coverage_result_cells.json`. It has one
    concept per cell: absent; weak at rank 5; covered; covered with a failed query; unprobed at rank 0; unprobed at
    rank 7; covered in two branches. The test asserts that the summary counts sum to `total` (7) and that the row
    `failed_queries` sum to the top-level count (3).
  - `TestGetCoverageDoneGolden` writes G-b, `internal/handler/testdata/coverage_get_done.json`. It is the raw R3 body
    for a stored done run whose `result` is G-a. The stored progress `total` is 99, so a result key the merge skips
    shows up. The test also checks that `user_id` is absent.
- **Web.**
  - `api.datasetCoverage` and the services `startCorpusCoverage` and `getCorpusCoverage`.
  - The page `pages/dataset/corpus-gaps/` and its hook `use-corpus-coverage.ts`. The types follow Go. The page:
    - renders four buckets in a fixed order: Absent, Weak, Covered, Unprobed;
    - shows a Failed queries column on Covered and Unprobed;
    - shows the unprobed count and the failed-query count in the summary line;
    - treats a field missing from a pre-RC-a run as 0;
    - keeps Run disabled while the first read loads.
  - The sidebar item (`LucideRadar`) and the route `/dataset/corpus-gaps/:id`. `__mocks__/routes.js` is kept in sync.
  - en keys `knowledgeDetails.corpusGaps`, `corpusGapsTip` and `corpusGapsPage.*`. zh has none of them, in line with
    prod.
- **Locale pin.**
  - A third root, `pages/dataset/corpus-gaps`.
  - The zh ratchet grows from 58 to 83 keys. The 25 new ones are the page's keys, now in RC-231's scope.
  - New: the page may translate only literal keys (review F6).
- **Not ported:** the dataset evaluation page, and the fork's duplicate `useSymbolMaps` (the lab one is reused).

## Gates

- Go: `docker/go-lab-test.sh ./internal/forkeval/... ./internal/handler/...` (`GO_LAB_BUILD=…/build-u2adm`) rc=0, all
  ok. The goldens were written once with `UPDATE_GOLDEN=1`, through a writable testdata mount.
- **Mutants** (`u3_mutants.py`, `u3_mutants.out`): 16/16 killed, and the tree was clean after the run.
  - Web: Unprobed bucket dropped; Covered without the Failed column; summary without unprobed; summary always naming
    failed queries; Run enabled while loading; `branch` read before `branches`; a template-literal key; no polling;
    polling that never stops; the two service payload mutants; sidebar item removed; an en key removed.
  - Go: the covered and failed arms swapped; `finishRunAnswer` skipping `total`; `branches` unsorted, run 20 times.
  - Astra's F2 assertion was checked by hand: an Auto label with the wrong map fails P6. That makes 17 killed.
- **Jest:** the full suite passed 229/229 suites and 1769 tests (U2: 226/1752), before the F1/F2 commit. After it, the
  page suite passed 10/10.
- **tsc:** 61, equal to the baseline, none in touched files. oxfmt and oxlint are clean on the touched files.
- **Review:** gpt-6-astra, one wire-contract pass (`review_u3_diff_astra_r1.out`): SHIP, three notes.
  - F1 (nullable timestamps) and F2 (Auto label pin) were applied.
  - F3: a GET that fails mid-run reads as `none` and stops polling, as in the fork. Clicking Run reattaches to the
    existing run (`runner.go:206-208`). Recorded, not fixed.

## Deploy (lab web)

- **Build and switch:** `vite build --mode production` from the merged main checkout (with a temporary `node_modules`
  link to deps-dd5208c0, removed afterwards) to `/home/jo/rf/ragflow-go-lab/web/dist-27ece5fab`. `current` was
  re-pointed (rollback `dist-8a3b1fb93`), and `ragflow-go-web-web-1` was recreated.
- **Checks:** `/` 200, `/api/v1/system/version` 200, a missing asset 404, and 0 error lines in the log. The bundle
  carries the page and the en strings.
- **Browser** (`u3_smoke/smoke_u3.py`, `smoke_u3.out`, `corpus_gaps_none.png`): 8/8 PASS on the `music` dataset with
  no probe started.
  - The sidebar link and the route work.
  - The coverage GET answers `{"status":"none"}` and the none state renders.
  - Run probe is enabled.
  - The selector shows Auto plus the 7 maps.
  - No raw keys show, and no coverage write was sent.
  - The eval store was still empty afterwards.

## Live probe (operator OK 2026-11-20)

- **Script and evidence:** `u3_smoke/smoke_u3_probe.py`, `smoke_u3_probe.out`, `probe_observed.json`,
  `probe_done_answer.json`, `probe_running.png` and `probe_done.png`.
- **Run:** one coverage run on `music` (`fb3d6b9e…`), with the map `music` picked in the selector. The store was
  listed right before it (empty, `store_before.txt`).
- **Result: 7/7 PASS.**
  - The POST body was `{"symbol_map":"music"}`.
  - The page went running → done in 403 s, with 137 polled reads.
  - Summary: 575 absent, 0 weak, 0 covered, 0 unprobed, which equals `total` 575. `failed_queries` was 0.
  - The page sections match the answer, and the Auto label reads "Auto (music)".
- **Why every concept is absent:** the `music` dataset is a Russian corpus (piano method texts), and the map's concept
  terms are English. One retrieval for "accelerando getting faster" returned only Russian chunks. The probe counts a
  concept as grounded only when the concept's own terms appear in its retrieved chunks, so this result is genuine. It
  is not a page or wire defect. A covered or weak row was therefore not seen live; G-b and P6-P10 cover them.
- **Cleanup:** the run's eval-store files were removed. The store is empty again (`store_after.txt`), and the GET
  answers `none`.

## Not verified

- **Live buckets:** covered and weak rows, and the unprobed bucket (which cannot be provoked live). G-a, G-b and
  P6-P10 cover them.
- **zh rendering:** the page shows English in zh (RC-231 scope).
