# Review: W2a design, round 2 of 2 (FINAL), 2026-10-19

Reviewer: codex gpt-6.1-sol (profile: default), TIER regular; every finding verified in-model against the code, and
finding 1 found in-model (Codex missed it: it treated the reasoning path as refused without checking the per-request flag).
Codex verdict: REWORK (its findings 3-6 here). This verdict differs because the step-0 mechanism stands; round 2's
changes are factual corrections, criteria tightening and one case substitution, not a section redesign as in r1.
Scope: `git diff ce47de26e 34a69ad81 -- docs/` incl. f56ecec57 (not reviewed in r1). Read-only; nothing else edited.

## Impact checked

CodeGraph CLI (`timeout 60 codegraph node|callers`, index present; Codex ran callers/callees/explore independently).
Serena is Go-only, not applicable. Literal greps only for log strings and call literals.
- `LLMBundle` / `LLM4Tenant.__init__` (llm_service.py:64-66, tenant_llm_service.py:708-716): every construction goes
  `LLMBundle.__init__` → `LLM4Tenant.__init__` → `TenantLLMService.model_instance` (:273; `ChatModel[...]` :319,
  `CvModel[...]` :313, `_vision_model_instance` :232). No `LLM4Tenant`/`LLMBundle` subclass in vendor. Chat-path
  constructions: DS:447, 542-591 (`get_models`, per turn), 1642 (KG, refused), 4461-4627 (ask/mindmap, other
  endpoints); VP:5498 (grounder tier 1), 5543, 5828; search.py:447 (vision embedding). `LLMBundle.clone` (:116)
  re-enters `LLMBundle(...)`; no `.clone()` caller in api/db/services, rag/prompts, rag/nlp. No module-level bundle.
  Direct `ChatModel[...]` outside model_instance only in provider_api_service.py:1041/1188 (provider test endpoints).
- `_detect_symbol_domains` (VP:103): caller DS:1417. Falls back to `get_flatted_meta_by_kbs` only when the union of
  known configured domains over **all** selected KBs is empty (VP:136-146).
- `get_flatted_meta_by_kbs`: `_detect_symbol_domains`, `agentic_rag._get_cached_metas` (:968, reasoning path), meta filter.
- `gen_json_validated` / `set_llm_cache`: planner (GEN:1131) and answer shape (GEN:1715, use_cache=False); write GEN:1631.
- `OutlineCatalog.get`: reference resolution, group assembly, page prefetch (Codex); read-only, local cache.
- `get_tenant_default_model_by_type` (tenant_model_service.py:422): 20+ callers; IMAGE2TEXT only VP:5528, :5674, :5821
  (literal sweep); all other image callers pass `LLMType.VISION`. Body identical to production (diff).
