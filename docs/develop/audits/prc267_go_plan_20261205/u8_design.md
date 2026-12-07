# P-RC267 U8 design: RC-357 converge and the RC-377 PageRank port (2026-12-07, r1b: lead rulings in §6, unreviewed)

**Read §6 first: the lead's rulings override §1-§4 where they differ.**

Written by a planner (read-only on the code, at `prc267/go` `fef598f8d`, code identical to `5b079e042`). It implements
PLAN.md (r3c) §2 D6, §3 row U8 and §4 row U8, read with §7 "U7 design amendment" C4 and `u7_design.md` R8 Binding 5.
The enumeration is `u8_enum.md`; §0 closes its Tier 2 claims. Prod is read in the vendored copy
(`vision_sidecar/vendor/`, byte-identical); "prod" line numbers below are in that copy. Nothing here is implemented.

## 0. Impact (CodeGraph `callers`, method values closed by a literal grep; code read at `fef598f8d`)

Method: `codegraph callers <symbol>` from the worktree for every row. The interface and method-value reach of
`SetVisionQuantization`, `InspectVisionCollection` and `forkVisionStoreOf` was closed with a literal sweep
(`grep -rn "SetVisionQuantization\|InspectVisionCollection" --include=*.go internal cmd`): every hit is a call form
already listed below; no method value, no second implementer of `qdrant.VisionStore`. Serena was not run.

**Changed**

| Symbol | Site | Callers | Consequence |
|---|---|---|---|
| `updateForkDatasetPass` | `service/dataset/fork_routes.go:512` | `UpdateForkDataset` `:480`; `updateForkDatasetVision` `fork_vision_settings.go:278`, `:288` | gains one out-parameter (the save record, R2); the three call sites pass it through. After the commit it submits the converge and runs the fork route's own PageRank step |
| `updateForkDatasetVision` | `fork_vision_settings.go:258` | `UpdateForkDataset` `fork_routes.go:483` only | passes the save record through; no join here (the tenant lock is held until it returns, `:263`, `:270`) |
| `UpdateForkDataset` | `fork_routes.go:462` | handler `internal/handler/dataset.go:595` (the only production caller; interface `dataset.go:59`, fake `handler/fork_settings_test.go:76`); 42 test call sites in `internal/service/dataset` | the single return at `:487` joins the converge and appends its text (R2). The handler does not change: `writeForkRouteError` (`handler/fork_settings.go:45-56`) already answers a `*validate.RouteError` |
| `forkVisionStore` (interface) | `fork_vision_settings.go:44-46` | implementers: `*qdrant.Client` (`:48`); tests `visionFakes` (`fork_vision_settings_test.go:79`), `rendezvousStore` (`:694`), `blockingStore` (`:711`) | gains the strict reader and the writer; the three test types gain both methods (R10) |
| `forkVisionStoreOf` | `fork_vision_settings.go:52` | `planForkVision` `:315`; test `forkmode_off_test.go:203,207` | one more reader: the converge submit. Unchanged itself |
| `visionRunKeys` | `fork_vision_settings.go:97` | `refuseUnsetVisionKeys` `:131` only (caller `decideForkVision` `:177`) | loses `vision_quantization` (R8) |
| `Client.SetVisionQuantization` | `engine/qdrant/vision.go:190` | **no production caller.** Tests: `storage_test.go:84,87,90`; `conformance_integration_test.go:115` (through the `VisionStore` interface, `vision.go:18`) | becomes one PATCH (R6); new production caller: the converge. `storage_test.go:84-93` (`writes != 2`) inverts |
| `qdrant.VisionStore` (interface) | `vision.go:13-35` | implementer `*Client` only (`:37`) | gains `VisionQuantizationState` |
| `updateDatasetPagerankChunks` | `service/dataset/update.go:594` | `UpdateDataset` `update.go:519`; `updateForkDatasetPass` `fork_routes.go:746` | the fork caller goes (R9); the helper and the upstream caller keep their behaviour (§4 A3 for the helper's body) |
| `forksettings.visionQuantization` | `forksettings/dataset.go:349` | `VisionAdmission` `vision.go:57`; `VisionSchemaInputsOf` `vision.go:156` | exported (`VisionQuantization`) for the converge and the texts; body unchanged |

**Added**

| Symbol | Where | Callers |
|---|---|---|
| `Client.VisionQuantizationState` | `engine/qdrant/vision.go` | the converge, through `forkVisionStore` |
| `ForkProfileDAO.VisionConvergeRow` | `dao/fork_profile.go` | the converge's row read |
| converge (`forkVisionConverge…`, R1) | new file `service/dataset/fork_vision_converge.go` | `updateForkDatasetPass` (submit), `UpdateForkDataset` (join) |
| the D3 and PageRank texts | `internal/forksettings` (R7) | the route |

**Not changed, reach checked**

| Symbol | Site | Callers | Why it stays |
|---|---|---|---|
| `Client.InspectVisionCollection`, `quantMode` | `vision.go:90`, `:152` | `CreateVisionCollection` `connector.go:314`; `SetVisionQuantization` `vision.go:195` (this call goes, R6); tests `conformance_integration_test.go:96`, `fork_vision_settings_integration_test.go:223` | after U8 its only production-side caller is `CreateVisionCollection`, which itself has test callers only (R5) |
| `Client.CreateVisionCollection` | `connector.go:307` | tests only (`connector_test.go:104`, `storage_test.go:75,81`, `conformance_integration_test.go:76,102,110`, `vision_count_integration_test.go:85`, `forkrun/vision_lifecycle_integration_test.go:84`, `fork_vision_settings_integration_test.go:141`) | not a runtime creator (R5) |
| `UpdateDataset` (upstream) | `update.go:34`, PageRank at `:516-522` | upstream handler path | PLAN D6 / neon r3 F4 |
| `forkDatasetResponse` | `fork_routes.go:409` | `CreateForkDataset` `:370`; `updateForkDatasetPass` `:750` | its refusal (`CodeServerError`, "database operation failed", `:413`) is kept; the join appends to it (R7, §4 Q2) |
| `labdata.visionSettingsFor` | `forkquery/labdata/columns.go:459-494` | import tooling | reads only "has a `quantization_config`"; no converge input |

**Writer list for what U8 makes fail or write**

- The converge writes one thing: the quantization config of the dataset's current-generation vision collection. Other
  writers of that config: the sidecar's `create_vision_idx` through the Go gateway (`forkindex/visiongateway.go:168-200`,
  create only, with the attempt's recorded mode) and the lab-data importer (`labdata/importer.go:1086-1092`, create
  only). No other PATCH of a vision collection's vectors exists in Go (`checkVisionSparsePatch`,
  `visiongateway.go:219-229`, admits `sparse_vectors` only).
- U8 adds no refusal before the commit and no new guard on a writer. The PageRank write-back is a second writer of
  `knowledgebase.pagerank` (today: `update.go:364`, `fork_routes.go:696`).
- The null rule gets narrower (R8): no writer is newly refused.
- **Writers of the row's mode** (what the converge follows). `ForkProfileDAO.UpdateConfig` has two non-test callers
  (`codegraph callers UpdateConfig`): `updateForkDatasetPass` (`fork_routes.go:544`) and `backfillForkDataset`
  (`dao/migration.go:1567`, `--migrate`, app stopped). So the settings route is the only runtime writer, and it is
  the converge's only trigger. `CreateForkDataset` and the lab-data importer write a dataset that has no collection
  of this lab's making yet (`u7_design.md` §0, not re-read).

**Which tests run a converge after U8** (the store is non-nil only where a test sets `forkVisionStoreOf`, or where
the engine has `VisionStore()` and fork mode is on)

| Tests | Store | After U8 |
|---|---|---|
| every test on `visionFixture` (`fork_vision_settings_test.go:158`), which the stage tests share | `visionFakes` | a converge per committed save; default answer "absent" (R10) |
| `TestUpdateForkDatasetVisionCountsUnderOneDeadline` (`:729`) | `rendezvousStore`, `blockingStore` | a converge per committed save; the two types answer "absent" |
| B13 (`:813`), the two integration tests (`fork_vision_settings_integration_test.go:112`) | a real `*qdrant.Client` | inverted (§3 c13, c14) |
| `TestUpdateForkDatasetVisionRefusesWithoutAVisionStore` (`:579`) | nil | none |
| every other `UpdateForkDataset` test in the package | default probe; no engine of theirs has `VisionStore()` (the only one in the package, `visionDatasetEngine`, `crud_vision_delete_test.go:30`, is used by no file that calls `UpdateForkDataset`) | none |

**Other reach checks**

