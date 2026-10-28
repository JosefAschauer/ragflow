# Review: fset4_enumeration.md (r1)

Reviewer: codex gpt-6-astra (profile: default), findings checked against the code and extended in-model. Map (C = Codex
finding number): F1=C1, F2=C2 (High->Medium), F3=C3, F4=C8 + in-model, F7=C7, F12=C6 (Medium->Low), F13=C4 (Medium->Low),
F14=C5 (Medium->Low); in-model: F5, F6, F8, F9, F10, F11, F15. Codex left the tree unchanged: `git status --short` differs
from the start only by this file and by files other sessions added or committed meanwhile; `.pyc` count under
vision_sidecar/ unchanged (22).

## Impact checked

- `UpdateForkDataset` (codegraph callers): handler `DatasetsHandler.UpdateDataset` (internal/handler/dataset.go:426, diverted at
  :442 by `ForkSettingsMode()`, which is true for every dataset on the qdrant engine, fork_routes.go:35-37); test fake
  fork_settings_test.go:41.
- `updateForkDatasetPass` (codegraph callers): `UpdateForkDataset` (fork_routes.go:379) and `updateForkDatasetVision`
  (fork_vision_settings.go:262 and :275). On the vision path the pass runs **three** times (see F1).
- `CheckEmbedding` (codegraph callers): route POST /:dataset_id/embedding/check (router.go:363) -> handler dataset.go:930
  -> service embedding.go:40; `sampleRandomChunksWithVectors` has the one caller embedding.go:78.
- `ResolveInfo` (codegraph callers): fork_routes.go (create :208, update :526), update.go:276, crud.go:153,
  embedding.go:285 (`verifyEmbeddingAvailability`), chat/openai paths (not knowledgebase writers).
- `NewEmbeddingModel` (codegraph callers): 16 callers, all retrieval/ingestion/test; on the check path only embedding.go:65.
- Writers of `knowledgebase.embd_id`/`tenant_embd_id` (grep for literals + reads, then codegraph callers of each DAO
  method): fork_routes.go:530-531 (update), fork_routes.go:200-213 (create), update.go:282-283 (non-fork update, unreachable
  on qdrant), dao/kb.go:136 `Update` (no callers), dao/kb.go:140 `UpdateByID` (one caller, metadata.go:179, parser_config
  only), dao/model_migration.go:117 (versioned, once). Not knowledgebase writers: tenant.go:314 (tenant defaults),
  skill_search.go:180 / skill_space.go:396 (search/skill tables), memory.go:643-660 (memory table), admin/service.go:1321
  (new tenant row). Provider routes (router.go:550-571): `AlterProviderInstance` (model_service.go:1857) renames an
  instance and rewrites its base_url but never touches knowledgebase; no rename/delete cascade rewrites embd_id.
- Lab data (read-only SELECTs on ragflow-go-stack-mysql-go-1, 2026-10-28): every tenant has exactly one embedding
  tenant_model (18ae…: `2c388462…` HuggingFace/default; b6d5…: `371717c0…` HuggingFace/jina-runtime); both instances'
  extra is `{"base_url":"http://model-egress:18080"}`; tenant_llm has 0 rows; 3 of the 15 datasets with chunks are vision
  datasets (fork_dataset_profile.parser_config enable_vision_rag=true: 119fa2d4, 415b04a6, fb3d6b9e).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | fset4_enumeration.md:57, :101; fork_routes.go:379; fork_vision_settings.go:262, :268-273, :275 | The vision path runs `updateForkDatasetPass` **three** times, not twice: the first pass (fork_routes.go:379), the first pass again under the tenant index lock (fork_vision_settings.go:262), the store steps (:268-273), then the held pass (:275). A guard placed in the pass encodes three times, and because the sampler is random the third pass can refuse **after** the vision store steps ran (the route then appends "the vision store steps already ran", :276-279), which the fork never does (its guard is above every store step). | Record the three calls, the lock/transaction boundary of each and the store steps between calls two and three. State as a design constraint: the verdict must be taken once, before the store steps, and not re-sampled in later passes. | VERIFIED |
