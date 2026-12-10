# U9: Pipeline preview kept (D7) — design r2 (2026-12-10)

r2 folds sol r1 (`../../review_u9design_sol_r1.md`, APPROVE WITH CHANGES). Every finding is accepted. The lead
re-checked F1, F4, F6, F8 and F9 against the code:
- F1: G8 names `extractChatDebugFile` and the refusal of an empty upload; new pin P-H6.
- F2: promoted fields of the lab result type cannot be keyed in composite literals (G1, §3).
- F3: P-T2, P-H1 (built-in) and P-H5 get fixtures whose outcome a mutant can change.
- F4: §1 states the version cap, `release=false`, and that the preview runs the version that is latest at execution.
- F5: W1's log sheet is an edited restore, and W8 is unconditional. W2 moves only the pipeline subset, and pin (d)
  is stronger.
- F6: U9-0 runs inside U9-T after G3. The page-cap integration test must PASS, not skip.
- F7: the §7 probe is more specific.
- F8: R1 records the Run-button divergence.
- F9: P-S1 states the pre-existing decode defect (**RC-646**).

§9 dispositions:
- Q1 (R6), Q2 (R7) and Q3 (R3): the review found each "verified clean", and each ruling stands.
- Q4 (R10): the review did not answer. Lead: the split stands. Go follows the PLAN §1 rule; web deletions go back at
  their old paths, as U8 W6 did.
- Q5 (P-T6): the review did not answer. Lead: the pin stays in U9. The preview depends on the loader, and F4's facts
  rest on it.

Lead additions after r2 (advisor):
- P-H1 built-in and P-H5 now have assertions that their mutants can break (see §4).
- G9's import has no cycle: `go list -deps ./internal/ingestion/pipeline` has no `internal/service`.
- The F4 unpublish is ruled "by design, same as `fc356f03d^` and production, not registered". The release flag is
  read by `GetLatestReleased`. Its callers are `GetLastPublishTime` and `runReleasedAgent` (`service/agent.go:1212`,
  `:2219`), and pipeline parse resolution reads `GetLatest`, not the release flag. Probe step 5 reads the flag before
  and after.
- The cites behind F3, F5 and F7 were accepted without a lead read. The implementer checks each one before relying
  on it, starting with `task/pipeline_executor.go:1441-1443`, the premise of P-T2's fixture.

