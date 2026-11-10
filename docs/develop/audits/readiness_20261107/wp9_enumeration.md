# WP9 enumeration: evaluation, coverage, gold set, citation feedback

v2: review r1 (sol) folded, F1-F12 (`review_wp9_enumeration_r1.md`, session scratchpad). Each finding was re-checked
against source before folding; F5's "unhandled" and F1/F5's R3/R7 defect reading are narrowed (section 9).

Date 2026-11-10. Branch `spike/go-qdrant-rc1` (HEAD `09912fafe`). Fork read at `/home/jo/rf/ragflow_p1` HEAD `6f41f2088`;
rf-chat at `/home/jo/rf/rf-chat` HEAD `f80c0b2`. Scope: `readiness_plan.md:55` (WP9), rows A1 42 (API), 43, 49, 67, 73
(`status_A1.md:60,61,67,85,91`); A2 87, 97, 111, 139, 140 (`status_A2.md:18,28,42,71,72`); A4 2a-2..2a-10
(`status_A4.md:19-27`); A5 L495 backend, L501 backend (`status_A5.md:13,14,17`). Enumeration only: no design, no code.
Read-only: no container, DB or network was touched. Fork paths are relative to `/home/jo/rf/ragflow_p1`, lab paths to
`/home/jo/rf/ragflow_go`, unless prefixed.

Reading of the plan row: "the session-message route" is A4 2a-9, `POST /chats/{chat}/sessions/{sid}/messages/{msg}/citation_feedback`.
The other two session-message routes (`DELETE .../messages/{msg}`, `PUT .../messages/{msg}/feedback`) already exist in the lab
(`internal/router/router.go:329-330`) and are not WP9.

## 0. Surprises (read first)

1. **The fork's evaluation does not call the same retrieval as `/api/v1/retrieval`, so "evaluation over forkquery" is not a
   like-for-like port.** The three fork callers of `settings.retriever.retrieval` that WP9 touches pass different arguments:

   | Argument | Evaluation `_retrieve` (`api/apps/restful_apis/evaluation_api.py:172-189`) | Coverage `_retrieve` (`api/apps/restful_apis/coverage_api.py:90-112`) | Lab query worker `Worker.retrieve` (`vision_sidecar/canonical_query.py:680-700`, the WP3 adapter's target) |
   |---|---|---|---|
   | question | `_expand_query_with_symbols(question, domains)` first (`:177-178`; `api/db/services/vision_pipeline.py:196-202`) | raw probe form | raw |
   | `symbol_domains=` (Dealer alias leg, `rag/nlp/search.py:1555-1575,1694,1772`) | `detect_symbol_domains([kb.id])` (`evaluation_api.py:325`) | not passed | not passed; `forkretrieval.Request` has no field for it (`internal/forkquery/retrieval/adapter.go:44-75`) |
   | `rank_feature` | `label_question(question, kbs)` (`:179-184`) | `label_question` (`:91-96`) | `None`. The fork's `POST /retrieval` also passes `label_question` (`chunk_api.py:621`), which returns None for datasets without `tag_kb_ids` (`rag/app/tag.py:123-143`); the lab refuses tag datasets (`canonical_query.py:355-356,694-695`). Not a delta on the admitted scope; the delta is that evaluating or probing a tag dataset fails in the lab where the fork's succeeds |
   | page / page_size / vector top_k | 1 / `EVAL_TOP_K`=10 / 10 (`:47,186`) | 1 / `COVERAGE_TOP_K`=10 / 10 (`:50,101-106`) | from the request (`knn_top_k`/`top_k`; route default 1024, `internal/forkquery/route/route.go:477-481`) |
   | similarity_threshold / vector weight | 0.0 / 0.3 | 0.0 / 0.3 | from the request |
   | rerank | `rerank_mdl=None` | `rerank_mdl=None` | rerank when `rerank_id` given |
   | `retrieval_by_children` | not applied | not applied | applied (`canonical_query.py:700`) |
   | compiled chunks | no `must_not` (included) | included | included by default (`include_knowledge_compilation` default true, `internal/forkquery/route/route.go:517`) |

   The fork's `/api/v1/retrieval` (`chunk_api.py`) also passes no `symbol_domains` (grep: only `evaluation_api.py:187` and
   `dialog_service.py:1623,1658,1694,1921` pass it). So evaluation mirrors the **chat** retrieval legs, while coverage
   mirrors the plain retrieval route minus `retrieval_by_children`. Decision named in Q1.
2. **The fork persists no coverage result and no evaluation result.** Both are module-level dicts (`_COVERAGE_JOBS`,
   `coverage_api.py:60`; `_EVAL_JOBS`, `evaluation_api.py:53`) pruned 3600 s after finish (`prune_finished_jobs`,
   `api/utils/api_utils.py:786-791`), lost on restart, with no cancellation route. The fork API is one Quart process
   (`api/ragflow_server.py:187` `app.run`), so the dict is the whole store. A4 2a-6 "result store" would be an addition,
   not a port (Q2).
3. **The lab's single query worker cannot carry the fork's probe concurrency.** Lab config `query: workers: 1, queue: 4`
   (`/home/jo/rf/config_go/service_conf.go-lab.yaml:92-94`); the pool admits `workers+queue` = 5 callers and answers
   `ErrBusy` beyond that (`internal/forkquery/worker/pool.go:27-28,155-156,182`). Fork coverage runs
   `COVERAGE_CONCURRENCY=8` (`coverage_api.py:55`) over every alias of every concept of a symbol map (hundreds of
   retrievals, `coverage_api.py:13-14`); evaluation runs `EVAL_CONCURRENCY=4` (`evaluation_api.py:48`). Either job through
   the shared pool contends with live `/api/v1/retrieval` and the WP3 entries (Q3). Coverage turns such refusals into
   findings: a failed probe query is logged and skipped (`coverage_api.py:127-131`), a concept whose every alias query
   failed keeps `best_rank` 0 and is bucketed `absent` (`:172-176`), and the job still ends `done` (`:195`). Ported
   literally, `ErrBusy` would be reported as a corpus gap (register candidate RC-a, section 9).
4. **Lab DB already has upstream's `evaluation_datasets/cases/runs/results` tables, and the fork has none.** Lab:
   `internal/entity/evaluation.go` (four GORM models), auto-migrated (`internal/dao/database.go:282-285`), cleaned on user
   delete (`internal/admin/user_delete.go:777-925`), owner-migrated (`internal/dao/resource_user_id_migration.go:62`). No Go
   route, handler or service reads or writes them (grep `evaluat` in `internal/router`, `internal/handler`,
   `internal/service`: no hit). Upstream's evaluation is an enterprise module: the lab web keeps only empty slots
   (`web/src/ee/pages/next-chats/chat/evaluation-button.tsx:1-8` renders null; `web/src/ee/private-routes.tsx:11-12`
   `EvaluationDetail='/evaluation-detail'`, `Evaluation='/evaluation'`). The fork's `api/db/db_models.py` has no
   `class Evaluation*` (grep empty). Upstream's model is per-**chat** (`EvaluationRun.DialogID`, `evaluation.go`), the fork's
   per-**dataset** and file-backed (Q4).
