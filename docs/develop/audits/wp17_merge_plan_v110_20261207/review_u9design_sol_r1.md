# U9 design r1 review (TIER regular)

Reviewer: codex gpt-6.2-sol (profile: default; Codex 0.176.0, read-only sandbox, exit 0). Every finding below was
re-checked against code by the reviewing agent; reviewer-agent additions are marked [agent].
Subject: `inputs/u9/design_u9.md` at 65dce51c32. Tree left untouched (git status unchanged; `.serena/project.yml` md5
26876eb1f0c84ef9a0595b7e492d5eee).

## Impact checked (codegraph CLI callers/impact/node; git show fc356f03d^ for restore source)

| Symbol | Callers / readers |
|---|---|
| NewPipelineExecutor | prod: `defaultRunDocumentTask` (ingestion_service.go:1557) only; rest tests (agent re-ran `codegraph callers`: 7, 6 tests) |
| loadDSLFromCanvas | installed as `loadDSLFunc` by NewPipelineExecutor; called from Execute; loader/version tests |
| LoadFromIngestionTask | `defaultRunDocumentTask` :1515, `prepareForkEnrichment`, task tests |
| IsIngestionCanvas | AgentChatCompletions, GetAgentLogs, DebugComponent, AgentbotLogs |
| IngestionPipelinePreviewEnabled | GetAgentLogs, DebugComponent, AgentbotLogs |
| runPipelinePreview | AgentChatCompletions (built-in branch and stored-canvas branch) |
| readParserBinary | ParserComponent.Invoke (binary before storage) |
| GlobalMetadataKeys / SeedIngestionGlobals | Seed reads the list; Pipeline.Run seeds inputs; PublishGlobals forwards outputs; 2 tests |
| CancelSessionRun | task cancel route -> handler -> service (activeSessions + distributed tracker) |

## Findings

### F1 — G8 / S12 / P-H1: upload extraction and empty-file refusal not inventoried
- VERDICT: GAP, Medium (Codex: DEFECT High; downgraded: G8 says "from fc356f03d^ unless said", so the body is restorable, but the call-site check is lost)
- REASON: `extractChatDebugFile` does not exist at HEAD and is not named in any G row; the `CodeDataError "dataflow debug requires an uploaded file"` refusal lived at the old call site (`fc356f03d^:internal/handler/agent.go:1319-1323`), which S12 replaces with a call into the lab function, so the refusal is not in any row.
- EVIDENCE: `git grep extractChatDebugFile HEAD -- internal/handler` empty; `fc356f03d^:internal/handler/agent.go:643-667,1318-1325`; HEAD still has `agentFiles` (agent.go:1007-1011) and `agentFileService.DownloadAgentFile` (agent.go:54), which now requires a user in ctx (`internal/service/file/file_content.go:85-89`).
- SCOPE: G8 row (name `extractChatDebugFile` and the empty-file refusal inside `labRunPipelinePreview`, before executor creation); handler lab tests (2D `files` body, downloader receives the file id, empty/unreadable upload -> CodeDataError).

### F2 — G1/S1, §3: restored tests and `collectDebugOutput` will not compile as "lab names only"
- VERDICT: GAP, Medium
- REASON: with `labPipelinePreviewResult` embedded (unexported) in `task.PipelineResult`, keyed literals `task.PipelineResult{Chunks: ..., MessageID: ...}` are illegal (promoted fields cannot be keyed; the handler package cannot name the unexported type). §3 says tests are "adapted only for the R5/R9 changes and the lab names".
- EVIDENCE: `fc356f03d^:internal/handler/agent_pipeline_debug_test.go:61` (`&task.PipelineResult{Chunks: ...}`); `fc356f03d^:internal/handler/agent_logs_test.go:517-521,545-547`; `collectDebugOutput` in `git show fc356f03d -- internal/ingestion/task/pipeline_executor.go`.
- SCOPE: §3 adaptation list; G1 (construct then assign); lab test files. S1 stays one line.