Base: `spike/go-qdrant-rc1` at `3943bb65f5` (Go and web unchanged since U8 `3f0e187c`). Inputs: `enum_facts.md`
(§0a-§0c supersede the rows they name), `c6_reach.md`, `../../review_u9enum_sol_r1.md`, the U8 precedent
(`../u8/design_u8.md`). Ruling: PLAN §1 D7 ("Keep" pipeline preview) and "How kept capabilities are carried": lab
code in untagged lab files, one line per seam call site, upstream `!ee` stubs (Go and `web/src/ee-stub/`)
byte-identical. Restore source: `fc356f03d^` only (production's Go debug files are another revision, C5). U9 is
Go and web; the sidecar is out of scope (§0b).

## 0. Rulings this design makes (each a reviewer question where marked Q)

| # | Question | Ruling | Evidence |
|---|---|---|---|
| R1 | F8: web entry | **Show it.** HEAD's slot `isPipeline ? <PipelinePreview /> : runButton` (`web/src/pages/agent/index.tsx:219`) is where the EE build mounts its preview. The import at `index.tsx:1` points at a lab component that owns the Run button and both sheets. The ee stubs stay untouched. **This diverges from `fc356f03d^` (r2, F8):** there, CE hid the pipeline Run button (`showPipelineRunButton = false` in the ee-stub flag, read at `fc356f03d^:web/src/pages/agent/index.tsx:24,105,313`; the flag is gone at HEAD). The lab shows the button because production does, and the D7 rebase line records the divergence | Production shows the button (`ragflow_p1 web/src/pages/agent/index.tsx:109-114`); D7's pin is "the preview runs"; without an entry the kept capability is hollow (sol r1 F8) |
| R2 | C10: the `RunAgent` gates (`service/agent.go:1801`, `:2067`) | **Keep both, pin both.** No `fc356f03d^` test runs `RunAgent` over a dataflow or ingestion fixture (the only `dataflow_canvas` fixtures in `fc356f03d^:internal/service/agent_test.go`, lines 2008-2047, belong to `TestUpdateAgentRejects*DuplicateTitle*`). No client used that path: the old web posted `chat/completions`, whose DataFlow branch answered before `RunAgent` (`fc356f03d^:internal/handler/agent.go:1318`). A working orchestrator run is "not demonstrated" | `git grep RunAgent(` over `fc356f03d^` tests, filtered for `dataflow_canvas\|"File"\|"Parser"\|"Tokenizer"\|CategoryIngestion` |
| R3 | Mixed canvas (agent category holding an ingestion component) | **Preview runs only where `fc356f03d^` ran it: category `dataflow_canvas`.** The run site at `handler/agent.go:1171` fires on `service.IsIngestionCanvas` (category or component). The lab run function receives the loaded canvas and answers `respondFeatureDisabled` for a non-`dataflow_canvas` category, the same HTTP 403 as today. The three read gates (logs, component debug, agentbot logs) open for every row canvas, which is the `fc356f03d^` state (no gate existed) | `fc356f03d^:internal/handler/agent.go:1318` (`cv.CanvasCategory == "dataflow_canvas"`); `service/agent.go:1754-1761` |
| R4 | C11: built-in pipeline preview | **Stays on the stub.** `handler/agent.go:1167` keeps `h.runPipelinePreview` (403); `GetAgentLogs` keeps refusing built-in ids; `web/src/pages/builtin-pipeline/index.tsx:1` keeps the ee import. Deferred-refusal row (e) | CE never had it (C11) |
| R5 | F7: error envelope | **Fix, like production:** on a run error the response carries `data.message_id` with `CodeServerError` (via `common.Respond(c, http.StatusOK, common.CodeServerError, gin.H{"message_id": id}, err.Error())`; HEAD has no `ResponseWithCodeData`). The `respondFeatureDisabled` arm stays first. A stated deviation from the `fc356f03d^` body | `ragflow_p1 internal/handler/agent.go:633-640`; the restored web failure branch reads `data.data.message_id` (`fc356f03d^:web/src/pages/agent/hooks/use-run-dataflow.ts:60-69`); `internal/common/response.go:56-65` |
| R6 (Q) | `embeddingEnabledForRun`, `versionedMapEnabledForRun` | **Keep both stub calls; no swap.** Each stub equals the `fc356f03d^` condition: `kbID != ""` (`component/stub.go:44` vs `fc356f03d^ tokenizer.go shouldHaveEmbedding`), and non-blank tenant and dataset (`wiki/stub.go:23` vs the inline condition `fc356f03d^ wiki.go:645`). U8 kept `additionalBuiltinTemplates` for the same reason. Consequence: the handover's line "`component/empty_scope_stub_test.go` changes with the `shouldHaveEmbedding` reroute" no longer holds; both `empty_scope_stub_test.go` files stay unchanged, and the restored debug tests run through the stubs | `git show fc356f03d -- …/tokenizer.go …/wiki/wiki.go` |
| R7 (Q) | Cancel | **Not restored.** The run is synchronous: `use-run-dataflow.ts` clears `messageId`, opens the log sheet, then awaits the POST, and sets the new `messageId` only after the server has flushed the END marker. The cancel button needs `isParsing` (an incomplete log), which a finished run never shows, and the old cancel posted the preview `message_id` to `POST /tasks/:session_id/cancel`, which looks up `activeSessions` by session id (`service/agent.go:3415-3440`). `use-cancel-dataflow.ts`, `useCancelDataflow`, `cancelDataflow` (api, service) stay deleted; the restored log sheet drops the button and its `handleCancel` prop (a stated divergence from production's byte-identical file) | `fc356f03d^:web/src/pages/agent/hooks/use-run-dataflow.ts:24-60`; `fc356f03d^:…/pipeline-log-sheet/index.tsx:99-104` |
| R8 | Dead web endpoints (C7) | **Not restored:** `web/src/services/dataflow-service.ts` (imported by nothing at `fc356f03d^`) and the five `/v1/dataflow/*` URLs (no Go route at either revision) | `git grep dataflow-service fc356f03d^ -- web/src` |
| R9 | Duplicate key helpers | `DebugLogKey`/`DebugLogTTL` are not restored: `runlog.Key`/`runlog.TTL` have the same format and value (`internal/agent/runlog/runlog.go:21-27` vs `fc356f03d^ debug_log_sink.go:34,307-309`). The lab sink uses `runlog`. `DebugResultKey` (`-result`) has no upstream twin and is restored in the lab file | as cited |
| R10 | Restore placement | Go: every `fc356f03d^` body in lab-named files (PLAN §1 rule). Web: whole files upstream deleted come back at their old paths (U8 W6 precedent, `timeline-x6-graph/`); new glue is in lab-named files. Edits to shared upstream files are limited to the one-line seam swaps in §2/§5 plus the `GlobalMetadataKeys` entry (G7); any other shared-file edit the implementer finds necessary is a stop-and-report | PLAN §1; `../u8/design_u8.md` §5 |

## 1. Hard facts (lead-verified this session)

- **Default executor factory.** `fc356f03d^:internal/handler/agent.go:112-127` built
  `task.NewPipelineExecutor(taskCtx, canvasID, docBulkSize, &ingestion.Deps{Engine: engine.Get(), DB: dao.DB,
  MQ: engine.GetMessageQueueEngine(), KV: kvrocks.Get()})`. HEAD's `NewPipelineExecutor` has the same signature
  (`task/pipeline_executor.go:263-268`) and rejects only a nil bundle (`:275-277`); `ingestion.Deps` has the same four
  fields (`internal/ingestion/deps.go:43-54`). `cmd/ragflow_server.go:592-617` initialises the doc engine, Kvrocks and
  the message queue for every server mode past the standalone commands, so `--api` has all four.
- **Which DSL a preview runs.** A debug context has an empty `PipelineVersionID`. `loadDSLFromCanvas`
  (`task/pipeline_executor.go:1478-1488`, the same at `fc356f03d^:1433`) resolves a `dataflow_canvas` through
  `dao.LoadCanvasVersionDSL` → `GetLatest` (newest version row by `create_time`, `dao/user_canvas_version.go:101,215-227`).
  The restored `use-run-dataflow.ts` calls `saveGraph()` with no `autosave` before the run; a non-autosave save mints a
  version row (`service/agent.go:1395-1418`, `ForceNew`). So the preview runs the DSL the editor just saved, and each
  preview run mints a version row. Both are `fc356f03d^` behaviour; a never-saved pipeline fails with
  `ErrPipelineVersionMissing`. The manual-save side effect (a new latest version that empty-pin dataset parses also
  resolve) is the existing Save semantics, not U9's. Pinned by P-T6 and W-pin (c).
  Three more consequences, each identical at `fc356f03d^` (r2, F4). §1 and the L-text state them, and U9 changes none:
  - the preview runs whichever version is newest **when it executes**, so a concurrent save can intervene;
  - each Run's save takes one of the `MaxCanvasVersions` slots. At the cap the save fails with
    `ErrCanvasVersionLimitExceeded` (`dao/user_canvas_version.go:453-465`). `useRunDataflow` then returns before the
    run (`saveRet.code !== 0`), showing only the save's error;
  - the save carries no `release`, so it writes `release=false` and unpublishes a published pipeline canvas
    (`service/agent.go:1284-1290`).
- **The `KB.ID == ""` preview signal, by reach.** The restored predicate is `t.KB.ID == ""`
  (`fc356f03d^:internal/ingestion/task/debug.go`). `NewPipelineExecutor`'s only production caller is
  `defaultRunDocumentTask` (`ingestion/service/ingestion_service.go:1557`, CodeGraph callers: the rest are tests). Its
  context comes from `LoadFromIngestionTask` (`:1515`), which fails unless the knowledgebase row loads
  (`task/task_context.go:131-134`) and sets `KB: *kb`. The two scheduling constructors (`NewTaskContextForScheduling`,
  `NewMemoryTaskContextForScheduling`, `task_context.go:87-105`) carry no KB but never reach the executor: the
  ingestion service replaces them at `:1515` before `:1557`. `internal/harness/graph/task` has its own `TaskContext`
  type. So `KB.ID == ""` reaches the executor only from the lab's `NewDebugTaskContext`.
- **Log store.** `fc356f03d^`'s `DebugLogStore` is `Set(ctx, key, value, ttl) bool` only
  (`debug_log_sink.go:40-41`); HEAD's `agentLogStore` (`handler/agent.go:72-74`) has the same method set, so
  `h.redisStore` satisfies it with no upstream type change. The result merge reads through `h.redisGet`.
- **Seams at HEAD** (all callers: enum §1.1, CodeGraph-confirmed by sol r1). Gate lines today:
  `handler/agent.go:1548` (`isPipeline && !service.IngestionPipelinePreviewEnabled()`),
  `handler/agent_component.go:166` (`service.IsIngestionCanvas(cv) && !service.IngestionPipelinePreviewEnabled()`),
  `service/bot.go:197` (`IsIngestionCanvas(cv) && !IngestionPipelinePreviewEnabled()`, HTTP 200 + `CodeForbidden`).
- **`fileInputs` still has `binary []byte`** (`component/file.go:173-180`); the seam calls are `file.go:160`
  (`publishPreviewFile(out, in)`) and `:191` (`if out, ok := previewFileInputs(inputs); ok`). The live consumer
  `readParserBinary` (`component/parser.go:642-660`, from `:442`) reads `inputs["binary"]` as `[]byte` or string
  (sol r1 F1).
- **Lab-owned lines** in the 93 paths sit away from every preview region (enum §3a); the only drift touching restore
  lines is `1e3eba31db` (`utility.` → `license.ErrFeatureDisabled`), which the lab code follows.

## 2. Go sites

Lab files (new, untagged). `task/` = `internal/ingestion/task/`, `component/` = `internal/ingestion/component/`.

| # | Lab file | Content (from `fc356f03d^` unless said) |
|---|---|---|
| G1 | `task/preview_lab.go` | `DebugChunkCapDefault`, `NewDebugTaskContext`, `deriveDocSuffixAndType` (`debug.go`); `(*TaskContext) isPreviewRun() bool { return t.KB.ID == "" }` (the old `IsDebug` body; the stub keeps the name `IsDebug`); `type labPipelinePreviewResult struct { Chunks []map[string]any; MessageID string }`. Go does not allow promoted fields as keys in a composite literal (r2, F2). So the restored `collectDebugOutput` and every restored test build the result first, then assign `r.Chunks` and `r.MessageID`; `labPreviewOutput` (the old `collectDebugOutput`, returning `handled=true` only when `isPreviewRun`); `labPreviewTaskID` (`"pipeline_"+Doc.ID` when `isPreviewRun`); `labPreparePreviewInputs(dsl, inputs, parserConfig)` (the old debug block of `runPipelineWithDSL`: `file`, `binary`, `name`, `file_type`, `injectDebugChunkCap`, `BuildParserPageCapOverride` with `debugPageCapPages`; returns `parserConfig` unchanged for a persist run); `labPublishPreviewResult(dsl, output)` (the `ResultSink` probe with `BuildDebugResultDSL(dsl, output, true)`); `injectDebugChunkCap`, `debugPageCapPages` |
| G2 | `task/preview_log_sink_lab.go` | `debug_log_sink.go` whole, minus `DebugLogKey`/`DebugLogTTL` (R9: `runlog.Key`/`runlog.TTL`); keeps `DebugLogStore`, `DebugLogSink` (+`OnComponentTotal`), `DebugResultKey`, `buildDebugResultPayload`, `compactDebugResultDSL`, `MergeDebugResultPayload`, `endOutputMessage`, `trimTracesToBudget`, `payloadFits` |
| G3 | `task/preview_result_dsl_lab.go` | from `debug_result_dsl.go`: `ResultSink`, `outputFormats`, `bookkeepingKeys`, `BuildDebugResultDSL(dsl, output, includeOutputs)`, `lookupComponentOutput`, `detectFormat`, `pythonTypeName`. HEAD's `buildPipelineLogDSL` stays the persisted-log builder (no swap) |
| G4 | `internal/ingestion/pipeline/parser_page_cap_lab.go` | `BuildParserPageCapOverride` (`fc356f03d^:…/parser_page_cap.go:70-109`, sol r1 F4) |
| G5 | `component/file_preview_lab.go` | `labPublishPreviewFile(out, in)`: `out["binary"] = in.binary` when non-empty (old `file.go:160-167`); `labPreviewFileInputs(inputs) (fileInputs, bool)`: the `binary` fast path (old `:198-209`) |
| G6 | `component/chunker/preview_lab.go` | `labPreviewChunks(ctx, chunks)`: truncate to `globals.DebugChunkCap(ctx)` when `> 0` (old `register.go:107-118`); `labSkipPreviewMedia(kbID, chunks) bool`: when `kbID == ""`, delete `image` and `media_ref` from every chunk and return true (old `:161-175`); false otherwise |
| G7 | `component/globals/debug_chunk_cap_lab.go` | `DebugChunkCapKey`, `DebugChunkCap(ctx)` |
| G8 | `internal/handler/agent_pipeline_preview_lab.go` | `type labPipelinePreview struct { newExecutor func(*task.TaskContext, string, int) (debugExecutor, error) }`; `debugExecutor`; `labInitPipelinePreview` (sets the default factory of §1); `WithNewExecutor` (test hook); `labRunPipelinePreview(c, user, req, cv)` (r2, F1), in this order:<br>1. the R3 category check;<br>2. `extractChatDebugFile`, restored from `fc356f03d^:internal/handler/agent.go:643-667`. It takes the first file of `req.Files` (`agentFiles.UnmarshalJSON` still accepts the 2D shape) and fetches its bytes through `fileService.DownloadAgentFile`, which needs the user in the request context (`service/file/file_content.go:85-89`);<br>3. the old call site's refusal of a missing or empty upload with `CodeDataError` (`fc356f03d^:…/agent.go:1318-1325`), moved here because S12 replaces that site;<br>4. the old `runCanvasPipelineDebug`, then `labRespondWithDebugResult` with R5; `labMergePipelinePreviewResult(ctx, canvasID, messageID, logs)` (reads `DebugResultKey` through `h.redisGet`, then `task.MergeDebugResultPayload`) |
| G9 | `internal/service/pipeline_preview_lab.go` | `LabPipelinePreviewEnabled(canvasID string) bool`: false for a built-in registry id (`pipeline.DefaultRegistry().Get`), true otherwise (R3, R4) |

Call-site swaps (one line each; stub files untouched):

| # | Site (HEAD) | Change |
|---|---|---|
| S1 | `task/pipeline_executor.go:68` | embedded `pipelinePreviewResult` → `labPipelinePreviewResult` |
| S2 | `task/pipeline_executor.go:129` | `!taskCtx.IsDebug()` → `!taskCtx.isPreviewRun()` |
| S3 | `task/pipeline_executor.go:365` | `!s.taskCtx.IsDebug()` → `!s.taskCtx.isPreviewRun()` (skips `persistResolvedPipeline` and `PrepareDocumentPreview` for a preview) |
| S4 | `:375` | `s.previewOutput(` → `s.labPreviewOutput(` |
| S5 | `:588` | `s.previewTaskID()` → `s.labPreviewTaskID()` |
| S6 | `:1591` | `s.preparePreviewInputs(` → `s.labPreparePreviewInputs(` |
| S7 | `:1629` | `s.publishPreviewResult(` → `s.labPublishPreviewResult(` |
| S8 | `component/file.go:160`, `:191` | `publishPreviewFile` → `labPublishPreviewFile`; `previewFileInputs` → `labPreviewFileInputs` |
| S9 | `chunker/register.go:107`, `:141` | `previewChunks` → `labPreviewChunks`; `skipPreviewMedia` → `labSkipPreviewMedia` |
| S10 | `globals/globals.go` `GlobalMetadataKeys` (`:61`) | add `DebugChunkCapKey` (old entry; the seeding of run inputs into `CanvasState.Globals` reads this list) |
| S11 | `handler/agent.go:79`, `:108` | embedded `pipelinePreviewHandler` → `labPipelinePreview`; `h.initPipelinePreview()` → `h.labInitPipelinePreview()` |
| S12 | `handler/agent.go:1172` | `h.runPipelinePreview(c, user, &req)` → `h.labRunPipelinePreview(c, user, &req, cv)`. `:1167` (built-in) unchanged (R4) |
| S13 | `handler/agent.go:1548` | `!service.IngestionPipelinePreviewEnabled()` → `!service.LabPipelinePreviewEnabled(canvasID)` |
| S14 | `handler/agent.go:1566` | `h.mergePipelinePreviewResult(` → `h.labMergePipelinePreviewResult(` |
| S15 | `handler/agent_component.go:166` | `!service.IngestionPipelinePreviewEnabled()` → `!service.LabPipelinePreviewEnabled(cv.ID)` |
| S16 | `service/bot.go:197` | `!IngestionPipelinePreviewEnabled()` → `!LabPipelinePreviewEnabled(agentID)` |

Kept stub calls on purpose: `NewPipelineExecutor`'s `svc.configurePreview()` (`:296`; `fc356f03d^` configured nothing
there, the handler wires the sink), `embeddingEnabledForRun`, `versionedMapEnabledForRun` (R6), `handler/agent.go:1167`
and `filterLicensedPipelines` (`pipeline.go:77`, unrelated identity). After U9 these stubs are unread:
`initPipelinePreview`, `mergePipelinePreviewResult`, `IngestionPipelinePreviewEnabled`, `pipelinePreviewResult`,
`IsDebug`, `previewOutput`, `previewTaskID`, `preparePreviewInputs`, `publishPreviewResult`, `publishPreviewFile`,
`previewFileInputs`, `previewChunks`, `skipPreviewMedia`, and the type `pipelinePreviewHandler`.

Untouched: the `RunAgent` gates (R2); `IsIngestionCanvas`/`hasIngestionComponents`; `runlog`; the comment-only files
(rows 12, 14, 16, 22, 27); `persistAgentToolInvocations` (keeps `runlog`).

**ee-build note** (for the L-text, as U7/U8): an `ee` build defines the same capability in enterprise files, and the
lab call sites read the lab functions there too. Exported lab names (`NewDebugTaskContext`, `DebugLogSink`,
`BuildDebugResultDSL`, `BuildParserPageCapOverride`, `DebugChunkCap*`, `LabPipelinePreviewEnabled`) may collide with
enterprise names; check the enterprise files on the next merge.

## 3. Tests: restored, kept, dropped

Restored into lab test files beside G1-G9 (upstream test files stay as the tag has them), each adapted only for the
R5/R9 changes and the lab names:
- handler (`agent_pipeline_preview_lab_test.go`): `TestGetAgentLogs_E2EViaMiniredis`, `_EndSignalCompletion`,
  `_MergesSeparateResultPayload`, `TestRespondWithDebugResult_Shape`, `_ErrorOmitsData` → **rewritten** as
  `_ErrorCarriesMessageID` (R5), `TestRunCanvasPipelineDebug_*` (3), `TestAgentChatCompletions_DataFlowReturnsChunks`,
  the `"debug parse"` case of `TestFeatureDisabledResponses` as its own lab test.
- C4 (ordinary agent code, restored the same way): `TestParseAgentLogs`,
  `TestPersistAgentToolInvocations_UsesAgentNodeAndExistingLogShape` (handler; key via `runlog.Key`),
  `TestWarnUnknownComponentParamsDetectsUnknownCPNFromEnvelope` (task).
- task: the 17 `TestDebugLogSink_*`/`TestPipelineExecutor_DebugRunWritesLogViaSink`/`TestBuildDebugResultPayload*`
  tests with their four helpers (`capturedStore`, `clientConsidersComplete`, `endEntry`, `loadArray`; sol r1 F3,
  F10), the 9 `debug_result_dsl_test.go` tests, `debug_test.go`'s 8, `TestExecute_DebugSkipsPipelineLog`,
  `TestExecute_DebugReturnsChunks`, `TestNewPipelineExecutor_AcceptsDebugTaskContext`,
  `TestBuildLogDSL_PreviewKeepsOutputs`; `TestExecute_DebugViaEntry_HonorsPagesCap_Integration` keeps its
  `integration` tag.
- pipeline: `TestBuildParserPageCapOverride`. globals: the three `TestDebugChunkCap*`/`TestSeedIngestionGlobals_PicksUpDebugChunkCap`
  with `withChunkCap`. chunker: `TestImageUploadDecorator_DebugSkipsUpload`, `_DebugCapsChunks`. component:
  `TestTokenizerComponent_DebugSkipsEmbedding`. knowledge_compiler: `TestKnowledgeCompiler_Wiki_DebugRunWithoutDataset`
  (its strict-scope helpers survive at HEAD).

Kept unchanged: both `empty_scope_stub_test.go` (R6), `runlog_test.go`, both `agent_draft_gate_test.go`.
Web: `debug-run-limits.test.ts` comes back with the file.

## 4. Pins and mutants (one row per cell; mutant named up front)

Route × canvas kind (agent = `agent_canvas` without ingestion components; dataflow = `dataflow_canvas`; mixed =
`agent_canvas` holding an ingestion component; built-in = a `pipeline.DefaultRegistry()` id):

| Pin | Route | agent | dataflow | mixed | built-in | Mutant → red |
|---|---|---|---|---|---|---|
| P-H1 | `POST /agents/chat/completions` | reaches the agent run path (no preview call) | `{message_id, chunks}` from a fake executor | HTTP 403 `CodeForbidden` (R3); the fake executor is not invoked | HTTP 403 (stub). Neither the fake executor nor the fake loader is invoked (r2, F3). Routing the built-in id to the lab would pass a nil canvas into the R3 check, which also answers 403 without calling either fake. So the R3 refusal wraps `license.ErrFeatureDisabled` with its own message (`respondFeatureDisabled` writes `err.Error()`, `handler/error.go:34-40`). The pin asserts the body text equals the stub's bare `license.ErrFeatureDisabled` text | revert S12 → dataflow red; drop the R3 category check → mixed red (executor invoked); route built-in to the lab → built-in red (the body carries the R3 message) |
| P-H2 | `GET /agents/:id/logs/:mid` | log array (no merge) | log array with the `-result` payload merged into END | log array (gate open) | HTTP 403 | revert S13 → dataflow and mixed red; make `LabPipelinePreviewEnabled` always true → built-in red; revert S14 → merge red |
| P-H3 | `POST /agents/:id/components/:cid/debug` | unchanged | not 403 (passes the gate to the next step) | not 403 | n/a | revert S15 → red |
| P-S1 | `GET /agentbots/:id/logs/:mid` (`AgentbotLogs`) | code 0 | not `CodeForbidden` (HTTP 200 shape, C12); pins gate parity only (F9 note below) | code 0 | n/a | revert S16 → red |
| P-S2 | `RunAgent` | passes both gates (existing tests) | `ErrFeatureDisabled` at `:1801` | `ErrFeatureDisabled` at `:2067` (an agent canvas holding a `File` component) | n/a | delete either gate → its fixture red |

| Pin | Asserts | Mutant → red |
|---|---|---|
| P-H4 (R5) | error run: body `{code: CodeServerError, data: {message_id: <non-empty>}}`; a wrapped `license.ErrFeatureDisabled` still answers 403 | drop `data` → red; move the feature-disabled arm below → red |
| P-H5 | The default factory builds its bundle through a lab function `labPreviewDeps() *ingestion.Deps`, which reads four lab-local getters (r2, F3). A handler test cannot read the executor's unexported `deps`, so the pin targets that function's return value. The test replaces the getters with four distinct sentinel values and asserts each field of the result. A source assertion checks that the factory passes `labPreviewDeps()` | drop or swap a field → red |
| P-H6 (r2, F1) | `extractChatDebugFile`: both the 2D `files: [[{...}]]` shape and the flat shape yield the first file's id and name, and the downloader gets that id with the user in the context. A request with no file, or with an empty download, answers `CodeDataError` and never invokes the executor | drop the empty check → red; pass a context without the user → red |
| P-T1 | `isPreviewRun`: `KB.ID == ""` true; a `LoadFromIngestionTask`-shaped context false | invert → red |
| P-T2 | a preview `Execute` returns chunks and writes no pipeline log and no index insert. For S3, the fixture gives the preview context an `IngestionTask` with a `PipelineLogID`, so that `persistResolvedPipeline` would write (without one it returns at once, `task/pipeline_executor.go:1441-1443`); the pin asserts no write. The OSS `PrepareDocumentPreview` is a no-op, so only the persist half can be observed (r2, F3) | revert S2 or S4 → red; revert S3 → red through the seeded `IngestionTask` |
| P-T3 | `labPreparePreviewInputs`: a preview gets `binary`, `name`, `file_type`, the chunk cap and the page cap; a persist run gets only `file` and no `binary` | set `binary` for persist → red; drop the page cap → red |
| P-T4 | `labPublishPreviewResult` hands a `ResultSink` the full DSL while the persisted log DSL stays definition-only | revert S7 → red |
| P-T5 | `purgeRunState` of a preview purges `pipeline_<docID>` | revert S5 → red |
| P-T6 | a preview context (empty `PipelineVersionID`) on a `dataflow_canvas` loads the newest version row, not `user_canvas.dsl` (SQLite fixture with a stale draft column and a newer version row) | none in U9 code (pins the loader the preview depends on; stated in the evidence) |
| P-C1 (F1) | File→Parser with in-memory bytes and no `doc_id`: `FileComponent.Invoke` emits `binary`, and `readParserBinary` returns those bytes without a storage lookup | revert either S8 line → red |
| P-C2 | chunker: cap truncates before id stamping; `kbID == ""` drops `image`/`media_ref` and uploads nothing; `kbID != ""` uploads | revert S9 lines → red; drop S10 → the globals seeding pin red |
| P-S1 note (r2, F9) | Pre-existing, not U9. `AgentbotLogs` decodes the log into a map (`service/bot.go:204-209`, the same at `fc356f03d^`), but every writer stores an array, so a real non-empty log answers `CodeServerError`. Registered as **RC-646**; P-S1 pins only the gate | — |
| P-C3 | tokenizer and wiki: the restored tests pass through the kept stubs (R6) | change a stub condition in a scratch copy → red (proves the tests bite; the stub is reverted) |

Each mutant is applied, run and reverted in the worktree; the output goes to `res/u9/`.

## 5. Web sites (ee-stub files untouched)

| # | File | Change |
|---|---|---|
| W1 | restored at old paths from `fc356f03d^` | `pages/agent/hooks/{use-run-dataflow,use-fetch-pipeline-log,use-download-output}.ts`, `pages/agent/pipeline-run-sheet/{index,uploader}.tsx`, `pages/agent/pipeline-log-sheet/{index,dataflow-timeline}.tsx`. The log sheet is an **edited** restore (r2, F5): it has no cancel button or `handleCancel` (R7). Its "View result" link uses W8's lab helper, because `PipelineResultSearchParams.AgentId`/`Document*` were deleted from `dataflow-result/constant.ts` by `fc356f03d` (`fc356f03d^` log sheet :13, :64-84); `pages/agent/utils/debug-run-limits{,.test}.ts` (the lab's `(isPipeline)` form, Go-only) |
| W2 | new `pages/agent/pipeline-preview-lab.tsx` | `LabPipelinePreview` with the ee stub's props: the Run button with `RunTooltip`/`debugRunLimitsTooltipKey`, `handleRunPipeline` (Tokenizer check, `flow.tokenizerRequired`), `useFetchPipelineLog`, `useRunDataflow`, both sheets; only the pipeline subset of `fc356f03d^:pages/agent/index.tsx:132-239,306-311,383-400` moves into it (pipeline run and log sheet state, `handleRunPipeline`, `useFetchPipelineLog`, `useRunDataflow`). The webhook and global-param sheet state, and the webhook and agent branches of `handleButtonRunClick`, stay as HEAD has them (r2, F5) |
| W3 | `pages/agent/index.tsx:1` | import `PipelinePreview` from `./pipeline-preview-lab` instead of `@/ee/pages/agent/pipeline-preview` (R1). `builtin-pipeline/index.tsx:1` unchanged (R4) |
| W4 | new `pages/dataflow-result/pipeline-preview-result-lab.tsx` | `PipelinePreviewResult({fallback})`: with `agent_id` set, the agent-run result view deleted from `fc356f03d^:pages/dataflow-result/index.tsx:34-109` (trace fetch, metadata, file URL via `api.downloadFile?id=&created_by=`), with its own search-param reader, prop type and URL hook instead of re-adding the deleted pieces of `constant.ts`, `hooks.ts`, `interface.ts` and `components/document-preview/hooks.ts` (sol r1 F5); otherwise `fallback` |
| W5 | `pages/dataflow-result/index.tsx:1` | import from the lab file |
| W6 | new `locales/pipeline-preview-lab.ts` | `PipelinePreviewTranslations` keyed by language: `flow.tokenizerRequired`, `flow.exportJson`, `flow.viewResult` (13 languages) and `flow.debugRunLimits` (az, en, ko, zh), values from the lines `fc356f03d` removed. Locale files untouched |
| W7 | `locales/config.ts:1` | import from the lab file |
| W8 | the log sheet's "View result" link | **always** a lab helper, because the old fields were deleted from `constant.ts` and `interface.ts` (r2, F5). It builds the W4 URL (`agent_id`, title, `created_by`, and the document's name, extension, size and creation time) and lives in W4's file, which also reads those params |

