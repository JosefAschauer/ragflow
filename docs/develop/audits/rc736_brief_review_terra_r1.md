# RC-736 implementer brief + gate review, round 1 (2026-12-14)

Reviewer: codex gpt-6.1-terra, high effort (profile: default; Codex 0.177.4, read-only sandbox, exit 0, tree unchanged). Every finding below was re-checked against the code by the reviewing agent; Codex's verdict (BLOCK) is moderated to SHIP WITH CHANGES after verification (see T1-T6 notes).

Scope: docs/develop/audits/rc736_implementer_brief.md, docs/develop/audits/scripted_steps_20261212/rc736_gate.sh at 18ea383f4a; design U2 step 4 fold (62275e8b0f). Design semantics otherwise not re-reviewed.

## Impact checked (codegraph CLI `callers`, main checkout index)

| Symbol | Callers found | Brief claim |
|---|---|---|
| forkQdrantRouter | newForkQdrantRouter (fork_qdrant_router.go:53), newQdrantEngine (:61), compileStoreView (compile_store.go:30), TestRouterCoversTheBoundedMethodSet (fork_qdrant_router_test.go:446) | holds; the R11 test constrains the change (T8) |
| DocEngine.Search | interface: 79 callers (Codex; codegraph output capped at 20); bounded impl reached via router Search | brief names the relevant sites only; no exhaustive claim |
| ChunkService.List | handler/chunk.go:222 (only production caller); unit tests in chunk_test.go, chunk_permissions_test.go | holds |
| ChunkHandler.ListChunks | route router.go:446; handler tests chunk_test.go:188/255/282/308, chunk_sdk_contract_test.go:60 | holds; no existing test pins HTTP 500 on a List error |
| imageDocumentID | GetDocumentImage document_artifact.go:53 (direct, bucket as dataset, docID "") and GetDocumentImageForDocument :87 | holds; brief omits the direct call at :53 (nit, T11) |
| GetDocumentImageForDocument | handler/document.go:225 (route router.go:251); GetDocumentImage :64 | holds |
| GetKnowledgeGraph | route router.go:380 | holds |
| datasetVisionGeneration | EnginePurger.PurgeDocument purge.go:93 only | holds: ALLOW purge.go suffices |
| documentVisionGenerations | purgeDocumentAt purge.go:166 only | holds; purge_generations_test.go calls neither directly (goes through Purge), so no wrapper is needed |

## Findings

T1 - must-fix - VERIFIED
REASON: L10 asserts that a stored string "0" is INCLUDED under AvailableInt=0. The design filter (0 -> `must range lt 1`) and prod (`qdrant_conn.py:602-606` builds the same range in `_iter_scroll_points`, then `_match_field_condition` :475-485) exclude it, because a Qdrant range never matches a string; the row is gone before the float re-check. A design-conforming implementation cannot pass L10; an implementer forced to pass it would drop the Qdrant range for 0 and diverge from prod.
EVIDENCE: brief :127; design :125, :135-137; vision_sidecar/vendor/rag/utils/qdrant_conn.py:602-606, :475-485, :853 -> _iter_scroll_points uses _build_filter.
SCOPE: brief (L10: "0" is excluded under both =1 and =0; the =1 case is the one that kills both L10 mutants).

T2 - should-fix - VERIFIED
REASON: the brief says to reuse newRouterFixture for the eu cells, but its fake Qdrant answers 404 to every request (CollectionExists=false). X2 (500 on scroll after an existing collection), I8e (500 on the collection GET) and I9 (legacy collection exists and is scrolled once) cannot be written on it; with the fixture as is, `eu-u2-legacy-no-dedupe` survives I9 (nothing is ever scrolled). routerDB also migrates only ForkDatasetProfile and Knowledgebase (no Document/Task), which the router's generation resolution reads for I5/I7/I9. Fixable inside rc736_*_test.go (a configurable httptest server, extra AutoMigrate), so no wrong implementation passes, but the brief points the implementer at a dead end.
EVIDENCE: internal/engine/fork_qdrant_router_test.go:101-140 (always 404), :143-165 (routerDB migrates two tables).
SCOPE: brief (fixture note: own configurable fake server for X2/I8e/I9; migrate document and task for I5/I7/I9).

