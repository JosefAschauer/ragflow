# U10 trace g2 (worktree /home/jo/rf/ragflow_go-wp17, HEAD a6ad1c9b9)

Method: for each sink, `git diff v1.1.0 HEAD` of the handler, the service function and the DAO/producer functions on the call path (lab-written = in that diff);
codegraph callers/callees for service->handler; grep for implementations behind the doc-engine / storage / driver interfaces; Read of each cited span at HEAD.
Facts used by every block:
- 085dc5e88 is an ancestor of v1.1.0 (`git merge-base --is-ancestor 085dc5e88 v1.1.0` = true), so every 085 wrap is upstream text at HEAD unless the lab replaced the code (flagged).
- Handlers api_token.go, system.go, user.go, memory.go, chat_audio.go, chat.go, bot.go, mcp.go, connector.go(handler lines unchanged), providers.go: empty `git diff v1.1.0 HEAD --numstat`.
  Lab-modified handlers: dify_retrieval_handler.go (+139), skill_search.go (+1/-1 at :358), dataset.go (+181), document.go (+187), file.go (+22), error.go (+29).
- Lab doc engine: `newDocEngine` case "qdrant" (internal/engine/backends_default.go, `return newQdrantEngine(...)`) = forkQdrantRouter (internal/engine/fork_qdrant_router.go:46-70)
  over lab qdrant.DocEngine (internal/engine/qdrant/docengine.go) + qdrant.ChunkStore. With doc_engine=qdrant every docEngine call below reaches lab code.
  Qdrant transport errors (internal/engine/qdrant/connector.go:84-130 `send`): `c.http.Do` err returned raw = *url.Error `Get|POST "http://<qdrant-host:port>/collections/<collection>/<suffix>[?wait=true]": <cause>`;
  non-2xx = StatusError `qdrant <METHOD> <path>: HTTP <status>: <Qdrant body>` (connector.go:44-48). Endpoint has no userinfo/query (NewClient :62). CLASS for these: URL(host only + collection path) + Qdrant response body.

# PART A — handler sinks opened by 085

## A1 SINK handler/api_token.go:44 ListAPIKeys, :80 CreateKey, :107 DeleteKey — "Failed to ...: "+err.Error()
  service call: SystemService.ListAPIKeys / CreateAPIKey / DeleteAPIKey (internal/service/api_token.go:45 / ~96 / 145)
  LAB PRODUCERS reachable: none. service/api_token.go, service/tenant_context.go, dao/api_token.go, service/billing: not in `git diff v1.1.0 HEAD`.
    Errors: requireCurrentTenantID (tenant_context.go:26-47: permission.ErrUnauthenticated / CheckTenant errors), raw gorm errors (api_token.go:57,64,148), dao.APITokenDAO.Create
    (dao/api_token.go:58-78: gorm errors, `ErrAPITokenLimitReached: maximum N keys` which CreateKey sends at handler :76-79 before the opened sink).
    Lab hunks near the path that do NOT feed these errors: permission/policy.go hunks are QueryScope (:207) and resolveResourceForUser (:535), not CheckTenant; dao/user_tenant.go adds IsJoinedTenant only
    (FilterByUserIDAndTenantID, used in requireAPIKeyMember, is unchanged and its error is replaced by a fixed text at handler/api_token.go:~126); dao/database.go lab hunks = autoMigrateModels/MigrateLegacy only.
  UPSTREAM-ONLY: yes (residual text: raw gorm/MySQL driver errors).

## A2 SINK handler/system.go:80 GetConfig, :112 GetVersion
  service call: SystemService.GetConfig (internal/service/system.go:53), GetVersion (:94)
  LAB PRODUCERS reachable: none. GetConfig's only returned error is loadConfigExtras = `return configExtras{}, nil` (internal/service/stub.go:120); the GetAPITokenLimit error is swallowed (system.go:60-63).
    GetVersion returns nil error on every path (system.go:94-101).
  UPSTREAM-ONLY: yes; the error value is also unreachable at HEAD.

