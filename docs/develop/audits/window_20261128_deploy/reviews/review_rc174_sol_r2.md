# RC-174/175 review round 2 (sol, re-run r2b) — in progress
- scope fa1b4272f..dec63a8f5 (242-line patch at scratchpad/rc174-sol-r2b.patch)
- prior r2 codex output (codex-rc174-sol-r2.out) completed; re-run to codex-rc174-sol-r2b.out
## Own pre-check (verified)
- F1 closed: service/search.go:568-582 per-id OperationUse before RefuseMixed; handler search.go:297-299 respondPermissionErrorIf(hide=true) -> NormalizeHidden (permission/response/errors.go:63-66): Forbidden/MembershipNotFound/NotFound -> one CodeNotFound "Resource not found".
- Residual: loadDatasets (permission/database_source.go:1043-1044) returns ErrInvalidPermission "tenant %q has no active owner" for an active dataset whose tenant has no active owner; not IsPermissionError -> handler default branch (search.go:310-311) returns raw text with CodeDataError. Chat wraps with permissionresponse.Normalize (chat.go:1202-1204) -> "Permission check failed". New with this diff on search PUT. Low (needs a broken tenant state).
- F2 closed: dify_retrieval_handler.go:408 and :436.
- Q2: settings form (search-setting.tsx:79-93) flags stale ids via use-stale-dataset-validation.ts:47-61; list rename (next-searches/hooks.ts:366-378) resubmits GET detail config incl kb_ids unfiltered (BuildSearchConfigResponse search.go:502 copies). Rename of an app holding a deleted/inaccessible id -> "Resource not found". In fa1b4272f a fork app holding a deleted fork id was already refused on rename (profile deleted at crud.go:714 -> classified as plain -> mixed). Ask path refuses such apps already (search.go:321-328); chat refuses submitted unknown ids (chat.go:1201-1205). UpdateSearchRequest.search_config binding:"required" accepts {} -> web fix: rename sends without kb_ids.
- kb_ids null now stored [] (was null); readers treat both as empty (search.go:313-316).
## Tightened (after advisor)
- CORRECTION: at fa1b4272f an app holding only an unknown/deleted id (or only upstream + deleted) was saved (round-1 table row "unknown id" saved); only fork+unknown was refused (mixed). So the rename refusal for upstream/single-stale apps is a REGRESSION of this diff.
- Recoverable: useStaleDatasetIds (web/src/hooks/use-knowledge-request.ts:1094-1118) flags every persisted id not returned by the by-ids lookup or with 0 chunks (deleted AND inaccessible); the form blocks submit with chat.datasetUnavailable, and KnowledgeBaseFormField shows the raw id as a badge (components/knowledge-base-item.tsx:68) so the user can remove it and save. -> non-blocking UX regression.
- Fix candidate verified: binding:"required" on map only rejects nil; test "kb_ids not submitted" posts {"summary": true}; NormalizeSimilarityWeights returns nil when no weights present (similarity_weight.go:48-64). Rename sending search_config without kb_ids keeps stored ids.
- Access loop not gated on fork mode: with fork mode off, a submitted unknown id is now refused too (behaviour change, consistent with chat validateRESTDatasetIDs which is also ungated).
- CodeGraph: SearchHandler.UpdateSearch <- router PUT /:search_id (router.go:460) only (+tests); retrievalFork <- Retrieval (dify_retrieval_handler.go:277); RefuseMixed <- chat.go:448, chat.go:1219, search.go UpdateSearch.
## Codex r2b (gpt-6.2-sol, default profile) exit 0, 95k tokens, tree unchanged — codex-rc174-sol-r2b.out
- C1 Medium (I rate Low): raw ErrInvalidPermission (no active owner: database_source.go:1043-1044; multiple owners: model_resources.go:100-101) on search PUT -> CodeDataError with tenant id (handler search.go:310-311). VERIFIED.
- C2 Medium: list rename (next-searches/hooks.ts:366-378, used by next-searches/index.tsx and home/search-list.tsx:28) refused after dataset deletion; regression vs fa1b4272f. Fix: rename sends search_config {}. VERIFIED.
- F1/F2 closed otherwise; no general exemption needed.
## Verdict: SHIP WITH FIXES (C1 normalize in service loop like chat.go:1202; C2 web rename omits kb_ids)
