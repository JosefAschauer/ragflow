# Register facts A1 (read-only)

Commit: `1b6a53308` (worktree `/home/jo/rf/ragflow_go-prc267u0`, branch prc267/go). All paths read with `git show 1b6a53308:<path>`.
Abbreviations: DA = `vision_sidecar/vendor/api/apps/restful_apis/document_api.py`, DAS = `vision_sidecar/vendor/api/apps/services/document_api_service.py`.
Side fact: `/home/jo/rf/ragflow_p1` HEAD is now `85add0133` (not de13f98db); the RC-120 prod test file is byte-identical between vendor @1b6a53308 and ragflow_p1 HEAD (diff empty).

## Entry 1: partial-failure order on a reset PATCH

### 1.1 Prod order in `update_document` (DA @ 1b6a53308)
- `update_document` def: DA:227.
- Decisions before any write: `reparse_needed` DA:347-352 (`"pipeline_id" in req` or chunk_method differs / doc on a pipeline, or template-group change, or ocr_override change); `reparse_blocked` DA:353-354; `stop_additive_runs_for_reparse` DA:358-359.
- Resets first, DA:361-388. Comment DA:362-365: "RC-120 (invariant 232): the resets run first, before any write a retry's planner reads (parser config; parser_id / pipeline_id inside the reset) and before meta_fields (the reset deletes the document's metadata, RC-121). Each reset carries this PATCH's config write into its locked last step".
  - `config_patch` DA:366; `carried = {"parser_config": ..., "remove_keys": ...} if config_patch` DA:367; `deferred_defaults = []` DA:369.
  - pipeline_id branch: `reset_document_for_reparse(..., pipeline_id=..., **carried)` DA:372-374.
  - chunk_method branch: `reset_again` DA:378; `update_chunk_method(req, doc, tenant_id, remove_keys=..., carry_config=not reset_again, deferred_defaults=...)` DA:379-381; then `if reset_again: reset_document_for_reparse(..., **carried)` DA:382-384.
  - config-only reset: `elif config_reset: reset_document_for_reparse(..., **carried)` DA:385-387.
- meta_fields: DA:389-396 (`update_document_metadata` under `document_metadata_lock`; False -> `get_error_data_result("Failed to update metadata")` DA:395-396).
- rename: DA:397-400 (`if "name" in req and req["name"] != doc.name: if error := update_document_name_only(...): return error`).
- config write: DA:405-414: `if config_patch: if not reparse_needed: DocumentService.update_parser_config(...)` DA:407-408, plus `trigger_enrichment_backfill_on_config_change` DA:414. Comment DA:406: "A PATCH that reset the document above wrote its config inside the reset (RC-120)."
- deferred defaults: DA:415-417 (`if not reparse_needed: for ... in deferred_defaults: update_parser_config(...)`).
- enabled DA:419-422; re-read and answer DA:424-433.

`update_chunk_method` (DAS:94-145; body DAS:119-145):
- `defaults_only = not req.get("parser_config")` DAS:119; defaults merged under the stored config DAS:124-126.
- `carry = {"parser_config": req["parser_config"], "remove_keys": remove_keys} if carry_config else {}` DAS:127.
- method change: `reset_document_for_reparse(doc, tenant_id, parser_id=req["chunk_method"], pipeline_id="", **carry)` DAS:129-133; same method on a pipeline doc: `reset_document_for_reparse(doc, tenant_id, pipeline_id="", **carry)` DAS:134-139.
- no reset + defaults only: appended to `deferred_defaults` DAS:140-142 (the route passes the list, so the direct write DAS:143-144 is unreachable from the route).

