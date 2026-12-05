# RC-464 option (a): lab vendored `search` callers on index / enrich / vg paths (read-only, 2026-12-05)

Vendored tree: vision_sidecar/vendor (manifest source_head 22bb64331). Lab vendored `QdrantConnection.search`:
vendor/rag/utils/qdrant_conn.py:1507; probe :1526 (`self.index_exist(index_name, "")`), empty return :1538-1539;
`index_exist` :1320-1325 (`_retry(client.collection_exists)`, any exception -> False). For a query without match
expressions search issues `_scroll_points` (:1672, i.e. POST /collections/{c}/points/scroll).
Prod's strict form (prod working tree, uncommitted): `_collection_exists_strict` = `_retry(client.collection_exists)`
without the except (ragflow_p1 rag/utils/qdrant_conn.py:1408-1411), used by search; `index_exist` wraps it (:1413-1418).
Seed: ragflow_p1 docs/develop/audits/aftermath_cleanup_20261204/enumeration_rc464_search_callers.md (prod lines).

Method: reach from each mode's fork entry points with an import-resolved AST call graph
(scratchpad reach2.py; heuristic: bare names / module attrs / self methods / obj.f to classes visible in the caller's
module; function refs passed as args count). Reverse check (rev.py): every search-bearing function not reached was
grepped in the reached files; hits were in unreached functions (build_chunks, raptor helpers, dialog_service).
Each kept hit read by hand. Outputs: index_reach_full.txt, enrich_reach.txt, vg_reach.txt, *_fns.txt.

## Q1 + Q3 per mode

### Index mode (canonical_index.py:877 `index`) -> NO search call runs
- Fork calls: embed_chunks (:922), settings.docStoreConn = qdrant_connection (:929), create_idx (:930),
  ChunkService.insert_chunks (:933), executor.run_vision_sidecar (:954, vision only), TaskHandler._build_toc thread
  (:928), _process_toc_thread, PostProcessor.insert_toc_chunk.
- Only search reached (380 fns): DocumentService.delete_chunk_images (vendor api/db/services/document_service.py:791,
  sites :798 text index, :814 vision index) via run_vision_sidecar (task_executor.py:1738) ->
  cleanup_partial_document_index (task_executor.py:507; called :1841/:1850).
- Guard: install_vision_adapters (canonical_index.py:950, before :954) sets
  `executor.cleanup_partial_document_index = keep_partial_index` (canonical_index.py:533; body returns None, :517-520).
  Consequence after (a): unchanged (not executed).

### Enrich mode (canonical_enrich.py:956 `enrich`; docStoreConn = ci.qdrant_connection at :972)
Path: enrich -> TaskHandler._run_artifact_enrichment (canonical_enrich.py:992; vendor task_handler.py:690);
dry run: canonical_enrich.py:990 -> dry_run (:939) -> load_ordered_chunks_for_enrichment.
1. artifact_enrichment.py:172 (load_ordered_chunks_for_enrichment :136), via task_handler.py:778 (and dry_run).
   Collection ragflow_<tenant> (search.index_name, vendor rag/nlp/search.py:108). Guard index_exist :160 before it.
   Empty -> [] -> groups [] -> keep_gids {} (task_handler.py:888) -> gc_stale_group_points deletes every GROUP point
   of the doc -> version stamped (:950). DESTRUCTIVE-ON-EMPTY.
2. artifact_enrichment.py:1891 (gc_stale_group_points :1855), via task_handler.py:889. Collections ragflow_<tenant>
   and ragflow_<tenant>_<kb>_vision (vision_rag.py:114-122, suffix :33). Guard index_exist :1885 per collection.
   Empty -> no stale points -> nothing deleted -> run continues to stamp (GC skipped). Not destructive; stale GROUPs kept.
3. artifact_enrichment.py:1950 (gc_stale_member_stamps :1915), via task_handler.py:895, only when removed_gids
   non-empty. Collection ragflow_<tenant>. Guard index_exist :1939. Empty -> 0 stamps cleared. Not destructive.
