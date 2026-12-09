## Impact checked

- Reviewer: codex gpt-6.2-sol (profile: default), Codex app binary 0.175.0, `-s read-only`, `-C /home/jo/rf/ragflow_go-wp17`,
  exit 0, 354k tokens. The lead agent re-checked every finding at T3 (status column below).
- CodeGraph was run on the main checkout `/home/jo/rf/ragflow_go` (pre-merge index). Codex ran `codegraph impact
  UpdateDatasetDocument` and scripted `codegraph callers <sym> --file <path>` loops over the changed symbols of every
  remerge hunk (log lines 1268, 1699, 13269). Symbols that only upstream added are absent from the index. Codex read
  those at their T3 call sites. The lead agent re-ran callers for `validateDatasetDocumentUpdate` (only caller
  `UpdateDatasetDocument`), `ensureSyncDocumentPostWrite` (only caller `Upsert`) and `UpdateChunk` (handler and
  service entries).
- Symbol groups Codex covered, with their callers and readers:
  - chat, ask and bot: `AskService.run`, `NewBotService`, `ChatbotCompletion`, `AsyncChat`, `AsyncChatSolo`,
    `updateChatREST`, `resolveCreateLLMID`, `resolveRESTLLMID`, `validateRESTDatasetIDs`;
  - channel and citation: the channel REST stream, `citationStreamFilter`, `replaceStandaloneRefCitations`,
    `InsertCitations`;
  - chunk writes: `UpdateChunk`, `AddChunk`, `Precheck*Chunk`, `storeChunkImage`, `restoreChunkImage`,
    `removeChunkImage`, `refuseForkChunkWrite`;
  - dataset: `DeleteDatasets`, `deleteDataset`, `SearchDatasets`, the artifact `compiledSearchEngine`;
  - document PATCH: `UpdateDatasetDocument`, `validateDatasetDocumentUpdate`, `ApplyDatasetParserConfig`;
  - metadata and ingest: `BatchUpdateDocumentMetadatas`, `patchDocumentMetadata`, `replaceDocumentMetadata`,
    `Ingest`;
  - document delete, upload and folders: `deleteDocumentFull`, `deleteDocRecordWithCounters`, `insertDocumentTx`,
    `UploadLocalDocuments`, `UploadEmptyDocument`, `ensureKBFolder`, `newAFileFromKB`, `addFileFromKB`;
  - sync: `Upsert`, `insertSyncDocument`, `updateSyncDocument`, `ensureSyncDocumentPostWrite`;
  - file service: `UploadFile`, folder create and move, file delete;
  - retrieval and query: `nlp.Search`, `selectsVectorColumn`, `InitQueryBuilder`, `NewQueryBuilder`,
    `Synonym.Lookup`, `MarkCompletedIfGeneration`;
  - user delete: `DeleteTx`, `preStage`, `preStageExternal`, `backends`, `deleteDatabaseRows`.
- Codex reviewed 101 paths and 342 remerge hunks. The lead agent read the remerge hunks of `document_dataset_update.go`,
  `document_metadata.go`, `citation.go`, `synonym.go`, `ask_service.go`, `dataset/search.go`, `nlp/retrieval.go`,
  `chunk/chunk.go`, `document_upload.go`, `document_crud.go`, `document_ingest.go`,
  `document_apply_parser_config.go`, `sync_document.go`, `dataset/crud.go`, `dataset/service.go`,
  `datasetartifact/service.go`, `file_upload.go`, `chat.go`, `agent.go`, `chat_pipeline.go`, `bot.go`,
  `query_builder.go`, `ingestion_task_service.go` and `user_delete.go`. It did not read the conflicted
  `chat_channel.go`, `chat_session.go`, `file_folder.go` or `file_delete.go` itself; for those it relies on Codex.

## Named question (08e Q3, `document_dataset_update_test.go:156`)

**Answer: the merged production code matches the lab form that the test pins.** VERIFIED at T3 by Codex and by the lead
agent.

- Against the tag, the only change in the test file is this assertion (`git diff 43ee1ef65 -- <file>`: +3/-1, at
  `:156-161`). It expects `CodeDataError` with the text "not supported yet".
- `UpdateDatasetDocument` calls `validateDatasetDocumentUpdate` at `document_dataset_update.go:277`. That is before
  the fork guard (`:283`), before any parser or config write, and before the tag's file-family check ("does not
  support", `:401`).
