# RC-736 review r1 (codex gpt-6.2-sol), range 62275e8b0f..f50ced137c
Status: codex run in progress; lead-side reading of diff in parallel.

## Lead-side pre-read (while codex runs)
- imageDocumentID callers: GetDocumentImage (legacy, kbID=bucket) and GetDocumentImageForDocument (kbID=doc.KbID) only (codegraph callers).
- ChunkService.List production caller: handler ChunkHandler.ListChunks only (codegraph callers + grep).
- forkprofile.Scope off fork mode -> ForkNone -> upstream, so nil db never reaches the bounded image read.
- EnrichmentTaskType == common.TaskTypeArtifactEnrichment (forkrun/enrichment.go:30): moved query is byte-identical in predicate.
- Possible low note: ListDocumentChunks available=0 with string-valued available_int is excluded by the Qdrant range before availableAsProd re-checks (fork_reads.go:71-76,103) - to verify if in scope.

## Codex result (gpt-6.2-sol, default profile, EXIT=0, raw: /tmp/claude-1000/s/049916411307/scratchpad/codex_r1.out)
Codex verdict SHIP WITH CHANGES with 2 findings; after verification:
- C1 Medium "image handlers answer HTTP 200 for ErrDocumentImageNotFound" -> KILLED: handler/document.go:211,:226 not in the diff (pre-existing); prod document_api.py:2146 answers get_data_error_result (HTTP 200 + DataError) as well, so Go matches prod; design :246/:306 uses "404" for the ErrDocumentImageNotFound sentinel.
- C2 Low "compareScalars sorts int64 payload values lexicographically" -> KEPT Low VERIFIED, practically unreachable: normalizeNumbers returns int64 only for |i| > 2^53 (docengine.go:541); compareScalars (fork_reads.go:211-224) only compares float64 pairs numerically.
- My pre-read note on available_int string with available=0 -> KILLED: prod applies the same Qdrant range lt 1 before its Python re-check (qdrant_conn.py:602-606), so parity holds.
Lead verdict: SHIP (C2 optional).
Side effect: codex/Serena created untracked .serena/ in /home/jo/rf/ragflow_go-rc736.

## Follow-up checks (after advisor)
- Test tags: 4 *_integration_test.go carry //go:build integration; 6 untagged unit tests read no env/service (sqlite/httptest). Qdrant fixtures refuse anything but a private non-loopback IPv4 :6333 (e.g. diff qdrant/rc736_fork_reads_integration_test.go newRC736Env).
- Service ErrorCoder branch (chunk.go:1159): only *types.CodedRefusal implements Code() among errors reachable from router.ListDocumentChunks (ErrForkMixedRetrieval, ErrScope plain errors.New; other Code() implementers are chunk-service write errors and infinity pool) -> equivalent to the narrowed handler today.
- Window: ParsePagination + ValidatePagination in the handler, CoalesceInt (>0) in the service -> Offset>=0, Limit>0 always; bounded window error unreachable from the route.
- R11: TestRouterCoversTheBoundedMethodSet (fork_qdrant_router_test.go:445) compares every exported bounded method by signature + 3 fields + no embedding. NewDocEngine has one production caller (fork_qdrant_router.go:64), behind the router.
- C1: prod get_data_error_result (api_utils.py:123-135) jsonify -> HTTP 200; brief I4x says "404 on both URLs" literally -> wording note.
FINAL: SHIP.
