# U9 enumeration review, round 1 (codex gpt-6.2-sol)

Subject: `docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u9/enum_facts.md` (and `inputs/u9/c6_reach.md` for §0b) at HEAD `a5e99dccad`.

Reviewer: codex gpt-6.2-sol (profile: default; binary 0.176.0, read-only sandbox, exit 0; tree unchanged afterwards, `.serena/project.yml` md5 unchanged).
Raw Codex output: `/tmp/claude-1000/s/526784518032/scratchpad/codex_u9enum.out` (scratch, not durable).
The invoking reviewer re-checked every finding against git or source (commands and lines cited) and corrected Codex where it was wrong. Findings 8-10 are the reviewer's own and are not from Codex.

## Impact checked (Codex, cross-checked)

CodeGraph was initialized. For all 23 Go seam symbols in §1.1, the callers it found match the §1.1 lists: `runPipelinePreview` -> `AgentChatCompletions` x2; `IngestionPipelinePreviewEnabled` -> `GetAgentLogs`, `DebugComponent`, `AgentbotLogs`; `IsIngestionCanvas` -> `AgentChatCompletions`, `GetAgentLogs`, `DebugComponent`, `AgentbotLogs`; `hasIngestionComponents` -> `IsIngestionCanvas`, `RunAgent`; `isBuiltinPipelineCanvas` -> `AgentChatCompletions` x1, `GetAgentLogs` x2; `runlog.Key`/`TTL` -> `persistAgentToolInvocations`, `GetAgentLogs`, `AgentbotLogs`; each task/component/chunker/wiki seam -> exactly its one §1.1 caller. Serena confirmed the embedded types `pipelinePreviewHandler` and `pipelinePreviewResult`, both `runlog.TTL` writes, and that `RegisterAgentRoutes` passes `AgentChatCompletions`, `GetAgentLogs` and `DebugComponent` as method values. Web: `PipelinePreview` (agent editor, built-in pipeline page), `PipelinePreviewResult` (`DataflowResult`), `PipelinePreviewTranslations` (`locales/config.ts`). The reviewer's `git grep` of the same names at HEAD agrees with §1.1 line for line.

## Findings (fixed shape; all VERIFIED)

1. **UNIT** §7 (sibling sweep), §2 rows 19 and 27. **VERDICT** GAP (Medium). **REASON** The enumeration names nobody who reads the preview input. Row 19 records the producer: the `fc356f03d^` `FileComponent.Invoke` passed `in.binary` through as `out["binary"]`. The consumer still exists at HEAD: `ParserComponent.Invoke` -> `readParserBinary` reads `inputs["binary"]` before it falls back to storage. Row 27 says `parser.go` needs nothing ("comment only"). `readParserBinary` appears nowhere in the file. Separately, the §7 completeness line (387) is false as written: the `-logs` grep also returns the `webhook-trace-<id>-logs` reader and writer. Those are not preview keys, but the "finds only" claim is wrong. **EVIDENCE** `fc356f03d^:internal/ingestion/component/file.go:160-167`; `HEAD:internal/ingestion/component/parser.go:442,642-660`; `HEAD:internal/handler/agent.go:1605`; `HEAD:internal/handler/agent_webhook.go:885`. **SCOPE** §7 reader list, line 387, row 27.

2. **UNIT** §0b and `c6_reach.md`. **VERDICT** DEFECT (Low for U9, because the sidecar is outside U9; the call-level verdict holds). **REASON**
   - §0b names three non-test `queue_dataflow` callers. There are five: it omits `canvas_app.py:225` and `agent_api.py:1704`. `c6_reach.md:54` already lists the second.
   - `c6_reach.md` §`canvas_app.py` (42-47), §`bot_api.py` (57-60, "Not imported by `api/apps/__init__.py`") and §`task_api.py` (62-65) put these files outside the import closure. But `api/apps/__init__.py` `register_page` loads every `api/apps/*_app.py` and `restful_apis/*.py` whenever the package is imported (`client_urls_prefix`, lines 356-383, before `backward_compat` at 385-388). `c6_reach.md:53` traces only the `backward_compat` link. So these three files are import-reachable under the same conditional trigger as `agent_api`.
   - `c6_reach.md:119` puts `run_document_structure_compile` under `_maybe_run_raptor`. They are sibling awaits in one `gather_settled` call.
   - The route-handler-only call verdict is not contradicted.

   **EVIDENCE** `git grep queue_dataflow` over `vision_sidecar/vendor` (non-test: `canvas_app.py:225,366`, `agent_api.py:1326,1704`, `document_service.py:2530`); `vision_sidecar/vendor/api/apps/__init__.py:356-388`; `rag/svr/task_executor_refactor/chunk_post_processor.py:1131,1289-1293`. **SCOPE** §0b caller list; the import-reach wording in `c6_reach.md` §canvas_app/§bot_api/§task_api and line 119.