- Inside the validator, these checks run before the visual/presentation check: the modifiable check, the null-name
  refusal, `fieldErrors`, the immutable fields and the name validation (`:608-636`). The test renames within the same
  extension, so none of them answers first.
- For `chunk_method` cells, the lab's visual/presentation check (`:647-649`) answers before the tag's registry check
  (`:650-657`, "unknown builtin parser_id: %s", the same text as the tag's `:555`).
- For `parser_id` cells (`ParseModeBuiltIn` = 1, `internal/service/parser_mode.go:14`), the check at `:665-678`
  answers "not supported yet".
- `isPresentationFile` (`:734-740`) covers `.pptx` and `.pages`; the png fixture is stored with `type=visual`. That
  gives "not supported yet" in all 12 cells, with no write.
- `validDocumentChunkMethods` is gone from `internal/` at T3; HEAD had it at `72032afa8:…:803,1060-1062`.
- Recorded consequences, not defects (L34 / U14 list):
  - an unknown `chunk_method` on a visual or presentation document answers "not supported yet";
  - the comparison at `:647` is untrimmed, as at HEAD (`72032afa8:…:557`), so a padded `" picture "` on a visual
    document is refused, where the registry would accept it trimmed;
  - a null `chunk_method` passes, as at HEAD (the tag refuses it).
- Codex adds a pre-existing side note, outside the matrix: a fork-profile PATCH that carries only the Go-only
  `parser_id` field can still apply its other fields, because the fork's request model ignores `parser_id`.

## Findings

Shape: UNIT | VERDICT | TAG | REASON | EVIDENCE | SCOPE | STATUS (VERIFIED = re-checked at T3 by the lead agent;
CODEX-ONLY = not re-checked).

1. S1 | High (Codex: High) | UPSTREAM-OWN | A connector sync with `auto_parse` on a changed
   source clears the prior parse and publishes the new source, and only afterwards checks the connector owner's
   dataset `run` permission. A denied run leaves the document cleared and unparsed. | `sync_document.go:264-300`
   (publish inside `StartParseDocuments`); `document_parse.go:180-200` (clear, then `opts.Publish`, then
   `IngestDocuments`); `document_ingest.go:61` (`CheckDocumentWrite(… OperationRun …)`). The tag has the same order
   (`43ee1ef65` `document_parse.go:154,160`, `document_ingest.go:60`). HEAD's `IngestDocuments` had no check
   (`72032afa8:document_ingest.go:21-28`); HEAD's run check sat only on the HTTP `Ingest` route (`:77`). | Connector
   auto-parse authorization: move the run check before the clear. This is a bug-register entry, not a merge fix. |
   VERIFIED (ordering). Reach SUSPECTED, not executed. In `!ee`, `OperationRun` is a dataset read
   (`internal/permission/policy.go:742`), so a connector owner who has lost read access to a team dataset (removed
   from the tenant) would hit it, and the sync writes before the check carry no permission check.

2. S1 | Medium (Codex: Medium) | UPSTREAM-OWN | The resolution took the tag's form over HEAD's correct one:
   `onToolDelta` declares `var inThink bool` inside the callback, so the flag is false on every delta. The tool path
   sends reasoning in separate callbacks, so reasoning text goes out as `Answer`, and the TTS synthesizes it. |
   `chat_pipeline.go:1473-1530` (T3); reasoning is sent per callback at `internal/entity/models/chat_tools.go:308-319`;
   TTS on every answer delta at `chat_pipeline.go:1438-1441`. HEAD `72032afa8:chat_pipeline.go:1225-1226` and base
   `db1cd5929:…:1177-1178` declare `inThink` outside the callback; the tag `43ee1ef65:…:1433-1434` declares it inside. |
   Hoist `inThink` to the stream scope and reset it in the failover retry closure (`:1554-1557`, next to
   `thinkState`); add a streaming test with tools, reasoning and TTS. | VERIFIED

3. S1 | Medium (Codex: Medium) | MERGE-INTRODUCED | Upsert decides "content unchanged" outside the parse lock (`:97`). The name
   re-align that DS added under the lock (`ensureSyncDocumentPostWrite`) re-reads the row but does not re-check the
   hash. So an older revision that a newer revision overtook between the check and the lock renames the document,
   and its linked file, back to the old name. | T3 `sync_document.go:93-101` (hash check, unlocked);
   `:435-448` (locked re-read, rename to the caller's `filename` with no `ContentHash` re-check); `:488-500`
   (linked-file update writes the re-read row's name). HEAD had no rename on this path (`72032afa8:sync_document.go:416-425`). The tag serialized
   the whole Upsert with `acquireSyncDocumentLock` (`43ee1ef65:…:80-103`), which the lab deleted
   (`go_lab_rebase_prompt.md:2786-2788`; that record leaves "concurrent revision acks" open). The sync runner's queue
   runs batches concurrently (`internal/syncer/sync_runner.go:325`). | `ensureSyncDocumentPostWrite`: skip the
   rename (and the file and metadata writes) when the re-read `ContentHash` no longer equals the caller's hash; add an
   interleaving pin. The stale metadata write on this path predates the merge (HEAD). | VERIFIED (code path). Reach
   needs two in-flight revisions of one document ID: SUSPECTED, not observed.

4. S1 | Medium (Codex: Medium) | MERGE-INTRODUCED | The R03 "delete the replaced image only when the key changes" compares image-id strings
   (`replacedImageID != newImageID`), not object names. If the stored `img_id` is the unprefixed form that
   `chunkversion.ImageObjectName` accepts and the new bytes hash to the same key, the code deletes the object the
   chunk now references. | `chunk.go:1644` (new id `"<kb>-<objectKey>"`), `:1748-1749` (string compare, then
   `removeChunkImage(ImageObjectName(kb, replacedImageID))`); `internal/service/chunkversion/image.go:24-30`
   (unprefixed ids accepted); ruling `go_lab_rebase_prompt.md:4837-4841` ("only when the key changes"). |
   Compare `ImageObjectName(kb, replacedImageID)` with `objectKey`. | VERIFIED (mechanism). Reach SUSPECTED: no
   writer of an unprefixed `<chunk>-<hash>` `img_id` found at T3 (`chunk.go:1644,2224`; the ingestion chunker goes
   through `ImageUploader`).

5. S1 | Low (Codex: Low) | UPSTREAM-OWN | With citations off, the stream filter can split a URL so that `ref=12` arrives without
   its URL context and is stripped. | `citation.go:488-503` (`citationStreamFilter.write`: a tail ending in `?` does
   not match `citationStreamTailPattern`, so the URL prefix is emitted); `:119-137` (the URL guard only sees the
   current buffer). The tag behaves the same; HEAD did not strip unbracketed `ref=` at all. | Citation stream
   buffering, plus a split-URL test. Bug register. | VERIFIED by reading (not executed).

6. S1 | Low (Codex: Low) | MERGE-INTRODUCED | `TestAddChunkRestoresAfterTheRequestContextEnds` now accepts any error and checks
   only that the object is absent at the end. It no longer proves that a write happened and the restore removed it.
   | T3 `chunk/chunk_image_restore_test.go:273-286`. HEAD `:279-284` required "insert refused". After the C26 move to
   `onDerive` (`:121`, "after the image store"), the error is the cancellation, so the text check had to go, but
   nothing replaced it. | Add `fs.puts == 1` (and `fs.removes == 1`) to the test. | VERIFIED. Codex's wording
   "passes on an early error before any image write" overstates it: `onDerive` runs after the store.

## Verified clean (lead agent at T3; not findings)

- `document_metadata.go`: `replaceDocumentMetadata` keeps the lab lock, `documentMetadataScope` and lease check, and
  takes the tag's `writeDocumentMetadataSnapshot`. `BatchUpdateDocumentMetadatas` keeps the per-document lock
  re-read (HEAD) and takes the tag's `failed++`, version changes and partial-failure error (`:877-930`).
  `patchDocumentMetadata` gained the lease check (C13-b, ruling). RC-564/Q7 is recorded.
- `ask_service.go`: the tag's `compliance.ValidateQuestion` runs before the lab's embedding-binding phase.
- `dataset/search.go`: the fork branch returns before the tag's `ListReadableDocumentIDs`. In `!ee` no policy
  implements `documentReadScope`, so the fallback loop (`internal/permission/query_scope.go:137-175`) asks
  `communityPolicy.QueryScope` for a document scope. For a document under a dataset, that is a dataset read check with
  no per-document filter (`policy.go:185-190`). So the only extra the fork branch skips is `status = valid`, and the
  fork route's `AccessibleE` covers the dataset check. The dataset access check (`LoadAuthorizedKBs`) runs before the branch.
  Recorded at `go_lab_rebase_prompt.md:3312-3329`.
- `nlp/retrieval.go`: `selectsVectorColumn` carries the tag's OpenSearch and OpenGauss engines; the fork import is
  kept beside the tag's `observability` and `permission` imports.
- `synonym.go`: the tag's `alphaOnlyRe` with the lab's WordNet order (F-Q-20).
- `query_builder.go`: `^10/^5` on both builders (DB ruling).
- `chat.go`: `llmSettingModelType` → the tag's `imageCapableLLMSetting` (C36; it also maps `vision`).
  `preserveServerLLMSetting` dropped: the PUT path runs `mergePutLLMSetting` (`:1006-1008`), which keeps every stored
  key the PUT does not name, `failover_llm_ids` included. `RefuseMixed` stays after the access checks.
- `bot.go` / `bot_completion.go`: the fork guard moved onto `BotService` (`:323-326`); the chat pipeline keeps its own
  (`:424-433`).
- `chat_pipeline.go` plain path: the failover retry resets `thinkState` and `plain.state`, and `canRetry` checks both
  accumulators; the non-stream tool path keeps `RemoveReasoningContent`.
- `document_upload.go`: `UploadLocalDocuments` keeps `docToRawMap(doc, forkConfig)` and the tag's version
  changes; `UploadEmptyDocument` keeps the fork duplicate-name refusal and the tag's state sink and version record;
  DK owner normalization runs after the knowledgebase transaction.
- `document_crud.go`: `recordDocumentRemovalEE` before `forkGuard.Purge()`; file mappings deleted first (DA);
  the tag's parked states in `insertDocumentTx`.
- `document_ingest.go`: the tag's `restored_version: nil` is on both the cancel path and the run path (`:282,314`).
- `dataset/crud.go`: the tag's `DeleteDatasetTx` and `CleanupDatasetExternal` split has no other caller in the tag
  (`43ee1ef65:crud.go:504`, its own `DeleteDatasets`). The lab's `deleteDataset` carries the tag's stop phase (now for
  datasets without a fork profile only), the ingestion-task lock and delete (L18 order), and the `doc_id` task
  delete (`:808,813`). Lock order belongs to unit A.
- `file_upload.go`, `file_folder.go`: the owner-grant removal follows the tag's `a4b05638c`; at T3 no file or
  folder grant remains, as in the tag.
- `chunk.go` image lifecycle: the tag's "a removed picture keeps its object for version restore" is replaced by
  delete after the index update. Ruling R03/DC (`go_lab_rebase_prompt.md:4837-4841`) drops the tag's side. See F4
  for the key comparison.
- `sync_document.go`: `cleanupPreviewArtifacts` stays in the update publish (`:279`).
- `datasetartifact/service.go`, `dataset/service.go`, `agent.go`, `ingestion_task_service.go`: mechanical unions.
- Gate row 11 (`TestBatchUpdateDocumentStatusRetainsPartialFailure` removed) is open with the lead and is not
  re-raised here.

## Tests touched

None run (read-only review; the gates are recorded green on T2). Pins proposed: F2 (a tool stream with reasoning
and TTS), F3 (an unchanged-hash sync overtaken by a newer revision), F4 (an image replace with identical bytes on an
unprefixed id), F6 (`puts`/`removes` assertions).

## Worktree state after the review

`git -C /home/jo/rf/ragflow_go-wp17 diff --quiet` → rc 0; `write-tree` → `3e38ece769197c678821e66a28105d976cd41188`
(T3, unchanged). `git status --short`: the staged merge entries plus two untracked index directories (`.codegraph/`,
`.serena/`). No modified or new worktree file.

## Verdict

**ACCEPT-WITH-FIXES** (Codex's own verdict: REVISE). The named question holds.

- Fixes in the merge's scope: F2 (restore HEAD's tool-stream `inThink` state) and F3 (a hash re-check under the
  lock). F4 and F6 are small local fixes.
- The High finding, F1, is UPSTREAM-OWN. The tag ships it, the resolution did not cause it, and its fix belongs to the
  connector auto-parse path. It goes to the bug register with F5, so it does not block the merge. That is why this
  verdict differs from Codex's REVISE.
