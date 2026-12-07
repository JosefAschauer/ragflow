ITEM: R4 EXPLAIN (res_G2a Q7)
ANSWER: The tag's R4 locking read uses the non-unique secondary index `idx_ingestion_task_dataset_status` (ref on `dataset_id`, covering, "Using filesort" for `ORDER BY id`), not the PK. So the next-key locks cover the `dataset_id` prefix range of that index plus the PK records of the matched rows, as res_G2a R4 intended. The log delete uses `idx_ingestion_task_log_task_id` (range); the task delete uses PRIMARY (range). The schema is identical at HEAD and v1.1.0 (`internal/entity/ingestion_task.go:21-25,48-54` at both refs), so lab evidence holds for the merged schema.
EVIDENCE: lab MySQL 8.4.5 `ragflow_go`. EXPLAIN `SELECT id FROM ingestion_task WHERE dataset_id=? ORDER BY id FOR UPDATE` → type ref, key idx_ingestion_task_dataset_status, rows 55 / 17 / 1 for the largest dataset (55 tasks), a middle one (17) and an absent id; TREE: "Sort: ingestion_task.id -> Covering index lookup … using idx_ingestion_task_dataset_status". Statement source: v1.1.0:internal/service/dataset/crud.go:565-569. SHOW INDEX: ingestion_task has PRIMARY(id), unique idx_ingestion_task_document_id, idx_ingestion_task_dataset_status(dataset_id,status), …; ingestion_task_log has idx_ingestion_task_log_task_id(task_id); file2document has idx_file2document_document_id and _file_id.
METHOD: EXPLAIN (plain, not ANALYZE) on lab MySQL
FLIPS: none (A1 / DX stand; §5 "R4's EXPLAIN still open" closes)
UNREAD: plan stability on a much larger table where one dataset holds most rows (229 tasks / 130 datasets today; cardinality 130 on dataset_id). Small-table caveat only; selectivity improves with growth.

