# P-RC267 U5 implementation record (2026-12-07)

Implements `u5_design.md` r2b, including the §8 binding fixes from sol r2, on `prc267/go`. Code and pins are commit `d282c21d2`.
Its parent is `f809746d9`, not the briefed `5f5432429`, because the lead committed `51114c28a` (U6 design) and
`f809746d9` (U7 enumeration) in between. Those two are docs-only (`git diff --stat 5f5432429 f809746d9`: three
files under `docs/develop/audits/`). The test runs below were made on the `5f5432429` code plus this diff, which
is the same code.
Nothing was deployed. No lab data was written. No container other than throwaway test containers was started.
The lab MySQL was read by the answer cells and by `LabDatabaseTests`. `go-lab-mysql-it.sh` created and dropped
its own throwaway database.

## 1. What changed

**Go (sites S1-S5)**

- `internal/forkquery/route/store.go` (S1):
  - `kbScan` gains `VisionGeneration int32`.
  - The dataset SELECT reads `k.vision_generation`.
  - The copy into `Knowledgebase` carries the field.
- `internal/forkquery/route/datasets.go` (S2): `FrameKBs` sets `Dataset.VisionGeneration` from each row.
- `internal/forkquery/route/route.go` (S3): `retrieve` sets `Dataset.VisionGeneration` from `row`, the same row
  the frame's `KBs` come from. Nothing else in the file changed.
- `internal/forkquery/registry.go` (S4, S5):
  - `Dataset.VisionGeneration int32` is new.
  - The `Delegation.Vision` comment now names the per-dataset collection at the dataset's generation.
  - `build` calls `qdrant.VisionName(tenant, ds.ID, int64(ds.VisionGeneration))`.

**Go pins**

- `internal/forkquery/vision_generation_test.go` (new): P5, P6, P7.
- `internal/forkquery/route/vision_generation_test.go`:
  - P1, P2, P3 and P16.
  - The shared checker `checkStoreVisionGenerations`, also used by P1m.
  - `setVisionGeneration`, a test-local `UPDATE`.
- `internal/forkquery/route/golden_test.go` (R2-3): `assertFrame` takes a `generations map[string]int32`
  parameter. `want.VisionGeneration` is `generations[kb.ID]`. Its three call sites pass `nil` (`runGoldens`,
  `route_test.go` ×2), and P16 passes `{KBV: 17}`.
- `internal/forkquery/route/route_test.go`: `t1` keeps its `db` so P16 can update the seeded row.
- `internal/forkquery/route/probe_test.go`: `probeT1` sets `KB1` to 17 (P15, O3).
- `internal/forkquery/route/store_mysql_integration_test.go`: P1m. `mysqlTestDB` now opens the database through
  `mysqltest.Open`; see §6 D1.
- `internal/service/chat_fork_test.go`: P4 in `TestForkTurnDelegation`. The rows are at 17 and 3. The test asserts
  the expected `Dataset`s and that each `frame.KBs[i]` generation equals the delegated one.

**Golden re-recorded**

`vision_sidecar/testdata/probe_frames.json` changed by two lines: `"vision_generation": 0` → `17` on both frames.
These are the frames `TestRetrieveLegsJobFrame` prints from `probeT1` (P15), and the file was re-recorded from
that output. No other golden changed. `q1_retrieval_goldens.json` and its generator are untouched, and the
`FakeGateway` stores of existing cfgs are untouched because `harness/` is not edited.

**Sidecar pins (test files only; no sidecar production code and no vendored file changed)**

- `test_canonical_query.py`:
  - Fixtures:
    - `mixed_world`: KBV's collection moved to g17, plus a second vision dataset KBV3 with g3 vision and text
      points.
    - `bump_world(empty)`: KBV's collection moved to g4, plus g3 absent or empty. The legacy collection holds
      the hits, with page sizes so that patch grounding runs, and relation twins.
  - Assertions:
    - `assert_mixed_generations` (R2-1).
    - `assert_bump_window` (F8 rest), with a per-mode `sites` count.
  - Worker cells P8w, P9 and P10 (`VisionGenerationQueryWorkerTests`).
