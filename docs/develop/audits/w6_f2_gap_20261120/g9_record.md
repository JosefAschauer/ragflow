# G9 record: artifact-grouping stamp on the lab document list (deployed 2026-11-21)

Design `g9_design.md` r2. Reviews:
- design: gpt-6.2-sol r1 and r2, SHIP WITH FIXES (`review_g9_design_r1.md`, `_r2.md`);
- code: gpt-6.2-sol r1, SHIP WITH FIXES (`review_g9_code_r1.md`).

Branch `lab/w6f2-g9`: `be964fae9` and `cca207e4c`, merged as `4c098ae45`.

## What changed

- **Go list:** on a fork-profile dataset, every document carries `artifact_enrichment_version` as stored: `null`, `""`
  or the version. On other datasets, and on the MCP path, the key is absent.
- **Polling:** `has_active_tasks` also counts the dataset's in-flight `artifact_enrichment` rows
  (`progress >= 0 AND < 1`). The active check now brackets the list read:
  - before the read (design R2-1): a run that stamps and then turns terminal cannot end the poll on an empty stamp;
  - after the read, only when the first check said false (code r1 F1): work queued during the read still keeps
    polling.
- **Single constant:** the task type now lives once, as `common.TaskTypeArtifactEnrichment`; `forkrun.EnrichmentTaskType`
  aliases it. This deviates from the design's separate dao constant and equality pin (P10). P10 is moot with one
  source.
- **Web:**
  - `ArtifactGroupingMark` (`dataset/dataset/fork-profile/artifact-grouping.tsx`) sits first in the parse block,
    as in the fork;
  - four en keys; the zh ratchet goes from 83 to 87 (RC-231);
  - not ported: the fork's stamp-based poll (RC-235) and the details line in the dead `PopoverContent`.

## Gates (`g9_gates/`)

- **Go:** `go-lab-test.sh` passes on dao, service/document, handler, forkrun and common (`go_tests.txt`). The handler
  package was re-run after the review fixes.
- **Go mutants:** 13 of 13 killed (`go_mutants.txt`, `go_m8b.out`, `go_m12.out`, `go_m13.out`).
  - M8's first form did not compile; m8b is the valid form.
  - M11 ran against `be964fae9`; its anchor no longer exists in the final bracket form.
  - M13 runs on the merged code and drops the first active check (`hasActiveTasks := false`). It fails
    `TestListDocumentsChecksActiveTasksBeforeReadingTheList` with `read order = [list active]`.
- **Web:**
  - full Jest suite: 231 of 231 suites, 1783 tests, before the review fixes (`jest_full.txt`); after them, the three
    touched suites pass 96 of 96;
  - web mutants: W1-W6 killed (`web_mutants.txt`), and W7 (a truthy guard around the mark) killed by the code r1 F3
    pins;
  - tsc: 61 errors, equal to the baseline, none in touched files; oxlint clean;
  - oxfmt: applied to the touched tests. The base cell test was already unformatted; the only change outside the new
    test is one blank line.
- **Test isolation found:** `NewDocumentService()` binds the package-global knowledge_compile publisher on first use
  (`knowledge_compile.InitializePublisher`). A test that builds the service on its own sqlite database breaks later
  tests in the package. The new service test builds a bare `DocumentService` instead. This is a pre-existing trap and
  is not fixed here.

## Deploy (lab, 2026-11-21)

- **Preflight:** 0 in-flight enrichment rows and 0 active ingestion tasks.
- **Binary:** `f9e6361f121f3d63`, built offline from `4c098ae45` with `build.sh --go` (root `build-u2adm`,
  office_oxide 0.1.16, LLD 20.1.8). `--api`, `--admin`, `--ingestor` and `--syncer` with `--help` each exit 1 with
  usage, run in `ragflow-go-lab-app:local`.
- **Install:**
  - The old binary `2d963c73` is backed up as `backups/ragflow_server.pre-g9-20261121T094241`.
  - The new one was installed by write-and-rename, and api alone was recreated (api runs `f9e6361f`).
  - The ingestor and admin keep `2d963c73` by design: the change touches only the API list path, and the shared
    constant keeps its value.
- **API checks:** 0 restarts; version 200; log scan for panic/traceback/byte drift/fatal 0.
- **Retrieval smoke** (`g9_smoke/smoke_retrieval.sh`, `deploy_retrieval_smoke.txt`): 3/3. Psychology, music and TCM
  each answer HTTP 200, code 0, 30 chunks. It uses the API token in the api container; the web session gets a 401 on
  this route.
- **Log scan after the smokes**, raw `docker logs` since 09:42Z:
  - api: 128 lines, 0 byte drift/traceback/panic. "Admin server is unavailable" appears once, at startup only.
  - ingestor: 0 lines.
- **Web:** `current` → `dist-4c098ae45` (rollback `dist-27ece5fab`), built from `4c098ae45` with a temporary
  deps-dd5208c0 link, which was removed afterwards. The web container was recreated. `/` 200, API 200, a missing
  asset 404, log 0 errors. The bundle carries the mark and the en strings.

## Live smoke (`g9_smoke/`)

- **Result: 17/17 PASS** (`smoke_g9.out`, `observed.json`, `music_files.png`). Expected values come from a read-only
  SELECT (`db_rows.tsv` → `expected.json`):
  - music: 19 documents, 12 NULL and 7 versioned;
  - TCM: 55 documents, 31 "" and 24 versioned.
- **List:** every listed stamp equals the column on both datasets. `has_active_tasks` is false, matching 0 in-flight
  rows.
- **Files view of music:** 19 marks for 19 rows (7 done, 12 not run). The labels render, and no raw key shows.
- **Upstream throwaway** (`dataset_kind=upstream`, one uploaded text file, not parsed): the list leaves the key out.
  The throwaway was deleted, and no knowledgebase, document or orphan profile row is left.
- **Run 1** (`smoke_g9_run1.out`, `observed_run1.json`): 16/17. The throwaway came from a plain create, which in the
  lab makes a fork-profile dataset, so the key was present (`null`, i.e. not run). The script's expectation was wrong,
  not the code; run 2 creates a real upstream dataset.
- **Not observed live:** `has_active_tasks` turning true while an enrichment row is in flight. The lab had none, and
  creating one needs a parse. The DAO pins P7/P8 and the service pin P9 cover it.
