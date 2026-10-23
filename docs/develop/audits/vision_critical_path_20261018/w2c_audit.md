# W2c audit: doc-meta readers, request shapes and gateway consumers (2026-10-23)

Revision r1 (after `review_w2c_audit_r1.md`, ACCEPT WITH CHANGES, all nine findings verified and taken): §0,
§1, §2 corrected; §4-§6 now carry the settled design. Inputs: `handover_s2g_w2c.md`, `w0_design_v3.md` §2.3 step 7, §2.5 (S26), §2.6 (S27), §9 rows S32/S33/S35,
`w2b_design.md` §2. Route: this audit (enumeration only, no code) → codex-code-reviewer TIER complex → design →
implement in `/home/jo/rf/ragflow_go-w2c` → implementation review (cap 2).

Shape ids: "S26", "S27", "S28" below are **gateway shapes** (the namespace of `q1a/inventory.md` S1-S25 and W0
§2.5/§2.6), not rows of the W0 §9 shape table, which reuses the same labels for other things.

## 0. Hard facts (verified 2026-10-23 in this session)

- Branch `spike/go-qdrant-rc1` at `2c7f26259`, main checkout `/home/jo/rf/ragflow_go`. `vision_sidecar` is
  bind-mounted live into the lab app containers; W2c changes only Go (`internal/forkquery`).
- **Who registers delegations today:** query mode only. `Registry.Register` ← `route/frame.go:70` ←
  `route/route.go:590`. `NewGateway` ← `internal/server/api/fork_retrieval.go:47` (and `gateway_test.go:198`).
  No Go code starts answer mode yet (W2d). So a W2c admission is reached only by query-mode workers until W2d.
- **Query mode reaches no doc-meta reader.** The Go route refuses `meta_data_filter` manual/auto/method and
  `metadata_condition` (codes `route/answers.go:166-169`) and reference-metadata enrichment (`RefuseMetadataEnrich`,
  `answers.go:182`; `route.go:203-218` mirrors `resolve_reference_metadata_preferences`; the enrichment refusal is
  applied after `Worker.Retrieve`, `route.go:418-437`, and the meta-filter refusals before it). The worker runs
  `chunk_api.py:531-597` only (`canonical_query.py:614`); enrichment is `:598-600`, never in the worker. `rag/nlp` has no `DocMetadataService`
  use. `_detect_symbol_domains` and `section_evidence` are answer-path only.
- **Answer mode sets `settings.docStoreConn` to the gateway connection** (`canonical_answer.py:294-300`,
  `ci.qdrant_connection`, `canonical_index.py:582-598`: the fork's real `QdrantConnection` with a REST
  `QdrantClient` at `<gateway>/qdrant`).
- **Serialized requests of the real fork client** (W2c recording, this session): `w2c/record_doc_meta.py` ran in
  `ragflow-go-lab-app:local`, `--network none`, `--volumes-from ragflow-go-app-ingestor-1` (read-only `/sidecar`,
  `/lab-python`), `python -B`, against a local fake Qdrant, calling the connection with the exact arguments
  `DocMetadataService` passes. Output: `w2c/recorded_doc_meta.json` (bodies verbatim; golden ids TA, KB1, KB2,
  D1, D2 of `gateway_test.go`). `git status vision_sidecar` clean after the run.
- **Cross-check against live traffic:** W2a's real TCM turns (`w2a/step0_d14b/step0_store.txt`, which logs bodies)
  sent 300+ S26 requests, all `{"ids":["<32-hex doc id>"],"with_payload":true,"with_vector":["dense"]}` (88 bytes),
  the recorded form byte for byte. No W2a log contains an S27 or S28 request (S33 was not reached: TCM's
  `symbol_domain` resolves; see §2).
- **Lab data:** `qdrant-go` holds `ragflow_doc_meta_18ae692a…` (W0 §2.5). Lab MySQL (`golab`, SELECT): the only
  active dialog, TCM `7e44d1a3…`, has `prompt_config.reference_metadata = {"include": false}` and
  `meta_data_filter = {"method": "disabled"}`.
- `idPattern` (`registry.go:69`) forbids `_` in ids, but named lab ids can still collide (review r1 F8): tenant
  `doc` with dataset `meta` yields vision collection `ragflow_doc_meta_vision`, which is also tenant `vision`'s
  doc-meta collection. `build` must refuse a delegation whose derived names collide (§3 item 1).

