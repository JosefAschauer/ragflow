# U9 enumeration facts (pipeline preview, PLAN D7): fc356f03d

Read-only fact sweep at HEAD `ae93721420` (branch `spike/go-qdrant-rc1`), 2026-12-10. Nothing in the repository was edited except this file. Every claim carries file:line or the command that showed it. Git was run as `/usr/bin/git` because the `rtk` wrapper truncates `git log` output to 50 lines (see C1). INFERRED marks anything not read directly.

## 0. Corrections to the brief and surprises

- **C1. "50 commits follow fc356f03d" is wrong.** `/usr/bin/git rev-list --count --ancestry-path fc356f03d..HEAD` = 285. Of these, 210 are upstream commits up to the v1.1.0 tag (`rev-list --count fc356f03d..43ee1ef65` = 210) and 75 are lab commits after the merge (merge commit `4d904b8edc`, parents `72032afa81` (lab) and `43ee1ef65` (v1.1.0)). The figure 50 matches what `git log` printed through the rtk-rewritten shell (INFERRED cause: rtk caps `git log` at 50 lines; `/usr/bin/git` returns the full 285). `fc356f03d..HEAD` without `--ancestry-path` is 3033 commits because it also holds the lab's pre-merge history. The drift column below therefore uses `--ancestry-path` (what happened to the file after the upstream commit) and lists lab pre-merge edits (`db1cd5929a..72032afa81`, merge-base of lab and v1.1.0 is `db1cd5929a`) separately.
- **C2. More `!ee` seam symbols than the brief lists.** Beyond handler/service/task stubs: `internal/ingestion/component/stub.go:41-44` (`publishPreviewFile`, `previewFileInputs`, `embeddingEnabledForRun`), `internal/ingestion/component/chunker/stub.go:25-26` (`previewChunks`, `skipPreviewMedia`), `internal/ingestion/component/knowledge_compiler/wiki/stub.go:23` (`versionedMapEnabledForRun`). All six stub files carry `//go:build !ee` at line 17 (`git grep -n go:build`). Their callers are in section 1.
- **C3. fc356f03d is not a pure move.** It adds new gating and a new design: `isBuiltinPipelineCanvas` (`internal/handler/agent.go:1519`), `IsIngestionCanvas`/`hasIngestionComponents` (`internal/service/agent.go:1754,1761`), two `RunAgent` rejections (`service/agent.go:1801`, `:2067`), a `runlog` package (`internal/agent/runlog/runlog.go`), and a preview slot on the built-in pipeline page (`web/src/pages/builtin-pipeline/index.tsx:56`, no counterpart in `fc356f03d^`). `fc356f03d^` holds the OLD design (synchronous dataflow debug via `POST /agents/chat/completions`). A restore from `fc356f03d^` brings back the old design and does not cover the built-in pipeline preview or the log key prefix `user.ID-canvasID` used at `agent.go:1559`. This is a design fact for the U9 plan, not a defect.
- **C4. Coverage lost for ordinary agent code.** The deleted `agent_logs_test.go` also held `TestParseAgentLogs` and `TestPersistAgentToolInvocations_UsesAgentNodeAndExistingLogShape`, and `debug_test.go` held `TestWarnUnknownComponentParamsDetectsUnknownCPNFromEnvelope`. None of the three exists at HEAD (`git grep -n 'func TestParseAgentLogs\|TestPersistAgentToolInvocations\|TestWarnUnknownComponentParams' HEAD` is empty); `parseAgentLogs`, `persistAgentToolInvocations` and `warnUnknownComponentParams` have no test at HEAD (`git grep` over `*_test.go`).
- **C5. Production's Go tree has the debug files, in a different revision.** `/home/jo/rf/ragflow_p1/internal/ingestion/task/debug*.go` exist (section 5), but lack `DebugResultKey` and `includeOutputs`. They are not a restore source for the Go side. The Python path exists too (`api/apps/canvas_app.py:226`).
- **C6. The vendored Python sidecar mentions the same keys.** `git grep -l 'CANVAS_DEBUG|debug_chunk_cap|...' HEAD -- vision_sidecar` lists `vision_sidecar/vendor/{agent/canvas.py, api/apps/canvas_app.py, api/apps/restful_apis/{agent_api,bot_api,task_api}.py, api/db/services/task_service.py, rag/flow/pipeline.py, rag/svr/task_executor.py, rag/svr/task_executor_refactor/{constants,dataflow_service}.py}`. Whether any of them is on a canvas-mode call path was not checked (OPEN).
- **C7. Dead web endpoints.** `web/src/utils/api.ts` had `${webAPI}/dataflow/{get,set,rm,list,run}` before the commit; no Go route serves `/v1/dataflow/*` at `fc356f03d^` or HEAD (`git grep -n 'dataflow/(get|set|rm|list|run)'` over `internal` is empty at both). `web/src/utils/llm-util.ts:228` still carries the literal `'/v1/dataflow/set'`.

## 0a. Lead amendment before review (2026-12-10, HEAD `52126587ed`)

