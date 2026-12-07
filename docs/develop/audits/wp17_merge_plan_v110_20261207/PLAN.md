# WP17 step 2: merge plan, lab HEAD × upstream `v1.1.0` (draft r1, 2026-12-07)

Status: **draft for review**. No hunk is resolved until this plan has passed review: Neon on the whole plan, and one
astra pass on §5 only (`feedback_rebase_plan_first_astra`, `feedback_neon_default_reviewer`). Step 1's audit is
`../upstream_delta_v110_20261207/REPORT.md` (the "REPORT"). The evidence files are in `inputs/`; every ruling below
names the file and section that carry its evidence.

## 0. Hard facts (lead-verified this session unless marked)

- Lab code base `5df5bd9ce` (branch `spike/go-qdrant-rc1`; commits after it are docs only). Upstream GA tag `v1.1.0` =
  `43ee1ef65`. Merge base `v1.0.0` = `db1cd5929`. Lab upstream merges happen at GA tags only (`feedback_merge_only_on_releases`).
- Trial merge: worktree `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, `git merge --no-commit --no-ff v1.1.0`
  (in progress, uncommitted, used read-only by the analysts). It has 117 conflicted paths: 104 content conflicts,
  10 modify/delete, 1 rename/rename and 1 add/add (cluster in §3 G4). There are 262 marker hunks; their lab sides
  hold 3,850 lines and their tag sides 3,512. Source: `inputs/hunks.tsv` (`inputs/hunks.py`). The per-file analyses
  group the files: G1 startup/deploy (24 files), G2a dataset and ingestion (11), G2b document, file and sync (28),
  G3 chat, chunk and user delete (31), G4 web (23).
- CodeGraph indexes the main checkout only. Agents in the worktree must run `codegraph init` there or query the main
  tree. A fresh index of the worktree was built at creation, before the merge.
- `vision_sidecar/` is bind-mounted live into the lab app containers. This merge changes no sidecar file except the
  harness and test files named in §4.
- The lab app starts from `docker/compose.go-app.yml`; each container names one mode (G1, "Lab start surfaces").
- Not verified: the lab DB's legacy migration marker and whether `user_canvas_version.session_snapshot` exists.
  §6 checks both with one SELECT each before the first `--migrate`.

## 1. Rulings

Each ruling is an assumption that review may overturn. It names its evidence and the check that would flip it.
Rulings marked **OP** need the operator, and none of them blocks the merge commit.

| # | Question | Ruling | Evidence | Flips if |
|---|---|---|---|---|
| D1 | File commits (`753c8f94e`) | **Keep.** Lab-owned `//go:build !ee` files implement upstream's seams (`registerWikiPageVersionRoutesEE`, `recordWikiPageEditVersionEE`, `newWikiPageVersionRecorder`, `fileCommitDataModelsEE`, `deleteFileCommitsEE`). Those functions leave upstream's `stub.go` files; the rest of each stub file stays. RC-157 is not a D candidate. | Production has it in Python and in Go. RC-153/157/158/163/171/193 and `dao/file_object.go` are built on `FileCommitItem` (`inputs/wp17s2_capabilities.md` §1, `inputs/res_G2b.md` "File commits"). | AGENTS.md "Enterprise stubs" is read as forbidding lab CE bodies behind ee seams. The reading here: a kept capability is fork code, not enterprise code, and the rule forbids carrying *ee* code (`*_ee.go`, `//go:build ee`). |
| D2 | Model-type bits (`5e5589ddb`) | **`ModelTypeScoring = 1<<10`.** Vision bits stay at 128 and 256, `Decision` at 512. Nothing in lab data moves. `dao/model_migration.go`'s `modelTypeStringToBit` uses the entity constants, not literals, and gets a pin. The model-type layout migration keeps refusing a database that carries 256 or 512 from a foreign layout; no such database exists, because the lab is a fresh deployment. | `internal/entity/types.go:22-56` (read this session); `inputs/wp17s2_bits_errors.md`; `inputs/res_G1.md` "D2". The sidecar's `VISION_RERANK = 256` is at `vision_sidecar/vendor/common/constants.py:111`. | A reader iterates bits up to a fixed mask. None was found (`wp17s2_bits_errors.md` 1e). |
| D3 | WPS formats (`64bc9f3f4`) | **Take the removal.** `.dps`/`.dpt` leave the lab web template lists too. | Production does not parse WPS; office_oxide reads only MS formats; no WPS fixture exists (`wp17s2_capabilities.md` §7). | — |
| D3b | `html4excel` and `task_page_size`, removed by the same commit | **Keep them as lab-owned.** The fork-profile UI uses `excel-to-html-form-field.tsx`, the `html4excel` and `taskPageSize*` locale keys, and the Go parser option. | `inputs/res_G4.md` "Clean-merged but wrong" 1; `wp17s2_capabilities.md` "Findings not in the REPORT". | — |
| D4 | `6a449a876` permission row locks | **Take `NewDatabaseChecker`. Keep the dataset-row lock** (must-keep 5), with a new pin. | REPORT decision 4. No lab writer of membership or canvas rows needs serialising against `UpdateDataset` (none enumerated); this is **astra question A6**. | Astra finds a lab writer that needs that serialisation. |
| D5 OP | Report the document-graph delete CE gap upstream | Operator's call; it is outward-facing. The lab restores the check either way (§2 M1). | REPORT decision 5. | — |
| D6 | Error-text redaction (`085dc5e88`) | **Adopt upstream**, including its inverted tests. Then enumerate the lab-written error values that now reach an `err.Error()` body and check them for credentials, DSNs and paths; redact those per site (unit U9). | No central responder can hold the redaction: `handler/error.go` `jsonInternalError` still redacts at the tag, but about 30 sites changed (`wp17s2_bits_errors.md` Part 2; `res_G3.md` row 4). | U9 finds a secret-bearing class that is not per-site. |
| D7 | Other capabilities leaving CE | **Keep:** DingTalk AI Table, Timeline compile kind, heartbeat sender, pipeline preview. **Drop:** Feishu Wiki. Pipeline preview is the largest lab-owned surface (about 93 files and 6.5k lines upstream deleted) and is its own unit (U8), landing before the deploy. | Production has each kept item: DingTalk `sync_data_source.py:2079`, timeline `structure.py:2547`, preview `canvas_app.py:226`. Heartbeat: the lab runs one container per mode, and the admin Service Status page shows api, ingestor and syncer only through heartbeats (`wp17s2_capabilities.md`). Feishu Wiki is absent from production. | The operator excludes pipeline preview (scope memory says "unused ≠ drop", so the default is keep). |
| D8 | The tag's access model (`60d466f44` family, `2caf41445`, `2205244c4`, `d913e2dab`, `3b0e4d04e`) | **Adopt it whole**, with the web moved to upstream's request shapes (`canvas_id` → `access_user_id`, `total_datasets` → `total`, `owner_ids`, `group_id`). This follows the D14 precedent: operator 2026-10-23, "follow upstream's permissioning" (L29). The new deviations from the fork rule are recorded under L29: owner = creator, tenant admins count as members, document access requires both checks (AND). **`AccessibleE`** (forkquery) is replaced by the tag's permission path, so list and retrieval cannot disagree (mismatches M1-M6 in `inputs/wp17s2_residual.md` R5). | `inputs/wp17s2_access.md` A1-A3 (A1 "members lose session reads" is false; A2 is partly true); `wp17s2_ledger_a.md` L01; `wp17s2_residual.md` R5. | Review finds that the M3 or M5 rows grant read access across users that L29 forbids. Then those cells keep a lab check, each with a pin. |
| G1-a | Lab schema steps after the merge | **One idempotent lab hook** (`fork steps`) that `migration.Migrate` runs on every `--migrate` under the lock, after the numbered steps, with its own markers. `NeedsMigration` answers "needed" while a lab marker is missing. The start gates that move out of `InitDB` (`requireForkSettingsBackfill`, `requireVisionGeneration`, the enrichment verdicts) read those markers. Pin: a second `--migrate` on an already-versioned DB still applies a new lab step. | `inputs/res_G1.md` G1-a: after the first run the tag's runner runs numbered steps only, and lab-numbered files would collide. | — |
| G1-b | Migrate lock | **The tag's lock and name, with the lab's watcher.** Only `internal/migration/lock.go` holds a lock; `withMigrateLock`, `migrateLockName` and `migrateSchema` are deleted. The 30-minute wait goes, because modes no longer migrate on start, so the tag's try-lock is kept. The loss watcher (`IS_USED_LOCK = CONNECTION_ID()`, cancel the migrate) is ported, because the migration runs on other pool connections while the lock sits on one pinned connection. Lab pins are re-targeted to `migration.Migrate` (list in `res_G1.md` G1-b). | `inputs/wp17s2_residual.md` R9; `res_G1.md` G1-b. | — |
| G1-c | Standalone (no-mode) process | **Refused while fork mode is on**, with a pin and a row on the ledger's deferred-refusal list. **Chatter is allowed.** Its channel turns reach the completion route, so the lab's channel refusal is re-seated: a body with `channel_context` sets `forkBody = nil` and keeps HEAD's refusal of channel messages over fork datasets, before the channel session row is written. | `res_G1.md` G1-c; `wp17s2_residual.md` R8 (chatter needs no admitters or fork start checks). | — |
| G1-d | `--port` is never assigned in the tag's `runServer` | **Fix it in a separate, pinned commit after the merge commit (U10).** The heartbeat server names depend on it. | Confirmed: `wp17s2_residual.md` R9, `res_G1.md` G1-d. | — |
| DX | Dataset-delete commit boundary (`f4d99ab4f`) | **Keep the lab boundary** (G2a default): external removals run before the row transaction and return their errors. Fold in the tag's stop phase (datasets without a fork profile), the `ingestion_task`/`ingestion_task_log` lock and delete, and the ee hooks. The exported `DeleteDatasetTx`/`CleanupDatasetExternal`/`DatasetCleanupPlan` and their three tests are dropped. Their only CE caller is `DeleteDatasets` (`wp17s2_residual.md` R1). | The advisor's default was the tag's split, unless a lab pin on a dataset without a fork profile requires pre-commit removal that returns its error. One does: `TestDeleteDatasetStopsOnAFailedStoreDrop` (`crud_store_drop_test.go:161`), and L23 (`go_lab_rebase_prompt.md:1269-1270`) says "return engine delete errors … so a failed delete is retryable". Upstream fixed a different defect (a caller-owned outer transaction), and CE has no such caller. | An ee caller of `DeleteDatasetTx` must be supported. The enterprise repository is not visible here and is out of scope. |
| DX-u | User-delete boundary (`deb00e3c6`) | **The tag's `DeleteTx` + `CleanupUserExternal` split, with a fork block before the transaction** (blocked-task refusal, Qdrant memory refusal, fork run leases, `forkGuard.Purge()`, legacy-vision deletes), as `res_G3.md` "User deletion" proposes. The two deletes differ on purpose. User delete has no lab pin that requires pre-commit removal of non-fork data to return its error (to be confirmed by U1's pin check), so the tag's shape stands. **Astra question A3.** | `res_G3.md` row 3. | U1 finds such a pin. Then user delete takes DX's shape. |
| DY | Force-STOP during dataset delete (`6810f0447`) | **A dataset with a fork profile gets no stop phase.** The run-lease guard refuses a live run, and no write happens before it. | `res_G2a.md` LOCKS §3. | — |
| DZ | `recoverStoppingTasks` (`17046f665`) bypasses L24 | **Per fork-profile task: take the run lease, skip if it is unavailable.** The fork sweep tick (30 s) also finalises fork-profile STOPPING tasks under the lease, because a crashed holder's lease lives up to 5 min. | `inputs/wp17s2_register.md` RC-494; `res_G2a.md` LOCKS §3. | — |
| DL | `leaseForkRun` and the tag's `taskRootCtx` | **`leaseForkRun` takes `taskRootCtx` as its parent.** The attempt context (`ingestprogress.WithAttempt`) derives from the lease context, so a lost lease still cancels the run. | `wp17s2_register.md` RC-122. | — |
| DC | Chunk images in chunk add and edit (`9e73e0ce7`, content-addressed keys) | **Fork datasets are refused before the image store and the embedding call.** For datasets without a fork profile, keep the lab's immediate delete of a replaced or removed image. The tag's document delete does not remove chunk images by prefix (`wp17s2_residual.md` R7), so the tag's retention would leak. | `res_G3.md` row 2; R7. | Upstream adds a prefix or history sweep. |
| DM | Chat final store (`5e69d088d` vs RC-356) | **Both rules apply.** The lab rule decides `content`; the tag's `content_display` is written only where it differs. | `res_G3.md` row 1. | — |
| DB | Title boosts (`5e69d088d`, QueryBuilder ^10/^5 → ^2/^2) | **The merge commit keeps the lab's QueryBuilder ^10/^5 as a pinned divergence.** Taking ^2 refuses every QueryBuilder text match on the Qdrant ChunkStore (`sameLexicalFieldSet`, `chunkstore_search.go:87`) until the lab collections are reindexed. Unit U11 takes ^2, bumps `lexicalSpecVersion`, updates `chunkstore_search_test.go:36` and reindexes. **OP:** the reindex is a lab-data apply. | `wp17s2_residual.md` R3. | — |
| DR | `removeDroppedChunks` (`807b1c7c0`) on fork documents | **Explicit fork refusal plus a pin.** Today only an empty `TenantID` keeps it off fork documents, and an ee build would delete fork rows outside L23. | `res_G2a.md` doc_state; REPORT "Other merge-critical facts". | — |
| DV | `image2text` → `vlm` (`f7c269c31`, `044fe82f8`) | **Take it.** No canonical sidecar mode reads the Go string, and `tenant_model.model_type` is an int. The lab web literals `'vision'`/`'image2text'` become `'vlm'` (G4 note 3). Producer and consumer change together in `chat_pipeline` and `agentic_pipeline`. | `wp17s2_residual.md` R2. | — |

