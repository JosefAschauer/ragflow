# scratch_anchor_a: ANCHOR-STALE rows for go_lab_rebase_prompt.md (read-only check at worktree 3bc93af1a)

Columns: doc line | exact old substring | exact new substring | evidence (file:line read at code) | verifier report line
Code tree: /home/jo/rf/ragflow_go-wp17. Verifier reports: inputs/u14/verify_a_L1-L23.md, verify_b_L24-L33.md.

## L17 (verifier: verify_a :20-23, :322-324; verifier span backends_default.go:74-87)

1. 838 | `- the \`qdrant\` case in \`internal/engine/global.go\`;` | `- the \`qdrant\` case in \`internal/engine/backends_default.go\` (\`newDocEngine\`, \`//go:build !desktop\`, :73-86);` | backends_default.go:17 `//go:build !desktop`; :52 `func newDocEngine`; :73 `case "qdrant":`; :86 `})), nil`; :87 `default:`. global.go has no `qdrant` text (grep); global.go:40 `InitDocEngine` calls `newDocEngine` at :46. | verify_a :20-21, :322-324. DISAGREEMENT (minor): verifier span 74-87; code case is 73-86 (74-86 is the body, 87 is `default:`).

2. 874 | `After them, \`InitDocEngine\`'s \`qdrant\` case builds a` | `After them, \`newDocEngine\`'s \`qdrant\` case (\`internal/engine/backends_default.go:73\`, reached from \`InitDocEngine\` at \`global.go:46\`) builds a` | as row 1; the tag's `qdrant` case is in newDocEngine, not InitDocEngine. | verify_a :22-23 (verifier new text: "newDocEngine's qdrant case"). AGREES in substance.

