# 3b slice F-SET-4 v2: implementation record (2026-10-30)

Design: `fset4_design_v2.md` (final, `d55f3ae67`), reviews `review_fset4_design_v2_r1.md`, `_r2.md`. Worktree
`/home/jo/rf/ragflow_go-fset4`, branch `lab/fset4`. Nothing deployed, no lab container restarted, no lab data written,
no live model call. Not reviewed yet (TIER complex).

## Impact (before any edit)

`codegraph callers` in the worktree:

- `DocEngine.Search` (engine interface, 13 definitions): not changed; the new `ScrollAvailableIDs` is a method of
  `*qdrant.DocEngine` only, reached by type assertion (the `forkVisionStoreOf` precedent). `Search` keeps refusing the
  sampler's filter.
- `scrollChunks` (`docengine.go:421`): one caller (`Search`); the new method is its second caller, the loop unchanged.
- `GetChunk`: called unchanged.
- `CheckResult` (`route/frame.go:50`, moved to `route/embedding_check.go`): `worker/pool.go:274` `Call` through
  `Config.CheckAnswer`, installed as a method value at `server/api/fork_retrieval.go:126`, and
  `TestRerankFallbackGoldenFrame` (still green).
- `updateForkDatasetPass` (`fork_routes.go:432`): `UpdateForkDataset`, `updateForkDatasetVision` (`:262`, `:275`); no
  test calls it directly. All three call sites take the verdict.
- `UpdateForkDataset`: `DatasetsHandler.UpdateDataset` through the `forkDatasetRoutes` interface; the handler fake
  `fakeForkDatasetRoutes` (`handler/fork_settings_test.go`) gained the two new interface methods.
- `CheckEmbedding` (handler): `router.go:365`. The upstream `DatasetService.CheckEmbedding`
  (`service/dataset/embedding.go`) is unchanged and still serves the non-fork engines.
- `forkEmbeddingAvailability`: `CreateForkDataset`, `updateForkDatasetPass`; the check calls
  `route.EmbeddingAvailability` directly.
- `Worker.handle` (`canonical_query.py:657`): one caller, `main`.
- `resolved` (route): the two constructors (`byID`, `providerInstance`) now also keep the instance's raw `api_key`
  column; `Shell.reachable` now calls the new `EndpointAllowed` (same comparison, one path).

Writers the PUT guard can fail: the guard sits in `updateForkDatasetPass`, the only writer of the knowledgebase row
and the fork config on the fork PUT; its three call sites all carry the verdict. The check route writes nothing.

## What was built (commits on `lab/fset4`)

| commit | content |
|---|---|
| `cac477709` | `DocEngine.ScrollAvailableIDs`; `route/embedding_check.go` (frame, strict check answer, operation-aware `CheckResult`, `PoolWorker.EmbeddingCheck` with the 16 MiB refusal, `EmbeddingCheckModel`/`CheckModel.KeyIs`/`CheckModelFailure`, `EndpointAllowed`); `vision_sidecar/fork_embedding_check.py` |
| `efdab86da` | `service/dataset/fork_embedding_check.go` (`CheckForkEmbedding`, `forkEmbeddingCheck`, `pyInt`, sampler, sample dicts, `forkEmbeddingGuard`); the guard in `updateForkDatasetPass`, the check loop in `UpdateForkDataset`, the verdict through `updateForkDatasetVision` |
| `4e480b6a2` | handler fork branch of `CheckEmbedding` (`handler/fork_embedding_check.go`), deadline lift on the check route and the fork PUT, `server/api` wiring (pool, endpoints, budget, `readForkModelKey`) |
| `ee46afab2` | `canonical_query.py` dispatch + `read_check` + `Worker.embedding_check`; `QUERY.md`; `test_fork_embedding_check.py`, `harness/gen_embedding_check_golden.py`, `testdata/embedding_check_golden.json`; README module list; pyright lab include |
| `961922215` | §6: `gen_fork_settings_golden.py` embedding-guard block + 7 cases, regenerated golden (additions only), `TestForkGuardSettingsGolden`, forksettings piece entry |
| `8e265a418` | mutation-driven pin fixes, the E6 integration cell, the worker key-injection pin, this record |
| (next) | sidecar suite results and open items in this record |

## Shape table: cell -> pin

