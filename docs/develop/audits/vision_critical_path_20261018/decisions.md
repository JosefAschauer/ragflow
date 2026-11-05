# Operator decisions on plan_v1 (2026-10-18)

| id | decision | effect on plan_v1 |
|---|---|---|
| D1 | **Both** UIs render chat answers with vision citations: an rf-chat lab instance (W6 f3, 10-18 h) **and** the fork's citation UI ported into the lab web (30-50 h) | Adds a work item W6 f3b "port the fork's citation, crop and evidence-jump UI into web/" (fork files: `citation-crop-image.tsx`, `citation-utils.ts`, `document-preview/evidence-jump.ts` and the 16 `vision_*`/`canonical_image_id` files). Playwright acceptance A5/A6 runs in both UIs. Total moves to about 173-306 h with contingency. |
| D2 | The two new egress routes from the api (OpenRouter :443 over a TLS-preserving forwarder, jina-reranker-m0 :8000) are approved as an L14 amendment, **always on** while the lab is up | W1 makes them standing services, not session-only. Record a spend cap on the OpenRouter key as a recommendation, not a gate. admin inherits the reach (shared netns); state it in L14. |
| D3 | No Q1-e-style chat oracle | Parity is live acceptance A1-A12 with the production TCM models, plus a structural comparison on about 10 production TCM questions (read-only). Answer quality is a separate gate. |
| D4 | The lab UI is served by an nginx lab web container published on 127.0.0.1 only | W6 f1 as planned; topology amendment recorded. |
| D5 | Fix RC-1 in the lab (stable `insert_citations` order), with its production fix in the register | Inside W3. |

Other operator instructions in force:
- The live chat and grounding models are exactly production's TCM dialog models (`qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible` via https://openrouter.ai/api/v1; rerank `jinaai/jina-reranker-m0@default@VLLM`). Re-read the production dialog row `7e44d1a33d9411f1b9f73b0066ccd637` read-only before copying.
- Frontend plus wiring is in scope.
- RC-19 is parked (register entry).
- Budget: the effort is past its 80 h estimate. Rank by necessity, and park anything not needed.

## Operator decision on W0 after the review cap (asked 2026-10-18, answered 2026-10-19)

W0 design v2 (`w0_design_v2.md`, b4f07436d) ended review round 2 of 2 with REWORK (`review_w0_r2.md`, 12 findings;
main agent verified #1 at `canonical_query.py:49-50` + `vision_pipeline.py:5600-5618`). Blocking as written:
#1 TCM's 3-part `llm_id` goes through `get_model_config_from_provider_instance`, a denied lookup (adapter list per
function, not per key); #2/#3 the RFC :29 cited-chunk scope check has no source (no-store and error frames carry
no `cited`; the gateway has no positive chunk-ownership read). Regressions of v2: #2, #7 (error save per mode),
#8 (the handler mutates the raw body before it can be forwarded). Pre-existing Go input shapes now on the fork path:
#4 (`question` vs `messages`), #5 (store + `pass_all_history_messages`), #6 (channel session row before the refusal),
#9 (no-store follow-up loses `prior_reference`).

Options: (A) v3 limited to #1, #2, #3, #7, #8, with #4, #5, #6, #9 closed by named refusals or recorded deviations,
one more complex review; (B) proceed to W2a/implementation with all twelve recorded as gaps. W1 (egress, keys, lab
models, L14) is independent of these findings (§7 found clean in both rounds).

**Answer (operator, 2026-10-19) — D6:** "Lookup should generally be allowed. The goal is to get lab to production. We
can remove safeguards therefore. The only safeguard, which I also use in prod, is that I don't want you to start graph
building with a public LLM that costs money without my explicit permission."

Main agent's reading, applied in W0 v3 unless the operator corrects it:
- The answer worker may make the fork's own lookups (model resolution, conversation, field_map, tenant) as production
  does; the lab-only isolation layers (denied lookups, SQL denial, frame-only model catalogue, frame-backed adapters)
  are not required on the answer path. Go stays the only writer of conversation rows (simplest, and AGENTS.md keeps
  Go the single mutation applier for Go-owned documents).
- Safeguards the fork does not have in production (the RFC :29 terminal recheck and cited-scope check) are no longer
  gates; W0 v3 states which ones it keeps, if any, and why.
- Standing rule: no graph building (GraphRAG, visual graph, RAPTOR-style LLM stages) with a paid public LLM without
  the operator's explicit permission.
- W1: approved for this session.

## Operator answers after S1 (2026-10-19)