3. **UNIT** §2 rows 3, 21, 34, 35, 74. **VERDICT** GAP (Low). **REASON** The named inventory leaves out deleted pieces:
   - row 3: the default `newExecutor` factory set in `NewAgentHandler`;
   - row 21: the test helper `withChunkCap`;
   - row 34: `DebugLogSink.OnComponentTotal`, which the progress-sink interface needs;
   - row 35: it says "helper stubs kept", but the deleted helpers `capturedStore` (+`Set`/`Get`), `clientConsidersComplete`, `endEntry` and `loadArray` are not named;
   - row 74: `isEndOutputEmpty`.

   Rows 34 and 74 are whole-file deletions, so a whole-file restore covers them anyway. **EVIDENCE** `fc356f03d^:internal/handler/agent.go:112-127`; `fc356f03d^:internal/ingestion/task/debug_log_sink.go:142-145`; `fc356f03d^:web/src/pages/agent/hooks/use-download-output.ts:24-26`; `git show fc356f03d -- internal/ingestion/component/globals/globals_test.go internal/ingestion/task/debug_log_sink_test.go | grep -E '^-(func|type)'`. **SCOPE** The restore-needs text of rows 3, 21, 34, 35 and 74.

4. **UNIT** §2 rows 13, 19, 23, 31. **VERDICT** DEFECT (Medium: the restore-needs column names the wrong lines). **REASON**
   - row 19: the `parseFileInputs` fast path is `fc356f03d^` lines 198-209, not "191-199". The stated range stops before the `binary` check and its `return`. The `Invoke` pass-through is 160-167, not 160-166.
   - row 31: it gives `BuildParserPageCapOverride` as old 66-125. The file has 109 lines and the func starts at 70.
   - row 13: it calls the removed blocks "helper blocks at old 417-461 and 473-517". They are the two deleted tests; the `stubChunker` helper survives at HEAD :415-436.
   - row 23: it lists a "strict-scope helper" as a restore need. `installStrictScopeWikiDeps`, `strictScopeWikiMapVersions` and `wikiScopeFixtureChunks` survive at HEAD :398-495; only `TestKnowledgeCompiler_Wiki_DebugRunWithoutDataset` was deleted.

   **EVIDENCE** `git show fc356f03d^:internal/ingestion/component/file.go | sed -n 155,212p`; `git show fc356f03d^:internal/ingestion/pipeline/parser_page_cap.go | wc -l` = 109, `func` at line 70; the `git show fc356f03d` hunks for `image_upload_test.go` (`@@ -414,51`, `@@ -470,51`) and `component_test.go` (`@@ -465,46`), each removing one `Test*`. **SCOPE** Rows 13, 19, 23, 31.

5. **UNIT** §2 rows 52 and 88. **VERDICT** DEFECT (Low). **REASON**
   - row 52: it names only `chunk/index.tsx:100` as a caller of `useGetDocumentUrl(isAgent)`. `dataflow-result/index.tsx:85` also called `useGetDocumentUrl(isAgent)` at `fc356f03d^` (it is `:17` at HEAD).
   - row 88: it says the agent-run result view "now lives in view.tsx / stub". In fact the agent-specific trace fetch, the metadata and the file URL were deleted. `view.tsx` is the dataset view, and the stub returns null when `agent_id` is set.
   - The web tests `components/document-preview/hooks.test.ts:22-23` and `excel-source-locate.test.ts:13-14` mock `useGetPipelineResultSearchParams`.

   **EVIDENCE** `fc356f03d^:web/src/pages/dataflow-result/index.tsx:34-109`; `HEAD:web/src/pages/dataflow-result/index.tsx:11-34`; `HEAD:web/src/ee-stub/pages/dataflow-result/pipeline-preview-result.tsx:4-6`. **SCOPE** Rows 52 and 88; the §1.3 test note.

6. **UNIT** §2 row 45 / §6. **VERDICT** DEFECT (Low). **REASON** Row 45 says the added test "covers the gates". `TestRunAgentResolvesVersionBeforeInspectingDraft` asserts only `ErrUserCanvasVersionNotFound`, which shows ordering and never a feature-disabled outcome. No Go test pins either `RunAgent` gate. **EVIDENCE** `HEAD:internal/service/agent_draft_gate_test.go:28-43`; `HEAD:internal/service/agent.go:1801-1802,2067-2068`; `git grep -n -E 'ErrFeatureDisabled|require canvas preview' HEAD -- 'internal/*_test.go'` returns only `document_test.go` and `error_response_test.go` (unrelated). **SCOPE** Row 45 and the §6 coverage note.

