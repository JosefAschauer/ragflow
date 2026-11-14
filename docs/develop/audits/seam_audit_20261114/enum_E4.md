# Seam audit enumeration, unit E4 (2026-11-14)

Scope: the 22 non-conflicting files of `internal/service/` in `batch_E4.txt`. Method: `git diff -U2 db1cd5929 HEAD -- <file>`
for lab hunks, `git diff db1cd5929 origin/main -- <file>` (f9a53a377) for upstream's change since, `codegraph callers` for
symbols a class-A move touches. "Lines" = added + removed. HEAD line numbers (approximate where a hunk interleaves).
Format and classes per `design.md`. None of these files conflicts in the trial merge. "Merge risk" states what upstream changed.

## 1. agent.go (lab +58/-20 = 78; upstream +6/-16, comment-only)

Upstream edits: three doc comments about DAO-error sanitization (lines 347, 1128, 1890). No code. Lab hunks are at 24-52 and
3085-3180: no overlap.

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 26-27, 52 | B | imports `math`, `math/big`, `pyvalue` (drops a blank line) | L34 | n | - |
| 2 | 3085-3139 | B | `renderUserHistoryValue` + new `userInputPyValue`: the user input in `sys.history` printed as CPython `json.dumps`/`str()` (sorted keys, int vs float) instead of Go's encoder; applies to every agent run, fork or not | L34 | n | - |
| 3 | 3166-3178 | B | `pythonHistoryRepr`: `pyvalue.StrRepr` / `FloatRepr` replace the hand-written escape replacer; new `float64` case | L34 | n | - |

Totals: B 3 rows / 78. Finding: L34 is a "lab fix of upstream Go" toward CPython parity, not a fork-feature; there is no register
entry for it (grep `pyvalue` in `production_bug_register.md`: none). It changes agent history text for all datasets/agents.

## 2. ask_service.go (lab +10/-1 = 11; upstream: none)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 21, 24, 26 | D | imports `errors`, `dao`, `forkretrieval` | L30 (l.3054: "ErrForkRetrieval, ErrForkMixedRetrieval and every *forkretrieval.Error verbatim") | n | - |
| 2 | 199-205 | D | `run`: a fork retrieval refusal/failure message replaces the generic "retrieval failed" frame (3 error types tested) | L42 (l.3054) | n | optional: one `forkretrieval.IsRefusal(err)` predicate in a fork-owned file would shrink the line to one call; the same 3-way test recurs at the dify and chat-route sites (see bot_completion/chat rows) |

Totals: D 2 rows / 11.

## 3. bot_completion.go (lab +19/-0 = 19; upstream +6/-10, comment/log edits)

