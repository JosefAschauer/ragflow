# U14-F red pins on the unfixed tree (wp17 0e2a67c02 + uncommitted pin files), 2026-12-10

Runner: inputs/u3/wp17run.sh test. Pins: internal/engine/fork_qdrant_router_group_test.go, internal/service/document/fork_bounded_engine_test.go (both uncommitted until the fix lands).

```
--- FAIL: TestRouterForkDatasetServesChunkGroupFallback (0.01s)
    fork_qdrant_router_group_test.go:27: VisitChunkGroups(fork) = qdrant contract operation unsupported: search filter map[doc_id:[d1] kb_id:[kb-fork]] (fork datasets are retrieved through POST /api/v1/retrieval); want nil
FAIL
FAIL	ragflow/internal/engine	0.075s
FAIL
--- FAIL: TestDeleteDocumentFullOnTheBoundedEngine (0.02s)
    fork_bounded_engine_test.go:43: deleteDocumentFull = resolve knowledge compile types for document doc-1: qdrant contract operation unsupported: search filter map[doc_id:[doc-1] kb_id:[kb-1]] (fork datasets are retrieved through POST /api/v1/retrieval); want nil
--- FAIL: TestRemoveDocumentKeepFileOnTheBoundedEngine (0.02s)
    fork_bounded_engine_test.go:59: RemoveDocumentKeepFile = resolve knowledge compile types for document doc-1: qdrant contract operation unsupported: search filter map[doc_id:[doc-1] kb_id:[kb-1]] (fork datasets are retrieved through POST /api/v1/retrieval); want nil
FAIL
FAIL	ragflow/internal/service/document	0.069s
FAIL
```

## Second red run (wire-shaped fakes; adds P5, the re-parse clear), same unfixed tree

The first service fakes answered 404 to everything; they were replaced by fakes that answer Qdrant's exists/scroll/delete wire so the pins can pass once the fix lands.

```
--- FAIL: TestDeleteDocumentFullOnTheBoundedEngine (0.02s)
    fork_bounded_engine_test.go:75: deleteDocumentFull = resolve knowledge compile types for document doc-1: qdrant contract operation unsupported: search filter map[doc_id:[doc-1] kb_id:[kb-1]] (fork datasets are retrieved through POST /api/v1/retrieval); want nil
--- FAIL: TestRemoveDocumentKeepFileOnTheBoundedEngine (0.02s)
    fork_bounded_engine_test.go:91: RemoveDocumentKeepFile = resolve knowledge compile types for document doc-1: qdrant contract operation unsupported: search filter map[doc_id:[doc-1] kb_id:[kb-1]] (fork datasets are retrieved through POST /api/v1/retrieval); want nil
--- FAIL: TestClearParseResultsOnTheBoundedEngine (0.02s)
    fork_bounded_engine_test.go:114: clearDocumentParseResults = resolve generated products for document doc-1: qdrant contract operation unsupported: search filter map[doc_id:[doc-1] kb_id:[kb-1]] (fork datasets are retrieved through POST /api/v1/retrieval); want nil
FAIL
FAIL	ragflow/internal/service/document	0.095s
FAIL
--- FAIL: TestRouterForkDatasetServesChunkGroupFallback (0.01s)
    fork_qdrant_router_group_test.go:62: VisitChunkGroups(fork) = qdrant contract operation unsupported: search filter map[doc_id:[d1] kb_id:[kb-fork]] (fork datasets are retrieved through POST /api/v1/retrieval); want nil
FAIL
FAIL	ragflow/internal/engine	0.024s
FAIL
```
