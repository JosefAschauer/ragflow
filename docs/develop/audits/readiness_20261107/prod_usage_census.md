# Production usage census (MySQL only, read-only), 2026-11-07

Source: production `rag_flow` MySQL, read through `docker exec -i ragflow_test python3` (each call wrapped in `timeout 60`).
Every session ran `SET SESSION TRANSACTION READ ONLY` and only SELECT / SHOW COLUMNS. Credentials were read from
`/ragflow/conf/service_conf.yaml` inside the process and never printed. No Qdrant, no writes. Counts only; no content.
"90d" / "30d" use the row `create_time` (ms) unless stated; `conversation` uses `update_time`.

Caveat: a parser_config flag set to true does not prove the feature ever ran. Where possible the table shows the task/finish evidence next to the flag.

## Q1 Datasets (knowledgebase status='1': 25 active, no inactive rows)

| parser_id | datasets |
|---|---|
| naive | 22 |
| book | 3 |

Pipeline (`pipeline_id` set): 1 dataset.

| layout_recognize | datasets |
|---|---|
| DeepDOC | 15 |
| Docling | 8 |
| VLM model (Qwen3-VL-8B via VLLM) | 1 |
| absent | 1 |

| Feature (parser_config) | true | false | absent/None | Run evidence |
|---|---|---|---|---|
| graphrag.use_graphrag | 22 | 2 | 1 | graphrag_task_id set on 2, finish_at on 3, 43 graphrag tasks ever, 0 in 90d. method: light 18, general 5 |
| raptor.use_raptor | 22 | 2 | 1 | 0 raptor tasks ever; raptor_task_id and finish_at 0 |
| visual_graph_enabled | 2 | 5 | 18 | visual_graph_task_id on 3 (finish 2); 13 tasks ever, 2 in 90d |
| enable_vision_rag | 9 | 7 | 9 | 1394 `picture`-parser docs; 9 datasets use vision_use_toolkit |
| artifact_enrichment_enabled | 4 | 0 | 21 | 272 artifact_enrichment tasks (all in last 90d), 95 docs with version 1 |
| toc_extraction | 3 | 10 | 12 | not separately countable |
| auto_keywords > 0 | 1 (value 17) | 23 are 0 | 1 absent | |
| auto_questions > 0 | 0 | 24 are 0 | 1 absent | |

The 22 graphrag/raptor "true" values look like defaults written into parser_config; actual builds are far fewer (see Q3).
Other KB task columns (mindmap, wiki, skill, structure_graph, structure_mindmap, timeline, session_graph, session_essence, structure): all 0 datasets.

## Q2 Documents (11,229 total; all in active datasets)

| suffix | docs | | parser_id | docs | | type | docs |
|---|---|---|---|---|---|---|---|
| pdf | 9418 | | naive | 8429 | | pdf | 9451 |
| jpg | 1295 | | book | 1405 | | visual | 1394 |
| html | 183 | | picture | 1394 | | doc | 384 |
| epub | 110 | | paper | 1 | | | |
| png | 83 | | | | | | |
| doc | 51 | | | | | | |
| (empty) | 33 | | | | | | |
| docx | 20 | | | | | | |
| svg | 13 | | | | | | |
| js 5, md 5, txt 3, rtf 3, avif 3, htm 2, php 1, json 1 | | | | | | | |

Not used: parser_id table, qa, resume, manual, laws, presentation, one, email, tag, audio, etc. (0 docs). No xlsx/csv/pptx suffixes.

## Q3 Task table (task_type)

| task_type | total | last 90d |
|---|---|---|
| '' (parse tasks) | 3440 | 2591 |
| artifact_enrichment | 272 | 272 |
| graphrag | 43 | 0 |
| visual_graph | 13 | 2 |
| raptor | 0 | 0 |
| mindmap | 0 | 0 |
| any other type | 0 | 0 |

## Q4 Models referenced

Datasets (embd_id): jina-embeddings-v4 (HuggingFace factory, local) 10; Qwen3-VL-Embedding-2B (VLLM, local) 7; siglip-large / siglip2-large via OpenAI-API-Compatible (infinity-emb, local) 4; bge-large-zh-v1.5 (BAAI, local) 1; 3 datasets use an id-style tenant_llm reference `2c3884...` (unresolved here).

Dialog llm_id (active dialogs):

| model@factory | dialogs | endpoint |
|---|---|---|
| deepseek-V4-Pro @OpenAI-API-Compatible | 4 | local/LAN (192.168.178.70) |
| qwen/qwen3-vl-235b-a22b-instruct @OpenAI-API-Compatible ("def") | 3 | cloud (OpenRouter-style; tenant_llm shows openrouter.ai https) |
| Qwen2.5-VL-3B / Qwen3-8B-FP8 / Qwen3-14B-AWQ / Qwen3-VL-8B @VLLM | 7 | local |
| grok-3-beta, grok-2-vision-1212 @OpenAI-API-Compatible (api.x.ai) | 2 | cloud https |
| gemini-2.5-pro @OpenAI-API-Compatible | 1 | tenant_llm rows: openrouter.ai https and a LAN proxy |
| id-style reference | 1 | unresolved |

