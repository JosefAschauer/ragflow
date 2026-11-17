# Unit 7b enumeration: what an upstream dataset needs in fork mode (2026-11-17)

Branch `lab/u7b-upstream-usable` at `4ce1fc869`. Documents only, no code changed. Inputs: the unit 7 ledger entry
(`../../go_migration_execution.md`, top), `../unit7_create_form_20261117/design.md` and `p1_20261117/`.

Marking: **read** means taken from source at HEAD. **measured** means observed this session with a read-only probe
or one bounded request. **unverified** means not established.

## 0. Findings that change the plan

1. **The key check is not the only blocker. The SSRF transport blocks too (measured).**
   - `HuggingFaceModel` uses `common.GetSSRFHTTPClient()` (`internal/entity/models/huggingface.go:40`), and that
     client refuses a non-public address unless `ALLOW_ANY_HOST` is on (`internal/common/http.go:117, 460-465,
     533-548`).
   - In `ragflow-go-app-api-1` and `-ingestor-1`, `ALLOW_ANY_HOST` is unset and `model-egress` resolves to
     `172.23.0.3`.
   - So with the key check removed, the request is still refused ("URL resolves to a non-public address").
   - Self-hosted drivers use `GetSchemeSafeHTTPClient()` instead (`builtin.go:32`, `vllm.go:42`, `ollama.go:43`).
2. **The runtime answers as the brief says (measured).** One POST `/embed` from the api container, without auth,
   with `{"model":"jinaai/jina-embeddings-v4","inputs":["unit probe"],"mode":"query","task":"retrieval"}`:
   - HTTP 200;
   - keys `data`, `model`, `usage`;
   - one vector of 2048 floats;
   - `usage` `{"prompt_tokens":2,"total_tokens":2}`.
3. **No Go embedding caller passes a dimension.** Every caller passes `Dimension: 0` or nil (§1). The one
   exception is the provider embed API (`model_call.go:107`), which forwards the user's `config`.
   - The dataset's dimension lives only in its Qdrant collection.
   - `ChunkStore` sizes a collection from the first inserted vectors, and refuses a collection that holds points
     at another size with `ErrStoreSize` (`internal/engine/qdrant/chunkstore.go:133-150, 348-365`).
4. **Lab model rows (measured, read-only SELECT on the lab MySQL)**, both HuggingFace:

   | tenant | instance | `extra` | key length | model | model extra |
   | --- | --- | --- | --- | --- | --- |
   | `18ae692a…` | `default` | `{"base_url":"http://model-egress:18080"}` | 0 | `jinaai/jina-embeddings-v4` | `{"max_tokens": 4096}` |
   | `b6d5c4fe…` | `jina-runtime` | `{"base_url":"http://model-egress:18080","region":""}` | 0 | `jinaai/jina-embeddings-v4` | `{"max_tokens":32768}` |

   Neither row carries `profile` or `runtime_model_name`. `/run/secrets/model-api-key` is absent in both app
   containers.
5. **`/api/v1/retrieval` is the only fork-only entry that needs kind dispatch** (§3). The four upstream retrieval
   owners already dispatch by `forkprofile.Scope`.

## Impact checked

CodeGraph CLI (`codegraph callers`) at HEAD, plus a grep over every non-test `.Embed(` call:
`rtk proxy grep -rnE "\.Embed\(" internal cmd`, giving 17 sites outside `internal/entity/models`.