The advisor ruled on the handover's U9 choice: **keep** (PLAN D7 default; no operator exclusion exists). The restore
follows PLAN §1 "How kept capabilities are carried": upstream `stub.go` files (Go and `web/src/ee-stub/`) stay
byte-identical, the `fc356f03d^` bodies go into lab-named untagged files, and each seam call site in §1.1/§1.3 calls the
lab function instead (one-line divergence). The "restore needs" column's "remove … once real code exists" wording
in §2 is superseded by that rule. U8 used the same pattern on the web (`inputs/u8/design_u8.md` §5, "ee-stub files
untouched").

- **C8. Staleness.** `ae93721420` is an ancestor of HEAD (16 commits). `/usr/bin/git diff --stat ae93721420 HEAD --
  <the 93 paths>` touches 6 files, all U8 (`8bd929e686`): `web/src/locales/{az,en,ja,tr,uz,zh}.ts`, +16 lines, all
  timeline keys (`timeline`, `structureTimeline`, `noStructureTimeline`), away from the `flow.*` keys a restore re-adds.
  No Go path of the 93 changed. (r1 F9: `service/agent.go` is unchanged since `ae93721420`; `:1801`/`:2067` are the
  gates' `if` lines and `:1802`/`:2068` their `return` lines, so there is no drift.)
- **C9. Web alias read (closes the §1.3 INFERRED and the OPEN item).** `web/vite.config.ts:101`
  `'@/ee': path.resolve(__dirname, './src/ee-stub')` and `web/tsconfig.json:24` `"@/ee/*": ["src/ee-stub/*"]`.
- **C10. `RunAgent` at `fc356f03d^` had no category or component gate.** Both rejections are added by `fc356f03d`
  (`git show fc356f03d -- internal/service/agent.go`). Before it, a `dataflow_canvas` on `POST /agents/:id/run`, or
  an agent canvas holding `CategoryIngestion` components (registered in `runtime.DefaultRegistry` at `fc356f03d^`,
  e.g. `chunker/register.go:56`), went into the agent orchestrator unchecked. The old web never ran a pipeline that way:
  `use-run-dataflow.ts` posted to `chat/completions`, whose DataFlow branch answered before `RunAgent`. OPEN for the
  design: whether that orchestrator run produced a usable result (if not, the gates only turn a broken path into a
  clean 403 and stay).
- **C11. Built-in pipeline preview was not in CE.** At `fc356f03d^`, `AgentChatCompletions` reached the debug path
  only through `h.loader.LoadCanvasByID(req.AgentID)` with category `dataflow_canvas`. A built-in pipeline id from
  `pipeline.DefaultRegistry()` (`fc356f03d^:internal/ingestion/pipeline/builtin_registry.go:89`) is not a canvas row,
  so it fell through to the agent path (INFERRED: no loader hit for a registry id; not run). The
  `isBuiltinPipelineCanvas` branches (`handler/agent.go:1166`, `:1530`, `:1553`) and the
  `web/src/pages/builtin-pipeline/index.tsx:56` slot are upstream's new design. Proposed: they stay on the stub and get
  a deferred-refusal row, since no CE capability is dropped.
- **C12. The three preview gates, by response shape** (each a call-site divergence for the lab function):
  `handler/agent.go:1548` (`GetAgentLogs`) and `handler/agent_component.go:166` (`DebugComponent`) answer HTTP 403
  through `respondFeatureDisabled`; `service/bot.go:197` (`AgentbotLogs`) returns `common.CodeForbidden`, which
  `handler/bot.go:272-275` writes as HTTP 200 with that application code. They need separate pins.
- **C6 (sidecar reach):** traced by call path in §0b.

## 0b. C6 closed: no vendored preview code is reachable from a canonical mode

Full trace: `inputs/u9/c6_reach.md`. Method: a static AST import closure from every `canonical*.py` and
`lab_imports.py`, then a call-level sweep of `vendor/`. Lead spot checks: no `canonical*.py` line mentions
`queue_dataflow`, `canvas`, `dataflow` or `Pipeline(`. The non-test callers of `queue_dataflow` are only
`canvas_app.py:366`, `agent_api.py:1326` and `document_service.py:2530`. Plan mode calls `queue_tasks`
(`canonical_plan.py`).

- Outside the import closure: `api/apps/canvas_app.py`, `restful_apis/bot_api.py`, `restful_apis/task_api.py`.
- Imported, but the debug or preview code is never called:
  - `agent/canvas.py`;
  - `restful_apis/agent_api.py` (an import side effect; route handlers only);
  - `db/services/task_service.py` (`queue_dataflow` 1020-1055 not called);
  - `rag/flow/pipeline.py` (`Pipeline(` is built only from the executor loop, routes or `harness/oracle_run.py`);
  - `rag/svr/task_executor.py` (`run_dataflow`, `do_handle_task`, `collect` not called; canonical modes only read
    attributes);
  - `task_executor_refactor/dataflow_service.py` (`run_dataflow` not called);
  - `task_executor_refactor/constants.py` (a constant only).
- `debug_chunk_cap` has no match in the sidecar.
- Caveats, from the trace: reflective dispatch was not checked, and two points are INFERRED (all callers of
  `canvas_service.completion`; the canonical reach of `_maybe_run_raptor`, which affects only the `agent_api`
  import-side-effect verdict).

U9 therefore touches only Go and web. The sidecar is out of its scope.

## 0c. Review r1 dispositions (sol, `review_u9enum_sol_r1.md`: APPROVE WITH CHANGES)

Lead verified F1, F8 and F9 against git before accepting them. Each of the others is accepted as the reviewer cites
it, and the design reads this section as the correction to the rows it names. These amendments supersede the rows
below them where they disagree.

- **F1 (accepted).** A live consumer of the restored producer from row 19 (`FileComponent.Invoke` passing `binary` on):
  `readParserBinary`, `internal/ingestion/component/parser.go:642-660` (reads `inputs["binary"]` as `[]byte` or a
  UTF-8 string), reached from `:442`. The §7 completeness line is false as written: the `-logs` grep also returns
  `webhook-trace-<id>-logs` (`handler/agent.go:1605`, `agent_webhook.go:885`). Those are not preview keys.
- **F2 (accepted, corrects §0b and `c6_reach.md`).** Two more `queue_dataflow` callers: `canvas_app.py:225` and
  `agent_api.py:1704`.
  - `api/apps/__init__.py` `register_page` (356-383) loads every `*_app.py` and `restful_apis/*.py` when the package
    is imported. `canvas_app.py`, `bot_api.py` and `task_api.py` are therefore reachable by import under the same
    trigger as `agent_api`.
  - `_maybe_run_raptor` and `run_document_structure_compile` are sibling calls, not nested.
  - The verdict stands: no debug or preview code is reachable by call.
- **F8 (accepted; High as a design input).** CE's web never offered the preview entry before or after the merge:
  - Upstream `15390e731f` (2026-09-21, #19977) hid the pipeline Run button. It is an ancestor of the merge-base
    `db1cd5929a`, so the lab's pre-merge tree hid it too (`72032afa81:web/src/pages/agent/index.tsx`,
    `showRunButton = !isPipeline`).
  - `9a9290cecf` (2026-11-23) turned this into `showPipelineRunButton = false` in
    `web/src/ee-stub/constants/feature-flags.ts:18` at `fc356f03d^`.
  - At `fc356f03d^` the run sheet opens only from that button (`index.tsx:105,173-211,306`), so a verbatim web restore
    gives a sheet that cannot be opened.
  - Production shows the button, gated by `useIsGoBackend()` for the tooltip (`ragflow_p1/web/src/pages/agent/index.tsx:109-114`).
  - Open for the design: whether the lab shows the entry, as production does. That needs a lab call-site divergence;
    the ee-stub flag stays byte-identical.
- **F4 (accepted): corrected restore line ranges at `fc356f03d^`.**
  - Row 19: pass-through at 160-167; `parseFileInputs` fast path at 198-209.
  - Row 31: `BuildParserPageCapOverride` starts at line 70 (the file has 109 lines).
  - Row 13: the "helper blocks" are the two deleted tests; the helper itself survives.
  - Row 23: the strict-scope fixtures still exist at HEAD and are not a restore need.
- **F3 (accepted): row-level omissions of deleted pieces.**
  - The default `newExecutor` factory (row 3).
  - `withChunkCap` (row 21).
  - `OnComponentTotal` (row 34).
  - Four deleted test helpers in `debug_log_sink_test.go` (row 35).
  - `isEndOutputEmpty` (row 74).
- **F5 (accepted).**
  - Row 52 misses a second caller, `dataflow-result/index.tsx:85`.
  - Row 88 is wrong: the agent-result view was deleted, not moved into `view.tsx`.
- **F6 (accepted).** Row 45's test checks only ordering. No Go test pins either `RunAgent` gate.
- **F7 (accepted).** At `fc356f03d^` the error response from `respondWithDebugResult` carries no `message_id`, so the
  old web cannot show a failed run's log. The design decides whether to keep that shape.
- **F9 (accepted).** C8 corrected above.
- **F10 (accepted).** The §6 test names are `TestDebugLogSink_*`, not `TestPipelineExecutor_*`.

Impact check (reviewer): CodeGraph callers for all 23 Go seam symbols equal §1.1. Serena confirmed the embedded types,
both `runlog.TTL` writes and the method-value routes. The three web stubs in §1.3 are complete.

## 1. Seam reads at HEAD

Method: `git grep -n -E '<names>' -- '*.go'` at HEAD for non-test and (separately) `-- '*_test.go'`, cross-checked with `codegraph callers` for 19 of the symbols (`IngestionPipelinePreviewEnabled`, `previewOutput`, `filterLicensedPipelines`, `IsDebug`, `previewTaskID`, `preparePreviewInputs`, `publishPreviewResult`, `configurePreview`, `publishPreviewFile`, `previewFileInputs`, `embeddingEnabledForRun`, `previewChunks`, `skipPreviewMedia`, `versionedMapEnabledForRun`, `runPipelinePreview`, `mergePipelinePreviewResult`, `initPipelinePreview`, `IsIngestionCanvas`, `isBuiltinPipelineCanvas`); every caller list equals the grep list (codegraph's `IsDebug` also lists the unrelated `internal/harness/graph` type). The two embedded types `pipelinePreviewHandler` and `pipelinePreviewResult` have no callers by nature and were found by grep only. A missed site would be a call through an interface value or a reflection name, which none of these use.

### 1.1 Go, non-test

| Symbol (definition) | Read or call sites |
|---|---|
| `pipelinePreviewHandler` (`handler/stub.go:122`) | embedded in `AgentHandler`: `handler/agent.go:79` |
| `initPipelinePreview` (`handler/stub.go:124`) | `handler/agent.go:108` (`NewAgentHandler`) |
| `runPipelinePreview` (`handler/stub.go:126-128`, answers `respondFeatureDisabled(c, license.ErrFeatureDisabled)`) | `handler/agent.go:1167` (built-in pipeline id), `:1172` (ingestion canvas), both inside `AgentChatCompletions` after the OpenAI-compat branch (`:1160`) and only when `req.ChannelContext == nil` (`:1165`) |
| `mergePipelinePreviewResult` (`handler/stub.go:130`) | `handler/agent.go:1566` (`GetAgentLogs`) |
| `filterLicensedPipelines` (`handler/stub.go:132`, identity) | `handler/pipeline.go:77` (`ListPipelines`) |
| `IngestionPipelinePreviewEnabled` (`service/stub.go:450`, false) | `handler/agent.go:1548` (`GetAgentLogs`), `handler/agent_component.go:166` (`DebugComponent`), `service/bot.go:197` (`AgentbotLogs`) |
| `pipelinePreviewResult` (`task/stub.go:29`) | embedded in `PipelineResult`: `task/pipeline_executor.go:68` |
| `(*TaskContext).IsDebug` (`task/stub.go:31`, false) | `task/pipeline_executor.go:129` (`validateTaskContext`), `:365` (`Execute`) |
| `previewOutput` (`task/stub.go:32`) | `task/pipeline_executor.go:375` (`Execute`) |
| `previewTaskID` (`task/stub.go:35`) | `task/pipeline_executor.go:588` (`purgeRunState`) |
| `preparePreviewInputs` (`task/stub.go:36`) | `task/pipeline_executor.go:1591` (`runPipelineWithDSL`) |
| `publishPreviewResult` (`task/stub.go:39`) | `task/pipeline_executor.go:1629` (`buildLogDSL`) |
| `configurePreview` (`task/stub.go:41`) | `task/pipeline_executor.go:296` (`NewPipelineExecutor`) |
| `publishPreviewFile` (`component/stub.go:41`) | `component/file.go:160` |
| `previewFileInputs` (`component/stub.go:42`) | `component/file.go:191` |
| `embeddingEnabledForRun` (`component/stub.go:44`) | `component/tokenizer.go:1096` (`shouldHaveEmbedding`) |
| `previewChunks` (`chunker/stub.go:25`) | `chunker/register.go:107` |
| `skipPreviewMedia` (`chunker/stub.go:26`) | `chunker/register.go:141` |
| `versionedMapEnabledForRun` (`wiki/stub.go:23`) | `wiki/wiki.go:653` (`runMap`) |
| `service.IsIngestionCanvas` (`service/agent.go:1754`, new gate, not a stub) | `handler/agent.go:1171`, `:1546`; `handler/agent_component.go:166`; `service/bot.go:197` |
| `hasIngestionComponents` (`service/agent.go:1761`) | `service/agent.go:1758` (inside `IsIngestionCanvas`), `:2067` (`RunAgent`) |
| `isBuiltinPipelineCanvas` (`handler/agent.go:1519`) | `handler/agent.go:1166`, `:1530`, `:1553` |
| `runlog.Key` / `runlog.TTL` | `handler/agent.go:1472,1507,1514,1561`; `service/bot.go:200` |

Paths are relative to `internal/` for Go (`handler/` = `internal/handler/`, `task/` = `internal/ingestion/task/`, `component/` = `internal/ingestion/component/`, `chunker/` and `wiki/` under `component/`, `wiki/` = `component/knowledge_compiler/wiki/`).

### 1.2 Go, tests

`git grep -n -E '<same names>' HEAD -- '*_test.go'`:
- `internal/ingestion/component/knowledge_compiler/wiki/empty_scope_stub_test.go:26` calls `versionedMapEnabledForRun` (`//go:build !ee`, line 1).
- `internal/ingestion/component/empty_scope_stub_test.go` (`//go:build !ee`, line 1) calls `shouldHaveEmbedding`, not `embeddingEnabledForRun` directly.
- `internal/harness/graph/graph/graph_test.go:297` calls `graph.IsDebug()`: an unrelated harness type, not `TaskContext.IsDebug`.
- No test calls `runPipelinePreview`, `mergePipelinePreviewResult`, `previewOutput`, `IngestionPipelinePreviewEnabled`, `IsIngestionCanvas`, `isBuiltinPipelineCanvas` or `runlog.` (only `internal/agent/runlog/runlog_test.go` and the two `agent_draft_gate_test.go` files exist, which do not match these names; `service/agent_draft_gate_test.go:28` is `TestRunAgentResolvesVersionBeforeInspectingDraft`, `handler/agent_draft_gate_test.go:26` is `TestOpenAICompatibleRunIgnoresDraftPreviewClassification`).

### 1.3 Web

`git grep -n -i 'pipeline-preview\|PipelinePreview' -- web/src`:

| Stub (all added by fc356f03d) | Reads |
|---|---|
| `web/src/ee-stub/pages/agent/pipeline-preview.tsx:1` `PipelinePreview({readOnly?, title?})`, returns null | `web/src/pages/agent/index.tsx:1` (import), `:219` (`isPipeline ? <PipelinePreview /> : runButton`); `web/src/pages/builtin-pipeline/index.tsx:1` (import), `:56` (`<PipelinePreview readOnly title={title} />`) |
| `web/src/ee-stub/pages/dataflow-result/pipeline-preview-result.tsx:4` `PipelinePreviewResult({fallback})`, returns null when search param `agent_id` is present, else the fallback | `web/src/pages/dataflow-result/index.tsx:1` (import), `:34` |
| `web/src/ee-stub/locales/pipeline-preview.ts:1` `PipelinePreviewTranslations = {}` | `web/src/locales/config.ts:1` (import), `:71`, `:78`, `:86`, `:136` (merged into the `en`, `zh`, `zh-traditional` bundles and into `loadLanguageAsync`) |

Web tests reading these stubs: none (`git grep` over `*.test.ts(x)` finds no match). The stub import path `@/ee/...` resolves to `web/src/ee-stub/...` in the community build (INFERRED from the existing `@/ee/constants/feature-flags` imports resolving to `web/src/ee-stub/constants/feature-flags.ts`; the alias config was not read).

## 2. Per-file table (all 93 files of `git show --stat fc356f03d`)

Git name-status: 26 D, 11 A, 2 R, 54 M. Primary change kind (one per row, bold in column 3; the text after it is the detail), exact counts, sum 93: **deleted** 12 (whole non-test file: `task/debug.go`, `task/debug_log_sink.go`, 10 web files); **deleted (partial)** 9 (preview code removed from a kept file with no call site left: `globals.go`, `parser_page_cap.go`, `debug_result_dsl.go`, `use-agent-request.ts`, `agent-service.ts`, `api.ts`, `dataflow-result/{constant,hooks,interface}`); **moved into a stub** 10 (6 Go stub files incl. the 2 renames, `pipeline_catalog_stub.go`, 3 web ee-stubs); **call site rewritten** 14; **test-only** 21 (8 whole test files deleted, 5 added, 8 edited); **locale** 13; **other** 14 (5 unrelated stub consolidations that git shows as D: `document_operator_permission_stub`, `chat_session_permissions_stub`, `compilation_templates_stub`, `dataset_structure_kinds_stub`, `search_permission_stub`; `runlog.go`; comment, license or reformat-only files; `service/agent.go` new gates; `view.tsx`; `feature-flags.ts`).

Columns: **restore needs** = lab code a restore from `fc356f03d^` brings back (functions or blocks; line numbers are `fc356f03d^` lines unless said). **ancestry drift** = commits on `--ancestry-path fc356f03d..HEAD` touching the path (`/usr/bin/git log --ancestry-path --format='%h %s' fc356f03d..HEAD -- <path>`), count and first ten-character ids; full subjects are in Appendix A. **lines** = `git diff --numstat fc356f03d HEAD -- <path>` (`-` = none, `n/a` = file absent). **plain-log extras** = commits of the brief's literal command `git log --oneline fc356f03d..HEAD -- <path>` that are not on the ancestry path (`full minus ancestry`, by set difference of ids; these are lab-line commits from before the merge, not descendants of `fc356f03d`; the 13 files where the plain count exceeds ancestry plus lab-range are `service/bot.go` and 12 locales, and the one extra commit in each is `eb7b95f5f1` "merge: upstream v1.0.0 into the lab (D16)", 2026-11-07, a pre-merge lab merge that the range-restricted log hides by history simplification). **lab pre-merge** = non-merge lab commits in `db1cd5929a..72032afa81` touching the old path (merge commits excluded). For the two renames the old path is used for the lab column. Rename targets exist at HEAD.

| # | path | change kind | restore needs | ancestry drift | lines since | plain-log extras | lab pre-merge | at HEAD |
|---|---|---|---|---|---|---|---|---|
| 1 | `internal/agent/runlog/runlog.go` | **other**; other (new shared helper) | none; keep. Key/TTL replace task.DebugLogKey/DebugLogTTL and stay the shared key format | 0 | - | 0 | 0 | yes |
| 2 | `internal/agent/runlog/runlog_test.go` | **test-only**; test-only (added) | none; keep | 0 | - | 0 | 0 | yes |
| 3 | `internal/handler/agent.go` | **call site rewritten**; call site rewritten + moved into stub | AgentHandler: redisStore type back to task.DebugLogStore, newExecutor field + WithNewExecutor + debugExecutor iface, runCanvasPipelineDebug, respondWithDebugResult, extractChatDebugFile; AgentChatCompletions DataFlow branch (loader+CanvasCategory); GetAgentLogs old body (task.DebugLogKey, DebugResultKey, MergeDebugResultPayload); persistAgentToolInvocations uses task.DebugLogKey/TTL (or keep runlog). Drop embedded pipelinePreviewHandler, initPipelinePreview, isBuiltinPipelineCanvas branches only if the builtin-pipeline preview is not wanted | 3: a07464ab06, 44cb0253cc, 1e3eba31db | +33/-43 | 0 | 0 | yes |
| 4 | `internal/handler/agent_component.go` | **call site rewritten**; call site rewritten | remove the IsIngestionCanvas && !IngestionPipelinePreviewEnabled() gate (and its service/utility imports) in DebugComponent, if the gate is not kept | 1: 1e3eba31db | +2/-2 | 0 | 0 | yes |
| 5 | `internal/handler/agent_draft_gate_test.go` | **test-only**; test-only (added) | none; check it still asserts the gate the restore keeps | 0 | - | 0 | 0 | yes |
| 6 | `internal/handler/agent_logs_test.go` | **test-only**; deleted | TestParseAgentLogs, TestGetAgentLogs_* (3), TestPersistAgentToolInvocations_*, TestRespondWithDebugResult_* (2), TestRunCanvasPipelineDebug_* (3); the first two groups cover ordinary agent code | 0 | n/a | 0 | 0 | no |
| 7 | `internal/handler/agent_pipeline_debug_test.go` | **test-only**; deleted | TestAgentChatCompletions_DataFlowReturnsChunks | 0 | n/a | 0 | 0 | no |
| 8 | `internal/handler/document_operator_permission_stub.go` | **other**; other (stub consolidation, unrelated) | none; content moved to handler/stub.go | 0 | n/a | 0 | 0 | no |
| 9 | `internal/handler/error_response_test.go` | **test-only**; test-only | re-add the "debug parse" case calling respondWithDebugResult in TestFeatureDisabledResponses | 1: 1e3eba31db | +4/-4 | 0 | 0 | yes |
| 10 | `internal/handler/pipeline_catalog_stub.go` | **moved into a stub**; moved into stub (filterLicensedPipelines) | none for preview; the func moved to handler/stub.go unchanged (pipeline.go:77 still calls it) | 0 | n/a | 0 | 0 | no |
| 11 | `internal/handler/stub.go` | **moved into a stub**; stub added | remove pipelinePreviewHandler, initPipelinePreview, runPipelinePreview, mergePipelinePreviewResult once real code exists; filterLicensedPipelines and documentOperator* stay (unrelated) | 2: 1e3eba31db, 753c8f94e4 | +9/-2 | 0 | 0 | yes |
| 12 | `internal/ingestion/chunkcache/chunkcache.go` | **other**; comment only | none (one comment mentions "canvas debug preview") | 0 | - | 0 | 0 | yes |
| 13 | `internal/ingestion/component/chunker/image_upload_test.go` | **test-only**; test-only | TestImageUploadDecorator_DebugSkipsUpload, TestImageUploadDecorator_DebugCapsChunks (+2 import lines, helper blocks at old 417-461 and 473-517) | 1: 898b568d65 | +33/-0 | 0 | 0 | yes |
| 14 | `internal/ingestion/component/chunker/pdfcrop_cgo.go` | **other**; comment/license only | none | 0 | - | 0 | 0 | yes |
| 15 | `internal/ingestion/component/chunker/register.go` | **call site rewritten**; call site rewritten | imageUploadDecorator.Invoke: globals.DebugChunkCap truncation (old 107-118), and the kb_id=="" else-branch dropping image/media_ref (old 161-175); drop previewChunks/skipPreviewMedia calls; re-add the globals import | 2: 551ef9272a, 898b568d65 | +24/-18 | 0 | 0 | yes |
| 16 | `internal/ingestion/component/chunker/register_envelope_test.go` | **test-only**; comment only (test file) | none | 0 | - | 0 | 0 | yes |
| 17 | `internal/ingestion/component/chunker/stub.go` | **moved into a stub**; stub added (renamed from component/dispatch_model_group_stub.go, R060) | remove previewChunks, skipPreviewMedia once register.go is restored | 0 | - | 0 | 0 | yes |
| 18 | `internal/ingestion/component/empty_scope_stub_test.go` | **test-only**; test-only (added) | TestEmbeddingRequiresKnowledgebaseScope; update with the restore | 0 | - | 0 | 0 | yes |
| 19 | `internal/ingestion/component/file.go` | **call site rewritten**; call site rewritten | FileComponent.Invoke: pass-through of in.binary into out["binary"] (old 160-166); parseFileInputs: the in-memory "binary" fast path (old 191-199); drop publishPreviewFile/previewFileInputs calls | 0 | - | 0 | 0 | yes |
| 20 | `internal/ingestion/component/globals/globals.go` | **deleted (partial)**; deleted code (not seam) | DebugChunkCapKey const, DebugChunkCap(ctx), and the DebugChunkCapKey entry of GlobalMetadataKeys | 0 | - | 0 | 0 | yes |
| 21 | `internal/ingestion/component/globals/globals_test.go` | **test-only**; test-only | TestDebugChunkCap_DefaultZero, TestDebugChunkCap_ReadsFromGlobals, TestSeedIngestionGlobals_PicksUpDebugChunkCap | 0 | - | 0 | 0 | yes |
| 22 | `internal/ingestion/component/knowledge_compiler/common/deps.go` | **other**; comment only | none (WikiMapVersions comment) | 1: f323f20939 | +9/-12 | 0 | 0 | yes |
| 23 | `internal/ingestion/component/knowledge_compiler/component_test.go` | **test-only**; test-only | TestKnowledgeCompiler_Wiki_DebugRunWithoutDataset (old 468-507) + strict-scope helper; (the +16-line hunks are license headers) | 3: f323f20939, 551ef9272a, 854171bd04 | +38/-21 | 0 | 0 | yes |
| 24 | `internal/ingestion/component/knowledge_compiler/wiki/empty_scope_stub_test.go` | **test-only**; test-only (added) | TestVersionedMapRequiresScope; update with the restore of wiki.go | 0 | - | 0 | 0 | yes |
| 25 | `internal/ingestion/component/knowledge_compiler/wiki/stub.go` | **moved into a stub**; stub added (renamed from service/user_delete_stub.go, R078) | remove versionedMapEnabledForRun once wiki.go runMap is restored | 0 | - | 0 | 0 | yes |
| 26 | `internal/ingestion/component/knowledge_compiler/wiki/wiki.go` | **call site rewritten**; call site rewritten | wikiPipeline.runMap: inline condition WikiMapVersions != nil && tenantID/datasetID non-blank replaces versionedMapEnabledForRun | 1: f323f20939 | +6/-160 | 0 | 0 | yes |
| 27 | `internal/ingestion/component/parser.go` | **other**; comment only | none (parseRunKey comment) | 3: 551ef9272a, d036516df3, 898b568d65 | +18/-15 | 0 | 0 | yes |
| 28 | `internal/ingestion/component/stub.go` | **moved into a stub**; stub added | remove publishPreviewFile, previewFileInputs, embeddingEnabledForRun once file.go/tokenizer.go are restored (defaultMarkGroupMemberInactive was a rename move, unrelated) | 2: 6ee93cc6db, cf95b32921 | +0/-7 | 0 | 0 | yes |
| 29 | `internal/ingestion/component/tokenizer.go` | **call site rewritten**; call site rewritten | shouldHaveEmbedding: back to slices.Contains(methods,"embedding") && kbID != ""; the 5 comment lines at Invoke | 1: 551ef9272a | +11/-39 | 0 | 0 | yes |
| 30 | `internal/ingestion/component/tokenizer_nonpersist_test.go` | **test-only**; deleted | TestTokenizerComponent_DebugSkipsEmbedding | 0 | n/a | 0 | 0 | no |
| 31 | `internal/ingestion/pipeline/parser_page_cap.go` | **deleted (partial)**; deleted code (not seam) | BuildParserPageCapOverride (old 66-125) | 0 | - | 0 | 0 | yes |
| 32 | `internal/ingestion/pipeline/parser_page_cap_test.go` | **test-only**; test-only | TestBuildParserPageCapOverride | 0 | - | 0 | 0 | yes |
| 33 | `internal/ingestion/task/debug.go` | **deleted**; deleted | whole file: DebugChunkCapDefault, NewDebugTaskContext, (*TaskContext).IsDebug, deriveDocSuffixAndType | 0 | n/a | 0 | 0 | no |
| 34 | `internal/ingestion/task/debug_log_sink.go` | **deleted**; deleted | whole file (503 lines): DebugLogTTL, DebugLogStore, DebugLogSink (+NewDebugLogSink, SetResult, OnComponentProgress, Flush), DebugLogKey, DebugResultKey, buildDebugResultPayload, compactDebugResultDSL, MergeDebugResultPayload, endOutputMessage, trimTracesToBudget, payloadFits | 0 | n/a | 0 | 0 | no |
| 35 | `internal/ingestion/task/debug_log_sink_test.go` | **test-only**; test-only (17 tests deleted; helper stubs kept) | all 17 DebugLogSink/buildDebugResultPayload tests; HEAD keeps only traceStubComponent/traceChunkComponent used by pipeline_executor_test.go:1385,1388 | 0 | - | 0 | 0 | yes |
| 36 | `internal/ingestion/task/debug_pages_integration_test.go` | **test-only**; deleted (test, tag integration) | TestExecute_DebugViaEntry_HonorsPagesCap_Integration | 0 | n/a | 0 | 0 | no |
| 37 | `internal/ingestion/task/debug_result_dsl.go` | **deleted (partial)**; moved into stub/reduced (partial deletion) | ResultSink iface, outputFormats, bookkeepingKeys, BuildDebugResultDSL(dsl,output,includeOutputs) (HEAD has buildPipelineLogDSL(dsl) only), lookupComponentOutput, detectFormat, pythonTypeName; reflect import | 0 | - | 0 | 0 | yes |
| 38 | `internal/ingestion/task/debug_result_dsl_test.go` | **test-only**; deleted | 9 tests (BuildDebugResultDSL*, LookupComponentOutput, DeepCopy*, DetectFormat, PythonTypeName) | 0 | n/a | 0 | 0 | no |
| 39 | `internal/ingestion/task/debug_test.go` | **test-only**; deleted | 8 tests (NewDebugTaskContext, Execute_DebugViaEntry*, InjectDebugPageCap/ChunkCap, WarnUnknownComponentParams..., BuildDebugResultDSL_Envelope) | 0 | n/a | 0 | 0 | no |
| 40 | `internal/ingestion/task/pipeline_executor.go` | **call site rewritten**; call site rewritten + moved into stub | PipelineResult.Chunks/MessageID fields (replace embedded pipelinePreviewResult); validateTaskContext IsDebug form; Execute: collectDebugOutput branch; collectDebugOutput; purgeRunState "pipeline_"+Doc.ID fallback; runPipelineWithDSL: debug input delivery (file/binary/name/file_type), injectDebugChunkCap, BuildParserPageCapOverride+debugPageCapPages; buildLogDSL ResultSink probe; injectDebugChunkCap; globals import | 3: 4d904b8edc, 72ea8b06dd, 854171bd04 | +91/-12 | 5: `0aef34f679`, `58fc184ee8`, `c809eba15c`, `cc7dc4b2d3` ... | `c809eba15c` feat(lab): Gate D2/D3 — fork-profile documents run, `cc7dc4b2d3` feat(lab): Gate A — fork metadata semantics, lock  | yes |
| 41 | `internal/ingestion/task/pipeline_executor_persist_test.go` | **test-only**; deleted | TestExecute_DebugSkipsPipelineLog, TestExecute_DebugReturnsChunks | 0 | n/a | 0 | 0 | no |
| 42 | `internal/ingestion/task/pipeline_executor_test.go` | **test-only**; test-only | TestNewPipelineExecutor_AcceptsDebugTaskContext, TestBuildLogDSL_PreviewKeepsOutputs | 0 | - | 0 | 0 | yes |
| 43 | `internal/ingestion/task/stub.go` | **moved into a stub**; stub added | remove pipelinePreviewResult, IsDebug, previewOutput, previewTaskID, preparePreviewInputs, publishPreviewResult, configurePreview once executor is restored (recordWikiActiveVersion, added later, is unrelated) | 1: 72ea8b06dd | +10/-0 | 0 | 0 | yes |
| 44 | `internal/service/agent.go` | **other**; seam logic added (gates) | IsIngestionCanvas/hasIngestionComponents and the two RunAgent ErrFeatureDisabled gates are new gating code; a restore keeps or narrows them (RunAgent rejects dataflow canvases at HEAD) | 6: 4d904b8edc, a07464ab06, 44cb0253cc, 6a449a876d ... | +270/-326 | 7: `0aef34f679`, `11d00069e4`, `22dd8faf9c`, `3efed5570d` ... | `3efed5570d` fix: fix round 7 (review_round6_fixes R1-R5 and th, `22dd8faf9c` fix: round-6 review fixes (REST ids equal the fork, `11d00069e4` fix(pyvalue): review_pyjson.md fixes; upstream Pyt, `ec16e95710` fix(service): agent listings, connector sync logs  | yes |
| 45 | `internal/service/agent_draft_gate_test.go` | **test-only**; test-only (added) | none; covers the gates | 0 | - | 0 | 0 | yes |
| 46 | `internal/service/bot.go` | **call site rewritten**; call site rewritten | AgentbotLogs: gate IsIngestionCanvas && !IngestionPipelinePreviewEnabled(); key via runlog.Key (was fmt "%s-%s-logs") | 4: 4d904b8edc, a07464ab06, fae8c42b0a, 1e3eba31db | +40/-27 | 1: `eb7b95f5f1` | 0 | yes |
| 47 | `internal/service/chat_session_permissions_stub.go` | **other**; other (stub consolidation, unrelated) | none; content moved to service/stub.go | 0 | n/a | 0 | 0 | no |
| 48 | `internal/service/compilation_templates_stub.go` | **other**; other (stub consolidation, unrelated) | none; additionalBuiltinTemplates moved to service/stub.go | 0 | n/a | 0 | 0 | no |
| 49 | `internal/service/dataset_structure_kinds_stub.go` | **other**; other (stub consolidation, unrelated) | none; additionalDatasetStructureKinds moved to service/stub.go | 0 | n/a | 0 | 0 | no |
| 50 | `internal/service/search_permission_stub.go` | **other**; other (stub consolidation, unrelated) | none; checkSearchUpdatePermission moved to service/stub.go | 0 | n/a | 0 | 0 | no |
| 51 | `internal/service/stub.go` | **moved into a stub**; stub added | remove IngestionPipelinePreviewEnabled (line 450 at HEAD) once real code exists; other additions are unrelated consolidation | 6: 72ea8b06dd, 854171bd04, 6a449a876d, 39424b685e ... | +134/-4 | 0 | 0 | yes |
| 52 | `web/src/components/document-preview/hooks.ts` | **call site rewritten**; call site rewritten | useGetDocumentUrl(isAgent): agent branch api.downloadFile?id=&created_by= from useGetPipelineResultSearchParams; callers pass an arg (chunk/index.tsx:100) | 0 | - | 0 | 0 | yes |
| 53 | `web/src/ee-stub/constants/feature-flags.ts` | **other**; other (flag removed) | showPipelineRunButton=false removed; restore not needed if the run button returns unconditionally | 0 | - | 0 | 0 | yes |
| 54 | `web/src/ee-stub/locales/pipeline-preview.ts` | **moved into a stub**; stub added (web) | replace with real translations (flow.tokenizerRequired, exportJson, viewResult, debugRunLimits) or revert the locales | 0 | - | 0 | 0 | yes |
| 55 | `web/src/ee-stub/pages/agent/pipeline-preview.tsx` | **moved into a stub**; stub added (web) | PipelinePreview component slot: mounts run sheet + log sheet; used by pages/agent/index.tsx:219 and builtin-pipeline/index.tsx:56 | 0 | - | 0 | 0 | yes |
| 56 | `web/src/ee-stub/pages/dataflow-result/pipeline-preview-result.tsx` | **moved into a stub**; stub added (web) | PipelinePreviewResult: agent_id search param route to the agent-run result view; used by dataflow-result/index.tsx:34 | 0 | - | 0 | 0 | yes |
| 57 | `web/src/hooks/use-agent-request.ts` | **deleted (partial)**; deleted code | AgentApiAction.CancelDataflow, useCancelDataflow | 3: 44cb0253cc, 7697b394ec, 3b0e4d04ee | +20/-9 | 0 | 0 | yes |
| 58 | `web/src/locales/ar.ts` | **locale**; locale | flow.tokenizerRequired, flow.exportJson, flow.viewResult (removed lines) | 2: 4d904b8edc, 8252d819aa | +12/-2 | 2: `eb7b95f5f1`, `f0e18f02f2` | `f0e18f02f2` fix(web): RC-225 — restore locale keys upstream re | yes |
| 59 | `web/src/locales/az.ts` | **locale**; locale | flow.tokenizerRequired, flow.exportJson, flow.viewResult, flow.debugRunLimits (removed lines) | 3: a21c3efdb0, 4d904b8edc, 8252d819aa | +11/-2 | 2: `eb7b95f5f1`, `f0e18f02f2` | `f0e18f02f2` fix(web): RC-225 — restore locale keys upstream re | yes |
| 60 | `web/src/locales/bg.ts` | **locale**; locale | flow.tokenizerRequired, flow.exportJson, flow.viewResult (removed lines) | 3: a21c3efdb0, 4d904b8edc, 8252d819aa | +12/-2 | 2: `eb7b95f5f1`, `f0e18f02f2` | `f0e18f02f2` fix(web): RC-225 — restore locale keys upstream re | yes |
| 61 | `web/src/locales/config.ts` | **call site rewritten**; call site rewritten (locale loader) | PipelinePreviewTranslations merge in resources and loadLanguageAsync | 0 | - | 0 | 0 | yes |
| 62 | `web/src/locales/de.ts` | **locale**; locale | flow.tokenizerRequired, flow.exportJson, flow.viewResult (removed lines) | 3: a21c3efdb0, 4d904b8edc, 8252d819aa | +14/-2 | 2: `eb7b95f5f1`, `f0e18f02f2` | `f0e18f02f2` fix(web): RC-225 — restore locale keys upstream re | yes |
| 63 | `web/src/locales/en.ts` | **locale**; locale | flow.tokenizerRequired, flow.exportJson, flow.viewResult, flow.debugRunLimits (removed lines) | 19: a21c3efdb0, 4d904b8edc, 966011e915, c56fe68479 ... | +293/-10 | 15: `0aef34f679`, `365945ca8c`, `4b37234dd7`, `4dc19132e4` ... | `791014c167` feat(p-parsers T2 U7w): the web shows the refusal , `72d2c3e18c` fix(web,rc231): sol r1 — lab-only fork keys in zh,, `be964fae9c` feat(w6f2-g9): artifact-grouping stamp on the lab , `c528e7b824` feat(web): corpus gaps page on the Go coverage ans, `4b37234dd7` fix(web): W6 f2 U2 — fork form locale keys, dead c, `4dc19132e4` lab(web): RC-227 — knowledgeConfiguration.llmModel, `f0e18f02f2` fix(web): RC-225 — restore locale keys upstream re, `365945ca8c` web: unit 7 W1 dataset-kind create dialog; upstrea, `57e98c0aaa` feat(d15): apply-parser-config on fork-profile dat, `dd309670d7` enrichment: S5 review r1 fixes (refused lane model, `d5084c6954` sidecar: drop the plan refusal artifact_enrichment, `b4ae5983ec` feat(web,chat): D24 slice B — fork document dialog, `cf43e46ec8` feat(web,settings): D24 slice A — fork dataset set | yes |
| 64 | `web/src/locales/fr.ts` | **locale**; locale | flow.tokenizerRequired, flow.exportJson, flow.viewResult (removed lines) | 4: a21c3efdb0, 4d904b8edc, 8252d819aa, eba80366e3 | +26/-2 | 2: `eb7b95f5f1`, `f0e18f02f2` | `f0e18f02f2` fix(web): RC-225 — restore locale keys upstream re | yes |
| 65 | `web/src/locales/it.ts` | **locale**; locale | flow.tokenizerRequired, flow.exportJson, flow.viewResult (removed lines) | 3: a21c3efdb0, 4d904b8edc, 8252d819aa | +12/-2 | 2: `eb7b95f5f1`, `f0e18f02f2` | `f0e18f02f2` fix(web): RC-225 — restore locale keys upstream re | yes |
| 66 | `web/src/locales/ja.ts` | **locale**; locale | flow.tokenizerRequired, flow.exportJson, flow.viewResult (removed lines) | 16: a21c3efdb0, 4d904b8edc, 966011e915, b47e134073 ... | +849/-2 | 2: `eb7b95f5f1`, `f0e18f02f2` | `f0e18f02f2` fix(web): RC-225 — restore locale keys upstream re | yes |
| 67 | `web/src/locales/ko.ts` | **locale**; locale | flow.tokenizerRequired, flow.exportJson, flow.viewResult, flow.debugRunLimits (removed lines) | 4: a21c3efdb0, 4d904b8edc, 8252d819aa, 3abd68e69a | +12/-5 | 2: `eb7b95f5f1`, `f0e18f02f2` | `f0e18f02f2` fix(web): RC-225 — restore locale keys upstream re | yes |
| 68 | `web/src/locales/ru.ts` | **locale**; locale | flow.tokenizerRequired, flow.exportJson, flow.viewResult (removed lines) | 3: a21c3efdb0, 4d904b8edc, 8252d819aa | +12/-2 | 2: `eb7b95f5f1`, `f0e18f02f2` | `f0e18f02f2` fix(web): RC-225 — restore locale keys upstream re | yes |
| 69 | `web/src/locales/tr.ts` | **locale**; locale | flow.tokenizerRequired, flow.exportJson, flow.viewResult (removed lines) | 4: a21c3efdb0, 4d904b8edc, 8252d819aa, 3abd68e69a | +12/-4 | 2: `eb7b95f5f1`, `f0e18f02f2` | `f0e18f02f2` fix(web): RC-225 — restore locale keys upstream re | yes |
| 70 | `web/src/locales/uz.ts` | **locale**; locale | flow.tokenizerRequired, flow.exportJson, flow.viewResult (removed lines) | 3: a21c3efdb0, 4d904b8edc, 8252d819aa | +11/-2 | 2: `eb7b95f5f1`, `f0e18f02f2` | `f0e18f02f2` fix(web): RC-225 — restore locale keys upstream re | yes |
| 71 | `web/src/locales/zh.ts` | **locale**; locale | flow.tokenizerRequired, flow.exportJson, flow.viewResult, flow.debugRunLimits (removed lines) | 19: a21c3efdb0, 4d904b8edc, 966011e915, c56fe68479 ... | +304/-11 | 9: `26c12d58b1`, `4b37234dd7`, `4dc19132e4`, `72d2c3e18c` ... | `791014c167` feat(p-parsers T2 U7w): the web shows the refusal , `72d2c3e18c` fix(web,rc231): sol r1 — lab-only fork keys in zh,, `c73dcf88e3` fix(web,rc231): port prod zh values; parsing card , `26c12d58b1` fix(web,rc231): translate the corpus gaps page int, `4b37234dd7` fix(web): W6 f2 U2 — fork form locale keys, dead c, `4dc19132e4` lab(web): RC-227 — knowledgeConfiguration.llmModel, `f0e18f02f2` fix(web): RC-225 — restore locale keys upstream re, `8243146042` web: unit 7 W1 review r1 fixes (name draft across  | yes |
| 72 | `web/src/pages/agent/flow-tooltip.tsx` | **other**; reformat only | none | 0 | - | 0 | 0 | yes |
| 73 | `web/src/pages/agent/hooks/use-cancel-dataflow.ts` | **deleted**; deleted | whole file | 0 | n/a | 0 | 0 | no |
| 74 | `web/src/pages/agent/hooks/use-download-output.ts` | **deleted**; deleted | whole file (findEndOutput, useDownloadOutput) | 0 | n/a | 0 | 0 | no |
| 75 | `web/src/pages/agent/hooks/use-fetch-pipeline-log.ts` | **deleted**; deleted | whole file | 0 | n/a | 0 | 0 | no |
| 76 | `web/src/pages/agent/hooks/use-run-dataflow.ts` | **deleted**; deleted | whole file (SSE POST agentChatCompletion) | 0 | n/a | 0 | 0 | no |
| 77 | `web/src/pages/agent/index.tsx` | **call site rewritten**; call site rewritten | handleRunPipeline, useFetchPipelineLog, useRunDataflow, useCancelCurrentDataflow, PipelineLogSheet/PipelineRunSheet mounts, RunTooltip with runTooltipKey, showRunButton; imports | 2: 2caf414455, 3b0e4d04ee | +3/-4 | 0 | 0 | yes |
| 78 | `web/src/pages/agent/pipeline-log-sheet/dataflow-timeline.tsx` | **deleted**; deleted | whole file | 0 | n/a | 0 | 0 | no |
| 79 | `web/src/pages/agent/pipeline-log-sheet/index.tsx` | **deleted**; deleted | whole file | 0 | n/a | 0 | 0 | no |
| 80 | `web/src/pages/agent/pipeline-run-sheet/index.tsx` | **deleted**; deleted | whole file | 0 | n/a | 0 | 0 | no |
| 81 | `web/src/pages/agent/pipeline-run-sheet/uploader.tsx` | **deleted**; deleted | whole file | 0 | n/a | 0 | 0 | no |
| 82 | `web/src/pages/agent/utils/debug-run-limits.test.ts` | **test-only**; deleted (test) | one describe, 2 cases | 0 | n/a | 0 | 0 | no |
| 83 | `web/src/pages/agent/utils/debug-run-limits.ts` | **deleted**; deleted | debugRunLimitsTooltipKey | 0 | n/a | 0 | 0 | no |
| 84 | `web/src/pages/builtin-pipeline/index.tsx` | **call site rewritten**; call site rewritten | PipelinePreview readOnly slot (new in this commit; no fc356f03d^ counterpart) | 1: 1780078894 | +18/-14 | 0 | 0 | yes |
| 85 | `web/src/pages/chunk/index.tsx` | **call site rewritten**; call site rewritten | useGetDocumentUrl(false) call | 1: d5c56358c0 | +1/-1 | 0 | 0 | yes |
| 86 | `web/src/pages/dataflow-result/constant.ts` | **deleted (partial)**; deleted code | PipelineResultSearchParams AgentId, AgentTitle, CreatedBy, DocumentExtension, DocumentName, DocumentSize, DocumentCreatedAt | 0 | - | 0 | 0 | yes |
| 87 | `web/src/pages/dataflow-result/hooks.ts` | **deleted (partial)**; deleted code | useFetchPipelineResult, isAgent option of useFetchPipelineFileLogDetail, agent search params in useGetPipelineResultSearchParams | 2: 966011e915, 9819205729 | +2/-2 | 0 | 0 | yes |
| 88 | `web/src/pages/dataflow-result/index.tsx` | **call site rewritten**; call site rewritten (split) | agent-run result view (about 195 lines) now lives in view.tsx (+149) / PipelinePreviewResult stub | 0 | - | 0 | 0 | yes |
| 89 | `web/src/pages/dataflow-result/interface.ts` | **deleted (partial)**; deleted code | 7 optional NavigateToDataflowResultProps fields | 0 | - | 0 | 0 | yes |
| 90 | `web/src/pages/dataflow-result/view.tsx` | **other**; added (web, extracted view) | PipelineResultView shared by dataset result; keep | 0 | - | 0 | 0 | yes |
| 91 | `web/src/services/agent-service.ts` | **deleted (partial)**; deleted code | cancelDataflow entry (POST) | 1: 44cb0253cc | +4/-1 | 0 | 0 | yes |
| 92 | `web/src/services/dataflow-service.ts` | **deleted**; deleted | whole file: list/remove/fetch/run/setDataflow against /v1/dataflow/* | 0 | n/a | 0 | 0 | no |
| 93 | `web/src/utils/api.ts` | **deleted (partial)**; deleted code | cancelDataflow; fetchDataflow, setDataflow, removeDataflow, listDataflow, runDataflow | 4: 4d904b8edc, 591041e765, 8b9c95dbce, 753c8f94e4 | +6/-5 | 4: `0aef34f679`, `c528e7b824`, `cf43e46ec8`, `eb7b95f5f1` | `c528e7b824` feat(web): corpus gaps page on the Go coverage ans, `cf43e46ec8` feat(web,settings): D24 slice A — fork dataset set | yes |
## 3. Drift detail (restore-drift column, files with real drift)

Method: for each file, `git diff -U0 fc356f03d^ fc356f03d -- <path>` (restore hunks, post-image positions) against `git diff -U0 fc356f03d HEAD -- <path>` (later hunks, old-side ranges); a later hunk counts as touching the restore when its old-side range overlaps or is adjacent (within one line) to a restore hunk, then read by eye. The script flagged 10 files; the rest of the drifting files only had hunks away from every restore hunk. Verdict words: CHANGED = later commit changed lines a restore would bring back or replace; ADJACENT = next to a restore hunk, textual merge likely clean; UNRELATED = elsewhere in the file.

Dominant drift: commit `1e3eba31db` ("refactor: centralize entitlement errors (#23035)") renamed `utility.ErrFeatureDisabled` to `license.ErrFeatureDisabled` at every preview seam. It is the only drift that changes lines a restore touches.

| File | Commit(s) | Verdict | Hunk headers (fc356f03d to HEAD) |
|---|---|---|---|
| `internal/handler/agent.go` | `1e3eba31db` | CHANGED (one line inside the `GetAgentLogs` block the restore replaces) plus import adjacency | `@@ -26,2 +26,3 @@ import (` (adds `license`), `@@ -41,3 +42,2 @@ import (` (drops `utility`), `@@ -229,3 +229,3 @@ func mapAgentError` (`errors.Is(err, license.ErrFeatureDisabled)`), `@@ -1552,3 +1548,3 @@ func (h *AgentHandler) GetAgentLogs` (the gate line). Restore hunk it meets: `@@ -1684,5 +1533,21 @@ func (h *AgentHandler) GetAgentLogs`. `44cb0253cc`: `@@ -859,5 +859,6 @@ func (h *AgentHandler) CreateAgentSession` and `@@ -869,6 +870,7 @@` (AgentVersionID field), UNRELATED. `a07464ab06`: comment hunks `@@ -964,5 +966,3 @@`, `@@ -970,7 +970,5 @@`, `@@ -1443,9 +1441,7 @@`, `@@ -1577,8 +1573,6 @@`, `@@ -1649,14 +1643,10 @@`, UNRELATED (the restore does not touch those comments). The restore's import hunks (old 31-62: `uuid`, `engine`, `ingestion`, `task`) sit beside the two import hunks above: ADJACENT. |
| `internal/handler/agent_component.go` | `1e3eba31db` | CHANGED (the gate line a restore removes) | `@@ -35,2 +35,3 @@ import (`, `@@ -48,3 +49,2 @@ import (`, `@@ -166,3 +166,3 @@ func (h *AgentHandler) DebugComponent` (restore hunk `@@ -163,0 +166,5 @@`) |
| `internal/handler/error_response_test.go` | `1e3eba31db` | ADJACENT (the line a restore re-adds, the `"debug parse"` case, is one line below the changed line) | `@@ -64,3 +64,3 @@ func TestFeatureDisabledResponses` and `@@ -93,4 +93,4 @@ func TestOpenAICompatFeatureDisabled`; restore hunk `@@ -68 +67,0 @@` |
| `internal/handler/stub.go` | `1e3eba31db`, `753c8f94e4` | UNRELATED to restore (the stub block is deleted wholesale); `runPipelinePreview` body changed | `@@ -126,3 +126,3 @@ func (h *AgentHandler) runPipelinePreview` (utility to license), `@@ -141 +141,8 @@ func parserConfigDefaultsFromRequest` (adds `recordWikiPageEditVersionEE`) |
| `internal/ingestion/component/stub.go` | `6ee93cc6db`, `cf95b32921` | ADJACENT | `@@ -41,7 +40,0 @@ func bindDocumentPreview` (the later commits removed `defaultMarkGroupMemberInactive` directly above `publishPreviewFile`; the file at HEAD has lines 41-44 as the three preview stubs only) |
| `internal/ingestion/task/stub.go` | `72ea8b06dd` | UNRELATED (additive) | `@@ -23,0 +24,3 @@ import (` (kc, knowledge_compile), `@@ -38,0 +42,7 @@ func (*PipelineExecutor) configurePreview` (`recordWikiActiveVersion`) |
| `internal/ingestion/task/pipeline_executor.go` | `4d904b8edc` (merge, lab lines), `72ea8b06dd`, `854171bd04` | ADJACENT at the import and the `inputs["kb_id"]` block, UNRELATED elsewhere | `@@ -39,0 +40 @@ import (` (adds `knowledgecompiler`, next to the `globals` import a restore re-adds, restore hunk `@@ -40 +39,0 @@`), `@@ -1504,2 +1580,5 @@ func (s *PipelineExecutor) runPipelineWithDSL` (adds `WithDatasetEmbeddingModel` right above the debug block a restore re-adds), `@@ -479,14 +480,3 @@`, `@@ -516,2 +506,11 @@`, `@@ -523,2 +522,10 @@` (`processOutput` wiki staging and `stampDocumentAvailability`), `@@ -829,2 +836,46 @@` (`recordDocumentWikiStagingVersions`), `@@ -928,2 +979,10 @@` (`reconcileDocumentCompiledProducts` tombstones), `@@ -940,2 +999,19 @@`. The restore hunks in this file are at the `Execute` branch (~371), `collectDebugOutput` (~432), `purgeRunState` (~577), `runPipelineWithDSL` (~1470-1530), `buildLogDSL` (~1604-1650), none of which a later hunk touches. The only lab-owned lines in the diff against v1.1.0 are `@@ -481,12 +481 @@ processOutput` and `@@ -1010,0 +1000,17 @@ reconcileDocumentCompiledProducts` (`git diff --numstat 43ee1ef65 HEAD` = 18/12). |
| `internal/service/agent.go` | `4d904b8edc`, `a07464ab06`, `44cb0253cc`, `6a449a876d`, `fae8c42b0a`, `1e3eba31db` | CHANGED on the two gate lines (if the gates are removed or narrowed), UNRELATED otherwise (76 hunks) | `@@ -1827 +1802 @@ func (s *AgentService) RunAgent` and `@@ -2109 +2068 @@ func (s *AgentService) RunAgent` (utility to license on `ErrFeatureDisabled`; gates are new code of fc356f03d at old 1826-1829 and 2108-2111); `@@ -1809,9 +1786,7 @@` (RunAgent doc comment next to `hasIngestionComponents`) |
| `internal/service/bot.go` | `4d904b8edc`, `a07464ab06`, `fae8c42b0a`, `1e3eba31db` | CHANGED on the gate line; ADJACENT (new `agentEmbedWebContextKey` block) | `@@ -182,3 +197,3 @@ func (s *BotService) AgentbotLogs` (`license.ErrFeatureDisabled`), `@@ -173,2 +174,16 @@ func (s *BotService) AgentbotCompletion` (adds `embedWebSessionName` just above `AgentbotLogs`); restore hunk `@@ -179 +182,4 @@` |
| `internal/service/stub.go` | `72ea8b06dd`, `854171bd04`, `6a449a876d`, `39424b685e`, `753c8f94e4`, `3b0e4d04ee` | ADJACENT (a `var additionalDatasetStructureKinds` removed directly above `IngestionPipelinePreviewEnabled`; the preview line itself is unchanged) | `@@ -322,2 +449,0 @@ func additionalBuiltinTemplates`, `@@ -335,0 +462,4 @@ func deleteEvaluationsEE`; at HEAD line 450 is still `func IngestionPipelinePreviewEnabled() bool { return false }` |
| `web/src/locales/ja.ts` | 16 upstream/lab commits (Appendix A) | UNRELATED (only a positional overlap flagged); `flow.exportJson`, `flow.viewResult`, `flow.tokenizerRequired` are absent from `ja.ts`, `en.ts`, `zh.ts` at HEAD (`grep -E "^\s+(exportJson|viewResult|tokenizerRequired|debugRunLimits):"` returns 0 in en, zh, ja, ar, de) | `@@ -2744,0 +3420,34 @@ export default {` |
| `web/src/pages/agent/index.tsx` | `2caf414455`, `3b0e4d04ee` | UNRELATED (hunks are 4 to 20 lines from the restore hunks at old 96, 132-215, 232, 303, 383) | `@@ -103 +103 @@ export default function Agent()`, `@@ -107,2 +107 @@`, `@@ -265 +264 @@` (`agentLoading`, `ownerUserId`) |
| `web/src/pages/builtin-pipeline/index.tsx` | `1780078894` | ADJACENT (back-button restructure about 20 lines from the new `PipelinePreview` slot; the slot has no pre-image to restore) | `@@ -7 +7,5 @@`, `@@ -20 +24,3 @@`, `@@ -29,12 +35,10 @@ export default function BuiltinPipelinePage` |
| `web/src/utils/api.ts` | `4d904b8edc`, `591041e765`, `8b9c95dbce`, `753c8f94e4` | UNRELATED (restore hunks `@@ -426 +425,0 @@` cancelDataflow and `@@ -507,5 +505,0 @@` dataflow block; later hunks are 20+ lines away) | `@@ -190,0 +191,2 @@`, `@@ -195,0 +198,3 @@` (lab: `git diff 43ee1ef65 HEAD` = +3/-0 at `@@ -197,0 +198,3 @@`), `@@ -218,4 +222,0 @@`, `@@ -548 +549 @@` |

Files with ancestry drift that has no hunk anywhere near a restore hunk (UNRELATED; hunk headers in Appendix B): `chunker/image_upload_test.go` (`@@ -629,0 +630,33 @@`, `898b568d65`), `chunker/register.go` (`551ef9272a`, `898b568d65`: `@@ -111,14 +112,2 @@`, `@@ -133 +122,3 @@`, `@@ -158,0 +150,16 @@`, `@@ -179,3 +186,2 @@`; the nearest is 3 lines from the restore hunk `@@ -107,12 +106,2 @@`, and the later `docxTableImageIdentity` block at `register.go:122-123,153-164` sits between the two restore sites), `knowledge_compiler/common/deps.go`, `knowledge_compiler/component_test.go`, `wiki/wiki.go` (restore hunk `@@ -638,8 +654 @@ runMap`; later hunks at 1013+ and 1588), `component/parser.go`, `component/tokenizer.go` (restore hunks at old 436, 1127, 1137; later `@@ -431,2 +423 @@` is the 2-line `Invoke` neighbour: ADJACENT), `web/src/hooks/use-agent-request.ts` (restore `@@ -95 +94,0 @@` and `@@ -1193,21 +1191,0 @@ useFetchBuiltinPipelines`; later `@@ -1159,2 +1161,2 @@`, `@@ -1165 +1167,3 @@`, `@@ -1171 +1175,2 @@`, `@@ -1176 +1181,6 @@` are 14 to 30 lines above the removed `useCancelDataflow`: ADJACENT), `web/src/pages/chunk/index.tsx` (`@@ -289 +289 @@`), `web/src/pages/dataflow-result/hooks.ts` (`@@ -139 +139 @@`, `@@ -145 +145 @@`), `web/src/services/agent-service.ts` (`@@ -256 +256,4 @@ fetchAgentLogsById`), locale files other than `ja.ts` (3 to 19 commits, mostly i18n additions).

Lab-owned lines at HEAD (exact, section 3a below): `git diff --numstat 43ee1ef65 HEAD` over all 93 paths is non-zero for 17 files only. Preview-related files among them: `task/pipeline_executor.go` (+18/-12; hunks `@@ -481,12 +481 @@ processOutput`, `@@ -1010,0 +1000,17 @@ reconcileDocumentCompiledProducts`), `service/agent.go` (+58/-19; hunks `@@ -24,0 +25,2 @@ import (`, `@@ -49,0 +52 @@ import (`, `@@ -3155,0 +3159,6 @@`, `@@ -3157,3 +3166,32 @@`, `@@ -3161,5 +3199,3 @@`, `@@ -3167,3 +3203,6 @@`, `@@ -3170,0 +3210 @@`, `@@ -3197,0 +3238,4 @@`, `@@ -3203,8 +3247,3 @@`; all in imports and the history-rendering helpers `cloneCanvasOutput`..`pythonHistoryRepr`, none within 500 lines of `IsIngestionCanvas` (1754) or the two `RunAgent` gates (1801, 2067)), `service/bot.go` (+5/-0; `@@ -39,0 +40 @@`, `@@ -52,0 +54,3 @@`, `@@ -62,0 +67 @@`, in imports and the `BotService` struct, not at `AgentbotLogs`), `web/src/utils/api.ts` (+3/-0 at `@@ -197,0 +198,3 @@`, 220+ lines from the removed dataflow block), and 13 locale files (additions only, +10 to +201, none removes a line). The lab pre-merge commits behind these (section 2, last-but-one column) are on the same paths; none of them touches a preview region.

The lab touched none of `task/debug*.go`, `handler/agent_logs_test.go`, `handler/agent_pipeline_debug_test.go` or any deleted web file (lab column is 0 for all of them). Semantic drift a restore must check (INFERRED, not read in a build): `551ef9272a` ("select chunk payload by data shape, drop output_format (#23137)") changed chunker, parser and tokenizer payload handling. The restored `BuildDebugResultDSL`/`detectFormat` (priority `chunks, json, text, html, markdown`, writes `outputs.output_format`) was written against the older payload shape. No compile or test run was done.

### 3a. Lab-owned lines at HEAD (diff against the v1.1.0 tag)

`git diff --numstat 43ee1ef65 HEAD -- <path>` for each of the 93 paths; all other paths are identical to v1.1.0 (zero lines):

| path | lines |
|---|---|
| `internal/ingestion/task/pipeline_executor.go` | +18/-12 |
| `internal/service/agent.go` | +58/-19 |
| `internal/service/bot.go` | +5/-0 |
| `web/src/locales/ar.ts` | +11/-0 |
| `web/src/locales/az.ts` | +10/-0 |
| `web/src/locales/bg.ts` | +11/-0 |
| `web/src/locales/de.ts` | +13/-0 |
| `web/src/locales/en.ts` | +177/-0 |
| `web/src/locales/fr.ts` | +13/-0 |
| `web/src/locales/it.ts` | +11/-0 |
| `web/src/locales/ja.ts` | +12/-0 |
| `web/src/locales/ko.ts` | +11/-0 |
| `web/src/locales/ru.ts` | +11/-0 |
| `web/src/locales/tr.ts` | +11/-0 |
| `web/src/locales/uz.ts` | +10/-0 |
| `web/src/locales/zh.ts` | +201/-0 |
| `web/src/utils/api.ts` | +3/-0 |

## 4. Wire

The commit did not touch routing: `git diff --stat fc356f03d^ fc356f03d -- internal/router` is empty. `fc356f03d..HEAD` changed 6 router files (`router.go`, `router_test.go`, `stub.go`, `file_commit_routes_test.go`, `fork_eval_test.go`, `fork_retrieval_test.go`; +450/-4) but not `agent_routes.go` (`git diff --stat fc356f03d HEAD -- internal/router/agent_routes.go` is empty). Every route below is registered both at `fc356f03d^` (`git grep` there: `agent_routes.go:51,57,62,79,92,113`, `router.go:214,227,610`) and at HEAD (`router.go` lines moved to the numbers in the table).

| Method and path | Handler | Registered at HEAD | Answers now (preview-related inputs) |
|---|---|---|---|
| `POST /api/v1/agents/chat/completions` (`agent_routes.go:92`) | `AgentHandler.AgentChatCompletions` (`handler/agent.go:1092`) | yes | built-in pipeline id or ingestion canvas with no channel context: `runPipelinePreview` stub, HTTP HTTP 403 with `CodeForbidden`, text of `license.ErrFeatureDisabled` (`respondFeatureDisabled`, `handler/error.go:34-39`); old behaviour at `fc356f03d^` returned `{message_id, chunks}` |
| `GET /api/v1/agents/:canvas_id/logs/:message_id` (`agent_routes.go:79`) | `GetAgentLogs` (`handler/agent.go:1528`) | yes | same 403 for pipeline canvases (`:1548`); other canvases read `runlog.Key(canvas, message)` as before |
| `POST /api/v1/agents/:canvas_id/components/:component_id/debug` (`agent_routes.go:62`) | `DebugComponent` (`handler/agent_component.go:118`) | yes | 403 for an ingestion canvas (`:166`) |
| `POST /api/v1/agents/:canvas_id/run` (`agent_routes.go:51`) | `RunAgent` (service gates at `service/agent.go:1801`, `:2067`) | yes | dataflow canvas or ingestion components: `ErrFeatureDisabled`; the handler calls `respondFeatureDisabled` first (`handler/agent.go:463`), so HTTP 403 with `CodeForbidden` |
| `GET /api/v1/agentbots/:agent_id/logs/:message_id` (`router.go:242`) | `BotHandler.GetAgentbotLogs` (`handler/bot.go:251`) | yes | `AgentbotLogs` returns `CodeForbidden` (`service/bot.go:197-199`); the handler writes it with `common.RespondError`, which is HTTP 200 with the application code (`handler/bot.go:272-275`, `common/response.go:56-58`), so unlike the other four this is NOT an HTTP 403 |
| `POST /api/v1/tasks/:session_id/cancel` (`router.go:649`, `agent_routes.go:113`) | `CancelSessionRun` (`handler/agent.go:536`) | yes, unchanged | session-scoped; the removed web cancel passed the preview `message_id` here (`useCancelCurrentDataflow`, `fc356f03d^`), which is not a session id (INFERRED: no session row exists for a preview run) |
| `GET /api/v1/agents/download` (`agent_routes.go:57`) | `DownloadAgentFile` | yes | used by the removed result view: `api.downloadFile + ?id=&created_by=` (`fc356f03d^:web/src/components/document-preview/hooks.ts`) |
| `POST /api/v1/agents/:canvas_id/upload` (`router.go:255`, beta-auth group) | `UploadAgentFile` | yes | the run sheet's uploader reused `FileUploadDirectUpload` from `pages/agent/debug-content/uploader` (not removed); URL `api.ts:416` |
| `GET /api/v1/pipelines`, `GET /api/v1/pipelines/:id` (`router.go:663-664`) | `PipelineHandler.ListPipelines`/`GetPipeline` (`handler/pipeline.go:63,84`) | yes | unchanged; `filterLicensedPipelines` is the identity |
| `/v1/dataflow/{get,set,rm,list,run}` | none | not registered at `fc356f03d^` or HEAD | web-only dead endpoints (C7) |

Web service URLs removed from `web/src/utils/api.ts` (6 lines, `git show fc356f03d -- web/src/utils/api.ts`): `cancelDataflow: (id) => ${restAPIv1}/tasks/${id}/cancel`; `fetchDataflow: ${webAPI}/dataflow/get/${id}`; `setDataflow: ${webAPI}/dataflow/set`; `removeDataflow: ${webAPI}/dataflow/rm`; `listDataflow: ${webAPI}/dataflow/list`; `runDataflow: ${webAPI}/dataflow/run`. The actual run used `api.agentChatCompletion` (`${restAPIv1}/agents/chat/completions`, still at `api.ts:392`) via SSE (`use-run-dataflow.ts`, body `{agent_id, query:'', 'openai-compatible': false, session_id: null, files:[fileResponseData.file]}`), the log poll used `useFetchMessageTrace` to `api.trace` (`agents/${id}/logs/${messageId}`, `api.ts:398`, still present). The `files: [[{...}]]` 2D shape is still accepted by `agentFiles.UnmarshalJSON` (`handler/agent.go:996-1011`).

## 5. Production counterpart (read-only)

Method: `diff <(git -C ragflow_go show fc356f03d^:<path>) /home/jo/rf/ragflow_p1/<path> | grep -c '^[<>]'`. 0 = identical.

Web, files a restore would bring back (deleted at the commit):

| Path | In prod | Difference vs `fc356f03d^` |
|---|---|---|
| `web/src/pages/agent/hooks/use-cancel-dataflow.ts` | yes | 0 lines |
| `web/src/pages/agent/hooks/use-download-output.ts` | yes | 0 |
| `web/src/pages/agent/hooks/use-fetch-pipeline-log.ts` | yes | 0 |
| `web/src/pages/agent/hooks/use-run-dataflow.ts` | yes | 0 |
| `web/src/pages/agent/pipeline-log-sheet/index.tsx` | yes | 0 |
| `web/src/pages/agent/pipeline-log-sheet/dataflow-timeline.tsx` | yes | 5 (prod renders `x.datetime`, not `formatDate(x.timestamp * 1000)`, and drops the `[WARN]` colour class) |
| `web/src/pages/agent/pipeline-run-sheet/index.tsx` | yes | 0 |
| `web/src/pages/agent/pipeline-run-sheet/uploader.tsx` | yes | 0 |
| `web/src/pages/agent/utils/debug-run-limits.ts` | yes | 20 (prod `debugRunLimitsTooltipKey(isGo, isPipeline)`; lab was `(isPipeline)`) |
| `web/src/pages/agent/utils/debug-run-limits.test.ts` | yes | 16 |
| `web/src/services/dataflow-service.ts` | yes | 0 |

Web files modified at the commit (prod vs the whole file at `fc356f03d^`; large counts mean prod diverges for other reasons, not about the restore hunks): `components/document-preview/hooks.ts` 139, `hooks/use-agent-request.ts` 658, `pages/agent/index.tsx` 330, `pages/agent/flow-tooltip.tsx` 0, `pages/chunk/index.tsx` 610, `pages/dataflow-result/constant.ts` 0, `hooks.ts` 55, `index.tsx` 58, `interface.ts` 0, `services/agent-service.ts` 55, `utils/api.ts` 135, `locales/config.ts` 31, locales: ar 156, bg 92, de 99, en 1163, fr 150, it 140, ja 142, ko 1667, ru 103, tr 883, zh 1274. Absent in prod: `web/src/locales/az.ts`, `uz.ts`, `web/src/pages/builtin-pipeline/index.tsx`, `web/src/ee-stub/constants/feature-flags.ts`. The three web ee-stubs and `view.tsx` are new at the commit, so there is nothing to compare. Prod gates the debug tooltip on `useIsGoBackend()` (`debug-run-limits.ts` in prod, header comment); prod's web serves both a Python and a Go backend.

Go: `/home/jo/rf/ragflow_p1/internal/ingestion/task/` has `debug.go`, `debug_log_sink.go`, `debug_log_sink_test.go`, `debug_pages_integration_test.go`, `debug_result_dsl.go`, `debug_result_dsl_test.go`, `debug_test.go`, `pipeline_executor_persist_test.go` (answer: yes, they exist). Difference vs `fc356f03d^`: `debug.go` 1 line (a blank), `debug_pages_integration_test.go` 11, `pipeline_executor_persist_test.go` 21, `debug_result_dsl.go` 85, `debug_test.go` 53, `debug_result_dsl_test.go` 168, `debug_log_sink.go` 307, `debug_log_sink_test.go` 459. Prod's `debug_log_sink.go` lacks `DebugResultKey` and `maxResultBytes` (`grep -c` = 0) and `debug_result_dsl.go` lacks `includeOutputs`, and has a `funcStore` adapter that `fc356f03d^` lacks: prod's files are a different (apparently earlier, INFERRED from the missing symbols) revision. Prod `internal/handler/agent.go:587` still defines `runCanvasPipelineDebug`. `internal/agent/runlog` is absent in prod. Other prod Go counterparts: `handler/agent_pipeline_debug_test.go` 0 lines different, `pipeline/parser_page_cap.go` 0, `globals/globals.go` 8, `tokenizer_nonpersist_test.go` 5, `handler/agent_logs_test.go` 194, `handler/agent.go` 1064, `task/pipeline_executor.go` 1117, `chunker/image_upload_test.go` 346. Python: `api/apps/canvas_app.py:225-227` (`Pipeline(..., doc_id=CANVAS_DEBUG_DOC_ID, ...)`, `queue_dataflow`), `api/apps/restful_apis/agent_api.py:1719`.

## 6. Tests

Method: `git diff fc356f03d^ fc356f03d -- <test file> | grep '^-func Test'` for every test file in the stat; descriptions from the doc comment above each function at `fc356f03d^`. Build tags read from the `fc356f03d^` file head: only `internal/ingestion/task/debug_pages_integration_test.go` carries a non-default tag, `//go:build integration` (line 1). No deleted test carries `e2e` or `manual`. All other deleted tests are unit tier (no tag).

`internal/handler/agent_logs_test.go` (deleted file):
- `TestParseAgentLogs`: the Redis payload array `[{component_id, trace}]` is returned as-is, empty or corrupt becomes `{}` (ordinary agent behaviour, not preview-only).
- `TestGetAgentLogs_E2EViaMiniredis`: auth, canvas access, Redis fetch and response shape over miniredis.
- `TestGetAgentLogs_EndSignalCompletion`: response ends with an `END` element whose first trace message is non-empty, byte for byte.
- `TestGetAgentLogs_MergesSeparateResultPayload`: `-result` key merged into the END marker on read.
- `TestPersistAgentToolInvocations_UsesAgentNodeAndExistingLogShape`: tool traces appended under the agent node into the existing log (ordinary agent behaviour).
- `TestRespondWithDebugResult_Shape`: `data` carries `message_id` and `chunks`, empty chunks stay `[]`.
- `TestRespondWithDebugResult_ErrorOmitsData`: error response has no data.
- `TestRunCanvasPipelineDebug_ErrorStillExposesMessageID`: a failing executor still yields a result with the message id and a flushed END log.
- `TestRunCanvasPipelineDebug_WiresMessageIDAndLog`: fake executor progress ends up as the `[{component_id, trace}]` array under the sink.
- `TestRunCanvasPipelineDebug_WriteThenReadViaMiniredis`: write under `{canvas}-{message}-logs`, then read back through the handler.

`internal/handler/agent_pipeline_debug_test.go` (deleted): `TestAgentChatCompletions_DataFlowReturnsChunks`: chat/completions serves the dataflow dry run inline with chunks.

`internal/ingestion/component/chunker/image_upload_test.go` (modified): `TestImageUploadDecorator_DebugSkipsUpload` (empty kb_id: no MinIO upload, raw image bytes dropped); `TestImageUploadDecorator_DebugCapsChunks` (`debug_chunk_cap` truncates to the leading N chunks).

`internal/ingestion/component/tokenizer_nonpersist_test.go` (deleted): `TestTokenizerComponent_DebugSkipsEmbedding` (kb_id empty: no embedding, no embedder resolved).

`internal/ingestion/component/globals/globals_test.go` (modified): `TestDebugChunkCap_DefaultZero`, `TestDebugChunkCap_ReadsFromGlobals` (int, int64, float64), `TestSeedIngestionGlobals_PicksUpDebugChunkCap`.

`internal/ingestion/task/debug_test.go` (deleted): `TestNewDebugTaskContext_InjectsDebugID` (fresh doc id, empty KB); `TestExecute_DebugViaEntry` (debug context runs through `Execute`, returns chunks, persists nothing); `TestExecute_DebugViaEntryPurgesRunState`; `TestInjectDebugPageCap` (cap lands at `ParserConfig[cpnID][family]["pages"]` via override_params); `TestInjectDebugChunkCap` (cap on run inputs, explicit value respected); `TestExecute_DebugViaEntry_NoKnowledgeCompilePublish` (no dataset rebuild or notification); `TestWarnUnknownComponentParamsDetectsUnknownCPNFromEnvelope` (enveloped DSL, ordinary executor code); `TestBuildDebugResultDSL_Envelope` (envelope unwrapped before reading components).

`internal/ingestion/task/debug_log_sink_test.go` (17 tests deleted, helper types kept): `TestDebugLogSink_RecordsTraceAndEndMarker`, `_ErrorPrefix` ([ERROR] prefix, END carries the error), `_OnComponentTotalIsNoOp`, `TestPipelineExecutor_DebugRunWritesLogViaSink`, `_RealPipeline_EachComponentTraceHasStartedAndDone`, `_RealPipeline_EndMarkerCarriesDSL`, `_RealPipeline_EndMarkerDSLShowsChunks`, `_EndMessageFallsBackWithoutRunOutput`, `_ElapsedTimeIsInSeconds`, `_TimestampIsInSeconds`, `_RespectsCaps`, `_PayloadHardCap` (1 MiB), `_PayloadHardCapEscapedMessages`, `_EndOutputSurvivesTimelineTrim`, `TestBuildDebugResultPayloadCompactsOversizedDSL`, `TestBuildDebugResultPayloadPreservesLargeEndMessage`, `TestDebugLogSink_LargeResultDoesNotDropComponents`. HEAD keeps `traceStubComponent` and `traceChunkComponent` (`debug_log_sink_test.go:25,31`), used by `pipeline_executor_test.go:1385,1388`.

`internal/ingestion/task/debug_pages_integration_test.go` (deleted, tag `integration`): `TestExecute_DebugViaEntry_HonorsPagesCap_Integration` (page cap reaches the deepdoc PDF parser through override_params).

`internal/ingestion/task/debug_result_dsl_test.go` (deleted): `TestBuildDebugResultDSL`, `_NestedState` (outputs under `output["state"][id]`), `TestLookupComponentOutput`, `TestDeepCopyStrip_StripsVectorsFromMapSlice`, `TestDeepCopy_MapSliceIsDeep`, `TestDetectFormat_Priority`, `TestPythonTypeName`, `TestBuildDebugResultDSL_IncludeOutputs` (persisted log carries the definition only), `_StripsPreExistingOutputs`.

`internal/ingestion/task/pipeline_executor_persist_test.go` (deleted): `TestExecute_DebugSkipsPipelineLog` (no pipeline log, no index insert), `TestExecute_DebugReturnsChunks`.

`internal/ingestion/task/pipeline_executor_test.go` (modified): `TestNewPipelineExecutor_AcceptsDebugTaskContext` (empty KB.ID valid), `TestBuildLogDSL_PreviewKeepsOutputs` (ResultSink gets the full DSL while the persisted DSL stays definition-only).

`internal/ingestion/pipeline/parser_page_cap_test.go` (modified): `TestBuildParserPageCapOverride` (inject, respect existing, unknown family, no parser).

`internal/ingestion/component/knowledge_compiler/component_test.go` (modified): `TestKnowledgeCompiler_Wiki_DebugRunWithoutDataset` (no kb_id: cache-less MAP, no strict-scope failure).

`internal/handler/error_response_test.go` (modified): the `"debug parse"` case of `TestFeatureDisabledResponses` (`respondWithDebugResult(c, nil, err)`).

Web: `web/src/pages/agent/utils/debug-run-limits.test.ts` (deleted): `debugRunLimitsTooltipKey(true)` is `'flow.debugRunLimits'`, `(false)` is `null`.

Tests added by the commit: `runlog_test.go` `TestStorageContract`; `service/agent_draft_gate_test.go` `TestRunAgentResolvesVersionBeforeInspectingDraft`; `handler/agent_draft_gate_test.go` `TestOpenAICompatibleRunIgnoresDraftPreviewClassification`; `component/empty_scope_stub_test.go` `TestEmbeddingRequiresKnowledgebaseScope` and `wiki/empty_scope_stub_test.go` `TestVersionedMapRequiresScope` (both `//go:build !ee`). Those two pin the stub behaviour and would be replaced by a restore of the seams they guard.

## 7. Sibling sweep (HEAD, non-test)

Commands: `git grep -n -E 'IsDebug\(\)|CANVAS_DEBUG|debug_log|pipeline_log|dataflow|DebugLogKey|DebugResultKey|DebugLogTTL|BuildDebugResultDSL|NewDebugTaskContext|NewDebugLogSink|MergeDebugResultPayload|debug_chunk_cap|DebugChunkCap|ResultSink|runlog\.' -- internal ':!*_test.go'` (120 hits; `internal/harness/*` and the deleted-file names `internal/ingestion/task/debug*` were filtered out afterwards with `grep -v -E '^internal/(harness|ingestion/task/debug)'`) and `git grep -n -E 'IsDebug\(\)|CANVAS_DEBUG|debug_log|pipeline_log|dataflow' -- web/src ':!*.test.ts*' ':!web/src/locales'` (44 hits). Almost all hits are the unrelated column `pipeline_log_id` (dao, entity, service ingestion-log code), the `dataflow_canvas` category string, template JSON, and prose. Readers that still depend on preview-shaped data:

- **Redis `<canvas>-<message>-logs`**: read by `handler/agent.go:1561` (`GetAgentLogs`, via `runlog.Key`) and `service/bot.go:200` (`AgentbotLogs`). Written at HEAD only by `persistAgentToolInvocations` (`handler/agent.go:1472-1514`, ordinary agent tool traces, with `runlog.TTL`). With `mergePipelinePreviewResult` a no-op there is no writer of preview timelines.
- **Redis `<canvas>-<message>-result`** (old `DebugResultKey`): no reader and no writer at HEAD (`git grep -n '"-result"\|DebugResultKey' -- internal` finds nothing outside the deleted files).
- **`handler/agent.go:996-1011`**: comment and `agentFiles.UnmarshalJSON` accept the 2D `files: [[{...}]]` shape that only the removed `use-run-dataflow.ts` sent. Reader of the preview wire shape, still live.
- **`handler/agent_webhook.go:168`**: rejects `dataflow_canvas` for webhooks ("Dataflow can not be triggered by webhook."). Independent of preview.
- **`internal/utility/truncate.go:25`**: comment still names `internal/ingestion/task/debug_log_sink.go` as a former duplicate (stale after the deletion; not a reader).
- **`internal/agent/canvas/node_body.go:272`**: comment about the "dataflow-result UI" per-node timing; the stamps `_elapsed_time`/`_created_time` it emits are what the restored `bookkeepingKeys` copy.
- **`internal/ingestion/task/pipeline_executor.go:129,365`**: `IsDebug()` stub reads (section 1). `:1478`: `canvas.CanvasCategory == "dataflow_canvas"` is the versioned-DSL loader, not preview.
- **Web**: `web/src/hooks/use-agent-request.ts:675` `useFetchMessageTrace` (still used by `pages/agent/log-sheet/workflow-timeline.tsx:107` and `webhook-sheet/timeline.tsx:107`, the ordinary run and webhook logs; the removed preview log sheet used the same hook); `web/src/pages/dataflow-result/hooks.ts:265-268` reads `output_format` for the dataset-result summary (not preview); `web/src/components/originui/timeline.tsx:4` imports `TimelineNodeType` from `dataflow-result/constant`; `web/src/utils/llm-util.ts:228` literal `'/v1/dataflow/set'`.
- **Lab DB or schema**: none reads preview data.

Completeness: a missed reader would build the key by hand instead of calling `runlog.Key`. `git grep -n -F -e '-logs"' -e '-logs' HEAD -- internal ':!*_test.go'` finds only `internal/agent/runlog/runlog.go:26` (the one definition) and an unrelated comment at `knowledge_compiler/component.go:146`; `git grep -n -E 'DebugResultKey|-result"' HEAD -- internal ':!*_test.go'` is empty. Vision-sidecar Python readers are listed in C6 and were not traced.

## Appendix A. Ancestry-path commits per file (drift)

Source: `/usr/bin/git log --ancestry-path --format='%h %s' fc356f03d..HEAD -- <path>`, subject truncated to 100 characters.

**internal/handler/agent.go** (3)
- `a07464ab06` docs: drop stale Python tree references from Go comments (#23300)
- `44cb0253cc` Agent session stored dsl to version_id (#23081)
- `1e3eba31db` refactor: centralize entitlement errors (#23035)

**internal/handler/agent_component.go** (1)
- `1e3eba31db` refactor: centralize entitlement errors (#23035)

**internal/handler/error_response_test.go** (1)
- `1e3eba31db` refactor: centralize entitlement errors (#23035)

**internal/handler/stub.go** (2)
- `1e3eba31db` refactor: centralize entitlement errors (#23035)
- `753c8f94e4` ee-sync:  make wiki page version history an enterprise-only feature (#22995)

**internal/ingestion/component/chunker/image_upload_test.go** (1)
- `898b568d65` fix(parser): use cell-local context for DOCX table images (#22991)

**internal/ingestion/component/chunker/register.go** (2)
- `551ef9272a` refactor(ingestion): select chunk payload by data shape, drop output_format (#23137)
- `898b568d65` fix(parser): use cell-local context for DOCX table images (#22991)

**internal/ingestion/component/knowledge_compiler/common/deps.go** (1)
- `f323f20939` fix: replace stale Wiki page content (#23163)

**internal/ingestion/component/knowledge_compiler/component_test.go** (3)
- `f323f20939` fix: replace stale Wiki page content (#23163)
- `551ef9272a` refactor(ingestion): select chunk payload by data shape, drop output_format (#23137)
- `854171bd04` fix: align shared knowledge base access (#23122)

**internal/ingestion/component/knowledge_compiler/wiki/wiki.go** (1)
- `f323f20939` fix: replace stale Wiki page content (#23163)

**internal/ingestion/component/parser.go** (3)
- `551ef9272a` refactor(ingestion): select chunk payload by data shape, drop output_format (#23137)
- `d036516df3` fix(parser): support remove_toc in EPUBParser (#22123)
- `898b568d65` fix(parser): use cell-local context for DOCX table images (#22991)

**internal/ingestion/component/stub.go** (2)
- `6ee93cc6db` Fix: model flip in extractor (#23100)
- `cf95b32921` Fix: failover precise flip stub for CE (#23020)

**internal/ingestion/component/tokenizer.go** (1)
- `551ef9272a` refactor(ingestion): select chunk payload by data shape, drop output_format (#23137)

**internal/ingestion/task/pipeline_executor.go** (3)
- `4d904b8edc` merge: WP17 upstream v1.1.0 (tag 43ee1ef65) into the lab
- `72ea8b06dd` feat(ee-sync): version of wiki page regeneration (#23136)
- `854171bd04` fix: align shared knowledge base access (#23122)

**internal/ingestion/task/stub.go** (1)
- `72ea8b06dd` feat(ee-sync): version of wiki page regeneration (#23136)

**internal/service/agent.go** (6)
- `4d904b8edc` merge: WP17 upstream v1.1.0 (tag 43ee1ef65) into the lab
- `a07464ab06` docs: drop stale Python tree references from Go comments (#23300)
- `44cb0253cc` Agent session stored dsl to version_id (#23081)
- `6a449a876d` perf: optimize ACL permission queries (#23101)
- `fae8c42b0a` fix: make web embed sessions read-only in history (#23073)
- `1e3eba31db` refactor: centralize entitlement errors (#23035)

**internal/service/bot.go** (4)
- `4d904b8edc` merge: WP17 upstream v1.1.0 (tag 43ee1ef65) into the lab
- `a07464ab06` docs: drop stale Python tree references from Go comments (#23300)
- `fae8c42b0a` fix: make web embed sessions read-only in history (#23073)
- `1e3eba31db` refactor: centralize entitlement errors (#23035)

**internal/service/stub.go** (6)
- `72ea8b06dd` feat(ee-sync): version of wiki page regeneration (#23136)
- `854171bd04` fix: align shared knowledge base access (#23122)
- `6a449a876d` perf: optimize ACL permission queries (#23101)
- `39424b685e` fix: list owner models through access user (#23063)
- `753c8f94e4` ee-sync:  make wiki page version history an enterprise-only feature (#22995)
- `3b0e4d04ee` feat: align tenant model defaults and resource access (#22993)

**web/src/hooks/use-agent-request.ts** (3)
- `44cb0253cc` Agent session stored dsl to version_id (#23081)
- `7697b394ec` Feat: Rewrite the home page based on the new design drafts. (#23068)
- `3b0e4d04ee` feat: align tenant model defaults and resource access (#22993)

**web/src/locales/ar.ts** (2)
- `4d904b8edc` merge: WP17 upstream v1.1.0 (tag 43ee1ef65) into the lab
- `8252d819aa` Refactor: settings to configuration (#23029)

**web/src/locales/az.ts** (3)
- `a21c3efdb0` feat(syncer): keep the DingTalk AI Table connector (WP17 U7, PLAN D7)
- `4d904b8edc` merge: WP17 upstream v1.1.0 (tag 43ee1ef65) into the lab
- `8252d819aa` Refactor: settings to configuration (#23029)

**web/src/locales/bg.ts** (3)
- `a21c3efdb0` feat(syncer): keep the DingTalk AI Table connector (WP17 U7, PLAN D7)
- `4d904b8edc` merge: WP17 upstream v1.1.0 (tag 43ee1ef65) into the lab
- `8252d819aa` Refactor: settings to configuration (#23029)

**web/src/locales/de.ts** (3)
- `a21c3efdb0` feat(syncer): keep the DingTalk AI Table connector (WP17 U7, PLAN D7)
- `4d904b8edc` merge: WP17 upstream v1.1.0 (tag 43ee1ef65) into the lab
- `8252d819aa` Refactor: settings to configuration (#23029)

**web/src/locales/en.ts** (19)
- `a21c3efdb0` feat(syncer): keep the DingTalk AI Table connector (WP17 U7, PLAN D7)
- `4d904b8edc` merge: WP17 upstream v1.1.0 (tag 43ee1ef65) into the lab
- `966011e915` Stop polling chunk writes and map missing chunks to 404 (#23303)
- `c56fe68479` Feat: Split the account page into profile and preference pages. (#23304)
- `35b616ea8c` feat(agent): add SearchApi search tool (#23212)
- `89d28db59b` feat(web): add model-type filter to model settings sidebar (#23181)
- `9819205729` Make chunk editor aware of asynchronous writes (#23166)
- `d6b645987f` Feat: Add a legend and a full-screen zoom feature to the artifacts graph. (#23168)
- `a67d0ee4a4` fix(web): land setting-model on default view and rename label to LLM Model (#23165)
- `29eb6d3da4` feat: add Scaleway as a model provider (#22921)
- `cb516328cf` feat(syncer): add OAuth 2.0 client credentials auth to the REST API data source (#23093)
- `a5c8113f73` Feat:  Supports previewing EML, HTML, and TIF files. (#23120)
- `25fc268687` Feat: Set a maximum width for the chat (#23103)
- `f6d5251334` Feat: Add icons to the submenus of the global menu on the left. (#23075)
- `7697b394ec` Feat: Rewrite the home page based on the new design drafts. (#23068)
- `bdbae3b045` feat(agent): add Datacircle tool for GTM API plans and prices (#22367)
- `8252d819aa` Refactor: settings to configuration (#23029)
- `eba80366e3` feat(connector): add Mayday knowledge base data source (#22949)
- `3abd68e69a` Fix: drop the agentic mode description from the reasoning selector (#22989)

**web/src/locales/fr.ts** (4)
- `a21c3efdb0` feat(syncer): keep the DingTalk AI Table connector (WP17 U7, PLAN D7)
- `4d904b8edc` merge: WP17 upstream v1.1.0 (tag 43ee1ef65) into the lab
- `8252d819aa` Refactor: settings to configuration (#23029)
- `eba80366e3` feat(connector): add Mayday knowledge base data source (#22949)

**web/src/locales/it.ts** (3)
- `a21c3efdb0` feat(syncer): keep the DingTalk AI Table connector (WP17 U7, PLAN D7)
- `4d904b8edc` merge: WP17 upstream v1.1.0 (tag 43ee1ef65) into the lab
- `8252d819aa` Refactor: settings to configuration (#23029)

**web/src/locales/ja.ts** (16)
- `a21c3efdb0` feat(syncer): keep the DingTalk AI Table connector (WP17 U7, PLAN D7)
- `4d904b8edc` merge: WP17 upstream v1.1.0 (tag 43ee1ef65) into the lab
- `966011e915` Stop polling chunk writes and map missing chunks to 404 (#23303)
- `b47e134073` feat(i18n): add Japanese translations for model provider settings (#23200)
- `79b9893fa0` feat(i18n): add Japanese translations for flow validation messages (#23204)
- `9b0d8c8a22` feat(i18n): add Japanese translations for chat web search settings (#23207)
- `88376b5723` feat(i18n): add Japanese translations for knowledge compilation (#23206)
- `62da83fd33` feat(i18n): add Japanese translations for flow version history and webhooks (#23205)
- `f62f4d1d78` feat(i18n): add Japanese translations for dataset details (#23208)
- `c526bb04bf` feat(i18n): add Japanese translations for common UI, home and sidebar (#23210)
- `d8b3e36b27` feat(i18n): add Japanese translations for ingestion progress (#23209)
- `29faed738a` feat(i18n): add Japanese translations for dataset configuration and skills (#23211)
- `d2d2be6ea2` feat(i18n): add Japanese translations for agent flow components (part 1) (#23201)
- `3f4aeedb18` feat(i18n): add Japanese translations for data source fields (part 1) (#23195)
- `5a710b3103` feat(i18n): add Japanese translations for GPUStack settings (#23096)
- `8252d819aa` Refactor: settings to configuration (#23029)

**web/src/locales/ko.ts** (4)
- `a21c3efdb0` feat(syncer): keep the DingTalk AI Table connector (WP17 U7, PLAN D7)
- `4d904b8edc` merge: WP17 upstream v1.1.0 (tag 43ee1ef65) into the lab
- `8252d819aa` Refactor: settings to configuration (#23029)
- `3abd68e69a` Fix: drop the agentic mode description from the reasoning selector (#22989)

**web/src/locales/ru.ts** (3)
- `a21c3efdb0` feat(syncer): keep the DingTalk AI Table connector (WP17 U7, PLAN D7)
- `4d904b8edc` merge: WP17 upstream v1.1.0 (tag 43ee1ef65) into the lab
- `8252d819aa` Refactor: settings to configuration (#23029)

**web/src/locales/tr.ts** (4)
- `a21c3efdb0` feat(syncer): keep the DingTalk AI Table connector (WP17 U7, PLAN D7)
- `4d904b8edc` merge: WP17 upstream v1.1.0 (tag 43ee1ef65) into the lab
- `8252d819aa` Refactor: settings to configuration (#23029)
- `3abd68e69a` Fix: drop the agentic mode description from the reasoning selector (#22989)

**web/src/locales/uz.ts** (3)
- `a21c3efdb0` feat(syncer): keep the DingTalk AI Table connector (WP17 U7, PLAN D7)
- `4d904b8edc` merge: WP17 upstream v1.1.0 (tag 43ee1ef65) into the lab
- `8252d819aa` Refactor: settings to configuration (#23029)

**web/src/locales/zh.ts** (19)
- `a21c3efdb0` feat(syncer): keep the DingTalk AI Table connector (WP17 U7, PLAN D7)
- `4d904b8edc` merge: WP17 upstream v1.1.0 (tag 43ee1ef65) into the lab
- `966011e915` Stop polling chunk writes and map missing chunks to 404 (#23303)
- `c56fe68479` Feat: Split the account page into profile and preference pages. (#23304)
- `35b616ea8c` feat(agent): add SearchApi search tool (#23212)
- `89d28db59b` feat(web): add model-type filter to model settings sidebar (#23181)
- `9819205729` Make chunk editor aware of asynchronous writes (#23166)
- `d6b645987f` Feat: Add a legend and a full-screen zoom feature to the artifacts graph. (#23168)
- `a67d0ee4a4` fix(web): land setting-model on default view and rename label to LLM Model (#23165)
- `591041e765` Feat: Bind data to the 'recents' module on the home page. (#23158)
- `cb516328cf` feat(syncer): add OAuth 2.0 client credentials auth to the REST API data source (#23093)
- `a5c8113f73` Feat:  Supports previewing EML, HTML, and TIF files. (#23120)
- `25fc268687` Feat: Set a maximum width for the chat (#23103)
- `f6d5251334` Feat: Add icons to the submenus of the global menu on the left. (#23075)
- `7697b394ec` Feat: Rewrite the home page based on the new design drafts. (#23068)
- `bdbae3b045` feat(agent): add Datacircle tool for GTM API plans and prices (#22367)
- `8252d819aa` Refactor: settings to configuration (#23029)
- `eba80366e3` feat(connector): add Mayday knowledge base data source (#22949)
- `3abd68e69a` Fix: drop the agentic mode description from the reasoning selector (#22989)

**web/src/pages/agent/index.tsx** (2)
- `2caf414455` fix: align shared resource ownership (#23159)
- `3b0e4d04ee` feat: align tenant model defaults and resource access (#22993)

**web/src/pages/builtin-pipeline/index.tsx** (1)
- `1780078894` Fix: Upon returning to the dataset details page from the chunk page, the "back" button is no longer 

**web/src/pages/chunk/index.tsx** (1)
- `d5c56358c0` Fix: Code in Markdown files is difficult to see on the chunk page when in light mode. (#23113)

**web/src/pages/dataflow-result/hooks.ts** (2)
- `966011e915` Stop polling chunk writes and map missing chunks to 404 (#23303)
- `9819205729` Make chunk editor aware of asynchronous writes (#23166)

**web/src/services/agent-service.ts** (1)
- `44cb0253cc` Agent session stored dsl to version_id (#23081)

**web/src/utils/api.ts** (4)
- `4d904b8edc` merge: WP17 upstream v1.1.0 (tag 43ee1ef65) into the lab
- `591041e765` Feat: Bind data to the 'recents' module on the home page. (#23158)
- `8b9c95dbce` fix(admin): use plural path for admin list resources endpoint (#23023)
- `753c8f94e4` ee-sync:  make wiki page version history an enterprise-only feature (#22995)

## Appendix B. Hunk headers for drifting files

Source: `git diff -U0 fc356f03d HEAD -- <path>` (drift) and `git diff -U0 fc356f03d^ fc356f03d -- <path>` (restore hunks). Overlap rule: a drift hunk is flagged when its old-side line range overlaps or is adjacent (one line) to the new-side range of a restore hunk. Locale files: hunk counts and flags only (the restore hunks there are 3 to 5 removed lines inside the `flow` block; the removed keys are `flow.tokenizerRequired`, `flow.exportJson`, `flow.viewResult` in all locales and `flow.debugRunLimits` in en, zh, az, ko).

**internal/handler/agent.go** (11 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -26,0 +27 @@ import (`; `@@ -42 +42,0 @@ import (`; `@@ -230 +230 @@ func mapAgentError(err error) (common.ErrorCode, string) {`; `@@ -860,3 +860,4 @@ func (h *AgentHandler) CreateAgentSession(c *gin.Context) {`; `@@ -870,4 +871,5 @@ func (h *AgentHandler) CreateAgentSession(c *gin.Context) {`; `@@ -965,3 +967 @@ func (h *AgentHandler) DeleteAgentSession(c *gin.Context) {`; `@@ -971,5 +971,3 @@ func (h *AgentHandler) DeleteAgentSession(c *gin.Context) {`; `@@ -1444,7 +1442,5 @@ func (h *AgentHandler) TestDBConnection(c *gin.Context) {`; `@@ -1553 +1549 @@ func (h *AgentHandler) GetAgentLogs(c *gin.Context) {`; `@@ -1578,6 +1574,4 @@ func (h *AgentHandler) GetAgentLogs(c *gin.Context) {`; `@@ -1650,12 +1644,8 @@ func (h *AgentHandler) checkCanvasAccessForHandler(c *gin.Context, canvasID stri`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -32 +31,0 @@ import (`; `@@ -35,0 +35 @@ import (`; `@@ -38 +37,0 @@ import (`; `@@ -40 +38,0 @@ import (`; `@@ -42 +39,0 @@ import (`; `@@ -75,0 +73,4 @@ type chatAgentService interface {`; `@@ -77,0 +79 @@ type AgentHandler struct {`; `@@ -88,5 +90,2 @@ type AgentHandler struct {`; `@@ -96,12 +94,0 @@ type AgentHandler struct {`; `@@ -113 +100 @@ func NewAgentHandler(ctx context.Context, agentService *service.AgentService, fi`; `@@ -120,8 +106,0 @@ func NewAgentHandler(ctx context.Context, agentService *service.AgentService, fi`; `@@ -128,0 +108,2 @@ func NewAgentHandler(ctx context.Context, agentService *service.AgentService, fi`; `@@ -139,3 +120,2 @@ func (h *AgentHandler) WithRedisGetter(f func(ctx context.Context, key string) (`; `@@ -146,8 +125,0 @@ func (h *AgentHandler) WithRedisStore(s task.DebugLogStore) *AgentHandler {`; `@@ -557,112 +528,0 @@ func readUserInput(c *gin.Context) (string, error) {`; `@@ -1307,15 +1167,8 @@ func (h *AgentHandler) AgentChatCompletions(c *gin.Context) {`; `@@ -1324,3 +1176,0 @@ func (h *AgentHandler) AgentChatCompletions(c *gin.Context) {`; `@@ -1626 +1476 @@ func (h *AgentHandler) persistAgentToolInvocations(ctx context.Context, canvasID`; `@@ -1661 +1511 @@ func (h *AgentHandler) persistAgentToolInvocations(ctx context.Context, canvasID`; `@@ -1668 +1518 @@ func (h *AgentHandler) persistAgentToolInvocations(ctx context.Context, canvasID`; `@@ -1672,11 +1522,10 @@ func (h *AgentHandler) persistAgentToolInvocations(ctx context.Context, canvasID`; `@@ -1684,5 +1533,21 @@ func (h *AgentHandler) GetAgentLogs(c *gin.Context) {`; `@@ -1691,3 +1556,11 @@ func (h *AgentHandler) GetAgentLogs(c *gin.Context) {`; `@@ -1696,5 +1569,2 @@ func (h *AgentHandler) GetAgentLogs(c *gin.Context) {`
  - flagged as overlapping/adjacent: `@@ -1553 +1549 @@ func (h *AgentHandler) GetAgentLogs(c *gin.Context) {` vs `@@ -1684,5 +1533,21 @@ func (h *AgentHandler) GetAgentLogs(c *gin.Context) {`

**internal/handler/agent_component.go** (3 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -35,0 +36 @@ import (`; `@@ -49 +49,0 @@ import (`; `@@ -167 +167 @@ func (h *AgentHandler) DebugComponent(c *gin.Context) {`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -47,0 +48,2 @@ import (`; `@@ -163,0 +166,5 @@ func (h *AgentHandler) DebugComponent(c *gin.Context) {`
  - flagged as overlapping/adjacent: `@@ -49 +49,0 @@ import (` vs `@@ -47,0 +48,2 @@ import (`; `@@ -167 +167 @@ func (h *AgentHandler) DebugComponent(c *gin.Context) {` vs `@@ -163,0 +166,5 @@ func (h *AgentHandler) DebugComponent(c *gin.Context) {`

**internal/handler/error_response_test.go** (4 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -24,0 +25 @@ import (`; `@@ -29 +29,0 @@ import (`; `@@ -65 +65 @@ func TestFeatureDisabledResponses(t *testing.T) {`; `@@ -94,2 +94,2 @@ func TestOpenAICompatFeatureDisabled(t *testing.T) {`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -68 +67,0 @@ func TestFeatureDisabledResponses(t *testing.T) {`
  - flagged as overlapping/adjacent: `@@ -65 +65 @@ func TestFeatureDisabledResponses(t *testing.T) {` vs `@@ -68 +67,0 @@ func TestFeatureDisabledResponses(t *testing.T) {`

**internal/handler/stub.go** (4 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -24,0 +25 @@ import (`; `@@ -29 +29,0 @@ import (`; `@@ -127 +127 @@ func (h *AgentHandler) runPipelinePreview(c *gin.Context, _ *entity.User, _ *age`; `@@ -141,0 +142,7 @@ func parserConfigDefaultsFromRequest(_ *gin.Context) (entity.JSONMap, error) {`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -27,0 +28,2 @@ import (`; `@@ -111,0 +114,22 @@ func eeDocAnalyzers(_ context.Context) []DocAnalyzerInfo {`
  - flagged as overlapping/adjacent: `@@ -29 +29,0 @@ import (` vs `@@ -27,0 +28,2 @@ import (`; `@@ -127 +127 @@ func (h *AgentHandler) runPipelinePreview(c *gin.Context, _ *entity.User, _ *age` vs `@@ -111,0 +114,22 @@ func eeDocAnalyzers(_ context.Context) []DocAnalyzerInfo {`

**internal/ingestion/component/chunker/image_upload_test.go** (1 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -629,0 +630,33 @@ func TestUploadChunkMediaRejectsInvalidMediaRef(t *testing.T) {`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -31 +30,0 @@ import (`; `@@ -34 +32,0 @@ import (`; `@@ -417,45 +414,0 @@ func waitForInflight(t *testing.T, counter *int64, target int64) {`; `@@ -473,45 +425,0 @@ func (s *stubChunker) Invoke(_ context.Context, _ *gorm.DB, _ map[string]any) (m`

**internal/ingestion/component/chunker/register.go** (5 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -30,0 +31 @@ import (`; `@@ -111,14 +112,2 @@ func (d *imageUploadDecorator) Invoke(ctx context.Context, db *gorm.DB, inputs m`; `@@ -133 +122,3 @@ func (d *imageUploadDecorator) Invoke(ctx context.Context, db *gorm.DB, inputs m`; `@@ -158,0 +150,16 @@ func (d *imageUploadDecorator) Invoke(ctx context.Context, db *gorm.DB, inputs m`; `@@ -179,3 +186,2 @@ var ChunkerOutputs = map[string]string{`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -36 +35,0 @@ import (`; `@@ -107,12 +106,2 @@ func (d *imageUploadDecorator) Invoke(ctx context.Context, db *gorm.DB, inputs m`; `@@ -161,6 +150 @@ func (d *imageUploadDecorator) Invoke(ctx context.Context, db *gorm.DB, inputs m`; `@@ -170,5 +153,0 @@ func (d *imageUploadDecorator) Invoke(ctx context.Context, db *gorm.DB, inputs m`; `@@ -175,0 +155 @@ func (d *imageUploadDecorator) Invoke(ctx context.Context, db *gorm.DB, inputs m`

**internal/ingestion/component/knowledge_compiler/common/deps.go** (2 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -148,10 +148,8 @@ type WikiPageCandidate struct {`; `@@ -172,2 +170 @@ type WikiPageCandidate struct {`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -0,0 +1,16 @@`; `@@ -228,2 +244 @@ type Deps struct {`

**internal/ingestion/component/knowledge_compiler/component_test.go** (7 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -602,3 +601,0 @@ func TestKnowledgeCompiler_EmitsChunks(t *testing.T) {`; `@@ -817 +814 @@ func TestKnowledgeCompiler_Wiki_HistoricalDedupDropsDuplicates(t *testing.T) {`; `@@ -825,9 +822,7 @@ func TestKnowledgeCompiler_Wiki_UpdateMergesExistingPage(t *testing.T) {`; `@@ -876,2 +871,2 @@ func TestKnowledgeCompiler_Wiki_UpdateMergesExistingPage(t *testing.T) {`; `@@ -998,3 +993 @@ func (wikiUpdateChat) Chat(_ context.Context, req common.ChatRequest) (*common.C`; `@@ -1128,3 +1120,0 @@ func TestKnowledgeCompiler_PassThroughEnvelope(t *testing.T) {`; `@@ -1346,0 +1337,27 @@ func TestKnowledgeCompiler_TenantFromGlobals(t *testing.T) {`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -0,0 +1,16 @@`; `@@ -468,40 +483,0 @@ func installStrictScopeWikiDeps(t *testing.T, store *strictScopeWikiMapVersions)`

**internal/ingestion/component/knowledge_compiler/wiki/wiki.go** (9 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -230 +229,0 @@ const (`; `@@ -1013,12 +1011,0 @@ func (p *wikiPipeline) runRefinePage(`; `@@ -1037 +1024 @@ func (p *wikiPipeline) runRefinePage(`; `@@ -1039 +1026 @@ func (p *wikiPipeline) runRefinePage(`; `@@ -1048,2 +1035,2 @@ func (p *wikiPipeline) runRefinePage(`; `@@ -1058 +1045 @@ func (p *wikiPipeline) runRefinePage(`; `@@ -1096 +1083 @@ func (p *wikiPipeline) runRefinePage(`; `@@ -1104,6 +1090,0 @@ func (p *wikiPipeline) runRefinePage(`; `@@ -1588,135 +1568,0 @@ func buildWikiPageQueryText(page wikiPlanPage) string {`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -0,0 +1,16 @@`; `@@ -638,8 +654 @@ func (p *wikiPipeline) runMap() error {`

**internal/ingestion/component/parser.go** (6 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -129,3 +129,4 @@ type visionSettings struct {`; `@@ -168,0 +170,3 @@ func NewParserComponent(params map[string]any) (runtime.Component, error) {`; `@@ -356 +360,3 @@ func defaultSetups() map[string]schema.ParserSetup {`; `@@ -394 +399,0 @@ func (c *ParserComponent) Inputs() map[string]string {`; `@@ -407,9 +412,8 @@ func (c *ParserComponent) Outputs() map[string]string {`; `@@ -426 +429,0 @@ func (c *ParserComponent) Outputs() map[string]string {`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -746 +746 @@ func parseRunKey(ctx context.Context) string {`

**internal/ingestion/component/stub.go** (1 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -41,7 +40,0 @@ func bindDocumentPreview(ctx context.Context, _ string, _ *string) context.Conte`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -39,0 +40,12 @@ func bindDocumentPreview(ctx context.Context, _ string, _ *string) context.Conte`
  - flagged as overlapping/adjacent: `@@ -41,7 +40,0 @@ func bindDocumentPreview(ctx context.Context, _ string, _ *string) context.Conte` vs `@@ -39,0 +40,12 @@ func bindDocumentPreview(ctx context.Context, _ string, _ *string) context.Conte`

**internal/ingestion/component/tokenizer.go** (7 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -234,4 +234,2 @@ var DefaultEmbedderResolver EmbedderResolver`; `@@ -249,3 +247,2 @@ var DefaultEmbedderResolver EmbedderResolver`; `@@ -341,9 +338,5 @@ func (c *TokenizerComponent) Inputs() map[string]string {`; `@@ -359 +351,0 @@ func (c *TokenizerComponent) Outputs() map[string]string {`; `@@ -431,2 +423 @@ func (c *TokenizerComponent) Invoke(ctx context.Context, db *gorm.DB, inputs map`; `@@ -769,13 +760 @@ func chunksFromTokenizerUpstream(in schema.TokenizerFromUpstream) []schema.Chunk`; `@@ -798,7 +776,0 @@ func chunksFromTokenizerUpstream(in schema.TokenizerFromUpstream) []schema.Chunk`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -436,5 +435,0 @@ func (c *TokenizerComponent) Invoke(ctx context.Context, db *gorm.DB, inputs map`; `@@ -1127,9 +1122 @@ func concatFields(ck schema.ChunkDoc, fields []string) string {`; `@@ -1137 +1124 @@ func shouldHaveEmbedding(searchMethods []string, kbID string) bool {`

**internal/ingestion/task/pipeline_executor.go** (8 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -39,0 +40 @@ import (`; `@@ -480,12 +481 @@ func (s *PipelineExecutor) processOutput(ctx context.Context, pipelineOutput map`; `@@ -516,0 +507,9 @@ func (s *PipelineExecutor) processOutput(ctx context.Context, pipelineOutput map`; `@@ -523,0 +523,8 @@ func (s *PipelineExecutor) processOutput(ctx context.Context, pipelineOutput map`; `@@ -829,0 +837,44 @@ func markCompiledProductsHidden(chunks []map[string]any) {`; `@@ -928,0 +980,8 @@ func (s *PipelineExecutor) reconcileDocumentCompiledProducts(ctx context.Context`; `@@ -940,0 +1000,17 @@ func (s *PipelineExecutor) reconcileDocumentCompiledProducts(ctx context.Context`; `@@ -1504,0 +1581,3 @@ func (s *PipelineExecutor) runPipelineWithDSL(ctx context.Context, dsl string) (`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -40 +39,0 @@ import (`; `@@ -68,2 +67,2 @@ type PipelineResult struct {`; `@@ -101,4 +99,0 @@ type PipelineResult struct {`; `@@ -133,3 +128 @@ func validateTaskContext(taskCtx *TaskContext) error {`; `@@ -301,0 +295 @@ func NewPipelineExecutor(`; `@@ -380,4 +374,2 @@ func (s *PipelineExecutor) Execute(ctx context.Context) (*PipelineResult, error)`; `@@ -443,18 +434,0 @@ func (s *PipelineExecutor) withProgressMessageReporter(ctx context.Context) cont`; `@@ -606,2 +580,2 @@ func (s *PipelineExecutor) purgeRunState(ctx context.Context) {`; `@@ -1499,3 +1472,0 @@ func (s *PipelineExecutor) runPipelineWithDSL(ctx context.Context, dsl string) (`; `@@ -1508,2 +1479 @@ func (s *PipelineExecutor) runPipelineWithDSL(ctx context.Context, dsl string) (`; `@@ -1533,4 +1502,0 @@ func (s *PipelineExecutor) runPipelineWithDSL(ctx context.Context, dsl string) (`; `@@ -1543,44 +1509,2 @@ func (s *PipelineExecutor) runPipelineWithDSL(ctx context.Context, dsl string) (`; `@@ -1587,0 +1512 @@ func (s *PipelineExecutor) runPipelineWithDSL(ctx context.Context, dsl string) (`; `@@ -1607,24 +1532 @@ func (s *PipelineExecutor) runPipelineWithDSL(ctx context.Context, dsl string) (`; `@@ -1639,6 +1541 @@ func (s *PipelineExecutor) buildLogDSL(dsl string, output map[string]any) string`; `@@ -1653,10 +1550 @@ func (s *PipelineExecutor) buildLogDSL(dsl string, output map[string]any) string`; `@@ -1666,7 +1553,0 @@ func (s *PipelineExecutor) buildLogDSL(dsl string, output map[string]any) string`; `@@ -1675,17 +1555,0 @@ const runStateCleanupTimeout = 5 * time.Second`
  - flagged as overlapping/adjacent: `@@ -39,0 +40 @@ import (` vs `@@ -40 +39,0 @@ import (`

**internal/ingestion/task/stub.go** (2 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -23,0 +24,3 @@ import (`; `@@ -38,0 +42,7 @@ func (*PipelineExecutor) configurePreview() {}`
  - restore hunks (fc356f03d^ to fc356f03d): none recorded (added file)

**internal/service/agent.go** (76 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -20 +19,0 @@ import (`; `@@ -25,0 +25,3 @@ import (`; `@@ -30 +31,0 @@ import (`; `@@ -50,0 +52 @@ import (`; `@@ -74,3 +76,2 @@ type webhookPayloadKey struct{}`; `@@ -88,3 +88,0 @@ func (s *AgentService) LoadCanvasByID(ctx context.Context, canvasID string) (*en`; `@@ -592 +590 @@ func (s *AgentService) ListAgentFilters(ctx context.Context, canvasCategory stri`; `@@ -599,5 +597,2 @@ func (s *AgentService) ListAgentFilters(ctx context.Context, canvasCategory stri`; `@@ -607 +602 @@ func (s *AgentService) ListAgentFilters(ctx context.Context, canvasCategory stri`; `@@ -732 +727 @@ func (s *AgentService) ListAgents(ctx context.Context, keywords string, page, pa`; `@@ -739,4 +733,0 @@ func (s *AgentService) ListAgents(ctx context.Context, keywords string, page, pa`; `@@ -766,2 +757,2 @@ func (s *AgentService) ListAgents(ctx context.Context, keywords string, page, pa`; `@@ -772,13 +763,5 @@ func (s *AgentService) ListAgents(ctx context.Context, keywords string, page, pa`; `@@ -790,10 +773,2 @@ func (s *AgentService) ListAgents(ctx context.Context, keywords string, page, pa`; `@@ -801 +775,0 @@ func (s *AgentService) ListAgents(ctx context.Context, keywords string, page, pa`; `@@ -803,6 +777,2 @@ func (s *AgentService) ListAgents(ctx context.Context, keywords string, page, pa`; `@@ -810 +779,0 @@ func (s *AgentService) ListAgents(ctx context.Context, keywords string, page, pa`; `@@ -818,0 +788,26 @@ func (s *AgentService) ListAgents(ctx context.Context, keywords string, page, pa`; `@@ -827 +822 @@ func (s *AgentService) listAgentsGroupsOnly(ctx context.Context, keywords string`; `@@ -831,2 +826,4 @@ func (s *AgentService) listAgentsGroupsOnly(ctx context.Context, keywords string`; `@@ -834,6 +831,2 @@ func (s *AgentService) listAgentsGroupsOnly(ctx context.Context, keywords string`; `@@ -844,5 +837 @@ func (s *AgentService) listAgentsGroupsOnly(ctx context.Context, keywords string`; `@@ -854 +843,2 @@ func (s *AgentService) mergeAgentsAndGroups(ctx context.Context, agentItems []*A`; `@@ -856 +846 @@ func (s *AgentService) mergeAgentsAndGroups(ctx context.Context, agentItems []*A`; `@@ -858,7 +848,6 @@ func (s *AgentService) mergeAgentsAndGroups(ctx context.Context, agentItems []*A`; `@@ -866,4 +854,0 @@ func (s *AgentService) mergeAgentsAndGroups(ctx context.Context, agentItems []*A`; `@@ -871,13 +856,3 @@ func (s *AgentService) mergeAgentsAndGroups(ctx context.Context, agentItems []*A`; `@@ -885,15 +860,27 @@ func (s *AgentService) mergeAgentsAndGroups(ctx context.Context, agentItems []*A`; `@@ -905,5 +892,6 @@ func (s *AgentService) mergeAgentsAndGroups(ctx context.Context, agentItems []*A`; `@@ -912,0 +901,18 @@ func (s *AgentService) marshalMergeGroupItem(ctx context.Context, g *entity.Comp`; `@@ -935,8 +940,0 @@ func (s *AgentService) marshalMergeGroupItem(ctx context.Context, g *entity.Comp`; `@@ -1026,20 +1023,0 @@ func sliceContains[T comparable](s []T, v T) bool {`; `@@ -1480,3 +1458,2 @@ func agentSettingsChanged(canvas *entity.UserCanvas, patch map[string]interface{`; `@@ -1812,3 +1789 @@ func hasIngestionComponents(dsl map[string]any) bool {`; `@@ -1827 +1802 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -1850 +1825 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -1867 +1842 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -1905 +1880 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -1910,0 +1886 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -1964,0 +1941 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -2027,24 +2004,18 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -2055 +2026 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -2063,5 +2034,8 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -2069,11 +2042,0 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -2081,3 +2043,0 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -2085,6 +2045,4 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -2092,4 +2050,2 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -2097,9 +2053,12 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -2109 +2068 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -2120,6 +2079,2 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -2142 +2097 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -2146 +2101 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -2218 +2173 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -2313,9 +2268,8 @@ func validateAgentChatModelReferences(ctx context.Context, tenantID string, dsl`; `@@ -2325 +2279 @@ func checkAgentSessionRunPermission(ctx context.Context, sessionID string) error`; `@@ -2349,9 +2303,2 @@ func checkAgentSessionRunPermission(ctx context.Context, sessionID string) error`; `@@ -2730,4 +2676,0 @@ func (s *AgentService) buildRunFunc(canvasID string, versionRow *entity.UserCanv`; `@@ -2741,0 +2685,4 @@ func (s *AgentService) buildRunFunc(canvasID string, versionRow *entity.UserCanv`; `@@ -2844 +2790,0 @@ func (s *AgentService) createAgentRunSession(`; `@@ -2855,0 +2802 @@ func (s *AgentService) createAgentRunSession(`; `@@ -2858,4 +2805,6 @@ func (s *AgentService) createAgentRunSession(`; `@@ -2871 +2819,0 @@ func (s *AgentService) createAgentRunSession(`; `@@ -2874 +2822 @@ func (s *AgentService) createAgentRunSession(`; `@@ -3008 +2956 @@ func (s *AgentService) persistAgentRunSession(`; `@@ -3013,44 +2961,2 @@ func (s *AgentService) persistAgentRunSession(`; `@@ -3058 +2964 @@ func buildPersistedAgentDSL(runDSL map[string]any, state *canvas.CanvasState) en`; `@@ -3071,3 +2977 @@ func buildPersistedAgentDSL(runDSL map[string]any, state *canvas.CanvasState) en`; `@@ -3079,0 +2984,4 @@ func buildPersistedAgentDSL(runDSL map[string]any, state *canvas.CanvasState) en`; `@@ -3091,4 +2999,4 @@ func buildPersistedAgentDSL(runDSL map[string]any, state *canvas.CanvasState) en`; `@@ -3250,0 +3159,6 @@ func cloneCanvasOutput(input map[string]any) map[string]any {`; `@@ -3252,3 +3166,32 @@ func renderUserHistoryValue(value any) string {`; `@@ -3256,5 +3199,3 @@ func renderUserHistoryValue(value any) string {`; `@@ -3262,3 +3203,6 @@ func renderUserHistoryValue(value any) string {`; `@@ -3265,0 +3210 @@ func renderUserHistoryValue(value any) string {`; `@@ -3292,0 +3238,4 @@ func openAICompatPriorHistory(messages []map[string]interface{}) []map[string]an`; `@@ -3298,8 +3247,3 @@ func pythonHistoryRepr(value any) string {`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -1775,0 +1776,26 @@ func (s *AgentService) ApplyVersion(ctx context.Context, canvasID, versionID str`; `@@ -1799,0 +1826,4 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -2077,0 +2108,4 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`
  - flagged as overlapping/adjacent: `@@ -1827 +1802 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio` vs `@@ -1799,0 +1826,4 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`; `@@ -2109 +2068 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio` vs `@@ -2077,0 +2108,4 @@ func (s *AgentService) RunAgent(ctx context.Context, canvasID, sessionID, versio`

**internal/service/bot.go** (12 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -29,0 +30,2 @@ import (`; `@@ -37,0 +40 @@ import (`; `@@ -44,5 +47,2 @@ import (`; `@@ -50,5 +50,7 @@ type BotService struct {`; `@@ -61,5 +63,5 @@ func NewBotService(agentSvc *AgentService) *BotService {`; `@@ -91,4 +93,3 @@ func (s *BotService) ChatbotInfo(ctx context.Context, dialogID string) (`; `@@ -104,2 +105 @@ func (s *BotService) ChatbotInfo(ctx context.Context, dialogID string) (`; `@@ -159,0 +160 @@ func (s *BotService) AgentbotCompletion(`; `@@ -173,0 +175,14 @@ func (s *BotService) AgentbotCompletion(`; `@@ -183 +198 @@ func (s *BotService) AgentbotLogs(ctx context.Context, agentID, messageID string`; `@@ -202,2 +217 @@ func (s *BotService) AgentbotLogs(ctx context.Context, agentID, messageID string`; `@@ -232,3 +246,2 @@ type ChatbotCompletionRequest struct {`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -32,0 +33 @@ import (`; `@@ -38,0 +40 @@ import (`; `@@ -176 +178,2 @@ func (s *BotService) AgentbotLogs(ctx context.Context, agentID, messageID string`; `@@ -179 +182,4 @@ func (s *BotService) AgentbotLogs(ctx context.Context, agentID, messageID string`
  - flagged as overlapping/adjacent: `@@ -183 +198 @@ func (s *BotService) AgentbotLogs(ctx context.Context, agentID, messageID string` vs `@@ -179 +182,4 @@ func (s *BotService) AgentbotLogs(ctx context.Context, agentID, messageID string`

**internal/service/stub.go** (9 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -23,0 +24 @@ import (`; `@@ -34,0 +36,29 @@ import (`; `@@ -51,0 +82,4 @@ func checkAgentDeleteAccess(ctx context.Context, canvasID string) error {`; `@@ -101,0 +136,4 @@ func (s *ModelFactory) pickGroupModel(_ context.Context, _, _ string, _ entity.M`; `@@ -111,0 +150,4 @@ func authorizeNonOwnerModelConfiguration(context.Context, *entity.TenantModelPro`; `@@ -130,0 +173,4 @@ func (*ModelProviderService) setModelOwnerInfoEE(context.Context, []map[string]i`; `@@ -143,2 +189,84 @@ func (m *ModelProviderService) providersForInstanceList(ctx context.Context, pro`; `@@ -322,2 +449,0 @@ func additionalBuiltinTemplates() ([]*BuiltinTemplate, error) { return nil, nil`; `@@ -335,0 +462,4 @@ func deleteEvaluationsEE(context.Context, *gorm.DB, string, string, *DeleteUserR`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -292,0 +293,43 @@ func (s *ChatPipelineService) codexAgent(`
  - flagged as overlapping/adjacent: `@@ -322,2 +449,0 @@ func additionalBuiltinTemplates() ([]*BuiltinTemplate, error) { return nil, nil` vs `@@ -292,0 +293,43 @@ func (s *ChatPipelineService) codexAgent(`; `@@ -335,0 +462,4 @@ func deleteEvaluationsEE(context.Context, *gorm.DB, string, string, *DeleteUserR` vs `@@ -292,0 +293,43 @@ func (s *ChatPipelineService) codexAgent(`

**web/src/hooks/use-agent-request.ts** (10 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -58,0 +59 @@ import { buildMessageListWithUuid } from '@/utils/chat';`; `@@ -63 +64,2 @@ import { get, isEmpty, set } from 'lodash';`; `@@ -153 +155 @@ export const useFetchAgentTemplates = () => {`; `@@ -159 +161 @@ export const useFetchAgentTemplates = () => {`; `@@ -163 +165 @@ export const useFetchAgentTemplates = () => {`; `@@ -1159,2 +1161,2 @@ export const BuiltinPipelineKeys = {`; `@@ -1165 +1167,3 @@ export const BuiltinPipelineKeys = {`; `@@ -1171 +1175,2 @@ export const useFetchBuiltinPipelines = () => {`; `@@ -1176 +1181,6 @@ export const useFetchBuiltinPipelines = () => {`; `@@ -1435,0 +1446 @@ export function useFetchSessionManually() {`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -95 +94,0 @@ export const enum AgentApiAction {`; `@@ -1193,21 +1191,0 @@ export const useFetchBuiltinPipelines = () => {`

**web/src/pages/agent/index.tsx** (3 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -103 +103 @@ export default function Agent() {`; `@@ -107,2 +107 @@ export default function Agent() {`; `@@ -265 +264 @@ export default function Agent() {`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -0,0 +1 @@`; `@@ -16 +16,0 @@ import {`; `@@ -24 +23,0 @@ import {`; `@@ -45 +43,0 @@ import { PublishConfirmDialog } from './components/publish-confirm-dialog';`; `@@ -49 +46,0 @@ import { useBuildDslData } from './hooks/use-build-dsl';`; `@@ -52 +48,0 @@ import { useHandleExportJsonFile } from './hooks/use-export-json';`; `@@ -55 +50,0 @@ import { useIsWebhookMode } from './hooks/use-is-webhook';`; `@@ -62,3 +56,0 @@ import { OnlineUsers } from '@/ee/pages/agent/online-users';`; `@@ -67,2 +58,0 @@ import WebhookSheet from './webhook-sheet';`; `@@ -99,7 +88,0 @@ export default function Agent() {`; `@@ -135,8 +117,0 @@ export default function Agent() {`; `@@ -149,6 +123,0 @@ export default function Agent() {`; `@@ -161,40 +129,0 @@ export default function Agent() {`; `@@ -204,2 +132,0 @@ export default function Agent() {`; `@@ -209,8 +136 @@ export default function Agent() {`; `@@ -235,6 +154,0 @@ export default function Agent() {`; `@@ -306,6 +220 @@ export default function Agent() {`; `@@ -386,19 +294,0 @@ export default function Agent() {`

**web/src/pages/builtin-pipeline/index.tsx** (3 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -7 +7,5 @@ import { Spin } from '@/components/ui/spin';`; `@@ -20 +24,3 @@ export default function BuiltinPipelinePage() {`; `@@ -29,12 +35,10 @@ export default function BuiltinPipelinePage() {`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -0,0 +1 @@`; `@@ -16,2 +16,0 @@ import { useFetchBuiltinPipelineDataOnMount } from './use-fetch-builtin-pipeline`; `@@ -52,0 +52 @@ export default function BuiltinPipelinePage() {`

**web/src/pages/chunk/index.tsx** (1 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -289 +289 @@ function Chunk() {`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -100 +100 @@ function Chunk() {`

**web/src/pages/dataflow-result/hooks.ts** (2 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -139 +139 @@ export const useUpdateChunk = () => {`; `@@ -145 +145 @@ export const useUpdateChunk = () => {`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -2 +1,0 @@ import { TimelineNode } from '@/components/originui/timeline';`; `@@ -5 +3,0 @@ import { useGetKnowledgeSearchParams } from '@/hooks/route-hook';`; `@@ -7 +5 @@ import { useCreateChunk, useDeleteChunk } from '@/hooks/use-chunk-request';`; `@@ -10 +8 @@ import { buildChunkHighlights } from '@/utils/document-util';`; `@@ -13,7 +11 @@ import { camelCase, upperFirst } from 'lodash';`; `@@ -33 +24,0 @@ export const useFetchPipelineFileLogDetail = ({`; `@@ -39 +29,0 @@ export const useFetchPipelineFileLogDetail = ({`; `@@ -56 +46 @@ export const useFetchPipelineFileLogDetail = ({`; `@@ -258,18 +247,0 @@ export const useGetPipelineResultSearchParams = () => {`; `@@ -279,28 +250,0 @@ export const useGetPipelineResultSearchParams = () => {`

**web/src/services/agent-service.ts** (1 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -256 +256,4 @@ export const fetchAgentLogsById = (`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -47 +46,0 @@ const {`; `@@ -153,4 +151,0 @@ const methods = {`

**web/src/utils/api.ts** (4 hunks)
  - drift hunks (fc356f03d to HEAD): `@@ -190,0 +191,2 @@ const apiEndpoints = {`; `@@ -195,0 +198,3 @@ const apiEndpoints = {`; `@@ -218,4 +222,0 @@ const apiEndpoints = {`; `@@ -548 +549 @@ const apiEndpoints = {`
  - restore hunks (fc356f03d^ to fc356f03d): `@@ -426 +425,0 @@ const apiEndpoints = {`; `@@ -507,5 +505,0 @@ const apiEndpoints = {`

### Locale files

- `web/src/locales/ar.ts`: 7 drift hunks, 0 overlap restore hunks
- `web/src/locales/az.ts`: 7 drift hunks, 0 overlap restore hunks
- `web/src/locales/bg.ts`: 8 drift hunks, 0 overlap restore hunks
- `web/src/locales/de.ts`: 8 drift hunks, 0 overlap restore hunks
- `web/src/locales/en.ts`: 43 drift hunks, 0 overlap restore hunks
- `web/src/locales/fr.ts`: 9 drift hunks, 0 overlap restore hunks
- `web/src/locales/it.ts`: 8 drift hunks, 0 overlap restore hunks
- `web/src/locales/ja.ts`: 136 drift hunks, 1 overlap restore hunks; flagged `@@ -2744,0 +3420,34 @@ export default {` vs restore `@@ -2745 +2744,0 @@ export default {`
- `web/src/locales/ko.ts`: 11 drift hunks, 0 overlap restore hunks
- `web/src/locales/ru.ts`: 8 drift hunks, 0 overlap restore hunks
- `web/src/locales/tr.ts`: 10 drift hunks, 0 overlap restore hunks
- `web/src/locales/uz.ts`: 7 drift hunks, 0 overlap restore hunks
- `web/src/locales/zh.ts`: 40 drift hunks, 0 overlap restore hunks


## Summary and OPEN

1. 93 files (26 D, 11 A, 2 R, 54 M by git). Kinds, summing to 93: deleted 12, deleted (partial) 9, moved into a stub 10, call site rewritten 14, test-only 21, locale 13, other 14.
2. Seams: 6 `!ee` Go stub files hosting 19 preview stub symbols (handler 5, service 1, task 7, component 3, chunker 2, wiki 1) and 3 web ee-stubs; read sites are listed one by one in section 1 (Go: `task/pipeline_executor.go` 7 stub calls, `handler/agent.go` 5, `agent_component.go` 1, `service/bot.go` 1, `pipeline.go` 1, `component/file.go` 2, `tokenizer.go` 1, `chunker/register.go` 2, `wiki/wiki.go` 1; web: 4 component sites and 4 in `locales/config.ts`).
3. Real drift (lines a restore touches), by `--ancestry-path` (285 commits, not 50): only `1e3eba31db` (`utility.ErrFeatureDisabled` to `license.ErrFeatureDisabled`) at the gate and stub lines of `handler/agent.go`, `agent_component.go`, `service/agent.go`, `service/bot.go`, `handler/stub.go`, `error_response_test.go`. Everything else is additive or elsewhere in the file.
4. Adjacent drift worth a manual merge: `pipeline_executor.go` (`WithDatasetEmbeddingModel` inserted at the debug block, `knowledgecompiler` import), `chunker/register.go` (`docxTableImageIdentity` between the two restore sites), `component/stub.go`, `service/stub.go`, `builtin-pipeline/index.tsx`.
5. No lab pre-merge commit touched any deleted preview file. Lab-owned lines against v1.1.0 exist in 17 files only (`pipeline_executor.go`, `service/agent.go`, `service/bot.go`, `api.ts`, 13 locales), away from preview regions (section 3a). The plain `git log fc356f03d..HEAD` list differs from the ancestry list by lab pre-merge commits and, for `bot.go` and 12 locales, by the D16 merge `eb7b95f5f1`.
6. Routes: the commit changed no route and `agent_routes.go` is unchanged through HEAD; four handlers (`chat/completions`, `logs/:message_id`, `components/:id/debug`, `run`) answer HTTP 403 for pipeline canvases, `agentbots/.../logs` answers HTTP 200 with application code `CodeForbidden`; `/v1/dataflow/*` never had a Go route.
7. Production: 8 of 11 deleted web files are byte-identical to `fc356f03d^`; 3 differ (5, 16, 20 lines). Prod has Go `task/debug*.go` in a different revision (no result key, no `includeOutputs`).
8. Tests: 58 deleted Go test functions in 13 files plus 2 web cases (one `integration`-tagged file, none `e2e`/`manual`); 3 of them covered ordinary agent code and are now gone with no replacement (C4).
9. Surprises: C1 (285 commits, not 50), C2 (6 more seam symbols), C3 (the commit adds new gates and a new built-in pipeline preview slot, so `fc356f03d^` is the old design), C4, C5, C6, C7.

OPEN (could not settle):
- Whether any vendored sidecar Python on a canvas-mode call path serves preview (C6): CLOSED in §0b (none reachable).
- The web alias: CLOSED in §0a C9. The built-in pipeline scope: proposed in §0a C11 (stub plus a deferred-refusal row).
- Whether a restore of `debug_result_dsl.go`/`detectFormat` still fits the chunk payload shape after `551ef9272a`: no build or test was run (read-only).
- Whether the restored tree compiles with `bash build.sh --go` and passes the tests: not attempted (no worktree, no build).
- The web alias `@/ee/` to `web/src/ee-stub/` was inferred, not read from the config.
- For the locale files, that the lab additions avoid the `flow` keys a restore re-adds is read from the numstat (additions only) and the zero key grep, not from reading each lab hunk.
- Whether the built-in pipeline preview (new design, `isBuiltinPipelineCanvas`) is in the D7 "keep" scope or only the old dataflow debug: a plan decision, not a fact.
- Production web files modified at the commit were compared whole-file, not hunk-by-hunk, so "prod has the restore hunks" is not settled for those.