`reset_document_for_reparse` (DAS:217-295) order: `reparse_blocked` DAS:243; lease flag DAS:249; `_reset_run_and_delete_rows` (run=UNSTART + task-row delete, one txn) DAS:250-256; `release_reparse_counters` DAS:262-265; text-store delete DAS:266-268; vision-point delete (`raise_on_error=True`, generation) DAS:273-280; metadata delete DAS:282-284; **`_write_reset_fields(doc, parser_id, pipeline_id, parser_config, remove_keys)` DAS:286-288**; chunk-image delete, best effort DAS:290-294.

`_write_reset_fields` (DAS:195-214): one `DB.atomic()`; `SELECT ... FOR UPDATE` DAS:203; refuses if `run != UNSTART` ("a parse started during the reset") DAS:206-207; merges `parser_config`/`remove_keys` over the locked row DAS:208-209; writes parser_id, pipeline_id, parser_config in one UPDATE DAS:210-213.

=> Prod order on a reset PATCH: [reset cleanups -> locked write of parser_id/pipeline_id/parser_config] -> meta_fields -> rename -> (config write skipped, `not reparse_needed` false) -> (deferred defaults skipped) -> enabled.

### 1.2 Go order (`internal/forksettings/document.go` @ 1b6a53308)
- `DocumentPlan.Execute` document.go:376-411: Precheck :377-379; loop over Steps :388-406; before the first non-reset step calls `beforeWrites()` once :389-393; `StepWriteConfig` -> `WriteParserConfig` :395-398; `StepEnrichmentTrigger` :399-400; `StepReset` -> `effects.Reset` :401-404; trailing `beforeWrites()` :407-409 (when every step is a reset).
- Steps are ordered resets first by `orderResetsFirst` document.go:470-483, called from `PlanDocumentPatch` :431; the enrichment trigger is dropped on a reset plan, `dropEnrichmentTriggerOnReset` :444-462 (called :430).
- `BeforeWrites` = meta_fields and the rename (interface comment document.go:350-353).
- `forkPatchEffects.BeforeWrites` body (fork_document_update.go:543-558 @ 1b6a53308): on the guard's lease context (:548), `replaceDocumentMetadata` first (:549-553, whole-record replacement), then `applyDocumentRename` (:554-556). A failed metadata write returns before the rename; a failed rename leaves the metadata written. The rename's refusal check runs before any write (fork_document_update.go:170-180).
- Route `UpdateForkDocument` (`internal/service/document/fork_document_update.go` @ 1b6a53308): rename refusal checked before any write :174-180; `plan.Execute(effects)` :190-194; then **`effects.commitReset()` :195-197**; then enabled :198-213. Doc comment :78-81 states the order: "the resets, meta_fields and the rename (BeforeWrites), the config write and the enrichment trigger (register RC-120), then the reset's new parser and pipeline (commitReset), then enabled".
- `forkPatchEffects.Reset` fork_document_update.go:396-421: purge + `resetForkDocument`, then only *records* `e.parserID`/`e.pipelineID` :411-419 (not written).
- `commitReset` fork_document_update.go:435-467: one txn, row `FOR UPDATE` :448, fails when the ingestion task is RUNNING/STOPPING :459-461, writes parser_id/pipeline_id :462-465. Comment :430-433: exception for a config-only reset (OCR override, template group): "its trigger is the config row, written before this step, so a failure here is not re-planned; the config and the reset are already in place, and only this run check is lost."

=> Go order on a reset PATCH: [Reset(s): purge + task/progress/counter reset] -> BeforeWrites (meta_fields, rename) -> config write (StepWriteConfig) -> commitReset (parser_id/pipeline_id + run check) -> enabled.

Difference: prod writes parser_id/pipeline_id/parser_config inside the reset, before meta_fields/rename; Go writes the config after BeforeWrites and parser/pipeline last (commitReset).