5. **Abstain labelling has no API and its A/B needs an IMAGE2TEXT model.** `artifact_gold_service.set_label`
   (`api/db/services/artifact_gold_service.py:232-252`) has no caller in `api/`, `scripts/`, `rag/` (grep); the export
   script tells the human to edit the JSON's `label` field (`scripts/export_abstain_candidates.py:91-96`).
   `GET /datasets/{id}/abstain_eval` only reads two files (`evaluation_api.py:405-421`). The A/B producer
   `scripts/run_abstain_ab.py:49-52` calls the tenant's IMAGE2TEXT model named by `--model` (`adjudicate_decisions_for_eval`;
   resolved with no provider restriction, `rag/svr/task_executor_refactor/artifact_enrichment.py:1039-1040`). The plan allows
   scripted LLM responses or a local model, never a paid public one (`readiness_plan.md:20-23`). Neither script is vendored
   (section 5).
6. **The managed gold store is not durable the way the other two stores are.** `write_managed_cases`
   (`api/db/services/gold_set_service.py:88-98`) writes `<id>.json.tmp` and `os.replace`s it: no fsync, no lock. The fixed
   temp name cannot race in the fork: `put_gold_cases` calls it synchronously with no await between open and replace
   (`evaluation_api.py:391-399`) on the single Quart process; it matters only for a concurrent port. The feedback journal fsyncs file and directory under `flock`
   (`eval_feedback_service.py:223-244`); the artifact-gold store uses `mkstemp` + fsync + per-dataset `flock`
   (`artifact_gold_service.py:114-163`). Row 111's fsync requirement names only the journal.
7. **`GET /symbol_maps` in the lab lists names but cannot resolve a name to a file the way coverage needs.** Fork coverage
   resolves `name → path` with "later dirs override earlier" (`coverage_api.py:79-87`) and its dir list starts with the
   bundled `rag/res/symbol_maps` and `/config/symbol_maps` (`:63-76`). The lab handler returns only the sorted union of
   stems (`internal/handler/symbol_maps.go:36-61`) from `symbol_map_dirs` (`service_conf.go-lab.yaml:88`
   `["/lab-assets/rag/res/symbol_maps", "/config/symbol_maps"]`) plus `RAGFLOW_SYMBOL_MAP_PATHS`.
8. **rf-chat already depends on two WP9 routes and degrades silently without them.** `POST /api/v1/eval/citation_feedback`
   (`rf-chat/rf_chat/web/app.py:1298`, behind `RF_CHAT_GOLD_DATASETS`, `:66-74,1285-1286`) and
   `GET /api/v1/datasets/{id}/gold_cases` (`app.py:1369`; on error it returns `history_status: "incomplete"`,
   `:1370-1372,1393-1394`). rf-chat authenticates with one service API key (`app.py:296-300,308`), so the fork's
   `accessible` gate checks the key's owner, not the rf-chat end user. rf-chat-go is the D21 acceptance renderer.
   rf-chat branches on the **HTTP status** (`_rf_json` returns `resp.status_code`, `app.py:308-330`), but every fork
   refusal on these routes is HTTP 200 with envelope code 102 (`get_data_error_result`/`get_error_data_result` →
   `_safe_jsonify` → `jsonify`, `api/utils/api_utils.py:57-60,123-135`). So a refused R10 is still cached as an accepted
   verdict (`app.py:1299-1301`), and a refused R4 leaves `data = payload` without `gold_set`, i.e. silently empty history
   that is **not** marked incomplete (`:1369-1373`); "incomplete" fires only on HTTP ≥ 400 or an exception.
9. **The offline answer evaluation is the only fork path with an LLM judge, and it is outside WP9.**
   `test/benchmark/run_eval_inprocess.py` drives `dialog_service.async_chat` (`:3,220-234,394`) and can read the live gold
   set (`--gold-dataset`, `:369-376,405-407`); `test/benchmark/judge.py` calls an OpenAI-compatible judge configured by
   `EVAL_JUDGE_BASE_URL`/`EVAL_JUDGE_MODEL`/`EVAL_JUDGE_API_KEY` (`:13-16,156-161`). A5 L495 marks this tooling N/A
   (`status_A5.md:16`). The in-app evaluation (2a-6) calls **retrieval only**: no chat model, no judge, no reranker.

## 1. Impact checked

All from `/home/jo/rf/ragflow_go`; CodeGraph CLI first, then grep/read for literals and config.

| Command | Result (summary) |
|---|---|
| `codegraph callers Shell::Retrieve` | non-test: only `forkretrieval.Adapter.Retrieve` (`internal/forkquery/retrieval/adapter.go:145`); tests in `route/retrieve_test.go` |
| `codegraph callers Adapter::Retrieve` | tests in `retrieval/adapter_test.go` only; the `route/frame.go:19` hit is a same-named method matched lexically, not a caller. Entries reach the adapter through the `Retriever` interface set by `SetForkRetrieval` |
| `codegraph callers SetForkRetrieval` + grep `func .*SetForkRetrieval` | the four owners: `NLPRetrievalAdapter` (`agent/tool/retrieval_nlp.go:171`), `ChunkService` (`service/chunk/chunk.go:138`), `DatasetService` (`service/dataset/service.go:69`), `DifyRetrievalHandler` (`handler/dify_retrieval_handler.go:162`); plus `Router.SetForkRetrieval(gin.HandlerFunc)` (`router/router.go:72`, the `/retrieval` route, a different type). Only non-test assignment site: `wireForkRetrieval` (`server/api/fork_retrieval.go:63-77`) |
| `codegraph callers forkretrieval.New` | non-test: only `wireForkRetrieval` (`internal/server/api/fork_retrieval.go:73`) |
| `codegraph impact wireForkRetrieval` | 4 symbols: `startServer` (`server/api/server.go:98`), `Run` (`:66`), `TestWireForkRetrieval`. The adapter is handed to exactly four owners (agent, RetrievalTest, SearchDatasets, dify; `fork_retrieval.go:66-77`); a WP9 job would be a fifth owner |
| `codegraph callers GetForkSidecarConfig` | `startForkAnswer`, `startForkRetrieval` (`fork_retrieval.go:107`), `wireForkModels`, `ListSymbolMaps` (read), config tests |
| `codegraph callers ListSymbolMaps`, `callers symbolMapNames` | `GET /symbol_maps` (`router.go:346`) only; `symbolMapNames` pinned by `TestSymbolMapNamesAreTheForks` (`handler/symbol_maps_test.go:34-44`) |
| `codegraph callers forkHistory` | only `forkTurn` (`service/chat_fork.go:201`). It rebuilds the fork's `conv["reference"]` list from per-message references (`chat_fork.go:243-269`) |
| `codegraph node ChatSessionService::UpdateMessageFeedback` | permission `CheckResource(chat, read)` then `(session, update)` (`service/chat_session.go:614-632`); reads the per-message `reference` (`:678`); called only by the handler (`handler/chat_session.go:482`) |
| `codegraph explore ConversationHistoryUpdate sessionHistoryOptions ...` | history lives in `conversation_message`/`conversation_reference` (`internal/dao/conversation_history.go:34-37`); `sessionHistoryOptions` has 9 callers in `service/chat_session.go`, `service/agent_sessions.go` |
| `codegraph callers KnowledgebaseDAO::AccessibleE` | `dao/kb.go:375` (`Accessible`), `forkquery/registry.go:386`, `forkquery/route/store.go:87`, tests. `Accessible` itself has only test callers |
| grep `evaluat` in `internal/router`, `internal/handler`, `internal/service` | no route/handler/service (hits are comments and `deep_researcher.go` prompt text) |
| grep `gold_cases\|citation_feedback\|abstain_eval\|/coverage\|/evaluation` in `internal/router/router.go` | none. Chats group ends at `PUT .../feedback` (`router.go:313-330`); `GET /symbol_maps` at `:346` |
| grep same strings + `useCitationFeedback\|corpus-gaps` in `web/src` | only `symbolMaps` (`web/src/utils/api.ts:163`, used by `pages/dataset/setting/fork-profile/components/use-symbol-maps.ts`) and the EE slots of surprise 4 |
| grep `config_go/service_conf.go-lab.yaml` | `symbol_map_dirs` `:88`; `query.workers: 1`, `queue: 4`, `timeout: 600s` (`:92-96`) |
| `cmp` vendored vs fork (section 5) | all WP9 Python is vendored byte-equal except `chat_api.py` (unrelated constant at fork `:284-285`; the two feedback routes diff equal) and `vision_pipeline.py` (the two symbol functions diff equal) |

