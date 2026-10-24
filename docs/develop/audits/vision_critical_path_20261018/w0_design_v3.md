# W0 design v3.3: fork chat (Q2) and live models (Q3), under D6

Repository `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, 2026-10-19. Plan: `plan_v2.md`. Decisions:
`decisions.md` (D1-D10). v2 (`w0_design_v2.md`) ended its review cap with REWORK (`review_w0_r2.md`, 12 findings).
D6 changed the premise: production-like lookups are allowed and lab-only safeguards may go. D10 restarts the
two-round review cap for v3. §11 maps every v2 round-2 finding to its v3 change. v3 review round 1
(`review_w0_v3_r1.md`, Codex REWORK / verifier ACCEPT WITH CHANGES, 12 findings, all verified against the code by
the main agent) is folded in as v3.1; §12 maps each finding. Round 2 (`review_w0_v3_r2.md`, Codex REWORK /
verifier ACCEPT WITH CHANGES, 10 findings; main agent verified #1 at `generator.py:686-691` +
`doc_metadata_service.py:881/895` and #2 at `api_utils.py:57-60`) reached the cap. The operator chose a v3.2 with
one more review round (2026-10-19). §13 maps each round-2 finding. Round 3 (`review_w0_v3_r3.md`, Codex REWORK /
verifier ACCEPT WITH CHANGES, 5 findings; main agent verified #1 at `qdrant_conn.py:1175-1186` and
`shapes.go:763-782`) is folded in as v3.3 text, as the reviewer advised, without a further round; §14 maps it.

**Principle of v3.** The answer worker runs the fork's code the way production runs it. It reads the lab MySQL
through the fork's own ORM wherever the lab schema *is* the fork's schema (model resolution, the dialog). Go answers
by frame where the lab schema differs (conversation, knowledgebase, documents). Go keeps the route, ownership,
refusals and the only database writes. The checks that exist only in the lab (RFC :29 terminal recheck, cited-scope
check, snapshot hash, frame model catalogue, denied model lookups) are removed.

**Narrower than the D6 reading in `decisions.md`.** That reading lets the worker use `ConversationService`,
`get_field_map` and tenant lookups through the ORM. The lab schema rules that out (§0.1): those tables differ from
the fork's models, so those reads stay frame-answered or are boundaries. This narrowing comes from the database, not
from a new safeguard.

## 0. Hard facts (verified 2026-10-19 in this session)

### 0.1 Fork ORM models against the lab schema

The fork's peewee models (`vendor/api/db/db_models.py`, parsed with `ast`) were compared with
`information_schema.columns` of lab `ragflow_go` (read-only SELECT). Peewee lists every model field in its
SELECT, so one missing column fails *every* read of that model with MySQL 1054.

| Fork model → lab table | Missing in the lab | Values the same as the fork's? | v3.1 verdict (v3.2: see the list below the table) |
|---|---|---|---|
| `TenantModelProvider`, `TenantModelInstance`, `TenantModel` | none | yes: the W1 rows were copied from production with ids kept; `model_type` is the same bit field (`tenant_model` 9 = chat+vision, 272 rerank, 130 embedding) | **ORM** |
| `Dialog` | none | yes: dialog `7e44d1a3…` is byte-identical to production (W1 A2); Go writes the same upstream columns | **ORM** |
| `LLM`, `LLMFactories` | none | **no**: lab has 0 rows in both, production has 998 / 63 | ORM; data gap recorded (§0.3) |
| `TenantLangfuse` | none | lab 0 rows; production 0 rows for tenant `18ae692a…` | ORM |
| `UserTenant` | none | Go-owned | not on the worker path (Go checks ownership) |
| `Conversation` | `message`, `reference` (Go stores them in `conversation_message` / `conversation_reference`) | — | **frame** (§3.2) |
| `Knowledgebase` | `visual_graph_task_id`, `structure_task_id`, `structure_task_finish_at`; also, the fork's `parser_config` is `fork_dataset_profile.parser_config` (L18, `route/store.go:15`), not the lab column | — | **frame**, QUERY.md kb rows |
| `Document` | `run`, `artifact_enrichment_version`; fork document config lives in `fork_document_config` | — | **gateway** (as query mode) or boundary |
| `Tenant` | `vision_retrieval_id`, `tenant_vision_retrieval_id`, `vision_rerank_id`, `tenant_vision_rerank_id` | the present columns mean the same (Go writes the same upstream tenant columns), but they hold the **lab's** values: lab tenant `18ae692a…` has `llm_id` `lab-chat-stub@chat-stub@OpenAI-API-Compatible` and an empty `img2txt_id`, production has `xiaomi/mimo-v2.6-pro@openrouter@OpenRouter` for both (r2 #10). The four vision columns have no lab value | **narrowed ORM** (§2.3 step 4) |
| `TenantLLM` | `runtime_model_name`, `profile` | the present columns yes; lab has 0 rows, production 0 rows for TCM's model | **narrowed ORM**: TCM's turn reads it in `llm_id2llm_type` (§0.2) |

**v3.2: one mechanism, masked columns (r2 #1, #6).** v3.1 refused every statement that named `knowledgebase`,
`document` or `conversation`. That broke answer assembly: `kb_prompt` (`generator.py:686-691`, every turn with
prompt chunks) reads `DocumentService.get_by_ids(...)` rows as objects (`d.id`), and
`DocMetadataService.get_document_metadata_or_raise` (`doc_metadata_service.py:881`) joins `Document` with
`Knowledgebase.tenant_id`. v3.2 *narrows* every divergent model instead. A model's **masked columns** are:
- its absent columns (the table above);
- the columns whose fork value the lab keeps in another table: `knowledgebase.parser_config` →
  `fork_dataset_profile.parser_config`, `document.parser_config` → `fork_document_config.parser_config`
  (`internal/entity/fork_profile.go`; the lab columns hold Go's upstream config).

`conversation.message` / `reference` are absent, so they are masked too; Go keeps them in `conversation_message` /
`conversation_reference`. Narrowing removes the masked fields from the peewee model, so `select()` and joins name
only columns whose lab value is the fork's. Any access to a masked attribute, on the class (a query filter) or on an
instance (get or set), raises `SideEffectDenied("schema_divergent:<table>.<column>")`. What still needs the fork's
values for masked columns is answered by frame: kb rows with the fork profile's `parser_config` (QUERY.md rows;
`get_field_map` goes through `get_by_ids`). Reads of present columns (`Document` id, name, kb_id, …;
`Knowledgebase.tenant_id`; `Conversation.name`) go to the lab DB through the ORM, as production reads its own.

A stray read of a masked column is a named `BaseException`, never a 1054 or a silently wrong value that a fork
`except Exception` swallows. The swallow is real: `ConversationService.query` at `dialog_service.py:1335-1341` sits
under `except Exception: pass`, so a 1054 there would silently drop the conversation topic the follow-up planner
uses. In v3.2 that query selects only `conversation`'s present columns and returns the lab row's `name`, which Go
wrote at turn start.

### 0.2 TCM's lookups through the ORM

Traced in the vendored code (v3.1: corrected by r1 #1). TCM's path lands on ORM-clean tables plus one
narrowed-table read:

- Dialog llm type (`_resolve_dialog_model_config` → `_dialog_llm_type`, `vision_pipeline.py:5558-5561`, no try):
  `TenantLLMService.llm_id2llm_type` (`tenant_llm_service.py:636-700`) tries `_registry_types`
  (`settings.FACTORY_LLM_INFOS`), `_llm_service_types` (`LLMService.query(llm_name, fid)`) and `_tenant_types`
  (`TenantLLMService.query(llm_name, llm_factory)`). For TCM's factory `OpenAI-API-Compatible` all three find
  nothing in production (the catalogue file lists no models for it; production `llm` rows are other factories;
  production `tenant_llm` has 0 rows for the model), so the type falls back to chat. In the lab the third read
  runs on the narrowed `TenantLLM` (0 rows) and gives the same chat. `_model_config_matches_dialog_*` repeat it.
- Chat (`async_chat` entry `dialog_service.py:1169-1188`): `llm_id` set, `tenant_llm_id` `2c389cc2…` →
  `resolve_model_type` → `get_model_type_by_name` (provider → instance → tenant_model) → `get_model_config_by_id`
  (`tenant_model_service.py:611`, `TenantModelService.get_by_id`, row exists, so not the legacy `tenant_llm`
  fallback at :616-631).
- `get_models` (`dialog_service.py:521-589`): `KnowledgebaseService.get_by_ids` (frame adapter, §3.2); embedding by
  `tenant_embd_id` `2c388462…` → `get_model_config_by_id` (instance base_url `http://model-egress:18080`, key length
  0); `_resolve_dialog_model_config` (`vision_pipeline.py:5601`): the 3-part `llm_id` →
  `get_model_config_from_provider_instance` (`tenant_model_service.py:525`, provider/instance/tenant_model, key from
  `_decode_api_key_config(instance.api_key)`), plus `get_model_config_by_id(tenant_llm_id)`; rerank by
  `tenant_rerank_id` `2c38846c…` → `get_model_config_by_id`; vision rerank from `llm_setting` only (TCM: ""), so no
  lookup. TTS: `prompt_config.tts` is refused.
