# Review: Q1-vg — visual-graph neighbour expansion through the read gateway (uncommitted, 2026-10-09)

Reviewer: codex gpt-6.1-sol (profile: default). Read-only `codex exec -s read-only`, exit 0, log
`/tmp/ragflow-go-codex-review-q1vg-85e652c2.out` (no `apply_patch`; the review scope's files are unchanged after the
run; the untracked `vision_sidecar/{harness/gen_auth_goldens.py,test_auth_goldens.py,testdata/q1_auth_goldens.json}`
and `internal/forkquery/route/` files are the concurrent agent's work). Codex reported 2 findings and SHIP WITH FIXES;
Claude checked both against the code (finding 4 below is Codex's 1, downgraded; finding 2 is Codex's 2, widened), and
added findings 1, 3 and 5 from its own probes: the drop version run in the lab image, Go mutants, and production
read-only counts.

Scope: `git diff HEAD --` `internal/forkquery/{shapes.go,gateway.go,gateway_test.go,testdata/recorded_requests.json}`,
`q1a/inventory.md`, `vision_sidecar/harness/{gen_retrieval_goldens.py,q1_fake_gateway.py}`,
`vision_sidecar/{test_canonical_query.py,test_retrieval_goldens.py,testdata/q1_retrieval_goldens.json}`,
`fork_defects_for_production.md`, untracked `q1vg_plan.md` / `q1vg_report.md`. Checked against the vendored
`rag/nlp/search.py:613-710`, `rag/visual_graph.py:77,238-296`, `rag/utils/qdrant_conn.py:1297-1326` and `q1a/continuation.md`.
Concurrent work: no `VisualGraph` delegation flag is in `shapes.go` / `gateway.go` / `registry.go` at review time
(`grep VisualGraph` finds only `shapeVisualGraph` / `checkVisualGraphFilter`), so there is nothing half-finished to
note in those files. Bytes judged: `git diff HEAD -- internal/forkquery/shapes.go internal/forkquery/gateway.go |
sha256sum` = `b6fd50979c699d4cccb9296820c6f8548beb9c2d0a9779ab518ff3d08636be5a` at the last test run; a later diff
with another hash has not been reviewed. The route-golden integration in `internal/forkquery/route/` was not judged.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | `q1vg_plan.md:70-72`; `vision_sidecar/test_canonical_query.py:828-845` | The plan says the lab's VG2 answer "differs from the fork's only by the cross-document neighbours (and the `total`/`doc_aggs`)". That is false: dropping `vnb` moves the later neighbours `vn1`/`vn2` one RRF rank up, so the in-scope chunks score differently. The worker test pins only the document set and the chunk count, so the lab's VG2 ranking is not pinned anywhere. Observed (probe in the lab image, `--network none`, fake gateway with `scope_documents=[DV]`): lab `vc4` 0.013968253968253968 vs golden 0.013816738816738817, lab `vc5` 0.01375473484848485 vs golden 0.013607742537313432; total 6 vs 7; `doc_aggs` `[DV: 6]`. Failure: a route golden built as "the fork's VG2 minus the DVB chunk", which the plan's "the route goldens record VG2 that way" invites, fails on `similarity`/`vector_similarity`/`term_similarity` of `vc4`/`vc5`. Worse, a regression that reorders or rescores the in-scope neighbours passes the worker test. | Correct the plan sentence (the drop also shifts the RRF tail ranks of later neighbours). `q1_retrieval_goldens.json` records the *fork's* VG2 answer by design (it pins F-Q-16), so no committed artifact states what the lab must answer for VG2, and the route-golden integrator would have to invent one. Pin the lab VG2 answer durably, in one place both streams read: either in `test_vg2_…_is_dropped` (full chunk list with similarities, `total` 6, `doc_aggs` `[DV: 6]`, as the probe printed) or as an explicit route-golden override. Tell the route-golden integration that VG2's expected Go answer is that lab answer, not the fork golden with one chunk removed. | VERIFIED (probe run; golden read) |
| 2 | Medium | `q1vg_report.md:14,25-26,39,66,72,98`; `q1a/inventory.md:326`; `q1vg_plan.md:93` | The drop is recorded consistently in `serveNeighbours`, the plan's scope table, `fork_defects_for_production.md` F-Q-16 and the fake gateway. The report, the inventory and parts of the plan still describe the superseded **refuse** policy. Report: "VG2 refused at the fetch" (`:14`); "Lab choice: **refuse** … a document-restricted TCM vision request … is refused in the lab" (`:25-26`); the passing test is named `…_is_refused` (`:39`, renamed `…_is_dropped` at `test_canonical_query.py:828`); mutation m2 mutates `serveChecked(..., false, ...)`, a call S25 no longer makes (`:66`); m8 ran against the renamed refusal test (`:72`); open question 2 still asks the operator to confirm "the refuse choice" (`:98`). Inventory (f): "a neighbour outside refuses the request" (`:326`). Plan: work item 2 "VG2 is refused by the fake gateway's document post-check" (`:93`). (The plan heading "(not fixed in the lab: vendored source stays byte-identical)" at `:52` is ambiguous rather than wrong: the vendored code is unchanged and the fix sits in the gateway. Saying "fixed at the gateway" would remove the ambiguity.) Failure: the report's evidence (test run, mutation table) is for code that no longer exists, and a reader of the report or the inventory expects `neighbour_scope` refusals for document-restricted TCM requests. | Rewrite the report's Implemented / Decisions / Test results / Mutation table / Open questions for the drop, and re-run m2/m8 against `serveNeighbours` and the `…_is_dropped` test. This review re-ran both kinds of check; see "Verified clean". Fix inventory (f) and plan work item 2. | VERIFIED (all lines read) |
| 3 | Low | `q1vg_plan.md:72-74` vs `fork_defects_for_production.md` F-Q-16 "Fix in the fork" | The plan justifies not refilling a dropped neighbour's slot "as production's fix would also leave it unless it filters before choosing". F-Q-16 itself recommends filtering "before choosing (`neighbor_point_ids`) and before fetching", which **does** refill the slot. The lab's fix is therefore not the fix it reports to production. Failure: once production applies F-Q-16 as written, a hit whose top-`neighbor_k` neighbours include a cross-document one and that has a further in-document neighbour gets that neighbour in production but not in the lab. Lab and production then diverge on exactly the requests F-Q-16 is about. (The golden world does not reach this: `vp1pk`'s third candidate is the already-retrieved `vp2pk`.) | Record the divergence honestly: "lab drop after choosing ≠ recommended fork fix (filter before choosing)", in the plan and in F-Q-16's Lab line. Alternatively, recommend the lab-equivalent fix to production. Pick one and state it. | VERIFIED (code and docs read) |
| 4 | Low (Codex: Medium) | `vision_sidecar/harness/q1_fake_gateway.py:43,526-529` | The fake's S25 rule mirrors only Go's drop. A restricted fetch silently drops a point without `doc_id` (Go refuses `neighbour_scope`), and a point of a foreign dataset is returned (Go refuses). `NEIGHBOUR_REFUSAL` is a dead constant left from the refuse version. Downgraded: neither case is reachable in the fake world (the per-dataset vision collection holds KBV points only, and every vision point has `doc_id`). The worker's handling of an S25 refusal is pinned by refusal injection (`test_refusal_at_every_swallow_site…`, S25 row), and Go's refusals by `TestNeighbourFetchIsCheckedAfterTheRead`. | Delete `NEIGHBOUR_REFUSAL`. Optionally make the fake answer 403 `neighbour_scope` for a restricted fetch row without `doc_id` or with a foreign `kb_id`, so that the fake states Go's full S25 rule. | VERIFIED (code read; Codex mutated in memory) |
| 5 | Low | `q1vg_plan.md:8`, `q1vg_report.md:25`, `fork_defects_for_production.md:421` | The production figure "10,983 of 41,237 cross-document" counts rows whose `source_id` holds two entries. Counted by the endpoints' documents (`from_entity_kwd` doc ≠ `to_entity_kwd` doc), there are **11,178** cross-document edges (27.1 %). 195 cross-document edges carry a single `source_id` entry. Failure: F-Q-16 understates the defect's reach. `source_id` is not a reliable cross-document marker, which matters for anyone re-measuring or cleaning by `source_id`. | Use 11,178 (by endpoint) in all three places, and note the 195 single-`source_id` cross-document edges in F-Q-16 as an observation for production. | VERIFIED (full read-only scroll of `ragflow_18ae…` with the S24 marker filter for KB `415b04a6…`: 41,237 rows, 10,983 with ≥ 2 `source_id`, 11,178 cross-document by endpoint, 195 mismatches, e.g. `fig:bcd65adf…:155:…` → `fig:40a0dbb2…:121:…` with `source_id ["40a0dbb2…"]`. All 40 distinct endpoint documents, including the four missing from those rows' `source_id` (`bcd65adf…` 55, `ae97b567…` 99, `dadab854…` 40, `5f6b2536…` 1), exist as `document` rows of KB `415b04a6…` (SELECT on `rf-mysql-1`). The 195 are real cross-document edges, not edges to stale ids.) |

## Verified clean

- **S24 shape vs the fork.** `search.py:663-676` sends `knowledge_graph_kwd`, `visual_graph_kwd`, `important_kwd`
  and one of `from_entity_kwd`/`to_entity_kwd`, then `kb_id` from `Dealer.search`'s `kb_ids`. There is no
  `available_int`, `doc_ids` or `must_not`, because `get_filters` (`:1321-1334`) only copies keys present in the
  request. `checkVisualGraphFilter` (`shapes.go:316`) requires exactly those keys, pins the three marker values,
  allows one endpoint key, and forbids `must_not`/`is_empty`. A scroll that names `visual_graph_kwd` on a vision
  collection hits the `visionCollection` case first and is refused there. S4/S6 (no `important_kwd`, or
  `entities_kwd`) fail `sameKeys` or the value pins. Continuations reuse `serveScroll`'s chain rule unchanged;
  `test_vg_relation_scroll_continues_by_the_chain_rule` passes (300 rows → first page plus `offset`).
- **Figure-name pattern vs production.** `figureName` (`shapes.go:67`) admits every production name and id: endpoint
  ids are 16-hex, max page 1658 (scan of all 41,237 rows), and payload `id`s in all 8 production `_vision`
  collections (103,535 points) match `[A-Za-z0-9-]{1,64}`. 0 vision points lack `doc_id` (`is_empty` count per
  collection). The fork's `fig::<page>:<id>` name for a doc-less candidate, which Go would refuse, therefore does not
  occur in production data.
- **S25 shape and multi-collection order.** `get_points_payloads` (`qdrant_conn.py:1297-1326`) walks
  `_vision_collection_names` (per-dataset first, legacy last). It sends `GET …/exists`, then `retrieve(ids=uuid5…,
  with_payload=True, with_vectors=False)`, and carries unfound ids forward. `checkNeighbourFetch` admits exactly
  `{ids, with_payload: true, with_vector: false}`. Under the drop, a dropped id stays "remaining" and is asked for
  again in the next collection, where it is dropped again. Observed in the lab-image probe: per-dataset fetch of 4
  ids, then legacy fetch of `qid("vnb")` only. This is an extra lab-only read, and harmless: production has no
  legacy `ragflow_<tenant>_vision`.
- **`serveNeighbours` rewrite** (`gateway.go:324-372`). `checkPoints(…, false)` first rejects non-object items,
  payload-less points and foreign `kb_id`, so the later unchecked type assertion cannot panic. The envelope is decoded
  with `UseNumber` and re-marshalled as a map, so `status`/`time` are kept (seen in the mutant output:
  `"status":"ok","time":0`). An all-dropped answer marshals `result: []` (non-nil slice). A missing `doc_id` under a
  restriction refuses. Only `Content-Type` is copied from upstream, so there is no stale `Content-Length` (`writeResponse`).
- **No out-of-scope chunk through another read.** A dropped neighbour is never appended (`if not chunk: continue`,
  `search.py:687-688`), so no S21 hydration is issued for it. Any S21 page would in any case be doc-checked
  (`serveChecked(…, shape != shapeVisualGraph, …)`; S21 is `documents=true`). `total`/`doc_aggs` derive from the
  surviving chunks; the probe shows `total 6` and `doc_aggs [DV: 6]`. S24 relation pages reach the worker with
  foreign document ids inside names and `source_id`, but these feed only `neighbor_point_ids` and never reach the
  answer.
- **Goldens.** 237 old cases are identical (per-case JSON compare: 237/237). Codex checked separately that the old
  case bytes are retained verbatim. Header `id_map`/`world` gain `DVB`. VG0/VG1/VG2 were added.
- **Production configuration claims.** `knowledgebase`: TCM and History have `visual_graph_enabled true`,
  `neighbor_k 2`; the others are false or null (SELECT). There is no `ragflow_<tenant>_vision` collection.
  Every TCM relation row is `available_int 0` (41,237/41,237).

## Tests touched

- Go `internal/forkquery/gateway_test.go`: `TestRecordedRequestsAreAdmitted` (VG, VGdoc), `TestRefusals` (S24/S25
  rows), `TestNeighbourFetchIsCheckedAfterTheRead`, `TestRelationPagesAreScopedByDataset`. Re-run here in the pinned
  offline builder: all PASS. Go mutants, applied with `go test -overlay` so the tree stayed untouched: (a) no drop
  (`if e.docs == nil` → `if true`) is caught by `same_dataset,_document_excluded` and `payload_without_doc_id,_restricted`;
  (c) a doc-less point kept instead of refused is caught by `payload_without_doc_id,_restricted`.
- Python, lab image `ragflow-go-lab-app:local` (`ebdc7a26ff2c`), `--network none`, ran here: `test_vg1_…`,
  `test_vg2_…_is_dropped`, `test_vg0_…`, `test_vg_relation_scroll_…`: 4/4 OK. Codex also ran them through
  `docker exec` in the ingestor (log: "Ran 4 tests … OK"), plus `test_retrieval_goldens.CommittedGoldenTests` on the
  host (log line 4152: "Ran 12 tests … OK", incl. `test_visual_graph_goldens_pin_the_expansion_…`). Not re-run here: the full `test_canonical_query`
  module and the two swallow-site tests.
- Missing pins: the lab VG2 ranking (finding 1); `UseNumber` preservation, because a mutant that drops `UseNumber`
  survives (the test payload's only number is `4`).
- Unit tier, untagged, no external services: correct.

## Verdict

**SHIP WITH FIXES.** No runtime scope leak was found. S24/S25 match the vendored fork's reads, the drop is
implemented correctly and killed by its mutants, and production facts hold apart from the count in finding 5.
Before commit: correct the evidence record (finding 2), pin and correctly describe the lab VG2 answer (finding 1),
and record the lab-vs-recommended-fix divergence (finding 3). Findings 4 and 5 are small edits.
