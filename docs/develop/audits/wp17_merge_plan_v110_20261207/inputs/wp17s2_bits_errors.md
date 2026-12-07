# WP17 step 2: bits and error text (decisions 2 and 6)

## PART 1 - model_type bitmask

Key finding: the REPORT premise needs a correction. The lab does NOT keep upstream's layout. At HEAD decision was already moved 128 -> 512 and vision_retrieval=128, vision_rerank=256 (internal/entity/types.go:24-56, internal/dao/model_type_layout_migration.go). At the tag decision=128, scoring=256. So the tag collides with the lab on BOTH 128 (decision vs vision_retrieval) and 256 (scoring vs vision_rerank); decision=128 collision is already handled by the existing layout migration. Proposed scoring bit at lab: 1<<10 = 1024 (next free after 512).

### 1a constants
HEAD internal/entity/types.go:30-57 (iota): Chat 1, Embedding 2, Speech2Text 4, Image2Text 8, Rerank 16, TTS 32, OCR 64, VisionRetrieval 128, VisionRerank 256, Decision 512.
TAG internal/entity/types.go:30-53: Chat 1, Embedding 2, Speech2Text 4, Image2Text 8, Rerank 16, TTS 32, OCR 64, Decision 128, Scoring 256. (types.go:22-26 comment: decision and scoring Go-only.)
Sidecar vision_sidecar/vendor/common/constants.py:102-111 ModelTypeBinary: CHAT..OCR 1..64, VISION_RETRIEVAL 128, VISION_RERANK 256 (no decision, no scoring).

### 1b storage
- Go: internal/entity/tenant_model.go:25 `ModelType int gorm:"column:model_type;size:32;not null"` (same at tag, tenant_model.go:25). Table tenant_model. size:32 is a GORM tag; for int it maps to INT (32-bit signed); 1024 fits.
- Sidecar: vision_sidecar/vendor/api/db/db_models.py:1907 `model_type = IntegerField(null=False, default=1, index=True, ...)`. Help text lists only bits 1..64.
- Legacy: entity/llm.go:22 and tenant_llm.go:25 model_type is a STRING column (not a bitmask), unaffected.
- dao/model_type_layout_migration.go:71,178 handles a tenant_model.model_type that is a text column (legacy shape); refuses when text holds bit 128 (line 405).

### 1c readers/writers of bit 256 / ModelTypeVisionRerank at HEAD (grep -rn over repo; codegraph not needed, constant only appears in these files)
Go non-test:
- internal/entity/types.go:47-48 decl; :96 String(); :135 HumanReadable(); :163-164 ModelTypeFromString "vision_rerank".
- internal/dao/model_type_layout_migration.go:48 `labVisionRerankBit = int(entity.ModelTypeVisionRerank)`; :425 `row.ModelType&(labVisionRerankBit|labDecisionBit) != 0`; :427 refuse "rows carry bit 256 or 512: not written by upstream"; header :24. Tests model_type_layout_migration_test.go (P9-P11, 512/513/128 expectations; lines 335-563).
- internal/service/chat.go:1270 pair table {"vision_rerank_id","tenant_vision_rerank_id",entity.ModelTypeVisionRerank} (also used by normalizeVisionModelPairs, per audit enum_E4.md:77).
- internal/service/chat_fork.go:403 vision_rerank_id refusal (key string, no bit).
- internal/ingestion/forkrun/chatmodel.go:18-24 local consts chatBit/imageToTextBit only (no 256). forkrun/visionmodel.go:89 uses ModelTypeVisionRetrieval (128), not 256.
- Literal 256 in Go: only unrelated (dao test VARCHAR(256)); no `1<<8` / 0x100 / 0x1FF anywhere in internal/ (grep above returned only the migration test hits).
Sidecar: ModelTypeBinary.VISION_RERANK referenced in vendor/common/settings.py, rag/utils/vision_rag.py, rag/nlp/search.py, rag/svr/task_executor.py, task_executor_refactor/task_handler.py, api/utils/tenant_utils.py, api/apps/services/{provider_api_service,dataset_api_service}.py, api/apps/restful_apis/chat_api.py, and tests test_model_utils.py:24 etc. (file list from grep -l, not line-level; these read the Python enum value 256, they do not parse the Go constant). Sidecar and Go share tenant_model.model_type, so sidecar vendor code that sets/reads 256 stays valid only if Go keeps 256 = vision_rerank.
Web: no numeric bit. Names only: web/src/constants/knowledge.ts:109 VisionRerank='vision_rerank'; components/model-tree-select.tsx:44 vision_rerank_id:['vision_rerank']; hooks/use-llm-request.tsx:831 groupOptionsByModelType('vision_rerank'); chat-llm-setting-schema.ts:16-18,51-52. Model type travels as a string name, never as a bit.
scripts/: no hit for 256/512/decision bit (grep of scripts/ empty). docker/config_go/tcm-models.staged.json:75 `fork_capabilities ["rerank","vision_rerank"]` string names, :127,139 setting keys.
forkquery/labdata/columns.go:48,343 mention vision_rerank_id columns (tenant table), not the bit.
Docs only (not code): audits E5a, d15_facts etc.