- **Handler deadlines.** The API server's `WriteTimeout` is 180 s (`server/api/server.go:467`). With the embedding
  check's lifted deadline the write deadline is the context deadline plus `route.WriteMargin`, 30 s
  (`handler/fork_embedding_check.go:27-38`, `forkquery/route/handler.go:19`). The commit needs the context alive and
  the join ends at most 10 s after the submit, so the answer fits the margin. No handler change.
- **Tests on the fork route's PageRank 500** (`fork_routes.go:747`): none. The PageRank hits in the fork and handler
  tests are the pre-commit refusal (`fork_embedding_guard_test.go:251-265`, `fork_guard_golden_test.go`).

**Tier 2 closures**

| Claim (`u8_enum.md`) | Verdict | Evidence |
|---|---|---|
| Go has no strict reader; no collection-level decode | CONFIRMED | `InspectVisionCollection` decodes only `config.params.{vectors,sparse_vectors,on_disk_payload}` (`vision.go:98-111`); mixed, missing, unknown are `unsupported(...)` errors (`:117`, `:127`, `:134`, `:155`, `:160`, `:174`). `grep -rn "unknown-collection-level" internal` is empty |
| PageRank failure answers 500; `forkRefusal` is status 200, `{code,message}`, no data key | CONFIRMED | `fork_routes.go:747` (`CodeServerError`); `forkRefusal` `:98-100` (`Status: http.StatusOK`); `writeForkRouteError` → `common.Respond(c, 200, code, nil, msg)` (`handler/fork_settings.go:52`); `response.Data` is `omitempty` (`common/response.go:16-22`) and `Respond` sets it only for a valid value (`:60-65`). Prod's `(False, text)` is code 102 (the lead's Tier 1 fact) |
| The tenant lock is held through PageRank only on the vision path; step 0 takes it too | CONFIRMED | `updateForkDatasetVision` `:263` (`Exclusive`), `:270` (`defer release()`), passes at `:278`, `:288`; the lock is taken before `planForkVision` returns `keep` for `!change.schema` (`:320-322`). The direct path (`fork_routes.go:480`) takes none |
| The retry skip | CONFIRMED by reading | `fork_routes.go:691` compares with `kb.Pagerank` of the row locked at `:525`; `:696` writes `n` in the transaction; no write-back anywhere (`grep '"pagerank"'`: `update.go:364`, `fork_routes.go:696`). Not run |
| `TestUpdateForkDatasetVisionStoreSteps` is gone | CONFIRMED | the decision table is `TestUpdateForkDatasetVisionDecision` (`u8_enum.md` §6); the null-rule rows are in `TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect` (`fork_vision_settings_test.go:435-437`, `:468-470`) |
| B13, B20 | CONFIRMED | B13 `TestUpdateForkDatasetVisionSendsOnlyCounts` `fork_vision_settings_test.go:755-866`, no tag, real `*qdrant.Client` on an `httptest` server that answers every request with a count body (`:781`). B20 `TestIntegrationForkVisionInPlaceOnQdrant` `fork_vision_settings_integration_test.go:202-226` (`//go:build integration`, endpoint constant `http://qdrant-go:6333`, `:30`); final assertion `:223-225` |
| NEW: three more tests invert | FOUND | `engine/qdrant/storage_test.go:84-93` (the second `binary` set is a no-op: `writes != 2`); `fork_vision_settings_test.go:435-437` and `:468-470` (null quantization refused); `conformance_integration_test.go:113-119` stays green (set, then inspect) |
| NEW: no pin of the upstream `ErrIndexNotFound` tolerance | FOUND | `grep -rn ErrIndexNotFound internal/service/dataset` hits only `update.go:603`; the PLAN §4 pin is new |

**Tier 3 closures**

| Claim | Verdict | Evidence |
|---|---|---|
| `test_canonical_plan.py:973` asserts a stale 2-key set | CONFIRMED by reading (not run) | `:973` asserts `{"vision_search_stages", "vision_use_toolkit"}`; the vendored constant has three keys (`vendor/rag/utils/vision_rag.py:393`). The lab copy `canonical_plan.effective_vision_config` takes the set as an argument (`canonical_plan.py:320-341`, call `:361-362`), so its behaviour already follows the vendored set |
| A golden or digest moves with Binding 5 | NO for the constant itself | `sha256sum vendor/rag/utils/vision_rag.py` = `cb5ca13f…`, equal to `fork_settings_golden.json:732`, `plan_enrichment_golden.json:12` and `manifest.json:4236`. `DEFAULTED` has no hit in either golden or in `gen_fork_settings_golden.py`. The golden moves in U8 only because of R7 (new helper families) |
| Prod's RC-357 tests are vendored | CONFIRMED | `vendor/test/unit_test/…/test_rc357_route.py`, `test_rc357_converge.py`, `test_rc357_vision_quantization_state.py`, `test_rc357_quantization_defaulted.py` |

## 1. Decisions

Each: the decision, the prod reference, the Go site, the alternative rejected.

### R1. Converge lifetime: a detached goroutine, four at a time, never cancelled

- **Decision.**
  - The submit starts one goroutine per committed save. Its context is `context.WithoutCancel(ctx)` of the request:
    no cancel, no deadline, the request's values kept. Nothing cancels it; it ends only with an end state.
  - A package-level slot channel of capacity 4 bounds the converges that run at once. The goroutine takes a slot
    first and waits for one without a bound, as prod's executor queue does. The route's deadline counts from the
    submit, so queue time is inside it.
  - There is no iteration cap (the stall rule ends the loop). Each call of a pass (the row read, the state read, the
    write) runs under its own `context.WithTimeout(detached, forkVisionConvergeCallTimeout)`, 10 s, a package
    variable tests shorten. A timed-out read ends UNKNOWN; a timed-out write is logged and the next pass reads again
    (the write rule). This bound is a Go addition (§4 A2): prod's calls are bounded only by its Qdrant client's own
    timeout, and Go's row read has no bound of its own.
  - The goroutine recovers a panic into UNKNOWN with `unexpected error: <value>`. Any end state other than
    CONVERGED is logged with `common.Error` (dataset, state, mode, read, reason).
  - The process ending drops a running converge. The row is committed; the next save of the dataset converges it.
- **Prod.** `_VISION_CONVERGE_EXECUTOR` (4 workers, long-lived, `vision_quantization_converge.py:46`);
  `converge_vision_quantization` never raises and logs at ERROR (`:73-85`); impl plan S1, S2.
- **Go site.** New file `internal/service/dataset/fork_vision_converge.go`. Precedent for the detached context:
  `crud.go:775,794,813`.
- **Rejected.** A converge on the request context: a client disconnect would stop it between the write and the
  read. A worker pool with a queue type of its own: more code for the same bound.

### R2. Submit at the one commit point; join once, in `UpdateForkDataset`, outside the tenant lock

- **Decision.**
  - `updateForkDatasetPass` submits right after the transaction returned nil (`fork_routes.go:743`), before
    `publishDatasetSyncerTasks` (`:744`). No context check sits between the commit and the submit, so a cancelled
    request cannot skip it. A transaction that returns an error submits nothing, also when the commit landed and
    its reply was lost (prod pin 22: the answer is the database error and a resend converges).
  - The pass writes the handle and the committed config's mode into a save record: a `*forkSave` that
    `UpdateForkDataset` owns and passes through `updateForkDatasetVision` and the three pass calls. A pass that
    rolls back leaves it empty.
  - `UpdateForkDataset` joins at its single return (`:487`). All three post-commit exits (`:747`, `:751`, `:755`)
    reach it: directly from `:480`, or through `updateForkDatasetVision`'s returns at `:281` and `:294`. At that
    point `updateForkDatasetVision` has returned and its `defer release()` (`:270`) has run, so the join holds no
    tenant lock on either path. No pass runs after a committed one: a committed pass never returns
    `*forkVisionPending` or `*forkEmbeddingPending` (`:719-721` and `:681` are inside the transaction).
  - The join waits for the outcome until `submittedAt + forkVisionConvergeDeadline` (10 s, a package variable) and
    reads "finished" once. It never cancels the converge. It does not watch the request context: the wait is
    bounded and the converge does not depend on it.
  - The result rule is prod's `_post_commit_result`: CONVERGED or no handle leaves the result as it is; any other
    text turns a success into a refusal with that text, and is appended to a failure's own message after one space,
    the failure's code kept.
  - The PageRank step and the response read stay where they are, under the tenant lock on the vision path
    (unchanged; the store call has its own 30 s bound, `update.go:595`).
- **Prod.** `_save_then_submit_converge` (`dataset_api_service.py:808-827`), `_converge_response_text` (`:837-867`),
  `_post_commit_result` (`:870-877`), the three calls at `:1111`, `:1117`, `:1132`; impl plan S4, S5.