Dialog rerank_id: none 10; jina-reranker-m0 @VLLM 7 (local); ms-marco-MiniLM-L-12 via infinity-rerank 1 (local).

Tenant defaults (5 tenants): chat `xiaomi/mimo-v2.6-pro@OpenRouter` (1, cloud), `deepseek-V4-Pro` (2, LAN), `grok-3-beta@BAAI` placeholder (2); embedding jina-embeddings-v4 (3), siglip2 (2); rerank jina-reranker-m0 @VLLM (3), bge-reranker-v2 @BAAI (2); img2txt mimo / qwen3-vl-235b; asr whisper-large-v3 (2 tenants); tts none set; vision_retrieval jina-embeddings-v4; vision_rerank jina-reranker-m0.

tenant_llm (registered providers; token use via used_tokens) - https cloud endpoints: OpenRouter (openrouter.ai, gemini-2.5-pro), Hugging Face router (router.huggingface.co), Alibaba DashScope intl (dashscope-intl.aliyuncs.com, qwen-plus), xAI (api.x.ai: grok-3-beta, grok-2-vision-1212; plus built-in xAI factory rows, used_tokens 3591 on grok-4), Tongyi-Qianwen factory (built-in catalogue rows, 0 tokens), OpenRouter factory default for mimo (tenant default). Local/LAN: VLLM, HuggingFace (jina-hf-runtime), BAAI, Youdao, Ollama (192.168.178.30), OpenAI-API-Compatible via infinity-emb / infinity-rerank / localai / LAN 192.168.178.70, MinerU (ocr, local). Highest token use: VLLM Qwen3-VL-Embedding-2B (2.4e8), jina-reranker-m0 (4.1e7), MiniCPM-V-2.6 (6.5e7), Qwen3-VL-8B (1.4e7), siglip-large (1.4e7), jina-v4 HF (8.7e6).
Factories present: VLLM, HuggingFace, BAAI, OpenAI-API-Compatible, Ollama, xAI, Tongyi-Qianwen, Youdao, MinerU, OpenRouter. Model types present: chat, embedding, rerank, vision (img2txt), vision_retrieval, vision_rerank, ocr, tts (Tongyi built-in only), asr (default id only).

## Q5 Dialogs / chats and conversations

| Metric | Count |
|---|---|
| dialogs status='1' / '0' | 18 / 4 |
| dialogs with no kb_ids | 2 |
| use_kg true | 0 (False 16, key absent 2) |
| reasoning true | 0 (False 18) |
| tts true | 0 (False 18) |
| keyword true | 0 |
| toc_enhance true | 0 (False 10) |
| cross_languages non-empty | 6 (languages: English, French, German, Spanish, Russian) |
| refine_multiturn true | 9 |
| conversation rows total | 353 |
| conversation updated last 90d | 129 (5 distinct dialogs); last 180d 224; created last 30d 1 (updated last 30d 1); latest update month 2026-10 |
| api_4_conversation (API/agent sessions) | 154 total, 0 in last 90d |
| search apps (`search` table) | 0 rows |

## Q6 Agents / canvases

| Metric | Count |
|---|---|
| user_canvas rows | 6 (agent_canvas 5, dataflow_canvas 1), none released |
| canvases updated in last 90d | 0 |
| canvas runs in last 90d (api_4_conversation joined to canvas id) | 0 (0 rows ever) |
| user_canvas_version rows | 95 |
| canvases whose DSL references any dataset id | 0 |
| component names seen in DSLs | Begin 5, Agent 3, Retrieval 3, Generate 2, DuckDuckGo 2, Wikipedia 2, Message 2, TavilySearch 2, Parser 1, Tokenizer 1, Splitter 1, File 1, Switch 1, Google 1 |

Canvas run evidence is limited to api_4_conversation; web-run (non-API) runs would not appear there. No canvas logs were read.

## Q7 Connectors

| source / input_type / status | rows |
|---|---|
| webdav / poll / status 1 | 4 |
| webdav / poll / status 3 | 1 |
| google_drive / poll / status 1 | 1 |

connector2kb: 9 links, 7 distinct connectors, 8 distinct datasets, 6 with auto_parse.
Sync recency (sync_logs) was not queried.

## Q8 API tokens

7 rows in api_token, 2 distinct tenants, `source` null, all with dialog_id null (tenant-level tokens), `beta` set; none updated in last 90d. Whether rf-chat is a client: unknown from MySQL (no per-token usage or client identity stored). rf-chat conversations may also arrive through dialog conversations (129 updated in 90d); not distinguishable here.