(Discarded false positive: `str(doc.run)` resolved to DocumentService.run -> task_service chunk_list; no call exists.)

### VG mode (canonical_vg.py:426 `build`; docStoreConn = ci.qdrant_connection :377; retriever = Dealer(docStoreConn) :379)
4. visual_graph.py:2223 `settings.retriever.search` (Dealer.search, rag/nlp/search.py:1613; no question -> :1681
   `self.dataStore.search(...)`, no try) in run_visual_graph_for_kb (:1970), via canonical_vg.py:455 ->
   TaskHandler._run_visual_graph (task_handler.py:627, call :678). Collection ragflow_<tenant> (:2195). No
   index_exist guard. Runs after the marker-row delete (:2220) inside the build lease (:2208).
   Empty -> `leftover.ids` empty -> cleanup verification passes (:2228) -> insert. Verification certifies clean on empty
   (not a delete itself).

## Q2 transport
- All three modes: the fork's real QdrantConnection built without its constructor, QdrantClient REST at
  gateway_url + "/qdrant" (canonical_index.py:607-622). Gateway = internal/ingestion/forkindex/gateway.go.
- Probe request GET /qdrant/collections/{c}/exists: route gateway.go:649 (read, no check). Collection admission
  gateway.go:896-915: attempt.Collection (:898), attempt.VisionCollection, visionReadName for reads (:901; set to
  <Collection>_<kb>_vision for enrichment, enrichment.go:170), VG vision reads (:905, visualgraph.go:187-196).
  Collections: enrich Collection = TenantCollection = "ragflow_"+tenant (forkrun/sidecar.go:110, enrich.go:188/200);
  VG Collection same (visualgraph.go:188/195).
- (a) admitted but nonexistent: forwarded (gateway.go forward, status passed through :1054); Qdrant's 200 exists:false
  -> client False -> clean empty. Not a refusal.
- (b) not admitted: 403 "foreign collection" (gateway.go:913) or "request not admitted" (:883), recorded as the
  attempt's first Refusal (record, :553-565). Tests: gateway_test.go:189, enrichment_test.go:755, visualgraph_test.go:498.
  Today index_exist turns the 403 into False (empty); Go: enrich run -> failed EnrichmentRefused/CodeGatewayRefused
  whatever the child did (enrich_failure.go:353-358), unless the gateway already wrote the stamp (stamp wins,
  :311-327); VG -> not success (visualgraph.go:258, :317-318); index -> refusal only context (sidecar.go:346-355).
- Backend failure: forward error -> 502 "qdrant unavailable" (:1038); enrichment attempt records backend (:1036);
  Qdrant 5xx passed through, recorded for enrichment (:1043). VG read failures are not recorded (only vg mutations, :1031-1033).

## Q3 consequence after strict search (lab callers)
- All 4 searched collections are admitted in their mode (Collection / visionReadName), so the 403 branch does not
  arise for them; a missing collection answers a clean 200 false -> UNCHANGED (strict probe does not fire).
- Delta only when the probe itself fails (502 from gateway or Qdrant 5xx) after the caller's guard passed:
  - #1 :172 raises instead of [] -> propagates (task_handler.py:960 catches only _EnrichmentLeaseLost;
    canonical_enrich.py:993-1000 re-raises) -> no GC, no stamp; Go: backend recorded -> waiting unavailable
    (enrich_failure.go:364-369). Today: [] -> GC every GROUP + stamp -> "done" (stamp wins).
  - #2 :1891 raises instead of skip -> no stamp; same Go classification.
  - #3 :1950 raises instead of 0 -> no stamp; same.
  - #4 visual_graph.py:2223 raises instead of passing verification -> canonical_vg.py:456-458 status error -> Go
    failure; delete already forwarded so Mutated -> wipe (visualgraph.go:262-280).
- Index mode: no caller (patched out).
NOT TRACED: dynamic hops the heuristic resolver cannot see (obj.f on classes not imported in the caller module,
getattr/callback dispatch); mitigated by the reverse grep only.