### F3 — §4 mutant claims that cannot turn red as written
- VERDICT: GAP, Medium
- REASON / EVIDENCE:
  - P-T2 "revert S3 -> red": a debug context has no `IngestionTask`, so `persistResolvedPipeline` returns at once (`pipeline_executor.go:1441-1443`) and the OSS `PrepareDocumentPreview` is a no-op (`component/stub.go:33-35`). The no-write assertions stay green after reverting S3.
  - P-H1 "route built-in to the lab -> built-in red": the stub (`handler/stub.go:126-128`) and the lab's R3 non-dataflow refusal both answer 403; status alone does not distinguish them.
  - P-H5 "drop a factory field -> red": `NewPipelineExecutor` rejects only a nil bundle (`pipeline_executor.go:275-277`); a "nil-safe check that names the fields" does not kill it.
- SCOPE: §4 fixtures/assertions: seed an `IngestionTask` with `PipelineLogID` (or a recording hook) for S3; observe which function ran for built-in; give each of the four deps a distinguishable non-nil value and assert the handoff.

### F4 — §1 "preview runs the DSL the editor just saved": inherited side effects understated
- VERDICT: GAP, Medium (Codex: DEFECT Medium; downgraded to GAP because all of it is `fc356f03d^` behaviour, verified)
- REASON: the preview runs whatever version row is latest at execution time (no version id carried; a concurrent save can intervene; `GetLatest` orders by `create_time` only). Each Run's non-autosave save also (a) consumes one of the 64 version slots and fails with `ErrCanvasVersionLimitExceeded` at the cap, after which `useRunDataflow` returns without running, and (b) writes `release=false` to the canvas row (unpublishes a published pipeline). §1 names only "a new latest version".
- EVIDENCE: `use-save-graph.ts` identical at HEAD and `fc356f03d^` (no diff); `service/agent.go:1284-1290` (release false when absent), `:1395-1418` (ForceNew when !autosave); `dao/user_canvas_version.go:453-465` (cap); same cap and logic at `fc356f03d^` (`dao/user_canvas_version.go:63`, `service/agent.go:1312,1422-1423`).
- SCOPE: §1 text and the L-text; optionally a P-T6/W-pin note. Carrying the saved version id would be a design change needing a ruling.

### F5 — W2/W4/W8/W1 web: restore is not byte restore; pins too weak
- VERDICT: GAP, Medium
- REASON:
  - The restored log sheet (W1 "at old paths") imports `PipelineResultSearchParams.AgentId/AgentTitle/CreatedBy/Document*` from `@/pages/dataflow-result/constant`, which `fc356f03d` deleted (and the matching `NavigateToDataflowResultProps` keys in `interface.ts`). W8 is written as conditional ("if ... deleted"); they are deleted, so the lab URL builder is required and W1's log sheet is an edited file, not a restore. [agent]
  - W-pin (d) can pass when the trace request is made and the shell renders even if `END.trace[0]` never reaches the renderer (`fc356f03d^:web/src/pages/dataflow-result/hooks.ts:279-304`).
  - W2 "logic of `fc356f03d^:pages/agent/index.tsx:132-239`" moved into the lab component: that range also holds the webhook test sheet state, global-param sheet state and `handleButtonRunClick`'s webhook/agent branches, which stay page-owned at HEAD. Only the pipeline subset may move. [agent + Codex]
- EVIDENCE: `git show fc356f03d -- web/src/pages/dataflow-result/constant.ts web/src/pages/dataflow-result/interface.ts`; `fc356f03d^:web/src/pages/agent/pipeline-log-sheet/index.tsx:13,64-84`; `fc356f03d^:web/src/pages/agent/index.tsx:132-239`.
- SCOPE: W1/W2/W8 rows (make W8 unconditional, list the log-sheet edits, narrow the W2 range to pipeline state); W pin (d) asserts a known parser/chunker payload rendered and the file URL; W8 pin follows the generated link.