### 1d readers/writers of ModelTypeScoring at the tag (git grep v1.1.0)
- internal/entity/types.go:52-53 decl; :93 String; :129 HumanReadable; :155 FromString "scoring".
- internal/agent/component/scored_switch.go:94 resolveTypedModelRef(..., entity.ModelTypeScoring, ...).
- internal/service/model_factory.go:732 case ModelTypeScoring (ScoringID/TenantScoringID); :1128 candidate list in the Has-loop (ResolveModelType).
- internal/service/user_tenant.go:343 ("scoring_id","tenant_scoring_id",ModelTypeScoring); :385 default model table {"scoring", ModelTypeScoring}.
- internal/dao/model_migration.go:67 `modelTypeStringToBit` map has literal "scoring": 256 and "decision": 128 (LITERAL ints, separate from the entity constants; comment at :55 says it mirrors entity.ModelType's layout). Used by the migration at :751 (UPDATE tenant_model SET model_type). Lab HEAD has the same map: must check it carries vision_retrieval/decision 512 (see below).
- Web at tag: web/src/constants/knowledge.ts:117 Scoring='scoring'; constants/llm.ts:280,291 scoring<->scoring_id; components/model-tree-select.tsx:49 scoring_id:['scoring']; agent/canvas/node/scored-switch-node.tsx:97; agent/form/scored-switch-form/index.tsx:175; agent/hooks/use-add-node.ts:164-176; locales (en/ja/ko/tr/zh). All by string name "scoring"; no numeric bit in web.
- Entity fields ScoringID/TenantScoringID on user_tenant (tag user_tenant.go via membership.ScoringID): a schema column pair, not a bit.

Item to check on the merge (not done, INFERRED need): HEAD internal/dao/model_migration.go modelTypeStringToBit literals. At tag it is decision:128, scoring:256. At HEAD, if it still says decision:128 it already contradicts HEAD's 512; grep it at merge time.

### 1e free bits / iteration
- At the tag nothing uses bit 9 (512) and above; at HEAD free are 1024 and above.
- No loop to a max bit, no 0x1FF/511 mask at HEAD or tag (grep for 256/511/0x1ff/1<<8/1<<9 in entity, dao, service/model_factory, user_tenant returned only unrelated 256 batch sizes). The only enumerations are explicit candidate lists that must each get the new constant: tag model_factory.go:1119-1129 (candidate loop; HEAD equivalent model_factory.go:~975-985, ends in ModelTypeDecision), String(), HumanReadable(), ModelTypeFromString, user_tenant.go default-model table, model_factory.go switch (HEAD :649 decision case).
- SQL uses `model_type & ?` with the constant (dao/tenant_model.go:85,113), so any bit value works. Column INT 32 bits.

### Verdict 2
Take upstream's scoring as a NEW lab bit, not 256: `ModelTypeScoring = 1<<10` (1024) appended after Decision (512), keep 256=vision_rerank, 128=vision_retrieval, 512=decision. Sites to change: (1) entity/types.go const + comment at :22-27 + String/HumanReadable/FromString arms; (2) service/model_factory.go switch (ScoringID cols) and candidate list; (3) service/user_tenant.go :343 and :385 equivalents; (4) agent/component/scored_switch.go (symbolic, no change besides merge); (5) dao/model_migration.go modelTypeStringToBit "scoring": must be 1024 (literal; map is NOT symbolic), and check its decision entry; (6) dao/model_type_layout_migration.go: the layout step. It refuses rows with bits 256 or 512 as "written by lab" and renumbers upstream decision 128->512; a database with upstream scoring rows (256 from a v1.1.0 deployment) would be read as vision_rerank. Per the existing design (cell E, test P11) such a DB refuses; scoring at 1024 makes a v1.1.0-written DB with scoring rows (256) ambiguous, so the step needs an extension or a documented refusal; tests P9-P11 pin it; (7) web: no numeric bit, only add 'scoring' name wiring (already by-name at tag); (8) sidecar ModelTypeBinary and db_models help text: no scoring there, add only if sidecar must read scoring models (not needed for vision); (9) HEAD tests with 512 expectations unaffected.
Caveat: the lab's existing migration cell E precondition (bits 256/512 => refuse) means any real DB holding upstream scoring=256 is not migratable by the current step; no such DB is known (INFERRED: lab/prod run v1.0.0 layout, which has no scoring).

## PART 2 - error text (decision 6)

### Responders
- ONE central writer for the JSON body: internal/common/response.go `Respond` (tag :49-90) and `RespondError` (:40); identical in function to HEAD; v1.0.0->tag diff of that file is +17 lines (unrelated). It takes the message string verbatim; it does not redact.
- ONE central redaction helper: internal/handler/error.go `jsonInternalError(c, err)`: logs the cause, responds `common.CodeServerError.Message()` (HEAD error.go:~33-41; tag same plus a `respondFeatureDisabled` pre-check at tag error.go:32-39 that returns err.Error() with 403 for license.ErrFeatureDisabled). 085dc5e88 changed only its doc comment (+ error_response_test).
- So v1.0.0 redaction = (a) per-site generic strings ("Failed to add chunk", "Failed to download document", "failed to get documents", "Partial failure", "Failed to load document preview", "Image not found.", "document not found") plus (b) the helper jsonInternalError. There are no named sentinel types in the diff; "sentinels" in the REPORT = those fixed generic messages (INFERRED reading of the REPORT wording; I found no sentinel error vars used for redaction).
- 085dc5e88 (Wang Qi, 2026-11-12, #22212, in v1.1.0, NOT in v1.0.0) is 64 files, +403/-312: ~26 service files (internal/service/*, dataset/*, document/*, storage/*, canvas_decode, bot, agent, chat, memory, model_service, ...) that now wrap causes with %w (68 added lines with %w in internal/service), and ~25 handler files that put `err.Error()` or `": "+err.Error()` in the message instead of the generic string (chunk.go addChunkResponseMessage dropped `return "Failed to add chunk"`; document.go 9 hunks; dataset.go; agent_webhook.go; file_commit.go; ...).

### Site counts (heuristic, line-level; patterns stated)
- Pattern: `(RespondError|Respond|jsonError|c\.JSON)\(.*(err\.Error\(\)|%w|"\s*\+\s*err)` over internal/handler/*: tag 512 lines, HEAD 475 lines (includes test files; both include pre-existing legitimate 4xx cases such as validation text).
- `err.Error()` anywhere in internal/handler non-test: tag 543, HEAD 509.
- Delta attributable to the commit is the 64-file diff above, not those totals; a missed site would be a message built by a helper that then calls RespondError with a variable (e.g. `message := err.Error()` then RespondError), which the one-line regex misses.

### Pins (HEAD vs tag)
- handler/error_response_test.go: exists at tag, CHANGED: TestJSONInternalErrorRedactsRawError -> TestJSONInternalErrorRedactsOriginalError (cause now "postgres: connection refused"; still asserts redaction, weaker input). Redaction by jsonInternalError is KEPT at tag.
- handler/chunk_test.go TestChunkHandlerAddChunkHidesServerErrorDetails: GONE at tag, replaced by TestChunkHandlerAddChunkReturnsServerErrorDetails (asserts message == original error; inverted). Tag has no function of the old name.
- handler/document_test.go: pins inverted. TestGetDocumentPreview_StorageErrorGenericMessage -> TestGetDocumentPreview_ReturnsStorageError (expects "Failed to load document preview: ...connection refused ...b/k"); DownloadDocument test now expects "Failed to download document: database connection failed".
- handler/searchbot_detail_test.go: exists, renamed TestSearchbotDetailDoesNotExposeInternalErrorText -> TestSearchbotDetailRedactsInternalErrorText, still redacts and now also asserts message == CodeServerError.Message() (tightened). search.go hunk is 3 lines.
- Other redaction pins that SURVIVE at tag: agent_test NonStream/StreamRedactsInternalRunnerError, agent_webhook_test TestWebhook_DefaultModeRedactsStartError, agent_webhook_trace_test RedactsRedisFailures, chat_channel_test HidesPermissionDenial.

### Verdict 6
Central-hunk possible: NO. The central pieces (common.Respond/RespondError, handler.jsonInternalError) are unchanged in behaviour by 085dc5e88 and still redact; the reversal is spread over ~25 handler files (per-site message strings), ~26 service files (%w wrapping that reaches bodies through `err.Error()` at per-site handlers), plus 4 inverted test files (chunk_test, document_test x2 tests, plus renamed error_response_test/searchbot tests that still redact). A lab-wide "redact" policy cannot be done by one hunk at the responder without also making a policy change inside common.Respond (e.g. redact when code==CodeServerError), which would break the tag's own new pins (Failed to load document preview: ..., chunk message == original error). Options: (a) take the commit whole (reverses v1.0.0 pins, per-hunk review of 64 files), (b) skip the commit's handler hunks and keep generic strings (service %w wrapping harmless alone), (c) adopt per-site only where the lab has no secrets concern. Decision stays with the operator (decision 6).

## Addendum (verified)
HEAD internal/dao/model_migration.go:52-62 modelTypeStringToBit has NO decision/scoring/vision entries (stops at ocr 64). Tag adds "decision":128, "scoring":256 (model_migration.go:66-67 at tag). So at merge: take the tag's map but with decision:512 (lab layout) and scoring:1024 - or leave decision/scoring out if the legacy migration never produces them (tag adds them, so the tag's migration can write scoring/decision rows from legacy names; literal values MUST be lab values).
