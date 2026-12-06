# U6: store-layer reach and Go twin check (prod E1, E2, E3)

Read-only. Prod read via `git show c3f5/guarded-deletes:<path>`. Lab paths are under /home/jo/rf/ragflow_go. Vendored lab line numbers differ from prod (the vendor runs about 100 lines behind prod for qdrant_conn.py); both are given where it matters.

## Verdicts

- E1 (Infinity search swallows get_table): C.
- E2 (ES/OS search ignores `_shards.failed`): C.
- E3 (Qdrant offset paging re-scrolls per page): C for the canonical enrich callers (per-doc run lease excludes the same-doc removal that would shift rows). One Go twin site (`ChunkStore.list` on the upstream surface) is UNSETTLED because its paged callers were not enumerated.

## E1 — Infinity search swallows get_table errors

UNIT: E1 (prod `rag/utils/infinity_conn.py:205-215`)
VERDICT: C (Go twin exists; Infinity is not the lab store; no vendored reach)
REASON: Vendored Infinity is unreached: `DOC_ENGINE` defaults to elasticsearch and only `=infinity` builds `InfinityConnection`; every canonical mode that touches the doc store overwrites `docStoreConn`. Go twin: the per-table `GetTable` error is skipped unless it is connection-level, and when every table is skipped the call returns an empty success. Go twin matters only after an Infinity cut-over.
EVIDENCE:
- `vision_sidecar/vendor/common/settings.py:172` DOC_ENGINE default "elasticsearch"; `:433` ESConnection; `:436` InfinityConnection only for infinity; `:31` module imported but not instantiated as doc store.
- No DOC_ENGINE in `docker/compose.go-lab.yml` or `docker/compose.go-stack.yml` (literal search, INFERRED as "not set, so default").
- Overwrites: `canonical_abstain.py:321`, `canonical_answer.py:346`, `canonical_bootstrap.py:603` (Closed), `canonical_enrich.py:972`, `canonical_index.py:929`, `canonical_plan.py:237` (DeniedDocStore), `canonical_query.py:615` (Closed), `canonical_vg.py:377`.
- `canonical_validate.py`, `canonical_probe.py`, `canonical_admit.py`: no `docStoreConn` or `.search(` (empty awk result).
- Go `internal/engine/infinity/chunk.go:1167-1180`: GetTable error; `isConnectionLevelError` true sets `queryErr`, otherwise `continue` (1179) silently.
- `isConnectionLevelError` (`internal/engine/infinity/client.go:400-421`) matches transport markers only (eof, connection reset, broken pipe, i/o timeout, deadline exceeded, tprotocolexception, transport is not open, no route to host). A server-side or bind error is therefore skipped silently.
- Go `chunk.go:1515-1516`: error only when `allResults` and `totalHits` are both empty and `queryErr` is set. So one table answering hides a failed table (partial reported complete), and all tables failing with non-transport errors returns `&types.SearchResult{...}` (1521-1525) with nil error.
- Go `checkoutDatabase` (`client.go:307-343`) returns its error: not the twin.
- Go consumers checked (codegraph callers of the interface Search, 20 of 63 listed): the writer that deletes on a Search result is `replaceDirtyWikiProducts` (`internal/ingestion/task/knowledge_compiler_wiring.go:312-376`). An empty silent result leaves stale wiki rows (no delete) and the compile reports success. Not a false delete. Other Search consumers were not enumerated.
SCOPE: lab Go Infinity engine (`internal/engine/infinity/chunk.go:1167-1180, 1515-1516`), only if Infinity goes live. No vendored change needed.

## E2 — ES/OpenSearch search ignores `_shards.failed`

UNIT: E2 (prod `rag/utils/es_conn.py:329-336`, Medium, SUSPECTED)
VERDICT: C (Go twin exists; ES not the lab store; vendored reach absent)
REASON: Vendored ES/OS search is unreached (same overwrite evidence as E1; OpenSearch selected only for DOC_ENGINE=opensearch). Go ES search path reads neither `timed_out` nor `_shards` from search responses. No Go OpenSearch engine exists.
EVIDENCE:
- Go `internal/engine/elasticsearch/chunk.go:1759-1801` (`searchOneIndex`): status check, decode into `SearchResponse`, return `convertESResponse(...)` (1800). No `timed_out`, no `_shards`.
- Go search-after path: `chunk.go:1834-1846` and `executeSearchRequest`; the whole file has `"timed_out"` only at `:1189`, in the delete-by-query path (`:1187-1194`).
- `internal/engine/` contains no opensearch directory (clickhouse, elasticsearch, infinity, kvrocks, nats, oceanbase, qdrant, serenedb, types, vastbase).
- Go `client.go:242,368-369` reads shard counts and failed_shards only for index-stats and error parsing.
SCOPE: lab Go ES search (`internal/engine/elasticsearch/chunk.go:1759-1801`, search-after path), only if ES goes live.

## E3 — Qdrant offset paging re-scrolls per page

