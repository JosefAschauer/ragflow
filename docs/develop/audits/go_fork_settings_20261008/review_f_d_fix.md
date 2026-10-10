# Review of the F-d fix round (commit cef5e141a)

Reviewer: codex gpt-6.1-sol (profile: default), each finding re-verified against the code; findings 1, 2 and 4-6
added by the in-model verification pass (Codex reported only finding 3). Codex ran with `-s read-only`. The working tree
was unchanged after the run; the only difference in `git status` was `review_round8.md`, which another session had
committed in the meantime (e07137b3f).

Scope: `git show cef5e141a` (22 files), record `review_f_d.md` "## Fix round" including "Not fixed / open" (open
items are not re-reported). Contract: `gate_f_plan_v2*.md`, L18 in `docs/develop/go_lab_rebase_prompt.md`; fork
`/home/jo/rf/ragflow_p1` read only (`api/utils/validation_utils.py` `UpdateDocumentReq`/`Base` (`strict=True`),
`api/apps/restful_apis/document_api.py` PATCH route). Nothing was built or run.

## Findings

| # | Severity | File:Line | Issue | Failure scenario | Fix | Status |
|---|---|---|---|---|---|---|
| 1 | Medium | `internal/dao/connector.go:348-357` (`RebuildConnector`) | A writer of two ranked tables still takes them in the inverted order fork_document_config → document → knowledgebase. L18 (go_lab_rebase_prompt.md, "Lock order") and the commit claim one order for every writer and list the writers; this one is not listed, not fixed and not in "open". | Connector rebuild on a fork dataset: tx A `DELETE fork_document_config WHERE doc_id IN (d1..)` (X on d1) and then waits on `DELETE document WHERE id IN (d1..)`. Meanwhile a single document delete of d1 (`deleteDocRecordWithCounters`, tx B) holds document d1 and the knowledgebase row and waits on fork_document_config d1, which A holds. InnoDB aborts one with 1213. A dataset delete of the same dataset (document rows → kb → … → `fork_document_config WHERE kb_id`) forms the same cycle. | Move `DeleteDocumentConfigs` after the knowledgebase counter update (document → kb → document configs, as `deleteDocRecordWithCounters` now does); add `RebuildConnector` to L18's writer list and a `locktest.Record` pin. | Order VERIFIED (code read; `git log -L` puts the line in c1d6ce142, so it predates this commit); deadlock SUSPECTED (InnoDB record-lock reasoning, not reproduced) |
| 2 | Low | `internal/dao/migration.go:912-929` (`requireForkSettingsBackfill`), `database.go:293-295` | A server start on a database without profiles neither refuses nor records the marker, so "runs once" depends on when the first profile appears. | A database migrated by a build older than cef5e141a, with no fork profiles yet (or an ingestor-only container that never migrates): the new `--api` starts (no profiles), and qdrant datasets are created (create stores `llm_id: ""` when the owner tenant has no default, `forksettings/create.go:22-23`). On the next restart every server mode refuses (`compose.go-app.yml` has `restart: "no"` and no migrate step), and the `--migrate` the error asks for runs the "one-time" backfill over configs written after Gate F: `llm_id ""` becomes the tenant's current default. That contradicts L18's "a config stored later … is never completed again". Once F-e stores `raptor: {}` as sent, this path re-opens review_f_d finding 2 in full. | (A, recommended) Make the check unconditional: no marker means refuse, whatever the profiles. That matches the operator's migrate-first rule for every mode, and the marker is written only by `--migrate`. (B) A server start that finds zero profiles writes the marker itself: there is nothing to backfill, and every later profile is either Go's completed create or an import that L18 leaves as production stores it. B adds a second writer of migration state. Pin: a server start with no profiles and no marker → refused (or marker present), then a profile with `llm_id: ""` survives a later `--migrate`. | VERIFIED (code path; the trigger needs a pre-cef5e141a migration with zero profiles) |
| 3 | Low | `internal/service/document/lock_order_mysql_integration_test.go:113-123` | The rendezvous counts every lock wait on the server (`SELECT COUNT(*) FROM performance_schema.data_lock_waits`) and does not check that the waiter is this test's dataset delete on the knowledgebase row. | When `FORKQUERY_TEST_MYSQL_DSN` points at a server that has any other blocked transaction, `waiting` is true at once and the upload is released before the delete reaches the knowledgebase row. The delete then runs alone, so even the reverted F01 order passes. The recorded run used a throwaway server, so it is not affected. | Join `data_lock_waits` to `data_locks` and filter on `OBJECT_SCHEMA = 'forksettings_lock_it'` and `OBJECT_NAME = 'knowledgebase'` for the requesting lock. | VERIFIED (code); false pass not reproduced |
| 4 | Low | `internal/dao/fork_settings_test.go:587-688` (`forkDocumentConfigCreators`) | The one-creator scan misses slice literals with elided element types and `make`. In `[]entity.ForkDocumentConfig{{DocID: id}}` the element `CompositeLit.Type` is nil and the array literal's type is an `ArrayType`, so neither literal rule fires. The `ValueSpec` rule only sees `var`, not `:=`. | `rows := []entity.ForkDocumentConfig{{DocID: id, KbID: kb}}; tx.Create(&rows)` (also `[]*entity.ForkDocumentConfig{{…}}` and `rows := make([]entity.ForkDocumentConfig, n)`) creates partial rows, and both `TestForkDocumentConfigHasOneCreator` and `TestForkDocumentConfigCreatorScan` stay green. The pin's claim, "no code path creates a partial row", is wider than what it enforces. | Flag a composite literal whose type is an array, slice or map with the entity as element and any `Elts`. Flag `make` of such a type. Add the three snippets to `TestForkDocumentConfigCreatorScan`. | VERIFIED (go/ast semantics: elided element types are nil) |
| 5 | Low | `internal/service/document/document_dataset_update.go:662-725` (`fieldErrors`) | `UpdateDocumentReq`'s `max_length=65535` on `name`, `chunk_method` and `pipeline_id` is not modelled, and it is not among the recorded open parity limits. | PATCH `{"chunk_method": "<70000 x a>"}`: the fork answers `Field: <chunk_method> - Message: <String should have at most 65535 characters> - Value: <…>`. Go answers ``Field: <chunk_method> - Message: <`chunk_method` aaa… doesn't exist> …``. For a name that long the fork gives the max_length line with `RetCode.DATA_ERROR` (102), and Go gives `File name must be 255 bytes or less.` with `CodeArgumentError` (101, `common/error_code.go:28`). In a multi-field body the line is missing from the join. | Add a `max_length` check (rune count > 65535) ahead of the field's validator for these three fields, or list it with the other parity limits that F-e takes over. | VERIFIED (fork `validation_utils.py:694-696`; Go has no 65535 check under `internal/service/document` or the handler) |
| 6 | Low | `internal/dao/locktest/locktest.go:19,87`; `internal/service/dataset/crud_delete_lockorder_test.go:20-43` | Public surface and pin coverage. `Rank` and `Sequence` are exported but used only inside the package (AGENTS.md: keep exports only when needed). The dataset-delete pin has no document row, so it pins knowledgebase → fork rows but not document → knowledgebase in `deleteDataset`. | Moving `Delete(&entity.Document{})` below the knowledgebase delete in `deleteDataset` (the order finding 1's deviation depends on) passes `TestDeleteDatasetFollowsTheL18LockOrder`. | Unexport `rank`/`sequence`. Insert one document (with its config row) in the pin and expect `document, knowledgebase, fork_dataset_profile, fork_object_inventory, fork_document_config`. | VERIFIED (grep: no external `locktest.Rank`/`.Sequence()` use; pin fixture read) |

## Verified clean

- **Lock order of the listed writers.** `InsertDocument` (`document_crud.go:395-417`): new document row → kb `doc_num` → profile `FOR UPDATE` → new config.
  - `deleteDocRecordWithCounters` (`:529-551`): document → kb → config.
  - `deleteDataset` (`crud.go:470-517`): document rows → kb → `DeleteByDataset` (profile → inventory → configs).
  - Admin `deleteDatabaseRows` (`user_delete.go:706-802`): documents → owned kb deletes → joined counters in sorted id order → profiles → inventory → configs. `removeIDs` uses gorm `Delete`, so the recorder sees it.
  - Backfill: profile `FOR UPDATE` first, then plain reads, `UpdateConfig` and config inserts. That is a subsequence of the order.
  - Range deletes `WHERE kb_id = ?` on `fork_object_inventory` and `fork_document_config` use their `kb_id` secondary indexes (`entity/fork_profile.go:38,52`). They are the deleting transaction's last ranked statements, so their next-key and gap locks can block an insert into a neighbouring dataset but cannot close a cycle.
  - `forkrun` purge and inventory inserts touch one ranked table each.
  - Labdata importer: phase 1 is one transaction that inserts only new rows (kb → profile → documents → configs per dataset, so the table order is interleaved). Rollback is per-row autocommit deletes. No cycle with live writers; this is a deviation from L18's wording, not a defect.
  - No `t.Parallel` in any test that calls `locktest.Record`, so the callbacks on the shared `*gorm.DB` do not record each other's statements.
- **MySQL pin mechanics.** The upload pauses inside its transaction after the kb update, and the delete lists no documents. With the fixed order the delete waits on the kb row and both succeed. With F01 it holds the profile and deadlocks. The weakness is only finding 3.
- **Backfill marker.**
  - `system_settings.name` is the primary key, so the `OnConflict(name)` upsert works.
  - The marker is written after the loop and is not atomic with the per-dataset transactions. After a crash, the re-run applies `DatasetParserConfig` to its own output. By the merge rule (`forksettings/parser_config.go:164-183`: defaults under the stored values, stored wins), a completed config is unchanged; `llm_id` is refilled only if it is still empty and the tenant set a default between the crash and the re-run. Servers stay gated meanwhile.
  - A concurrent second migrator is serialized per dataset by the profile lock, and its consistent reads start after the lock (a locking read assigns no read view).
  - Skipped datasets (undecodable, gone, no defaults) stay unbackfilled after the marker, as recorded.
  - A labdata import after the marker keeps production's profile and writes every document's config row. L18 records this ("stays as production stores it").
- **PATCH type errors never reach persistence.** `UnmarshalJSON` records each model field's `UnmarshalTypeError`, drops that key before the struct decode, and `fieldErrors` emits the type line for every present field with a type error. `validateDatasetDocumentUpdate` runs it before any write, and before `validateDocumentName(*req.Name)` dereferences the name.
  - `Base` is `strict=True` (`validation_utils.py:352`, inherited by `UpdateDocumentReq`), so Go's "type error" for `true`, `1.5` or `"1"` into an int field matches pydantic strict.
  - The handler no longer validates `parser_config`. The service does it for every caller, after the ownership checks, which is the fork's order (`document_api.py:280-298`).
- **naive → general.** `storedParserID` translates only under a held fork lease (fork documents), on both the `parse_type` and `chunk_method` paths, and on both sides of the change check. `BuiltinParserAliases` maps only `naive → general`. Plain datasets keep `naive`.
- **Projection fallback.** On a lookup error the handler logs and answers the committed, unprojected document.

## Notes (not findings)

- The lab launcher is `docker/compose.go-app.yml`. It runs `--api`, `--ingestor` and `--admin --init-superuser` with `restart: "no"` and has no migrate service. L18's "Both launchers run `--migrate` before any server mode" refers to `entrypoint-go.sh` and `launch_backend_service.sh`. The lab database holds imported fork profiles (plan v2.2 counted 24 at planning time; not re-counted here) and cannot hold the marker, which is new in this commit. All three containers will therefore exit at start until a one-off `--migrate` run of this build. The operator accepted migrate-first; the ledger or the compose header should state the step.
- Pre-existing, outside this diff, and not made worse:
  - `validateDatasetParserConfig` returns nil for the whole config when any key contains `:` (`helpers.go:216-219`), so a PATCH `parser_config` with such a key skips all value checks. This is covered by the open item "Go validator keeps unknown keys", and F-e routes fork datasets through the fork validator.
  - Its `intBounds` and `raptor` bounds loops iterate Go maps, so which first error is reported varies between runs when two bounds fail. This is part of the open item "reports only its first error".

## Tests touched

`user_delete_lockorder_test.go`, `crud_delete_lockorder_test.go`, `fork_snapshot_test.go`, `fork_settings_test.go`,
`document_dataset_update_r7_test.go`, `document_parser_alias_test.go`, `document_test.go` (handler),
`lock_order_mysql_integration_test.go` (`integration` tag, correct tier). Not run in this review (read-only brief).

## Verdict

SHIP WITH FIXES. Fix 1 (move one call in `RebuildConnector`, add it to L18 and pin it) before relying on the
"every writer" claim. 2-6 are Low: 2 should be closed before F-e starts writing profiles, and 3-6 are pin and
surface hardening.

## Fix round 9

Uncommitted, on 06fe4661c. Every finding was re-verified against the code first; all six hold. Tests through the
pinned builder (`builder-test.sh`, `build.sh --test`), the MySQL pin through `builder-test-mysql.sh` (a throwaway
MySQL 8.4.5 container on an internal network, removed afterwards; nothing of the lab stack touched), vet through
`builder-vet.sh` (plain and `-tags integration`), gofmt clean. Mutations in place with scratchpad backups
(`r9/mutate.py`, `r9/it_mut.py`), every file restored and `cmp`-checked. Scripted edits: the `locktest` rename
(finding 6) and the new test appended to `document_dataset_update_r7_test.go` by a shell heredoc; everything else
by exact-match Edit.

| # | Change | Pin | Mutation | Evidence |
|---|---|---|---|---|
| 1 | `ConnectorDAO.RebuildConnector` (`internal/dao/connector.go`) deletes the old documents' rows, updates the knowledgebase counters, then deletes their `fork_document_config` rows (was configs first). L18 lists it among the writers, and among the rows' removers. | New `TestRebuildConnectorFollowsTheL18LockOrder` (`internal/dao/connector_lockorder_test.go`, `locktest.Record`): sequence `document, knowledgebase, fork_document_config`, both tables empty for the rebuilt documents. | Config delete moved back ahead of the document delete: KILLED (`locked tables in order [fork_document_config document knowledgebase]`); a second copy inserted there with the later one kept: KILLED too. | Code read; deadlock not reproduced on MySQL (as in the review). Sweep below. |
| 2 | Operator option A: `requireForkSettingsBackfill` refuses any database without the marker; the profile short-circuit is gone. `--migrate` on an empty database writes the marker: AutoMigrate creates both fork tables before `migrateForkSettingsBackfill` runs, the profile list is empty, and the marker is written after the (empty) loop. | `TestServerStartRequiresTheForkSettingsBackfill` now expects the refusal with no profiles and no marker (it asserted the opposite); new `TestMigrateOnAnEmptyDatabaseRecordsTheBackfill`: marker present after migrating an empty database, server start allowed, then a profile stored as `{"llm_id":""}` survives a second migrate byte for byte. | Short-circuit restored: KILLED (`no profiles, no marker: err = <nil>`). Migrate returning before the marker when there are no profiles: KILLED (`marker after --migrate on an empty database = false`). | Consequences, not acted on: the lab launcher `docker/compose.go-app.yml` runs the server binary directly (`Dockerfile.go-lab-app` ENTRYPOINT) with no migrate step, so its three services refuse at their next start until a one-off `--migrate` of this build (not run: no lab writes); the manual-tier `forkrun/vision_replay_manual_test.go:306` calls `InitDB(ctx, false)` and needs the marker on its database too. f_d_report.md "Not verified / open" corrected (it said the next lab start migrates). |
| 3 | The MySQL pin's rendezvous counts `data_lock_waits` joined to `data_locks` on `REQUESTING_ENGINE_LOCK_ID`, filtered to `OBJECT_SCHEMA = 'forksettings_lock_it'` and `OBJECT_NAME = 'knowledgebase'`. | `TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL` (integration): PASS (0.32s) on the throwaway MySQL. | Filter on `fork_dataset_profile`: KILLED (`never waited`; innodb_trx shows the delete in LOCK WAIT on `knowledgebase`). The review's false pass reproduced and closed: deleteDataset back to the F01 order (fork rows before the kb row) plus an unrelated blocked transaction in a second database, with the old unfiltered count: PASS (the defect); same with the new filter: KILLED (`upload = … Error 1213 (40001): Deadlock found`). | `r9/it1.log`, `r9/mut/A3_*.log`. |
| 4 | `forkDocumentConfigCreators` flags a slice, array or map literal whose element (or map value) is the entity or a pointer to it, empty or not (its elements elide their type); `make` and `new` of such a type; a `var` of such a type (the `:=` case is the literal or `make` on its right). | `TestForkDocumentConfigCreatorScan` gains: elided slice literal, elided pointer-slice literal, elided map literal, empty slice in a `:=` variable, `make`, slice variable, `new` of a slice (creators), and a `[]interface{}{entity.ForkDocumentConfig{}}` model list (admitted). `TestForkDocumentConfigHasOneCreator` stays green on `internal/` (no such use exists). | Container-literal rule removed: KILLED (4 rows). `make` rule removed: KILLED. Container-variable rule removed: KILLED. | — |
| 5 | (= review_round7 N3.) `fieldErrors` checks `max_length=65535` on `name`, `chunk_method` and `pipeline_id` in code points (`utf8.RuneCountInString` of the decoded value), ahead of the field's other checks, and skips `chunk_method`'s "doesn't exist" check when it fails (pydantic runs the constraint before the `mode="after"` validator). Message `String should have at most 65535 characters`, the Value the 128-character cut of str(), code 102. | New `TestUpdateDatasetDocumentMaxLengthIsTheForks`: 65536 × `a` for each field, 65536 × `é` and × `😀`, the 65535-long unknown `chunk_method` (the validator's line), a five-field body in the model's order, all with code 102; 65535 × `a`/`é`/`😀` name and 65535 × `a` pipeline id give no field error. | Check removed: KILLED. Bytes instead of code points: KILLED (the `é`/`😀` rows at the bound). Validator not skipped: KILLED. | Production's texts: probe on ragflow_test's interpreter (`-I` from stdin, nothing copied; `UpdateDocumentReq(**req)` + `format_validation_error_message`), `r9/probe/probe_maxlen.{py,out}`; every expected string of the pin was compared to the probe output (all equal). The fork's route does nothing between the null-name check and the model (`document_api.py:278-296`). |
| 6 | `locktest.Rank`/`Sequence` are `rank`/`sequence` (scripted rename: one Python exact-match replacement per occurrence, each asserted to match once). The dataset-delete pin inserts a document with its config row and inventory and expects `document, knowledgebase, fork_dataset_profile, fork_object_inventory, fork_document_config`; the fork run lease and purger are faked (free lease, no-op purge). | `TestDeleteDatasetFollowsTheL18LockOrder`. | The document delete moved below the knowledgebase delete in `deleteDataset`: KILLED. | grep: no use of `locktest.Rank`/`.Sequence()` outside the package. |

Writer sweep for finding 1 (every Create/Update/Delete/Exec/locking read on `document`, `knowledgebase`,
`fork_dataset_profile`, `fork_object_inventory`, `fork_document_config` outside tests; no raw SQL writes any of them):

- Fork tables: the writers of `ForkProfileDAO` (`Create`, `SetVisionSettings`, `UpdateConfig`,
  `SnapshotDocumentConfig`, `DeleteByDataset`, `DeleteDocumentConfigs`) are called only from L18's listed writers,
  `RebuildConnector`, dataset create (`crud.go:219-229`: new knowledgebase row, then the new profile row, in order; now
  listed), `forkrun/store.go:87` (`RecordVisionSettings`, one autocommit profile update) and the labdata importer
  (recorded deviation, insert-only). `forkrun/store.go:64` (`RecordObject`) and `forkrun/purge.go:125` touch only the
  inventory (plus the unranked `task`).
- `document` then `knowledgebase` in one transaction, in order: `ApplyDocCounts` (`document_crud.go:164-200`,
  document `FOR UPDATE` first), `clearDocumentAndKBCountersForRerun` (`document_parse.go:290`),
  `decrementDocumentAndKBCountersForReparse` (`document_parse.go:628`), `incrementChunkStats`/`decrementChunkStats`
  (`chunk/chunk.go:1718,1753`), `resetDocumentForRun` (`ingestion_task_service.go:284`). None takes a fork row, so
  none can close a cycle with the listed writers.
- One ranked table only: `UpdateDataset` (`dataset/update.go:176`, knowledgebase `FOR UPDATE` and update; connectors
  are unranked), `ingestion_task_service.go:797` (document `FOR UPDATE`, then the unranked ingestion task and log),
  `dataset/metadata.go:164` and `kb.go:118/124` (single autocommit knowledgebase updates).
- No caller found (dead, not removed): `KnowledgebaseDAO.AtomicIncreaseDocNumByID`, `DecreaseDocumentNum`,
  `DeleteByTenantID`; `DocumentDAO.Delete`, `DeleteByTenantID`.

Commands (last lines): `builder-test.sh ./internal/dao/... ./internal/engine/infinity/... ./internal/admin/...
./internal/service/dataset/... -count=1` -> `ok` for dao, engine/infinity, admin, service/dataset;
`builder-test.sh ./internal/service/ ./internal/service/document/ -count=1` -> `ok` for both;
`builder-test-mysql.sh ./internal/service/document/ -run TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL -count=1 -v`
-> `--- PASS … (0.32s)`, `ok ragflow/internal/service/document`; `builder-vet.sh` over the touched packages and with
`-tags integration` over `service/document`, `dao`, `service/dataset`: exit 0, no output; gofmt -l: no files;
`builder-test.sh ./internal/... -count=1` -> 130 `ok`, no `FAIL`, exit 0 (`r9/full.log`). After it, the test-only
`updateDatasetDocumentBody` became a call of the new `updateDatasetDocumentBodyCode` (one helper):
`builder-test.sh ./internal/service/document/ ./internal/dao/ -count=1` -> `ok` for both, vet and gofmt clean.

Found, not fixed: a JSON lone surrogate (`"\ud800"`) in `name`/`chunk_method`/`pipeline_id` is a pydantic error in the
fork (`Input should be a valid string, unable to parse raw data as a unicode string`, probed); Go's decoder turns it
into U+FFFD and accepts it. `ValidationValue` counts runes of the WTF-8 text `pyInput` keeps, so a Value holding a lone
surrogate is cut at a different place than Python's (both outside max_length).
