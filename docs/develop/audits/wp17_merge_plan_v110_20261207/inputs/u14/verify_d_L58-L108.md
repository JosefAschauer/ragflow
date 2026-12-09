# U14 invariant verification, range D: L60, L64, L65, L58, L66-L108 (read-only)

Tree: /home/jo/rf/ragflow_go-wp17, branch wp17/merge-v110, tip b3435a7e5; BASE 72032afa8; merge 4d904b8ed.
Doc: docs/develop/go_lab_rebase_prompt.md lines 3884-5116. vision_sidecar/ unchanged BASE..tip
(`git diff 72032afa8 b3435a7e5 --stat -- vision_sidecar` empty).

## SUMMARY

BROKEN: none. No rule in L60, L64, L65, L58, L66-L108 is false at b3435a7e5.

Finding needing a lead ruling (merge-introduced, not recorded in L108):
- UNIT L96 | VERDICT HOLDS + F1 | REASON upstream df95cdb6b adds a fourth Go writer of joined prose,
  `lyt.JoinPageContinuations` (pdf/parser.go:635), whose `pageContinuationSeparator`
  (pdf/layout/page_continuations.go:155-163) is not invariant 297's `wrapSeparator`; L96 covers "all three writers" |
  EVIDENCE file absent at 72032afa8, present at tip | SCOPE a ruling: route it through `wrapSeparator` or record it in
  L96/L108 as an accepted upstream divergence.

ANCHOR-STALE (all names exist; labels, values or vendor wording are old):
- L64: pin package labels `admin` TestDeleteUser* (4) -> `service` (internal/service/user_delete_router_order_test.go,
  moved by the merge); `service` TestWikiGraphKeywordSearchGate -> `service/datasetartifact`; "admin user delete" ->
  `service.UserDeletionService`. Merge-caused relocation.
- L58: "`enrichmentRulesVersion` = 2" -> 5 (forkrun/enrich_failure.go:149; 5 at BASE too, pre-existing).
- L71: `PER_FILE_COMMITS`/`RC144_COMMIT` wording -> base entries at de13f98db (test_vendor.py:136 `{}`); llm_service.py usage
  line 416 -> 421. Pre-existing (L105 re-vendor).
- L72, L73, L76, L79: `PER_FILE_COMMITS` / `RC144_COMMIT` / `RC211_COMMIT` / `RC232A_COMMIT` wording -> base de13f98db.
  Pre-existing (L105).
- L74 (verdict HOLDS, same L105 wording: "24 files at 488e7379c (`PER_FILE_COMMITS`)").
Minor wording drift, not counted: L70 "mocks only mermaid" (parser-config-validation.test.ts also mocks `@/routes`,
unchanged since BASE).

