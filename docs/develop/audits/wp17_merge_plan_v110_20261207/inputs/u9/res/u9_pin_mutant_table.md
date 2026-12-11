# U9 pin x mutant table (2026-12-11). Go: u9_go_mutants.txt (full lines); web: u9w_mutants.txt.

| Mutant | Pin | Change | Verdict | Quoted red lines |
|---|---|---|---|---|
| M1 | P-H1 | revert S12 | KILLED | `=== RUN   TestAgentChatCompletions_DataFlowReturnsChunks`<br>`=== RUN   TestAgentChatCompletions_PreviewRouteByCanvasKind`<br>`--- FAIL: TestAgentChatCompletions_DataFlowReturnsChunks (0.00s)`<br>`--- FAIL: TestAgentChatCompletions_PreviewRouteByCanvasKind (0.00s)`<br>`--- FAIL: TestAgentChatCompletions_PreviewRouteByCanvasKind/dataflow (0.00s)` |
| M2 | P-H1 | drop R3 category check | KILLED | `=== RUN   TestAgentChatCompletions_PreviewRouteByCanvasKind`<br>`--- FAIL: TestAgentChatCompletions_PreviewRouteByCanvasKind (0.00s)`<br>`--- FAIL: TestAgentChatCompletions_PreviewRouteByCanvasKind/mixed (0.00s)` |
| M3 | P-H1 | route built-in to the lab | KILLED | `=== RUN   TestAgentChatCompletions_PreviewRouteByCanvasKind`<br>`--- FAIL: TestAgentChatCompletions_PreviewRouteByCanvasKind (0.00s)`<br>`--- FAIL: TestAgentChatCompletions_PreviewRouteByCanvasKind/builtin (0.00s)` |
| M4 | P-H2 | revert S13 | KILLED | `=== RUN   TestGetAgentLogs_MergesSeparateResultPayload`<br>`=== RUN   TestGetAgentLogs_PreviewGateByCanvasKind`<br>`--- FAIL: TestGetAgentLogs_MergesSeparateResultPayload (0.01s)`<br>`--- FAIL: TestGetAgentLogs_PreviewGateByCanvasKind (0.01s)` |
| M5 | P-H2 | LabPipelinePreviewEnabled always true | KILLED | `=== RUN   TestGetAgentLogs_PreviewGateByCanvasKind`<br>`--- FAIL: TestGetAgentLogs_PreviewGateByCanvasKind (0.01s)` |
| M6 | P-H2 | revert S14 | KILLED | `=== RUN   TestGetAgentLogs_MergesSeparateResultPayload`<br>`=== RUN   TestGetAgentLogs_PreviewGateByCanvasKind`<br>`--- FAIL: TestGetAgentLogs_MergesSeparateResultPayload (0.01s)`<br>`--- FAIL: TestGetAgentLogs_PreviewGateByCanvasKind (0.01s)` |
| M7 | P-H3 | revert S15 | KILLED | `=== RUN   TestDebugComponent_PreviewGateOpen`<br>`--- FAIL: TestDebugComponent_PreviewGateOpen (0.00s)`<br>`--- FAIL: TestDebugComponent_PreviewGateOpen/dataflow (0.00s)`<br>`--- FAIL: TestDebugComponent_PreviewGateOpen/mixed (0.00s)` |
| M8 | P-S1 | revert S16 | KILLED | `=== RUN   TestAgentbotLogs_PreviewGateOpenForCanvasRows`<br>`--- FAIL: TestAgentbotLogs_PreviewGateOpenForCanvasRows (0.02s)` |
| M9 | P-S2 | delete dataflow gate :1801 | KILLED | `=== RUN   TestRunAgent_RejectsIngestionCanvases`<br>`--- FAIL: TestRunAgent_RejectsIngestionCanvases (0.02s)` |
| M10 | P-S2 | delete component gate :2067 | KILLED | `=== RUN   TestRunAgent_RejectsIngestionCanvases`<br>`--- FAIL: TestRunAgent_RejectsIngestionCanvases (0.02s)` |
| M11 | P-H4 | drop data | KILLED | `=== RUN   TestRespondWithDebugResult_ErrorCarriesMessageID`<br>`--- FAIL: TestRespondWithDebugResult_ErrorCarriesMessageID (0.00s)` |
| M12 | P-H4 | feature-disabled arm below | KILLED | `=== RUN   TestRespondWithDebugResult_ErrorCarriesMessageID`<br>`=== RUN   TestFeatureDisabledResponses_DebugParse`<br>`--- FAIL: TestRespondWithDebugResult_ErrorCarriesMessageID (0.00s)`<br>`--- FAIL: TestFeatureDisabledResponses_DebugParse (0.00s)` |
| M13 | P-H5 | swap two fields | KILLED | `=== RUN   TestLabPreviewDeps_BuildsFullBundle`<br>`--- FAIL: TestLabPreviewDeps_BuildsFullBundle (0.00s)` |
| M14 | P-H5 | drop a field | KILLED | `=== RUN   TestLabPreviewDeps_BuildsFullBundle`<br>`--- FAIL: TestLabPreviewDeps_BuildsFullBundle (0.00s)` |
| M15 | P-H6 | drop the empty check | KILLED | `=== RUN   TestAgentChatCompletions_PreviewFileExtraction`<br>`--- FAIL: TestAgentChatCompletions_PreviewFileExtraction (0.00s)`<br>`--- FAIL: TestAgentChatCompletions_PreviewFileExtraction/empty_download (0.00s)`<br>`--- FAIL: TestAgentChatCompletions_PreviewFileExtraction/no_file (0.00s)` |
| M16 | P-H6 | context without the user | KILLED | `=== RUN   TestAgentChatCompletions_PreviewFileExtraction`<br>`--- FAIL: TestAgentChatCompletions_PreviewFileExtraction (0.00s)`<br>`--- FAIL: TestAgentChatCompletions_PreviewFileExtraction/flat (0.00s)`<br>`--- FAIL: TestAgentChatCompletions_PreviewFileExtraction/2d (0.00s)` |
| M17 | P-T1 | invert isPreviewRun | KILLED | `=== RUN   TestNewPipelineExecutor_RejectsIncompleteTaskContext`<br>`=== RUN   TestPipelineExecutor_Run_MainFlowWithStubs`<br>`--- FAIL: TestNewPipelineExecutor_RejectsIncompleteTaskContext (0.00s)`<br>`--- FAIL: TestNewPipelineExecutor_RejectsIncompleteTaskContext/missing_kb_id (0.00s)`<br>`--- FAIL: TestPipelineExecutor_Run_MainFlowWithStubs (0.00s)` |
| M18 | P-T2 | revert S2 | KILLED | `=== RUN   TestNewPipelineExecutor_AcceptsDebugTaskContext`<br>`=== RUN   TestExecute_PreviewSkipsResolvedPipelinePersist`<br>`--- FAIL: TestNewPipelineExecutor_AcceptsDebugTaskContext (0.00s)`<br>`--- FAIL: TestExecute_PreviewSkipsResolvedPipelinePersist (0.00s)`<br>`--- FAIL: TestLoadDSLFromCanvas_PreviewUsesLatestVersion (0.01s)` |
| M19 | P-T2 | revert S3 | KILLED | `=== RUN   TestExecute_PreviewSkipsResolvedPipelinePersist`<br>`--- FAIL: TestExecute_PreviewSkipsResolvedPipelinePersist (0.01s)` |
| M20 | P-T2 | revert S4 | KILLED | `=== RUN   TestExecute_PreviewSkipsResolvedPipelinePersist`<br>`=== RUN   TestExecute_DebugViaEntry`<br>`--- FAIL: TestExecute_PreviewSkipsResolvedPipelinePersist (0.01s)`<br>`--- FAIL: TestExecute_DebugViaEntry (0.00s)`<br>`--- FAIL: TestExecute_DebugViaEntryPurgesRunState (0.00s)` |
| M21 | P-T3 | set binary for persist | KILLED | `=== RUN   TestLabPreparePreviewInputs`<br>`--- FAIL: TestLabPreparePreviewInputs (0.00s)` |
| M22 | P-T3 | drop the page cap | KILLED | `=== RUN   TestLabPreparePreviewInputs`<br>`--- FAIL: TestLabPreparePreviewInputs (0.00s)` |
| M23 | P-T4 | revert S7 | KILLED | `=== RUN   TestBuildLogDSL_PreviewKeepsOutputs`<br>`--- FAIL: TestBuildLogDSL_PreviewKeepsOutputs (0.00s)` |
| M24 | P-T5 | revert S5 | KILLED | `=== RUN   TestExecute_DebugViaEntryPurgesRunState`<br>`--- FAIL: TestExecute_DebugViaEntryPurgesRunState (0.00s)` |
| M25 | P-C1 | revert S8 :160 | KILLED | `=== RUN   TestFileComponent_PreviewBinaryReachesParser`<br>`--- FAIL: TestFileComponent_PreviewBinaryReachesParser (0.00s)` |
| M26 | P-C1 | revert S8 :191 | KILLED | `=== RUN   TestFileComponent_PreviewBinaryReachesParser`<br>`--- FAIL: TestFileComponent_PreviewBinaryReachesParser (0.00s)` |
| M27 | P-C2 | revert S9 :107 | KILLED | `=== RUN   TestImageUploadDecorator_DebugCapsChunks`<br>`--- FAIL: TestImageUploadDecorator_DebugCapsChunks (0.00s)` |
| M28 | P-C2 | revert S9 :141 | KILLED | `=== RUN   TestImageUploadDecorator_DebugSkipsUpload`<br>`--- FAIL: TestImageUploadDecorator_DebugSkipsUpload (0.00s)` |
| M29 | P-C2 | drop S10 | KILLED | `=== RUN   TestSeedIngestionGlobals_PicksUpDebugChunkCap`<br>`--- FAIL: TestSeedIngestionGlobals_PicksUpDebugChunkCap (0.00s)` |
| M30 | P-C3 | tokenizer stub condition (component/stub.go) | KILLED | `=== RUN   TestEmbeddingRequiresKnowledgebaseScope`<br>`=== RUN   TestTokenizerComponent_DebugSkipsEmbedding`<br>`--- FAIL: TestEmbeddingRequiresKnowledgebaseScope (0.00s)`<br>`--- FAIL: TestTokenizerComponent_DebugSkipsEmbedding (0.00s)` |
| M31 | P-C3 | wiki stub condition (wiki/stub.go) | KILLED | `=== RUN   TestKnowledgeCompiler_Wiki_DebugRunWithoutDataset`<br>`--- FAIL: TestKnowledgeCompiler_Wiki_DebugRunWithoutDataset (0.00s)` |
| M32 | P-T3 / integration page cap | revert S6 (call site) | unit tier SURVIVED; integration KILLED | `=== RUN   TestExecute_DebugViaEntry_HonorsPagesCap_Integration`<br>`--- FAIL: TestExecute_DebugViaEntry_HonorsPagesCap_Integration (0.08s)` (File: resolve doc_id "debug-run-1": record not found) |
| M33 | compile | revert S1 (embed) | BUILD-FAIL | `preview_lab.go:122:9: result.Chunks undefined` |
| M34 | compile | revert S11 (embed) | BUILD-FAIL | `agent_pipeline_preview_lab.go:63:4: h.newExecutor undefined` |
| W-M1 | W (b) | W3 back to ee import | KILLED | `✕ renders the lab pipeline preview on a pipeline canvas (20 ms)`<br>`Tests:       1 failed, 1 passed, 2 total` |
| W-M2 | W (a) | drop Tokenizer check | KILLED | `✕ warns flow.tokenizerRequired without a Tokenizer node (25 ms)`<br>`Tests:       1 failed, 3 passed, 4 total` |
| W-M3 | W (c) | saveGraph with autosave | KILLED | `✕ saves without autosave, posts the preview body, reads the failure message_id (3 ms)`<br>`Tests:       1 failed, 3 passed, 4 total` |
| W-M4 | W (c) | drop failure message_id read | KILLED | `✕ saves without autosave, posts the preview body, reads the failure message_id (4 ms)`<br>`Tests:       1 failed, 3 passed, 4 total` |
| W-M5 | W (d) | W4 returns fallback always | KILLED | `✕ renders the agent result view from the END trace output (12 ms)`<br>`Tests:       1 failed, 2 passed, 3 total` |
| W-M6 | W (e) | drop en viewResult | KILLED | `✕ en holds the four preview keys (3 ms)`<br>`Tests:       1 failed, 1 passed, 2 total` |