| Symbol | Non-test callers |
| --- | --- |
| `HuggingFaceModel.Embed` (`huggingface.go:123`) | only through the `ModelDriver` interface (`types.go:53`) |
| `EmbeddingModel.Embed` (`embed_limit.go:53`) | the 17 sites in §1; `verifyProviderModel` `model_service.go:1555` |
| `RetrievalService.GetVector` (`nlp/retrieval.go:1046`) | `RetrievalService.Search` :849 |
| `ModelFactory.NewDefaultEmbeddingModel` | `server.go:161`, `chunk.go:412`, `nav_embedder.go:66`, `knowledge_compiler_wiring.go:830` |
| `kcEmbedder` | `wikiMapVectorSizeResolver` :460, `newKnowledgeCompilerDepsResolver` :599 |
| `NavEmbedder.encode` | `Encode` :46 (passage), `EncodeQueries` :55 (query) |
| `route.ParserConfigs` (`forkquery/route/datasets.go:15`) | `Shell.serve` `route.go:451`, `forkEvalKBs.ParserConfig` `server/api/fork_eval.go:45`, `forkTurn` `chat_fork.go:156` |
| `DatasetsHandler.SearchDatasets` (`handler/dataset.go:1298`) | `POST /retrieval` `router.go:354` (only when `forkRetrieval == nil`); `/datasets/.../search` `router.go:409` |
| `startForkRetrieval` | `startServer` `server.go:218` |
| `route.Handler.ServeHTTP` | via `gin.WrapH` (`fork_retrieval.go:239`) → `r.forkRetrieval` at `router.go:205-206` and `noRoute` :784 |
| `newModelDriverForBaseURL` (`model_service.go:49`) | `resolveTenantModel` `model_factory.go:822`, `CheckConnection` `model_service.go:1341`, `taskDriverConfig` :1805 |

Method values:
- Serena `find_referencing_symbols` failed on this worktree ("No symbol matching", so its index is not on this
  worktree).
- The substitute is an unbounded grep for `.Embed` not followed by `(`: `rtk proxy grep -rnE "\.Embed[^(A-Za-z_]|\.Embed$"`
  over `internal` and `cmd`. It finds no method-value use of `Embed`; the hits are comments and the
  knowledge-compile `deps.Embed` field (an `Embedder`, row 2).

Function values and callbacks (each has a single assignment, found by reading):
- `componentpkg.DefaultEmbedderResolver` = `newEmbedderResolver(...)` (`ingestion/task/embedder.go:696`);
- the agent's `RetrievalModelConstructors.Embedding` closure (`server.go:159-164`);
- `ChunkService.getEmbeddingModelFunc`, a test seam (`chunk.go:1845`);
- the four `SetForkRetrieval` owners (`wireForkRetrieval`, `server.go:343`).

## 1. (a) Every Go call of `Embed` for a model

"Fork reach" says whether a fork-profile dataset's embedding model can reach the driver on this path.
- Fork documents never take the upstream pipeline: `ingestion_service.go:1293-1296` diverts them to
  `runForkDocument`.
- Fork retrieval sets go to the fork route: `dataset/search.go:146-160`, `chunk.go:215-228`,
  `agent/tool/retrieval_nlp.go:336-373`, `dify_retrieval_handler.go:407-433`.
- Chat refuses fork datasets: `chat_pipeline.go:79`, `ErrForkChat`, and `chat_fork.go`.