| 2 | Medium | fset4_enumeration.md:96-98; fork tenant_model_service.py:495-516; model_factory.go:840-848 | "Equivalence not yet verified" hides a concrete resolver divergence. For the three stored lab shapes Go and the fork agree: `…@jina-runtime@HuggingFace` -> `371717c0…`, `…@default@HuggingFace` -> `2c388462…` (tenant 18ae has a real `default` instance), id `2c388462…` -> itself (get_by_id / `lookupTenantModel`); each equals the row's `tenant_embd_id`, so `model_changed` is false in both. But the fork falls back from a missing `default` instance to the sole active one (also for the two-part `model@provider` form); Go looks the instance up by name and fails. A b6d5 request with `jinaai/jina-embeddings-v4@HuggingFace` or `…@default@HuggingFace` is accepted by the fork (resolves to `371717c0…`, unchanged, row rewritten) and refused by Go at `verifyEmbeddingAvailability` (102 with Go's error text). API-only: the settings selector sends tenant_model ids (finding 9). | Replace the open item with the resolution matrix (3 stored shapes agree; fallback shape diverges, pre-existing availability divergence, not a guard defect); decide in the design whether F-SET-4 ports the fallback or records it in the register. | VERIFIED (code and lab rows) |
| 3 | Medium | fset4_enumeration.md:41, :69-74; fork dataset_api_service.py:2001, :2011; Go embedding.go:152, utils.go:319 | The verdict's precision is not enumerated. The fork averages **unrounded** sims and compares `round(mean, 6) >= 0.9`; Go rounds each sim to 6 places, then the mean to **4** (utils.go:319) and compares that. Mean 0.89996 is refused by the fork and passes Go. | Specify rounding and order as part of the target (and float32 numpy in the fork's cosine). | VERIFIED |
| 4 | Medium | fset4_enumeration.md:38-39, :72-73; fork dataset_api_service.py:1969-1982; Go embedding.go:111-121, :137 | Two error facts are wrong or missing. (a) The fork's `except Exception` covers the whole encode block, so **any** encoder failure (HTTP error, timeout, shape error), not only the dimension assertion, gives `(False, "Embedding failure. <e>")`, i.e. a PUT refusal with that reason (102); Go returns 500 for encoder errors. (b) Go's dimension message **does** carry "Embedding failure. The dimension …" (embedding.go:137, 102); "without the 'Embedding failure.' path" is only true for non-dimension errors. | Restate: dimension mismatch matches; encoder errors differ (fork 102 refusal with reason, Go 500). In the guard an encoder outage refuses the change. | VERIFIED |
| 5 | Medium | fset4_enumeration.md:34, :81, :101 | The sampler's cost through the gateway is not quantified, yet it decides placement. The count search and each of the five sample searches are a full scroll of the dataset (`_iter_scroll_points`, batch 256, `with_payload: true`, `_scroll_points` materialises the list; search :1636-1652). For 415b04a6 (chunk_num 41750) that is about 6 x 164 = 980 scroll pages with full payloads, plus five S17 reads and the encodes, per guard run (x3 on the vision path, finding 1). | Add the per-dataset page count (from the text-collection point count, not chunk_num) and say it rules out running the check inside the row-lock transaction. | VERIFIED (code); page count SUSPECTED (computed from chunk_num, collection not counted) |
| 6 | Medium | fset4_enumeration.md:75-78, :89-98 (missing) | The lab has no real model change through a tenant_model or the catalog, so the guard's pass verdict cannot be exercised without a fixture. Each tenant has exactly one embedding tenant_model (18ae: `2c388462…`, b6d5: `371717c0…`), tenant_llm has 0 rows, Go's HuggingFace, OpenAI-API-Compatible and VLLM catalogs list no embedding model (conf/models/*.json), and the TEI short-circuit is off (no `COMPOSE_PROFILES`/`TEI_*` in ragflow-go-app-api-1). The only `model_changed = true` path is the Go-only `@Builtin` acceptance (F15). | Record it and name the fixtures: a second jina-v4 instance on the same runtime (pass cell, sims near 1) and a refusal cell (scripted encoder or different dimension; no live model calls without OK). | VERIFIED (read-only SELECTs, catalogs, container env) |
| 7 | Medium | fset4_enumeration.md:83-85; fork_routes.go:330-350, :368-370; web/src/pages/dataset/setting/hooks.ts:91-106 | The UI flow stops short. The settings page's save keeps only component-scoped (`:`) parser_config keys, and the fork PUT refuses any body whose parser_config holds one, before validation and before the embedding block (`errForkSettingsPage`). A UI save with parser_config is refused today regardless of the guard, so the guard is reachable through the API only until the frontend gate lands. | Trace selector -> check -> save transform -> PUT and list the frontend gate as an acceptance dependency (the PUT guard is the backstop only once the page can save). | VERIFIED (code); whether every lab form carries `:` keys SUSPECTED |
| 8 | Medium | fset4_enumeration.md:87-94 (option A) ; canonical_query.py:48-51, :541-543 | "Verbatim fork code" for option A cannot run unchanged in the query worker: `check_embedding` calls `KnowledgebaseService.accessible`/`get_by_id`, `verify_embedding_availability` and `resolve_model_config` (twice), and the worker denies `resolve_model_config`, `get_model_config_by_id` and `get_model_config_from_provider_instance` by name (DENIED_LOOKUPS). The registry's delegations are registered by the retrieval route and answer mode only (route.go:616, chat_fork.go:166-181, per the F-Q-10 review's impact section; not re-read this session). | List what Go must answer through the frame (kb row, requester availability verdict, owner-tenant resolved config of the **candidate** model, not the dataset's) and the new worker operation and delegation kind, beside the one new Qdrant shape. | VERIFIED |
| 9 | Low | fset4_enumeration.md:83-85; web/src/components/model-tree-select.tsx:82-87; use-knowledge-request.ts:366-379 | Missing wire facts: the selector's option value is the **tenant_model id** (`m.model_id ||` composite), and every save sends `embedding_model` (the GET returns raw `kb.EmbdID`, dataset/utils.go:37/:54). So a UI change on a name-stored dataset (24 b6d5 rows) arrives as an id: `embd_id != kb.embd_id` is true and only the `tenant_embd_id` half keeps `model_changed` false. Both halves are load-bearing in the lab. | Add the UI shape (id) to the matrix of finding 2. | VERIFIED |
| 10 | Low | fset4_enumeration.md:18-19; fork tenant_model_service.py:681-702; fork_routes.go:525-528 | `resolve_model_id` raises `LookupError` (except TEI, which returns None and compares as "None"); the guard does not catch it, so the fork answers `{"code":102,"message":"Internal server error"}` when availability passed by another path (legacy tenant_llm) but the provider-instance lookup fails. Go swallows the `ResolveInfo` error and writes `tenant_embd_id` NULL. Unreachable in the lab (tenant_llm empty). | Record as a fork shape; the design states how Go's `model_changed` treats an unresolved id (fork: request fails). | VERIFIED |
| 11 | Low | fset4_enumeration.md:40 | `match_mode` is the last **valid** sample's (skipped no_text/no_stored_vector samples do not reset it), and it only reaches the public route's data, not the PUT refusal. | Reword. | VERIFIED |
| 12 | Low | fset4_enumeration.md:69-74; fork dataset_api_service.py:1950; Go embedding.go:70-76 | Public-route input difference: fork `check_num: 0` samples nothing and refuses ("No embedded chunks…"); a negative value raises (`random.sample`) -> 102 "Internal server error"; Go maps `<= 0` to 5. The PUT guard passes no check_num, so only the check route is affected. | Add to the Go-vs-fork list. | VERIFIED |
| 13 | Low | fset4_enumeration.md:59-62; dao/model_migration.go:1450-1470, :1525-1538 | The migration back-fill resolves `tenant_embd_id` without the instance (lookup key tenant, model, provider, type; then a first-match loop over a Go map, nondeterministic) and has no chunk/profile exclusion, so "not a model change" is imprecise. Not reachable on the lab DB: `mysql_migration.database.version` = v1.0.0-rc2 (> v0.27.2). | Say "version-gated, instance-insensitive, not reachable on the lab DB" instead. | VERIFIED |
| 14 | Low | fset4_enumeration.md:52-62 | Not enumerated: model-configuration mutations behind an unchanged `embd_id` (`AlterProviderInstance` model_service.go:1857 rewrites base_url, renames the instance, drops omitted models; `AlterModel`; provider/instance/model deletion) change or dangle the encoder of populated datasets with no knowledgebase write. The fork has the same paths unguarded. | List them as out of F-SET-4's scope with this reach evidence (the fork's guard covers the dataset PUT only). | VERIFIED |
| 15 | High | fset4_enumeration.md:52-58, :96-98 (missing); model_factory.go resolveProviderInstanceModel builtin branch (`@default@Builtin` / `@Builtin`); entity/models/builtin.go:172-174, :23-34 | Go admits **any** `<name>@Builtin` embedding ref: the builtin branch runs before the provider lookup and `GetBuiltinEmbeddingModel` always returns a driver (`NewBuiltinModel`, base URL `http://tei:80` by default), so `verifyEmbeddingAvailability` passes, `ResolveInfo` gives ModelID "" and the fork PUT writes `embd_id = <name>@Builtin`, `tenant_embd_id = NULL` on a populated dataset today. The fork refuses it at `verify_embedding_availability` (no TEI profile, no `Builtin` provider row, tenant_llm empty -> LookupError -> 102). Retrieval of that dataset then fails. With the guard, `model_changed` is true and the check runs a Go-native encoder against an unreachable host. | Add the row to F2's matrix (Go accepts, fork 102); the design either ports the fork's availability refusal for the builtin/TEI-off case (then F-SET-4 never sees it) or relies on the guard; record it in production_bug_register.md only if production shares it (fork: no). | VERIFIED (code; no PUT sent) |

## Verified clean

- Fork guard (dataset_api_service.py:800-824): falsy `embd_id` -> `kb.embd_id`; requester-tenant `verify_embedding_availability`;
  `get_by_id` first, then `resolve_model_id`; the AND rule with `str()` on both sides; `kb.chunk_num` counter; reason =
  `result["message"]` for the dict; message text; order after the name-duplicate check and before the pagerank refusal, the
  store steps (`_apply_vision_store_changes`) and the row write. `ensure_tenant_model_id_for_params` (update_dataset :716) sets
  `tenant_embd_id` earlier but the guard overwrites it, so it does not change the outcome.
- Wire: PUT refusal -> `get_error_data_result` (HTTP 200, code 102); check route (dataset_api.py:1457-1470) 0 / `code=10`
  with data / 102; `RetCode.NOT_EFFECTIVE = 10`, `DATA_ERROR = 102`.
- check_embedding: access then `get_by_id`, `embd_id` required, availability with the requester, encoder
  `resolve_model_config(kb.tenant_id, …)` + `LLMBundle(kb.tenant_id, …)` (owner); n = check_num default 5, `min(n, total)`,
  offsets from `range(min(total, 1000))`, `base_fields`, `get(cid, index, [kb_id])`, first `*_vec` key; text = joined
  `question_kwd` or `content_with_weight`, `_clean`; no_text before no_stored_vector; one `encode([title, txt_in])`;
  `max(cos(v1), cos(0.1 v0 + 0.9 v1))`; empty -> "No embedded chunks are available to compare."
- Qdrant semantics: no expressions -> scroll branch; filter `kb_id` match-any (from `knowledgebase_ids`, `_build_filter` :582-583)
  and `must_not available_int < 1` (:612-616; the enumeration's :611-615 is off by one); client re-check
  `_match_field_condition` treats a missing `available_int` as 1 (:484-495); exact total; missing collection ->
  `_empty_response` (no index -> total 0 -> empty sample). `get` returns `q_<dim>_vec` from `dense` for text collections.
- Encoder: `HuggingFaceEmbed` takes the runtime client for `jinaai/jina-embeddings-v4` with any base URL
  (`_JINA_V4_RETRIEVAL_MODEL_NAMES`, retrieval_runtime_profile.py:23-26); both lab instances have
  `base_url: http://model-egress:18080` and no profile, so all three ref shapes encode through `POST <root>/embed
  {model, inputs, mode: passage, task: retrieval}`. model-egress:18080 is a raw TCP forward to production's
  `jina-hf-runtime:8080` (docker/compose.go-egress.yml), reachable from the Go API (compose.go-app.yml:76). Go's HF client
  posts `{"inputs"}` to `http://model-egress:18080/hf-inference/models/jinaai/jina-embeddings-v4` (conf/models/huggingface.json
  suffix, huggingface.go:144-148) and parses an OpenAI `data[]` body: wrong path and payload, so "cannot reproduce" holds
  (the runtime was not called). The enumeration cites the client as "NewEmbeddingModel … huggingface.go:123-190"; that
  span is `HuggingFaceModel.Embed` (NewEmbeddingModel is types.go:280).
- Stored vectors are the fork's: lab ingestion encodes in the sidecar (CANONICAL.md, canonical_index.py), so option B needs an
  encoder port, as stated.
- Go engine: `DocEngine.Search` admits a `doc_id`-only filter (docengine.go:365), which is the probe's 500; `GetChunk`
  (docengine.go:495-529) already returns `q_<dim>_vec`, so option B needs only the Search admission, the text inputs and the
  encoder.
- Gateway (codex, re-read): the new shape is a text-collection scroll, must `kb_id` match-any, must_not `available_int < 1`,
  limit 256, `with_payload: true`, `with_vector: false` (readEnvelope, shapes.go), continuation by offset; the count and
  sample searches send the same body, so each is a chain restart (`restartChain`). S17 (`checkRetrieve`, shapes.go:903-923)
  is one id, payload, `with_vector: ["dense"]`, scoped on its answer, not tied to children retrieval: admitted for this use.
- Writers: only `UpdateForkDataset` writes `embd_id`/`tenant_embd_id` of an existing fork-profile row; non-fork
  `UpdateDataset` is unreachable on qdrant (`ForkSettingsMode` is the engine type); `KnowledgebaseDAO.Update` has no callers
  and `UpdateByID` writes parser_config only; admin, CLI, syncer and ingestion only read `embd_id` (admin/service.go:1321 is a
  new tenant row); no provider/instance rename or delete cascade writes knowledgebase.
- Requester vs owner: fork PUT resolves with the requester (`tenant_id`), Go's fork pass with `TenantID: tenantID`
  (the requester), same; the check encodes with the owner in both.
- Vision datasets (119fa2d4, 415b04a6, fb3d6b9e): the sampler reads only `ragflow_<tenant>` (text), in the fork and in Go;
  vision page vectors are not compared. Parity, no finding.
- Counter drift, both halves: a nonzero `chunk_num` with no points refuses ("No embedded chunks are available to compare.");
  a zero counter with points remaining skips the guard entirely (fork `if model_changed and kb.chunk_num`). The enumeration
  names only the first.
- Other engines: on ES/Infinity the Go check route works (its own differences listed in §2), and the non-fork
  `UpdateDataset` (update.go:262-283) writes `embd_id` with no chunk guard either; outside this fork-profile slice.
- UI: the selector calls the check after `field.onChange` when `chunk_count > 0` and reverts on any `code !== 0`.

## Tests touched (by the enumeration)

None (enumeration only). For the design: the shape table needs cells for findings 1 (three passes, refusal after store
steps), 2/9 (ref-shape matrix incl. id from the UI and the fallback shape), 3 (rounding boundary 0.89996), 4 (encoder
error), 6 (pass and refusal fixtures), 10 and 12; the existing Go tests of `CheckEmbedding` (internal/service/dataset) change
if the Go check is aligned.

## Verdict

SHIP WITH FIXES. The fork facts in §1 are correct apart from the error and precision details (F3, F4, F11). Before a design is
written from it, correct the pass count (F1), add the Go-only `@Builtin` acceptance (F15), replace the open resolution item with the matrix (F2, F9), and add the
sampler cost (F5), the lab's missing model-change fixture (F6), the UI save refusal (F7) and the worker-side lookups option A
needs (F8). Codex's verdict was DO NOT SHIP; downgraded because every item is a correction or addition to the enumeration and
none invalidates a fork fact the design depends on.