- P-T6 `TestLoadDSLFromCanvas_PreviewUsesLatestVersion`: declared exception, no U9 mutant (it pins the upstream loader the preview depends on, `task/pipeline_executor.go:1478-1488`).
- W (f) `debug-run-limits.test.ts`: restored verbatim; no mutant listed in design §5.
- P-C3 mutants changed a stub condition in place (`component/stub.go:44`, `wiki/stub.go:23`) and restored it byte-identically (md5 checked by gomut.py); the final stub no-diff proof is in u9v_stub_nodiff.txt.
- M9 first run SURVIVED (fixture also tripped the :2067 gate); fixture fixed, re-run KILLED (see u9_go_mutants.txt).
- S6 (`runPipelineWithDSL` call site) has no unit-tier pin: the unit Execute tests inject `WithRunPipelineFunc` and bypass it; only the integration page-cap test runs the real pipeline and kills the revert. P-T3 pins the function body.
- S1 and S11 are type embeds; reverting either fails the build (M33, M34).

## Round 2 (sol r1 F1-F5, 2026-12-11)

Cite re-check before the fixes: F1 (`preview_pages_integration_lab_test.go` read `03_multipage.pdf` and `t.Skipf`'d),
F2 (`agentbotLogsGate` returned `code != CodeForbidden`; `bot.go:193-195` answers `CodeDataError` on a load failure),
F3 (mixed case had no download count; P-H3 accepted any non-403; `agent_component.go:172-175` → `mapDSLError`
"component not found: <id>" `CodeDataError`), F4 (`use-run-dataflow.ts` set the upload on the success branch only),
F5 (the log sheet imported `pipelinePreviewResultUrl` from the W4 file, which imports `./view`): all hold.

| Mutant | Pin | Change | Verdict | Quoted red lines |
|---|---|---|---|---|
| M32 | F1b S6 unit pin | revert S6 (call site) | KILLED (unit tier) | `--- FAIL: TestRunPipelineWithDSL_PreviewInputsReachTheRun (0.00s)` |
| M35 | F3 P-H1 mixed | move the R3 check after `extractChatDebugFile` | KILLED | `--- FAIL: TestAgentChatCompletions_PreviewRouteByCanvasKind/mixed (0.00s)` |
| M2 | P-H1 (re-run) | drop R3 category check | KILLED | `--- FAIL: TestAgentChatCompletions_PreviewRouteByCanvasKind/mixed (0.00s)` |
| M7 | F3 P-H3 (re-run) | revert S15 | KILLED | `--- FAIL: TestDebugComponent_PreviewGateOpen/dataflow (0.00s)`<br>`--- FAIL: TestDebugComponent_PreviewGateOpen/mixed (0.00s)` |
| M8 | F2 P-S1 (re-run) | revert S16 | KILLED | `--- FAIL: TestAgentbotLogs_PreviewGateOpenForCanvasRows (0.02s)` |
| W-M7 | F4 W (c) | keep the success-only upload set | KILLED | `✕ saves without autosave, posts the preview body, reads the failure message_id (4 ms)` |
| W-M1..W-M6 | W (a)-(e) (re-run after F4/F5; the W (a)/(c) suite no longer mocks the URL module) | as round 1 | 6/6 KILLED | see `u9w_mutants.txt` "Round 2" |

- F1a: the integration page-cap test now reads the tracked `internal/ingestion/forkrun/testdata/thirty-pages.pdf`
  and fails if it cannot (`--- PASS: TestExecute_DebugViaEntry_HonorsPagesCap_Integration (0.79s)`, capped 102 <
  uncapped 1551). The gitignored `03_multipage.pdf` copy is no longer read.
- F1b: `task/preview_run_inputs_lab_test.go` `TestRunPipelineWithDSL_PreviewInputsReachTheRun` runs the real
  `runPipelineWithDSL` (no `WithRunPipelineFunc`) on a `NewDebugTaskContext`, with a recording component factory
  (real File component, recording Parser); it asserts `binary`/`name`/`file_type` at File, File resolving the bytes
  without a document row, the chunk cap 3 in the run globals, and `"pages":[[1,2]]` in the Parser's compiled params.
  No upstream test file or shared helper changed.
- F2: P-S1 passes only on the kvrocks panic or `CodeSuccess`.
- F3: P-H1 mixed asserts 0 `DownloadAgentFile` calls; P-H3 requires `CodeDataError` "component not found: missing".
- F4: `use-run-dataflow.ts` stores the upload before `send`; W pin (c) asserts `uploadedFileData` after a failed run.
- F5: helpers moved to `pages/dataflow-result/pipeline-preview-url-lab.ts` (imports only `@/routes`); the W4 file and
  the log sheet import from it.

## Round 3 (sol r2 finding 1: overlapping preview runs, 2026-12-11)

`use-run-dataflow.ts` gives each run a sequence number (`useRef` counter). A run returns without setting anything
when a newer run started while it awaited the save or `send`, so the upload (set at submit) and the message_id
always come from the latest run; a failed run's upload is still its own (F4).

| Mutant | Pin | Change | Verdict | Quoted red lines |
|---|---|---|---|---|
| W-M8 | W (c) overlapping runs | remove the stale-response guard after `await send` | KILLED | `✕ B resolves first, A late: message_id and upload are both B`<br>`✕ A resolves while B is in flight and B is lost: A publishes nothing` (`Expected: not "m-A"`) |
