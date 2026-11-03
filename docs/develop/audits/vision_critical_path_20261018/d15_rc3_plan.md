# D15 plan: merge upstream v1.0.0-rc3 into the lab (r2, 2026-11-03; amended after review_d15_plan_r1.md and review_d15_plan_r2.md, review cap reached)

Status: plan for review (codex `TIER: complex`, gpt-6-astra). No resolution is final until this plan is
reviewed; the hunks already resolved in the worktree (§4) are proposals and are re-done if review rejects them.
Execution handover: `handover_r54_rc3_then_p2b.md` Part 1. Per-hunk log: `d15_rc3_merge_log.md`.

## 1. Hard facts (verified 2026-11-03)

- Lab branch `spike/go-qdrant-rc1` tip `7030143dd` (main checkout `/home/jo/rf/ragflow_go`, local, unpushed).
  Merge base with rc3 = rc2 `ac29b4b29` (D14 merge `58fc184ee`). rc3 = `03c124615` (2026-10-30, four days old).
  `git fetch --dry-run`: no newer v1.0.0 tag upstream.
- Worktree `/home/jo/rf/ragflow_go-rc3`, branch `lab/d15-rc3`, CodeGraph-indexed before the merge;
  `git merge --no-ff --no-commit v1.0.0-rc3` in progress there. Nothing committed, nothing in the main checkout
  touched, nothing deployed.
- Conflicts: 52 files (~121 hunks): 42 Go (`internal/`), 10 web (`web/src/pages/{dataset,datasets,next-chats}`),
  `.gitignore`, `AGENTS.md`. Both sides changed 115 files since rc2; 63 merged silently (list in §6).
