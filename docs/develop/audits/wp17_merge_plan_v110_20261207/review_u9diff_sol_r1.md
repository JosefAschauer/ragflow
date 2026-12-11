# U9 diff review r1 (sol): `git diff 1f9da99bb4 bdedc1053d`

Reviewer: codex gpt-6.2-sol (profile: default), Codex CLI 0.176.0, `-s read-only`, exit 0. Every finding below was re-checked
against the code by the verifier (Claude). Lines marked *verifier-added* are not from Codex.

## Impact checked

Verifier-run (`codegraph callers`, worktree /home/jo/rf/ragflow_go-u9, 2026-12-11):
- `isPreviewRun` (newly live guard; base stub `IsDebug` was constant false): readers `validateTaskContext` (pipeline_executor.go:129), `Execute` (:365), `labPreviewOutput`, `labPreviewTaskID`, `labPreparePreviewInputs` (preview_lab.go:110/129/144). Writers of `TaskContext.KB`: `NewDebugTaskContext` (KB.ID "" by construction) and `LoadFromIngestionTask` (task_context.go:122; KB from `KnowledgebaseDAO.GetByID`, nil KB is an error). `NewPipelineExecutor` production callers: `defaultRunDocumentTask` (ingestion_service.go:1557, ctx from LoadFromIngestionTask at :1515) and `labInitPipelinePreview` (handler). No ingestion path can reach `isPreviewRun()==true`.
- `NewPipelineExecutor`: 2 production callers (above), rest tests.
- `BuildDebugResultDSL`: production caller only `labPublishPreviewResult` (via `buildLogDSL` S7); rest tests.
- `labPreviewDeps`: `labInitPipelinePreview` + pin `TestLabPreviewDeps_BuildsFullBundle`.
- `LabPipelinePreviewEnabled`: `GetAgentLogs` (agent.go:1548), `DebugComponent` (agent_component.go:166), `AgentbotLogs` (bot.go:197) + pin.
- `NewDebugLogSink`, `NewDebugTaskContext`: production caller only `runCanvasPipelineDebug`; rest tests.
- `labRunPipelinePreview`: `AgentChatCompletions` (agent.go:1172) only.
- `respondFeatureDisabled` (handler/error.go:34): `errors.Is(err, license.ErrFeatureDisabled)` -> HTTP 403 CodeForbidden, so the wrapped R3 error answers 403.

Codex (its own impact table, summarised): CodeGraph initialised; `codegraph callers/impact/node` over the handler
(`AgentHandler`, `labPipelinePreview`, `labPreviewDeps` + the four getters, `labRunPipelinePreview`,
`runCanvasPipelineDebug`, `labRespondWithDebugResult`, `GetAgentLogs`, `DebugComponent`, `AgentbotLogs`), the task
seams (`PipelineResult`, `isPreviewRun`, `labPreviewOutput`, `labPreviewTaskID`, `labPreparePreviewInputs`,
`buildLogDSL`, `BuildDebugResultDSL`, `ResultSink`, `DebugLogSink` methods, `DebugResultKey`,
`MergeDebugResultPayload`), the component seams (`FileComponent.Invoke`, `parseFileInputs`, the chunker decorator,
`DebugChunkCap`, `GlobalMetadataKeys`), and the web (`PipelinePreview`, `useRunDataflow`, `PipelineLogSheet`,
`PipelinePreviewResult`, `pipelinePreviewResultUrl`). Callers equal the S-rows; nothing outside the stated seams reaches the lab code.

## Findings

| # | Unit | Severity | Verdict | Status |
|---|---|---|---|---|
| F1 | S6 / M32 integration pin | Medium | FIX (test) | VERIFIED |
| F2 | P-S1 agentbot-logs gate pin | Low | STRENGTHEN | VERIFIED |
| F3 | P-H1 mixed / P-H3 component-debug pins | Low | STRENGTHEN | VERIFIED |
| F4 | W1 failure replay: View result carries the previous upload | Medium | FIX (web) + register prod Go twin | VERIFIED |
| F5 | W8 helper in W4's file: eager result-view stack on the agent route | Low | OPTIONAL (size only) | VERIFIED |