Counts (47 sections): HOLDS 40; HOLDS, ANCHOR-STALE 7 (L58, L64, L71, L72, L73, L76, L79); BROKEN 0;
UNVERIFIABLE 0 (L108's `ee`-build and log-file claims noted as not verifiable here). L60 was checked at the anchor level
only; its lexical-spec content belongs to the other range agent.
Post-merge checks the sections ask for and this read-only pass did not run: L68 `pipeline_replay.mjs` (remark plugin file
changed), L77 locale-keys Jest pin, L108 R32 web red-set gate.

## Sections (file order)

### L60 — Upstream datasets on qdrant: one collection per dataset (`qdrant.ChunkStore`)
VERDICT: HOLDS (anchor check only; the Qdrant lexical-spec content is verified by the other range agent per the task)
Merge touched: chunkstore.go, chunkstore_lexical.go, chunkstore_search.go, chunkstore_update.go (U10, U12).
Evidence: `lexicalSpecVersion = "u7-lexical-2-fnv1a32"` chunkstore_lexical.go:28; titles `{"title_tks", 2}`, `{"title_sm_tks", 2}` :44-45;
ES empty-Fields default titles ^10/^5 at internal/engine/internal/esoscommon/chunkfuncs.go:73; `esMatches` in
chunkstore_fake_test.go:602; `TestQueryBuilderFieldsPassLexicalGate` lexical_querybuilder_test.go:15;
`TestChunkStoreLexicalUpdateKeepsAConcurrentWrite` chunkstore_write_test.go:420; docker/go-lab-qdrant-it.sh present.
Stale cites: none (bare `bm25_service.go` is internal/agentic_rag/bm25_service.go).

### L64 — The qdrant engine is a fork-owned router per dataset kind
VERDICT: HOLDS, ANCHOR-STALE
Merge touched: internal/engine/fork_qdrant_router.go unchanged BASE..tip; DocEngine interface in engine.go unchanged
(only engine-type consts and a MessageQueue comment). Upstream's new optional interfaces `engine.ChunkGrouper`
(group.go:14) and `types.RowWalker` (types/walker.go:48) are implemented by neither `qdrant.DocEngine` nor the router;
their callers fall back to the generic `Search`/offset paging (group.go:28, walk.go:20,26), which the router routes, so
the "optional interface passed on or withheld" rule is not triggered. `admin/user_delete.go` moved to
internal/service/user_delete.go; `dataset_artifact_service.go` moved to internal/service/datasetartifact/service.go.
Evidence:
- Ten gate entries still call `engine.RefuseDatasetFeature`: chat_pipeline.go:1688 (graph_search), :1692 (text_to_sql),
  deep_researcher.go:195, dify_retrieval_handler.go:297, wikisearch/engine_service.go:76, agent/tool/wiki_query.go:94,
  agentic_rag/tool_graph_explore.go:157, nlp/datasetnav.go:233,262 via `refuseKeywordSearch` :288-293,
  datasetartifact/service.go:1285.
- Router wiring: `store.AdmitCreate = router.admitCreate` fork_qdrant_router.go:64; `ErrSearchWithoutDatasets` :79/:262;
  `ErrForkMixedRetrieval` :236; `ErrUpstreamDatasetMissing` :74/:133.
- deleteDataset: pre-row-tx upstream drop that stops on failure crud.go:681-687; post-commit `dropUpstreamStoreAfterDelete`
  crud.go:840 (def :878, failure logged). User delete: per-dataset qdrant drop in `preStageExternal`
  user_delete.go:244-248; post-commit `dropDatasetStoresAfterDelete` :276 (def :667, failure logged) in `CleanupUserExternal`.
- `selectsVectorColumn` nlp/retrieval.go:697,1634; `fetchScoped` agentic_rag/grep_service.go:150; `structureNodeLoader`
  tool_navigate_structure.go:758; `checkRename` document_dataset_update.go:988; bounded `GetFields` JSON-renders maps
  qdrant/docengine.go:1097.
- Every named pin exists at the tip (list in "Impact checked").
Stale cites (package labels in the Pins list; names exist):
- `admin` `TestDeleteUserDropsBeforeTheProfileRowGoes`, `TestDeleteUserDropsOtherTenantDatasetsPerDataset`,
  `TestDeleteUserDropsUpstreamStoresAgainAfterTheCommit`, `TestDeleteUserPostCommitDropFailureIsLogged` -> package
  `service` (internal/service/user_delete_router_order_test.go:34,62,126,141; moved by the merge, R098 rename).
- `service` `TestWikiGraphKeywordSearchGate` -> `service/datasetartifact` (internal/service/datasetartifact/feature_gate_test.go:50).
- Text "admin user delete" -> the user delete now lives in `service.UserDeletionService` (internal/service/user_delete.go).

### L65 — A dataset's kind is read per dataset; `?dataset_kind`
VERDICT: HOLDS
Merge touched: internal/handler/dataset.go (upstream `operationLog` removal and permission refs; `createDatasetKind`
body unchanged), internal/service/document/document_dataset_update.go.
Evidence: `createDatasetKind` handler/dataset.go:237, called :286 before the body is read; `DatasetService.ForkSettingsMode`
dataset/fork_routes.go:41, `ForkDataset` :47; `DocumentService.ForkDataset` document/fork_document_update.go:33;
no `DocumentService.ForkSettingsMode` at the tip; `validateDocumentName` reads `s.ForkDataset(ctx, doc.KbID)`
document_dataset_update.go:700. Five goldens `internal/service/dataset/testdata/upstream_*.json` present; web Jest
files dataset-creating-dialog.test.tsx, upstream-save-body.test.tsx, use-rename-dataset.test.tsx present; all Go pins exist.
Stale cites: none.

### L58 — Enrichment failure classified by facts; equal-time yield; no retry cap
VERDICT: HOLDS, ANCHOR-STALE (one historical value, pre-existing)
Merge touched: cmd/enrichment_verdicts.go deleted (conversion moved to the migrate hook, as the section says);
forkindex/enrichment.go comment only; enrichment_recovery_test.go digest re-recorded (L108 E-d); vision_sidecar unchanged.
Evidence: `MigrateLegacyEnrichmentVerdicts` enrichment_migration.go:45, `RequireEnrichmentVerdictsMigrated` :76;
`migrateForkSteps` migration/fork_steps.go:21-34, `forkStepsReady` :38-48, called from migration/runner.go:68,88;
cmd/ragflow_server.go:544-546 (standalone refused under fork mode), :551-566 (NeedsMigration, only standalone/--migrate run it);
`markerRearmsFailed = true` forkrun/enrichment.go:278; `dao.RetryLockConflicts` dao/lock_conflict.go:49;
`fork_resource_hold` in forkmodetest.ForbidForkTables list forkmodetest.go:30; `startForkSweeps` fork_document.go:348
(called ingestion_service.go:345); `TestEnrichResourceWireGolden` in visioncanonical (enrich_wire_test.go:14),
forkindex (resource_test.go:43), forkrun (enrich_test.go:183); `TestEnrichmentRulesDigest` enrichment_recovery_test.go:106.
Stale cites: "`enrichmentRulesVersion` = 2" (F2 paragraph) -> the constant is 5 at the tip and at BASE
(forkrun/enrich_failure.go:149); pre-existing narrative, not a merge effect.

### L66 — HuggingFace driver embeds through the fork's jina runtime
VERDICT: HOLDS
Merge touched: internal/entity/models/types.go, internal/service/model_factory.go, cmd/fork_mode.go,
huggingface_runtime_test.go; huggingface.go and huggingface_runtime.go unchanged.
Evidence: `Embed` begins with the `jinaRuntimeRoot` guard huggingface.go:123-129 (before any other check);
`APIConfig.Profile`/`RuntimeModelName` types.go:373-374; filled at model_factory.go:1136 (`runtimeModelFields` :399) inside
`resolveTenantModel` (:1105); the forkquery `Profile:`/`RuntimeModelName:` writers (route/models.go:191, vision.go:144)
fill the forkquery `ModelConfig`/`VisionConfig`, not `APIConfig`, as at BASE; `initForkMode` calls
`models.SetRuntimeEndpoints` cmd/fork_mode.go:19; config parse fork_sidecar_config.go:493-495; golden
vision_sidecar/testdata/hf_runtime_embed_golden.json present; all pins exist (TestHFRuntime* = 30 functions).
Stale cites: none.

(L67-L88 below were verified by a read-only fork of this verifier; facts as it reported them, git-grep based at b3435a7e5.)

### L67 — preprocessLaTeX keeps the fork's delimiters
VERDICT: HOLDS. Merge touched: none (web/src/utils/chat.ts, chat.test.ts unchanged). Evidence: chat.ts:139-140 lazy
`(\\+)\[`/`(\\+)\(` without lookbehind; `unescapeEquation` :149, `normalizeEquation` :166, `decodeAngleBracketEntities` :283;
chat.test.ts 27 cases (#13134 :71, P2-P17 table :103). Stale cites: none.

### L68 — HighLightMarkdown sanitizes the tree only
VERDICT: HOLDS. Merge touched: web/src/constants/markdown-remark-plugins.ts (`remarkGfm` -> `[remarkGfm,{singleTilde:false}]`;
order unchanged). Evidence: highlight-markdown/index.tsx:53 `preprocessLaTeX(children)`; :63-66 rehypeRaw,
RehypeSanitizeAssistantMarkdown, rehypeKatex; no DOMPurify; pin __tests__/index.test.tsx exists. Note: the remark-plugin
file changed, so the section's `pipeline_replay.mjs` re-run applies (not run here, read-only). Stale cites: none.

### L69 — lab web nginx on 127.0.0.1:13000
VERDICT: HOLDS. Merge touched: web/src/utils/api.ts, web/vite.config.ts. Evidence: vite proxy prefixes still `/api/v1/admin`,
`/api`, `/v1` (vite.config.ts:47-57; merge added an `@/ee` alias and es2020); api.ts:17-18 `webAPI='/v1'`, `restAPIv1='/api/v1'`,
no new root prefix; ragflow.go-lab.conf:22 `proxy_request_buffering off`, `^~` locations :49/54/59. Stale cites: none.

### L70 — Jest transformer runs babel only for hoisted jest calls
VERDICT: HOLDS. Merge touched: web/package.json. Evidence: no `esbuild-jest`; @babel/core, plugin-transform-modules-commonjs,
preset-typescript, babel-plugin-jest-hoist, esbuild in devDependencies; jest-esbuild-transformer.cjs unchanged (:17 regex);
its test has 9 cases. Wording drift, unchanged since BASE: parser-config-validation.test.ts mocks `@/routes` (:7) as well as
`mermaid` (:11) ("mocks only mermaid"). Stale cites: none.

### L71 — RC-144 per-file vendor closure at fork 488e7379c
VERDICT: HOLDS, ANCHOR-STALE (pre-existing: L105 re-vendor at de13f98db, before the merge; vision_sidecar unchanged BASE..tip)
Evidence: vision_sidecar/test_vendor.py:136 `PER_FILE_COMMITS = {}`; no `RC144_COMMIT` constant; manifest `source_head`
de13f98db, which has 488e7379c, 1d2360ebc, 606afdaa5, 121177aa2 as ancestors (`git -C ragflow_p1 merge-base --is-ancestor`),
so "at 488e7379c or later" holds. Stale cites: "`PER_FILE_COMMITS` (the 34 at `RC144_COMMIT`)" -> base entries at de13f98db;
"llm_service.py usage lines 260/266/349/368/416" -> 260/266/349/368/421 (vendor/api/db/services/llm_service.py:421).

### L72 — vendor carries the fork's JSON test data and scripts
VERDICT: HOLDS, ANCHOR-STALE (pre-existing). Evidence: vendor_tool.py:26-30 `EXACT` (three scripts,
docker/jina_runtime/server.py, `_db_isolation` pair), `TEST_DATA_ROOTS` :32, `safe_name` :39, `.json` admit :53; pin
`test_test_data_allowlist` test_vendor.py:275. Stale cites: "`inv231_stub_turn_golden.json` (`PER_FILE_COMMITS`) at
488e7379c" -> base entry at de13f98db.

### L73 — tests of moved code move with it
VERDICT: HOLDS, ANCHOR-STALE (pre-existing). Evidence: the five files are base entries at de13f98db; `PER_FILE_COMMITS`
is empty (test_vendor.py:136). Stale cites: "`PER_FILE_COMMITS` entries at `RC144_COMMIT`" -> base de13f98db (L105).

### L74 — RC-166 unit-tree isolation and fork tests in the vendor
VERDICT: HOLDS (same L105 wording staleness as L71: "24 files at 488e7379c (`PER_FILE_COMMITS`)" -> base de13f98db).
Evidence: `EXACT` admits both files (vendor_tool.py:30); pin `test_unit_conftest_and_its_isolation_module_move_together`
test_vendor.py:298.

### L75 — `$$…$$` inside a paragraph renders as display math
VERDICT: HOLDS. Merge touched: markdown-remark-plugins.ts (gfm option only). Evidence: remarkMath, remarkDisplayMath,
remarkBreaks in order; remark-display-math.ts and its test (18 cases, D1-D19 labels) present. Stale cites: none.

### L76 — provider streams closed by their owner; retry only before visible output
VERDICT: HOLDS, ANCHOR-STALE (pre-existing). Evidence: test_chat_model_rc211_stream_close.py, test_stream_close_rc211.py,
test_chat_model_rc210_stream_retry.py vendored; canonical_answer.py, harness/w2a_step0.py unchanged.
Stale cites: "`RC211_COMMIT` in `PER_FILE_COMMITS` … 10 remain" -> no such constant; base de13f98db.

### L77 — fork dataset forms translate only existing keys
VERDICT: HOLDS. Merge touched: web/src/locales/en.ts, zh.ts, setting/fork-profile/*. Evidence: `llmModel`, `tocExtraction`,
`tocExtractionTip`, `corpusGaps`, `corpusGapsTip`, `corpusGapsPage` each present once in en and zh; locale-keys.test.ts:51-57
scans the three roots incl. corpus-gaps; not on the web known-red list (pin not run here). Stale cites: none.

### L78 — corpus gaps page renders the Go coverage answer
VERDICT: HOLDS. Merge touched: routes.tsx, __mocks__/routes.js, sidebar/index.tsx, knowledge-service.ts, api.ts.
Evidence: routes.tsx:77 and child :277; mock routes.js:63; sidebar/index.tsx:72; api.ts:199 `datasetCoverage`;
knowledge-service.ts:385,390; `TestCoverageResultGolden` forkeval/jobs/runner_test.go:593; `TestGetCoverageDoneGolden`
handler/fork_eval_test.go:675; Jest pins present. Stale cites: none.

### L79 — streaming final carries `answer_tail`; grounded Stage-2 honours quote=False
VERDICT: HOLDS, ANCHOR-STALE (pre-existing). Merge touched: openai_chat.go, chat_pipeline.go (no fork-related hunk).
Evidence: openai_chat.go:338 through `s.pipeline.AsyncChat`; fork datasets refused by `forkGuard` chat_pipeline.go:419-435
(built :110 `forkprofile.Guard(dao.ErrForkChat)`); test_rc209_answer_tail.py, test_rc232a_quote_off_grounded.py,
test_openai_stream_no_duplicate.py vendored. Stale cites: "`RC232A_COMMIT` in `PER_FILE_COMMITS`" -> base de13f98db.

### L80 — fork chat turn on the dialog columns Go checked
VERDICT: HOLDS. Merge touched: dao/chat_session.go, service/chat_session.go (no column-text lines). Evidence:
`DialogColumnTexts` dao/chat_session.go:216, `GetDialogWithColumnTexts` :235, read by ChatCompletions service/chat_session.go:1256;
forkanswer/contract.go:86 `DialogColumns`, set chat_fork.go:240; `TestDialogColumnsGolden` contract_test.go:322; golden
vision_sidecar/testdata/answer_dialog_columns.json; sidecar `DialogColumnsTests`/`DialogColumnsDecodeTests`
test_canonical_answer.py:1028,1045. Stale cites: none.

### L81 — six vision ingestion keys follow the dataset; stages is a collection-schema setting
VERDICT: HOLDS. Merge touched: forksettings/forksettings.go (one line outside parser_config.go), forkquery/gateway_test.go.
Evidence: `visionParserConfigKeys` forksettings/parser_config.go:183 (six keys); `checkSplitStage1` forkquery/shapes.go:781
(called :747); `vision_query_<shape>` counted gateway.go:216; `TestStagesThreeRequestsAreAdmitted`/`TestStagesThreeRefusals`
stages3_test.go:46,123; golden rc247_stages3_requests.json; `planForkVisionSteps`/`VisionCollectionState` absent as required.
Stale cites: none.

### L82 — the chat stream's flush buffer keeps every chunk's audio
VERDICT: HOLDS. Merge touched: none in chat-stream/ (use-send-chat-message.ts changed, still imports run-stream).
Evidence: run-stream.ts:17 imports and :101 uses `mergePendingChunk` (chat-stream/utils.ts:17); pin
__tests__/run-stream-audio.test.ts. Stale cites: none.

### L83 — commit head, file delete, dataset delete read under row locks
VERDICT: HOLDS. Merge touched: service/dataset/crud.go; entity/file_commit.go (comment only); file_commit.go and
file_delete.go unchanged. Evidence: `deleteDataset` crud.go:574 row tx: folder rows by id FOR UPDATE (:713-721), mappings
then File rows (:723-742), documents FOR UPDATE + snapshot compare -> `ErrDatasetChanged` (:747-756); `%w` wrapping;
`deleteDatasetErrorCode` :41 -> CodeConflict, used :552; `ErrFileLinked` file_delete.go:76 raised :148 in `deleteFileRow`
:132; `DeleteByIDs` :189; `ErrCommitFolderChanged` file_commit.go:411; three MySQL pins present. Stale cites: none.

### L84 — commit targets' ancestors are folders of the commit folder's tenant
VERDICT: HOLDS. Merge touched: none. Evidence: `authorizeCommitTargets` file_commit.go:648 -> `commitAncestorsInTenant`
:663; check :737 (tenant equal, type folder); pins file_commit_ancestor_test.go and
`TestCommitAncestorsUpToCommitFolderOnMySQL` (file_commit_ancestor_mysql_integration_test.go:13). Stale cites: none.

### L85 — skill-space cleanup keeps "deleting" until its folder is gone
VERDICT: HOLDS. Merge touched: service/skill_space.go (imports, CreateSpace embedding default, folder owner grant
dropped; `asyncDeleteSpace` untouched). Evidence: `asyncDeleteSpace` :584, `spaceCleanupRunning` :576 used :589/:593;
pin skill_space_delete_retry_test.go. Stale cites: none.

### L86 — Go chat TTS audio is per-delta hex on every stream
VERDICT: HOLDS. Merge touched: chat_pipeline.go (TTS text-cleaning regexes, re-indent), chat_session.go. Evidence:
`synthesizeTTS` chat_pipeline.go:2782 returns `hex.EncodeToString` (:2805); `AudioBinary` forwarded chat_session.go:1502,
1529,1567,1663,1776; pins chat_session_stream_audio_test.go, `TestSynthesizeTTS_ReturnsHexString` chat_pipeline_test.go:2479,
`TestStreamChatbotTurn_*` (10, bot_completion_history_test.go:1121,1179). Stale cites: none.

### L87 — mixed fork+upstream dataset sets refused at save; Dify refusals are 400
VERDICT: HOLDS. Merge touched: service/search.go, dify_retrieval_handler.go and tests. Evidence: `RefuseMixed` in
`validateCreateDatasetIDs` chat.go:465, `validateRESTDatasetIDs` chat.go:1271, `UpdateSearch` search.go:626 (after the
per-id OperationUse loop :613-624); Dify 400 `CodeDataError` for `ErrForkMixedRetrieval` dify_retrieval_handler.go:290 and
`ErrForkRetrieval` :449; web rename sends `search_config: {}` next-searches/hooks.ts:382; pin files present. Stale cites: none.

### L88 — chunk feedback weighs an unscored chunk min(mean, max)
VERDICT: HOLDS. Merge touched: service/chat_session.go (`vectorHasSignal` hunks, not in `allocateFeedbackDeltas`).
Evidence: `allocateFeedbackDeltas` chat_session.go:876, mean bounded by `scoredMax` :889-904;
`TestAllocateFeedbackDeltas_RelevanceShapes` chat_session_test.go:1089. Stale cites: none.

(L89-L107 below were verified by a second read-only fork; facts as it reported them, git-grep/sed based at b3435a7e5;
the L96 finding was re-checked by the parent.)

### L89 — Sidecar re-vendor at fork 317a1ee02
VERDICT: HOLDS. Merge touched: none (vision_sidecar unchanged). Evidence: `VENDOR1128_COMMIT` in test_vendor.py; named
vendored files present. Stale cites: none.

### L90 — Ingest overlay mirrors the dataset for stages and toolkit
VERDICT: HOLDS. Merge touched: none. Evidence: pins in vision_sidecar/test_canonical_plan.py; plan_enrichment_golden.json,
fork_settings_golden.json unchanged. Stale cites: none.

### L91 — A failed symbol-map listing is a read failure
VERDICT: HOLDS. Merge touched: none (probe_r10_test.go, fork_eval_r10_test.go, symbol_maps_test.go, probe_compute_goldens.json
unchanged). Evidence: `TestProbeDecodesTheListingGoldens` exists; golden cases `symbol_maps_failed`, `plan_failed` present.
Stale cites: none.

### L92 — Text layer's encoded word space (invariant 286 + boundary space)
VERDICT: HOLDS. Merge touched: deepdoc/parser/pdf/parser.go (+1 line, `JoinPageContinuations`), parser_ocr.go (no
`TextX0/TextX1/LineSpaces/SameLineSpaces` line). Evidence: `AttachLineSpaces` at the end of `processPageBoxes`
(parser.go:361, func :310); `buildTextBoxes` copies (parser_ocr.go:664-665) and clears (:687); `TextMerge` parser.go:604
before `Dehyphenate` :615; chars_boxes.go, layout.go, text_layer_space.go, dehyphen.go, goldens unchanged; pins present.
Stale cites: none.

### L93 — Chat audio fed once per flush; SSE hook buffers undelivered segments
VERDICT: HOLDS. Merge touched: web/src/hooks/logic-hooks.ts (pagination total, assistant-only `isSameAnswer`),
message-item/group-button.tsx (delete as dropdown, `streaming` prop kept), use-send-chat-message.ts (auto-scroll).
Evidence: logic-hooks.ts imports `nextAudioFlushSeq` :29, `pendingAudio` ref :315, drop on `audioSeq` :322-324, reset :364,
stamping :403-416; chat-completion-stream.ts and use-send-single-message.ts unchanged; five pin files present. Stale cites: none.

### L94 — Speech player fed once ready; remount feeds an unplayed flush only while streaming
VERDICT: HOLDS. Merge touched: group-button.tsx (UI only; `streaming` :56-57,67,83; index.tsx:144 `streaming={loading}`).
Evidence: message-item/hooks.ts unchanged (`fedFlushSeqs` :75, `pending` :107); RC-292 block in use-speech-flush.test.ts;
"pin 15" use-send-message-with-sse-audio.test.tsx:305; utils/audio-flush-seq.test.ts present. Stale cites: none.

### L95 — Go legacy stream's closing frame is the final event
VERDICT: HOLDS. Merge touched: service/chat_session.go (legacy-branch rule intact, see L101 :1460-1477). Evidence:
`TestChatCompletionsLegacyClosingFrameIsTheFinal`, `TestChatCompletionsStreamDeltaCarriesItsAudio` exist. Stale cites: none.

### L96 — Geometric word-space guard is the unspaced class plus pdf.IsCJK
VERDICT: HOLDS for the rule as written (the three named writers), with FINDING F1 (merge-introduced, not recorded in L108)
Merge touched: none of the named files (chars_boxes.go `hasUnspacedScript` :19, `LineToTextBox` :253; layout.go
`mergeTwoBoxes` :702; text_layer_space.go `wrapSeparator` :122 unchanged; pins and rc408_wrap_cells.json present).
F1 (UNIT L96, VERDICT finding/ruling needed):
- REASON: upstream `df95cdb6b` (#22242), taken by the merge, adds a fourth Go writer that joins wrapped prose: page-break
  continuation, `lyt.JoinPageContinuations` (internal/deepdoc/parser/pdf/parser.go:635, after `MergeCaptions`), with its own
  separator `pageContinuationSeparator` (internal/deepdoc/parser/pdf/layout/page_continuations.go:155-163): no space only when
  both sides are Han/Hiragana/Katakana/U+30FC, after `-`/U+2010/U+2011, or before punctuation; otherwise `" "`. That is not
  invariant 297's `wrapSeparator` (e.g. Han then Latin gets a space; Thai (Line_Break SA) and Hangul cases differ; a trailing
  hyphen is kept with no space). The vendored fork parser has no page-continuation join.
- EVIDENCE: `git cat-file -e 72032afa8:internal/deepdoc/parser/pdf/layout/page_continuations.go` -> absent at BASE;
  page_continuations.go:155-167 at the tip; L96 text names "all three writers".
- Reach: the Go deepdoc PDF path (upstream-profile documents); fork-profile PDFs parse in the sidecar.
- SCOPE: a lead ruling only: route the page-continuation join through `wrapSeparator`, or record it in L96/L108 as an
  accepted upstream divergence. Regression class: new upstream behaviour, not a lab rule turned false.
Stale cites: none.

### L97 — In-box hyphen rejoin needs same-line evidence
VERDICT: HOLDS. Merge touched: parser_ocr.go (not the `SameLineSpaces` lines). Evidence: `sameLineGlyphs` chars_boxes.go:355,
`cleanIntraWordHyphens` dehyphen.go:172, copy/clear parser_ocr.go:665,687; seven pins present. Stale cites: none.

### L98 — Chat and Ask finals carry the fork's think form
VERDICT: HOLDS. Merge touched: chat_pipeline.go, chat_session.go, openai_chat.go, fork_visible_answer_test.go. Evidence:
`ForkVisibleAnswer`/`RemoveReasoningContent` think_tag.go:410/428 (unchanged); `decorateStreamFinal` chat_pipeline.go:3595;
`agenticFinalAnswer` agentic_pipeline.go:480; `answerIsError` chat_session.go:1729 called five times (:1422,:1460,:1501,:1554,
:1695); `nonStreamVisibleAnswer` chat_session.go:1699, openai_chat.go:478. Stale cites: none.

### L99 — Ask and chat citations follow the fork's `insert_citations`
VERDICT: HOLDS. Merge touched: citation.go (upstream `[ref=12]`/`ref:12` normalisation and URL guard, outside
`splitAnswer`/`applyCitations`), citation_text.go (comment), ask_service.go (compliance filter, `Message`). Evidence:
`InsertCitations` citation.go:158 with `nlp.HybridSimilarity` :201; Ask weights 0.7/0.3 ask_service.go:120-121,371;
`HydrateChunkVectors` chat_pipeline.go:3153 gained an OpenGauss per-dataset dimension branch (not an engine skip);
`decorateAnswer` still hydrates with a probe encode, no `dim > 0` gate (:3380-3394). Stale cites: none.

### L100 — Plain chat streams parse think tags; OpenAI routes reasoning by markers
VERDICT: HOLDS. Merge touched: chat_pipeline.go, openai_chat.go (unrelated hunks), chat_channel_rest.go, chat_channel_test.go.
Evidence: `plainThinkStream` drives AsyncChat (chat_pipeline.go:1474) and AsyncChatSolo (:1922); `endReasoning` :5683;
`openAIStreamEvents` openai_chat.go:595; `consumeChatChannelRESTStream` chat_channel_rest.go:107, think state :186-202 within
the cited :179-203; `lastModelFull`, `BufferAnswerDelta` absent from non-test code; pins present. Stale cites: none.

### L101 — Retrieval stream final replaces the stored turn; solo keeps the deltas
VERDICT: HOLDS. Merge touched: chat_session.go (cites written at the merge; untouched by U4/U10/U11/U12). Evidence: store rule
:1427-1430, `setAssistantDisplay` :1438-1440, save :1448-1450, reset :1453-1456, `compactSessionAssistant` calls :1477,:1553
(func :2111-2116), `messagesForDisplay` :2157; four pins present. Stale cites: none.

### L102 — Sub-folder listing excludes a self-parented root
VERDICT: HOLDS. Merge touched: internal/dao/file.go (filter kept). Evidence: `ListFolderByParentID` binds
`parent_id = ? AND id != ? AND type = ?` dao/file.go:392; only caller `collectAllFilesRecursive` file_commit.go:1530,1538; three
pins present. Stale cites: none.

### L103 — Evidence-budget render takes the delivery question
VERDICT: HOLDS. Merge touched: none (sidecar). Evidence: pin
`test_rc139_budget_render_takes_the_delivery_question_under_cross_languages` in vendored test_dialog_service_final_answer.py.
Stale cites: none.

### L104 — Existence probes fail closed; one storage probe
VERDICT: HOLDS. Merge touched: internal/storage/* (new remove.go `RemoveBlob` without probe; gcs/minio/oss/s3base hunks in
Put/health/list/bucket-delete, not `Remove`/`ObjectExists`), document_upload.go, document_metadata.go, document_artifact.go,
document_parse.go, chunk.go, user_delete.go (moved from internal/admin), existence_probe_test.go, chunk_image_restore_test.go.
Evidence: no `ObjExist` at the tip; `ObjectExists` storage/types.go:82; every production call returns its error (chunk.go:2630,
2648; document_upload.go:99-105,181,542; document_artifact.go:222; dataset/crud.go:634; linked_file_repair.go;
file_folder.go:932); `restoreChunkImage` :2694 and `removeChunkImage` :2713 carry no probe; `documentMetadataExists` :69,
:691, :741; `writeDocumentMetadataStore` :635; `writeDocumentMetadataSnapshot` :655 (clear then write); user_delete.go:485-486
Remove; `CleanupUserExternal` :267-272; pins present. Stale cites: none.

### L105 — Sidecar R1 re-vendor at fork de13f98db
VERDICT: HOLDS. Merge touched: none. Evidence: `R1_COMMIT` in test_vendor.py; test_rc410_chunk_order.py:472 patches
`KnowledgebaseService.get_vision_generation`. Stale cites: none.

### L106 — The think parser treats every chunk as a delta
VERDICT: HOLDS. Merge touched: none (think_tag.go, think_tag_test.go, rc352_think_routing_test.go unchanged). Evidence:
`NextThinkDelta` think_tag.go:189; no `lastModelFull`; vendored `_think_delta_events` dialog_service.py:5002 with
`state.full_text += chunk` inside the cited :5024-5030; pins present. Stale cites: none.

### L107 — The vision collection generation
VERDICT: HOLDS. Merge touched: forksettings/forksettings.go (1 line), ingestion_task_service.go (S3-C2 return type),
user_delete.go (moved). Evidence: the codec is the only `"_vision"` builder (vision_name.go:24,42,83,109);
`MarkCompletedIfGeneration` ingestion_task_service.go:763 locks the task row FOR UPDATE (:770) then reads
`VisionGenerationForShare` (:785); `VisionChangeDecision` forksettings/vision.go:208, `ConvergeVisionQuantization`/
`ConvergeDeadline` converge.go:59/32, `requireVisionGeneration` dao/vision_generation_migration.go:43,
`failVisionGenerationChanged` ingestion_service.go:1137, `RecordVisionSettingsAt` fork_profile.go:94, `purgeDocumentAt`
forkrun/purge.go:139, `DecodeEnrichmentVerdict` forkrun/enrichment.go:160; `DropDatasetVisionCollections` after the row tx
(dataset/crud.go:862; user_delete.go:278 -> :689 via `CleanupUserExternal`). Stale cites: none.

### L108 — Upstream v1.1.0 merge decisions (WP17 U3)
VERDICT: HOLDS (every path:line cite checked at the tip; all point at the named symbol or span)
Post-merge commits touched cited files: cmd/ragflow_server.go (U11: +38 at :400, -23 at :444); internal/service/nlp/
query_builder*.go (U12); qdrant chunkstore_update.go (U10). The doc was amended in those commits; the cited lines match the tip.
Evidence (cite -> tip line content):
- D1: router.go:494 file-commit routes .. :532, comment :534-536, `registerWikiPageVersionRoutesEE(v1)` :537 (stub
  router/stub.go:60); database.go:635 appends `FileCommit`, `FileCommitItem`; writer.go:514 call, :614 def, :620
  `wikiPageCommitTargetForProduct`, :629 `RecordPageEdit`.
- D2: types.go iota: Decision 1<<9, `ModelTypeScoring` 1<<10 (types.go:48-59). D3: no WPS format in Go or web lists (only
  preview comments and a license test string mention WPS).
- D3b: `deprecatedHTML4Excel` office_table_render.go:512-521 (warns only when enabled), called csv_parser.go:78,
  xls_parser.go:61, xlsx_parser.go:55; `ingestionRetiredFlatKeys` :211-223 holds html4excel, task_page_size; owned keys
  (incl. retired) deleted :383-393; pipeline/no-template early returns :348-356; forksettings/parser_config.go:69
  `"html4excel": false`; no html4excel in internal/common/parser_config.go or ingestion/component/parser.go;
  web/src/components/excel-to-html-form-field.tsx present.
- D4: `lockAccessibleDatasetForUpdate` called at dataset/fork_routes.go:582 and update.go:212 (def :741).
- D7: `StartAdminHeartbeat` admin_heartbeat.go:41, lookup failure warn + nil :49-52; called api/server.go:381,
  ingestor/server.go:209, syncer/server.go:133, chatter/server.go:54; standalone switch cmd/ragflow_server.go:748-759 runs
  admin/api/ingestor/syncer/chatter; `StartHeartbeat` (stub.go:29) only caller bootstrap/runtime_test.go:69;
  general_config.go:41 3 s default; docker/config_go/service_conf.go-lab.yaml.tmpl `general:` has no heartbeat_interval
  (the upstream templates conf/service_conf.yaml and docker/service_conf.yaml.template set 3s, equal to the default).
- G1-d: `applyServerPort` cmd/ragflow_server.go:408; pins file cmd/ragflow_server_port_test.go present.
- DB: query_builder.go:79-80, 113-114 `title_tks^2`, `title_sm_tks^2`; query_builder_test.go:33-34, 386-387;
  `TestInitQueryBuilderGlobalQueryFields` query_builder_init_lab_test.go:26. DV: entity/types.go:162
  `case "vlm", "vision", "image2text":`.
- R03/R09 (chunk.go): `errForkChunkWrite` :2327-2335; `refuseForkChunkWrite` :1952, :2046, :1494; `PrecheckAddChunk` from
  AddChunk :2123; `SwitchChunks` :1322; `ImageObjectName` compare :1750-1752; lock keys :2619 (`bucket/chunkID`), :2721
  (`bucket/objectKey`); restore removal :2700; `chunkImageObjectKey` :2586-2589; `common.ChunkID` :2143, lock :2145-2148;
  UpdateChunk lock :1475; deferred restores :2222-2224, :1638-1642; lock maps :2770-2787; comments :2605-2606, :2710-2711;
  `acquireChunkEditLock`/`chunkEditLocks` used only in chunk.go (26 refs).
- R06: `RenameDocumentForRestore` document_dataset_update.go:1066 (no caller), `checkRename` call :1100-1102,
  `errRenameIndexed` :1015. R07: file2document.go:219 `linkDatasetFile` call, def :400-441; document_upload.go:271
  `datasetversion.WithStateSink`. R09: `deleteDocumentChunkImages` document_parse.go:999.
- R15: `checkForkMode` cmd/fork_mode.go:26-31 (standalone included), called cmd/ragflow_server.go:573;
  `CheckForkProfiles` dao/fork_profile.go:526-542.
- R16: kingpin cmd/ragflow_server.go:73-101; none of the nine removed flags is declared (flags :75-101); single-dash pin
  cmd/fork_abstain_test.go:115-116.
- R21: `forkmodetest.Off` doc_state_test.go:93, retrieval_batch_test.go:103, bootstrap/retrieval_test.go:85;
  dify_retrieval_fork_test.go subtests :179,:196,:206. R26: document_test.go:536 `setupServiceTestDB`, :550
  `serviceTestDBSeq`, :552-556 `setupConcurrentServiceTestDB`.
- R34/R35/R36 (web): version-history-item.tsx:16 `handleClick`, :21 `<button`; wiki-version-diff-panel.tsx:20-21 hex
  colours; wiki-commit-modal.tsx:31 inline `onOk`; llm-wiki-view.tsx:23 direct import; ee-stub wiki-detail-content.tsx present;
  `wikiPageSourceReadable` dataset_artifact_permission_stub.go:21, unreferenced.
- (d): cmd/ragflow_server.go:544-546; `TestRunServerRefusesStandaloneUnderForkMode` fork_mode_wiring_test.go:304.
- Seams: dataset_artifact.go:313 `recordWikiPageEditVersionEE` (stub handler/stub.go:146), `UpdateArtifact` :243, non-empty
  body change :292, `RecordPageEdit` block :299-311; wiki_page_version.go:49 -> knowledge_compile/stub.go:29;
  file_commit.go:873-875 unchanged-page skip; dao/stub.go:107-109 `fileCommitDataModelsEE` (no caller); service/stub.go:463
  `deleteFileCommitsEE` (no caller); api/server.go:204,224 wiring on `file.NewFileCommitService()`.
- S1-F2: chat_pipeline.go:1439 `var inThink bool`, :1478 `onToolDelta`, :1485 `fullAnswer += text`, :1488 `inThink = true`,
  :1569 retry only when nothing streamed; tag 43ee1ef65:internal/entity/models/chat_tools.go:312-327 think deltas.
- S3-C2/S3-C1: `MarkCompletedIfGeneration` ingestion_task_service.go:763 `(string, error)`, :779, :808;
  ingestion_service.go:1227 `terminalRunStatus` call, def :1284; `markProgressTerminal` FAIL :1149.
- Records: model_service.go:373-375 non-owner override denial; BASE 72032afa8:existence_probe_test.go:450 the removed pin;
  43ee1ef65:document_metadata.go:623 `writeDocumentMetadataSnapshot`; enrichment_recovery_test.go:96-104 digest re-recorded
  at 5; chunk_wiki_dirty_lab_test.go:19; batch status document_dataset_update.go:41, :95, :196; DK document_upload.go:433
  `LockParentFolder`; web dataset-creating-dialog.test.tsx:86 hash.
- Pins: every pin named as present exists at the tip; the six named as removed/lost
  (`TestBatchUpdateDocumentStatusRetainsPartialFailure`, `TestResolveSavedProviderModelConfigUsePermissionCannotOverrideSavedEndpoint`,
  `TestNLPRetrievalAdapter_ResolveEmbeddingModelPriority`, `TestParseRejectsInaccessibleDataset`,
  `TestUploadDocumentsHandler_LocalPartialFailureOmitsData`, `TestReplaceDocumentMetadataStopsWhenTheSecondLookupFails`)
  are absent, as recorded.
Not verifiable here: the `ee` build claims (D7, R28: enterprise repository), `build-wp17/u3-work/end/b5.log`, the web
red-set gate (needs a Jest run).
Stale cites: none.

## Impact checked

All in /home/jo/rf/ragflow_go-wp17, read-only; revisions BASE 72032afa8, merge 4d904b8ed, tip b3435a7e5, tag 43ee1ef65.
- `git diff 72032afa8 b3435a7e5 --name-status` (3658 paths) and `git diff 4d904b8ed b3435a7e5 --stat` (post-merge commits);
  `--stat -- vision_sidecar` (empty).
- Pin existence: loop of `git grep -nE "func <Test>\(" b3435a7e5 -- '*.go'` over every `Test*` named in L60-L66 and
  L108 (prefix counts for `TestRouter*` 28, `TestHFRuntime*` 30, `TestDeepRead*` 4); forks repeated it for L67-L107
  (Go and Jest/pytest names).
- `codegraph callers RefuseDatasetFeature` plus `git grep "RefuseDatasetFeature("` (ten gate entries); `git grep` for
  `refuseKeywordSearch`, `dropDatasetStoresAfterDelete`, `dropUpstreamStoreAfterDelete`, `DropChunkStore`, `selectsVectorColumn`,
  `fetchScoped`, `structureNodeLoader`, `checkRename`, `admitCreate`, `ErrSearchWithoutDatasets`, `ErrForkMixedRetrieval`,
  `ErrUpstreamDatasetMissing`, `ChunkGrouper`, `RowWalker`, `GroupChunks`, `createDatasetKind`, `ForkSettingsMode`,
  `ForkDataset`, `validateDocumentName`, `enrichmentRulesVersion` (tip and BASE), `markerRearmsFailed`, `RetryLockConflicts`,
  `fork_resource_hold`, `migrateForkSteps`, `forkStepsReady`, `startForkSweeps`, `jinaRuntimeRoot`, `runtimeModelFields`,
  `SetRuntimeEndpoints`, `Profile:`/`RuntimeModelName:` writers, `lockAccessibleDatasetForUpdate`, `ModelTypeScoring`, WPS
  literals, `heartbeat_interval`, `RenameDocumentForRestore`, `deleteFileCommitsEE`, `fileCommitDataModelsEE`,
  `StartHeartbeat(`, `wikiPageSourceReadable`, `recordWikiPageEditVersionEE`, `registerWikiPageVersionRoutesEE`,
  `newWikiPageVersionRecorder`, `acquireChunkEditLock`/`chunkEditLocks`, `app.Flag(`.
- `git show <rev>:<path> | sed -n` line checks for every L108 path:line cite (tip; tag 43ee1ef65 for chat_tools.go and
  document_metadata.go; BASE for existence_probe_test.go) and for the L58/L64/L65/L66 cites.
- `git diff 72032afa8 b3435a7e5` of engine.go, qdrant/docengine.go, handler/dataset.go, forkindex/enrichment.go,
  enrichment_recovery_test.go; `git diff 4d904b8ed b3435a7e5 -- cmd/ragflow_server.go` (hunk headers).
- `git cat-file -e 72032afa8:internal/deepdoc/parser/pdf/layout/page_continuations.go` (absent at BASE) and a read of
  page_continuations.go:150-170, pdf/parser.go:630-637 (L96 F1).
- Forks (L67-L88, L89-L107): git grep / sed / git diff per anchored file, listed in their sections' evidence;
  `git -C /home/jo/rf/ragflow_p1 merge-base --is-ancestor` (read-only) for L71. CodeGraph not used by the forks.
