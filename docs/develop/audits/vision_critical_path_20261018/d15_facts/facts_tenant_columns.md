# facts: tenant model columns (llm_id/embd_id/img2txt_id/... ) reach analysis
Worktree: /home/jo/rf/ragflow_go-rc3 (tip 7030143dd). Read-only.
## Readers (fork code, vendor) — enclosing fn
- vendor/api/db/services/tenant_llm_service.py:169 — TenantLLMService.get_model_config (line 159)
- vendor/api/db/services/tenant_llm_service.py:360 — TenantLLMService.increase_usage (line 351)
- vendor/api/db/joint_services/tenant_model_service.py:432 — get_tenant_default_model_by_type (line 422)
- vendor/api/db/services/document_service.py:1034 — DocumentService.get_newly_uploaded (line 1023)
- vendor/api/db/services/document_service.py:1380-1382 — DocumentService.get_chunking_config (line 1368)
- vendor/api/db/services/task_service.py:261-264 — TaskService._task_view_rows (line 231)
- vendor/api/apps/restful_apis/chat_api.py:787 — create() (line 735)
- vendor/api/db/services/vision_pipeline.py:5737 — doc comment only; code reads via _resolve_grounder_model (5731) -> get_tenant_default_model_by_type
- Model: vendor/api/db/db_models.py:1141 class Tenant; llm_id 1148, embd_id 1150, img2txt_id 1156, asr_id 1154, rerank_id 1158, tts_id 1162, ocr_id 1164, tenant_* twins 1149.. 

## Method
- codegraph (cwd /home/jo/rf/ragflow_go-rc3): node/callers on each reader's enclosing def. codegraph callers gives static Python call edges only; lab workers reach fork code via importlib / Peewee Model attrs, so chains below are where codegraph/rg could see them. Grep fallback used for increase_usage/get_newly_uploaded (0 callers).
- Worktree state: `git status`: internal/entity/tenant.go staged (M, index has 0 LLMID/llm refs => rc3 shape); internal/dao/tenant_default_models_migration.go staged A. Mid-merge; working tree == index for these files.

## Q1. Reader reach (lab modes)
Lab modes and the fork code each loads:
- answer: canonical_answer.py load_answer_modules (:214-274). ANSWER_MODULES = dialog_service, conversation_service, vision_pipeline, user_service (canonical_answer.py:44-50 region). Calls dialog_service.async_chat at canonical_answer.py:605,639 and rag_agent :648.
- index (chunk stage): canonical.py:398-401 -> canonical_bootstrap.load_chunk_service (canonical_bootstrap.py:369+). Imports rag.svr.task_executor; sets executor.LLMBundle=deny, Peewee execute_sql=deny (:382-ish).
- query: canonical_bootstrap.load_query_modules (:541); QUERY_MODULES includes tenant_llm_service, tenant_model_service; execute_sql=deny.
- plan: canonical_bootstrap.load_plan_modules (:574); task_service; execute_sql=deny. canonical_plan.py:164-166,236-241 replace DocumentService.get_chunking_config with a recording adapter.
- admit: canonical_admit.py:122-123 load_plan_modules (same guard).
- validate: canonical_validate.py:228-239 loads api.utils.validation_utils only.

