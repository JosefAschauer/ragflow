# Q1-vg — visual-graph neighbour expansion through the read gateway (report, 2026-10-09)

> **Superseded in part (main session, 2026-10-09; review `review_q1vg.md`).** The S25 policy changed from *refuse* to
> *drop* (F-Q-13 fixed in the lab, `q1vg_plan.md` "Lab choice"): `gateway.go` `serveNeighbours` refuses a point outside
> the delegated datasets and, under a document restriction, removes points of other documents from the answer. Every
> statement below about VG2 being refused, "Lab choice: refuse", the test `…_is_refused`, mutation m2 (on a
> `serveChecked` call S25 no longer makes), m8 (run against the renamed test) and open question 2 is superseded:
> - Tests now: `TestNeighbourFetchIsCheckedAfterTheRead` (Go: dropped point absent, foreign dataset and missing `doc_id`
>   refuse; number preservation pinned by the d3 integration); sidecar `test_vg2_cross_document_neighbour_under_document_ids_is_dropped`
>   (worker answer = `testdata/q1_lab_answers.json`, the lab's pinned VG2 answer; the fake gateway drops as Go does).
>   Lab runtime: the 4 VG worker tests OK; `internal/forkquery` ok.
> - Mutations now: Go "no drop" and "keep a point without doc_id" (reviewer, `go test -overlay`) → the Go test fails;
>   fake gateway without the drop → the VG2 worker test FAILED; both restored.
> - Production count: 11,178 cross-document `visually_similar` relations (not 10,983; see the plan).
> - Open question 2 (operator confirmation of *refuse*) is void: the standing rule "fix fork defects in the lab, record,
>   report" decides it.


Plan: `q1vg_plan.md`. Branch `spike/go-qdrant-rc1`, uncommitted working tree (no commit, no push, no stash).
Production was read only (`SELECT` on `rf-mysql-1`, `count`/`scroll` on `localhost:6333`); the lab containers were
not restarted; the sidecar files were edited in place with no RUNNING ingestion task (checked before each edit and
before installing the regenerated goldens: `ingestion_task` RUNNING = 0).

## Implemented

| item | files |
|---|---|
| Fork-side world and goldens: KBV's visual graph (flag `visual_graph`: relation rows as production stores them, unretrieved neighbour points, a second KBV document `DVB`), cases VG1 / VG2 / VG0; regenerated goldens (3 cases added, 237 existing cases byte-identical, header `id_map`/`world` gain `DVB`) | `vision_sidecar/harness/gen_retrieval_goldens.py`, `vision_sidecar/testdata/q1_retrieval_goldens.json` |
| Fake gateway: the same world; the S25 answer rule (a by-id vision fetch answering a point outside `scope_documents` → 403 `neighbour_scope`) | `vision_sidecar/harness/q1_fake_gateway.py` |
| Worker tests: S24/S25 digests (`S24/from`, `S24/to`, `S25`; plus the doc-restricted S19/S20 digests the goldens already had), VG1 equals its golden with the recorded bodies, VG2 refused at the fetch, VG0 sends no relation scroll, a 300-row relation scroll continues by the chain rule; golden pins of the expansion and of the fork defect | `vision_sidecar/test_canonical_query.py`, `vision_sidecar/test_retrieval_goldens.py` |
| Recorded request bodies (cases `VG`, `VGdoc`; recorder: scratchpad `record_vg.py` on the worker harness, vectors truncated as the file's convention) and the inventory section (f) | `internal/forkquery/testdata/recorded_requests.json`, `docs/develop/audits/go_query_seam_20261008/q1a/inventory.md` |
| Gateway: S24 (`checkVisualGraphFilter`: pinned marker values, one endpoint, figure-name pattern with document scope, `kb_id` scope, no exclusions, `Vision` delegations only; pages checked by dataset only) and S25 (`checkNeighbourFetch`: payload-only ids on a vision collection; answer checked for dataset and documents, refusal `neighbour_scope`); `parseFilter` split out of `checkFilter`; `checkPoints` gained the `documents` switch; `serveChecked` passes it | `internal/forkquery/shapes.go`, `internal/forkquery/gateway.go` |
| Gateway tests: recorded VG/VGdoc admitted and classified (`visualGraphShapes`), 25 refusal rows (S24 mutations incl. the S4/S6 GraphRAG shapes, S25 envelope), `TestNeighbourFetchIsCheckedAfterTheRead`, `TestRelationPagesAreScopedByDataset`; the former "retrieve on a vision collection → route" row became "neighbour fetch with the dense vector → with_vector" | `internal/forkquery/gateway_test.go` |

`canonical_query.py` and the vendored fork were not changed. `internal/forkquery/route/`, `labdata/` and the ledger
were not touched.

## Decisions recorded (q1vg_plan.md)

- Fork defect for production: `_expand_visual_neighbors` ignores `document_ids` (27 % of TCM's `visually_similar`
  edges are cross-document: 10,983 of 41,237). Lab choice: **refuse** (`neighbour_scope`), consistent with S17/S21;
  consequence: a document-restricted TCM vision request with a cross-document neighbour is refused in the lab.
  Minor siblings: no `available_int` check on fetched neighbours; the relation search correctly applies no
  availability filter.
- S24 is gated on the delegation's `Vision` flag; the gateway cannot see `visual_graph_enabled` (open question below).

## Test results

Lab image `ragflow-go-lab-app:local` (`sha256:ebdc7a26ff2c`), `--network none`, sidecar mounted from the ingestor:

```
python -B harness/gen_retrieval_goldens.py > testdata/q1_retrieval_goldens.json   (exit 0; 240 cases: 237 unchanged + VG1, VG2, VG0)
python -B -m unittest -v test_retrieval_goldens                                   Ran 13 tests in 58.672s  OK (skipped=1: the audit dir is outside the mount)
python -B -m unittest test_canonical_query                                        Ran 57 tests in 321.564s  OK
  (incl. test_vg1_visual_graph_neighbours_equal_the_golden, test_vg2_cross_document_neighbour_under_document_ids_is_refused,
   test_vg0_master_gate_sends_no_relation_scroll, test_vg_relation_scroll_continues_by_the_chain_rule: ok)
python -B -m unittest -v test_canonical_query.QueryWorkerTests.test_refusal_at_every_swallow_site_surfaces_and_the_worker_answers_next
                                 test_canonical_query.QueryWorkerTests.test_backend_failure_at_a_swallow_site_stays_fork_behaviour
                                                                                  Ran 2 tests in 32.759s  OK
  (added after the full module run: refusal-injection rows for the S24 scroll and the S25 fetch — refused: true, the
   worker answers the next request — and a persistent 500 on S24 swallowed into genuine vision hits only, no S25)
```

Go, pinned builder (`builder-test.sh ./internal/forkquery/ -count=1 -v`), after `gofmt` (clean):

```
--- PASS: TestRecordedRequestsAreAdmitted (0.30s)      (23 recorded cases incl. VG, VGdoc)
--- PASS: TestRefusals (0.88s)                         (25 new rows: 16 S24, 9 S25; one row replaced)
--- PASS: TestNeighbourFetchIsCheckedAfterTheRead (0.08s)
--- PASS: TestRelationPagesAreScopedByDataset (0.01s)
--- PASS: TestRefusalCodesNeverMapToRouteErrors (0.01s)
ok   ragflow/internal/forkquery 2.287s
```

## Mutation table

Each mutation applied to the source, the targeted tests run, the source restored (sha256 verified equal before/after).

| # | mutation | run | observed |
|---|---|---|---|
| m1 | S24 marker values not pinned (`visualGraphMarkers` loop removed) | `TestRefusals` | FAIL: relation_scroll_other_marker, other_relation_kind, two_relation_kinds, entity_rows |
| m2 | S25 answer not checked for documents (`serveChecked(..., false, ...)`) | `TestNeighbourFetchIsCheckedAfterTheRead` | FAIL: same_dataset,_document_excluded; payload_without_doc_id,_restricted |
| m3 | S24 admitted without the vision branch (`!e.Vision` gate removed) | `TestRefusals` | FAIL: relation_scroll_without_vision |
| m4 | S24 `must_not` admitted | `TestRefusals` | FAIL: relation_scroll_with_the_availability_exclusion |
| m5 | figure names not scoped to the documents | `TestRefusals` | FAIL: relation_scroll_figure_of_another_document |
| m6 | S24 pages checked for `doc_id` (`documents` true for every scroll) | `TestRelationPagesAreScopedByDataset` | FAIL |
| m7 | S25 empty id list admitted | `TestRefusals` | FAIL: neighbour_fetch_empty_ids |
| m8 | fake gateway: S25 document post-check disabled (`if False and documents …`) | `test_vg2_cross_document_neighbour_under_document_ids_is_refused` (lab image) | `FAILED (errors=1)` — the test did not pass (output filtered to the summary lines; cause not quoted); file restored (sha256 equal) |

Not mutation-tested: the generator's `visual_graph_enabled` patch (a golden regeneration per mutation, ~4 min); its
effect is pinned indirectly by VG0 (gate off → no relation scroll, VG0's golden has no vision-hit neighbour chunks).

## Route-golden entries the main session must add (`internal/forkquery/route/golden_test.go`, read-only here)

`TestGoldenClassification` requires every golden case to be classified, so it fails against the regenerated
`q1_retrieval_goldens.json` until these are added:

| where | entry |
|---|---|
| `throughWorker` (b) | `"VG1 visual-graph neighbours (visual_graph_enabled, neighbor_k 2)"`, `"VG2 visual-graph neighbours with document_ids [DV] (the fork appends the cross-document neighbour)"`, `"VG0 visual_graph_neighbor_k 2, visual_graph_enabled false (master gate)"` — all `group: success`, answered through the worker like `V1 vision` |
| `visionOn` | the same three names: `true` (fixture `vision: true`, frame carries the TCM vision model and SPLADE) |
| `frameWant` | `"VG2 …": {"doc_ids": []any{"<DV>"}}` (as `V1 vision with document_ids`) |
| `parserConfig`, `case g.IDMap["KBV"]` | fixture flag `visual_graph` → `pc["visual_graph_enabled"] = true` unless the fixture has `visual_graph_enabled: false` (VG0), and `pc["visual_graph_neighbor_k"] = 2` (the generator's `parser_config`, `gen_retrieval_goldens.py`) |
| world | `world.documents` and `id_map` gain `DVB` (`d0c0000d`×4, dataset KBV); nothing to add if the world is seeded from the golden header, otherwise a document row for `DVB` |

No new request parameter and no refusal-code mapping change: `neighbour_scope` is in `forkquery.RefusalCodes`
(`TestRefusalCodesNeverMapToRouteErrors`).

## Open questions

1. `VisualGraph` delegation flag: should the route set a flag from the first vision dataset's `parser_config`
   (`visual_graph_enabled` and `visual_graph_neighbor_k > 0`) so that S24/S25 are admitted only for datasets with the
   graph on? Today every `Vision` delegation admits them (a route change, `internal/forkquery/route/`).
2. The refuse choice makes `document_ids` + visual graph fail often on TCM. Alternatives (drop at the gateway, or a
   production fix that fetches neighbours with a `doc_id` filter) are recorded in the plan; the operator should
   confirm before Q1-e measures TCM with `document_ids`.
3. Review by `codex-code-reviewer` (gpt-6.1-sol) has not been run for this diff.