W pins (new `pages/agent/__tests__/pipeline-preview-lab.test.tsx` and one for W4):
- (a) `LabPipelinePreview` renders the Run button; clicking it without a Tokenizer node warns
  `flow.tokenizerRequired`; with one it opens the run sheet.
- (b) `Agent` page on a pipeline canvas renders the lab button (W3), on an agent canvas the ordinary run button.
- (c) `useRunDataflow.run` calls `saveGraph()` without `autosave` before posting, posts
  `{agent_id, query: '', 'openai-compatible': false, session_id: null, files: [file]}`, and on a failed run sets
  `messageId` from `data.data.message_id` (R5).
- (d) W4 (r2, F5):
  - with `agent_id` set, it renders the agent result view and requests the trace for `message_id`;
  - the END element's `trace[0]` output (the merged result DSL, `fc356f03d^` hooks.ts:279-304) reaches the rendered
    view: a chunk text from the fixture is on screen;
  - without `agent_id`, it renders the fallback;
  - every param survives a round trip through the W8 helper and W4's reader.
- (e) W6: the `en` bundle (after `config.ts` merge) holds the four keys; `zh` holds `flow.viewResult`.
- (f) `debug-run-limits.test.ts` as restored.

Mutants (each red): W3 back to the ee import; drop the Tokenizer check; `saveGraph({autosave})`; drop the failure
`message_id` read; W4 returning `fallback` always; drop a W6 `en` key.