- **Go site.** `fork_routes.go:462-499`, `:512-756`; `fork_vision_settings.go:258-295`.
- **Rejected.** A join inside the pass: on the vision path it would hold the tenant index lock up to 10 s longer
  and block every index call of the tenant. A join in the handler: the texts would leave the service and its tests.

### R3. Every committed save submits; without a vision store there is no converge and no refusal

- **Decision.**
  - The submit is in the pass, so the direct path (no vision key changed, `held == nil`) and both vision passes use
    the same line. The vision filter is the converge's own row read, not the request.
  - The store is `forkVisionStoreOf(d.docEngine)`, which is not tied to the vision path. When it is nil (fork mode
    off, or an engine without a vision store) the pass submits nothing and the handle stays nil: prod's S6 state,
    CONVERGED with no database read. It is not a refusal (unlike `planForkVision` `:316-318`, which keeps refusing a
    vision change without a store).
  - Consequence for tests: a service whose engine exposes no vision store runs no converge, so the update tests
    outside the vision fixtures do not change.
- **Prod.** `_converge`'s store check first (`vision_quantization_converge.py:89-91`); impl plan S6; pin 14.
- **Go site.** `fork_vision_settings.go:52-62`; `fork_routes.go:743`.
- **Rejected.** Submitting only when a vision key changed: PLAN D6 names the unchanged resend as the only repair
  path.

### R4. The row read: one statement on `dao.DB`, never on a transaction

- **Decision.**
  - New `ForkProfileDAO.VisionConvergeRow(ctx, db, kbID) (tenantID string, generation int32, config map[string]any,
    found bool, err error)`: one SELECT of `knowledgebase.tenant_id`, `knowledgebase.vision_generation` and
    `fork_dataset_profile.parser_config`, with the inner join `GetWithVisionGeneration` uses
    (`dao/fork_profile.go:108-120`), decoded with `forksettings.DecodeConfig` as `readProfileConfig` does
    (`:209-227`). No status filter, as prod. No row (dataset or profile gone) is `found == false`: CONVERGED.
  - One statement gives the stall rule's pair `(generation, mode)` from one snapshot. The owner tenant is the row's
    `tenant_id`, as prod (`_read_row`, RC-247 D-4), never the requester's.
  - The converge calls it with `dao.DB.WithContext(callCtx)` only. It has no `*gorm.DB` parameter to receive a
    transaction, which replaces prod's runtime guard `DB.in_transaction()` by construction.
  - The service hands the row to the rule as it read it. The rule (`forksettings.ConvergeVisionQuantization`, R7)
    derives the mode with `VisionQuantization(config)` (the exported `visionQuantization`,
    `forksettings/dataset.go:349`; null and absent read `none`) and the filter with the Python truthiness of
    `enable_vision_rag`, as prod's `_converge` does, so both are golden cells.
  - The collection name comes from a closure the service supplies: `qdrant.VisionName(tenantID, kbID,
    int64(generation))` only, never the legacy name, never another generation. `internal/forksettings` does not
    import the qdrant package. A name that cannot be built ends UNKNOWN with `unexpected error: <err>`.
- **Prod.** `_read_row` (`vision_quantization_converge.py:57-70`), `_converge` (a) (`:97-111`).
- **Go site.** `internal/dao/fork_profile.go`; mode in `fork_dataset_profile.parser_config`, generation in
  `knowledgebase.vision_generation` (PLAN D2).
- **Rejected.** Two reads (`ProfileConfig`, then `kbDAO.GetByID`): a bump between them pairs a new generation with
  an old mode. Extending `GetWithVisionGeneration`: it has two other callers (`forkrun/store.go:31`,
  `forkrun/purge.go:322`) and decodes into `JSONMap`.

### R5. A new strict reader with prod's rule; `InspectVisionCollection` stays as it is

- **Decision.** `Client.VisionQuantizationState(ctx, collection) (state string, exists bool, err error)`:
  - It refuses a name that is not a per-dataset vision name before any request (`ParseVisionName`, as
    `CountVisionPoints` `:218-227`).
  - One `GET /collections/<name>`. Only a `*StatusError` with status 404 is absent (as `CountVisionPoints`
    `:236-238`); every other error is returned. No `/exists` call.
  - It decodes `result.config.params.vectors` and `result.config.quantization_config` and applies prod's rule in
    prod's order. `vectors` not an object: `mismatch`. For `vision_dense`, then `vision_late`: missing vector:
    `mismatch`; own config null or absent while the collection-level config is non-null:
    `unknown-collection-level`. Then per vector the mode: null or absent is `none`; a `scalar` member with
    `type == "int8"` is `int8`; a `binary` member whose `encoding` is null, absent or `one_bit` is `binary`; anything
    else is `mismatch`. `on_disk` (null and absent read false) must equal `mode != "none"`, else `mismatch`. Both
    vectors on one mode: that mode; else `mismatch`.
  - Fields this code does not set (`always_ram`, `quantile`) are not compared.
  - The two state values are exported constants of the qdrant package.
- **Creators checked for "equal".**

  | Creator | What it writes | New reader | `quantMode` (`vision.go:152-175`) |
  |---|---|---|---|
  | Sidecar `create_vision_idx` through the gateway (`forkindex/visiongateway.go:138-162,168-200`: the body must equal `expectedMultivector`) | none: no config, no `on_disk`; int8: `{"scalar":{"type":"int8","always_ram":true}}`, `on_disk` true; binary: `{"binary":{"always_ram":true}}`, `on_disk` true | the mode | the mode |
  | The converge's own PATCH (R6) | the same three shapes; `Disabled` and `on_disk` false for none | the mode. Qdrant 1.19.0 shows the new config on the GET right after the PATCH, and reads `on_disk` explicit false after a switch to none (lab probe `docs/develop/audits/rc357_qdrant_probe_20261201/README.md`, 60 of 60) | the mode (`TestVisionStoreQdrant119`, `conformance_integration_test.go:113-119`, not run here) |
  | Lab-data importer (`labdata/importer.go:1086-1092`, `collectionCreateBody` `labdata/qdrant.go:242-260`) | prod's own exported config: the vectors as prod has them, and a collection-level `quantization_config` when prod has one | what prod's reader reads on the source collection | an error for any shape outside its exact key counts |
  | `CreateVisionCollection` (`connector.go:307`) | tests only | the mode | the mode |

  So no lab creator writes a shape the new reader reads as `mismatch`, and a save does not PATCH and stall on a
  healthy collection. A reader built on `quantMode` would turn an imported collection with an extra field into an
  error, which the converge would answer as UNKNOWN on every save.
- **Writing over `mismatch`.** The converge writes the row's mode on both vectors in Go's exact shape. For
  `InspectVisionCollection` that can only move a collection from "unsupported" (mixed, unknown) into a mode it
  reads. Its remaining production-side caller, `CreateVisionCollection`, has no production caller. A `mismatch` the
  PATCH cannot repair (a missing vector) ends UNCONVERGED by the stall rule after two writes.
- **Prod.** `vision_quantization_state` (`qdrant_conn.py:1246-1280`), `_vision_quantization_mode` (`:1230-1244`);
  impl plan S3; vendored `test_rc357_vision_quantization_state.py`.
- **Go site.** `internal/engine/qdrant/vision.go`.
- **Rejected.** Reworking `InspectVisionCollection` to return states: it is a full schema validator (sizes,
  distance, sparse, payload) that refuses by error, with other tests on that contract; two jobs in one function.

### R6. `SetVisionQuantization` becomes one PATCH

- **Decision.** Delete the `InspectVisionCollection` pre-check, the `ErrScope` on an absent collection and the
  equal-mode early return (`vision.go:195-204`). Keep `quantizationConfig` (an invalid mode is an error before any
  request) and the PATCH body (`:205-206`). Add the per-dataset name check of R5. A 404 comes back as the
  `*StatusError`; the converge logs it and reads again. No retry (`send` is one request).
- The method keeps its name and signature; the converge is its only production caller. One implementation: there
  is no second writer and no flag.
- **Prod.** `set_vision_quantization` (`qdrant_conn.py:1206-1227`); impl plan S2.
- **Go site.** `vision.go:190-207`. Inverts `storage_test.go:84-93`.
- **Rejected.** Keeping the pre-check: it is a second reader with another rule (R5), it turns a `mismatch`
  collection into a write error instead of a write, and it adds two requests per write.

### R7. Codes and texts

- **Codes.** Every D3 text and the PageRank text answer `forkRefusal(common.CodeDataError, text)`: HTTP 200, code
  102, no data key, the envelope prod's `get_error_data_result` gives. The PageRank failure moves from 500
  (`fork_routes.go:747`) to 102 on the fork route. A failure that already has a message keeps its own code.
- **The response read's failure** (`:750-752`, `forkDatasetResponse` `:413`): unchanged, code 500 and "database
  operation failed", with the converge text appended when there is one. Prod answers "Dataset updated failed" with
  102 there. See §4 Q2.