No Serena run: the lab symbols WP9 would touch are reached by direct calls and one interface assignment site
(`SetForkRetrieval`, enumerated above by CodeGraph and grep); no callback or method-value site was found.

## 2. Route table (fork vs lab)

Common to every fork route below: `@login_required` (session cookie or API token, `current_user`). Envelope
`{code, message, data}`: success `get_json_result(data=…)` code 0; `get_error_data_result` / `get_data_error_result` code
102 (`api/utils/api_utils.py:123,410-413`, `common/constants.py:50`); unhandled `server_error_response` (code 100
`EXCEPTION_ERROR`, `:138-155`). All of these are **HTTP 200** (`_safe_jsonify` → `jsonify`, `:57-60`); only a structured
401 changes the status (`:144-147`). Auth difference outside WP9: with no `Authorization` header the fork falls back to
the session cookie (`api/apps/__init__.py:157-159`), the lab answers 401 (`internal/handler/auth.go:163-166`); the fork
web always sends the header (`web/src/utils/request.ts:118-123`), so no WP9 caller depends on the cookie.
`add_tenant_id_to_kwargs` sets `tenant_id = current_user.id` (`api_utils.py:242-250`), so
"tenant_id" in these handlers is the user id. Fork `KnowledgebaseService.accessible(kb_id, user_id)` is at
`api/db/services/knowledgebase_service.py:601`; the lab counterpart is `KnowledgebaseDAO.AccessibleE`
(`internal/dao/kb.go:380`; predicate difference is WP3 enumeration Q4).

