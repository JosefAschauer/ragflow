# Review: Gate Q1 slice Q1-b, the sidecar query worker (`1ae5c45f3`)

Reviewer: codex gpt-6.1-sol (profile: default). Read-only `codex exec -s read-only`, exit 0, tree left untouched.
Every finding below was checked by Claude against the cited code. Where the severities differ, both are given.

Scope: `git show 1ae5c45f3`, which touches `vision_sidecar/canonical_query.py`, `QUERY.md`,
`harness/q1_fake_gateway.py`, `test_canonical_query.py`, `canonical_bootstrap.py` and `canonical_index.py`.
The review was checked against plan v2, v2.1 and v2.2, `q1a/inventory.md`, `gen_retrieval_goldens.py`, the vendored
`chunk_api.py:392-601` and `rag/nlp/search.py`, and the rebase rules L1 (operator ruling 2026-10-08), L22 and L29.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | `vision_sidecar/canonical_query.py:446-453` (and `:307`, `:319`) | `KnowledgebaseService.get_by_ids` returns rows in request order. The generator fixture returns them in primary-key order (`harness/gen_retrieval_goldens.py:787-790`, `sorted(set(ids))`), and the goldens and plan v2.2 (lines 47-49, "everything built from the dataset rows ... follows the rows' order, which the goldens pin as primary-key order") do the same. In the worker's reach, this order decides the vision branch: `_resolve_vision_context` takes `parser_configs[0]` and `enabled_kbs[0].tenant_id` (`vendor/rag/nlp/search.py:430-444`). That config then drives `vision_topk`, `candidate_k`, the score threshold, quantization, the search stages, `global_prefetch_k`, `sparse_topk` and the visual-graph settings (`search.py:490-614`). The consistency gate (`search.py:439`) only requires the vision model id, sparse mode and sparse model to agree, so every other setting is free to differ between datasets. `check_vision_models` takes `configs[0]` in request order too. | Return rows in primary-key order in the adapter: `for pid in sorted(dict.fromkeys(pids))`. Order `configs` in `check_vision_models` the same way. Keep `kb_ids`, `kb_ids[0]`, `get_by_id` and the embedding choice in request order (the route's `kb`). Correct the `kbs` bullet in QUERY.md. Add a golden and a worker pin: two vision datasets with the same model but different `vision_topk`, ideally in two tenants, asked in both request orders. The S19 `limit` must follow the primary-key-first dataset both times. Optional: run a read-only `EXPLAIN` on production MySQL to settle the order production actually uses (plan v2.2: "production's order not observed"). | VERIFIED (Codex reproduced `vision_topk` 1 vs 20 with the real adapter and the vendored resolver) |
| 2 | Medium (Codex: High) | `vision_sidecar/canonical_query.py:551` (also `QUERY.md` "models" bullet) | The rerank model is built with `ci.model_key()`, which `canonical_index.py:615-618` documents as the embedding/vision key (`/run/secrets/model-api-key`). `JinaRerank` sends it as `Authorization: Bearer <key>` (`vendor/rag/llm/rerank_model.py:224`). Two failures follow. (a) A mounted embedding key is disclosed to the rerank endpoint, which is a different model service. (b) A reranker that needs its own key answers 401, and the fork swallows the failure into RRF order with code 0 (`search.py:2100-2115`, `2148-2153`). The ranking changes silently. | Give the rerank model its own key source: a separate secret file added to the audit hook's read list, or an empty key for Q1's keyless stub. Refuse a credentialed rerank until that routing exists. Update QUERY.md. | VERIFIED (code). Today's lab (local keyless runtime, no mount) is not harmed; the defect bites as soon as a key is mounted. |
| 3 | Low | `vision_sidecar/canonical_query.py:586-590` (`:310-312`) | Only `BoundaryError` is caught around `read_request` and `check_vision_models`. A `parser_config` value that is valid JSON but unhashable raises `TypeError` in the set comprehension at `:310`, for example a list in `vision_retrieval_id`. The exception escapes `handle()` into `main()`'s `except BaseException`: the worker emits `fatal`, exits 1 and is replaced (about 22 s and 1.5 GiB), and the same dataset kills the next worker as well. The fork evaluates the same expression inside the route's `try` (`search.py:436`) and answers code 100 for that one request. | Catch `Exception` in the validation block and answer an `error` frame there (fork parity), or a `boundary` frame. Never let request-specific data reach the fatal path. | VERIFIED (code path). The vision predicates themselves are total (`vision_rag.py:124-125`, `258-267`); only the set membership can raise. |
| 4 | Low | `vision_sidecar/canonical_query.py:492`, `:548`, `:551` | `ci.model_key()` turns an unreadable mounted secret into `BoundaryError("model_key")` (`canonical_index.py:603-612`), and `BoundaryError` subclasses `Exception` (`canonical.py:31`). Inside `get_vision_model_config_by_name` it is raised within the fork's `except Exception` at `search.py:445-454`, so the answer silently becomes text-only. In `retrieve()` it surfaces as `error: canonical.BoundaryError`, and Go would map that to the fork's code 100 rather than to a lab boundary. | Read the key once in `Worker.__init__`, so an unreadable secret is fatal at start-up, and pass the value to the adapters. Alternatively raise `SideEffectDenied`. | VERIFIED (code). Needs a key file that exists but cannot be read. |