- **Text source: the shared golden, no retyped strings.**
  - The texts and the converge rule become pure functions of `internal/forksettings`, pinned by new helper families
    of `vision_sidecar/testdata/fork_settings_golden.json`, generated from prod's functions by
    `vision_sidecar/harness/gen_fork_settings_golden.py` and run by `TestGoldenCases`
    (`internal/forksettings/golden_test.go`), with one `portedPieces` row per prod piece:

    | Prod piece | Go function (`internal/forksettings`) | Helper cases |
    |---|---|---|
    | `_converge_failure_text` (`dataset_api_service.py:830-834`) | `ConvergeFailureText(mode, reason, read)` | each mode; `read` none, `mismatch`, `unknown-collection-level` |
    | `_converge_response_text`, `_post_commit_result` (`:837-877`), `_VISION_CONVERGE_DEADLINE_S` | `ConvergeResponseText(outcome *ConvergeOutcome, savedMode string, deadline time.Duration)` (a nil outcome is "not finished"), `PostCommitMessage(failure, text)`, `ConvergeDeadline` (10 s) | no handle; CONVERGED; UNCONVERGED; UNKNOWN; not finished (a handle whose submit time is past the deadline); each over a success and over a failure message. Prod's "submit raised" branch has no Go path and no Go case |
    | `vision_quantization_converge._converge` (`:88-134`), `COLLECTION_LEVEL` | `ConvergeVisionQuantization(readRow func() (ConvergeRow, bool, error), collection func(ConvergeRow) (string, error), read func(collection string) (state string, exists bool, err error), write func(collection, mode string) error) ConvergeOutcome`, with `ConvergeRow{TenantID, Generation, Config}` | prod's converge pins as scripted row and reader sequences: the cells of §3 b1-b14, with the reader and writer calls in the output |
    | the PageRank failure text (`:1111-1113`, a statement inside `update_dataset`) | `PageRankNotAppliedText(pagerank, reason)` | a positive value, 0, a store error text, "the store refused the update" |

  - `ConvergeOutcome` carries prod's four fields (state, mode, read, reason). The reasons are part of the text and
    come out of the golden with the rule.
  - The deadline text prints the `deadline` it is given, in seconds with `%g` (as `fork_vision_settings.go:398`).
    The route passes its wait variable, whose default is `forksettings.ConvergeDeadline`; the golden case pins
    "10 s", and a test that shortens the wait gets its own value in the text.
  - This is a golden sub-unit like U7-G (§2 U8-G). `TestGoldenCases` is strict both ways (`golden_test.go:225-236`),
    so the generator change, the regenerated golden and the Go runners land in one commit. The generator runs as
    in U7-G: `u7_c2_discriminator/gen.sh` on a `git archive` copy of the commit's `vision_sidecar`, never on the
    live-mounted checkout, with the control run first.
- **Prod.** As in the table; D3 (`rc357_design_20261130.md:129-138`).
- **Go site.** `internal/forksettings` (new file), `fork_routes.go:747`.
- **Rejected.** String constants in the service with a test that greps the vendored source: it pins spelling, not
  the rule that picks the text. A new shared constants file: a second source next to prod's code.

### R8. Binding 5: `vision_quantization` leaves the null rule; Go writes no default

- **Decision.**
  - `visionRunKeys` (`fork_vision_settings.go:97`) becomes `enable_vision_rag`, `vision_sparse_mode`,
    `vision_adaptive_scope`. Its comment says why: for a dataset-defaulted key the run's effective config mirrors
    the dataset's entry (unset or null means `none`), so no document value decides.
  - Go writes no default into the config. Prod does not either: every reader takes `none` for a missing or null
    value (`vision_quantization`, `vision_rag.py:332-341`). Go's readers already do
    (`forksettings/dataset.go:349-360`, used by `VisionAdmission` and `VisionSchemaInputsOf`), so the record, the
    V7 inputs and the converge agree with the sidecar's plan.
  - A dataset whose config lacks the key or holds null can now change vision keys. A change from a stored mode to
    null is a V7 change to `none` and takes the plan (counts, then bump or in place).
  - `refusalVisionUnset` and the rule for the other three keys do not change. The other two prod-defaulted keys
    (`vision_search_stages`, `vision_use_toolkit`) were never in `visionRunKeys`.