- Tooling present: zdiff3 + rerere. No `merge=` attributes in this repo (mergiraf not wired), so hot files are
  not protected from auto-merge (D14 recorded the same; the handover's sentence applies to ragflow_p1).
- go.mod pins are unchanged vs rc2 (office_oxide 0.1.12, pdf_oxide, pdfium), but rc3 switches ONNX Runtime to the
  rebuilt archive `onnxruntime-v1.29.0-patch2` (Clip(13) kernel re-added; all three archive digests changed,
  version string still 1.29.0; `tools/scripts/download_dev_deps.py` `ORT_RELEASE_TAG`, build.sh
  `check_onnxruntime_deps`) (r1 F6). The rc2 archive in the shared build root links and passes `--help` but lacks the
  kernel. The rc3 tree builds from its own `GO_LAB_BUILD` root with the patch2 archive, digest checked.
- rc3 renames or deletes no lab-edited file. rc3 changes nothing under `vision_sidecar/`.
- rc3 moved the Go resource root `ragflow_deps/` -> `deps/` (`deps/download_deps.py`, build.sh
  `CL100K_TABLE_RELPATH`, `internal/tokenizer/bpe_loader.go:176` looks for `<root>/deps/cl100k_base.tiktoken`,
  `internal/common/model_assets.go:53`). The lab app image copies the table to
  `/ragflow-go/ragflow_deps/cl100k_base.tiktoken` (`docker/Dockerfile.go-lab-app:14`) and
  `docker/go-lab-test.sh:25` mounts it at `/src/ragflow_deps/`. An rc3 binary in today's image finds no table:
  every token count 0 (logged, not fatal). The sidecar's `/lab-assets/ragflow_deps/nltk_data` mounts are Python
  paths, unaffected.
- rc3 adds `document.pipeline_version_id` (and the same column on other tables, `dsl_version_migration.go`),
  new migrate steps (§5), EE stubs (`*_ee.go` deleted, `stub.go` with `//go:build !ee`), apply_kb for upstream
  documents (`applyKnowledgebaseParserConfig`), task-cleanup settlement (`cleanupDocumentTask`,
  `PrepareDocumentTaskForCleanup`, terminal messages), and a config-only document PATCH (no reparse/reset;
  `resetDocumentForReparse` deleted).
- Runtime routing facts the decisions rest on: on the qdrant engine `DocumentService.ForkSettingsMode()` is true
  and `DocumentHandler.UpdateDatasetDocument` (`internal/handler/document.go:1639-1660`) sends every document PATCH
  to `UpdateForkDocument`; the upstream `DocumentService.UpdateDatasetDocument` has that handler as its only
  caller (`handler/document.go:1730`). Fork profiles exist only on qdrant datasets (L18).
- Production (`/home/jo/rf/ragflow_p1`, its containers and data) is read-only. `vision_sidecar` in the main
  checkout is bind-mounted live into the lab apps. localhost:6333 is production Qdrant.

## 2. Method

1. Merge-over-replay (never replay or cherry-pick), fork/lab code authoritative, upstream merged in. One
   resolution per hunk, logged in `d15_rc3_merge_log.md` with attribution (lab / upstream rc3 / blend).
2. Order: Go conflicts (by package; invariant-bearing files first), then compile fixes, then the silent-blend
   hunt (§6), then web, then docs/packaging (§7).
3. Upstream defects inherited from rc3 (four days old) are logged as upstream, not fixed here unless they break
   a lab invariant. A defect found in fork-derived lab code that also exists in ragflow_p1 goes to
   `docs/develop/production_bug_register.md` (verified read-only in ragflow_p1) the same session.
4. Seam: keep the lab's vision/fork seam as narrow as upstream allows. Where rc3 made an upstream path
   unreachable or no longer destructive for fork datasets, the lab's guard on that path shrinks to a by-name
   refusal (the L30 pattern) instead of re-implementing fork behaviour inside an upstream route.

## 3. Decision rules for conflicts

- Lab fork guards (`forkGuard`, `forkrun.Guard*`, `ErrFork*`, `ForkSettingsMode`) stay; upstream permission and
  validation checks run before them (D14 rule, L36); every new upstream early return / branch / lock in front of
  a guard is checked against the guard.
- Lab semantics pinned by invariants win over rc3's opposite changes (as D14 did for L7/L16); the upstream test
  that pins the opposite is set to the fork's answer and logged.
- Upstream signature changes (ctx added, new arguments) are taken; lab callers adapt.
- Two implementations of one thing converge to one (AGENTS.md); a lab helper rc3 superseded is replaced by the
  upstream primitive when its pins still hold, else kept with the reason logged.

## 4. Proposed resolutions already applied in the worktree (for review)

| file | proposal | rationale |
|---|---|---|
| document_parse.go `StartParseDocuments` | lab order kept (fork apply_kb refusal, vision toggle, clear under lease + L32 admission, publish, fork apply_kb after the clear); rc3's `applyKnowledgebaseParserConfig` runs before the clear only for a document of a dataset without a fork profile (`checkForkKB` -> `(fork bool, error)`) | fork documents keep `fork_document_config` as their only config (L18/L31); no second writer of the upstream column for them |
| document_parse.go clear | lab `clearParseResults` + rc3's terminal message threaded (`clearParseResults(…, terminalMessage, reparse)`) | |
| document_parse.go `resetDocumentTasks` | lab loop (bounded rounds, conflict re-read, delete only while the status is the one settled) but settling via rc3's `PrepareDocumentTaskForCleanup` (terminal rows' run logs closed) and purging the task cache after the delete (rc3 order); purge in one helper `purgeDeletedTaskState` shared with rc3's `cleanupDocumentTask` | rc3 deleted `purgeTaskStateForCleanup`; pins `TestResetTasks*` keep the loop. r1 F8: the delete converges on rc3's `DeleteIfTerminal(task.ID)` (terminal statuses) instead of a second raw `status = ?` delete; the round-bound pin flips the row terminal -> CREATED (a re-queue between settle and delete) instead of FAILED <-> COMPLETED; a terminal row whose log settle fails fails the reset (fail closed, rc3's `PrepareDocumentTaskForCleanup` rule) with a new pin; all three mutation-killed |
| document_ingest.go delete-only | lab order (results first, L24) + rc3's per-document parse lock around the clear; progress reset and fork vision toggle stay after it | rc3's `continue` would skip the toggle |
| ingestion_task_service.go supersede | rc3 `settleTaskRun` (returns errors) on the lab's detached `supersedeLogTimeout` context | a committed stop settles its log even after a lost lease |
| document_crud.go delete / remove | lab fork guard + Purge first (L24), then rc3 `cleanupDocumentTask`; rc3's `lockDocumentParse` stays first | lock order to verify (§8) |
| document_crud.go `InsertDocument` | lab signature `(ctx, doc, forkOverride) (map, error)` + rc3's `grantDocumentOwnerEE` before the fork snapshot (CE no-op) | |
| upload / file2document / sync_document | ours (rc3 only added the ctx the lab already passes) | |
| dao/ingestion_task.go | theirs (task-id `DeleteIfTerminal`, used by rc3 cleanup; the lab had deleted the doc-scoped one) | |
| kvrocks/redis.go | lab `NewLock` + rc3's Acquire comment | |
| entity/document.go | rc3 layout (`PipelineVersionID`) + lab `ArtifactEnrichmentVersion` | |
| .gitignore | both | `git check-ignore` evidence paths under `parity/`, `ragflow_deps/` before commit |
| AGENTS.md | lab line kept (`cmd/ragflow-cli.go`; rc3's `cmd/ragflow-cli/` names a directory that does not exist in rc3); duplicated `## GORM query traps` heading from the auto-merge removed | upstream doc error |

## 5. Proposed decision: `UpdateDatasetDocument` (document_dataset_update.go, 8 hunks)

Take rc3's body (pipeline versions, `parserUpdates`, no reset) and refuse a fork-profile document by name right
after `validateDatasetDocumentUpdate` (`dao.NewForkGuard(dao.ErrForkDocumentPatch)`, new error beside
`ErrForkRetrieval`/`ErrForkChat`, same no-"not_found"/"401" rule). Delete the lab's lease/admission/purge wrapper
and `storedParserID` (only caller). Reach: unreachable for fork datasets at runtime (§1 routing facts); rc3 removed
the destructive reset the wrapper protected. Semantics change made explicit: a fork document's rename/meta_fields
through this upstream route was accepted before and is refused now (unreachable on qdrant). Pins: the five
`TestForkPatch*` in `document_reparse_test.go` replaced by one refusal pin (document/task/chunk rows unchanged;
mutant without the guard writes `parser_id`). Rebase prompt: the L24 bullet "`UpdateDatasetDocument`, before
`resetDocumentForReparse`…" and the L32 mention rewritten. Validation hunks: L34 request shape (`UnmarshalJSON`,
`fieldErrors`, null `chunk_method` passes) kept; value validity from rc3's builtin registry; the lab's
visual/presentation refusal kept.

## 5a. Proposed decision: tenant default-model columns (vision seam, the largest rc3 effect)

Facts (`scratchpad/facts_tenant_columns.md`, `facts_migrations.md`; CodeGraph callers in the worktree):
- rc3 `migrateTenantDefaultModels` (`dao/tenant_default_models_migration.go:81-129`, marker
  `v1.0.0-rc3.dev5`) copies `tenant.{llm,embd,asr,img2txt,rerank,tts,ocr,decision}_id` and their
  `tenant_*_id` twins into the tenant's owner `user_tenant` row (role owner or user_id = tenant_id), then DROPS
  the 16 tenant columns. rc3's entity `Tenant` has none of them; rc3 readers use the owner row
  (`DocumentDAO.GetChunkingConfig` dao/document.go:373; `ModelFactory.resolveDefaultConfig`
  model_factory.go:452-485 prefers the requesting user's row, then the owner).
- Lab Go readers of the dropped fields (will not compile): `forkrun/enrichment.go:827-828`, `forkrun/runner.go:276-277,
  675-677, 699-701` (fills the index-mode `TenantRow`), `forkrun/admit.go:327`, `forkrun/enrich.go:109`,
  `service/dataset/fork_routes.go:223-277`, `forksettings/create.go:17-23`, `forkquery/labdata/columns.go:286-290`,
  `importer.go:640`, `service/dataset/crud.go` (tenant.LLMID, hunks h2/h3).
- Sidecar: index mode answers the tenant fields from the Go task (`canonical_bootstrap.py:342-352` TenantRow), so it
  only needs Go to fill them. Answer mode narrows Peewee models to the live schema (`canonical_answer.py:128-155`)
  and a masked column raises `SideEffectDenied("schema_divergent:tenant.<col>")` (BaseException). Reached readers:
  `dialog_service.async_chat -> get_models -> vision_pipeline._resolve_dialog_model_config ->
  TenantLLMService.get_model_config` (tenant_llm_service.py:169-187), `_resolve_dialog_chat_model_types`
  (dialog_service.py:4986-4987, every vision-capability check), `_resolve_grounder_model` IMAGE2TEXT fallback
  (vision_pipeline.py:5784, 5930-5932), `get_tenant_default_model_by_type` (tenant_model_service.py:422-466), and the
  lab's own `canonical_answer.py:573-578` (tenant_info.llm_id). Not reached: increase_usage, get_newly_uploaded,
  task_service._task_view_rows, chat_api.py:787. So after rc3's migrate every fork chat fails, unless handled.

Options:
- **A (recommended, r1 F4 amended): follow rc3's storage; Go reads the owner row once and both sidecar seams
  project it.** Go: one lab helper `dao.TenantDefaultModels(ctx, db, tenantID)` with ONE owner rule, rc3's reader rule
  (the tenant's owner `user_tenant` row with status `1`, as `GetOwnerByTenantID` / `DocumentDAO.GetChunkingConfig`
  read it), replaces every lab read of the dropped fields; the index-mode `TenantRow` keeps its shape. Answer mode:
  Go adds a new top-level frame key `tenant_defaults` = `{tenant_id, values}` to `forkanswer.AnswerFrame`
  (contract.go; never inside `request`, which is the client body: an `llm_id` there is refused as a model override,
  canonical_answer.py:547-548, and other keys would reach the vendor's `async_chat` arguments) (r2 R2-1). Wire
  contract change on both sides in one commit: Go `AnswerFrame`, `vision_sidecar/ANSWER.md`, Python `ANSWER_FIELDS`
  (canonical_answer.py:54, :740), contract tests, one shared golden tested on both sides. Go fills it for the
  dialog's `tenant_id` (never the requesting user's row) (r2 R2-4). The boundary keeps narrowing; a named lab adapter
  in `canonical_answer.py` answers the 14 dropped columns the fork `Tenant` model declares (db_models.py:1141-1170:
  llm, embd, asr, img2txt, rerank, tts, ocr and their `tenant_*` twins; rc3's decision pair has no fork column)
  (r2 R2-3) from the turn's `tenant_defaults`, only for a row whose id equals `tenant_defaults.tenant_id`; any other
  tenant row raises `schema_divergent`; the values are cleared after each turn (no leak into the next turn) (r2
  R2-4). Absent value = NULL, as a tenant without that default. Every other masked column still raises; the 4
  fork-only vision columns (`vision_retrieval_id`, `vision_rerank_id` and twins) keep their current behaviour
  (pre-existing, not changed here).
- **Writers (r2 R2-2).** The owner row becomes the only store, so every lab writer of tenant defaults writes the
  owner `user_tenant` row as rc3 does: the lab-data importer (`forkquery/labdata` `mapTenant`/`mapUserTenant`,
  columns.go:283-297, :316-327; listed above as a reader by mistake), the L33 admin bootstrap `newOwnerTenant`
  (admin/service.go) and both branches of `addTenantForAdmin` (admin/bootstrap.go:372); rc3's own writers
  (`CreateUser`, service/user.go:215, `SetTenantDefaultModels`) are taken as they are. One pin per lab writer: the
  created tenant's fork chat resolves its default chat model (no "No default chat model").
- Readers served (r2 R2-5): besides those listed, `vision_pipeline.expand_vision_hits` (:6098, from
  dialog_service.async_chat :2048; its `except Exception` does not catch the BaseException masking error) is the most
  often reached; it is part of the §8.7 scripted reads. Vendor stays
  byte-identical (L1). Fork semantics (one tenant-level default) equal rc3's owner row. A tenant without a joined
  owner row reads NULL defaults on both seams (§8.6 lists them before the migrate, r1 F7).
- B: skip rc3's DropColumn (copy only). Go's settings writers then update `user_tenant` while the fork reads stale
  tenant columns: two sources of one value. Rejected.
- C: Go writes both. A dual-write path. Rejected (AGENTS.md).
Open for the operator: A changes lab Python (an adapter in a lab module, not vendor). The answer-mode adapter is a
new seam surface of 16 columns; its pins: each column answered from the owner row, a non-tenant masked column still
raises, the vision-capability check and grounder fallback read the owner row (scripted, no live LLM).

## 5a-2. Other shared-schema effects of rc3's migrate (to settle in the dry run, §8.6)

- Dropped by rc3: `conversation_reference`, `api_4_conversation_reference` (no Peewee model: no boundary effect);
  `knowledge_compile_docs.backlog_doc_ids`, `inflight_doc_ids` (check for a Peewee model); the unique index
  `(provider_name, tenant_id)` on `tenant_model_provider`, replaced by `idx_tenant_provider_user_unique`
  `(provider_name, tenant_id, user_id)`. The Peewee model still declares `unique (tenant_id, provider_name)`
  (db_models.py:1876-1877) and `ensure_model_indexes` (db_models.py:2077-2118) re-creates a missing declared index
  (logs on failure, never raises). If any lab sidecar start path calls it, it would re-create the old pair index when
  no per-user duplicates exist yet and then block rc3's per-user providers. To verify: the callers of
  `ensure_model_indexes`/`init_database_tables` in the lab worker modes (CodeGraph), and the indexes after a sidecar
  start on the migrated DB copy. Per AGENTS.md (column set, not name), a shared unique index belongs on both sides;
  here the two sides disagree on the column set: an operator decision if reached.
- Added by rc3 (tolerated: the boundary ignores extra columns/tables): `document`/`knowledgebase.pipeline_version_id`,
  `user_canvas_version.alias`, `tenant_model_provider.user_id`, `tenant.invite_enabled`, `tenant.role_id`, unique
  `idx_user_tenant_user_tenant (user_id, tenant_id)`, tables `agent_webhook_credential`, `knowledge_compile_backlog`,
  `knowledge_compile_inflight`, permission tables.
- `migrateUserTenantDuplicates` deletes duplicate `(user_id, tenant_id)` rows (keeps status 1, then
  owner/admin/normal/invite, then newest) before adding the unique index. The fork writes `user_tenant` (team join,
  default seeding): check the lab DB copy for duplicates first and whether any fork writer can insert a duplicate
  that the new unique index would now refuse (a fork insert failing is a lab regression).
- Order: `migrateUserTenantDuplicates` runs before the AutoMigrate loop; every step runs inside the lab's migrate
  lock on the passed db; DDL steps (DropColumn/DropIndex) are rechecked against D14's pool-vs-pinned-connection fix.

## 5a-3. rc3's bulk apply-parser-config endpoint (r1 F2)

`POST /datasets/:dataset_id/documents/apply-parser-config` (router.go:372 ->
`DocumentService.ApplyDatasetParserConfig`, document_apply_parser_config.go:32-170) rewrites `parser_id`,
`pipeline_id`, `pipeline_version_id`, `parser_config` of every document of a dataset (writes :155-157) without a fork
check: on a fork dataset it would be a second writer of the upstream columns, against L18/L31, and would change
`parser_id` without the fork's reset. The fork has no such route. Proposal: by-name refusal after rc3's permission
checks (`dao.NewForkGuard(dao.ErrForkDocumentPatch)` on the dataset id, the same error as §5's PATCH refusal), pin: a
fork dataset's documents unchanged (all four columns and `fork_document_config`), mutant without the guard writes
`parser_id`. Operator decision recorded: refuse (recommended) or support through the fork row.

## 5a-4. Conversation references move into the message rows (r1 F3)

rc3 `migrateConversationReferences` (dao/conversation_reference_migration.go) moves references from
`conversation_reference` / `api_4_conversation_reference` into the assistant message rows (`reference` column of the
message tables) and drops the two tables; `ConversationHistoryUpdate` loses `Reference`/`AppendReference`, the session
loses `Reference` (rc3 dao/conversation_history.go:53-59). The lab's fork chat reads `session.Reference`
(chat_fork.go:205) and appends the turn's reference (chat_fork_stream.go:283-292); the sidecar receives the Go-built
conversation dict with `message` and `reference` lists (canonical_answer.py:501-506) and derives `prior_reference`
from it (:568-572). Proposal (Go only, sidecar contract unchanged): the fork turn loads the history with rc3's
`IncludeReference` and rebuilds the per-turn reference list (one entry per assistant message, in order, the fork's
`conversation.reference` shape); the persist writes the turn's reference into its assistant message through rc3's
update. Pins: a migrated history read back gives the same reference list as before the migration (fixture through
`migrateMessageReferences`); two scripted fork turns, the second sees the first's reference as `prior_reference`;
the persisted assistant message carries the reference. Lab invariant L37 text updated.

## 5b. Other proposed Go decisions (inventory `scratchpad/facts_go_conflicts.md`)

| file | proposal | reason |
|---|---|---|
| entity/types.go | keep the fork's bits (128 vision_retrieval, 256 vision_rerank: the fork's `ModelTypeBinary`, vendor common/constants.py:110-111, stored in shared `tenant_model.model_type`); rc3's Go-only `ModelTypeDecision` moves to 1<<9 (512); String/parse get all three | the shared-schema contract wins; the lab DB has no decision rows yet (rc2); verify rc3 persists no numeric 128 for decision (catalog maps by name) |
| storage/s3.go, oss.go | rc3's shared `s3base`; the lab's `ObjectSize`/`headObjectSize` (L21 plan-before-purge `ObjectSizer`) move into `s3base` once for S3 and OSS; the `ObjectSizer` assertions stay | one implementation |
| dataset/crud.go h6 | lab `{"id": docIDs}` + fail-closed error kept (r1 F1: the Qdrant `DeleteMetadata` needs `id`; `parseMetadataCondition(…, false)` refuses a `kb_id`-only filter, docengine.go:825-826, pinned docengine_test.go:675; rc3's `kb_id` would fail every qdrant dataset delete after its chunks are gone). rc3's #20880 fixed the same wrong `doc_id` key for its own engines; logged as the lab deviation | pin through the real adapter |
| dataset/crud.go h1-h5 | rc3's pipeline-version create path, `GrantResourceOwner` transaction, `datasetListItemToMap(latestByCanvas, kb)` + lab `forkDatasetKeys`; lab `UpstreamParserConfig` stays the one builder with rc3's 5-arg `LoadPipelineDSL` / `(JSONMap, error)` `BuildParserConfig`; llm id from rc3 `GetDefaultModelRefsForUser` (tenant.LLMID is gone) | L36 one builder |
| dataset/metadata.go | rc3's tenant lookup, then the lab's `refuseForkMetadataConfig` (upstream checks first, D14 rule); the refusal must still precede every write | |
| admin/service.go, config/environments.go | lab L33 bootstrap kept (no literal password); rc3's `ApplyDefaultTenantInviteEnabled` on tenant create; rc3's generated-password-file path compared against L33 before taking any of it; one `addTenantForAdmin`, one each of the env getters (rc3 Nick fix) | L33 |
| dao/database.go | lab `withMigrateLock(migrateSchema(ctx, db))` around rc3's new steps, all on the passed `db` (not global `DB`), rc3's knowledge-compile early return and `initializeSystemSettingsEE` inside; lab fork models kept, `API4ConversationReference` removed with rc3 | L18 migrate lock; dry run decides |
| handler/searchbot.go | rc3's `ok :=` writes and success gate, the lab's `hadError` return kept | |
| router/router.go | rc3's 3-arg `RegisterEENoAuthRouter` + webhook routes; lab fork `/retrieval` registration unchanged (L30) | |
| handler/document.go h1 | the fork PATCH answer stays the lab's projection (`SuccessNoMessage`, L31 wire); rc3's envelope only on the upstream branch | wire contract |
| ingestion pipeline_executor / ingestion_service | rc3's injected `deps` (arch_test) + lab fork runner fields; lab DB reads move to `s.deps.DB` where rc3 moved the block | |
| kb_prompt.go | lab `DocumentAttributes` filter (L12) iterated in rc3's sorted order | |
| chat_session.go | rc3 `sendSSEError(ctx, …)`; lab call sites :1155, :1217 adapted | |
| tests | per inventory (both / theirs); `AlterProviderInstance` 10-arg in lab tests; `insertSyncDocument` lab 7-arg | |

## 5c. Web (inventory `scratchpad/facts_web.md`)

Lab D24 behaviour kept, rc3 features added where they do not reach fork datasets: dataset create keeps the lab's
chunk_method form (fork datasets; rc3's pipeline-version create fields are not offered on the qdrant lab: confirm the
API ignores them); chat prompt engine uses rc3's naive/agentic sections with the lab's keys (rerank_blend_alpha,
faithfulness, memory, VisionChatRetrievalSettings) in the naive section; chat settings keep the lab builder and add
rc3's `parameter` preset derivation; change-parser keeps the fork branch and adds `pipelineVersionId` only to the
pipeline branch; rc3's bulk apply-parser-config action (`use-apply-dataset-parser-config.ts`) is hidden for fork datasets, where §5a-3 refuses it (r2 R2-6); parsing-status-cell keeps `enable_vision_rag`, drops rc3-removed `forceDelete`; setting/index.tsx drops
the stale `formSchema` import. package.json/lock: rc3's (the lab changed neither).

## 6. Silent-blend hunt (63 both-sides files that auto-merged)

List: `scratchpad/silent.txt` (build.sh, go.mod, dao/kb.go, dao/migration.go, dao/user_tenant.go, entity/dataset.go,
handler/dataset.go, dify, agent tools retrieval_nlp/dataset_navigation, server/api/server.go, server/syncer/server.go,
service/{agent,bot_completion,chat_channel,chat_pipeline,connector,metadata,user}.go, chunk/chunk.go,
dataset/{helpers,search,update}.go, document/document.go, nlp/retrieval.go, storage/{memory,minio}.go,
syncer rest_api.go, 12 web files, tests). Method, per file: (1) `git diff 7030143dd -- <file>` of the merged result
read hunk by hunk for lab lines lost or upstream code placed before a lab guard; (2) CodeGraph pre (main checkout
index = lab tip) vs post (worktree index after resolution): functions in lab-touched files that vanished, lost call
edges from surviving callers into fork guards / forkrun / leases / forkquery; (3) every new early return in a
function holding a fork guard (`AsyncChat`, retrieval adapter, dataset navigation, dify, search, chunk, connector)
checked against the guard; (4) Serena `find_referencing_symbols` for interface methods and method values
(`documentServiceIface`, `dao.ForkGuard` values, `SetForkGuard`, `purgeTaskState`) that CodeGraph does not follow.

## 6a. Impact checked (CodeGraph callers in the worktree index synced after the merge; Serena on the main checkout)

`scratchpad/impact_callers.txt`. Changed by §4/§5 and every production caller accounted for:
`resetDocumentTasks` (clearParseResults :477, fork_document_update.go:420 resetForkDocument), `cleanupDocumentTask`
(document_crud.go:298, :355), `clearParseResults` (StartParseDocuments :158, clearDocumentParseResults :383),
`clearDocumentParseResults` (document_ingest.go:224 + tests), `checkForkKB` (document_parse.go:137),
`checkForkDocumentRow` (checkForkKB, document_ingest.go:86), `applyForkKB` (document_parse.go:171),
`applyKnowledgebaseParserConfig` (document_parse.go:143), `supersedeUnstartedTask` (SupersedeUnstartedTask,
PrepareDocumentTaskForCleanup), `PrepareDocumentTaskForCleanup` (cleanupDocumentTask, resetDocumentTasks),
`DeleteIfTerminal` (deletePreparedDocumentTask), `InsertDocument` (upload ×3, file2document, sync), `StartParseDocuments`
(document_ingest.go:176, sync_document.go:162/248/414, chunk.go:806 Parse). `DocumentService.UpdateDatasetDocument`:
Serena references = `handler/document.go:1708` (lab line; the interface `documentServiceIface` call) plus tests only;
the route is `router.go:419`. Tenant-field readers in §5a. To do before code: `codegraph impact` on
`entity.Tenant` field users and `ModelTypeDecision` users after resolution (the list above is pre-compile).

## 7. Packaging and docs

- `docker/Dockerfile.go-lab-app`: copy the table to `/ragflow-go/deps/cl100k_base.tiktoken`; `docker/go-lab-test.sh`
  mount at `/src/deps/`; lab app image rebuilt at deploy (empty context, local bases). Check every other
  `ragflow_deps` reference in lab compose/scripts (Go-side ones move, sidecar nltk ones stay).
- AGENTS.md / rebase prompt: L36-style section L38 for rc3 decisions; anchors updated.

## 8. Verification (each observed, not assumed)

1. Compile: `bash build.sh --go` through the offline builder wrapper on a private build root
   (`GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc3`: own native/cpp/bin/script-cache/tmp copied from the rc2
   root, go-mod/go-cache/wordnet symlinked) and a PRIVATE bin (the shared `build/bin/ragflow_server` is
   bind-mounted into the lab apps). LLD 20 selected; `--help` of api, admin, ingestor, syncer modes.
2. Unit tier `bash build.sh --test` on the same root; every failure triaged (merge regression / pin of
   superseded behaviour / upstream defect) and logged.
3. Pins touched by a resolution re-run and mutation-killed: `TestResetTasksReReadsAfterASupersedeConflict`
   (drop the re-read branch), `TestResetTasksStopsAfterItsRoundBound` (drop `status = ?`), the new fork PATCH
   refusal pin (drop the guard), the apply_kb split (fork row written only for fork datasets, upstream column
   only for others), `TestAgenticChatIsRefusedBeforeTheAgent` and every L30 guard pin on files rc3 touched.
4. Lock order: `lockDocumentParse` (process-local) is taken before the fork lease on every path that takes
   both (StartParse clear, delete-only ingest, document delete/remove, sync); the fork PATCH takes only the
   lease. Checked by reading; `lock_order_mysql_integration_test.go` run against the throwaway MySQL.
5. Read-only `rebase-invariant-verifier` subagent against L1-L37 on the merge commit.
6. Migrations (r1 F7): before the run, list on the DB copy every tenant without a status-`1` owner `user_tenant` row
   and every tenant whose 16 default columns are not all empty (the copy only fills empty owner/personal rows,
   column by column). After it, assert per tenant that the 16 values equal `dao.TenantDefaultModels` and the old
   column values; assert the marker is `v1.0.0-rc3.dev7` and that rc3's step order is kept inside the lab lock (the
   shared marker makes order load-bearing). Then: `--migrate` dry run on a copy of the lab DB in a throwaway MySQL (same image digest, internal
   network, no ports), twice if the first run fails; table/row diff before/after (fork tables
   `fork_dataset_profile`, `fork_document_config`, `fork_object_inventory`, `tenant_model`, `user_tenant` must
   be unchanged unless a step's purpose says otherwise); the migrate lock on the pool (D14 fix) re-checked
   against every new step; integration pins `TestConcurrentMigratesRunOneAfterTheOtherOnMySQL`,
   `TestMigrateStopsWhenItsLockSessionDies`.
7. Sidecar boundary (r1 F4): an answer worker started against the migrated copy (lab-runtime image, throwaway DB);
   scripted reads of the chat default, the vision-capability check (`_resolve_dialog_chat_model_types`) and the
   grounder IMAGE2TEXT fallback and `expand_vision_hits` answer the owner row's values; a second tenant's row raises;
   the next turn without `tenant_defaults` for that tenant does not see the previous values; one unrelated masked
   column still raises; `DROPPED_TABLES` updated only for tables rc3 drops.
   Host tests (named files only, `python3 -B`), `python3 -B vision_sidecar/vendor_tool.py verify`.
7a. Natives (r1 F6): the rc3 build root's ORT archive digest equals rc3's `download_dev_deps.py` digest (patch2);
   one DeepDoc ONNX inference smoke through the built binary (a model using Clip opset 13).
8. Web: `package.json` orphan audit if either side changed deps; `npm run lint`, `npm run type-check`, the
   touched tests (`change-parser-dialog.test.tsx`, `parsing-status-cell.test.tsx`, `setting/hooks.test.tsx`).
9. Review: codex `TIER: complex` on the resolution diff (merge commit vs both parents), cap two rounds.

## 9. Deploy (shared state; operator OK where the classifier asks)

Operator window (r1 F5; the migrate drops columns the running rc2 binary and the running answer workers select,
and the workers narrowed their models at start): stop admission, wait for no ingestion RUNNING, stop api,
ingestor, admin and every sidecar worker; back up binary, live config and DB; rebuild the lab app image (deps/
table path, patch2 ORT linked in the binary); one `--migrate`; start api/ingestor/admin and workers of the
matching version together. Rollback = restore the DB backup plus the old binary and image (the drops cannot be
undone and the marker is past rc2); there is no binary-only rollback. retrieval smoke on the three datasets (HTTP 200, 30 chunks);
token count non-zero on one parse-free probe (cl100k found: the ingestor's start log names the table path);
log scan `byte drift|traceback|panic` (10 min); step 0 re-run (unpaid scripted variant). Record: ledger
checkpoint, `project_rebase_history` memory, L38 in the rebase prompt, register sweep.

## 10. Review r1 disposition (`review_d15_plan_r1.md`, codex gpt-6-astra, NO-SHIP; each finding re-checked against the code)

| # | verified by the main session | change in r1 |
|---|---|---|
| F1 | `qdrant/docengine.go` `parseMetadataCondition(condition, false)`: `kb_id` alone leaves `ids` nil -> unsupported | §5b crud.go h6: lab `{"id": docIDs}` kept |
| F2 | `document_apply_parser_config.go:150-160` writes the four columns; route `router.go:372` | new §5a-3 (refusal, operator confirms) |
| F3 | lab `chat_fork.go:205`, `chat_fork_stream.go:283-292` use `Reference`/`AppendReference`; rc3 `ConversationHistoryUpdate` has neither; `migrateConversationReferences` drops both tables | new §5a-4 (Go only) |
| F4 | accepted: no gateway route serves `user_tenant`; one owner rule needed | §5a option A: Go passes the 16 values in the turn request; §8.7 worker start |
| F5 | accepted (column drop under running consumers; no binary-only rollback) | §9 operator window + rollback rule |
| F6 | `download_dev_deps.py` `ORT_RELEASE_TAG = onnxruntime-v1.29.0-patch2` | §1 fact corrected; §8.7a digest + ONNX smoke |
| F7 | accepted (copy only into empty owner/personal rows) | §8.6 pre/post per-tenant checks, marker and order |
| F8 | accepted | §4 row: `DeleteIfTerminal`, re-queue flip pin, settle-failure pin |

Impact of the r1 additions (CodeGraph, worktree): `ApplyDatasetParserConfig` (handler `ApplyDatasetParserConfig`,
route router.go:372), the fork chat persist/load (`forkTurn`/`forkPersist`, chat_fork.go, chat_fork_stream.go), and
`ModelTypeDecision` users (chat.go:957, tenant.go:395/473, model_factory.go:509/1070, agentic_rag/decision_config.go:208,
agent/component/llm_credentials.go:250/301, categorize.go:72: all by constant). rc3 tests that expect 128 for decision move to 512.

## 11. Review r2 disposition (`review_d15_plan_r2.md`, SHIP WITH FIXES; cap reached, no round 3)

R2-1 to R2-6 verified against the cited lines (contract.go:77-78 `Request` = client body; `ANSWER_FIELDS`
canonical_answer.py:54; fork `Tenant` columns db_models.py:1141-1170; `expand_vision_hits` vision_pipeline.py:6098)
and applied in §5a, §5c, §8.7. R2-7 (logged in the merge log, no code change): the F8 re-queue flip pin tests a
transition no production code performs (it pins the conditional delete, not a known race), and `DeleteIfTerminal`
drops the "same status as settled" condition (a terminal -> terminal change is not produced by any writer).

Remaining risks (operator decides):
1. Option A: a new lab Python seam (the 14-column adapter + `tenant_defaults` frame key) — design choice.
2. §5a-3: refuse (recommended) or support apply-parser-config on fork datasets.
3. §9: maintenance window; the migrate's column drops are irreversible; rollback = DB restore + old binary/image.
4. Tenants with no joined owner row or several owner rows (rc3 picks one without an order; L36 already requires
   exactly one): pre-existing data shape that rc3 makes load-bearing; decided only if the §8.6 listing finds any.
Pre-existing lab gap (not a regression): the fork-only `vision_retrieval_id`/`vision_rerank_id` tenant defaults are
absent from the lab schema; a register candidate only if a reader is ever reached.

## 12. Operator decisions (2026-11-03)

1. Tenant default-model columns: **option A** (§5a as amended in r2).
2. apply-parser-config on fork datasets: **support it through the fork row** (not the refusal §5a-3 proposed).
   A new lab feature, so it runs as its own slice inside D15, before the deploy: enumeration (the fork's dataset ->
   document config propagation it must equal: `forksettings` ApplyKB / dataset PATCH propagation (Gate F), the fork
   row writers, reset semantics when parser_id changes, which columns of the upstream row stay untouched) -> design ->
   codex review (TIER complex) -> implement -> diff review. Until that slice lands in the branch, the endpoint refuses
   fork datasets by name (the temporary refusal is removed by the slice; never deployed without the slice). The web
   action stays visible for fork datasets once the slice lands (R2-6 then moot).
3. Deploy window: asked at deploy time (§9), after resolution, tests, the migrate dry run and the diff review.
