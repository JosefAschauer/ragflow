# Review — Gate Q1 plan v2.1 (`gate_q1_plan_v2_1.md`, commit 1caea725c), verification round

Reviewer: codex gpt-6.1-sol (profile: default). Every Codex claim was re-checked in-model against the cited code;
items marked "in-model" were found during that check and are not in the Codex output. Read-only: no file other
than this one was changed, no cloud chat model was called (Codex is the reviewing model), no container was started.
Codex ran one offline probe of the extracted `apply_meta_data_filter` helper (stdlib only).

Scope: the v2.1 amendments against `review_gate_q1_plan_v2.md` (R1–R17) and `gate_q1_plan_v2.md`. Evidence read:
`q1a/inventory.md` + `inventory_probe.py`, `measurements.md`, `query_seam_map.md`; vendored `chunk_api.py:389-601`,
`api_utils.py:138-156`, `metadata_utils.py:183-282`, `search.py`, `qdrant_conn.py`, `sparse_vector.py`, `tag.py`,
`llm_service.py:143-340`, `tenant_llm_service.py:351-403`, `knowledgebase_service.py:571-621`, `user_service.py:225-241`,
`api/apps/__init__.py:151-275`; lab `canonical_bootstrap.py:148-300`, `canonical_index.py:500-590`, `canonical.py:31-35`;
Go `internal/dao/kb.go` (working tree, uncommitted diff), the 30 `Accessible` call sites;
`.runtime/vision/site-packages/qdrant_client/{qdrant_remote.py,http/api_client.py}`; production
`HEAD:common/metadata_utils.py` and `HEAD:api/apps/restful_apis/chunk_api.py` (read-only `git show`).

Paths: `P:` = `gate_q1_plan_v2_1.md` line, `V/` = `vision_sidecar/vendor/`.

## R-dispositions

| R | Status | Evidence | Reason |
|---|---|---|---|
| R1 | Resolved | P:8-15; `V/common/settings.py` (`DOC_ENGINE_QDRANT`, `QDRANT`); `V/rag/utils/sparse_vector.py:85-92`; `V/rag/utils/qdrant_conn.py:67,349`; `V/rag/nlp/search.py:425,1540`; `canonical_index.py:507-518,575-589` | Engine flag, sparse triple, one long-lived `Dealer` with a token-routing connection (the `canonical_index.qdrant_connection` pattern needs no `url` in `QDRANT`), storage adapter, `kg_retriever=None`; index mode's `qdrant_sparse_config` refusal kept. The retrieval core reads no `settings.docStoreConn` (grep), so leaving it unset is consistent. |
| R2 | Resolved (depends on an uncommitted change) | P:31-34; working-tree `internal/dao/kb.go` `Accessible` (owner, else `team` + `user_tenant` `status=1`, `role=normal`, `tenant.status=1`) and the two lookups routed through it; fork `knowledgebase_service.py:571-621`, `user_service.py:234-241` | The predicate now matches the fork's. At HEAD 1caea725c it is still the old rule: "corrected on 2026-10-08" is true only in the working tree. Land it as its own commit with the invite-role/disabled-tenant pins before Q1-d. It changes ~30 other Go callers (chat, documents, chunks, connectors, search); the plan records it as a rebase item, which is the right place. |
| R3 | Partial | P:35-39, 94; `V/common/metadata_utils.py:220-221, 223, 281-282`; `V/api/apps/restful_apis/chunk_api.py:445-466`; production `HEAD:common/metadata_utils.py:220` | Manual/auto/semi_auto get a named refusal at the fork's position. The `disabled` premise is wrong and the unknown-method rule contradicts itself: Q-N1, Q-N2. |
| R4 | Resolved | P:84-91; `V/rag/utils/qdrant_conn.py:617-639` | Gates moved to request bodies, per-leg side queries, the whole-collection vision SPLADE leg and replayed-response core parity; live fused ranks and rerank transcripts are drift. The per-dataset vision collection is `ragflow_<tenant>_<kb>_vision` (one dataset), so (c) holds. |
| R5 | Resolved | P:63-65; `V/rag/utils/qdrant_conn.py:1166-1189`; `V/rag/nlp/search.py:2889, 2908-2916` | `kb_id` and `doc_id` scope before release, empty stays empty, `with_vector: ["dense"]` admitted, same-dataset foreign-document test named. |
| R6 | Resolved | P:40-45; `V/api/apps/restful_apis/chunk_api.py:598-601`; `V/api/utils/api_utils.py:138-156` | Frame `{type, repr, str, code}` and the mapping order match the route (`not_found` first, then 401, `index_not_found_exception`, `repr`). Note for implementation: the fork tests `getattr(e, "code") == 401` with Python equality, so the frame must carry `code` typed (a string `"401"` does not match). |
| R7 | Resolved, one gap | P:46-51; `inventory_probe.py:928, 1579-1605`; `V/api/apps/__init__.py:151-275`; `V/api/utils/api_utils.py:243-252` | Decoding variants, pre-/in-`try` exceptions and refusal positions are listed. Gap Q-N4: the test client passes `@login_required`, which the probe never exercised. |
| R8 | Resolved | P:68-70 | "Epoch" dropped; release-time re-evaluation of the predicate, expiry = deadline, disconnect kills the worker. |
| R9 | Resolved | P:89-91; `V/rag/utils/qdrant_conn.py:617-639, 683-730` | Oracle-only transform on every dense/multivector query and nested prefetch, applied after gate (a), asserted on both sides. |
| R10 | Resolved | P:79-81; `canonical_index.py:507-518` | Lab-ingested = F-Q-3 state, oracle covers migrated points, index and query mode change together. |
| R11 | Partial | P:57-60, 73-76; `V/api/db/services/llm_service.py:197-222, 224-236, 272-285, 296-340` | `cross_languages` split out with a Q3 restoration gate. The usage-accounting amendment names the wrong calls: Q-N3. |
| R12 | Resolved | P:66-67, 98; `V/rag/utils/qdrant_conn.py:758-785` | Continuation recorded with a paginating fake, admitted only with the gateway's own `next_page_offset`, > 256-chunk acceptance. |
| R13 | Resolved | P:16, 24-28; `canonical.py:35` (`SideEffectDenied(BaseException)`); `qdrant_remote.py:211-235` (`**kwargs` reach `httpx.Client`, so a `transport=` hook needs no vendored edit); `api_client.py:132-136` | Analogy fixed, transport hook, refusal marker, backend errors stay ordinary exceptions, `isolate("query")` is lab code. Escape through the httpx stack stays a Q1-b test, as stated. |
| R14 | Resolved | P:22-23; `canonical_bootstrap.py:148, 177-193` | 600 s recorded as a lab budget covering queue wait + computation. `BUDGETS` has no `query` key yet and `isolate` still arms `alarm(wall)` + cumulative `RLIMIT_CPU` for every mode; v2 P:61-62 (drop both for query) still governs that and is not repeated in v2.1 — keep it in the slice. |
| R15 | Resolved | P:54-55; `V/api/apps/restful_apis/chunk_api.py:532`; `V/rag/nlp/search.py:2889, 2908` | Sorted tenant order in the delegation, F-Q-10, team + children goldens non-exact. |
| R16 | Resolved | P:17-21, 52-53; `V/rag/app/tag.py:123-143`; `V/api/db/services/knowledgebase_service.py:82-90` | `label_question` returns `None` when no KB has truthy `tag_kb_ids`; Go must use the same truthiness (`kb.parser_config.get("tag_kb_ids")`). Lazy imports listed; the remaining lazy imports (`rag.utils.vision_rag` is already top-level; `rag.visual_graph`, `rag.utils.patch_grounding`, `rag.utils.symbol_lexicon`) are reached only by `visual_graph_enabled`, grounding (F-Q-8, unreachable) and `symbol_domains` (the route never passes it) — measured transitively, not a gap. |
| R17 | Resolved | P:77-78, 94; `V/rag/nlp/search.py:435-441` | F-Q-4 mirrored with a golden. |