- `test_canonical_probe.py`:
  - P8, the probe binding's names, in `VisionGenerationProbeTests`.
  - P8w, P11 and P12 through the real probe worker, in `VisionGenerationProbeWorkerTests`.
- `test_canonical_answer.py`: P8w, P13 and P14 through the real answer worker on the lab database
  (`VisionGenerationAnswerWorkerTests`, launcher `ANSWER_U5_LAUNCHER`). See §6 D2 for what is scripted.

## 2. Impact re-check (before any edit)

`codegraph callers` on every changed symbol matched design §0:

- `Registry.Register` and `build`.
- `FrameKBs`.
- `retrieve`.
- `DBStore.KnowledgebasesByIDs` and `KnowledgebaseByID` (through `knowledgebases`).
- `kbScan`.
- `assertFrame`.
- `probeT1`.

Serena could not be called from this agent, so gopls on the host stood in for `find_referencing_symbols`. It
found two `Register` test callers that codegraph missed: `retrieval/adapter_test.go:217` and
`service/chunk/retrieval_fork_served_test.go:50`. Both build a `Delegation` without `VisionGeneration`, so they
delegate g0. That is correct, because their worlds are at g0. The `Dataset` composite literals are at
`registry.go:259`, `route.go:690` and `chat_fork_test.go:948`. `kbIDs` is in request order (`route.go:427-440`),
so P3 reverses the request order on purpose.

§0 exit check after the change: grep for `VisionName(` outside tests. codegraph's caller list misses
`registry.go:253` and the forkrun/forkindex callers, so the grep is the evidence. The only literal-0 sites left
are U6's `engine/qdrant/vision_lifecycle.go:14` and `engine/qdrant/vision.go:232`, and U10's
`forkquery/labdata/selection.go:29`.

## 3. Shape table (cell × pin)

| Cell | Row shape × code path | Pin |
|---|---|---|
| P1 | two rows at 17 and 3 × `KnowledgebasesByIDs`, `KnowledgebaseByID`; DryRun: one statement naming `k.vision_generation` (SQLite) | `TestDBStoreReadsEachRowsVisionGeneration` |
| P1m | P1 on the lab MySQL image | `TestDBStoreReadsEachRowsVisionGenerationMySQL` (integration) |
| P2 | rows at 17 and 3 × `FrameKBs` | `TestFrameKBsDelegateEachRowsVisionGeneration` |
| P3 | two vision datasets at 17 and 3, request order reversed × `retrieve` (vision route); delegation and frame pairwise | `TestRetrieveCarriesEachRowsVisionGeneration` |
| P4 | chat rows at 17 and 3 × `forkTurn` | `TestForkTurnDelegation` (extended) |
| P5 | one tenant, datasets at 17 and 0 × admission. Admit `_g17`, `_KB1_vision` and legacy. Refuse g0, g16 and g18 of KBV and g1 of KB1, on the exists, search, group-scroll and by-id shapes. Forwarded count = admitted count | `TestDelegationAdmitsEachDatasetsGenerationOnly` |
| P6 | 2 tenants × 2 datasets (17, 3) × `build` | `TestDelegationNamesTheCrossProductAtEachDatasetsGeneration` |
| P7 | generation −1 × `Register` (vision on): the codec's error and no entry | `TestDelegationRefusesAGenerationTheCodecRefuses` |
| P7b | vision off, −1 × worker refusal | existing U4 Q12, `test_canonical_query.RequestTests.test_refusals` (`with_kb(vision_generation=-1)` → `vision_generation`, `test_canonical_query.py:383`); module run: `test_refusals (test_canonical_query.RequestTests.test_refusals) ... ok` |
| P8 | probe binding, KBV@0 and KBV3@17 × `_vision_collection_names` | `VisionGenerationProbeTests.test_p8_…` |
| P8w | KBV@17 and KBV3@3 × query, probe and answer workers. Each dataset's own-generation query answers that dataset's seeded vision ids. Wrong names never requested. Vision-derived chunks of both | `test_p8w_…` in the three worker classes |
| P9 / P11 / P13 | frame row at 3, collection at g4, g3 absent × query, probe and answer. No g4 request. Only `exists` on g3. g3 before each legacy probe (`sites` per mode). Legacy hits | `test_p9_…`, `test_p11_…`, `test_p13_…` |
| P10 / P12 / P14 | as above with g3 empty. Queries on g3 answer `[]`, plus a scroll and both by-id reads on g3 | `test_p10_…`, `test_p12_…`, `test_p14_…` |
| P15 | `probeT1` at 17 × the shared probe frame file | `TestRetrieveLegsJobFrame` + `SharedFrameTests` on the re-recorded file |
| P16 | one golden case at 17 × `assertFrame` | `TestGoldenFrameCarriesTheRowsVisionGeneration` |

