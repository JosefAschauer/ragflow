<!-- Written 2026-12-07 by a read-only explorer agent at prc267/go 5b079e042; saved by the lead. Lead spot-checked: single commit (fork_routes.go:524-730), PageRank after commit without write-back (:745-749), SetVisionQuantization has no production caller, visionRunKeys (fork_vision_settings.go:97). Not yet reviewed. -->

# U8 enumeration (read-only) — worktree /home/jo/rf/ragflow_go-prc267u0, HEAD 5b079e042

Method: `codegraph node|callers` from the worktree; `git grep` (excluding docs/develop/audits and vision_sidecar/vendor for Go sweeps) to confirm callers and literals; Read at HEAD. Every line anchor below was read at HEAD; plan anchors were re-anchored. No Serena. Method-value sites were checked with literal greps (`git grep` for the symbol name, not only the call form).

## 1. Committed-save exits of the fork update path

Chain: handler `internal/handler/dataset.go:595` → `DatasetService.UpdateForkDataset` `internal/service/dataset/fork_routes.go:462` → loop `:479-498` → `updateForkDatasetPass` `fork_routes.go:512` (tx `:524-731`), or `updateForkDatasetVision` `internal/service/dataset/fork_vision_settings.go:258` (calls the pass twice).

Transaction: `dao.DB.WithContext(ctx).Transaction(...)` at `fork_routes.go:524`. Any non-nil return from the closure rolls back. The only closure exit that commits is `return nil` at `fork_routes.go:730`.

Writes inside the tx: profile config via `dao.NewForkProfileDAO().UpdateConfig` at `fork_routes.go:544` (joins the tx; `internal/dao/fork_profile.go:290`; writes `fork_dataset_profile.parser_config` at `dao/fork_profile.go:316`); vision `applyInTx` at `fork_routes.go:561` = `fork_vision_settings.go:416` (BumpVisionGeneration `:422`, WriteVisionState `:439`, propagate `:442`, enrichment mark `:445`); MarkVisualGraphDue `fork_routes.go:571`; knowledgebase `Updates(updates)` `fork_routes.go:700` (includes `pagerank` at `:696` and `name`); connector links `fork_routes.go:712`; folder rename `fork_routes.go:600` (`update.go:535-592`, file row `Update("name")` at `update.go:588`).

Exits (file:line — committed? — returned):
- `fork_routes.go:464,468,472` — before the tx — nothing written — RouteError (status 200).
- `fork_routes.go:480-488` — pass result; a `*forkVisionPending` error re-runs through `updateForkDatasetVision` (`:483`); `:488` returns the pass's `data, err` (post-commit values pass through unchanged).
- `fork_routes.go:489-493` — `checks == forkEmbeddingChecks`: the pass that returned `*forkEmbeddingPending` (`:681`, inside the tx) rolled back — nothing committed — returns `forkRefusal(CodeDataError, route.MessageDatabaseFailed)`.
- `fork_routes.go:494-495` — `forkEmbeddingGuard` refusal after rollback — nothing committed.
- `fork_routes.go:528-728` — every `refuse(...)` / error return inside the closure — rollback. Includes the pending returns `:681` and `:721`. Note: connector link writes (`:712`) run before the `:721` pending return and later refusals, so they roll back with the tx.
- `fork_routes.go:732-742` — tx error mapping (`:742` `forkRefusal(CodeDataError,"Database operation failed")`) — rolled back.
- `fork_routes.go:744` — `publishDatasetSyncerTasks` AFTER COMMIT; failure is logged only (`update.go:615-630`).
- `fork_routes.go:745-749` — PageRank store write AFTER COMMIT (`updateDatasetPagerankChunks`, `update.go:594-609`). On error: `return nil, forkRefusal(CodeServerError, err.Error())` (`:747`). The committed `knowledgebase.pagerank = n` (written at `:696`) is NOT reverted: no write-back exists in the Go route or in `update.go`. Store call ctx: `WithTimeout(ctx, datasetPagerankUpdateTimeout)`, `update.go:26`, `:595`. `ErrIndexNotFound` is swallowed at `update.go:603-607`.
- `fork_routes.go:750-752` — `forkDatasetResponse` error AFTER COMMIT (and after the PageRank write): returns `nil, err`. Handler maps a non-RouteError to CodeServerError (`internal/handler/fork_settings.go:55`). `forkDatasetResponse` at `fork_routes.go:409`.
- `fork_routes.go:754-755` — success: `data["connectors"]`, `return data, nil`.
- Vision path: `updateForkDatasetVision` returns the second pass's result unchanged at `fork_vision_settings.go:294`; a `*forkEmbeddingPending` from pass 2 is converted to a refusal at `:289-293` before commit (rolled back).