## 6. Units (one implementer, worktree `/home/jo/rf/ragflow_go-u9`, branch `lab/u9-preview`)

| Unit | Job | Input | Output | Depends on | Failure state |
|---|---|---|---|---|---|
| U9-0 (inside U9-T, right after G3 lands; r2, F6) | First check: run the restored `BuildDebugResultDSL`/`detectFormat` (G3) on HEAD chunker, parser and tokenizer outputs after `551ef9272a` ("select chunk payload by data shape, drop output_format") | G3, the restored `debug_result_dsl_test.go` | `res/u9/detect_format.md`: for each output shape, the format `detectFormat` picks and whether the web result view (`dataflow-result` reading `outputs.output_format`) renders it | G3 (U9-T) | a shape yields no format or a wrong one: stop and report with the shapes; no change to `detectFormat` without a lead ruling |
| U9-C | components: G5-G7, S8-S10, P-C1..3 | §2 | commits + mutant logs | — | compile drift in a restored body: fix in the lab file only; a shared-helper change is stop-and-report |
| U9-T | task executor, sink, result DSL, page cap: G1-G4, S1-S7, P-T1..6, task/pipeline tests | §2, §3 | commits + mutant logs | U9-C (globals key) | a restored test needs a fixture edit in an upstream test file: stop and report |
| U9-H | handler and service: G8, G9, S11-S16, P-H1..5, P-S1..2, handler tests, C4 tests | §2, §3 | commits + mutant logs | U9-T (exported task API) | a C4 test fails against HEAD's ordinary code: record it as a finding (register candidate), do not change upstream code |
| U9-W | web W1-W8, W pins | §5 | commits + mutant logs | — (wire contract is §1/R5) | page state needed outside `LabPipelinePreview`, or a shared-file edit beyond W3/W5/W7: stop and report |
| U9-V | verification §7 | all | `res/u9/summary.txt` | all | as §7 |