The P9-P14 fixture enables all four C2 branches: the sparse leg, the neighbour fetch, patch grounding (page
payloads carry `image_width`/`image_height`) and group annotation.

- In query and probe mode, `_vision_collection_names` is reached from four sites: MaxSim search, the sparse leg,
  the neighbour fetch, and patch grounding. So `sites=4`.
- Answer mode adds `_fetch_page_frames`, which makes 5. That count is observed in the request log.
- `_hydrate_group_members` sends no request in this world, because no GROUP chunk has region ids. It is called
  but not exercised by these cells (§7 G2).

## 4. Mutants (on the final pin set; each with an unmutated control)

Go mutants are file copies under `/tmp/claude-1000/s/342827060962/scratchpad/u5mut/go/<M>/`, overlaid read-only
via `BUILDER_EXTRA`. The control run of the same pin set had rc=0, with all ten pins `--- PASS`. Sidecar mutants
`cq_M9.py` and `cq_M9b.py` overlay `canonical_query.py:555` (the `get_vision_generations` adapter).

| Mutant | Failing pins (assertion line) |
|---|---|
| M1 SELECT drops the column | P1 (`vision_generation_test.go:124`, generation 0 want 3/17; DryRun statement without the column), P1m (`store_mysql_integration_test.go:48`, same checker), also P3, P15, P16 |
| M2 copy drops the field | P1, P1m (as M1), also P3 (`:182`), P15, P16 |
| M3 `FrameKBs` sets 0 | P2 (`:140`), P4 (`chat_fork_test.go:952`, `:968`) |
| M4 `retrieve` sets 0 | P3 (`:182` delegated at 0, want 3/17) |
| M5 `serve` passes its `:606` kb into `retrieve`, which takes every generation from it | P3 (`:182` delegated KBV at 3, want 17) |
| M6 `build` passes 0 | P5 (`:64` g17 refused, `:70` g0 admitted), P6, P7 |
| M7 `build` uses the first dataset's generation | P5 (`:64` KB1 g0 refused, `:74` forwarded 2 want 3), P6 |
| M8 `build` passes +1 | P5 (`:64`, `:70` g18 and KB1 g1 admitted), P6, P7 |
| M9 adapter answers +1 | P8 (probe:735), P8w ×3 modes (`test_canonical_query.py:1806`), P9-P14 (`:1825`, the g4 request) |
| M9b adapter answers `{}` | P8, P8w ×3 (`:1806`), P9-P14 (`:1835`, g3 not before the legacy probe) |
| M10 `probeT1` without the update | P15 (`probe_test.go:125`, shared frame file differs) |
| M11 `assertFrame` want keeps 0 | P16 (`vision_generation_test.go:200`) |
| M12 (added) `build` skips a codec error | P7 (`:113`, Register nil, want the codec's error) |

Every failure listed is the pin's own `AssertionError` or `t.Errorf` line, not a build or setup error. The sidecar
mutants ran in 20 test runs: 4 probe, 3 query and 3 answer cells, × M9 and M9b. All 20 failed, with 3 or 4
`AssertionError`s per log.

## 5. Done criteria (u5_design.md §5)

All Go runs go through `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm` and
`LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision` under `flock …/build-u2adm/.unit.lock`.

- **Narrow:** `bash docker/go-lab-test.sh ./internal/forkquery/... ./internal/service/...` gave rc=0, all `ok`.
  The first run, before the re-record, failed only `TestRetrieveLegsJobFrame`, as P15 intends.
- **Unit:** `bash docker/go-lab-test.sh ./internal/... ./tools/... ./cmd/...` gave rc=0 with 168 `ok`, equal to
  the tip baseline of 168.
- **Integration:** `bash docker/go-lab-mysql-it.sh -v ./internal/forkquery/route/` printed
  `ok ragflow/internal/forkquery/route 67.093s`, with:
  - `--- PASS: TestGoldensMySQL (46.32s)`
  - `--- PASS: TestDBStoreReadsEachRowsVisionGenerationMySQL (0.23s)`
  - `--- PASS: TestDBStoreMySQLCollation`

  The script's rc=1 comes from `internal/deepdoc/native`, which the script always appends. Its integration tests
  need PNG fixtures (`testdata/page0.png: no such file`) that this worktree does not have
  (`git check-ignore -v`: `.gitignore:293:internal/deepdoc/native/testdata`). That is
  environmental and not a U5 package. Before D1, the first run failed both MySQL tests with
  `Error 1044 … Access denied … to database 'forkquery_it'`.
- **All-tags compile:** `BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration,e2e,manual" … -run '^$' ./internal/...
  ./tools/... ./cmd/...` failed only on `internal/ingestion/task/pipeline_e2e_test.go:75:44` and `:99:39`, which
  is RC-497.
- **Sidecar modules** (lab image, `--network none`, worktree at `/sidecar`), compared per id against
  `rebase_u0/suite_tip.json`:
  - `test_canonical_probe`: `Ran 50 tests … OK`. 46 ok as at tip, plus the 4 new cells ok. `SharedFrameTests`
    is green on the re-recorded file.
  - `test_canonical_query`: `Ran 78 tests … OK`. 75 as at tip, plus 3 new.
  - `test_canonical_answer`: `Ran 124 tests … OK (skipped=6)`. 118 ok and 3 skipped as at tip, plus the 3 new cells skipped.
  - The answer cells (P8w, P13, P14) skip in that standard run, because they need the DB network and the secret.
    Their evidence is the separate run on `ragflow-go-lab_qdrant-go-private` with
    `/run/secrets/answer-db-password` mounted: `Ran 3 tests … OK`.
- **Vendor and pyright:**
  - `python3 -B vision_sidecar/vendor_tool.py verify` reported `"verified": true` (1452 files). No vendored file
    changed.
  - `pyright --project vision_sidecar/pyrightconfig.lab.json` reported 6 errors. All are unresolved imports or
    the `probe.py` attribute, in files U5 does not touch (`tools/golabinfra/probe.py`, `canonical_bootstrap.py`,
    `harness/w2a_step0.py`, `test_canonical_plan.py`), so none is new.
- **LLD 20 build:**
  - `bash build.sh --go` in `ragflow-go-lab-builder:local` with `bin` at `build-u2adm/bin-prc267` gave rc=0.
  - `readelf -p .comment` shows `Ubuntu LLD 20.1.8`.
  - `ragflow_server` sha256 is `feccc0ea065fd7d44461710501b7bc49c7f5c4e12759231a1c5c8e6cf21aba73`.
  - `ragflow-cli` sha256 is `78adf45a…bb327e`, unchanged from U4.
  - Help in the app image via `--entrypoint`: `--api`, `--admin`, `--ingestor` and `--syncer` each gave rc=1
    with their `Usage:` line (the intended help exit). `ragflow-cli --help` gave rc=0.
  - Not deployed.
- **U2 grep pin:** `TestNoVisionNameOutsideTheCodec` passed in the unit run.
- **§0 exit check:** holds (§2).
- **gofmt:** `gofmt -l` on the changed Go files listed nothing.

## 6. Deviations (for the lead to rule on)

- **D1: `mysqlTestDB` uses `mysqltest.Open`.**
  - The route's helper created `forkquery_it` with server-wide `CREATE DATABASE`.
  - `go-lab-mysql-it.sh` grants its throwaway user rights on its own database only, so §5's integration criterion
    could not pass. Both MySQL tests failed with `Error 1044`.
  - The helper now opens through `internal/dao/mysqltest.Open(t, "forkquery_it", "")`. That honours
    `FORKQUERY_TEST_MYSQL_DB` and keeps the old behaviour without it. It is the helper every other MySQL
    integration test uses.
  - Per-case emptying (`openTestDB`) is unchanged. The change is test-only, in a file already in U5's scope.
  - This was pre-existing: `TestGoldensMySQL` could not have run through this script before U5 either.
- **D2: answer-mode scripted points.**
  - These stay real: the answer worker `canonical_answer.main()`, the loader on the lab database (real
    `lab_schema`, the real `golab_answer` password, the schema check and narrowing), `bound`/`AnswerBinding`
    from the frame's kbs, `install_kb_adapters` (so `get_vision_generations` is the shipped adapter), `Dealer`,
    `QdrantConnection` on START's `gateway_url`, and `handle`/`run_turn`.
  - Scripted in `ANSWER_U5_LAUNCHER`, because the fake world has no rows in the lab database, the answer frame
    carries no models, and lab writes are not allowed:
    1. Model construction (`TenantLLMService.model_instance` → the golden generator's `model_stubs`).
    2. The vision model lookup by name (`get_vision_model_config_by_name` → `vision_config(port)`).
    3. The sparse model (`search.get_vision_sparse_model` → the splade stub).
    4. Document existence (`DocumentService.get_by_ids` → the gateway's `/documents/exists`, as query mode reads
       it).
    5. The dialog lookup (`DialogService.get_by_id`).
    6. The turn body (`async_chat`). It calls the vendored `settings.retriever.retrieval` with
       `dialog_service.async_chat`'s argument list (`dialog_service.py:1636`, a dialog's defaults), then the
       vendored `_hydrate_group_members` and `_fetch_page_frames`, and reports the chunks.
  - The real `async_chat` was not run.
- **D3: `assert_bump_window` takes `sites`.**
  - The count of g3-before-legacy pairings is 4 in query and probe mode and 5 in answer mode, where
    `_fetch_page_frames` adds one.
  - The count is passed per mode rather than loosened, so query and probe still require exactly 4.
  - The pairing assertion itself was added to kill M9b. The group annotation names g3 from the row, so without
    the pairing check M9b survived P9.
- **D4: M12 added.** `build` swallowing a codec error and continuing is killed by P7.

## 7. Gaps and binding notes

- **G1:** the answer cells do not show that the real `async_chat` hands the frame's datasets to retrieval. D2
  scripts the call with its argument list, so a change in that list would not be seen here.
- **G2:** `_hydrate_group_members` is called but sends nothing in the P13 and P14 world (no GROUP chunk with
  region ids). Its name listing is not pinned beyond the shared `_vision_collection_names` adapter, which M9 and
  M9b cover.
- **G3 (environmental):** in the answer-mode run on the DB network, `LabDatabaseTests.test_a20_*` fails only on
  `masked` listing `knowledgebase.vision_generation` and `task.vision_generation`. The lab database does not have
  U1's migration. `EXPECTED_MASKED` was not touched. This clears when the lab gets U1's `--migrate`. No answer
  cell ended in `schema_divergent:knowledgebase.vision_generation`, although that column is masked on this
  database.
- **G4 (environmental):** the `internal/deepdoc/native` integration tests need gitignored fixtures that a
  worktree lacks, so `go-lab-mysql-it.sh` exits 1 in any worktree.
- **G5:** codegraph's `callers VisionName` misses `registry.go:253` and the forkrun/forkindex callers, which is
  the callback/selector miss class. The §0 exit check rests on grep.

## 8. Reproduction

The sidecar cells run in the lab image with the README's lab-runtime command. The answer cells also need the lab
database network and the answer secret:

```
docker run --rm --network ragflow-go-lab_qdrant-go-private --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 \
  -v /home/jo/rf/config_go/symbol_maps:/config/symbol_maps:ro \
  -v <worktree>/internal/forkquery/labdata:/internal/forkquery/labdata:ro \
  -v <worktree>/internal/forkquery/testdata:/internal/forkquery/testdata:ro \
  -v <worktree>/internal/ingestion/forkindex/testdata:/internal/ingestion/forkindex/testdata:ro \
  -v <worktree>/internal/pyvalue/testdata:/internal/pyvalue/testdata:ro \
  -v <worktree>/internal/forkeval/abstain/testdata:/internal/forkeval/abstain/testdata:ro \
  -v <worktree>/internal/deepdoc/parser/pdf/layout:/internal/deepdoc/parser/pdf/layout:ro \
  -v <worktree>/vision_sidecar:/sidecar:ro \
  -v /home/jo/rf/config_go/secrets/answer-db-password:/run/secrets/answer-db-password:ro \
  --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar -e PYTHONDONTWRITEBYTECODE=1 \
  --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B -m unittest -v \
  test_canonical_answer.VisionGenerationAnswerWorkerTests
```

- Query and probe cells: the same command with `--network none` and without the secret mount. The ids are
  `test_canonical_query.VisionGenerationQueryWorkerTests`, `test_canonical_probe.VisionGenerationProbeTests` and
  `test_canonical_probe.VisionGenerationProbeWorkerTests`.
- Sidecar mutants M9 and M9b: copy `vision_sidecar/canonical_query.py` and replace line 555's return with
  `rows[pid].vision_generation + 1` (M9) or `return {}` (M9b). Add `-v <copy>:/sidecar/canonical_query.py:ro`.
- Go mutants: write the mutated copy of the file and run the pin set (`-v -run '<pins>'` on `./internal/forkquery/`,
  `./internal/forkquery/route/` and `./internal/service/`) through `docker/go-lab-test.sh` with
  `BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/<path>,readonly"`. For P1m, use `docker/go-lab-mysql-it.sh`
  with `-run '^TestDBStoreReadsEachRowsVisionGenerationMySQL$' ./internal/forkquery/route/`.
- Review: the diff review of design §6 (sol, `u5_diff_sol_r1.md`) has not been run.

## 9. Diff review and close (lead, 2026-12-07)

- **sol r1** (`u5_diff_sol_r1.md`, on `2e833f58b`): **SHIP WITH FIXES**, U5-01 and U5-02 (Low, test-only). The
  production change is correct and minimal; no existing test is weakened; D1, D2 and G1 are recorded as ruled.
- **Fixes (lead):**
  - U5-02: P5 now also sends V1's S20 sparse vision query (`recorded(t, "V1", "_vision/points/query", 2)`), so the
    S19/S20 claim holds. `go-lab-test.sh -v -run 'TestDelegation|TestRegistry' ./internal/forkquery/` rc=0;
    `--- PASS: TestDelegationAdmitsEachDatasetsGenerationOnly/sparse_search`.
  - U5-01: `assert_bump_window` takes `payload_reads` and checks the exact count of payload-only by-id reads of
    an empty g3: 1 in query and probe (the neighbour fetch), 2 in answer (plus `_fetch_page_frames`). P14 passes
    `payload_reads=2`. Query and probe worker cells: `Ran 6 tests … OK`; answer worker cells on the lab DB network:
    `Ran 3 tests … OK`. A log without the page-frame read has 1 and fails the `assertEqual`.
- **Remaining risk:** G1 (accepted) and G2; neither is a regression. U5 is closed for review; it deploys only with
  U12 (D4).