| # | Method, path (fork file:line) | Request | Response `data` | Auth / permission | Fork callers (web, rf-chat) | Lab |
|---|---|---|---|---|---|---|
| R1 | `GET /api/v1/symbol_maps` (`coverage_api.py:204-210`) | none | sorted map names | login only | web `listSymbolMaps` (`web/src/services/knowledge-service.ts:581`) ← `hooks/use-corpus-gaps.ts:40-49` ← `pages/dataset/corpus-gaps/index.tsx:108`, `pages/dataset/setting/python/configuration/common-item.tsx:231` | DONE `router.go:346` → `handler/symbol_maps.go:66-77` (names only, surprise 7) |
| R2 | `POST /api/v1/datasets/{id}/coverage` (`coverage_api.py:213-260`) | `{symbol_map?: str}` (`get_json(silent=True)`, `:223-224`). Empty → `select_symbol_map(_detect_symbol_domains([id]), maps)` (`:226-237`); unknown name → 102 listing available maps (`:238-239`); none or several domains → 102 with the reason (`rag/utils/corpus_coverage.py:65-82`) | `{status:"running", done, total, symbol_map}`; if a job for the same key is already running, its progress (`:243-245`) | `accessible(dataset, user)` else 102 "You don't own the dataset {id}." (`:218-219`); `get_by_id` else "Dataset not found." | web `startCorpusCoverage` (`knowledge-service.ts:586-589`) ← `use-corpus-gaps.ts:73-84` ← `corpus-gaps/index.tsx`; rf-chat: none | absent |
| R3 | `GET /api/v1/datasets/{id}/coverage` (`coverage_api.py:263-296`) | query `symbol_map?`; without it, the user's most recently **started** job for the dataset (`:271-279`) | `{status: none\|running\|done\|error, done, total, symbol_map, started_at, finished_at}` + on done `{summary:{absent,weak,covered}, branch_summary, buckets:{absent[],weak[],covered[]}, total, vocabulary_gaps:{surface:[owners]}}` (`:188-194`); row `{concept, query, best_rank, matched, branch, branches[]}` (`:137-144`); on error `error` | **no `accessible` check**; the job key includes `tenant_id`=user id, so a user sees only own jobs | web `getCorpusCoverage` (`knowledge-service.ts:591-594`), polled every 3 s while running (`use-corpus-gaps.ts:57-71`) | absent |
| R4 | `GET /api/v1/datasets/{id}/gold_cases` (`evaluation_api.py:373-385`) | none | `{managed: [case…], gold_set: [case…]}` (live union, section 3) | `accessible` else 102 | web `getGoldCases` (`knowledge-service.ts:595-596`) ← `hooks/use-evaluation.ts:55-64` ← `pages/dataset/evaluation/index.tsx`; **rf-chat** `app.py:1369` (reads `data.gold_set[*].question/gold_citations/negatives`, `:1373-1384`) | absent |
| R5 | `PUT /api/v1/datasets/{id}/gold_cases` (`evaluation_api.py:388-402`) | `{cases: [case…]}`; not a list → 102 "`cases` must be a list" | `{managed: [case…]}` re-read after write | `accessible` else 102 | web `putGoldCases` (`knowledge-service.ts:598-599`) ← `use-evaluation.ts:65-72`; rf-chat: none | absent |
| R6 | `POST /api/v1/datasets/{id}/evaluation` (`evaluation_api.py:424-450`) | `{mode?: "retrieval"}`; any other mode → 102 "Only mode='retrieval' is available so far." | `{status:"running", done, total}`; running job for the same key → its progress (`:440-442`) | `accessible` + `get_by_id` | web `startEvaluation` (`knowledge-service.ts:601-602`) ← `use-evaluation.ts:90-96` | absent |
| R7 | `GET /api/v1/datasets/{id}/evaluation` (`evaluation_api.py:453-469`) | query `mode?` (default retrieval) | `{status: none\|running\|done\|error, done, total, mode, started_at, finished_at}` + on done `{summary:{n, mean_recall, mean_page_recall, mean_doc_recall, mean_mrr, cases_with_false_positive}, cases:[…], note?}` (`:348-363`); on error `error` | **no `accessible` check** (key includes user id) | web `getEvaluation` (`knowledge-service.ts:604-605`), polled 3 s while running (`use-evaluation.ts:76-89`) | absent |
| R8 | `GET /api/v1/datasets/{id}/abstain_eval` (`evaluation_api.py:405-421`) | none | `{summary: gold_summary(id), ab_result: read_ab_result(id) \| null}` (`artifact_gold_service.py:261-276`, `abstain_eval_service.py:143-151`); a corrupt file raises → code 100 | `accessible` | **no caller** in fork web (grep `abstain_eval web/src` empty) or rf-chat | absent |
| R9 | `POST /api/v1/chats/{chat}/sessions/{sid}/messages/{msg}/citation_feedback` (`chat_api.py:1470-1506`) | `{verdict: wrong\|missing\|correct (stripped, lower-cased), citation_index: int, zero-based into the turn's reference.chunks, **required unless verdict is `missing`**, note?, figure_label?, figure_subject?}`. Each of these is 102 with its message (ValueError → `chat_api.py:1490-1501`): index not coercible by `int()` (`:1484-1489`); verdict not in `VALID_VERDICTS`; index missing for a non-`missing` verdict; "assistant message not found"; index out of range (`eval_feedback_service.py:84-97,104-110`). A `missing` verdict without an index is accepted and writes `citation: {}` (section 3) | `{entry_id: "fb-<ms>"}` | `_ensure_owned_chat(chat)` (`chat_api.py:405`) else code 109 "No authorization."; session must belong to the chat else 102 "Session not found!"; **no dataset gate** | web `citationFeedback` (`web/src/utils/api.ts:331-332`; `services/next-chat-service.ts:100-101`) ← `useCitationFeedback` (`hooks/use-chat-request.ts:506-538`) ← `components/next-message-item/reference-sources-table.tsx:51`, `components/markdown-content/index.tsx:197`, `components/next-markdown-content/citation-popover-content.tsx:139`; rf-chat: none | absent (A4 2a-9) |
| R10 | `POST /api/v1/eval/citation_feedback` (`chat_api.py:1509-1543`) | `{dataset_id (required, 102 "`dataset_id` is required."), question (required after strip), verdict (in `VALID_VERDICTS`), doc_id?, doc_name?, page? (stored unvalidated), image_id?, citation_index? (no index requirement for any verdict), answer_excerpt? (≤800), note?, figure_label?, figure_subject?}`; ValueError → 102 (`eval_feedback_service.py:178-184`, `chat_api.py:1536-1537`). A list or dict `citation_index` raises TypeError at `int(citation_index)` (`eval_feedback_service.py:186`), which escapes `except ValueError` and reaches the global handler (`api/apps/__init__.py:70` → `server_error_response`): code 100 with the exception repr (register candidate RC-b) | `{entry_id}` | `accessible(dataset_id, current_user.id)` else 102 "You don't own the dataset {id}" (`:1518-1519`) | **rf-chat** `app.py:1298` (`/api/chat/flag`, `:1270-1310`); fork web: none | absent (A4 2a-10) |

Adjacent lab routes, unchanged by WP9: `DELETE .../messages/{msg}` (`router.go:329`, `handler/chat_session.go:450`) and
`PUT .../messages/{msg}/feedback` (`router.go:330`, `handler/chat_session.go:465`, service `chat_session.go:613-720`; fork
`chat_api.py:1378,1403`).

## 3. Stores: writers, readers, durability

