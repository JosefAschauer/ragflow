# WP17 step 2 access/API-shape report (read-only; tag=v1.1.0 43ee1ef65, base=db1cd5929)

## A1 (L32) 2205244c4: "CE tenant members lose session reads"
VERDICT: FALSE as stated (partly true in a different place). No non-owner tenant member could read a chat's sessions in CE
in v1.0.0 either: both gates start with a chat Read check that is owner-only. What the tag really narrows in CE:
(a) GetSession (non-embed sessions) now needs session Update, not Read, so a chat owner who is not the session creator
and not the tenant id loses GET of other people's sessions (List still filters by Read); (b) chat ownership moves from tenant id
to chat.user_id (60d466f44 U3), so the tenant owner who did not create a member's chat loses access to it (Private visibility).
STATUS: read (code); the member-vs-owner case analysis is INFERRED from policy.go resolve rules (no test run).

EVIDENCE
- db1cd5929:internal/service/chat_session.go:136-176 ListChatSessions: CheckResource(Chat, Read) then FilterResources(ChatSession, Read).
- db1cd5929:internal/service/chat_session.go:179-205 GetSession: CheckResource(Chat, Read) then CheckResource(ChatSession, Read).
- v1.1.0:internal/service/chat_session.go:134-180 ListChatSessions: same two checks plus `chatSessionListOwner` (CE stub returns requested owner unchanged).
- v1.1.0:internal/service/chat_session.go:182-215 GetSession (owner-op block ~198-206): adds ownerOperation = Update (Read only for Source==embed_web) via authorizeChatSessionOwner,
  then still CheckResource(ChatSession, Read).