## 7. Verification

- Go: `WT=/home/jo/rf/ragflow_go-u9 bash …/inputs/u3/wp17run.sh test <pkg>` for `internal/ingestion/task`,
  `internal/ingestion/pipeline`, `internal/ingestion/component`, `…/component/chunker`, `…/component/globals`,
  `…/component/knowledge_compiler`, `internal/handler`, `internal/service`; then the `integration` tier for
  `internal/ingestion/task` (the page-cap test). That test calls `t.Skipf` when `03_multipage.pdf` is absent, and
  the fixture is gitignored and absent from checkouts (`inputs/u3/u3_end_b4_red_skip.tsv:73`). DONE needs an observed
  PASS (r2, F6). The implementer supplies the fixture in the run's testdata (not committed if gitignored) and records
  its source and md5. A SKIP is a failure state to report, not DONE; then `test ./...`, `build --go`, `ld.lld` 20, and the help of
  `--api`, `--admin`, `--ingestor` and `--syncer` (the task and component packages link into all of them).
- Web: jest on `pages/agent`, `pages/dataflow-result`, `locales`; the full suite against the 32-line known-red list
  (`inputs/u3/web_known_red_tag_v110.txt`); `tsc` against base; lint on the changed files.
- **DONE includes the lab runtime probe** (the handler tests inject a fake executor, so the default factory and the
  `--api` parse are proven only here). After the deploy (binary and web bundle, as U8), on a throwaway
  `dataflow_canvas` File → Parser → Chunker → Tokenizer with no LLM stage (the empty KB skips embedding). The Parser
  uses a local text parser with vision off, because fork-mode parsers can call a VLM (`component/parser.go:161`).
  With that setting the probe makes no paid call (r2, F7). The steps:
  1. `chat/completions` with one small uploaded file answers code 0 with `message_id` and non-empty `chunks`;
  2. `GET /agents/:id/logs/:mid` returns the timeline ending in END with the merged result;
  3. a failure run (a non-empty, malformed file) answers `CodeServerError` with `data.message_id`, and its log ends in an
     `[ERROR]` END;
  4. control: a built-in pipeline id on `chat/completions` still answers 403;
  5. no pipeline log row, and no chunk in any qdrant-go collection, for the preview doc id. For the version rows, a
     raw `chat/completions` call never saves, so count the canvas's version rows before and after a **browser** Run
     (step 6); the count rises by one (§1; r2, F7). Read the canvas's release flag before and after on a published
     pipeline: it turns false (F4, ruled by design);
  6. browser (read-only): the pipeline canvas shows Run; the run sheet uploads; the log sheet shows the timeline; "View
     result" opens the result view;
  7. retrieval 3-dataset smoke and a log scan for `byte drift|traceback|panic`.
