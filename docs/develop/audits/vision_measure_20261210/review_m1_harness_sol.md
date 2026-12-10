Reviewer: codex gpt-6.2-sol (profile: default)
Re-grade: Claude checked every Codex finding against the code and the recorded artifacts. Codex said REVISE (it graded F1 a BLOCKER); after re-grading the verdict is ACCEPT WITH FIXES (reason under Verdict).

Scope: git diff 7ee01607fb..9d4eaf1291 -- docs/develop/audits/vision_measure_20261210/ (4108-line patch, /tmp/ragflow-go-review.patch). Codex exit 0. Afterwards `git status --short` showed only AGENTS.md (operator), .codegraph/ and .serena/, so Codex left the tree alone.

## Impact checked
- Codex: CodeGraph CLI initialized. It traced Dealer._vision_branch_candidates, _vision_collection_names, _expand_visual_neighbors, QdrantConnection.search/_query_points_multivector/_build_filter/_matches_condition/get_points_payloads, KnowledgebaseService.get_vision_generations, TenantLLMService.model_instance/increase_usage_by_id, install_model_construction, load_query_modules and write_inert_config, plus the Go gateway's index probe (internal/forkquery/gateway.go:592).
- Claude read these vendored spans directly: search.py 198-240, 283-330, 585-830, 1208-1231; qdrant_conn.py 191-195, 469-523, 569-618, 700-822, 1605-1815; canonical_bootstrap.py 382-387, 765-784.
- Monkeypatches, all process-local in the --rm container: KnowledgebaseService.get_vision_generations (harness.py:365), TenantLLMService.increase_usage_by_id (280), the model-construction adapter (275), settings.DOC_ENGINE_QDRANT/docStoreConn/retriever (367-371), and peewee connect/execute_sql denied by load_query_modules.
- Nothing outside the container process is changed.

## Findings
| # | UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| 1 | harness.py:summarize (+ run) | FIX, before M2 | r2 says that when a TCM (c) call exceeds the bound, TCM C1/C2 are reported as **unavailable**. summarize only drops that one question and still publishes TCM fidelity20_* and stage1_survival from the rest. failed_calls["c"] exposes the count, but the error repr is not classified as a timeout and nothing marks C1/C2 unavailable. The preflight half of Codex's claim is weak and is dropped: (c) carries a 300 s server-side timeout (harness.py:236), so an over-bound call raises and fails the gate; the pilot took 5.4 s. | design.md:103-105, 199; harness.py:683-684, 730-735, 762-766 | summarize: if any TCM record has errors["c"], set TCM fidelity20_b_vs_c, fidelity20_a_vs_c and stage1_survival to "unavailable" (optionally only for timeout-class errors, recorded as such). Codex's BLOCKER is downgraded because no M2 run exists yet (res/ holds only smoke_*), the failure count is already reported, and (c) took 5.4 s on TCM. |
| 2 | harness.py:preflight -> rb_check | FIX (low) | R-b checks membership against the raw (b) points. The live fused list is built from the post-dedup candidates, so a hit that dedup discards could still satisfy R-b. | harness.py:544 (b_list = dedup) vs 564 (rb_check(recs, b["points"])) | Pass b_list to rb_check. **No effect on the recorded PASS:** preflight.json has n_harness 20 for all three pilots, so dedup removed nothing. |
| 3 | harness.py:recheck | NIT | It differs from the vendored _matches_condition on three malformed payloads. `""` and `[True]`: the vendor rejects and the harness keeps, but the server filter (IsEmpty / MatchValue) most likely excludes these before the recheck sees them (SUSPECTED, not run). `available_int="1"`: the vendor keeps (float()) and the harness drops. Every drop is counted in `dropped`. | harness.py:146-159; qdrant_conn.py:475-486, 502-517; smoke_runs.jsonl and preflight both show dropped 0 for every variant | Optionally mirror the vendor's float() and `not in (None, [])` rules. Measurement validity is unaffected while dropped stays 0. |
| 4 | harness.py:variant (a)/(c) | NIT | (a) and (c) break a tie only among the 21 points fetched, and they use the vendored hit id (payload id), not the Qdrant point id, so a tie spanning more than 2 points at rank 20 is not resolved by r2's rule. Ties are flagged (tie_at_cutoff), and the smoke rows show none. Codex's (b) part is killed: (b) is the live shape by r2's definition, a stable score sort reproduces the vendored merge (qdrant_conn.py search, sorted reverse by _score), and R-a confirms its order. | harness.py:259-262; smoke_runs.jsonl tie_at_cutoff False for a and c on cap-05, tcm-007, lead-psy-01 | Optional: on a flagged tie, report the question rather than refetch. |
| 5 | harness.py:preflight | NIT | `--pilot` with a subset creates fewer per-dataset gates, and the overall PASS does not check that each dataset has one. The fields check unions keys across chunks. Codex's "stricter than r2" point (fields missing -> FAIL instead of R-b unavailable) is fail-closed, so it is not a defect. | harness.py:517, 557-559; the recorded preflight has default pilots and gates for all three datasets; no smoke fused chunk has empty pages | Optional: assert one ra_match_* gate per dataset. |
| 6 | harness.py:qdrant_client / readonly_transport | NIT (unverified on runtime path) | No positive control shows that the read-only transport is installed. An empty refused_requests is vacuous if `transport=` were dropped. `transport=` forwarding to httpx.Client was checked in the prod venv's qdrant_client (qdrant_remote.py:211 `_rest_args = {..., **kwargs}`), not in the lab image's copy. No write call is reachable on the reviewed paths anyway (see Q3). | harness.py:85-102; preflight.json records.refused_requests [] | Optional: preflight issues one deliberate PUT (e.g. /collections/x/points) and gates on it appearing in REFUSED. |
| 7 | harness.py:RaReference.vendored_filter | NIT | The filter_equals_vendored gate rebuilds the lane's condition by hand. It proves that _build_filter applied to a harness-written condition gives the harness filter, not that the lane sends that condition. Only the R-a list match (identical lists over 20 points × 3 datasets) covers what the lane actually sends. The hand copy does match search.py:599 plus qdrant_conn.py:1665. | harness.py:397-404 | Report wording only. |