Lock held at each post-commit point:
- Vision path (any change with `held != nil`, i.e. `pending` set at `fork_routes.go:559`): `forkSettingsLock(pending.tenantID).Exclusive(ctx)` at `fork_vision_settings.go:263`, `defer release()` at `:270`. Held through pass 2 (`:288`), COMMIT, PageRank (`fork_routes.go:746`), response (`:750`) and return. Released only when `updateForkDatasetVision` returns. The embedding guard (`fork_routes.go:494`) runs after release.
- Non-vision path (`held == nil`, no change): no tenant lock. The only lock is the row lock from `lockAccessibleDatasetForUpdate` (`fork_routes.go:525`; `update.go:634`), released at COMMIT. PageRank, syncer publish and response (`:744-755`) run with no tenant lock and no row lock.
- Step-0 (`!change.schema`): `planForkVision` returns `keep` at `fork_vision_settings.go:320-321` before any read (no `GetByID`, no `GetVisionSettings`, no count). The tenant lock is still taken at `:263` because the vision path is entered whenever `pending` is set. Pass 2 then runs `applyInTx` with `plan.keep` (`:435`), no bump; `state.Generation++` still runs (`:438`).
- Rename path: in-tx (`fork_routes.go:599-611`) before the `Updates` at `:700`; rolled back on refusal; no post-commit rename step in the fork route.

Context: request `ctx` throughout (`handler/dataset.go:589-595`; possibly the deadline-lifted ctx from `liftForkCheckDeadlines`, `handler/dataset.go:582-592`, `handler/fork_embedding_check.go:27`). No `context.WithoutCancel` in the fork update path (`internal/service/dataset` sweep: `crud.go:775,794,813` only; see §7). So a client disconnect before COMMIT aborts the tx, and after COMMIT the PageRank and response run on a possibly cancelled ctx (no detach). PageRank adds its own 30 s WithTimeout (`update.go:595`); the vision counts add a 10 s deadline (`fork_vision_settings.go:299,368`).

