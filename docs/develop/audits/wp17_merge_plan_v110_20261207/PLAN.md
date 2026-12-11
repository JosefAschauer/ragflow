# WP17 step 2: merge plan, lab HEAD × upstream `v1.1.0` (r2 + Neon r2 fixes, 2026-12-07)

**Status: approved with changes, changes applied.** Neon r2 approved with changes (`review_plan_neon_r2.md`: 22 of
the 24 r1 items resolved, F3 and F10 partly; N1-N5 applied, §9). The review cap is reached: two Neon rounds and one
astra pass. U1 is done (§8 "U1 answers"). Rows RV-1 to RV-4 had a Neon review (§8 "RV review r1"): RV-2 flipped, and RV-1, RV-3 and RV-4 were accepted with changes. The rulings are applied to §1 D8, §1 L34 and §7 U4. U0 is done (§8 "U0 done", `4cb5c984b`). U2 is done (§8 "U2 done"; the merge is resolved and staged, not committed);
U3 follows. r1 had two reviews:
- **Neon r1, REVISE** (`review_plan_neon_r1.md`): 19 findings. The lead verified at the code F1, F2 and F3
  (DingTalk), the F12.6 response contract and F17. The other findings, and N1-N5, are reviewer claims that were
  applied as stated; U2/U3 confirm them at the code and must report any that turn out wrong.
- **One astra pass on §5, SHIP WITH FIXES** (`review_plan_astra_r1.md`): A3a, A4, A5, A7 and A8 changed the plan;
  A2 and A6 were SOUND.

The changes are listed in §9, finding by finding. Step 1's audit is `../upstream_delta_v110_20261207/REPORT.md` (the "REPORT"). The evidence is in
`inputs/`, and every ruling names its source there.

## 0. Hard facts (lead-verified this session unless marked)

**Code and branches**
- Lab code base: `5df5bd9ce` on `spike/go-qdrant-rc1`; later commits are docs only.
- Upstream GA tag `v1.1.0` = `43ee1ef65`; merge base `v1.0.0` = `db1cd5929`.
- Lab merges take GA tags only (`feedback_merge_only_on_releases`).

**Trial merge**
- Worktree `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`. It holds `git merge --no-commit --no-ff v1.1.0`,
  in progress, uncommitted, and read-only for the analysts.
- 117 conflicted paths (`inputs/hunks.tsv`, `inputs/hunks.py`):
  - 104 content conflicts and 10 modify/delete.
  - One rename/rename + add/add cluster of 3 paths (§3 G4).
- 262 marker hunks: the lab sides hold 3,850 lines, the tag sides 3,512.
- Analysis groups:
  - G1: startup and deploy (24 files)
  - G2a: dataset and ingestion (11)
  - G2b: document, file and sync (28)
  - G3: chat, chunk and user delete (31)
  - G4: web (23)

**Tooling and environment**
- CodeGraph indexes the main checkout only. In the worktree, run `codegraph init` there or query the main tree.
- The lab app runs from `docker/compose.go-app.yml` with three containers: `api`, `ingestor` and `admin`. There is no
  syncer container. Each container names one mode.
- `vision_sidecar/` is bind-mounted live into those containers. The only sidecar file this merge changes is
  `vision_sidecar/test_canonical_answer.py`, with the `LAB_GAPS` update in §4 C47. Edit it only after the preflight
  that no ingestion task is RUNNING.
- The lab DB is an existing database in the lab layout. It holds 27 fork datasets and the `model_type.layout` marker.
  It is not fresh.

**Not verified:** the lab DB's legacy migration marker, and whether `user_canvas_version.session_snapshot` exists.
§6.2 checks both with one SELECT each.

## 1. Rulings

Every ruling is an assumption that review may overturn, and each names the check that would flip it. Rows marked
**OP** need the operator; none of them blocks the merge commit.

**How kept capabilities are carried (applies to D1, D3b, D7).** AGENTS.md "Enterprise stubs" allows `//go:build !ee`
files only as minimal stubs. Such a stub returns a zero value or an error, for a capability the shared code
*cannot implement open-source*. A capability the lab keeps can be implemented open-source, so it is ordinary lab code:
- The code lives in lab-owned, untagged files with lab names, for example `internal/service/file/file_commit.go` kept
  and `internal/handler/stub.go` left untouched.
- Each call site of upstream's ee seam calls the lab function instead. This is a one-line divergence per call site,
  recorded in the L-section of §7 U14.
- Upstream's `stub.go` files stay byte-identical. No body goes behind an `!ee` seam, so the stub rule stands.

