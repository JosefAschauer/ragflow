# U1 dropped-lines sweep: 35 rows mapped (read-only; refs: wt = /home/jo/rf/ragflow_go-wp17, HEAD = lab 5df5bd9ce+docs, tag = v1.1.0)
Full rerun of dropped_lines.py (dropped_full.tsv) is identical to the TSV: 35 rows, none truncated (no file has more than 5 missing lines).

ROW: cmd/ragflow_server.go (conflict, missing 2)
VERDICT: (a) `args.Mode = &mode` [3->2]: TAKEN (G1 hunk 4, "take the tag's loop"). The dropped occurrence is HEAD:cmd/ragflow_server.go:244, the v1.0.0 "last mode flag wins" block (comment "Mode flags share one slot; the last one on the command line wins"). It is an upstream line (the lab's other 2 occurrences at HEAD:316,353 survive at wt:381,418). The tag replaced it with the "only one mode flag may be specified" error loop (tag:cmd/ragflow_server.go:125-128; wt:304-307). The HEAD pin TestParseArgsMigrateFollowsLastModeWins (HEAD:cmd/ragflow_server_test.go:99) is absent from the tag and from wt, so it falls with the tag's loop. (b) `common.SyncAudit()` [11->8]: RESOLVED-IN-CONFLICT (G1 hunk 7 item 4) plus TAKEN structure. The dropped lines are HEAD's six `common.SyncAudit(); os.Exit(1)` branches after `StartServer` / `apipkg.Run` / `admin.Run` / ingestor / syncer / default (HEAD:766,780,787,794,801,806). The tag's `runServer` returns the error and has `defer common.SyncAudit()` (tag:cmd/ragflow_server.go:325; wt:1171). The two fork-command exits (HEAD:706,711) are still present at wt:1012,1017, and res_G1.md:74 hunk 7 (4) says "runServer must hand the code back or exit itself after common.SyncAudit(), as HEAD did". C2 (re-seat into runServer/kingpin) also covers the file.
EVIDENCE: res_G1.md:71 ("take the tag's loop"), res_G1.md:74 ((4) exit codes after SyncAudit), PLAN C2; tag:cmd/ragflow_server.go:125-128 `if args.Mode != nil { return nil, fmt.Errorf("only one mode flag may be specified: ...` ; tag:325 `defer common.SyncAudit()`; scripts/restart_ingestor.sh:34 runs `--migrate` alone (no lab caller combines two mode flags; grep of docker/*.yml and scripts/*.sh for `--migrate`).
UNREAD: did not read the wt file's 7 conflict hunks to confirm the final SyncAudit/exit placement for the fork commands (the plan says to re-seat; this is a U3 execution check).

ROW: internal/admin/user_delete.go (FILE-GONE, 501 lab-added lines)
VERDICT: C24 + DX-u. The file moved to internal/service/user_delete.go (tag `ef2e601d7`; git status in wt: `D internal/admin/user_delete.go`, `UU internal/service/user_delete.go`). Moved-file check (script /tmp/claude-1000/s/411144051213/scratchpad/moved.py, same counting rule against wt:internal/service/user_delete.go): 501 lab-added distinct lines, 1 missing.
EVIDENCE: the 1 missing line is `return nil, fmt.Errorf("failed to delete user data: %w", err)` [2->1]: HEAD:internal/admin/user_delete.go:170 (post-pre-stage transaction failure) became the tag's 3-value `return nil, nil, fmt.Errorf(...)` (tag:internal/service/user_delete.go:226; wt service/user_delete.go carries it inside conflict markers). That is the tag's `DeleteTx` (rows only) signature, taken by DX-u: "The tag's DeleteTx + CleanupUserExternal names and transaction, with the lab's boundary for stores". C24 row: "Move to package service; D1; DX-u". res_G3.md:183 hunk 1: "combine: tag's DeleteTx signature ... add the fork pre-stage". The other occurrence (HEAD:137, refuseBlockedTasks) is still present.
UNREAD: none for the count; U3 must still land the fork pre-stage per DX-u (that is plan work, not a silent drop).

ROW: internal/admin/user_delete_test.go (conflict, missing 2)
VERDICT: RESOLVED-IN-CONFLICT (res_G3.md:196 hunk 4, :194 hunk 2, :230) + C24. The two lines (`service.deleteEngine = docEngine` [2->1], `store := &deletionStorage{}` [3->2]) are in the lab body of TestDeleteUserRemovesOwnedDataAndJoinedDocuments (HEAD:admin/user_delete_test.go ~:153-215, uses `service := NewService(); service.deleteEngine = docEngine; service.deleteStorage = store`). In wt the hunk is `||||||| db1cd5929 ... ======= (empty) >>>>>>> v1.1.0`: the tag removed the test from admin (it lives in the tag's service/user_delete_test.go).
EVIDENCE: res_G3.md:196 "take-tag. The tag's service/user_delete_test.go versions ... replace the upstream-order cases; the lab-specific assertions in ...RemovesOwnedDataAndJoinedDocuments (team-dataset counters, qdrant/memory drops) are re-checked against the tag's version and added where missing"; res_G3.md:230 "re-seat the lab fakes and fork/qdrant/RC-147/RC-153 tests into package service; ... 11 stranded lab-only internal/admin/user_delete_*_test.go files move to package service". Surviving uses: wt admin/user_delete_test.go:644, :673, :744.
UNREAD: res_G3.md marks hunk 4's body "inferred from the function list" (read edges only), so the re-check of lab-only assertions in that test is a U3 task with no row-level pin list.

ROW: internal/agent/tool/retrieval_test.go (clean, missing 1)
VERDICT: TAKEN (D8, tag `1bd6cf410` "require tenant context"). The tag rewrote TestRetrieval_PassesUserIDWhenTenantIDMissing into TestRetrieval_PassesPermissionTenantWhenCanvasTenantMissing: the line `ctx := runtime.WithState(t.Context(), state)` (HEAD count 12) became `ctx := runtime.WithState(permission.WithIdentity(t.Context(), "user-1", "active-tenant"), state)` (wt:~270). It is v1.0.0 test code; the lab added a different test body at the same string.
EVIDENCE: diff HEAD->wt hunk "-state.Sys["user_id"] = "user-1" / -ctx := runtime.WithState(t.Context(), state) / +state.SeedIdentity("user-1", "") / +ctx := runtime.WithState(permission.WithIdentity(...))"; res_G3.md:94 drops `retrievalTenantID` in agent/tool/retrieval.go ("no caller left in the merged tree").
UNREAD: none.

ROW: internal/engine/infinity/metadata.go (clean, missing 1)  [flagged by the plan]
VERDICT: TAKEN (efa2e4c31 replace semantics for `Engine.UpdateMetadata`, the same decision as res_G3.md:124 for serenedb/metadata.go). The dropped `case map[string]interface{}:` [3->2] is HEAD:metadata.go:~283 inside the v1.0.0 "merge new meta_fields into the stored map" block of `UpdateMetadata`; the tag deleted the whole merge block (tag diff: 73 lines, 9 ins / 64 del) and wt:243-246 now holds "Replace semantics: callers send the complete desired meta_fields". The lab's other two `case map[string]interface{}:` (`metaFieldsJSON`, lab-added at HEAD:metadata.go:~1007) survive. Lab callers already hand over the complete map: `mergeDocMetadata` merges under the lock before the write (res_G2a.md:81), `SetDocumentMetadata`/`patchDocumentMetadata` call UpdateMetadata at wt document_metadata.go:76,:639, and the lab's own Qdrant `UpdateMetadata` is delete+reinsert of the complete record (internal/engine/qdrant/docengine.go:731-737). No plan row names infinity/metadata.go, so it is covered only by the theme-5 ruling and res_G3.md:124 sibling row.
EVIDENCE: wt:internal/engine/infinity/metadata.go:207-212 doc comment "'Updates' means REPLACE ... callers (SetDocumentMetadata, patchDocumentMetadata) send the complete desired meta_fields map"; res_G3.md:124 "the tag's replace semantics (no merge into existing) with the lab's error-checked encoding"; REPORT.md:150 (efa2e4c31 restructures mergeDocMetadata). NIT for U3: the lab comment at wt:217-219 ("The merged record below holds every incoming value, and the stored ones are decoded JSON ...") is now stale (no merged record) and must be reworded or deleted; it is a comment only.
UNREAD: did not read each Infinity caller path at runtime (the lab does not run Infinity), nor `4572889e8` / `3d9a070f8`.

ROW: internal/forkanswer/contract_test.go (clean, missing 1)
VERDICT: NOT-A-DROP (sweep artefact). The wt file is byte-identical to HEAD (`git show HEAD:<f> | cmp - wt/<f>` exits 0). The "missing" line contains a literal U+2028 (the Go string also asserts ` `); the script splits HEAD with `str.splitlines()` (which breaks on U+2028, \x0b, \x1c-\x1e, \x85) but reads the worktree with `for l in fh` (breaks on \n only), so the head count of the split fragment never matches.
EVIDENCE: cmp HEAD vs wt: identical; wt:internal/forkanswer/contract_test.go:249 and :262 carry the line and the ` ` assertion.
UNREAD: none.

ROW: internal/forkquery/labdata/textvectors_test.go (clean, missing 1)
VERDICT: NOT-A-DROP (same artefact: separator characters in a test string literal; file byte-identical to HEAD).
EVIDENCE: cmp HEAD vs wt: identical.
UNREAD: none.

ROW: internal/handler/dataset.go (conflict, missing 2)
VERDICT: (a) `operationLog.Code = int(common.CodeArgumentError)` [11->1]: C16 + RESOLVED-IN-CONFLICT (res_G2a.md:45-49,169). The tag removed the handler-local operationLog in favour of `common.StartOperationLog(c, ..)` / `defer common.FinishOperationLog(c)` (5cc37f896; CE stubs at tag:internal/common/stub.go:84-90 are empty bodies). The 10 dropped writes are the auto-merged error paths in CreateDataset, UpdateDataset and DeleteDatasets (HEAD diff hunks: `operationLog.Code = ...; operationLog.Error = err` before `return`). The remaining 16 `operationLog` occurrences in wt are the conflict sides, the helper `datasetAppQuotaRefused` and the fork block; C16 says "Strip them". (b) `user, errorCode, errorMessage := GetUser(c)` [4->3]: TAKEN with (a): DeleteDatasets became `_, errorCode, errorMessage := GetUser(c)` because `operationLog.UserID = user.ID` is gone.
EVIDENCE: res_G2a.md:49 "wt:592 in UpdateDataset ... `operationLog.Code = int(common.CodeServerError)` refers to the removed variable; delete that line"; res_G2a.md:169 "remove every `operationLog` use (2 hunks + wt:592 + the helper)"; PLAN C16 "`operationLog` uses, including the clean-merged `datasetAppQuotaRefused` helper | Strip them"; tag:internal/common/stub.go:84,90 `func StartOperationLog(_ *gin.Context, _ string) {}`.
UNREAD: whether the tag's CE audit hooks being empty stubs means the lab loses the per-request audit record that HEAD wrote with `common.Audit(operationLog)` (that is upstream's intended CE behaviour; the lab has no ee repo). The plan does not mention the audit-record loss as such.

ROW: internal/handler/dify_retrieval_handler.go (conflict, missing 1)
VERDICT: TAKEN (D4/D8, access model adopted whole). HEAD:352 `if req.UseKG {` (the v1.0.0 optional-KG block) became the tag's `if req.UseKG && canReadWholeDataset {` (tag:...:350, wt:389) preceded by the `hasMetadataFilter`/`readableDocumentIDs` coverage check (wt:379-388). The lab's own `if req.UseKG { RefuseDatasetFeature(...) }` guard at HEAD:280 survives at wt:296. res_G3.md:84 (the only hunk for the file) covers the records builder, not this; the UseKG change was auto-merged from the tag.
EVIDENCE: wt:internal/handler/dify_retrieval_handler.go:296 (lab guard kept), :379-389 (tag's coverage rule); PLAN D8 "Adopt it whole".
UNREAD: whether the lab fork path (`retrievalFork`) needs the same readable-coverage rule for KG; the plan lists no row for it (the fork branch skips `ListReadableDocumentIDs`, res_G2a.md:186 -> §8 U1 check, a different file).

ROW: internal/handler/document_test.go (clean, missing 5)
VERDICT: TAKEN (D8). All 5 lines come from one removed test, `TestUploadDocumentsHandler_DeniesNonNormalTeamRole` (HEAD:~1019-1052: `setupUploadHandlerDB(t, "admin")`, `orig := dao.DB; dao.DB = db; t.Cleanup(...)`, `fake := &fakeDocumentService{}`, `json.Unmarshal(w.Body.Bytes(), &resp)`), which the tag deleted: it existed at the merge base (`git show db1cd5929:<f>` has it), is absent at v1.1.0, and it pinned that a team `admin` role cannot upload, which contradicts D8's "tenant admins count as members". The second `fake := &fakeDocumentService{}` [12->10] is `TestStopParseDocumentsHandler_NotAccessible`, rewritten by the tag to `&fakeDocumentService{stopErr: permission.ErrPermissionDenied}`.
EVIDENCE: diff HEAD->wt `-func TestUploadDocumentsHandler_DeniesNonNormalTeamRole` and `-fake := &fakeDocumentService{}` / `+fake := &fakeDocumentService{stopErr: permission.ErrPermissionDenied}`; PLAN D8 "L29 records these deviations from the fork rule: owner = creator; tenant admins count as members; document access requires both checks (AND)".
UNREAD: the plan names no pin for "non-normal team role upload"; U4's "admin on a team dataset" fork_eval pin (PLAN §2 Access) is the nearest. No lab-added code is lost.

ROW: internal/ingestion/service/ingestion_service.go (conflict, missing 2)
VERDICT: RESOLVED-IN-CONFLICT (res_G2a.md:65-66) + C19. `return err` and `return nil` [7->6 each] are the old returns of `completeOrSettle` / `settleToTerminal` (HEAD:~1110-1113, ~1137-1150). The tag changes both to return `(entity.TaskStatus, error)` (`return "", err`, `return entity.TaskStatusDone, nil`, TaskStatusCancel, TaskStatusFail), so those exact lines vanish. res_G2a.md:66 gives the merged signature `(ctx, taskID string, stamp *int32) (entity.TaskStatus, error)` with the lab's stamp branch kept.
EVIDENCE: res_G2a.md:66 "combine: signature (ctx, taskID string, stamp *int32) (entity.TaskStatus, error); stamp branch returns entity.TaskStatusDone, nil on success, "", backoff.Permanent(err) ..."; PLAN C19 "the Nack hunk sits in the lab-modified settleMessage | DZ, DL; check placement".
UNREAD: the unconflicted tail of `settleToTerminal` (clean-merged to the tag form in wt) was read in the diff only.

ROW: internal/ingestion/service/nil_database_guard_test.go (clean, missing 1)
VERDICT: C41. The 3-arg `newUnitIngestor("test", 1, []string{"pdf"})` [3->1]: HEAD:37,:49,:62; the tag's 2-arg form (`0cef432bd`) was auto-merged at :37 and :49 (wt:37,:49), the lab-added third site at wt:62 still has the 3-arg call and fails to compile against `newUnitIngestor(name string, maxConcurrency int32)` (wt test_helpers_test.go:43).
EVIDENCE: PLAN C41 "`ingestion/service/nil_database_guard_test.go:62` | 3-arg `newUnitIngestor` | 2-arg form (`0cef432bd`)". Missing count 2 = the two already-converted sites; the C41 site is the remaining :62.
UNREAD: none.

ROW: internal/pyvalue/parsefloat_test.go (clean, missing 1)
VERDICT: NOT-A-DROP (separator-character artefact; the file is byte-identical to HEAD).
EVIDENCE: cmp HEAD vs wt: identical.
UNREAD: none.

ROW: internal/server/admin/server.go (FILE-GONE, 3 lab-added lines)
VERDICT: MOVED + RESOLVED-IN-CONFLICT (res_G1.md:168-169). The file moved to internal/admin/server.go (`UU`). The 3 lab-added lines (the "After SetLogger" comment and `if err := adminService.Bootstrap(args.InitSuperUser); err != nil { return fmt.Errorf("bootstrap the default superuser: %w", err) }`) are present in wt:internal/admin/server.go (moved.py: 3 added, 0 missing; `Bootstrap` at wt:121, inside the conflict). res_G1.md:169 resolves hunk 2 to "`if err := adminService.Bootstrap(arguments.InitSuperUser); err != nil { return ... }` ... with no `SetLogger`" (renamed `args`->`arguments`, comment dropped on purpose: the tag sets the logger in runServer).
EVIDENCE: res_G1.md:169 quoted above; PLAN C7 (admin bootstrap, keep `Bootstrap` and its error return, L33).
UNREAD: none.

ROW: internal/server/api/server.go (conflict, missing 2)
VERDICT: (a) `return err` [7->6]: TAKEN (tag restructure of api.Run). It is HEAD:~91-93 `if err := startServer(ctx, serverName, args); err != nil { return err }`; the tag deleted `startServer`, folded it into `Run(ctx, serverName, arguments, agentServices)` and moved tokenizer / query-builder init out (wt:63-64). (b) `if err != nil {` [5->4]: TAKEN by G1-c. It is HEAD:~443-445 `_, err := channels.Start(ctx, agentService); if err != nil { return fmt.Errorf("start chat-channel: %w", err) }`. The tag removed channels from the API server (chat channels run in the new `--chatter` mode; wt:306-307 installs `NewChatChannelRuntimeCache` instead). `channels.Start` is v1.0.0 upstream code (`git show db1cd5929:internal/server/api/server.go` line 371). The lab compose has no chatter container, so no process starts chat channels after the merge; PLAN G1-c: "Chatter is allowed ... Chatter needs a `--chatter` service in compose only if channels are wanted; not in this merge."
EVIDENCE: res_G1.md:146-149 (api/server.go has one hunk: imports) and :349; PLAN G1-c (§1) and §3 G1 "Heartbeat ... chatter/server.go:54"; tag:internal/server/api/server.go has no `channels` reference (git grep v1.1.0).
UNREAD: whether the lab runs any chat-channel rows in production-like use (lab DB); G1-c records the deployment omission but not its effect on existing channel rows.

ROW: internal/service/chat_pipeline.go (conflict, missing 1)
VERDICT: TAKEN (tag signature change; not a lab line). `kbIDs []string,` [2->1] is the parameter line of `fetchAggregateChunks` (HEAD:4397). The tag changed it to `kbs []*entity.Knowledgebase,` with `kbIDs := kbIDStrings(kbs)` in the body (tag:...:5007-5009), and the caller passes `kbs` (tag:5273; wt:5514). wt:5244-5251 equals the tag. The lab's other `kbIDs []string,` (HEAD:2865) survives at wt:3694; the lab never touched `fetchAggregateChunks` (identical at base and HEAD for the removed text).
EVIDENCE: wt:internal/service/chat_pipeline.go:5244-5251 `kbs []*entity.Knowledgebase, ... kbIDs := kbIDStrings(kbs)`; res_G3.md:9-16 lists the file's 4 conflict hunks (none is this function), so the change is an auto-merge of the tag's D8/D4 reshaping.
UNREAD: why the tag passes `kbs` (readable-dataset or tenant narrowing); no lab dependency found (the sweep line is a signature, and all call sites in wt use `kbs`).

ROW: internal/service/chat_session.go (conflict, missing 3)
VERDICT: (a) `case float64:` and `case string:` [3->2 each]: TAKEN (upstream dedupe `91c702e86` "Converge hand-written helpers to shared stdlib and common symbols"). Both are inside `floatValue` (base line :973, unchanged by the lab), now `return common.ToFloat(value)` (wt:1033); `common.ToFloat` (tag:internal/common/type_conversion.go:70-95) has the same cases (float64/32, int/32/64, json.Number, TrimSpace'd string). (b) `if len(sessionIDs) == 0 {` [3->2]: TAKEN (D8, A1). The dropped one is HEAD:~322 inside `DeleteSessions` delete_all: the lab's `sessionScope`/`ScopeNone` block (`sessionIDs = sessionScope.ResourceIDs ...; if len(sessionIDs)==0 { return success }`) became the tag's `chatSessionOwnerFilter(...)` + `ListByResourceIDs(..., nil, "", "", ownerFilter, ...)` (wt:317-324); the later `if len(sessionIDs) == 0` after the list loop is kept (wt:~333).
EVIDENCE: wt:internal/service/chat_session.go:1033 `return common.ToFloat(value)`; wt:317-324 ownerFilter form; PLAN D8 "Adopt it whole ... A1's GetSession narrowing"; res_G3.md:37-47 (the file's hunks; this block is auto-merged).
UNREAD: the plan's A1 text names `GetSession`, not `DeleteSessions delete_all`; I did not trace whether `chatSessionOwnerFilter` with OperationDelete reproduces the lab's ScopeNone-empty behaviour for a chat owner who did not create the sessions (that is the D8 deviation list's territory).

ROW: internal/service/chunk/chunk.go (conflict, missing 2)
VERDICT: (a) `lockKey := bucket + "/" + chunkID` [3->2]: RESOLVED-IN-CONFLICT (res_G3.md hunk 18, the `removeChunkImage` tail) + TAKEN. HEAD:2054 is in `removeChunkImage`, whose parameter the tag renamed `chunkID` -> `objectKey` (content-addressed image keys, `4572889e8`/`4651debf1`/`72ea8b06d`); wt:2860 `lockKey := bucket + "/" + objectKey` carries the tag form. The conflict at wt:~2864-2879 still shows the HEAD side `Remove(ctx, bucket, chunkID)` (undefined name after the rename) and the tag's `ObjExist` probe; res_G3 hunk 18 resolves it to "the tag's `objectKey` parameter with the lab's unprobed `Remove(ctx, bucket, objectKey)` under the per-chunk lock". (b) `if err != nil {` [42->39]: TAKEN (tag rewrites). Net of the tag-owned blocks, all present in base and HEAD with the lab not having touched them: cross-language/keyword chat-model fetch (-> `auxChatRef.Invoke` group failover), the `Retrieval` call and `Search` call (-> failover closures and `invalidPrefix`), `getAccessibleKnowledgebase` x3 (-> `service.CheckDocumentWrite`, D8), `decodeChunkImageBase64` block (-> content-addressed keys), `UpdateChunks` (-> derive + `beginChunkEditEE`), `markWikiDirty` after delete. res_G3.md rows 1-18 resolve the 18 conflict hunks; the clean-merged remainder is the tag's.
EVIDENCE: res_G3.md:132-158 (hunk table, row "chunk.go | 18 (@2868 ...)" and the "Clean-merged but wrong (chunk.go)" list); counts: each removed block's first line is present in base=1/head=1/tag=0.
UNREAD: wt:1720 and :1734 still hold 5-argument `markWikiDirty(...)` calls (the tag's has `, editVersion` / `, historyVersion` as a 6th argument); they sit in HEAD-side conflict text and res_G3 hunk 6 says "the tag's derive-before-write and post-write tail" for that region. I did not verify that the res row removes every 5-arg call, so this is a U3 compile check, not a drop.

ROW: internal/service/dataset/crud.go (conflict, missing 2)
VERDICT: TAKEN (D6, `085dc5e88` error-text redaction adopted). Both lines are `errors.New("database operation failed")` returns (HEAD:405,411,468,1070 for the 3-value form; HEAD:992 for the 4-value form); the tag changed them to `fmt.Errorf("database operation failed: %w", err)` (wt:427,433,491,1418; wt:1348). The 6 sites are auto-merged. This is the exact leak D6 accepts: the wrapped cause now reaches the handler's `err.Error()` body.
EVIDENCE: PLAN D6 "Adopt upstream ... U10 enumerates the lab-written error values that now reach an `err.Error()` body, checks them for credentials, DSNs and paths, and redacts those sites one by one"; res_G3.md:130 names `service/dataset/{crud,...}.go` among the ~30 per-site files.
UNREAD: crud.go's wrapped errors are SQL/driver errors on dataset reads; whether U10 will list these 6 sites is not shown (the plan names the files, not the sites).

ROW: internal/service/dataset/search.go (conflict, missing 1)
VERDICT: TAKEN. `if err != nil {` [12->11]: the removed blocks are v1.0.0 lines (present at base, HEAD, absent at tag; the lab diff on this file adds 68 lines elsewhere): the tenant-default chat-model fetch for `meta_data_filter` (-> readable-document narrowing, `ListReadableDocumentIDs`, D8) and the keyword-extraction chat model (-> `ChatModelRef.Invoke` group failover). Replaced blocks carry their own error checks (wt:331-362, :391-402). The conflict hunk itself is res_G2a.md:31 / :176 ("keep the fork block, take `filterChatRef`").
EVIDENCE: res_G2a.md:31,176; wt:internal/service/dataset/search.go:340-345 `docIDs, err = service.ListReadableDocumentIDs(...) ... fmt.Errorf("failed to resolve readable documents: %w", err)`; PLAN §3 G2a (Q4, the fork branch's skip of `ListReadableDocumentIDs`, goes to §8 as a U1 check).
UNREAD: none beyond Q4, already a U1 item.

ROW: internal/service/dataset_artifact_service.go (FILE-GONE, 13 lab-added lines)
VERDICT: MOVED + RESOLVED-IN-CONFLICT (res_G3.md:127-128). The file moved to internal/service/datasetartifact/service.go (`D` old path in wt; moved.py: 13 added, 0 missing). All 13 lines are present in the new file only on the conflict's HEAD side (struct field `docEngine`, `engine()` accessor, `s.engine()` calls, the keyword-search `engine.RefuseDatasetFeature(ctx, s.engine(), engine.FeatureWikiGraphKeywordSearch, ...)`). res_G3.md:127 resolves: "take-tag; delete the lab's `engine()` and change its remaining caller (the lab feature gate ...) to `s.compiledSearchEngine()`". So the lab's gate survives, the accessor lines go on purpose.
EVIDENCE: res_G3.md:127-128, :254 "service/datasetartifact/service.go: take-tag (`compiledSearchEngine`), rename the lab feature-gate caller"; PLAN C26 ("`feature_gate_test.go:137` ... Moved package, old signature | Adapt").
UNREAD: none.

ROW: internal/service/document/document_apply_parser_config_test.go (conflict, missing 1)
VERDICT: RESOLVED-IN-CONFLICT (res_G2b.md:286, :363, :483). HEAD:106 `result, code, err := testDocumentService(t).ApplyDatasetParserConfig(documentTestContext(t.Context()), "kb-1")` became the tag's 3-argument call `..., "kb-1", nil)` (wt:109, auto-merged); the other occurrence is in a conflict.
EVIDENCE: res_G2b.md:483 "service/document/document_apply_parser_config_test.go | combine: tag 3-arg calls + lab stricter assertions"; res_G2b.md:363 "the 3-arg ApplyDatasetParserConfig (auto-merged)".
UNREAD: none.

ROW: internal/service/document/document_test.go (conflict, missing 1)
VERDICT: RESOLVED-IN-CONFLICT (res_G2b.md:303) + TAKEN. The dropped `svc.metadataSvc = service.NewMetadataServiceForTest(dao.NewKnowledgebaseDAO(), engine)` [9->8] is the whole test `TestBatchUpdateDocumentMetadatasDoesNotReplaceWhenCurrentSearchIsStale` (HEAD:~4395-4422), a v1.0.0 test (body identical at base and HEAD, absent at the tag, deleted by upstream `3d9a070f8` "correct type conversion and save behavior", which also makes `BatchUpdateDocumentMetadatas` return `CodeServerError` when any document `failed`). res_G2b.md:303 drops `staleSearchMetadataDocEngine` as "no user left in the merged tests"; wt still has two `type staleSearchMetadataDocEngine struct` (wt:522 and :535, conflict text) to be reduced to none.
EVIDENCE: res_G2b.md:303 "combine: drop `staleSearchMetadataDocEngine` (no user left in the merged tests); keep the lab's `failingDeleteMetadataEngine.SearchMetadata`"; PLAN §2 "L6 twin: ... `BatchUpdateDocumentMetadatas` counts a lease refusal as `failed` -> `CodeServerError`" (the tag's `failed` rule is the same behaviour).
UNREAD: whether the stale-search property the removed test pinned ("author preserved when the current search is stale") still holds at the tag (the tag's semantic change replaced the merge with complete-map writes; res_G2b did not discuss it). No lab-added line is lost.

ROW: internal/service/file/file_folder.go (conflict, missing 1)
VERDICT: TAKEN (D8; res_G2b.md:139,160). `if file.Type == FileTypeFolder {` [3->2] is the per-entry kind computation of the lab's `ListFiles` visibility filter (HEAD:~124-150: `GetByPfID(..., visibilityScope.Apply)`, `refs`, `checker.FilterAccesses`, "fail closed ... ErrPermissionDenied"). The tag lists by owner in SQL: `GetByPfIDForOwner(ctx, dao.DB, tenantID, accessUserID, pfID, ...)` after `checkFilePathAccessForOwner` (wt:117-126). The `kind` computation in `CreateFolder` hunk 2 is also removed by res_G2b.md:146 ("drop the grant and the now-unused `kind` computation").
EVIDENCE: res_G2b.md:136-146 (file_folder.go hunks 1-2), :160 "Listing/path resolution take `accessUserID` (3b0e4d04e ...)"; PLAN D8 "owner = creator".
UNREAD: whether `FilterAccesses` (the lab list's AND check of the permission resolver) has a pin among U4's "M1-M6 cells"; the plan names none for file listing.

ROW: internal/service/file/file_upload.go (conflict, missing 1)
VERDICT: TAKEN (D8; res_G2b.md:154,317,509). `return nil, err` [8->7] is the error return of `if err := permission.NewDatabaseChecker(dao.DB).CheckFeature(ctx, "file", permission.ActionWrite); err != nil { return nil, err }` in UploadFile (HEAD:~41); the tag removed `CheckFeature(ctx, "file", ActionWrite)` from `CreateFolder` and `UploadFile` as part of the access model (res_G2b.md:154 "auto-merged. Part of the D8 access ...", :317, :509).
EVIDENCE: res_G2b.md:509 "Decision 8 (access model): ... `CheckFeature` removal in `CreateFolder`/`UploadFile`".
UNREAD: none.

ROW: internal/service/ingestion_task_service.go (clean, missing 1)  [flagged by the plan]
VERDICT: TAKEN (tag `retryWithFreshRunIdentity`; C20 for the neighbouring cancel-flag removal). The one missing `return nil, err` [37->36] is HEAD:~970 in `createAndEnqueueWithKBCache`, FAILED/STOPPED branch: `existing, err = s.transition(ctx, existing.ID, common.CREATED); if err != nil { return nil, err }`, a v1.0.0 line (base has `originalStatus := existing.Status`; tag and wt have 0). The tag replaced that branch with `boundLogID, err := s.retryWithFreshRunIdentity(...)`; `return nil, fmt.Errorf("retry run identity for task %s: %w", existing.ID, err)` (wt:1115). Along with it, the base's `rollbackRetriedTask` and `clearCancelFlag` (base=2 and 4 uses, tag=0, wt=0) are gone: the Redis cancel flag is removed by `03c422f7a`, which C20 takes. The other candidate, the RUNNING stop `return nil, err`, moved into the new `stopRunningTask` (wt:~544-574) and nets to zero. All lab-added code in the file is present: resetDocumentForRun, stopUnstartedTask, supersedeLogTimeout, MarkCompletedIfGeneration (the script reports no other missing line).
EVIDENCE: wt:internal/service/ingestion_task_service.go:1112-1116 (`retryWithFreshRunIdentity`), :538-575 (`stopActiveTask` -> `stopRunningTask`); PLAN C20 "`03c422f7a` removes the Redis cancel flag | Take it; confirm a lease-lost cancel stays distinct from a user stop (pin)"; C19.
UNREAD: whether the clean-merged `stopActiveTask` (tag's `transitionFrom([CREATED,SCHEDULED])`) coexists with the lab's `stopUnstartedTask` call site (HEAD diff: `stopped, err := s.stopUnstartedTask(ctx, taskID, task.Status)` is present in wt, so it is a second stop path; I did not trace which entry points use which). No dropped lab line.

ROW: internal/service/nlp/retrieval.go (conflict, missing 1)
VERDICT: TAKEN (tag model-group failover; res_G3.md:248). HEAD:1057 `return nil, err` after `embModel.Embed(...)` in the query-embedding function is now `return nil, fmt.Errorf("%w: query embedding failed: %w", ErrEmbeddingModelSide, err)` (wt:1189), the marker the failover wrapper reads. The base has two `return nil, err$` there; the lab did not edit it.
EVIDENCE: wt:internal/service/nlp/retrieval.go:1189; res_G3.md:213-215 (the file's 3 hunks are imports, `selectsVectorColumn`, file tail; none is this line), :255.
UNREAD: none.

ROW: internal/service/search.go (clean, missing 4)
VERDICT: TAKEN (D4 `6a449a876` / D8). Two groups: (1) HEAD:~321-328 `for _, datasetID := range datasetIDs { if err := permission.NewDatabaseChecker(dao.DB).CheckResource(ctx, permission.ResourceRef{ Kind: ResourceKindDataset, ID: datasetID }, permission.OperationUse) ...}` in PrepareCompletion became the tag's one batched call `checkDatasetsUsable(ctx, newDatasetUseChecker(dao.DB), datasetIDs)` (wt:372-374; `permission.CheckResources`, wt:321-335); (2) HEAD:~529-532 `CheckResource(... ResourceKindSearchApp ... OperationUpdate)` in UpdateSearch became `checkSearchUpdatePermission(ctx, searchID)` (wt:574), whose CE stub performs the identical CheckResource (wt:internal/service/stub.go:452-457). The lab-added per-dataset use check on submitted `kb_ids` in UpdateSearch (wt:615) and `forkprofile.RefuseMixed` (wt:626) are present.
EVIDENCE: wt:internal/service/search.go:321-335, :372, :574, :615, :626; wt:internal/service/stub.go:452-457; PLAN D4 "Take `NewDatabaseChecker`".
UNREAD: none.

ROW: internal/service/skill_space.go (clean, missing 1)  [flagged by the plan]
VERDICT: TAKEN (D8; a4b05638c). The missing `return err` [2->1] is the error return of the lab's two-step grant in `CreateSkillSpace`'s transaction: `checker := permission.NewDatabaseChecker(tx); if err := checker.GrantResourceOwner(ctx, ResourceRef{Kind: ResourceKindFolder, ID: folderID}); err != nil { return err }; return checker.GrantResourceOwner(ctx, ResourceRef{Kind: ResourceKindSkillSpace, ID: spaceID})`. The tag no longer grants a Folder owner (file and folder access is derived from `file.user_id`, res_G2b.md:136-141), so wt:342 is the single `return permission.NewDatabaseChecker(tx).GrantResourceOwner(... ResourceKindSkillSpace ...)`. The folder row still carries `UserID: userID` and `CreatedBy: userID` (wt:303-310), and the lab's `LockParentFolder` stays (wt:336).
EVIDENCE: wt:internal/service/skill_space.go:303-310, :336-342; res_G2b.md:136-141 "`GrantResourceOwner` is no longer called for files/folders anywhere at the tag"; PLAN D8.
UNREAD: whether any other skill-space writer still grants a Folder owner or reads a Folder grant (e.g. folder rows created by other skill-space paths); not searched.

ROW: internal/syncer/connector/rest_api_r7_test.go (clean, missing 1)
VERDICT: NOT-A-DROP (separator-character artefact; file byte-identical to HEAD).
EVIDENCE: cmp HEAD vs wt: identical.
UNREAD: none.

ROW: vision_sidecar/harness/wp9_store_goldens.py (clean, missing 2)
VERDICT: NOT-A-DROP (same artefact: `\x0b` and separator characters inside string literals; file byte-identical to HEAD).
EVIDENCE: cmp HEAD vs wt: identical.
UNREAD: none.

ROW: vision_sidecar/testdata/wp9_store_goldens.json (clean, missing 1)
VERDICT: NOT-A-DROP (same artefact; file byte-identical to HEAD).
EVIDENCE: cmp HEAD vs wt: identical.
UNREAD: none.

ROW: web/src/hooks/use-llm-request.tsx (conflict, missing 1)
VERDICT: TAKEN (D8). `const { data: models } = useFetchAllAddedModels();` [2->1] is in `useFindLlmByUuid`, whose tag form is `useFindLlmByUuid(resourceTenantId?: string, accessUserId?: string | null)` calling `useFetchAllAddedModels(undefined, resourceTenantId, accessUserId)` (wt:278-286). Both new parameters are optional, so the lab callers (`useFindLlmByUuid()` in agent-form, chat-settings, next-multiple-chat-box) still compile.
EVIDENCE: wt:web/src/hooks/use-llm-request.tsx:278-286; res_G4.md:42-44,168 (the file's 2 import hunks and the `image2text` group note); PLAN D8 "the web on upstream's request shapes (D14 precedent, L29)".
UNREAD: whether the lab's fork-profile callers should pass the resource tenant (the tag's callers do); the plan lists no web row for it.

ROW: web/src/pages/agent/version-dialog/index.test.tsx (FILE-GONE, 24 lab-added lines)
VERDICT: MOVED + RESOLVED-IN-CONFLICT (res_G4.md:138-144). The file is the tag's rename `version-dialog/index.test.tsx` -> `version-history/index.test.tsx` (`4f04455cb`); the wt file is `UU`. 23 of 24 lab-added lines are present there; the one missing, `renderDialog();` [10->1], is the old harness call of 9 v1.0.0 tests that the tag rewrote to `renderPage()`; the 1 remaining call is the lab's delete-confirmation describe (wt:276-308, conflict). res_G4.md:144 rewrites the lab's pin onto `renderPage()` as `describe('AgentVersionHistory delete confirmation text')`, keeping `flow.version.deleteAgentConfirmContent` vs `flow.version.deleteConfirmContent` on `mockIsPipeline`.
EVIDENCE: res_G4.md:138-144 hunk 2 ("keep the tag's restore-navigation describe as is, and keep the lab's pin as a new describe ... on the tag harness"); wt:web/src/pages/agent/version-history/index.test.tsx:276-308.
UNREAD: none.

ROW: web/src/pages/dataset/dataset/parsing-status-cell.test.tsx (conflict, missing 3)
VERDICT: C43 + RESOLVED-IN-CONFLICT (res_G4.md:104-112, :176). `renderCell({` [5->3] is two lab tests ("asks for confirmation before dropping existing chunks", "re-parses a chunkless document straight away", plus the missing-binding pair at HEAD:404,427) that call the old single-component render; the tag splits `ParsingStatusCell` / `ParseCell`, and wt calls `renderParseCell({` for them (wt:362,375,524,547). `showChangeParserModal: jest.fn(),` and `showLog: jest.fn(),` are the old props of the one render helper; the tag's harness passes `record: createRecord(overrides), showLog: mockShowLog` (wt:97-98).
EVIDENCE: PLAN C43 "`parsing-status-cell.test.tsx:149,387` render `ParsingStatusCell` | Retarget to `ParseCell`"; res_G4.md:176 "parsing-status-cell.tsx/.test.tsx: take-tag structure, re-seat 3 lab changes into ParseCell, retarget 2 lab tests to ParseCell".
UNREAD: the C43 line numbers (:149,:387) are the pre-merge HEAD locations; the wt already uses `renderParseCell` for four tests, and I did not confirm that all four call sites type-check.
