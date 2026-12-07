<!-- Explorer output (read-only enumeration, 2026-12-07 session after handover 07x). Facts as the explorer reported them; the lead's adjudication is in DESIGN.md and d3_manual.jsonl. Families 2 (L87) and 3 (L31) are PARTIAL, grep-based, and the explorer's datasetartifact line numbers (:576, :946, :963) do not match the tag (the deletes are at :784, :1691, :1852). The lead's own reads that complete them are in DESIGN.md "Route-around result 2". -->
# Route-around enumeration 2: db1cd5929 (base) .. 43ee1ef65 (tag v1.1.0), HEAD = spike/go-qdrant-rc1

Scope: non-test `internal/**`. Status of each family is stated per family; "not verified" marks anything not read.

Method common to all families:
- In-range additions: `git diff -U0 -M db1cd5929 43ee1ef65 -- internal ':!*_test.go'` saved to scratchpad `d3/delta_all_internal.diff`; every `+` line that is a primitive call (or dataset-id/parser-config write) plus its hunk header and `diff --git` file. Hunk headers give the base-side enclosing function. Scratchpad: `/tmp/claude-1000/s/103838081703/scratchpad/d3/`.
- Attribution: `git log --format='%h %s' -S'<added text>' db1cd5929..43ee1ef65 --all -- internal`, merges included. `-S` also lists commits that only remove a base copy; `683234a03` (PY: remove go related codes, 2681 files, 930204 deletions) appears as a count-change artifact on several texts and is not treated as an introducer.
- HEAD comparison: `git grep -n -E` of the same primitives on HEAD and base, plus `git show HEAD:<file>` for function bodies.
- Tag enclosing function names: hunk headers and `git grep -n '^func '` on the touched files.

---

## Family 1 — Engine chunk mutations (DocEngine DeleteChunks / UpdateChunks / InsertChunks / DropChunkStore / DeleteDocument)

Method: diff `+` lines with the five primitives (21 lines in range); tag call sites by `git grep -E '\.(DeleteChunks|UpdateChunks|InsertChunks|DropChunkStore|DeleteDocument)\('` on tag, HEAD and base. `handler/document.go` `DeleteDocument` and `sync_prune_service.go` `s.deleter.DeleteDocument` are DocumentService/SyncDocumentDeleter methods, not DocEngine primitives; excluded.