## A3 SINK handler/user.go:117 Register, :182 Login, :262 LoginByEmail — "Failed to generate auth token: "+err.Error()
  service call: issueUserAccessToken (internal/handler/stub.go:70-75) -> common.DumpAccessToken (internal/common/token.go:105-118)
  LAB PRODUCERS reachable: none. Only texts: "user access token is missing" (stub.go:72), "empty access token" (token.go:107). stub.go and common/token.go are not in the lab diff.
  UPSTREAM-ONLY: yes
  Related (not 085 wrap, asked): service/user.go:316 `fail to crypt password: %w` wraps common.DecryptPassword (common/password.go:175-197). Its only error source is LoadPrivateKey (password.go:185-187, :199-215), text
    `failed to read private key file %s: %w` (password.go:205: fs path of conf/private.pem + os error) or `failed to decode PEM block`. common/password.go is not in the lab diff -> upstream text, CLASS fs-path (upstream).
    Printed by handler/user.go:236-238 `common.RespondError(c, code, err.Error())` (LoginByEmail; older, pre-085 sink). service/user.go lab change = Register tenantName only (user.go:175-180).
    UPSTREAM-ONLY: yes.
  Same handler, pre-085: user.go:174 and :254 `failed to get secret key: %s` <- server.GetSecretKey (internal/server/variable.go:68-83, unchanged) <- kvrocks Get/SetNX (engine/kvrocks/redis.go:377-389 unchanged; the lab hunks in redis.go/counter.go
    add NewClient/NewLock/AcquireWithin/Renew/Owned/AddCounter only, none on this path). UPSTREAM-ONLY: yes.

## A4 SINK handler/dify_retrieval_handler.go:256 — "failed to query knowledge base: "+err.Error()
  service call: h.kbSvc.GetKnowledgebaseByID (handler:251) = DatasetService.GetKnowledgebaseByID (internal/service/dataset/lookup.go:14-24), wired at internal/server/api/server.go:208 (datasetsService)
  LAB PRODUCERS reachable: none. lookup.go not in lab diff. Errors: `Lack of "Dataset ID"` (lookup.go:17), normalizeDatasetID "Invalid UUID format" (service/dataset/helpers.go:263-272, function unchanged; the lab hunk in helpers.go is pythonStringListRepr),
    KnowledgebaseDAO.GetByID (dao/kb.go:153-160, raw gorm; lab hunks in dao/kb.go add BumpVisionGeneration/VisionGenerationForShare only).
  UPSTREAM-ONLY: yes
  Lab-written body sinks in the SAME handler (not 085 wraps; listed because lab error values reach a body there):
  - handler:285 `common.Respond(..., err.Error())` <- h.forkScope (:283) = classifyForkScope -> forkprofile.Scope (internal/forkprofile/forkprofile.go:22-27) -> dao.ForkProfileDAO.Classify (internal/dao/fork_profile.go:569-597).
    LAB text: `fork profile classification: %w` (fork_profile.go:580) around a raw gorm/MySQL error. CONTENT: fixed prefix + driver error. CLASS: identifiers only + driver error text (DB host:port in a dial error is INFERRED, not read from the driver).
    Reach: api mode, every dify retrieval (forkScope set at NewDifyRetrievalHandler :196; server.go:208).
  - handler:482 (inside retrievalFork :446, reached at :292-293 when scope == ForkAll) `err.Error()` of h.forkRetrieval.Retrieve (forkquery/retrieval/adapter.go:123-154) -> route.Shell.Retrieve (forkquery/route/route.go:139-160).
    LAB texts: adapter refusal `lab refused <code>: <reason>` (adapter.go:117, fixed table :106-111); route labError texts from failureReasons/refusalReasons (route/answers.go:255-320, fixed, "never contain not_found/401"); `a database read failed` etc.
    BUT route errorOf -> errorAnswer -> `*pyExc` returns `e.Repr` (route/answers.go:149-160; pyExc.Error answers.go:113) and pyExc is built from the WORKER error frame (route/frame.go:186-206 ErrorFrame{Repr,Str}), which the vendored query worker fills with
    `repr(error)` / `str(error)` of ANY exception raised in the worker (vision_sidecar/canonical_query.py:824-837 error_frame; file is lab-only, +900 vs tag). CONTENT: unbounded exception repr of the worker's embedding / Qdrant / MySQL calls.
    CLASS: not enumerable from the Go side; URL(host/path) of model or Qdrant endpoints and driver text possible (INFERRED). Needs a separate trace of the worker's exception sources.
  - handler:298 `err.Error()` of engine.RefuseDatasetFeature (lab, not traced); :487 `failed to load documents: %v` <- docDAO.GetByIDs (upstream gorm); :492 filterDifyRecords (upstream permission).

