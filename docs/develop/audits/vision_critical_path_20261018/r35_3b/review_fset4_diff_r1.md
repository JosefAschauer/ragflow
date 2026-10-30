# Review: F-SET-4 v2 diff (r1, Grok grok-4.7, TIER complex, 2026-10-30)

Verdict SHIP; 2 Low. Low 1 fixed (context errors are not OperationalError; pins cancelled/expired store read, mutation-checked). Low 2 recorded in fset4_impl.md. The main agent re-ran the Go suites (service, forkquery, engine/qdrant, handler, server, forksettings: all ok) and the lab-image modules test_fork_embedding_check 6 OK, test_canonical_query 68 OK, test_fork_settings_golden 27 OK.

I'll review the fset4 diff read-only against the design and implementation record, starting with impact on the changed symbols and the documents that define the intended behavior.**SHIP.** The diff matches the design's split (Go samples, the worker judges), the PUT guard's place and keyed verdict, and the frame protocol. The twelve recorded deviations are justified. Two low error-classification edges are below.

Suites were not re-run (no Docker). Passing results below are the implementer's, checked here by reading the pins against the code.

## Impact checked

The CodeGraph index is stale (13 added, 17 modified). `codegraph sync` was not run. Callers of symbols that existed before this diff came from `codegraph callers`; everything new was confirmed with search against the current tree.

| Symbol | Reach |
|---|---|
| `DocEngine.ScrollAvailableIDs` (`docengine.go:461`) | New method on `*qdrant.DocEngine` only. One caller: `forkEmbeddingSample` (`fork_embedding_check.go:279`), via `forkEmbeddingStore`. `Search` (`docengine.go:351`) still admits only a `doc_id` filter. `scrollChunks` (`:421`) is unchanged and now has this second caller. `GetChunk` (`:528`) is unchanged. |
| `route.CheckResult` (`embedding_check.go:184`) | Moved out of `frame.go`. The pool calls it from `pool.go:285` through `Config.CheckAnswer`, installed only at `fork_retrieval.go:154`. `Retrieve` still decodes with `decodeResult` (`frame.go:45`). Tests: `TestRerankFallbackGoldenFrame`, `TestCheckResultAcceptsTheCheckAnswer`, `TestCheckResultRejectsMalformedCheckAnswers`. |
| Pool `CheckAnswer` | That one install site. A rejected frame still kills the worker (`pool.go:286-288`). A frame `decodeResult` accepts is still accepted before `decodeCheck` runs. |
| `Worker.handle` (`canonical_query.py:728`) | One caller, `main` (`:868`). `embedding_check` is dispatched inside `handle`. Any other `type` still raises `BoundaryError("frame_type")`, and `main`'s outer handler turns that into a fatal frame and process exit (`:871-879`). |
| `updateForkDatasetPass` (`fork_routes.go:461`) | Three call sites, all passed the verdict: `UpdateForkDataset` (`:429`), and `updateForkDatasetVision` under the lock (`fork_vision_settings.go:266`) and after the store steps (`:279`). |
| `UpdateForkDataset` (`fork_routes.go:411`) | `DatasetsHandler.UpdateDataset` through `forkDatasetRoutes`. The handler fake gained `CheckForkEmbedding` and `ForkEmbeddingCheckTimeout`. |
| `CheckEmbedding` (`dataset.go:948`) | Still the only route (`router.go:365`). On `ForkSettingsMode()` it calls `checkForkEmbedding` and returns. The non-fork body still calls `DatasetService.CheckEmbedding` in `embedding.go`, which this diff does not change. |
| Server wiring (`server.go:205-217`) | `startForkRetrieval` is unchanged aside from the widened `CheckAnswer`. After a live gateway, `readForkModelKey` then `SetForkEmbeddingCheck`. A key-file error returns before the server listens; `defer stopForkRetrieval()` still runs. Query disabled leaves `forkCheck` nil. |

