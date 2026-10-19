# Review: W2a design + step-0 harness, round 1 (2026-10-19)

Reviewer: codex gpt-6-astra (profile: default), findings verified and extended in-model.
Scope: `w2a_design.md` and `w2a/chat_calls.md` at ce47de26e (line numbers refer to ce47de26e). HEAD moved to
f56ecec57 during the review (it rewrites the "unexplained call" paragraph); that revision was not reviewed.
TIER complex, round 1 of 2, read-only.

## Impact checked

CodeGraph CLI (`codegraph callers/explore`, timeout 60; Codex ran the same set independently):
- `get_model_config_from_provider_instance` (tenant_model_service.py:525): `_resolve_dialog_model_config` (VP:5601,
  lazy import :5611), `get_text_generation_model_config_by_name` (:190, grounder tier 1 VP:5495),
  `get_vision_model_config_by_name` (:178, search.py vision bundle), `resolve_model_config` (:515), chunk_api, tests.
- `get_model_config_by_id` (:611): `async_chat` (DS:1174), `get_models` (DS:522-576), `_resolve_dialog_model_config`
  (VP:5626), `get_tenant_default_model_by_type` (:460), `resolve_model_config`, search.py:483, task_executor.
- `get_text_generation_model_config_by_name`: `_resolve_grounder_model` (VP:5475), task_executor:562.
- Resolvers that bypass the two wrapped functions: `get_model_config_by_type_and_name` (:84; DS:503/518, GEN:1001,
  `resolve_model_config` last arm), `TenantLLMService.get_model_config` (VP:5617 for 1/2-part refs),
  `get_tenant_default_model_by_type` (partly: it ends in `resolve_model_config`).
- Import binding (grep, literal): DS:52-57 and VP:44 import the resolvers by name at module load; VP:5491/5611,
  search.py:463 and GEN:955/1001 import lazily.
- `LLMBundle` constructions on the chat path (literal sweep): DS:447, 542-591, 1642; VP:5498, 5543, 5828;
  search.py:447. All take a resolved config; `model_instance` builds from `model_config["api_base"]`
  (llm_service.py:273-343).
- `LLMBundle.async_chat` / `async_chat` / `rag_agent`: as chat_calls.md; `rag_agent` → `async_chat` at DS:4766-4769.
- `GatewayReads` / `ObjectReader` / `configure` (canonical_query.py:415-457, 537-547): only `Worker.__init__`
  (:551-562) and tests. `GatewayReads.existing` is called only by the query-mode `document_get_by_ids` adapter
  (:492), which answer mode does not reuse (W0 §2.1). Transport and `ObjectReader.get` read `current()` (:403, :451).
- `kb_prompt`: as chat_calls.md (CodeGraph misattributes vendored callers; literal sweep confirms DS:2073).
- `_detect_symbol_domains` (VP:103): DS:1417; falls through to `get_flatted_meta_by_kbs` when no configured domain
  is in `get_symbol_lexicon().known_domains`.