UNIT: E3 (prod `rag/utils/qdrant_conn.py:1772, 1791, 1802`; `:534-536`; SUSPECTED)
VERDICT: C for the canonical enrich callers (reached; the same-document removal that shifts rows is excluded by the per-document run lease). UNSETTLED for the Go twin `ChunkStore.list` (upstream surface; paged callers not enumerated).
REASON: Vendored search with no dense, sparse, multivector or text expression re-scrolls the full filtered set on every call and slices by offset, so a removal of an in-filter row between two calls shifts later rows. Canonical callers: `gc_stale_group_points` (`artifact_enrichment.py:1889-1906`), `load_ordered_chunks_for_enrichment` (`:170-197`), `gc_stale_member_stamps` (`:1948-1964`, comment `:1943-1946` states the hazard). The shift needs a removal from the same filter during the loop. Run lease: `forkrun_<doc_id>` (`internal/ingestion/forkrun/lease.go:24-39`, `HoldRunLease`) is taken by the enrichment run (`internal/ingestion/service/fork_enrichment.go:117-127`, run under `held` at `:146`), by document purge (`fork_document.go:434`, `forkrun/purge.go:404`), and by parse runs (`fork_document.go:333`). A same-doc GROUP removal is therefore excluded during enrich. `restitch_group_displays` (`artifact_enrichment.py:1532`) has no non-test caller in the index, so it is unreached.
EVIDENCE (lab vendored line numbers):
- `vendor/rag/utils/qdrant_conn.py:1507` `search` begins; `:1541-1545` expression lookups; `:1671-1672` the else branch (no dense/sparse/text) runs `self._retry(self._scroll_points, ...)` on every call.
- `:1690-1691` `_sort_hits(index_hits, order_by)`; `:1696-1697` sort when `order_by.fields` is set; `:1701-1702` `hits = all_hits[offset:offset + limit]`.
- `:534-536` `_sort_hits` returns the input unchanged for an empty `OrderByExpr`, so the gc enumeration is in raw scroll order (INFERRED: point-id order, unstable under deletes).
- `:824-851` `_iter_scroll_points` follows `next_offset` to the end; `:853-854` `_scroll_points` lists it. Each call restarts from the beginning.
- Callers reached from canonical modes: `task_handler.py:778` (load_ordered), `:889` (gc_stale_group_points), `:895` (gc_stale_member_stamps); `canonical_abstain.py:324` (load_ordered). Reach through `canonical_enrich.py:972` and `canonical_abstain.py:321` (`ci.qdrant_connection`, `canonical_index.py:607-623`).
- Skipped-row cost: gc skip leaves a stale GROUP (stale parent still ranks, the §5 double-chip the docstring names, `:1857-1862`). The function returns normally with the proven `removed` set only (`:1880-1903`), so no live row is deleted and no false removal is reported, but the caller treats GC as complete. Ordering skip drops a member or breaks adjacency (grouping degraded, no delete).
- Concurrency: `canonical_enrich.py:489-493` takes `lock_key(kb, doc)`; `artifact_enrichment.py:1874-1875` and `:1932` require the per-doc lock and parse-generation check.
- Residual not traced: `load_ordered` filters `available_int=1` (`:167`), so a same-doc availability toggle by a path that does not take `forkrun_<doc_id>` could shift it. I did not trace the chunk-toggle writers. gc's filter has no availability field.
- Go Qdrant `DocEngine.Search` (`internal/engine/qdrant/docengine.go:351-417`) is shape-gated: MatchExprs, RankFeature or OrderBy refused (`:355-357`); filter must be exactly `{doc_id}` (`:365-367`); otherwise `unsupported` (an error, not a silent empty). Within the accepted shape it scrolls the whole collection per call (`:395`, `scrollChunks` `:421-449`) and slices `[Offset:Offset+Limit]` in memory (`:400-415`). The Offset callers found (`dataset_structure_graph.go:778-780, 908-909, 1020-1021`; `memory.go:1924-1933`; `dataset_artifact_service.go:92-101`) all pass multi-key filters, so they are refused, not silently shifted. Go DocEngine is therefore C.
- Go upstream twin: `internal/engine/qdrant/chunkstore_search.go:333-369` `ChunkStore.list`. Without order it scrolls only `offset+limit` rows from the start on each call (`:349-359`, `scrollUpTo` at `chunkstore_update.go:284-321`, a cursor scroll) and windows (`:368`). A removal between two paged calls shifts rows. Whether live upstream-surface callers page with Offset > 0 was NOT enumerated. Verdict UNSETTLED until those callers are listed (`codegraph callers list` / the ChunkStore Search callers, reached through `fork_qdrant_router.go:257-271` when the dataset is on the upstream surface).
SCOPE: Python: `artifact_enrichment.py:1889-1906, 1948-1964` (a page-keyed or id-keyed enumeration would remove the shift; a gc skip-to-error would convert the silent skip into a retry). Go: `internal/engine/qdrant/chunkstore_search.go:333-369` (if live Offset callers exist) and `internal/engine/qdrant/docengine.go:395-415` (no change needed while the shape gate holds).

## Open items for the lead

1. E3 Go upstream-surface callers of `ChunkStore.list` with Offset > 0 (UNSETTLED). Decides whether the Go twin becomes A.
2. E3 chunk availability toggle writers for a document, and whether they take `forkrun_<doc_id>` (the `available_int` shift in `load_ordered`).
3. E1/E2 full non-test consumer list of the interface `Search` (only 20 of 63 callers were read; `replaceDirtyWikiProducts` is the only deleting consumer identified).

## Method
- Prod spans: `git -C /home/jo/rf/ragflow_p1 show c3f5/guarded-deletes:<path>` saved to scratchpad and read.
- Go: codegraph `explore`, `node`, `callers`; awk over Go and Python for literals (Grep tool unavailable this session; Bash pipes to sed/grep were blocked by a hook).
- Vendor: direct reads of `vendor/rag/utils/qdrant_conn.py`, `artifact_enrichment.py`, `task_handler.py`, `settings.py`.
- Not checked: Go run lease holder for the Python enrich call beyond `fork_enrichment.go:146` (INFERRED that the enrich call runs under `held`); Go ES search-after body beyond the timed_out/_shards grep.