Readers:
1. tenant_llm_service.py:169 (get_model_config, def :159). Callers: vision_pipeline.py:5874 _resolve_dialog_model_config (def :5857); its caller dialog_service.py:598 get_models (def :555); get_models called from dialog_service.py:1250 async_chat (def :1190) and :5022 rag_agent. Answer path -> REACHED (answer mode) via canonical_answer.py:605/639 -> async_chat -> get_models -> _resolve_dialog_model_config -> get_model_config. Only the `else` branch dereferences tenant.embd_id/asr_id/img2txt_id/llm_id/rerank_id/tts_id, and only when llm_name is empty (short-circuit `if not llm_name`). Other modes: NOT REACHED (no dialog_service import; codegraph static edges end at get_models).
2. tenant_llm_service.py:360 (increase_usage, def :351). Eager dict: reads tenant.asr_id (:362... see llm_map SPEECH2TEXT) and tenant.img2txt_id (IMAGE2TEXT) unconditionally on every call. Callers: codegraph 0; rg finds only the def in vendor api/rag/agent/deepdoc. -> NOT REACHED (no non-test caller found). If a caller appears in answer, it would raise SideEffectDenied for masked asr_id/img2txt_id.
3. tenant_model_service.py:432-453 (get_tenant_default_model_by_type, def :422). 65 callers (codegraph). Lab-relevant:
   - answer: dialog_service.py:1224 (CHAT, tenant.tenant_llm_id/llm_id at :444-445), :1676, :478/:488 (async_chat_solo), :623 (get_models), :4705, :4855; vision_pipeline.py:5784-ish _resolve_grounder_model (def :5731; call sites dialog_service.py:1997, :2260 in async_chat def :1190). REACHED in answer, conditional (see Q2).
   - index/chunk: figure_parser.py:59 and :131 (VISION -> img2txt branch, tenant_model_service.py:438-442); reached from naive.py:174 by_deepdoc, manual.py:285, paper.py:205 (codegraph). canonical_plan.py:438-441 documents the DeepDOC route. Index chunk-stage reads the tenant row via canonical_bootstrap.py:418-427 (TenantRow, see Q3). REACHED in index (INFERRED from the lab's own comment and the static chain; not traced through ChunkService.build).
   - plan: NOT REACHED (queue_tasks does not call it; codegraph _queue_tasks -> get_chunking_config only).
   - query/validate/admit: NOT REACHED per module lists.
4. document_service.py:1034 (get_newly_uploaded, def :1023). 0 callers (codegraph and rg). NOT REACHED.
5. document_service.py:1380-1382 (get_chunking_config, def :1368). Callers: task_service.py:696 _queue_tasks (static), document_service.py:2115, :2158 (raptor queues), compiler.py:520 region; codegraph also lists rag/flow compiler. Plan mode: canonical_plan.py:164 replaces the method with a recording adapter bound onto a Closed `Documents` stub (canonical_plan.py:236-241). So the real method is NOT reached in plan/admit (INFERRED: the install of this stub onto task_service.DocumentService was read at :236-241, not the install line itself).
6. task_service.py:261-264 (_task_view_rows, def :231). Callers: task_service.py:217 get_task, :227 task_view (codegraph). No lab module references get_task/task_view (rg). NOT REACHED.
7. chat_api.py:787 (create, def :735, an HTTP route in api.apps). Lab never imports api.apps (canonical_answer.py boundary "api_apps_imported"). NOT REACHED.
8. vision_pipeline.py:5737 is a docstring line only; the reads are in _resolve_grounder_model via get_tenant_default_model_by_type (see 3).

## Q2. Fallback to tenant.img2txt_id
- vision_pipeline.py:5731-5800 _resolve_grounder_model: tier 1 llm_setting vision_grounding_id / tenant_vision_grounding_id; tier 2 chat_mdl if _is_vlm_capable; tier 3 get_tenant_default_model_by_type(dialog.tenant_id, IMAGE2TEXT) (vision_pipeline.py ~:5790, after "if _is_vlm_capable(chat_mdl): return chat_mdl").
- That IMAGE2TEXT branch reads tenant.tenant_img2txt_id (tenant_model_service.py:441) and tenant.img2txt_id (:442); if the id is set it uses get_model_config_by_id, else resolve_model_config by name (:446-466).
- Gate: only when multimodal_final_answer_requested (dialog_service.py:1994-1997, :2258-2260) AND the dialog has no explicit grounder AND chat_mdl is not VLM-capable.
- Index path separately: figure_parser.py:131 (VISION -> img2txt) runs whenever a DeepDOC parse has figures and the fork's by_deepdoc is used; canonical_plan.py:442 refuses that route fail-closed when chunking_config.img2txt_id is non-empty.
- Lab datasets: lab DB data NOT available to me. Selecting config: dataset without artifact_enrichment_vlm_model/vision_grounding_id, a non-VLM chat model, and a tenant img2txt value (lab source: forkrun runner.go:676-677, 699-701 from in.Tenant.Img2TxtID). Whether the lab tenant has img2txt set: UNKNOWN.

## Q3. Lab-owned readers of tenant model columns
Python (lab-owned, not vendor):
- canonical_answer.py:573-578 reads `user_service.TenantService.get_by_id(dia.tenant_id)` then `tenant_info.llm_id` (only when dia.llm_id empty). Masked on answer if the lab column is absent: MaskedColumn raises SideEffectDenied("schema_divergent:tenant.llm_id") (canonical_answer.py:96-110). SideEffectDenied is BaseException (canonical.py:40-41), so the `except Exception` at :583 does NOT catch it.
- canonical_answer.py:128-155 narrow_models: masks absent columns on EVERY fork model (answer only; the only caller is load_answer_modules :253). No other mode calls narrow_models (grep).
- canonical_bootstrap.py:342-350 TenantRow.FIELDS = llm_id, tenant_llm_id, embd_id, tenant_embd_id, img2txt_id, tenant_img2txt_id, asr_id (no rerank/tts/ocr/vision_*); other attrs raise SideEffectDenied("tenant_field") (:350-352). Installed for index chunk stage at canonical_bootstrap.py:421-427 with tenant_scope check.
- canonical_bootstrap.py:409-415 TenantModelService.get_by_id replaced by builtin_lookup (no tenant read).
- canonical_plan.py:26 CHUNKING_FIELDS includes img2txt_id, asr_id, llm_id (reads the Go-supplied chunking_config dict, not the DB); :442 reads chunking_config img2txt_id.
- canonical_enrich.py:389, canonical_query.py:39,362 read task/kb `tenant_embd_id`/`embd_id` (kb row, not tenant columns) — NOT tenant-table reads.
- harness/ files are test/harness, not runtime.
Go (lab-owned):
- internal/ingestion/forkrun/enrichment.go:827-828 `db.Where("id = ?", kb.TenantID).Take(&tenant)` into entity.Tenant (whole row, GORM selects struct fields => all tenant model columns).
- internal/ingestion/forkrun/runner.go:276-277 admitModels(..., in.Tenant.LLMID, ...).
- internal/ingestion/forkrun/runner.go:675-677 planRecords chunking_config: img2txt_id=in.Tenant.Img2TxtID, asr_id=in.Tenant.ASRID, llm_id=in.Tenant.LLMID.
- internal/ingestion/forkrun/runner.go:699-701 forkTask: llm_id, tenant_llm_id=in.Tenant.TenantLLMID, img2txt_id, asr_id.
- internal/ingestion/forkrun/admit.go:327 admitModels(tenant.LLMID).
- internal/ingestion/forkrun/enrich.go:109 admitModels(in.Tenant.LLMID).
- internal/service/dataset/fork_routes.go:223 tenantDAO.GetByID(dao.DB, tenantID) -> :232 tenant.LLMID, :237 tenant.EmbdID and TenantEmbdID, :277 tenant.LLMID.
- internal/forksettings/create.go:17-23 DatasetParserConfig(..., tenantLLMID) sets llm_id from the caller's tenant.LLMID (fork_routes.go:232).
- internal/forkquery/labdata/columns.go:286-290 mapTenant builds entity.Tenant with LLMID/EmbdID/ASRID/Img2TxtID/RerankID/TTSID/OCRID from TenantDefaults (writer/importer, not a runtime reader). importer.go:640 tenant.LLMID.
- internal/forkanswer, internal/forkquery/route, internal/server/api/fork_*.go: no tenant model-column reads found (rg; route/store.go uses TenantModelDAO, not tenant columns).
- internal/service/fork_index_model.go: no tenant column reads (resolves by modelRef via f.resolveConfig with TenantID).
Entity compare:
- git show 7030143dd:internal/entity/tenant.go has LLMID, EmbdID, ASRID, Img2TxtID, RerankID, TTSID, OCRID plus TenantXxxID pointers (lab lines ~24-38).
- git show v1.0.0-rc3:internal/entity/tenant.go has none of them (only id, name, public_key, parser_ids, credit, invite_enabled, role_id, status). Staged index version of the same file: 0 matches (verified).
- Consequence (INFERRED from grep, not built): on the current staged tree, the `tenant.LLMID`/`tenant.EmbdID`/`in.Tenant.Img2TxtID` etc. references above do not match the staged struct => Go compile errors until those callers move to user_tenant. Not built (operator: no build).

## Q4. rc3 Go readers of tenant defaults from user_tenant
- Migration: internal/dao/tenant_default_models_migration.go (rc3): migrateTenantDefaultModels copies tenant.<col> into user_tenant.<col> via UPDATE ... WHERE (user_tenant.col IS NULL OR = '') AND (user_tenant.role='owner' OR user_tenant.user_id = user_tenant.tenant_id) — so ONLY owner rows (role='owner' or personal row user_id==tenant_id); then DropColumn on tenant (:~120-150). Note: the copy is not gated on status.
- DocumentDAO.GetChunkingConfig (rc3 internal/dao/document.go ~:365-430): LEFT JOIN user_tenant ON user_tenant.id = (SELECT id FROM user_tenant WHERE tenant_id = tenant.id AND status='1' AND (role='owner' OR user_id=tenant.id) ORDER BY owner first LIMIT 1). Selects user_tenant.img2txt_id, asr_id, llm_id (:400-402). => "tenant's default" = the owner membership (status '1'), falling back to personal row.
- ModelFactory.resolveDefaultConfig (rc3 internal/service/model_factory.go:452-485): if access.UserID set, FilterByUserIDAndTenantID(user, tenant) first (requesting user's row); if none (and user!=tenant), GetOwnerByTenantID. defaultModelRefs (:490+) reads membership.LLMID/EmbdID/RerankID/ASRID... and TenantXxxID. Public entry points: NewDefaultChatModel/NewDefaultEmbeddingModel/NewDefaultRerankModel/NewDefaultASRModel/NewDefaultTTSModel/ResolveDefaultInfo (model_factory.go:88-190).
- ingestion/component/dispatch_model.go (rc3): resolveDefaultModelMembership (:178-184): requesting subject's membership if the subject's tenant matches, else GetOwnerByTenantID; tenantModelIDByType (:186+) reads TenantLLMID/TenantEmbdID/... ; used by defaultResolveTenantModelByType (:69-96).
- UserTenantDAO.GetOwnerByTenantID / GetOwnerByUserID (rc3 internal/dao/user_tenant.go:94-130): role='owner' and status joined, falling back to user_id==tenant_id row.
- rc3 entity: internal/entity/user_tenant.go (rc3) lines 36-51 carry LLMID..TenantDecisionID (incl. decision_id).

## Not verified / gaps
- Lab DB migration state (whether tenant.llm_id etc. still exist in lab MySQL): UNKNOWN (no DB access).
- Whether lab ChunkService.build reaches by_deepdoc/figure_parser at runtime: INFERRED from static chain + canonical_plan.py:438 comment.
- codegraph reverse edges miss importlib/Model-attribute calls; increase_usage and get_newly_uploaded verified only by grep (0 callers).
- Build/compile not run (operator rule). Compile-break statements are INFERRED from grep.
- decision_id/tts/ocr readers in fork code: not searched in this pass beyond the brief list.

## Corrections and additions (after line-number verification)
- Q2 tier-3 IMAGE2TEXT default call is vision_pipeline.py:5784 (in _resolve_grounder_model, def :5731). The earlier "5737" is the docstring line.
- SECOND IMAGE2TEXT fallback: vision_pipeline.py:5930-5932 inside _resolve_dialog_model_config (def :5857): `if llm_type == IMAGE2TEXT: get_tenant_default_model_by_type(..., IMAGE2TEXT) else ... CHAT`, reached when by-id and by-name resolution both fail. Reached from the answer path via dialog_service.get_models:598 -> _resolve_dialog_model_config (REACHED in answer, conditional on dialog model resolution failing).
- MaskedColumn is canonical_answer.py:106-115 (not 96-110). SideEffectDenied is canonical.py:40 (BaseException). The answer setup try catches `except Exception` at canonical_answer.py:584, so SideEffectDenied passes through it.
- canonical_answer.py:576-578 (tenant_info.llm_id read) confirmed.
- NEW READER: dialog_service.py:4957-4987 _resolve_dialog_chat_model_types reads `TenantService.get_by_id(tenant_id)` then `tenant.tenant_llm_id` / `tenant.llm_id` (:4986). Caller: dialog_model_vision_capable (:4995) -> callers dialog_service.py:496 (async_chat_solo area), :2216 (async_chat), :5016/:5045 (rag_agent area). Answer path reaches async_chat (:2216) => REACHED in answer. Masking applies (llm_id/tenant_llm_id masked on answer if absent) => SideEffectDenied on the getattr path (getattr does not swallow BaseException). INFERRED for the masked case; the lab column state is UNKNOWN.
- rc3 document.go GetChunkingConfig at :373; rc3 model_factory resolveDefaultConfig :452, defaultModelRefs :490; rc3 migration DropColumn at :129.
- Not checked in this pass: decision_id/ocr/tts readers beyond the brief list; any sidecar test harness that stubs tenant rows (not runtime).