## 1. Impact checked

CodeGraph callers (this session) of each symbol W2c changes:

| Symbol | Callers | W2c consequence |
|---|---|---|
| `Gateway.serveQdrant` (`gateway.go:141`) | `ServeHTTP` | the only entry for every Qdrant route; the doc-meta arm goes here |
| `delegation.checkScroll` (`shapes.go:710`) | `serveScroll`; test helper `shapeOf` (`gateway_test.go:438`) | `shapeOf` classifies recorded cases; a meta arm must not change existing classifications |
| `delegation.checkPoints` (`shapes.go:833`) | `serveChecked`, `serveNeighbours` | reads payload `doc_id`; doc-meta payloads carry `id` → needs its own check, not a flag on this one |
| `Gateway.serveChecked` (`gateway.go:292`) | `serveScroll`, `serveQdrant` | takes `documents bool` and calls `checkPoints`; the meta shapes need a different point check |
| `Gateway.serveScroll` (`gateway.go:385`) | `serveQdrant` | chain/continuation machinery is collection-keyed and reusable as is |
| `Registry.build` (`registry.go:158`) | `Register` ← `route/frame.go:70` ← `route/route.go:590` | adds the doc-meta names to `collections` |
| test consumers (review r1 F3) | `TestVisionCollectionsAreDerived` (`gateway_test.go:1401-1419`) asserts the exact `collections` map and its length; `shapeOf` (`:452-470`) would label S26 as S17 | both updated for the doc-meta kind |
| `collectionKind` switch sites | `serveQdrant` (`:198` vision branch, `:161` index), `checkQuery` (`:506`), `checkScroll` (`:727`), `answerIndex` (`:545`) | each needs a doc-meta arm or an explicit refusal (§4) |

Serena (review r1): `serveChecked`'s closures are built only at `gateway.go:216-219` and `:412-430`.

## 2. Every fork reader of `ragflow_doc_meta_*` and its reach

Shape column = what `QdrantConnection` sends (recorded, §0). Reach: A = answer mode (W2d), Q = query mode.

