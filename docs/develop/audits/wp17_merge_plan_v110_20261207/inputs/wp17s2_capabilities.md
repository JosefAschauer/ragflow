# WP17 step 2: capabilities that leave CE at v1.1.0 (read-only audit)

Method: git show/log/grep against v1.1.0 (43ee1ef65), merge base db1cd5929, HEAD 5df5bd9ce; prod = /home/jo/rf/ragflow_p1 source (excluding .worktrees, node_modules, dist). Lab commit counts are `db1cd5929..HEAD -- <files the removal commit touches>`; merge commits (58fc184ee, 0aef34f67, eb7b95f5f) are listed where they touch a file but they carry no feature fix.

## Summary table

| # | Capability | In prod (Python + prod's Go tree) | Lab fork caller at HEAD | CE behaviour at tag | Lab commits on its files | Suggested outcome |
|---|---|---|---|---|---|---|
| 1 | File commits / wiki page history (753c8f94e) | YES (both Go and Python) | YES: vendored sidecar Python writes the shared tables; Go compile writer, user delete, file delete and object-lifetime code read the entities | routes gone (router.go:438 comment), entity/dao/service/handler deleted, tables not AutoMigrated, recorder factories return nil / no-op | ~25 non-merge (RC-153, 158, 163, 171, 193, 157) | KEEP lab-owned copy |
| 2 | Feishu Wiki connector (c451c648a) | ABSENT (only the Feishu chat channel) | none | file deleted, no registration, no web form; source `feishu_wiki` -> ErrUnsupportedSource | 0 | TAKE stub (drop) |
| 3 | DingTalk AI Table connector (8d301ed26) | YES (Python connector + sync_data_source registration; prod Go tree `internal/syncer/connector/dingtalk_ai_table.go` + builtin.go:51) | sidecar vendor carries the Python connector, but the Go syncer is the lab's syncer; no lab-written caller | Go connector removed, `registerEnterpriseBuiltIns` registers none; web card moved to ee-stub (empty) | 0 | KEEP lab-owned copy (prod has it; rule says keep) |
| 4 | Heartbeat sender StartHeartbeat (7c032b97e) | prod Go tree has an ingestion task heartbeat only; Python task_executor.report_status writes Redis. No Go `StartHeartbeat` in prod (grep empty) | none (no fork_*/forkanswer/vision/sidecar reference); only the 3 server bootstraps call it | stub returns nil, nothing sent; admin receiver (HandleHeartbeat) stays | 0 | TAKE stub (but lab loses api/ingestor/syncer rows on admin Service Status page; operator note) |
| 5 | Pipeline preview / dataflow dry-run (fc356f03d) | YES (Python canvas_app.py:226 queue_dataflow with CANVAS_DEBUG_DOC_ID; web dataflow UI) | none in fork packages | `runPipelinePreview` answers respondFeatureDisabled (license.ErrFeatureDisabled); task debug hooks are no-op stubs; web run/log sheets deleted | 0 on preview-specific files (only merges and 2 unrelated edits of pipeline_executor.go) | judgement: prod has it -> rule says KEEP; but large (93 files, 6479 deletions) and zero fork use. See note |
| 6 | Timeline compile kind (18a0b0b4f) | YES (Python structure.py, dataset_structure_merger.py; prod Go types.go:225) | lab Go `forkquery/labdata/columns.go:278` lists the `timeline_task_*` columns (schema columns, not the kind); sidecar vendor structure.py carries timeline | `additionalKindTaskTypes` empty: KindToVariant/KindToTaskType return ErrUnknownVariant, template filtered from the built-in list; timeline.yaml stays but is filtered | 0 | KEEP lab-owned copy (prod has it); small (29 files) |
| 7 | WPS formats (64bc9f3f4) | NO parsing. `.wps` is only a doc-type suffix (api/utils/file_utils.py:68, internal/utility/file.go:140); naive.py has no .wps branch -> NotImplementedError (naive.py:1490). No wpt/et/ett/dps/dpt anywhere | none | routing removed; `.wps` etc. fall to the generic path (`rtf, ...` comment) | 0 on WPS lines | TAKE stub (prod does not parse WPS, no fork caller) |