## 2. Must-keeps and pins

**Pre-merge pins, written and mutation-checked on HEAD (unit U0) before the merge resumes.** A red pin after the
merge then means a lost guard, not a new test.

| Pin | Guards | Today | Unit U0 writes |
|---|---|---|---|
| P-M1 | Document-graph delete permission (must-keep 1) | NO-PIN. `dataset_artifact.go` merges clean and loses `datasetOwner` (`inputs/wp17s2_pins.md` M1). | Handler test: a caller without dataset access gets 403 on `DELETE /datasets/:id/documents/:doc/structure/graph`. After the merge the check comes back as a call-site check in the handler, not a stub body. |
| P-M5 | Dataset-row lock in `UpdateDataset` | Partial (fork route only). | `UpdateDataset` takes a locking read on `knowledgebase` before its writes, in the same transaction (the shape of `TestUpdateForkDatasetRenamesTheFolderAfterTheDatasetLock`). |
| P-M2b | RC-325 lock in `addFileFromKB`, real row-lock behaviour | sqlite only (it pins the call, not the blocking) | Optional MySQL integration twin: blocked while another tx holds the folder `FOR UPDATE`. U0 writes it only if `go-lab-test` integration is available that day; otherwise it is recorded as a gap. |
| existing | L6, L24 (19 tests), L48 (`TestUpload_UP4_ParentGoneUnderTheLock` "folder create" covers `CreateFolder`, `wp17s2_residual.md` R6), L83 unit order pins, M6 (chat fork guards, dataset delete purge, vision and VG, server flags) | EXISTS by name (`inputs/wp17s2_pins.tsv`) | U0 runs each named pin green on HEAD and mutation-checks the M1-M6 ones (one mutant per guard). |