| Store | Path and config (fork) | Writers | Readers | Durability, locking | Retention |
|---|---|---|---|---|---|
| S1 Citation-feedback journal (JSONL, one event per line) | `EVAL_CITATION_FEEDBACK_PATH` else `<base>/logs/eval_citation_feedback.jsonl` (`api/db/services/eval_feedback_service.py:34-38`) | W1 R9 (`chat_api.py:1502`) and W2 R10 (`:1539`), both `append_citation_feedback` (`eval_feedback_service.py:223-244`); W3 `scripts/restore_citation_feedback.py:60-87` (operator CLI, dry-run unless `--backup-dir`; additive by event `id`, aborts on conflicting ids) | `gold_set_service._iter_captured` (`gold_set_service.py:101-116`) → R4, R6 job, `run_eval_inprocess.py --gold-dataset`; restore script; nothing else in `api/`, `rag/`, `scripts/` (grep) | `O_APPEND`, `flock(LOCK_EX)`, write, `fsync(file)`, then `fsync(dir)` under the same lock (`:228-243`); the restore script takes the same `flock` and never replaces the file (`restore_citation_feedback.py:62-65`) | none; append-only |
| S2 Managed gold cases (JSON per dataset) | `GOLD_SET_DIR` else `<base>/logs/gold_sets/<sanitised id>.json` (`gold_set_service.py:61-70`; id filtered to alnum, `-`, `_`) | R5 only (`write_managed_cases`, `:88-98`) | R4, R6 job, `run_eval_inprocess.py --gold-dataset` (via `get_gold_set`) | fixed `.tmp` + `os.replace`; **no fsync, no lock** (surprise 6). A corrupt file reads as empty (`:78-79`), so the next PUT overwrites it | none |
| S3 Gold set (derived, not stored) | union of S2 and this dataset's S1 events, recomputed per read (`get_gold_set`, `:165-202`) | none | R4, R6, `run_eval_inprocess.py --gold-dataset`; offline also `test/benchmark/eu_harness/__main__.py:78-82` (`--gold-dataset`, labelled only) and `docs/develop/audits/prodbug_round4_20261025/prereg_eu_case_select.py:27-30` (`--gold-kb`, cases with a question) | - | - |
| S4 Abstain-candidate gold (JSON per dataset) | `ARTIFACT_GOLD_DIR` else `<base>/logs/artifact_gold/<id>.json`; lock file `<id>.lock` (`artifact_gold_service.py:82-111`) | `scripts/export_abstain_candidates.py:85` (`persist_export`, per-document staleness, label carry-over on full-descriptor match, `:197-229`); a human editing the file; `set_label` (no caller, surprise 5) | R8 (`gold_summary`), `run_abstain_ab.py:36` (`labelled_records`), `export_abstain_candidates.py:86` (`gold_summary` after its write) | per-dataset `flock` around read-modify-write; `mkstemp` + fsync + `os.replace` (`:148-163`); a corrupt file **raises** (`:142-143`); id validated as one path segment and the path asserted inside the dir (`:89-107`) | none |
| S5 Abstain A/B result | `<artifact_gold dir>/<id>.abtest.json` (`abstain_eval_service.py:114-115`) | `scripts/run_abstain_ab.py:65` (`save_ab_result`, `:118-140`, under S4's lock, mkstemp + fsync + replace) | R8 (`read_ab_result`, `:143-151`, corrupt raises) | as S4 | overwritten per run |
| S6 Coverage jobs | in-process dict `_COVERAGE_JOBS[(user_id, dataset_id, symbol_map)]` (`coverage_api.py:60`) | R2 + its task | R3 | memory only | pruned on the next R2 after `COVERAGE_JOB_TTL_SECONDS`=3600 (`:57,242`); lost on restart |
| S7 Evaluation jobs | `_EVAL_JOBS[(user_id, dataset_id, mode)]` (`evaluation_api.py:53`) | R6 + its task | R7 | memory only | pruned on the next R6 after `EVAL_JOB_TTL_SECONDS`=3600 (`:50,439`); lost on restart |

Entry shape written to S1 (both builders produce the same keys, `eval_feedback_service.py:122-156,194-220`): `{id:
"fb-<epoch ms>", question, provenance:{source: citation_feedback|direct_feedback, verdict, note≤2000, [dialog_id,
session_id, message_id], answer_excerpt≤800, citation:{index, doc_id, dataset_id, doc_name, page, image_id, positions},
created_at}, figure_targets?:[{label≤120, subject≤300}], gold_citations?:[{doc, page?, region?}]}` (`gold_citations` only
for `correct`). R9 reads the chunk at `conv["reference"][(msg_index-1)//2]["chunks"][citation_index]` with key fallbacks
`doc_id|document_id`, `kb_id|dataset_id`, `docnm_kwd|document_name`, `image_id|img_id`, `positions|position_int`,
page from `page_num|page_num_int|page` then `positions[0][0]` (`:41-58,105-120`). The `id` is millisecond-resolution
only; the restore script treats two different events with one id as a conflict and aborts (`restore_citation_feedback.py:25-26,33-35`).

Gold-case shape (S2/S3, `gold_set_service.py:14-21,37-46`): `{id, question | turns, gold_citations[{doc, page?, region?}],
negatives[...], figure_targets[...], answer_contains[], gold_facts[], evidence_anchors[], expect_retrieval_query_contains[],
expect_retrieval_query_excludes[], source: managed|captured|both, …}`; keyed by question, else by the turn list
(`_case_key`, `:49-58`); union fields are unioned, other managed fields win.

How S1 verdicts become gold (`captured_cases_for_dataset`, `gold_set_service.py:119-162`): an event joins dataset X only
when `provenance.citation.dataset_id == X` and it has a question (`:126-132`); `correct` adds the entry's `gold_citations`,
else the derived `{doc, page?, region?}` ref (`:150-156`); `wrong`/`missing` add a negative only when the ref has a doc
(`:157-158`). Consequences: an R9 `missing` verdict without `citation_index` writes `citation: {}`
(`eval_feedback_service.py:87,103`) and so joins **no** dataset's gold set; an R10 event always carries `dataset_id`
(`:185-193`). A `correct` event whose chunk had neither doc name nor id gets no `gold_citations` in the entry
(`:146`) and folds in a `{doc: ""}` citation, which `_gold_citations` drops (`evaluation_api.py:75-77`). Evaluation
admits only cases with non-empty `gold_citations` and a question (`evaluation_api.py:310-312`): negative-only cases are
dropped without a count (the `note` counts only turns-only positive cases, `:312,316-320`).

### 3a. Permissions and tenancy

| Route / store | Fork check | Identity key | Lab today |
|---|---|---|---|
| R2, R4, R5, R6, R8 | `accessible(dataset, current_user.id)` (`coverage_api.py:218`, `evaluation_api.py:378,393,414,429`) | user id (`add_tenant_id_to_kwargs` sets `tenant_id = current_user.id`, `api_utils.py:247`) | `AccessibleE` exists (`dao/kb.go:380`); routes absent |
| R3, R7 | **none**; the job lookup key contains the user id, so a user reads only own jobs (`coverage_api.py:270-278`, `evaluation_api.py:459`) | user id | absent |
| R9 | `_ensure_owned_chat`: `DialogService.query(tenant_id=current_user.id, id=chat, status=VALID)` (`chat_api.py:405-406,1476`), owner only; no dataset check | user id | absent. The lab's sibling thumb route checks chat `Read` then session `Update` through the permission checker (`service/chat_session.go:614,629`), i.e. team semantics, not owner-only |
| R10 | `accessible(dataset_id, current_user.id)` (`chat_api.py:1518-1519`) | user id; rf-chat sends one service key (`app.py:296-300`), so the gate sees the key owner | absent |
| S1 journal | one file for every tenant and user; neither builder records a user or tenant (`eval_feedback_service.py:122-135,194-205`); R9 entries carry dialog/session/message ids, R10 entries nothing | dataset id inside `citation` only | absent |
| S2, S4, S5 | keyed by dataset id only (`gold_set_service.py:68-70`, `artifact_gold_service.py:89-107`, `abstain_eval_service.py:114-115`); any `accessible` user can replace the whole managed set with R5 (`evaluation_api.py:393-399`) | dataset | absent |
| S6, S7 job keys | `(tenant_id=user id, dataset, map\|mode)` | user id | in community builds the lab's `tenant_id` resolves to `""`: `resolveUserAuthTenant` returns `""` (`internal/service/stub.go:17,81-83`, `//go:build !ee`), used by both token resolvers (`service/user.go:537,798`) and set as `tenant_id` (`handler/auth.go:222-226`). A key built from the lab's `tenant_id` would be shared by all users; the user id is `user_id` (`auth.go:224`) |

Lab counterpart for every store: absent. Lab app containers' `logs/` mount: not verified (section 11). Production host
file `/home/jo/rf/ragflow_p1/logs/eval_citation_feedback.jsonl` has 94 lines (139 KB); no `logs/gold_sets/` and no
`logs/artifact_gold/` on the host (whether this host path is the production container's `logs/` is not verified).

## 4. Jobs and runners

| Job | Fork mechanism | State machine | Concurrency | Cancellation / restart |
|---|---|---|---|---|
| Coverage (R2) | `asyncio.create_task(_run_coverage_job(...))` on the API event loop, task kept in the job dict against GC (`coverage_api.py:254-257`) | `running` → `done` \| `error`; `none` when absent (R3). One running job per (user, dataset, map): a second POST returns its progress (`:243-245`); a finished job is replaced on the next POST | `asyncio.Semaphore(COVERAGE_CONCURRENCY=8)` per job over concepts (`:164`); inside a concept the alias queries run sequentially, stop at the first rank ≤ `COVERAGE_COVERED_RANK`=3 (`:124-136`); `COVERAGE_MAX_QUERIES`=0 means all forms (`:51-53`). No cross-job limit. A failed probe query is logged and skipped (`:127-131`); a concept whose queries all failed is bucketed `absent` and the job still ends `done` (`:172-176,195`) | none; lost on restart (R3 then `none`) |
| Evaluation (R6) | same pattern, `_run_retrieval_eval` (`evaluation_api.py:444-447`) | as coverage; admits only cases with `gold_citations` and a question (`:310-312`, section 3); turns-only cases are skipped with a `note` (`:310-323,359-363`); a failed case becomes `{question, error}`, is counted in `summary.n` but excluded from the means (`:337-338,344-350`) | `Semaphore(EVAL_CONCURRENCY=4)` (`:326`) | none; lost on restart |
| Abstain export | operator CLI in the API container (`scripts/export_abstain_candidates.py:17-18`), runs `load_ordered_chunks_for_enrichment` + `abstain_candidates_for_labelling` per DONE document (`:56-81`); no VLM | - | sequential | re-run is idempotent per document |
| Abstain A/B | operator CLI (`scripts/run_abstain_ab.py:11-12`), the tenant IMAGE2TEXT model named by `--model` (`:49-52`); all `lane_off` is logged as "not a real result" (`:58-62`) | - | - | overwrites S5 |
| Corpus-gap probe (HTTP) | `scripts/corpus_gap_probe.py` (vendored) posts to `/api/v1/retrieval` with `{dataset_ids:[id], question, top_k, page_size: top_k, similarity_threshold: 0.0}` (`:66-71`) | - | sequential | - |

Lab: no in-process job runner for any of these; the lab's query pool limits are surprise 3.

## 5. Sidecar: what the computations run and what is vendored

Vendored byte-equal to the fork (`cmp`), listed in `vision_sidecar/manifest.json`: `api/apps/restful_apis/coverage_api.py`
(`:880`), `evaluation_api.py` (`:900`), `api/db/services/gold_set_service.py` (`:1363`), `eval_feedback_service.py`
(`:1328`), `artifact_gold_service.py` (`:1258`), `abstain_eval_service.py` (`:1243`), `rag/utils/corpus_coverage.py`
(`:3897`), `rag/utils/symbol_lexicon.py` (`:4072`), `scripts/corpus_gap_probe.py` (`:4182`), `api/utils/api_utils.py`
(`:1503`), `rag/app/tag.py` (`:2815`), `rag/svr/task_executor_refactor/artifact_enrichment.py`,
`rag/utils/element_grouping.py`. `chat_api.py` (`:850`) differs from the fork only outside the feedback routes;
`api/db/services/vision_pipeline.py` (`:1468`) differs, but `_detect_symbol_domains` and `_expand_query_with_symbols`
diff equal.

Not vendored: `scripts/restore_citation_feedback.py`, `scripts/export_abstain_candidates.py`, `scripts/run_abstain_ab.py`,
`test/unit_test/scripts/test_restore_citation_feedback.py`, `test/benchmark/*`.

Vendored fork tests that pin WP9 behaviour (fork line counts): `test_direct_citation_feedback_auth.py` (68),
`test_evaluation_doc_identity.py` (48), `test_coverage_symbol_maps.py` (171), `test_eval_feedback_service.py` (127),
`test_abstain_eval_service.py` (114), `test_artifact_gold_service.py` (178), `test_eval_page_level_scoring.py` (208),
`test_gold_set_service.py` (115), `test_gold_set_region_derivation.py` (71), `test_symbol_lexicon.py` (898),
`test_symbol_case_insensitivity.py` (78). One more fork test touches the WP9 modules but pins nothing:
`test/testcases/test_http_api/test_session_management/test_session_sdk_routes_unit.py:2372-2376` replaces
`eval_feedback_service` with a stub module. None of them is in the lab-runtime suite: `vision_sidecar/README.md:176-192`
runs only `vision_sidecar/test_*.py` (35 modules listed), not the vendored `vendor/test/unit_test/...` files (the WP8
bundle).

Fork R9 ownership check: `_ensure_owned_chat` is `DialogService.query(tenant_id=current_user.id, id=chat_id,
status=VALID)` (`chat_api.py:405-406`), i.e. owner-only, not team member.

What coverage needs from Python, by step (`coverage_api.py:147-201`):

| Step | Fork code | Reads | Lab today |
|---|---|---|---|
| Map selection | `select_symbol_map(_detect_symbol_domains([id]), maps)` | KB `parser_config.symbol_domain`, then document `meta_fields['domain']` (`vision_pipeline.py:114-168`), via `KnowledgebaseService`/`DocMetadataService` (DB) | no Go resolver for this exact rule found (not searched exhaustively) |
| Probe compilation | `load_symbol_map_probes(path)` (`corpus_coverage.py:31-62`) over `SymbolLexicon` (1102 lines) | the map JSON | vendored, no caller |
| Vocabulary gaps | `load_symbol_map_vocabulary_gaps(path)` (`:16-28`, `SymbolLexicon.dropped_surfaces`) | the map JSON | vendored, no caller (A1 49) |
| Retrieval per alias | `settings.retriever.retrieval(...)` (surprise 1) | Qdrant + embedding model | the query worker answers one `retrieve` frame per request (`canonical_query.py:728-735`: only `retrieve` and `embedding_check` frame types); models are resolved by Go and sent in the frame (`:665-678`) |
| Grounding | `ground_rank(chunks, terms)` (`corpus_coverage.py:108-131`): first chunk whose `content_with_weight|content|content_ltks` contains a form (ASCII word-boundary, case-folded; single non-ASCII char exact), branch from `source_branch` else `modality` | chunk dicts | vendored, no caller |
| Bucketing | `best_rank` 0 → absent, ≤3 → covered, else weak (`coverage_api.py:172-183`) | - | - |

Evaluation needs, beyond retrieval: `_resolve_kb_embedding_model_config(kb)` (fork `chunk_api.py`), `detect_symbol_domains`,
`_expand_query_with_symbols`, `label_question`, then pure scoring (`_gold_citations`, `_doc_identity_match`, `_chunk_docs`,
`_score_retrieval`, `evaluation_api.py:56-304`). The WP3 adapter returns engine key names (`chunk_id, content_with_weight,
doc_id, docnm_kwd, kb_id`, `adapter.go:77-84`), which are the names `_chunk_docs` reads first (`evaluation_api.py:136-137`);
`page_num` and `image_id` pass through (union in `wp3_enumeration.md` section 3).

## 6. Scoring tiers (evaluation, `_score_retrieval`, `evaluation_api.py:192-304`)

Input per case: `gold_citations` and `negatives` as `(doc, page?, region?)` tuples, lower-cased and deduplicated on the
normalised tuple (`_gold_citations`, `:66-88`); per retrieved chunk `{name, doc_id, pages (all pages of page_num |
page_num_int | page, else positions[*][0]), region (image_id|img_id)}` (`_chunk_docs`, `:132-169`). Document identity is
exact name or id, else a normalised-title prefix match both ways with the `" - author"` suffix also tried
(`_doc_identity_match`, `:99-129`).

| Tier | Output | A gold citation is satisfied when |
|---|---|---|
| doc | `doc_recall` | some retrieved chunk matches its document |
| page | `page_recall` | a matching chunk covers its page, or matches its region (region ⊆ page, `:250-253`); a citation without a page passes on document match |
| region (finest) | `recall` | judged at the citation's own granularity: region if it has one, else page if it has one, else document (`:260-270`) |

Also per case: `precision` = distinct finest-hit positions / retrieved count; `mrr` from the first finest hit;
`gold_granularity` counts; `retrieved_without_pages`; `gold_region_unjudgeable`; `false_positives` (negatives judgeable at
their granularity, `:273-282`); `top_docs` (first 5 labels). Summary means over rows with numeric values
(`:344-358`), cases sorted by `recall` ascending.

LLM calls: none. The embedding model of the dataset is the only model (`LLMBundle(kb.tenant_id, …)`, `:324`); no rerank
(`rerank_mdl=None`), no chat model, no judge. The abstain metric (`abstain_eval_service.py:48-105`) is a separate 2×3
confusion over `merge|split` gold and `merge|split|abstain` decisions, with P1-only (all abstain) vs P1+VLM deltas; its
decisions come from the IMAGE2TEXT run (surprise 5).

## 7. What exists in the lab Go tree

| Surface | Lab state | Conflict with the fork |
|---|---|---|
| `GET /symbol_maps` | DONE (`router.go:346`, `handler/symbol_maps.go:66`) | none; name→path resolution missing (surprise 7) |
| Session message delete / thumb feedback | upstream routes (`router.go:329-330`), service `chat_session.go:613-720` | permission model differs: the lab thumb route checks chat `Read` then session `Update` (`chat_session.go:614,629`), the fork's thumb and citation-feedback routes are owner-only (`_ensure_owned_chat`, `chat_api.py:405-406,1406,1476`); see 3a. Citation feedback would be a third route under the same group (`ToggleChat()` middleware, `router.go:313`) |
| Message references for fork chats | stored on each assistant message (`chat_fork_stream.go:288-292`), read back as the fork's `reference` list by `forkHistory` (`chat_fork.go:240-269`: assistant messages with a reference after the first user message, in order) | the fork's `(msg_index-1)//2` index into `conv["reference"]` has to be re-expressed over this layout |
| Upstream evaluation tables | `entity/evaluation.go`, migrated, no API (surprise 4) | different model (per chat, DB rows) from the fork's (per dataset, files); no route-path collision: the fork's paths are `/datasets/{id}/evaluation`, upstream OSS has no evaluation route |
| Lab web | `/evaluation` and `/evaluation-detail` are EE route identifiers (`web/src/ee/private-routes.tsx:11-12`); the fork's tabs are `DatasetBase + '/evaluation/:id'` and `'/corpus-gaps/:id'` (`ragflow_p1/web/src/routes.tsx:80-81,219-224`; lab `DatasetBase='/dataset'`, `web/src/routes.tsx:28`) | different paths; same enum member name `Evaluation` in two enums (WP10) |
| Auth for API-key callers | `AuthMiddleware` resolves an access token, else an API token, sets `user_id`/`tenant_id` (`handler/auth.go:160-227`) | rf-chat's key resolves to its owner, as in the fork |
| Dataset gate | `KnowledgebaseDAO.AccessibleE` (`dao/kb.go:380`) | predicate difference recorded in `wp3_enumeration.md` Q4 |
| Fork-profile scope | every API-created dataset on the Qdrant lab is fork-profile (`wp3_enumeration.md` surprise 2) | an evaluation or coverage of a non-fork dataset has no ranked retrieval on Qdrant at all |

## 8. Frontend↔backend wire WP10 consumes

| Route | Fork web consumer and fields read |
|---|---|
| R1 | `useSymbolMaps` → `string[]` (`hooks/use-corpus-gaps.ts:40-49`) |
| R2/R3 | `useCorpusCoverage(datasetId, symbolMap)`: POST body `{symbol_map}` only when chosen, GET `params {symbol_map}` only when chosen, polls 3 s while `status=='running'`; reads `CoverageResult {status, done, total, symbol_map, error, summary{absent,weak,covered}, branch_summary, buckets{absent,weak,covered: CoverageRow{concept, query, best_rank, matched, branch, branches}}, vocabulary_gaps}` (`use-corpus-gaps.ts:9-32,57-89`); page `pages/dataset/corpus-gaps/index.tsx` (200 lines) |
| R4/R5 | `useGoldCases`: `{managed, gold_set}` of `GoldCase {id, question, turns, gold_citations[{doc,page}], negatives, answer_contains, source}`; PUT `{cases}` then invalidates (`use-evaluation.ts:10-18,55-74`); page `pages/dataset/evaluation/index.tsx` (243 lines) |
| R6/R7 | `useEvaluation(datasetId, mode)`: POST `{mode}`, GET `params {mode}`, polls 3 s while running; `EvalResult {status, done, total, error, note, summary{n, mean_recall, mean_page_recall, mean_doc_recall, mean_mrr, cases_with_false_positive}, cases: EvalCaseResult{question, recall, page_recall, doc_recall, precision, mrr, false_positives, top_docs, error}}` (`use-evaluation.ts:20-47,76-99`) |
| R8 | no web consumer |
| R9 | `useCitationFeedback`: body `{verdict, citation_index ?? null, note ?? '', figure_label ?? '', figure_subject ?? ''}`, success toast on `code===0` (`use-chat-request.ts:506-538`); route params from `useGetChatSearchParams().conversationId` and `useParams().id` |
| R10 | rf-chat only, from `/api/chat/flag`: forwards a subset `{dataset_id, question, verdict, doc_id, doc_name, page, image_id, citation_index, answer_excerpt≤800}`, without `note`, `figure_label`, `figure_subject` (`rf-chat app.py:1287-1297`); caches the verdict for reload when the **HTTP** status is < 400 (`:1299-1310`), which includes a 200/code-102 refusal (surprise 8) |
| R4 (rf-chat) | `data.gold_set[*]{question, gold_citations, negatives}` matched to message references (`app.py:1369-1384`); `data = payload.get("data") or payload`, so a 200/code-102 refusal yields no `gold_set` and empty history, not `incomplete` (surprise 8) |

Wire facts for both consumers: refusals are HTTP 200 with `code` 102 (section 2); rf-chat reads only the HTTP status, the
fork web reads `code` (`use-chat-request.ts:530`).

Fork sidebar entries: `pages/dataset/sidebar/index.tsx:66,72`.

## 9. Register candidates (fork defects, for `production_bug_register.md`; not WP9 scope)

**RC-a: corpus coverage reports failed probes as corpus gaps.** `api/apps/restful_apis/coverage_api.py:124-131` catches
every exception from a probe retrieval, logs a warning and continues; a concept whose alias queries all failed keeps
`best_rank` 0 and `_run_coverage_job` buckets it `absent` (`:172-176`), then marks the job `done` (`:195`). R3 returns no
failure count. Effect: an embedding-provider outage, a doc-engine error or (in a port behind a bounded worker pool) a busy
refusal is presented in the Corpus-gaps tab as missing content, which the tab tells the operator to fix by ingestion.
Fix direction: count failed probe queries per concept, report a concept with no successful query in its own bucket (or
fail the job), and expose the failure count in the result.

**RC-b: direct citation feedback answers code 100 for a non-scalar `citation_index`.** `api/db/services/eval_feedback_service.py:186`
calls `int(citation_index)` inside `build_direct_feedback_entry`; a JSON list or object raises `TypeError`, which the route's
`except ValueError` (`api/apps/restful_apis/chat_api.py:1536-1537`) does not catch, so the global handler
(`api/apps/__init__.py:70` → `server_error_response`, `api/utils/api_utils.py:138-155`) answers `code` 100 with the
exception repr and logs an "Unhandled exception" traceback. R9 validates the same field with `except (TypeError, ValueError)`
(`chat_api.py:1484-1489`). Effect: a malformed client request is reported and logged as a server error instead of a 102
validation message. Fix direction: validate `citation_index` in the R10 route the way R9 does (or catch `TypeError` in the
builder) and answer 102 "citation_index must be an integer".

Checked and **not** registered: R3/R7 without an `accessible` check (`coverage_api.py:263-296`, `evaluation_api.py:453-469`).
The lookup key carries the caller's user id (`:270-278`, `:459`), so a caller can read only jobs they started, which R2/R6
admitted under `accessible`; the residue is reading one's own result for up to the 1 h TTL after access is revoked. Recorded
as a permission fact (3a), not a defect. Also observed, not registered: an R9 `missing` verdict without `citation_index`
is acknowledged with an `entry_id` but joins no gold set (section 3); this follows the documented capture-only contract
(`chat_api.py:1473-1475`; wrong/missing verdicts stay in provenance, `eval_feedback_service.py:143-145`).

## 10. Questions for the operator

1. **Symbol legs in evaluation (surprise 1).** The fork's evaluation expands the query and passes `symbol_domains` into the
   Dealer; the WP3 route passes neither, and also applies `retrieval_by_children`, which the fork's evaluation and coverage
   do not. Must the lab evaluation reproduce the fork's chat-leg retrieval (a new route key, or Go-side expansion plus a
   seam key), or is the WP3 route's retrieval the measured target, with the delta recorded?
2. **Result persistence (surprise 2).** Port the fork's in-memory, TTL-pruned, restart-lost job results, or persist runs?
3. **Capacity (surprise 3).** Coverage and evaluation through the one shared query worker (`workers: 1, queue: 4`), or a
   separate worker/pool or a lower per-job concurrency than the fork's 8 and 4?
4. **Store (surprise 4).** Fork file stores under `logs/` (as the plan row says), or upstream's `evaluation_*` tables,
   which carry a per-chat model the fork does not have?
5. **Abstain A/B (surprise 5).** Is `abstain_eval` in WP9 the read route plus the export only, with the A/B producer
   exercised on scripted responses or a local IMAGE2TEXT model (`readiness_plan.md:20-23`), or is the A/B producer out of
   WP9?
6. **Permissions and tenancy (3a).** The fork's model is: dataset `accessible` for R2/R4/R5/R6/R8/R10, owner-only for R9,
   one journal shared by every tenant with no user recorded, dataset-keyed gold stores that any accessible user can
   overwrite, job keys per user. The lab's sibling chat routes use the permission checker (chat `Read` + session
   `Update`), and the lab's community `tenant_id` is `""`. Keep the fork's model as is, or adopt the lab's permission
   checker and record the user/tenant in journal entries?