## Findings (new in v2.1)

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| Q-N1 | Medium | P:37-39, 94; `V/common/metadata_utils.py:220-221`; `V/api/apps/restful_apis/chunk_api.py:461`; production `HEAD:common/metadata_utils.py:220`, `HEAD:chunk_api.py:463` | v2.1 records method `disabled` as fork defect F-Q-11 ("the fork sends `doc_ids=[]` and returns nothing") and treats the lab's no-filter behaviour as a "recorded deviation". The fork returns early for `disabled`: `return list(base_doc_ids) if base_doc_ids is not None else None`, and the route passes `doc_ids or None`, so `disabled` means "unrestricted" (or the caller's `document_ids`) — the lab's no-filter rule is the fork's behaviour, not a deviation. Codex's offline probe: `disabled, None → None`; `disabled, ['doc-A'] → ['doc-A']`. Production corroborates: `{"method":"disabled"}` is stored on production dialogs (`query_seam_map.md:167`) and those chats answer. Round 2's R3 claimed `disabled` falls through to the `doc_ids = []` assignment (`metadata_utils.py:225`); it never reaches it, and v2.1 inherited the claim. Failure: a golden for `{"method":"disabled"}` expecting zero results, a fork-defect report to production that is false. | Remove `disabled` from F-Q-11 (P:37-39, P:94); `disabled` = fork behaviour, mirrored, golden with and without `document_ids`. F-Q-11 covers only an unknown/missing `method` with no `document_ids` (falls through to `doc_ids = []` at `metadata_utils.py:225`, returned at `:282`); with `document_ids` the fork returns them unchanged. | VERIFIED |
| Q-N2 | Medium | P:35-39 | The rule contradicts itself: P:36 refuses "any method other than absent/`disabled`", P:37-39 treats "`disabled` or unknown" as no filter. An unknown method gets a named refusal or unrestricted retrieval depending on which sentence the shell and the golden follow. | One exhaustive table: absent/falsy → no filter; `disabled` → fork (scope preserved); `manual`/`auto`/`semi_auto` → named refusal; unknown/missing method → decide (named refusal, recorded as the lab's answer to F-Q-11; or the fork's `[]`), with goldens for each, including a non-dict `meta_data_filter` (`.get` raises before the `try` → HTTP 200 code 100 via the app error handler). | VERIFIED |
| Q-N3 | Medium | P:57-60; `V/api/db/services/llm_service.py:197-222` (`encode_queries`), `:272-285` (`similarity`), `:224-236` (`encode_visual_query`), `:296-340` (`score_multimodal`, `score_visual_query_images`); `V/rag/nlp/search.py:507, 736, 1896, 2098` | (in-model) The amendment has Go write `used_tokens` for "embedding, rerank stub". In the fork's retrieval path text query embedding (`encode_queries`) and text rerank via `similarity` record no usage at all; usage is recorded only by `encode_visual_query` (vision query, `search.py:507`), `score_visual_query_images` (`:736`) and `score_multimodal` (`:2098`), each only when the model config carries an `id` (legacy `tenant_llm` row) and, for the vision query, `llm_factory != "Builtin"`. Failure: the lab increments `tenant_llm.used_tokens` on every text query, which production never does, and (as written) omits the vision-query increment production does make. | State the fork's exact set: vision-query encode and vision/multimodal rerank, guarded by `id` presence (and `Builtin` for the vision encode), written by Go to `tenant_llm.used_tokens` by that id; nothing for text embedding or text rerank. Pin each with a positive and a negative case (provider-instance config without `id` → no write). | VERIFIED |
| Q-N4 | Low | P:46-48; `inventory_probe.py:1579-1605` (calls the unwrapped body); `V/api/apps/__init__.py:151-230` (`_load_user` → `APIToken.query` / `UserService.query`); `V/api/utils/api_utils.py:243-252` | (in-model) "The inventory probe already starts `api.apps` this way" covers the import, not the request: through Quart's test client the route passes `@login_required` and `@add_tenant_id_to_kwargs`, which load the user from MySQL; the probe's ORM guard denies that, so every golden would be the 401/unauthenticated answer. | Name the auth fixture (e.g. a `before_request` that sets `g.user`, which `_load_user` returns first) and pin one golden that proves it ran (owner request → code 0). | VERIFIED (code path); fixture choice open |
| Q-N5 | Low | P:93-95; `docs/develop/audits/fork_defects_for_production.md` (only F-Q-3 and F-SET-8 present) | (in-model) "Fork defects recorded with this revision" — F-Q-4, F-Q-10, F-Q-11 (and the earlier F-Q-8, F-Q-9) are not in the production defect list. | Add them when the plan lands, with F-Q-11 corrected per Q-N1. | VERIFIED |