### F1 - S6 has no pin that runs on a clean checkout (Medium)
- UNIT: U9-T / pins (S6, M32).
- VERDICT: FIX.
- REASON: M32 (revert S6) is killed only by `TestExecute_DebugViaEntry_HonorsPagesCap_Integration`, and that test
  `t.Skipf`s when its fixture is missing; the fixture `internal/deepdoc/parser/pdf/testdata/pdfs/03_multipage.pdf` is
  gitignored. On a fresh checkout or CI runner the integration tier reports green without exercising S6, so a rebase
  that drops the S6 swap (preview bytes, name, file_type, chunk cap and page cap never reach the run) passes every tier.
- EVIDENCE: `internal/ingestion/task/preview_pages_integration_lab_test.go:112-115` (path + `t.Skipf`);
  `git check-ignore -v` -> `.gitignore:272:internal/deepdoc/parser/pdf/testdata/`; `inputs/u9/res/u9_pin_mutant_table.md:36`
  (M32 unit SURVIVED). The original test had the same skip (`fc356f03d^:internal/ingestion/task/debug_pages_integration_test.go:130`),
  so the skip itself is inherited; what is new is that U9 makes it the only S6 killer.
- SCOPE: test files only. Minimal fix: (a) read the tracked `internal/ingestion/forkrun/testdata/thirty-pages.pdf`
  (tracked: `git ls-files --error-unmatch` succeeds; same md5 per report_impl.md) and `t.Fatalf` if unreadable; and
  (b) PROPOSAL, kill mechanism inferred from the M32 failure text and not run: a unit-tier S6 pin: run the real
  `runPipelineWithDSL` (no `WithRunPipelineFunc`) on a File-only (or File+text-chunker) DSL with a
  `NewDebugTaskContext` and SQLite deps, asserting the run succeeds from the in-memory bytes (with S6 reverted the File
  component falls through to `doc_id` resolution and fails with "record not found", the M32 integration failure text).

### F2 - P-S1 counts any non-403 outcome as "passed the gate" (Low)
- UNIT: U9-H / P-S1 (deviation 10).
- VERDICT: STRENGTHEN (not vacuous today: the S16 revert returns CodeForbidden and is killed).
- REASON: `agentbotLogsGate` returns `passed = code != CodeForbidden`, so a `loadCanvas` failure (`CodeDataError`,
  `bot.go:193-195`) counts as passed without reaching the gate; if the fixture stops loading (permission fixture
  drift), every gate mutant survives silently. The recovered kvrocks panic is a legitimate "reached the read" signal,
  but it is the only acceptable pass signal besides `CodeSuccess`.
- EVIDENCE: `internal/service/pipeline_preview_lab_test.go:50-63`; `internal/service/bot.go:192-200`.
- SCOPE: that test file. Minimal fix: return `passed` only from the kvrocks-panic branch (or `code == CodeSuccess`),
  and fail on any other code. Codex's alternative (inject a deterministic KV and require CodeSuccess) is stronger but
  needs a KV seam in `AgentbotLogs` (`kvrocks.Get()` is called directly), i.e. touches production code; not required.

