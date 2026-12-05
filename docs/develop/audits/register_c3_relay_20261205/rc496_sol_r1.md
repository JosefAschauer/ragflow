# RC-496 register diff review r1

Reviewer: codex gpt-6.2-sol (profile: default), findings verified in-model against source.

## Impact checked
- delete_chunk_images (vendored): codegraph callers -> reset_document_for_reparse (document_api_service.py:204), rm_chunk (chunk_api.py:1350), _purge_document_chunks (document_service.py:1602), cleanup_partial_document_index (task_executor.py:510, references). Matches the four callers in the entry and twin_c3f5_class.md "Vendored call chains" (:57-58).
- cleanup_partial_document_index: callers do_handle_task, run_vision_sidecar; replaced in index mode (canonical_index.py:533/950 per prior audit). _purge_document_chunks: remove_document, _sync_progress (API settle).
- Prod get_fields / delete_chunk_images: git show c3f5/guarded-deletes and 8da920188^.
- Go readers: DocumentService.deleteDocumentChunkImages (document_parse.go:921-966), EnginePurger.imageRefs (forkrun/purge.go:255-271), Client.scrollMatching (vision_lifecycle.go:31-59), VisionDocumentImageIDs (:155-190). Engine dispatch: forkQdrantRouter (engine/fork_qdrant_router.go) sends fork-profile datasets to qdrant.DocEngine.Search (docengine.go:351-417) and other datasets to ChunkStore.Search -> list (chunkstore_search.go:266-268, :333-369).

## Findings
1. UNIT: RC-496 Go-twin citation (non-fork clear). VERDICT: FIX (Low, citation). REASON: chunkstore_search.go:404-410 is searchPlan.result, used only by the dense/lexical paths; the filter-only request from deleteDocumentChunkImages goes to ChunkStore.list. Conclusion (every point becomes a row) still holds. EVIDENCE: chunkstore_search.go:266-268 (plan.text==nil && plan.dense==nil -> list), :333-369 (list, row at :307-323), :404-410 (result, called from :430, :488). SCOPE: register line citing chunkstore_search.go.
2. UNIT: RC-496 Go-twin citation (stops). VERDICT: FIX (Low, citation). REASON: document_parse.go:945 is only the empty-raw-page stop; the Total stop is :963. EVIDENCE: document_parse.go:945 `if result == nil || len(result.Chunks) == 0`, :963 `if int64(offset+len(result.Chunks)) >= result.Total`. SCOPE: same register sentence.
3. UNIT: RC-496 "Where (prod)" wording. VERDICT: FIX (Low, precision). REASON: on c3f5/guarded-deletes one loop covers text, generation vision and legacy vision collections, so the stop affects all three scans; before U3 the text and vision loops were separate, each with the same break. "The code was the same before U3" is true for the stop rule only. EVIDENCE: prod c3f5/guarded-deletes document_service.py:868-885 (collections list, single loop, break :881-882); 8da920188^ separate loops, both `if not fields: break`. SCOPE: RC-496 Where bullet.
4. UNIT: RC-496 fork purge text reader (optional). VERDICT: OPTIONAL. REASON: the fork purge's Search goes to qdrant.DocEngine (bounded), which follows the scroll cursor and appends a row per point; the entry cites only purge.go. EVIDENCE: fork_qdrant_router.go dispatch; docengine.go:395-416. SCOPE: add the docengine.go citation if wanted.

## Verified clean
- Defect claim correct: get_fields drops a hit whose img_id/display_img_id are both absent or None (prod qdrant_conn.py:2104 dict comprehension, :2114 `if mapped:`); prod Qdrant search scrolls every point then slices offset:offset+limit (:1802), so an all-image-free page of 1000 ends the scan while later pages hold refs. Empty-string values survive and do not trigger it.
- Line ids: prod get_fields 2094-2116 (2093 before U3); vendored get_fields 1981-2003; vendored scan loops 791-825; purge.go 255-271; vision_lifecycle.go 31-59, 155-176 (function runs to 190); 8da920188 = U3, 73a32b6b2 = U0, both only on c3f5/guarded-deletes.
- Class D: all four vendored callers end at API routes, the API settle loop, or the replaced index-mode cleanup (prior audit, re-checked by Codex against canonical_validate.py:278, canonical_bootstrap.py:607, canonical_index.py:950).
- Go: no projection-stop twin in any of the three readers.
- RC-485/RC-488 relay text: R2-1a behaviour matches the committed code (per-collection probe+scan, ids of earlier pages kept, delete all, raise first, cleanup failure logged). "23/23 mutants" is a relay claim; the commit says "All mutants killed".

## Verdict: APPROVE WITH CHANGES
