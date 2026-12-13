# Review r1: X5 concurrent writers enumeration (rc650_x5_concurrent_writers_20261213.md)

Reviewer: codex gpt-6.1-terra high (profile: default), read-only, HEAD 5713261f04; every finding re-verified against
the code by the reviewer agent. Fixed shape: UNIT, VERDICT, REASON, EVIDENCE, SCOPE.

## Findings (reviewer-agent verification, written first)

### R-1 (Q1, row 3, F-1 SwitchChunks leg)
- UNIT: row 3 / F-1 (SwitchChunks)
- VERDICT: WRONG (no lease and no fork refusal is true; "writes fork source rows" is false)
- REASON: the path has no gate (ToggleDataset is `allowAll()` in this build; handler and service have no fork check),
  but the write cannot land on a fork dataset: SwitchChunks sends `newValue = {"id", "available_int"}` (two keys) and
  condition `{"id", "doc_id"}`. The router sends a fork-profile dataset to the bounded `qdrant.DocEngine`, whose
  `UpdateChunks` admits only a one-key `available_int` / pagerank value and refuses everything else with
  `unsupported(...)` before `assertTextWritable` and before any request. The availability shape also refuses `id`+`doc_id`
  together (shapeAvailability). Result: SwitchChunks on a fork dataset returns an error, writes no engine row, and
  `markWikiDirty` is not reached. `beginChunkSwitchEE` is the !ee stub (nil finish, no history write).
- EVIDENCE: internal/router/router.go:374 (`ToggleDataset()`), internal/router/stub.go:52 (`allowAll()`),
  router.go:447 (route), internal/handler/chunk.go:333-375 (no gate), internal/service/chunk/chunk.go:1400-1411
  (write shape), internal/engine/fork_qdrant_router.go:100-120, 175-184 (fork profile -> bounded),
  internal/engine/qdrant/docengine.go:606-642 (shape switch, default -> unsupported), :240-241 (id+doc_id refused for
  non-delete shapes), internal/service/chunk/stub.go:59-63. VERIFIED (code read; not executed).
- SCOPE: row 3 "Overlap" -> "NO for fork datasets: the bounded engine refuses the write shape (engine refusal, not a
  route refusal; an API 500, not a fork refusal message)"; F-1 narrowed to RemoveChunks. A route-level refusal for
  SwitchChunks is a UX/consistency question, not a concurrency one.