## A5 SINK handler/memory.go:442 GetMemoryMessages — `RespondError(c, CodeServerError, err.Error())` (after respondPermissionErrorIf :436 and isMemoryServiceNotFound :439)
  service call: MemoryService.GetMemoryMessages (internal/service/memory.go:1870) -> memoryWithAccess, listMemoryMessages (:1913), memoryMessageAgentNames (:2040), memoryMessageTasks. service/memory.go is not in the lab diff.
  Doc engine calls: s.docEngine.Search at memory.go:1960 and :1996, IndexNames=[memory_<tenant>] (MemoryIndexName memory.go:1513-1519), OrderBy desc valid_at (memory.go:1950-1954); no KbIDs.
  LAB PRODUCERS reachable (doc_engine=qdrant only): forkQdrantRouter.Search (fork_qdrant_router.go:257-272): searchesDatasetIndex false for `memory_*` (qdrant.TextCollection needs `ragflow_` prefix, qdrant/docengine.go:108-110)
    -> r.bounded.Search -> qdrant.DocEngine.Search (docengine.go:353-358): OrderBy.Fields>0 returns `unsupported("retrieval search" + forkRetrievalRoute)`
    = `qdrant contract operation unsupported: retrieval search (fork datasets are retrieved through POST /api/v1/retrieval)` (connector.go:23,746; docengine.go:344).
    CONTENT: fixed text. CLASS: none (no variable part). It is the first Search call, so no Qdrant HTTP call happens for memory messages on qdrant.
  Other engines (es/opensearch/infinity/...): upstream code (lab diff in those packages = infinity/metadata.go, serenedb/metadata.go only). memoryMessageAgentNames/Tasks: raw gorm (memory.go:2040-2080).
  UPSTREAM-ONLY: no on qdrant (lab fixed text); yes for every other engine.

## A6 SINK handler/skill_search.go:273 DeleteSkillIndex — "failed to delete skill index: "+err.Error()
  service call: SkillIndexerService.DeleteSkillIndex (internal/service/skill_indexer.go:391-408; not in lab diff). Handler lab diff is only :358 (CreateSpace arg).
  Producers: resolveSkillSpaceTenantID (service/skill_space.go:39-56, function unchanged: requireCurrentTenantID / permission errors; permission errors are caught by respondPermissionErrorIf at :270)
    and docEngine.DeleteDocument (skill_indexer.go:399).
  LAB PRODUCERS reachable (qdrant): forkQdrantRouter.DeleteDocument (fork_qdrant_router.go:330-332) -> qdrant.DocEngine.DeleteDocument (qdrant/docengine.go:93-95) = `unsupported("DeleteDocument")`
    = `qdrant contract operation unsupported: DeleteDocument`. CONTENT: fixed. CLASS: none. (skill_indexer.go:395-402 swallows only texts containing "not found", so this text is printed.)
  UPSTREAM-ONLY: no on qdrant (fixed text); yes on other engines.
  Adjacent lab-written sink (not 085): skill_search.go:358-360 CreateSpace `RespondError(c, code, err.Error())` <- SkillSpaceService.CreateSpace (lab hunks, service/skill_space.go:240-253,276-293): texts
    `failed to delete the existing space folder %s: %w` (wraps FileService.DeleteFiles, lab file_delete.go +326), `failed to resolve the creator of the existing space folder %s: %w`,
    `space with name '%s' (id %s) is being deleted, please try again later`. NOT TRACED further (listed below).