- Grounder (`vision_pipeline.py:5475-5525`): tier 1 `vision_grounding_id` (3-part, = the chat model) →
  `get_text_generation_model_config_by_name` (:190) → `get_model_config_from_provider_instance` with IMAGE2TEXT
  first (tenant_model 9 carries the vision bit) → `_is_vlm_capable` true from `model_type` image2text, without an
  `llm` read. Tier 3 (`get_tenant_default_model_by_type` → the narrowed `Tenant`) is reached only when tiers 1-2
  fail. The lab tenant's `img2txt_id` then resolves, or raises the fork's `LookupError`, as production's would.
- `TenantLangfuseService.filter_by_tenant` (:1204): ORM, no row.
- Production tenant `18ae692a…` (read-only SELECT): `vision_rerank_id` / `tenant_vision_rerank_id` are set to
  jina-reranker-m0, but `get_models` reads the vision reranker from `dialog.llm_setting`, not from the tenant. The
  tenant's `img2txt_id` is `xiaomi/mimo-v2.6-pro@openrouter@OpenRouter`, which has no lab provider row. It matters
  only for grounder tier 3.

r2 #1 (the denied 3-part lookup) goes away. The fork resolves its own models from the same rows production uses.

### 0.3 Data gaps on ORM-clean tables

- `llm` / `llm_factories` are empty in the lab. The reads that reach them return no row: `_is_vlm_capable` by
  `llm_name` (`vision_pipeline.py:5463-5468`), `llm_id2llm_type`. For the TCM chat model, production's rows
  (`Qwen/Qwen3-VL-235B-A22B-Instruct`, factories Astraflow / Astraflow-CN, tags `LLM,CHAT,131k`, matched by MySQL's
  case-insensitive collation) carry no IMAGE2TEXT tag, so the outcome is the same. W2a records every read of these
  tables. A TCM-path read whose outcome differs from production is fixed by copying those rows read-only from
  production, following the W1 precedent.
- `settings.FACTORY_LLM_INFOS` is set only inside `settings.init_settings()` (`common/settings.py:352-357`, from
  `conf/llm_factories.json`), which the answer loader must not call (§2.3). Without it the value stays None and
  `split_model_name_and_factory` parses TCM's id differently from production (r1 #12), so the loader sets exactly
  that one value from the admitted `/lab-assets/conf/llm_factories.json` (§2.3 step 3).

### 0.4 How the fork's ORM connects; writes on the path

- `common/settings.py:160-161` loads `DATABASE` from `RAGFLOW_CONFIG` when the module is imported.
  `db_models.py:1038` `DB = BaseDataBase().database_connection` builds the pool from `settings.DATABASE` when that
  module is imported. The worker therefore sets `settings.DATABASE` after importing `common.settings` and before the
  first import of `api.db.db_models`. The existing loaders (`canonical_bootstrap.py:403-405, 458-460`) set
  `peewee.Database.connect = execute_sql = deny`. Answer mode gets its own loader.
