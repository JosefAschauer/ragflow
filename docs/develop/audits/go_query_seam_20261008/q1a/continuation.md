# Q1-a2 — scroll continuation shape of the fork's retrieval core (2026-10-08)

Closes review R12 (`../review_gate_q1_plan_v2.md`): the inventory's fake answered every scroll with
`next_page_offset: null`, so no continuation request had been recorded.

## How it was measured

- Probe: `inventory_probe.py --paginate` (this directory), same container and isolation as `inventory.md`
  (`docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --tmpfs /tmp -v <q1a>:/tmp/q1a:ro
  --user 0:1000 --cap-drop ALL --security-opt no-new-privileges -w /sidecar --entrypoint /lab-python/bin/python
  ragflow-go-lab-app:local -B /tmp/q1a/inventory_probe.py <branch> --paginate`); image `sha256:ebdc7a26ff2c`,
  repo HEAD `4b1f348b8`, the vendored fork unchanged.
- With `--paginate` the fake answers a scroll as Qdrant does: matched points ordered by point id, `limit` per page,
  `next_page_offset` = the id of the next page's first point (`null` on the last page), a request `offset` starts the
  page at that id (inclusive). Hits of `points/query` decay more slowly (score `0.9 - 0.0005·rank`) so a 100-chunk page
  can fill. Without the flag the probe behaves as before (T1: 4 chunks, T7d: 2 chunks, as in `inventory.md`).
- The JSON gains `scrolls` (every scroll request body in full, its caller, the answer's `next_page_offset`) and
  `scroll_chains` (a request without `offset` starts a chain; a request with `offset` joins the chain on the same
  collection whose last answer returned that id; per chain the probe checks that every continuation equals the first
  request plus `offset` and nothing else).
- Branches (synthetic data, no production data):

| branch | setup | scroll site exercised |
|---|---|---|
| P1 | T7d (zero text hits, `document_ids: [D1]`) with 300 more chunks in D1 | S16 filter-only scroll, `search.py:1570` |
| P2 | V1 whose two page points list 300 more source chunks (303 distinct ids) | S21 hydration scroll, `search.py:890` (`_fetch_text_chunks_by_ids`) |
| P3 | V1 with 150 text members in distinct vision GROUPs, `page_size: 100`, `similarity_threshold: 0` | S18 (text) + S22 (vision) group lookups, `search.py:1101` |
| P4 | T9 with 150 members in distinct text GROUPs, `page_size: 100`, `similarity_threshold: 0` | S18 group lookup, `search.py:1101` |
| P1 + `--inject http:scroll-continuation` | P1, the first continuation request answered HTTP 500 once | `_retry` around the whole scroll loop |

## Result

| run | site | requests (offset sent → `next_page_offset` returned) | points | answer |
|---|---|---|---|---|
| P1 | S16 text `ragflow_<TA>` | 1: none → `d88d9602-…`; 2: `d88d9602-…` → `null` | 256 + 46 = 302 matched | code 0, 30 chunks, total 90 |
| P2 | S21 text `ragflow_<TA>` (filter `id` any of 303) | 1: none → `db892638-…`; 2: `db892638-…` → `null` | 256 + 47 = 303 | code 0, 30 chunks, total 94 |
| P2 | S18 / S22 | one request each (1 group id) | 0 / 1 | — |
| P3 | S18 text, then S22 vision (filter `id` any of 97) | one request each, `null` | 0 / 97 | code 0, 100 chunks, 98 with a group panel |
| P4 | S18 text (filter `id` any of 95) | one request, `null` | 95 | code 0, 99 chunks, 95 with a group panel |
| P1, continuation refused | S16 | 1: none → `d88d9602-…`; 2: `d88d9602-…` **refused (500)**; 3: none → `d88d9602-…`; 4: `d88d9602-…` → `null` | 256 + 256 + 46 | code 0, 30 chunks, total 90 (same answer); WARNING `qdrant_conn.py:955` |

Every chain: `continuation_rule_holds: true` (the continuation body equals the first body plus `offset`, the filter
digest is identical); no `Unmapped` crossing; every caller is `qdrant_conn.py:780` (`_iter_scroll_points`) ←
`:788` (`_scroll_points`) ← `:952` (`_retry`) ← the `search.py` line above.

### Recorded request bodies (KB ids named, `POST /collections/<collection>/points/scroll`)

P1, S16 — first request:

```json
{"filter": {"must": [{"key": "kb_id", "match": {"any": ["KB1"]}}, {"key": "doc_id", "match": {"any": ["d0c00001d0c00001d0c00001d0c00001"]}}, {"is_empty": {"key": "artifact_group_kind"}}, {"is_empty": {"key": "navigation_kind_kwd"}}], "must_not": [{"key": "available_int", "range": {"lt": 1.0}}]}, "limit": 256, "with_payload": true, "with_vector": false}
```

P1, S16 — continuation:

```json
{"filter": {"must": [{"key": "kb_id", "match": {"any": ["KB1"]}}, {"key": "doc_id", "match": {"any": ["d0c00001d0c00001d0c00001d0c00001"]}}, {"is_empty": {"key": "artifact_group_kind"}}, {"is_empty": {"key": "navigation_kind_kwd"}}], "must_not": [{"key": "available_int", "range": {"lt": 1.0}}]}, "limit": 256, "offset": "d88d9602-9c73-5321-b114-d955c6a48d5a", "with_payload": true, "with_vector": false}
```

P2, S21 — first request and continuation (the `id` list holds 303 values, shortened here; filter digest
`91cf89bb56443939` on both):

```json
{"filter": {"must": [{"key": "id", "match": {"any": ["vc1", "ms000", "ms001", "... 303 values"]}}, {"key": "kb_id", "match": {"any": ["KBV"]}}], "must_not": [{"key": "available_int", "range": {"lt": 1.0}}]}, "limit": 256, "with_payload": true, "with_vector": false}
{"filter": {"must": [{"key": "id", "match": {"any": ["vc1", "ms000", "ms001", "... 303 values"]}}, {"key": "kb_id", "match": {"any": ["KBV"]}}], "must_not": [{"key": "available_int", "range": {"lt": 1.0}}]}, "limit": 256, "offset": "db892638-8cb7-5c83-8cc7-ccffc9f41ab4", "with_payload": true, "with_vector": false}
```

## The rule (what the read gateway admits)

1. A continuation is the chain's first scroll request with exactly one key added: `offset`. Same collection, same
   `filter` (byte-equal after canonical JSON), `limit: 256`, `with_payload: true`, `with_vector: false`. This
   follows from the code: `_iter_scroll_points` (`qdrant_conn.py:758-785`) builds the filter and the vector spec
   once outside its loop and adds only `offset`. The gateway admits scrolls with `with_vector: false` only, first
   pages and continuations alike. That is sound for Q1: `with_vector` follows the caller's select fields
   (`need_vectors = requested_vector_field is not None`, `qdrant_conn.py:1367-1368`), and no Q1 scroll site selects
   a vector field. `retrieval_vector_field`, which `_fetch_text_chunks_by_ids` (S21) receives as `vector_column`
   (`search.py:2337-2342`), is only ever `None` (`search.py:1475`); `q_<n>_vec` enters `src` (S16) only for
   OceanBase and SereneDB (`search.py:1535-1536`); the group lookups (S18/S22) select payload fields only
   (`search.py:1086`). A scroll that asks for vectors is refused as `with_vector`; admitting one needs a
   recorded Q1 site that selects a vector field.
2. `offset` equals the `next_page_offset` the gateway itself returned on the previous page of that chain, and the
   chain belongs to the same request/token. Any other `offset` (forged, replayed from another chain, sent without a
   preceding page, or returned on an earlier run of a chain that has since restarted at page 1) is refused.
3. The first request carries no `offset`. After a failed page the fork does **not** resume: `_retry`
   (`qdrant_conn.py:948-958`, `ATTEMPT_TIME = 2`, 1 s sleep) wraps the whole `_scroll_points` list, so the retry
   restarts at page 1 without `offset` (measured: requests 3-4 of the refused run). The gateway therefore sees a
   fresh chain after a refusal, never a mid-chain resume; a refusal of a continuation that the gateway itself issued
   should not happen, and if a backend error causes it, the restart is an ordinary first request.
4. Every page's points are scope-checked like a first page (the filter already carries `kb_id`, and `doc_id` where
   given); the connector reads every page before applying `limit` client-side (`qdrant_conn.py:1493, 1520-1523`:
   P1 read 302 points, the route answered total 90), so a refused continuation would cost the whole site, not a tail.