| # | Site | Entry / purpose | `Query` | Fork reach |
| --- | --- | --- | --- | --- |
| 1 | `ingestion/task/embedder.go:254` (`req` :235) | Ingestion embed stage; model from `newEmbedderResolver` :711 | false | No: upstream pipeline only (`ingestion_service.go:1293-1296`) |
| 2 | `ingestion/task/knowledge_compiler_wiring.go:780` (`kcEmbedder.Encode`; model :821/:830) | Knowledge compile: wiki (`wiki.go:282, 1245`), topic plan (`wiki_topic_plan.go:62`), mindmap (`mindmap.go:129`), structure (`compile.go:242`, `merge.go:291`), tree (`graph.go:229`) | false | No: runs inside the upstream pipeline. A compile trigger outside ingestion was not looked for (unverified). |
| 3 | `service/chunk/chunk.go:1620` (`AddChunk` :1476) | `POST .../chunks` add-chunk: embeds `[docName, text]` | false | Yes, the embed runs: there is no fork refusal in `AddChunk` :1476-1620 or `handler/chunk.go` (grep for `Refuse`/`forkprofile`/`ForkGuard`: none). Route-group middleware was not checked. The insert then goes to the bounded engine, which answers `unsupported` (`fork_qdrant_router.go:164-171`, `qdrant/docengine.go:85-87`). Today it fails earlier on the key. |
| 4 | `service/nlp/retrieval.go:1055` (`GetVector`) | Query encoding for `/datasets/search`, `/retrieval` (upstream), retrieval test, chat, agent retrieval tool, dify, searchbot, MCP | true | No: those entries send `ForkAll` to the fork route and refuse `ForkMixed` before this point (see the dispatch sites above) |
| 5 | `service/dataset/utils.go:344` (`datasetEncodeEmbedding`, callers `embedding.go:111, 118`) | Upstream `CheckEmbedding` (re-encodes stored title/content) | false | No: fork datasets take the fork check (`handler/dataset.go:1116-1123`, `forkDatasetOf` → `checkForkEmbedding`) |
| 6 | `service/chat_pipeline.go:3031` (`embeddingModelEmbedder.Encode`, used :3111 probe, :3137 citations) | Citation insertion: encodes answer sentences | false | No: chat over fork datasets is refused (`chat_pipeline.go:79`) |
| 7 | `service/nav_embedder.go:83` | Dataset navigation summaries (`Encode`) and nav queries (`EncodeQueries`) | false / true | Fork datasets refused (`ErrForkNavigation`, `fork_profile.go:497-499`) |
| 8 | `service/graph/search.go:104` | GraphRAG search | true | Upstream datasets on Qdrant refused by name (`RefuseDatasetFeature FeatureGraphSearch`, e.g. `dify_retrieval_handler.go:281`) |
| 9 | `service/graph/retrieval.go:204` | GraphRAG retrieval | true | same as 8 |
| 10 | `service/model_call.go:107` (`EmbedText`; from `handler/providers.go:1191`) | Provider "embed text" API by model ref | false | Not dataset-scoped; reaches any tenant model, including the HuggingFace instance |
| 11 | `service/model_service.go:1555` (`verifyProviderModel`) | Instance verify / check connection: embeds `"test"`, `embeddingConfig` nil | false | Not dataset-scoped; same HuggingFace instance |
| 12 | `service/memory_message_service.go:365` | Memory writes (`mem.EmbdID`) | false | Not dataset-scoped |
| 13 | `service/memory.go:1563` | Memory search | true | Not dataset-scoped |
| 14 | `service/skill_indexer.go:965, 999, 1033` | Skill index, batch, probe | false | Not dataset-scoped |
| 15 | `service/skill_search.go:672` | Skill search | true | Not dataset-scoped |
| 16 | `entity/models/builtin.go:159` | Builtin TEI `CheckConnection` self-probe | false | Builtin driver only |

Query flag check:
- Every query-side encode passes `Query: true`: rows 4, 7 (`EncodeQueries`), 8, 9, 13 and 15.
- Row 2 encodes plan texts as passages (`wiki.go:1245`, `wiki_topic_plan.go:62`). They are compared with stored
  page vectors that were also encoded as passages, so the comparison is symmetric. It is not a query against a
  passage index.
- `UpdateChunk` (`chunk.go:1180`) calls no `Embed`: `chunk.go:1620` is the only call in `service/chunk`.

Counts: 16 rows, which are 18 call expressions. Through the wrapper: 17 (rows 1-15). Builtin self-probe: 1.
Dataset-scoped: 9 (rows 1-9). Fork datasets reach the driver on row 3 only.

## 2. (b) How `base_url` and `api_key` reach the driver; what else the HuggingFace factory serves

- **Dataset model path.**
  - `ModelFactory.NewEmbeddingModel` (`model_factory.go:118-124`) → `resolveModel` (:767-786) →
    `resolveTenantModel` (:800-830).
  - `decodeModelInstanceExtra` reads only `region` and `base_url` (:294-310). Instance `extra.profile` and model
    `extra.profile`/`runtime_model_name` are not read on this path.
  - `newModelDriverForBaseURL` (`model_service.go:49-71`) calls `driver.NewInstance({region|default: baseURL})`
    when `base_url` is set.
  - Then `APIConfig{ApiKey: instance.APIKey, Region, BaseURL}` (:828). The instance `base_url` is therefore in
    both the driver's map and `APIConfig.BaseURL`.
  - `BaseModel.GetBaseURL` prefers `APIConfig.BaseURL`, then the region map, then `default`
    (`base_model.go:330-354`). The catalog default `https://router.huggingface.co/v1` (`conf/models/huggingface.json`)
    sits only in the driver map.