Upstream edits: `WriteChatbotFrame` doc comment and a new `common.Error` line (~90), `WriteChatbotRunEvent` (+2 at ~219, passes a
string error payload through as the frame message), comment at ~383. Lab hunks at 318-334 and 448-451. No overlap; the new
upstream string-message branch is in a different function.

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 318-333 | D (not minimal) | `ChatbotCompletion`: refuse a dialog over fork-profile datasets by name before the session row and question are written: `dialogKBIDs`, nil-guard error, `pipeline.forkGuard`, coded-error unwrap (16 lines). `forkGuard` does a KB-profile read on every call, fork or not | L30 l.1973-1980, L37 | n | collapse into one fork-owned helper in `chat_fork.go` (`s.refuseForkDialog(ctx, dialog) (code int, err error)`), call site = 3 lines. Codegraph: `dialogKBIDs` callers `forkRoute`, `handleIncomingMessage`, `ChatbotCompletion`; all three would use the helper |
| 2 | 448-451 | D | `AsyncChat` error: a `*CodedError` keeps its code instead of 500 (so the guard's code 102 survives) | L30 l.1973-1980 | n | fold into the same helper (`codeForErr(err)`) |

Totals: D 2 rows / 19.

## 4. chat_channel.go (lab +18/-1 = 19; upstream: none)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 41-44, 53 | D | `ChatChannelService.forkGuard` field + constructor `dao.NewForkGuard(dao.ErrForkChat)` (gofmt realigns two neighbours) | L30 l.1978 | n | - |
| 2 | 357-366 | D (not minimal) | `handleIncomingMessage`: guard before the channel session exists; refusal logged, apology reply returned (10 lines) | L30 l.1978 ("the user gets the channel's apology reply") | n | same helper as bot_completion row 1; only the reply mapping stays here |
| 3 | 402 | D | extra `nil` argument at the `ChatCompletions` call (the `forkBody`: channels pass nil, never served) | L37 l.2587 ("channels pass nil") | n; upstream adds a `ChatCompletions` caller -> build break (signature) | - |

Totals: D 3 rows / 19.

## 5. chat_pipeline.go (lab +28/-0 = 28; upstream: none)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 23, 64-67, 77 | D | import `errors`; `forkGuard` field; constructor wires `dao.NewForkGuard(dao.ErrForkChat)` | L30 l.1980 (OpenAI route "relies on it alone") | n | - |
| 2 | 82-83 | D | `SetForkGuard` test setter (public surface for tests) | L30 | n | make it a test-file helper (same package) instead of a public method |
| 3 | 279-294 | D (not minimal) | `AsyncChat`: when the chat has datasets, build `kbIDs` from `chat.KBIDs` and call the guard, return its error (16 lines). One KB-profile read per chat turn on every dataset | L30 l.1980, L37 | n | the kbIDs extraction duplicates `dialogKBIDs` (`chat_fork.go:52`): reuse it in the same helper |

Totals: D 3 rows / 28.

## 6. chat.go (lab +235/-73 = 308; upstream +4/-7, error-wrapping)

Upstream edits: `updateChatREST` error returns (~1036-1043: `%w` wrapping, drops the patch/"chat not found" split),
`DeleteChat` (~1311), `BulkDeleteChats` failure message (~1382). The lab edits `updateChatREST` at 939-1019 and the
BulkDeleteChats id check (1507-1550): upstream's three one-line edits do not overlap but sit inside the same functions; after the
merge `BulkDeleteChats` keeps the lab's duplicate handling and takes upstream's `%v` message (compatible).

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 32 | A | import `strconv` (used only by `tenantModelIDRef`) | ledger D24 slice B (l.265) | n | moves with row 5 |
| 2 | 278-287 | D | `Create`: validate `llm_setting` is an object, then `normalizeVisionModelPairs` | ledger D24 slice B | n | - |
| 3 | 470-499, 1229 | B | `llmSettingModelType`: `llm_setting.model_type` read in both vocabularies ("vision" catalog token and "image2text"), string or list; replaces two hand-rolled switches in `resolveCreateLLMID` and `resolveRESTLLMID`; resolves the chat model for every chat, fork or not | ledger l.754 (`2395e43bb`); no L section | n | - |
| 4 | 941-957, 1003-1017 (removes old 1033-1040) | A | `updateChatREST`: `submittedLLMSetting`, PUT null removal (`withoutNullValues`), PUT merge (`mergePutLLMSetting`), then `normalizeVisionModelPairs` on the merged map, then store. PUT now merges over the stored map where upstream replaces it | L37 RC-37 (prompt l.2680); register RC-37 | n: upstream's one-line error edits at base 1036-1043 sit ~35 base lines below the lab's removed block (994-1003); trial merge clean | the merge is a behaviour change of upstream PUT, not a fork-only path. Sketch: keep `updateChatREST` untouched except one call `llmSetting, err = s.fork.putLLMSetting(ctx, currentChat, ...)` and move `mergePutLLMSetting`, `withoutNullValues`, the pair normalizer there |
| 5 | 1253-1421 | A | `visionModelPairs`, `normalizeVisionModelPairs`, `mergePutLLMSetting`, `withoutNullValues`, `normalizeModelPair`, `tenantModelIDRef` (170 lines): the fork's vision rerank/grounding model pair validation and the PUT merge | row 2/4 owners | n | move to a fork-owned file `internal/service/chat_llm_setting_fork.go` (same package, no hook change). Codegraph: `normalizeVisionModelPairs` callers `Create:283`, `updateChatREST:1011`; `mergePutLLMSetting` caller `updateChatREST:958`; `llmSettingModelType` callers `resolveCreateLLMID:470`, `resolveRESTLLMID`. The pair names (`vision_rerank_id`, `vision_grounding_id`) are fork vision keys; `ModelTypeVisionRerank` is a lab entity constant |
| 6 | 1510-1535, 1551 | E | `checkDuplicateChatIDs` deleted, `BulkDeleteChats` reuses `CheckDuplicateIDs` (first-occurrence order); the duplicate messages move after the per-id errors (fork's order) | none (`chunk_types.go` rewrites `CheckDuplicateIDs` for the same order, see section 9; `review_round6_fixes.md` item 4, `inv_chat.md` C3: "none (round-7 fork parity fix)") | n | - |

Totals (from `git diff -U0` hunk counts): A 3 rows / 207 (rows 1, 4, 5); B 1 row / 59 (row 3); D 1 row / 10; E 1 row / 33.

Findings: (a) E-6 is also a behaviour change: the deleted helper trimmed ids and skipped empty ones; `CheckDuplicateIDs` does neither,
so `" a"` and `"a"` are two ids and `""` is tried as a delete (fork's `check_duplicate_ids` does not trim either; not
recorded anywhere; NONE for the trim change). (b) L37 l.2680 documents RC-37 but not the D24 pair normalizer (no L section for
D24 slice B): a stale-invariant gap, the pair code has only ledger text and tests. (c) PUT merge applies to every chat; register
RC-37 exists.

## 7. chat_session.go (lab +158/-57 = 215; upstream +4/-3)

Upstream edits: two `fail to create a session: %w` messages (~262, ~267), `updateChunkWeight` OpenSearch branch (~959). All outside
the lab's hunks. D16 per-hunk inventory (`d16_facts/inv_chat.md` S1-S5) resolved the earlier conflicts; the guard order in N1
there still holds. Owner text for B rows: `audits/go_query_seam_20261008/review_round6_fixes.md` item 4 (no L section).

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 27, 31, 33 | A (r1 F4: Python-iteration parity, fork behaviour) | imports `math/big`, `pyvalue`, `sort` (for `sessionIDsFromValue`) | review_round6_fixes.md (no L) | n | - |
| 2 | 45 | D | import `forkanswer` | L37 | n | - |
| 3 | 101-111 | D | `ChatSessionService` gains `forkKBs`, `forkAnswer`, `forkTimer`, `forkAfterFunc` (4 fork fields + 2 test clocks, 11 lines) | L37 | n; an upstream struct field edit merges clean | the two clock fields are test seams: could live in one `forkDeps *forkDeps` pointer (1 line in the struct), defined in `chat_fork.go` |
| 4 | 297-303, 339 | A (r1 F4: Python-iteration parity, fork behaviour) | `DeleteSessions`: `ids` read through `sessionIDsFromValue` (error -> `CodeExceptionError`), duplicate check through `CheckDuplicateIDs(.., "session")` | review_round6_fixes.md item 4 | n | - |
| 5 | 382-441, 481-500 | A (r1 F4: Python-iteration parity, fork behaviour) | `sessionIDsFromValue` (new, ~60 lines: Python iteration semantics of `req.get("ids")`, str(), TypeError texts) replaces `stringSliceFromValue`; `checkDuplicateChatSessionIDs` deleted. Blank ids are no longer skipped, strings iterate by character, a dict by keys | none (round-6 fork-parity fix; no L section, no register entry) | n | - |
| 6 | 1148-1150, 1160 | D | `ChatCompletions` doc + new trailing parameter `forkBody json.RawMessage` | L37 l.2587 | n; a new upstream `ChatCompletions` caller must pass `nil` (callers today: handler, channel, tests) | - |
| 7 | 1162-1215 | A | `ChatCompletions` closures: `sendOrCancel` reordered, new `sendBounded` (bound-aware send for the fork turn), `fail` gains the `ErrForkChat` and `*forkanswer.LabError` branches (about 40 changed lines) | L30, L37 (W2d) | n | move `sendBounded` and the fork cases of `fail` into `chat_fork_stream.go` as `s.forkFail(ctx, stream, streamChan, send, err) bool`; `fail` keeps one delegating line, `sendOrCancel` stays as upstream's. Codegraph: `codedSSEFrame` callers are fork code and its tests only |
| 8 | 1261-1279 | D (not minimal) | `ChatCompletions`: `forkRoute` then `forkTurn` with a 5-line input struct, `if session == nil && storeHistoryMessages` replaces `else if storeHistoryMessages` (control-flow reshape). One KB-profile read per chat turn on every chat | L37 (predicate before any write); N1 of inv_chat.md | n | collapse to `if result, handled, err := s.forkDispatch(ctx, dialog, session, forkBody, ...); handled { ... }`; the struct literal moves into the helper |
| 9 | 1897-1917 | A | `sendSSECodedError` and `codedSSEFrame`: named-refusal SSE frame (code, text as answer) for unserved fork chats | L30 l.1973-1980, L37 | n | move to `chat_fork_stream.go` (same package); no caller outside fork code |

Totals (from `git diff -U0` hunk counts): A 2 rows / 73 (row 7 52, row 9 21); B 3 rows / 107 (rows 1, 4, 5; row 5 = 94 incl. the 23-line deleted helper); D 4 rows / 35 (rows 2, 3, 6, 8).

Findings: (a) row 5 changes `DELETE /sessions` for all chats (blank ids, character iteration of a string `ids`): fork parity, not
fork-only. (b) Row 8 and the guards in sections 3-5 add one KB read per chat turn on non-fork chats (the predicate reads dataset rows
to find a profile): see the cross-file note at the end.

## 8. chunk/chunk.go (lab +202/-42 = 244; upstream +4/-4)

Upstream edits: three failure messages gain `": " + err.Error()` (`UpdateChunk` store ~1236 and remove ~1270, `AddChunk` store ~1503) and
`q_%d_vec` becomes `common.VectorColumnName` (~1530, a new upstream file `internal/common/vector_column.go`). **Semantic merge
hazard (verified on `git merge-tree --write-tree HEAD origin/main`, tree 4d97b29d0): the lab renamed the store error to `storeErr`
in the same blocks, upstream's lines still say `err.Error()`. The text merge is clean and the file compiles (an outer `err`
is in scope), but at merged lines 1317 (`UpdateChunk`) and 1594 (`AddChunk`) the `err` is not the store error: in `UpdateChunk`
it is the case-scoped `err` of `decodeChunkImageBase64`, which is nil there, so a failed image store dereferences a nil error
(panic) instead of returning "Failed to store chunk image". Resolve by editing both lines to `storeErr.Error()` right after the merge.**

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 52-53 | D | imports `forkretrieval`, `forkrun` | L42, L32 | n | - |
| 2 | 93-95, 104-108 | D | `ChunkService` fields `forkRetrieval` (L42) and `prepareForkReparseFunc` (L32 test seam) | L42, L32 | n | - |
| 3 | 137-141 | D | `SetForkRetrieval` setter (wired by the query-worker adapter) | L42 | n | - |
| 4 | 215-231 | D (not minimal) | `RetrievalTest`: `ForkProfileDAO.Classify` over `req.Datasets` (one DB read on every dataset set), mixed -> `ErrForkMixedRetrieval`, fork without workers -> `ErrForkRetrieval`, `!fork &&` guard on the embedding-name check | L42 (prompt l.3022-3058) | n | one helper `s.classifyForkScope(ctx, datasets) (fork bool, err error)` in the fork file; 3 call-site lines |
| 5 | 292-294 | D | `if fork { return s.retrievalTestFork(...) }` after the search_id block | L42 | n | - |
| 6 | 496-531 | A | `retrievalTestFork`: builds the `forkretrieval.Request` (UserID, datasets, paging, rerank, highlight, filters) and shapes the response (empty labels) | L42 | n | move to a fork-owned file `internal/service/chunk/retrieval_fork.go` (same package, no hook change). Codegraph: sole caller `RetrievalTest:293` |
| 7 | 770 (deleted 17 lines), 816 | E | local `checkDuplicateIDs` deleted; `Parse` and `StopParsing` use `service.CheckDuplicateIDs` (first-occurrence order) | review_round6_fixes.md item 4; no L | n | - |
| 8 | 844-861 | D (not minimal) | `Parse`: `prepare` (default `PrepareForkReparse`), batch of docs, guard + admission before the first clear, `ctx = forkrun.WithGuard`, release on return (18 lines; one guard-table read per re-parse on every dataset) | L32 | n | a helper `s.admitReparse(ctx, docs, kb) (context.Context, release func(), *forkrun.Admission, int, error)` in a fork file: 4 call-site lines |
| 9 | 875 | D | `StartParseOptions{..., Admission: admission}` | L32 | n | - |
| 10 | 1296, 1310-1327, 1347, 1582, 1588-1603, 1638, 1926-1936, 1941-2040 | B | chunk image rollback (invariant 198): `storeChunkImage` returns the overwritten object (`chunkImagePrior`), `restoreChunkImage` puts it back when the index write is refused, with `updated`/`inserted` flags and a deferred restore; reads the old object before every write | fork inv-198; register line 389/441/449 (live add/update-chunk routes fixed in the lab) | **y (semantic)**: upstream's `err.Error()` edits land on lines the lab renamed to `storeErr` (see above); also `StoreChunkImageFunc` test seam signature kept | - |

Totals (from `git diff -U0` hunk counts): A 1 row / 40; B 1 row / 125; D 7 rows / 59; E 1 row / 19.

Finding: row 10 shows no L-section: inv-198 is in the register only. The deferred restore is written for an upstream function
and applies to all datasets.

## 9. chunk_types.go (lab +15/-9 = 24; upstream: none)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 104-124 | B | `CheckDuplicateIDs`: ids and duplicate messages in first-occurrence order instead of map iteration order (feeds `Parse`, `StopParsing`, `BulkDeleteChats`, `DeleteSessions`); doc comment | `audits/go_query_seam_20261008/review_round6_fixes.md` l.39 (fork `check_duplicate_ids` order); no L, no register entry | n (upstream did not touch the file) | - |
| 2 | 181, 206 | D | `SourcedChunk.CitedContent` (`cited_content_with_weight`) field and its mapping, read by `ChunksFormat` | L42 (prompt l.3049) | n | - |

Totals: B 1 row / 22; D 1 row / 2.

## 10. connector.go (lab +30/-4 = 34; upstream +57/-9, credential encryption)

Upstream edits: `ErrConnectorInternal` removed, new `ErrConnectorEncryptedCredentials`, encrypted-config handling in Create/Get/
Update/Test (`withDecryptedCredentials`), `GetConnector` error wrapping. Lab edits sit in `RebuildConnector` (1142) and
`deleteConnectorDocumentChunks` (1289+). Upstream's Update hunk ends ~1127, the lab's first hunk starts 15 lines later: no overlap.
Upstream's `RebuildConnector` caller of the helper is unchanged (origin/main:1190).

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 44 | D | import `forkrun` | L24 | n | - |
| 2 | 1144-1148 | D | `RebuildConnector`: the helper now returns the fork guard and an error; error stops the rebuild, `defer forkGuard.Release()` | L24 (prompt l.1255 names the rebuild row deletion) | n | - |
| 3 | 1291-1310 | D | `deleteConnectorDocumentChunks`: collects doc ids, `forkrun.GuardForkDocuments`, `Purge` under run leases; signature returns `(*forkrun.Guard, error)` (about 14 lines) | L24 | n | optional: the 3-statement block already repeats in `document_crud.go` (E3 rows 2-3): one fork-owned `purgeForkOutput` would serve all three |
| 4 | 1314-1320 | B | the engine `DeleteChunks` error is no longer discarded: it releases the guard and aborts the rebuild so nothing is orphaned | none; no register entry | n | - |

Totals: B 1 row / 5; D 3 rows / 29.

Finding: row 4 changes `RebuildConnector` for all datasets: a transient engine error now aborts the rebuild where upstream
continued and then deleted the rows (orphaned chunks). Fork-compatible (production's rebuild aborts?) is not recorded; no register entry.

## 11. kb_prompt.go (lab +14/-4 = 18; upstream: none)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 21 | D | import `common` | L12 | n | - |
| 2 | 37-44 | D | `ChunksFormat`: a reference's `content` is `CitedContent` when set, else `Content` (the prompt keeps `Content`) | L42 (l.3049) | n | - |
| 3 | 114-123 | D | `formatChunkEntry`: only `common.DocumentAttributes(ck.DocumentMetadata)` are shown to the model, sorted | L12 ("structural metadata is never a rendered document attribute") | n | - |

Totals: D 3 rows / 18.

## 12. dataset/helpers.go (lab +4/-3 = 7; upstream +0/-3), dataset/metadata.go (+7/-0; upstream +10/-10), dataset/service.go (+17/-0; none), dataset/update.go (+0/-1; upstream +8/-8)

Upstream edits: `helpers.go` drops three unused package vars (`validIndexTypes`, `indexTypeToTaskType`, `indexTypeToDisplayName`: no
reference remains at HEAD or on origin/main besides their definitions, so nothing the lab relies on); `metadata.go` and `update.go`
wrap `database operation failed` with `%w` (the lab's two metadata hunks are 2-line insertions between them); the lab's
`update.go` hunk is a blank-line deletion (gofmt) next to upstream's error wrapping at 632.

| # | File, HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | helpers.go 16 | B | import `pyvalue` | L34 | n | - |
| 2 | helpers.go 291-297 | B | `pythonStringListRepr` quotes with `pyvalue.StrRepr` (CPython str of a list of str) | L34 l.2429-2436 (names this function) | n | - |
| 3 | metadata.go 32-34, 128-130 | D | `UpdateDocumentMetadataConfig` and `UpdateMetadataConfig` call `refuseForkMetadataConfig(ctx, datasetID)` (body in `fork_routes.go:764`; a fork dataset is refused by name; one KB read per call on every dataset) | L31 (pin `TestForkMetadataConfigRoutesAreRefused`, prompt l.2206) | n | - |
| 4 | service.go 8, 27-37, 66-70 | D | `DatasetService` fields `forkRetrieval`, `forkModels`, `forkCheck` and `SetForkRetrieval` | L42 (`forkRetrieval`), L31 (`forkModels`, `forkCheck`: prompt l.1403 for `forkModels`) | n | - |
| 5 | update.go 645 | E | deletes one blank line (gofmt) | none | n | - |

Totals: B 2 rows / 7; D 2 rows / 24; E 1 row / 1.

## 13. dataset/search.go (lab +67/-13 = 80; upstream: none)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 16-17 | D | imports `forkretrieval`, `route` | L42 | n | - |
| 2 | 100-102, 194 | D | `metaDataFilter`: the unconverted `meta_data_filter` (and the search-app value) kept for the fork route | L42 | n | - |
| 3 | 145-170 | D (not minimal) | `SearchDatasets`: `ForkProfileDAO.Classify` over the dataset ids (one DB read on every search), mixed -> `ErrForkMixedRetrieval`, fork without workers -> `ErrForkRetrieval`, `!fork` wraps `ValidateDatasetEmbeddingModels` | L42 (l.3022-3058) | n | same helper as `chunk/chunk.go` row 4: one `classifyForkScope(ctx, ids)` in a fork-owned file (the two copies are word-for-word) |
| 4 | 239-277 | A | `SearchDatasets`: when `fork`, builds `forkretrieval.Request` (21 fields from the resolved values), calls `d.forkRetrieval.Retrieve`, formats chunks and returns the response; the later `var err error` is dropped | L42 | n | move to `internal/service/dataset/search_fork.go` as `d.searchForkSet(ctx, params) (*service.SearchDatasetsResponse, error)`; call site `if fork { return d.searchForkSet(...) }`. Codegraph: only caller `SearchDatasets` |
| 5 | 415-423 | D | `formatDatasetSearchChunks` iterates `route.APIKeys` (fork-shared key map) instead of a local map | L42 (prompt l.3049 names `route.APIKeys`) | n | - |

Totals: A 1 row / 40; D 4 rows / 40.

## 14. file/file_delete.go (lab +64/-0 = 64; upstream: none)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 11 | D | import `forkrun` | L24 | n | - |
| 2 | 65-79 | D (not minimal) | `deleteSingleFile`: collect the file's document ids, `forkrun.GuardDocumentsByID`, `defer Release`, `ctx = forkrun.WithGuard` (15 lines) | L24 (prompt l.1259-1262) | n | one fork-owned `s.guardForkDocs(ctx, docIDs) (ctx, release, err)`; call site 3 lines |
| 3 | 148-159 | D (not minimal) | `deleteFolderRecursive`: the same block over the folder's documents | L24 | n | as row 2 |
| 4 | 167-201 | A | `fileDocumentIDs` and `folderDocumentIDs`: a recursive walk of `file2document` and `ListByParentID` to find every document under a file or folder (35 lines; runs on every file/folder delete, fork or not: one `file2document` read per file plus one `ListByParentID` per folder) | L24 | n | move both to a fork-owned `file/fork_guard.go` together with the helper of row 2. Codegraph: `fileDocumentIDs` callers `deleteSingleFile:69` and `folderDocumentIDs`; `folderDocumentIDs` callers `deleteFolderRecursive:150` and itself |

Totals: A 1 row / 35; D 3 rows / 29.

## 15. ingestion_task_service.go (lab +93/-9 = 102; upstream +177/-14, tier routing and async lifecycle events)

Upstream edits (none overlaps a lab hunk): `tierResolver` type, field and `SetTierResolver`; `emitLifecycleEvent` becomes a detached
goroutine with `ingestEventSnapshot`, `emitLifecycleEventAsync`, `enrichIngestIdentity`; `BuildIngestLog` takes `ctx` and loses
two arguments; `enqueueTask(ctx, task, kbCache)` with `resolveTier` and `common.SubjectForTier`; `ScheduleCreatedTasks` shares a KB
cache. Outside this file: `git grep` at HEAD shows no lab caller of `BuildIngestLog` or `enqueueTask`, but the lab's
`forkrun/enrichment.go:309` publishes on `common.TaskSubject` directly; upstream's tier subjects (`SubjectForTier`) are a new
routing seam the fork enrichment publisher does not use (finding c).

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 326-358 | B | `resetDocumentForRun`: one transaction locks the document row, zeroes its counters and takes the old counts out of the knowledge-base aggregate (clamped at 0); replaces upstream's non-transactional `UpdateByID` | L16 (Gate D1; "applies to every document"), pin `TestPrepareValidatedRunTakesDocumentCountsOutOfKnowledgebase` | n | - |
| 2 | 346-350 | A | inside row 1: `"artifact_enrichment_version": ""` (the fork's begin2parse clear marks the enrichment stamp stale) and zeroing `chunk_num`/`token_num` | L16 / enrichment (L-section for the stamp not found) | n | the stamp write is a fork column in an upstream transaction: either a fork-owned post-step `forkrun.MarkEnrichmentStale(tx, docID)` called from `resetDocumentForRun` (1 line), or a fork hook list `resetExtras(tx, docID)` |
| 3 | 360-372 | B | `PrepareValidatedRun` calls `resetDocumentForRun`; comment rewritten (L16) | L16 | n | - |
| 4 | 476-485 | B | `supersedeUnstartedTask`: `stopUnstartedTask` replaces `transition(STOPPED)`; the run-log settle runs on a detached bounded context (`supersedeLogTimeout`) | L31 Gate F-g (commit 7f10d84e6: "the supersede now stops the row and cancels the log bound to it in one row-locked step"); no register entry | n | - |
| 5 | 535-583 | B | `supersedeLogTimeout`, `stopUnstartedTask`: row-locked CREATED/SCHEDULED -> STOPPED, conflict error otherwise (49 lines) | as row 4 | n | could move to a sibling file `ingestion_task_supersede.go` (not fork-specific; it is generic hardening) |

Totals: A 1 row / 5; B 4 rows / 97.

Findings: (a) rows 4-5 harden a function upstream already has (the old `transition` then `settleTaskRun` could leave a STOPPED
row with an open log on a lost lease): a B-class fix with no register entry and no L-section text beyond the commit message.
(b) Row 2 puts a fork column in upstream's per-run reset transaction. (c) The upstream tier seam is harmless for the open-source build: `common.TierDefault` maps to `common.TaskSubject` (origin/main
`internal/common/task.go`), the subject `forkrun/enrichment.go:309` publishes on; only an `ee` build routes by tier.

## 16. metadata.go (lab +3/-2 = 5; upstream: none)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 404-408 | D | `AttachDocMetaToChunks`: attaches `common.DocumentAttributes(metaByDoc[docID])` (no structural outline); an empty attribute set now skips the chunk where upstream skipped only a missing document | L12 (prompt l.413-415) | n | - |

Totals: D 1 row / 5. Callers (codegraph): 7, all tests and the citation/retrieval attach sites.

## 17. nlp/retrieval.go (lab +18/-1 = 19; upstream +9/-6)

Upstream edits: `Retrieval` gets named returns plus `defer observability.BeginRetrieval(...)`, `GetVector` the same, `q_%d_vec` becomes
`common.VectorColumnName` (x2), OpenSearch added to the vector-column engine list. The lab's hunks are the import, struct/constructor
(42-60) and the first lines of `Search` (736); `Search` is untouched by upstream. n.

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 21 | D | import `errors` | L30 | n | - |
| 2 | 44-60 | D | `forkGuard` field, constructor wires `dao.NewForkGuard(dao.ErrForkRetrieval)`, public test setter `SetForkGuard`, `guardFork` (nil guard is a configuration error) | L30 l.1967-1969 ("nlp.RetrievalService.Search (backstop)"), Gate Q1 | n | make `SetForkGuard` a test-file helper |
| 3 | 736-738 | D | `Search` begins with `guardFork(ctx, req.KbIDs)`: one KB-profile read per search on every dataset | L30 | n | - |

Totals: D 3 rows / 19.

## 18. nlp/synonym.go (lab +13/-21 = 34; upstream: none)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 23, 178-192 | B | WordNet fallback of `Synonym.Lookup`: sense order (first occurrence of each synset head word, lower-cased, token dropped) instead of a map plus `sort.Strings`; drops the `sort` import. Changes synonym expansion for every dataset | register PB-2 (F-Q-20), shared golden `vision_sidecar/testdata/synonym_order_golden.json` | n | - |

Totals: B 1 row / 34.

## 19. user.go (lab +3/-1 = 4; upstream +24/-5, registration proof and login tenant validation)

Upstream edits sit at 138 (`consumeRegistrationProof`), 246-252 (default invite setting), 292 and 335 (`validateLoginTenant`), 325. The
lab's single hunk at 174-176 is 34 lines from the nearest; the tenant name line is not touched upstream.

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 174-176 | B | `Register`: tenant name `"<nick>‘s Kingdom"` (U+2018) as the fork's `user_register`/`create_new_user` write it | L33 (prompt l.2405) | n | - |

Totals: B 1 row / 4.

---

## Per-class totals (rows / changed lines; lines from `git diff -U0` hunk counts, rows that interleave two purposes are
split as stated in each section)

| Class | Rows | Lines |
|---|---|---|
| A | 9 | 400 |
| B | 18 | 538 |
| C | 0 | 0 |
| D | 42 | 347 |
| E | 3 | 53 |
| Total | 72 | 1,338 (lab diff of the 22 files: 1,340) |

Class A rows (move to a fork-owned file, hook stays): `chat.go` 1, 4, 5 (207 lines; the vision model pair normalizer and PUT merge
of `llm_setting`), `chat_session.go` 7, 9 (73; fail/send closures and the coded SSE frame), `chunk/chunk.go` 6 (40;
`retrievalTestFork`), `dataset/search.go` 4 (40; the fork retrieval block), `file/file_delete.go` 4 (35; document-id walk),
`ingestion_task_service.go` 2 (5; the enrichment stamp). All nine have a sketch in their row and every caller is in the same
package (codegraph), so each move is a same-package file split with no hook change except the three noted helpers.

D rows flagged "not minimal" (a helper would turn 10-20 lines into 3): `bot_completion.go` 1, `chat_channel.go` 2, `chat_pipeline.go` 3,
`chat_session.go` 8, `chunk/chunk.go` 4 and 8, `dataset/search.go` 3, `file/file_delete.go` 2 and 3. Two copies of the
`Classify`/`ErrForkMixedRetrieval`/`ErrForkRetrieval` block (`chunk.go` 4, `search.go` 3) are word-for-word, and `handler/dify_retrieval_handler.go:157`
already has a `classifyForkScope`: one shared helper in a fork-owned package would serve both services, the dify handler and
`agent/tool/retrieval_nlp.go:247`.

## NONE-invariant list (no L-section, no ledger ruling for the hunk)

1. `chat.go` row 3: `llmSettingModelType` (ledger l.754 mentions the commit only; `inv_chat.md` C1/C2: "none (lab fix, fork parity)").
2. `chat.go` row 6: `checkDuplicateChatIDs` removal (review_round6_fixes.md item 4 only).
3. `chat_session.go` rows 1, 4, 5: `sessionIDsFromValue`, `CheckDuplicateIDs` use in `DeleteSessions` (review_round6_fixes.md only).
4. `chunk/chunk.go` row 7: `checkDuplicateIDs` removal.
5. `chunk_types.go` row 1: `CheckDuplicateIDs` order.
6. `connector.go` row 4: engine delete error aborts the rebuild.
7. `ingestion_task_service.go` row 2 (`artifact_enrichment_version`), rows 4-5 (`stopUnstartedTask`; commit message and L31 "accepted limits" only).
8. `dataset/update.go` row 5 (gofmt blank line).

Total NONE: 12 rows (chat.go 2, chat_session.go 3, chunk.go 1, chunk_types.go 1, connector.go 1, ingestion_task_service.go 3,
update.go 1). Ledger- or register-only (no L-section): `chat.go` rows 1, 2, 5 (D24 slice B, ledger l.265), `chunk/chunk.go` row 10
(inv-198, register l.389-449). UNRESOLVED: 0.

## Findings beyond the table

1. **Semantic merge defect (verified on the merge-tree result).** `chunk/chunk.go` after the merge: `UpdateChunk` (merged l.1317) and
   `AddChunk` (l.1594) take upstream's `"Failed to store chunk image: " + err.Error()` while the lab renamed the store error to
   `storeErr`; `err` there is the nil case-scoped decode error, so a failed image store panics (nil dereference). The text merge
   is clean and compiles. Fix in the merge commit: `storeErr.Error()` at both lines. Not caught by the trial merge's conflict list.
2. **Behaviour changes for every dataset (B rows not fork-only):** agent history text (`agent.go`, L34), chat PUT `llm_setting`
   merge (RC-37, registered), `DELETE /sessions` id handling (blank ids kept, a string `ids` iterates by character), bulk chat
   delete no longer trims ids or skips blanks, `RebuildConnector` aborts on an engine delete error, synonym expansion order
   (PB-2, registered), supersede/stop of queued tasks, per-run counter reset (L16), chunk image rollback (inv-198).
3. **B fixes without a register entry:** `agent.go` L34 text parity, `chat.go` blank/trim removal and `llmSettingModelType`,
   `chat_session.go` `sessionIDsFromValue`, `CheckDuplicateIDs` order, `connector.go` delete-error abort, supersede hardening
   (`stopUnstartedTask`). The register has them under no PB/RC id (grep of `pyvalue`, `CheckDuplicateIDs`, `supersede`).
4. **Extra DB reads on non-fork paths:** the fork-profile predicate is a KB-profile read on every chat turn (`chat_session.go` row 8,
   `chat_pipeline.go` row 3, `bot_completion.go` row 1, `chat_channel.go` row 2), every dataset search and retrieval test
   (`search.go` row 3, `chunk.go` row 4, `nlp/retrieval.go` row 3), every metadata-config update (`dataset/metadata.go`), every
   file/folder delete (`file_delete.go` rows 2-4: one `file2document` read per file plus a `ListByParentID` per folder) and every
   connector rebuild and re-parse (`GuardForkDocuments`, `PrepareForkReparse`). None is cached; one chat turn can read the profile
   in two guards (session predicate and pipeline backstop).
5. **Stale or missing invariant text:** L37 l.2680 covers RC-37 only; the D24 slice B pair normalizer (`normalizeVisionModelPairs`,
   `visionModelPairs`, `normalizeModelPair`, `tenantModelIDRef`: 170 lines) has no L-section. L16's anchor list does not name the
   `artifact_enrichment_version` write inside `resetDocumentForRun`. L34 names the `agent.go` functions but not `sessionIDsFromValue`,
   which uses `userInputPyValue` from `agent.go` (a cross-file dependency inside the same lab fix).
6. **Public test seams in production code:** `ChatPipelineService.SetForkGuard`, `RetrievalService.SetForkGuard`, and the
   `forkTimer`/`forkAfterFunc` fields of `ChatSessionService` exist only for tests.
7. **Signature coupling:** `ChatSessionService.ChatCompletions` takes a trailing `forkBody`; `storeChunkImage` returns two values;
   `deleteConnectorDocumentChunks` returns `(guard, error)`; `InsertDocument` (E3) takes `forkOverride`. A new upstream caller of any of
   them breaks the build. Upstream added none of these callers up to f9a53a377 (checked: `git grep` on origin/main of
   `deleteConnectorDocumentChunks`: one caller; `ChatCompletions` callers: handler and channel as at HEAD).
8. **Upstream changes the lab relies on, none broken:** `BuildIngestLog`/`enqueueTask`/tier subjects (no lab caller; OSS default tier
   = `TaskSubject`); `validIndexTypes` vars removed (unused at HEAD); `common.VectorColumnName` added (lab `chunk/vector.go:65`,
   `graph/retrieval.go:215` still format `q_%d_vec` by hand: not a build break; same value).

## Impact checked

Commands run (CodeGraph CLI, read-only): `codegraph callers dialogKBIDs`, `callers NewForkGuard`, `callers normalizeVisionModelPairs`,
`callers mergePutLLMSetting`, `callers llmSettingModelType`, `callers sessionIDsFromValue`, `callers codedSSEFrame`, `callers
CheckDuplicateIDs`, `callers refuseForkMetadataConfig`, `callers fileDocumentIDs`, `callers folderDocumentIDs`, `callers
supersedeUnstartedTask`, `callers stopUnstartedTask`, `callers guardFork`, `callers retrievalTestFork`, `callers Classify`, `callers
ChatCompletions`, `callers AttachDocMetaToChunks`, `callers sendBounded` (not indexed: a closure). Method-value and callback sites
(Serena `find_referencing_symbols`) were not needed: every class-A symbol is a plain package function or method with in-package
callers. Upstream overlap: `git diff db1cd5929 origin/main -- <file>` for all 22 files; `git merge-tree --write-tree HEAD origin/main`
(tree 4d97b29d0, read-only) then `git show <tree>:internal/service/chunk/chunk.go` for the `storeErr`/`err` check; `git grep` on
origin/main for `validIndexTypes`, `BuildIngestLog`, `enqueueTask`, `deleteConnectorDocumentChunks`, `CheckDuplicateIDs`. Owner text:
`go_lab_rebase_prompt.md` L12, L16, L24, L30-L34, L37, L42; `audits/vision_critical_path_20261018/d16_facts/inv_chat.md`; `audits/
go_query_seam_20261008/review_round6_fixes.md`; `production_bug_register.md` PB-2, RC-37, inv-198; ledger l.265, l.754.