## A7 SINK handler/chat_audio.go:177 — fmt.Sprintf("TTS synthesis failed for model %s (%s): %v", modelName, providerName, firstSynthErr)
  service call: ttsModel.Speech (handler :111) -> models.TTSModel.Speech (internal/entity/models/types.go:899-901) -> m.ModelDriver.AudioSpeech
  LAB PRODUCERS reachable: none on the synthesis path. Lab hunks in internal/entity/models (non-test, `git diff v1.1.0 HEAD --stat`): huggingface.go (hook in Embed only, ~:121), huggingface_runtime.go (new, embedding runtime),
    types.go (APIConfig gets Profile/RuntimeModelName, :366-372). HuggingFaceModel.AudioSpeech (huggingface.go:213) unchanged; no other driver file differs from the tag. service/model_factory.go lab hunk only adds the two APIConfig fields.
  UPSTREAM-ONLY: yes (class of the upstream driver text: provider HTTP error bodies/URLs; not lab-written).
  Adjacent (pre-085, same handler): chat_audio.go:76-79 `RespondError(c, CodeDataError, err.Error())` <- modelFactory.NewDefaultTTSModel -> resolveTenantModel lab hunk (service/model_factory.go after :384 and at :1129-1139):
    `%w: %v` errModelConfigUnavailable with `decode model configuration: %v` (json error of the tenant model extra), `profile: must be a string, got <raw json>`, `runtime_model_name: must be a string, got <raw json>`.
    CONTENT: JSON decode error + raw value of two stored model-extra keys. CLASS: user input only (stored tenant model config; that these two keys hold no secrets is INFERRED).

# PART B — service-level %w wraps added by 085 (present at HEAD unless flagged)

Producers named "gorm" = DAO call whose function is not in `git diff v1.1.0 HEAD`; lab DAO hunks checked: dao/chat_session.go (adds GetDialogWithColumnTexts only), dao/connector.go (RebuildConnector only),
dao/document.go (adds DocumentIngestionStatus, LocationNamedInKB), dao/file.go (ListNonFolderByParentID, GetDatasetIDByFileID, InitDatasetDocs, addFileFromKB, fileIDs, removes reparentAndDeleteFolder; GetByIDs/ListByParentID/UpdateByID/GetAllParentFolders unchanged),
dao/file2document.go (adds UnmappedFileIDs/DeleteByIDs/CountByFileID; GetByFileID/GetByDocumentID unchanged), dao/kb.go (see A4). dao/chat.go, dao/memory.go, dao/mcp_server.go, dao/api_token.go: not in the diff.

B1 service/chat.go:1116 `failed to update chat: %w`, :1122 `failed to retrieve updated chat: %w` (UpdateChat/PatchChat; chat.go:939-948)
   handler: handler/chat.go:433-441 `RespondError(c, CodeDataError, err.Error())` (:441). producer: chatDAO.UpdateByID (dao/chat.go:132-146), GetByID (:96-103): gorm. UPSTREAM-ONLY: yes.
B2 service/chat.go:1564 `failed to delete chat %s: %w` (DeleteChat :1557) -> handler/chat.go:250-254 and :283-287 (err.Error()). :1613 `Failed to delete chat %s: %v` (BulkDeleteChats :1581) -> returned as data.errors on partial success
   (handler/chat.go:299-312, body data) or joined into `errors.New(strings.Join(errorsList, "; "))` (chat.go:1630) -> handler/chat.go:299-301. producer: chatDAO.UpdateByID gorm. UPSTREAM-ONLY: yes.