Writers the guard can fail: only `updateForkDatasetPass` writes the knowledgebase row and the fork config on this PUT. The check route writes nothing. The pending error is returned from inside the transaction, so that transaction rolls back before `forkEmbeddingGuard` runs.

## Design conformance

Fork order in `forkEmbeddingCheck` matches `check_embedding` (`dataset_api_service.py:1927-1952`): accessible, get-by-id, empty `embd_id`, availability, owner `resolve` (`kb.TenantID`), then `pyInt`, then the lab endpoint and key admission, then the sampler, then the frame even when the sample list is empty. `int()` failures return before admission and before any scroll (`TestForkCheckNumRaisesBeforeTheSampler`).

The PUT guard sits in the `embd_id` block after availability and `EmbeddingModelID`, and before pagerank (`fork_routes.go:582-622`). That is the fork's order (`dataset_api_service.py:801-826`): vision refusals and name run earlier inside the same pass; pagerank has not run. `model_changed` is `embd_id` unequal and resolved `tenant_embd_id` unequal, with `pyStrPtr(nil) == "None"`, matching `str(req["tenant_embd_id"])` after the fork assigns the resolved id. `chunk_num > 0` matches a normal counter. A pass with no matching verdict returns `*forkEmbeddingPending` and rolls back. `UpdateForkDataset` checks at most twice (`forkEmbeddingChecks = 2`), outside the transaction. `TestForkGuardVerdictIsKeyedToThePair` swaps `tenant_model.id` in the same database the next pass resolves, expects two frames, then "Database operation failed", and writes when the pair is stable after the second check. On the vision path the journal is `check` before `lock` and the store steps (`TestForkGuardOnTheVisionPath`). A mismatch after the store steps becomes "Database operation failed" plus the existing steps suffix (`fork_vision_settings.go:280-288`), with no further check.

The frame is `embedding_check` with `kb`, `embd_id`, credential-free `model`, and the sample dicts. `read_check` requires exactly those keys, at most 1000 samples, `kb_id` equal to `kb.id`, nulls for the `.get()` fields, a finite numeric vector, and `rerank_fallback` is added by `Worker.encode` on every answer. `decodeCheck` requires `rerank_fallback` present and empty, exactly one of `check` / `error` / `refused` / `boundary`, and `ok` iff `check` is set. Unknown keys and `ranks` together with `check` fail both decoders, so `CheckResult` rejects them and the pool kills the worker. `PoolWorker.EmbeddingCheck` measures the marshaled frame and returns `ErrCheckFrameSize` before `Pool.Call` when it exceeds `worker.MaxRequestFrame` (16 MiB). The copied verdict (`fork_embedding_check.py`) matches the fork from `results, eff_sims = [], []` through the return, including `title_w = 0.1`, the per-sample mode reset, and `round(mean, 6) >= 0.9`.

Both routes call `liftForkCheckDeadlines` only when `ForkEmbeddingCheckTimeout() > 0`. That sets the read deadline to `BodyTimeout` (600s) and the write deadline to `BodyTimeout + WriteMargin` before the body, then after the body sets the write deadline to the check budget plus `WriteMargin` and the request context to that budget. The pattern matches `route/handler.go:35-61`. The service applies the same budget again with `context.WithTimeout`; the parent deadline is the earlier one. `defer cancel` runs on both. `Pool.Call` releases its admit slot on every return (`pool.go:324`). No new goroutine is started.

`CopyDriftTests` pins the vendored function's sha256 `5dd85b99…` and compares `ast.dump` of `_to_1d`, `_cos_sim`, `_clean`, and the `check` body against the vendored statements from `results, eff_sims = [], []`, plus the four-import namespace. The golden test re-runs the copy and the generator.

The sampler's window matches `min(n, total)` and `limit = min(total, 1000)`, with `total <= 0` before `n` is used. Offsets are `rand.Perm(limit)[:n]` sorted, which is a uniform sample of distinct values, unseeded. `TestForkSamplerWindow` injects the draw and also checks a real draw is distinct and sorted. One scroll uses the fork filter `must_not available_int range lt 1` (missing flag kept) and returns payload id, else storage id. `Search` is not on this path.

