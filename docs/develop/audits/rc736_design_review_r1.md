Reviewer: codex gpt-6.2-sol (profile: default; binary 0.177.4), every finding re-verified in-model against the code. Two findings (F10, F11) were added in-model.
Scope: docs/develop/audits/rc736_design.md @ 2704a99367 (design only, no code). Tree untouched (git status unchanged; .serena/project.yml md5 unchanged).

## Impact checked
| Symbol | Tool | Callers / readers |
|---|---|---|
| ChunkService.List (internal/service/chunk/chunk.go:1021) | codegraph callers/impact (Codex + in-model) | ChunkHandler.ListChunks handler/chunk.go:222; service tests only |
| imageDocumentID (document_artifact.go:151) | codegraph callers | GetDocumentImage :53, GetDocumentImageForDocument :87 |
| GetKnowledgeGraph (handler/dataset.go:902) | codegraph callers | router.go:380 only |
| forkQdrantRouter | codegraph impact | newForkQdrantRouter, newQdrantEngine, compileStoreView |
| qdrant.DocEngine.Search (docengine.go:391) | codegraph callers | forkQdrantRouter.Search (:257, via surfaceOfScope) + DocEngine interface refs/tests |
| scrollChunks (docengine.go:462) | codegraph callers | DocEngine.Search :436, ScrollAvailableIDs :513 |
| surfaceOfDataset (fork_qdrant_router.go:107) | codegraph callers | surfaceOf :104, forkOnly :143, RefuseDatasetFeature :422. Search does NOT use it (it uses surfaceOfScope/Classify). |