| tag file:line | enclosing func (tag) | NEW? | commit (-S) | callers at tag / guard at HEAD |
|---|---|---|---|---|
| internal/engine/opengauss/document.go:42 | IndexDocument (:26) | YES by path (file absent at HEAD and base) | 079d05177 feat(engine): add openGauss DataVec document engine | engine backend implementation, not a caller; no HEAD counterpart |
| internal/engine/opengauss/document.go:63 | BulkIndex (:47) | YES by path | 079d05177 | as above |
| internal/ingestion/knowledge_compile/wiki_contribution.go:128 | engineWikiContributionStore.Put (:123) | NO: HEAD wiki_contribution.go:135 has the same text (`s.engine.InsertChunks(ctx, []map[string]any{row}, ...)`). Enclosing function at HEAD not verified | 683234a03 (count artifact only) | not verified |
| internal/ingestion/knowledge_compile/wiki_contribution.go:146 | engineWikiContributionStore.PutMany (:136) | YES: no `s.engine.InsertChunks(ctx, rows, fmt.Sprintf(...))` in HEAD wiki_contribution.go | 72ea8b06d feat(ee-sync): version of wiki page regeneration (#23136) | not traced |
| internal/ingestion/knowledge_compile/writer.go:262 | block of DeleteMergedWikiPages (base header at :172 `+180,166`) | YES: HEAD writer.go:158 DeleteMergedWikiPages has no `w.eng.UpdateChunks` | 61a7f4ae1 fix: unlink deleted Wiki pages from survivors (#23263) | not traced |
| internal/ingestion/knowledge_compile/writer.go:957 | block of DeleteStructureForDocs (HEAD :819) | YES: text `DeleteChunks(ctx, markerFilter, ...)` absent at HEAD | 72ea8b06d | not traced |
| internal/ingestion/knowledge_compile/writer.go:1188 | block of StripMergedSources (HEAD :1081) | YES-by-text: HEAD :1146 has `return eng.UpdateChunks(ctx, {"id": idCopy}, ...)`, not the `if err :=` form | UNRESOLVED (-S gives only 683234a03) | not traced |
| internal/ingestion/knowledge_compile/writer.go:1774 | block of DeleteMergedForVariant (HEAD :1496) | YES: `structureFilter` absent at HEAD | 72ea8b06d | not traced |
| internal/ingestion/knowledge_compile/writer.go:1786 | block of DeleteMergedForVariant | YES: `navFilter` absent at HEAD | 72ea8b06d | not traced |
| internal/ingestion/knowledge_compile/writer.go:1813 | dropWikiGraph (tag block; HEAD :1579) | YES: `wikiGraphDeleteFilter(kb)` absent at HEAD | 72ea8b06d | not traced |
| internal/ingestion/service/doc_state.go:130 | (*docStateUpdater).removeDroppedChunks (:125; new func) | YES by path: HEAD doc_state.go has no removeDroppedChunks and no DeleteChunks call | 807b1c7c0 fix(ee_sync): remove the chunks a re-parse no longer produces (#22686) | callers at tag: apply (:113) and ingestion_service.go:1433. See answer below |
| internal/ingestion/task/pipeline_executor.go:167 | insertChunksForIngestion closure (HEAD :129) | YES-by-text: HEAD :134 has `return eng.InsertChunks(...)`; `ids, err = bulk.InsertChunksNoRefresh(...)` / `ids, err = eng.InsertChunks(...)` absent at HEAD | 4572889e8 feat(ee-sync): dataset versioning (#22520) | InsertFunc closure; callers not traced |
| internal/ingestion/task/pipeline_executor.go:179 | insertFinalChunksForIngestion closure (HEAD :141) | YES-by-text: `ids, err := eng.InsertChunks(...)` absent at HEAD | 4572889e8 | as above |
| internal/ingestion/task/pipeline_executor.go:978 | reconcileDocumentCompiledProducts (HEAD :602) | YES-by-text: `_, deleteErr := docEngine.DeleteChunks(ctx, ...)` absent at HEAD (HEAD :626 is `if _, err := docEngine.DeleteChunks`) | fd2e83f30 feat: report ingestion runtime I/O progress (#22194) | not traced |
| internal/service/chunk/chunk.go:1367 | ChunkService.SwitchChunks (tag block, HEAD :1134) | YES-by-text: `UpdateChunks(revertCtx, ...)` absent at HEAD | 72ea8b06d | not traced |
| internal/service/chunk/chunk.go:1998 | insertChunksForBackground (:1994; func absent at HEAD) | YES by path | 9e73e0ce7 Make chunk add/edit asynchronous (#22981); 4572889e8 (both via -S) | caller: chunk.go:2125 inside AddChunk (:2001). HEAD AddChunk (chunk.go:1476) calls `s.docEngine.InsertChunks` directly (HEAD chunk.go:1635); no caller-side fork guard there |
| internal/service/datasetartifact/service.go:576 (text `DeleteChunks(ctx, cond, wikiIndexName(tenantID), datasetID)`) | block of UpdateWikiPage (tag :564-987; HEAD UpdateWikiPage at dataset_artifact_service.go:379 has no DeleteChunks in its body per grep) | YES | 72ea8b06d (-S also lists 683234a03, count artifact) | not traced |
| internal/service/datasetartifact/service.go:946 | block of UpdateWikiPage (name of the tag func not resolved) | YES: `return docEngine.UpdateChunks(ctx, cond, fields, indexName, datasetID)` absent at HEAD | 4572889e8 | not traced |
| internal/service/datasetartifact/service.go:963 | same block | YES: `docEngine.InsertChunks(ctx, []map...{fields}, ...)` absent at HEAD | 4572889e8 | not traced |
| internal/service/skill_indexer.go:928 | createIndex (HEAD :899) | NO: HEAD createIndex has the same `DropChunkStore(ctx, indexName, "skill")` at HEAD :927; base has it at base :927 too. Count-only duplicate | 22ea6f46d (count artifact) | n/a |

Base-present primitives with the same text at HEAD (lab divergence, not in range): handler/dataset.go:902 (HEAD :1090), chat_session.go:973 (HEAD :1006), chunk.go:1602/1719 (HEAD :1343/:1413), dataset/crud.go:991 (HEAD :1140), dataset/update.go:688/690 (HEAD :613/615), document_crud.go:549 (HEAD :499), document_parse.go (no primitive in range), wiki_refresh.go, memory.go, nlp/datasetnav.go, user_delete.go, ingestion/task/knowledge_compiler_wiring.go, writer.go lines already at base (:174, :663, :921, :1101, :1219, :1718, :1729, :1748, :1774 base-form, :2090). Not enumerated line by line; text match only.

`DropChunkStore` and `DeleteDocument`: no NEW call sites in range except the duplicate in skill_indexer.go:928. `engine/opengauss/document.go:70` is the DeleteDocument definition only.

Answer, 807b1c7c0 (`removeDroppedChunks` → `DeleteChunks`):
- Tag: doc_state.go:113 `apply` calls `u.removeDroppedChunks(ctx, r, dropped)`; doc_state.go:125 defines it; doc_state.go:130 calls `u.engine.DeleteChunks`. `apply` is called from ingestion_service.go:1416 (result != nil) and ingestion_service.go:1433 calls `e.docState.removeDroppedChunks` directly (result nil path). Both sit in `(*Ingestor).defaultRunDocumentTask` (tag ingestion_service.go:1320-1440).
- HEAD: `defaultRunDocumentTask` (HEAD ingestion_service.go:1374) returns at :1386-1387 `else if profile != nil { return e.runForkDocument(...) }` BEFORE the upstream finalizer. The upstream finalizer `e.docState.apply(ctx, result)` at HEAD :1440 therefore runs only for non-fork documents.
- Fork-profile documents at HEAD go to `runForkDocument` (HEAD fork_document.go:266), which calls `replayForkMetadata` (:293) and then `e.docState.apply(ctx, result)` (HEAD fork_document.go:298). So the fork path DOES reach `apply` at HEAD, but HEAD `apply` (HEAD doc_state.go:60-82) has no DeleteChunks and no removeDroppedChunks. The tag's chunk-delete lives only in the tag `apply` and the tag finalizer.
- Consequence if the tag's `apply` body is ported: fork documents reach `DeleteChunks` via fork_document.go:298, and the explicit nil-result call (tag :1433) stays in the upstream-only finalizer and is not reached by fork documents. A fork-profile dataset's DeleteChunks goes through fork_qdrant_router.go:192 to the bounded engine (`docengine.go:313` DeleteChunks, `:321` `assertTextWritable`, verified by read; the body of assertTextWritable not read).
- L23 purge: `removeDroppedChunks` is a re-parse tombstone, not a document delete. HEAD guards the re-parse entry (document_parse.go:436, document_reparse.go:39) with GuardForkDocuments before the run; whether `removeDroppedChunks` on fork documents would tombstone fork-owned rows is NOT VERIFIED (dropped ids come from `r.WrittenChunkIDs`, which for fork runs was not checked).

Family 1 summary: in-range NEW-by-path or NEW-by-text sites = 15 table rows (2 opengauss, 1 PutMany, 1 writer:262, 1 markerFilter, 1 idCopy text, 3 filter-variants, 1 wikiGraph, 1 doc_state removeDroppedChunks, 2 pipeline_executor closures, 1 pipeline deleteErr, 1 SwitchChunks, 1 insertChunksForBackground, 3 datasetartifact). Distinct commits: 079d05177, 72ea8b06d, 61a7f4ae1, 807b1c7c0, 4572889e8, fd2e83f30, 9e73e0ce7; 1 unresolved (writer:1188).

---

## Family 2 — L87 dataset_ids savers (dialog kb_ids, search_config.kb_ids, other stored dataset-id sets)

Status: PARTIAL. Not a complete enumeration. Checked: (a) diff `+` lines touching kb/dataset-id names in internal (listed; retrieval/agent args and nav-row lines only, no DAO save); (b) tag `git grep` for kb_ids/KbIDs/DatasetIDs/search_config writes; (c) the files added in range (305 entries, `d3/added_files.txt`) filtered for chat/search/agent/canvas/dify/memory/dataset/dao names, and a grep of those new files for kb-id write lines (none found). Not checked: Dify, memory, and agent canvas stored sets beyond name matches; `NewChatChannel*`/`aux_chat_failover` bodies only by name.

| tag file:line | enclosing func (tag) | NEW? | commit | HEAD RefuseMixed? |
|---|---|---|---|---|
| internal/service/chat.go:410 validateCreateDatasetIDs | validator (tag 410-456) | NO function-level: HEAD :412 has the same func | — | HEAD guard at chat.go:448 inside it; tag lacks the call |
| internal/service/chat.go:1201 validateRESTDatasetIDs | validator (tag 1201) | NO: HEAD :1185 same func | — | HEAD guard at chat.go:1219 inside it; tag lacks the call |
| internal/service/chat.go:603 kbIDsJSON write in buildCreateChatEntity (tag :592; HEAD :582) | same func | NO: base-present writer | — | writer lacks guard at tag; HEAD guard is in the validator called before it (INFERRED from call order, not traced) |
| internal/service/chat.go:1211 kbIDs JSON in validateRESTDatasetIDs | validator | NO: base-present | — | HEAD guard :1219 |
| internal/service/search.go:622 mergedConfig save in UpdateSearch (tag :572; HEAD :528) | UpdateSearch | NO: base-present writer | — | HEAD guard at search.go:584 inside UpdateSearch; tag lacks it |
| internal/service/search.go:667 `search_config` in GetDetail (tag :646) | read response, not a write | n/a | — | n/a |
| internal/service/chat_session.go:1753 `KBIDs: entity.JSONSlice{}` | not a dataset-id save of a set of user ids (empty set) | not verified | — | not traced |

Tag-only write files (new in range) with kb-id write lines: none found (grep of chat_channel_*.go, aux_chat_failover.go, dataset_access.go, agent/dsl/session.go, agent/canvas, dao/agent_session_dsl_migration.go, dao/knowledge_compile_status.go, service/datasetversion returned no hits).

Summary: no NEW dataset-id saver found at the tag in the checked surface. The tag's chat and search writers are base-present; HEAD's RefuseMixed calls (chat.go:448, :1219, search.go:584) are lab additions inside base-present validators/UpdateSearch. This is a lab divergence, not an in-range addition. Not verified: the complete DAO write enumeration for dify/memory/canvas stored sets.

---

## Family 3 — L31 parser-config writers (knowledgebase.parser_config, document.parser_config, parser_id)

Status: PARTIAL for the DAO write set (grep-based). Method: `git grep -E` over tag, HEAD and base for `(Update|Updates|UpdateByID|Save|Create|Model|Set|Where)(...parser_config|parser_id...)`, `"parser_config":`, and `ParserConfig:` / `ParserID:` struct-literal lines, non-test (`l31_tag.txt`, `l31_head.txt`, `l31_base.txt` in scratchpad).

| tag file:line | enclosing func (tag) | NEW? | commit | HEAD counterpart / fork route |
|---|---|---|---|---|
| internal/dao/ingestion_parser_config_migration.go:327 | startup migration (Update("parser_config")) | NO: HEAD :314, base :314 same | — | migration, not a fork path |
| internal/dao/migration.go:802 | migration | NO: HEAD :748, base :753 same | — | migration |
| internal/dao/parser_config_migration.go:134 | migration | NO: HEAD :134, base :134 same | — | migration |
| internal/service/document/document_apply_parser_config.go:169 (Updates map with parser_config, inside ApplyDatasetParserConfig, tag :38) | ApplyDatasetParserConfig | NO: HEAD :168 same text in same func (HEAD :37) | — | HEAD :42-47 routes fork datasets via `applyParserConfigRoute` to `applyForkDatasetParserConfig` BEFORE this write. Tag has no route call (tag ApplyDatasetParserConfig has no applyParserConfigRoute) |
| internal/service/document/document_apply_parser_config.go:181 (`ParserConfig: settings.config` in in-memory changedDocs literal, not a DB write) | same | NO by writer status (in-memory history value); HEAD counterpart not traced | — | n/a |
| internal/service/document/document_upload.go:463 and file2document.go:270 (struct literal `ParserConfig: parserConfig`) | upload / file2document funcs | NO by text: HEAD document_upload.go:500 and file2document.go:353 have the same text | — | not traced for fork route |
| internal/service/dataset/crud.go:305 `ParserConfig: entity.JSONMap(parserConfigMap)` | dataset create | text differs from HEAD crud.go:269 (`ParserConfig: parserConfig`); enclosing func at HEAD not verified | — | not verified |
| internal/service/dataset/metadata.go:59 (documentDAO.UpdateByID parser_config) and :168 (kbDAO.UpdateByID) | metadata func | NO: HEAD metadata.go:62 and :175 same text | — | fork route not traced |
| internal/service/document/document_parse.go:241/245 (`"parser_config": entity.JSONMap(merged)`) | parse func | NO: HEAD document_parse.go:263 same text | — | not traced |

Summary: no NEW DAO parser-config writer found by text in range. Differences are one statement in ApplyDatasetParserConfig (HEAD's fork route is a lab addition, not in the tag) and a changed literal in dataset/crud.go:305 (not verified). Not verified: complete writer enumeration for `Save()` of entity.Document / entity.Knowledgebase (struct-based writes not grepped for every field).

---

## Impact checked
- Family 1 answer relies on: git grep (tag/HEAD/base), diff hunk headers, `git show HEAD:/tag:` for doc_state.go and ingestion_service.go, `git grep` of `docState.` and `apply(ctx`. CodeGraph was not run on the tag (no index there); callers at tag are from grep, not codegraph.
- `assertTextWritable` body and `InsertChunks` body (docengine.go:85) not read in this pass; the refusal/fence behaviour is the lead's stated fact, verified only for the line numbers.