- **UNVERIFIED by design:** fork-mode interaction — the lab executor's fork gates sit in `processOutput`, which a
  preview returns before (S4); the probe on the fork-mode lab covers it at runtime only.

## 8. Records (same commit as the code, per decision B)

- `go_lab_rebase_prompt.md` D7 block (after Timeline, ~5044): a "D7 Pipeline preview (U9)" line: source commit,
  G1-G9, S1-S16, the kept stub calls (R6, R4), R2/R3/R5/R7/R8/R9, the test placement, W1-W8, the pins, the ee-build
  note.
- Seams list (~5249): one bullet per seam of §2, naming the lab symbol or "kept stub call".
- Deferred refusals (~5219): (e) built-in pipeline preview (R4); (f) preview and orchestrator runs of a mixed canvas
  (R2, R3).
- The F4 facts in §1 (version cap, `release=false`, latest version at execution) and the R1 Run-button divergence
  (F8).
- Register: **RC-646** (F9), written in this session's records commit.
- PLAN U9 row: status and commits. L-text for the verifier: every L-section naming a path U9 changes (cite grep at
  implementation).

## 9. Reviewer questions

- Q1 (R6): keep the two behaviour-equal stub calls rather than swap them?
- Q2 (R7): drop cancel (and diverge from production's log sheet), or restore it verbatim as a known no-op?
- Q3 (R3): narrow the run site to `dataflow_canvas` inside the lab function, or follow upstream's wider
  `IsIngestionCanvas` predicate?
- Q4 (R10): Go bodies in lab-named files but web deletions at their old paths: is the split acceptable?
- Q5 (P-T6): is the loader pin in U9's scope, given that U9 code does not change the loader?
