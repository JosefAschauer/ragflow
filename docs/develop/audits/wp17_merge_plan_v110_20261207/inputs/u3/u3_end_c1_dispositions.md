# U3 end, unit C1: dispositions (implementer, 2026-12-09)

Brief: `u3_end_c1_brief.md`. Edit site: worktree `/home/jo/rf/ragflow_go-wp17` (T2 `01ed56d39`). "doc" =
`docs/develop/go_lab_rebase_prompt.md` in that worktree, final file; "rb:" = line of the `a8806fc13` blob (= the
pre-edit T2 doc). Code citations are T2 lines (`git show 01ed56d39:<path>`; the worktree files equal T2).

Status: DONE.

## Table 1: R01-R43

| R | disposition | where | T2 evidence | note |
|---|---|---|---|---|
| R01 | WRITTEN | doc:1355-1367 (L24 user delete), doc:4620-4623 (L104), doc:4796-4797 (L108) | `internal/service/user_delete.go:266-272` (post-commit warning), `:440-441`, `:485-486` (`Remove` error returned), `:651-653` (fork targets need engine and storage, pre-stage); `TestDeleteUserStopsOnStorageCheckError` absent at T2 (`git grep`) | |
| R02 | WRITTEN | doc:3921-3926 (L58), doc:1022-1032 (L18 "Migrate first") | `internal/migration/runner.go:53-75` (`NeedsMigration` → `forkStepsReady`), `internal/migration/fork_steps.go:38-49`; `cmd/ragflow_server.go:529-531,536-551`; `checkEnrichmentVerdicts` absent (`git grep`) | |
| R03 | WRITTEN | doc:4798-4803 (L108), doc:4853 (deferred row (b)) | `internal/service/chunk/chunk.go:2043-2045` (`PrecheckUpdateChunk`), `:1492-1496` (`UpdateChunk`), `:2324-2332` (`errForkChunkWrite`), `:1322` `SwitchChunks` has no fork check; pin `chunk_fork_write_test.go:68` (image-carrying bodies) | FACT re-derived from code: refused before any embedding call (the source's "fails after an embedding call" described the tag before DC). No pin with an available-only body (gap). |
| R04 | WRITTEN | doc:293-299 (L6) | `internal/service/document/document_metadata.go:878-884` (read failure → failed), `:899-905` (lease or patch failure → failed), `:928-929` (`CodeServerError`); `:741-747` lease check in `patchDocumentMetadata` | |
| R05 | WRITTEN | doc:2428-2432 (L32) | `internal/service/document/sync_document.go:160-162` (`commitSyncDocument` stores the hash), `:194-206` (version and flush after it), `:97-101` (an equal hash is skipped), `:324-335` | |
| R06 | WRITTEN | doc:4804-4805 (L108) | `internal/service/document/document_dataset_update.go:1066` (`RenameDocumentForRestore`), `:1103-1106` (`checkRename` → `errRenameIndexed` `:975` or probe error `:1011-1013`); no caller at T2 (`git grep 'RenameDocumentForRestore('`) | |
| R07 | WRITTEN | doc:4806-4808 (L108) | `internal/service/document/file2document.go:217-219` (dataset file → `linkDatasetFile`, no version change collected), `:400-441`; `document_upload.go:271` (`WithStateSink`), `:297-300` (version recorded, no `FlushStates`); CE no-ops `internal/service/datasetversion/stub.go:31,44,69` | |
| R08 | WRITTEN | doc:1004-1021 (L18) | `internal/migration/lock.go:36` (`CONCAT('ragflow:migrate:', MD5(DATABASE()))`), `:41-62`, `:87-149`; the pre-merge name `ragflow_migrate:<database>` is rb:998 | |
| R09 | WRITTEN | doc:4845-4853 (L108, after this fix round) | `internal/service/chunk/chunk.go:2616` (store lock `bucket/chunkID`), `:2718` (remove lock `bucket/objectKey`), `:2697` (restore → remove), key `chunkImageObjectKey` (chunk id + image hash, `:2583-2586`); `AddChunk` edit lock `:2142-2145` on `common.ChunkID(docID, content)` `:2140`, restore defer `:2219-2221`; `UpdateChunk` edit lock `:1475-1479`, restore defer `:1638-1642`, removal `:1749`; the three `removeChunkImage` callers all run under the chunk edit lock | sol r1 #14: the race clause was wrong; R09 now states that the key difference opens no race (final line in the Sol r1 table) |
| R10 | WRITTEN | doc:3495-3502 (L48) | `internal/dao/file.go:663-688` (mapped branch: tx { `LockParentFolder` → update }), `:588-590` (error returned); `internal/dao/file_object.go:242,250-256`; only caller `internal/service/file/file_folder.go:179` | |
| R11 | WRITTEN | doc:3495-3502 (L48) | `internal/dao/file.go:621-636`; `internal/dao/file_object.go:325-327,346-348` (`ErrDedupSkipped`) | |
| R12 | WRITTEN | doc:3566-3570 (L51) | `internal/service/user_delete.go:1446-1449` (bucket and key logged), `:1453-1456` (warning count) | |
| R13 | WRITTEN | doc:1355-1360 (L24) | `internal/service/user_delete.go:210` (`refuseBlockedTasks` on the caller's db), `:616-643` (profiles read through the caller's db), `:252` (`survivingFileLinks` on the caller's db), `:654` (`EnginePurger{DB: dao.DB}`), comment `:608-615` | |
| R14 | WRITTEN | doc:1358, 1364-1366 (L24) | `internal/service/user_delete.go:235-249` (pre-stage drops on qdrant only; nil engine skips the block), `:535-539`, `:549-551` (other engines drop after the commit), `:651-653` (fork targets refuse a nil engine or storage) | |
| R15 | WRITTEN | doc:4814-4816 (L108) | `cmd/fork_mode.go:26-31`; `internal/dao/fork_profile.go:526-543`; call `cmd/ragflow_server.go:558` | |
| R16 | WRITTEN | doc:4817-4825 (L108), doc:2535-2537 (L33) | HEAD `72032afa8:cmd/ragflow_server.go:141-149` (eight flags), `:163` (`deepdoc` mode); T2 kingpin flags `cmd/ragflow_server.go:75-101` (none of the nine); `-f` short `:75`; pin `cmd/fork_abstain_test.go:115-116` | all nine located |
| R17 | WRITTEN | doc:4755-4763 (L108 D7) | `internal/server/bootstrap/admin_heartbeat.go:41`, `:49-52` (failed lookup: Warn, nil); call sites `internal/server/api/server.go:381`, `internal/ingestion/ingestor/server.go:209`, `internal/syncer/server.go:133`, `internal/server/chatter/server.go:54` (no build tag); standalone `cmd/ragflow_server.go:733-744`; stub `internal/server/bootstrap/stub.go:17,29` (no caller); default `internal/server/config/general_config.go:41`; lab conf template `docker/config_go/service_conf.go-lab.yaml.tmpl` has no `heartbeat_interval` | `ee` half: the CE side only (the four sites call no `StartHeartbeat` in any build); the enterprise file is not in this tree |
| R18 | WRITTEN | `internal/migration/README.md:37-43` | `internal/migration/runner.go:53-75,78-90`; `internal/migration/fork_steps.go:21,38`; `cmd/ragflow_server.go:540-551` | |
| R19 | WRITTEN | doc:2529, 2535-2537, 2566-2569, 2588 (L33) | `cmd/ragflow_server.go:172,709` (admin mode and the standalone admin service set `InitSuperUser`), `:75-101` (no `--init-superuser` flag); `internal/admin/server.go:100`; compose half: `docker/docker-compose.yml:26` (`command: []`, the standalone process), `:41-42` (`env_file: .env`), `docker/.env:292` (`ADMIN_DEFAULT_PASSWORD=admin`) | compose half located: the stock deployment still creates `admin@ragflow.io` / `admin`, through the standalone process, not the flag |
| R20 | WRITTEN | doc:2582-2583 (L33), doc:4827-4830 (L108, dify subtests) | `internal/admin/user_create_test.go:21`, `:87` (tag file, one-line diff vs `43ee1ef65`); `internal/handler/dify_retrieval_fork_test.go:179,196,206` (subtests) | |
| R21 | WRITTEN | doc:4827-4830 (L108) | `internal/ingestion/service/doc_state_test.go:93` (+ lab cells, e.g. `TestRemoveDroppedChunksKeepsForkProfileRows`), `internal/agent/tool/retrieval_batch_test.go:103`, `internal/server/bootstrap/retrieval_test.go:85`; the three are tag files (`git diff --stat 43ee1ef65 01ed56d39`) | doc_state_test.go has one `Off` call at T2 (u14 listed :93,103) |
| R22 | WRITTEN | doc:293-299 (L6), doc:2755 (L36) | `internal/service/document/document_metadata.go:176-200` (read by `SearchMetadata` `:188`), `:758-765` (whole record written); `stale_search_metadata_test.go` absent | |
| R23 | WRITTEN | doc:2642-2651 (L34), doc:2976 (L38) | `internal/service/document/document_dataset_update.go:647-649` (lab's visual/presentation check first), `:650-657` (registry, `unknown builtin parser_id`); test `document_dataset_update_test.go:158-160` (only diff vs the tag, `git diff 43ee1ef65`); `validDocumentChunkMethods` absent | the source's `:156` is the hunk start; the assertion is `:160` |
| R24 | WRITTEN | doc:2638-2651 (L34) | `internal/ingestion/pipeline/builtin_registry.go:215-225` (`IsValid` trims), `internal/service/parser_mode.go:85` (stored trimmed); pin `document_dataset_update_r7_test.go:198-213`; `fieldErrors` keeps only `chunk_method`'s max_length (`document_dataset_update.go:893-896`) | |
| R25 | WRITTEN | doc:2026-2037 (L29) | (a) `internal/service/file/access.go:20-37,68-70` (owner = file `user_id`, else `created_by`, must equal the acting user); `file_delete.go:44`; (b) `internal/service/document/document_parse.go:199` → `document_ingest.go:61` (`CheckDocumentWrite(..., OperationRun)`); seeded member `sync_document_test.go:1412-1418` | both halves located |
| R26 | WRITTEN | doc:4831-4834 (L108) | `internal/service/document/document_test.go:544-546,550`; 32 calling files in the package (`git grep -l`) | |
| R27 | WRITTEN | doc:4860-4861 (L108 seams) | `internal/router/router.go:534-537` (Phase A comment + seam call), routes `:494-532` | the comment was reworded in Phase A (A2 row 5); the record states the current text |
| R28 | WRITTEN | doc:4836-4837 (L108) | `internal/router/router.go:494-532` (no build tag): the lab's commit routes are registered in every build | the collision itself cannot be shown in this tree; written as the enterprise-side check |
| R29 | U4 | U4; doc:2026-2028 (L29 names the U4 part), doc:4767-4769 (L108 owner lines) | PLAN:74; five callers are U4 | U3 writes only the adopted-model half (R25); M3, the five callers, RV-1..RV-3 stay U4 |
| R30 | WRITTEN | doc:4913-4915 (L108) | PLAN.md:755-756 (order string of the ruling) | written per the ruling, not R30's own string |
| R31 | WRITTEN | doc:4850-4856 (L108) | (a) no `chatter` service in `docker/compose.go-app.yml` (`git grep`); (b) R03 row; (c) `internal/service/chat_channel_context.go:85-97`, `internal/handler/chat_session.go:283-285`; (d) `cmd/ragflow_server.go:529-531`, pin `cmd/fork_mode_wiring_test.go:268` | |
| R32 | WRITTEN | doc:4909-4912 (L108) | `web_known_red_tag_v110.txt` (32 lines, main checkout); `u3_end_b.md` B6; Q-3 pin `web/src/pages/datasets/__tests__/dataset-creating-dialog.test.tsx:86` | see Assumptions |
| R33 | U14 | U14 list (not rebase-doc text) | `internal/deepdoc/native/native_integration_test.go:585-588` | source says U14 list only |
| R34 | WRITTEN | doc:4838-4840 (L108) | `web/src/pages/dataset/compilation/wiki-history/version-history-item.tsx:16,21`; `wiki-version-diff-panel.tsx:20-21`; `wiki-commit-modal.tsx:31` | |
| R35 | WRITTEN | doc:4841-4844 (L108) | `web/src/pages/dataset/compilation/llm-wiki-view.tsx:23`; stub `web/src/ee-stub/pages/dataset/compilation/wiki-detail-content.tsx` | |
| R36 | WRITTEN | doc:4845-4848 (L108) | `internal/handler/dataset_artifact_permission_stub.go:21` (no Go caller, `git grep`); `u3_end_a6.md` (0 GAP, path-selected sweep) | |
| R37 | EXCLUDED | — | — | void deviation (brief §1) |
| R38 | U14 | U14 (L5, L13, L21, L28) | L5 check: Table 3 | L5's M9 path is byte-identical HEAD → T2, so it stays U14 |
| R39 | WRITTEN | doc:1004-1032, 1051-1054 (L18); doc:2942-2943, 2955-2957, 2982 (L38) | `internal/migration/lock.go`, `runner.go:78-90`; `internal/dao/database.go:719-745` (`MigrateLegacy`, `migrateModelTypeLayout` first) | |
| R40 | WRITTEN | doc:3921-3926 (L58) | `cmd/enrichment_verdicts.go` absent; `internal/migration/fork_steps.go:38-49`, `internal/ingestion/forkrun/enrichment_migration.go:45` | |
| R41 | WRITTEN | see R19, R40 (stale citations); records in R20, R21, R27, R28, R31 (c) | — | pointer item |
| R42 | WRITTEN | L34 and L58 amended in U3 (ruling); L5, L13, L21, L28 stay U14 (R38) | PLAN.md:787-791 | pointer item |
| R43 | WRITTEN | doc:4858-4876 (L108 seams) | `internal/handler/dataset_artifact.go:299-311` (Save → `RecordPageEdit`), `:313` (no-op seam); `internal/server/api/server.go:224`; `internal/ingestion/knowledge_compile/writer.go:514,614-629`; `internal/router/router.go:494-532,537` | written as the ruling; runtime proof of Save → U13 |

## Table 2: handover extras

| E | disposition | where | T2 evidence | note |
|---|---|---|---|---|
| E01 (E-a) | WRITTEN | doc:4817-4825 (L108 R16) | A3 overrides `a3/lead_overrides.tsv` ids 188, 189, 194, 195, 201-204, 221; the five flags at `db1cd5929:cmd/ragflow_server.go:132-139`; HEAD flags `72032afa8:cmd/ragflow_server.go:141-149`; T2 kingpin `cmd/ragflow_server.go:73-101` (`--port` without `-p`); B5 `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/end/b5.log` (11 help cells rc 0, negative control rc 1, B5b standalone commands rc 0) | |
| E02 (E-b) | WRITTEN | doc:4930-4939 (L108, after this fix round) | four tests absent at T2 (`git grep 'func <name>'`); behaviour `internal/service/model_service.go:373-375`; row 11 doc:4883-4887 | sol r1 #2 adds a fifth lost pin, `TestReplaceDocumentMetadataStopsWhenTheSecondLookupFails` (lab P-M3e, HEAD `existence_probe_test.go:450`; its second lookup is gone at T2, `document_metadata.go:691,741`); final lines in the Sol r1 table |
| E03 (E-c) | WRITTEN | doc:4893-4896 (L108) | `internal/service/chunk/chunk_wiki_dirty_lab_test.go:19-30` (three cells); `chunk.go:1735-1740` (mark before removal) | |
| E04 (E-d) | WRITTEN | doc:4897-4898 (L108) | `internal/ingestion/forkrun/enrichment_recovery_test.go:96-104` | |
| E05 (E-e) | WRITTEN | doc:4899-4900 (L108) | `u3_end_a3.md:63-66`, `u3_end_b.md:24` | |
| E06 (E-f) | WRITTEN | doc:4901-4906 (L108) | `u3_end_b.md:35-69`; register RC-583 (`production_bug_register.md:243`, `:10679`) | |
| E07 (E-g) | WRITTEN | doc:4907 and seam line doc:4868-4870 (L108) | `internal/dao/stub.go:105-109`; `internal/dao/database.go:634-635` | |
| E08 (E-h) | WRITTEN | doc:4908, DB line doc:4787-4790 (L108) | `internal/service/nlp/query_builder_init_lab_test.go:18-41` (child process, `InitQueryBuilder` global, `^10`/`^5`, equals `NewQueryBuilder`) | |

08e "Recorded gaps" re-checked at T2 (handover `audits/handover_20261208e_lab_next.md:95-103`):

| gap | state at T2 | evidence |
|---|---|---|
| C45-init has no pin | CLOSED | `query_builder_init_lab_test.go:27` (E-h) |
| docToRawMap `:580` (web upload) has no pin | HOLDS | `UploadWebDocument` returns `docToRawMap` at `document_upload.go:580`; its only assertions are an error case and `location` (`existence_probe_test.go:211-213,243-245`); no test reads its `parser_config` projection. Not written to the doc (no ruling asks for it) |
| C21 and sync-version pins are source-shape only | HOLDS | the version calls are CE no-ops (`internal/service/datasetversion/stub.go:44,69`); doc:2428-2430 states the no-op |
| R4 EXPLAIN open | CLOSED | `PLAN.md:420-424` (lab MySQL 8.4.5, index `idx_ingestion_task_dataset_status`) |
| documents with neither `user_id` nor `created_by` answer 500 | HOLDS (writer side re-read only) | sync insert: `created_by` = the connector's tenant id, then the dataset creator when set (`sync_document.go:151-154`), `user_id` = dataset `user_id` else `created_by` (`document_upload.go:620`, `datasetOwnerUserID`); the permission-check side was not re-read. Not written to the doc |

## Table 3: ruling checks

| check | result | T2 evidence |
|---|---|---|
| L42 owner 1: `NLPRetrievalAdapter.Search` | HOLDS: access check, then classify and branch, then model construction | `internal/agent/tool/retrieval_nlp.go:246-249` (`CheckResources`), `:250-257` (`forkprofile.Scope`, mixed refused, all-fork → `searchFork`), `:258-266` (embedding and chat model) |
| L42 owner 2: `ChunkService.RetrievalTest` | HOLDS: per-dataset access check, classify, nil adapter refused, the fork branch after the search_id block (a read), before the chat/rerank model refs | `internal/service/chunk/chunk.go:205-212`, `:227-241`, `:269-307`, model refs `:315,357` (`service.NewModelFactory()` at `:200` builds no model) |
| L42 owner 3: `DatasetService.SearchDatasets` | HOLDS: `LoadAuthorizedKBs`, classify, nil adapter refused, fork branch before the model refs | `internal/service/dataset/search.go:126`, `:148-162`, `:252` (fork branch), `:294-298,381` (model refs), `:407-410` (nlp retrieval) |
| dify handler (U3 part, not one of the three) | access `:261`, `top_k` `:275-281`, classify `:283`, `ForkAll` `:292`, embedding model `:305` | `internal/handler/dify_retrieval_handler.go` (the brief's `:267-277`/`:289` are near-by lines; facts the same) |
| L101 (`setAssistantDisplay`, compaction path) | Both present. Store rule `:1427-1430`; `setAssistantDisplay` `:1438-1440` (only where `displayText` differs; read back by `messagesForDisplay` `:2157`); reset `:1453-1456`; `compactSessionAssistant` `:1477` (legacy) and `:1553` (native) on every final, after the store rule's save `:1448-1450`, in memory only (`:2111-2116`); no later save in the stream path (`awk` over `:1410-1700`) | `internal/service/chat_session.go`. Note: the compaction calls exist at HEAD too (`72032afa8:internal/service/chat_session.go:1440,1512`, comment "does not write through to the DAO"); the merge reworded their comments, the code is the same |
| L5 (M9 rewrite vs merged code) | STAYS U14: the M9 path `replayForkMetadata` is byte-identical HEAD → T2 (function body `diff` empty) and called at the same site | `internal/ingestion/service/doc_state.go:344` (HEAD `:111`), call `internal/ingestion/service/fork_document.go:293` at both; pin `fork_document_test.go:47` |

| D3b (PLAN §1 "keep both, Go and web") vs the tree | CONTRADICTED at T2 for the Go defaults: `html4excel: false` is absent from `internal/common/parser_config.go` and `internal/ingestion/component/parser.go` (present at HEAD), which PLAN §1 D3b and C46 list as kept. A U3 lead ruling outside the brief's authority list (Q-D3b / Q-D3b-2, layer 5 reports) drops them. Not written: BACK item 1 | `office_table_render.go:512-521`; `csv_parser.go:78`, `xls_parser.go:61`, `xlsx_parser.go:55`; `ingestion_parser_config_migration.go:211-223`; `forksettings/parser_config.go:69`; `git grep html4excel 01ed56d39 -- internal/common/parser_config.go internal/ingestion/component/parser.go` empty; HEAD had them (`72032afa8` `:69`, `:313`) |
| L101 compaction vs stored content (ruling: "described from the code") | the compaction is in-memory after the stream path's only save | see the L101 row above; written at doc:4565-4572 |

## Table 4: sections

| section | result | why |
|---|---|---|
| L6 | changed | doc:293-299: v1.1.0 batch metadata path (R04, R22) |
| L18 | changed | doc:890-891 (model list), doc:925-927 (DA lock order), doc:1004-1021, 1022-1032 (lock and migrate-first rewritten to `internal/migration`; R08, R39, G1-b; entrypoint/build.sh no longer migrate at T2), doc:1051-1054 (anchors) |
| L23 | changed | doc:1291-1293: DR (`removeDroppedChunks`). The purge-path list and the inventory sentence hold at T2 (`user_delete.go:1243-1246`) |
| L24 | changed | doc:1325-1331 (DL, DZ), doc:1349-1353 (DX, DY), doc:1355-1367 (DX-u, R01, R13, R14), doc:1431 (anchor path) |
| L29 | changed | doc:2026-2037 (D8 U3 part, R25, D4); pins and identity left to U4 |
| L32 | changed | doc:2428-2432 (R05, DS), doc:2498 (anchor paths) |
| L33 | changed | doc:2529, 2535-2537 (R16/R19 flag), 2566-2569 (R19 compose), 2582-2583 (R20), 2588 (path) |
| L34 | changed | doc:2638-2651 (R23, R24, PLAN §1 L34) |
| L36 | changed | doc:2738-2743 (mode layout), doc:2755 (R22) |
| L37 | changed | doc:2780-2784 (channel turn, G1-c), doc:2841-2844 (C23), doc:2870 (pin rename), doc:2878 (re-check names) |
| L38 | changed | doc:2936-2939 (D2), 2942-2943 (MigrateLegacy), 2955-2957 (P17), 2969-2975 (L38-g), 2976 (chunk_method, R23), 2982 (lock text). D2's foreign-DB limit not written (PLAN §1 D2: "written to L38 in U14") |
| L42 | changed | doc:3278-3279 (dify order), doc:3296-3301 (nlp backstop and readable filter). Identity bullet untouched (U4) |
| L48 | changed | doc:3495-3502 (DK, R10, R11) |
| L51 | changed | doc:3566-3570 (R12, D1 order), doc:3579 (pin package) |
| L58 | changed | doc:3921-3926 (R02, R40) |
| L100 | changed | doc:4548-4553 (channel stream function, pins) |
| L101 | changed | doc:4565-4572 (DM, store rule, display copy, compaction) |
| L104 | changed | doc:4620-4623 (user delete `Remove`, R01) |
| L108 (new) | changed | doc:4739-4915 (D3b not written: BACK) |
| `internal/migration/README.md` | changed | lines 37-43 (R18, G1-a) |

## Assumptions

- R32: the known-red list stays at `docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/web_known_red_tag_v110.txt`
  (main checkout, 32 lines; lead assumption in the brief §0). R32's record text goes into L108 and cites that path.
- D2: the decision line is in L38 (bits, string map). Its "foreign v1.1.0 database marked lab layout" limit is not
  written: PLAN §1 D2 assigns it to "L38 in U14".
- D7: only the heartbeat part is U3; DingTalk, Timeline and preview are U7-U9 (R30 order) and are not written.
- L5, L13, L21, L28 stay U14 (R38); L5's M9 check is in Table 3.
- R13/R14 are written in L24 (user delete's pre-stage), not L23 as first planned: L23 has no user-delete text.
- The R19 compose half is written from `docker/docker-compose.yml` and `docker/.env` at T2 (standalone process).

## Process deviation

- The rebase doc was edited twice by script, not by the Edit tool: one `python3 -B` replacement of the L18 lock and
  migrate-first bullets (the scratchpad script `l18.py`) and one `sed -i` line-number fix in that same new text
  (`:160-185` → `:152-179`). Every other change to the doc and the README went through Edit. The result is in the
  diff like any other edit.

## Corrections beyond R01-R43 (inside the 18 sections)

- L18 "Migrate first" and L38-g: at T2 `docker/entrypoint.sh` execs `bin/ragflow_server "$@"` with no migrate step,
  `build.sh --run` runs the binary with its arguments (`build.sh:2387`), and `docker/launch_backend_service.sh` is
  absent; HEAD ran `--migrate` in all three (`72032afa8:docker/entrypoint.sh:105-117`, `build.sh:1159-1162`,
  `docker/launch_backend_service.sh:218-221`). Only `scripts/restart_ingestor.sh:34` still migrates. A server mode
  refuses on `NeedsMigration` (read-only). U13 risk: the deploy needs an explicit one-off `--migrate` of the new build.
- L37 pin rename, L100 function move, L33/L36/L51 paths, L18 `InitDB` model lists: path and name corrections from the
  v1.1.0 layout.

## Unrelated findings (not edited; outside the 18 sections or code)

- doc L30 (`:2197`) names `autoMigrateRuntimeModels`, deleted at T2 (R39 names it; L30 is not in the 18).
- doc L39 (`:3073`, `admin/user_delete.go` `deleteDatabaseRows`), L57 (`:3691`, `:3696`, `:3698`, `:3742`:
  `admin/user_delete.go`, `dao.InitDB` wording) and L27 (`:1827`, `internal/admin/user_delete.go`) name pre-merge
  paths (user delete is `internal/service/user_delete.go` at T2).
- Code comment `internal/service/chunk/chunk.go:2602-2603` and `:2707-2708` claim one per-chunk lock for store and
  remove; the keys differ (R09, written as a fact in L108).
- Code comments naming removed CLI flags: `internal/server/config/environments.go:372-403`,
  `ingestor_config.go:230,263` (from the evidence pass; not re-read after the flag list was settled).

## BACK items

1. UNIT: C1 / L108 decision line D3b. VERDICT: BACK. REASON: PLAN §1 D3b (`PLAN.md:69`) and the C46 row
   (`PLAN.md:261`) keep the Go `html4excel` defaults ("Go: `parser_config.go` ..."; "D3b Go: `common/parser_config.go`
   fields"); at T2 the defaults are absent, by the U3 lead rulings Q-D3b (`report_layer5_r1.md:272-277`) and Q-D3b-2
   (`report_layer5_r2.md:175-178`), which are not in PLAN §8 (`grep -n 'D3b\|html4excel' PLAN.md`: lines 55, 69, 153,
   201, 243, 261, 833, 854; none in 748-819) nor in the brief's authority list. EVIDENCE: `git grep -n html4excel
   01ed56d39 -- internal/common/parser_config.go internal/ingestion/component/parser.go` is empty; HEAD
   `72032afa8:internal/common/parser_config.go:69` and `internal/ingestion/component/parser.go:313` carry
   `"html4excel": false`. The rest of D3b is in the tree: `office_table_render.go:512-521` (`deprecatedHTML4Excel`),
   `csv_parser.go:78`, `xls_parser.go:61`, `xlsx_parser.go:55`, `ingestion_parser_config_migration.go:211-223` (the
   migration deletes both flat keys from the upstream columns), `forksettings/parser_config.go:69`, web
   `excel-to-html-form-field.tsx` and locale keys. SCOPE: the lead records Q-D3b-2 as a PLAN §8 ruling (or reverses
   it); then the D3b line goes into L108's decision list. Draft text (deletion wording fixed):
   "D3b `html4excel`/`task_page_size`, as ruled in U3 (Q-D3b, Q-D3b-2): the spreadsheet parsers warn on an enabled
   `html4excel` (`deprecatedHTML4Excel`, `internal/parser/parser/office_table_render.go:512-521`, called from
   `csv_parser.go:78`, `xls_parser.go:61`, `xlsx_parser.go:55`); the parser-config migration deletes both keys from
   the upstream columns (`ingestionRetiredFlatKeys`, `internal/dao/ingestion_parser_config_migration.go:211-223`);
   the fork defaults keep `html4excel: false` (`internal/forksettings/parser_config.go:69`); the web keeps
   `excel-to-html-form-field.tsx` (fork-profile chunk-method dialog) and the locale keys. The upstream-column
   defaults (`internal/common/parser_config.go`, `internal/ingestion/component/parser.go`) carry no `html4excel`, as
   the tag's."

## Lead disposition (2026-12-09, after the implementer)
- **D3b: WRITTEN under the lead's U3 rulings Q-D3b/Q-D3b-2.** They are U3 lead rulings (layer 5 r1/r2), binding on
  the merge like §8's; the code at T2 matches them. The lead re-read every citation of the draft at T2
  (`office_table_render.go:512`, the three call sites, `ingestion_parser_config_migration.go:211-220`,
  `forksettings/parser_config.go:69`; `git grep html4excel` in the two upstream-column files is empty at T2 and
  non-empty at HEAD). The draft text was inserted after the D3 line in L108. **Line shift:** every doc line cited above
  that is greater than 4750 (within L108) moves down by 8.
- **The implementer's process deviation** (one scripted replacement and one `sed -i` on the rebase doc): accepted. The
  result is ordinary diff content, and the sol review reads it.
- **Migrate-step finding (U13):** confirmed. At T2 `docker/entrypoint.sh:45` only runs `exec bin/ragflow_server "$@"`.
  At HEAD it ran `--migrate` once up front (`72032afa8:docker/entrypoint.sh:105-159`), and `docker/launch_backend_service.sh`
  is gone. Only `scripts/restart_ingestor.sh:34` still migrates. U13's DONE gets an explicit one-off `--migrate` of the
  new build before any mode starts; this is already PLAN §6's step. Carried to the handover.
- **Unrelated findings** (stale pre-merge paths in L27/L30/L39/L57; the `chunk.go` lock comments; the removed-flag
  comments in `server/config`): U14 list, not U3.

## Sol r1 dispositions (`review_u3end_c1_sol_r1.md`, fix round, implementer)

Final doc lines are `docs/develop/go_lab_rebase_prompt.md` lines in the worktree after this round (D3b insertion
included). The `doc:` lines in Tables 1-4 and the sections above predate this round and the lead's D3b insertion;
the lines in this table are current. Every finding re-read at T2; CODEX-ONLY items were checked before editing. 27 rows for the 23 findings (5b is the
CODEX-ONLY aside of #5; #17 and #23 are split by claim): 27 APPLIED, 0 REJECTED.

| finding | disposition | T2 evidence | final doc line |
|---|---|---|---|
| 1 L34 fork documents reach the registry check | APPLIED | `document_dataset_update.go:277` (`validateDatasetDocumentUpdate`), `:283` (fork refusal after it), `:604`, `:638-657`; test assertion `document_dataset_update_test.go:161` | 2669-2672 |
| 2 L104 second-lookup exception, P-M3e pin; L108 lost pin | APPLIED | `document_metadata.go:69,691,741` (one lookup each, before the first write), `:635` (`writeDocumentMetadataStore`), `:655-678` (clear then write); no `SetDocumentMetadata` call from replace/patch; `TestReplaceDocumentMetadataStopsWhenTheSecondLookupFails` at `72032afa8:internal/service/document/existence_probe_test.go:450`, absent at T2 (`git grep`); `writeDocumentMetadataSnapshot` is the tag's (`43ee1ef65:internal/service/document/document_metadata.go:623`, absent at HEAD `72032afa8`) | 4637-4642, 4656-4657 (L104); 4935-4939 (L108 lost pins); E02 row |
| 3 L18 Gate F-f bullet (AutoMigrate "both modes", server-start refusal) | APPLIED (also the backfill bullet's "`--migrate`, after AutoMigrate") | `internal/migration/runner.go:104-116` (baseline only when unversioned), `dao/fork_steps.go:19-21`, `:26-29` (backfill in the hook), `:38-51`, `dao/migration.go:1494` (`requireForkSettingsBackfill`), `:1520` (`migrateForkSettingsGeneration`), `cmd/ragflow_server.go:545-548` | 1039-1045 (Gate F-f); 1000 (backfill bullet) |
| 4 L18 Migrate sequence; L108 G1-b dialects | APPLIED (plus L38 Unit-8 and rc3.dev7 lines: the baseline runs only on an unversioned database) | `runner.go:104-128`; `lock.go:44-54` (SQLite tx), `:152-179` (Postgres `pg_try_advisory_lock` at `:161`, "another RAGFlow database migration is running" at `:164-166`) | 1010-1014 (L18); 2963-2966, 3005 (L38); 4804-4806 (L108 G1-b) |
| 5 L18 pin `TestMigrateLockRunsWithoutALockOffMySQL` | APPLIED (replaced by `TestMigrationLockRunsInOneTransactionOnSQLite`); other 14 pins of that list exist at T2 (`git grep`) | `internal/migration/lock_test.go:16` | 1072 |
| 5b (codex-only) L18 dataset-delete writer entry lacks the ingestion-task locks | APPLIED (verified) | `internal/service/dataset/crud.go:749-751` (documents `FOR UPDATE`), `:762-781` (ingestion tasks `FOR UPDATE` in id order, logs, tasks), `:793-796` (knowledgebase after) | 930-931 |
| 6 L24 open deviation and L18 "Open, operational": STOPPING has no finisher | APPLIED (RUNNING limit kept) | `internal/ingestion/service/fork_document.go:364-387` (sweep at start and every `forkSweepInterval` = 30 s, `:324`), `:390-417` (`sweepForkStoppingTasks`), `ingestion_service.go:1787-1801` (`finalizeStoppingTask` skips a held lease), `internal/service/ingestion_task_service.go:1749` (STOPPING to STOPPED) | 1412-1419, 1424 (L24); 969-972 (L18) |
| 7 L24 "after `parser_config` was saved" | APPLIED | `document_dataset_update.go:280-285` (fork refusal before any write) | 1397-1398 |
| 8 L23 "Vision points are not purged yet" | APPLIED | `internal/ingestion/forkrun/purge.go:162-179` (vision image refs per generation), `:195-199` (`DeleteVisionDocumentPoints`) | 1284-1286 |
| 9 L32 `startServer` (two places), `TestForkAdmissionWiring` package; sync "changes nothing" vs post-commit version calls | APPLIED | `internal/server/api/server.go:50` (`Run`), `:131` (`startForkAdmission`); `internal/server/api/fork_admission_test.go:38`; `sync_document.go:198-206` (version record and flush after the commit) | 2434, 2444-2446, 2537-2538 |
| 10 L37 "a channel turn reaches the same handler"; range | APPLIED | `internal/service/chat_channel_rest.go:63-66` (agent channel path `/api/v1/agents/chat/completions`), `:76` (POST) | 2801-2804 |
| 11 L42 "an empty readable set answers an empty result" | APPLIED | `internal/service/nlp/retrieval.go:195` (`len(req.KbIDs) > 0`), `:200-203` (`req.DocIDs = append(readableDocIDs, datasetProductIDs...)`, empty only when both are) | 3322-3324 |
| 12 L48 "no transaction holds the knowledgebase row while it writes a folder row" | APPLIED (narrowed to owner changes) | `internal/service/document/document_upload.go:317-345` (knowledgebase `FOR UPDATE`, then `newAFileFromKB`), `:373`, `:418` (`Create(folder)` inside that transaction) | 3523-3525 |
| 13 L38 "four" lab fork files; Unit-8 "first step of `dao.MigrateLegacy`" | APPLIED | `internal/ingestion/arch_test.go:81-85` (five entries); `internal/dao/database.go:724` (`sqlite` branch), `:741` (`migrateModelTypeLayout` on the other branch) | 2964-2966, 3000 |
| 14 L108 R09 race clause | APPLIED (rewritten: no race) | `chunk.go:2583-2586` (key = chunk id + image hash), `:2140`, `:2142-2145`, `:2219-2221` (AddChunk), `:1475-1479`, `:1638-1642`, `:1749` (UpdateChunk); `removeChunkImage` callers `:1749`, `:2697` only (via restore from `:1641`, `:2221`); `:1749` lies in `UpdateChunk` (`^func` lines 1463, then 1762); `acquireChunkImageLock`/`acquireChunkEditLock` are called only in `chunk.go`, so `deleteDocumentChunkImages` (`document_parse.go:999`) and the fork purge take neither lock (stated, scoped) | 4845-4853 |
| 15 L108 R06 citation | APPLIED | `document_dataset_update.go:1100-1102` (`checkRename` call), `:1015` (`errRenameIndexed` returned) | 4840-4841 |
| 16 L108 D7 and seams "no call site" of `StartHeartbeat` | APPLIED ("no production call site") | `git grep 'StartHeartbeat('` at T2: `internal/server/bootstrap/runtime_test.go:69` and the stub `stub.go:29` only | 4795, 4914 |
| 17a L29 `FileOwnerUserID` third case | APPLIED | `internal/service/file/access.go:33-35` (legacy row, `userID == tenantID`) | 2043-2045 |
| 17b (codex-only) L29 auto-parse "connector owner outside the tenant is refused" | APPLIED (verified) | `document_ingest.go:61` passes only the dataset operation `run`; `internal/service/stub.go:87-98`; `permission/policy.go:537` (owner passes before any membership check), `:563-576` (shares) | 2048-2052 (L29); 4922-4923 (L108 08e) |
| 18 L18 `RequireEnrichmentVerdictsMigrated` "from `dao.ForkStepsReady`" | APPLIED | `internal/migration/fork_steps.go:39` (`dao.ForkStepsReady`), `:42` (own call); `dao/fork_steps.go:39` (two checks) | 1030-1032 |
| 19 L6 (and L36 summary) "writes the whole record back" qualifiers | APPLIED | `document_metadata.go:896-898` (unchanged: no write), `:748-752` (all deleted: key delete, `writeDocumentMetadataStore` skips the empty map `:636-638`), `metadata_lock.go:84-98` (unserialised body), `:103-110` (`replacementLeaseValid` false without a lease: an existing record is refused) | 296-298 (L6); 2776 (L36) |
| 20 L24 dataset delete post-commit removals; user delete range | APPLIED | `internal/service/dataset/crud.go:835-841` (vision drop, visual graph, upstream store after the commit), `:846` `deleteDatasetMetadataStatesEE` = no-op stub (`dataset/stub.go:44`), `:859` returns `[]string`, `:878`, `:893` return nothing; `internal/service/user_delete.go:549-566` (loop through `DeleteChunks`) | 1363-1368, 1380 |
| 21 L51 / L58 ranges | APPLIED | `user_delete.go:1143-1154` (Files delete at `:1152`); `internal/migration/fork_steps.go` ends at `:48` | 3594 (L51); 3950 (L58) |
| 22 L108 R26 "every test of the package" | APPLIED | `internal/service/document/document_test.go:552-556` (`setupConcurrentServiceTestDB`, DSN from `t.Name()`, no counter) | 4871-4873 |
| 23a (codex-only) L108 D3b flat-key deletion scope | APPLIED (verified) | `internal/dao/ingestion_parser_config_migration.go:348-350` (custom pipeline: unchanged), `:351-356` (no Go template: unchanged), `:383-393` (retired keys logged and deleted) | 4779-4781 |
| 23b (codex-only) L108 R43 seams: Save and compile qualifiers | APPLIED (verified) | `internal/handler/dataset_artifact.go:292` (only a changed non-empty body), `:299-311` (failure logged); `internal/ingestion/knowledge_compile/writer.go:620` (page products only), `:629` | 4904-4905, 4907-4909 |
| 23c (codex-only) `internal/migration/README.md`: standalone also migrates | APPLIED (verified) | `cmd/ragflow_server.go:540-549` (`requireMigration` for standalone runs `migration.Migrate`) | `internal/migration/README.md:43-44` |

Sweep of the doc for the review's staleness terms (`after AutoMigrate`, `both modes`, `server start`, `startServer`):
no hit remains inside the 18 amended sections or L108. Outside them, not edited: L41 doc:3277 "`SeedSystemSettings` in
the unlocked tail of both modes" describes the pre-merge start path (U14 list); L107 doc:4718 "a server start refuses an
unmigrated database" still holds at T2 through `NeedsMigration`. Retained L32 text "Not pinned: `Run` calling
`startForkAdmission`" was checked: `TestForkAdmissionWiring` (`internal/server/api/fork_admission_test.go:38-46`) calls
`startForkAdmission` directly, not through `Run`.

## Sol r2 dispositions (lead, 2026-12-09; review cap reached)
Review: `../../review_u3end_c1_sol_r2.md`, ACCEPT-WITH-FIXES (1 CHANGE, 7 NITs; 26/27 r1 rows FIXED, 17b WRONG-FIX).
Every item is lead-applied by Edit after re-reading the cited T2 line. There was no third round.

| Finding | Disposition | T2 evidence |
|---|---|---|
| 1 / 17b L29 "through a share" | APPLIED: owner, or tenant member when the dataset has team permission | `permission/database_source.go:1008-1014` (only private or tenant) |
| N1 L34 | APPLIED: "a non-empty `chunk_method` the registry does not know" | `document_dataset_update.go:643-649` before `:655-656` |
| N2 L18 baseline | APPLIED: "on SQLite `migrateSQLiteStore`" (two sentences) | `dao/database.go:731`, `:871` |
| N3 R43 compile commits | APPLIED: "at most one per distinct page target"; an unchanged page records none | `service/file/file_commit.go:873-875` |
| N4 R09 | APPLIED: in-process lock maps; exclusion within one API process | `chunk/chunk.go:2767-2784` |
| N5 L32 sync | APPLIED: equal-hash path may commit a rename, then fail; the next sync re-runs it | `document/sync_document.go:435-455` |
| N6 L36 | APPLIED: "or deletes its last keys" | `document_metadata.go:748-752` |
| N7 L24 user delete | APPLIED: `:549-566` named as a `DeleteChunks` by `kb_id` | `service/user_delete.go:563` |

**C1 carry (lead):**
- Staged by name.
- `git write-tree` = **T3 `3e38ece769197c678821e66a28105d976cd41188`**.
- `git diff --name-only 01ed56d39 T3` = `docs/develop/go_lab_rebase_prompt.md`, `internal/migration/README.md`.
- `git diff --quiet` rc 0.
- The `??` lines are only under `.codegraph/` and `.serena/`.

**Remaining risk from r2, carried as gaps (none is a doc defect):**
- No RUNNING-orphan reaper (pre-existing).
- The chunk image and edit locks are per-process; whether the lab runs more than one API process is not established (pre-existing).
- Doc line numbers in Tables 1-4 predate the fix rounds.
- The L41 `SeedSystemSettings` "both modes" sentence (outside the 18) goes to the U14 list.