## Deviations

1. **`embd_id` on the frame.** Accept. `summary.model` is that value. The design's frame sketch omitted it and the copy's signature requires it. `read_check` requires a non-empty string.
2. **Empty body.** Accept. With `application/json`, Quart `get_json` runs `json.loads("")` and the route's `except` is "Internal server error". Without a JSON type, `get_json()` is `None`, which is "`embd_id` is required." Both are pinned in `TestForkCheckRouteReadsTheBodyAsTheFork`, including `{"embd_id": {}}`.
3. **Non-finite vector.** Accept. `decode_frame` calls `finite_tree` before `handle`, and `main` treats that `BoundaryError` as fatal. `encoding/json` cannot marshal `NaN`, so Go never sends one. `_number` still requires finite values.
4. **MySQL read errors on PUT.** Accept. `dataset_api.py:320-322` maps `OperationalError` to "Database operation failed" and every other exception to "Internal server error". The check route's single `except` stays "Internal server error" (`CheckForkEmbedding` ignores the database flag).
5. **`pyInt` on floats.** Accept. A JSON exponent is a float64 before `int()` on both sides. `TestPyInt` pins `1e23` to `99999999999999991611392` and `1e400` as a refusal. Integer tokens stay `*big.Int` (`9007199254740993` is handed through in `TestForkCheckRouteHandsOverAndAnswers`).
6. **Pair change after vision store steps.** Accept. Re-checking on top of applied steps would stack another verdict on work already done. Before the steps, `*forkEmbeddingPending` returns to `UpdateForkDataset`, which checks again, at most twice.
7. **Two `_vec` keys.** Accept. `GetChunk` returns a map, so "first key in payload order" is not recoverable. A second key is an internal error. This client writes one `q_<dim>_vec`.
8. **`ForkSettingsMode()` instead of a per-dataset profile read.** Accept. `fork_routes.go:32-38`: on the qdrant engine every dataset is fork-profile (L18), the same gate as the other settings routes. Other engines stay on `DatasetService.CheckEmbedding`.
9. **Go envelope.** Accept. `embedding-select.tsx` and the fork-profile settings control branch on `code !== 0`. Both envelopes carry `code`.
10. **Lab model refusals.** Accept. `RefuseModelConfig` and `RefuseLegacyModel` are named `fork_embedding_check_model`. `RefuseModelExtra` is a raise, so "Internal server error".
11. **`LLMBundle` built after the sampler.** Accept. Both failures are the route's generic "Internal server error". `pyInt` still runs before endpoint and key admission.
12. **Truthy non-string `content_with_weight` or non-list `question_kwd`.** Accept for this store. The validator requires a string and a list of strings, so the worker answers a named boundary refusal. The fork would keep the value (`or`) and either score it or raise `TypeError`. Normal chunks are strings and lists. Same tightening for `doc_id` and `doc_name` (`canonical_query.py:328-329` refuses `doc_id: 5`); this client stores string ids.

## Tests

Pins that were read against the code and that bite the cell:

- E9 / S1: `TestForkSamplerBuildsTheForksSampleDicts` compares the marshaled frame, including `q_3_vec`, external id `c1`, an absent point's nulls, and falsy `content_with_weight: 0` / `question_kwd: false` becoming `""` / `[]`. The draw recorded is `(limit, n) = (4, 3)`.
- E6: `TestScrollAvailableIDsFollowsTheForksFilterAndOrder` pins the filter body, the `id`/`kb_id`/`doc_id` projection, cursor `9`, and payload-id-else-storage-id order. The integration cell (`docengine_integration_test.go:129-140`) requires three ids containing `c1`, `c3`, and `c5` (the point with no `available_int`). The recorded E-filter mutant result `[c2 c5 c1 c3]` fails that length check. Order is pinned on the wire fake, not on the live scroll.
- N1/N2, S2, S3: `TestPyInt`, `TestForkSamplerSampleErrors` (`3/-1`, `3/-2.7`, `1500/1001`, `1500/2^53+1`), `TestForkSamplerWindow` (`1500/3`, `1500/1000`, `700` with the big integer → full window), and the empty-list cases including `false` and negative `n` with no points.
- R1–R3: the handler table includes `{"embd_id": {}}`, empty body with and without a JSON type, and `{"embd_id": ["m"]}`.
- P3: `CheckFrameTests` uses the literals `1000` and `1001`, admits null `doc_id` / `page_num_int`, and refuses a missing key, a bad `kb_id`, and a non-list `question_kwd`. Non-finite input is asserted at `decode_frame`, which is the fatal path in `main`.
- P5 and the pool gate: `decodeCheck` rejects a missing or non-empty `rerank_fallback`; `CheckResult` tries `decodeResult` first, so an ordinary retrieve frame with `ranks` still passes and never has to satisfy the check struct.
- G5/G7/G8/G9: journals and the pair swap, as above. G8 calls `onCheck` from `EmbeddingCheck`, then the next pass calls `EmbeddingModelID` again.
- D1: a body split across 300 ms against a 200 ms `ReadTimeout` must succeed when the timeout is set, and the check context deadline must fall inside one minute of the budget. With the timeout cleared, a 400 ms handler against a 200 ms `WriteTimeout` must not deliver a body. The window is about a minute wide, so it does not separate "deadline started after the body" from "deadline started just before it". A 600 s deadline would fail the assertion. The wall-clock sleeps are the flakiness the implementation record already notes.

No design cell from the shape table is missing a pin. The duplicate-storage-id case is an engine failure (`TestScrollAvailableIDsFailures`), recorded as the fork keeping the point.

## Concurrency, errors, bounds

`math/rand`'s global generator is concurrent-safe on the Go version this module uses. Request ids use `crypto/rand`. `SetForkEmbeddingCheck` runs once before serve. The check does not hold the dataset row lock or the vision lease: the pending return rolls the transaction back first, and `updateForkDatasetVision` releases the lease before the outer loop checks again.

Frame size is refused before the pool. The check body is capped by `readForkSettingsBody` (`validate.MaxBody`) and JSON depth 64. `check_num` is parsed as a `*big.Int` and then clamped to `min(total, 1000)` before `Int64`. Sample count is capped again at 1000 in `read_check`. The model config struct has no `api_key` field; `KeyIs` compares the stored column to the worker key, and the worker overwrites `api_key` with `self.keys["model"]`. Endpoint admission runs in Go and again in `_model_config`.

## Findings

| Severity | Location | Issue | Fix | Status |
|---|---|---|---|---|
| Low | `fork_embedding_check.go:162-171` and `embedding_check.go:272` | On the PUT, every error from `Accessible`, `KnowledgebaseByID`, and any resolver error that is not a `*pyExc` or a lab refusal is "Database operation failed", including `context.DeadlineExceeded` and `context.Canceled`. The fork maps only `OperationalError` that way (`dataset_api.py:320-322`). A deadline that hits `EmbeddingCheck` is already "Internal server error" (`fork_embedding_check.go:214-216`). The check route always answers "Internal server error" for a raise. With the 600 s query budget this is a client disconnect or an already-expired parent context during the opening reads. | Treat `context.Canceled` and `context.DeadlineExceeded` as `checkRaised(false)`. | VERIFIED |
| Low | `canonical_query.py:328-329` | `doc_id` and `doc_name` must be a string or null. A numeric `doc_id` is `embedding_check_samples` (named lab refusal). The fork's `.get()` would copy it into the result and still score the chunk. Chunk ids from this client are strings. | Record it beside deviation 12. Widen the validator only if non-string document ids are a real payload. | VERIFIED |

## Not re-verified

The Go packages, the four sidecar modules, the Qdrant integration cell, the mutant runs, and `ragflow_server --help` were not executed in this review. The linker and the lab image were not inspected. Acceptance on lab data is still operator work, as the implementation record says.