- Lab MySQL users: `golab@%` (Go) and `root`. No read-only user exists.
- Fork writes reachable from `async_chat` (v3.1, r1 #5, #11): **none on TCM's path.**
  `TenantLLMService.increase_usage_by_id` (`tenant_llm_service.py:397-403`, UPDATE `tenant_llm`) is called from
  `LLMBundle` (`llm_service.py:229, 235, 313, 332, 380`) only when the model config carries an `id`;
  provider-instance configs (`tenant_model_service.py:653-667`) carry none. A legacy `tenant_llm` config with an `id`
  would reach it; that UPDATE then fails under the grant (1142), and the fork catches it, logs it and returns 0
  (recorded: no usage accounting for such configs). `maybe_push_harvest` (`rag/visual_graph_harvest.py:62-101`,
  `dialog_service.py:3300-3308`) writes to Redis when a kb's `parser_config.visual_graph_harvest` is true. It feeds
  visual-graph building, so it is refused by name (§6; TCM: unset in lab and production). The conversation saves
  (`conversation_service.py:118, 154, 251, 305, 314`) are route-level and are not in the worker's copy (§3.3).
  Redis reads: `rag/nlp/query.py:31-34` uses Redis only when `REDIS_CONN.is_alive()`, and query mode already
  refuses a reachable Redis (`canonical_query.py:563-564`). The SELECT-only grant is therefore defence in depth.
  It is still kept, because a fork write through a clean model would otherwise change Go-owned rows.
- Keys: through the ORM, the chat key (instance `1f41ff0e…`, length 73) and the rerank key (`29103927…`, length 1)
  come from `tenant_model_instance.api_key`, as in production. Answer mode needs none of the
  `/run/secrets/*-api-key` files that W1 mounted. Query mode keeps using `/run/secrets/rerank-model-api-key`
  (QUERY.md). `/run/secrets/chat-model-api-key` is then read by no mode; its removal is a W1 follow-up, not part
  of v3.

### 0.5 Fork route facts (vendored `chat_api.py`)

- `_normalize_completion_messages` (:433-450): `messages` wins over `question`; question-only becomes
  `[{"role": "user", "content": question}]` (+ `files`).
- `_get_bool_request_flag` (:422-430) pops the flag and its alias (`pass_all_history`, `store_history`). A string
  is true only for `1/true/yes/on`; any other value counts by `bool()`.
- `session_completion` (:1597-1830): store false requires pass_all true. With a `chat_id`, the conversation is
  fetched or created even when store is false. pass_all true replaces `conv.message` with the request history.
  Otherwise the route appends `request_msg[-1]` and builds `msg` (skips `system` and a leading `assistant`). It
  filters empty references, sets `prior_reference` from the last stored reference when the request has none, and
  appends the slot `{"chunks": [], "doc_aggs": []}`. With an empty `dia.llm_id` it reads `TenantService.get_by_id`
  (:1682).
- Stream: `_generate_and_persist` (:1755-1791) runs in a detached task. It saves throttled partial state while
  generating (`_COMPLETION_PERSIST_INTERVAL_SECONDS` = 2.0, :187), and in `finally` always saves `conv` (also when store is
  false, and after an exception). After an exception it sends `{"code": 500, "message": str(ex), "data": {"answer":
  "**ERROR**: …", "reference": []}}`, then the end frame `{"code": 0, "message": "", "data": true}`. Every payload
  goes through `_sanitize_json_floats`. `_format_answer` adds `chat_id`.
- Non-stream (:1822-1830): the first yield of `rag_agent(...)`, saved only when store is true. An exception goes to
  `server_error_response` with no save.
- `structure_answer` (`conversation_service.py:188-234`): `ans["id"] = message_id`. It appends or extends the
  assistant message. A final yield replaces the message content only when `answer` is non-empty. It updates
  `reference[-1]` on a final yield or when the yield has chunks, doc_aggs or turn_state.

### 0.6 Go facts (inherited from `review_w0_r2.md` "Impact checked", re-confirmed where marked)

- Handler `ChatSessionHandler.ChatCompletions` (`handler/chat_session.go:160-305`, re-read): `ShouldBindJSON`
  into a map (float64). It rejects any `store_history_messages` other than literal `false` (:172). It builds
  `genConfig` (thinking `enabled` → true) and deletes the known keys from the map in place (:231-241). The
  remainder goes to the service as `kwargs`.
- `ChatSessionService.ChatCompletions` (`chat_session.go:1365`, re-read, positional signature): normalize (:1396),
  dialog and ownership (:1411-1435), then `createSessionForCompletion` (:1437, only when storing), then the
  question write and `AsyncChat`. `normalizeCompletionMessages` (:1761-1797, re-read): question beats messages
  when storing; truncates to the last message; generates the message id.
- `ChatChannelService.HandleIncomingMessage` (`chat_channel.go:279`, re-read): dialog read (:295), then
  `GetOrCreateForChannel` (:303), then `ChatCompletions` (:308).
- `updateSessionMessages` (`chat_session.go:2221-2247`, re-read): does nothing unless the last message is an
  assistant message; writes `ConversationHistoryUpdate{Message, QuestionID, Reference, AppendReference: true}`.
- Lab: no ingestion task running at W1 (112 COMPLETED / 8 FAILED / 2 STOPPED); `vision_sidecar/` is bind-mounted
  read-only and live at `/sidecar`; the api `mem_limit` is 12g; query workers 1, queue 4, timeout 600 s,
  max_rss_mib 3072, endpoints `["model-egress:18080", "jina-reranker-m0:8000"]`.

## 1. Impact checked

The v2 Go seam (route table, decision point, `Pool.Stream`, envelope loop, reload) is kept, so v2 §1 and r2's
"Impact checked" apply unchanged. Re-run in this session with `codegraph callers` for the symbols v3 changes:

| Symbol | Callers found | v3 change |
|---|---|---|
| `ChatSessionService.ChatCompletions` (`chat_session.go:1365`) | the HTTP handler, `HandleIncomingMessage`, 4+ tests in `chat_session_test.go` / `chat_fork_test.go` | gains the typed parameter `forkBody json.RawMessage` (§4.1); every call site changes |
| `ChatSessionHandler.ChatCompletions` (`handler/chat_session.go:160`) | `router.Setup` (`router.go:152`), handler test | reads the raw body once and keeps it (§4.1) |
| `ChatChannelService.HandleIncomingMessage` (`chat_channel.go:279`) | `startChannel` (`channels/bootstrap.go:252`) | fork refusal before `GetOrCreateForChannel` (§4.1) |
| `normalizeCompletionMessages` (:1761) | only `ChatCompletions` | unchanged; the fork shapes it would decide differently are refused first (§6) |
| `updateSessionMessages` (:2221) | only `ChatCompletions` | unchanged; fork turns call it with `persist` |
| `buildSessionPayload` (:1234) | `GetSession` (:301), `DeleteSessionMessage` (:655), `CreateSession` and 2 more, test | per-reference pass-through (§5.4) |
| `route.buildConfig` / `typeBits` (`route/models.go`) | the Q1 resolver only | **v2 §4.4 dropped**: Go no longer resolves answer models |
| `Registry.Recheck` (`forkquery/registry.go:281`) | Q1 route | not called on the answer path (§5.2) |
| `canonical_query` result frame (`canonical_query.py:613`) and `route.WorkerResult` (`route/frame.go:159`) | query worker → Q1 route | optional `rerank_fallback` (§7) |

Writers reached by the new guards: none on TCM's path (§0.4). The SELECT-only grant (§2.2) would fail a
legacy-config `increase_usage_by_id` and any write through the ORM. A write of a masked column fails earlier, at the
masked attribute (§2.3 step 4). Go's writers are unchanged; the chatbot refusal moves before its session `Create`
(§4.1).

v3.2 additions:
| Symbol | Callers found | v3.2 change |
|---|---|---|
| `forkquery` gateway shapes (`shapes.go`, `gateway.go:110`; `checkPoints` `shapes.go:833`) | every query/answer worker read | new shape S26, a doc-metadata retrieve (§2.5); `gateway_test.go:651`'s refusal of `/collections/ragflow_doc_meta_<tenant>/exists` stays for every other doc-meta request |
| `DocMetadataService.get_document_metadata_or_raise` (`doc_metadata_service.py:874-901`) | `get_document_metadata` ← `kb_prompt` (`generator.py:691`), `OutlineCatalog.get` (`section_evidence.py:137`) | runs unchanged: ORM join over narrowed models, then `settings.docStoreConn.get` through the gateway (S26) |
| `canonical_query.configure` (`settings.docStoreConn = Closed()`) | query mode | answer mode sets `settings.docStoreConn` to the same gateway-routed Qdrant connection the retriever uses (§2.3 step 7) |

Python symbols (CodeGraph callees, verified in r1): `async_chat` → `get_models` → `_resolve_dialog_model_config` →
`_dialog_llm_type` → `llm_id2llm_type` (the narrowed `TenantLLM`); `get_model_config_by_id` (no
`get_joined_tenants_by_user_id` for TCM: one tenant); `_resolve_grounder_model` → `get_text_generation_model_config_by_name`;
`LLMBundle` → `TenantLangfuseService.filter_by_tenant`. Peewee 3.19.0 in the lab image (`Metadata.remove_field`
at peewee.py:6392; a query runs on its FROM model's database).

## 2. Process

### 2.1 Mode

`vision_sidecar/canonical_answer.py`, mode `answer` (`canonical_bootstrap.isolate("answer")`). It is long-lived and
serves one request at a time; the parent enforces the budgets. Reuse from `canonical_query`, named one by one
(r2 #3):

| `canonical_query` piece | Answer mode |
|---|---|
| frame codec, validators, transport, `read_settings` | reused |
| `configure()` (retriever on the gateway-routed Qdrant connection, storage adapter, no KG retriever) | reused, plus `settings.docStoreConn` = that same connection instead of `Closed()` (§2.3 step 7) |
| `install_adapters`: `kb_get_by_ids` / `kb_get_by_id` (frame kb rows) | reused |
| `install_adapters`: `document_get_by_ids` (gateway `existing`, dict rows) | **not** reused: `DocumentService` runs on the narrowed ORM model (rows are objects, `d.id` works) |
| `install_adapters`: `install_model_construction`, `vision_by_name`, `DENIED_LOOKUPS`, `increase_usage_by_id` → `_deny` | **not** reused: the fork resolves chat, rerank, embedding and vision models through the ORM (§0.2), and usage accounting behaves as §0.4 says |
| `install_adapters`: `sparse_model` (frame `models["sparse"]` match) | **not** reused. Only `canonical_index.sparse_lookup`'s narrowing to the provisioned SPLADE model is kept: it is a statement of which model files the image has, not a safeguard |
| the rerank key file | not read: keys come from `tenant_model_instance.api_key` |

QUERY.md changes only by §7.

Vision RAG model resolution (r2 #3; `search.py:425-483`): `get_vision_model_config_by_name` through the ORM
resolves TCM's vision retrieval model to tenant_model `2c388462…` (type 130), as production does. A failure there
is swallowed by the fork's `except Exception` (`search.py:446-454`, "Skip Vision RAG"), so P1 pins that the vision
bundle is built (no "Skip Vision RAG" record).

### 2.2 Database access

- New lab MySQL user `golab_answer` with `GRANT SELECT ON ragflow_go.*`. Its password is a secret file
  `/home/jo/rf/config_go/secrets/answer-db-password` (0640, group 1000), mounted at
  `/run/secrets/answer-db-password` in the api only. Go keeps being the only writer, and the database enforces
  it. This is not a lab-only check: AGENTS.md makes Go the single mutation applier, and a grant is the smallest
  way to keep that true while fork code holds a live connection.
- Go sends `database: {"host", "port", "name", "user"}` in the start frame (from its own `mysql` conf and
  `fork_sidecar.answer.db_user`). The worker reads the password once, before `ready`. Mode answer admits that one
  file (`_MODE_READS`) and adds `host:port` to its connect allow list. No password travels in a frame.
- The fork's own pool settings (`max_retries` 5, `retry_delay` 1) apply. `max_connections` comes from Go's conf.

### 2.3 Loader `load_answer_modules`

The order matters (r1 #2, #3): `api.db.db_models` builds its pool from `settings.DATABASE` when it is first
imported, and `QUERY_MODULES` (e.g. `knowledgebase_service.py:22`) import it.

1. `lab_imports.activate`; import `common.settings` only.
2. Set `settings.DATABASE_TYPE` = mysql and `settings.DATABASE` from the start frame (name, host, port, user,
   password from the secret, Go's `max_connections`). Do not deny `peewee.Database.connect` or `execute_sql`.
3. Set `settings.FACTORY_LLM_INFOS` from `/lab-assets/conf/llm_factories.json` exactly as `init_settings` does
   (`settings.py:352-357`). Never call `init_settings()` and never import the `api.apps` package: its `__init__`
   (`api/apps/__init__.py:22`) calls `init_settings()`, which reloads `DATABASE` from the inert config and
   initializes the doc store, storage and Redis clients.
4. Import `api.db.db_models` and assert `DB.database`, host and user equal the frame's before anything else. Then
   the schema check: one `information_schema.columns` SELECT for `ragflow_go`, compared with every fork model.
   Each model's masked set = its absent columns ∪ the relocated columns of §0.1 (a fixed list in the loader:
   `knowledgebase.parser_config`, `document.parser_config`). For each masked column:
   `Model._meta.remove_field(name)`, then a class attribute of that name that is a **data descriptor** (`__get__`
   and `__set__`, like peewee's `FieldAccessor`, peewee.py:4696-4710) raising
   `SideEffectDenied("schema_divergent:<table>.<column>")`. That covers class access (query filters; the fork's
   `BaseModel.query` runs `hasattr(cls, name)` first, so the boundary also fires for a `None` filter), instance
   reads, constructor kwargs (`Model.__init__` setattr's them, :6655-6662) and aliased row values (r2 #7). The
   worker logs the masked set per model; W2b pins it against §0.1. A lab table missing from the database, a
   relocated-list entry that no longer matches a fork field, or a `DROPPED_TABLES` entry that names no fork model,
   fails start-up (`schema_unclassified`). `DROPPED_TABLES` (D14, 2026-10-23: `tenant_model_group`,
   `tenant_model_group_mapping`, which upstream rc2's migrate drops) are exempt: every column of their models is
   masked, present or not.
5. (v3.1's execution guard is removed: with no denied tables there is nothing for it to match. r2 #6 lapses.)
6. `QUERY_MODULES` plus `api.db.services.dialog_service`, `conversation_service`, `vision_pipeline` and
   `api.db.joint_services.tenant_model_service`, with origin checks as `load_query_modules`. The route helpers
   `pop_generation_config` / `merge_generation_config` are loaded from
   `vendor/api/apps/restful_apis/_generation_params.py` **by file path** (`importlib.util.spec_from_file_location`;
   the file imports only `copy.deepcopy`), never through the `api.apps` package.
7. Adapters, the whole list: `KnowledgebaseService.get_by_ids` / `get_by_id` over the frame's kb rows (the only
   source of the fork profile's `parser_config`). `configure()` as query mode, plus `settings.docStoreConn` = the
   gateway-routed Qdrant connection, so `DocMetadataService.get_document_metadata_or_raise`'s
   `settings.docStoreConn.get(doc_id, "ragflow_doc_meta_<tenant>", [])` reaches S26 (§2.5). Everything else on the
   path runs on the narrowed ORM or the gateway's existing shapes: `DocumentService.get_by_ids` / `get_by_id`
   (`kb_prompt`, `section_evidence.py:141`), the doc-metadata join, `ConversationService.query`,
   and `get_flatted_meta_by_kbs`'s `Knowledgebase.get_by_id` (present columns only). That function then calls
   `docStoreConn.search` on the doc-meta collection (`GET …/exists`, then a filtered scroll), served by S27
   (§2.6). It is reached through `_detect_symbol_domains` for every fork dataset without `symbol_domain`: in the
   lab music, Psychology and all 24 test fixtures (operator 2026-10-19: serve it, no refusal). W2a's inventory may add gateway shapes or frame fields, never a silent adapter.
   Open residual: `_hydrate_chunk_vectors` → `retriever.fetch_chunk_vectors` runs under `except Exception`. A
   gateway refusal is a `GatewayRefused` (`BaseException`) and is not swallowed, but a backend error degrades
   citations silently; W2a records whether the path reaches it.
8. Model endpoints: `LLMBundle` construction in answer mode checks the resolved config's `api_base` (scheme
   `https` allowed for chat and image2text configs only, `http` for every model type; host:port in the allow list)
   and raises `SideEffectDenied("model_endpoint")`, a `BaseException`. `canonical_index._model_endpoint` raises
   `BoundaryError`, an `Exception` the fork's Vision RAG and grounder handlers would swallow (r2 #4); its parse is
   reused, its exception type is not.
9. RC-21 recorder (§7).

### 2.5 Gateway shape S26: document metadata (new, W2c)

`POST /qdrant/collections/ragflow_doc_meta_<tenant>/points` (the fork's `QdrantConnection.get` → `client.retrieve`,
`qdrant_conn.py:1175-1197`) with exactly `checkRetrieve`'s envelope (`shapes.go:763-782`, S17): `ids` = one point id (the fork's
`_to_qdrant_point_id(doc_id)`, which keeps a 32-hex doc id unchanged), `with_payload: true`, `with_vector:
["dense"]` (the fork sends `[DENSE_VECTOR_NAME]` for every non-vision collection, `qdrant_conn.py:1185`; the lab
doc-meta collection has a `dense` vector of size 1) (r3 #1). Admitted when `<tenant>` is one of the delegation's tenants. Every returned point's payload must carry
`kb_id` ∈ the delegated datasets and, under a document restriction, payload `id` ∈ the delegated documents.
Doc-meta payloads carry `id`, not `doc_id` (lab sample `0285b39d…`: `id`, `kb_id`, `meta_fields`). So S26 checks
with its own field name and does not reuse `checkPoints(documents=true)`. Qdrant answers the point `id` in
hyphenated UUID form, so the scope checks compare payload `id`, never the response point id. Every other request on a doc-meta
collection stays refused (`gateway_test.go:651`). Lab `qdrant-go` holds `ragflow_doc_meta_18ae692a…` (63 points),
as production `qdrant` does, so `kb_prompt` gets the same document attributes production gets.

### 2.6 Gateway shape S27: document-metadata search (new, W2c; operator 2026-10-19)

The fork's `get_flatted_meta_by_kbs` (`doc_metadata_service.py:921-960`) pages with `offset`/`limit` 1000. Each
page calls `QdrantConnection.search` (`qdrant_conn.py:1337-`), which sends:
1. `GET /qdrant/collections/ragflow_doc_meta_<tenant>/exists` (`index_exist` → `collection_exists`, :1168-1173).
   Admitted when `<tenant>` is a delegation tenant. Today's refusal (`gateway_test.go:651`) becomes an admission
   for this one path.
2. One or more `POST /qdrant/collections/ragflow_doc_meta_<tenant>/points/scroll` (`_iter_scroll_points`,
   :759-786), with exactly: `filter` = `must: [{key: "kb_id", match: {any: [...]}}]` (from `_build_filter`,
   :530-; metadata collections get no extra dataset clause), `limit` 256 (`DEFAULT_SCROLL_BATCH_SIZE`),
   `with_payload: true`, `with_vector: false` (`need_vectors` is false for `select_fields=["*"]`), and an optional
   `offset` (the previous page's `next_page_offset`). Admitted when every `kb_id` in `any` is a delegated
   dataset. Every returned point's payload `kb_id` must be in the delegation. The document restriction is not
   applied: production returns the metadata of every document in the datasets, and the fork uses it only to
   detect symbol domains (recorded). The search slices pages in memory, so repeated scrolls per outer page are
   expected.

W2c pins both requests from the real fork client (serialized), not from this text.

### 2.4 Configuration and sizing

`fork_sidecar.answer.{workers, queue, startup_budget, timeout, max_rss_mib, endpoints, db_user}`;
`cmd/fork_answer.go` goes on `build.sh`'s list (L30). Workers 1, queue 2. `timeout` and `max_rss_mib` come from
W2a's measurements. Allow list = gateway + `answer.endpoints` (lab: `model-egress:18080`, `jina-reranker-m0:8000`,
`openrouter.ai:443`) + the database. A second worker or a `mem_limit` raise is a recorded topology change (the
existing caps total about 5.4 GiB of 12).

## 3. Frames `fork-answer.v1` (future `vision_sidecar/ANSWER.md`)

Framing as QUERY.md. Request ≤ 16 MiB, event ≤ 16 MiB, terminal ≤ 64 MiB. On the fork path, Go decodes every JSON
number it receives and every body it forwards with number preservation (`json.Decoder.UseNumber` /
`json.RawMessage`).

### 3.1 start / ready

As QUERY.md with protocol `fork-answer.v1`, plus `database` (§2.2) and `settings.qdrant` (QUERY.md). `ready` follows
a successful pool connect and schema check.

### 3.2 answer (parent → worker)

```json
{"type": "answer", "request_id": "a-1", "token": "<gateway token>",
 "chat_id": "…", "session_id": "…", "message_id": "<id of the stored question>",
 "tenant_ids": ["…"], "kbs": [<QUERY.md kb rows>], "documents": ["…"] | null,
 "conversation": {"id": "…", "dialog_id": "…", "name": "…", "user_id": "…",
                  "message": [...], "reference": [...]},
 "request": <the client's body, bytes as received>}
```

- `conversation` is the stored session after Go's turn-start writes, so `message` already ends with the question
  Go stored. It is never null in v3: store false is refused (§6). The worker does not append the question again.
- `request` is the raw body (§4.1), never Go's kwargs. The worker applies the route's pops and flags in the fork's
  order. Keys Go refuses (§6) never reach it.
- `session_id` is the stored session's id, also for a session Go has just created (r2 #12).
- There is no dialog row and no model catalogue in the frame. The worker reads `DialogService.get_by_id(chat_id)`
  through the ORM, as the route does (:1631).

### 3.3 What the worker runs (reviewed copy of `session_completion`, recorded as a vendored lab change)

Lines run, in the fork's order: `_get_bool_request_flag` for pass_all and store (values already constrained by §6),
`message_id`, pops of `chat_id`, `session_id` / `conversation_id`, `llm_id` (absent: §6), `pop_generation_config`,
`DialogService.get_by_id`, the history branch for "store, not pass_all" (:1648-1657) on the frame conversation,
`req.pop("messages" / "question")`, the reference filter, `prior_reference` and the slot (:1664-1671),
the empty-`llm_id` default (`TenantService.get_by_id` on the narrowed `Tenant`, :1680-1684; v3.1 serves it instead
of refusing it; in the lab it resolves to the lab tenant's own default, the chat stub, which is the fork's
behaviour on the lab's tenant row; r2 #10), `merge_generation_config` (:1686), `legacy`, `stream`, `_format_answer`, `_iter_sse_payloads` (stream, legacy and
non-legacy) or the first yield of `rag_agent` (non-stream), `_sanitize_json_floats`.

Lines skipped, because Go has already done them: `_normalize_completion_messages` (Go normalizes and §6 refuses the
shapes where Go and the fork differ), `_ensure_owned_chat`, `ConversationService.get_by_id` and the dialog-match
check, `_create_session_for_completion`, the pass_all branch, `get_api_key` (override refused),
`_generate_and_persist` and its saves, the SSE response, and
the keepalive relay. Go owns the persistence (§5.3) and the transport (§5.1).

### 3.4 event / final / error

- `event` `{"type": "event", "request_id", "seq", "data": <the route's payload "data" for this yield>}`: exactly what
  the route would put inside `{"code": 0, "message": "", "data": …}`, after `_sanitize_json_floats`. `seq` starts
  at 1 and goes up by 1; a gap or a foreign `request_id` is a protocol error.
- `final` `{"type": "final", "request_id", "seq", "data": <non-stream: the answer; stream: null>, "persist":
  {"message": <shadow conv.message[-1]>, "reference": <shadow conv.reference[-1]>} | null, "rerank_fallback": [...]}`.
  `persist` is null when no assistant message exists (no structured yield).
- `error` (exception in the route copy or `async_chat`): `{"type": "error", "request_id", "seq", "data": <stream
  mode: the stream error payload {"code": 500, "message": str, "data": {"answer": "**ERROR**: <str>", "reference":
  []}}; non-stream or setup phase: the body of server_error_response(e)>, "http_status": <non-stream or setup
  phase: its status; stream generate phase: null>,
  "phase": "setup" | "generate", "persist": … | null, "rerank_fallback": [...]}`.
  - `phase` "setup" (r2 #5): the exception came before the first `async_chat` / `rag_agent` iteration, inside the
    route's outer `try` (`chat_api.py:1619-1700`: `DialogService.get_by_id`, the empty-`llm_id` `LookupError`
    :1683, `merge_generation_config`). The fork answers `server_error_response` JSON in **both** modes (:1829-1830),
    with no SSE events, no end frame and no save. `data` is that body, `http_status` its status in both modes
    (r3 #3; 200 for every setup error reachable today, 401 only for a synthetic case), and `persist` is null.
  - `phase` "generate": stream mode gets the stream error payload and the shadow state its `finally` would save;
    non-stream mode gets the `server_error_response` body and a null `persist`.
  - Body and status (r2 #2): a reviewed copy (cited, recorded as a vendored lab change) of `server_error_response`'s
    branch choice (`api_utils.py:136-156`): 401 / "unauthorized" → `{code: 401, message: "Unauthorized"}`, HTTP
    401 (the only explicit `status_code`); `index_not_found_exception` → code 100; `not_found` → code 102; default
    → code 100, `repr(e)`. All but 401 are HTTP 200: `_safe_jsonify` is plain `jsonify` (:57-60), and the
    RetCode→HTTP map belongs to `build_error_result` only. `http_status` is therefore 401 or 200. The functions
    themselves can't be called: they build a quart response and need an app context. Production source HEAD
    `90ca91295` narrows the 401 check but is not deployed (`ragflow_test` matches the vendored copy). The copy follows
    the vendored, deployed code, and the register records the pending change. `persist` is the shadow state the stream `finally` would save;
  the worker sends it null in non-stream mode, where the fork saves nothing.
- `refused` / `boundary` / `fatal` as QUERY.md: nothing to persist.

## 4. Go seam

### 4.1 Decision point and raw body

- The handler reads the body once (`c.GetRawData`) and decodes the existing map from those bytes (same float64
  semantics as `ShouldBindJSON`). It passes the bytes as a new typed parameter `forkBody json.RawMessage` of
  `ChatSessionService.ChatCompletions`. Only `ChatSessionHandler.ChatCompletions` (both routes, incl. the W6 f3
  `/chats/:chat_id/completions` alias) passes non-nil. Channels and tests pass nil. The predicate's `served` is
  `forkBody != nil`, never a kwargs key (r2 #8, #11 of r1).
- `forkChatRoute(chat, served)` on `AnyForkProfile`, as v2: no fork dataset → upstream path, unchanged; fork
  datasets with `served` false → `dao.ErrForkChat`; a mixed set with `served` true → `fork_profile`; all fork with
  `served` true → the answer path.
- Placement, each before the caller's first write: in `ChatCompletions` after the dialog read and session ownership
  checks and before `createSessionForCompletion`; in `ChatbotCompletion` right after its dialog load and
  authorisation, before the `api4ConversationDAO.Create` of a new session (about :360) and so before its question
  write (:442) (r1 #8); in `HandleIncomingMessage` after the dialog read (:295) and before `GetOrCreateForChannel`
  (:303) (r2 #6).
- Message validation on the fork path (r1 #9): before any write, every item of the raw body's `messages` must be an
  object with `role` and `content` (the fork's check, `chat_api.py:452-462`). Otherwise Go answers the fork's
  argument error, with its text. Go's `normalizeCompletionMessages` checks only the last item's role and truncates the
  rest away, so an invalid earlier item would otherwise pass. Recorded deviation (r2 #8): the handler's typed bind
  (:178-187) and `normalizeCompletionMessages` (:1402-1410) run first. Where they reject an input (a scalar item,
  a missing `role` on the last item), the client gets Go's text, not the fork's. Nothing is written either way.
  `OpenAIChatCompletions` keeps the guard in `AsyncChat` (it writes nothing first). `AsyncChat`'s guard stays as a
  backstop.

### 4.2 Route table

As v2 §4.2: served on `POST /api/v1/chat/completions` and `POST /api/v1/chats/:chat_id/completions` (stream, legacy
stream, non-stream); `fork_profile_chat` before any write on chat channels, the OpenAI-compatible route and
chatbots; agents and agent bots keep `ErrForkRetrieval`.

### 4.3 Turn start, in order

1. Existing normalization, dialog read, ownership and session checks.
2. Predicate (§4.1); refusals (§6) on the raw body and Go's dialog and kb rows.
3. Kb rows (as the Q1 route reads them, `route/store.go`), `tenant_ids`, the document scope
   (`messages[-1].doc_ids` from the raw body if present, else request `doc_ids` split on commas, else null), and
   `Vision` / `VisualGraph` as the Q1 route derives them.
4. `Register` the delegation with deadline `D` = now + `answer.timeout` + margin (r2 #10; the pool's per-request
   deadline already includes queue wait).
5. Existing writes (session row if new, the question), then `Pool.Stream` with a context ending at `D` - margin.

### 4.4 Pool streaming (additive, as v2 §4.5)

`Pool.Stream(ctx, request, onEvent)` / `process.stream`: `Call`'s admission, lease, watchdog (ctx end →
`ErrDeadline` and kill; RSS every interval) and frame-head checks. It reads until `final`, `error`, `refused`,
`boundary` or `fatal`, then runs `Call`'s RSS check after the terminal frame. An `onEvent` error kills the worker.
`Call`, `call` and `exchange` are unchanged.

## 5. Stream loop, persistence, reload

### 5.1 Events (as v2 §5.1)

A fork-only loop in `ChatCompletions` forwards each event's `data` inside `{"code": 0, "message": "", "data": …}`
(number-preserving encode), then on `final` the end frame `{"code": 0, "message": "", "data": true}`. On `error` it
sends the frame's stream error payload and then the end frame, as the fork does. A "setup"-phase error in stream
mode is the fork's plain JSON body. The handler has already sent SSE headers by then, so Go writes that body as one
`data:` frame and closes the stream without an end frame (recorded deviation: headers only). Non-stream returns
the `final.data` in the route's JSON envelope, or on `error` the frame's `data` with its `http_status`. On `refused` / `boundary`, Go sends the named error (QUERY.md mapping)
and no end-of-answer data. The loop does not use `AsyncChatResult`, `structureAnswer` or the upstream envelope code.

### 5.2 No terminal recheck (D6)

Go does not recheck revocation, membership, cited scope or a snapshot before the final event, and keeps no
snapshot hash. Production has none of these. Reads during the turn stay delegated: the gateway checks the token
and its expiry and keeps each read inside the datasets and documents captured at `Register` (Q1, unchanged). It
does not read membership live (`registry.go:229-243`, `shapes.go:833`). r2 #2 and #3 lapse with the check. The RFC
amendment is §8. Plan acceptance A9 changes with it: a membership revoked mid-turn takes effect on the next turn;
the turn in flight finishes (r1 #7).

### 5.3 Persistence by mode and path (r2 #7)

| Mode | Path | Fork | Lab (v3) |
|---|---|---|---|
| stream | success | throttled partial saves + final save in `finally` | one `updateSessionMessages` with `persist` after `final` (deviation: no partial saves while generating) |
| stream | exception after a structured yield | `finally` saves the shadow conv | `error.persist` written as on success, then the error payload and the end frame |
| stream | exception before any yield | `finally` saves: message unchanged (ends with the question), reference slot `{"chunks": [], "doc_aggs": []}` appended | no write: `persist` is null, so `updateSessionMessages` would do nothing. Recorded deviation: the lab's next `prior_reference` is the previous real reference, the fork's is the empty slot |
| stream | client gone | detached task finishes and saves | worker killed, no assistant write (recorded deviation, as v2; detached generation parked) |
| non-stream | success | first yield saved (store true) | `persist` written |
| non-stream | exception | no save | no write; Go answers the fork's `server_error_response` body and status |
| either | exception in route setup (phase "setup") | `server_error_response` JSON, no SSE, no save | no write; the fork's body (stream: one `data:` frame, no end frame, recorded) |
| either | deadline, worker crash, `refused`, `boundary` | — | no assistant or reference write |

The session row and the question written at turn start stay in every case. Recorded deviation (r3 #5): on a
non-stream exception and on a setup-phase error the fork never saves the appended question (it lives only in
memory), while the lab keeps the question Go wrote at turn start; turn N+1 then carries `[…, Q1, Q2]` in the lab
where the fork has `[…, Q2]`.

### 5.4 Reload (r2 #11)

`buildSessionPayload` decodes the stored reference list per reference in two steps:
1. Decode the reference as `json.RawMessage` and inspect it with a `UseNumber` decode. A reference with at least one
   chunk where every chunk carries `vision_scope` passes through as those bytes, unchanged.
2. Every other reference is decoded with today's plain decode and keeps today's path, which only rebuilds `chunks`.
   A zero-chunk reference gets `chunks: []`, which equals the fork's `get_session` → `chunks_format` → `[]`.

A session can mix both kinds (after the dialog's `kb_ids` change); the rule is per reference. Upstream chats keep
their bytes.

### 5.5 Turn N + 1

Go sends the stored row as `conversation`; the worker derives `msg` and `prior_reference` with the fork's code.

## 6. Refusals (before any write, by name)

v2 §6 is kept, with these changes:

| Code | Trigger | Why |
|---|---|---|
| `question_and_messages` | the raw body has a non-null `messages` and a non-empty `question` / `query` | Go stores `question`, the fork answers from `messages` (r2 #4) |
| `no_store_history` | the fork's flag rule (§0.5, names `store_history_messages`, `store_history`) yields false | the fork still fetches, creates and (stream) saves the conversation; Go writes nothing (r2 #9). Neither UI sends it (rf-chat: `question`, `session_id`, `stream: false`) |
| `pass_all_history` | the fork's flag rule (`pass_all_history_messages`, `pass_all_history`) yields true | the fork replaces the stored history; Go appends one message (r2 #5) |
| `vision_rerank` | `llm_setting.vision_rerank_id` or `tenant_vision_rerank_id` non-empty (unchanged) | needs `LLMType.VISION_RERANK` resolution and a model endpoint not yet proven in the lab |
| `visual_graph_harvest` | a dataset's fork `parser_config.visual_graph_harvest` truthy | the turn would push a Redis harvest that feeds visual-graph building (D6 standing rule; r1 #11) |
| `invalid_messages` | an item of `messages` is not an object or lacks `role` / `content` | the fork's argument error, before any write (§4.1; r1 #9) |

Kept as v2: `fork_profile`, `use_kg`, `sql_retrieval`, `web_search`, `reasoning`, `keyword`, `cross_languages`,
`toc_enhance`, `meta_data_filter_auto` / `_manual`, `reference_metadata`, `tts`, `chat_model_override`,
`tag_kb_ids`, `attachments`. The raw body travels unchanged, so the worker applies `quote`, prompt parameters,
generation keys and their `*_enabled` flags, `legacy`, `doc_ids` and an explicit `prior_reference` as the fork
does. TCM triggers none of the refusals.

Pre-existing and unchanged: the handler rejects `store_history_messages: true` with 400 for every chat (:172).

## 7. RC-21: rerank fallback made visible (D8)

- Worker, query and answer modes: a `logging.Handler` on the root logger records the fork's own WARNING from
  `_rerank_candidates_post_fusion` (vendored `search.py:2143` multimodal, `:2183` cross-encoder). It matches
  `record.pathname` = the vendored file, `record.funcName`, and `record.msg` equal to one of the two fallback
  templates (`"Post-fusion multimodal rerank failed (%s); falling back to RRF order. …"` → `multimodal`,
  `"Post-fusion cross-encoder rerank failed (%s); falling back to RRF order."` → `cross_encoder`). The same
  function's other WARNINGs (`:2102` image refusal, `:2124` nothing to score) do not match (r1 #6). The error is
  `str(record.args[0])`. The signal is the fork's own log record; nothing is re-derived. Each match becomes
  `{"kind": …, "error": …}` in the terminal frame's `rerank_fallback` (query `result`, answer `final` / `error`).
  The recorder is reset at the start of every request. A root-logger handler receives the record although query
  mode sends fd 1/2 to `/dev/null` (`canonical_query.py:701`). QUERY.md gains the optional field.
- Go: a non-empty `rerank_fallback` is logged at WARNING with the session or request id. It marks the response with
  the envelope key `"rerank_fallback": true` on the `/retrieval` JSON and on the chat's final event / non-stream
  envelope. It is never stored in the reference.
- Pin: stop `answer-rerank-egress` (the W1 fault), run one reranked TCM retrieval and one chat turn, and see the
  WARNING plus the marker; restart and re-run the probes. Mutant: drop the handler → no marker.
- Register RC-21 gets the lab fix and keeps the production fix text (log where operators see it, same marker).

## 8. Invariant and RFC text (drafts)

### RFC `rfc_go_vision_seam.md` :29 amendment (lands with W2d)

> Amendment (operator D6, 2026-10-19): for fork chats Go does not recheck revocation, membership, cited chunk scope
> or snapshot identity before accepting the terminal event, and the delegation carries no model or settings
> snapshot; production has neither. Reads during the turn stay inside the datasets and documents delegated at turn
> start; a revoked membership takes effect on the next turn. The answer worker resolves models and reads the dialog
> through the fork's ORM with a SELECT-only grant; Go stays the only writer.

### L35: fork chats run in the lab's answer workers (lands with W2d)

> When `fork_sidecar.answer.workers > 0`, session chats over fork-profile datasets (`/chat/completions` and
> `/chats/:chat_id/completions`, selected by the handler's typed raw-body parameter) run the fork's route steps and
> `async_chat` in long-lived answer workers (`vision_sidecar/canonical_answer.py`, contract
> `vision_sidecar/ANSWER.md`, children of the api). The worker reads the lab MySQL through the fork's ORM as
> `golab_answer` (SELECT only). Every fork model is narrowed to the lab columns whose value is the fork's. A column the
> lab lacks, or keeps elsewhere (`parser_config` of datasets and documents), is masked, and touching it raises a
> named boundary. The fork profile's dataset rows come by frame and document metadata through the gateway. Go decides the route before any write, refuses unserved
> shapes and features by name, registers a delegation and is the only writer: the session row and the question at
> turn start as today, and one assistant/reference write per turn holding the worker's `persist` unchanged, by the
> mode table of the design. Session reload passes fork references through per reference with number-preserving
> decoding. Chat channels (before `GetOrCreateForChannel`), chatbots (before their session and question writes) and the OpenAI
> route keep `fork_profile_chat`; agents keep `ErrForkRetrieval`. A disconnect, deadline or worker failure writes
> no assistant message (recorded deviation from the fork's detached save). Keep `cmd/fork_answer.go` on `build.sh`'s
> list.

### L30 sentence (lands with W2d)

As v1 §8, plus: "`/chatbots/:dialog_id/completions` refuses before it creates a session or writes the question;
chat channels refuse before creating a channel session."

### L14

The database endpoint `mysql-go:3306` joins the answer worker's allow list. It is lab-internal (`ragflow-go-stack`
network), so this is not a new egress class. The L14 text names it.

## 9. Shape table (input × path; each pin must fail on its named mutant first)

| # | Input | Path | Expected | Mutant |
|---|---|---|---|---|
| S1 | stream, non-legacy | handler → fork loop | event `data` forwarded; one write = `persist` | forward via `AsyncChatResult` |
| S2 | stream, legacy | same | the route's legacy data objects; `persist` | use the non-legacy final |
| S3 | non-stream, `empty_response` path (non-final then final yield) | same | first yield answered and persisted | take the last yield |
| S4 | final answer empty after deltas with `<think>` | same | `persist.message` = shadow state | store the visible answer |
| S5 | reference with fork fields and an int > 2^53 | write → GetSession → turn 2 frame | equal under `UseNumber` at all three points | plain decode in each reader (3 mutants) |
| S6 | stream, exception after a structured yield | error path | `persist` written, then the 500 payload, then the end frame | drop `persist` |
| S7 | stream, exception before any yield | error path | no write, 500 payload, end frame | write a question-only `persist` |
| S8 | non-stream, exception: generic / 401-like / `index_not_found` / `not_found` | error path | no write; per branch 100/HTTP 200, 401/401, 100/200, 102/200 | stream-shaped 500 for both modes; `RET_CODE_TO_HTTP_STATUS` mapping |
| S8b | stream, empty `llm_id`, tenant without a chat default (setup-phase `LookupError`); a synthetic unauthorized-like setup exception in both modes | error path | `server_error_response` body as one `data:` frame (stream) / JSON (non-stream), no end frame, no write; `http_status` 200 / 401 in both modes | stream error payload + end frame; `http_status` null in stream mode |
| S9 | queued + answer near timeout | deadline | gateway reads accepted until ctx end | register deadline = timeout |
| S10 | client ctx ends mid-stream | pool | worker killed, no assistant write | write on ctx end |
| S11 | mixed fork + non-fork, served | predicate | `fork_profile`, no session or question write | predicate after the question write |
| S12 | channel first message, chatbot without session_id, OpenAI with fork datasets | predicate false | `fork_profile_chat`; no channel session, no `api4_conversation` row, no question (×3) | channel predicate after `GetOrCreateForChannel`; chatbot guard after the session `Create` |
| S13 | client body carries a key named like the option | handler | ignored (`served` comes only from the typed parameter) | read the option from kwargs |
| S14 | raw body with `thinking: "enabled"`, `temperature`, a prompt parameter holding 2^53+1 | handler → frame | worker sees the client's bytes (`"enabled"`, the exact int) | send kwargs instead of the raw body |
| S15 | `question` + `messages` | §6 | `question_and_messages`, no write | refusal dropped |
| S16 | `store_history: "no"` / `store_history_messages: false` / `pass_all_history: 1` / `pass_all_history_messages: "on"` | §6 (fork flag rule incl. aliases) | `no_store_history` / `pass_all_history`, no write | ignore aliases; plain bool parse |
| S17 | each other §6 row, incl. request-over-config metadata and reasoning "0" | turn start | named refusal, no write | one mutant per row |
| S18 | quote false; prompt parameter given / missing; generation keys with `*_enabled` false | worker route copy | fork behaviour | drop each forwarding |
| S19 | doc_ids absent / string / message-level | scope + worker | the fork's scope; no null key sent | send `doc_ids: null` |
| S20 | new session (no session_id in the request) | frame + narrowed ORM | `session_id` = Go's new id; `ConversationService.query` finds the row Go wrote at turn start | session_id from the request |
| S21 | zero-chunk, doc_aggs-only, turn_state-only, upstream and mixed fork/upstream references on reload | §5.4 | per reference as specified | pass all through; classify per session |
| S22 | upstream chat on the session route | unchanged | today's bytes | — (existing tests) |
| S23 | `Pool.Stream`: seq gap, foreign id, oversize event, RSS over cap after final | `process.stream` | protocol error / `ErrMemory` | omit the post-final RSS check |
| S24 | query / admit / validate pools | `Call` | unchanged | — (existing tests) |
| S25 | rerank forwarder stopped | §7, both modes | WARNING + `rerank_fallback: true`; not stored | drop the log handler |
| S26 | image refusal (:2102) then successful text scoring; a fallback request, then a healthy request in the same worker | §7 recorder | no marker; no stale marker on the second request | match funcName only; keep recorder state across requests |
| S27 | chatbot without session_id on fork datasets | §4.1 | `fork_profile_chat`, no `api4_conversation` row | guard after the session `Create` |
| S28 | `messages` item without `content`; an invalid earlier item with a valid last item; a scalar item; a last item without `role` | §4.1 / §6 | the first two: `invalid_messages` with the fork's text; the last two: Go's normalizer text (recorded deviation); no write in all four | last-item role check only |
| S30 | a ranked TCM turn on the chat stub (non-empty prompt chunks) | answer assembly | `kb_prompt` builds the evidence with document attributes from S26; answer + `persist`; no boundary | query-mode dict document rows; `docStoreConn = Closed()` |
| S31 | a section/group-selected turn (`OutlineCatalog.get`) | answer assembly | outline and document name read via the narrowed ORM and S26 | refuse the `document` table |
| S32 | S26: the serialized request of the real fork client (`QdrantConnection.get` on the doc-meta collection); a point whose payload `kb_id` is outside the delegation; a document-restricted delegation with a point `id` outside it; the same delegation with payload `kb_id` and `id` inside it and no `doc_id`; a doc-meta `/exists` or scroll | gateway | admitted; refused; refused; admitted; refused | "no vectors" envelope; check `doc_id` instead of `id` (refuses the positive control); admit any doc-meta request |
| S33 | a chat over a fork dataset without `symbol_domain` (music) | S27 + `_detect_symbol_domains` | domain metas read as production; answer completes | refuse doc-meta `/exists` (the `GatewayRefused` escapes `index_exist`'s `except Exception`) |
| S35 | S27: the serialized requests of the real fork client; a scroll whose `any` names an undelegated kb; a returned point with an undelegated `kb_id`; a scroll with vectors; `/exists` for another tenant | gateway | admitted; refused; refused; refused; refused | admit any filter; check only the request, not the response |
| S34 | non-stream exception, then turn 2 | §5.3 | stored history keeps Q1 (recorded deviation) | — (records the deviation) |
| S29 | dataset with `visual_graph_harvest` true | §6 | `visual_graph_harvest`, no write | refusal dropped |
| P1 | TCM dialog: 3-part `llm_id` + `tenant_llm_id`, rerank by tenant id, grounder tier 1, vision retrieval model by name, through the real `llm_id2llm_type` chain with the lab catalogue, empty `llm` and the narrowed `TenantLLM` | worker ORM (lab DB fixture copy) | a resolver-call recorder shows `_registry_types`, `_llm_service_types` and `_tenant_types` each called once and returning nothing, then type chat; the same configs as production; the vision bundle is built (no "Skip Vision RAG"); no boundary | `llm_id2llm_type` returning chat without the chain (the recorder sees no calls); `vision_by_name` reused (Vision RAG skipped) |
| P2 | masked column: instance read and write, constructor kwarg, aliased row value, class filter (`TenantLLMService.query(profile=…)`, also `profile=None`) on `Tenant.vision_rerank_id`, `TenantLLM.profile`, `Knowledgebase.parser_config`, `Document.parser_config`, `Conversation.message` | narrowing | `schema_divergent:<table>.<column>`, a `BaseException`, in every case | `__get__`-only attribute (the constructor kwarg and aliased value land in `__dict__` and a later read returns them); no relocated-column mask (Go's `parser_config` returned silently) |
| P3 | `ConversationService.query(id, dialog_id)` inside `async_chat`'s `except Exception` | narrowed ORM | topic = the lab row's `name`; no 1054 | no mask on `conversation.message` (1054, swallowed; topic "") |
| P4 | a write through the ORM (`DialogService.update_by_id`) | SELECT-only grant | MySQL 1142; no row changed | connect as `golab` |
| P5 | an allowed host with a wrong scheme (`ftp://model-egress:18080`); `https` on an embedding config at an allowed host; a vision retrieval endpoint outside the allow list | `LLMBundle` endpoint check | `SideEffectDenied("model_endpoint")` in all three, never swallowed by "Skip Vision RAG" | accept any scheme; https for every type; raise `BoundaryError` (swallowed) |
| P6 | yield sequences per mode | route copy + `structure_answer` | `event.data`, `persist` as the fork route | lab-runtime test, the fork route run side by side on stub models |
| P7 | worker start with a lab table lacking a column the fork model has; a relocated-list entry that matches no fork field | schema check | the column is masked; the stale entry fails start-up `schema_unclassified` | skip the check; ignore stale relocated entries |
| P8 | loader order | start-up | `DB.database` / host / user equal the frame's; `api.apps` never imported; `settings.DATABASE` unchanged after the helper load | import `QUERY_MODULES` before setting `DATABASE`; `importlib.import_module("api.apps.restful_apis._generation_params")` |
| P9 | `FACTORY_LLM_INFOS` without `init_settings` | start-up | `split_model_name_and_factory` splits TCM's id as production does | leave it None |

## 10. Left to W2a (paid calls, read inventory)

- Every SQL statement the worker runs (a recording `execute_sql` wrapper, not a denial) and every boundary, over
  about 10 recorded TCM questions; the reads of `llm` / `llm_factories` and their outcomes against production
  (§0.3); any divergent read the adapters miss.
- Answer-worker RSS and turn time; production TCM turn latency from production logs (read-only).
- The stored question against the fork's `deepcopy(request_msg[-1])`, field by field.
- Paid calls per turn: see `w2a_design.md` (production baseline 27-29 per first turn: up to 25 grounding calls,
  6 in parallel, + Stage-2 answer + faithfulness + 0-1 answer-shape; one unexplained 6-12k-token call per turn on
  2026-10-05 that W2a's per-call stack recorder names, first on the chat stub at no cost). No graph building (D6).

## 11. Round-2 findings → v3

| # | v3 |
|---|---|
| 1 | ORM model resolution on clean tables (§0.1-0.2, §2.3); P1, P2 |
| 2 | lapses: no terminal cited-scope check (§5.2, D6); RFC amendment §8 |
| 3 | lapses with #2; the gateway's per-read checks stay |
| 4 | `question_and_messages` refusal (§6); S15 |
| 5 | `pass_all_history` refusal by the fork's flag rule (§6); S16 |
| 6 | channel predicate before `GetOrCreateForChannel` (§4.1); S12 |
| 7 | persistence by mode and path (§5.3); S6-S8 |
| 8 | raw body as the typed parameter (§4.1); S13, S14 |
| 9 | `no_store_history` refusal; the conversation is never null (§3.2, §6); S16 |
| 10 | `D` = now + timeout + margin (§4.3); S9 |
| 11 | per-reference two-step reload rule (§5.4); S21 |
| 12 | skipped route lines and the session_id source (§3.2-3.3); S20 |

Dropped from v2, because v3's premise removes their reason: the frame model catalogue and `vlm_capable` (§3.2 v2),
the `buildConfig` endpoint policy and `typeBits` image2text (§4.4 v2; Go resolves no answer model; the worker
checks endpoints, P5), the snapshot hash, terminal check and cited ids (§5.2 v2), and the answer mode's secret-key
reads (§0.4).

## 12. v3 review round-1 findings → v3.1

| # | v3.1 |
|---|---|
| 1 | `TenantLLM` (and `Tenant`) are column-only divergent and narrowed, so TCM's `llm_id2llm_type` read runs and answers chat as in production (§0.1, §0.2, §2.3 step 4); P1 through the real chain; `default_chat_model` refusal dropped (the route step is served) |
| 2 | `_generation_params.py` loaded by file path; `api.apps` never imported; `init_settings()` never called (§2.3 steps 3, 6); P8 |
| 3 | loader order: `common.settings` → `DATABASE` → `FACTORY_LLM_INFOS` → `db_models` with an identity assert → everything else (§2.3); P8 |
| 4 | v3.1: execution guard on `DB.execute_sql` (superseded in v3.2 by masking, §13 #1, #6) |
| 5 | no fork writer on TCM's path; grant = defence in depth; legacy `id` configs recorded (§0.4, §1); P4 now writes through a clean model |
| 6 | RC-21 matches the two fallback templates; error from `record.args[0]`; recorder reset per request (§7); S26 |
| 7 | revocation takes effect on the next turn (§5.2, RFC amendment, A9) |
| 8 | chatbot predicate before the session `Create` (§4.1, L30, L35); S12, S27 |
| 9 | the fork's per-item `messages` check before writes; `invalid_messages` (§4.1, §6); S28 |
| 10 | non-stream error body and status from a reviewed copy of `server_error_response` + `_safe_jsonify` mapping (§3.4, §5.1, §5.3); S8 |
| 11 | `maybe_push_harvest` listed; `visual_graph_harvest` refused by name (§0.4, §6); S29 |
| 12 | `FACTORY_LLM_INFOS` set from the catalogue file by the loader (§0.3, §2.3 step 3); P9 |

## 13. v3.1 review round-2 findings → v3.2

| # | v3.2 |
|---|---|
| 1 | every divergent model narrowed with masked columns (absent ∪ relocated `parser_config`); `DocumentService` and the doc-metadata join run on the ORM; `settings.docStoreConn` → gateway; new gateway shape S26 for doc metadata (§0.1, §2.3 steps 4, 7, §2.5); S30-S33 |
| 2 | non-stream status: HTTP 200 for every branch but 401 (§3.4); S8 per branch |
| 3 | reuse from `canonical_query` named piece by piece; no frame vision/sparse lookups; Vision RAG resolved through the ORM (§2.1); P1 |
| 4 | endpoint check raises `SideEffectDenied("model_endpoint")` (§2.3 step 8); P5 |
| 5 | error `phase` "setup" vs "generate"; setup errors answer `server_error_response` JSON in both modes (§3.4, §5.1, §5.3); S8b |
| 6 | lapses: the execution guard is gone with the denied tables (§2.3 step 5) |
| 7 | masked attributes are data descriptors (get and set) (§2.3 step 4); P2 |
| 8 | Go's bind/normalizer texts first for the inputs they reject: recorded deviation (§4.1); S28 |
| 9 | P1 resolver-call recorder; P2 real mutant outcomes; P5 fixtures with an allowed host and wrong scheme, https per type |
| 10 | §0.1 states the lab tenant's own values; the empty-`llm_id` default stays served and resolves to the lab tenant's default (§3.3) |

Residuals (W2a records them): `_hydrate_chunk_vectors` backend errors degrade citations under `except Exception`
(§2.3 step 7); the production 401 narrowing in HEAD `90ca91295` is undeployed (register).

## 14. v3.2 review round-3 findings → v3.3

| # | v3.3 |
|---|---|
| 1 | S26 uses `checkRetrieve`'s envelope incl. `with_vector: ["dense"]`; scope on payload `id`, not the hyphenated response id (§2.5); S32 real-client request |
| 2 | operator 2026-10-19 chose to serve it: gateway shape S27 (doc-meta exists + kb-filtered scroll, §2.6), no refusal; S33, S35 |
| 3 | `http_status` set for setup-phase errors in both modes (§3.4); S8b synthetic 401 cell |
| 4 | S32 positive document-restricted control kills the `doc_id` mutant |
| 5 | recorded deviation: the lab keeps the turn-start question the fork drops on non-stream / setup errors (§5.3); S34 |

Review status: three design rounds on v3 (two by the cap, one granted by the operator). Remaining risk, all recorded:
`_hydrate_chunk_vectors` silent degradation under `except Exception` (pre-existing, W2a records reach); the
undeployed production 401 narrowing in HEAD `90ca91295` (pre-existing, register); the recorded deviations of §4.1,
§5.1 and §5.3 (stream setup framing, Go's validation texts, no partial saves, no detached save, kept question on
errors).

## 15. Write-backs from the W2a design review (`review_w2a_r1.md`, 2026-10-19)

No new design round; these correct facts above. Where a line above disagrees, this section wins.

- §0.2 grounder tier 3: `get_tenant_default_model_by_type` has no `IMAGE2TEXT` arm (`tenant_model_service.py:422-463`),
  so tier 3 always raises `Exception("Unknown model type image2text")` instead of resolving the tenant's
  `img2txt_id` or raising `LookupError`. Register RC-23. TCM resolves at tier 1 and is not affected.
- §0.4 writes on the path: `gen_json_validated` writes the planner's (and any cached JSON call's) reply to Redis
  through `set_llm_cache` (`generator.py:1631`). Answer mode has no Redis (a reachable Redis is refused, as in
  query mode), so `RedisDB.get` returns None and `set` returns False: the cache never hits and nothing is written.
  Production can hit the cache, so a lab follow-up's planner call count is an upper bound.
- §2.3 step 7 reach statement: `_detect_symbol_domains` falls through to `get_flatted_meta_by_kbs` only when no
  selected kb names a loaded map (`vision_pipeline.py:136-146`), not "for every fork dataset without
  `symbol_domain`". The lab loaded no operator maps (`RAGFLOW_SYMBOL_MAP_PATHS` unset; production mounts
  `/config/symbol_maps` with tcm, music, tarot), so TCM itself reached S27 in the lab and production does not.
  Operator decision D13 provisions the maps in the api; after that, S27's lab reach is the selections where no kb
  names a loaded map (music, Psychology and the test fixtures alone).
- §10, the production 2026-10-05 extra call: it is DeepResearcher's `sufficiency_check` on `reasoning` turns
  (`dialog_service.py:1460`; review `review_w2a_r2.md` #1). Answer mode refuses `reasoning` (§6), so it is not on
  the answer path and the per-turn baseline is the non-reasoning one (`w2a_design.md`).

## 16. Write-backs from W2d (2026-10-24; `w2d_design.md`, implementation `lab/w2d` d1f43c69e..0321f94a3)

- §3.2 / §4.3 step 3: the implemented answer frame has no `documents` key (`canonical_answer.py` `ANSWER_FIELDS`,
  ANSWER.md). Go sends none, and the delegation's `Documents` is nil: chats are dataset-scoped at the gateway, because
  the fork's chat scope exceeds the request's `doc_ids` (meta-filter union, `hard_doc_ids` fallback, pinned prior
  chunks; `w2d_design.md` §3.1). Query mode keeps its document restriction.
- §4.1: no `/chats/:chat_id/completions` alias exists in the Go router; the served route is
  `POST /api/v1/chat/completions` only. The predicate runs for existing and new sessions (the session chain is
  split), and refusals moved to `ChatbotCompletion` and `HandleIncomingMessage` before their first write.
- §4.3 order as built: `Register` → session row if new → question → `Pool.Stream` (a `Register` failure writes
  nothing). The question comes from a `UseNumber` decode of the raw body.
- §2.4: no `cmd/fork_answer.go`; the pool starts from `internal/server/api/fork_answer.go`. `answer.workers > 0`
  requires `query.workers > 0` (shared registry and gateway). `db_max_connections` is its own key (default 4).
  Defaults: workers as configured, queue 2, start-up 120 s, timeout 900 s, `max_rss_mib` 3456.
- §6 amended (W2c D2, operator rule for fork features): `reference_metadata` and the manual `meta_data_filter` are
  served; `auto` and `semi_auto` stay refused. New refusals: `stream_flag` (a `stream` value the handler and the
  worker read differently, e.g. null) and `dataset_id_spelling` (a dialog id matching its row only under the
  database collation). `web_search` follows the fork's `has_web_search_provider` (tavily, querit, serply with a key;
  youcom keyless); a dialog with a provider but no `internet` flag in the request is served.
- §5.1 / §5.3 as built: client disconnect ends the turn `client_disconnected` and writes nothing; a gateway refusal
  outranks the deadline; a terminal that arrives without a stream error is served even just past the stream
  deadline; fork sends are bounded by the turn's deadlines; one save per turn via `UpdateByID`, and a failed save
  fails the turn `worker_result`. `rerank_fallback: true` rides the end frame or the non-stream body.
- §8: the invariant drafted as "L35" landed as **L37** (L35 and L36 were taken); L30, L14 and the RFC :29 amendment
  landed with it.