## 1. File commits / wiki page history (753c8f94e)

(a) Prod has it.
- /home/jo/rf/ragflow_p1/internal/handler/file_commit.go, internal/service/file/file_commit.go, internal/dao/file_commit.go, internal/entity/file_commit.go (exist; Go tree).
- /home/jo/rf/ragflow_p1/api/db/db_models.py:1396 (class FileCommit), :1416 (FileCommitItem); api/db/services/file_commit_service.py:444 (FileCommitService).
- Python callers: rag/advanced_rag/knowlege_compile/wiki_incremental.py:2045,2331; rag/svr/task_executor_refactor/dataset_wiki_generator.py:510; api/apps/services/dataset_api_service.py:5307,5413.

(b) Lab callers at HEAD (no Go fork_* package references it; the callers are upstream-shaped Go and the sidecar vendor):
- vision_sidecar/vendor/rag/advanced_rag/knowlege_compile/wiki_incremental.py:2045,2331 and vendor/rag/svr/task_executor_refactor/dataset_wiki_generator.py:510 and vendor/api/apps/services/dataset_api_service.py:5316,5413 (`FileCommitService.record_page_edit`/`delete_page_history`); the vendor has api/db/services/file_commit_service.py:444 and api/db/db_models.py:1396. These are vendored prod copies in the manifest, so a sidecar-written wiki page edit writes file_commit rows.
- internal/ingestion/knowledge_compile/consumer.go:115 and service.go:89 (`commitService: file.NewFileCommitService()`), writer.go:155,416 (`RecordPageEdit`).
- internal/handler/dataset_artifact.go:40,44 (page edit -> commit), internal/server/api/server.go:329,349, internal/router/router.go:55,479-519 (routes under /folders, /workspaces, /datasets/:id/commits, /files/:id/versions).
- internal/admin/user_delete.go:976,1102-1108,1373 and internal/service/file/file_delete.go:319-340 (delete the commit rows).
- internal/dao/file_object.go:57,89-153 (object-lifetime predicate reads FileCommitItem old/new hash+bucket: RC-153 U1, lab-written) and internal/dao/database.go:295-296 (AutoMigrate).
- Web: web/src/pages/dataset/compilation/version-history-sheet.tsx etc., use-knowledge-request.ts.
- Consequence: the lab's RC-153/163/171 object-release logic (file_object.go) is built on the FileCommitItem table. Taking the stub removes the entity, so every one of these call sites must change or be re-homed.

(c) At v1.1.0:
- internal/router/router.go:438 "Wiki page history and workspace commit routes are enterprise-only": the routes do not exist (404).
- internal/dao/stub.go:107-109 `fileCommitDataModelsEE` returns no models (commit tables not created by --migrate in CE); internal/service/stub.go:463 `deleteFileCommitsEE` is a no-op, so user delete leaves commit rows.
- internal/ingestion/knowledge_compile/stub.go:26-31 `newWikiPageVersionRecorder` returns nil; internal/ingestion/knowledge_compile/wiki_page_version.go:25-49 interface, call sites skip when nil (page history is simply not recorded).
- internal/handler/stub.go:143-146 `recordWikiPageEditVersionEE` returns nil (page save works, no history); handler/dataset_artifact_wiki_version.go.
- Web: version-history-sheet/-item, wiki-commit-modal, wiki-version-diff-panel, use-wiki-version, use-commit-artifact deleted; wiki-detail-content-basic.tsx added (plain editor). UI shows no history entry.