- **What moves.**
  - Go: `fork_vision_settings_test.go:435-437` ("null quantization through ext") and `:468-470` ("stored null
    quantization and tenant id, a vision-key save") invert (§3 e1, e2).
  - Sidecar, lab-owned: `test_canonical_plan.py:973` takes the three-key set, with quantization cells in that test
    (§3 e4). This is the known red of `u7_design.md` §1.
  - No golden and no digest moves for the constant (§0 Tier 3). `canonical_plan.py` needs no change.
  - Text: `docs/develop/go_lab_rebase_prompt.md:2229-2232` names `vision_quantization` in the null rule; it changes
    in the same commit as the pin.
- **Prod.** `VISION_DATASET_DEFAULTED_KEYS` (`vision_rag.py:387-393`), `_effective_vision_parser_config`
  (`task_executor.py:495-506`), design D5, vendored `test_rc357_quantization_defaulted.py`.
- **Go site.** `fork_vision_settings.go:93-97`, `:118-140`.
- **Rejected.** A Go mirror of the defaulted-key set: Go computes no effective document config; the sidecar plan
  does, from the vendored constant. Writing `"none"` on save: a write prod does not make, and it would change
  `VisionKeysChanged` for an unrelated save.

### R9. PageRank: the fork route's own step, strict, with a write-back on a detached context

- **Decision.**
  - The fork route stops calling `updateDatasetPagerankChunks`. Its step, after the commit, makes the same store
    call and treats every error as a failure, `types.ErrIndexNotFound` included.
  - To keep one implementation of the store call, the two `UpdateChunks` lines and the 30 s timeout move into
    `writeDatasetPagerankChunks` (returns the raw error). `updateDatasetPagerankChunks` keeps its signature and its
    behaviour (the raw call, then the `ErrIndexNotFound` swallow), and `UpdateDataset` does not change. PLAN says the
    helper stays unchanged; this changes its body, not its behaviour (§4 A3).
  - The transaction captures the locked row's old value (`kb.Pagerank`, `fork_routes.go:691`) in a local of the
    pass; `datasetPagerankUpdate` does not change.
  - On a failure the route writes the old value back: `UPDATE knowledgebase SET pagerank = <old> WHERE id = ?` on
    `dao.DB` under `context.WithTimeout(context.WithoutCancel(ctx), 30 s)`. A client disconnect cancels the store
    call (it runs on the request context, as today) but not the write-back, so the row always returns to the old
    value and the same request, sent again, sees `n != kb.Pagerank` and reaches the chunks (`:691`). The write is
    unconditional, as prod's.
  - The answer is `forkRefusal(CodeDataError, PageRankNotAppliedText(n, reason))` through the join (R2), so it
    carries the converge text too. The reason is the error's text.
  - **Failure state "write-back failed":** logged with `common.Error` (dataset, the value left in the row, the old
    value); the answer is `forkRefusal(CodeDataError, "Database operation failed")` through the join. The row then
    holds `n` with the chunks unchanged, and a same-value retry is skipped: the state U8 cannot repair on its own.
  - `types.ErrIndexNotFound` means the tenant's text collection `ragflow_<tenant>` does not exist
    (`engine/qdrant/docengine.go:611-616`; in fork mode the engine is `forkQdrantRouter`, whose `UpdateChunks`
    forwards to that engine or to the upstream store by the dataset's surface, `engine/fork_qdrant_router.go:175-184`;
    the surface rule was not read). So a PageRank change in a tenant that has no text collection yet now fails and
    is written back, where today it is saved and reported as success (§4 Q3).
- **Prod.** `dataset_api_service.py:1093-1113` (sol r1 F-E, sol r2 R2-1).
- **Go site.** `fork_routes.go:686-698`, `:745-749`; `update.go:594-609`.
- **Rejected.** A flag on the shared helper: the upstream route would carry a fork branch. A copy of the store call
  in the fork route: two implementations. A compare-and-set write-back: not prod's, and the retry repair needs the
  old value back in every case.

### R10. Test seam

- **Join.** The converge registers every goroutine in a package-level wait group. A test helper waits for it;
  `visionFixture` and the two B13/B20 fixtures register that wait as a cleanup before they restore `dao.DB` and the
  fakes, so no converge outlives its test. With instant fakes the route's own join already returns only after the
  converge ended, so results are deterministic without sleeps.
- **Deadline.** `forkVisionConvergeDeadline` and `forkVisionConvergeCallTimeout` are package variables, as
  `forkVisionCountDeadline` (`fork_vision_settings.go:299`). The deadline cell uses a fake reader that blocks on a
  channel the test closes after the route answered.
- **Fakes.** `visionFakes` gains `VisionQuantizationState` and `SetVisionQuantization`, scripted per collection,
  with a journal of its own (`converge`), each entry with the settings generation and the dataset's
  `vision_generation` read at that moment. The default answer is "absent", so the existing rows end CONVERGED with
  no write and their `journal` assertions do not change. `rendezvousStore` and `blockingStore` gain the two methods
  with the same default.
- **U7's spy.** "No store write before the commit" stays and gets sharper: in every row the lock journal ends with
  `unlock` before the first `converge` entry, and every `converge` entry shows the committed generations.
- **B13** keeps its name's claim for the plan and inverts for the converge: the `httptest` server answers
  `POST …/points/count`, `GET /collections/<c>` (a config, or 404) and `PATCH /collections/<c>`; §3 c9.
- **B20** inverts its last assertion; §3 c14.
- **Prod.** The injectable `read_row` and `store` of `converge_vision_quantization`; the `_World` fixtures of
  `test_rc357_route.py` and `test_rc357_converge.py`; the monkeypatched `_VISION_CONVERGE_DEADLINE_S`.
- **Go site.** `fork_vision_settings_test.go:36-110`, `:129-160` (`visionFixture`), `:755-866`;
  `fork_vision_settings_integration_test.go:202-226`.
- **Rejected.** A replaceable submit function that tests stub out: the route tests would no longer run the real
  worker. Sleeps or polling for the join: not deterministic.

### R11. The 10 s bound is on the route's wait, not on the converge

- **Decision.** Go follows prod: the converge has no deadline and no iteration cap; only the route's wait is
  bounded, 10 s from the submit (§4 A1).
- **Prod.** `_converge_response_text` waits with `asyncio.wait` and never cancels (`dataset_api_service.py:837-847`);
  the pool is long-lived so that an abandoned converge finishes the rule (`vision_quantization_converge.py:44-46`).
- **Go site.** R1 (no deadline on the detached context), R2 (the join).
- **Rejected.** PLAN D6's wording, "inside a bounded deadline of 10 s", read as a deadline on the loop: it would
  stop the converge between a write and the read that confirms it, which is the window RC-357 closes.

The converge takes no tenant lock and no row lock, as prod's (outside any lock). An index call can therefore run
while the PATCH lands; D6 records that as W4's residual, which a repeat fixes.

## 2. Sub-units

One implementer, in this order. A dependency is drawn only where a unit reads another's output.

| Unit | Job | Input → output | Failure state | Reads |
|---|---|---|---|---|
| U8-e Binding 5 | `visionRunKeys` without `vision_quantization`; the two inverted Go rows; the sidecar test's set and cells; the rebase prompt's null-rule text | config → admitted change | a remaining refusal of a null quantization fails e1/e2; the sidecar row stays red | – |
| U8-a store | `VisionQuantizationState` (new) and the one-PATCH `SetVisionQuantization` in `internal/engine/qdrant`; both in `VisionStore` | collection name (, mode) → state, or one PATCH | an error is returned as it is; nothing is retried; a name that is not per-dataset is refused before any request | – |
| U8-G golden | the generator's four helper families (R7), the regenerated `fork_settings_golden.json`, the Go functions in `internal/forksettings` (`ConvergeVisionQuantization`, the three text functions, the exported `VisionQuantization`), their runners and `portedPieces` rows, the sidecar test's fixed case-name lists | prod's functions → golden → Go functions | the control run (the unchanged generator reproduces the committed golden) differs, or a cut does not match: stop, nothing regenerated, back to the lead (§4 Q5) | – |
| U8-b worker | `fork_vision_converge.go`: the submit, the slot bound, the per-call timeouts, the handle, the wait group, the error log; `ForkProfileDAO.VisionConvergeRow` | dataset id → `ConvergeOutcome` on the handle | never fails the save: a panic or any error ends UNKNOWN on the handle and in the log | U8-a's two methods; U8-G's rule |
| U8-c route | the save record through the three pass calls; the submit at the commit; the join and the result rule at `fork_routes.go:487`; `forkVisionStore` widened; `visionFakes`; B13 and B20 inverted | committed pass → result with the D3 text | a missed deadline or a non-CONVERGED end: the committed save stands and the answer names the state (PLAN §3 row U8); a repeat converges | U8-b's handle; U8-G's texts |
| U8-d PageRank | `writeDatasetPagerankChunks` split out; the fork route's strict step, the write-back, the text and code | store error → row back at the old value, 102 text | write-back failed: logged, "Database operation failed"; the row keeps `n` (R9) | U8-G's text; U8-c's join |

- U8-e, U8-a and U8-G share no file and no output; they could be built in parallel. One implementer does them in
  order because U8-c's tests need all three.
- Between U8-a and U8-c `SetVisionQuantization` has no production caller (§0), so the tree is consistent after each
  commit.
- The register entries, the ledger checkpoint and the rebase prompt's RC-357 text for the lab are U11's (PLAN §3),
  except the null-rule lines U8-e touches.
- Review: per PLAN §6, sol and Neon on the diff, then the one astra pass that covers U7, U8 and U9 (U8-b and U8-c
  are concurrent code and a state machine).

## 3. Pins (input shapes × code paths; one pin per cell, written before the code, each mutation-checked)

Tier: U = unit (no tag), I = integration (tag `integration`, the lab `qdrant-go` by container address under the
conformance guard of `fork_vision_settings_integration_test.go:30-60`; never `localhost:6333`), S = sidecar suite in
the lab image, G = golden case on both sides (`TestGoldenCases` and the sidecar golden test).

**U8-a: reader and writer (`internal/engine/qdrant`, a real `*Client` on `httptest`)**

| # | Input shape | Expectation | Tier |
|---|---|---|---|
| a1 | both vectors on one mode, for none (no config, no `on_disk`), int8, binary | that mode | U |
| a2 | none with `on_disk` null, absent, explicit false | `none` | U |
| a3 | the two vectors on different modes | `mismatch` | U |
| a4 | an unknown config: product; a scalar that is not int8; a binary with a multi-bit `encoding` | `mismatch` | U |
| a5 | fields not compared: `always_ram` false, a `quantile`; binary with `encoding: one_bit` | the mode | U |
| a6 | `on_disk` against the mode: int8 with false; none with true; on one vector only | `mismatch` | U |
| a7 | a missing vision vector; `vectors` not a named object | `mismatch` | U |
| a8 | a collection-level config only; an explicit per-vector override over one; dense on the collection level with late missing | `unknown-collection-level`; the override's mode; `unknown-collection-level` (prod's order) | U |
| a9 | 404 | absent, no error | U |
| a10 | another status, a transport error, an undecodable body | the error, never absent | U |
| a11 | request count | one GET, no `/exists` | U |
| a12 | writer, each mode | one PATCH with the body of `vision.go:205-206`, no request before it | U |
| a13 | writer: 404; an invalid mode; a legacy or non-vision name (reader too) | the `*StatusError` after one request; an error with no request; refused with no request | U |
| a14 | lab Qdrant: create none, then PATCH int8, binary, none, each followed by the reader; an absent name | the mode each time (`on_disk` explicit false after none); absent | I |

Inverted: `storage_test.go:84-93` (three sets are three PATCHes; the writer reads nothing).