B3 service/chat_session.go:286, :291 `fail to create a session: %w` (CreateSession) -> handler/chat_session.go:422-429 `RespondError(c, code, err.Error())` (:429). producers: ChatSessionDAO.Create (dao/chat_session.go:92-99, createHistory) and GetByID (:58-72, hydrateChatSessions): gorm. UPSTREAM-ONLY: yes.
B4 service/connector.go:373 `get connector: %w` (GetConnector) -> handler/connector.go connectorErrorResponse default branch :112-113 `Respond(c, 500, ..., err.Error())`. producer: connectorDAO.GetByID (gorm) ; withDecryptedCredentials -> common.DecryptConnectorCredentials (not in lab diff). UPSTREAM-ONLY: yes.
   service/connector.go:620 `failed to initialize Google OAuth flow...: %w` (StartGoogleWebOAuth) -> handler/connector.go:488-489. producer: buildGoogleAuthorizationURL (connector.go:823-842) = url.Parse(authURI) of the user's uploaded client config. CLASS: user input only. UPSTREAM-ONLY: yes.
   Lab-written sibling reaching a handler body (not a 085 wrap): RebuildConnector (service/connector.go lab hunks at :1210-1214, :1357-1390) -> handler/connector.go:430-433 `RespondError(c, code, err.Error())`. Lab texts:
   forkrun.GuardForkDocuments (forkrun/purge.go:456-478: `fork profile of dataset %s: %w`), HoldGuard errors, forkGuard.Purge (forkrun/purge.go:107-258,599,613: incl. `remove object %s/%s: %w` :187 [storage bucket+key + storage error],
   `delete text rows: %w` :192 and `delete vision points: %w` :197 [Qdrant url/StatusError text], `check text collection: %w`, `document %s is busy (a parse run or a purge holds it)...: %w` :527, `purge fork output of document %s: %w` :613),
   and `delete chunks of document %s: %w` (connector.go:~1383; docEngine.DeleteChunks -> qdrant text). Purge only runs when the dataset has a fork profile (purge.go:464-466). CLASS: storage bucket+key, URL(host + collection path), Qdrant body.
B5 service/bot.go:202 `failed to read agent logs: %w`, :209 `failed to decode agent logs: %w` (AgentbotLogs :194) -> handler/bot.go:272-275 `RespondError(c, ec, err.Error())`. producers: kvrocks Client.Get (engine/kvrocks/redis.go:377-389, unchanged), json.Unmarshal. bot.go lab diff = forkGuard field only. UPSTREAM-ONLY: yes.
B6 service/mcp.go:180 `failed to create MCP server: %w` -> handler/mcp.go:78-81 (err.Error()). producers: mcpServerDAO.CreateMCPServer (gorm), Checker.GrantResourceOwner (permission/types.go:313-322, unchanged). UPSTREAM-ONLY: yes.
B7 service/memory.go:621, :626 `could not create new memory: %w` -> handler/memory.go:132-141 (CodeArgumentError or CodeServerError, errMsg=err.Error()); :942, :947 update -> handler/memory.go:200-217; :1020 delete -> handler/memory.go:252-267.
   producers: memoryDAO.Create/GetByID/UpdateByID/DeleteByID (gorm), GrantResourceOwner (unchanged). service/memory.go DeleteMemory's DropChunkStore runs only for OceanBase/Vastbase/OpenGauss (memory.go:~1009) -> not the qdrant engine. UPSTREAM-ONLY: yes.