(d) Lab commits (db1cd5929..HEAD), non-merge:
- c6305bd67, 928efdeb7, dca6660c4 rc153 U1-U3: commit guards G0-G6 (identity, Update on folder, targets, rename collisions) over file_commit.go
- 9edc18876, 839b80063, 0ae733bf2: rc153 pins/review fixes (tests)
- 22c01a4de rc153 U5 test fixtures; df1e59178 rc153 U4 handler maps guard sentinels to client errors
- 0759bee42 RC-153 U1 object-lifetime predicate, PK-locked admission, item buckets (entity+dao)
- 3176a1063 RC-153 U2 commit writes to the File's parent bucket; RC-163 checks; compensation
- ce392260d RC-153 U3 history reads the item's bucket
- ec9528233 RC-153 U4 one-transaction move (touches commit-bucket logic)
- 505cdf48b RC-153 U5 deletes rows first, folder delete takes its history; 2fbc62e06 RC-171 file delete reads only links it read
- 06b91d39e, 46ac14731 RC-153 U8/U9 folder-lock ordering (file_object.go)
- 7343b06d3 RC-153 U6 user delete / owner-gone release objects after rows
- 8db43e7c2 RC-158 commit builds on the head read in its transaction; 7c536be61 RC-158 astra F1
- 998ad6134 RC-193 commit target ancestors are folders of the folder's tenant
- 9e7a1818b RC-157 exclude self-parented root in ListFolderByParentID
- 1762db17b RC-158/171/172 wiring pins
- user_delete.go has ~20 more lab commits, mostly unrelated (vision, locks); the file-commit parts are 7343b06d3, 943d3ce56, 0dda58868.
- Zero lab commits on handler/dataset_artifact.go, knowledge_compile/consumer.go, service.go, writer.go.
- Register: production_bug_register.md:3902 (RC-153), :4005 (RC-157), :4047 (RC-158), :4143 (RC-163), :4306 (RC-171). Report REPORT.md operator decision 1 says RC-157 depends on this.

## 2. Feishu Wiki connector (c451c648a)

(a) Absent in prod. Greps over p1 (excluding .worktrees/node_modules/.git/.venv): `feishu_wiki|FEISHU_WIKI|FeishuWiki|feishu.*wiki` hits only web/dist bundles; `common/data_source` has no feishu file. Prod Feishu = chat channel only (api/channels/feishu, internal/channels/feishu.go).
(b) No lab-written caller. Only internal/syncer/connector/builtin.go:31 (registration), feishu_wiki.go, feishu_wiki_test.go, web constant files; vision_sidecar has no feishu_wiki.
(c) At tag: connector file, test, registration (builtin.go, no `feishu_wiki` line), web/constant/feishu-wiki-constant.tsx and locale keys deleted. Any existing source `feishu_wiki` fails with `ErrUnsupportedSource` (internal/syncer/connector/registry.go:28). No ee seam.
(d) Lab commits: 0 on feishu_wiki.go, feishu_wiki_test.go, builtin.go, models.go.

## 3. DingTalk AI Table connector (8d301ed26)

(a) Prod has it: common/data_source/dingtalk_ai_table_connector.py; common/constants.py:185 (`DINGTALK_AI_TABLE`); rag/svr/sync_data_source.py:2079,2343; common/data_source/__init__.py:39,102; prod Go tree internal/syncer/connector/dingtalk_ai_table.go + builtin.go:51.
(b) Lab: internal/syncer/connector/builtin.go:53 registration, dingtalk_ai_table.go, its test; web constant/index.tsx:66,146,335; vision_sidecar/vendor/{common/data_source/dingtalk_ai_table_connector.py, rag/svr/sync_data_source.py, common/constants.py} (vendored copies listed in manifest.json:1782,3811). No lab-written Go/fork code calls it by name. INFERRED: the sidecar sync_data_source is not a canonical lab mode (CANONICAL.md/README grep for sync_data_source empty); not verified further.
(c) At tag: Go connector deleted; internal/syncer/connector/stub.go `registerEnterpriseBuiltIns` registers none in `!ee`; models.go got a +9 hook; the web card moved to the ee seam, and `web/src/ee-stub/pages/user-setting/data-source/ee-extensions.tsx` returns empty maps, so the UI shows no DingTalk entry. Existing sources fail with ErrUnsupportedSource. Side change in same commit: internal/service/document/sync_document.go Upsert gains a "re-align name when content unchanged" step (generic; not DingTalk-specific; the lab has 8+ commits on this file, so the merge must carry the hunk by hand).
(d) Lab commits: 0 on dingtalk_ai_table.go/_test.go, builtin.go, models.go. sync_document.go has the commits f966790c0 (plan-before-purge: connector sync publishes inside the parse start), 0f9a7ab20 (fenced sync hash commit), 34d8d0158, 3f890a105, 080249e96 (unrelated to DingTalk).