## Answers
1. **Variant fidelity: yes, apart from #1, #3 and #4.**
   - (b): late `vision_late` limit 20 over a `vision_dense` prefetch of 128, with the filter on the prefetch only. This matches _query_points_multivector's 2-stage branch (qdrant_conn.py:806-813) with query_limit max(20, 20, 1) = 20 (1662).
   - (a): `vision_dense`, filter on the query. (c): `vision_late`, filter on the query, no prefetch. s1: `vision_dense` 128 with the same condition.
   - Collections: the per-KB name plus the legacy name, skipped when absent. Results are merged by a stable score sort, then re-checked after the limit.
   - candidate_key, page_num and dedup are copies of _candidate_key with prefer_regions False, _page_num and to_candidates' first-key-wins rule. chunk_id = vision_region_chunk_id_kwd or the hit id, and the hit id = payload id or point id (qdrant_conn.py:191-195).
   - _vision_fields() includes img_id, page_num_int, vision_scope_kwd and the region chunk id, so the key sees the same fields on both sides.
   - Region scope is present in the pilot (b) lists, so R-a exercised the region branch.
2. **R-a is a genuine check.** The harness builds its raw query_points request independently, while R-a runs the vendored Dealer end to end. They share the frozen kb rows and generation, the stored embedding and direct Qdrant, as r2 and record.md list. A stale freeze or a gateway-only difference would pass R-a unseen; r2 accepts that. Beyond those, the vendored QdrantConnection is built without __init__ (harness.py:331). Any missing attribute would raise rather than pass. #7 limits what the separate filter gate proves.
3. **Read-only: no reachable write found.**
   - Transport: the regex admits only GET and POST /points, /points/query, /points/scroll and /points/count. delete, payload and batch are refused, and upserts are PUT.
   - R-a calls _vision_branch_candidates with sparse_model=None, so _ensure_sparse_schema is not reached. _expand_visual_neighbors does reads only (Dealer.search, get_points_payloads).
   - MySQL: peewee connect/execute is denied. Usage accounting is denied by the increase_usage_by_id stub, and LLMBundle is never used.
   - Filesystem: --read-only root, api volumes mounted :ro, /audit ro except res/, write_inert_config writes to tmpfs /tmp.
   - Token: copied to a mktemp -d 0700 dir as 0640 gid 1000, bound ro, removed by the EXIT trap. It is never printed, and errors carry the status code only. On timeout, docker run's default sig-proxy forwards SIGTERM to the container.
   - Caveat: #6.
4. **summarize matches r2 except #1.**
   - Fidelity@20 = |pages(b or a) ∩ pages(c)| / |pages(c)| over deduped 20-point lists projected to (doc_id, page_num_int). The ratio is per question, then averaged.
   - Stage-1 survival is by hit id over the (c) points.
   - Recall@20 = |gold ∩ pages| / |gold| on Q-C questions with non-empty gold.
   - Fused pages come from positions[*][0], counting every page a chunk spans.
   - A question with any error is excluded from every denominator, with the count reported.
   - No off-by-one: the tie test compares hits[19] with hits[20].
5. **freeze_inputs: correct.**
   - Gold is grouped per (question text, dataset), with distinct [doc_id, page] taken from the citation's doc_id after the doc name and page checks.
   - Exclusions are counted: wrong 15, gold_without_page 11, dataset_not_in_lab 1, no_dataset 1.
   - The frozen artifact has 16 questions (13 music, 3 TCM), 14 with gold, and 15 cited doc ids. These match the CENSUS constant and record.md's correction.
   - lab_questions counts lab questions even when none of their rows has a page (cap-02 and cap-04 have 0 gold), so 16 is Q-F and 14 is Q-C, as record.md states.

## Verified clean
- Variant shapes, filter placement, collection resolution and score merge.
- Key, page and dedup rules.
- Q-C freeze and census.
- Token handling and container hardening.
- Fused projection.
- The recorded preflight PASS. All gates are true on all three datasets, with first_diff None, dropped 0 and refused [].

## Tests touched
None (audit-local scripts). No test was run; no container was started.

## Verdict
**ACCEPT WITH FIXES.** Fix #1 before the M2 summary is used for TCM C1/C2. #2 is a one-argument change. The rest are NITs.
Codex's REVISE rested on F1 as a BLOCKER. It is downgraded to FIX because the recorded TCM (c) time is 5.4 s against a 300 s bound, failed (c) calls are already counted per dataset, and no M2 run exists yet.
