# Review — slice Q1-a2 (`fde1b9267`): fork `/retrieval` goldens and scroll continuation

Reviewer: codex gpt-6.1-sol (profile: default), findings verified and extended in-model (Claude). Scope:
`git show fde1b9267` (generator, test, 143-case golden, fixtures, `inventory_probe.py --paginate`,
`q1a/continuation.md`, F-Q-12). Codex regenerated the goldens in the lab image (`--network none`): 143/143 cases
equal; `git status` clean afterwards. No file under `vision_sidecar/vendor/` changed.

## Findings

| # | Sev | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | `vision_sidecar/harness/gen_retrieval_goldens.py:756-766,809-813,1120-1131` | The generator replaces the model resolvers (`get_model_config_by_id`, `get_model_config_from_provider_instance`, `resolve_model_config`, `get_vision_model_config_by_name`, `get_tenant_default_model_by_type`) with fixtures that never fail; the exception cases inject synthetic `RuntimeError`s. No golden records the fork's real model-resolution failures, which plan v2.1 Q1-1 (R6, `gate_q1_plan_v2_1.md:43-45`) requires Go to reproduce "pinned per site". Scenario (Codex, injected at the same boundary): a disabled embedding model makes the fork answer HTTP 200, code 100, `LookupError('TenantModel id=<id> is disabled.')` (`tenant_model_service.py:633`); a Go shell answering anything else passes the current goldens. Same for unsupported type (`:635,637`), provider missing (`:641`), provider not owned/joined (`:648`), instance missing (`:652`), legacy type mismatch (`:630`), name not found (`:608`). | Keep the resolvers vendored-and-running; fixture their reads instead (`TenantModelService.get_by_id`, `TenantModelProviderService.get_by_id`, `TenantModelInstanceService.get_by_id`, `_get_legacy_model_config_by_id`'s reads) and add one case per reachable `LookupError` site (embedding via `_resolve_kb_embedding_model_config`, rerank via `resolve_model_config`). | VERIFIED |
| 2 | Medium | `vision_sidecar/harness/gen_retrieval_goldens.py:721-722` | `fx_get_by_ids` returns rows in request order and keeps duplicates; the real `CommonService.get_by_ids` (`common_service.py:322-333`) is `WHERE id IN (...)` without `ORDER BY` (deduplicated; InnoDB PK scan gives id order in practice). `kbs` order is visible in `Datasets use different embedding models: [...]` (`knowledgebase_service.py:93`). The golden "mixed embedding models" sends `[KB1, KBE]`, which equals id order only by coincidence (`c0ffee01…` < `c0ffee08…`). Scenario: a Go shell that keeps request order (plan v2.1: "Dataset ids keep the request's order") passes this golden but answers `[KBE…, KB1…]` where production lists them in row order. | Make the fixture faithful (dedupe, sort by id) or mark that message's list order non-exact and record the unordered list as a fork defect; add a `[KBE, KB1]` case and a duplicate-id case. | SUSPECTED (production row order not observed) |
| 3 | Medium | `vision_sidecar/harness/gen_retrieval_goldens.py:1026-1039` | Validation-order coverage misses the empty-question early return: the fork returns `code 0, {"total":0,"chunks":[],"doc_aggs":{}}` at `chunk_api.py:431-432` **before** `document_ids` type/ownership, `meta_data_filter`, and every numeric/boolean check (`:437-529`). No case combines an empty question with a later invalid field, so a Go shell that validates all fields first passes every golden yet answers code 102 where the fork answers 0. | Add e.g. `Q(question="", document_ids="x")`, `Q(question=" ", similarity_threshold="x")`, `Q(question="", meta_data_filter="auto")`, `Q(question="", document_ids=[D3])`. | VERIFIED |
| 4 | Medium | `vision_sidecar/harness/gen_retrieval_goldens.py:1032-1066` | Numeric parameters are pinned only for ints and non-numeric strings. The fork's acceptance is Python `int()`/`float()`: numeric strings (`"5"`), floats truncated (`page_size: 2.9` → 2), booleans (`true` → 1 / 1.0), a string `"101"` page_size raising the pre-try `ValueError`, `"nan"`/`"inf"` thresholds accepted (`pagination_utils.py:23-44`, `chunk_api.py:486-517`). Go's JSON number/string handling differs on each; none is pinned, and the Go shell is pinned only against this file. | Add cases for `page`/`page_size`/`knn_top_k`/`knn_num_candidates`/`rerank_candidates_count` with `"5"`, `2.9`, `true`, `-1`, `"101"`, and `similarity_threshold`/`vector_similarity_weight` with `true`, `"nan"`, `"1e-1"`. | VERIFIED (fork code read; cases absent) |
| 5 | Low | `vision_sidecar/harness/gen_retrieval_goldens.py:741-745,99-103` | The invite-role and disabled-tenant denials pin a Python re-implementation of `get_joined_tenants_by_user_id` (`user_service.py:234-241`), not the fork's query; plan v2.1 Q1-1 says "Goldens pin invite-role and disabled-tenant denials". The predicate matches the source and the limitation is disclosed in `world.joined_tenants_rule`. A disabled **membership** (`user_tenant.status = 0`, role normal, valid tenant) has no row and no case. | Run the vendored peewee query against an in-memory SQLite bound to `Tenant`/`UserTenant` with fixture rows (removes the emulation), or amend the plan text to "pins the emulated predicate"; add a status-0 membership + team KB case. | VERIFIED |
| 6 | Low | `vision_sidecar/harness/gen_retrieval_goldens.py:1156-1159` | Vision success coverage is narrower than the inventory: no vision + `document_ids` case (the read gateway's `doc_id` scope on vision collections, plan Q1-4), no per-KB-only / legacy-only collection presence (the store always holds both, `:210-217`), no `vision_search_stages: 3` (inventory V3) and no grounding gate (V4). | Add these four cases (V3/V4 already exist as inventory branches). | VERIFIED |
| 7 | Low | `docs/develop/audits/go_query_seam_20261008/gate_q1_plan_v2_1.md:40-41` vs golden "in-try index_not_found_exception" | The plan's error-frame mapping lists `index_not_found_exception` → code 100 fixed text; from this route that branch of `server_error_response` (`api_utils.py:150-151`) is unreachable because the route's own `"not_found" in str(e)` check (`chunk_api.py:599-600`) fires first (golden: code 102, "No chunk found! Check the chunk status please!"). The golden is right; Q1-d must follow it, not the plan text. | Amend the plan line when Q1-d starts. | VERIFIED |
| 8 | Low | `vision_sidecar/harness/gen_retrieval_goldens.py:66,686`; `testdata/q1_retrieval_fixtures/*.json` | Header "synthetic world (no production data)" is inaccurate: `tcm_kb_parser_config.json` is a production KB's settings (production tenant-model UUIDs in `llm_id`, `artifact_enrichment_vlm_model`; raptor prompt) and the collection-info files carry production statistics (`points_count` 572929). No credentials or document content. The three files are byte-identical copies of `q1a/fixtures/` (already committed), so two copies can drift. | Reword the header ("production schema/settings, read-only, no content"); record provenance next to the testdata copy or have the probe read the testdata copy. Acceptable to keep. | VERIFIED |
| 9 | Low | `vision_sidecar/test_retrieval_goldens.py:22-33`; golden `determinism` | The determinism claims (reverse order byte-identical; seeds 1-14 differ only in `exact:false` cases) are prose in the golden; the test runs seed 0 forward only. `test_committed_goldens_cover_the_required_rows` only reads JSON but is skipped outside the lab runtime. | Add a `--reverse` regeneration (and optionally one other seed comparing only `exact:true` cases); move the JSON-only test out of the `skipUnless`. | VERIFIED |
| 10 | Low | `vision_sidecar/harness/gen_retrieval_goldens.py:946-949,985-986` | Only the no-`Authorization`, no-session path is recorded; invalid beta/JWT/API-token headers (`api/apps/__init__.py:159-228`) are not. Plan v2.2 Q-N4 asks for one unauthenticated golden, so this meets the plan, but the Go shell's token-failure answers have no fork reference. | Optional: fixture `APIToken.query`/`UserService.query` to empty and add an invalid-token case. | VERIFIED |
| 11 | Low | `docs/develop/audits/go_query_seam_20261008/q1a/continuation.md` rule 1 | "`with_vector` … `false` on every read-path scroll" generalizes two measured sites; `with_vectors` follows `need_vectors = requested_vector_field is not None` (`qdrant_conn.py:1367-1368`), i.e. the caller's select fields. The operative rule ("same `with_vector` as the first request") is correct; the gateway must not hard-code `false`. Rules 1-3 otherwise match `_iter_scroll_points` (`:758-785`) and `_retry` (`:948-958`) wrapping the whole `_scroll_points` list (`:1493`). | Reword the parenthetical as an observation. | VERIFIED |
| 12 | Low | `docs/develop/go_migration_execution.md` | No checkpoint entry for Q1-a2 / F-Q-12; `vision_sidecar/README.md` does not list the new test. | Add the checkpoint line with the next docs commit. | VERIFIED |

## Replaced crossings (complete inventory, Codex + verified)

Side-effect adapters (I/O only): `socket.socket.connect` guard; peewee `Database`/`DB` `connect`/`execute_sql`/
`is_closed`/`close`; inert Redis (`get`, `set`, `exist`, `set_obj`, `mget`, `delete`, `is_alive`,
`get_or_create_secret_key`); `STORAGE_IMPL.get`/`obj_exist`; `KnowledgebaseService.get_by_id`, `list_documents_by_ids`,
`DocumentService.get_by_ids`, `SearchService.get_detail` (returns `None` where the fork returns `{}`; equivalent at
`chunk_api.py:405`), `TenantLangfuseService.filter_by_tenant`, `get_composite_model_name_by_ids` (same skip-unresolved
contract as `tenant_model_service.py:887-906`), `peewee:Knowledgebase.get_by_id`; write guard
`TenantLLMService.increase_usage_by_id` (never reached: consistent with v2.2 usage accounting).

Computation substituted:
- Model resolution (finding 1): the five `tenant_model_service` resolvers, incl. status/type checks, provider-ownership
  check (a second consumer of `get_joined_tenants_by_user_id`), legacy fallback, `split_model_name`.
- `TenantService.get_joined_tenants_by_user_id`: re-implemented predicate (finding 5).
- `KnowledgebaseService.get_by_ids` row order/duplicates (finding 2).
- Model stubs (`TenantLLMService.model_instance`, `vision_sparse.get_vision_sparse_model`; embedding, vision, rerank,
  chat, SPLADE): declared, required offline. Consequence: F-Q-4's golden shows text-only fallback but cannot show which
  vision model would have been used.
- Qdrant ranking: the fake evaluates filters but scores by position (tenant B −0.01); goldens pin the route and core
  under that store, not ranking parity (the plan's oracle covers that).

Everything else (route body, decorators, decoding, error handlers, teardown, `KnowledgebaseService.accessible`,
`DocMetadataService.*`, `Dealer`, connector) runs vendored and unchanged; any other crossing raises `Unmapped` and exits 2
even when a fork site swallows it (~1,018 wrapped service methods).

## Verified clean

- Auth (Q-N4): `golden_auth_fixture` sets only `g.user`; `_load_user(None)` returns it (`api/apps/__init__.py:151-155`),
  `login_required` (`:262-281`) and `add_tenant_id_to_kwargs` (`api_utils.py:243-253`) run unchanged. Unauthenticated:
  no header → `_load_user_from_session` → no `_user_id` → `QuartAuthUnauthorized` → 401/401, also before body decoding.
  No other `before_request` hook exists in the vendored app.
- `KnowledgebaseService.accessible` (`knowledgebase_service.py:571-592`) passes through; the join fixture's predicate equals
  `user_service.py:234-240`.
- meta_data_filter table of plan v2.2: every row has a golden (absent/null/{}; disabled ± document_ids; manual ± match;
  auto; semi_auto; unknown ± document_ids; missing method; string/list → pre-try `AttributeError`; precedence of
  `metadata_condition`; position vs document ownership and thresholds).
- Refused fields: each has the fork's answer and at least one position case. Consumer caveat: these goldens record the
  fork's non-refusing answer, so Q1-d needs an explicit deviation table rather than "assert every pair".
- Exceptions: in-try `not_found`, 401 by code and by text, generic, rerank resolution, document-existence read, dataset
  vanished; pre-try `ValueError` and accessible failure; app handler selection recorded in `error_handlers`.
- R7 items: `label_question` (tag KB case), children substitution (T8), `pop("vector")` (no chunk carries `vector`), key
  mapping, group panels (T9), vision fusion and rerank, legacy-collection duplicate ids (V1).
- Determinism: re-exec under `PYTHONHASHSEED`, per-case store/connection/`Dealer` rebuild, sorted ASCII output; the test
  diffs every case including `exact:false` ones (the flag suppresses nothing on the Python side).
- Continuation (R12): `--paginate` fake orders by id, inclusive offset, `next_page_offset` of the next page; chain check
  compares the full body minus `offset`.
- Tier: `skipUnless(LAB_RUNTIME)` matches the existing sidecar fork-oracle tests (`test_canonical_index_vision.py:773`,
  `_toc.py:515,782`, `_chat.py:614`); AGENTS.md's build-tag tiers govern Go tests. No external service is contacted.
- Hygiene: nothing under `vendor/`; 408 KB added in total; no secrets. Amended L1: nothing vendored edited; no
  `ragflow_p1` import or mount.

## Tests touched

`vision_sidecar/test_retrieval_goldens.py` (new, lab runtime only). Codex rerun in the lab image: both tests pass,
143/143 regenerated cases equal.

## Verdict

**SHIP WITH FIXES.** Nothing blocks Q1-b. Before Q1-d consumes the file: findings 1, 3, 4 (missing cases the Go
shell would otherwise pass while diverging) and 2 (fixture order). Findings 5-12 are Low.