### F6 — §6 U9-0 input and §7 page-cap integration test
- VERDICT: GAP, Medium
- REASON: U9-0 has no dependency yet needs G3 and the restored `debug_result_dsl_test.go`, which U9-T owns. `TestExecute_DebugViaEntry_HonorsPagesCap_Integration` `t.Skipf`s when `internal/deepdoc/parser/pdf/testdata/pdfs/03_multipage.pdf` is missing; that fixture is gitignored/absent (U3 recorded FIXTURE-ABSENT for it), so the integration tier can pass with the page cap never exercised.
- EVIDENCE: design §6 table; `fc356f03d^:internal/ingestion/task/debug_pages_integration_test.go:127-131`; `inputs/u3/u3_end_b4_red_skip.tsv:73`.
- SCOPE: §6 (U9-0 stages G3 first, or moves after U9-T's G3 commit); §7 (provide the fixture and require an observed PASS, not SKIP).

### F7 — §7 runtime probe sequence
- VERDICT: GAP, Low
- REASON: a raw `chat/completions` POST never saves a version, so check 5's "one new version row" needs the browser Run (or an explicit preceding PUT) and before/after counts. The failure run must use a non-empty malformed file that reaches the executor; an empty/rejected upload never writes an END log. No paid calls are needed if the parser is a local text method with vision disabled and the tokenizer runs on the empty KB (embedding skipped) — the design should name that parser setup, since fork-mode parsers can call a VLM.
- EVIDENCE: `handler/agent.go:1165-1173`; `router/agent_routes.go:49`; `component/parser.go:161`; `component/tokenizer.go:1094`.
- SCOPE: §7 text only.

### F8 — R1 evidence: `showPipelineRunButton` claim is wrong [agent]
- VERDICT: DEFECT, Low
- REASON: R1 says "The ee flag `showPipelineRunButton` ... stay[s] untouched", but HEAD has no such flag (`fc356f03d` deleted it). At `fc356f03d^` the CE stub set it `false` and the page rendered Run only for `showPipelineRunButton || !isPipeline`, i.e. the CE restore source hid the pipeline Run button. Showing it (R1) is therefore a divergence from `fc356f03d^`, justified by production (`ragflow_p1 web/src/pages/agent/index.tsx`, no flag), and must be recorded as such.
- EVIDENCE: `git grep showPipelineRunButton HEAD -- web/src` empty; `fc356f03d^:web/src/ee-stub/constants/feature-flags.ts` (`= false`); `fc356f03d^:web/src/pages/agent/index.tsx:24,105,313`.
- SCOPE: R1 text and the D7 rebase-prompt line.

### F9 — S16 / P-S1: agentbot log route cannot decode a preview timeline
- VERDICT: GAP, Low (pre-existing at `fc356f03d^`; not a U9 regression)
- REASON: `AgentbotLogs` unmarshals into `map[string]any`, but the restored sink writes a JSON array; with a real preview message id the route answers CodeServerError. A P-S1 fixture seeded with an object passes while the real read fails.
- EVIDENCE: `service/bot.go:204-209`; `fc356f03d^:internal/ingestion/task/debug_log_sink.go:276-303`; same decoder at `fc356f03d^:internal/service/bot.go`.
- SCOPE: state in P-S1 that it pins gate parity only; any decoder change needs a ruling (bug register candidate).

## Verified clean
- R2, R3 (mixed falls through to RunAgent at `fc356f03d^`; HEAD 403 preserved and recorded as deferred refusal (f)), R4, R5 (`common.Respond` writes non-nil `gin.H` data; feature-disabled arm first; note pre-sink failures carry no message_id), R6 (both stubs equal the `fc356f03d^` conditions), R8, R9 (`runlog.Key` == `DebugLogKey` format, TTL 30m both).
- R7: with `messageId` cleared the trace query is disabled (`enabled: !!queryId && !!messageId`, gcTime 0) so `isParsing` is false during the POST; the END marker is flushed before the response; the old cancel posted a preview id to a session-scoped handler. Dropping cancel is sound.
- §1: KB.ID=="" reach argument (sole prod executor caller loads the KB); `--api` initialises all four deps; HEAD `agentLogStore` matches `DebugLogStore`.
- §2 S rows are one line per site; S10 is the only extra shared-file line and the seeder reads the list.

## Verdict
APPROVE WITH CHANGES (F1-F6 before implementation; F7-F9 text fixes).