| # | Fork reader (vendored) | Caller on the answer path | Wire requests | Reach |
|---|---|---|---|---|
| R1 | `get_document_metadata_or_raise` (`doc_metadata_service.py:877-901`) → `get` (`qdrant_conn.py:1175-1201`) | `section_evidence.py:149` (`OutlineCatalog.get`, outline of a section-selected document); `rag/prompts/generator.py:691` (`kb_prompt` document attributes, via `get_document_metadata`, which swallows `Exception`) | **S26** `POST …/points` `{"ids":[<doc id>],"with_payload":true,"with_vector":["dense"]}` | A: every ranked TCM turn (W2a: 300+ per run). Q: no. (`agentic_rag.py:529/969` also call it, dead: `pick_documents` returns `None` at `:509`) |
| R2 | `get_flatted_meta_by_kbs` (`:905-997`) → `search` (`:1337-`) → `index_exist` + `_scroll_points` | `vision_pipeline.py:149` (`_detect_symbol_domains`, when no selected kb names a loaded map, W0 §2.3); `dialog_service.py:1289` (`async_chat`) and `:5034` (`rag_agent`) (`apply_meta_data_filter` `metas_loader`, when the dialog's `meta_data_filter` is manual/auto/semi_auto); `:4677`/`:4827` are `async_ask`/`gen_mindmap`, which the answer worker never runs | **S27** `GET …/exists`; `POST …/points/scroll` `{"limit":256,"filter":{"must":[{"key":"kb_id","match":{"any":[kb…]}}]},"with_payload":true,"with_vector":false}`; continuation = the same plus a leading `"offset"` | A: music, Psychology and the 24 test fixtures (no `symbol_domain`); any dialog with a meta filter. Q: no (route refuses) |
| R3 | `filter_doc_ids_by_meta_pushdown` (`:1000-1044`) | `metadata_utils.py:301` (`_try_meta_pushdown`, before R2's fallback) | `GET …/exists` only: Qdrant has no `es` attribute, so `_filter_doc_ids_by_metadata_es` returns `None` (`:1062-1064`) and R2 runs | A: with a meta filter. Q: no |
| R4 | `get_metadata_for_documents` (`:1237-1274`) → `_search_metadata` (`:239-300`) → `index_exist`, **`create_doc_meta_idx` when the collection is missing**, then `search` | `enrich_chunks_with_document_metadata` (`reference_metadata_utils.py:64-120`) ← `dialog_service.py:1337`, `:1684` (`:4717` is `async_ask`, not reached) when `reference_metadata.include` is on — **the chat request alone can turn it on** (`reference_metadata` / `include_metadata` in the request payload override the dialog, `reference_metadata_utils.py:31-46`) | **S28 (new, not in W0)** `GET …/exists`; `POST …/points/scroll` `{"limit":256,"filter":{"must":[{"key":"kb_id","match":{"value":kb}},{"key":"id","match":{"any":[doc…]}}]},"with_payload":true,"with_vector":false}` (`kb_id` is a **string**, so `_build_filter` emits `match.value`); continuation with `"offset"`. `id` lists over `METADATA_ID_BATCH_SIZE` (10 000) are split into several first pages | A: any turn whose request or dialog enables reference metadata. Q: no (route refuses) |
| R5 | `get_metadata_keys_by_kbs` (`:1207-1235`) → `_search_metadata(kb, {"kb_id": kb})` | none on the answer path (callers are dataset routes) | would be S28 without the `id` clause | none. Stays refused |
| R6 | writers: `insert_document_metadata`, `update_document_metadata`, `delete_document_metadata`, `_drop_empty_metadata_table`, `batch_update_metadata`, `create_doc_meta_idx`, `delete_idx` | none on the answer path except R4's `create_doc_meta_idx` on a missing collection | `PUT /collections/<name>`, `PUT …/points`, `POST …/points/delete`, `DELETE /collections/<name>` | already `RefusalRoute` (`serveQdrant` route switch, `:150-155`) |

Notes on R2 and R4 behaviour that the gateway must tolerate:
- `search` scrolls the whole filtered collection on every call and slices `offset`/`limit` in memory, so
  `get_flatted_meta_by_kbs`' outer pages (1000) each start a new scroll chain from page 1. `serveScroll`'s
  `restartChain` already handles a first page restarting its chain.
- `get_flatted_meta_by_kbs` reads the collection of `kb_ids[0]`'s tenant but filters on every kb (multi-tenant
  dialogs miss the other tenants' metadata). This is fork behaviour that production has too. W2c does not change
  it, and the gateway check (every kb in `any` delegated) admits it.
- R2 swallows every `Exception` (`:995-997`), and `index_exist` catches `Exception` (`qdrant_conn.py:1168-1173`).
  A gateway refusal is `GatewayRefused`, a `BaseException`, so it escapes both and fails the turn (W0 §9 S33's
  mutant: a refused doc-meta `/exists` fails every music/Psychology turn).

## 3. Go consumers that W2c must touch (enumeration)

1. `Registry.build`: add `ragflow_doc_meta_<tenant>` for each delegation tenant (decision D1), and refuse the
   delegation when two derived names coincide (F8).
2. `serveQdrant` route switch: for the doc-meta kind admit only `GET /exists`, `POST /points` (S26) and
   `POST /points/scroll` (S27, S28). **Refuse** `GET ` (collection info, which relays today for any known
   collection: the fork never sends it on doc-meta, because `_ensure_sparse_schema`/`_ensure_text_indexes` skip
   metadata), `POST /points/query` and `PUT /index` on the doc-meta kind with `RefusalRoute`.
3. `POST /points` arm (`:195-219`): today it branches vision vs. everything else into `checkRetrieve` +
   `checkPoints(documents=true)`. Doc-meta needs `checkRetrieve` (the envelope is identical, recorded) plus a
   point check on payload `kb_id` only (§4: no document check; payloads carry `id`, not `doc_id`).
4. `checkScroll`: a doc-meta arm **before** the key-based switch (otherwise S27's kb-only filter falls to
   `documentScrollLeaf` and is refused for missing `doc_id`/exclusions, and S28's `match.value` clause is refused
   by `parseFilter`), selecting S27 or S28 by the clause set.
5. `serveScroll` → `serveChecked`: the doc-meta point check (payload `kb_id`) replaces `checkPoints` for this
   kind.
6. `checkQuery` / `answerIndex`: unreachable for the doc-meta kind once item 2 refuses those routes first; they
   keep their `refuse(RefusalRoute)` defaults.
7. `RefusalCodes`: no new code is needed (request refusals reuse `RefusalFilter`, `RefusalKBScope`,
   `RefusalWithVector`, `RefusalLimit`, `RefusalBody`, `RefusalRoute`; answers reuse
   `RefusalRetrieve` and `RefusalScroll`). If the design adds one, it goes into `RefusalCodes` and
   `QUERY.md`/`ANSWER.md`.
8. Docs: `QUERY.md`'s gateway section (shapes list), `ANSWER.md`'s read-gateway note (W2b: "as QUERY.md plus
   S26/S27"), and the package comment of `registry.go` ("S1-S23"), which W2c makes stale. QUERY.md/ANSWER.md live
   under `vision_sidecar/` (bind-mounted live): docs-only edits, merged when no ingestion task is RUNNING.

## 4. Admission per shape (revised after review r1)

Doc-meta reads are **dataset-scoped only**. The delegation's document restriction is not applied to any doc-meta
request or answer (review r1 F1/F2, verified): S27 must return every document of the datasets (W0 §2.6), so a
document check on S26/S28 protects nothing S27 does not already expose; and the fork's own document scope is wider
than the request's `doc_ids` (`apply_meta_data_filter` extends the base ids with the filter's matches,
`metadata_utils.py:225-277`; follow-up `hard_doc_ids` falls back outside the scope, `dialog_service.py:1462-1464`),
so a document check would refuse turns production serves. A doc-meta payload holds the document's metadata fields
and outline, not chunk content.

- **S26**: collection = a delegation tenant's doc-meta; body exactly `checkRetrieve`'s envelope (one id, payload,
  `with_vector: ["dense"]`, no filter). Answer: every point's payload `kb_id` ∈ delegation datasets; empty
  `result` admitted; non-200 relayed. Refusal: `RefusalRetrieve`.
- **S27**: `GET /exists` admitted (answer relayed, `false` included). Scroll filter exactly one `must` clause,
  `kb_id` `match.any`, every value delegated (several tenants' datasets allowed: the fork reads `kb_ids[0]`'s
  tenant collection with all kbs, production behaviour), no `must_not`; `limit` 256; `with_payload` true;
  `with_vector` false; optional `offset` under the existing continuation rules. Answer: every payload `kb_id`
  delegated. Refusal: `RefusalScroll`.
- **S28**: scroll filter exactly two `must` clauses, `kb_id` `match.value` = one delegated dataset and `id`
  `match.any` = a non-empty string list; envelope and continuation as S27. Answer: every payload `kb_id`
  delegated.
- Every other request on a doc-meta collection: `GET` info, `POST /points/query`, `PUT /index` → `RefusalRoute`;
  writes → `RefusalRoute` (existing switch); text or vision bodies on doc-meta and doc-meta bodies on text/vision
  collections are refused by kind.

## 5. Decisions (settled after review r1)

- **D1 — every delegation admits its tenants' doc-meta** (W0 §2.5/§2.6 as written). Query mode cannot reach a
  doc-meta reader (§0); a flag W2d could forget would reproduce the S33 failure. Pinned: a delegation still refuses
  every non-admitted doc-meta request.
- **D2 — S28 admitted** (operator rule for fork features: serve it, no refusal, W0 §2.3 step 7, D12); a chat
  request alone reaches it.
- **D3 — create on a missing collection stays refused** (`RefusalRoute`). Options were (a) refuse and record,
  (b) Go creates the empty collection itself (parity, review r1 F9). (a): a read path that writes is a production
  defect candidate, not behaviour to reproduce; it affects only tenants without a doc-meta collection on turns with
  reference metadata on. Register entry with the production fix.
- **Recorded for W2d (review r1 F1):** the existing chunk-content shapes (`checkPoints(documents=true)`, S16-S25)
  refuse documents outside `Delegation.Documents`; the fork's chat scope can exceed the request's `doc_ids` (meta
  filter union, `hard_doc_ids` fallback, pinned prior chunks). W2d must define `Documents` for answer mode to cover
  those paths, or leave it nil. Pre-existing, outside W2c.

## 6. Pins (one cell per input shape × path; each must fail on its named mutant first)

Recorded bodies come from `w2c/recorded_doc_meta.json` (copied into `internal/forkquery/testdata` with its
provenance), never hand-written.

| Cell | Input | Expected | Mutant it kills |
|---|---|---|---|
| P-S26a | recorded S26 body, answer points with payload `kb_id` ∈ delegation | admitted, forwarded once | doc-meta collection not registered |
| P-S26b | same, a point with payload `kb_id` outside | `RefusalRetrieve` | point check skipped for doc-meta |
| P-S26c | doc-restricted delegation, payload `id` outside the documents, `kb_id` inside, no `doc_id` | admitted | `checkPoints(documents=true)` reused / document check applied |
| P-S26d | S26 with `with_vector: false` / two ids / an extra key | `RefusalWithVector` / `RefusalBody` / `RefusalBody` | envelope loosened |
| P-S26e | answer `result: []`; answer HTTP 404 | admitted; 404 relayed | empty answer refused; non-200 rewritten |
| P-S27a | recorded `/exists` (answers true and false) and first scroll page | admitted, relayed | meta arm after the key switch (unreachable arm) |
| P-S27b | recorded continuation with the offset the previous page returned; an unseen offset; a repeated first page after a completed chain | admitted; `RefusalContinuation`; admitted | continuation bypass; restart refused |
| P-S27c | `any` names an undelegated kb | `RefusalKBScope` | admit any filter |
| P-S27d | `any` with datasets of two delegated tenants on one tenant's collection | admitted | tenant-of-kb check added |
| P-S27e | answer point with undelegated `kb_id` | `RefusalScroll` | check only the request |
| P-S27f | `with_vector: true` / `["dense"]`; `limit` 1000 | `RefusalWithVector`; `RefusalLimit` | envelope not checked |
| P-S27g | extra clause (`must_not`, an `is_empty`, a second key) | `RefusalFilter` | key set not exact |
| P-S27h | doc-restricted delegation, answer point of another document of a delegated kb | admitted | document check applied to S27 |
| P-S28a | recorded S28 first page and continuation | admitted | S28 not admitted / meta arm unreachable |
| P-S28b | `kb_id` value undelegated | `RefusalKBScope` | value not checked |
| P-S28c | answer point with undelegated `kb_id`; doc-restricted delegation with `id`s and answer ids outside the documents | `RefusalScroll`; admitted | answer not checked; document check applied |
| P-S28d | `kb_id` as `match.any` together with an `id` clause; `id` empty list; `id` non-string | `RefusalFilter` | shapes conflated; id list unchecked |
| P-S28e | unseen continuation offset | `RefusalContinuation` | continuation bypass |
| P-K1 | `/exists`, S26 and scroll on another tenant's doc-meta | `RefusalCollection` | tenant not checked |
| P-K2 | `GET` collection info, `POST /points/query`, `PUT /index?wait=true` on own doc-meta | `RefusalRoute` | info relayed; query/index reach doc-meta |
| P-K3 | `PUT` collection (D3), `PUT /points`, `POST /points/delete`, `DELETE` on doc-meta | `RefusalRoute` | (existing switch; pins D3) |
| P-K4 | S27/S28 bodies on a text and a vision collection; recorded S17 and S16 bodies on doc-meta | refused (`RefusalFilter`/`RefusalRoute` as the kind's checker answers) | cross-kind admission |
| P-K5 | delegation whose derived names collide (tenant `doc` + dataset `meta`, vision on, with tenant `vision`) | `Register` error | collision unchecked |
| P-K6 | `TestVisionCollectionsAreDerived` and every recorded case's `shapeOf` | doc-meta names present; existing classifications unchanged | map/shape drift |

`gateway_test.go:651` ("doc meta collection" → `RefusalCollection`) is replaced by P-K1 (another tenant) and the
admission P-S27a (own tenant). S33 (a music turn end to end) is an answer-mode/e2e pin for W2d, not a Go unit
pin; W2c records it as open.

## 7. Residuals and open items

- S33 end to end needs W2d's answer pool; W2c proves the gateway half only.
- D3 deviation (create on a missing collection) → register entry with the production fix.
- W2d: `Delegation.Documents` semantics for answer mode (§5, review r1 F1).
- The multi-tenant miss in R2 is production behaviour; register candidate, not W2c.
- W2d (impl review r1 N2): `restartChain` lets a second identical first page cancel a concurrent run's pending
  offset. If answer mode runs two identical S27 scrolls under one token at once, the slower one gets
  `RefusalContinuation`. W2d checks whether that can happen.
- Outcome: merged `1aaa63116` (implementation `51a664698`), `review_w2c_impl_r1.md` SHIP.