3. 898 | `- Anchors: \`internal/engine/qdrant/docengine.go\`, \`internal/engine/global.go\`,` | `- Anchors: \`internal/engine/qdrant/docengine.go\`, \`internal/engine/backends_default.go\`,` | internal/engine/qdrant/docengine.go exists (ls); global.go:40-75 holds InitDocEngine/Get/Close only, no qdrant construction. | verify_a :20-21, :324 (verifier's "backends_default.go:74-87"). AGREES (line span per row 1).

4. 3928 (NOT LISTED by either verifier; section L60, which starts at doc 3884) | `\`InitDocEngine\`'s qdrant case builds \`forkQdrantRouter\`` | `\`newDocEngine\`'s qdrant case (\`internal/engine/backends_default.go:73\`) builds \`forkQdrantRouter\`` | backends_default.go:73 `case "qdrant":` constructs `newQdrantEngine(...)` (:84-86); `newQdrantEngine` defined internal/engine/fork_qdrant_router.go:61 returning `*forkQdrantRouter`. | none (UNLISTED extra, same stale anchor as row 2).

## L18 (verifier: verify_a :24-26, :331-333)

5. 975 | `` `applyDatasetParserConfig` locks the knowledgebase row before the documents `` | `` `DocumentService.ApplyDatasetParserConfig` (`internal/service/document/document_apply_parser_config.go:43`, non-fork branch) locks the knowledgebase row before the documents `` | document_apply_parser_config.go:43 `func (s *DocumentService) ApplyDatasetParserConfig`; :64 `Transaction`, :65-66 knowledgebase `Clauses(clause.Locking{Strength: "UPDATE"})`; :111 documents lock. Lowercase `applyDatasetParserConfig` exists nowhere in internal/ (grep: only the doc). Non-fork path: fork_apply_parser_config.go:40 is `applyForkDatasetParserConfig` (separate). Lock order claim holds. | verify_a :24-26 (pre-existing), :331-333. AGREES (verifier said "symbol name never existed" at BASE and tip).

## L19 (verifier: verify_a :27-31, :281-283, :329-330)

6. 1098 | `through the unchanged \`docState.apply\`: absolute` | `through \`docState.apply\` (\`internal/ingestion/service/doc_state.go:83-120\`; it now also calls \`recordParseVersion\` and \`removeDroppedChunks\`, :114-118): absolute` | doc_state.go:83 `func (u *docStateUpdater) apply`; :94 `mergeDocMetadata` (for `r.Metadata`); :114 `recordParseVersion(...)`; :118 `u.removeDroppedChunks(...)`; return nil ~:119, closing brace ~:120. The `removeDroppedChunks` func definition starts :134 (verifier's "83-123" ends in its comment block, minor). | verify_a :27-31, :281-283, :329-330. AGREES that `apply` changed (merge). Span slightly off (verifier 83-123; code body 83-120).

7. 1099 | `and the folded metadata delta. A fork-profile` | `and, for an upstream result, the folded metadata delta (a fork run replays its metadata through \`replayForkMetadata\`, \`fork_document.go:293\`; \`forkPipelineResult\`, \`fork_document.go:309\`, sets no \`Metadata\`). A fork-profile` | fork_document.go:293 `if err := replayForkMetadata(ctx, e.docState.docSvc, docTaskCtx.Doc.ID, out.MetadataWrites)`; :298-300 `if err := e.docState.apply(ctx, result)` (the error return the verifier cites); :309 `func forkPipelineResult(...)`; its struct literal (:319-320) carries ChunkCount, TokenConsumption, Duration, DocName only; no Metadata field. Verifier's pre-existing point holds: fork metadata never reaches apply. | verify_a :27-31, :329-330 (verifier gives the wording as "fork metadata never went through it"; the L5 body already says this). AGREES; the "folded metadata delta" clause applies to the upstream result only. INFERRED: the exact sentence wording is mine, the facts are read.

## L27 (verifier: verify_b :11-12, :26-28, :119-120)

8. 1860 | `\`internal/admin/user_delete.go\`; \`internal/service/document/\`` | `\`internal/service/user_delete.go\` (\`preStageExternal\` :229, legacy-vision loop :234-240, \`dropDatasetVisionAfterDelete\` :684); \`internal/service/document/\`` | `ls internal/admin/user_delete.go` → no such file. internal/service/user_delete.go exists (60685 bytes). :229 `func (data *userDeletionData) preStageExternal`; :234-240 `for _, dataset := range data.datasets` with `forkrun.DeleteDatasetLegacyVision` at :238; :684 `func (data *userDeletionData) dropDatasetVisionAfterDelete`. | verify_b :11-12, :26-28, :119-120. AGREES.

9. 1827 | no path in the line (prose: "Dataset delete and admin user delete drop every vision collection") | none needed | Read 1825-1829: no file cite on this line. Brief item checked: NOT STALE. | not listed by verifier (no stale cite).

Also L27 doc text at 1386 and 1464 already cites `internal/service/user_delete.go` (correct, no change).

## L29 (REPORT ONLY; lead handles rewrites)

10. 2031 | `` `KnowledgebaseDAO.Accessible` (`internal/dao/kb.go`) grants a non-owner a `team` dataset `` | (lead to rewrite; rule now in `forkquery.DatasetReadable`, internal/forkquery/dataset_readable.go:24-49, and owner/membership predicate policy.go:537-553) | grep: no `func (...) Accessible` or `AccessibleE` in internal/dao; codegraph callers of DatasetReadable: route/store.go:104, registry.go:394 (verify_b :29-31). | verify_b :13-15, :29-31. AGREES.
11. 2036 | `` `GetKBByIDAndUserID` / `GetKBByNameAndUserID` answer through `Accessible` `` | (lead to rewrite; present-tense claim of a deleted path) | verifier: gone since rc2 (doc line 2054). Not re-grepped by me. | verify_b :13-15. AGREES (per verifier; I did not re-grep these two names).
12. 2043 | `chat-channel access (\`ChatChannelService.accessible\`)` | (lead to rewrite) | No method `accessible` on ChatChannelService in internal/service (grep `func (.*ChatChannelService)` lists List, CreateChatChannel, GetChatChannel, UpdateChatChannel, GetChatChannelRuntime, DeleteChatChannel only; chat_channel.go:38 struct). | NOT LISTED by verifier (UNLISTED extra, L29 report only).
13. L29 minor: verifier says `access.go:19-36` → `:20-38`. Verified: internal/service/file/access.go not re-read by me (out of my pass). | verify_b :15.

## L30 (verifier: verify_b :16-19, :32-34, :45-48, :185-190)

14. 2216 | `` `ChatChannelService.HandleIncomingMessage` before it creates a channel session `` | `` `PrepareChatChannelCompletion` (`internal/service/chat_channel_context.go:40`, guard `:93`) before it creates a channel session `` | chat_channel_context.go:40 `func PrepareChatChannelCompletion(...)`; :93 `forkprofile.Guard(dao.ErrForkChat)(ctx, nil, kbIDs)`; :97 `GetOrCreateForChannel` (NOT :96 as the verifier text says). internal/service/chat_channel.go:38 `type ChatChannelService struct` has no `HandleIncomingMessage`; the only one is `ChatChannelRESTClient.HandleIncomingMessage` (chat_channel_rest.go:34). Its channel turn reaches PrepareChatChannelCompletion via internal/handler/chat_session.go:250. | verify_b :16-19, :32-34, :185-186. AGREES on the name. Note the verifier's `:96` for GetOrCreateForChannel is one line off (code :97).
15. 2216 (apology clause, same sentence): `(the user gets the channel's apology reply)` | suggested: `(for a chat-bound channel the user gets the apology reply; an agent channel gets the error)` — OPEN, see evidence. | chat_channel_rest.go:57-60 defer: `if !agent && err != nil {` then `answer, err = "Sorry, I couldn't process your message right now.", nil` (line 60). So the apology applies only when `agent` is false. Not traced: how the fork refusal (`dao.ErrForkChat`, code 102) surfaces as `err` from the HTTP call. | verify_b :36-37 (clause "not checked" by verifier). OPEN (partly): apology path holds for chat channels per read code; refusal-to-err mapping not traced.
16. 2270 | `` `TestChannelMessageRefusesForkChatBeforeTheSession` `` | `` `TestChannelCompletionRefusesForkChatBeforeTheSession` `` | internal/service/chat_fork_test.go:1070 `func TestChannelCompletionRefusesForkChatBeforeTheSession`. No tip definition of the old name (grep in internal/; only audit logs under docs/develop/audits name it). | verify_b :32-34, :45-48, :189-190. AGREES.
17. 2197 | (no change) `` `dao.ErrForkRetrieval` text; the navigation tool answers `dao.ErrForkNavigation` `` | none | internal/dao/fork_profile.go:605 `ErrForkRetrieval`, :611 `ErrForkNavigation`. HOLDS, not stale. | not listed by verifier (no stale cite).

## Other stale anchors found, not in either verifier list (UNLISTED)

18. 3195 | `(\`admin/user_delete.go\` \`deleteDatabaseRows\`)` | `(\`internal/service/user_delete.go\` \`deleteDatabaseRows\`)` | internal/service/user_delete.go:921 `func (data *userDeletionData) deleteDatabaseRows`; no internal/admin/user_delete.go. Section not in verifier scope.
19. 3831 | `\`admin/user_delete.go\` memory refusal and chunk-store drop` | `\`internal/service/user_delete.go\` memory refusal and chunk-store drop` | same as row 18. Section not in verifier scope.
20. 3877 | `in \`admin/user_delete.go\` stay engine checks` | `in \`internal/service/user_delete.go\` stay engine checks` | same as row 18. Section not in verifier scope.

## L60 shorthand paths (brief item; L60 section starts doc 3884; NOT in either verifier report)

21. 3898 | `(\`esoscommon/chunkfuncs.go\`, titles` | `(\`internal/engine/internal/esoscommon/chunkfuncs.go\`, titles` | internal/engine/internal/esoscommon/chunkfuncs.go exists (ls, 24.5K). Only one match of this string in the doc. | none (brief item).
22. 3899 | `(\`bm25_service.go\`) served` | `(\`internal/agentic_rag/bm25_service.go\`) served` | internal/agentic_rag/bm25_service.go exists (ls, 7.0K); `find internal` shows no other bm25_service.go. | none (brief item).

## Not checked (outside brief or not re-read)

- doc 3702 (`internal/service/user_delete.go:1438-1456`) and 4760 (`:485-486`): not checked.
- verify_b L29 `access.go:19-36` → `:20-38`: not re-read.
- verify_a L18 pins and L19 pin list: not re-checked beyond the cites above.

## Summary

- Rows: 22 (rows 1-3 L17, 4 extra L17-type, 5 L18, 6-7 L19, 8-9 L27, 10-13 L29 report-only and 1 extra, 14-17 L30, 18-20 extras, 21-22 L60).
- Stale and to fix: rows 1, 2, 3, 4, 5, 6, 7, 8, 10 (report), 11 (report), 12 (report), 14, 16, 18, 19, 20, 21, 22.
- Holds, no change: row 9 (1827), row 17 (2197).
- Disagreements with verifier: L17 span (verifier 74-87, code 73-86); L19 span (verifier 83-123, code body 83-120); verify_b L30 `GetOrCreateForChannel :96` (code :97).
- OPEN: row 15 (apology clause at 2216 holds only for chat channels, refusal-to-error mapping not traced).