B8 service/model_service.go:853 (CreateProviderInstance), :3210 (AddModel) `fail to marshal extra: %w` -> handler/providers.go:559-561 and :1001-1003 (err.Error()). producer: json.Marshal of a map. model_service.go not in lab diff. UPSTREAM-ONLY: yes.
B9 service/user.go:316 `fail to crypt password: %w` -> handler/user.go:237 (see A3). UPSTREAM-ONLY: yes (fs-path text of upstream).
B10 service/dataset/*.go (handlers all `common.RespondError(c, code, err.Error())`):
   - crud.go:313 `load created dataset: %w` (CreateDataset) -> handler/dataset.go:354-356. producer kbDAO.GetByID (gorm). UPSTREAM-ONLY: yes (other lab errors in CreateDataset reach the same sink: NOT TRACED).
   - crud.go:427, :433 (GetDataset: SumSizeByDatasetID, connectorDAO.ListByDatasetID; gorm) -> handler/dataset.go GetDataset REDACTS: `if code == CodeServerError { common.Error(...); RespondError(c, code, CodeServerError.Message()) }` (dataset.go:405-409; added by 085 itself).
     Lab-added GetDataset error source forkprofile.Config (crud.go:~437) also comes back as a server error and is covered by the same redaction. UPSTREAM-ONLY: yes (and redacted).
   - crud.go:491 (kbDAO.Query), :520 (LoadKBsInOrder, service/dataset_access.go:85-92, kbDAO.GetByIDs) in DeleteDatasets -> handler/dataset.go:892-894. gorm. UPSTREAM-ONLY for these two wraps.
   - crud.go:1122 ListDatasets, :1192 ListDatasetFilters: errors from permission.QueryScope/ResolveAccesses and kbDAO.ListByQuery/GetOwnerFilterByQuery (gorm) -> handler/dataset.go:207-221, :107-109. UPSTREAM-ONLY: yes.
   - ingestion.go:61,66,70 (GetIngestionSummary; kbDAO/documentDAO.GetParsingStatusByKBID/getDownloadStatus gorm, files not in lab diff) -> handler/dataset.go:685-687. UPSTREAM-ONLY: yes.
   - metadata.go:48,54,63,68,87,118,125,176 (+:26) (UpdateDocumentMetadataConfig -> handler :1251-1253; GetMetadataConfig -> :639-641; UpdateMetadataConfig -> :667-669). producers gorm (kbDAO, tenantDAO, documentDAO.UpdateByID/GetByID). Lab hunks add refuseForkMetadataConfig
     (metadata.go:+3 each) = separate lab refusal text, not a wrap. UPSTREAM-ONLY: yes.
   - tags.go:79?,90 (AggregateTags; documentDAO.ListParserConfigsByKBIDs gorm) -> handler/dataset.go:1126-1128. UPSTREAM-ONLY: yes.
   - update.go:46, :275 (NameAvailable closure), :295 (renameDatasetFolder; lab hunk :282-289 now turns a MySQL 1213/1205 lock conflict into fixed text datasetChangedMessage `the dataset is being changed by another request; try again`, update.go:~631),
     :555, :577, :584, :605, :751 -> handler/dataset.go:616-619 (err.Error()). producers gorm/DAO, unchanged. UPSTREAM-ONLY: yes for the wraps.
     Lab-produced error reaching the same sink: update.go:619-621 `return nil, CodeServerError, err` from updateDatasetPagerankChunks -> writeDatasetPagerankChunks (update.go:709-716, "returns the store's error as it is")
       -> docEngine.UpdateChunks -> forkQdrantRouter.UpdateChunks (fork_qdrant_router.go:~172) -> bounded/store UpdateChunks -> qdrant `send` errors. CONTENT: *url.Error or StatusError text. CLASS: URL(host only + collection path, `?wait=true` possible) + Qdrant response body.
       Reach: only when the PATCH changes pagerank (pagerankUpdate != nil) with doc_engine=qdrant.
   - DeleteDatasets deleteDataset: the 085 wraps `delete dataset error for %s: %w` are NOT at HEAD: the lab rewrote the function (crud.go:574-770; `delete dataset error for %s` without %w at :603; row steps via stepErr `delete dataset %s: %s: %w` :672-674).
     Handler dataset.go:892-894 `RespondError(c, deleteDatasetErrorCode(err), err.Error())` prints all of these lab texts (crud.go): `fork profile of dataset %s: %w` :582; `check document %s in dataset %s: %w` (storage ObjectExists error);
     `remove document <name (id)> from dataset %s: %w` (document name is user-supplied) (Storage.Remove error); `check dataset bucket %s: %w`; `remove dataset bucket for dataset <name (id)>: %w`; deleteDatasetEngineData :1256-1268
     `delete chunks for dataset %s: %w`, `delete metadata for dataset %s: %w`; `delete legacy vision points of dataset %s: %w`; `wipe visual graph of dataset %s: %w`; `drop the store of dataset %s: %w`; `read the folder of dataset %s: %w`;
     forkGuard.Purge errors (see B4 list); list/poll ingestion tasks (crud.go:1300,1324); `%w: dataset %s, document %s` ErrDatasetChanged. CONTENT: dataset/document ids, document and dataset names, storage bucket (= dataset id) and key (document location),
     wrapped storage-client text (minio-go/S3 error: upstream text; storage/minio.go ObjectExists/Remove/BucketExistsWithError unchanged, lab adds ObjectSize only) and Qdrant text. CLASS: storage bucket+key, URL(host/path) [INFERRED for minio-go text],
     identifiers, user input (names). Not UPSTREAM-ONLY.
B11 service/document/document_dataset_update.go:95 and :196 `partial failure: %v` (result map) (BatchUpdateDocumentStatus :40-197) -> handler/document.go:573-576 `RespondError(c, code, err.Error())`
   (085 removed the old "Partial failure" redaction; at HEAD the whole result map is printed). Map values (the map is also the 200 body data when no error) include these LAB-reachable strings:
   - :126 `Database error (Document update): `+err.Error() (documentDAO.UpdateByID, gorm; UPSTREAM)
   - :139-147 `Document store update failed: `+err (updateDocumentChunkAvailability, service/document/wiki_refresh.go:40-62 -> docEngine.Search (loadAvailabilityToggleChunkIDs :80-100) / UpdateChunks -> forkQdrantRouter -> qdrant errors);
     CLASS: URL(host + collection path) + Qdrant body; text contains "3022" is rewritten to a fixed string (:150).
   - :170 `Vision availability update failed: `+err (forkrun.SetVisionDocAvailability, forkrun/purge.go:347-360: `fork profile of dataset %s: %w` :354; qdrant.Client.SetVisionDocAvailability, qdrant/vision_lifecycle.go:209-240:
     `<collection>: <qdrant send error>` :236, `invalid availability %d`). Reach: engineVision(docEngine) non-nil (qdrant) and dataset has a fork profile. CLASS: URL(host + collection name path, `?wait=true`) + Qdrant body.
   - revert texts appended with `; ` (revertStatusToggle, document_dataset_update.go:215-255): `status restore failed (the document stays at status %s): %w` (gorm), `text availability restore failed: %w`, `vision availability restore failed: %w` (same Qdrant texts).
   - :190 `documents updated but their status version was not recorded: %w` <- RecordDocumentStatusChangesEE (service/document/stub.go:162-164, returns nil): unreachable.
   UPSTREAM-ONLY: no (lab Qdrant/vision text can be in the map).
B12 service/document/document_dataset_update.go:534 `database operation failed: %w` (UpdateDatasetDocument; documentDAO.GetByID gorm) -> handler/document.go:1899-1901. UPSTREAM-ONLY: yes for the wrap.
   :1115 `database error (Document rename): %w` is now in applyDocumentRename (:1113-1160; was updateDocumentNameOnly in 085). Same function returns raw lab-reachable errors after it: `file rename failed after document rename: %w` (fileDAO.UpdateByID gorm),
   docEngine.ChunkStoreExists / UpdateChunks errors (:1141-1158, returned unwrapped; qdrant text as above). Reached from UpdateDatasetDocument -> handler document.go:1901 (callers of applyDocumentRename not enumerated).
   document_parse.go:1086 `database error (Document update): %w` (updateDocumentStatusOnly :1075-1114, called at document_dataset_update.go:524 and lab fork_document_update.go:210): wrap producer documentDAO.UpdateByID gorm (UPSTREAM);
   the same function returns `errors.Join(err, revertErr)` and `vision availability update failed: %w` (:1105-1107) with the Qdrant/vision texts of B11 -> handler/document.go:1899-1901 (err.Error()).
B13 service/document/file2document.go:88 `load files: %w`, :145 `expand folder: %w` (LinkToDatasets :82) -> handler/file.go:570-572 `RespondError(c, linkToDatasetsErrorCode(err), err.Error())`.
   producers: fileDAO.GetByIDs (dao/file.go:365-372), getAllInnermostFileIDs -> fileDAO.ListByParentID (dao/file.go:266-270): gorm, unchanged. UPSTREAM-ONLY: yes for the two wraps (file2document.go has other lab hunks, +254, whose errors reach the same sink: NOT TRACED).
B14 service/file/file_folder.go:658 `Database error (File rename)!: %w` (fileDAO.UpdateByID), :661 `Database error (Document rename)!: %w` (renameLinkedDocuments :989-1004: file2DocumentDAO.GetByFileID, documentDAO.UpdateByID), :825 `database error (Document rename): %w`
   (moveIntoFolder tx), :970 `failed to check source folder hierarchy: `+err (checkSourcesDisjoint :957-975 -> fileDAO.GetAllParentFolders, dao/file.go:312-330; returned via errors.New(msg) at :555-557) -> handler/file.go:425-429
   `RespondError(c, fileWriteErrorCode(err), err.Error())` (after respondPermissionErrorIf). All five wrap producers are gorm/unchanged DAO functions. UPSTREAM-ONLY: yes for the wraps.
   Lab-written errors reaching the same sink (moveIntoFolder :695-900, lab): `resolve tenant root: %w` :737, `file %s changed while it was being moved; try again` :762, `failed to query existing files: %w` :779, `check object key %s: %w` (folderObjectKey :922-948:
   store.ObjectExists error text + DB error; key = object name) :934/:941, `no free object key for %q` :947, `lock tenant root: %w` :847, `lock moved files: %w` :869, `cannot move a folder into its own subfolder` :894,
   `cannot resolve the destination folder's ancestors` :897. CONTENT: file ids, object key, wrapped DB/storage-client error. CLASS: identifiers, storage key (bucket not printed), driver/storage text.

# Redaction at HEAD already covering a 085 wrap
- handler/dataset.go:405-409 GetDataset (CodeServerError -> `CodeServerError.Message()`), upstream's own 085 hunk; covers B10 crud.go:427,433 and every other server-class error of GetDataset.
- handler/document.go:144, :371, :424 use jsonInternalError (error.go:43-52: log + generic message) for the non-NotFound GetDocumentByID/UpdateDocument/DeleteDocument paths (085 hunks; not in my wrap list).
- No redaction covers: A1-A7 opened sinks, B1-B9, B10 (except GetDataset), B11-B14.

# Not traced / unsure (reason)
- Dify retrieval worker-exception repr (A4, :482/:370): the sink text is `repr(error)` from the Python query worker; the exception sources inside vision_sidecar/canonical_query.py were not enumerated.
- dify handler :298 engine.RefuseDatasetFeature and :307/:330 lab-adjacent errors: not read.
- skill_search.go:358 CreateSpace (lab FileService.DeleteFiles, file_delete.go +326, forkrun guard): first hop only.
- Full CreateDataset/UpdateDataset/LinkToDatasets/UpdateDatasetDocument lab hunks beyond the wraps: only the wraps and the specific lab-error reach noted above were read.
- Storage-client error text (minio-go, S3, GCS): third-party, NOT read; classes are INFERRED. Lab gcs.go change strips `*url.Error` for Put only (085 hunk, upstream).
- doc_engine other than qdrant (es/opensearch/infinity/oceanbase/...): not lab code; not traced.
- applyDocumentRename callers (B12) not enumerated.
- Whether production lab runs doc_engine=qdrant for every deployment: not verified here (lab stack names qdrant-go per CLAUDE.md; config not read).
