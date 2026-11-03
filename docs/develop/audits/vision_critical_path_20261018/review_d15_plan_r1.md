# Review r1: d15_rc3_plan.md (draft r0)

Reviewer: codex gpt-6-astra (profile: default), TIER complex. Each finding below re-verified in-model against
the code (`git show 7030143dd|03c124615:<path>` and the worktree); findings marked [in-model] were added by the
verifying pass. Raw Codex output: scratchpad `codex_d15_r1.out` (session bfbe5002). Static review only: nothing
built, run, or written outside this file. Codex left the tree untouched (the three ` M` files under
internal/service/document predate the run, 07:21 vs 07:40).

## Impact checked

| Symbol / path | Tool | Callers / writers / readers found |
|---|---|---|
| StartParseDocuments, checkForkKB, applyForkKB, applyKnowledgebaseParserConfig | codegraph callers/node (worktree) | ingest, sync_document x3, chunk.go Parse; fork row vs upstream column writes |
| resetDocumentTasks, PrepareDocumentTaskForCleanup, supersedeUnstartedTask, purgeDeletedTaskState, cleanupDocumentTask | codegraph callers + read (worktree vs 7030143dd) | clearParseResults, resetForkDocument (fork_document_update.go), document_crud delete/remove |
| InsertDocument, UpdateDatasetDocument | codegraph callers; handler read | upload x3, file2document, sync; PATCH handler (ForkSettingsMode branch first) |
| ApplyDatasetParserConfig (new in rc3) | codegraph callers; read | router.go:372 -> handler/document_apply_parser_config.go:23 -> service; writes document parser columns |
| DeleteMetadata, parseMetadataCondition, deleteDatasetEngineData | codegraph + read | dataset delete -> qdrant DocEngine.DeleteMetadata (requireKB=false) |
| ObjectSize, headObjectSize, s3base | codegraph | forkrun Admissions.checkSource (ObjectSizer assertion) |
| migrateTenantDefaultModels, GetOwnerByTenantID, GetChunkingConfig, TenantDAO.GetInfoByUserID | read (rc3 + lab tip) | migration copy/drop; owner-row readers; lab-tip tenant-info SQL |
| narrow_models, GatewayReads, forkquery gateway | read (lab-owned Python, Go) | answer worker start; gateway routes (documents/exists, objects/get only) |
| forkTurn, forkPersist, ConversationHistoryUpdate, Session.Reference | codegraph + git show both revs | chat_fork.go:205, chat_fork_stream.go:291; canonical_answer.py:568 prior_reference |
| ModelTypeDecision | git grep rc3 | categorize.go, llm_credentials.go, decision_config.go, chat.go:939, model_factory.go, tenant.go (all by constant/name, none numeric) |
| ensure_model_indexes / init_database_tables (Python) | grep (CodeGraph Python edges miss importlib) | vendor ragflow_server.py, init_data.py, harness/oracle_run.py (throwaway MySQL) only; no lab worker mode |
| ORT_RELEASE_TAG, check_onnxruntime_deps | git diff rc2..rc3 (shell, CodeGraph miss) | download_dev_deps.py:96, build.sh check_onnxruntime_deps |

## F1 - high - lab regression risk - VERIFIED: rc3's `{"kb_id": kb.ID}` DeleteMetadata filter is refused by the Qdrant adapter
Plan §5b (dataset/crud.go h6) says "the qdrant adapter accepts `kb_id`". It does not: `DeleteMetadata` calls
`parseMetadataCondition(condition, false)` (internal/engine/qdrant/docengine.go:926), which returns ErrUnsupported
when `id` is absent and requireKB is false (:825-826); `docengine_test.go:675` pins `{"kb_id": "kb1"}` as refused.
The lab tip passes `{"id": docIDs}` (7030143dd crud.go:815). With rc3's key plus the lab's fail-closed error, every
dataset delete on qdrant fails after chunks are already deleted and leaves the SQL rows; retries fail the same way.
Fix: keep the lab's `{"id": docIDs}` (log rc3's key as an upstream change not taken), or extend the adapter with a
tested dataset-scoped contract. Pin through the real qdrant adapter (wire fake), not a recording engine.