| # | pin (test) |
|---|---|
| E1 | `test_fork_embedding_check.GoldenTests.test_the_copy_answers_every_case_as_the_fork` (cases "E1 …", fork function vs copy); worker path `test_canonical_query.QueryWorkerTests.test_w1_embedding_check_through_the_copied_verdict`; Go mapping `TestForkCheckRouteMapsTheVerdict` |
| E2 | golden case "E2 incompatible"; worker `test_embedding_check_verdicts_and_reuse` (code 10); Go `TestForkCheckRouteMapsTheVerdict` |
| E3 | golden "E3 no samples"; Go `TestForkSamplerEmptySampleListStillAsksTheWorker/no_points` (frame with `[]` still sent); worker `test_embedding_check_verdicts_and_reuse` |
| E4a | golden "E4a dimension mismatch"; worker `test_embedding_check_verdicts_and_reuse` (2048 vs 2) |
| E4b | golden "E4b encoder raises"; worker `RealModelTests.test_embedding_check_constructs_the_real_model_without_a_binding` (real client, 404 -> "Embedding failure. …") |
| E5 | engine `TestScrollAvailableIDsMissingCollectionIsEmpty`; service `TestForkSamplerEmptySampleListStillAsksTheWorker/missing_collection` |
| E6 | engine `TestScrollAvailableIDsFollowsTheForksFilterAndOrder` (filter body, projection, cursor); integration cell in `TestDocEngineQdrantLive` (point without `available_int` counted) |
| E7 | golden "E7 …" (two cases) |
| E8 | golden "E8 the 0.9 edge", "E8 just below the edge", "E8 match_mode is the last valid sample's"; `GoldenTests.test_the_edge_case_sits_on_the_edge` (unrounded < 0.9, rounds to 0.9) |
| E9 | `TestForkSamplerBuildsTheForksSampleDicts` (exact frame JSON: keys, `q_3_vec`, absent point -> nulls/`""`/`[]`, external id `"c1"` fetched as `"c1"`); two `_vec` keys refused: `TestForkSamplerStoreFailures/two_vector_keys` |
| S1 | `TestForkSamplerWindow` (injected draw: (limit, n) per total/check_num; the real draw distinct, sorted, < limit) |
| S2 | `TestForkSamplerSampleErrors` (3/-1, 3/-2.7, 1500/1001, 1500/2^53+1) |
| S3 | `TestForkSamplerEmptySampleListStillAsksTheWorker` (negative n and huge n on no points; n = 0; `false`) |
| N1 | `TestPyInt` (3, "3", " 3 ", "1_0", 2.7, -2.7, true, false, 0, 9007199254740993 raw, 1e20, 1e23, absent) + window cells above |
| N2 | `TestPyInt` (refusals) and `TestForkCheckNumRaisesBeforeTheSampler` (102, no read, no frame) |
| R1 | handler `TestForkCheckRouteReadsTheBodyAsTheFork` (required list, incl. `{"embd_id": {}}`, no JSON content type) |
| R2 | same test (internal list: invalid JSON, `[1]`, `"abc"`, `5`, `true`, empty body with a JSON content type) |
| R3 | same test (`{"embd_id": 5}`, `["m"]`) |
| R4 | `TestForkCheckPreSteps` (other tenant, unknown dataset -> "no authorization"; row vanished -> "Invalid Dataset ID") |
| R5 | `TestForkCheckPreSteps` (Builtin ref -> F-SET-4a text) |
| R6 | `TestForkCheckPreSteps` (owner cannot resolve; no frame, no scroll); route `TestCheckModelFailure` |
| R7 | `TestForkCheckLabAdmission` (endpoint, key, same key passes, int() first, no workers); route `TestCheckModelKeyIs`, `TestEndpointAllowed`; worker key injection `KeyWorkerTests.test_the_embedding_check_model_receives_the_embedding_key`; `server/api TestReadForkModelKey` |
| R8 | route `TestEmbeddingCheckFrameBound`; service `TestForkCheckFrameOverTheBound` (real `PoolWorker`, pool never called) |
| P1 | `TestForkCheckWorkerFailures` (error, deadline, ErrBusy, boundary, refused) |
| P2 | route `TestCheckResultRejectsMalformedCheckAnswers` (unknown key, ranks + check, verdict shapes) |
| P3 | `test_canonical_query.CheckFrameTests` (valid incl. null fields; refusals); worker reuse after a boundary answer in `test_embedding_check_verdicts_and_reuse`; non-finite: `test_a_non_finite_vector_never_reaches_the_validator` (see deviations) |
| P4 | `ProtocolTests.test_protocol_error_after_ready_ends_the_worker_and_eof_is_clean` (existing, unknown type still fatal) |
| P5 | route `TestCheckResultAcceptsTheCheckAnswer`, `TestCheckResultRejectsMalformedCheckAnswers` (missing / non-empty fallback) |
| X1 | engine `TestScrollAvailableIDsFailures`; service `TestForkSamplerStoreFailures` (scroll error, no payload id -> ErrScope, numeric id) |
| G1 | `TestForkGuardModelUnchanged`; golden case "another ref of the stored tenant model" |
| G2 | `TestForkGuardNoChunksNoCheck`; golden "no chunks: no check" |
| G3 | `TestForkGuardPassingCheckWrites`; golden "the check passes" |
| G4 | `TestForkGuardRefusesWithTheForksText` (false, not_effective); `TestForkGuardSettingsGolden` |
| G5 | `TestForkGuardOnTheVisionPath/G5…` (journal: check before lock and store steps, once) |
| G6 | `TestForkGuardRaisedAndRefusedAnswersAreUnwrapped/G6…` |
| G7 | `TestForkGuardOnTheVisionPath/G7…` (busy lock after a passing check: nothing written) |
| G8 | `TestForkGuardVerdictIsKeyedToThePair` (two checks then "Database operation failed"; stable after the second) |
| G9 | `TestForkGuardBeforeThePagerankRefusal`; golden "the guard answers before the pagerank refusal" |
| G10 | `TestForkGuardRaisedAndRefusedAnswersAreUnwrapped` (R6 owner, worker error, transport, store read) |
| G11 | `TestForkGuardRefusesWithTheForksText/pre-step` ("no authorization" wrapped with the chunk count) |
| G12 | `TestForkGuardRaisedAndRefusedAnswersAreUnwrapped` (R7 endpoint, R8 frame) |
| D1 | handler `TestForkCheckRoutesOutliveTheServerDeadlines` (check route and PUT: body past ReadTimeout, answer past WriteTimeout, check deadline; without workers nothing lifted) |
| W1 | `QueryWorkerTests.test_w1_embedding_check_through_the_copied_verdict` (lab image, cl100k tokenization in `LLMBundle.encode`, no store read); `RealModelTests.test_embedding_check_constructs_the_real_model_without_a_binding` |
| copy | `test_fork_embedding_check.CopyDriftTests` (vendored digest `5dd85b99…`, equal to production's; copy statements = vendored statements; namespace) |

## Mutation checks

Go: each mutant is a copy of one file with one replacement, overlaid read-only on `/src/<path>` in the offline builder
(`BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/<path>,readonly" bash docker/go-lab-test.sh <pkg> -run <re>`),
the tracked file untouched. Python: the mutated copy mounted over `/sidecar/<file>` in the lab image. Every mutant
below was killed; the failing tests are the ones observed.

| mutant | change | failing tests |
|---|---|---|
| E-filter | `available_int` range `lt 1` -> `lt 0` | `TestScrollAvailableIDsFollowsTheForksFilterAndOrder`; integration `TestDocEngineQdrantLive` ("available ids = [c2 c5 c1 c3]") |
| E-projection | projection without `id` | `TestScrollAvailableIDsFollowsTheForksFilterAndOrder` |
| E-missing | no CollectionExists before the scroll | `TestScrollAvailableIDsMissingCollectionIsEmpty` |
| R-fallback-missing | `rerank_fallback` may be absent | `TestCheckResultRejectsMalformedCheckAnswers` |
| R-fallback-nonempty | non-empty fallback admitted | `TestCheckResultRejectsMalformedCheckAnswers` |
| R-checkresult-ranks-only | `CheckResult` back to retrieve answers only | `TestCheckResultAcceptsTheCheckAnswer` |
| R-frame-bound | bound 4 x 16 MiB | `TestEmbeddingCheckFrameBound`, `TestForkCheckFrameOverTheBound` |
| R-key-payload | an api_key_payload compared as a key | `TestCheckModelKeyIs` |
| R-model-failure | undecodable extra as a lab refusal | `TestCheckModelFailure` |
| D-pyint-float | floor instead of truncation | `TestPyInt` |
| D-pyint-string | `big.Int.SetString` instead of `int()`'s grammar | `TestPyInt` |
| D-pyint-bool | true/false swapped | `TestPyInt`, `TestForkSamplerEmptySampleListStillAsksTheWorker/false` |
| D-clamp | no `n = min(n, total)` | `TestForkSamplerWindow/4_`, `/700_9007199254740993` |
| D-total-first | negative n checked before `total <= 0` | `TestForkSamplerEmptySampleListStillAsksTheWorker/negative_n,_no_points` |
| D-limit | window `total` instead of `min(total, 1000)` | `TestForkSamplerWindow/1500_3`, `/1500_1000`, `TestForkSamplerSampleErrors/1500_1001`, `/1500_9007199254740993` |
| D-empty-frame | no points raise instead of `[]` | `TestForkSamplerEmptySampleListStillAsksTheWorker` (4 subtests) |
| D-sample-content | `content_with_weight` kept when falsy-but-not-null | `TestForkSamplerBuildsTheForksSampleDicts` (survived the first run; the pin gained a falsy stored value, then killed) |
| D-sample-vecfield | two `_vec` keys admitted | `TestForkSamplerStoreFailures/two_vector_keys` |
| D-sample-noid | a non-text id fetched by its text | `TestForkSamplerStoreFailures/numeric_id` |
| D-admission-first | int() error answered only after the lab admission | `TestForkCheckLabAdmission` |
| D-endpoint | endpoint admission off | `TestForkCheckLabAdmission`, `TestForkGuardRaisedAndRefusedAnswersAreUnwrapped/R7_endpoint` |
| D-key | key admission off | `TestForkCheckLabAdmission` |
| D-owner | resolution with the requester instead of the owner | `TestForkCheckPreSteps` |
| D-accessible | accessible ignored | `TestForkCheckPreSteps`, `TestForkGuardRefusesWithTheForksText/pre-step` |
| D-not-effective | not_effective answered as 102 without data | `TestForkCheckRouteMapsTheVerdict` |
| D-worker-error | worker exception as a lab refusal | `TestForkCheckWorkerFailures`, `TestForkGuardRaisedAndRefusedAnswersAreUnwrapped/worker_error` |
| D-guard-db | OperationalError not told apart on PUT | `TestForkGuardRaisedAndRefusedAnswersAreUnwrapped/store_read` |
| D-guard-wrap | chunk count 0 in the refusal | `TestForkGuardRefusesWithTheForksText` (3), `TestForkGuardBeforeThePagerankRefusal`, `TestForkGuardSettingsGolden` (3) |
| F-model-changed | `&&` -> `||` | `TestForkGuardModelUnchanged`, `TestForkGuardSettingsGolden/another_ref…` |
| F-chunks | no `chunk_num` condition | `TestForkGuardNoChunksNoCheck`, `TestForkGuardSettingsGolden/…no_chunks…` |
| F-verdict-keyed | any verdict admits any pair | `TestForkGuardVerdictIsKeyedToThePair` (both subtests) |
| F-checks-bound | three checks | `TestForkGuardVerdictIsKeyedToThePair/changes_after_each_check` |
| V-verdict-dropped | the vision path's first pass without the verdict | `TestForkGuardOnTheVisionPath/G5…` |
| H-nonobject | truthy non-object body -> "required" | `TestForkCheckRouteReadsTheBodyAsTheFork` |
| H-mimetype | no JSON content-type gate | `TestForkCheckRouteReadsTheBodyAsTheFork` |
| H-nonstring | non-str `embd_id` admitted | `TestForkCheckRouteReadsTheBodyAsTheFork` |
| H-deadline | read/write deadlines not lifted before the body | `TestForkCheckRoutesOutliveTheServerDeadlines` |
| H-final-write-deadline | write deadline "now" after the body | `TestForkCheckRoutesOutliveTheServerDeadlines` |
| H-put-lift | PUT without the lift | `TestForkCheckRoutesOutliveTheServerDeadlines` |
| A-strip | key not stripped | `TestReadForkModelKey` |
| P-kbid | sample `kb_id` unchecked | `CheckFrameTests.test_refusals` |
| P-nulls | null `doc_id` refused | `CheckFrameTests.test_valid` |
| P-maxsamples | bound 999 | `CheckFrameTests.test_valid` (survived first: the pin used the constant; now literal 1000/1001) |
| P-dispatch | `embedding_check` not dispatched | `QueryWorkerTests.test_w1_embedding_check_through_the_copied_verdict` |
| P-type-gate | any frame type accepted | `ProtocolTests.test_protocol_error_after_ready_ends_the_worker_and_eof_is_clean` |
| P-key | check model without the worker key | `KeyWorkerTests.test_the_embedding_check_model_receives_the_embedding_key` |
| P-boundary | validator refusal as `request_invalid` | `QueryWorkerTests.test_embedding_check_verdicts_and_reuse` |
| P-copy-titlew | title weight 0.2 | `GoldenTests.test_the_copy_answers_every_case_as_the_fork`, `CopyDriftTests.test_the_copy_is_the_vendored_statements` |
| P-copy-mode | per-sample mode reset removed | same two |
| P-copy-round | avg not rounded | same two |

Five Go mutants of the first run did not compile (an unused import or variable); they were rewritten as compiling
mutants (R-frame-bound, D-admission-first, D-accessible, H-deadline, A-strip) and are killed above.

## Deviations from the design (with reasons) and decisions on unspecified cases

1. **The frame carries `embd_id`.** §2's frame has no `embd_id`, but §2 also makes the copy a function of
   `(dataset_id, embd_id, emb_mdl, samples)` and the verdict's `summary.model` is that value: without it the worker
   cannot answer the fork's data. Added as a validated non-empty string (`QUERY.md`).
2. **R1 "empty body".** With a JSON content type the fork raises (`request.get_json()` runs `json.loads("")`, Quart
   0.20 `quart/wrappers/request.py` get_json, BadRequest into the route's except): 102 "Internal server error"; R1 lists
   "empty body" under "required". Implemented as the fork (§4's own rule "unparsable JSON -> Internal server error"):
   an empty body is "required" only without a JSON content type (get_json() is None, as for any non-JSON type). Pinned
   both ways in `TestForkCheckRouteReadsTheBodyAsTheFork`.
3. **P3 non-finite vector.** A `NaN`/`Infinity` is refused by `decode_frame` before `handle` (a protocol error: fatal,
   the worker is replaced), not a boundary answer; Go's `json.Marshal` cannot produce one, so it never reaches the
   worker from Go. The validator still requires finite numbers; the pin asserts the protocol-layer refusal.
4. **Raised store reads on the PUT.** A failed MySQL read inside the check (accessible, get_by_id, owner resolution) is
   the fork's peewee `OperationalError`, which the update route answers "Database operation failed"
   (`dataset_api.py:320-322`); §5.3 names only "Internal server error". The outcome carries the distinction; the check
   route answers "Internal server error" for every raise (its except has one branch).
5. **pyInt on floats.** Python's `json` decodes `1e23` to a float64 before `int()`, so the fork's value is
   99999999999999991611392, and `1e400` is `inf` (OverflowError, 102); `pyInt` follows `int(float64)` exactly (§3.5
   says "arbitrary precision"). Pinned in `TestPyInt`.
6. **Embedding pending after the vision store steps.** If the pair changes between the check and the third vision pass
   (after the store steps ran) the update answers "Database operation failed" with the existing "the vision store steps
   already ran: …" suffix instead of a second check on top of applied steps. A pending pair before the steps goes back
   to `UpdateForkDataset`, which checks again (at most two checks).
7. **Two `_vec` keys on a point.** `_guess_vec_field` takes the first in payload order, which `GetChunk`'s map does
   not keep; the design argues the key is unique (E9). A second one answers 102 "Internal server error" (logged)
   rather than guessing.
8. **Fork-mode gate.** The check route takes the fork branch on `ForkSettingsMode()` (qdrant engine: every dataset is
   fork-profile, L18), as the settings routes do, not on a per-dataset profile read; the path id is passed as given.
9. **Envelope.** Answers use Go's envelope (`code`, `data`, `message`) like the other fork settings routes, not the
   fork's byte shape (`get_result` omits `message`, `get_error_data_result` omits `data`).
10. **Owner resolution refused by the lab.** A config the fork resolves but the lab's worker cannot serve
    (`RefuseModelConfig`, `RefuseLegacyModel`) is the named refusal `fork_embedding_check_model`; an undecodable
    extra (`RefuseModelExtra`) is the fork's raise (102 "Internal server error").
11. **LLMBundle construction order.** The fork builds `emb_mdl` before `int(check_num)` and the sampler; the worker
    builds it after the sampler. Both failures answer 102 "Internal server error", so only which raise wins differs.
12. **Store values the copy cannot read.** A truthy non-string `content_with_weight` or a truthy non-list
    `question_kwd` is passed as stored (the fork's `or`) and refused by the worker's validator (named boundary refusal)
    where the fork would run with them.

## Commands run (worktree `/home/jo/rf/ragflow_go-fset4`) and results

- Builder mount targets created as ignored paths (`.cache/`, `bin/`, `internal/binding/cpp/cmake-build-release/`,
  `ragflow_deps/cl100k_base.tiktoken`); without them `docker/go-lab-test.sh` fails to mount.
- Baseline before edits: `LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision bash docker/go-lab-test.sh
  ./internal/service/dataset/... ./internal/forkquery/... ./internal/engine/qdrant/... ./internal/handler/...` -> all ok.
- After all changes: `… go-lab-test.sh ./internal/service/... ./internal/forkquery/... ./internal/engine/qdrant/...
  ./internal/handler/... ./internal/server/... ./internal/forksettings/...` -> exit 0, every package `ok`
  (service, chunk, dataset, document, file, graph, nav, nlp, wikisearch, forkquery, labdata, route, worker, qdrant,
  handler, components_testpkg, server, api, bootstrap, config, deepdoc, ingestor, forksettings, validate).
- Lab image, worktree sidecar at `/sidecar` (read-only, `--network none`; `revendor_r35/suite_run.sh` mounts with
  this worktree): see "Sidecar suite" below.
- `python3 -B vision_sidecar/vendor_tool.py verify` -> `"verified": true` (1297 files; `static_dependency_complete`
  false with the two known missing local imports, unchanged).
- `pyright --project vision_sidecar/pyrightconfig.lab.json` -> 6 errors, 9 warnings, all pre-existing and environmental
  (the worktree has no `.runtime/vision/site-packages`: docling, minio, pypdf, reportlab unresolved); none in the
  three new files added to the include list. `canonical_query.py` and `test_canonical_query.py` (not in the lab
  include) checked with a temporary config pointing at the main checkout's site-packages: 0 errors in
  `canonical_query.py` and the new files; 16 errors in `test_canonical_query.py`, all on pre-existing lines (none on
  the added tests).
- E6 integration: `TestDocEngineQdrantLive` (build tag `integration`) against a throwaway Qdrant (same image digest
  as `qdrant-go`, no volume, its own `--internal` docker network, aliased `qdrant-go`, removed afterwards; the lab's
  `qdrant-go` untouched): `--- PASS`. The same run with the E-filter mutant overlaid fails ("available ids = [c2 c5 c1
  c3]"). `build.sh --test-integration` also ran `internal/deepdoc/native`, which fails offline (testdata fetch needs
  the network): unrelated.
- Server binary: `build.sh --go` in the offline builder with `bin/` and the native cache mounted from scratch copies
  (the lab's `ragflow-go-lab/build/bin/ragflow_server` is what the lab API mounts; its md5 is unchanged), linker
  `Ubuntu LLD 20.1.8`; `ragflow_server --help --api|--admin|--ingestor|--syncer` print their usage (exit 1, as the
  build README records for help).

### Sidecar suite (lab image `ragflow-go-lab-app:local`, worktree sidecar, `--network none`, one module per process)

```
test_canonical_query       Ran 68 tests in 413.618s  OK
test_fork_embedding_check  Ran 6 tests in 0.602s     OK
test_fork_settings_golden  Ran 27 tests in 9.920s    OK
test_vendor                Ran 22 tests in 10.284s   OK
```

Host (`python3 -B -m unittest`, Python 3.10): `test_fork_embedding_check` 6 run, 4 skipped (the golden needs 3.11+),
`test_canonical_query.CheckFrameTests` 3 OK.

Design claim (e) is now evidence: building `LLMBundle` with no `Binding` installed works in the lab image
(`RealModelTests.test_embedding_check_constructs_the_real_model_without_a_binding` constructs the fork's own client,
which posts the check's inputs to the configured endpoint; `QueryWorkerTests.test_w1_…` encodes through
`LLMBundle.encode`, cl100k tokenization included, and the worker reads no store).

## Open items and risks

- Not reviewed yet (TIER complex, `codex-code-reviewer`). Acceptance on lab data not run (operator OK needed, design
  "Acceptance"); nothing deployed. Sidecar and binary deploy together (new frame type).
- R4 as pinned: an unknown dataset answers "no authorization" (the fork's `accessible` is false before `get_by_id`);
  "Invalid Dataset ID" is reachable only for a row that vanishes between the two reads (pinned with a store that hides
  the row).
- The check route reuses `readForkSettingsBody`: its body bound is `validate.MaxBody` and its refusal names the
  settings validator, where the fork's bound is `MAX_CONTENT_LENGTH` (lab deviation, as the settings routes).
- Inherited from the design's recorded gaps: a duplicate storage id fails the whole check (`scrollChunks`; the fork
  keeps the point); the fork's own TOCTOU between its 1 + n scrolls is not reproduced; `EmbeddingModelID` has no TEI
  `return None`; a factory whose client ignores `base_url` (`JinaMultiVecEmbed` posts to api.jina.ai) passes the
  `api_base` admission, then the worker's network hook denies the socket and the copy answers "Embedding failure. …"
  (acceptance must use the factory retrieval uses).
- `TestForkCheckRoutesOutliveTheServerDeadlines` is wall-clock based (200/300/400 ms): a flakiness risk under heavy
  load, not a correctness risk.
- Pre-existing and unrelated: 16 pyright errors in `test_canonical_query.py`, the 6 environmental errors of the lab
  pyright project in a worktree, and `internal/deepdoc/native`'s offline testdata fetch in the integration tier.
- `TestDocEngineQdrantLive` was not run against the lab's `qdrant-go` (no lab writes); it ran against a throwaway
  instance of the same image.

## Diff review r1 (Grok, SHIP, 2 Low; `review_fset4_diff_r1.md`)

- Low 1 fixed: a cancelled or expired request during the check's store reads (`Accessible`, `KnowledgebaseByID`,
  the owner resolve's store errors) answered "Database operation failed" on the PUT; it is now a non-database raise
  ("Internal server error"), `storeRaised`. Pins `TestForkGuardRaisedAndRefusedAnswersAreUnwrapped/cancelled_store_read`
  and `/expired_store_read`; the pre-fix file fails both.
- Low 2 recorded (deviation 12's sibling): the worker validator requires `doc_id`/`doc_name` to be a string or null;
  a numeric `doc_id` would be a named lab refusal where the fork scores the chunk. This client stores string ids.

## Acceptance on lab data (operator go 2026-10-30; run by the operator at 14:44 UTC, script `fset4_accept.sh`)

Throwaway rows (ids `acc0f5e4…`, tenant `ingest-check`): a second jina-v4 instance on the lab runtime
(`jina-runtime-acc`) and one on `http://unreachable.invalid:18080` (`unreachable-acc`), plus a temporary API token;
all deleted afterwards (0 rows left, checked). Dataset `o2-docling-e1305735` (58 chunks).

| # | call | result |
|---|---|---|
| A1 | check route, same jina-v4 on the runtime | code 0 in 0.62 s; sampled 5, valid 4 (one `no_text`), avg 0.989123 (min 0.985797, max 0.992927), `title+content`, `q_2048_vec` |
| A2 | check route on TCM (41,750 chunks) with its own model | code 0 in 2.01 s; 5/5 valid, avg 0.959845 (min 0.8033, max 1.0) |
| A3 | check route, unreachable endpoint | 102 "… its endpoint is not one the query worker may reach (lab refusal fork_embedding_check_model)" in 4 ms, no frame |
| A4 | PUT `embedding_model` → the second instance | code 0; row `embd_id` …@jina-runtime-acc…, `tenant_embd_id` acc0f5e4…11 (check passed, written) |
| A5 | PUT → unreachable model | 102 named lab refusal, unwrapped; row unchanged |
| A6 | PUT back to the original | code 0; row restored to the exact pre-run pair (`…@jina-runtime@…`, `371717c0…`), chunk_num 58 |

Real encodes through the lab runtime (no paid call). Not covered live: a dimension mismatch (no other-dimension
embedding model exists in the lab; unit and golden cells only). Log scan api/ingestor 0.