- **Model name.**
  - `target.ModelName` is the row's `model_name` (`jinaai/jina-embeddings-v4` in the lab).
  - Catalog metadata comes from `GetModelByName("HuggingFace", name)` (`model_factory.go:835`). `huggingface.json`
    lists only `openai/gpt-oss-120b:fastest`, so that lookup misses.
  - The name-keyed global lookups do hit `conf/all_models.json:13354-13372`: `max_dimension` 2048, `dimensions`
    [128…2048], `context_length` 32768, `max_batch_size` 16384, no `tokenizer`.
- **Key.** `BaseModel.APIConfigCheck` refuses an empty key unless `AllowEmptyAPIKey` is set (`base_model.go:178-189`).
  The HuggingFace driver calls it first in `Embed`, `ChatWithMessages`, `ChatStreamlyWithSender` and `ListModels`
  (`huggingface.go:53, 90, 124, 226`). It always sends `Bearer <key>`.
- **Other HuggingFace driver methods**, which must not change:
  - `ChatWithMessages` and `ChatStreamlyWithSender` → `<base>/chat/completions`, OpenAI parser;
  - `ListModels` → GET `<base>/models`;
  - `CheckConnection` = `ListModels` (:286-289);
  - Rerank, ASR, TTS, OCR, ParseFile, Balance, ListTasks, ShowTask and Decide answer "no such method".
- **Other driver constructions.**
  - `CheckConnection` (`model_service.go:1334-1351`): HuggingFace's class is `huggingface`, not `local`, so the
    driver is not re-instanced, but `APIConfig.BaseURL` carries the instance URL. `verifyProviderModel` then embeds
    `"test"` (:1554-1555) or lists models (:1483).
  - `taskDriverConfig` (:1794-1811) sets no `BaseURL` in `APIConfig` and serves only `ListTasks`/`ShowTask`.
- **Python.**
  - `tenant_model_service.py:588-600, 661-671` builds `api_base` from instance `extra.base_url`, `profile` from
    model extra then instance extra, and `runtime_model_name` from model extra, then instance extra, then
    `llm_name`.
  - `HuggingFaceEmbed` (`vision_sidecar/vendor/rag/llm/embedding_model.py:1363-1395`) splits the name at `___`,
    defaults `base_url` to `http://127.0.0.1:8080`, and builds the runtime client when
    `should_use_remote_huggingface_runtime` (`huggingface_retrieval_runtime.py:39-49`) is true. Otherwise it uses
    TEI `/embed`.

## 3. (c) Fork-mode-only entries that refuse datasets without a profile

| Entry | Registration | Refusal for an upstream dataset | Needs kind dispatch? |
| --- | --- | --- | --- |
| `ANY /api/v1/retrieval`, `/retrieval/` (Gate Q1) | `router.go:204-207` (no-auth group); `noRoute` :783-785; upstream route suppressed at :353-355 | `Shell.serve` → `ParserConfigs` → `RefuseProfile` (`route.go:451`, `datasets.go:15-27`), wording "every dataset of the request must carry the fork profile" (`answers.go:246`); a mixed set gets the same answer (P1 `nonembed.out`) | **Yes**: upstream `SearchDatasets` exists for it and is unreachable in fork mode |
| Fork eval: `POST/GET /datasets/:id/coverage`, `GET/PUT .../gold_cases`, `POST/GET .../evaluation`, `GET .../abstain_eval`, citation feedback (`router.go:339-341, 358-360, 370-377`) | only when `forkEval != nil` | `forkEvalKBs.ParserConfig` answers not found for `!kb.Profile` (`server/api/fork_eval.go:37-45`); the probe shell's `serve` reaches `ParserConfigs` too | No: fork-only features with no upstream route at these paths. When the start route answers was not traced (unverified). |
| Chat completions (fork turn) | upstream routes | `chat_fork.go:119, 156`: no profiles → upstream path; mixed → `RefuseProfile` | Already dispatches |
| `/datasets/search`, retrieval test, agent retrieval, dify, searchbot, MCP | upstream routes | `Scope` → `ForkAll` fork / `ForkMixed` `ErrForkMixedRetrieval` / `ForkNone` upstream (`dataset/search.go:146-167`, `chunk.go:215-228`, `retrieval_nlp.go:336`, `dify_retrieval_handler.go:407`) | Already dispatches |
| Fork settings create/update/embedding check | unit 7 per-dataset dispatch | — | Done in unit 7 |
| Other fork wiring in `internal/server/api/fork_*.go` | `fork_models.go:33` `SetForkModels`, `fork_answer.go` (chat answer workers), `fork_admission.go` (fork ingestion admission), `fork_eval.go`, `fork_retrieval.go` | none of them registers a route. Their effects are covered by the chat, eval, settings and retrieval rows. | No |