- v1.1.0:internal/service/chat_session_permissions_stub.go (//go:build !ee; the file is added by 2205244c4): authorizeChatSessionOwner = checker.CheckResource(ChatSession, op);
  chatSessionListOwner/chatSessionOwnerFilter return requestedOwnerID; authorizeChatSessionConversation returns nil; authorizeChatSessionFeedback = CheckResource(Update).
- chat resource, v1.0.0 db1cd5929:internal/permission/database_source.go:1139-1148 chatResource: OwnerUserID=chat.TenantID, Visibility=Private.
  Tag v1.1.0:internal/permission/database_source.go:1102-1113: OwnerUserID=chat.UserID (fallback TenantID), Visibility=Private.
- Private rule, both trees: policy.go resolveResourceForUser (db1cd5929:internal/permission/policy.go:572-600; v1.1.0:519-545): userID==OwnerUserID -> owner ops; Private otherwise -> ErrPermissionDenied.
  => a non-owner member fails the chat Read gate in both trees. No CE path shares a chat with members.
- chat session resource, identical in both trees except an added `aclID` (ee grant lookup, unused by the CE policy):
  db1cd5929:database_source.go:1162-1178, v1.1.0:database_source.go:1133-1150: OwnerUserID=chat.TenantID, Visibility=Tenant, TenantOperations=[Read],
  CreatorOperations=[Read,Update,Delete,Run,Use], OwnerOperations all. So a tenant member who passes the chat gate gets Read only unless creator.
- Decision table (CE), user U, chat C (tenant T, chat.user_id=Cu), session S (creator Sc):
  | caller | v1.0.0 list/get | tag list | tag get |
  | U==T (tenant owner), chat created by anyone | allowed (chat owner=T) | allowed iff Cu==U or Cu empty/==T, else DENIED (Private, owner=Cu) | same, plus needs session Update: owner of session resource is T, so allowed |
  | member U==Cu, S created by U | denied (chat owner=T) | allowed | allowed (creator Update) |
  | member U==Cu, S created by someone else (channel/embed) | denied | allowed (Read via tenant op) | DENIED unless S.source==embed_web (needs Update) |
  | member U!=Cu, U!=T | denied | denied | denied |
  The v1.0.0 "member==Cu denied" row is INFERRED from OwnerUserID=TenantID; in practice CE chats are created with tenant_id==user_id for personal tenants.

## A2 (L33) d913e2dab: CheckDocumentWrite AND semantics vs v1.0.0
VERDICT: PARTLY TRUE. CheckDocumentWrite did not exist at v1.0.0: d913e2dab added it (stub, !ee) and replaced two v1.0.0 patterns.
It is AND (dataset op, then document op) with no OR fallback. v1.0.0 doc-update paths were (dataset Update pre-check) AND
(CheckDocumentAccess = dataset OR document), which reduces to dataset Update alone. So the tag REFUSES one concrete v1.0.0-allowed case
(dataset operator who is not the document owner on a Private dataset) and ALLOWS none new on write paths. Run/Update-with-"" paths are unchanged (dataset-only).
STATUS: read for code, INFERRED for the per-site reduction (I read the removed lines in the d913e2dab diff, not every v1.0.0 function body).

EVIDENCE
- v1.1.0:internal/service/stub.go:86-98 CheckDocumentWrite: if datasetOperation!="" CheckResource(Dataset); if documentOperation=="" return nil; else CheckResource(Document). Pure AND.
- v1.1.0:internal/service/stub.go:100-112 CheckDocumentManage: identical body to CheckDocumentWrite (CE).
- v1.1.0:internal/service/document_permission.go:11-23 CheckDocumentAccess: dataset op AND document op (AND; changed from OR by 60d466f44).
- db1cd5929:internal/service/document_permission.go:13-31 CheckDocumentAccess: dataset OK -> allow; else if denied/not-member -> document check (OR).
- d913e2dab diff: chunk.go update/add/set/switch sites replace `getAccessibleKnowledgebase|checkDatasetAccess(Update)` + `CheckDocumentAccess(Update)` with a single
  `CheckDocumentWrite(doc, ds, Update, Update)`; ingest/parse sites replace dataset `CheckResource(Run)` with `CheckDocumentWrite(doc, ds, Run, "")` (dataset-only, same decision);
  metadata.go: dataset Update -> `CheckDocumentManage(.., Update, "")` (dataset-only).
  Call sites at tag: chunk.go:775,891 (Run,""), 1262,1408,1688,1833,1925 (Update,Update); document_ingest.go:60,144 (Run,""); document_dataset_update.go:59,190; document_metadata.go:798; document_parse.go:477,539,650;
  dataset/metadata.go:28; handler/document.go:369 (Manage Update,Update).
- Resource facts: datasetResource/documentResource, v1.0.0 db1cd5929:internal/permission/database_source.go:1052-1086 and v1.1.0:1002-1043. Document inherits the dataset's Visibility/TenantOperations;
  OwnerUserID=document.CreatedBy (tag: document.UserID, fallback CreatedBy). Dataset owner: v1.0.0 = tenant owner role; tag = dataset.UserID (fallback CreatedBy).
  Tag drops `document.Status==valid` from Active (document row no longer needs status valid).

DECISION TABLE (CE; update-class ops; "ds"=dataset check, "doc"=document check)
| case | v1.0.0 (chunk update/add; doc update) | tag CheckDocumentWrite/Manage |
| A. Dataset Team-visible, caller is tenant member (not creator) | allow (ds Update via TenantOperations) | allow (ds ok; doc inherits TenantOperations) |
| B. Dataset Private, caller = dataset owner, doc created by someone else | allow (ds Update as owner; doc OR irrelevant) | DENY: doc Private, caller != doc owner. THE REGRESSION CASE |
| C. Dataset Private, caller = doc creator but not dataset owner (no ds Update) | DENY (dataset pre-check at the removed getAccessibleKnowledgebase/checkDatasetAccess lines) | DENY (ds first) |
| D. Team dataset, caller creator of doc but tenant member lacks nothing | allow | allow |
| E. Non-member with a direct doc grant | v1.0.0 CheckDocumentAccess OR would allow only where no dataset pre-check existed (read paths) | DENY on read paths too (CheckDocumentAccess became AND in 60d466f44); no CE grant mechanism exists, so INFERRED unreachable in CE |
| F. Run paths (parse/ingest/cancel), any caller | dataset Run only | dataset Run only (doc op ""); unchanged. Dataset check now skipped when the doc list is empty (see D5 note) |
| G. Read paths (get/list/download doc), doc creator without dataset Read | ALLOW via OR (db1cd5929:document_permission.go:26-30) | DENY (AND). Only CheckDocumentAccess sites, not CheckDocumentWrite: handler/document.go:143,422,1255; dataset_artifact.go:724,760; document_artifact.go:77,124,322; document_crud.go:293; document_list.go:155 |
Caveat on B: requires document.created_by != dataset owner on a dataset with permission "me". CE upload paths set created_by to the uploader, so B is reachable only for documents created by
another tenant member/connector/system user on a Private dataset. Reach not measured.
Caveat on D/E: the "no document-only grant in CE" claim is INFERRED from database_source.go having no grant table (aclID is only an ee look-up key).

## A3 Client enumeration (HEAD 5df5bd9ce)
How searched: grep over web/src, sdk/, test/, scripts/, docker/, example/, tools/, spikes/, vision_sidecar/ (non-vendor), internal/cli/ for each route/param/key;
read the tag's handler diff of each commit to learn the exact param/key change; read v1.1.0 web for the replacement. A missed site would be a client that builds
the URL from a constant I did not grep (e.g. a harness string-concatenating "/datasets?" + params). scripts/ and docker/ contain no API calls to these routes (grep empty).
rf-chat-go: NO code in this repository (docs only: "rf-chat-go was never stood up (no compose)", docs/develop/audits/readiness_20261107/status_A1.md:115;
handover_20261129b_lab_next.md:24 "no lab copy"); nothing to enumerate. vision_sidecar/harness (f_h_acceptance.py, sv_lab_api.py) call only POST/PUT/DELETE /datasets, GET /datasets/:id,
documents routes: none of the changed shapes (GET /datasets/:id only; no list, no total key).

### Server-side behaviour at the tag that decides client impact
- Dataset list rejects unknown query params: v1.1.0:internal/handler/dataset.go:96-101 (`Extra inputs are not permitted: <param>`), allow-list 393-397 has `access_user_id`, NO `canvas_id` (removed by 2caf41445).
  => a request with canvas_id FAILS with an argument error (not ignored). (Dataset filters path `type=filter` calls ListDatasetFilters(ctx) without canvas_id, tag :85-93.)
- Memory list at the tag reads only owner_ids and access_user_id (v1.1.0:internal/handler/memory.go:334,339); no allow-list, so `canvas_id` and `tenant_id` are SILENTLY IGNORED (result becomes unfiltered by them).
- Connector list reads only access_user_id (60d466f44 internal/handler/connector.go diff); `tenant_id` silently ignored (c.Query read only).
- File list / ancestors read access_user_id only (3b0e4d04e handler/file.go diff); `tenant_id` ignored; tenant now always from context.
- MCP list: tag web still sends tenant_id AND access_user_id (v1.1.0:web/src/hooks/use-mcp-request.ts:94-95); handler takes accessUserID (60d466f44 handler/mcp.go diff).
- Compilation template groups list: tenant_id -> access_user_id (60d466f44 handler/compilation_template_group.go diff; the old CheckTenant branch removed).

### C1. 60d466f44 (canvas_id->access_user_id on memory list; connector list scoping; plus tenant_id->owner_ids / access_user_id on other lists)
| client site (HEAD) | sends now | effect against the tag server |
| web/src/hooks/use-memory-request.ts:30-48 (useFetchAllMemoryList, `canvas_id` at :39) | page_size, page, canvas_id | canvas_id silently ignored: list unscoped to canvas owner (widening in UI; no error) |
| callers of it: web/src/pages/agent/hooks/use-canvas-checklist.ts:78; web/src/pages/agent/canvas/node/retrieval-node.tsx:59; web/src/components/memories-form-field.tsx:47 | canvasID | same |
| web/src/pages/memories/hooks.ts:99 | `tenant_id` = owner filter values | silently ignored; owner filter on the memories page stops filtering (tag sends owner_ids, v1.1.0:web/src/pages/memories/hooks.ts:99) |
| web/src/pages/user-setting/data-source/hooks.ts:63 (useListDataSource(tenantId)) -> dataSourceService.dataSourceList | tenant_id | silently ignored; list becomes caller's own connectors (tag :64 sends access_user_id) |
| web/src/hooks/use-mcp-request.ts:78 | tenant_id | tag handler takes access_user_id (tag web sends both) |
| web/src/hooks/use-compilation-template-group-request.ts:224-228 (ownerTenantId) | tenant_id | ignored; shared-canvas group lookup returns the caller's groups (tag :246-256 sends access_user_id) |
| web/src/hooks/use-llm-request.tsx (HEAD interface web/src/interfaces/request/llm.ts:67 tenant_id) | tenant_id | tag handler (providers.go) takes owner_ids + access_user_id; tag web use-llm-request.tsx:178,181 |
| sdk/python/ragflow_sdk/ragflow.py:361-371 list_memory(tenant_id=...) | tenant_id | silently ignored. UPSTREAM ALSO unchanged at the tag (v1.1.0 same code): an upstream gap, no replacement |
| test/testcases/test_sdk_api/test_memory_management/test_list_memory.py:123-128; test_memory_sdk_contract.py:97-102 | tenant_id filter | the live test at :124-128 would fail against the tag (tenant filter ignored); contract test is client-side only (mock) |
| internal/cli/user_command.go:367 (GET /memories, no params), :176 (GET /datasets, no params), common_command.go:1534 (memories, page/page_size, total_count) | none of the changed params | not hit |
| rf-chat-go, scripts/, docker/, vision_sidecar | none | not hit |

### C2. 2caf41445 (canvas-scoped dataset list removed; canvas_id rejected)
| web/src/services/knowledge-service.ts:351-358 listDatasetByIds(ids, canvasID) | ids, page_size, canvas_id | tag: 400-class "Extra inputs are not permitted: canvas_id" |
| web/src/hooks/use-knowledge-request.ts:1004-1010 (useFetchKnowledgeList, canvas_id at :1008) and :1065-1080 (useFetchDatasetsByIds -> listDatasetByIds) | canvas_id | same rejection |
| callers: web/src/components/knowledge-base-item.tsx:59 (canvasID); web/src/hooks/use-stale-dataset-validation.ts:38-44; web/src/pages/agent/canvas/node/retrieval-node.tsx:44-57; web/src/pages/agent/form/retrieval-form/next.tsx:104-172; web/src/pages/agent/form/tool-form/retrieval-form/index.tsx:45-49 | canvasID | same |
| web/src/interfaces/request/knowledge.ts:35 canvas_id? type | type only | removed by 2caf41445 (-2 lines) |
| SDK list_datasets (ragflow.py:131-152), CLI user_command.go:176, harness | no canvas_id | not hit |
Tag replacement: v1.1.0:web/src/services/knowledge-service.ts:362-374 sends `access_user_id` (accessUserID) instead; use-knowledge-request.ts, use-stale-dataset-validation.ts, retrieval-node.tsx etc. all changed in the same commit (2caf41445 stat lists them).
HEAD Go: ListDatasets has no access_user_id and still accepts canvas_id (REPORT.md:222-223); so the HEAD web works against HEAD Go and fails only after the Go side moves.

### C3. 2205244c4 (chat-session access; UpdateMemory)
| web/src/hooks/use-chat-request.ts:336 (listSessions), :370 (getSession, url api.getSession at web/src/utils/api.ts:313), :398 (createSession), :460 (removeSessions) | no param changes; authz only | GET one session now needs session Update (A1); create needs chat Use; delete-all uses owner filter |
| sdk/python/ragflow_sdk/modules/chat.py:47 (create), :53-56 (list incl. `user_id` param), :65-66 (delete); modules/session.py:202 (PATCH) | unchanged shape | same authz effect; chatSessionListOwner CE stub returns user_id as sent |
| test/api/session_api_test.go:50,60,110,132,141; test/testcases/test_sdk_api/test_session_management/*; test/playwright/e2e/test_next_apps_chat.py:610 | owner-user calls | owner is chat tenant; unaffected (INFERRED, not run) |
| web UI gating: tag adds web/src/ee-stub/pages/next-chats/chat-session-access.ts (all-true stub), chat-dropdown-guard.tsx, memory-dropdown-guard.tsx, and `operator_permission` field on chat (handler/chat.go GetChat). HEAD web has none of these files. |
| UpdateMemory feature check: client web memory-setting page (web/src/pages/memory/memory-setting/index.tsx:29) and sdk modules/memory.py:44 (PUT /memories/:id) | unchanged shape | Manage/Owner needed |

### C4. 3b0e4d04e (API keys owner->member; file list access_user_id)
API keys (request shape unchanged; only authz widened; no test/UI asserts the old owner-only denial: the only occurrence of the message is internal/handler/api_token.go:117):
- web/src/utils/api.ts:344-346 getSystemTokenList/createSystemToken/removeSystemToken -> /system/keys (web/src/services/user-service.ts:66-74; hook web/src/hooks/use-user-setting-request.tsx:49)
- internal/cli/user_command.go:636 (POST /system/keys), :835 (GET), :855 (DELETE)
- sdk/python/test/conftest.py:70; test/testcases/conftest.py:187; test/testcases/test_sdk_api/conftest.py:97; test/benchmark/auth.py:47; test/api/config.go:338; test/api/system_api_test.go:46-110; test/api/config_test.go:52
File listing:
- web/src/hooks/use-file-request.ts:439-460 useFetchPureFileList sends `tenant_id` (tag :455 sends access_user_id) -> ignored at the tag: lists the caller's tenant files, not the shared canvas owner's
  callers: web/src/pages/agent/form/extractor-form/use-tag-file-tree.ts:55-57,113-115 (tenantId: ownerTenantId) ; web/src/pages/files/move-dialog.tsx:31 (no tenant)
- web/src/pages/agent/form/extractor-form/use-tag-file-tree.ts:88 getAllParentFolder `tenant_id` (tag :106 access_user_id)
- web/src/pages/files/index.tsx:65 / files-table.tsx / use-navigate-to-folder.ts:20: no tenant param, unaffected
- web/src/pages/agent/index.tsx:142 ownerTenantId, :413 OwnerTenantIdContext feed ownerTenantId into the above; tag replaces with ModelResourceAccessUserIdContext (use-llm-request.tsx) and `ownerUserId: agentDetail?.user_id`.

### C5. b1366ee70 (`total_datasets` -> `total` via RespondSuccessList; also document delete/update error envelopes)
Server producer at HEAD: internal/handler/dataset.go:227 (c.JSON with total_datasets). Tag: common.RespondSuccessList(c, data, "success", total) (key `total`).
Readers at HEAD:
- web/src/hooks/use-knowledge-request.ts:226 (placeholder), :236 (queryFn), :253 (pagination), :1012 (infinite list `data?.total_datasets ?? 0`)
- web/src/interfaces/database/dataset.ts:207 (IDatasetListResult.total_datasets)
- web/src/pages/datasets/index.tsx:40,152
- tests: web/src/hooks/use-knowledge-request-datasets.test.tsx:78; web/src/pages/next-chats/chat/app-settings/__tests__/chat-settings-save.test.tsx:48; internal/handler/dataset_list_test.go:102 (TotalDatasets json tag);
  test/api/dataset_api_test.go:92; test/api/dataset_list_delete_test.go:46-47
- docs/references/http_api_reference.md: total_datasets at 2 spots at HEAD (tag: total)
No reader in sdk/ (list_datasets reads res["data"] only, ragflow.py:131-152), internal/cli (no total_datasets), vision_sidecar, scripts, docker.
Same commit also rewrote document handler error/success bodies (handler/document.go UpdateDocument/DeleteDocument: `{"error":..}`/`{"message":..}` -> common.Respond envelope with code) and skill_search delete.
  Clients of those two document routes at HEAD: not enumerated beyond web hooks; INFERRED low risk (web reads code/message). Flag for the caller.
Tag replacement: web/src/hooks/use-knowledge-request.ts:219,226-229,246,520+ use `total`; interfaces/database/dataset.ts; pages/datasets/index.tsx (b1366ee70 touched all three + the test).

### C6. a44bf489e (model-group routes /groups/:group_name -> /groups/:group_id)
HEAD routes: internal/router/router.go:613-617 (POST /groups; DELETE /groups/:group_name; GET /groups = LIST and SHOW; POST/DELETE /groups/:group_name/model). Tag: router.go:530-537 adds GET /groups (ListModelGroups) + GET /groups/:group_id (ShowModelGroup).
CE handlers are ee stubs (internal/handler/stub.go:99-101 `eeNotImplemented`), so in this tree every call answers not-implemented regardless of the route spelling.
Only client in the repo: the Go CLI internal/cli: user_command.go:1257 (list, /models/groups), :1288-1290 (APIPath("/models/groups", groupName)+"/model" add), :1319 (remove), :1365 (delete),
 :4112-4125 (show: GET /models/groups with query group_name), params key `group_name` set in internal/cli/user_parser.go:1090,1223,1259,1311,2123. a44bf489e renames these to group_id (diff of internal/cli/user_command.go + user_parser.go in the commit).
No web client (web/src/utils/api.ts has only compilation-template-groups), no sdk, no test, no vision_sidecar caller (sidecar only references the dropped tenant_model_group tables in test_canonical_answer.py:409-564).

## Summary table
| change | affected client sites (HEAD) | upstream web/cli change at the tag that replaces it |
| 60d466f44 memory list canvas_id->access_user_id, tenant_id->owner_ids | web use-memory-request.ts:39; memories/hooks.ts:99; callers use-canvas-checklist.ts:78, retrieval-node.tsx:59, memories-form-field.tsx:47; sdk ragflow.py:361; test_list_memory.py:123-128 | v1.1.0:web/src/hooks/use-memory-request.ts (accessUserId, ModelResourceAccessUserIdContext); v1.1.0:web/src/pages/memories/hooks.ts:99 (owner_ids); SDK/test: none upstream |
| 60d466f44 connector list tenant_id->access_user_id | web pages/user-setting/data-source/hooks.ts:63 | v1.1.0:web/src/pages/user-setting/data-source/hooks.ts:64 |
| 60d466f44 mcp / compilation-group / model lists | web use-mcp-request.ts:78; use-compilation-template-group-request.ts:224; use-llm-request.tsx + interfaces/request/llm.ts:67 | v1.1.0:web/src/hooks/use-mcp-request.ts:94-95; use-compilation-template-group-request.ts:246-256; use-llm-request.tsx:178-181 |
| 2caf41445 canvas dataset list removed (canvas_id now rejected) | web knowledge-service.ts:356, use-knowledge-request.ts:1008 (+1065-1080), knowledge-base-item.tsx:59, use-stale-dataset-validation.ts:38-44, retrieval-node.tsx:44-57, retrieval-form/next.tsx:104-172, tool-form/retrieval-form/index.tsx:45-49, interfaces/request/knowledge.ts:35 | v1.1.0:web/src/services/knowledge-service.ts:362-374 (access_user_id); the same web files in the 2caf41445 stat |
| 2205244c4 chat/session/memory authz | web use-chat-request.ts:336,370,398,460; sdk chat.py/session.py; test/api/session_api_test.go; playwright chat test | tag adds web/src/ee-stub/pages/next-chats/chat-session-access.ts, chat-dropdown-guard.tsx, memory-dropdown-guard.tsx + operator_permission on chat (web side only) |
| 3b0e4d04e API keys | web utils/api.ts:344-346, user-service.ts:66-74; cli user_command.go:636,835,855; sdk/tests/benchmark (token mint) | none needed (shape unchanged) |
| 3b0e4d04e file list/ancestors access_user_id | web use-file-request.ts:455; extractor-form/use-tag-file-tree.ts:55,88,113 | v1.1.0:web/src/hooks/use-file-request.ts:455; use-tag-file-tree.ts:106 |
| b1366ee70 total_datasets->total | web use-knowledge-request.ts:226,236,253,1012; interfaces/database/dataset.ts:207; pages/datasets/index.tsx:40,152; 2 web tests; internal/handler/dataset_list_test.go:102; test/api/dataset_api_test.go:92, dataset_list_delete_test.go:46-47; docs/references/http_api_reference.md | v1.1.0:web/src/hooks/use-knowledge-request.ts:219-246 (total), interfaces/database/dataset.ts, pages/datasets/index.tsx; tests in b1366ee70 |
| a44bf489e model groups group_id | internal/cli/user_command.go:1257,1288,1319,1365,4112-4125; user_parser.go:1090,1223,1259,1311,2123 (CE server side = ee stubs) | CLI only: a44bf489e changes internal/cli/user_command.go + user_parser.go; no web |