## Sites that continue past one page

| site | shape | can continue | evidence |
|---|---|---|---|
| zero-hit retry with `document_ids` (`search.py:1570`) | S16 | **yes**: a document with more than 256 searchable chunks | P1 |
| vision hydration (`search.py:890`, `_fetch_text_chunks_by_ids`) | S21 | **yes**: more than 256 distinct source chunk ids across the vision candidates (up to `vision_topk` + `vision_sparse_topk` per vision collection, each listing its page's chunks) | P2 |
| group lookups (`search.py:1101`, `annotate_group_displays`) | S18 text, S22 vision | **no** through `/retrieval`: the ids are the GROUP ids of the returned page's members, at most `page_size` ≤ 100 (`pagination_utils.py:23-44`; `page_size > 100` raises before the route's `try`); filter `id` any of ≤ 100 → one page | P3 (97 ids), P4 (95 ids) |
| `retrieval_by_children` parents | S17 | not a scroll: `POST …/points` retrieve by ids (`search.py:2908`), no paging | `inventory.md` T8 |
| TOC, KG, tag KB, doc-meta scrolls | S3, S4, S6, S8, S9, S11 | same loop (`_iter_scroll_points`), so they would continue by the same rule; their parameters are refused in Q1 | code (`qdrant_conn.py:1493`) |

The rule is the same for every read-path scroll because all of them reach Qdrant through the connector's
filter-only `search()` branch (`qdrant_conn.py:1493`) → `_scroll_points` → `_iter_scroll_points`; the other callers of
`_iter_scroll_points` (`:1605`, `:1714`, `:1727`) are `update`/`delete`, write paths outside the query worker.

## Limits

Synthetic payloads and ids; the fake does not score (the slower decay only keeps hits positive). One request per
process, as in the inventory. The group-lookup bound assumes `/retrieval`'s own `page_size` limit; a caller of
`annotate_group_displays` with a larger list (none in Q1 scope) could continue by the same rule.