T3 - should-fix - VERIFIED
REASON: `common.CodedError` has a struct field `Code`, so it cannot have the method `Code()` and does not satisfy `service.ErrorCoder`. A keyword refusal returned as `*common.CodedError` goes through respondCodedError to CodeServerError. L11 catches it, but the brief's "common.CodedError exists" steers the implementer to the type that fails.
EVIDENCE: internal/common/error_code.go:118-123; internal/service/chunk_types.go:129-132; internal/handler/common.go:60-65.
SCOPE: brief (name it: the refusal needs a type with a `Code() common.ErrorCode` method, as chunk.go's own addChunkError/updateChunkError (chunk.go:2393, :2405) do; the bounded engine cannot import service/chunk, so the type goes in internal/engine/types or chunk.go wraps the engine's refusal; all inside ALLOW).

T4 - should-fix - VERIFIED
REASON: respondCodedError answers every error, coded or not, with HTTP 200 (common.RespondError -> Respond(http.StatusOK)). Switching ListChunks to it moves every non-permission List error (scroll error, profile error, `search failed`) from HTTP 500 to HTTP 200 + CodeServerError. The design's U1 failure state says "List answers it as today"; the brief only asks to check the coded status. Either keep the 500 branch for non-coded errors or state the change as intended.
EVIDENCE: internal/common/response.go:56-58; internal/handler/common.go:56-66; internal/handler/chunk.go:223-228; design :162-163.
SCOPE: brief (and the commit body); design wording if the 200 is intended.

T5 - should-fix - VERIFIED
REASON: `qu-u1-unstable` (sort.Slice) survives a small hand-built L5 fixture: Go's pdqsort uses insertion sort (stable) for slices of length <= 12. L5 needs more than 12 rows with ties that the unstable path reorders, checked against the mutant.
EVIDENCE: brief :122, :209; toolchain go1.27.4 src/sort/zsortfunc.go:62 `const maxInsertion = 12`, :72 `if length <= maxInsertion` -> insertionSort.
SCOPE: brief (L5 assert).

T6 - should-fix - VERIFIED
REASON: L6 only tests offset >= total; `qi-u1-window-off` is defined as "any off-by-one the pin catches" (circular). An unclamped end with a valid offset and a limit past the end is not exercised, and an early `offset >= len` return hides it.
EVIDENCE: brief :123, :206.
SCOPE: brief (L6: add a partial last page; name the mutant concretely, e.g. `end := offset+limit` unclamped).

T7 - nit - VERIFIED
REASON: (downgraded: the cell's "404 on both URLs" already forces the right construction on a clean HEAD, since the alternate one serves B's own image on the legacy URL.) `di-u2-no-bucket-check` is killed by I4x only for one construction: the image id's bucket is dataset A and the legacy-collection point names a document of dataset B, and the doc URL is B's document. If I4x is built as "B's image requested through A's document", the doc route 404s through the doc_id match whether or not the bucket check exists, and the legacy route serves B's own image. The mutant then survives (the gate STOPs, at the cost of a cycle).
EVIDENCE: document_artifact.go:45-64 (legacy route passes the bucket as dataset, then delegates to the owner doc), :87; design :218-227.
SCOPE: brief (name the I4x construction to save a cycle).

T8 - should-fix - VERIFIED
REASON: TestRouterCoversTheBoundedMethodSet (eu package, in a file outside ALLOW, so routerWithheld cannot be edited) requires every exported qdrant.DocEngine method to be on the router with an identical signature, and the router to keep exactly 3 fields. So the three bounded methods must have exactly the forkReader signatures (including Generations in the request type and the served bool), and no other exported helper may be added to DocEngine; nor may the router gain a field. Not stated in the brief; a plausible implementation (bounded method without `served`, an exported helper, a resolver field) STOPs on a test it may not edit.
EVIDENCE: internal/engine/fork_qdrant_router_test.go:436-467.
SCOPE: brief (hard fact).

