# Gate Q1 — plan v2.1: amendments to v2 after review round 2 (2026-10-08)

Applies to `gate_q1_plan_v2.md`; review `review_gate_q1_plan_v2.md` (SHIP WITH FIXES, R1–R17). Each item names
the v2 section it replaces or extends. Unchanged: option B (Go route shell + the fork's retrieval core in a
long-lived worker), staging Q1/Q2/Q3.

## Q1-2 Worker — settings initialization contract (R1), budget (R14), imports (R16), refusal marker (R13)
- The worker never calls `init_settings()`. After `isolate("query")` and `lab_imports.activate` it sets, and a test
  pins each by mutation: `settings.DOC_ENGINE_QDRANT = True` for the process; `settings.QDRANT = {sparse_model: token,
  sparse_vocab_size: 2**32, text_index_tokenizer: multilingual}` (production `service_conf.yaml:51-53`, from a lab
  setting pinned to these values; query mode only — index mode keeps its `qdrant_sparse_config` refusal, F-Q-3
  state); one long-lived `Dealer` held for the process (so `_doc_exists_cache` survives as in the fork) whose
  `dataStore` is a token-routing `QdrantConnection` (each request binds its gateway token); `settings.retriever` =
  that `Dealer`; `settings.STORAGE_IMPL` = the object adapter; `settings.kg_retriever = None` (refused path). Pin:
  a vision dataset produces the S19/S20 and hybrid S2 shapes in the worker without `api.apps`.
- `isolate("query")` is lab code (`canonical_bootstrap.py`), not a vendored change; no L1 record (R13e).
- Imports, measured before slice Q1-b: `rag.utils.qdrant_conn`, `rag.nlp.search`, the core's lazy imports
  (`api.db.services.{knowledgebase,llm,document}_service`, `api.db.joint_services.tenant_model_service`). Not
  `rag.app.tag`: Go verifies every dataset has empty `tag_kb_ids` (non-empty is refused) and the worker passes
  `rank_feature` exactly as `label_question` returns for that case (`None`) — pinned against the vendored function
  (R16).
- Budget: 600 s is a **lab** computation budget (the fork's Quart timeout applies to sending, not computing; R14);
  the request deadline covers queue wait plus computation, pinned.
- Refusals surface through a wrapper **transport** on the worker's `QdrantClient` (no vendored edit): a gateway
  refusal carries a marker (status 403 + header `X-Lab-Refusal`), the transport raises `GatewayRefused(BaseException)`
  (the `SideEffectDenied` precedent); backend failures stay ordinary exceptions so the fork's `_retry` and swallow
  behaviour is unchanged (R13c,d). Q1-b tests raise it inside the qdrant-client/httpx stack at every swallow site of
  inventory §(d) and show the worker stays reusable.

## Q1-1 Go route shell — authorization (R2), meta filter (R3), errors (R6), goldens (R7), shell-side items (R16)
- Authorization: `KnowledgebaseDAO.Accessible`, corrected on 2026-10-08 to the fork's rule (valid KB; owner; else
  `team` permission and a `normal`, valid membership of a valid tenant — `TenantDAO.GetJoinedTenantsByUserID`), with
  `GetKBByIDAndUserID`/`GetKBByNameAndUserID` answering through it (lab fix of upstream Go, own commit and pins).
  Goldens pin invite-role and disabled-tenant denials.
- `meta_data_filter` (R3), evaluated at the fork's position (after `metadata_condition` precedence,
  `chunk_api.py:445`): any method other than absent/`disabled` → named refusal (manual and auto/semi_auto alike;
  manual needs the doc-meta store, auto needs a chat model). Method `disabled` or unknown: the fork sends
  `doc_ids=[]` and returns nothing (F-Q-11, recorded); the lab treats it as no filter (recorded deviation — a
  defect, not a working function, amended L1).
- Error frame (R6): the worker returns `{type, repr, str, code}` for an exception inside the route's `try`; Go applies
  the fork's mapping in order (`not_found` → 102 fixed text; 401/unauthorized → HTTP 401; `index_not_found_exception`
  → 100 fixed text; else 100 `repr`). Exceptions the fork raised from model resolution now happen in Go: Go reproduces
  the fork's reprs for each `LookupError` site reachable from `_resolve_kb_embedding_model_config` /
  `resolve_model_config` (pinned per site). Refusals take precedence; refusal texts never contain `not_found`, `401`
  or `unauthorized` (pinned).