## Q9 Users and tenants

| Metric | Count |
|---|---|
| users (status 1, active) | 5 |
| tenants (status 1) | 5 |

## Features unused in production (from this census)

- RAPTOR: flag true on 22 datasets (default) but 0 raptor tasks ever, no finish timestamps.
- GraphRAG build: only 43 tasks ever, 0 in last 90d; 2-3 datasets built. Query side `use_kg` is false on every dialog.
- Mindmap, wiki, skill, structure graph/mindmap, timeline, session graph/essence KB tasks: 0 everywhere.
- Dialog reasoning, TTS, keyword extraction, toc_enhance, auto_questions: 0. auto_keywords: 1 dataset.
- Search apps: none. Agent canvas runs: none in 90d (0 ever via api_4_conversation); 6 canvases, none released, none reference datasets.
- API-token chat sessions: none in 90d.
- Parser types other than naive/book/picture/paper (qa, table, resume, laws, presentation, manual, one, email, tag, audio): 0 docs. No xlsx/csv/pptx documents.
- Visual graph: 2 datasets enabled, 2 tasks in 90d (marginal). toc_extraction: 3 datasets.
- Used actively: naive/book parsing of PDF (84% of docs) and images (picture parser), DeepDOC and Docling layouts, vision RAG (9 datasets), artifact enrichment (4 datasets), cross-language (6 dialogs), connectors (webdav, google_drive), 129 conversations in 90d.

## Queries used (passwords elided; connection built from service_conf.yaml mysql section)

```python
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=..., user=c['user'], password=<elided>, database=c['name'])
SET SESSION TRANSACTION READ ONLY
SHOW COLUMNS FROM <table>
-- Q1
select status,count(*) from knowledgebase group by status
select id,parser_id,parser_config,embd_id,pipeline_id from knowledgebase where status='1'   -- parser_config parsed and flattened in Python
select count(*) from knowledgebase where status='1' and <task_col> is not null and <task_col><>''   -- graphrag/raptor/mindmap/wiki/skill/visual_graph/structure*/timeline/session* task ids
select count(*) from knowledgebase where status='1' and <finish_col> is not null and <finish_col>>0
-- Q2
select count(*) from document
select count(*) from document d join knowledgebase k on k.id=d.kb_id where k.status='1'
select suffix|type|parser_id,count(*) from document group by ... order by 2 desc
select artifact_enrichment_version is not null and artifact_enrichment_version<>0,count(*) from document group by 1
-- Q3
select task_type,count(*) from task group by task_type order by 2 desc
select task_type,count(*) from task where create_time>=<now-90d ms> group by task_type
-- Q4
select llm_id,count(*) from dialog where status='1' group by llm_id order by 2 desc
select rerank_id,count(*) from dialog where status='1' group by rerank_id
select llm_id,embd_id,asr_id,img2txt_id,rerank_id,tts_id,vision_retrieval_id,vision_rerank_id,ocr_id,count(*) from tenant group by 1..9
select llm_factory,model_type,llm_name,<host of api_base>,(api_base like 'https://%'),status,count(*),sum(used_tokens) from tenant_llm group by 1..6
-- Q5
select status,count(*) from dialog group by status
select prompt_config,llm_setting,kb_ids from dialog where status='1'   -- flags flattened in Python
select count(*),sum(create_time>=d30),sum(update_time>=d30) from conversation
select sum(update_time>=d90),sum(update_time>=d180),count(*),from_unixtime(max(update_time)/1000,'%Y-%m') from conversation
select count(distinct dialog_id) from conversation where update_time>=d90
select count(*),sum(create_time>=d30),sum(create_time>=d90) from api_4_conversation
select source,count(*),sum(create_time>=d90) from api_4_conversation group by source
select search_config from search
-- Q6
select canvas_category,canvas_type,`release`,count(*) from user_canvas group by 1,2,3
select count(*) from user_canvas where update_time>=d90
select count(*) from user_canvas_version
select count(*),sum(a.create_time>=d90),count(distinct a.dialog_id) from api_4_conversation a join user_canvas u on u.id=a.dialog_id
select dsl from user_canvas   -- substring checks for dataset ids and component names in Python
-- Q7
select source,input_type,status,count(*) from connector group by 1,2,3
select count(*),count(distinct connector_id),count(distinct kb_id),sum(auto_parse) from connector2kb
-- Q8
select source,beta is not null,dialog_id is not null,count(*),sum(update_time>=d90) from api_token group by 1,2,3
select count(distinct tenant_id) from api_token
-- Q9
select status,is_active,count(*) from user group by 1,2
select status,count(*) from tenant group by 1
```
Skipped: anything not SELECT; Qdrant; per-token usage logs; connector sync logs; web-run canvas logs.