## 4. Heartbeat sender StartHeartbeat (7c032b97e)

(a) No Go StartHeartbeat in prod (grep empty). Prod Go tree has internal/ingestion/service/heartbeat.go (task-lease heartbeat, different thing); prod Python has rag/svr/task_executor.py:3736 report_status (Redis zadd :3775) consumed by admin/client/ragflow_client.py:2067-2077.
(b) Lab callers: internal/server/api/server.go:542, internal/server/ingestor/server.go:178, internal/server/syncer/server.go:66 (all call bootstrap.StartHeartbeat); no fork package, no sidecar. Config: docker/service_conf.yaml.template:2 and conf/service_conf.yaml:2 `heartbeat_interval: 3s`.
(c) At tag: internal/server/bootstrap/stub.go:28-31 returns nil; test runtime_test.go:38 `TestStartHeartbeatDoesNotReportInCommunityEdition` asserts zero reports. Comment: "all community services run in one process".
CONSUMER: the admin service. Sender -> POST report (`report_type: heartbeat`) -> internal/admin/handler.go:1231 -> service.go:1298 `HandleHeartbeat` -> admin.UpdateServer -> `GlobalServerStore` (internal/admin/stub.go UpdateServer; v1.1.0 admin/stub.go). `ListServices` (admin/service.go:~778 at tag) appends each stored server with status "alive" if heartbeat < 5 x heartbeat_interval else "timeout". The admin Service Status page (web/src/pages/admin/service-status.tsx:61 `listServices`) and CLI show them. `CheckServicePeriodically` (admin/stub.go) also uses `CleanupStaleStatuses(10 x interval)`.
What breaks if senders stop (at the tag's code, lab topology = separate api/ingestor/admin containers, docker/compose.go-app.yml:82,150,182): the admin Service Status page lists only DB, doc engine, storage, cache and message queue; the api, ingestion and syncer rows disappear. Nothing else: `local.IsAdminAvailable()` is already a stub returning true at HEAD (internal/server/local/stub.go:23) and at tag, so the login/auth gating (handler/user.go:237, auth.go:207) does not depend on heartbeats. `local.SetAdminStatus` set by the reporter feeds only the unreachable error message.
(d) Lab commits touching StartHeartbeat/runtime.go/admin_client.go: 0. The server files carry unrelated lab commits (api/server.go ~12, syncer/server.go 2 merges only).

## 5. Pipeline preview / dataflow dry-run (fc356f03d)

(a) Prod has it: api/apps/canvas_app.py:31,226,376 (queue_dataflow, CANVAS_DEBUG_DOC_ID), api/apps/restful_apis/agent_api.py:53,1337,1715; web dataflow-result and agent pipeline-run-sheet exist in prod web (web/src/utils/api.ts, locales).
(b) Lab: internal/handler/agent.go (HEAD still has the inline implementation: dataflow_canvas branch in agent chat-completions, v1.0.0 agent.go:1210-1222), internal/ingestion/task/{debug.go,debug_log_sink.go,debug_result_dsl.go,pipeline_executor.go:100,244,255,415,1234 IsDebug()}, web/src/pages/agent/{pipeline-log-sheet,pipeline-run-sheet,hooks/use-run-dataflow.ts}, web/src/pages/dataflow-result. No fork-package or sidecar reference (grep of forkanswer/forkeval/forkmode/forkprofile/forkquery/forksettings for IsDebug|dataflow empty).
(c) At tag: internal/handler/stub.go:106-114 `runPipelinePreview` -> `respondFeatureDisabled(c, license.ErrFeatureDisabled)`; `initPipelinePreview`/`mergePipelinePreviewResult` no-ops; internal/ingestion/task/stub.go: `IsDebug()` false, preview hooks no-op; web run/log sheets and dataflow-service deleted, dataflow-result/view.tsx kept as a read-only view. Running a dataflow canvas without a document from the agent UI returns "feature disabled".
(d) Lab commits on preview files: none specific. pipeline_executor.go: c809eba15 (D2/D3 fork parse path, 3 changed lines), cc7dc4b2d (Gate A, 33 lines): neither touches debug/preview lines (grep of the diffs for debug|preview empty). internal/service/agent.go: ec16e9571, 11d00069e, 22dd8faf9, 3efed5570 (fork join rule / pyvalue / REST ids; unrelated). web/src/pages/agent/*, dataflow-result/*: 0.
Note: commit is a large rewrite (93 files); the strongest rule outcome depends on whether the operator counts "prod has it" alone as enough.

## 6. Timeline compile kind (18a0b0b4f)

(a) Prod has it: rag/advanced_rag/knowlege_compile/structure.py:2547 (`cleanup_timeline_isolated_entities`); rag/svr/task_executor_refactor/dataset_structure_merger.py:86,95; prod Go internal/ingestion/component/knowledge_compiler/common/types.go:225.
(b) Lab: common/types.go:38,332,354; structure/chain.go:21,417; structure/structure.go:272; component.go:189; knowledge_compile/dataset_log.go:40,46,130; templates/timeline.yaml (display "List (Timeline)"); service/dataset/compilation_status.go:144,161; service/dataset_structure_graph.go:702; engine/types/compilation.go. Fork side: internal/forkquery/labdata/columns.go:278 names `timeline_task_id`/`timeline_task_finish_at` (shared-schema columns, not the kind); sidecar vendor structure.py has timeline. Lab gate: the REPORT says it refuses per fork dataset only.
(c) At tag: `additionalKindTaskTypes` empty map (common/stub.go); `KindToVariant`/`KindToTaskType` return `ErrUnknownVariant` for "timeline" (common/types.go:331-334,355-358); compilation_template_service.go:306-312 filters built-in templates whose kind is unknown, so timeline.yaml is never offered; `structure.isChainKind` = list only; `postprocessAdditionalKind` returns rows unchanged. Existing datasets with a timeline template/kind get ErrUnknownVariant at compile; compilation_status.go still maps the name to "Timeline" for display of old logs.
(d) Lab commits: 0 on all the above files (common/types.go, structure/*, component.go, dataset_log.go, timeline.yaml, compilation_status.go, dataset_structure_graph.go, compilation_template_service.go, engine/types/compilation.go).

## 7. WPS formats (64bc9f3f4) and the L34 question

(a) Prod: no WPS parsing. `.wps` appears only as a doc-type suffix (api/utils/file_utils.py:68; internal/utility/file.go:140, same as upstream before 5b20c9cb6). `.wpt/.et/.ett/.dps/.dpt` absent (grep \bwps\b|\bwpt\b|\.ett|\bdps\b|\.dpt over *.py,*.go,*.ts,*.tsx,*.md excluding worktrees: only those two + unrelated "dps" variables). rag/app/naive.py:1217 (.docx), :1467 (.doc), table.py:464 (.xlsx?), presentation.py:141 (.pptx?): a `.wps` file reaches naive.py:1490 `NotImplementedError("file type not supported yet...")` (INFERRED from the branch list; not executed).
(b) Lab: routing added by 5b20c9cb6 (in the merge base, Oct 21): internal/utility/file.go:116,122,126,181; ingestion/component/parser_dispatch.go:257; service/document/document_parser_selection.go:45-46; service/document/document_dataset_update.go:640 (`isPresentationFile`, used at :557,:575 to force the presentation parser); ingestion/pipeline/template/ingestion_pipeline_presentation.json:75-76; wps_filetype_test.go; tests with fake content. No fork package or sidecar caller (vision_sidecar/vendor/api/utils/file_utils.py:68 is the prod `.wps` suffix only).
(c) At tag: 64bc9f3f4 removes them all, outright. NOTE its title is "remove retired parser options" and it also removes the `html4excel` parser option (internal/common/parser_config.go, csv/xls/xlsx parsers, office_table_render.go, web excel-to-html-form-field.tsx, ingestion_parser_config_migration.go): a second capability in the same commit, not in the REPORT's list. `.wps/.et/.dps` files then fall to the "no owner" path (comment at document_parser_selection.go:149 `rtf, ...`).
(d) Lab commits that touch the WPS lines: 0 (`git log -S'".dps"' db1cd5929..HEAD -- document_dataset_update.go` empty; `-S'wps'` over internal/ empty). Files with other lab commits: only document_dataset_update.go (~22, none on the WPS line).

### L34: do the office parsers read WPS content at HEAD? Evidence says: no, not as WPS.
- 5b20c9cb6 changes only mapping (file.go case labels, selection, dispatch, presentation template) and adds tests (stat: 8 files, no parser file changed).
- The parsers are office_oxide (github.com/yfedoseev/office_oxide/go v0.1.16, go.mod:74). Its supported set is 6 formats: DOCX XLSX PPTX DOC XLS PPT (README line 81; `OpenFromBytes` doc comment office_oxide.go:156 "format must be one of docx, xlsx, pptx, doc, xls, ppt"); no WPS/ET/DPS string anywhere in the Go module. internal/parser/parser/doc_parser.go passes "doc"; ppt_parser.go delegates to PPTXParser{format:"ppt"}; xls_parser.go "xls".
- Content sniffing: internal/parser/parser/office_try_parse.go:20-80 (`tryParseOffice`) recognises by magic: a ZIP with word/document.xml, xl/workbook.xml, ppt/presentation.xml, or a CFB with WordDocument / Workbook|Book / "PowerPoint Document" streams. A real Kingsoft binary container that lacks these streams classifies as OTHER and the file is kept as unrecognised (parser_try_parse_test.go `TestParserComponentKeepsUnrecognizedFormat`). So a WPS file parses only if it happens to be OOXML or MS-compatible CFB. INFERRED (not run): real WPS-private binaries are not parsed.
- Fixtures: no .wps/.wpt/.et/.ett/.dps/.dpt file exists in internal/ or test/ (find returned none). The tests that name `.wps` feed DOCX bytes under a renamed `.wps` name: internal/service/file/file_content_cgo_test.go:86-91 (`renamed.wps`, minimalDOCX) and internal/ingestion/component/parser_try_parse_test.go:95-97. They prove the misnamed-extension correction, not WPS reading. (The tag keeps these two tests without the wps names: file_content_cgo_test.go there lists only renamed.doc, renamed.xls.)
- So 64bc9f3f4's removal loses a routing label for files whose real content is OOXML/MS-CFB under a WPS extension; it loses no WPS-specific decoding. Prod never had either.

## Impact-check notes
- CodeGraph not used (text/literal questions and per-commit file sets); the enumerations are by `git grep`/`grep` over internal, cmd, vision_sidecar, web/src. A missed site would be a callback or method value (codegraph blind spot); e.g. router handler method values `r.fileCommitHandler.X` were found by grep (router.go:479-519), but any reflection/DI path to `NewFileCommitService` beyond server.go:329,349 / consumer.go:115 / service.go:89 would be missed.
- Sidecar reach for item 1 is by vendored file presence + import statements, not by a canonical-mode call path (not traced; RC-103 rule says do that before calling it a fork caller).