## Verified clean
- The error mapping order in P:41-42 equals `chunk_api.py:598-601` + `server_error_response` (`api_utils.py:138-156`);
  `index_not_found_exception` contains `not_found`, so the route's first branch catches it whenever `str(e)` carries it
  — mirrored by keeping the order.
- `QdrantConnection.__init__` reads `host`/`url` from `settings.QDRANT` and connects (`qdrant_conn.py:65-82`); the
  token-routing connection built like `canonical_index.qdrant_connection` (`object.__new__`, client on the gateway URL)
  does not, so the three-key `QDRANT` dict is sufficient.
- `common.settings` derives no other engine choice the query path reads: no `settings.DOC_ENGINE` string use in
  `rag/nlp`, `qdrant_conn.py`, `sparse_vector.py`, `vision_rag.py`, `vision_sparse.py`, the three services or
  `tenant_model_service.py`.
- The text-lexical readiness check (SQL migration state) on the read path, `search()` at `qdrant_conn.py:1375-1377`,
  is reached only with a `text_lexical` sparse expression, i.e. `emb_mdl=None` (`search.py:1497-1509`); `/retrieval`
  always passes an embedding model. The other call sites are write paths (`create_idx` :987, `insert` :1558-1562,
  `update` :1596-1598). The worker needs no migration-state adapter.
- `label_question` (`tag.py:123-143`) returns `None` for empty `tag_kb_ids` without touching Redis or the ORM.
- Codex ran with `-s read-only` and its transcript contains no edit. `git status --short` after both runs also shows
  four further modified test files (`internal/{agent/component/production_chain_fixes_test.go,handler/document_test.go,
  service/dataset/tags_aggregate_test.go,service/document/document_test.go}`, mtimes 10:09-10:12 UTC, fixture updates
  for the `Accessible` fix: tenant rows, role `normal`); `document_test.go` changed after both Codex runs had ended, so
  these are the invoking session's edits, not the reviewer's. Not reviewed here.

## Tests touched
None (plan review). Codex ran one stdlib-only offline probe of the extracted metadata helper; nothing was written
besides this file.

## Verdict
**SHIP WITH FIXES** (Codex: SHIP WITH FIXES).

15 of 17 round-2 findings are resolved in the plan text; R3 and R11 are partial. All new findings are plan-text fixes
inside option B. Before slice Q1-d (route shell): Q-N1, Q-N2 (meta-filter table and goldens), Q-N3 (usage set),
Q-N4 (golden auth fixture, needed already in Q1-a2), and commit the `kb.go` fix (R2). Q-N5 with the plan's landing.
