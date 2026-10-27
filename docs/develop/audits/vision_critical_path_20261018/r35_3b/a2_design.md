# 3b slice A2: GetChunk reads a missing collection as "no chunk" (design, 2026-10-27)

Row A2 of `revendor_r34_core_copies.md:257` (fork invariant 204).

## Hard facts (verified this session)

- Main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1` at `4ec0a6fbd`; fork bytes read at
  `9b5b74784` (r35 vendor target).
- Fork `rag/utils/qdrant_conn.py:1292-1335`: `get` retrieves by id; `_is_missing_collection` (status 404 on REST,
  `NOT_FOUND` on gRPC) answers `[]` inside the retried call, so a missing collection is not retried and reads as
  `None`. A missing point id is an empty result. Every other error is retried and raised.
- Go `internal/engine/qdrant/docengine.go:493-525` `GetChunk`: `client.request(POST <collection>/points)`; an empty
  record list answers `nil, nil`; any request error is returned. `Client.send` (`connector.go:108-110`) formats a
  non-2xx answer as `fmt.Errorf("qdrant %s %s: HTTP %d: %s", ...)`, an untyped error, so a missing collection
  (Qdrant answers 404) is an error, not "no chunk". The Go client has no retry, so "not retried" holds already.
- Go's other reads probe `CollectionExists` first (`DocumentChunksIndexed` :137-153, `DeleteChunks` :311-327,
  `Search`), an extra request per call. The Elasticsearch engine's `GetChunk` answers `nil, nil` when nothing is
  found (`internal/engine/elasticsearch/chunk.go:2490-2511`).

## Impact checked

- `codegraph callers GetChunk` through `engine.DocEngine`: `service/chunk.Get` (`chunk.go:574`), `UpdateChunk`
  (`chunk.go:1116`), `chat_session.updateChunkWeight` (:935), `dataset/embedding.go` `CheckEmbedding` (:40) and
  `sampleRandomChunksWithVectors` (:182), `memory.GetMessageContent` (:1136), `file_commit` `readPageContent` /
  `readCurrentPageContent` (:664, :693), `dataset_artifact_service.loadWikiPageBody` (:354). Each already handles
  `nil, nil` (the missing-point answer); the change moves the missing-collection case from their error branch to
  their not-found branch. To verify per caller in the implementation and list in the report.
- `Client.send` callers: every Qdrant request. The new typed error keeps the exact `Error()` text, so no caller
  that logs or wraps it changes. grep: no code matches the `HTTP %d` text.

## Design

- `connector.go`: non-2xx answers return `*StatusError{Method, Path string; Status int; Body []byte}` whose
  `Error()` is the current string byte for byte.
- `GetChunk`: `var se *StatusError; if errors.As(err, &se) && se.Status == http.StatusNotFound { return nil, nil }`.
  Only the by-id retrieve maps 404; no other method changes (the fork maps it only in `get`).
- No `CollectionExists` probe: one request, as the fork.

## Shape table

| # | answer to `POST /collections/<c>/points` | expected |
|---|---|---|
| G1 | 404 with Qdrant's "Collection … doesn't exist" body | `nil, nil`, one request |
| G2 | 500 | error, and `Error()` text unchanged |
| G3 | 200, `[]` | `nil, nil` (existing cell) |
| G4 | 200, point of another dataset | `nil, nil` (existing cell) |
| G5 | 404 on another method (e.g. `UpdateChunks` after `exists`) | still an error (the mapping is local) |

Mutants: drop the 404 branch (G1 fails); map every `StatusError` (G2 fails); change `Error()` format (G2 fails).

## Verification

`GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc2 bash docker/go-lab-test.sh -count=1 ./internal/engine/qdrant/...`
and the callers' packages, then the Go all-unit run. Register: none (the fork has invariant 204; this is a lab gap).

## Amendments after review r1 (`review_a2_design_r1.md`, SHIP WITH FIXES)

1. (F1) G6: a 404 with a non-Qdrant body (an HTML proxy page) → `nil, nil`; the rule is the status only, as the
   fork (`qdrant_conn.py:1295-1296`).
2. (F2) Caller list completed: 12 production call sites (`.GetChunk(` sweep), adding
   `wikisearch/engine_service.go:161`, `ingestion/task/knowledge_compiler_wiring.go:939`,
   `ingestion/knowledge_compile/writer.go:378`. On Qdrant the wiki/compiler readers and
   `sampleRandomChunksWithVectors` are stopped earlier by the refused `Search` (`docengine.go:354`);
   `GetMessageContent` by `chunkCollection`. `UpdateChunk`'s error changes from "failed to get existing chunk" to
   "invalid chunk format" (`chunk.go:1149-1151`) — still a refusal, nothing written; acceptable, and the
   implementation keeps it.
3. (F3) G5's fixture answers `exists` true and 404 only on the write.
4. (F4) The wire helper gets status-aware routes (a handler can return a status and a raw body); G2 does not rely
   on the unrouted-500 path.
5. (F5) G2 pins the literal `qdrant POST /collections/ragflow_t1/points: HTTP 500: <body>`.
6. (F6) Correction: the Go Elasticsearch `GetChunk` returns an error for a missing index
   (`elasticsearch/chunk.go:2541-2543`); the parity anchor is the fork, not Go ES.
