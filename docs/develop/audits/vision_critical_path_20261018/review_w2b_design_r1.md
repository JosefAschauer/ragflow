# Review w2b_design.md r1 (TIER complex)
Reviewer: codex gpt-6-astra (profile: default) + reviewer verification; Codex raw output: codex_w2b_r1_e0b78cea.out (same dir)

## Findings (verified as appended)
1. High/SUSPECTED-reach: mid-turn BaseException (refused/boundary from emit, GatewayRefused, schema_divergent) leaves the fork's suspended async generator and sibling tasks (asyncio.gather grounding dialog_service.py:2746) on the one shared loop (canonical_query.py main: one new_event_loop); they resume in the next turn's run_until_complete under the next turn's global _BOUND binding (canonical_query.py:369). Design §4.4 "worker stays"/"never fatal" has no drain/retire rule. Non-stream `break` (canonical_answer.py:532) also leaves rag_agent unclosed.
2. Medium: §8 rollout order self-contradictory (Codex #2): merge exposes sidecar before new Go; replacement query worker -> strict decoder rejects -> /retrieval fails until restart. Deploy Go (absent-accepted) first or stop api before merge.
3. Medium: D14 says W2b sidecar-only; Go change needs operator amendment (handover puts RC-21 in W2b -> conflict to record) (Codex #3).
4. Medium: A4 inverted vs conversation_service.py:215-222 and W0 S4 (Codex #4).
5. Medium: A8 "dialog missing" pins a deviation; fork returns get_data_error_result 102 "Chat not found!" (chat_api.py:1632-1633) not an exception; run_turn:443-444 raises LookupError -> code 100 repr.
6. Medium: A9 Decimal mutant survives via **req; temperature popped into dia.llm_setting (_generation_params.py:29-38).
7. Medium: P3/S20 ORM half (ConversationService.query topic) unpinned; A21 overclaims (Codex #7).
8. Medium: no cross-boundary pin for RC-21 query: G uses fake worker, L stops at frame; W0 §7 pin was end to end.
9. Low: start composition: AnswerWorker wants raw 4 keys; cq.read_start returns normalized {gateway_url, allow tuples, qdrant}; raw frame has "type" -> envelope_fields either way (Codex #1, downgraded: A20 catches at first start).
10. Low: no catch-all row (unexpected Exception in per-request validation -> query uses boundary request_invalid); emit write OSError is Exception -> becomes TurnError generate.
11. Low: A15 mutant not expressible (DisallowUnknownFields is decoder-wide, frame.go:57).
12. Low: §1 impact misses test_canonical_query.py exact result asserts :216 :952 :980 :1142; §5 "next to code/message/data" but getResult success has no message (answers.go:31-41).
13. Low: `documents` justification inaccurate: query mode cross-checks params.doc_ids == documents (canonical_query.py:235-268); dropping loses that consistency check; scope still enforced by delegation.

## Additions after verification pass
14. Medium: seq assignment vs failed encode unspecified (§4.3/§4.4); a consumed seq before a failed encode -> boundary at n+2 -> Go gap = protocol error (W0 §3.4) -> worker ended, contradicting "never fatal". Rule: seq only on a written frame; replacement boundary reuses the failed frame's seq.
15. Low: error frame over 64 MiB -> boundary -> nothing persisted, where the fork's finally saves; not in §7 recorded deviations.
16. Low: §4.4 cites cq.boundary_code for schema_divergent:<t>.<c>; its regex [a-z_]{1,64} yields boundary_failure; the split is a new function.
Revisions: #1 -> Medium VERIFIED mechanism (non-stream break dropped: fork breaks identically at chat_api.py:1812). #12 cite :952/:980/:1142 only.
Verdict: ACCEPT WITH CHANGES (D14 decision and §8 order blocking before implementation). Codex said REWORK.