Q1 backstop: confirmed unchanged. The typed reads take no SearchRequest, so no retrieval site reaches them by request shape. Prod sort comparator, the exclusion set (compile_kwd, artifact_group_kind, mom_kwd = MOTHER_KIND_FIELD), navigation rows not excluded, and available_int range semantics all match prod (qdrant_conn.py:526-545, 588-597; chunk_api.py:826).

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | High | rc736_design.md:159-167; forkrun/purge.go:123 (def), :91-97 | The doc-route generations come from `documentVisionGenerations` and the current generation from `datasetVisionGeneration`. Both are unexported and live in `forkrun`, which imports `engine` and `engine/qdrant` (purge.go:12-13). Neither engine package can call them without an import cycle. `DocumentImageOwner` has no generation field. | Move the Task generation query into `dao` (current generation: `dao.ForkProfileDAO.GetWithVisionGeneration`, fork_profile.go:139). Have the router resolve the generations and pass them in, so `qdrant.DocEngine` stays DB-free. Add a pin for a failed generation read (an error, not a 404). | CONFIRMED |
| F2 | Medium | rc736_design.md:90-91, 166-167; qdrant/storage.go:65-80 | The design says the bounded methods reuse `scrollChunks`/Scope. `ScrollPoints` always adds `kb_id` from Scope, and legacy tenant-wide vision points may lack `kb_id` (vision_lifecycle.go:30-33). The legacy-collection lookup therefore needs `scrollMatching`, as `VisionDocumentImageIDs` uses. Because that read is not scoped by kb_id, the legacy route can name an owner in another dataset of the same tenant. The doc route then re-proves ownership against that doc, and the image is read from the bucket in the image id. | Name the legacy read (`scrollMatching`). On the legacy route, require the owner doc's `kb_id` to equal the image-id bucket. Pin a kb-less legacy hit and a same-tenant other-dataset row. | CONFIRMED (path); PLAUSIBLE (cross-dataset data) |
| F3 | Medium | rc736_design.md:118, 143-146; docengine.go:432-435; chunk_api.py:838 | U1 has no state for a missing text collection. `Search` answers empty today, and prod answers total 0 through `index_exist`. A raw scroll on a missing collection errors, so the chunk page shows a 500 for a fork document with no text collection yet. | Check `CollectionExists`, answer `served=true` with an empty result and total 0, and add a pin. | CONFIRMED |
| F4 | Medium | rc736_design.md:184-185, 249; handler/dataset.go:1537-1577 | The claim is wrong: the handler does trim. `sortKnowledgeGraph` keeps the top 256 nodes by pagerank and the top 128 edges by weight, and drops self-loops and edges to unknown nodes. The register candidate is invalid as worded. The residual differences: lab `sort.Slice` is unstable where Python's sort is stable, and the lab filters edges even when the graph has no `nodes`, while prod leaves those edges unfiltered. | Drop or reword the register candidate to the residual differences. | CONFIRMED |
| F5 | Medium | rc736_design.md:159-165 | The legacy route scans only the current generation, while the doc route scans every generation the document has. A vision-only image from a prior generation is served on `/documents/<doc>/images/..` but answers 404 on the legacy URL. Prod serves both (it has no proof). | Settle the legacy generation policy, for example the generations of the owner candidate or all live generations, and pin a prior-generation image on both URLs. | CONFIRMED (design) |
| F6 | Low | rc736_design.md:86-88; fork_qdrant_router.go:257-271, dao/fork_profile.go:565-590 | The named reads route with `surfaceOfDataset` (`forkprofile.Of` → `dao.Get`), but `Search` routes with `surfaceOfScope` (Classify, an exact-spelling guard). For a dataset id spelled with a different case under a case-insensitive collation, the named read and `Search` can pick different surfaces, so "exactly as today" does not hold for that input. The legacy image route takes the id from the image-id bucket, and `hex.DecodeString` accepts upper case. | Route the named reads with `surfaceOfScope(ctx, []string{id})`, or pin the mis-cased id. | PLAUSIBLE |
| F7 | Low | rc736_design.md:116; qdrant_conn.py:475-485, 1772-1776 | Prod re-checks `available_int` after the scroll (`float(value)`: "0" → unavailable; nonnumeric → excluded). A Qdrant `range` filter does not match a string payload, so a row with `available_int:"0"` passes `available=true` in Go but not in prod. This bites only if a writer stores strings; that was not measured. | Re-check the payload in Go after the scroll, as prod does, or record that the payload is always numeric. Pin a string value. | PLAUSIBLE |
| F8 | Low | rc736_design.md:51-53, 248; handler/chunk.go:208-210; chunk_api.py:838-848 | The `?id=` register candidate covers only a miss. On a hit, prod's direct branch also ignores page, `available`, keywords and the window: `?id=<x>&page=2` returns the chunk in prod but an empty page in Go. | Widen the register-candidate text. It applies to every dataset kind, so it stays out of scope. | CONFIRMED |
| F9 | Low | rc736_design.md:28 | "The total is exact" holds for the plain list only. On the keyword path, prod's total is the size of the sparse candidate window (qdrant_conn.py:1745, 1799, relation "gte"). | Qualify the statement for U4's golden. | CONFIRMED |
| F10 | Low | rc736_design.md:63-81, 90 | The request types are declared in `internal/engine/fork_reads.go`, but the bounded methods are on `qdrant.DocEngine`, and the non-test `engine/qdrant` code cannot import `engine` (engine imports qdrant). | Put the request types in `engine/types` or `engine/qdrant`, or have the router translate them. | CONFIRMED |
| F11 | Medium | rc736_design.md:205-227 | Pin cells are missing for input shapes the code paths handle: (a) a missing text collection (F3); (b) an empty list vs a missing key, since `(0,())` sorts first and `(1,None)` last; (c) the declared number-vs-list ordering; (d) a profile or scroll error surfaces as an error and never as `served=false` or an empty result (U1–U3); (e) U3 with two graph rows, the first holding bad JSON (prod `continue`s inside `[:1]` and answers empty); (f) the U2 legacy-route cases in F2 and F5; (g) a failed generation read (F1). | Add one pin per cell. | CONFIRMED |

Answers to the brief's questions:
- Q1: The sort, available_int, exclusion set and navigation claims match prod. The trimming claim (F4) is wrong.
- Q2: No retrieval reach and no weakening of Q1.
- Q3: The upstream fallback is unchanged in behaviour, with one extra profile read and the F6 casing edge. Missing failure states: F3, and the generation-read error in F1.
- Q4: Not feasible as written (F1). It is feasible with a `dao`-level query resolved in the router, which already imports `dao` and holds the DB.
- Q5: See F11.

## Verified clean
- The Q1 backstop (docengine.go:395-415) is unchanged.
- `ChunkService.List` has a single caller, and the invalid-prefix short-circuit comes first.
- `respondCodedError` exists (handler/common.go:56; already used in handler/chunk.go:600 and :764).
- `scrollChunks` follows the cursor to the end or errors.
- Prod's graph read is the first row in scroll order with no sort, so `limit 1` matches.
- `List` already strips `page_num_int` only, so the design's key strip is needed for `chunk_order_int`, `top_int` and `create_timestamp_flt`.

## Tests touched
None (design review).

## Verdict
SHIP WITH CHANGES. The architecture holds. U2 needs its generation source and legacy lookup re-specified (F1, F2, F5) before code. U1 needs the missing-collection state (F3). The U3 register candidate needs correcting (F4). Codex's own verdict was REWORK, driven by U2 alone; that is a scoped revision of one unit, not a redesign.
