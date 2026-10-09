# Q1-vg — admit the fork's visual-graph neighbour expansion through the read gateway (plan, 2026-10-09)

Closes `review_lab_test_data_import_plan.md` F1 (gate side): TCM's visual graph is supported in Q1 (operator
decision 2026-10-09), so the two reads `Dealer._expand_visual_neighbors` issues (`vendor/rag/nlp/search.py:620-710`)
must be recorded shapes of the read gateway instead of refusals. Production facts probed read-only on 2026-10-09:
`knowledgebase` TCM (`415b04a62bad11f1b4cf95d41b044d0b`, tenant `18ae692a25c011f0b40b0242ac140007`) has
`visual_graph_enabled: true`, `visual_graph_neighbor_k: 2` (History too; Psychology, music, the test KBs: false/null);
`ragflow_<tenant>` holds 41,237 `visually_similar` relation rows of the TCM KB; 11,178 of them join figures of two
different documents (counted by the documents in the two endpoint names; 10,983 carry both documents in `source_id`,
195 only one — review_q1vg.md finding 5); no legacy `ragflow_<tenant>_vision` collection exists. A production relation row:

```
{"id": "83eb40f40cab97a4", "from_entity_kwd": "fig:1ea7cf83…:611:e14d1d75bcadaaa2", "to_entity_kwd": "fig:1ea7cf83…:610:f781bb2a6e240c78",
 "knowledge_graph_kwd": "relation", "visual_graph_kwd": "vg1", "important_kwd": ["visually_similar"], "weight_int": 4,
 "source_id": ["1ea7cf83…"], "kb_id": "415b04a6…", "available_int": 0, "content_with_weight": "{\"description\": …}", …}
```

No `doc_id`; `from_entity_kwd`/`to_entity_kwd` are strings `fig:<doc_id>:<page>:<vision point id>` (`visual_graph.py:77`).

## The two reads (code path, verified by recording in the lab image)

Both run only after the vision branch produced candidates (`search.py:612-615`) and only when the first vision
dataset's `parser_config` has `visual_graph_enabled` truthy and `visual_graph_neighbor_k > 0` (`:640-646`). A failure
inside is swallowed into "genuine hits only" (`:708-710`, `except Exception`), but `GatewayRefused` is a
`BaseException` (`canonical_query.py:55`), so a refusal still fails the request.