### 1.3 What `TestForkPatchConfigWriteFailureAfterTheResetConverges` pins (`internal/service/document/fork_rc120_test.go:94-136` @ 1b6a53308)
- Fixture row `{"chunk_token_num":7}`; body `forkResetBody` (a config-triggered reset; the other tests show it carries `ocr_override.scan_policy=force`, INFERRED from :55 and :127).
- Injects one failure on the first UPDATE of table `fork_document_config` (:101-108).
- First PATCH: answer code 102 carrying the injected error (:110-113); document reset (ChunkNum 0, Progress 0, no task rows) (:117-119); fork config row unchanged (:120-122).
- Retry of the same PATCH succeeds (:124-126); row now holds the override (:127-129); two purges, one per attempt (:130-132); doc and dataset counters zero (:133-135).
- It pins only a failure of the **config write** (after BeforeWrites). It does not inject a meta_fields or rename failure. No body field `meta_fields`/`name` in it.
- Neighbours: `TestForkPatchMethodSwitchFailingAfterTheResetIsReplanned` :193-228 (method switch + config, config write fails: parser stays `general`, retry re-leases/purges and ends `book`); `TestForkPatchRefusesTheParserWriteOnAStartedRun` :251ff (commitReset's run check after a meta_fields write); `TestForkPatchMetaFieldsSurviveTheReset` :68-92 and `TestForkPatchRenameFollowsTheReset` :174-185 (success path only); `TestForkPatchWritesStopWithALostLease` :141-169.
- Grep finding: no Go test in fork_rc120_test.go injects a BeforeWrites (meta_fields/rename) failure after a reset.

### 1.4 Prod after a meta_fields or rename failure following a carrying reset
Trace (code read; behaviour INFERRED, no test):
- State after the failed attempt: reset complete: run=UNSTART + task rows deleted (DAS:187-191), counters released, text chunks + vision points deleted, document metadata deleted (DAS:283), **new parser_id/pipeline_id/parser_config committed** by `_write_reset_fields` (DAS:286). Chunk images: the failure is after `reset_document_for_reparse` returned, so they were deleted too (DAS:290-294). Not written: meta_fields (and so the doc has *no* metadata, the reset wiped it), the name; enabled not applied. The API answers an error: "Failed to update metadata" (DA:395-396) or the rename's "Database error (Document rename)!" / "Not able to find document by id" (DAS:65-66, :82-83), or an uncaught exception from `FileService.update_by_id` / `docStoreConn.update` (DAS:72, :84-90; no try) -> an error answer from the framework (INFERRED).
- What a retry of the same PATCH plans: the doc now has the new parser_id and no pipeline, and `old_parser_config` is the already-merged config. So `chunk_method` equal and `doc.pipeline_id` empty -> no chunk_method reparse (DA:349); `ocr_override`/template-group compare new vs new -> unchanged (DA:338-345) -> `reparse_needed` False, unless the body carries `pipeline_id` (always True DA:348). Then: `update_chunk_method` with no reset (DAS:128 resets=False) -> defaults deferred (DAS:140-142) or nothing; meta_fields written; rename; config write `update_parser_config` with the same merged config (idempotent, DA:407-408); enrichment trigger compares equal configs on the enrichment keys -> returns (`document_service.py:2330-2331`); deferred defaults written = `deep_merge(defaults, stored)` = stored (idempotent). A `pipeline_id` body resets again (run is UNSTART with no rows, so `reparse_blocked` passes, DAS:152-155) and re-wipes then re-writes meta. => The retry converges to the single-success state (INFERRED from code).
- Prod test coverage: `vision_sidecar/vendor/test/unit_test/api/apps/services/test_reset_retry_rc120_inv232.py` (identical to `/home/jo/rf/ragflow_p1/test/unit_test/api/apps/services/test_reset_retry_rc120_inv232.py`):
  - `meta_failures` in `_harness` (:121, :159-163, :181) patches `delete_document_metadata`, i.e. the metadata delete *inside* the reset, not the meta_fields write. `test_method_switch_failing_after_the_cleanups_leaves_the_old_method_and_the_retry_writes_it` :214-225 uses it.
  - Route-order tests are AST source-order checks only: `test_the_patch_resets_before_its_metadata_rename_and_config_writes` :420-430, `test_every_patch_reset_carries_the_config_write` :433-440, `test_the_route_writes_the_config_itself_only_without_a_reset` :443-452.
  - Grep of `/home/jo/rf/ragflow_p1/test` for `Failed to update metadata` / `update_document_name_only`: hits in `test_update_document_name_only.py`, `test_doc_sdk_routes_unit.py` (stubs it to `None`, :593), `test_reparse_stops_additive_inv219.py`, `test_document_app/conftest.py`; none injects a meta_fields/rename failure after a reset and retries (the doc_sdk hit only stubs). => **No prod test covers a meta_fields/rename failure after a carrying reset, nor the retry.** Matches u7_design.md:156-157 "UNVERIFIED by a test".

### 1.5 Defect or order difference?
Both stacks answer an error with a half-applied PATCH; the halves differ:
- Prod, meta_fields (or rename) fails after a carrying reset: API error; the document is reset (chunks, vision points, metadata gone, run UNSTART) **and its chunk method / config already show the new values**; name/meta_fields not applied. A client that reads the doc sees the new chunk_method despite the error. A retry of the same PATCH plans no reset and completes (INFERRED, converges). A client that does not retry and just parses gets the requested method/config but no metadata.
- Go, same failure point (BeforeWrites fails): API error; document reset (purge incl. metadata, tasks, counters), **parser/pipeline/config still old**, name/meta not applied. A retry re-plans and re-runs the reset (a second purge, idempotent), then writes everything. A client that does not retry and parses gets the old method/config.
- Go config-write failure (after BeforeWrites): meta/name written, config + parser old; retry re-resets (purge deletes the metadata again) and rewrites meta via BeforeWrites -> converges. Pinned only for the config/parser half (:99, :193): neither test body carries `meta_fields` or `name`, so the meta re-write on retry is INFERRED.
- Go commitReset failure on a config-only reset: config written, not re-planned; only the run check is lost (fork_document_update.go:430-433, by design comment).
Assessment (INFERRED): the success states are equal and both converge on a retry of the same PATCH; no case found where prod's retry lands in a different final state or where a stored value is wrong w.r.t. what the user requested. The user-visible difference is only which half of a failed PATCH is visible (prod: new method/config with old name and empty metadata; Go: old method/config on a reset doc). Neither is atomic; the reset's metadata wipe is intended (RC-121) in both. So: an order difference with equal success states and convergent retries, not a prod defect by this trace; the real gap is test coverage (prod: no test of a post-reset meta/rename failure + retry; Go: none for a BeforeWrites failure after a reset either).


## Entry 2: U6-01 (user delete late-document vision residual)

Note: the doc line refs `user_delete.go:779-800` / `crud.go:679-692` in u6_design.md:103-105 and u6_sol_r1_findings.md:28-30 were taken at an earlier commit (u6 r2 `5eb49d635` per u6_sol_r2_findings). At 1b6a53308 the file is `internal/admin/user_delete.go` (not `internal/service/user/`) and the lines have moved; current lines below.
Records: U6-01 = u6_sol_r1_findings.md:25-31 (VERIFIED, High Codex / Medium agent); ruled record-only u6_design.md:103-109, :196; u6_implementation.md:340-341 "G1 (pre-existing, ruled record-only) ... go to the register at U11"; u6_diff_sol_r1.md:34, :69.

### 2.1 Dataset delete recheck vs user delete (@ 1b6a53308)
Dataset delete, `internal/service/dataset/crud.go`, inside the row transaction (`dao.DB.Transaction` :667):
```go
// crud.go:696-709
// The dataset's documents, by a locking read: it waits for an insert
// in flight and holds the kb_id range until the commit, so a later
// insert finds no knowledgebase row and rolls back. A document the
// cleanup above did not see refuses the delete.
var current []string
if err := tx.Model(&entity.Document{}).Clauses(clause.Locking{Strength: "UPDATE"}).
	Where("kb_id = ?", kb.ID).Pluck("id", &current).Error; err != nil { ... }
for _, id := range current {
	if _, ok := snapshot[id]; !ok {
		return fmt.Errorf("%w: dataset %s, document %s", ErrDatasetChanged, kb.ID, id)
	}
}
```
(`ErrDatasetChanged` crud.go:29-32; post-commit vision drop `d.dropVisionCollectionsAfterDelete(ctx, kb)` crud.go:756.)

User delete, `internal/admin/user_delete.go`:
- Snapshot read outside any tx: datasets :222-233, documents by `created_by` :234 and by `kb_id IN` :241-245 (`loadUserDeletionData`, called :130).
- Leases only the snapshot docs: `guardForkDocuments` targets built from `data.documents` :570-575 (profiled datasets only).
- Row tx (`deleteDatabaseRows`, :849; tx opened :166-168): task ids by plain (non-locking) read `data.ingestionTasks(...).Pluck("id", &ingestionTaskIDs)` :944, then `lockDeletedTasks` :1082 locks **those task ids only** (`clause.Locking UPDATE ... Where("id IN ?", taskIDs...)` :813-814) and refuses RUNNING/STOPPING among them. Documents deleted by snapshot id: `removeIDs("documents", &entity.Document{}, "id", data.documentIDs)` :1070. Datasets by id :1164. Fork profiles by kb_id :1199.
- No `kb_id`-scoped locking read of `document` and no `ErrDatasetChanged`-style recheck anywhere in user_delete.go. Every `clause.Locking` in the file: :813 (ingestion tasks by id, UPDATE), :1222 (range-ledger rows, SHARE), :1349 (files, UPDATE), :1374 (file commits, UPDATE): none on `document`. `Document{}` appears only at :234, :244, :322, :1070; `ErrDatasetChanged` is used only in crud.go and tests.
- Post-commit drop: `data.dropDatasetVisionAfterDelete(ctx, docEngine)` :175 -> `forkrun.DropDatasetVisionCollections` per dataset :612-623. Its comment :610-611 already says: "A document inserted after the deletion read is not leased, so its run can still create a collection after the listing (recorded residual)."

### 2.2 The race and what guards it
Conflict to note: sol r1 (u6_sol_r1_findings.md:28, VERIFIED) says the gateway "admits the vision `PUT` and forwards it without a row check", and the code comment user_delete.go:610-611 says the late run "can still create a collection after the listing". Both are right that no document/dataset row is checked; but the create IS gated by a fork-profile row write (below), which narrows the window to before the profile delete commits. Neither record mentions that gate.
Creator path: the ingest index call's gateway route `PUT /collections/{name}` with `visionCheck: checkVisionCreate`, `visionSettings: true` (`internal/ingestion/forkindex/gateway.go:660-661`); journal + forward after `settings()` passes (gateway.go:998-1006). Enrichment attempts use the same gateway (`forkrun/enrich.go:356`). A visual-graph attempt is refused this route (gateway.go:435-437).

Guards found (all read @ 1b6a53308):
- Dispatch (gateway.go:904-934): a request to `g.attempt.VisionCollection` sets `vision = true` (:908-909) and uses `matched.visionCheck` (:930-931); for the create route that is `checkVisionCreate` with `visionSettings: true` (:660-661), so `settings()` (:960-978) runs before the forward (:998-1000).
- Other server-side creators: `git grep` over non-test `internal/**/*.go` for `CreateVisionCollection|EnsureVisionCollection|create_vision_idx|CreateCollection(`: `qdrant.Client.CreateVisionCollection` (engine/qdrant/connector.go:307, interface vision.go:15) has **no non-test caller**; the only other creator is the operator-run lab importer (`forkquery/labdata/importer.go:1090`). So the gateway create route is the only server-side vision-collection creator (by that grep; INFERRED that the pattern list is exhaustive).
- `settings()` -> `checkVisionSettings` (visiongateway.go:233-250) -> `visionSettingsGate` (forkrun/sidecar.go:548-568): collection absent -> `vision.Record(snapshot)` -> `RecordVisionSettings` (runner.go:1061-1063, store.go:105-107) -> `ForkProfileDAO.SetVisionSettings` (dao/fork_profile.go:68-81): `UPDATE fork_dataset_profile ... WHERE kb_id = ?`, **RowsAffected 0 -> error "dataset %s has no fork profile"** (:77-79; pinned dao/fork_profile_test.go:95-96). A plain error becomes a backendError -> 502, not forwarded (visiongateway.go:246-247, gateway.go:968-975). So once the user-delete tx that deletes the profile row (user_delete.go:1199) has committed, a vision create is refused. Collection present -> `Recorded` -> `GetVisionSettings` on the gone profile (error) -> refused too.
- Settings fence: every index call compares the run's settings generation with the dataset's current one under the tenant lock, before the gateway exists (`ErrSettingsChanged`, sidecar.go:124-129; `SettingsGeneration` errors on a missing profile, dao/fork_profile.go:85-95). This also stops index calls that *start* after the commit.
- `vision_generation`: the attempt carries the generation its run read (gateway.go:119-122) and the collection name is derived from it (runner.go:1042); `DropDatasetVisionCollections` drops every owned generation (purge.go:349-381). The generation does not fence a create against a delete.
- Locks: `DropDatasetVisionCollections` (purge.go:357-381) takes no tenant index lock and no run lease; the late doc's run holds its own run lease and the tenant lock `forkindex_ragflow_<t>` (sidecar.go:76-79, :112-117), neither of which the user delete takes for a non-snapshot document.
- Task check: a late doc's task seen RUNNING by the tx's read at :944 refuses the delete (:813-814 lock + IsRunningOrStopping). A task created or started after that read is not seen.

Concrete window (INFERRED from the code above, not reproduced): a document is inserted into one of the user's datasets after the snapshot read (:234/:244) and its task is not RUNNING/STOPPING when the tx reads the task ids (:944): it is created or starts after that read. Its index call passes the settings fence and its gateway's `SetVisionSettings` UPDATE commits while the profile row still exists (before the user tx's profile delete at :1199 commits); the Qdrant `PUT /collections/...` is then forwarded after the user tx commits and after `DropDatasetVisionCollections` listed the collections (:175 -> purge.go:362). Precondition: the collection of the run's generation must be absent when the gate fires (else the gate checks `Recorded` instead and no create is sent; a later upsert into a dropped collection does not recreate it, INFERRED from Qdrant semantics). Result: a per-dataset vision collection (and its points) of a deleted dataset stays orphaned; no later delete sees it (purge.go:355-356). After the commit nothing can create it (SetVisionSettings refuses), so the window is "record committed before the profile delete, PUT after the post-commit listing": narrow. Neither the settings fence nor `vision_generation` closes it. Side effect in the same window: the late document's row is not deleted (deleted by snapshot id :1070), so it survives under a deleted dataset (the Go twin of prod RC-286; RC-286 says "Lab: not checked").

### 2.3 Prod
- Prod user delete = `delete_user_data`, `vision_sidecar/vendor/api/db/joint_services/user_account_service.py:155-311` @ 1b6a53308 (byte-identical to `/home/jo/rf/ragflow_p1/api/db/joint_services/user_account_service.py` at HEAD 85add0133; last commit on that file 8da920188).
- It never touches vision: owned-tenant step deletes buckets :179-181, doc rows :192, task rows :194, files :198, text chunks `docStoreConn.delete({"kb_id": kb_ids}, search.index_name(tenant_id), kb_ids)` :204, kb rows :206; joined-tenant step deletes text chunks by doc_id :271, tasks :281, docs :284, metadata :286-290. `grep -i vision` on the file: only the tenant-defaults dict :70-75. `qdrant_conn.delete` (vendor `rag/utils/qdrant_conn.py:2022`) works on the named text collection only (INFERRED from its signature/body grep; no vision branch in it).
- Prod drops vision collections only on **dataset** delete: `_drop_dataset_vision_collections` (vendor `api/apps/services/dataset_api_service.py:577`, called :701).
- No locking or late-document recheck in prod user delete either (no transaction around the steps; each service call commits on its own) -> prod's late-document row orphan is RC-286.
- Only caller of `delete_user_data`: admin `UserManager.delete_user` (`/home/jo/rf/ragflow_p1/admin/server/services.py:99-108`, same in vendor `admin/server/services.py:108`), which just returns it: no vision cleanup around the call.
- => Prod does not have U6-01 as such; it has a superset: a user delete leaves **every** per-dataset vision collection (and legacy-collection vision points) of the deleted user's datasets orphaned, late document or not (INFERRED from absence of any vision call; not run). Not found in the register (grep of the register for `delete_user_data`/`user_account_service` and "user delete"+"vision" finds RC-152/RC-177/RC-290/RC-321 and RC-479 only, none about prod user delete's vision data).

### 2.4 Existing register entries (`/home/jo/rf/ragflow_go/docs/develop/production_bug_register.md`, main checkout, branch spike/go-qdrant-rc1)
- RC-432 :7441-7454: **dataset** delete only; `DropDatasetVision` before the in-tx late-document recheck; Lab C provisional. Its "Where" is crud.go (old lines). Not user delete; and since U6/D7 moved the drop after the commit, its premise (drop before the recheck) is what U6 changes (U6 status of RC-432 not verified here).
- RC-479 :8312-8350: vision writers outside the tenant lock. :8320 "User delete has the same shape (`admin/user_delete.go:455,471,541-542,578`)". :8339-8341 "Dataset and user delete: UNSAFE, narrow. A document created after the delete read its list can end DONE with its vision points dropped; the delete then refuses with `ErrDatasetChanged`. Fix (plan D7): list and drop every owned generation after the row transaction, inside the guard". :8350 "Class B in P-RC267 for the delete half". This covers the *drop-before-commit* direction (a late document's points dropped under a refused delete), and its `ErrDatasetChanged` refusal exists only for dataset delete. It does **not** describe the opposite U6-01 direction (a late document *recreating* a collection after the post-commit drop on user delete), nor that user delete has no late-document recheck.
- RC-172 :4277-4309: dataset delete late document (lab fixed 2026-11-27); :4291-4292 lists "the admin user delete (sol r2 R2-4)" among "Accepted inverses" (lock-order inverses), not as a covered race.
- RC-286 :5749-5751: prod (fork) user delete races a link/upload, so the document survives under a missing dataset; "Lab: not checked". Row-orphan half of the same late-document window; no vision.
- Grep `DropDatasetVision`: :7445, :7454 (RC-432), :8317 (RC-479). Grep "late document": :4296, :4308 (RC-172), :7445, :7454 (RC-432). 
- Extra sweep: raw case-insensitive `grep -n -i "U6-01|user.delete|DeleteUser|recreat"` over the whole register: no `U6-01` hit; "recreat" hits are unrelated (RC-60 VLM hash :2440, deploy recreates, RC-172 G-4 folder recreation :4306); after :8350 only :9404 (probe-error callers) and :10664 (connector rebuild), both unrelated.
- Verdict: **no existing entry covers U6-01.** Closest: RC-479 (delete half, B in P-RC267, whose "user delete" claim U6-01 qualifies per u6_sol_r1_findings.md:29) and RC-286 (prod row orphan, lab not checked). A new entry would naturally reference RC-479, RC-432, RC-172 and RC-286, and record the prod-side gap (no vision cleanup at all in prod user delete) either inside it or as its own prod entry.