T9 - should-fix - VERIFIED
REASON: steps 3 and 6 run the gate with future-unit cells absent, so `unit eu`, `it qi`, `it ei`, `it hi` (step 3) and `it qi`/`it ei` (step 6) necessarily print STOP (missing=...), never `ok`; the gate has no per-unit cell filter. The report asks for "the gate's ok lines of steps 3, 6 and 9, verbatim", which cannot exist for 3 and 6, and the implementer must hand-judge every STOP, which is the reasoning the scripted-steps flow is meant to remove.
EVIDENCE: rc736_gate.sh:55-66, :109, :115; brief :169, :172, :240.
SCOPE: gate (e.g. an env CELL_UNIT=u1|u2 that filters CELLS by unit) or brief (report the STOP lines with missing= limited to later units).

T10 - nit - VERIFIED
REASON: mutants: the clean check uses `--untracked-files=no`, then `git clean -fq -- internal` after each mutant deletes any untracked, non-ignored file under internal/ (e.g. a pin file not yet `git add`ed), after the control has passed with it. Step 4's "clean after commit" guard mitigates; same as x8_gate.sh:179/203.
EVIDENCE: rc736_gate.sh:208, :232.
SCOPE: gate (refuse to start when `git status --porcelain -- internal` lists `??`).

T11 - nit - VERIFIED
REASON: small hard-fact drifts: ErrorCoder is in internal/service/chunk_types.go:129 (not the chunk package); GetDocumentImage also calls imageDocumentID directly at :53 before delegating at :64; the design cites `:88` for the imageDocumentID call, the code has :87; EnrichmentTaskType is already `common.TaskTypeArtifactEnrichment` (forkrun/enrichment.go:30), so dao can use the existing common constant: no parameter and no new constant needed; eu/ei/di/hi router cells need `forkmodetest.On(t)` (forkprofile.Scope answers ForkNone off fork mode); ei/di/hi MySQL comes from `internal/dao/mysqltest.Open` (shared runner DB, utf8mb4_unicode_ci, docker/go-lab-mysql-it.sh:54).
EVIDENCE: as cited.
SCOPE: brief.

T12 - nit - VERIFIED
REASON: design clauses with no cell and no mutant: the router's refusal of an empty dataset id (design :95-96), the U1 validation (text collection, DocID, Limit>0), U2 step 3's exact img_id equality re-check, and G2h (bad first graph row -> empty object; cell exists, no mutant).
EVIDENCE: design :92-96, :120-121, :217; gate MUT_CELLS.
SCOPE: brief/gate (add mutants or record as accepted gaps).

T13 - (no finding) - VERIFIED: the U2 fork-only narrowing holds (Q5)
No fork write path produces an img_id/display_img_id whose bucket is not the dataset, checked at the Go apply choke points rather than per writer:
- Text canonical results: the only production `Expected` is `FreshDocument: true` (internal/ingestion/forkrun/runner.go:612; the only non-test construction). Then every object bucket must equal Scope.KBID (internal/visioncanonical/validate.go:57-59, :77-79, :341-343), ReadSnapshot is empty, and each chunk's img_id/display_img_id must be one of those refs (`checkImages` :470-486, applied at :388-390). This covers the copy paths Codex flagged (task_executor.py:1742, :2054): a copied id from another bucket fails validation.
- Vision units: img_id must equal `<attempt KBID>-<unit>` of an object this attempt put (forkindex/visiongateway.go:420-430), and object puts are refused unless bucket == attempt KBID (:510-512).
- Enrichment groups: display_img_id must equal `<KBID>-<gid>.display.v3` of this attempt's put (forkindex/enrichment.go:268-277).
- Manual chunk writes: AddChunk builds `<req.DatasetID>-…` after binding the document to the dataset (chunk.go:2157-2161), UpdateChunk checks doc.KbID == req.DatasetID (:1512); fork datasets are refused in PrecheckAddChunk/PrecheckUpdateChunk/UpdateChunk (refuseForkChunkWrite :1983, :2077, :1520).
- Custom pipelines (the imagetemps writers parser.py:1479, pdf_chunk_metadata.py:328 per the writers audit, not re-read): refused for fork parses at runner.go:311 -> admit.go:147 (doc.PipelineID non-empty -> ErrNotAdmitted).
- Both routes end in imageDocumentID(ctx, doc.KbID, imageID, doc.ID) (document_artifact.go:87); the legacy route's first call (:53) passes the 32-hex bucket as the dataset, so its bucket check is trivially true and the real check happens on the delegated doc-route call.
Optional: name the validate.go/visiongateway checks in the design's "Why only fork datasets" as the apply-side guarantee (stronger than the writer census).