**Post-merge pins**, written in the units that change the code (§7). Each names its guard:

- `recoverStoppingTasks` leaves a STOPPING fork task alone while its run lease is held (DZ).
- A lost lease cancels the attempt context (DL).
- The mapped branch of `addFileFromKB` (both implementations) runs under `LockParentFolder` in one tx (must-keep 2).
- `ForkQdrantRouter` either implements neither `ChunkGrouper` nor `RowWalker`, or routes them as `Search` does (must-keep 4).
- `removeDroppedChunks` refuses fork documents (DR).
- `modelTypeStringToBit` matches the entity constants (D2).
- The lab migration hook runs on a second `--migrate` (G1-a).
- The migrate lock cancels on loss (G1-b, re-targeted pins).
- Standalone mode is refused under fork mode (G1-c).
- A channel turn over a fork dataset is refused before any write (G1-c).
- fork_eval on the real `DatabaseChecker`: owner = creator, tenant-owner-not-creator, admin on a team dataset (L01, encoding D8's semantics).
- Fork datasets are refused before derive in chunk add and edit (DC).
- QueryBuilder title boosts are pinned at ^10/^5 until U11 (DB).

## 3. Conflict resolution tables

The per-hunk tables are the five `inputs/res_G*.md` files: one row per hunk, with lab side, tag side, resolution,
dependency, pin at risk and confidence. They apply as written, **except for the overrides below**, which follow §1:

- **All groups:** a row that "depends on D2" takes 1<<10 for Scoring. No row renumbers the vision bits.
- **G1** (`res_G1.md`): G1-a, G1-b, G1-c and G1-d as ruled in §1. The heartbeat sender is kept (D7). Its CE body
  goes in a lab-owned `bootstrap` file, and `TestStartHeartbeatDoesNotReportInCommunityEdition` is replaced by a pin
  that the lab build reports.
- **G2a** (`res_G2a.md`): DX = its default, DY = its default, DR = refusal plus pin. The `crud_delete_test.go` hunks
  follow its default; it adds P1-P3. Q3 (inserters that lock a `document` after an `ingestion_task`) is **astra
  question A2**.
- **G2b** (`res_G2b.md`): D1 = option A (keep, behind the seams). D3 = take. D6 = adopt. D8 = adopt. Its "Undefined
  symbols" list is part of the merge commit. The `deleteDocRecordWithCounters` mapping-delete order is **astra
  question A4**; the fix is taken only if astra confirms the reversed order against `RebuildConnector`.
- **G3** (`res_G3.md`): rows 1-6 as ruled (DM, DC, DX-u, D6, D1, D2/DV). The `mysql_session.go` deletion is kept and
  `acquireSyncDocumentLock` goes, together with G2b's `sync_document.go` row. The inline vector vocabulary is
  refactored to `common.VectorColumnName` at the 4 remaining Qdrant sites, with no exemption.
- **G4** (`res_G4.md`): the enrichment override becomes a dropdown item (its recommendation). Excel-to-HTML is
  restored (D3b). `graphrag`/`raptor` go into a separate lab type for `fork_parser_config`; the shared `Parserconfig`
  is upstream's. The viewer takes the tag's exact-case compare, unless RC-203 pins case-insensitivity; then it is
  case-insensitive (check the RC-203 pin first). `package-lock.json`: take the tag's file, then
  `npm install --package-lock-only` (`reference_lab_web_jest`).

## 4. Clean-merged but wrong (no conflict marker shows these)

Each item is in the merge commit unless marked. The sources are the group files' "clean-merged" sections and the
dropped-line sweep (`inputs/dropped_lines.py`: per lab-touched file, every lab-added line the merged tree carries
fewer times than HEAD; 13 clean-merged files flagged, most of them multi-line test strings, false positives).

| # | Where | What | Fix | Source |
|---|---|---|---|---|
| C1 | `handler/dataset_artifact.go` | Graph delete loses its dataset check; the `!ee` stub allows everything | Call-site `datasetOwner` check before `checkDocumentGraphWrite` (P-M1) | pins M1 |
| C2 | `cmd/ragflow_server.go` | Lab argument checks merged below the kingpin parse: `seen` and `helpFlag` undefined; mode list fixed; after the `--help` return | Re-seat into `runServer` / kingpin; per-command help pin | G1 |
| C3 | `cmd/` + `NewDocumentService` | `InitializePublisher` is installed by no process | Re-place it in `runServer` | G1 |
| C4 | `cmd/*_test.go` | Tests read `main`'s body; the work is in `runServer` now | Re-target | G1 |
| C5 | `dao/database.go` | `requireForkSettingsBackfill` and `requireVisionGeneration` sit in `InitDB`, which modes no longer call for schema | Move them to start checks that read the G1-a markers | G1 |
| C6 | `forkrun/vision_replay_manual_test.go:315` | `dao.InitDB(ctx, false)`: old signature, `manual` tag | Update | G1 |
| C7 | `admin` bootstrap | `ApplyDefaultTenantInviteEnabled` gone (`0c5ff25a2`) | Drop the call; keep the lab `Bootstrap`/`createOwnerTenant` | G1 |
| C8 | `docker/compose.go-app.yml:182` | `--init-superuser` is no longer a flag | Drop it | G1 |
| C9 | `service/file/file_folder.go:1132,1251` | Calls `Storage.Move`, which the lab removed (L47) | Lab move path | G1, G2b |
| C10 | `22ea6f46d` in `file_delete.go`, `user_delete.go` | Existence probes dropped before deletes | Check against L44/L50/L51/RC-507; keep the lab's fail-closed form | G1 |
| C11 | `dao/file.go` `newAFileFromDataset` | HEAD's `return existingFiles[0], nil` dropped outside markers → duplicate folders | Tag owner match plus the L49 same-owner dedupe | G2b |
| C12 | `document_upload.go` / `dao/file.go` `addFileFromKB` | The tag's mapped-branch `UPDATE file` has no tx and no lock; `kbFileRows` lost its `ownerUserID` parameter | tx { `LockParentFolder` → update } in both (§5 A5) | G2b |
| C13 | `document_metadata.go` | `patchDocumentMetadata` / `writeDocumentMetadataStore` write outside the L6 lock and lease; `splitCombinedDocumentMetadataValues` undefined | Re-seat under the lock and lease (§5 A5); `common.SplitCombinedMetadataValues` | G2b |
| C14 | `sync_document.go:534`, `document_upload.go:210` | `removeObjectBestEffort` remains | `storage.RemoveBlob` | G2b |
| C15 | tag tests `file_move_unique_test.go`, `file_delete_toctou_test.go`; `chunk.go`; two dataset tests | Use `ObjExist` / `removeFileObject`, which the lab removed | Adapt to the lab storage interface | G2b, G3 |
| C16 | `handler/dataset.go:592` (wt) | `operationLog` use, removed at the tag | Strip it | G2a |
| C17 | `fork_document.go:298` | `newDocStateUpdater` now takes `(db, docEngine)`, and `apply` returns an error that is discarded | Update the call; handle the error | ledger L16, G2a Q6 |
| C18 | `doc_state.go` | `UpdateMetadataTo(nil)` returns nil → the managed-key removal on empty metadata wipes the record | Use an empty-map target | G2a |
| C19 | `ingestion_service.go` | `recoverStoppingTasks` is unleased; `leaseForkRun` on `e.ctx`; the Nack hunk lands in the lab-modified `settleMessage` | DZ, DL; check the hunk placement | register, G2a |
| C20 | `ingestion_service.go`, `ingestion_task_service.go` | `03c422f7a` removes the Redis cancel flag; lab-modified sites still call it | Take the removals; confirm a lease-lost cancel is still told apart from a user stop (G2a Q5) | register |
| C21 | `document_parse.go` | `cleanupPreviewArtifacts` (`a013dff57`) targets the wrapper's old body; the lab body is `clearParseResults` | Exactly one call, in `clearParseResults`, after the counters release; the lab's form without `ObjExist` survives (grep check) | register RC-511 |
| C22 | `chat_*.go` | The `onDelta` closures call the old bool `EnterReasoning`; failover must rebind `plain.state` | Fix per G3 | G3 |
| C23 | `chat_channel.go` | The fork guard must move into `PrepareChatChannelCompletion`; the RC-352 think flag into `consumeChatChannelRESTStream` | Re-seat (G1-c) | G3, R8 |
| C24 | `service/user_delete.go` (moved) | `servicepkg.` qualifiers; lab field names; `commitIDs` undeclared; 11 `admin/user_delete_*_test.go` files stranded in package `admin` | Move them to package `service`; D1 keep | G3 |
| C25 | `grep_service.go` | `toChunks` undefined | Per G3 | G3 |
| C26 | `feature_gate_test.go:137`, `chunk_image_restore_test.go`, a tag `ChatCompletions` call | Moved package / old signature / extra `nil` argument | Adapt | G3 |
| C27 | `validateRESTDatasetIDs` | Duplicate `datasetIDs` declaration | Remove one | G3 |
| C28 | web | `excel-to-html-form-field.tsx` and the `html4excel`/`taskPageSize*` keys deleted; `Parserconfig` loses `graphrag`/`raptor`; `'vision'`/`'image2text'` literals; `total_datasets` mock; `previewHtmlFile` mock; enrichment-override pins click without opening the menu (522 then passes vacuously) | Per G4 notes 1-7 | G4 |
| C29 | web | The tag's "no edits while processing" guard (`818960c75`) misses the fork `ChunkMethodDialog`; two dataset-detail query keys | Extend the guard to the fork dialog if the Go guard covers the fork PATCH route (check); refresh both keys | G4 8-9 |
| C30 | `sync_document.go` (`8d301ed26`) | Name re-align on unchanged content writes outside `lockDocumentParse` | Move it under the lock | G2b LOCKS 5, capabilities |
| C31 | `qdrant/chunkstore*.go`, `docengine.go` (4 sites) | `TestNoInlineVectorColumnVocabulary` | `common.VectorColumnName` | G3 |
| C32 | `docker/launch_backend_service.sh` | Deleted at the tag; `errForkSettingsNotBackfilled` names it | Take the deletion; reword the error | G1 |
| C33 | `internal/syncer/server.go` | The syncer server moved (`682b80f7d`); the lab's `Admitters` comment | Carry the comment; post-merge `git grep -n Admitters internal/syncer internal/server` shows no install | register RC-68 |

The sweep's limit: it sees only lines the lab *added*. A base line the lab relies on that upstream deleted (C11) is
found only by reading the hunks. G2b found C11 that way.

## 5. Locks and transactions (scope of the astra pass)

This is the only section the astra reviewer sees with a narrow brief. The material is in `res_G2a.md` "LOCKS AND
TRANSACTIONS" §1-4 (dataset delete phases A/B/C, row-lock steps R1-R10, cross-path order, force-STOP) and
`res_G2b.md` "LOCKS AND TRANSACTIONS" 1-6. The DX ruling is G2a's default, which is what those sections describe.

Questions for astra, each with its fixed answer shape (UNIT, VERDICT, REASON, EVIDENCE, SCOPE):

- **A1.** Dataset delete under DX: is the R1→R10 order free of cycles against upload (`InsertDocument`,
  `addFileFromKB`), `ensureRunIdentity`, the `6810f0447` event writers (`insertEventOnDB`), admin user delete and
  connector rebuild? Does R4 (`ingestion_task` `FOR UPDATE` by `dataset_id ORDER BY id`) lock what it intends?
  EXPLAIN is pending (G2a Q7).
- **A2.** Does any writer insert an `ingestion_task` and then lock or update a `document` in the same tx (G2a Q3)?
- **A3.** User delete under DX-u: the fork block before `DeleteTx`, `RetryLockConflicts` around the row tx, and the
  lab's post-commit steps in `CleanupUserExternal`. Is the leases-held window correct? Is anything unrecoverable if
  the post-commit steps fail?
- **A4.** `deleteDocRecordWithCounters` (tag body) against `RebuildConnector`: are file2document and document taken
  in opposite orders? If so, is moving the mapping delete up the fix?
- **A5.** `addFileFromKB` mapped branch: is tx { `LockParentFolder` → update } enough? Does `ensureKBFolder`'s new
  update of a folder row (knowledgebase X, then folder X) invert against the L53 link copy (folder X, then
  knowledgebase counters)?
- **A6.** D4: does any lab writer rely on `FOR UPDATE` on the permission and membership rows inside `UpdateDataset`?
- **A7.** DZ and DL: `recoverStoppingTasks` under a per-task lease plus the sweep re-drive. Is `leaseForkRun` on
  `taskRootCtx`, with the attempt context derived from it, correct against redelivery, `03c422f7a` (STOPPING as the
  single cancel signal) and the Nack-on-abandoned-lease hunks?
- **A8.** G1-b: the tag's `GET_LOCK` try-lock on one pinned connection plus the ported loss watcher. Is
  cancel-on-loss enough when the migration runs on other pool connections?

## 6. Migration runbook (lab DB only; deploy-time, unit U12)

This is `res_G1.md` "MIGRATION RUNBOOK" with the §1 rulings applied:

1. Preflight: no RUNNING ingestion tasks and no running `artifact_enrichment` `task` rows
   (`feedback_deploy_preflight_task_rows`).
2. Read-only: one SELECT each for the legacy marker and the `user_canvas_version.session_snapshot` column. Count the
   rows `migrateAgentSessionVersions` will touch: `api_4_conversation`, the drafts with `session_snapshot=true`, and
   `agent_checkpoint_workflow`.
3. Back up the lab DB (dump), then stop the app containers.
4. Dry run on a copy of the dump in a throwaway MySQL: the merged binary's `--migrate`. Compare the step-2 counts.
5. **OP:** the operator's OK for the real `--migrate` on the lab DB. It is a lab-data apply
   (`feedback_ask_fable_before_operator`).
6. `docker compose -f docker/compose.go-app.yml run --rm --no-deps api --migrate -f /ragflow-go/lab-conf/service_conf.yaml`.
   The first run executes the baseline (`MigrateLegacy`, including `af492ba97` `v1.0.0.2`, the agent-session step
   and the five column widenings), then the lab hook (G1-a).
7. Recreate the app containers (`compose.go-app.yml`, without `--init-superuser`). Smoke one retrieval per test
   dataset. Scan the API and ingestor logs for `byte drift|traceback|panic`. The admin Service Status page shows
   api, ingestor and syncer (heartbeat, D7).
8. Rollback = restore the dump. The pre-merge binary's downgrade check reads the deleted marker and would start, so
   the old binary is never run against the migrated DB.

Sidecar side: no Peewee edit is needed. No canonical mode reaches `migrate_db` or the widening code. Never point
`harness/oracle_run.py` at the lab DB; it would narrow the size-35 columns back to 32 (G1).

## 7. Units

One implementer works the merge in `/home/jo/rf/ragflow_go-wp17`. The merge commit is one commit, so U2-U7 are
ordered steps inside it, each with its own package-scoped test run. U8 onwards are separate commits on the same
branch, after the merge commit. Nothing is deployed until every pin in §2 is green.

| Unit | Job | Input | Output | Failure state | Depends on |
|---|---|---|---|---|---|
| U0 | Pre-merge pins on HEAD (first `git merge --abort` in the worktree; the pins land on `wp17/merge-v110` before the merge) | §2 | P-M1, P-M5 (P-M2b if available) written and mutation-checked; every existing named pin run green | A named pin red on HEAD: stop and register it (it is pre-existing), then carry on | — |
| U1 | Fact checks the plan left open | §8 "Unverified" | Answers appended to this plan: RC-203 viewer pin, user-delete pin for DX-u, Go guard on the fork PATCH route (C29), EXPLAIN of R4 on lab MySQL (read-only) | An answer flips a ruling: back to review for that row only | — |
| U2 | Re-run the merge on the latest lab code; startup, CLI, config, migrations (G1, §1 G1-a/b/c) | `res_G1.md`, §3, §4 C2-C8, C32 | `cmd/` and `internal/server/` compile; G1 pins green | Compile or pin red: fix inside U2; a third failed fix-verify cycle stops the merge | U0, U1 |
| U3 | Schema and entities (D2, widenings, `model_migration` map) | `res_G1.md`, D2 | `internal/entity`, `internal/dao` compile; D2 pin | as U2 | U2 |
| U4 | Dataset and ingestion (G2a; DX, DY, DZ, DL, DR) | `res_G2a.md`, §5 | `service/dataset`, `ingestion/service` green, with P1-P3 and the DZ/DL/DR pins | as U2 | U3 |
| U5 | Document, file, sync (G2b; D1 seams, C9-C15, C21, C30) | `res_G2b.md` | `service/document`, `service/file`, `dao`, `syncer` green | as U2 | U3 |
| U6 | Chat, chunk, user delete, retrieval (G3; DM, DC, DX-u, DB, DV, C22-C27, C31) | `res_G3.md` | `service`, `service/chunk`, `service/nlp`, `handler` green; `TestNoInlineVectorColumnVocabulary` green | as U2 | U3, U5 (`sync_document` / `mysql_session` row) |
| U7 | Web (G4, C28-C29) and the merge commit | `res_G4.md` | `web` jest + tsc (baseline 66), lint; `bash build.sh --go`; full unit tier; the merge commit | Any red: stays in U7 | U4, U5, U6 |
| U8 | Pipeline preview kept (D7) | the deleted upstream files (`fc356f03d`) | Lab-owned `!ee` implementation behind the tag's seams, web run and log sheets, pins | Partial: no deploy until it is complete | U7 |
| U9 | D6 follow-up: secret-bearing errors | `085dc5e88` sites | List of lab-written error values reaching bodies; per-site redaction with pins | — | U7 |
| U10 | `--port` fix | G1-d | Pinned commit | — | U7 |
| U11 | Title boosts ^2 on Qdrant (DB) | R3 | Spec ^2/^2, `lexicalSpecVersion` bump, test; **reindex = OP** | No reindex OK: U11 stays unmerged and the divergence pin stays | U7 |
| U12 | Deploy (§6) | merged binary and image | Lab running on the merged build, smoke and log scan clean | Migration or smoke fails: restore the dump (§6.8) | U7, U8, U9, U10 |
| U13 | Records | — | `go_lab_rebase_prompt.md`: new L-section "v1.1.0 merge decisions" (§1); amended L6, L18, L23, L24, L29 (D8 deviations), L38 (D2); deferred-refusal row (G1-c); `rebase-invariant-verifier` run; ledger checkpoint; register items for C-candidates (A4 fix if confirmed, RC-68 re-scope after a second read, RC-494 narrowed) | — | U7 (in the merge commit or the commit directly after it) |

## 8. DONE criteria

- Every §2 pin is green on the merge branch, and the pins that U0 mutation-checked still go red under the same
  mutant.
- The full unit tier and `bash build.sh --go` pass. Run the binary's help for each mode (`--api`, `--admin`,
  `--ingestor`, `--syncer`, `--chatter`) and check the selected `ld.lld`. Integration tier for the packages with
  MySQL pins (L83, migrate lock, M2b).
- `rebase-invariant-verifier` reports no lost invariant. `go_lab_rebase_prompt.md` is updated in the same commit as
  the code it describes (`feedback_update_rebase_doc`).
- `dropped_lines.py` re-run on the merge commit: every remaining row is explained in §4 or is a fixture false positive.
- §6 has run on the lab, and the smoke and log scan are clean.

**Unverified, carried into U1:** RC-203 case-insensitivity pin; a user-delete pin requiring pre-commit removal; the
Go 818960c75 guard on the fork PATCH route; the R4 EXPLAIN; the lab DB marker and `session_snapshot` (§6.2);
`2205244c4` behaviour for chat owners who are not session creators (accepted under D8); the RC-68 register re-scope
(two reports read it differently; the register line stays until a second read).

**Operator items (none blocks the merge commit):** D5 (report the CE gap upstream); the U11 reindex; the §6.5 lab
`--migrate` apply.