- Goldens (R7): recorded through Quart's test client on the vendored app with fake Qdrant/MinIO endpoints and stub
  models (offline generator; the inventory probe already starts `api.apps` this way): request decoding variants
  (empty body, form content type, JSON string, JSON list), each validation message in the fork's order, pre-`try`
  exceptions (e.g. `page_size > 100` → HTTP 200 code 100 `ValueError(...)`), in-`try` exceptions incl. `not_found`
  and 401, each refusal at the fork's position, `label_question` before retrieval, children substitution,
  `pop("vector")`, key mapping. Go asserts every pair; the sidecar test re-generates and diffs.
- The embedding-agreement check incl. `get_composite_model_name_by_ids` and its silent fallback to raw ids
  (`knowledgebase_service.py:86-90`) is in the Go shell (moved from the worker adapter list).
- Dataset ids keep the request's order; the delegation carries tenant ids in a defined order (sorted). The fork
  orders them by `set()` hash (F-Q-10, recorded); goldens for team + children are marked non-exact (R15).

## Q1-3 Delegation — usage accounting (R11)
Usage accounting is a working production function (amended L1): the worker reports per request the token counts the
fork's `LLMBundle` would have recorded (embedding, rerank stub), and Go applies `used_tokens` as the single writer to
the same rows. Pinned.

## Q1-4 Read gateway — retrieve (R5), scroll continuation (R12), recheck (R8)
- `retrieve` (children parents): Go applies `kb_id` **and** `doc_id` scope to returned payloads before release;
  empty → empty (the fork falls back to the children); foreign → request fails; `with_vector: ["dense"]` admitted
  explicitly. Test: a parent in another document of the same dataset.
- Scroll continuation: the continuation shape (same filter, `offset` = the `next_page_offset` the gateway itself
  returned) is recorded with a paginating fake in Q1-a2 and admitted; acceptance covers a > 256-chunk document.
- "Epoch" dropped (R8): at release Go re-evaluates the authorization predicate for every dataset and the document set;
  expiry = the deadline; client disconnect → worker killed and replaced, request ends. Acceptance: revocation during
  a request fails the release.

## Scope — split deferred list (R11), mirrored defects (R17), lab data state (R10)
- Unused in production, refused by name: `toc_enhance`, `use_kg`, `keyword`, `metadata_condition`, response metadata
  enrichment, non-empty `tag_kb_ids`, `search_id`, `meta_data_filter` (any active method).
- **Used in production, deferred with a named restoration gate:** `cross_languages` (5 active dialogs; needs a chat
  model) → Q3.
- Mirrored and recorded: F-Q-4 (multi-dataset vision settings disagree → text-only, code 0) with a golden; `doc_aggs`
  over the candidate pool; duplicate chunk ids with a legacy collection.
- Lab-ingested datasets have empty text sparse vectors (index mode, = production's new-parse state, F-Q-3): their
  hybrid query ranks dense-only through RRF. The oracle covers migrated points only. When production's F-Q-3 fix is
  re-vendored, index and query mode change together.

## Oracle (R4, R9, R10)
Gated: (a) request bodies equal (fork's untouched bodies, before any oracle transform); (b) per-leg dense and vision
MaxSim ids/scores via oracle-only side queries on both sides; (c) the per-dataset vision collection's SPLADE leg (the
whole collection is exported: it holds one dataset); (d) core parity with **replayed backend responses**: the same
recorded Qdrant answers fed to the lab worker and to the host harness give equal responses (ranked ids, scores,
`doc_aggs`, rerank stub transcripts). Reported as drift, not gated: live fused ranks and rerank transcripts on the
exported text subset (collection-wide IDF). Exact search (R9): an oracle-only proxy transform sets
`params.exact=true` on every dense/multivector query and nested prefetch, applied after (a); the transformed bodies
are asserted on both sides; approximate-vs-exact recall reported.

## Fork defects recorded with this revision
F-Q-10 (tenant order by `set()` hash), F-Q-11 (`meta_data_filter` method `disabled`/unknown → empty result), F-Q-4
(now in Q1 scope). Earlier: F-Q-8, F-Q-9.

## Slices (updated)
Q1-a2 record the scroll continuation + Quart test-client goldens; Q1-b worker (`isolate("query")`, settings contract,
transport hook, token-routing connection, error frame); Q1-c Go gateway (scope, retrieve post-filter, continuation,
refusal ledger, release recheck), existence/object endpoints; Q1-d Go route shell (+ goldens, authorization, meta
filter rule, error mapping, usage), worker pool, refusals, networks; Q1-e rerank stub, export, harness, oracle.

## Invariants (corrected)
L29 as v2, with: settings contract, transport refusal marker, release recheck, usage written by Go. L1 amendment list:
none for Q1 (no vendored edit; `isolate("query")` is lab code). L14, L17, L22 as v2. Upstream-Go fix of
`KnowledgebaseDAO.Accessible` and the two lookups recorded as its own rebase item.