- `kb_prompt` (GEN:621): non-test callers DS:2073, DS:4537, agentic_rag.py:952, agentic_rag_graph.py:714,
  tree_structured_query_decomposition_retrieval.py:133, agent/*. `_effective_evidence_budget` (GEN:538) raises a
  default allowance 2 to 4 when any chunk is a vision hit.
- `DeepResearcher` path: DS:1460 gate `prompt_config.reasoning or kwargs.get("reasoning")`; `kwargs` = the request body
  (`async_chat(dia, msg, True, session_id=..., **req)`, chat_api.py:1710, :1750).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | w2a_design.md:96-109; w0_design_v3.md §15 last bullet; production baseline :28-29 | The 2026-10-05 call **is** explained by vendored code: a request with `reasoning` set in its body (`**req` → `kwargs`, DS:1460) runs `DeepResearcher.research` (DS:1461-1496) → `_retrieve_information` with `page_size=dialog.top_n` (TCM top_n = 50) and no `vision_topk` → `kb_prompt(ret, …)` with the default `max_chunks_per_doc=2`, raised to 4 by `_effective_evidence_budget` (`rag/advanced_rag/tree_structured_query_decomposition_retrieval.py:133`, GEN:538-543) → `sufficiency_check` (GEN:2148, `gen_json` → `chat_mdl.async_chat`) → sufficient → back in `async_chat`, whose :1686 log sits at function level after the retrieval if/elif/else. The production log matches every part: one RRF fusion (the normal retrieval branch does not run), "kept 10 of 50 (per_doc_allowance=4)" (DS:2073 logs allowance 50 in the same turn), and `Vision branch … topk=20` where normal TCM turns log `topk=30` (dialog `llm_setting.vision_topk` = 30, passed only by DS:1515; search.py:490 defaults to 20). A second, independent instance: production log 2026-09-27 11:00:55-11:01:12 (TCM doc `5955c72c…`): `topk=20` → "kept 12 of 50 (per_doc_allowance=4)" → `kb_prompt selected 12` → `async_chat used_tokens: 2268` (sufficiency) → 2495 (sub-query generation) → parallel sub-query retrievals ("fatigue formula dosage preparation", …): the insufficient branch of the same path, so "only on 10-05" matched only the single-pass shape. The flag reaches a stream turn from the web UI's thinking toggle (`reasoning: Number(enableThinking)`, production `web/src/services/chat-completion-stream.ts:73`, `use-send-single-message.ts:83`). The design's "no vendored call site, the process ran different code" is wrong, and step 0 cannot "decide" it because answer mode refuses `reasoning` (§6). Also the Bai Tou Weng Tang case: production conversation `7958187a…` (created 2026-10-05 10:56) is one of these reasoning turns; `a8baebc8…` (2026-09-21) is the other candidate. | Rewrite item 1's paragraph, W0 §15 (d) and the ledger line: reasoning-flag turns, outside answer mode's admitted request shape. Drop the "+1" from the baseline and step 1. In `cases.json` take Bai Tou Weng Tang from a non-reasoning turn (or record that its production answer is a DeepResearcher answer and D3 for it is not like-for-like). Exclude reasoning turns from the 27-29 / timing baseline. | VERIFIED (code path, two log instances, web client source); the request's `reasoning` value itself is not logged |
| 2 | Medium | w2a/chat_calls.md:76-80 | The body still carries the pre-f56ecec57 hypothesis ("a `kb_prompt selected` line before :1686 must come from an earlier turn or a concurrent request", "Best candidate: P1, the follow-up planner"), while the header now says the body was corrected (r1 #12). Line 88 lists DeepResearcher as refused via `prompt_config.reasoning / kwargs.reasoning` without noting that production clients can send the kwarg. | Replace the section with finding 1's explanation; mark DeepResearcher as reachable in production by request flag, refused in answer mode. | VERIFIED |
| 3 | Medium | w2a_design.md:174-185 | Pass criteria still let a turn pass through fallbacks: "zero MISS other than calls … explained by stack" admits any explained MISS (a planner MISS → `**ERROR**` → P2/P3 → the turn completes); a batched-grounding exception or empty result switches to single-call G2 and clears `grounding_gaps` (DS:2612-2623) without touching any listed criterion; a batch with no evidence logs only "Grounding gaps" (DS:2611). | Zero MISS; zero `Grounding gaps`, `Batched grounding failed`, `Batched grounding produced no evidence` log lines; no G2 call when the route logged `batched=True`. Observables per criterion: MISS = stub record; text fallback and `no_usable_evidence` = the gap `reason` in the DS:2611 warning (the `*_text_fallback` branch DS:2562-2569 logs nothing itself, and its gaps are cleared at DS:2617 when the batched path raised, so also require no DS:2613/2621 line); dropped region = VP parser's drop log; faithfulness = `reference.faithfulness_verdict` (incl. `skipped`); citations = final `reference.chunks` vs `[ID:n]` in the answer; boundary events = the recorder. | VERIFIED |
| 4 | Medium | w2a_design.md:66-71 | The in-process cap counts logical `async_chat` calls; each admitted call can still make 6 HTTP requests (`LLM_MAX_RETRIES` default 5, chat_model.py:325), so "40 calls per turn = 520 calls" bounds logical calls, not OpenRouter requests (up to 240 per turn, 3,120 for the run). C4 counts attempts but nothing caps them. | Call it a logical-call bound and state the HTTP-request bound, or set `LLM_MAX_RETRIES` for steps 1-3 / cap attempts at the transport. | VERIFIED (structure; Codex reproduced 40 logical = 240 attempts on the extracted retry loop); billing of failed attempts SUSPECTED (r1 #7) |
| 5 | Low | w2a_design.md:168-170 | The grounding stub derives `Page P` "from the prompt", but `_multimodal_evidence_summary` emits no page for GROUP artifacts (`[Region N] … (one artifact)`, VP:3987) and `unpaged` for others (VP:3980, 4003, 4026). | Omit the optional `| Page P` field when the prompt has none (the header regex VP:4744-4748 makes it optional; the parser fills it from the chunk, VP:4799-4800). | VERIFIED |
| 6 | Low | w0_design_v3.md §15 third bullet; w2a_design.md:182-184 | The corrected reach statement is still per dataset; the fallback is decided over the whole KB selection: S27 is reached only when no selected KB contributes a known `symbol_domain` (VP:136-146). A TCM+Psychology selection with the tcm map loaded makes no doc-meta read. The S33 criterion has the same wording. | "reached when none of the selected KBs names a loaded map". | VERIFIED (Codex ran the function with stub readers: `{'tcm'}`, 0 doc-meta reads) |
| 7 | Low | w2a_design.md:37, :43, :47 | Case wording: ":43 9 distinct first turns" lists 10 first-turn cases (sinusitis ×2 + 8); ":47 all 10" should be all 11. The 13-turn arithmetic (1 + 10 + 2) is correct: the r1 #9 rejection stands. | "10 first-turn cases (9 topics) + 1 follow-up"; ":47 all 11". | VERIFIED |
| 8 | Low | w2a_design.md:110-119 | The rewrite and the allow-list check order is unstated: if the check validates the rewritten config, the stub's loopback `http://127.0.0.1:<port>` must be on the step-0 allow list (and so must any `clone()`d bundle, which re-enters the check with the rewritten base). | State: rewrite first, then check; loopback stub host:port allowed in step 0 only. | VERIFIED (code); not a reached failure |
| 9 | Low | w2a_design.md:187-201 | The symbol-map gap is not new: Q1e's env decision table already records `RAGFLOW_SYMBOL_MAP_PATHS` as "not mirrored … (recorded deviation)" (harness/q1e_driver.py:1425, test_q1e_prod.py:861-869). So the Q1e TCM retrieval evidence also ran without the operator maps (no symbol expansion, S27 reach). | Cite the Q1e record; add to the ledger item that Q1e's TCM parity evidence predates the maps. | VERIFIED |

## Round-one findings

| R1 | Status |
|---|---|
| 1 | Folded. |
| 2 | Partially: provisioning blocking and correct for a TCM-only selection; whole-selection wording (#6); prior Q1e record (#9). |
| 3 | Folded. |
| 4 | Folded: every TCM-path model passes `LLMBundle` → `LLM4Tenant.__init__`; `SideEffectDenied` is a `BaseException` (canonical.py:35); no bare `except:`, `except BaseException` or `return_exceptions=True` on the DS/VP/search/generator chat path (only run_toc_from_text, ingestion). Order of rewrite vs check (#8). |
| 5 | Folded. |
| 6 | Partially (#3, #5). |
| 7 | Partially (#4). |
| 8 | Folded. |
| 9 | Rejection upheld: 13 turns; token range consistent (13 × 0.385-0.535 M ≈ 5.0-7.0 M). Wording (#7). |
| 10 | Folded. |
| 11 | Partially: (a)(b) correct; (c) whole-selection wording (#6); (d) wrong (#1). |
| 12 | Partially: the cited lines fixed, the 2026-10-05 section left stale (#2). |

## Verified clean

- (e) Other operator config the lab lacks: production `ragflow_test` env/mounts vs `ragflow-go-app-api-1` (docker inspect,
  values hidden except paths). Path-valued production-only names: `RAGFLOW_SYMBOL_MAP_PATHS`, `GOLD_SET_DIR`,
  `EVAL_CITATION_FEEDBACK_PATH`, `MCP_CONFIG_PATH`, `MINERU_OUTPUT_DIR`, `HF_HOME`. None but the symbol maps is read on
  the DS/VP/FU/AF/search path (grep: no `gold_set_service`, `eval_feedback_service` import there; MCP not on the
  route per q1e_driver.py:1427). `VISION_SPARSE_*` / `VISION_RETRIEVAL_*` are on Q1e's mirror allowlist (q1e_driver.py:1406-1409).
  Production runs its source from a bind mount (`/home/jo/rf/ragflow_p1 -> /ragflow-src`), which explains how
  "uncommitted code" could have been the hypothesis; finding 1 makes it unnecessary.
- (f) RC-23: code (tenant_model_service.py:422-463, no IMAGE2TEXT arm, `case _` raises), the three callers and their
  `except Exception` (VP:5527-5535 logs "Grounder skipped") match; production identical. The proposed fix is consistent
  with the resolvers' VISION/IMAGE2TEXT alias set (`get_model_config_by_id` :621-626).
- Production `tenant_langfuse` has 0 rows, so `LLM4Tenant.__init__`'s Langfuse `auth_check` (network) does not fire for
  copied tenants (lab table not checked: no lab root credential in the container env).
- Topology spec, reranker `extra_hosts`, paid variant, C5 deferral, stand-in SQL separation, `current()` binding: as r1 asked.

## Production bugs for the register

None new. RC-23 is accurate. Finding 1 is not a bug: it is the DeepResearcher path working as designed.

## Tests touched

None (design review).

## Remaining risk (round 2 closes the review)

| Risk | Regression of this revision or pre-existing |
|---|---|
| Wrong attribution of the 2026-10-05 call recorded in W0 §15 / design / ledger; baseline "+1" and a reasoning-turn case | Regression (f56ecec57 and §15 introduced the claim) |
| Stale 2026-10-05 section in chat_calls.md | Pre-existing text, left by this revision's r1 #12 fold |
| Step 0 can pass through G1→G2 or explained-MISS fallbacks | Pre-existing (r1 #6), partially closed |
| HTTP attempts uncapped under the logical-call cap | Pre-existing transport behaviour; the "520 calls" bound wording is new |
| Stub page derivation for GROUP/unpaged regions | Regression (new contract in item 7) |
| Whole-selection S27 reach wording | Pre-existing, partially corrected |
| Operator symbol maps absent in the lab (also for Q1e evidence) | Pre-existing, recorded deviation; operator decision |
| RC-23 | Pre-existing production defect, registered |

## Verdict

ACCEPT WITH CHANGES, conditional: finding 1 blocks (i) the step-1 call count given to the operator and (ii) freezing
`cases.json`; findings 3 and 5 must be in the step-0 pass criteria and stub contract before step 0 runs. Nothing here
blocks writing the loader slice or the harness code. 2, 4, 6-9 are text edits. No further design round is needed.