## F2 - high - lab regression risk - VERIFIED: rc3's new bulk `apply-parser-config` endpoint writes fork documents' upstream parser columns unguarded
Not in the plan. `ApplyDatasetParserConfig` (internal/service/document/document_apply_parser_config.go:32-170, new in
rc3) updates `parser_id`, `pipeline_id`, `pipeline_version_id`, `parser_config` for every idle document of a dataset
(:155-157) with no fork-profile check; route registered at internal/router/router.go:372. This is exactly the
"second writer of the upstream column" §4's apply_kb split exists to prevent (L18/L31): an API call on a fork dataset
rewrites the rows while `fork_document_config` stays, bypassing fork PATCH planning/admission.
Fix: add the by-name fork refusal (same pattern as §5, e.g. a new ErrFork* beside ErrForkDocumentPatch) after rc3's
permission checks, plus a no-mutation pin with a guard-dropped mutant; add the endpoint to §6a impact and to L38.

## F3 - high - lab regression risk - VERIFIED: rc3's conversation-reference move breaks the fork chat seam; the plan treats it as "no boundary effect"
§5a-2 says dropping `conversation_reference`/`api_4_conversation_reference` has no boundary effect because there is
no Peewee model. The Go side of the answer seam uses the removed shapes: `forkPersist` builds
`dao.ConversationHistoryUpdate{..., Reference: latest, AppendReference: true}` (internal/service/chat_fork_stream.go:291-292)
and `forkTurn` reads `session.Reference` (internal/service/chat_fork.go:205); rc3's ConversationHistoryUpdate has no
Reference/AppendReference (03c124615 dao/conversation_history.go:53-59) and rc3's session entity has no Reference
(references now live per message, `entity/conversation_history.go:34`). The sidecar consumes the previous reference for
follow-up grounding (`prior_reference`, vision_sidecar/canonical_answer.py:568-572). Deleting the field accesses to
compile would silently drop saved citations and follow-up grounding.
Fix: a §5 decision for the fork chat history: write the reference into the assistant message (rc3's storage), load
history with references included, rebuild the per-turn reference array the sidecar expects; pins: migrated-history
readback plus two scripted fork turns (second turn receives `prior_reference`), no live LLM.

## F4 - medium - lab regression risk - VERIFIED: option A names a read mechanism that does not exist
§5a option A reads owner defaults "through the worker's read gateway"; `GatewayReads` (vision_sidecar/canonical_query.py:479-500)
serves only document existence and object reads, the Go gateway refuses other routes, and the vendored Peewee
`UserTenant` model has none of the 16 columns. The answer worker does hold a SELECT-only lab-MySQL connection
(canonical_answer.py:6, 64, 86) - that, or a new scoped gateway route, must be chosen and inventoried. Also state the
owner rule exactly: rc3 readers require status joined (GetOwnerByTenantID, 03c124615 dao/user_tenant.go:116-134;
GetChunkingConfig status='1'), while the migration copies into owner rows of any status; the Go helper and the Python
adapter must use the same rule [in-model]. The option A storage choice itself is consistent with rc3's CE writer: `SetTenantDefaultModels` writes
`currentUserTenant` = `GetOwnerByUserID` (the user's own owner row; 03c124615 service/tenant.go:692-781); a team
member's edits land on their own tenant, which matches the fork's one-default-per-tenant model.
§8.7's "or the classification code read" is insufficient: require a worker start on the migrated copy plus scripted
reads (chat default, vision-capability check, IMAGE2TEXT grounder fallback) and one unrelated masked column still raising.

## F5 - high - lab regression risk - VERIFIED: deploy migrates under old consumers, and rollback needs a DB restore
§9 runs `--migrate` before recreating services; "no ingestion RUNNING" stops neither old API readers nor new work.
The migration drops tenant columns that the lab-tip `TenantDAO.GetInfoByUserID` selects explicitly
(7030143dd internal/dao/tenant.go:84-86), and old answer workers narrowed the schema at their start (columns still
present), so they issue SQL against dropped columns. Rollback [in-model]: the DropColumns are irreversible and the shared
marker ends at v1.0.0-rc3.dev7; a lab-tip binary afterwards reads `tenant.llm_id` (1054) or, if its AutoMigrate re-adds
the columns, reads empty defaults. Fix: stop admission, drain, stop api/ingestor/admin and answer workers before
`--migrate`, start matching versions after; state that rollback = restore the DB backup with the old binary (never the
binary alone). Operator decision: the maintenance window.

## F6 - medium - lab regression risk - VERIFIED: "rc3 changes no native pin" is wrong for onnxruntime
§1/§8.1 reuse the rc2 native cache. rc3 adds `ORT_RELEASE_TAG = "onnxruntime-v1.29.0-patch2"`
(tools/scripts/download_dev_deps.py:96; re-issue that re-adds the Clip(13) kernel, :91) and changes all three pinned archive
digests in build.sh check_onnxruntime_deps (e.g. 439308c9... -> 1d41cc9c...), version string still 1.29.0. A copied rc2 archive links and passes `--help`;
the digest check only warns, and is skipped without the zip. Fix: verify the build root's onnxruntime artifact against
the rc3 digest (or re-download into build-rc3) and record which one is linked; add one ONNX DeepDoc inference smoke.
(The cache itself was not inspected.)

## F7 - medium - lab regression risk - VERIFIED [in-model]: §8.6 does not check the tenant-default copy itself
rc3 copies `tenant.<col>` only into owner or personal `user_tenant` rows whose column is NULL/'' (03c124615
dao/tenant_default_models_migration.go:100-105), per column, then drops. A tenant without such a row loses its
defaults; an owner row with one pre-filled twin (e.g. `tenant_llm_id` but not `llm_id`) ends with a mixed pair. §8.6
only says `user_tenant` "unchanged unless a step's purpose says otherwise". Fix: before migrating the copy, list tenants
with no joined owner/personal row; after, assert per tenant that each of the 16 tenant values equals the owner-row
value the Go helper returns; assert the marker is v1.0.0-rc3.dev7 and the step order inside the lab migrate lock is
rc3's (the shared marker makes it load-bearing: a reordered step is skipped silently).

## F8 - low - lab regression risk - VERIFIED [in-model]: resetDocumentTasks gains a new failure mode the pins do not cover
The proposal (worktree document_parse.go:539-578) now settles terminal rows' run logs via PrepareDocumentTaskForCleanup
before deleting; the lab tip deleted terminal rows without settlement (7030143dd :345-352). A non-NotFound
`settleTaskRun` error on an old COMPLETED/FAILED/STOPPED row now fails every fork reparse of that document
(resetForkDocument), with no pin. Also it deletes with a raw `status = ?` delete beside rc3's `DeleteIfTerminal`
(two primitives for one operation). Fix: one pin for a terminal row whose settlement fails (decide: fail or delete and
log), and either converge on `DeleteIfTerminal` or log why not.

## Closed by verification (no finding)
- §5a-2 `ensure_model_indexes` re-creating the old `(tenant_id, provider_name)` index: not reached; only vendor
  ragflow_server.py/init_data.py and harness/oracle_run.py (throwaway MySQL) call init_database_tables; no lab worker mode.
- ModelTypeDecision at 1<<9: every rc3 use is by constant or name; no numeric 128 persisted; vendor
  `model_type_list` ignores unknown bit 512. rc3 tests pinning 128 must be set to 512.
- `conversation_reference` / knowledge_compile columns: no Peewee model (no narrow_models effect); the Go seam is F3.
- §5 by-name PATCH refusal, apply_kb split, ObjectSize into s3base: no defect found; executable verification outstanding.
  apply_kb order confirmed in the worktree (document_parse.go:130-175): checkForkKB refusal -> upstream apply_kb only
  when not fork -> vision toggle -> clear -> publish -> fork apply_kb. §8.3 pin names still exist
  (fork_reset_supersede_test.go:147, :175).
- Silent-merge spot check (5 of 63 files): service/dataset/update.go (rc3 pipeline-version logic; the qdrant path goes
  to UpdateForkDataset first, handler/dataset.go:475), handler/dataset.go (fork branches at :261/:475/:999 still precede
  rc3's billing/tenant_id code; rc3 #21194 `message: "success"` touches non-fork branches only), dao/user_tenant.go
  (new readers only), entity/dataset.go, service/document/document.go: no lab line lost, no early return ahead of a
  fork guard. The other 58 silent files were NOT reviewed in this round (§6 hunt still owed).

## Verdict
NO-SHIP as written. F1-F3 and F5 must be resolved in the plan (F2 and F3 add new decisions; F5 needs an operator
window) before execution; F4, F6-F8 are plan amendments. One plan revision should suffice; round 2 is the last.