**U8-G and U8-b: the rule (golden cases, prod's `test_rc357_converge.py` as the model) and the worker**

| # | Input shape | Expectation | Tier |
|---|---|---|---|
| b1 | collection absent | CONVERGED, no write | G |
| b2 | collection equal | CONVERGED, no write | G |
| b3 | the reader fails | UNKNOWN with the reader's reason, no write | G |
| b4 | the row read fails | UNKNOWN, no store call | G |
| b5 | row gone | CONVERGED, no store call | G |
| b6 | vision off (false, null, absent) | CONVERGED, no store call | G |
| b7 | `unknown-collection-level` | UNKNOWN, no write | G |
| b8 | differing mode; `mismatch` | one write, the next pass reads equal: CONVERGED (the last call is a read) | G |
| b9 | the write does not take, row unchanged | one more write, then UNCONVERGED on the second non-new pass: two writes, three reads | G |
| b10 | a new row read between passes: the mode changed; the generation moved with the same mode | the stall count starts again | G |
| b11 | the write fails but was applied | the next pass reads; CONVERGED | G |
| b12 | a bump or a row delete before the write (the write gets a 404) | the next pass: CONVERGED | G |
| b13 | a stale overwrite between passes | repaired on the next pass; ends on the newest row | G |
| b14 | many new passes in a row | still converges; no cap | G |
| b15 | the collection name cannot be built | UNKNOWN, `unexpected error` | U |
| b16 | `VisionConvergeRow`: a row; no profile; no dataset; an undecodable config; the statement by a `DryRun` probe | tenant, generation and config from one statement; not found; not found; error; one SELECT with the join | U |
| b17 | a save commits on another connection between two passes | the second pass reads the new mode and generation | I (the lab MySQL `ragflow-go-stack-mysql-go-1`, in the harness of `fork_rename_folder_mysql_integration_test.go`; never prod's `rf-mysql-1`) |
| b18 | end state other than CONVERGED; CONVERGED | one ERROR log with dataset, mode, read, reason; none | U |
| b19 | the store panics | UNKNOWN on the handle, logged; the process lives | U |
| b20 | five submits, four blocked in the reader | the fifth runs after a slot frees; none is cancelled | U |
| b21 | the reader blocks past the call timeout; the writer does | UNKNOWN; a logged write error and another read pass | U |
| b22 | the request context is cancelled after the submit | the converge still reaches an end state | U |

**U8-c: the route (`internal/service/dataset`)**

| # | Input shape | Expectation | Tier |
|---|---|---|---|
| c1 | in-place mode change with points (vision path) | no store write before the commit (U7's spy); `unlock` before the first converge entry; one write; success | U |
| c2 | a refused save: first-pass refusal; refusal under the lock; a lost compare-and-set | no submit, no store read or write by the converge | U |
| c3 | an unchanged resend over an unconverged collection (direct path, no lock) | the converge writes; success | U |
| c4 | a save without `parser_config` on a vision dataset | the converge runs; a failure text names the locked row's mode | U |
| c5 | stored vision off; an engine without a vision store; fork mode off | no store call, no refusal | U |
| c6 | the reader fails | 102, "could not be confirmed … Save again to apply it."; the row is committed; the same request again converges | U |
| c7 | `unknown-collection-level` | 102, the text without "Save again" | U |
| c8 | the write never takes | 102, the UNCONVERGED reason in the text | U |
| c9 | the converge outlives the (shortened) deadline | 102, "not confirmed within <the wait's value> s and continues in the background" (the 10 s wording is the golden case); the tenant lock is free while the converge still blocks; the converge ends later and logs | U |
| c10 | an enable save over a collection with points and another mode | the converge writes the row's mode | U |
| c11 | a bump save | the converge reads generation + 1: absent, CONVERGED; no request names the old generation's collection | U |
| c12 | the response read fails and the converge is UNCONVERGED; CONVERGED | the failure's message, then the text, the failure's code; the failure alone | U |
| c13 | B13 inverted, real client on `httptest`: bump; in place; refused model change | counts, then GET of the new generation (404); counts, GET, PATCH, GET; counts only | U |
| c14 | B20 inverted on the lab Qdrant: in-place change with a point; the bump companion | the collection reads int8 (reader and `InspectVisionCollection`); g0 untouched and no g1 | I |

**U8-d: PageRank**

| # | Input shape | Expectation | Tier |
|---|---|---|---|
| d1 | the store call fails (a positive value; 0) | 102, the PageRank text with the value and the reason; the row's `pagerank` is the old value; the other columns of the save are kept | U |
| d2 | the same request again after d1 | the store is called again; success; the row holds `n` | U |
| d3 | `ErrIndexNotFound` on the fork route | as d1: not success | U |
| d4 | upstream `UpdateDataset`, `ErrIndexNotFound` | success, the row keeps `n`, no write-back (neon r3 F4) | U |
| d5 | upstream `UpdateDataset`, another store error | 500 and no write-back, as today | U |
| d6 | the request is cancelled during the store call | the write-back still lands; d2 then repairs | U |
| d7 | PageRank fails and the converge is UNCONVERGED; still running; CONVERGED | the PageRank text then the converge text; then the "continues" text; the PageRank text alone | U |
| d8 | the write-back fails | 102 "Database operation failed"; one ERROR log with both values | U |

**U8-e: Binding 5**

| # | Input shape | Expectation | Tier |
|---|---|---|---|
| e1 | request sets quantization to null over a stored int8 with points (`fork_vision_settings_test.go:435`, inverted) | admitted in place; the record says `none`; the converge writes `none` | U |
| e2 | stored null quantization, another vision key changes (`:468`, inverted) | admitted, step 0 | U |
| e3 | null or absent `enable_vision_rag`, `vision_sparse_mode`, `vision_adaptive_scope` (existing rows) | still refused, the message without `vision_quantization` | U |
| e4 | sidecar `effective_vision_config`: dataset without the key + document int8; dataset null; dataset `none`; empty dataset config | no key; null; `none`; the document's value. The set equals the vendored three keys (`test_canonical_plan.py:973`) | S |
| e5 | `VisionAdmission` and `VisionSchemaInputsOf` on a null and an absent quantization | `none` in the record and in the V7 inputs | U |

**U8-G controls:** the unchanged generator reproduces the committed golden before any edit; the new helper families'
case names are fixed lists in the sidecar test; a changed Go text or reason fails `TestGoldenCases`.

**Not pinned, with the reason:** prod's "a submit that raises" (22b) has no Go path (a `go` statement cannot fail);
prod's "a raising tail propagates" (24) has none either (the three post-commit exits return errors).

## 4. Amendments against PLAN, and questions for the lead

**Amendments (each needs the lead's ruling before the implementation)**

- **A1 (D6, "inside a bounded deadline of 10 s").** The converge is unbounded; the route's wait is bounded, 10 s from
  the submit (R11). Prod as built.
- **A2 (D6, not in PLAN).** Go adds a per-call timeout (10 s) to the converge's row read, state read and write (R1).
  Prod has none of its own.
- **A3 (D6, "the shared helper … stay[s] unchanged").** `updateDatasetPagerankChunks` keeps its signature and
  behaviour, but its store call moves into `writeDatasetPagerankChunks`, which the fork route calls directly (R9).
- **A4 (§3 row U8, D5).** U8 gets a golden sub-unit, U8-G: the converge rule and the D3 and PageRank texts are Go
  functions in `internal/forksettings`, pinned by new helper families of `fork_settings_golden.json` (R7).
- **A5 (§3 row U8; `u7_design.md` R8 Binding 5).** U8 narrows the lab's null rule: `vision_quantization` leaves
  `visionRunKeys`. With it go two inverted Go test rows, the sidecar test's set and the null-rule text in
  `go_lab_rebase_prompt.md` (R8).
- **A6 (D6, "answer with D3's committed-save text").** The fork route's PageRank failure moves from code 500 to 102
  (R7). The response read's failure keeps 500 and its own message (Q2).
- **A7 (§3 row U8, "RC-377 suffix").** No suffix work is in U8, per §7 C4. Stated so the row is not read literally.

**Questions**

- **Q1 (A2).** Is the per-call timeout wanted, and is 10 s the value? Without it a hung row read holds one of the
  four slots until the process ends.
- **Q2 (R7).** What does the response read's failure (`fork_routes.go:750-752`) answer after a committed save? The
  design keeps Go's 500 "database operation failed" and appends the converge text when there is one. Prod answers
  102 "Dataset updated failed". PLAN says post-commit errors carry "the committed-save text"; neither message says
  the settings were saved when the converge ended CONVERGED.
- **Q3 (R9).** The strict `ErrIndexNotFound` makes a PageRank change fail, with the write-back, for every dataset
  of a tenant whose text collection does not exist yet (no chunk ever indexed). PLAN binds the strictness; confirm
  that this consequence is wanted. Prod's answer in that state was not established (§5).
- **Q4 (R9).** The write-back is unconditional, as prod's. A save that commits another PageRank between the failed
  store call and the write-back is overwritten with the old value. Keep prod's form?
- **Q5 (A4).** Scope of U8-G: the rule and the texts (the design), or the texts only, with the rule pinned by Go
  unit tests modelled on `test_rc357_converge.py`? The first binds Go's state machine and reasons to prod's code;
  it costs a larger generator change (§5).
- **Q6 (R9).** The write-back-failed state answers "Database operation failed" and logs. The retry then does not
  repair. Accept as a recorded gap?
- **Q7 (R10).** `visionFakes` answers "absent" by default, so the existing vision rows run a converge that reads
  once and writes nothing, and their journals do not change. Accept, or should every existing row assert its
  converge journal?

## 5. Not verified

- Nothing was run: no `build.sh`, no generator, no sidecar suite, no integration test. `TestVisionStoreQdrant119`
  and the lab probe are cited from their source and README.
- **The generator.** `gen_fork_settings_golden.py` was read in outline only (`define`, `wrap`, `cut`, `helper`,
  the `_vision_change_decision` family). Whether it can drive the async `_converge_response_text` and
  `_post_commit_result`, cut the PageRank f-string out of `update_dataset`, and load `_converge` from a second
  module was not tried. U8-G's control run is the first step for that reason.
- **Prod's PageRank answer for an absent text collection.** `QdrantConnection.update` was read to `:1900` only; what
  it returns or raises when the collection does not exist is not established. The Go comment at `update.go:604-605`
  says "logs and returns False".
- **Imported collections.** No imported prod vision collection was read; the importer row of R5 is from
  `collectionCreateBody`'s code.
- **Qdrant's answer to a PATCH naming a missing vector** (R5's unrepairable `mismatch`): assumed an error or a no-op;
  both end UNCONVERGED.
- **Run-side readers of the collection's quantization.** Only the gateway's create check was read
  (`visiongateway.go:136-200`); whether another run-side check reads the collection's config between the commit and
  the PATCH was not swept.
- **The fork router's surface rule** (`forkQdrantRouter.surfaceOf`): which engine a fork dataset's PageRank call
  reaches was not read; Q3's consequence is stated for the qdrant engine.
- **The golden runner's imports.** Whether the `internal/forksettings` test package can import the qdrant package
  for the collection-name closure was not checked; the cases can use a test closure otherwise.
- **`CreateForkDataset` and the importer as writers of the mode** are taken from `u7_design.md` §0.
- **Prod's impl ledger** (`rc357_impl_ledger_20261201.md`) was not read; the design, the impl plan's S1-S6 and the
  vendored code and test names were.
- **Serena** was not run; method values were closed by a literal grep (§0).
- **Line numbers of prod's design and plan** are at the prod checkout's current state, not at a pinned commit.

## 6. Lead rulings (r1b, 2026-12-07; binding over §1-§4 where they differ)

The lead re-read R2, R5, R9 and §0 against the code, and two explorer sweeps closed §5 items
(`/tmp/claude-1000/s/606702452269/scratchpad/u8_sweep_{a,b}.md`, summarised here because the scratchpad is not durable).

### Facts closed after the draft

- **No run-side reader of live quantization (sweep A).** The Go ingest gate compares the recorded settings snapshot,
  not the live collection (`forkrun/sidecar.go:548-587`; `collectionExists` `:611-620` is `/exists` only). The
  gateway's `checkVisionCreate` (`forkindex/visiongateway.go:168-186`) sees only a create PUT, which Python does not
  send for an existing collection (vendored `qdrant_conn.py:1181-1183`). On an existing collection `create_vision_idx`
  calls `_vision_schema_matches` (`:1156-1178`), which reads neither `quantization_config` nor `on_disk`. Search takes
  rescore parameters from the request (`:715-730`). So the window between the commit and CONVERGED (and an
  UNCONVERGED end) fails no ingest, upsert or search. The converge is the only live reader that acts.
- **Prod's per-call bound is 10 s.** `QdrantClient(timeout=self.timeout)` (`qdrant_conn.py:107-115`), `self.timeout =
  int(conf.get("timeout", 10))`, default `common/settings.py:443-450`. Go's client defaults to 15 s
  (`connector.go:69-71`) unless the engine passes `qdrantConfig.Timeout` (`engine/global.go:75-76`).
- **Prod answers a PageRank change on an absent text collection as a failure** (lead, read, not run): `update`
  (`qdrant_conn.py:1870`) skips its schema checks when `index_exist` is false, then scrolls the missing collection
  (`_iter_scroll_points` has no existence guard). The error is caught and logged, and `update` returns `False`
  (`:1870-1920`). The route answers "the store refused the update" and writes back (`dataset_api_service.py:1104-1113`).
- **Creator shapes (lead, read).** The sidecar create through the gateway must equal `expectedMultivector`
  (`visiongateway.go:150-163`): no config and no `on_disk` for none; config plus `on_disk: true` for int8 and binary.
  The new reader reads those shapes as their mode.
- **Prod's three post-commit exits** (`dataset_api_service.py:1104-1132`): a PageRank failure is `(False, text)` plus
  the converge text; the row re-read missing is `(False, "Dataset updated failed")` plus the converge text; a
  raising tail propagates (the handler's `OperationalError` → 102 "Database operation failed", with no converge
  text).
- **Binding 5 reach (sweep B).** Only the two Go rows `fork_vision_settings_test.go:435-437` and `:468-470` expect
  the unset refusal on `vision_quantization`. No JSON fixture or golden holds a null `vision_quantization` or expects
  the refusal text. The Go goldens (`fork_settings_golden_test.go`, `fork_guard_golden_test.go`,
  `forksettings/golden_test.go`) and the integration golden (`fork_routes_integration_test.go:147-184`) do not flip.
  Stale prose: `go_lab_rebase_prompt.md:2230` (U8-e). The ledger line `go_migration_execution.md:2662` and the
  2026-10 audits are dated records and stay as they are.
- **Prod's impl ledger** (`rc357_impl_ledger_20261201.md`, sweep B), the items Go must match:
  - D3 names the **locked** row's mode (sol r1 R1, `:266-269`): §3 c4.
  - "Finished" is read **once** (astra A1, `:297-301`): R2 already says so; add pin c15 below.
  - The `unknown-collection-level` text says "needs an operator fix" instead of "save again" (`:98`). It comes out
    of the golden with `ConvergeFailureText`.
  - Pin 17 was built over six shapes, not four (`:126-128`): §3 e4 takes all six.
  - The R3 gap (gRPC 404) does not apply: Go's client is REST only.

### Rulings on Q1-Q7

- **Q1 (A2): taken, at 10 s, as prod's client bound.** It is prod's per-request Qdrant timeout, not a Go
  invention. A2 is reworded: Go puts prod's 10 s client bound on each store call explicitly, and the same bound on
  the row read, which prod leaves to the database driver. **Tie with the wait:** a call's timeout starts after the
  submit (a slot is taken and the row read first), so a hung first read ends after the route's deadline. The route
  answers the "continues in the background" text, and the converge later ends UNKNOWN and logs it. Pin c9 keeps a
  call timeout shorter than the shortened deadline in one case, and longer in another, so both orders are fixed.
- **Q2: 102, following prod.** `forkDatasetResponse` (`fork_routes.go:409-418`) fails only on a database error of
  `ProfileConfig`. On the update path that error answers `forkRefusal(CodeDataError, route.MessageDatabaseFailed)`
  ("Database operation failed", prod's handler text for a raising tail), with the converge text appended per PLAN D6
  ("errors after the commit answer with D3's committed-save text"). This departs from prod's raising tail, which
  carries no converge text: amendment **A9**. `CreateForkDataset`'s use of `forkDatasetResponse` (`:370`) is left
  as it is, so the change is made at the update call site (`:750-752`). Prod's "row gone" cell ("Dataset updated
  failed") has no Go path: `ProfileConfig` reads `fork == false` for a missing profile and answers success.
- **Q3: not a question; PLAN D6 binds it, and prod agrees** (fact above). The reason text: prod's `update` swallows the
  store error, so prod prints "the store refused the update". Go prints `ErrIndexNotFound`'s own text through
  `PageRankNotAppliedText(n, reason)`. The reason is outside the golden's fixed text, and the golden case pins the
  frame. This is recorded as **A10**: Go's reason is the store error's text, where prod's Qdrant path always
  says "the store refused the update".
- **Q4: compare-and-set write-back (amendment A8).** `UPDATE knowledgebase SET pagerank = <old> WHERE id = ? AND
  pagerank = <n>`. The draft's reason for rejecting it does not hold. When the compare-and-set loses, another save
  has committed a different value and made its own store call. A retry of `n` then differs from the row and reaches
  the chunks. Zero affected rows means a lost race or a deleted row, never "unchanged": old ≠ n, and the lab DSN has
  no `clientFoundRows` (`internal/dao/database.go:331`), but the value changes anyway. Zero rows is logged at WARN
  and answered like a successful write-back (the PageRank text). Interleaving that prod's unconditional form gets
  wrong: save A (old 0 → 5) commits; save B (5 → 7) commits and its store call applies 7; A's store call fails and A
  writes 0 back. The row says 0 and the chunks hold 7. Prod's form: register **RC-545** (prod open, lab: fixed
  by A8).
  - New pin **d9**: a concurrent save moves the row from `n` to `m` between A's failed store call and its write-back.
    The row keeps `m`, there is a WARN log, and A answers the PageRank text.
- **Q5 (A4): the rule and the texts, with a failure state per family.** Each of the four helper families
  (`ConvergeFailureText`, `ConvergeResponseText` and `PostCommitMessage`, `ConvergeVisionQuantization`,
  `PageRankNotAppliedText`) is its own step. When a family cannot be cut or driven, that family alone falls back,
  and the others stay in the golden. For the rule, the fallback is Go unit pins of §3 b1-b14, each citing its
  `test_rc357_converge.py` case. For a text, it is a Go constant whose test reads the vendored source line. The
  fallback is recorded in the implementation log. **Order change:** U8-G's control run, plus one case per family,
  is the first step of the implementation, before U8-e, because U8-b, U8-c and U8-d read its output.
- **Q6: accepted as a recorded gap** (prod behaves the same: its `update_by_id` raising is a raising tail). It goes
  to U11's records.
- **Q7: the "absent" default is accepted, plus one fixture-level guard.** `visionFakes`, `rendezvousStore` and
  `blockingStore` fail the test on a converge write that no row scripted (`t.Errorf` from the fake, through the
  fixture's `t`).

### Amendments A1-A7: accepted, with these riders

- **A2:** as Q1.
- **A3:** the upstream tolerance pin (§3 d4, plus d5) lands first, green on the unchanged helper, before the split.
  No such pin exists today (§0).
- **A6:** the code 102 also covers Q2's exit (A9).

### Draft corrections

- **Home of the state strings.** `internal/forksettings` exports `VisionStateMismatch = "mismatch"` and
  `VisionStateUnknownCollectionLevel = "unknown-collection-level"`, next to the rule that compares them and the
  golden that pins them. `internal/engine/qdrant` does not import `forksettings`; its reader returns the same
  literals. A qdrant-package test (`package qdrant_test`, which may import `forksettings`, with no cycle: neither
  package imports the other today) asserts equality with the exported constants. R5's "exported constants of the
  qdrant package" is replaced by this.
- **R4 wording.** `VisionConvergeRow(ctx, kbID)` takes **no** `*gorm.DB`. It uses `dao.DB.WithContext(ctx)` itself,
  so a caller cannot hand it a transaction. The signature in R4's first bullet is corrected by this line.
- **Drain reach.** The wait-group drain is registered as a cleanup by every test whose service exposes a vision
  store and reaches a committed `UpdateForkDataset`: `visionFixture` users (the stage tests included), B13 and its
  `httptest` siblings, `TestUpdateForkDatasetVisionCountsUnderOneDeadline`, and the two integration tests. The
  implementer lists them, from `codegraph callers UpdateForkDataset` crossed with a grep of `forkVisionStoreOf =`
  and `VisionStore()`, in the implementation log before writing the cleanup. A package-level `TestMain` drain is the
  backstop.
- **Post-commit time.** The write-back gets its own 5 s bound (`context.WithTimeout(context.WithoutCancel(ctx), 5 s)`),
  not 30 s. The worst case after the commit is the store call (≤ 30 s, on the request context), the write-back
  (≤ 5 s) and the join (≤ 10 s from the submit, which runs before the store call, so it adds nothing once the
  store call has taken 10 s). That is at most 35 s. Without a lifted deadline it is inside the server's 180 s
  `WriteTimeout` (`server/api/server.go:467`). With the embedding check's lifted deadline, the store call ends by
  the context deadline, because it runs on the request context. The write-back and the join's remainder then fit the
  30 s `route.WriteMargin` (`handler/fork_embedding_check.go:27-38`). Pin d6 is unchanged.

### PLAN §4 row U8 → cells

| PLAN §4 U8 bullet | Cells |
|---|---|
| equal → no PATCH | b2, a1 |
| differing → PATCH, then read | b8, c1 |
| unchanged resend over an unconverged collection → converges | c3 |
| stall → UNCONVERGED text | b9, c8 |
| deadline → committed text | c9 |
| strict reader rows | a1-a11, a14 |
| RC-377: store failure reported, same-value retry repairs | d1, d2, d6, d9 |
| absent text collection is not success | d3 |
| post-commit errors carry the committed-save text | d7, c12 (with Q2's 102) |
| upstream `UpdateDataset` tolerates `ErrIndexNotFound`, no write-back | d4, d5 |

New cell **c15**: the converge ends between two looks at "finished". The route reads it once, and the text matches
the outcome it read (prod astra A1).

### Order (replaces §2's)

U8-G control run plus one case per family → U8-d's upstream pin (d4, d5, green on today's code) → U8-e → U8-a → the
rest of U8-G → U8-b → U8-c → U8-d.

### Register

- **RC-545** (new, this session): prod's unconditional PageRank write-back can overwrite a concurrent save (Q4).

## 7. sol r1 (`u8_sol_r1_findings.md`, gpt-6.2-sol; SHIP WITH FIXES after the reviewer's own checks). Applied in r1c

The lead re-read F1, F3, F4, F5 and F6 in code (`fork_routes.go:686-700`, `codegraph callers installVisionFakes`,
`vision_name.go:28-53,118-120`, `update.go:615-631`). Binding over §1-§6 where they differ.

- **F1 (U8-d, Medium): the compare-and-set does not catch a value that goes away and comes back (A8 residual,
  recorded).** Saves A (0 → 5, store fails), B (5 → 7, applied) and C (7 → 5, applied) all overlap A's store call.
  A's write-back then finds 5 and writes 0, and C has already answered success. No column of `knowledgebase`
  changes on every commit (`settings_generation` is on the profile and moves only on vision changes), so a commit
  token would need a new column. U8 does not add one: the case needs three overlapping saves inside one failed
  30 s store call on the direct path, a resend of 5 repairs it, and it is strictly narrower than prod's
  unconditional form. A8 records it as its residual, and RC-545's fix shape names it. Pin d9 stays the two-save
  case. No pin covers the A-B-A case; it is a recorded residual, not intended behaviour.
- **F2 (U8-c, Medium): c1 and R10's spy are reworded.** R2 submits before the PageRank step and the response read,
  which still run under the tenant lock on the vision path, so a converge entry can precede `unlock`. c1 and R10
  assert instead:
  - (a) the commit is before the first `converge` entry (no store write and no converge read before the commit);
  - (b) `unlock` is before the join returns.
- **F3 (U8-c, Medium): the drain moves into the fakes.** `installVisionFakes` (callers `visionFixture`,
  `fork_routes_test.go:652` `TestUpdateForkDatasetReverifiesTheVisionReference`, and
  `fork_routes_integration_test.go:184`) registers the drain as a cleanup, and so do the real-client fixtures (B13
  and the two integration tests). A test that blocks a fake releases it in a cleanup registered after the drain,
  so it runs first (cleanups run last-in, first-out). The `TestMain` drain stays as the backstop.
- **F4 (U8-a, Low): no `ParseVisionName` check in the converge's reader and writer.** Prod sends the GET for any
  name, and `VisionName` does not check the id shape (`vision_name.go:40-53`), so a strict parse would end UNKNOWN
  where prod ends CONVERGED (404). The reader and the writer refuse only a name that `IsVisionCollection`
  (`vision_name.go:118`, the `_vision` suffix) rejects, before any request. The converge builds its name only with
  `VisionName` and a non-empty dataset id, so it never names the legacy collection. a13's "a legacy … name" becomes
  "a non-vision name". c13's `httptest` fixtures may keep non-hex ids.
- **F5 (U8-c, Low, pre-existing): the post-commit budget leaves out the syncer publish.** `publishDatasetSyncerTasks`
  (`update.go:615-631`) publishes one task at a time, each publish on its own contexts (5 s, and 10 s in
  `InitSyncerStream`, `engine/nats/syncer.go:218-232`), not tied to the request. §6's "at most 35 s" is
  therefore the budget of U8's own steps, after the publish. With many newly linked connectors and a slow NATS, the
  route can pass the lifted 30 s write margin today, without U8. Registered as RC-546 (lab C). U8 adds at most the
  5 s write-back and the remainder of the join.
- **F6 (U8-c, Low, pre-existing): §6 Q2's "row gone has no Go path" is wrong.** A dataset delete that commits between
  the update's commit and `forkDatasetResponse` removes both rows. `ProfileConfig` then reads "not a fork dataset",
  and Go answers success with the copy of the row it holds in memory; prod reads the row again and answers 102
  "Dataset updated failed" (`dataset_api_service.py:1115-1117`). This exists today, without U8, so it is registered
  as RC-547 (lab C) and not fixed in U8. U8's Q2 ruling covers only the database-error exit.
- **F7 (Low): three cells are added.**
  - **a15:** dense carries an explicit int8 config with `on_disk: false`, and late has no own config with a non-null
    collection-level config → `unknown-collection-level`. Prod checks both vectors' collection-level fallback
    before any mode (`qdrant_conn.py:1265-1280`).
  - **d10:** the write-back fails and the converge did not end CONVERGED → "Database operation failed", then the
    converge text, after the join.
  - **e6:** an absent `vision_quantization` key (stored and in the request) → admitted, read as `none`, the same as
    e1/e2's explicit null.

Remaining risk after r1: F1's A-B-A residual (recorded). F5 and F6 are pre-existing and registered. No finding
reverses a decision. Review round 1 of 2; the lead takes the design to implementation without a design r2 (the
fixes are local and checked in code), and the diff review covers them.