7. **UNIT** §4, the chat-completions row. **VERDICT** GAP (Low; this behaviour already exists in the restore source). **REASON** When the executor fails, `respondWithDebugResult` returns `RespondError` with no `data`. The old web failure branch reads `data.data.message_id` to poll the END/[ERROR] timeline, so a failed preview never shows its log. §4 records only the success envelope. **EVIDENCE** `fc356f03d^:internal/handler/agent.go:617-634`; `fc356f03d^:web/src/pages/agent/hooks/use-run-dataflow.ts:60-69`. **SCOPE** The §4 row: record both the success and the failure contract.

8. **UNIT** §2 rows 53 and 77, §0a (reviewer). **VERDICT** GAP (High as a design input). **REASON** In the CE web build, the pipeline preview had no visible entry at the restore source.
   - Upstream `15390e731f` (2026-09-21, #19977, "hide ingestion canvas test run button on Go backend") hid the button unconditionally for pipelines. It is in the shared history (ancestor of merge-base `db1cd5929a`), so the lab pre-merge tree hid it too: `72032afa81:web/src/pages/agent/index.tsx:117` `showRunButton = !isPipeline`.
   - Upstream `9a9290cecf` (2026-11-23, #22671) turned this into the edition flag `showPipelineRunButton`, `false` in CE (`fc356f03d^:web/src/ee-stub/constants/feature-flags.ts:18`, read at `fc356f03d^:web/src/pages/agent/index.tsx:105`).
   - At `fc356f03d^` the Run button is the only entry to `PipelineRunSheet` (`index.tsx:173-205,224-239`).
   - Prod shows the button, with a Go tooltip (`ragflow_p1 web/src/pages/agent/index.tsx:109-114,320-322`).

   Row 77 lists `showRunButton` and row 53 the flag, but neither says that the entry was hidden. Row 53's "restore not needed if the run button returns unconditionally" assumes the button was shown before. A verbatim `fc356f03d^` web restore therefore yields a preview with no UI entry. Only the API path (`POST /agents/chat/completions` DataFlow branch) was live in CE. **EVIDENCE** As cited; `git merge-base --is-ancestor 15390e731f db1cd5929a` succeeds. **SCOPE** Rows 53 and 77, a new §0a C-item, and the §5 prod note.

9. **UNIT** §0a C8 (reviewer). **VERDICT** DEFECT (Low). **REASON** The claimed line drift does not exist. `service/agent.go` has not changed since `ae93721420`. The gate `if` lines are still `:1801` and `:2067`; `:1802` and `:2068` are the `return` lines. C8 also contradicts its own statement "No Go path of the 93 changed". **EVIDENCE** `git diff --stat ae93721420 HEAD -- internal/service/agent.go` is empty; `git grep -n ErrFeatureDisabled HEAD -- internal/service/agent.go`. **SCOPE** The C8 sentence.

10. **UNIT** §6, the `debug_log_sink_test.go` bullet (reviewer). **VERDICT** DEFECT (Low). **REASON** Several abbreviations follow `TestPipelineExecutor_DebugRunWritesLogViaSink`, so they read with that prefix: `_RealPipeline_*`, `_EndMessage...`, `_ElapsedTime...`, `_TimestampIs...`, `_RespectsCaps`, `_PayloadHardCap*` and `_EndOutputSurvives...`. Their real names begin with `TestDebugLogSink_`. **EVIDENCE** `git show fc356f03d -- internal/ingestion/task/debug_log_sink_test.go | grep '^-func Test'`. **SCOPE** The §6 bullet.

## Verified clean

- Q1 (Go): no seam call site at HEAD is missing from §1.1 (CodeGraph, Serena and `git grep` agree). §1.3 is complete for the three web stubs.
- Q2:
  - C10 matches source: `RunAgent` had no gate at `fc356f03d^`, and the DataFlow branch at `fc356f03d^:internal/handler/agent.go:1318` answers before it.
  - C11 matches source: the debug path required the canvas loader plus `dataflow_canvas`. The registry-id outcome stays INFERRED, as the file documents.
  - C12 matches source: 403 via `respondFeatureDisabled` (`handler/error.go:34-39`), versus HTTP 200 + `CodeForbidden` via `RespondError` (`service/bot.go:197-198`, `handler/bot.go:272-275`, `common/response.go:56-58`).
- Q3: all 58 deleted Go test functions and the deleted web suite are named in the file. Every deleted Go func/type/const in `git show fc356f03d -- 'internal/*.go'` appears somewhere in the file; the only omissions are at row level (finding 3).
- The 93 table paths match `git show --stat fc356f03d`.

## Verdict

APPROVE WITH CHANGES. Correct findings 1, 4 and 8 before designing from the file, because they change the restore inputs. Record the corrections for 2, 3, 5, 6, 7, 9 and 10. This was a static review; nothing was run.