**(a) S24 — relation scroll on the first tenant's text collection**, twice per request (`field` = `from_entity_kwd`,
then `to_entity_kwd`; `:663-676`). `Dealer.search` with no question → `dataStore.search` with no match expression →
`_scroll_points` (`qdrant_conn.py:1493`): `GET …/exists`, then `POST /collections/ragflow_<tenant_ids[0]>/points/scroll`
with `limit 256`, `with_payload true`, `with_vector false`, paginated by the continuation rule (`q1a/continuation.md`;
each field is its own chain). Filter (`get_filters` `:1321-1334` + `_build_filter` `:529-578`): `must` =
`knowledge_graph_kwd ∈ ["relation"]`, `<field> ∈ names`, `important_kwd ∈ ["visually_similar"]`,
`visual_graph_kwd ∈ ["vg1"]`, `kb_id ∈ kb_ids` (the request's datasets); **no `must_not`, no `is_empty`**: the request
carries no `available_int`, so the availability exclusion is absent — which is what lets the rows (all
`available_int: 0`) match. No `PUT …/index` (that is on the dense/hybrid sites only). `size` =
`max(1024, 64·len(names))` is applied client-side after the scroll.

**(b) S25 — by-id payload fetch on the vision collections** (`dataStore.get_points_payloads`, `qdrant_conn.py:1297-1326`):
for each of `_vision_collection_names(tenant_ids, kb_ids)` (per-dataset first, the legacy tenant-wide name last) while ids
remain: `GET …/exists`, then `POST /collections/<vision>/points` with `{"ids": [<uuid5 of the point id>, …],
"with_payload": true, "with_vector": false}`. Distinct from S17 (text collection, one id, `with_vector: ["dense"]`).
No filter: the ids come from the relation rows' other endpoints.

## Scope rules the gateway applies

| shape | admitted when | request rule | answer rule |
|---|---|---|---|
| S24 | delegation has `Vision` (the fork reaches it only after vision candidates); text collection of the delegation | scroll envelope as every scroll (`limit 256`, payload on, no vectors); `must` holds exactly `kb_id`, `knowledge_graph_kwd`, `important_kwd`, `visual_graph_kwd` and exactly one of `from_entity_kwd`/`to_entity_kwd`; the three marker values are pinned (`["relation"]`, `["visually_similar"]`, `["vg1"]`) so the refused GraphRAG shapes S4/S6 (`kb_id, knowledge_graph_kwd[, entities_kwd, visual_graph_kwd]`) stay refused; no `is_empty`, no `must_not`; `kb_id` ⊆ delegated datasets; every name matches `fig:<doc>:<page>:<point>` and, when the delegation names documents, `<doc>` is one of them (the names are the figure names of the request's own vision candidates, which the vision search already restricted to those documents) | every page's points: `kb_id` ⊆ delegated datasets only (relation rows carry no `doc_id`; the delegation's documents are enforced on the names, above, and on S25) |
| S25 | vision collection of the delegation (`Vision` already implied) | `ids` a non-empty list of uuid strings / unsigned integers, `with_payload true`, `with_vector false`, nothing else | every returned point: `kb_id` ⊆ delegated datasets, else the whole request is refused (`neighbour_scope`); when the delegation names documents, a point of another document (of a delegated dataset) is **removed from the answer** (F-Q-13 fixed in the lab, below); a point without `doc_id` under a restriction refuses |

Continuations of S24 pages follow the existing chain rule unchanged.

## Fork defect recorded for production (not fixed in the lab: vendored source stays byte-identical)

**`_expand_visual_neighbors` ignores `document_ids`.** `neighbor_point_ids` (`visual_graph.py:238-296`) keeps only the
point id of the other endpoint (`parsed[2]`), the fetch is by id without a filter, and the function never receives
`doc_ids`. With `document_ids` set, a `visually_similar` neighbour in another document of the same dataset is appended
to the vision candidates (and its source chunks are hydrated by S21 without a `doc_id` filter). The answer then carries
chunks of documents the request excluded. With 27 % of TCM's edges cross-document this is frequent. Two smaller
siblings: the fetched neighbour is not checked for `available_int` (a disabled vision page can be appended; the fork
checks `vision_context_only_b` and navigation only), and the relation search is correct in **not** applying the
availability filter (the rows are stored `available_int: 0` by design, `qdrant_conn.py:886-888`).

**Lab choice (main session, 2026-10-09): drop — F-Q-13 fixed in the lab.** The operator's standing rule for fork
defects found in the lab is "fix in the lab, record as deviation, report to production". The fix is the behaviour the
fork's own code intends (the expansion appends neighbours of the request's candidates; the request excluded the other
documents): under a document restriction the gateway removes points of other documents from the S25 answer, the
fork's expansion skips them as neighbours it could not fetch (`if not chunk: continue`), and their source chunks are
never hydrated (S21 is not reached for them). A point outside the delegated datasets still refuses the whole request
(the security boundary). This is a recorded exception to the gateway's "never filtered" rule, limited to S25 under a
document restriction (`gateway.go` `serveNeighbours`). The lab answer differs from the fork's by more than
the cross-document chunks: without them the in-scope neighbours move up in the RRF fusion, so similarities, `total` and
`doc_aggs` change too; the lab's exact VG2 answer is pinned in `vision_sidecar/testdata/q1_lab_answers.json` and the
route goldens record VG2 as a lab fix against it. The neighbour slot a dropped neighbour took is not refilled
(`neighbor_point_ids` chose before the fetch). Production's recommended fix (F-Q-13: filter before choosing) refills
it, so once production applies that fix the two diverge for hits whose top-k neighbours include a cross-document one;
the lab then takes production's fix by a re-vendor (per-commit operator decision, L1) and the gateway drop becomes a
no-op. Recorded here and in F-Q-13. Reported to production as F-Q-13
(`../fork_defects_for_production.md`).

## Interplay with the delegation's `Vision` flag

S24 is admitted only for `Vision` delegations; S25 only on vision collections, which exist only for `Vision`
delegations. The gateway does not see `visual_graph_enabled`: a text-only delegation never reaches these reads, and a
vision delegation whose dataset has the graph off never sends them. A `VisualGraph` delegation flag set by the route
would narrow S24/S25 to datasets with the graph on; that is a route change (`internal/forkquery/route/`), listed as an
open question for the main session, not done here.

## Work items

1. Generator (`harness/gen_retrieval_goldens.py`) and fake gateway (`harness/q1_fake_gateway.py`): world flag
   `visual_graph` (KBV `parser_config` gains `visual_graph_enabled: true`, `visual_graph_neighbor_k: 2`; the text
   collection gains `visually_similar` relation rows and one `adjacent` row; the per-dataset vision collection gains
   unretrieved neighbour points (one in a second KBV document `DVB`) with their source text chunks). Cases: VG1
   (unrestricted), VG2 (`document_ids: [DV]`: the golden shows the cross-document chunk — the defect), VG0 (neighbor_k
   set, `visual_graph_enabled` false: no expansion). Regenerate `testdata/q1_retrieval_goldens.json`.
2. Worker tests (`test_canonical_query.py`): S24/S25 digests; VG1 equals its golden with shapes S24×2 + S25; VG2: the
   fake gateway drops the cross-document point (as Go's `serveNeighbours`) and the worker's whole answer equals the
   lab answer pinned in `testdata/q1_lab_answers.json` (similarities, total and doc_aggs differ from the fork's golden:
   the in-scope neighbours move up in the fusion); VG0 sends no S24; a 300-row relation scroll continues by the
   chain rule. `test_retrieval_goldens.py`: the committed VG2 golden contains the foreign document's chunk.
3. Record the request bodies (worker harness in the lab image) into `internal/forkquery/testdata/recorded_requests.json`
   (cases VG1, VGdoc) and `q1a/inventory.md` (section (f)).
4. Gateway: `shapes.go` S24/S25 checks, `gateway.go` dispatch and the kb-only page check for S24, refusal code
   `neighbour_scope`; tests in `gateway_test.go`; mutation table in the report.