Other Go writers of a fork dataset's config / vision generation, outside this route:
- `fork_dataset_profile.parser_config` (the fork's effective dataset config): `internal/dao/fork_profile.go:316` (UpdateConfig). UpdateConfig callers: `fork_routes.go:544` and `internal/dao/migration.go:1567` (startup migration; `git grep '\.UpdateConfig('` shows only these two non-test call sites).
- `fork_document_config.parser_config`: `internal/dao/fork_profile.go:398` (document, not dataset).
- `knowledgebase.parser_config`: `internal/service/dataset/metadata.go:175` (`kbDAO.UpdateByID(..., {"parser_config": parserConfig})`, auto-metadata route, outside any tx — NOT the fork update route).
- `knowledgebase.parser_config` in migrations: `internal/dao/migration.go:748`, `internal/dao/parser_config_migration.go:134`, `internal/dao/ingestion_parser_config_migration.go:314`.
- `internal/dao/kb.go:144` `UpdateByID` (generic): the only literal `"parser_config"` map key on a knowledgebase write outside migrations is `metadata.go:175`. `internal/dao/kb.go:138-139` `Update` = `Save(kb)` (whole row): `git grep` found no non-test caller (INFERRED from the sweep; no raw-SQL writer of knowledgebase.parser_config found).
- `internal/service/document/document_dataset_update.go:1002` and `document_parse.go:263`: `parser_config` in `Updates` maps (document-scoped writes; table not confirmed from the line alone, UNVERIFIED).
- `knowledgebase.vision_generation` writers: `internal/dao/kb.go:453-464` `BumpVisionGeneration` (compare-and-set `vision_generation + 1`); sole caller `fork_vision_settings.go:422`. Other vision_generation writes are on the `task` table (`internal/dao/visual_graph_ledger.go:351`, `internal/ingestion/forkrun/enrichment.go:329`, `enrichment_hold.go:96`, `enrichment_run.go:229`). Schema: `internal/dao/vision_generation_migration.go:61`. Raw SQL with `vision_generation` not in the grep pattern: UNVERIFIED.

What a missed site would look like: a `return` after the `Transaction` at `fork_routes.go:524` returns nil that is not in `:744-755`; or a writer outside the list above that updates `fork_dataset_profile.parser_config` / `knowledgebase.parser_config` / `knowledgebase.vision_generation` by a column name the grep did not cover (e.g. `gorm.Expr`, `Select(...).Updates`, a struct `Save`).

## 2. HTTP response shape of the fork update route

Go:
- Route: `PUT /datasets/:dataset_id` → `internal/router/router.go:368` → `DatasetsHandler.UpdateDataset` `internal/handler/dataset.go:541`.
- Fork branch: `dataset.go:579-602`. Success: `common.SuccessNoMessage(c, result)` (`dataset.go:600`). Error: `writeForkRouteError(c, err)` (`dataset.go:597`).
- `writeForkRouteError` at `internal/handler/fork_settings.go:45-56`: a `*validate.RouteError` with `JSONResult` → `common.ForkJSONResult(c, Status, Code, Message, nil)` (`common/http.go:740-746`); otherwise `common.Respond(c, Status, Code, nil, Message)` (`fork_settings.go:52`). Any other error → `Respond(c, 200, CodeServerError, nil, err.Error())` (`fork_settings.go:55`).
- `forkRefusal` (`fork_routes.go:98-100`) sets `Status: 200`, no `JSONResult` → `Respond(200, code, nil, msg)`.
- `common.Respond` body: `response{Code, Message, Data any omitempty, ...}` (`common/response.go:16-22`), so a refusal serializes as `{"code": <code>, "message": "<msg>"}` with no `data` key (INFERRED from the struct tags plus nil data; the body write itself not re-read).
- Codes: `CodeDataError=102` (`common/error_code.go:29`), `CodeServerError=500` (`error_code.go:53`).
- Success: `SuccessNoMessage` (`common/http.go:725`).

Prod:
- Route: `dataset_api.py:236` `@manager.route("/datasets/<dataset_id>", methods=["PUT"])`; handler body `vision_sidecar/vendor/api/apps/restful_apis/dataset_api.py:309-325`.
- `success, result = await dataset_api_service.update_dataset(...)` (`dataset_api.py:315`). `if success: get_result(data=result)` (`:317`). `else: get_error_data_result(message=result)` (`:319`). `OperationalError` → `get_error_data_result(message="Database operation failed")` (`:322`); other exceptions → `"Internal server error"` (`:325`).
- `get_error_data_result` (`vision_sidecar/vendor/api/utils/api_utils.py:410-421`): default code `RetCode.DATA_ERROR` (=102, `vision_sidecar/vendor/common/constants.py:50`); `None` values dropped except `code`; response is `{"code": 102, "message": msg}` with no `data` key.
- So prod's `(False, text)` lands as `code 102, message text`, same envelope shape as Go's refusal. Prod's post-commit PageRank failure is `(False, "PageRank ... Retry.")` → code 102 (`dataset_api_service.py:1111-1113`); Go's is `CodeServerError` 500 (`fork_routes.go:747`). Prod's converge text append is `_post_commit_result` (`dataset_api_service.py:870-877`): success becomes `(False, text)`, failure keeps its own message first.

What a missed site would look like: a Go handler path other than `dataset.go:595` that calls `UpdateForkDataset` (interface method at `handler/dataset.go:59`; the only production caller is `dataset.go:595`; the test fake is `handler/fork_settings_test.go:76`).

## 3. Qdrant quantization surface in Go

Symbols (all in `internal/engine/qdrant/vision.go` unless stated):
- `VisionStore` interface `:13-35`; `SetVisionQuantization` in it at `:18`. Implementers: `var _ VisionStore = (*Client)(nil)` (`:37`) only. No fake implements `VisionStore` in the repo (`git grep` for `SetVisionQuantization(` finds only the `Client` method and test call sites).
- `InspectVisionCollection` `:90-150`; `quantMode` `:152-175`; `quantizationConfig` `:177-188`; `SetVisionQuantization` `:190-207`; `CountVisionPoints` `:217-246`.
- Vector struct `vectorConfig` `:75-86` (per-vector `quantization_config`, `on_disk`); the `info` decode at `:98-111` reads only `config.params.vectors`, `sparse_vectors`, `on_disk_payload`. No collection-level `config.quantization_config` is decoded.
- `Client.request` (`connector.go:76-81`) and `send` (`connector.go:84-…`): one HTTP call, no retry loop (grep found no retry in `connector.go`/`vision.go`).
- `ErrScope` `connector.go:24`; `unsupported` `connector.go:746`.

Callers after U7 (codegraph callers + `git grep`):
- `SetVisionQuantization`: NO production caller. Only `internal/engine/qdrant/storage_test.go:84,87,90` (`TestExistingVisionSchemaAndQuantization`) and `internal/engine/qdrant/conformance_integration_test.go:115` (`TestVisionStoreQdrant119`). The fork route does not call it (U7 removed the write).
- `InspectVisionCollection`: production caller `internal/engine/qdrant/connector.go:314` (`CreateVisionCollection`), plus `SetVisionQuantization` `vision.go:195`. Tests: `conformance_integration_test.go:96`, `internal/service/dataset/fork_vision_settings_integration_test.go:223`.
- `CountVisionPoints`: `internal/service/dataset/fork_vision_settings.go:376,380` (via `forkVisionStore`, `:44-46`).
- `quantMode`: `vision.go:129` only.

Route → Qdrant seam:
- `forkVisionStoreOf` `fork_vision_settings.go:52-62`: `docEngine.(interface{ VisionStore() *qdrant.Client })`, gated on `forkmode.Enabled()`. `VisionStore()` implemented at `internal/engine/fork_qdrant_router.go:413` and `internal/engine/qdrant/docengine.go:1251`.
- `forkVisionStore` (the route's interface) has ONLY `CountVisionPoints` (`fork_vision_settings.go:44-46`). It has no write or schema method, so the route cannot call `SetVisionQuantization` through its seam.
- Name builder: `qdrant.VisionName(pending.tenantID, pending.kbID, int64(kb.VisionGeneration))` at `fork_vision_settings.go:331`; legacy `qdrant.LegacyVisionName(pending.tenantID)` at `:335`. `VisionName` at `internal/engine/qdrant/vision_name.go:42-…`; `LegacyVisionName` `:57`.

Prod rules (`vision_sidecar/vendor/rag/utils/qdrant_conn.py`) vs Go:
- Prod `set_vision_quantization` `:1206-1227`: ONE `update_collection`, no pre-check, no retry, 404 propagates; diff `VectorParamsDiff(quantization_config=quant or Disabled, on_disk=mode!="none")` on both vectors.
  - Go `SetVisionQuantization` `vision.go:190-206`: quantization config map is the same shape (`"Disabled"` for none `:180`; int8/binary `:182-184`), `on_disk: mode != "none"` (`:205`), both vectors (`:206`) — SAME PATCH shape.
  - DIFFERENT: Go runs `InspectVisionCollection` first (`:195`) = exists check + full schema read; absent → `ErrScope` (`:199-200`, not a 404 propagation); equal mode → early `return nil` without a write (`:202-204`); prod always writes.
  - Retry: none in Go (`send` is one request) — SAME.
- Prod `vision_quantization_state` `:1246-1280` (converge's strict read):
  - 404-only absent (`:1259-1261`, `None` only on 404; other errors raise). Go: `CountVisionPoints` 404 → 0 (`vision.go:237-239`) — SAME for counts; Go has no state reader. `CollectionExists` (`:61-73`) uses the `/exists` endpoint, not a 404 — DIFFERENT mechanism.
  - Per-vector EFFECTIVE config with collection-level fallback → `"unknown-collection-level"` (`:1268-1273`): ABSENT in Go (no collection-level read; no such return value anywhere — `git grep 'unknown-collection-level' internal` empty).
  - `on_disk` (None read as false) must equal `mode != "none"` (`:1277`): PRESENT in Go as an error — `quantMode` `:159` (non-empty config requires on_disk) and `:154-155` (empty config + on_disk → unsupported). DIFFERENT outcome: error, not a mismatch state.
  - Both vectors agree else "mismatch" (`:1274-1280`): DIFFERENT — Go returns `unsupported("mixed vision quantization")` (`vision.go:133-134`) as an error, and `InspectVisionCollection` only compares within the loop.
  - Missing vector or non-dict vectors → "mismatch" (`:1265-1270`): DIFFERENT — Go `:116-118` and `:124-128` → `unsupported` error (no state).
  - Unknown config → "mismatch" (`:1276-1278`): DIFFERENT — Go `quantMode` `:174` `unsupported` error.
  - Mode recognition: prod `_vision_quantization_mode` `:1230-1244`: `scalar.type == int8` → int8; `binary.encoding` in (None, one_bit) → binary; other fields NOT compared (quantile, always_ram). Go `quantMode` `:162-173`: int8 requires exactly two keys with `type` and `always_ram == true`; binary requires exactly one key (`always_ram == true`) and no `encoding` key. DIFFERENT (Go stricter: `always_ram` compared, `encoding` not accepted).
  - Prod's single `get_collection` read (`:1258`) vs Go `InspectVisionCollection` = exists + `GET /collections/{c}` (two calls, `:94`, `:112`). DIFFERENT.
- Prod `_vision_quantization_config` `qdrant_conn.py:279-293` mapping (int8 scalar type INT8 always_ram=True; binary always_ram=True; none → None) matches Go `quantizationConfig` `vision.go:180-184` in content.

What a missed site would look like: a caller of `SetVisionQuantization` in a non-test file under `internal/` or `cmd/` (none now); a second fake implementing `VisionStore` (none); or the route reaching the Client through `VisionStore()` without the `forkVisionStore` interface (the route's own type-assert at `fork_vision_settings.go:56` is the only one found).

## 4. Binding 5: `vision_quantization` as a dataset-defaulted key

- Go `visionRunKeys` = `{"enable_vision_rag","vision_quantization","vision_sparse_mode","vision_adaptive_scope"}`: `internal/service/dataset/fork_vision_settings.go:97`. Only user: `refuseUnsetVisionKeys` `:131` (null/absent refusal, `:126-140`, message `refusalVisionUnset` `:90`). Its caller: `decideForkVision` `:177`.
- `unsetKey` `fork_vision_settings.go:113`.
- Go `VisionSchemaInputsOf` `internal/forksettings/vision.go:140-158`: `Quantization: visionQuantization(config)` → `forksettings/dataset.go:349-360`: `get(parserConfig,"vision_quantization","none")`; `!truthy(raw) || !ok` → `"none"` (so null/absent/non-string → `none`). Unknown string → `none` (`:360`).
- Go's "run keys" (null refusal) and V7 inputs (null→none) are both on `vision_quantization`; they do not use the same set.
- Go defaults writers: `forksettings/dataset.go:177-187` (create-time `DatasetParserConfig`), `forksettings/dataset.go:370-393` (`DatasetChunkMethodBlock`: method switch writes `GetParserConfig(method)` defaults and carries stored keys in `visionParserConfigKeys` or `methodIndependentForkKeys`), `forksettings/parser_config.go:22` (`baseParserDefaults`), `:60` (`methodDefaults`). The `visionParserConfigKeys` map is `forksettings/parser_config.go:183-212` (includes `vision_quantization` `:197`, `vision_use_toolkit`, `vision_search_stages` `:206-211`). Callers: `internal/service/dataset/fork_routes.go:765` (`DatasetParserConfigBlock`) and `:776` (`DatasetChunkMethodBlock`).
- No Go symbol named `VISION_DATASET_DEFAULTED_KEYS` / `DatasetDefaulted` / `datasetDefault` exists (`git grep` in `internal`, `cmd`).
- Prod set: `vision_sidecar/vendor/rag/utils/vision_rag.py:393` `VISION_DATASET_DEFAULTED_KEYS = frozenset({"vision_search_stages", "vision_use_toolkit", "vision_quantization"})`. Users:
  - `vision_sidecar/vendor/rag/svr/task_executor.py:118` (import), `:499` (`elif kb_parser_config and key in VISION_DATASET_DEFAULTED_KEYS:` pop the document's value so the dataset's None/missing is mirrored; RC-269 comment `:500-505`).
  - Non-vendor: `vision_sidecar/canonical_plan.py:326` (docstring), `:362` (`vision_rag.VISION_DATASET_DEFAULTED_KEYS` passed into the plan).
  - Tests: `vision_sidecar/test_canonical_plan.py:966,973` (`assertEqual(..., {"vision_search_stages","vision_use_toolkit"})`), `:992-1020`. Note: test asserts a two-key set at `:973`, the vendor constant has three (`vision_quantization` added). INFERRED: the test at `:973` is a stale or separate expectation (not verified against the test's own definition; not run).
  - `vision_sidecar/test_canonical_plan.py` `test_canonical_plan` reference: the module is imported by `vision_sidecar/test_canonical_admit.py:15` and the harness `vision_sidecar/harness/gen_extras_verdict.py:28`.
- Key lists in goldens/digests (non-vendor): `vision_sidecar/testdata/fork_settings_golden.json`, `vision_sidecar/testdata/plan_enrichment_golden.json`, `vision_sidecar/testdata/fork_settings_corpus.json`; `vision_sidecar/canonical_index.py`, `canonical_plan.py`, `CANONICAL.md`; Go: `internal/forksettings/golden_test.go:61` (`_vision_schema_inputs` digest `bfedc43c…`), `:90` (`vision_quantization` digest `680dba78…`, method `visionQuantization, pyvalue.Lower`); `internal/service/dataset/testdata/fork_settings_update_{book,vision}.json`. Whether any digest is computed over the DEFAULTED key list itself: UNVERIFIED (not opened; the sweep found no digest referencing `VISION_DATASET_DEFAULTED_KEYS` by name).

Difference to record for the design: Go's run-key set (`visionRunKeys`, 4 keys incl. `enable_vision_rag`, `vision_sparse_mode`, `vision_adaptive_scope`) differs from prod's defaulted set (3 keys: `vision_search_stages`, `vision_use_toolkit`, `vision_quantization`). Go has no defaulted-key mechanism for the three non-quantization keys in this route.

What a missed site would look like: a parser_config writer outside the listed files that defaults `vision_quantization` on create or method switch (for example a document-level writer in `internal/service/document/*`, which the grep for `defaults` did not cover in full; UNVERIFIED for document-level defaults).

## 5. PageRank

- `updateDatasetPagerankChunks` `internal/service/dataset/update.go:594-609`: `WithTimeout(ctx, 30 s)`; `update.value > 0` → `docEngine.UpdateChunks({kb_id}, {PAGERANK_FLD: value}, index, datasetID)`; else `UpdateChunks({exists: PAGERANK_FLD}, {remove: PAGERANK_FLD}, …)`; `ErrIndexNotFound` → `return nil` (`:603-607`). `datasetPagerankUpdateTimeout = 30 * time.Second` at `update.go:26`.
- Callers (codegraph + `git grep 'updateDatasetPagerankChunks'`): `internal/service/dataset/update.go:519` (upstream `UpdateDataset`, post-commit at `:516-522`), `internal/service/dataset/fork_routes.go:746` (fork route, post-commit). No other call sites.
- Upstream detection: `update.go:354` `if pagerankRequested && requestedPagerank != lockedKB.Pagerank` → `pagerankUpdate` at `:359`, `updates["pagerank"]` at `:364`.
- Upstream failure: `update.go:519-521` returns `CodeServerError` with the error; no write-back.
- Fork detection: `fork_routes.go:686-697` `if n != kb.Pagerank` where `kb` is the row read at `fork_routes.go:525` inside the same tx, BEFORE the write at `:696`/`:700`. After a committed write whose store call failed, the row holds `n`. A retry of the same request therefore reads `kb.Pagerank == n`, `pagerank` stays nil (`:686-697` not entered), and `updateDatasetPagerankChunks` is not called. This is the "retry skip" (derived from the code; the outcome is INFERRED from that logic, not observed).
- `kb.Pagerank` write-back: none in Go (`git grep` for `"pagerank"` writes: only `update.go:364` and `fork_routes.go:696`). Prod has one: `dataset_api_service.py:1110` `KnowledgebaseService.update_by_id(kb.id, {"pagerank": kb.pagerank})` after a store failure (sol r2 R2-1 comment `:1108-1109`).
- `ErrIndexNotFound` tolerance pins: `internal/service/dataset/update_test.go:1640-1667` covers the changed/unchanged pagerank request, the DOC_ENGINE refusal (`fakeChatDocEngine.SupportsPageRank()` false, `fake_doc_engine_test.go:81`); `fork_embedding_guard_test.go:251-265` pins the pagerank refusal after the guard. No test found that asserts `ErrIndexNotFound` → nil in the service package by name (the `ErrIndexNotFound` hits in `internal/engine/qdrant/docengine_test.go:449-450` are engine-level). UNVERIFIED for upstream integration tests outside `internal/service/dataset`.

What a missed site would look like: a third caller of `updateDatasetPagerankChunks` (none found) or a PageRank store write done inside the tx (none found; the store call is post-commit in both routes).

## 6. Tests U8 inverts or extends (`internal/service/dataset`)

Build tags: `fork_vision_settings_test.go`, `fork_vision_stage_test.go`, `fork_embedding_guard_test.go`, `fork_rename_folder_test.go` have NO build tag (unit tier). `fork_vision_settings_integration_test.go` line 1 is `//go:build integration`.

- B13 = `TestUpdateForkDatasetVisionSendsOnlyCounts`: `internal/service/dataset/fork_vision_settings_test.go:760-…` (comment `:755-759`: "pins B13 … only POST …/points/count"); no tag; real `*qdrant.Client` via `forkVisionStoreOf` on `httptest.NewServer` (`:774`); asserts `POST /collections/<current>/points/count {"exact":true}` and the legacy filter count (`:823-824`). Inverts: U8 adds a quantization PATCH on the post-commit path, so the "never a write" claim in this test (bump, in-place and refused-model-change sub-cases, per the comment at `:755-759`) is expected to change for the in-place case (INFERRED from the design).
- B20 = `TestIntegrationForkVisionInPlaceOnQdrant`: `internal/service/dataset/fork_vision_settings_integration_test.go:202-226`, tag `integration` (line 1); comment `:197-201` says "(U8 applies it)"; the final assertion `:223-225` asserts `schema.Quantization != "none"` is a failure, i.e. the collection config must stay `none` after an in-place change. U8 inverts this assertion.
- B20 bump companion: `TestIntegrationForkVisionBumpOnQdrant` `fork_vision_settings_integration_test.go:180-195` (tag `integration`); asserts g0 kept, no g1, generation 1, record nil. U8 is expected not to change it (INFERRED from the comment at `:176-179`).
- "quantization in place" row: `fork_vision_settings_test.go:315` (`"quantization with points": {…, outcome: inPlace}`) inside `TestUpdateForkDatasetVisionDecision` (`:255-396`, no tag); similar rows `:293` ("quantization" → bump), `:303` ("quantization over legacy points" → bump), `:283-284` ("inert: vision off, quantization" → keep, step-0 journal). `TestUpdateForkDatasetVisionStoreSteps` does NOT exist at HEAD (grep empty).
- Fakes implementing the vision store interface: `visionFakes` `internal/service/dataset/fork_vision_settings_test.go:42` (struct) with `CountVisionPoints` `:79`, `generation()` `:64`, `note()` `:72`; `fakeSettingsSlots(fakes)` `:169`. The route's store interface `forkVisionStore` (`fork_vision_settings.go:44-46`) has only `CountVisionPoints`, so visionFakes implements it fully. `forkmode_off_test.go:203-207` uses `forkVisionStoreOf`. No fake implements `qdrant.VisionStore` (the full interface, `vision.go:13-35`) in `internal/service/dataset`.
- Other tests in the vision files: `TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect` `:397`; `TestUpdateForkDatasetVisionRefusesWithoutAVisionStore` `:577`; `TestUpdateForkDatasetVisionReplansUnderTheLock` `:598`; `TestUpdateForkDatasetVisionBumpRollsBackWithTheSave` `:659`; `TestUpdateForkDatasetVisionCountsUnderOneDeadline` `:720`; `TestUpdateForkDatasetWithoutVisionChangeTakesNoLock` `:869`; `TestUpdateForkDatasetVisionPropagatesToUnparsedDocuments` `:891`; `TestUpdateForkDatasetVisionPropagationFailureRefuses` `:946`. Integration: `TestIntegrationForkVisionBumpOnQdrant` `:180`, `TestIntegrationForkVisionInPlaceOnQdrant` `:202`.
- Engine-level pins for the Go quantization surface (no service tag): `internal/engine/qdrant/storage_test.go:74-90` (`TestExistingVisionSchemaAndQuantization`, real calls to SetVisionQuantization; line 81 expects `ErrUnsupported` on a dim change, `:84-90` the binary/none PATCH round trip); `internal/engine/qdrant/conformance_integration_test.go:75-115` (`TestVisionStoreQdrant119`, integration tag — tag not re-read; UNVERIFIED tag).
- `internal/engine/qdrant/connector_test.go:104` and `internal/engine/qdrant/vision_count_integration_test.go:85` create int8 collections (no quantization change).

What a missed site would look like: a pin that asserts "no write" in another package; `internal/ingestion/forkrun/vision_lifecycle_*_test.go` was NOT swept for this (UNVERIFIED).

## 7. Concurrency / infra seams

Post-commit and goroutine patterns in `internal/service/dataset` (non-test):
- `crud.go:756` `dropVisionCollectionsAfterDelete` (`crud.go:767-781`): synchronous (no goroutine) post-delete drop; `context.WithTimeout(context.WithoutCancel(ctx), 5*time.Minute)` at `crud.go:775`; failures logged/returned as messages. Caller: `crud.go:756` only (`git grep`).
- `crud.go:761` `dropUpstreamStoreAfterDelete` (`crud.go:784-797`): `WithoutCancel` + 5 min at `:794`; log only. Caller: `crud.go:761`.
- `crud.go:813` `wipeVisualGraphAfterDelete` (`crud.go:803-…`): `ctx = context.WithoutCancel(ctx)` at `:813` (no timeout in that line; body not re-read).
- `crud.go:633` comment references `dropUpstreamStoreAfterDelete` (the delete ordering).
- `fork_vision_settings.go:375` and `:379`: two goroutines inside `countForkVisionPoints` (`:367-404`), each sending into a buffered channel of capacity 1 (`:374`), bounded by the `counting` context (`:368`, `forkVisionCountDeadline` 10 s). The `select` at `:384-397` returns on the first failure or `counting.Done()`; a count past the deadline is abandoned (goroutine ends when the store returns, its send does not block because of the buffer).
- `update.go:594-596` `WithTimeout(ctx, 30 s)` for the PageRank store call (post-commit, request ctx, not detached).
- No `WithoutCancel` in the fork update path (`fork_routes.go`, `fork_vision_settings.go`, `update.go`). `git grep 'WithoutCancel' -- internal/service/dataset` gives only `crud.go:775,794,813`.
- Bounded waits: `countForkVisionPoints` uses `context.WithTimeout` + `select` (not `time.After`); `forkVisionCountDeadline` `:299`. `time.After` / `time.AfterFunc` in `internal/service/*.go` are in other files (`chat_fork_stream.go:80`, others) — not in `internal/service/dataset`.
- Prod analogue for the post-commit wait: `dataset_api_service.py:792-793` `_VISION_CONVERGE_DEADLINE_S = 10.0`, `_converge_response_text` at `:837-867` (`asyncio.wait` with timeout, never cancels the converge step, `:840`), submission from the writer thread via `_save_then_submit_converge` at `:808-827`.

What a missed site would look like: a goroutine or `WithoutCancel` added to the update path in a file other than the three named (none found by the sweep).

## What I could not verify (UNVERIFIED / INFERRED)
- Raw SQL writers of `knowledgebase.parser_config` / `vision_generation` outside the grep patterns (INFERRED none).
- Whether any golden digest in §4 is computed over the defaulted key list (not opened).
- The integration tag of `conformance_integration_test.go` (`TestVisionStoreQdrant119`) — not re-read.
- The body of `common.Respond` beyond the struct (INFERRED `{code,message}` for nil data).
- Whether `test_canonical_plan.py:973` (two-key set assertion) currently passes against the vendored constant (three keys); not run (read-only).
- No `build.sh` or `go test` run (read-only enumeration).