## Answers to the review questions

- **Vendored core run unchanged / substitutions.** The core really is unchanged: `Dealer.retrieval` and `retrieval_by_children`
  run as vendored, and `Worker.retrieve` passes the same positional and keyword arguments as `chunk_api.py:550-574`.
  The following were substituted, and none of them is purely a side-effect adapter:
  - `rank_feature=None` instead of `label_question(question, kbs)`. This is correct only without tag KBs; tag KBs are refused, and
    `ForkPinTests` pins the equivalence.
  - `tenant_ids` sorted instead of `list(set(...))` (F-Q-10, recorded).
  - `trace_id=""` (`search_id` is refused).
  - `get_by_ids` row order (finding 1). This is the one substitution that changes computation without being recorded.
  - Vision lookup by name answered from Go's config, and `lookup_error` turned into `LookupError`. Both are swallowed exactly as the fork swallows them.
- **Settings contract (plan v2.1 Q1-2).** Matches. `configure()` sets `DOC_ENGINE_QDRANT=True`, the start frame's
  Qdrant triple (validated against production's exact values), one process-wide `Dealer` on the token-routing
  connection, `STORAGE_IMPL` = `ObjectReader`, `kg_retriever=None` and a denying `docStoreConn`. `init_settings()` is
  never called, and none of the module-default settings read in the reachable path matters to the admitted scope:
  `FACTORY_LLM_INFOS` is read only in model resolution, which is Go's. `SettingsMutationTests` pins each value.
- **`isolate("query")` security.**
  - A request cannot widen the allowlist. `allow_endpoint` is called only in `main()` from the start frame,
    `read_request` checks every model endpoint against `self.allow`, and nothing reachable from a request touches `_RESOLVE_ALLOW` or `_CONNECT_ALLOW`.
  - The environment is cleared, `RLIMIT_CORE` is 0, `RLIMIT_FSIZE` is set and `oom_score_adj` is 1000. By design (plan v2) there is no alarm and no `RLIMIT_CPU`.
  - Secrets are read only from `/run/secrets/model-api-key` (see findings 2 and 4).
  - Redis is inert, and `Worker.__init__` fails start-up if Redis answers `is_alive`. peewee `connect` and `execute_sql` are denied. Only the start-frame endpoints are reachable over the network.
- **GatewayRefused.**
  - It is a `BaseException`. The reachable core has no `except BaseException` and no bare `except` (grep over `search.py`,
    `qdrant_conn.py`, `base64_image.py`, `vision_rag.py`, `vision_sparse.py`, `llm_service.py`, `misc_utils.py` and the rerank/embedding models).
  - `thread_pool_exec` is sequential and joins its executor (`misc_utils.py:245-260`), so no stray thread can outlive a request and carry the next request's token.
  - The worker stays usable: every refusal test is followed by a golden T1 answer on the same process.
  - Backend errors are not converted. A non-marker 403 or a 500 stays an ordinary error, and `test_backend_failure_at_a_swallow_site_stays_fork_behaviour` covers this.
- **Error frame and the `boundary` form.** They match QUERY.md. The R6 fields keep `code` typed. `boundary` is a lab-only
  answer that Go must fail by name, which is Q1-d's responsibility. Finding 4 is the one path where a lab boundary arrives as an `error` frame.
- **Cross-request state.**
  - `_BOUND` is cleared in a `finally`.
  - `Dealer._doc_exists_cache` holds plain existence booleans for 120 s, exactly as the fork does. Its doc ids come from chunks the token-scoped gateway already admitted, so the cache leaks nothing.
  - `vision_sparse._CACHED_MODELS` holds only the one admitted SPLADE model.
  - No other module or instance cache was found in `search.py`, `query.py` or `qdrant_conn.py`.
  - Condition to pin in Q1-d: the cache stays correct only while Go's `/documents/exists` answers plain existence (F23). A token-scoped "absent" would leak across users for 120 s.
- **Deviations.**
  - `params.top` refused: correct, because the route never passes `top`.
  - `models.vision.lookup_error`: matches the fork's swallow at `search.py:448`. `check_vision_models` still requires `sparse` to equal the dataset's sparse settings, although the fork never reaches the sparse lookup after a failed vision lookup. Q1-d must send it anyway.
  - Sorted `tenant_ids`: recorded as F-Q-10.
  - `get_by_ids` order: see finding 1. The worker should apply primary-key order itself in the adapter. Go supplies the rows, but the frame's `kbs` order is already spent on `kb_ids`, and the fork's `IN` has no `ORDER BY`. The lab pins primary-key order.
- **Golden parity by coincidence?** No test passes on wrong behaviour, but the row order is untested:
  - "T2" and "T2 order reversed" are text-only, and row order has no effect there because the tenants arrive pre-sorted and `search.py:1077` builds a dict.
  - "F-Q-4" is inconsistent, so it answers text-only.
  - "team + children" is text-only.
  - The fake world has no pair of datasets that share a vision model, so no current fixture can exercise finding 1.
- **Index-mode regressions.** None. `read_vision_model_config`, `install_model_construction` and
  `qdrant_connection(transport=None)` are line-for-line moves. For non-query modes `isolate()` keeps the same limit
  and alarm order and now names unknown modes (`isolation_mode`). Codex re-ran 64 index/vision tests green.
- **Test realism.**
  - `Worker.retrieve` is a transcription of `chunk_api.py:531-582`, not the vendored route itself. It is tied to the vendored route through the goldens, which `test_retrieval_goldens.py::test_goldens_are_what_the_vendored_route_answers` regenerates, so drift is caught for every covered parameter. Codex confirmed the argument mapping matches.
  - The fake gateway's world is a copy of the generator's world. The golden diffs make any divergence fail loudly.

## Verified clean
Settings contract, allowlist handling, refusal propagation and worker reuse, backend-error passthrough, R6 error frame,
`params.top` refusal, `rank_feature=None` pin, cross-request state (given F23), index-mode helper extraction.

## Tests touched
`vision_sidecar/test_canonical_query.py` (new, 44 tests). Codex re-ran these 44 and 64 index/vision regression tests in network-isolated read-only
containers: all green. No test covers finding 1, 2, 3 or 4.

## Verdict
SHIP WITH FIXES (Codex: DO NOT SHIP). Fix finding 1 and add its pin before Q1-d builds on the row contract. Fix finding 2
before any rerank key is mounted. Findings 3 and 4 are small hardening changes in the same file.
