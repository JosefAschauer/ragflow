# D0a — qdrant DocEngine progress

## Decisions (with fork refs; vendor = vision_sidecar/vendor)
- Import cycle: internal/engine/global.go (package engine) already imports internal/engine/qdrant
  and calls qdrant.NewDocEngine → qdrant cannot import internal/engine. Assertion goes in an
  external test package (qdrant_test). internal/engine/types is cgo-free and importable.
- Metadata collection name = "ragflow_doc_meta_" + tenant (doc_metadata_service.py:118-129).
  Schema: create_doc_meta_idx qdrant_conn.py:1022-1030 → vectors {dense: size 1, Cosine}, on_disk_payload.
  Point: _make_point :858-907 → payload {id, kb_id, meta_fields} (no available_int for metadata),
  vector {dense: [0.0]} (_metadata_vector :224), id = _to_qdrant_point_id(id) (:169).
- UpdateMetadata: Qdrant has no replace_meta_fields → doc_metadata_service.py:602-640 path:
  exists(get) → delete({"id": doc}) + insert; else insert. Metadata delete adds no kb_id (qdrant_conn.py:1709-1710).
- DeleteMetadataKeys: fork batch path doc_metadata_service.py ~1530: empty → delete, else update (delete+insert).
- Search (filter-only) mirrors qdrant_conn.search scroll branch :1487-1504: no default available_int filter,
  total = exact match count, slice offset/limit. IncludeUnavailable therefore has no effect (ES same).
- DeleteChunks mirrors delete :1706-1744: kb_id added, scroll ids, delete wait=true, re-scroll verification.
- UpdateChunks: fork update :1586-1704 → available_int / pagerank_fea are not lexical source fields
  (text_lexical.py:26-36) → payload-only overwrite; Go uses set_payload (same net payload).
- Pagerank: fork stores PAGERANK_FLD="pagerank_fea" (common/constants.py:382) as payload, scores it
  in _rank_feature_score :412-431; dataset_api_service.py:779-791 updates {kb_id}→{pagerank_fea:v}
  and {exists}→{remove}. → SupportsPageRank true, both shapes implemented.
- delete_idx :1137-1157: for a non-empty dataset_id it is a NO-OP. Go DropChunkStore(kb) deletes all
  kb points instead (stronger); "" (whole text collection) refused: needs TextLexicalMigrator SQL state.
- index_exist :1159-1164 swallows errors → Go returns them.
- Ping: fork health() = get_collections (:963) → GET /collections.

## Open / divergences
- (resolved, see Fence) Lexical-migration fence now injected as TextWriteFence.
- crud.go:684 DeleteMetadata {doc_id: []}: metadata rows carry no doc_id → mapped to payload id.
- wiki_refresh.go:174 deleteDocumentGeneratedChunks {doc_id, kb_id, available_int: 0} called in reparse path.

## Implementation (2026-10-04)
- Files: internal/engine/qdrant/docengine.go (new), docengine_test.go (new), docengine_assert_test.go (new,
  external pkg), connector.go (request→send split for GET /collections; package/Client comments), COVERAGE.md.
- Added beyond literal contract (callers in scope need them): DeleteChunks accepts a kb_id equal to the
  dataset (wiki_refresh.go:155,174), {doc_id, kb_id, available_int} (wiki_refresh.go:174, reparse path);
  pagerank removal {exists}→{remove} (dataset/update.go:378) since SupportsPageRank=true.
- Search: no available_int default; IncludeUnavailable ignored (ES and fork scroll branch the same).
- Metadata {doc_id: [..]} (crud.go:684) mapped to payload id (ES engine's literal doc_id term deletes nothing).

## Fence (coordinator request)
- NewDocEngine(client, fence TextWriteFence); nil fence → ErrTextWriteFenced (fail closed).
- Consulted in DeleteChunks / UpdateChunks (→ DropChunkStore) after shape validation, before any HTTP.
- Metadata and read paths never consult it; vision collections refused before it.
- global.go:75 still calls NewDocEngine(client): package engine + external assert test fail to compile
  until the main agent wires the fence.

## Tests
- CGO_ENABLED=0 go test (assert file temporarily moved out because of global.go): ok, 97 tests;
  -race (CGO_ENABLED=1): ok. Builder wrapper run before the fence change: ok (incl. assert test).
- Mutations (each made ≥1 test fail): M1 toggle filter drops kb scope; M2 pagerank filter empty;
  M3 GetChunk dataset check removed; M4 toggle wait flag; M5 metadata delete wait; M6 metadata insert wait;
  M7 metadata prefix ragflow_docmeta_; M8 pushdown []string{}; M9 kb-wide delete condition removed;
  M10 doc_id list recheck off; M11 delete verification off; M12 metadata vector size 2; M13 foreign kb_id
  accepted; M14 match exprs accepted; M15 chunk delete wait (storage.go); M16 scroll kb scope (storage.go);
  M17 pagerank remove wait; M18 metadata delete adds kb_id; M19 nil fence permissive; M20 delete skips fence.