`Classify` semantics, which the dispatch relies on (`dao/fork_profile.go:457-485`):
- distinct ids are compared;
- no ids gives `ForkNone`;
- unknown ids count as not profiled, so a set of only unknown ids is `ForkNone`;
- a collation-matched row spelled differently makes the set `ForkMixed`, never `ForkNone`.

## 4. (d) Remaining prerequisites of upstream ingestion in the lab (txt/pdf, naive)

| Item | State | Evidence |
| --- | --- | --- |
| Tokenizer for `jinaai/jina-embeddings-v4` | No refusal. `ResolveTokenizerID` is `""` (no `tokenizer` key, `all_models.json:13354-13372`; `types.go:446-455`, `model.go:520-532`). `RefuseUnavailableCounter` returns nil for `""` (`tokenizer/embedlimit.go:714-721`), and counting falls back to cl100k with a calibrated ratio (`embedlimit.go:178-186`, `embedder.go:94-108`). The four unavailable tokenizers in the ingestor log are not used by this model. | read |
| Window and batch | `MaxTokens` = model extra `max_tokens`: 4096 for the `default` instance, 32768 for `jina-runtime` (`inputTokenLimit`, `model_factory.go:286-288`). Batch = `min(16, …)` (`model.go:487`, `types.go:412-422`). | read |
| `cl100k_base.tiktoken` | Present at `/ragflow-go/deps/cl100k_base.tiktoken` (1,681,126 bytes) in the ingestor; search order `tokenizer/bpe_loader.go:150-175` | measured |
| DeepDoc models | `MODEL_DIR=DEEPDOC_MODEL_DIR=/ragflow-go/rag/res/deepdoc` in the ingestor, holding `det/rec/layout/tsr` `.onnx`/`.ort` and `ocr.res` (baked into the image, `docker/Dockerfile.go-lab-app:13,17`) | measured |
| Native PDF libraries | Statically linked by `build.sh` (AGENTS.md); the deployed binary parses fork-side PDFs today | read, not exercised for the upstream path |
| Pipeline path | `defaultRunDocumentTask`: no profile → `parser_id` as built-in pipeline → `NewPipelineExecutor` (`ingestion_service.go:1293-1320`) → embed stage (row 1) → `insertChunksForIngestion` / `insertFinalChunksForIngestion` (`pipeline_executor.go:116-143`) → router → `ChunkStore` | read |
| A fork-mode check later in the upstream pipeline | Only `ingestion_service.go:1293` was found; later stages were not read end to end | unverified |
| Naive txt/pdf parse end to end on an upstream dataset | Not run: the P1 document `30f9d8d2…` is still queued | unverified, so it is P1 step 0 below |
| Ingestor availability | Ledger: the ingestor is paused, and enrichment children hold workers, so a later parse waits behind the backlog | read (ledger), a precondition for the re-run |
| Embedding transport | Key check (`huggingface.go:124`), SSRF refusal (§0.1), URL shape (`<base>/hf-inference/models/<model>`), response shape (`data[].embedding`) | read + measured: **blocking**, fixed by the design |