### F3 - P-H1 does not pin the R3 order; P-H3 accepts any non-403 (Low)
- UNIT: U9-H / P-H1, P-H3.
- VERDICT: STRENGTHEN.
- REASON: R3 requires the category check before `extractChatDebugFile`; P-H1's mixed case asserts 403, a non-stub
  message and zero executor calls, but not zero downloads, so moving extraction ahead of the check (a download of the
  user's file for a refused run) stays green. P-H3 passes on any status other than 403, including a pre-gate 500.
- EVIDENCE: `internal/handler/agent_pipeline_preview_pins_lab_test.go:137-151` (mixed case),
  `:319-335` (P-H3 assertion); `internal/handler/agent_pipeline_preview_lab.go:82-86` (current order is correct);
  `internal/handler/agent_component.go:172-175` -> `mapDSLError` `:292` ("component not found: missing", CodeDataError).
- SCOPE: that test file. Fix: count `DownloadAgentFile` calls in the fake and assert 0 for mixed; in P-H3 require
  `code == CodeDataError` and message `component not found: missing`.

### F4 - After a failed run, "View result" opens with the previous upload's metadata (Medium)
- UNIT: U9-W / W1 + R5.
- VERDICT: FIX in the lab (Codex rating Medium / Fix, kept). Newly reachable in the lab through U9: under
  `fc356f03d^` the server omitted `data` on failure, so the failure branch never set a message id.
- REASON: on failure `useRunDataflow` sets the new `message_id` (R5 now supplies it) but `setUploadedFileData` runs
  only on success; the sheet shows "View result" whenever the END marker exists, so after A.pdf succeeds and B.pdf
  fails, the result page shows B's failure trace with A's name, size and download URL (or empty metadata on a first run).
- EVIDENCE: `web/src/pages/agent/hooks/use-run-dataflow.ts:52-69`; `web/src/pages/agent/pipeline-log-sheet/index.tsx:55-74`.
  *Verifier-added (read-only prod reads):* the hook is byte-identical to
  `/home/jo/rf/ragflow_p1/web/src/pages/agent/hooks/use-run-dataflow.ts`, prod's log sheet gates the button the same
  way (`isCompleted &&`, line 64), and prod's Go `respondWithDebugResult` returns `CodeServerError` with
  `data.message_id` (`ragflow_p1/internal/handler/agent.go:633-640`), so prod's Go code carries the same defect. Prod's
  Python route (`ragflow_p1/api/apps/restful_apis/agent_api.py:1687-1734`) queues the run and answers code 0 with
  `message_id`, so the failure branch is not taken there. Which server answers `/agents/chat/completions` in prod was
  not checked: prod reach is UNVERIFIED.
- SCOPE: `web/src/pages/agent/hooks/use-run-dataflow.ts` (store the upload before `send`, or on both branches) and/or
  the log sheet (offer View result only when the END marker carries a result DSL). Register the prod Go twin in the
  production bug register with its reach to be settled by the lab session.

### F5 - The agent route now statically imports the dataflow-result view stack (Low, size only)
- UNIT: U9-W / W8 (deviation 9 + helper placement).
- VERDICT: OPTIONAL.
- REASON: `pipeline-log-sheet/index.tsx:12` imports `pipelinePreviewResultUrl` from `pipeline-preview-result-lab.tsx`,
  which imports `./view` (`PipelineResultView` -> `DocumentPreview`, `ParserContainer`, timeline, less module). The
  original sheet imported only the leaf `dataflow-result/constant`. *Verifier-added:* no static cycle:
  `pages/dataflow-result/` and `components/document-preview/` import nothing from `pages/agent`, and `@/routes` reaches
  `@/pages/agent` only through a lazy `import()` (`routes.tsx:423`). So no load-order or correctness risk; the cost is
  bundle size on the agent route. The jest suite mocks that module (`pipeline-preview-lab.test.tsx:63`), so tests never
  load the real import graph.
- SCOPE: move `PipelinePreviewSearchParams`, `pipelinePreviewResultUrl` and `readPipelinePreviewSearchParams` into a
  dependency-free module (e.g. `pages/dataflow-result/pipeline-preview-url-lab.ts`); both lab files import it.

## Answers

**Q1 (Go restore fidelity).** Faithful. Verified by the verifier against `fc356f03d^` (`git show`): `runCanvasPipelineDebug` and
`extractChatDebugFile` are textually equal apart from comments; `labPreviewDeps` passes Engine/DB/MQ/KV exactly as
the old `NewAgentHandler` factory (pinned by `TestLabPreviewDeps_BuildsFullBundle`); `isPreviewRun` is
`t.KB.ID == ""` (`preview_lab.go:89-91`). R3: `labRunPipelinePreview` checks `cv.CanvasCategory != "dataflow_canvas"`
before `extractChatDebugFile` (`agent_pipeline_preview_lab.go:82-86`) and answers 403 through `respondFeatureDisabled`
(`handler/error.go:34-39`, `errors.Is` on the wrapped error). R5: feature-disabled arm first, then HTTP 200
`CodeServerError` with `data.message_id` (`:150-155`). The sink differs from the original only by R9
(`runlog.Key`/`runlog.TTL`; `DebugResultKey` unchanged). Task, file, chunker and globals lab files equal the removed
bodies: verifier-compared `labPreviewOutput` = old `collectDebugOutput` (`pipeline_executor.go:448-459`, Chunks now
assigned after the literal because the field is promoted), `labPreviewTaskID` = old `purgeRunState` branch (:606-607),
`labPreparePreviewInputs` = old `debug` branches of `runPipelineWithDSL` (:1544-1587), `labPublishPreviewResult` = old
`ResultSink` branch (:1658), `BuildParserPageCapOverride` body identical (diff empty), chunker cap and media drop =
old `register.go:115-118,170-174`, File helpers = old `file.go:162-166,199-204`; `DebugChunkCap` per Codex.
*Verifier-added:* the newly live guard `isPreviewRun` cannot fire on ingestion: the only other
`NewPipelineExecutor` production caller (`ingestion_service.go:1557`) gets its context from `LoadFromIngestionTask`,
which errors on a missing KB row; `fork_enrichment.go:217` also loads via that function and does not build an executor.

**Q2 (deviation 1).** Sound. `BuildDebugResultDSL` = `buildPipelineLogDSL` + per-component
`params.outputs.{<format>, output_format, _elapsed_time, _created_time}` with `{value,type}`, which is exactly what
`dataflow-result/parser.tsx:25-34` and `hooks.ts:212` read; it equals the original `includeOutputs` branch
(`buildPipelineLogDSL` always sets a non-nil params map, so the `params == nil` skip is unreachable). The persisted log
DSL stays definition-only: `buildLogDSL` marshals its own `buildPipelineLogDSL` result (which deletes `outputs`) and
`labPublishPreviewResult` builds a separate map, handed only to a `ResultSink`; `git grep 'SetResult(' -- internal`
finds one implementer, `DebugLogSink` (`preview_log_sink_lab.go:132`; `plantask.Manager.SetResult` has a different
signature and is unrelated).

**Q3 (pin strength).** No pin is vacuous today, all three are weaker than they look: P-S1 (F2), P-H1/P-H3 (F3), and
the S6 gap (F1, the real one). Deviation 3 is sound: HEAD merges the result payload only when `isPipeline`, so a
`dataflow_canvas` fixture is required, and the test asserts the merged END message and DSL.

**Q4 (web).** Size only, no correctness or load-order risk (F5). `useRunDataflow` is byte-identical to `fc356f03d^`
and production: `saveGraph()` without `autosave`, return on save failure, and both branches read
`data.data.message_id`; `useSendMessageBySSE` returns the parsed JSON for an HTTP-200 body, so R5's
`{code: CodeServerError, data: {message_id}}` is read; the 403 arm yields `data: null` and shows the server message.
The failure-replay metadata issue is F4 (pre-existing).

**Q5 (rebase prompt).** Accurate. The claim "each behavioural seam swap has a killed mutant" holds per
`inputs/u9/res/u9_pin_mutant_table.md` (read, not re-run): S2 M18, S3 M19, S4 M20, S5 M24, S7 M23, S8 M25/M26,
S9 M27/M28, S10 M29, S12 M1, S13 M4, S14 M6, S15 M7, S16 M8; S6 only M32 (integration), S1/S11 compile-killed (M33/M34).
R5 "as production" matches prod's Go handler (`ragflow_p1/internal/handler/agent.go:633-640`), not prod's Python route. *Verifier-added:* every line cite in the D7 block and the S1-S16 seam list was
checked at `bdedc1053d` (pipeline_executor.go 68/129/296/365/375/588/1591/1629; file.go 160/191; register.go 107/141;
globals.go 70; tokenizer.go 1096; wiki.go 653; agent.go 79/108/1166-1167/1172/1548/1566; agent_component.go 166;
bot.go 197; pipeline.go 77; service/agent.go 1801/2067; all stub line numbers) and all hold; `builtin-pipeline/index.tsx:1`
keeps the ee import. Suggested addition (Codex): state that the only S6 execution pin skips on a clean checkout unless
the fixture is provisioned (or drop the sentence once F1 is fixed). Not verified: the F4 save/version claims beyond
Codex's read of `service/agent.go:1395`, the "13 languages" count, and the enterprise-name collision note.

## Verified clean
- R3, R5, R9, `labPreviewDeps`, `isPreviewRun` reach (Q1); deviation 1 (Q2); deviation 3 (Q3); R5 client path (Q4);
  rebase-prompt cites (Q5).

## Tests touched
Review only; no builds or tests run (per brief).

## Process note (verifier-added)
`.serena/` (with `project.yml`) did not exist in the worktree when the review started (`md5sum` found no file) and was
created at 2026-12-11 00:51:03Z, during the Codex run: the Codex log shows `mcp: serena/initial_instructions started`
(line 206), and MCP servers run outside the read-only sandbox. It is untracked (md5 of `.serena/project.yml` now:
`8b7fde424457a96ca42a9e5b813da86f`); it must not be staged. No tracked file changed (`git status --short`).

## Verdict
**APPROVE WITH CHANGES**: F1 (test-only) and F4 (small web fix) before merge; F2 and F3 cheap test strengthening;
F4's prod Go twin to the bug register; F5 optional.