| # | Question | Ruling | Evidence | Flips if |
|---|---|---|---|---|
| D1 | File commits (`753c8f94e`) | **Keep** as lab code (rule above). The 2026-12-07 deletions come back: service, DAO, entity, handler, routes, `dao/file_commit.go`, `file_commit_page_test.go`, and the web wiki-history UI (`version-history-sheet`, `wiki-commit-modal`, `wiki-version-diff-panel`, `use-wiki-version`, `use-commit-artifact`). HEAD's `recordWikiPageCommits` keeps its own call site; it is not mapped onto `pageVersionRecorder`. User delete keeps `commitIDs` and `lockReleasedObjects` in the lab's order (L51). The call site calls the lab's commit deletion, not `deleteFileCommitsEE`. RC-157 is not a D candidate. | Production has file commits, in Python and in Go. RC-153/157/158/163/171/193 and `dao/file_object.go` build on `FileCommitItem` (`inputs/wp17s2_capabilities.md` §1; `inputs/res_G2b.md` "File commits"; Neon F5). | — |
| D2 | Model-type bits (`5e5589ddb`) | **`ModelTypeScoring = 1<<10`.** Vision bits stay at 128 and 256, `Decision` at 512, and no lab row moves. `dao/model_migration.go`'s `modelTypeStringToBit` uses the entity constants (merged literals 128/256 at `:66-67` are wrong) and gets a pin. The `types.go:66` comment is fixed. The layout migration's Cell C (`len(r128)==0`) writes the lab marker before Cell E checks bits 256 and 512. A foreign v1.1.0 DB that holds only scoring=256 rows would therefore be marked as lab layout. This is **a recorded limit, not changed in this merge**: a foreign DB is out of scope, the reading is Neon's and was not lead-verified, and the migration is pinned by P9-P11. It is written to L38 in U14. | `internal/entity/types.go:22-56`; `wp17s2_bits_errors.md`; `res_G1.md` "D2"; `model_type_layout_migration.go:403-429` (Neon F7). | — |
| D3 | WPS formats (`64bc9f3f4`) | **Take the removal.** The merged web has no WPS list left to change (`res_G4.md:136`). | Production does not parse WPS; office_oxide reads only MS formats (`wp17s2_capabilities.md` §7). | — |
| D3b | `html4excel` and `task_page_size`, removed by the same commit | **Keep both, Go and web**, as lab code in the merge commit. Go: `parser_config.go`, the csv/xls/xlsx parsers, `office_table_render.go`, and the parser-config migration entries. Web: `excel-to-html-form-field.tsx`, the `html4excel` and `taskPageSize*` locale keys (all locales, ratchet `locale-keys.test.ts`), and the type fields. | Fork-profile UI uses them (`res_G4.md` notes 1 and 146); Go deletions clean-merge (Neon F3). | U3 finds the fork-profile Go validators never read `html4excel`. Then the Go half is upstream-only and still kept, under scope memory "all upstream features". |
| D4 | `6a449a876` permission row locks | **Take `NewDatabaseChecker`. Keep the dataset-row lock** at both `lockAccessibleDatasetForUpdate` sites (`update.go:187`, `:641`). | REPORT decision 4; astra A6 SOUND (no lab writer relies on the permission-row locks). | — |
| D5 OP | Report the document-graph delete CE gap upstream | Operator's call, because it is outward-facing. The lab restores the check either way (C1). | REPORT decision 5. | — |
| D6 | Error-text redaction (`085dc5e88`) | **Adopt upstream**, inverted tests included. `config_getallconfigs_test.go` hunk 1 (`TestPrintAllMasksCredentials`) keeps its masking: it masks config, not error text. U10 enumerates the lab-written error values that now reach an `err.Error()` body, checks them for credentials, DSNs and paths, and redacts those sites one by one. | No central responder can carry the redaction (`wp17s2_bits_errors.md` Part 2; `res_G3.md` row 4; `res_G1.md:161`). | U10 finds a secret-bearing class that is not per-site. Then D6 goes back to review. **Hit 2026-12-09** (C1, the lab Qdrant client's reply text can carry paths). **Re-review amendment (sol r2: approve with changes; r3 applied, cap reached):** the adopt ruling stands. C1 is closed at source in the lab-only package `engine/qdrant` (`send`, plus the one raw-status site `chunkstore_update.go:263`). No upstream line is touched. C2 (MySQL server text) is not redacted; it is an operator item. Detail: `inputs/u10/d6_rereview_amendment.md`. |
| D7 | Other capabilities leaving CE | **Keep:** DingTalk AI Table, Timeline compile kind, the heartbeat sender, and pipeline preview. **Drop:** Feishu Wiki. All are lab code (rule above). Heartbeat goes in the merge commit. DingTalk (U7), Timeline (U8) and preview (U9) are separate commits before the deploy. | Production has DingTalk (`sync_data_source.py:2079`), timeline (`structure.py:2547`) and preview (`canvas_app.py:226`). The heartbeat sender is an upstream v1.0.0 Go feature; production reports status from Python (Redis), not through a Go sender. Without it, the admin Service Status page loses the lab's `api` and `ingestor` rows (`wp17s2_capabilities.md`). Scope memory: every upstream feature stays, "unused ≠ drop". | **OP-able:** pipeline preview is the largest surface (about 93 files and 6.5k lines). The default is keep. The operator may exclude it, and that is recorded as a deferred refusal. |
| D8 | The tag's access model | **Adopt it whole**, with the web on upstream's request shapes (D14 precedent, L29). Two exceptions: **M3** and **A1's `GetSession` narrowing**. **`AccessibleE`/`IsJoinedTenant`** have five lab callers: `forkquery/registry.go:396`, `forkquery/route/store.go:90,241`, `forkrun/chatmodel.go:261`, `service/dataset/fork_embedding_check.go:173`. Each moves to the tag's permission checker (unit U4). L29's pins are rewritten for the new rule. L29 records these deviations from the fork rule: owner = creator; tenant admins count as members; document access requires both checks (AND); M1, M4, M5 and M6 (M2 dropped, see the end of this row) (`wp17s2_residual.md` R5); and A1's narrowing (a chat owner who did not create a session loses non-embed `GetSession`). **M3, a creator who left the tenant keeping owner access by id, keeps a lab check:** the owner path requires an active membership (`TenantMember`) in the resource's tenant, **for the dataset and document kinds only**, at two sites with one predicate: the owner branch of `resolveResourceForUser`, and the `owner` arm of the CE dataset listing scope (`v1.1.0:permission/policy.go:202-212`). Other kinds follow upstream's owner rule, recorded in L29 (RV-3). **Fork `/retrieval` (RV review, §8):** the API-token identity is `api_token.user_id`, as upstream's, so no identity deviation (RV-2 flip). `permission.WithIdentity` is attached in `Shell.serve`, which every fork entrant reaches. (U4 enum r2, F9: no attach in `route.Handler.Upstream`, because the checker-backed dataset helper binds its own user argument; this is a PLAN-text deviation.) The route checks per-document reads with the tag's readable set (RV-1). **U4 r1 (2026-12-09, `inputs/u4/review_enum_dispositions_r1.md`):** a third exception: the two tenant-to-tenant model-provider checks (`route/store.go` `JoinedTenant`, `forkrun/chatmodel.go:261`) keep the fork's join rule (`IsJoinedTenant`) as lab code. CE upstream refuses every other-tenant provider (`v1.1.0:service/model_factory.go:916-918`); production admits a joined tenant's (`tenant_model_service.py:646-651`). Flips if production drops it. **M2 is not a deviation in the `!ee` build:** a feature-role id grants nothing (`permission/stub.go:37-39`). | `wp17s2_access.md` A1-A3; `wp17s2_ledger_a.md` L01; R5; Neon F4. M3 is what the r1 flip condition named. | Review finds another cell that grants read access across users. |
| G1-a | Lab schema steps after the merge | **One idempotent lab hook** (`fork steps`). `migration.Migrate` runs it on every `--migrate`, under the lock and after the numbered steps. `NeedsMigration` also answers "needed" when a lab step's readiness check fails. The readiness checks are each lab step's own test, not only markers: `requireVisionGeneration` checks columns with `migrator.HasColumn`; `checkEnrichmentVerdicts` reads `task` rows; fork settings use their marker. **`migrateModelTypeLayout` stays first inside `MigrateLegacy`**, ahead of `RunMigrations`/AutoMigrate (L38 unit 8); the hook never runs it. Pin: a second `--migrate` on an already-versioned DB applies a new lab step. | `res_G1.md` G1-a; Neon F6; `vision_generation_migration.go:43-52`; `cmd/enrichment_verdicts.go:26-31`. | — |
| G1-b | Migrate lock | **One lock, in `internal/migration/lock.go`, under the tag's name, with the lab's semantics.** A blocking acquire with `migrateLockTimeout` (30 min), not the tag's `GET_LOCK(…, 0)`. The loss watcher stays (`IS_USED_LOCK = CONNECTION_ID()`), and so does the release handling. **The watched context reaches every step:** `run` becomes `func(ctx, *gorm.DB) error`, and the watched ctx goes to the baseline, the numbered steps, the lab hook and `recordVersion` (astra A8). `withMigrateLock`, `migrateLockName` and `migrateSchema` are deleted. The lab pins move to `migration.Migrate` (`TestConcurrentMigratesRunOneAfterTheOtherOnMySQL`, `TestMigrateStopsWhenItsLockSessionDies`, `TestMigrateLockRunsWithoutALockOffMySQL`, plus callers listed in `res_G1.md` G1-b). New pin: the next step stops after the lock is lost. | Must-keep 3; `scripts/restart_ingestor.sh:34` runs `--migrate` while the old ingestor is still up (read); astra A8 (`v1.1.0 runner.go:71-118` passes the caller's ctx; read); Neon F2. | — |
| G1-c | Standalone (no-mode) process and chatter | **Standalone is refused while fork mode is on**, with a pin and a row on the deferred-refusal list. **Chatter is allowed.** Channel turns over fork datasets are refused inside `PrepareChatChannelCompletion`, **before `GetOrCreateForChannel` writes the channel session**, which is C23. In addition, a body with `channel_context` sets `forkBody = nil` in the completion handler. Chatter needs a `--chatter` service in compose only if channels are wanted; not in this merge. | `res_G1.md` G1-c; R8; Neon F9. | — |
| G1-d | `--port` is never assigned in the tag's `runServer` | **Fix it in its own pinned commit (U11).** Pin: `--api --port N` binds N, and `ResolveServerName` gives `api_server_N`. | `wp17s2_residual.md` R9; `res_G1.md` G1-d (read). | — |
| DX | Dataset-delete commit boundary (`f4d99ab4f`) | **Keep the lab boundary.** External removals run before the row transaction and return their errors. Folded in: the tag's stop phase (datasets without a fork profile), the `ingestion_task`/`ingestion_task_log` lock and delete, and the ee hooks. Dropped: the exported `DeleteDatasetTx`, `CleanupDatasetExternal` and `DatasetCleanupPlan`, with their tests, including `crud_delete_projection_test.go:109,125` (C38). | The advisor's default was the tag's split, unless a lab pin on a dataset without a fork profile requires a pre-commit removal that returns its error. `TestDeleteDatasetStopsOnAFailedStoreDrop` (`crud_store_drop_test.go:161`) is such a pin; L23 at `:1269-1270` says the same. The only CE caller is `DeleteDatasets` (R1). | — |
| DX-u | User-delete boundary (`deb00e3c6`) | **The tag's `DeleteTx` + `CleanupUserExternal` names and transaction, with the lab's boundary for stores.** Before the transaction, in the fork pre-stage: the blocked-task refusal, the Qdrant memory refusal, the fork run leases, `forkGuard.Purge()`, the legacy-vision deletes, and **every per-dataset `DropChunkStore` while the profile rows exist** (fork-profile datasets in the bounded engine; upstream stores, first drop). After the commit, in `CleanupUserExternal`: the tag's remaining external cleanup, the upstream-store re-drop, vision drops, the kept-file log and the file-object release. The row transaction is wrapped in `RetryLockConflicts`. **`deleteExternalData` skips the per-dataset Qdrant `DropChunkStore` calls** (`user_delete.go:615` via `dropUserChunkStore` `:803-808`, and `:652-656`; overrides `res_G3.md` hunk 8). Qdrant's two drops are therefore the pre-stage drop and `dropDatasetStoresAfterDelete`, as the `drops == 2` pins require (Neon r2 N5, inferred). | Astra A3a and Neon F1 agree: a post-commit drop routes to the upstream surface once the profile row is gone. Lab pins: `TestDeleteUserDropsBeforeTheProfileRowGoes` (`user_delete_router_order_test.go:34`, read), `TestDeleteUserDropsUpstreamStoresAgainAfterTheCommit`, `TestDeleteUserPostCommitDropFailureIsLogged`, `TestDeleteUserRemovesTheDeletedDatasetsVisualGraph`. Upstream's `TestDeleteUserKeepsUserWhenDatasetBucketRemovalFails` is the tag's own reversal and is taken as the tag has it (astra A3b). | — |
| DY | Force-STOP during dataset delete (`6810f0447`) | **A dataset with a fork profile gets no stop phase.** The run-lease guard refuses a live run, and nothing is written before it. | `res_G2a.md` LOCKS §3. | — |
| DZ | `recoverStoppingTasks` (`17046f665`) bypasses L24 | **For each fork-profile task: take the run lease, or skip the task when the lease is unavailable.** The fork sweep tick (30 s) also finalises fork-profile STOPPING tasks under the lease. | `wp17s2_register.md` RC-494; astra A7 SOUND. | — |
| DL | `leaseForkRun` and the tag's `taskRootCtx` | **`leaseForkRun` takes `taskRootCtx`, and all three of its returns use it**: no DB, no profile, and the lease. The attempt context derives from the lease context. | RC-122; astra A7 note, confirmed at `fork_document.go:330-342`. | — |
| DC | Chunk images and fork datasets in chunk add and edit (`9e73e0ce7`) | **Fork datasets are refused in `PrecheckAddChunk`/`PrecheckUpdateChunk`**, the synchronous half that answers before the tag's `200 processing`. They are refused again in `AddChunk`/`UpdateChunk`, before the image store and the embedding call. Datasets without a fork profile keep the lab's immediate delete of a replaced or removed image. The delete targets the old key derived from `currentImageID`, only when `oldKey != newKey` (content-addressed keys). | `res_G3.md` row 2; R7 (the tag's document delete never sweeps images by prefix); Neon F9 (`handler/chunk.go:599-612,763-789` at the tag). | Upstream adds a prefix or history sweep. |
| DM | Chat final store (`5e69d088d` vs RC-356) | **Both rules apply.** The lab rule decides `content`. The tag's `content_display` is written only where it differs. | `res_G3.md` row 1. | — |
| DB | Title boosts (`5e69d088d`, QueryBuilder ^10/^5 → ^2/^2) | **The merge commit keeps ^10/^5 as a pinned divergence.** The clean-merged `nlp/query_builder.go` and `query_builder_test.go` (`:33-34,386-387`) are reverted to ^10/^5. U12 takes ^2/^2 in both files, `chunkstore_lexical.go:40-41`, `lexicalSpecVersion` and `chunkstore_search_test.go:36`, and decides the empty-Fields behaviour (R3). **OP:** U12's reindex. | `wp17s2_residual.md` R3; Neon F8. | — |
| DR | `removeDroppedChunks` (`807b1c7c0`) on fork documents | **Explicit fork refusal, with a pin.** | `res_G2a.md`; REPORT. | — |
| DV | `image2text` → `vlm` (`f7c269c31`, `044fe82f8`) | **Take it.** Lab web `'vision'`/`'image2text'` literals become `'vlm'`. `chat_pipeline`/`agentic_pipeline` producer and consumer change together. | R2; G4 note 3. | — |
| DS | Sync name re-align (`8d301ed26`, outside `lockDocumentParse`) | **It goes inside `ensureSyncDocumentPostWrite`**, which already holds `lockDocumentParse(docID)`. Do not wrap the two in a second lock: the mutex is not reentrant. This overrides `res_G2b.md` hunk 1, which left the re-align unlocked. | Neon F11.1 (`sync_document.go:586-595`, `document_parse.go:44-82` in the worktree). | — |
| DA | `deleteDocRecordWithCounters` order (tag body) | **Move the mapping delete to just after the mapping read**, giving file2document → document → knowledgebase → fork config. That order matches `RebuildConnector`, dataset delete and user delete. | Astra A4, with a concrete interleaving (`v1.1.0 document_crud.go:618,643` against `connector.go:332,352`). | — |
| DK | `ensureKBFolder`'s new owner update of a folder row (knowledgebase X → folder X) | **Change the owner in its own transaction, after `ensureKBFolder`'s knowledgebase transaction commits.** The mapped branch of `addFileFromKB` (both implementations) is tx { `LockParentFolder` → update }. | Astra A5: deadlock interleaving against dataset delete R1/R7. | — |
| L34 | Document `chunk_method` vocabulary on the upstream-profile PATCH route (RV-4) | **Take the tag's `registry.IsValid`** (`v1.1.0:document_dataset_update.go:546-557`). Delete `validDocumentChunkMethods`, which is active at HEAD and dead at the tag. `naive` stays accepted through `builtinAliases` (`naive` → `general`). The tag rejects `knowledge_graph` and `tag` on this route, although dataset create still accepts `knowledge_graph` (`canonicalDatasetParserID`). Fork datasets keep their worker's validation, unchanged. L34's amended line: "follows upstream's registry on upstream-profile datasets". | U1 B-L34; `review_rv_neon_r1.md` RV-4; `v1.1.0:pipeline/builtin_registry.go:145-152,215-225`. | U3 finds an upstream-profile path in the lab that needs `knowledge_graph` or `tag` through this route. |

## 2. Pins

**Pre-merge pins (U0).** They are written and mutation-checked on HEAD, on `wp17/merge-v110`, after the worktree's
`git merge --abort`. A red pin after the merge then means a lost guard.

| Pin | Guards | What U0 writes or does |
|---|---|---|
| P-M1 | Must-keep 1, graph-delete permission | Handler test: a caller without dataset read access gets **HEAD's actual contract**. That contract is `respondPermissionError(c, err, false)` → `common.RespondError` with the permission code in the JSON body (`dataset_artifact.go:71-74`, `handler/common.go:37-39`), not HTTP 403. |
| P-M5 | Must-keep 5 | Locking read on `knowledgebase` before the writes in the same transaction, at both `lockAccessibleDatasetForUpdate` call sites: `update.go:187` (upstream `UpdateDataset`, new pin) and `fork_routes.go:582` (pinned by `TestUpdateForkDatasetRenamesTheFolderAfterTheDatasetLock`). `update.go:641` is the helper's definition (U0 correction, 2026-12-08). |
| P-M2b | Must-keep 2, real row-lock blocking | MySQL integration test: `addFileFromKB` blocks while another transaction holds the folder `FOR UPDATE`. **Required.** If the integration tier is unavailable, U0 stops (failure state). |
| P-L6b | Must-keep 3 / L6, lease loss | `loseLease = true` on the batch metadata path, `ErrMetadataLeaseLost` refused. A post-merge twin covers `patchDocumentMetadata`. |
| P-M6c | Must-keep 3, migrate lock wiring | `--migrate` runs through the lock (HEAD: `InitDB` → `withMigrateLock`). Re-targeted after the merge to `runServer --migrate` → `migration.Migrate`. |
| stale names | L18, L19, L33, L38, L53 | U0 maps every stale pin name in `wp17s2_pins.md:36-44` to the current test, two of them already identified, and corrects `go_lab_rebase_prompt.md` in U0's commit. |
| existing | L6, L24 (19 tests), L48 (`TestUpload_UP4_ParentGoneUnderTheLock` "folder create"/"upload into a new subfolder", R6), L83 unit order pins, M6 (chat fork guards, dataset delete purge, vision and VG, server flags), `ErrFileLinked` | Run each one green on HEAD, and mutation-check the must-keep ones, one mutant per guard. |

**U0 pin names (written 2026-12-08, `4cb5c984b`; part of the deploy gate):**
- P-M1: `TestDeleteDocumentGraphRefusesACallerWithoutReadAccess` (`internal/handler`).
- P-M5: `TestUpdateDatasetLocksTheDatasetBeforeItsUpdate` and `TestUpdateForkDatasetLocksTheDatasetBeforeItsUpdate`
  (`internal/service/dataset`).
- P-M2b (MySQL tier): `TestDAOAddFileFromKBWaitsForTheFolderLockOnMySQL` (`internal/dao`) and
  `TestServiceAddFileFromKBWaitsForTheFolderLockOnMySQL` (`internal/service/document`).
- P-L6b: `TestBatchMetadataUpdateWritesNothingAfterALostLease` (`internal/service/document`).
- P-M6c (MySQL tier): `TestInitDBMigrateWaitsForTheMigrateLockOnMySQL` (`internal/dao`). Re-targeted after the
  merge.
- M6 purge: `TestDeleteDatasetPurgesForkDocumentsBeforeTheRows` (`internal/service/dataset`).

**Post-merge pins**, written in the units that change the code (§7). Each line names its guard.

- **Leases and contexts**
  - DZ: a held run lease leaves a STOPPING fork task alone.
  - DL: a lost lease cancels the attempt context.
  - DL: a run without a fork profile keeps the `taskRootCtx` values.
- **Folder and document writes**
  - Must-keep 2: the mapped branch of `addFileFromKB` runs under `LockParentFolder` in one transaction, in both
    implementations.
  - DK: the owner update runs in its own transaction.
  - DA: the mapping delete runs before the document delete.
  - L6 twin: `patchDocumentMetadata` refuses a replacement without a lease, and `BatchUpdateDocumentMetadatas` counts
    a lease refusal as `failed` → `CodeServerError`.
- **Engine and chunk paths**
  - Must-keep 4: `forkQdrantRouter` implements neither `ChunkGrouper` nor `RowWalker`, **and** `engine.WalkRows` falls
    back to `Search` and refuses fork datasets.
  - DR: `removeDroppedChunks` refuses fork documents.
  - DC: fork datasets are refused in `Precheck*` and in `AddChunk`/`UpdateChunk`, and the old image key is deleted
    only on a change.
  - DB: QueryBuilder title boosts are ^10/^5 until U12; from U12 ^2/^2, equal to the Qdrant lexical spec (cross pin in `internal/engine/qdrant`).
- **Migrations**
  - D2: `modelTypeStringToBit` equals the entity constants.
  - G1-a: a second `--migrate` applies a new lab step, and `migrateModelTypeLayout` runs first.
  - G1-b: the migrate lock waits, cancels on loss, and the next step stops.
- **Modes and channels**
  - G1-c: standalone is refused under fork mode, and a channel turn over a fork dataset is refused before
    `GetOrCreateForChannel`. The RC-352 think flag in `consumeChatChannelRESTStream` (L100) has its own pin.
- **Access (D8)**
  - fork_eval on the real `DatabaseChecker`: owner = creator, tenant-owner-not-creator, admin on a team dataset.
  - M1-M6 cells, one pin each; the M3 lab check has its own.
  - The `AccessibleE` callers answer like the checker.
- **Capabilities and preserved behaviour**
  - D1: file-commit routes, user-delete commit release (L51), and the wiki-history web UI.
  - D3b: the parser option and web field.
  - D7: the heartbeat reports in the lab build; DingTalk registered; the Timeline kind compiles; the preview runs.
  - DM: content and `content_display`.
  - DV: `vlm`.
  - C11: no duplicate dataset folders.
  - C21: one `cleanupPreviewArtifacts` call in the clear path.
  - Admin `Bootstrap` returns its error (L33).
  - `docToRawMap(doc, forkConfig)` in `document_upload.go`.

**RV pins (U4/U3, post-merge; listed in §8 "RV review r1", part of this section's deploy gate):**
- RV-2's seeded-token pin and the `retrievalByKind` upstream-profile pin;
- RV-1's (a)-(d) pins, plus the L29 edge pins;
- the M3 pins at both sites;
- RV-4's fork PATCH pin.

## 3. Conflict resolution tables

The per-hunk tables are the five `inputs/res_G*.md` files. They apply as written, **except for the overrides below**,
which follow §1.

- **All groups:** a D2 row takes 1<<10 for Scoring, and no row renumbers the vision bits. The capability rule of §1
  applies to every kept capability.
- **G1:**
  - G1-a/b/c/d as ruled.
  - Heartbeat kept as lab code. `bootstrap/stub.go` and `TestStartHeartbeatDoesNotReportInCommunityEdition` stay
    untouched. The server call sites call a lab-named starter instead (`api/server.go:387`, `ingestor/server.go:210`,
    `syncer/server.go:130`, `chatter/server.go:54` in the worktree), and a pin covers that starter (C46).
  - `config_getallconfigs_test.go` hunk 1 keeps the credential masking (D6 row).
- **G2a:** DX, DY, DR as ruled. `crud_delete_test.go` follows its default and adds P1-P3. Q4 (Search App reranker
  tenant on the fork branch) and the fork branch's skip of `ListReadableDocumentIDs` (`res_G2a.md:186`) go to §8 as
  U1 checks.
- **G2b:**
  - D1 as ruled above (lab code, call-site seams); its "option A, behind the seams" wording is replaced.
  - D3 take; D6 and D8 adopt.
  - The "Undefined symbols" list is part of the merge commit.
  - DA and DK as ruled.
  - DS overrides hunk 1.
  - Q3 (L34 vocabulary against `outline`/`summary`/`enriched`) and the DAO `opts.AccessScope` on the fork document
    list (`res_G2b.md:358-360`) go to U1.
- **G3:**
  - Rows 1-6 as ruled: DM, DC, DX-u (replacing its post-commit store drop), D6, D1 (commit deletion kept, not
    `deleteFileCommitsEE`), D2/DV.
  - The `mysql_session.go` deletion is kept, and `acquireSyncDocumentLock` goes together with G2b's
    `sync_document.go` row.
  - Inline vectors use `common.VectorColumnName` at the 4 Qdrant sites.
  - `res_G3.md:274` (`ChunkStore` write path against `deriveFieldsFromDSL` keys) goes to U1.
- **G4:**
  - The enrichment override becomes a dropdown item.
  - D3b restores the Excel-to-HTML field and its keys in all locales.
  - `graphrag`/`raptor` go into a lab type for `fork_parser_config`, and the shared `Parserconfig` is upstream's.
    This supersedes `res_G4.md` note 2.
  - **The viewer keeps the case-insensitive check:** HEAD pins `['html','htm','HTM']`
    (`web/src/pages/document-viewer/index.test.tsx:42`).
  - `package-lock.json`: take the tag's lock, then `npm install --package-lock-only`.
  - `tenant_id`/`user_id` on the fork detail response (`res_G4.md:191`) goes to U1.

## 4. Clean-merged but wrong (no conflict marker shows these)

All rows land in the merge commit (U3) unless the Unit column names another unit. The sources are the group files,
the dropped-line sweep (`inputs/dropped_lines.py`) and REPORT "Other merge-critical facts".

| # | Where | What | Fix | Unit |
|---|---|---|---|---|
| C1 | `handler/dataset_artifact.go` | Graph delete loses its dataset check, and the `!ee` stub allows everything | Call-site `datasetOwner` check before `checkDocumentGraphWrite` (P-M1) | U3 |
| C2 | `cmd/ragflow_server.go` | Lab argument checks merged below the kingpin parse: `seen` and `helpFlag` undefined, the mode list is fixed, and they run after the `--help` return | Re-seat into `runServer`/kingpin; per-command help pin | U3 |
| C3 | `cmd/` + `NewDocumentService` | No process installs `InitializePublisher` | Re-place it in `runServer` | U3 |
| C4 | `cmd/*_test.go` | Tests read `main`'s body, which is now in `runServer` | Re-target | U3 |
| C5 | `dao/database.go` | `requireForkSettingsBackfill`, `requireVisionGeneration` in `InitDB` | Start checks that use G1-a's readiness checks | U3 |
| C6 | `forkrun/vision_replay_manual_test.go:315` | `dao.InitDB(ctx, false)` (old signature, `manual` tag) | Update | U3 |
| C7 | admin bootstrap | `ApplyDefaultTenantInviteEnabled` gone (`0c5ff25a2`) | Drop the call; keep `Bootstrap`/`createOwnerTenant` and its error return (L33) | U3 |
| C8 | `docker/compose.go-app.yml:182` | `--init-superuser` is no longer a flag | Drop it | U3 |
| C9 | `service/file/file_folder.go:1132,1251` | `Storage.Move`, which the lab removed (L47) | Lab move path | U3 |
| C10 | `22ea6f46d` in `file_delete.go`, `user_delete.go` | Existence probes dropped before deletes | Keep the lab's fail-closed form (L44, L50, L51, RC-507) | U3 |
| C11 | `dao/file.go` `newAFileFromDataset` | HEAD's `return existingFiles[0], nil` dropped outside the markers | The tag's owner match plus the L49 same-owner dedupe | U3 |
| C12 | `addFileFromKB` (both) | Mapped-branch `UPDATE file` with no tx or lock; `kbFileRows` lost `ownerUserID` | tx { `LockParentFolder` → update } (DK) | U3 |
| C13 | `document_metadata.go` | `patchDocumentMetadata`/`writeDocumentMetadataStore` write outside L6; `splitCombinedDocumentMetadataValues` undefined | Re-seat under the lock and lease; `common.SplitCombinedMetadataValues` | U3 |
| C14 | `sync_document.go:534`, `document_upload.go:210` | `removeObjectBestEffort` | `storage.RemoveBlob` | U3 |
| C15 | `file_move_unique_test.go`, `file_delete_toctou_test.go`, `chunk.go`, two dataset tests | `ObjExist`/`removeFileObject`, which the lab removed | Adapt to the lab storage interface | U3 |
| C16 | `handler/dataset.go:417,592` | `operationLog` uses, including the clean-merged `datasetAppQuotaRefused` helper | Strip them | U3 |
| C17 | `ingestion_service.go:237`; `fork_document.go:298` | `newDocStateUpdater` now takes `(db, docEngine)`; `apply`'s new error is discarded | Update the call; handle the error | U3 |
| C18 | `doc_state.go` | `UpdateMetadataTo(nil)` → the managed-key removal wipes the record | Empty-map target | U3 |
| C19 | `ingestion_service.go` | `recoverStoppingTasks` unleased; `leaseForkRun` on `e.ctx`; the Nack hunk sits in the lab-modified `settleMessage` | DZ, DL; check placement | U3 |
| C20 | `ingestion_service.go`, `ingestion_task_service.go` | `03c422f7a` removes the Redis cancel flag | Take it; confirm a lease-lost cancel stays distinct from a user stop (pin) | U3 |
| C21 | `document_parse.go` | `cleanupPreviewArtifacts` targets the wrapper's old body | One call, in `clearParseResults`, after the counters release; the lab form without `ObjExist` survives | U3 |
| C22 | `chat_*.go` | The `onDelta` closures call the old bool `EnterReasoning`; failover must rebind `plain.state` | Per G3 | U3 |
| C23 | `chat_channel.go`, `chat_channel_rest.go` | The fork guard is missing from `PrepareChatChannelCompletion`; RC-352 is missing from `consumeChatChannelRESTStream` | Re-seat both (G1-c) | U3 |
| C24 | `service/user_delete.go` (moved) | `servicepkg.` qualifiers, lab field names, `commitIDs`; 11 stranded `admin/user_delete_*_test.go` files | Move to package `service`; D1; DX-u | U3 |
| C25 | `grep_service.go` | `toChunks` undefined | Per G3 | U3 |
| C26 | `feature_gate_test.go:137`, `chunk_image_restore_test.go`, a tag `ChatCompletions` call | Moved package, old signature, extra `nil` | Adapt | U3 |
| C27 | `validateRESTDatasetIDs` | Duplicate `datasetIDs` | Remove one | U3 |
| C28 | web | D3b component and keys; `'vision'`/`'image2text'` literals; the `total_datasets` mock; the `previewHtmlFile` mock; enrichment-override pins that click without opening the menu (`:522` passes vacuously) | Per G4 notes 1, 3-7 | U3 |
| C29 | web | `818960c75`'s processing guard misses the fork `ChunkMethodDialog`; two dataset-detail query keys | Extend the guard if the Go guard covers the fork PATCH route (U1); refresh both keys | U3 |
| C30 | `sync_document.go` | The name re-align is unlocked | DS | U3 |
| C31 | `qdrant/chunkstore*.go`, `docengine.go` (4 sites) | `TestNoInlineVectorColumnVocabulary` | `common.VectorColumnName` | U3 |
| C32 | `docker/launch_backend_service.sh` | Deleted at the tag; `errForkSettingsNotBackfilled` names it | Take the deletion; reword the error | U3 |
| C33 | `internal/syncer/server.go` | The syncer server moved; the lab's `Admitters` comment | Carry the comment; check with `git grep -n Admitters internal/syncer internal/server` | U3 |
| C34 | `internal/engine/backends_default.go`, `global.go` | No `case "qdrant":` (startup fails "unsupported doc engine type"); unused `net/http`/`time` | Re-seat the lab Qdrant case; drop the imports | U3 |
| C35 | `dao/model_migration.go:66-67`, `entity/types.go:66` | `"decision":128`, `"scoring":256` literals; stale comment | D2 (the Cell C limit is recorded, not changed) | U3 |
| C36 | `service/chat.go:568,1417` | `llmSettingModelType` leaves `modelType` unused | Per `res_G3.md:35` | U3 |
| C37 | `chat_fork_test.go:1052` | `TestChannelMessageRefusesForkChatBeforeTheSession` uses removed `ChatChannelService` members | Re-target to `PrepareChatChannelCompletion` (C23) | U3 |
| C38 | `crud_delete_projection_test.go:109,125,152` | Calls `DeleteDatasetTx`/`CleanupDatasetExternal`/`ObjExist` | Adapt to DX's `deleteDataset` | U3 |
| C39 | `document/cleanup_file_key_test.go:40` | Calls the deleted `cleanupFileReferences` | Per `res_G2b.md:213-214` | U3 |
| C40 | `agentic_rag/deep_read_paging_test.go:140` | Removed `tenantID` arg; `IndexNamesFor` mapping | Per `res_G3.md:98,100` | U3 |
| C41 | `ingestion/service/nil_database_guard_test.go:62` | 3-arg `newUnitIngestor` | 2-arg form (`0cef432bd`) | U3 |
| C42 | lab callers of changed upstream signatures | `NewIngestor` (`0cef432bd`), `BuildIngestLog` (`4ac51b18d`, `28f95b106`), `DeleteStale` callback (`dc9b63ea7`), `chunkcache.Store.DeleteMany` (`8d074e5a5`; the lab kvrocks client lacks it), `modelcontext` import path (`270c86f57`), `GetOwnerFilterByQuery` (`6a449a876`) | Follow each; implement `DeleteMany` on the lab kvrocks client | U3 |
| C43 | web tests | `parsing-status-cell.test.tsx:149,387` render `ParsingStatusCell`; `dataset/setting/index.test.tsx` needs the `useFetchDatasetPipelineConfiguration` mock | Retarget to `ParseCell`; add the mock | U3 |
| C44 | web types/locales | `hooks/parser-config-utils.ts`, `interfaces/{database,request}/document.ts`, `locales/zh.ts` (L77 ratchet) | Per `res_G4.md:146,193`; U3 owns the locales | U3 |
| C45 | `nlp/query_builder.go`, `query_builder_test.go` | Clean-merged ^2/^2 | Revert to ^10/^5 (DB) | U3 |
| C46 | D1/D3b/D7 clean-deleted files | File-commit Go and web files. D3b Go: `common/parser_config.go` fields, csv/xls/xlsx parsers, `office_table_render.go`, `ingestion_parser_config_migration.go` entries. Heartbeat reporter plus a lab-named starter at the 4 server call sites. DingTalk connector, registration and web card. Timeline kind, chain and template. Preview handlers and web sheets. | Restore as lab code: D1, D3b and heartbeat in U3; DingTalk U7, Timeline U8, preview U9 | U3, U7-U9 |
| C47 | `vision_sidecar/test_canonical_answer.py:395` | `LAB_GAPS["api_4_conversation"]` lacks `dsl` and `version_title` after `migrateAgentSessionVersions` | Add them (bind-mount preflight first) | U13 |
| C48 | `forkquery`, `forkrun`, `fork_embedding_check.go` | The five `AccessibleE`/`IsJoinedTenant` callers | D8 | U4 |

The sweep only sees lines the lab *added*. A base line the lab relies on that upstream deleted, such as C11, shows up
only when the hunks are read.

## 5. Locks and transactions (astra r1 applied)

The material is `res_G2a.md` "LOCKS AND TRANSACTIONS" (DX phases A/B/C, R1-R10) and `res_G2b.md` "LOCKS AND
TRANSACTIONS" 1-6, with these astra results applied:
- **A1:** DX adds no new cycle. **R4's EXPLAIN on lab MySQL is still open** and must come back before U3 commits: U1
  runs it, read-only.
- **A2:** sound.
- **A3:** applied in DX-u.
- **A4:** applied as DA.
- **A5:** applied as DK.
- **A6:** sound.
- **A7:** sound, with DL's three returns.
- **A8:** applied in G1-b.

**Defects that already exist at HEAD.** The lab lead read each interleaving at HEAD and registered it on 2026-12-07 as
RC-560 (a), RC-561 (b) and RC-562 (c), all class C:
- (a) User delete against dataset delete, a file/mapping lock inversion on datasets without a fork profile (A1).
- (b) Dataset rename against dataset delete, a knowledgebase/folder inversion (`update.go:641-643,587` against
  `crud.go:670,727`).
- (c) The 2-second window of the migrate-lock watcher (A8).

The merge does not fix them; they are not regressions.

## 6. Migration runbook (lab DB only; deploy-time, unit U13)

1. Preflight: no RUNNING ingestion tasks, and no running `artifact_enrichment` `task` rows.
2. Read-only checks:
   - one SELECT each for the legacy marker and the `user_canvas_version.session_snapshot` column;
   - counts of the rows `migrateAgentSessionVersions` touches: `api_4_conversation`, drafts with
     `session_snapshot=true`, and `agent_checkpoint_workflow`;
   - the D8 counts: datasets, chats, search apps and connectors whose creator is not the tenant owner; `api_token`
     rows with `user_id <> tenant_id`; dataset-owning tenants without a valid self membership row; and documents
     whose `created_by` differs from their dataset's creator. At U1 (2026-12-07) every count was 0. A non-zero count
     at deploy time means the D8, RV-1, RV-2 and RV-3 effects reach real rows: list them before the apply.
3. Back up the lab DB (dump), then stop the app containers.
4. Dry run on a copy of the dump in a throwaway MySQL. Run the merged binary's `--migrate` and compare the step-2
   counts.
5. **OP:** the operator's OK for the real `--migrate` on the lab DB. It is a lab-data apply.
6. `docker compose -f docker/compose.go-app.yml run --rm --no-deps api --migrate -f /ragflow-go/lab-conf/service_conf.yaml`.
   - The first run executes the baseline: `MigrateLegacy` with `migrateModelTypeLayout` first, the `af492ba97`
     `v1.0.0.2` step, the agent-session step and the five widenings.
   - Then it runs the lab hook (G1-a).
7. Recreate `api`, `ingestor` and `admin` without `--init-superuser`.
   - Smoke one retrieval per test dataset.
   - Scan the API and ingestor logs for `byte drift|traceback|panic`.
   - The admin Service Status page shows `api` and `ingestor` (D7).
   - Apply C47 after the preflight.
8. Rollback means restoring the dump. Never run the old binary against the migrated DB: its downgrade check reads the
   deleted marker and would start.

On the sidecar side, no Peewee edit is needed. Never point `harness/oracle_run.py` at the lab DB.

**Amendment 2026-12-10 (U13 lead; record `inputs/u13/checklist.md`, `inputs/u13/conf_readers.md`): the conf mount.**
The app containers bind-mount `conf/` from the main checkout (`docker/compose.go-app.yml:33,113,157`), which is
pre-merge until U15. The merge changes 31 `conf/` files. The `--migrate` baseline reads `conf/llm_factories.json` and
`conf/system_settings.json`, and `api`, `ingestor` and `admin` load `conf/models/*.json` at start (a parse error is
fatal). `vision_sidecar/` and the two `rag/res` files are identical between the trees, and the app image's inputs are
unchanged (`Dockerfile.go-lab-app` is not in the merge).
- Steps 6 and 7 run from `/home/jo/rf/ragflow_go-wp17` with its `docker/compose.go-app.yml` (no `--init-superuser`)
  plus `inputs/u13/compose.u13-conf.yml`, which points `/ragflow-go/conf` at the wp17 tree. The resolved `compose
  config` differs from the main checkout's in exactly 7 lines: `--init-superuser` and three conf sources. The project
  name is the same. After the recreate, check the mounts with `docker inspect --format '{{json .Mounts}}'`.
- The binary is `build-wp17/bin-u13/ragflow_server` (sha256 `607ad247…`), installed with `.new` and a rename over
  `ragflow-go-lab/build/bin/ragflow_server`. The pre-merge binary (sha256 `52c0f452…`) is copied to `backups/` first.
  Rollback = the dump plus that binary, recreated on the main checkout's compose file. The dump has no `DROP DATABASE`
  and drops only its own 59 tables, so loading it in place would leave `database_version` (rows 0 and 1) and
  `codex_thread_map`. A later retry would then read the DB as versioned and skip the baseline (review
  `review_u13conf_sol_r1.md` F2). Restore order: `DROP DATABASE ragflow_go`, `CREATE DATABASE` (as in the dump), load the
  dump, then re-run A1 (`database_version` absent, legacy marker `v1.0.0.1` present) before starting the pre-merge
  binary.
- From F3 (recreate) until U15 or rollback, every `ragflow-go-app` compose call uses the wp17 file plus the override.
  No `q1e_lab_window` window (`vision_sidecar/harness/q1e_lab_window.py`, which recreates from the main file) and no
  image-cloud overlay runs in that span. A recreate from the main file would start api on the pre-merge
  `conf/models` against the migrated DB, and admin with `--init-superuser`, which the merged parser rejects (review F1).
- The wp17 worktree is frozen (no commit, checkout or reset) while it is mounted.
- U15 adds: after the merge-back, check with `diff -r` of the two `conf/` directories that main's equals wp17's, recreate on the main compose file
  without the override, then re-check the mounts and run one retrieval smoke and the log scan. Remove the wp17 worktree
  only after that.
  - **Gate row 6b carry (2026-12-10, `inputs/u13/rc625_rc579/plan.md` §2.5).** Before that recreate, one commit on
    the merged branch adds two entries to `docker/compose.go-app.yml`, with sources in the main checkout:
    - the ingestor's `environment: {RAGFLOW_ADMIN_HOST: ragflow-api}` (RC-625);
    - the api's read-only bind of `internal/ingestion/knowledge_compile/templates` (RC-579).
  - The same commit amends the admin header comment.
  - After the recreate, re-run F7 and F22 with `inputs/u13/rc625_rc579/verify.sh`.
- Dry run (step 4) done 2026-12-10: the merged binary's `--migrate` on a copy of the dump in a throwaway MySQL 8.4.5
  on an internal-only network, with wp17 `conf/`. Exit 0; baseline `000000` then `000001`; a second run applies nothing.
  See `inputs/u13/checklist.md` D for the before and after.

## 7. Units

One implementer works in `/home/jo/rf/ragflow_go-wp17`. A merge commit is one commit, so U2-U3 are phases inside it.
U4 onwards are separate commits on the same branch. Every commit that changes an invariant's code updates
`go_lab_rebase_prompt.md` **in the same commit** (`feedback_update_rebase_doc`). Nothing deploys before U14's verifier
run and every §2 pin is green.

| Unit | Job | Input | Output | Failure state | Depends on |
|---|---|---|---|---|---|
| U0 | Pre-merge pins on HEAD | §2 pre-merge table | Runs after U1, which needs the trial-merge files. `git merge --abort` in the worktree. P-M1, P-M5, P-M2b, P-L6b and P-M6c written **in lab-only test files**, so that the re-merge creates no new conflict. Each must-keep pin mutation-checked, with a mutant that goes red. Stale pin names mapped. One commit with the doc fixes. | (a) A named pin is red on HEAD: register it as pre-existing and carry on. (b) A mutant survives: strengthen the pin before going on. (c) The integration tier is unavailable for P-M2b: stop. | U1 |
| U1 | Open fact checks | §8 "Unverified" | One answer per item, appended to §8. Items: R4 EXPLAIN; the Go `818960c75` guard on the fork PATCH route; Q4 reranker tenant; the `ListReadableDocumentIDs` fork skip; L34 vocabulary; the DAO `AccessScope` on the fork list; the `ChunkStore` derive keys; `tenant_id`/`user_id` on the fork detail; the RC-68 second read | An answer flips a ruling: that row alone goes back to review | — |
| U2 | Re-run the merge, then resolve every conflict marker, bottom-up along the Go package graph | §3, `res_G*.md`, §1 | First `git merge --no-commit --no-ff v1.1.0` on top of U0's commit; rerun `hunks.py` and compare with `inputs/hunks.tsv`. Then no markers left, applied by layer: (1) `entity`, `common`, `utility`, `storage`, `config`, `bootstrap`; (2) `dao`, `engine`, `migration`; (3) `service`; (4) `service/{dataset,document,file,chunk,nlp,datasetartifact}`; (5) `ingestion`, `syncer`, `agent`, `agentic_rag`, `handler`, `router`, `admin`; (6) `server`, `cmd`; (7) web | A resolution needs a ruling §1 lacks: stop that file and send it to the advisor; the rest continues | U0, U1 |
| U3 | Make the merge build and pass, then commit it | U2 tree, §4 (U3 rows), §2 post-merge pins for U3 | `bash build.sh --go`. Package-scoped `--test` in the U2 layer order. Full unit tier. Every tagged tier compiles (`build.sh --test-{integration-go,manual,e2e} -run '^$' ./...`, L38). Web jest + tsc (baseline 66) + lint. The binary's help for each mode, and `ld.lld` checked. `dropped_lines.py` rerun with every row explained. The `go_lab_rebase_prompt.md` updates (U14 list) for code in this commit. The merge commit. | A red check is fixed inside U3. A third failed fix-verify cycle on one item stops and goes back with its output. | U2 |
| U4 | D8 `AccessibleE` callers, M3, fork `/retrieval` access (RV-1..RV-3) | C48, §1 D8, §8 "RV review r1" | **Step 1 done 2026-12-09** (`inputs/u4/step1_m3_at_tag.md`: 0 upstream tests broken; M3 stays). Enumeration `inputs/u4/enum_u4.md`, sol r1 REVISE, dispositions `inputs/u4/review_enum_dispositions_r1.md`. sol r2 (cap) → r3 applied by the lead (`review_enum_dispositions_r2.md`). **M3 closed 2026-12-09:** `a8a27c49d` + fix round `66e460a7e` on `wp17/merge-v110` (`inputs/u4/m3_impl.md`, diff review `review_u4m3diff_sol_r1.md`). **U4 CLOSED 2026-12-09:** the callers/RV unit is `a6ad1c9b9` (enum r3a; implementer report `build-wp17/u4-work/callers/impl_report.md`; unit 189 ok/0 FAIL; MySQL H-coll green). Astra r1 ACCEPT, no round 2 (`inputs/u4/review_callers_dispositions_r1.md`; carried to U13: the lab DB precheck; to U14: two L29 edges and the RV-3 status line). **First step (history):** in a throwaway worktree at the tag, apply both M3 hunks (dataset and document kinds only) and run `build.sh --test` on `internal/permission`, `internal/service/dataset` and `internal/service/document`. Then: the dataset-read callers on the checker (C1, C2, C5; C3/C4 stay per the r1 F1 ruling), with `permission.WithIdentity` attached in `Shell.serve` (every fork entrant, §8 RV-1 (c)) before any checker call. The dataset helper binds its own user argument, so `route.Handler.Upstream` gets no attach (enum r2, F9). The fork token branch on `api_token.user_id`, rejecting NULL or empty. The RV-1 readable-set check. The M3 lab check at both sites. M1-M6, L29 and RV pins. The L29 doc. | As U3. If the M3 test run breaks more upstream tests than a fixture-local fix can carry: M3 becomes a recorded L29 deviation plus an operator item. | U3 |
| U5 | — (merged into U3 in r2) | | | | |
| U6 | — (merged into U3 in r2) | | | | |
| U7 | DingTalk AI Table kept (D7) | `8d301ed26` deleted files | Lab connector, registration, web card, tests **Code merged 2026-12-10:** `a21c3efdb0` on `spike/go-qdrant-rc1` (record `inputs/u7/design_u7.md` r2; sol design r1 and diff r1 APPROVE WITH CHANGES, all applied, no round 2; evidence `inputs/u7/res/summary.txt`). Unit 189 ok/0 FAIL; web full suite red set = the 32 known; tsc 69 = base `6df536d038`'s set; 4 Go + 4 web mutants killed; build LLD 20.1.8 (`build-wp17/bin-u7`, sha256 `ac3469b5…`). RC-638 (C) registered. **DONE 2026-12-10:**<br>- Verifier sol r1 (`inputs/u7/verify_u7_sol_r1.md`, design §8): no U7 code defect. Three FALSE L-text rows register RC-639 and RC-640 (C) and add a sink to RC-638; docs fixed in `78a676dcf9`.<br>- Deployed 21:58Z: binary `ac3469b5…` and web `dist-a21c3efdb`.<br>- Probes pass (`inputs/u7/res/deploy_probes.txt`): test-connection `102` "access_token is required" (control `501`); card under Business applications; retrieval 30/30/30; log scan clean.<br>- Sync path UNVERIFIED (no syncer in the lab). | Partial: no deploy | U15 and the first measurement (decision B, §8 "U3 lead rulings") |
| U8 | Timeline compile kind kept (D7) | `18a0b0b4f` (29 files, Go) and `998096ce38` (web; amended 2026-12-10, design r2 §0) | Kind, chain, template, tests, web view **Code merged 2026-12-10:** `337f6cf768` merges `lab/u8-timeline` (code `8bd929e686`; record `inputs/u8/design_u8.md` r2; evidence `inputs/u8/res/summary.txt`). Unit tier 189 ok / 0 FAIL; full web suite: its red set equals the 32 known; tsc 69 = base set; M01-M16 and WM1-WM7 red; build LLD 20.1.8, help rc=0 for all four modes; stubs byte-identical.<br>- Sol design r1 and diff r1 (`review_u8diff_sol_r1.md` + dispositions): APPROVE WITH CHANGES, no code change. RC-645 (C; inherited stale timeline graph) registered.<br>- Verifier sol r1 (`inputs/u8/verify_u8_sol_r1.md`): no code defect. L108 fixed in `6c6446f1ef` (legacy structure entries count under Timeline; spread wording).<br>- **Deployed 2026-12-10 23:09Z** (no `--migrate`): binary `3f0e187c…` in api, ingestor and admin, web `dist-02c6047b6`. Probes (`inputs/u8/res/deploy_probes.txt`): builtins list timeline, status `0`, structure 500 = mindmap; browser Timeline tab + template option, 0 console errors; retrieval 30/30/30; log scan 0. Runtime timeline compile and X6 view UNVERIFIED (RC-644). | Done (runtime compile UNVERIFIED, RC-644) | U15 and the first measurement (decision B) |
| U9 | Pipeline preview kept (D7) | `fc356f03d` (about 93 files) | Lab code at the call sites of `handler/stub.go:122-130`, `service/stub.go:450` and `ingestion/task/stub.go`. Web run and log sheets. Go and web tests green. **Code merged 2026-12-11:** `bc7eec92b4` merges `lab/u9-preview` (code `4141be2aff`..`9e08ba335c`; record `inputs/u9/design_u9.md` r2; evidence `inputs/u9/res/summary.txt`, `res/report_impl.md`). Unit tier 189 ok / 0 FAIL; integration page cap PASS on the tracked `thirty-pages.pdf`; full web suite: its red set equals the 32 known; tsc 69 = base set; Go M1-M35 and W-M1..W-M8 red; build `b781929f…` LLD 20.1.8, help rc=0 for all four modes; stubs byte-identical.<br>- Sol diff r1 (`review_u9diff_sol_r1.md` + dispositions): APPROVE WITH CHANGES, F1-F5 fixed in `6f7c74152a`. Sol r2 (`review_u9diff_sol_r2.md`): finding 1 (overlapping runs, a regression from F4) fixed in `9e08ba335c` by operator decision, with no third review round.<br>- Register: RC-646 (C; prod reach none).<br>- **Deployed 2026-12-11** (no `--migrate`): binary `b781929f…` (05:59:40Z) in api, ingestor and admin; web `dist-f9fbdd678`. The merged-tip bundle crashed at page load (lab locale file inside vite's `src/locales/` chunk rule: circular chunk import); fix `f9fbdd6782` + `2a06c17b9f` (sol r1 SHIP WITH FIXES, F1 fixed), ff-merged. §7 probe (`inputs/u9/res/deploy_probes.txt`): steps 1-7 PASS: preview 200 with chunks, logs END with merged result, malformed PDF `CodeServerError` + `data.message_id`, built-ins 403 (unknown id 103), no op-log row or qdrant-go point (controls 3 / 8240), browser Run versions 2→3 and release 1→0, Run/run sheet/log sheet/View result with 0 console errors, retrieval 30/30/30, log scan 0 hits. | Done | U15 and the first measurement (decision B) |
| U10 | D6 follow-up | `085dc5e88` sites; `inputs/u10/enum_u10.md` r2; `inputs/u10/d6_rereview_amendment.md` | Enumeration done (r2). **Amended 2026-12-09 (sol r2 approve with changes, r3 applied; amendment §9):** a source fix in `engine/qdrant` (`connector.go` `send`, plus `chunkstore_update.go:263`). `send` returns only `StatusError` (method, path, status; `Body` deleted) or `RequestError` (method, path, fixed class; `Unwrap` keeps the cause). The detail is logged once at the client (Debug for 404/409, Warn otherwise). Pins Q1-Q9 (with Q7b and Q7c), each with a mutant. The `getchunk_missing_test.go:72` text is rewritten. The impact step includes the S1 C2 check. L17 line and the U14 D6 note in the same commit. RC-611 closes with it. **DONE 2026-12-09:** `2a4def0a6`, `4d14c88db` (diff r1 F1: fail state (a) found in review, the upstream syncer classifier matched transport text; restored by errno and status-text tokens, amendment §10), `de0b38110` (L17). Sol diff r2 approve with changes, cap reached; remaining gaps in amendment §11. **Operator 2026-12-10: merge with the gaps** (F1, F3 accepted; F4 binding on the next unit that touches `connectionClass`). RC-611 closed. | (a) A reader of `Body` or a caller that matches Qdrant text turns up in the impact step: stop and report, no code. (b) A pin's mutant survives: strengthen the pin. (c) The new `common` import makes a cycle: stop and report. | U3 |
| U11 | `--port` fix | G1-d | Pinned commit. **DONE 2026-12-09: `b065f0417`** on `wp17/merge-v110` (`applyServerPort`, `cmd/ragflow_server_port_test.go`, L108 G1-d bullet, +15 cite shift). Diff review `review_u11diff_sol_r1.md` approved with changes. The lead applied F1-F4: a standalone `--port` pin, non-default configured ports, two shorthand cites, and the name-override wording. The lead re-ran both surviving mutants and they are now red; `./cmd/...` EXIT 0; `build --go`, LLD 20.1.8, help checks by the implementer. Not run: the integration-tier standalone startup. Still open, not fixed (tag behaviour): standalone `--port N` sets both the API and the admin port. | — (one-line fix; red pin = fix it) | U3 |
| U12 | Title boosts ^2 on Qdrant (DB) | R3, C45 | `query_builder.go`, `query_builder_test.go`, `chunkstore_lexical.go:40-41` at ^2/^2; `lexicalSpecVersion` bump; `chunkstore_search_test.go:36`; the empty-Fields decision; reindex **OP** (**approved by the operator 2026-12-09**). **Design 2026-12-09:** `inputs/u12/design_u12.md` (sol r1 APPROVE WITH CHANGES, `review_u12design_sol_r1.md`, dispositions §9): `lexicalSpecVersion` → `u7-lexical-2-fnv1a32`; empty Fields stays the indexed set (BM25 fallback); no backfill writer (0 `chunks_*` points in the lab); the reindex is the U13 step below. **DONE 2026-12-09:** `99224a4cd` (code, pins incl. the `qdrant_test` cross pin and the v2 stamp literal; mutants m1-m5 red), `b3435a7e5` (diff r1 F1-F3 text). Sol diff r1 APPROVE WITH CHANGES (`review_u12diff_sol_r1.md`), all three Low applied, no round 2 needed. Unit tier 189 ok/0 FAIL, `build --go` LLD 20.1.8, help ok. UNVERIFIED: live qdrant integration (carried to U13). | No reindex OK: U12 stays unmerged and the divergence pin stays | U3 |
| U13 | Deploy (§6) | merged binary and image | Lab on the merged build; smoke and log scan clean; C47. **U12 reindex step** (design §9 F1-F3): before the binary install, with ingestion stopped, list the `chunks_*` points off `u7-lexical-2-fnv1a32` (id, `kb_id`, `doc_id`); after the install re-parse each listed document (`doc_id == kb_id`: re-run the dataset compile or delete the rows); done = each DONE with chunks > 0 and a recount of 0 off-stamp points. **U12 smoke** (the lab has no upstream-kind dataset, so the §6 per-dataset smoke never reaches `planSearch`): create a throwaway `?dataset_kind=upstream` dataset, ingest one document, confirm its `chunks_*` points carry `u7-lexical-2-fnv1a32`, and run one text retrieval that returns hits, not `unsupported`. **Live qdrant integration run** (`docker/go-lab-qdrant-it.sh`, `CONFORMANCE.md` §Execution gate; carried from U12). **RC-617 preflight** (before `--migrate`): a read-only check in `information_schema`, first for whether the `database_version` table exists (absent or empty = unversioned; the last probe found it absent, so a plain row SELECT would fail), then a SELECT of its row only if it exists, and the merged-model fork columns from `information_schema.COLUMNS` (start with `knowledgebase.structure_published`). A version row plus a missing column makes RC-617 B: stop before U13a. **RC-619 smoke** after the install, in a throwaway fork-profile dataset with at least one parsed document, so that its text collection exists: (a) re-parse one completed document with no active task, with `delete` true (`POST /api/v1/documents/ingest`, `run` 1). A re-parse without `delete` of a completed document is skipped yet still answers success (`document_ingest.go:195-203, 212-214`). It must succeed and start a new run; (b) toggle one document successfully to the opposite status (a same-status request returns before the publisher, `document_parse.go:1090-1099`). The API log must hold no WARN "document mutation: failed to resolve knowledge compile variants" with that `document_id`; (c) delete one document, which must succeed and leave no document row. Keep-file removal makes the same read through the same router and service as (c), so it is not a separate step (records review F8). These are the first runtime observations of the router plus service composition, and of the delete after the fork purge (U14-F pins cover the two halves separately). | Migration or smoke fails: restore the dump (§6.8). Reindex not done: no smoke, back to U12 | U3, U4, U10, U11, U12, U13a, U14 (decision B: not U7-U9) |
| U13a | Binary build and install | the merged branch after U14's verifier run | Offline build to `build-u2adm/bin-<topic>` (`reference_lab_go_binary_deploy`): the binary's help for each mode, `ld.lld` checked, `.new` plus rename, then the `compose.go-app` recreate inside U13 | A build or help check fails: no deploy, back to the unit that owns the code | U3, U4, U10, U11, U12, U14, U14-F (RC-619) (decision B: not U7-U9) |
| U14-F | RC-619 fix: fork-profile document delete and re-parse fail on the `kb_id` key that `VisitChunkGroups` adds | register RC-619; `review_u14r_sol_r1.md` finding 1 | Design first: the bounded `Search` accepts the scoped `kb_id` key equal to `KbIDs[0]`, or the router or caller drops it. Trace whether the knowledge-compile reader (`reader.go:249`) reaches fork-profile datasets. Then code on `wp17/merge-v110`, pins through the router for delete, re-parse and the reader, each with a killed mutant, and a sol diff review. **DONE 2026-12-10.** Code: wp17 `3f93dc0a1` and `fde54cfcd` (new tip); the bounded `Search` accepts and drops a scope `kb_id` (`searchFilter`). Reader: `reader.go:249` is not reached on qdrant (the engine-type gate), so it has no pin; that is the enumeration's verdict. Pins: six, four of them red first (router, delete, keep-file, re-parse; the two `Search` pins were written with the fix). Mutants M1-M6 (`u14f_design.md`) and M7 (the clear skipping the read; commit `fde54cfcd`) were killed. P1 pins the router with the bounded engine. P4/P5 inject the bounded engine directly on a dataset with no fork profile, so the fork purge does not run in them. The composition and the order after the purge are first observed in U13's RC-619 smoke. Checks: `./internal/engine/...` and `./internal/service/document/` green; `build --go` green; `--api`/`--ingestor` help OK; LLD 20.1.8. Reviews: sol r1 on the enumeration, the design and the diff (approved). Records: `inputs/u14/u14f_*.md`; register RC-619 is A FIXED; RC-620 (C) is new. For U14-V: re-baseline on `fde54cfcd`. | The router pin is green on the unfixed tree: the mechanism is wrong; re-read the call path before any code | U14-R |
| U15 | Merge-back of `wp17/merge-v110` into `spike/go-qdrant-rc1` | the verified branch | A fast-forward or merge after U13's smoke, which ends the code freeze. Branches parked by decision (`rc19/detector`, `lab/rc192-c-dompurify`) rebase after it if revived. **DONE 2026-12-10:** merge `fef4c4e5d` (no conflict, no shared file), 6b carry `7e750daf8` (sol r1 APPROVE), recreate on the main file 17:03Z, mounts clean, F7 and F22 PASS, smokes 30/30/30, log scan 0; wp17 worktree removed (record `inputs/u15/record.md`). | Conflict with a commit landed during the freeze: stop; the freeze was broken | U13 |
| U14 | Records and verification | every unit's commits | `go_lab_rebase_prompt.md` new L-section "v1.1.0 merge decisions" (§1). Amended L-sections: L6, L18, L23, L24, L29, L32, L33, L34, L36, L37, L38, L42, L48, L51, L58, L100, L101, L104; each lands in the commit that changes its code (units in §8 "U3 lead rulings"). Doc-only amendments in U14's own commit: L5, L13, L21, L28 (U0 "For U14"). The deferred-refusal rows (G1-c, R31 (a)-(d)) are written in U3; U14 checks them. `rebase-invariant-verifier` run. Ledger checkpoint. Register updates: RC-494 narrowed, RC-68 after U1, and the U6 rows of §8. **DONE 2026-12-10; final SHA for U13a: wp17 `ffdf1d59b`.** U14-T `71a56c403`, `c2aabebc2`; U14-C `b69712df5`, `3bc93af1a`; U14-D through `0e2a67c02` (records `inputs/u14/report_docs.md`, `review_u14d_sol_r1*.md`); U14-R in the main checkout (register RC-68, RC-494, RC-614, RC-617, RC-618, RC-619 and the seven U6 rows; `inputs/u14/u14r_facts.md`, `inputs/u14/rc68_connectors.md`, `review_u14r_sol_r1.md`). None of the seven U6 rows changed class. The U14-R review found **RC-619** (merge-introduced, A-candidate), whose fix unit U14-F gates U13a. U14-V (2026-12-10, record `inputs/u14/u14v_lead.md`) found no gap among the six engine-delete sites. Its diff check by section is `verify_diff_{a,b,c,d}_fde54cfcd.md`. The doc fixes it found are in `001eaf238`: L18 cite, L30 fork-step column, L41 `MigrateLegacy` steps, L108 R09 cite and Q-TT. The sol r1 fixes (`review_u14v_diff_sol_r1.md`, 2 Low) are in `ffdf1d59b`, docs-only. The cite check at `ffdf1d59b` matches the baseline row for row. Code is unchanged since `fde54cfcd`. | Verifier red: the named invariant goes back to its unit; no deploy | U3, U4, U10, U11; it covers U12 only if it landed (U12 waits for its reindex OK and is verified when it lands). U7-U9 come after U15 (decision B): each amends its own L-sections in its commit and re-runs the verifier. |

## 8. DONE criteria, unverified items, operator items

**DONE:**
- Every §2 pin is green, and each U0-mutated pin still fails under its mutant.
- U3's checks pass, including all tagged tiers.
- `rebase-invariant-verifier` reports no lost invariant.
- `dropped_lines.py` leaves no unexplained row.
- §6 has run on the lab, with smoke and log scan clean.

**Unverified (U1):**
- R4 EXPLAIN.
- The Go `818960c75` guard on the fork PATCH route.
- `res_G2a.md` Q4 and the `ListReadableDocumentIDs` fork skip.
- `res_G2b.md` Q3 and `AccessScope`.
- `res_G3.md:274` derive keys.
- `res_G4.md:191` detail fields.
- The lab DB marker and `session_snapshot` (§6.2).
- RC-68's register re-scope; the register line stays until a second read.

**The unsettled U6 register rows** (REPORT "Register rows"; binding from step 1). RC-122, RC-494 and RC-511 were read
for this plan (`inputs/wp17s2_register.md`). The other seven are post-merge checks in U14. Each answers "defect at
the merged tree: yes/no", with the missing piece named here:
- **RC-129:** the word-space loss against the tag's join rule.
- **RC-397:** the numeric type that reaches the dedupe of large integers.
- **RC-418:** the lab mechanism is not located yet; this needs a runtime probe.
- **RC-458:** the upstream Python store at the tag.
- **RC-499:** whether the Go writer logs a failed history delete and continues. This now matters, because D1 keeps
  the commit delete path.
- **RC-501:** the Go Infinity search error path.
- **RC-503:** the Python store at the tag.

**Binding on U1 and U0, from the advisor's close pass.** These block U0 or the deploy, not the plan.
- **Branch coordination.** Decide whether each unmerged lab branch (`git branch --no-merged`, for example
  `p-parsers/rc408`) lands before U0 or rebases after U3. No code lands on `spike/go-qdrant-rc1` between U0 and the
  merge-back. Add to §7 the merge-back of `wp17/merge-v110`, and the binary build and install (offline build to
  `build-u2adm/bin-<topic>`, `reference_lab_go_binary_deploy`) before U13.
- **Diff review.**
  - Every unit's diff gets a Neon review.
  - The merge commit's lock and transaction files (crud, user delete, `addFileFromKB`, `ensureKBFolder`,
    `ingestion_service`, `migration/lock.go`) get one astra pass.
  - Reviewers get only the hand-resolved delta: `git show --remerge-diff` (git ≥ 2.36) or the
    `dropped_lines.py`-style delta.
  - Each post-merge pin gets a mutant, as the pre-merge pins do.
- **D8 against lab data.**
  - Add a read-only count to §6.2: datasets, chats, search apps and connectors whose creator is not the tenant owner.
  - In U1, check which user an API token resolves to on the fork `/retrieval` route once `AccessibleE` is gone.
- **M3 sits in upstream's policy file at two sites**, superseded by RV-3 (§8 "RV review r1"):
  - the owner branch of `resolveResourceForUser`, for the dataset and document kinds only;
  - the dataset listing scope.

  U4's first step counts the upstream tests the two hunks break. If the cost is high, the fallback is a recorded L29
  deviation plus an operator item.
- **Sweep rows nobody read.** `dropped_lines.tsv` flags 13 clean files and 18 conflict files. Among them,
  `ingestion_task_service.go`, `skill_space.go` and `infinity/metadata.go` are unexplained. U1 maps each row to a
  C-row or writes down why it does not matter. Many will turn out to be upstream deleting an identical line elsewhere.
- **Heartbeat receiver.** U1 confirms that the tag's CE admin still serves the heartbeat route and its store. If it
  does not, the D7 heartbeat keep does nothing and must include the receiver.

**U1 answers (2026-12-07).** The reports are in `inputs/u1/`:
- the agents' reports: `u1_access.md`, `u1_ingest_web.md`, `u1_locks_misc.md`, `u1_sweep.md`;
- `u1_branches.md`;
- the lead's DB checks and verification notes, in `u1_lead_db_and_verification.md`.

**What the lead re-read at the code:**
- every answer that flips a ruling, on both sides: the fork side at HEAD and the deny rule at the tag;
- A-SCOPE and A-Q4's `GetDetail` check.

**Still agent claims:**
- A-Q4's search-app visibility (`searchAppResource` private);
- the M3 test sweep (superseded: U4's first step runs it at the tag with both hunks, RV-3);
- the C-HB build tags.

*Closed, no ruling changes:*
- **R4 EXPLAIN** (lab MySQL 8.4.5):
  - The locking read uses `idx_ingestion_task_dataset_status` (ref, covering, filesort), not the PK.
  - Log deletes use `idx_ingestion_task_log_task_id`.
  - The schema is identical at HEAD and the tag.
  - §5's open item is closed. Caveat: the table is small (229 tasks).
- **Document locking reads** (EXPLAIN):
  - Dataset delete's read uses `idx_document_kb_id`.
  - The paged `ApplyDatasetParserConfig` read uses a `PRIMARY` range scan, so it locks other datasets' rows
    (registered as **RC-563**, C, pre-existing, identical at the tag).
  - Every document locker scans in ascending id order, so C-Q3's "no cycle" holds.
- **§6.2:**
  - The marker is `v1.0.0.1` and the layout marker is `vision128-decision512`.
  - `user_canvas_version.session_snapshot` and `agent_checkpoint_workflow` are absent; the tag's step tolerates
    both. 0 rows are touched.
  - Dry-run check for §6.4: `runtime_state` must exist before `removeLegacyAgentSessionWorkflows` selects it.
- **D8 on lab data:**
  - 0 of 27 datasets and 0 of 29 chats have a creator other than the tenant owner. There are 0 search apps and 0
    connectors.
  - The only `user_tenant` rows are 4 valid self owner rows, and every dataset-owning tenant has one.
  - Both `api_token` rows have `user_id = tenant_id`.
  - All 116 documents have `created_by` = their dataset's creator.
  - Datasets: 25 `me`, 2 `team`.
- **`818960c75` guard:** the guard does not cover the fork PATCH route, because `handler/document.go:1751-1763`
  returns first.
  - By C29's own condition, the fork `ChunkMethodDialog` web guard is not extended.
  - The fork refusal is reset-scoped (`errForkPriorParse`).
- **Derive keys (`res_G3.md:274`):** the Qdrant write path stores every derived key. No guard is needed.
- **Fork detail (`res_G4.md:191`):** a live GET today returns `tenant_id` and no `user_id`. The tag's
  `datasetToMap` adds `user_id`, and all 27 lab rows have it filled.
- **`vlm` (`res_G4.md` open question 1):** the merged `HumanReadable` answers `vlm` for Image2Text and keeps the
  vision names. Additions to C35/C28 (U3):
  - The C35 comment names `vlm` and 1024 = scoring.
  - The lab web `'vision'` literals listed in `u1_ingest_web.md` move to `'vlm'`.
  - The Go emitters of `HumanReadable` now emit `vlm` where they emitted `vision`: `model_service.go:2010,2742`
    and `model_factory.go:511`. U3 checks their non-web consumers (API responses, sidecar, tests).
- **Heartbeat receiver:** the CE admin at the tag still serves `POST /api/v1/admin/reports` and its store
  (untagged files). D7 keeps only the sender.
- **`AccessScope`:** applied (wt `dao/document.go:393-394`, clean-merged).
- **G2a Q3 (an orphan, added to U1):** 21 writers were enumerated, and none locks task then document.
  - **Binding on U3:** the conflict hunk at wt `service/user_delete.go:1176-1269` keeps the HEAD side (documents,
    then `lockDeletedTasks`).
  - The tag's own body deletes tasks (`:584`) before documents (`:602`).
- **RC-68 second read:** absent at the Go sync **runner**.
  - A per-file error fails the run before `CompleteSync`, so the window does not advance
    (`v1.1.0:internal/syncer/sync_runner.go:178-184,254-271`).
  - `res_G2b.md`'s "window advances" sentence is wrong.
  - The ~50 connector implementations are unread: a connector that swallows a fetch error would still advance the
    window. U14 reads the connectors RC-68 names, then re-triages the register line.
  - The failure path is upstream's design, not a new defect: per-class retries (`HandleTransientFailure`), then
    `FailTask` without advancing the waterline, then a checkpoint resume (`ResumeFailedSyncTask`).
- **Branches:** no lab branch lands before U0.
  - Active lab branches are already merged.
  - `rc19/detector` and `lab/rc192-c-dompurify` stay parked by recorded decisions.
  - Code on `spike/go-qdrant-rc1` is frozen until the merge-back (U15).
- **Sweep:** 35 of 35 rows mapped (join checked in code), 0 uncovered drops.
  - Six rows were script artifacts: `cmp`-identical files, caused by a `splitlines` mismatch. The fix goes into
    U3's rerun.
  - U3 items:
    - the stale comment at wt `infinity/metadata.go:217-219`;
    - the 5-argument `markWikiDirty` at wt `chunk.go:1720,1734`;
    - the deleted stale-search test's property.
  - The C16 audit loss is a no-op: `common.Audit` is the empty CE stub (HEAD `common/stub.go:54`).
  - Chat channels do not start without a chatter container (G1-c, deferred-refusal note in U14).
- **`chat_session.go` delete_all (traced):**
  - The merged body is the tag's. In CE, `chatSessionOwnerFilter` lists every session of the chat
    (`service/stub.go:426`).
  - Each session is then authorized for delete (`authorizeChatSessionOwner`, wt `chat_session.go:353`) before
    removal, so nothing is deleted without authorization.
  - The only change: the sessions the caller may not delete appear in the error list ("Partially deleted"), where
    HEAD skipped them silently. This is D8 adopt; no flip.
- The removed `TestUploadDocumentsHandler_DeniesNonNormalTeamRole` agrees with D8's "admins count as members".

*Flips: each row alone goes back to review, in this order (RV-2 first: RV-1's check needs its identity).* Each row
carries a proposed ruling and a flip condition in §1's shape.

| # | Finding (lead-verified) | Proposed ruling | Flips if |
|---|---|---|---|
| RV-2 | D8/U4 has two identities. The fork route turns an API token into the user whose id is the token's `tenant_id` (HEAD `forkquery/route/auth.go:70-86`). Upstream uses `api_token.user_id` (`v1.1.0:internal/service/user.go:818-835`). The fork handler passes only `req.UserID` (`route/handler.go:48`), so the context carries no permission identity. | **U4 attaches `permission.WithIdentity(ctx, userID, tenantID)` on the fork route, with the user from the fork's own `Authenticate`.** The fork-faithful "tenant owner" user is kept and recorded as an L29 deviation. A pin: an API token created by a member resolves to the tenant owner on the fork route and to the creator on the upstream route. Lab data: both tokens have `user_id = tenant_id`, so nothing changes today. | Review holds that the fork route must match upstream's identity (the token creator). Then U4 switches `Authenticate`'s token branch to `api_token.user_id`. |
| RV-1 | Fork `/retrieval` has no per-document read check. The route checks only that the document belongs to the dataset (HEAD `route.go:484-498`). The tag gives a document its creator as owner and the dataset's visibility (`v1.1.0:internal/permission/database_source.go:1028-1045`). In a private dataset, every caller other than the document's creator is denied (`policy.go:537-543`), including the dataset owner. New with the merge. The dify KG `canReadWholeDataset` gap is the same cell. | **The fork route intersects caller-supplied `document_ids`**, and the documents of the requested datasets when the list is empty, with the tag's readable set (`service.ListReadableDocumentIDs`) under RV-2's identity, before the shell call. Chunks of unreadable documents are then never requested. KG retrieval on the fork route follows `canReadWholeDataset`. Pins: a private dataset with a document created by another user is denied for that document, and a team member keeps read access. Lab data: all 116 documents were created by their dataset's creator, so no visible result changes today. | Review judges that the fork's contract (Python `retrieval`, no per-document ACL) must stay. Then the divergence becomes a recorded L29 deviation plus an operator item, instead of code. |
| RV-3 | M3 spans two sites. Besides `resolveResourceForUser`, the CE listing compiles owner-or-member into SQL (`v1.1.0:internal/permission/policy.go:201-209`; used by `crud.go:818-819,910-911`). A creator who left the tenant still lists the dataset. R5's M2 does not exist in this build (`isTenantRoleID` `!ee` stub, `v1.1.0:internal/permission/stub.go:23`). L29's declined port was M4 (tenant status), not M3 (`go_lab_rebase_prompt.md:1972-1975`). | **M3 keeps a lab check at both sites:** the owner path in `resolveResourceForUser`, and the `owner` clause of the listing scope, which gains `AND EXISTS(valid membership of the owner in knowledgebase.tenant_id)`. The test-cost count is redone, because the "one hunk" premise and the static count are obsolete. **U4's first step runs the upstream permission, dataset and document test packages at the tag with both hunks applied** (throwaway worktree, `build.sh --test`). Its failure state is the plan's existing fallback: a recorded L29 deviation plus an operator item. Lab data: every owning tenant has its self owner row, so no lab owner is locked out. | The run breaks more upstream tests than a fixture-local fix can carry (the fallback above). |
| RV-4 | The lab's chunk-method set (HEAD `document_dataset_update.go:803,1062`) rejects the tag's `general`/`outline`/`summary`/`enriched` (`v1.1.0` test `:294-295`). The set is reached only by `validateDatasetDocumentUpdate`, which is the upstream-profile route: fork datasets return earlier at `handler/document.go:1763` and validate in the fork's worker. L34's rc3 note kept the fork set because rc3's templates lacked `knowledge_graph`/`tag`. The tag's registry (`v1.1.0:internal/ingestion/pipeline/builtin_registry.go:22-36`) also lacks `naive`, `knowledge_graph` and `tag`. | **Take the tag's `registry.IsValid` check on this route**, and delete `validDocumentChunkMethods`. The tag's test passes unmodified. A lab pin on the fork PATCH route shows that it still rejects a value outside the fork set; that rejection is its worker's, unchanged. L34's chunk_method line is amended to "follows upstream's registry on upstream-profile datasets". | U3 finds an upstream-profile path in the lab that needs `naive`, `knowledge_graph` or `tag` through this route. |

**RV review r1 (Neon, 2026-12-08; `review_rv_neon_r1.md`).** The lead verified every load-bearing claim at the cited
lines. The rows above are kept as reviewed; these outcomes supersede their "Proposed ruling" cells.
- **RV-2: FLIP.** Every `api_token` writer in CE writes `user_id = tenant_id`:
  - `CreateAPIKey`, because the CE tenant stubs give no tenant context (`v1.1.0:service/stub.go:325-331`,
    `tenant_context.go:26-45`);
  - the admin generator, which uses the owner tenant;
  - `migrateAPITokenUserID`.

  So the two identities never diverge on a CE-written row, and the proposed member-token pin could not be built
  through any product path. On a divergent row (seeded, or carried over from EE), the fork-faithful identity
  **escalates**:
  - `retrievalByKind` runs `fork.Upstream` under `api_token.user_id`;
  - an inaccessible dataset makes `Upstream` return false (HEAD `route/handler.go:126-130`);
  - the request then falls through to the fork route, which authenticates the same token as the tenant owner.

  Ruling: U4 switches the fork token branch (`auth.go:70-86`, `store.APITokenTenant`) to `api_token.user_id`, rejecting
  NULL or empty as upstream's `resolveAPITokenIdentity` does. No L29 identity deviation. Pin: a seeded row
  `{tenant_id: owner, user_id: member}` resolves to the member on both routes, and the owner's private dataset is
  denied on both.
- **Cross-row (verified):** `Upstream` calls `Store.Accessible(ctx, id, userID)` on a ctx without
  `permission.WithIdentity`. After U4 moves `Accessible` onto the checker, `CheckResource` reads only the ctx identity
  (`v1.1.0:permission/policy.go:68-73`). It would answer `ErrUnauthenticated` for every request and send all
  upstream-profile traffic to the fork route. U4 attaches the identity in `Upstream` and in `Shell.serve` (RV-1 (c)). (U4 enum r2, F9: the dataset helper binds its own user argument instead, so `Upstream` gets no attach; the pin below stays.) Pin: an
  upstream-profile `POST /api/v1/retrieval` through `retrievalByKind` on the real checker is served by upstream.
- **RV-1: ACCEPT WITH CHANGES.** Turning an empty `document_ids` into an explicit list breaks three fork invariants:
  - a zero-hit search turns into an unranked scroll (`vision_sidecar/vendor/rag/nlp/search.py:1809-1812`);
  - the worker caps the list at `MAX_DOCUMENTS` 10000 (`canonical_query.py:33,251-252`);
  - an empty list is rejected (`forkquery/registry.go:217-219`; worker `:252`).

  The KG clause is wrong: the fork route refuses `use_kg` (`route.go:773-775`), so it is deleted. Ruling, under RV-2's
  identity:
  - (a) An empty `document_ids`: `ListReadableDocumentIDs(ctx, kbIDs, nil)` (nil means "all readable"; `[]string{}`
    means none, `query_scope.go:73-75`).
    - Checked in this order (r2 F2):
      1. If the result is empty (an empty dataset included), the answer is the route's empty 200 (`route.go:474`
         shape), and no delegation is sent.
      2. Else, if the caller can read **every** document of the datasets, status-blind, `Documents` stays nil
         (r2 F1/F3). "Every document" means both of these hold:
         - the readable set equals the count of the valid documents;
         - `CheckResource(Document, Read)` passes for each non-valid document. It is status-blind: `documentResource`
           takes `Active` from the dataset (`v1.1.0:permission/database_source.go:1028-1045`).

         The tag's whole-dataset test also counts all documents (`v1.1.0:handler/dify_retrieval_handler.go:342-347`
         with `:104-114`). A caller who may read everything therefore keeps today's nil path even when a document is
         disabled.

         Remaining risk, recorded in L29 and pre-existing fork behaviour: the worker's visual-neighbour expansion
         fetches neighbours by id without `available_int` (lead-read, `search.py:822-841`). So a disabled document's
         neighbour chunks can reach a caller **who may read that document**, as in production today. The tag never
         shows them.
      3. Else the readable set goes as an explicit list. Its zero-hit scroll and the 10000 cap are recorded L29 edges,
         each with a pin. The trigger is a caller who cannot read some document of the dataset, disabled ones
         included.
    - Placement: the empty-200 return runs just before `s.retrieve` (HEAD `route.go:678`), after every
      validation and named refusal at `:504-677`, so malformed or refused requests keep their answers. (U4 enum r2, F5/F6: the scope is computed there, but the empty 200 is answered inside `retrieve`, after its pre-worker refusals (`:710-719`) and before `Register`. A `toc_enhance` or `use_kg` request is refused first, as it is after the worker today.)
  - (b) A caller-supplied id that is unreadable is refused through the existing document error path
    (`route.go:494-496`).

  Pins: a foreign-created document in a private dataset (refused explicitly, excluded when implicit); an empty
  readable set (200, no delegation); full readability keeps `Documents == nil`; a team member keeps read access.
  - (c) **Where the check runs: inside `Shell.serve`** (HEAD `route.go:395`), the one function every entrant reaches.
    It attaches `permission.WithIdentity(ctx, userID, <ctx tenant>)` there, from the `userID` argument, before the
    checker call. The entrants (lead-enumerated, HEAD and wt) all pass the real caller as `userID`:

    | Entrant | Path | `userID` source |
    |---|---|---|
    | `/retrieval` (HTTP) | `handler.go:66` `Shell.Serve` | the fork's `Authenticate` (RV-2: `api_token.user_id`) |
    | Dataset search | `retrieval/adapter.go:145` `Shell.Retrieve`, from `search.go` fork branch | ctx user |
    | Chunk retrieval test | adapter, from `chunk.go:643` | `permission.UserIDFromContext` |
    | Agent retrieval tool | adapter, from `retrieval_nlp.go:437` | ctx or runtime user; the tool attaches `WithIdentity` at `:228` |
    | Dify | adapter, from `dify_retrieval_handler.go:470` | `permission.UserIDFromContext` |
    | Fork eval jobs | `forkeval/jobs/runner.go:549,666` `RetrieveLegs` | the run's user (`k.user`), background ctx |

    The fork branch of `search.go` returns before the tag's `ListReadableDocumentIDs` (U1 A-SKIP), so this check is
    the only one on that path; no double filtering.
  - (d) **Disabled documents** (r2 F1). `ListReadableDocumentIDs` keeps only `status = valid` documents; the fork's
    ownership check (`route/store.go:153-157`) has no status filter, and the worker does not check status either.
    Ruling for an explicit id:
    - an owned valid id the caller cannot read is refused, as in (b);
    - an owned non-valid id goes through `CheckResource(Document, Read)`, which does not filter status. If the caller
      cannot read it, it is refused. If they can, it is **dropped** from the list, as the tag's routes drop it
      through the intersection.
    - If no id remains, the answer is the (a)1 empty 200.

    No non-valid document ever reaches the worker. Lab data: 116 of 116 documents are valid, so nothing changes
    today. Pins:
    - a foreign-created disabled id in a private dataset is refused;
    - a readable disabled id is dropped;
    - a dataset with one disabled document takes the explicit-list path.
  - (e) **Implementation notes** (r2 F4):
    - The readable-set and document-count queries go through `route.Store`: `DBStore` calls
      `permission.ListReadableDocumentIDs(ctx, s.DB, …)`, never the `service.` wrapper (global `dao.DB`), so the
      route's SQLite tests keep their DB.
    - `DBStore.JoinedTenant(ctx, userID, tenantID)` is called with `kb.TenantID` as `userID` (HEAD `models.go:216-217`).
      When it moves onto the checker, it binds its own `userID` argument into `WithIdentity`. It must not inherit the
      caller identity that `Shell.serve` attaches.
- **RV-1 r2 (Neon, final round; `review_rv1_neon_r2.md`):** 533 s, 0 denials (12 tool errors, all reads of files that
  do not exist), tree unchanged.
  - ACCEPT WITH CHANGES. Entrant table confirmed exhaustive at HEAD and in wt (MCP retrieval and the search bot are
    covered by the adapter rows).
  - F1-F4 all lead-verified and applied above. Lead reads:
    - `route.go:504-678`, the placement;
    - `search.py:786-848`, the neighbour expansion;
    - `models.go:216-217`, `store.go:240-242`;
    - the dify count.

    Not lead-read, Neon's claim: the `BatchUpdateDocumentStatus` `ChunkNum == 0` skip and `retrieval_by_children`.
    F1's (a) fix was refined: the status-blind readability test replaces the bare all-documents count, so that
    disabling a document does not push full readers onto the explicit-list path. The findings:
    - F1: the disabled-document leak through (a) and (d);
    - F2: branch order and placement;
    - F3: my citation of the dify count's status filter was wrong (it has none);
    - F4: the `JoinedTenant` identity and the `dao.DB` wrapper.
  - Cap reached: RV-1 is closed.
- **RV-3: ACCEPT WITH CHANGES.** The two sites are complete **if the `resolveResourceForUser` check is limited to the
  dataset and document kinds**. That function serves every kind, and the CE model scope (`policy.go:240-256`) also has
  an owner arm with no membership check. Both sites use the `TenantMember` predicate, because `ListDatasets`
  re-resolves every SQL row (`crud.go:851-865`). Other kinds follow upstream: an L29 line. Stub citation corrected:
  `isTenantRoleID` is at `v1.1.0:permission/stub.go:37-39`.
- **RV-4: ACCEPT WITH CHANGES** (§1 L34). The finding's "registry lacks `naive`" was wrong: the alias accepts it. The
  flip condition narrows to `knowledge_graph`/`tag`.
- **Lead reads after r1:** `crud.go:851-865` (ListDatasets re-resolves every SQL row, so both M3 sites need one
  predicate), `canonicalDatasetParserID`'s `knowledge_graph` case (`v1.1.0:service/dataset/helpers.go:68-72`) and the
  tag search's empty 200 (`search.go:271-273`) are re-read; they hold. The other tag empty-200 sites are Neon's claim.
- **Neon run quality:**
  - 631 s, 0 denials (4 tool errors, all reads of files that do not exist), tree unchanged;
  - 5/5 blocks valid, 1 citation off by lines;
  - unique beyond the lead's parallel checks: the RV-2 fall-through escalation, the three RV-1 boundary breaks, the
    wrong KG clause, the `Upstream` ctx identity, and the model-scope owner arm;
  - shared with the lead: the CE writer proof, the `naive` alias, the kind gating;
  - one false claim, found in r2: RV-1's "`documentResource` marks `status != '1'` inactive (`:1032`)". `Active`
    comes from the dataset (`database_source.go:1044`).

*Recorded deviation, not a flip* (A-Q4):
- The fork route resolves `rerank_id` in the first dataset's tenant (`route.go:623`).
- The tag resolves a search app's reranker in the app's tenant. The two differ only when an owner's search app and its
  first dataset sit in different tenants. It goes into L29.

*Known, no new register entry:*
- `ApplyDatasetParserConfig` locks knowledgebase → document (HEAD `document_apply_parser_config.go:53,98`), while
  dataset delete locks document → knowledgebase. The lead verified this at HEAD.
- It is already recorded as an accepted inverse in the RC-158/171/172 entry (register line 4333). Its lock
  footprint is RC-563.

**U0 done (2026-12-08; `4cb5c984b` + `72032afa8` on `wp17/merge-v110`).** Records: `inputs/u0/` (brief, report with the cell ×
mutant tables, stale-name mapping) and `review_u0_diff_neon_r1.md`.
- **Branch base:** `wp17/merge-v110` stays at the code base `5df5bd9ce` plus U0's commit. The later spike commits are
  docs only and do not touch `go_lab_rebase_prompt.md`. Until U15, edits to that file go on `wp17/merge-v110` only.
- **Pins:** seven lab-only test files, each absent at the tag:
  - P-M1: outsider, same-tenant member, owner control.
  - P-M5: `UpdateDataset` plus the fork twin. The first `knowledgebase` statement is the FOR UPDATE read, with no
    lock options.
  - P-M2b: DAO and service. Integration tier: an X-lock wait in `data_lock_waits`, and the lock plus both creates on
    one transaction.
  - P-L6b: update, key delete and last-key delete × lease lost or absent; held controls.
  - P-M6c: integration tier, behavioural. `InitDB` waits on the lock and migrates while it holds the lock.
  - M6 purge: added under failure state (b). With `forkGuard.Purge()` removed, the whole package stayed green.
- **Mutation and runs:**
  - 32 mutants, each red on the final pin set. The lead independently re-ran the P-M2b service mutant and the
    P-M6c unlocked-migrate mutant: both red.
  - The lead re-ran all pins green, the MySQL pins 3/3.
  - Existing-pin row (L6, L24, L48, L83, M6, `ErrFileLinked`): all green on HEAD, and each guard mutant red.
  - No named pin was red on HEAD (failure state a did not occur). The integration tier was available (c did not
    occur).
- **M6 sibling guards** (advisor close check): the vision drop (before and after the commit), the VG wipe (before and
  after), fork-mode-off, and the two cmd flag guards each got one mutant. All 7 went red with no new pin. Records:
  "Round 3" in `inputs/u0/u0_report.md`. Gap: the flag registration and mode mapping in `ragflow_server.go` have no
  mutant of their own.
- **Neon diff r1:** SHIP WITH CHANGES, 9 items, all lead-verified or mutant-confirmed. The 12 surviving mutants it
  named were fixed in the implementer's round 2. Its doc items were applied by the lead.
- **Neon diff r2** (`review_u0_diff_neon_r2.md`, narrow, on the fix-round mechanisms): SHIP. All six code findings
  are resolved (P-M5 partly). The review cap is reached; the remaining Low items are recorded gaps, not fixed:
  - the cleanup paths of P-M6c and P-M2b on an early setup `t.Fatal`;
  - M6 purge: a `Release()` moved to right after `Purge()` survives;
  - P-M5: only the first `knowledgebase` update is inspected;
  - P-M6c: `DB` passed instead of `conn` survives (the lock-loss watcher is pinned elsewhere).
- **Compile:** all tags (`integration,manual,e2e`) compile on `handler`, `service/dataset`, `service/document` and
  `dao`.
- **L13** (`72032afa8`): the vendored tokenizer language is already per context (the F-Q-15 fix). The paragraph's
  adapter sentences are stale; U14 rewrites it and decides whether the adapter stays.
- **Doc corrections** (`go_lab_rebase_prompt.md`):
  - Stale pin names mapped for L5, L8, L13, L18, L19, L21, L25, L28, L33 and L41. L38 and L53 already carried
    their notes; the input's L53 candidate was wrong, and the right one is
    `TestLinkDatasetFileWritesNothingWhenAStepFails`.
  - Invariant text that the code contradicts, corrected: L13 (query language), L18 (`audio`), L28 (TOC provenance,
    toggle, F-T-1), L33 (a failed write refuses; the file is written before the commit). The L33 refusal comes from
    `ce73d16d7` (inv-179a).
- **For U3:** these integration-tagged pins stop compiling at the merge, and only the MySQL tier shows it.
  - Both `addFileFromKB` gain `ownerUserID`: P-M2b and the existing `TestAddFileFromKBRequiresTheDatasetFolder`.
  - `InitDB()` loses its arguments, and `migrateLockName`/`withMigrateLock` are gone: P-M6c is re-targeted (§2).
- **For U14:**
  - Rewrite L5's body: fork outlines go through the run's own replay (M9), not upstream's merge.
  - Rewrite L13's adapter paragraph (`72032afa8` note).
  - Re-check whether F-T-2 still shows, given the TOC stamp refusal.
  - Coverage gaps, test-only and not a production defect:
    - L21: the fold order is not caught, because both ranges write the same outline.
    - L28: no pin covers the region stamps of a refused body.

**U2 done (2026-12-08; uncommitted merge in `ragflow_go-wp17`).** Records: `inputs/u2/` (override table, work list,
brief, the nine layer reports, `report_u2_done.md`).
- **The re-merge reproduced the trial exactly:** 117 paths and 262 hunks, with `hunks.tsv` identical. U0's files added
  no conflict.
- **Every marker is resolved, layer by layer** (1, 2, 3, 4a, 4b, 5a, 5b, 6 + repo level, 7), by one implementer. The
  lead re-ran each layer check.
- **DONE check** (`report_u2_done.md`): 0 unmerged paths, 0 marker lines, `--cached --check` clean, 117/117 rows.
- **Override corrected:** the D6 config test takes the res imports. The masking D6 keeps is the lab's `redactSettings`,
  which is already pinned.
- **New lead rulings:** `ServerTypeStandalone` joins `checkForkMode` (U3). The `document_dataset_update_test.go` rows
  go to the tag's when L34 lands (U3).
- **Recorded behaviour changes, for U14:**
  - Enrichment readiness now refuses every mode, through `NeedsMigration`.
  - A fork chunk PATCH carrying only `available` is refused (DC).
  - `BatchUpdateDocumentMetadatas` counts lease and read failures as `failed` (the tag's semantics).
  - The sync insert writes its version after the hash commit (the tag's order).
  - `RenameDocumentForRestore` may return `errRenameIndexed`.
  - The two migrate lock names do not exclude each other at cut-over; the deploy stops the app first.
  - A storage outage during a user delete no longer keeps the user row. The cause is DX-u, which runs post-commit
    cleanup; the cleanup warns. C10's h5 probe drop is L104-consistent (U3 `inputs/u3/lead_log.md`).
  - U3 layer 2: `InitDatasetDocs` fails with `ErrParentFolderGone` for a mapped document whose dataset folder is gone.
    The cause is the DK lock in the mapped branch.
  - U3 layer 3: the user-delete release logs name the bucket and key, not the File or folder name (F2). This is
    RC-153's pair release.
  - U3 layer 3: the user-delete pre-stage reads fork profiles through the caller's handle (F1). The `EnginePurger`
    still writes on `dao.DB` (EE outer-tx residual). A nil engine has two branches (U14-R, W12/C4, as L23 states; wp17
    `0e2a67c02` `internal/service/user_delete.go`):
    - the pre-stage skips the qdrant memory refusal and the per-dataset drops (`:214`, `:233`);
    - `guardForkDocuments` refuses a nil engine or a nil store when fork targets exist (`:651-652`).
- **Risk:** the edits outside the hunks live only in the index. U3 must never abort, reset or checkout.

**U3 environment (2026-12-08, lead).** The merged tree does not build with `build-u2adm` or the plain builder image:
- **Go:** the merged `go.mod` says `go 1.27.4`; the builder image ships 1.27.1 and runs with `GOTOOLCHAIN=local`.
  The `golang.org/toolchain@v0.0.1-go1.27.4.linux-amd64` module was downloaded into the shared `build/go-mod` cache
  (host `go`, sumdb-verified). The runner puts its `bin` first on `PATH` with `GOTOOLCHAIN=local`. A cached toolchain
  under `GOTOOLCHAIN=go1.27.4` does not work offline: Go re-verifies it against sum.golang.org. lld stays 20.1.8.
- **Modules:** `go mod download all` plus `go list -deps -test` (no tags, and `cgo,static,integration,manual,e2e,linux`)
  ran on the host against a `git archive` of `refs/wp17/u2-snapshot` in the scratchpad, never against the worktree.
  Offline in the builder: `go list -m all` and the all-tags `go list -deps -test ./...` both return rc 0.
- **Native root `build-wp17`** (own `native`, `cpp`, `bin`, `script-cache`, `tmp`, `deps`; `go-mod`, `go-cache` and
  `wordnet` symlinked to `build/`, as in `build-u2adm`). The merged `build.sh` reads version-keyed dirs
  (`<lib>/v<version>`) and deletes nothing on a mismatch.
  - office_oxide v0.1.17: `…/office_oxide/releases/download/v0.1.17/native-linux-x86_64.tar.gz`, sha256
    `ab5da674565a61fc0d97405feab692897518fcd00569f6a2bf609adf79d30eab`.
  - pdf_oxide v0.3.78: `…/pdf_oxide/releases/download/v0.3.78/pdf_oxide-go-ffi-linux-amd64.tar.gz`, sha256
    `7c5e8ffc5c2e38ba16d51e5c626ad8bea21e0e920f7f662b31bb9cd1a7a47a73`.
  - pdfium 7809 and ORT 1.29.0 are unchanged; they were copied from `build-u2adm`. The BPE table was copied too.
- **Runner:** `inputs/u3/wp17run.sh build <build.sh args>` or `test <go-lab-test.sh args>`. Every run is under
  `flock build-wp17/.unit.lock`. `--cpp` was built once in `build-wp17/cpp`. The first `--go` run reached the compiler.
- **U13a** builds the deploy binary with the same runner and root.

**U3 lead rulings (2026-12-09).** These rule on the open list in `inputs/u3/u14_lsection_items.md` §5 and the
`inputs/u3/u3_end_gate_status.md` rows. They were checked against code at `a8806fc13` (worktree `ragflow_go-wp17`), and the
advisor checked them. They are binding on the U3-end plan. The `rb:` lines refer to the `a8806fc13` blob of
`go_lab_rebase_prompt.md`.
- **Decision B (08w) in §7.** U7-U9 now depend on U15 and the first measurement against `vision_rag_goal.md`. U13,
  U13a and U14 no longer depend on U7-U9. U7-U9 land on `spike/go-qdrant-rc1` after the freeze ends. Each one amends
  its own L-sections in its own commit, re-runs the verifier and deploys on its own. Nothing is dropped (D7).
  - Order after U3: U4, U10, U11, U12 (when its reindex is approved), U14, U13a, U13, U15, then the measurement, then
    U7-U9.
  - U14's verifier still runs before the deploy (the §7 preamble). 08w's order string lists U13 before U14, but that
    was a list, not a sequence.
- **R31 (a)-(d), the deferred-refusal rows: U3.** The refusal code is in the merge: G1-c is at
  `cmd/ragflow_server.go:529-531`, and C23 (`dao.ErrForkChat`) is at `service/chat_fork.go:69,114`. The same-commit
  rule (§7 preamble) puts the rows in the merge commit's new L-section. U14 checks them.
- **C11:**
  - **R18 (`internal/migration/README.md:35`): U3.** The README describes the lab hook, which lands in the merge, and
    a stale doc is removed with the code.
  - **R32 (the known-red record text): U3.** `web_known_red_tag_v110.txt` is the input of U3's jest gate, and the
    red set comes from the merge.
- **L42: split, like L29.**
  - **U3 part:** the merge changed `nlp/retrieval.go`, a 433-line diff in which the nlp backstop and the
    readable-document filter are combined (`res_G3.md:213-219`), and `dify_retrieval_handler.go`. In the dify
    handler, `top_k` is still checked at `:267-277`, before the fork switch at `:289`.
  - **U4 part:** the Identity bullet (the route's `AccessibleE` as the second check).
  - This rules the unit only. Whether the other three owners still hold the classify-before-model invariant is not
    shown here; the U3 text must check that at the code.
- **L101: U3,** through DM (§1, RC-356). Both of L101's rules are present at `a8806fc13:internal/service/chat_session.go`:
  the store rule at `:1428`, and the reset at `:1453`. `decorateStreamFinal` is byte-identical to HEAD's. The merge
  added two things next to the store rule: upstream's presentation copy (`setAssistantDisplay`, `:1438-1440`) and a
  different turn-compaction path. The L101 text must name both.
  - This rules the unit only, not the text.
- **The chunk_method vocabulary (§1 "L34", R23/R24) maps to rebase L34 and L38.** The enumeration's "unrelated" is
  wrong.
  - **L34 (rb:2547):** rb:2574-2581 describes UpdateDocumentReq's `chunk_method` validator ("`audio` valid").
  - **L38:** rb:2891 says that "rc3's builtin-registry check is not taken; L34's fork value set stays". That is false
    at `a8806fc13`: `validDocumentChunkMethods` is deleted, and the tag's `unknown builtin parser_id` check sits at
    `document_dataset_update.go:656`.
  - Both amendments are U3. L34 joins the U14 list.
- **The 16-list (PLAN:345):**
  - add L34 and L58, both U3. L58's code is in the merge: `cmd/enrichment_verdicts.go` was removed, and rb:3821
    still cites it.
  - L5, L13, L21 and L28 stay U14, doc-only (U0 "For U14"). If the L5 M9 rewrite turns out to describe merged code,
    it moves to U3.
- **Gate rows 6a (`f1-c` agent-tool smoke) and 6b (the real admin listing api and ingestor): U13.**
  - The source says "through the deployed API binary". A merged binary cannot serve the lab DB before §6's
    `--migrate`, because every mode refuses through `NeedsMigration` (U2 record). The running lab API is the
    pre-merge binary (08w).
  - Both checks become named items of U13's DONE and §6 step 6-7, together with R43's runtime proof of the Save path.
- **Gate row 11 (the `BatchUpdateDocumentStatus` partial-failure pin): record the removal, no lab pin.**
  - **Who wrote it:** upstream, `e4ab718ca` (#21377, in the tag's ancestry). The tag dropped it with D8's
    `60d466f44`.
  - **The behaviour is still in the code:** `document_dataset_update.go` returns
    `CodeServerError, "partial failure: %v"` when `hasError`.
  - It is upstream's code with upstream's test removed. It goes into the new L-section as a recorded pin removal.
- **Gate re-runs.**
  - Rows 1 (build), 2b (the full unit tier), 3a (tagged-tier compile, `-run '^$' ./...` for integration-go, manual
    and e2e) and 3b (the MySQL tier, repository-wide) run on the **tree that holds the last code or test change of
    U3**, not on `a8806fc13`. Later doc-only changes carry by `git diff --quiet <run tree> <final> -- ':!docs'
    ':!*.md'`, as row 15 does.
  - Row 2a is subsumed by 2b. The package-scoped layer runs were diagnostics while the layers were being resolved.
  - Row 15 re-runs inside 2b.
  - Rows 4a and 4d (oxfmt and lint) run repository-wide on the final web tree.
  - Pass criteria:
    - **2b:** no FAIL.
    - **3a and 3b:** the red set is only the gitignored `deepdoc/native` fixture (08e:113). In 3b, the pins that need
      CREATE DATABASE skip; they are listed as skips, not as passes.
    - **4a:** the unformatted set is a subset of the d2e4d21b2 baseline (`instance-name-section.tsx`).
    - **4d:** rc 0.
- **DY, DR and DV: U3, confirmed at the code.**
  - DY: `service/dataset/crud.go:581-590`. A fork-profile dataset gets no stop phase.
  - DR: `ingestion/service/doc_state.go:131-140`. A fork profile keeps the chunks.
  - DV: `entity/types.go:162`, and `models/model_type_infer.go:400` (`image2text` → `vlm`).

**D6 re-review (2026-12-09, lead; enum review round 2 of 2: sol r2 approve with changes (Codex REVISE, reviewing agent downgraded); r3 dispositions in amendment §9).** Detail: `inputs/u10/d6_rereview_amendment.md`.
- **Trigger.** The U10 enumeration hit the fail state. Sol r1 F1: C1, the lab Qdrant client's reply text, can carry
  Qdrant-container paths to S1, S3 and S4.
- **Ruling.** D6 adopt stands. C1 is closed at source in the lab-only package `engine/qdrant` (`send` plus
  `chunkstore_update.go:263`). Reply-decoded values that the lab wrote or mapped stay; they are identifiers. No
  upstream line changes.
- **The shape is complete for `send`.** Every return is listed in amendment §3. The transport error leaves the body
  whole, because a refused redirect carries the server's `Location` (go1.27.4 `net/http/client.go:736-738`). That
  also settles host:port.
- **Other routes.** The only other Qdrant-text route to a body is X4 (the worker `repr`, RC-612), which is
  pre-existing.
- **C2.** MySQL server text can name paths. Its producer is the driver, which reaches bodies through every upstream
  DAO wrap, so lab-only redaction closes nothing. It goes to the operator items.

**Operator items (none blocks the merge commit):**
- D5: report the CE gap upstream.
- D7: an optional exclusion of pipeline preview.
- U12: the reindex. **Approved by the operator on 2026-12-09.**
- §6.5: the lab `--migrate` apply.
- D6/C2 (U10 re-review): D6 adopts upstream sinks that print MySQL server text, which can name server file paths. Raise it upstream, or redact at a shared layer later? This does not block U10 or the deploy.

## 9. r1 → r2 changes

| Finding | Change |
|---|---|
| Neon F1, astra A3a | DX-u: drops before the transaction while profile rows exist; lab pins named |
| Neon F2, astra A8 | G1-b: keep the lab's waiting lock and watcher in `internal/migration/lock.go`; watched ctx to every step |
| Neon F3 | D3b covers Go too; D7 evidence corrected (heartbeat, no syncer container); restoration units U7-U9; C46 |
| Neon F4 | D8: `AccessibleE` unit U4 (C48); M3 keeps a lab check; A1 narrowing recorded |
| Neon F5 | Capability rule: lab code at call sites, upstream stubs untouched; D1 file list, recorder and L51 order |
| Neon F6 | G1-a: readiness checks, not markers only; `migrateModelTypeLayout` first |
| Neon F7 | D2: Cell C gap fixed in code; lab DB lineage corrected (§0) |
| Neon F8 | DB: revert `query_builder.go`/`_test.go` (C45); U12 lists both |
| Neon F9 | G1-c: refusal inside `PrepareChatChannelCompletion`; DC: `Precheck*` + `currentImageID` key rule |
| Neon F10 | §4 C34-C47 added; C16 and C17 locations corrected |
| Neon F11 | DS (no second lock); G4 `Parserconfig` consistent; open items moved to U1 |
| Neon F12 | §2 rebuilt: P-M1 JSON contract, P-M5 both sites, P-M2b required, P-L6b, P-M6c, stale names, post-merge pins per ruling |
| Neon F13 | U2/U3 rebuilt: all markers bottom-up, then build and test; U5/U6 folded in |
| Neon F14 | Every C row has a unit |
| Neon F15 | Doc updates in the same commit; U13 depends on U14; amended L-list expanded |
| Neon F16 | Failure states filled; all tagged tiers compile in U3; U9 seams named; U11 pin named |
| Neon F17 | §0 counts: the cluster is 3 paths |
| Neon F18 | §0 sidecar file named (C47) |
| Neon F19 | §6.7 expects `api` and `ingestor` |
| Astra A4, A5, A7 | DA, DK, DL |
| Astra A1 (pre-existing), A8 window | §5 register items (a)-(c) |
| Neon r2 N1 | U13 and U14 no longer depend on U12; U9 only if not excluded |
| Neon r2 N2 | U0 after U1; U0 pins in lab-only test files; U2 re-runs the merge first |
| Neon r2 N3 | D3b Go files added to C46. The Cell C change was later demoted to a recorded limit (advisor close pass) |
| Advisor close pass | U6 rows restored to §8; binding items for U1 and U0 in §8; status counts corrected; §5 defects registered (RC-560-562) |
| Neon r2 N4 | Heartbeat via a lab-named starter; stub and upstream test untouched |
| Neon r2 N5 | DX-u: `deleteExternalData` skips the per-dataset Qdrant drops |