T14 - should-fix - VERIFIED
REASON: Q2 gap. The design row "U1-U3 profile or scroll error -> an error, never served=false and never an empty answer" has a scroll-error cell only for the list (X2). X1b/X1c are profile (db) errors; I8e covers a CollectionExists error, not a scroll error. An image read that maps a /points/scroll 500 to `""` (a 404 to the user) or a graph read that maps it to an empty answer passes every listed cell and every listed mutant.
EVIDENCE: design :300; brief :132-133, :145; gate CELLS[eu]/MUT_CELLS (no scroll-error mutant for u2/u3).
SCOPE: brief + gate (cells X2i/X2g in eu with mutants eu-u2-scroll-error-as-miss, eu-u3-scroll-error-as-empty).

T15 - should-fix - VERIFIED (by reasoning over the cell text)
REASON: `qi-u3-no-kwd-filter` survives G1 as specified ("seeded graph row / none"): if the dataset holds only the graph row, dropping the knowledge_graph_kwd must still returns it, and an empty "none" dataset stays empty. G1 must seed plain chunk rows that come before the graph row in scroll order, and the "none" case must hold plain rows only.
EVIDENCE: brief :151, :224; gate MUT_CELLS [qi-u3-no-kwd-filter]="G1".
SCOPE: brief (G1 assert).

## Verified clean (gate)

- ALLOW globs cover every file the design names: the moved generation functions' only caller is purge.go (codegraph), the dao file glob, handler/chunk.go and dataset.go, the engine/types and qdrant fork_* globs, and rc736_* test globs in every package keyed in PKGDIR (integration files included).
- CELLS keys match the brief's cell table one to one (eu 11, qu 3, cu 1, du 2, au 4, qi 13, ei 3, di 3, hi 4); every MUT_CELLS id has the form <key>-<unit>-<name>, with a key in PKGDIR, and names only cells of its own key.
- The `mutants u1|u2|u3` filter (`[ -z "$unit" ] || [[ … ]] && sel+=`) selects by unit correctly. `-run` is forwarded through wp17run/go-lab-mysql-it. The FAIL/PASS parsing anchors top-level test lines, and I5/I5u do not collide (the `_` terminator).
- mysql-it creates its shared database utf8mb4_unicode_ci (docker/go-lab-mysql-it.sh:54), and mysqltest.Open uses it when FORKQUERY_TEST_MYSQL_DB is set.
- Mutants walked by the reviewing agent: all U1 eu/cu/hi ones, hi-u1/u3-handler-bypass (killed: the bounded Search refuses OrderBy and a filter without doc_id, docengine.go:391-406, 360-382), every U2 eu/du/di/au one, and qi-u3-*. Codex left Q3 incomplete; T5, T6, T7, T14 and T15 are the survivors and gaps found.

## Verdict

SHIP WITH CHANGES. T1 must be fixed before the implementer starts: a correct implementation cannot pass L10. T14 and T15 close holes that let a wrong implementation pass. T2-T6, T8 and T9 are brief or gate corrections that save STOP cycles. T7, T10-T12 are nits. The Q5 narrowing (T13) is verified. Codex's BLOCK rested on T1 plus an unverified T6-style proof gap, which T13 closes.
