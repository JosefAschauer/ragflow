# RC-19 audit (read-only) — vendor/ = /home/jo/rf/ragflow_go/vision_sidecar/vendor

## Answer
Counts, 375 non-test `json.dumps(` AST call sites (114 more text matches are under vendor/test/, excluded as non-runtime; the brief's 204 does not match any count I can reproduce): R 7, U 18, P3 12 (validation 3, fallback-to-str 9), D (explicit cls/default, unaffected) 19, S 319. Plus 62 `json=` request bodies: S 62. Non-call references to json.dumps: 0. `from json import dumps`: 0.
No site was shown to be R by an executed repro; R rows rest on a read chain (see below). Sidecar canonical modes never run any R/U row (no Canvas/Pipeline/completion in canonical*.py).

## Reach (api_utils imported => json.dumps patched process-wide)
Method: AST import closure from the roots each mode loads (canonical_bootstrap.py QUERY_MODULES 435-445, PLAN_MODULES 487-495, load_index_modules 399-433, load_chunk_service 296-380), module-level imports only ("TOP") and incl. function-level imports ("LAZY"), plus modeled dynamic packages: agent.component/__init__.py:25-37, agent/tools/__init__.py:25-37, rag/flow/__init__.py:36-45, rag/llm/__init__.py:160-174 import every submodule. Scripts: scratchpad closure.py, reach_top.json (368 modules), reach_all.json (450).
- chain: api_utils <- knowledgebase_service <- task_service <- chunk_post_processor <- chunk_service (chunk); <- document_service (query/index); api/apps/__init__.py:36 and backward_compat.py:56 import it too (API server). Python worker: task_executor -> task_service.
- IN REACH: chunk (canonical.py:335 -> load_chunk_service), index (canonical.py:381, load_index_modules), plan (canonical.py:392; canonical_admit Worker uses load_plan_modules, canonical_admit.py:122), query (load_query_modules, imports knowledgebase_service via QUERY_MODULES).
- NOT IN REACH: validate mode. canonical_validate.py:240 imports only api.utils.validation_utils; its closure is 8 modules, no api_utils (the module text mentions api_utils only as an AST extraction source, canonical_validate.py:54-56, 86).
- Results are serialized with stdlib JSONEncoder (canonical.py:~325), so sidecar wire output is unpatched.
- A missed module would be one reached only via an unmodeled dynamic import: api/apps/__init__.py:362, api/utils/__init__.py:24, common/config_utils.py:147, api/channels/bootstrap.py:99. "-" in the tables = outside the sidecar closure, but still live in the API server/worker.

## Encoder facts (verified)
json_encode.py:50-67 CustomJSONEncoder.default handles: datetime ("%Y-%m-%d %H:%M:%S", tz dropped), date, timedelta, Enum/IntEnum (.value), set (list), BaseType (to_dict), type (__name__). NOT numpy, bytes, Decimal, UUID, Path, partial: those raise with or without the patch, so they are never R evidence. pandas.Timestamp is a datetime subclass (host check: True).
- Explicit `default=` overrides the encoder's default (JSONEncoder.__init__ sets self.default; host-tested: dumps(cls=E, default=f) uses f). flask/json/provider.py:177 setdefault("default"...) so jsonify never uses the patch. httpx/_content.py:5 `from json import dumps` binds at import (order-dependent, INFERRED unpatched); requests/models.py:510 complexjson.dumps is the patched one.

## R — rely on the patch (would TypeError on a datetime/Timestamp without it) — conditional on one producer
Chain: agent/component/excel_processor.py:260,292 `df.to_dict(orient="records")` -> pd.Timestamp cells -> set_output("data") -> component output -> agent/canvas.py:654-670 _node_finished "outputs" (and 924-927 workflow_finished) -> SSE `ans` / variable render.
| site | function | arg | reach |
| agent/canvas.py:228 | Graph.get_value_with_variable.replace | any canvas variable v | sidecar-imported (TOP), API server |
| agent/component/browser.py:94 | _prepare_input_values | variable val | TOP, server |
| agent/component/browser.py:351 | _resolve_text | variable val | TOP, server |
| agent/tools/retrieval.py:106 | _resolve_manual_filter.replace | variable value | TOP, server |
| api/db/services/canvas_service.py:410 | completion | SSE ans (node_finished outputs) | TOP, server |
| api/apps/canvas_app.py:239 | run.sse | SSE ans | server only |
| api/apps/canvas_app.py:299 | exp_agent_completion.generate | SSE ans | server only |
Contrast: agent_api.py:339,1765 pass default=_canvas_json_default (agent_api.py:79-90, raises for non-callables) so the same ans gets NO datetime rescue there. Settling test: run Canvas with ExcelProcessor over a date cell and json.dumps(ans) with stdlib.
Historic R (fork, fixed in lab): rag/flow/parser/parser.py `"date": msg.date` datetime reached Pipeline.run (pipeline.py:171); lab RC-18 formats it (parser.py:1351, commit 57d4fc6cc).

## U — undetermined
- rag/flow/pipeline.py:171 Pipeline.run (terminal component output()). Only datetime producer found in rag/flow was .msg date (fixed). Settle: enumerate terminal-component output() shapes.
- Dialog/chat SSE payloads carrying `ans`/reference chunks (fields expected native from doc store JSON, not verified end to end): conversation_service.py:255,304,378; canvas_service.py:458; openai_api.py:180,183,202; bot_api.py:337; search_api.py:239; chat_api.py:1721,1729,1739,1748,1755. Settle: diff a retrieval whose chunk metadata holds a date through the stock encoder.
- nx.node_link_data attribute dicts built by extractors: rag/graphrag/utils.py:598,616; rag/graphrag/general/index.py:1821 (source_id sets are sorted into lists, extractor.py:1080). Settle: stock-encode a built graph.
- Not a dumps site but same family: agent/canvas.py:1086 set_obj of tool "result" (Redis); set_obj swallows exceptions (redis_conn.py:203-207), a TypeError would silently drop the trace log.

## P3 — rely on json.dumps REFUSING (patch silently changes them)
Validation (raise on refusal): agent/component/invoke.py:87 (TypeError/ValueError -> ValueError); api/db/services/user_canvas_version.py:36 and api/apps/services/canvas_replica_service.py:59 ("DSL is not JSON-serializable"). With the patch, datetime/set DSL values are accepted and round-trip as strings/lists.
Fallback to str(value): agent/component/message.py:123,140; llm.py:317; fillup.py:76 (silently leaves ans ""); agent/tools/exesql.py:123 (ExeSQL sanitizes Decimal/date first, exesql.py:38-50); common/data_source/rest_api_connector.py:1106,1120; api/db/services/follow_up.py:1124; rag/llm/rerank_model.py:1124. With the patch a datetime renders as "YYYY-MM-DD HH:MM:SS" JSON text instead of str(datetime).
Not P3: rag/utils/redis_conn.py:203 (set_obj) and :407 (queue_product) are reconnect/retry wrappers; all payloads read are native: queue messages are dict(task) of strings/ints (task_service.py:655-687,751-755; document_service.py:1826,2105,2147), bulk_insert_into_db injects create_date/update_date via timestamp_to_date = str (db_utils.py:70-77, time_utils.py:35), progress_msg uses strftime; set_obj callers: connector_api.py:383,443,498,560,607 (int(time.time()), strings), agent_api.py:2379, aimlapi_api.py:126, canvas_replica_service.py:91, pipeline.py:105,126 (json.loads results). queue_dataflow `file` is never passed by callers. -> S.

## D — explicit cls/default (19, unaffected; default= beats the patch's cls)
agent/canvas.py:158,603,644,663; agent/component/base.py:119,548,553,556; api/apps/restful_apis/agent_api.py:339,1765; api/channels/bootstrap.py:106; api/db/services/dialog_service.py:2051; api/utils/json_encode.py:79 (json_dumps wrapper; callers db_models.py:173,198 and api_service.py:84); common/data_source/bigquery_connector.py:419,429; rag/advanced_rag/agentic_rag_graph.py:86; rag/advanced_rag/harness/action_session.py:1382,1819; rag/llm/cv_model.py:93. `json.dump` (file, unpatched): rag/benchmark.py:224,225; api/db/services/abstain_eval_service.py:132; rag/utils/infinity_conn.py:460; artifact_gold_service.py:156; gold_set_service.py:97.

## `json=` request bodies (62 sites; requests -> patched, httpx/openai -> not)
All S: payloads are model names, strings, data-URL images, lists of str, ints, static config. Read: embedding_model.py:672 (str items), vision_retrieval_model.py:1285-1300 (data-URL messages), rest_api_connector.py:272,685 (static config body), jira connector.py:829-833, notion utils.py:815-820, admin/client/http_client.py:114,132 (CLI body). Remaining embedding/rerank/tts/channel bodies (rerank_model.py 256-1337, embedding_model.py 958-1599, tts_model.py, api/channels/*, agent/tools/*) are constructed from str/list[str]/int; per-site read not done for every one (INFERRED; grep of rag/llm shows no datetime/Decimal/Enum use).

## S — safe (319): only JSON-native values or values that fail with/without the patch
By group (file: lines; full per-file line list is S_list.txt in this directory; "reason" per group):
- Literal/error envelopes and counters: api/apps/**/bot_api,search_api,chat_api,agent_api,connector_api,conversation_service,canvas_service:466, scripts/*, admin/server/services.py:667.
- DSL / JSONField values (peewee JSONField returns parsed natives): canvas_service 352,373; canvas_app 219,388,429,446,712; agent_api 1030,1048,1244,1587,1655,2121; tenant_model_service; tenant_llm_service; provider_api_service (request JSON); file_commit_service 397; gold/eval/citation services; dialog_service 1146 (explicit round/float/bool).
- LLM/prompt builders over parsed LLM JSON or lists of dict[str]: rag/prompts/generator.py; rag/llm/chat_model.py; cv_model.py:647,664; knowlege_compile/*; graphrag/* (except U); task_executor_refactor/dataset_*; artifact_enrichment (ints/str lists); agent sandbox providers (tool args).
- Chunk/doc-store writers and queries (chunk dict fields are str/int/float/list; sets are converted explicitly, infinity_conn.py:557,702 `list(v)`): rag/utils/{es,opensearch,infinity,ob,gaussdb,serenedb}_conn.py, memory/utils/*, common/doc_store/*, metadata_gaussdb_filter.py:456. numpy vectors would fail either way.
- sidecar-executed paths: rag/svr/task_executor.py:881 (vision points: ids/str/int/lists, image popped by image2id), 2029,2072,2104 (toc/tags), 3292-3339 (task dict from task_service.py:239-266: strs/ints/JSON), 3484; chunk_post_processor.py:364,628; task_handler.py:1303,1339; rag/nlp/__init__.py:849,1001; rag/nlp/query.py:116; rag/app/one.py:194; rag/utils/chunk_identity.py:35 (ints); deepdoc json_parser, docling_parser:1041.
- Connectors/credentials: common/data_source/* (datetime handled before dumps, rdbms_connector.py:426-431), google_util/*, confluence 203.
