# Review: A2 design (GetChunk missing collection -> no chunk), round 1, 2026-10-27

Reviewer: codex gpt-6.1-sol (profile: default), findings verified in-model against 4ec0a6fbd.
Raw Codex output: /tmp/ragflow-go-codex-review-a2-r1-e021.out

## Impact checked

- `codegraph callers GetChunk` (CLI): engine.DocEngine interface callers = the 9 the design lists. A literal sweep
  of `.GetChunk(` finds 12 production call sites; three are missing from the design's list:
  `internal/service/wikisearch/engine_service.go:161` (BackfillChunks), `internal/ingestion/task/knowledge_compiler_wiring.go:939`
  (loadPageCandidate), `internal/ingestion/knowledge_compile/writer.go:378` (loadWikiPageContent).
- `codegraph callers send --file internal/engine/qdrant/connector.go`: `Ping` (docengine.go:64) and `request` (connector.go:64).
  `request` returns `send`'s error unwrapped, so `errors.As(err, &*StatusError)` in GetChunk sees it directly.
- Literal grep: no non-test code parses the `qdrant ... HTTP %d` text; no unit test asserts it; no existing `StatusError`
  in package qdrant. `memory.isMessageDocumentNotFound` uses `errors.Is(ErrDocumentNotFound)`, not text.
- Wire fact: Codex ran one read-only POST to a nonexistent collection on lab qdrant-go 1.19.0: HTTP 404,
  body `{"status":{"error":"Not found: Collection `...` doesn't exist!"}}`. Repo evidence agrees
  (`docs/develop/audits/go_fork_settings_20261008/f_h_evidence/run1/03-during-run.json:476-481`, http 404 with that body).

## Caller outcomes (nil,nil instead of error), Qdrant reach

| Caller | Reach on Qdrant | Effect |
|---|---|---|
| chunk.Get chunk.go:603 | yes | "chunk not found" either way; no observable change |
| UpdateChunk chunk.go:1144 | yes | was "failed to get existing chunk: ...HTTP 404"; becomes "invalid chunk format" (:1149-1151); still no write |
| updateChunkWeight chat_session.go:960 | yes (qdrant has no AdjustChunkPagerank) | false either way; warning text changes |
| CheckEmbedding embedding.go:97 | via samples | CodeServerError either way ("was not found" :101-103) |
| sampleRandomChunksWithVectors embedding.go:252 | search rejected first (per Codex) | records miss, continues |
| GetMessageContent memory.go:1147 | no: `memory_*` fails chunkCollection (docengine.go:111-114) before any request | none |
| file_commit :677 / :728, loadWikiPageBody :358, writer.go:378, knowledge_compiler_wiring.go:939 | preceded by searches the Qdrant Search rejects (per Codex, docengine.go:354) | would turn an error into empty content; not reachable today |
| wikisearch BackfillChunks :161 | depends on ids | skip either way |

## Findings

1. Low, VERIFIED - a2_design.md "Impact checked": the caller list omits three GetChunk call sites
   (engine_service.go:161, knowledge_compiler_wiring.go:939, writer.go:378) and claims "each already handles nil,nil";
   UpdateChunk (chunk.go:1149-1151) reports nil as "invalid chunk format", and loadWikiPageBody / writer.go:378 /
   knowledge_compiler_wiring.go:939 turn nil into empty content where an error was propagated. Unreachable on Qdrant today,
   but the report must list them with reach evidence rather than "handled".
2. Medium, VERIFIED - shape table: no cell distinguishes the status-only rule from a body-matching classifier. A mutant
   that maps 404 only when the body says "Collection ... doesn't exist" passes G1-G5. Add G6: 404 with a non-Qdrant body
   (proxy/HTML) -> nil,nil (fork `_is_missing_collection` is status-only, qdrant_conn.py:1295-1296).
3. Low, VERIFIED - G5 setup: UpdateChunks probes `CollectionExists` first (docengine.go:572-577) and answers ErrIndexNotFound when absent, so an exists=false fixture passes G5 vacuously;
   the fixture must answer `GET .../exists` true and 404 only on the write, else G5 never reaches a StatusError.
4. Low, VERIFIED - test harness: `newWireEngine` (docengine_test.go:53-59) always answers 200 via `respond`, and answers 500
   + t.Errorf for an unrouted request. G1/G2/G5 need a status-aware route (or a raw `fixtureClient` handler); G2 must not
   rely on the unrouted-500 path, which fails the test by itself.
5. Low, VERIFIED - mutant "change Error() format" kills only if G2 compares the exact literal
   `qdrant POST /collections/<c>/points: HTTP 500: <body>`; state that in the design.
6. Low, VERIFIED - hard fact "Elasticsearch GetChunk answers nil,nil when nothing is found" is true for no hit, but Go ES
   errors on a missing index (chunk.go:2541-2543 `res.IsError()`); the parity anchor is the fork, not Go ES. Wording only.

## Verdict

SHIP WITH FIXES (design): add G6, fix G5 setup and the harness note, complete the caller list. The status-only,
GetChunk-local 404 mapping itself matches fork invariant 204 and breaks no existing caller.