Serena is Go-only; not applicable to these Python symbols.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | w2a_design.md:51, :99-112 | Step 0 is said to prove S30-S33, but S32 (and S35) are Go gateway scope pins with refusal cells and the stand-in checks no scope; S31 needs a section/group-selected turn and no case is designated for it; S33 needs a dataset without a usable symbol domain (see #2). | Restate step 0's claim: positive answer-assembly cells of S30 (and S31/S33 only with named cases) plus the serialized request log; S32/S35 stay W2c. Add a section/group case and say which case reaches S27. | VERIFIED |
| 2 | High | w2a_design.md:111-112; W0 §2.3 step 7 | The lab has no `tcm.json` symbol map: lab `/lab-assets/rag/res/symbol_maps` = astrology, chemistry, homeopathy, math; `RAGFLOW_SYMBOL_MAP_PATHS` unset in the api; production `ragflow_test` `/config/symbol_maps` also has tcm, music, tarot. TCM's `symbol_domain` is "tcm" (lab `fork_dataset_profile`), so in the lab `_known` (VP:124-132) drops it, `_detect_symbol_domains` falls to `get_flatted_meta_by_kbs` (VP:146), a doc-meta exists+scroll (S27) that production never runs for TCM, and returns no domain, so TCM's symbol formatting/lexicon path differs from production. This is a lab environment gap, not only a W2a one: it changes TCM's inventory and answer formatting on every lab turn (and on any lab dataset whose domain is tcm, music or tarot), so it goes to the execution ledger. Provision the operator's tcm (and music, tarot) maps for the lab worker (read-only copy, provenance recorded) before step 0, or record the divergence and exclude S27 reads from TCM's C1 inventory. Correct W0 §2.3 step 7's reach statement (reached when no *known* domain, not only when `symbol_domain` is absent). | VERIFIED |
| 3 | High | w2a_design.md:124-130 | "Inputs from Go's tables": the lab has 0 `conversation` rows for dialog `7e44d1a3…` and none for `0a26cb0e…` (SELECT 2026-10-19), so there is nothing to build history from. The follow-up case then has no prior answer or `reference.turn_state`, so the planner prompt (FU:714 `used_excerpts`, conversation JSON) is not production's. | Take each case's history and prior reference read-only from production `conversation.message/reference` into `w2a/cases.json`, or run the follow-up's first turn in the harness and feed its `persist` into turn 2. State which, per case. | VERIFIED |
| 4 | Medium | w2a_design.md:93-98 | Override seam works for TCM by accident of import style: DS:52-57 and VP:44 bind the two resolvers at import, so a module-attribute wrap installed after loader step 6 does not reach DS:1174 or VP:5626. TCM is not hit today: DS:1174's config only feeds `llm_factory`/`max_tokens`/`model_type`/`llm_name` (DS:1196-1197, 1262, 3623), and `_resolve_dialog_model_config` returns the lazily imported VP:5611 config when its name/factory/type match (VP:5566-5586); the grounder resolves through the lazy VP:5491 import. An import-style change or another resolver (`get_model_config_by_type_and_name`, `TenantLLMService.get_model_config`) breaks it silently, and because the step-0 allow list keeps `openrouter.ai:443` (W0 §2.4), a miss shows up as a connection failure through up to 6 transport attempts and the fork's fallbacks, not as a named boundary. | Do the rewrite at the step-8 `LLMBundle` endpoint check (the one seam every construction passes), or install the wrap before step 6 and assert it in every importing module. In step 0, drop `openrouter.ai:443` from the allow list so a miss raises `SideEffectDenied("model_endpoint")`. | VERIFIED (fragility); a TCM-path miss is not reached |
| 5 | Medium | w2a_design.md:113-118, :138 | Topology spec incomplete and self-contradictory: the api reaches the reranker only through `extra_hosts: jina-reranker-m0:172.31.250.18` (compose.go-app.yml:78-80; the forwarder has no alias), which step 0 omits, so rerank fails and the fork's RRF fallback runs. "Environment and evidence" says "on the api's networks, with the same mounts", which includes `answer-chat` and `openrouter.ai:172.31.250.10`. The control probes one address only. | Name the step-0 container exactly: networks qdrant-go-private, model-egress, answer-rerank; extra_hosts only `jina-reranker-m0`; not `docker compose run api`. Controls: positive rerank call, negative L14 probe set (`harness/egress_probe.py`: openrouter, forwarder IP, host gateway, production IPs). Give the paid-step topology separately. | VERIFIED |
| 6 | Medium | w2a_design.md:48-53, :70-84 | Step 0 has no pass criteria. A MISS gets `**ERROR**`, grounding retries then falls back to text (DS:2562-2569); an unparseable verdict is skipped (AF:193); a stub that does not echo the batch's `[Region N]` anchors gets its blocks dropped (VP:4792) and that batch silently becomes retrieved-text fallback (DS:2562-2569); only when every batch yields nothing does G2 fire too (DS:2618-2623). Every case can still "complete". | Write pass criteria before code: 0 unexpected MISS; no "Grounder cited region … dropped"; no `*_text_fallback` grounding gap and no G2 after G1; `[ID:n]` drawn from the prompt's `[Evidence N…]` blocks survive `decorate_answer`; F1 `OK` not skipped; 0 boundary events; each case's expected rows observed. The stub contract names how it derives N and ids from the prompt and which planner mode / answer shape it returns per case. | VERIFIED |
| 7 | Medium | w2a_design.md:59-60, :14 | Spend stop is checked after a turn: the worst case per turn is 25 batches × 3 attempts × 6 HTTP requests (VP:4961, chat_model.py:325) before any check runs; C4 counts response ids, which miss failed or retried requests. | Enforce the 40-call cap in-process (the recorder denies call 41 and aborts the turn); count HTTP attempts and response ids separately; consider `LLM_MAX_RETRIES` for the paid steps. | VERIFIED (structure); billing of failed attempts SUSPECTED |
| 8 | Medium | w2a_design.md:15, :124-130 | C5 compares the driver's own appended question with the fork's; no Go normalization or storage runs in W2a, so C5 cannot fail on a Go defect. | Defer C5 to W2b/W2d, or capture Go's stored question from a real Go turn. | VERIFIED |
| 9 | Low | w2a_design.md:35-40, :54-58 | Case and spend arithmetic: "10 questions" vs a list of 10 first turns (sinusitis ×2) plus a follow-up that has its own first turn; steps 1+2 give 1+11 turns plus 2 repeats = 14, not 13. Tokens: 25 × 15-21k + ~10k ≈ 0.39-0.54 M per turn, so 5.1-7.6 M, not "6-7 M". | Fix the counts in `cases.json`; restate the upper bound (calls and tokens). | VERIFIED |
| 10 | Low | w2a_design.md:11, :99-110 | C1 from step 0 covers only the branches the stub's replies pick (answer shape `focused` vs `enumerate` → OutlineCatalog; planner modes). The stand-in's own `document` SELECT must stay out of the worker's statement recorder. A `/documents/exists` request in answer mode contradicts W0 §2.1 (adapter not reused) and is itself a finding. The driver must bind `current()` (token, rows) or every gateway read fails (canonical_query.py:403, :451). | State these in the step-0 section; keep the paid-run SQL recorder as the C1 gate. | VERIFIED |
| 11 | Low | w0_design_v3.md §0.2, §0.4, §2.3 step 7, §10 | Write-backs: §0.2 says grounder tier 3 "resolves, or raises the fork's LookupError"; it always raises `Exception("Unknown model type image2text")` (PB below), and the `except Exception` turns it into None. §0.4 omits the planner's Redis write `set_llm_cache` (GEN:1631, graphrag/utils.py:218): production caches, the lab cannot. §2.3 step 7: see #2. §10: the unexplained call (f56ecec57). | Amend W0 v3.3 with these four facts. | VERIFIED |
| 12 | Low | w2a/chat_calls.md:38-40, :94, :103 | The body still states the rejected `rag_agent` claim (non-stream is "a different path") and says the dialog values "were not read"; the header overrides both. This is the stale-text pattern AGENTS.md says to remove. | Correct the body in place and drop the override note. | VERIFIED |

## Production bug for the register (not fixed)

- `get_tenant_default_model_by_type` (`api/db/joint_services/tenant_model_service.py:422-463`, production identical,
  `case` block :430-454) has `LLMType.VISION` ("vision") but no `LLMType.IMAGE2TEXT` ("image2text") case. Its
  IMAGE2TEXT callers `vision_pipeline.py:5528` (grounder tier 3), `:5674` (`_resolve_dialog_model_config` fallback
  for an image2text dialog) and `:5821` (`expand_vision_hits`) always get `Exception("Unknown model type
  image2text")`. Effect: a tenant's image-to-text default never serves as grounder or expansion model; the grounder
  logs "Grounder skipped" and answers text-only. Not on TCM's path (tier 1 resolves). Fix: map IMAGE2TEXT to the
  VISION arm (`tenant_img2txt_id` / `img2txt_id`) plus a pin per caller. (Codex reproduced the exception in isolation.)

## Verified clean

- The stub-contract formats in chat_calls.md match the parsers: grounding header regex VP:4744-4748, `[ID:n]`
  CITATION_MARKER_PATTERN, F1 `OK`/`REJECT` prefix AF:177-193, planner schema GEN:1043, answer-shape schema GEN:1642.
- Zero-paid by topology holds for the three named networks: all `internal: true`; `answer-chat` is the only one with
  the OpenRouter forwarder; `answer-rerank-egress` and `jina-egress` are single-target TCP forwarders
  (`jina-reranker-m0:8000`, `jina-hf-runtime:8080`) even though they sit on `rf_ragflow-network`.
- TCM's model refs: `llm_id` = `vision_grounding_id` = `qwen/…@def@OpenAI-API-Compatible`, `tenant_llm_id`
  `2c389cc2…`; instance `1f41ff0e…` base_url `https://openrouter.ai/api/v1`, the only OpenRouter instance. The
  lab tenant default chat is `chat-stub:18090` (unreachable from the step-0 container; a fallback would be denied).
- Planner, faithfulness and Stage 2 reuse the chat bundle (DS:3403 `final_answer_mdl`); `_resolve_answer_model` =
  chat_mdl.
- No Redis in the harness does not break the planner: `RedisDB.get` returns None without a client and `RedisDB.set`
  catches the error and returns False (rag/utils/redis_conn.py:182-217), so a valid P1 result survives and P2/P3 do
  not fire on that account.
- The learned image cap is process-local (VP:4483-4506), so G with regions_per_batch 1 is bounded by topk 25 plus
  the token-aware stop; the 25-batch figure stands.

## Tests touched

None (design review).

## Verdict

REWORK of the step-0 section (findings 1-6). The run order and claims table need the edits in 7-10, W0 needs the
write-backs in 11. Production bug above goes to `production_bug_register.md`.