ITEM: §6.2 legacy marker and session_snapshot
ANSWER: `system_settings.mysql_migration.database.version = v1.0.0.1` (below v1.0.0.2 and v1.0.0.5, so af492ba97's step and `removeLegacyAgentSessionWorkflows` both run on the first --migrate). `model_type.layout = vision128-decision512`. `user_canvas_version.session_snapshot` does NOT exist on the lab DB, and table `agent_checkpoint_workflow` does not exist. The tag's migration tolerates both: it iterates actual columns (v1.1.0:internal/dao/agent_session_dsl_migration.go:52-75) and guards the table drop with HasTable (:143). Rows touched: api_4_conversation 0 rows (columns dsl, version_title present → both dropped), user_canvas_version 0 rows.
EVIDENCE: SELECTs on lab MySQL (system_settings; information_schema.columns: api_4_conversation = id,name,dialog_id,user_id,exp_user_id,tokens,source,dsl,duration,round,thumb_up,errors,version_title,create_*,update_*; user_canvas_version = id,user_canvas_id,title,description,release,dsl,create_*,update_*,alias).
METHOD: SELECT
FLIPS: none. Dry-run dependency for §6.4: `removeLegacyAgentSessionWorkflows` selects `runtime_state` (v1.1.0 …agent_session_dsl_migration.go:84,104), absent on the lab DB today; the baseline's AutoMigrate of API4Conversation must add it (and `agent_version_id` for the index at :40) before this step. §6.4 dry run confirms.
UNREAD: whether the merged MigrateLegacy order runs AutoMigrate before migrateAgentSessionVersions (res_G1.md:300-306 says it does; not re-read).

ITEM: §6.2 D8 data count (advisor binding)
ANSWER: No lab resource has a creator other than its tenant owner: knowledgebase 27 rows, created_by<>tenant_id 0; dialog 29 rows, user_id<>tenant_id 0; search 0 rows; connector 0 rows. user_tenant has 4 rows, all role=owner (no member/admin rows). Every tenant id is a user id.
EVIDENCE: SELECT counts on lab MySQL.
METHOD: SELECT
FLIPS: none. D8's owner=creator deviation changes no access on lab data today.
UNREAD: none

ITEM: B-DETAIL live check (res_G4.md:191)
ANSWER: Live `GET /api/v1/datasets/119fa2d4b2a511f181271de208d4ec14` (fork-profile, API token of its tenant) on the running lab build: code 0, `tenant_id` present, `user_id` absent, `fork_profile` present. This matches the code read: `user_id` comes with the tag's `datasetToMap` (60d466f44, wt utils.go:127, clean-merged). Lab DB: knowledgebase 27 rows, user_id empty 0, user_id = created_by 27, so the merged response carries a real value.
EVIDENCE: curl inside ragflow-go-app-api-1; SELECT on lab MySQL. (A first GET on a dataset of another tenant answered 404, which is expected under tenant scoping.)
METHOD: live GET + SELECT
FLIPS: none (G4 assumption holds after the merge)
UNREAD: none

LEAD VERIFICATION of u1_ingest_web.md:
- B-GUARD verified: v1.1.0 `validateDocumentModifiable` has one caller (document_dataset_update.go:521); HEAD handler/document.go:1751-1763 routes a fork dataset to UpdateForkDocument and returns first. The C29 condition is false: the web guard is not extended for the fork ChunkMethodDialog; the two query keys are still refreshed. This applies C29's own condition and changes no ruling.
- B-L34 verified: HEAD document_dataset_update.go:803,1062 (14-value set); v1.1.0 test :294-295 rows general/audio/outline/summary/enriched. REVIEW ROW: res_G2b's default keeps the lab vocabulary (fork Python validate_document_chunk_method) and drops the tag's four rows. That rejects upstream templates on upstream-profile datasets, which conflicts with the scope memory "every upstream feature stays". Candidate resolution: apply the lab vocabulary only to fork-profile datasets, and the tag's registry.IsValid otherwise. Sent to review as a single row.

LEAD VERIFICATION of u1_locks_misc.md:
- C-Q3 verified: v1.1.0:internal/service/user_delete.go:584 removes ingestion tasks before documents (:602) in one tx (task-then-document). wt:internal/service/user_delete.go:1230-1244 (HEAD side of the conflict hunk) removes documents, then lockDeletedTasks (L18 comment). BINDING ON U3: that hunk keeps the HEAD order. This clarifies DX-u; it is not a flip.
- C-RC68 verified: v1.1.0:internal/syncer/sync_runner.go: a per-file error becomes firstErr and is returned (:254-271, :376-389), and Run returns before CompleteSync (:178-184), so poll_range_end does not advance. RC-68's Go premise is wrong. Register re-triage at U14 (lab writer). New residual for U14: a file that keeps failing fails the whole task and the connector goes to FAIL.
- C-HB: receiver is CE at the tag (agent read; route/handler/service/state untagged, stub.go `!ee`). Not lead-reread: it does not flip a ruling.

LEAD VERIFICATION of u1_sweep.md (35/35 rows, join check in code, 0 UNCOVERED):
- NOT-A-DROP rows verified: all six files `cmp`-identical between 5df5bd9ce and the worktree (script splitlines artifact). Script fix (sweep gap 9) goes into U3's rerun.
- Gap 1 verified: wt:internal/engine/infinity/metadata.go:217-219 carries the stale "merged record" comment; U3 deletes it (no plan row named the file; covered by the replace-metadata ruling, res_G3.md:124).
- Gap 3 closed: HEAD common.Audit is a CE no-op (5df5bd9ce:internal/common/stub.go:54), so C16's strip loses nothing in this build.
- Gap 2 (no chatter container, so chat channels do not start after the merge): G1-c already says "not in this merge"; recorded as a deferred-refusal note for U14, with the existing channel rows untouched.
- Gap 4 (5-arg markWikiDirty in conflict text, wt chunk.go:1720,1734): U3 compile item.
- Gaps 5, 6, 8 (chat_session delete_all scope; removed team-admin upload denial pin vs D8 "admins count as members"; dify KG canReadWholeDataset vs fork retrievalFork): D8 cross-checks, read with the access report.
- Gap 7 (deleted stale-search author test): U3 item; check the property at the tag.

ADVISOR CLOSE PASS (second DB batch, lab MySQL, read-only):
- api_token: 2 rows, user_id empty 0, user_id<>tenant_id 0 (RV-2: both identities coincide on lab data).
- Dataset-owning tenants: 2; tenants without a valid self membership row: 0 (RV-3: no owner lockout). user_tenant: 4 rows, all self, status 1, role owner.
- document: 116 rows, created_by empty 0, created_by<>dataset creator 0 (RV-1: no visible change today).
- knowledgebase.permission: me 25, team 2.
- EXPLAIN dataset-delete document read `kb_id=? ORDER BY id FOR UPDATE`: ref idx_document_kb_id (covering).
- EXPLAIN apply-parser-config page `kb_id=? AND id>? ORDER BY id LIMIT 200 FOR UPDATE`: range on PRIMARY, Using where, filtered 10% → RC-563.
LEAD READS (tag side): policy.go:537-543 (owner, then private deny); database_source.go:1028-1045 (document owner = UserID|CreatedBy, dataset visibility); user.go:818-835 (token → api_token.user_id); stub.go:23 isTenantRoleID `!ee` false; search.go:646-647 GetDetail CheckResource; HEAD route/handler.go:48 (req.UserID only); go_lab_rebase_prompt.md:1972-1975 (declined port = tenant.status); :2876 (L34 rc3 note); builtin_registry.go:22-36 (tag registry names); HEAD validDocumentChunkMethods reached only from validateDatasetDocumentUpdate (:514/:528).
- delete_all traced: wt chat_session.go:317-338 + :353 per-session authorize; CE chatSessionOwnerFilter returns "" (service/stub.go:426).
- Syncer failure path: v1.1.0 dao/sync_task.go:337-354 FailTask (no waterline), :360-400 HandleTransientFailure; connector.go:385-410 ResumeFailedSyncTask. Upstream design, not registered.