| id | Decision |
|---|---|
| D7 | OpenRouter spend: the operator's spend limit set in OpenRouter is sufficient; no lab key or further cap needed. |
| D8 | RC-21: keep the fork's rerank fallback (RRF order, code 0) and make it visible. |
| D9 | The main agent's D6 reading above is assumed right (operator to correct if not). |
| D10 | The two-round review cap restarts for W0 v3 (new design under D6). |

## Operator decisions during S2 (2026-10-19)

| id | Decision |
|---|---|
| D11 | W0 v3.1 review cap reached (r2: Codex REWORK / verifier ACCEPT WITH CHANGES): write v3.2 and run **one more** review round (round 3). Round 3 ended ACCEPT WITH CHANGES; its five findings were folded into v3.3 as text without a further round (`w0_design_v3.md` §14). |
| D12 | Fork datasets without `symbol_domain` (music, Psychology, all test fixtures in the lab) are **served**: W2c adds gateway shape S27 (doc-meta `exists` + kb-filtered scroll), no refusal (`w0_design_v3.md` §2.6). |
| — | Schema finding behind the narrower D6 reading: the fork's ORM reads the lab DB only through masked-column narrowing (`w0_design_v3.md` §0.1); conversation history, the fork profile's `parser_config` and document metadata come from Go's tables, the frame or the gateway. |
| D13 | Operator symbol maps in the lab: copy production's `tcm.json`, `music.json`, `tarot.json` once, read-only, into the lab's own config tree with sha256 provenance (W1 precedent, no production mount); mount at `/config/symbol_maps` with `RAGFLOW_SYMBOL_MAP_PATHS` in the api and the W2a harness (api recreate, no ingestion running). The ingestor stays a ledger item. (Asked 2026-10-19 after `review_w2a_r1.md` #2.) |
| D13a | D13 amended (2026-10-19, recorded 2026-10-20): all seven production `/config/symbol_maps/*.json` copied, not three — production loads all seven over the vendored defaults and its homeopathy/math overlays differ (`w2a/d13_bootstrap_design.md`). Map admission lives in answer mode only (`review_d13_r1.md`). |
| D14 | Upstream v1.0.0-rc2 (2026-10-16, 448 commits; touches no fork seam package or `vision_sidecar/`, overlaps 94 of our changed files incl. `internal/service/chat*.go`, `dataset/*`, `document/*`): no merge during W2a/W2b (sidecar-only); merge it (merge-over-replay + rebase-invariant-verifier, smoke + step 0 re-run) after W2b and before W2c/S3 Go work. New session at the W2a paid-spend gate, with `handover_s2c_w2a_paid.md`. (Operator 2026-10-20.) |

## Operator decisions during S2c (2026-10-20)

| id | Decision |
|---|---|
| D15 | W2a paid spend approved for steps 1-3 ("Approve all"): about 349 OpenRouter chat calls on the TCM model, about 5-7 M tokens, hard caps per turn 40 calls / 60 HTTP attempts / 600 s (bound 520 calls / 780 attempts). Step 1 (sinusitis_a) runs first and its count is checked against step 0's 27; steps 2-3 follow without a further ask unless step 1 fails its gate. Any boundary event stops the run; no blind retry. |
| D16 | Grounding evidence mix (2026-10-21, after W2a step 1 run 2): the lab grounds on long text chunks where production's pre-inv-171 turns grounded on vision (`w2a/paid/step1_findings.md`). Operator: grounding was meant to be primarily vision, but adjust if that is not best practice; **if the current design is better than what production had in the past, keep it.** The criterion is answer quality, not token count; the comparison is current lab answers against production's stored answers for the same questions (`w2a/cases.json`), informed by the grounding-text audit (`w2a/paid/grounding_text_audit.md`). |
| D17 | W2a paid budget after the corrected baseline (2026-10-21): the 2026-09-03 production turn ran during a reranker outage; with the reranker up production grounds at 24-31k tokens per call like the lab, so the current design is production's healthy design (D16: keep). Operator: **10 M tokens** (amends D15's 7 M), step-1 projection gate 10 M, **per-turn cap 900 s**; re-run step 1, then steps 2-3 if its gate passes. |
| D17a | Step 1 run 3 (2026-10-21) passed except the projection gate (770,853 × 13 = 10.02 M vs 10 M). Operator first chose 10.5 M, then set the **total budget to 15 M**; steps 2-3 run with `--token-budget 14229147` (15 M − step 1's 770,853), same caps and stop rules. |
| D18 | 2026-10-22: per-turn W2a paid caps raised to **100 chat calls / 150 HTTP attempts** (from D15's 40/60), operator choice. Reason: RC-25 grounds each text-only chunk in its own call, so a TCM turn needs about 50-60 calls. Each call is small: the first RC-25 control turn made 40 calls for 139k tokens, against 21-32k tokens for one pre-RC-25 call. The 900 s turn cap (D17) and the token budgets are unchanged. Control run budget 2.5 M (operator OK 2026-10-21). |
| D19 | 2026-10-22: lab TCM dialog `7e44d1a33d9411f1b9f73b0066ccd637` llm_setting `presence_penalty` and `frequency_penalty` set from 0.5/0.5 to **0/0** (operator: "Both" — setting now plus a code fix). Reason: the replay (`w2a/paid/answer_degeneration_experiment.md`) shows the penalties cause word-salad answers and suppress citations (187 well-formed + 29 malformed vs 545 well-formed at 0/0). Backup `ragflow-go-lab/backups/dialog_7e44d1a3_llm_setting_20261022_pre_penalty0.json`. `docker/config_go/tcm-models.staged.json` stays the frozen production snapshot (0.5/0.5). The production dialog has the same values; the operator changes it. |

## Operator decisions after the r34 step 3a deploy (2026-10-27)

| id | Decision |
|---|---|
| D20 | 2026-10-26: per-turn paid caps raised to **300 chat calls / 450 HTTP attempts** (`869b8b736`). Reason: inv-201 section groups feed RC-25 text-only grounding, so a TCM turn ran up to 265 calls in gate 8 (RC-33 candidate). |
| D21 | **D1 revised.** A new rf-chat instance, **`rf-chat-go`**, is the single acceptance renderer for A5/A6 (W6 f3), pointed at the lab Go API. The existing rf-chat instance stays as it is: production still needs it. f3b (port the fork's citation UI into the lab `web/`) is **deferred, not dropped**, and is on the deferred list. The fork-web-against-Go measurement is not run. Advisor verdict: `revendor_r34_step3a.md` §12. |
| D22 | r34 lab data steps: the inv-200 filter indexes and the RC-28 page-size backfill are applied on the lab (advisor GO, operator OK). The 5 PB-3 points in the gv-* datasets of 2026-10-07 are kept and migrated at the next window that recreates the lab containers anyway. The inv-172 reconcile has nothing to do: no lab point carries `heading_prefix_kwd`. |
| D23 | 2026-10-27: **r35 before the 3b slices.** r35 re-vendors fork `9b5b74784` (inv-207 + inv-208; production deployed both 2026-10-27 13:31 UTC); the 3b slices follow on top. Advisor verdict (operator rule: advisor first). Reasons: the 3b Go parity ports must follow the fork's current code; the 3b form slice and inv-208's `vision_patch_snap` touch the same form file and settings golden, so the slice takes both knobs; the vendor lag is now a live parity gap. inv-208 touches neither the F-Q-10 request order nor the inv-199 bound (fork diff read 2026-10-27), so this is a preference, not a forced order. Enumeration: `revendor_r35_enumeration.md`. |
| D24 | 2026-10-28 (operator): **the lab web gets the fork's whole vision settings section** (all vision toggles and settings, not only `vision_patch_percentile`/`vision_patch_snap`); order F-SET-4a → inv-199a → F-SET-4 v2; inv-199a proceeds with a third amendment pass on r2 F1-F5 (the operator answered yes to the pass); stream turns keep no total cap (D6 parity); F-SET-4 may run a read-only sampler measurement on TCM and, for acceptance, a second jina-v4 tenant_model on a throwaway dataset. F-SET-4a create keeps storing the resolved tenant_model id, not the fork's `0` sentinel (main agent's call; operator did not object). |

## Operator decisions after the EPUB acceptance (2026-10-30)

| id | Decision |
|---|---|
| D25 | Next vision critical-path work: remove the plan refusals `artifact_enrichment` and `visual_graph` by running both as the fork's settle-time follow-up tasks in the lab (sidecar runs fork code, Go stays the only applier), artifact enrichment first, visual graph after the RC-42 fix is re-vendored. Skipping the follow-ups to admit the parse is rejected as a standing state (a TCM re-parse would drop its group points and orphan its visual graph). `use_raptor`/`use_graphrag` true on create is the fork's default and not a parse gate (indexing is started by hand). |
| D26 | The enrichment VLM lane (`artifact_enrichment_vlm_model`, a paid chat call with images) may run live for the TCM acceptance, **as long as that is best practice**: pins and unit tiers use scripted responses; live calls only at acceptance, a small sample first, with a call/token estimate for the full TCM run before it starts and hard caps per run. |
| D27 | 2026-11-05 (operator): **stale derived copies go, and they belong to the document lifecycle, the same as stored vectors.** Visual-graph rows and every other row that names a document through an owner field (`source_id`, `source_doc_ids`, `doc_ids_kwd`) are removed for that document on every purge (re-parse, delete, failed parse); shared rows drop the document as owner. The D25 slice implements it in the lab purge; the fork defect is RC-112. |