### R-2 (Q1, row 4, F-1 RemoveChunks leg)
- UNIT: row 4 / F-1 (RemoveChunks)
- VERDICT: CONFIRMED
- REASON: no middleware gate (same group, `allowAll()`), handler only binds the body, service checks only
  ownership/permission; the delete shapes `{id:[...], doc_id:D}` and `{doc_id:D}` are both admitted by the bounded
  engine's shapeDelete, so the delete reaches the fork source rows of D with no forkrun lease. It also bumps the
  wiki dirty revision (markWikiDirty -> MarkWikiDocumentDirty, `row.Revision++`) and writes chunk stats/tombstones.
  The route is router.go:458 (the doc cites only :447, SwitchChunks' route).
- EVIDENCE: internal/router/router.go:458, internal/handler/chunk.go:622-655, internal/service/chunk/chunk.go:1784-1878
  (condition :1813-1831, DeleteChunks :1834, markWikiDirty :1875), internal/engine/qdrant/docengine.go:179-249
  (shapeDelete admits id list + doc_id, :238-241), :315-341, internal/ingestion/knowledge_compile/wiki_dirty.go:102-158
  (Revision++ at :139). VERIFIED.
- SCOPE: row 4 cells "Writer" (add route router.go:458) and "Store and rows" (add: dirty-row revision bump, chunk
  stats, tombstones).

### R-3 (Q2, row 6, F-2 enabled leg)
- UNIT: row 6 / F-2
- VERDICT: CONFIRMED
- REASON: `CheckReset` is the only assignment of `effects.guard` (fork_document_update.go:307) and is reached only
  from `Precheck` for a `StepReset` (forksettings/document.go:364-368). `enabled` creates no plan step: the plan
  builder adds steps only for parser_config (StepWriteConfig + StepEnrichmentTrigger), pipeline_id (StepReset),
  chunk_method, and the OCR/template reset. With guard == nil, `Guard.Context` returns the request ctx
  (purge.go:623-628), so `updateDocumentStatusOnly` writes the doc status row, the bounded-store availability of D's
  chunks (supported shape `{id:[...]}` + `{available_int}`) and the vision points with no run lease. The code
  comment "Under the reset's lease" (fork_document_update.go:202-204) describes the reset case only.
- EVIDENCE: internal/service/document/fork_document_update.go:198-212, :298-308; internal/forksettings/document.go:540-587;
  internal/ingestion/forkrun/purge.go:619-628; internal/service/document/document_parse.go:1121-1153;
  internal/service/document/wiki_refresh.go:41-62 (id-list update, supported by docengine.go:617-626). VERIFIED.
- SCOPE: row 6 as written; add to "Store and rows": the compile status event (publishKnowledgeCompileStatusChange,
  document_parse.go:1152).

### R-4 (Q2, row 7, BeforeWrites rename)
- UNIT: row 7 / F-2 rename leg
- VERDICT: WRONG (rename chunk write); CONFIRMED (metadata leg and nil-guard ctx)
- REASON: on a fork dataset the rename never writes chunks. `checkRename` probes `DocumentChunksIndexed`; indexed
  chunks -> `errRenameIndexed` refusal before any write; not indexed -> `sqlOnly = true`, and `applyDocumentRename`
  returns after the SQL writes (document row name and file name). The bounded `UpdateChunks` would refuse the
  `docnm_kwd/title_tks/title_sm_tks` value anyway. What remains unfenced is: the document-row and file-row name write,
  and a check/use window (probe says "no indexed chunks", a run then inserts chunks carrying the old name, the
  SQL-only rename then lands). The metadata leg is as the doc says (doc_metadata_<D> lock only). BeforeWrites'
  comment states the request ctx is intended when no reset holds a lease (fork_document_update.go:543-546).
- EVIDENCE: internal/service/document/fork_document_update.go:173-180 (checkRename before writes), :547-558;
  internal/service/document/document_dataset_update.go:1023-1053 (checkRename), :1148-1166 (sqlOnly return),
  :1183-1193 (chunk write unreachable for fork); internal/engine/qdrant/docengine.go:640-641. VERIFIED; the
  check/use window consequence is SUSPECTED (not traced into the run's name read).
- SCOPE: row 7 "Store and rows" -> "metadata store doc_id=D; document row and file row name (SQL)"; row 7
  "Overlap" rename -> "YES on the SQL name rows; source chunks NOT written (refused when indexed, SQL-only otherwise);
  check/use window vs a run inserting chunks"; F-2's last sentence ("rename ... unfenced" chunk writes) corrected.

### R-5 (Q3, row 5, F-3)
- UNIT: row 5 / F-3
- VERDICT: CONFIRMED
- REASON: no gate on route (group middleware `allowAll()`), handler (no fork/guard/lease call between :518 and the
  service call), or service (permission and ownership only). The availability write uses the supported
  `{id:[...]}`/`{available_int}` shape and the search `{doc_id:[D]}` is admitted by the bounded engine, so the
  writes land on the fork source rows; vision points follow (SetVisionDocAvailability :163). The service comment cites
  the fork's own document_api.py:2192-2222, i.e. this route is the fork's status route on fork datasets.
- EVIDENCE: internal/router/router.go:374, :391; internal/handler/document.go:518-573; internal/service/document/
  document_dataset_update.go:41-170; internal/service/document/wiki_refresh.go:41-108; internal/engine/fork_qdrant_router.go:257-271;
  internal/engine/qdrant/docengine.go:385-405. VERIFIED.
- SCOPE: row 5 path prefix (`internal/service/document/document_dataset_update.go`); add the revert path's second
  SetVisionDocAvailability caller (document_dataset_update.go:258, revertStatusToggle) to row 25.

### R-6 (Q5, lock facts line 29, row 21, F-4)
- UNIT: lock fact "Revision is bumped only by ... clearParseResults" (doc line 29), row 21, F-4
- VERDICT: WRONG (the run-does-not-bump part of F-4 stands)
- REASON: two other revision writers exist. (a) `bumpDocumentWikiDirty` is also called by document delete
  (document_crud.go:634, :641). (b) `markWikiDocumentDirty` increments an existing row's revision (`row.Revision++`)
  and is reached from the chunk service (`markWikiDirty`, chunk.go:2305: RemoveChunks :1875, SwitchChunks :1427 for
  non-fork datasets, chunk edits) and from wiki_refresh.go:271 (`markDocumentWikiDirty`, 0 callers per codegraph and
  grep). No fork-run caller of any of them was found, so "the run does not bump the revision" holds.
- EVIDENCE: internal/service/document/document_crud.go:634, :641; internal/service/document/document_parse.go:488,
  :546, :562-567; internal/ingestion/knowledge_compile/wiki_dirty.go:84-158 (:139); internal/service/chunk/chunk.go:2298-2309;
  `codegraph callers MarkWikiDocumentDirty` (non-test: chunk.go:2305, wiki_refresh.go:271), `codegraph callers
  markDocumentWikiDirty` (0). VERIFIED (Codex reached the same verdict independently).
- SCOPE: lock-facts bullet at doc line 29; row 21 "Overlap" reason; F-4 wording.

### R-7 (Q5, missing writer: no-reset fork PATCH config write)
- UNIT: rows 6-7 family (missing row)
- VERDICT: INCOMPLETE
- REASON: `WriteParserConfig` runs on `e.guard.Context(e.ctx)`, the same nil-guard ctx as rows 6-7. A parser_config
  PATCH that triggers no reset (no OCR override / template-group change, no chunk_method/pipeline) writes D's fork
  config row and, for enrichment keys, `MarkEnrichmentDue`, with no run lease. The comment states this is intended
  ("whatever its run state"), but the row belongs in the enumeration.
- EVIDENCE: internal/service/document/fork_document_update.go:516-540; internal/forksettings/document.go:540-587
  (StepWriteConfig without StepReset). VERIFIED.
- SCOPE: new row: fork PATCH config write (fork document config row, enrichment-due marker), fence = row lock in
  UpdateDocumentConfig tx only, same key NO, overlap YES (consequence for a run that read the config at start: INFERRED).

### R-8 (Q5, missing writer: ingest cancel path)
- UNIT: rows 16 / 17 family (missing row)
- VERDICT: INCOMPLETE
- REASON: the ingest route's cancel branch runs on a document whose parse is RUNNING (CancelDocParse refuses
  otherwise) and then writes the document row (`progress: 0`, `restored_version: nil`) and, when the request carries
  `enable_vision_rag`, the fork config (`applyForkVisionToggle`), with no guard and no lease. The completed-document
  `toggleOnly` step (:200, :245-249) also writes the config with no guard, but only for COMPLETED tasks.
- EVIDENCE: internal/service/document/document_ingest.go:189-201, :245-249, :265-291;
  internal/service/document/fork_document_update.go:672-693. VERIFIED (code read); harm INFERRED.
- SCOPE: new row (ingest cancel: doc row progress/restored_version, fork config enable_vision_rag; fence NONE;
  overlap YES by construction); row 16 split by branch (delete: forkrun_<D> via PrepareForkReparseWith; cancel and
  toggleOnly: none).

### R-9 (Q5, missing writer: fork dataset PATCH pagerank and vision converge)
- UNIT: missing row (dataset-scoped writers)
- VERDICT: INCOMPLETE
- REASON: the fork dataset PATCH calls `writeDatasetPagerankChunks`; the bounded engine admits the dataset-wide
  `{kb_id}` + `{pagerank_fea}` and `{exists}` + `{remove}` shapes, so it writes every source row of the dataset,
  D's included, with no run lease. The same commit point submits the vision converge (`submitForkVisionConverge`),
  a dataset-scoped vision writer this review did not trace (SUSPECTED writer of D's vision points).
- EVIDENCE: internal/service/dataset/fork_routes.go:806-816; internal/service/dataset/update.go:709-716;
  internal/engine/qdrant/docengine.go:627-639. VERIFIED for pagerank (Codex found it independently); converge SUSPECTED.
- SCOPE: new rows (dataset PATCH pagerank; dataset vision converge).

### R-10 (Q4 Could-not-settle, items 1-7)
- UNIT: Q4.1 (row 13) - VERDICT: CONFIRMED UNFENCED, READ. `DeleteTx` defers `forkGuard.Release()` and returns before
  the admin caller runs `CleanupUserExternal`, so `deleteExternalData` (incl. DeleteChunks :587) runs outside the
  guard. By then the profile rows are deleted, so the router sends that delete to the upstream store, and the fork
  rows were already dropped in preStage (DropChunkStore). EVIDENCE: internal/service/user_delete.go:153-185 (:164-166),
  :228-252, :267-270; internal/admin/service.go:328-334. SCOPE: row 13 fence/overlap cells.
- UNIT: Q4.2 - READ. deleteDocumentFull: only non-test caller `deleteDocuments` (document_crud.go:331; Codex also
  lists DeleteDocument :236); defaultRunDocumentTask: method value assigned in NewIngestor (ingestion_service.go:272),
  invoked via runTask -> runDocumentTask (:1061); purgeDocumentAt: only `PurgeDocument` (purge.go:98). Correction
  (Codex): purgeDocumentAt does NOT take the lease itself; it inherits it from its callers (runner, Guard.Purge,
  purge sweep). SCOPE: Could-not-settle item 2, row 19 wording.
- UNIT: Q4.3 (row 16) - READ. The WithGuard at document_ingest.go:239 is the guard from `PrepareForkReparseWith`
  (GuardDocumentsByID, same as row 15), and only on the `req.Delete` branch; see R-8 for the unguarded branches.
- UNIT: Q4.4 (row 24) - WRONG row, READ. The feedback write is `UpdateChunks({id: chunkID}, {pagerank_fea})`; the
  bounded engine admits pagerank only with condition exactly `{kb_id}` and refuses this shape. No fork write lands.
  EVIDENCE: internal/service/chat_session.go:1012-1016; internal/engine/qdrant/docengine.go:627-631. SCOPE: row 24
  overlap -> NO (engine refusal).
- UNIT: Q4.5 (row 23) - READ. Only non-test calls: consumer.go:2122 (UpsertDoc, in upsertNavLocked) and :2144
  (RemoveDoc, in removeNavLocked), both inside withWriteLock (:443-450). Doc cites :2117/:2142 (function heads).
- UNIT: Q4.6 (row 26) - UNRESOLVED. CANONICAL.md:55 puts mutation in a Go applier; no full sidecar writer sweep done.
- UNIT: Q4.7 - UNRESOLVED (static review only; nothing executed).

## Findings from Codex not covered above (reviewer-agent spot-checked)

### C-1 Missing writer: document structure-graph delete
- UNIT: missing row; VERDICT: INCOMPLETE
- REASON: `DELETE /datasets/:id/documents/:doc/structure/graph` searches D's compiled graph rows and deletes them via
  the compile engine, without the run lease or the consumer's dataset claim lock.
- EVIDENCE: internal/router/router.go:462; internal/handler/dataset_artifact.go:815 (Codex);
  internal/service/datasetartifact/service.go:1679-1708. Route and service VERIFIED by reviewer; absence of a fork
  refusal in the handler is Codex-VERIFIED only.
- SCOPE: new row (api, compile-store graph rows of D, fence NONE, overlap YES with the consumer/X6 writers).

### C-2 Missing writers: batch metadata routes and connector sync
- UNIT: missing rows; VERDICT: INCOMPLETE
- REASON: `POST /metadata/update` and `PATCH /documents/metadatas` (router.go:463-464) patch/delete D's metadata
  under `doc_metadata_<D>` only (document_metadata.go:711, :874-879). Connector sync updates D's document row and
  metadata (`writeSyncMetadata` -> SetDocumentMetadata) outside the run lease.
- EVIDENCE: internal/router/router.go:463-464; internal/service/document/document_metadata.go:686, :711, :874-879;
  internal/service/document/sync_document.go:245-290, :421-428. Routes and lock calls VERIFIED by reviewer; the
  sync path's lock set (process-local parse lock) is Codex-VERIFIED only.
- SCOPE: new rows for batch metadata and connector sync.

### C-3 Row 7 metadata claim: run's purge deletes metadata without the metadata lock
- UNIT: row 7 metadata overlap cell; VERDICT: INCOMPLETE
- REASON: the run's prior-output purge (runner -> PurgeDocument -> purgeDocumentAt) calls
  `Engine.DeleteMetadata({id: D})` with no `doc_metadata_<D>` lock, so the metadata lock serializes a PATCH only
  against replayForkMetadata, not against the run's metadata delete.
- EVIDENCE: internal/ingestion/forkrun/runner.go:420-438; internal/ingestion/forkrun/purge.go:204-212;
  internal/ingestion/service/doc_state.go:344-348. VERIFIED.
- SCOPE: row 7 "Overlap" metadata cell; row 17 run writes (add the purge's metadata delete).

## Disagreement with Codex (resolved by code)
- Codex marked F-1 CONFIRMED for both SwitchChunks and RemoveChunks. The reviewer agent holds R-1: SwitchChunks'
  two-key value `{id, available_int}` hits the bounded engine's default `unsupported` case (docengine.go:617, :640-641)
  before any request. Codex applied the same shape argument to the rename (row 7) and feedback (row 24) but not to
  SwitchChunks. RemoveChunks stands.

## Minor citation fixes (no verdict change)
- Row 3/4: routes are router.go:447 (SwitchChunks) and :458 (RemoveChunks); handler RemoveChunks is chunk.go:622.
- Row 5/6/7 paths are under `internal/service/document/`, chunk paths under `internal/service/chunk/`.
- Row 25: add the third SetVisionDocAvailability caller, document_dataset_update.go:258 (revertStatusToggle).

## Overall verdict: ACCEPT-WITH-EDITS
F-2, F-3 and RemoveChunks (F-1) stand and are the actionable gaps. The document is not usable for the X5/X6 briefs
until it is edited: row 3 (SwitchChunks) and row 24 (feedback) flip to NO (engine shape refusal); row 7's chunk-rename
overlap is removed (SQL name rows only); the dirty-revision lock fact is corrected; and the missing writers are added
(R-7 no-reset config write, R-8 ingest cancel/toggle, R-9 dataset pagerank and vision converge, C-1 graph delete,
C-2 batch metadata and connector sync, C-3 the run's own metadata delete). Codex's own verdict was REJECT on the same
facts; the reviewer agent rates the defects as row edits and additions to an otherwise correct structure, hence
ACCEPT-WITH-EDITS. A re-review after the edits can be regular tier on the changed rows only.

## Impact checked
- Codex (gpt-6.1-terra, high, read-only, HEAD 5713261f04): codegraph index initialized and current; `codegraph
  callers`/`node` on SwitchChunks, RemoveChunks, BatchUpdateDocumentStatus, runForkDocument, defaultRunDocumentTask,
  DeleteChunks, UpdateChunks, InsertChunks, SetVisionDocAvailability, SetDocumentMetadata, UpdateMetadata,
  DeleteMetadata, DeleteMetadataKeys, deleteDocumentFull, purgeDocumentAt, nav UpsertDoc/RemoveDoc,
  BumpWikiDocumentDirtyRevision, MarkWikiDocumentDirty; Serena find_referencing_symbols on the engine interfaces, the
  nav interface and the ingestion callback (found stripSources as an extra UpdateChunks site). Tree unchanged after
  the run (`git status --short` identical; .serena/project.yml md5 26876eb1... unchanged).
- Reviewer agent: `codegraph callers` on SetVisionDocAvailability, DeleteChunks, UpdateChunks, MarkWikiDocumentDirty,
  MarkWikiDocumentDirtyNow, markDocumentWikiDirty, writeDatasetPagerankChunks, deleteDocumentFull,
  defaultRunDocumentTask, purgeDocumentAt, UpsertDoc, RemoveDoc; literal grep for TextWriteFence, dirty-bump call
  sites and nav call sites; direct reads of every cited span. Serena not run by the reviewer agent.
- Not covered: InsertChunks callers were not re-enumerated by the reviewer agent (bounded InsertChunks is
  unconditionally `unsupported`, docengine.go:87-89, so no fork source row is inserted through the engine
  interface); memory.go and pipeline_executor.go engine writes were judged out of D's fork rows without a full trace.