Recorded decision, not a question: the 94 production feedback events (`/home/jo/rf/ragflow_p1/logs/eval_citation_feedback.jsonl`)
are not migrated. A2 row 100 is N/A under the 2026-11-07 no-data-migration decision, "copying the `logs` dir is an ops
step" (`status_A2.md:31`), and the plan says "fresh JSONL under logs/" (`readiness_plan.md:55`). The events are human
labels and cannot be regenerated; the ops copy stays possible.

## 11. Not verified

- The lab app containers' compose file and whether `logs/` (or the configured store paths) is a persistent volume: the
  API/ingestor compose is not under `docker/` in this repo (`docker/compose.go-lab.yml` holds Qdrant only).
- That `/home/jo/rf/ragflow_p1/logs/` on the host is the production container's `logs/` (no container was inspected).
- The exact chunk key set the vendored answer worker persists in a fork chat's reference (engine names vs API names); R9's
  key fallbacks cover both, but `display_image_id` vs canonical `image_id` (A2 97) was not checked on a stored row.
- Whether any lab Go code resolves `parser_config.symbol_domain` / document `domain` meta the way
  `_detect_symbol_domains` does (A1 43 says the answer path has it; not traced).
- `_resolve_kb_embedding_model_config` (fork `chunk_api.py`) was not read.
- Fork web page components (`pages/dataset/evaluation/index.tsx`, `pages/dataset/corpus-gaps/index.tsx`) were sized, not
  read; field lists above come from the hooks' TypeScript interfaces.

## Operator decisions (2026-11-10, binding on the design)

- Q1 symbol legs: lab evaluation measures the **fork's chat leg** (query expansion with symbols, `symbol_domains`, no
  `retrieval_by_children`); the route gains the symbol fields (wire + goldens).
- Q2 results: **persist runs** (coverage and evaluation results survive restarts), JSON beside the gold store.
- Q3 capacity: coverage and evaluation run through **their own small query pool** (1 worker), never the interactive
  pool; a busy or failed probe is retried and counted, never reported as a gap (RC-a not inherited).
- Q4 store: the **fork's files under `logs/`** (per dataset), so the existing tooling reads them unchanged; upstream's
  `evaluation_*` tables stay unused.
- Q5 abstain: WP9 ports the read route, the export **and the A/B producer**, exercised only on scripted responses or a
  local model (no paid run).
- Q6 permissions: the **lab permission checker** on every route, user and tenant recorded in every journal entry, jobs
  keyed by user id, gold writes need dataset write permission.
