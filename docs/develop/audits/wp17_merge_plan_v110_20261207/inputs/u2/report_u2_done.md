# U2 DONE check (lead, 2026-12-08)

**Scope:** worktree `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110` at HEAD `72032afa8`, with
`git merge --no-commit --no-ff v1.1.0` in progress. Nothing is committed: the merge commit is U3's.

## Commands run by the lead, and their results
- `git diff --name-only --diff-filter=U | wc -l` gave **0**. `git ls-files -u | wc -l` gave **0**.
- The marker grep `^(<<<<<<<|\|\|\|\|\|\|\||>>>>>>>)( |$)` over every staged A/M/R file (3,336 files) found **no
  file**. A bare `^=======$` found **no line**.
- `git diff --cached --check` returned **rc 0**.
- `checklist.tsv`: 117 rows, 0 empty statuses. 114 are `resolved`, 2 are `git rm`, and 1 is `kept-HEAD`. The
  modify/delete statuses are not uniform; see "Non-content paths" below.
- `codegraph init /home/jo/rf/ragflow_go-wp17` was re-run with the markers gone (rc 0). The worktree index is current.

## Layer reports
`report_layer1.md`, `report_layer2.md`, `report_layer3.md`, `report_layer4a.md`, `report_layer4b.md`,
`report_layer5a.md`, `report_layer5b.md`, `report_layer6.md` and `report_layer7.md`. Each lists:
- its resolutions;
- the decisions the lead accepted without a ruling;
- the edits outside the hunks, which `rerere` does not record;
- its U3 items.

## Safety of the uncommitted state
- Every resolution is staged, and `git rerere` recorded the hunk resolutions.
- **The edits outside the hunks exist only in the index.** They include the G1-a hook, the G1-b lock, the DZ sweep,
  the DC helpers, the user-delete pre-stage, the D3b web files and others.
- A `git merge --abort`, `reset` or `checkout` loses them. **U3 must not run any of these.** Commit the merge as
  soon as U3's build is green, or earlier as a WIP merge commit if U3 needs a checkpoint.

## Not verified by U2
- **Nothing is compiled or tested.** That is by design: U2 resolves markers only. The only checks were the gofmt parse
  on the Go files and the reads.
- The new pins written during U2 have not been run or mutation-checked:
  - `TestChatChannelRESTStreamDropsThinking`;
  - `TestRemoveDroppedChunksKeepsForkProfileRows`;
  - the version-history RC-192 rewrite.
- The ruling changes made in U2:
  - the D6 config-test override was corrected to the res imports;
  - layer 6: `ServerTypeStandalone` joins `checkForkMode` (U3);
  - layer 4b: the `document_dataset_update_test.go` rows go to the tag's when L34 lands (U3).

## Recovery point
- `refs/wp17/u2-snapshot` = `0a16d9d0f` was made with `git write-tree` + `commit-tree` (parents `72032afa8` and
  `v1.1.0`). It is **not** the merge commit, and HEAD, the index and `MERGE_HEAD` are unchanged.
- `git diff --cached --quiet 0a16d9d0f` returns rc 0, and `MERGE_HEAD` is present.
- If the index is ever lost: `git read-tree 0a16d9d0f` restores the resolved tree. Re-create the merge state with
  `git merge --no-commit --no-ff v1.1.0` on a clean HEAD, then `git checkout 0a16d9d0f -- .` plus the deletions.
- **Audit of the out-of-hunk edits:** `git show --remerge-diff --name-only 0a16d9d0f` lists 143 files. 34 of them are
  outside the 117 conflicted paths, and **every one is named in a layer report**:
  - layer 2: `dao/fork_steps.go`, `dao/migration.go`, `dao/model_type_layout_migration.go`,
    `engine/backends_default.go`, `migration/{fork_steps,lock,runner}.go`;
  - layer 3: `chat_channel_{context,rest,rest_test}.go`;
  - layer 5a: `ingestion/service/{fork_document,fork_document_test,forkmode_off_test}.go`;
  - layer 6: `cmd/fork_mode.go`, `internal/syncer/server.go`;
  - layer 7: `excel-to-html-form-field.tsx` + 18 locales.

  No undeclared file.

## Non-content paths (the 11 modify/delete paths and the rename cluster), against the index
- **Kept as HEAD, `git add`, byte-identical:** `entity/file_commit.go`, `handler/file_commit{,_test}.go` and
  `service/file/file_commit{,_authorization_test,_delete_test}.go` (6 paths, D1). The checklist shows `resolved` or
  `kept-HEAD` for these.
- **`git rm` (take the deletion):** `dao/mysql_session{,_test}.go`, `docker/launch_backend_service.sh`,
  `internal/server/syncer/server.go`, `web/.../edit-next/utils.test.ts` (5 paths).
- **Take-tag + `git add`:** `compilation-template-group/utils.test.ts`, `settings-form-container.tsx`.

The checklist's status column is not uniform for these; this list is authoritative.

## §4 C-row status after U2 (binding on U3: never re-apply a "done" row)
| Row | Status | What is left for U3 |
|---|---|---|
| C1 | open | the `datasetOwner` check before `checkDocumentGraphWrite` (P-M1) |
| C2 | partial @6 | `parseArgsFrom` re-seated. Left: the per-command help pin, `fork_abstain_test.go` `HelpFlag *bool`, `TestReportArgsError` (kingpin texts), `ServerTypeStandalone` in `checkForkMode` + pin |
| C3 | done @6 | — |
| C4 | open | `fork_mode_wiring_test.go`, `knowledge_compile_wiring_test.go` → `runServer` |
| C5 | done @2/@6 | Readiness lives in `NeedsMigration` via `forkStepsReady`. Pins left. |
| C6 | open | `vision_replay_manual_test.go:315` |
| C7 | done @5a | — |
| C8 | open | `compose.go-app.yml:182` drops `--init-superuser` |
| C9 | done @4b | `moveEntryRecursive` deleted. Confirm at compile. |
| C10 | partial | `file_delete.go` kept the lab form (@4b). **Verify `user_delete.go` h5** (layer 3 dropped the document-object `ObjectExists` probe per res + L104). Read HEAD's `TestDeleteUserStopsOnStorageCheckError` and RC-507 to see which probe C10 protects, and restore it if it guards more than a `Remove`. |
| C11 | done @2 | Plus the new owner re-check in `mergeDuplicateFoldersTx` (layer-2 item) |
| C12 | open | `kbFileRows` `ownerUserID`; the DK mapped branch, tx { `LockParentFolder` → update } |
| C13 | partial @4b | Lock and lease re-seated. Left: `splitCombinedDocumentMetadataValues` → common; **the `patchDocumentMetadata` lease check** |
| C14 | open | `removeObjectBestEffort` ×2 → `storage.RemoveBlob` |
| C15 | partial @4a/@4b | `chunk.go` and `document_test.go` done. Left: `file_move_unique_test.go`, `file_delete_toctou_test.go` |
| C16 | partial @5b | Call sites done. Left: the helper definition (`dataset.go:369-391`) and `:544` |
| C17 | partial @5a | The call is right. Left: handle the error from `apply` at `fork_document.go:298` |
| C18 | done @5a | — |
| C19 | done @5a | DZ (with sweep), DL, Nack placement. Pins left. |
| C20 | done @5a | Pin left (lease-lost ≠ user stop) |
| C21 | open | the `cleanupPreviewArtifacts` single call in `clearParseResults`; layer-4b D-e double call |
| C22 | done @3 | Confirm at compile. |
| C23 | partial @3 | Guard and RC-352 flags done. Left: `forkBody = nil` on `channel_context` in `handler/chat_session.go` (both calls) |
| C24 | partial @3 | Code moved. Left: the 11 `admin/user_delete_*_test.go` files + fakes → package `service`; the DX-u pins |
| C25 | done @5a | — |
| C26 | open | `feature_gate_test.go:137`, `chunk_image_restore_test.go`, the tag's `ChatCompletions` extra `nil` |
| C27 | done @3 | — |
| C28 | partial @7 | D3b and `model-tree-select` done. Left: the DV literals outside the hunks, `total_datasets`, the `previewHtmlFile` mock, the enrichment pins opening the menu |
| C29 | partial | The guard is not extended (U1). Left: the dataset-detail query keys |
| C30 | **done @4b** | **Do not re-apply:** a second lock on the non-reentrant mutex deadlocks |
| C31 | open | `common.VectorColumnName` at the 4 Qdrant sites |
| C32 | partial @6 | Deleted. Left: reword `errForkSettingsNotBackfilled` |
| C33 | done @6 | — |
| C34 | done @2 | — |
| C35 | partial @1 | `types.go` layout comment done. Left: the `ModelTypeScoring` doc comment `1<<8` → `1<<10`; `model_migration.go:66-67` literals + pin |
| C36 | done @3 | — |
| C37 | open | `chat_fork_test.go:1052` → `PrepareChatChannelCompletion` |
| C38 | open | `crud_delete_projection_test.go` |
| C39 | open | `cleanup_file_key_test.go:40` |
| C40 | open | `deep_read_paging_test.go:140` (drop `"t"`; tenant mapping) |
| C41 | open | `nil_database_guard_test.go:62` |
| C42 | open | compile-driven; `chunkcache.Store.DeleteMany` on the lab kvrocks client |
| C43 | partial @7 | `parsing-status-cell.test.tsx` done. Left: the `dataset/setting/index.test.tsx` mock |
| C44 | partial @7 | Locales done. Left: the types (`IParserConfig` `html4excel`/`task_page_size`, `parser-config-utils.ts`) |
| C45 | open | revert to ^10/^5 (DB) |
| C46 | partial | D1 files kept; database.go models inline (@2); D3b web (@7). Left: `dao/file_commit.go`, `file_commit_page_test.go`, the web wiki-history UI, **the router wiring at `router.go:487`**, D3b Go, the heartbeat lab starter at 4 call sites |
| C47 | U13 | — |
| C48 | U4 | — |

## U3 items not covered by a C-row (deduped from the layer reports)
- **Layer 2:**
  - re-target the lock and migrate tests (listed in `report_layer2.md`), and delete or re-pin
    `migrate_lock_name_test.go`;
  - P-M6c re-target;
  - `file_object_test.go:550` `newAFileFromDataset` arity;
  - `TestMigrateFreshSQLite` against the hook (is glebarez `Nullable()` reported?);
  - `dao/migration.go`'s new pins (a second `--migrate` applies a lab step; the next step stops after the lock is
    lost).
- **Layer 3:**
  - `user_delete_toctou_test.go` (its five existence checks), `user_delete_test.go:~191`;
  - `forkmode_off_test.go:40`;
  - run and mutate `TestChatChannelRESTStreamDropsThinking`;
  - the stale vg1 comment.
- **Layer 4a:**
  - flip `chunk_test.go:1132`;
  - DC tests need `ForkDatasetProfile`;
  - the DC pins and P1-P3;
  - the `markWikiDirty` 5-argument call sites.
- **Layer 4b:**
  - the L34 hunk plus the `document_dataset_update_test.go` tag rows;
  - fix the old signatures (`fork_snapshot_test.go:198`, `add_file_from_kb_lock_test.go:29`,
    `fork_add_file_lock_mysql_integration_test.go:157`, the 2-argument `ApplyDatasetParserConfig` at 5 sites);
  - the DA, DS, D-c and sync-version pins.
- **Layer 5a:** the DZ (a)/(b), DL, C20 and DR pins with mutants; E-e (run the `ingestion/service` package).
- **Layer 6:**
  - `fork_mode_test.go:82` (Chatter, Standalone);
  - delete or retarget `migrateEnrichmentVerdicts`/`checkEnrichmentVerdicts` + `enrichment_verdicts_test.go`.
- **Layer 7:**
  - `document-dialogs.test.tsx` (menu), `document-viewer/index.test.tsx`, `chat-settings-save.test.tsx:48`;
  - re-run the P12/P13 and L75 mutants;
  - oxfmt.
- **U1 items** (handover 07zzzzzzzzz): `vlm` Go emitters and their non-web consumers (`model_service.go:2010,2742`,
  `model_factory.go:511`), the stale comment in `infinity/metadata.go`, the deleted stale-search test's property, and
  the `dropped_lines.py` `splitlines` fix.
- **For U14 (not U3):**
  - **a deferred-refusal row for DC's `available`-only PATCH on fork datasets** (HEAD served it; `SwitchChunks`
    stays);
  - the behaviour changes in plan §8 "U2 done".

## U3 inputs
U3 is PLAN §7 U3 + §4 C-rows + the U3 items of every layer report + the handover's U1/RV-4/U0 items. Consolidated
order for U3:
1. `bash build.sh --go` and fix the compile errors the reports predict, by layer.
2. Package-scoped `--test`.
3. The full unit tier, then every tagged tier with `-run '^$'`, then the MySQL tier for the integration pins.
4. Web: oxfmt, jest, tsc (baseline 66), lint.
5. The help text of each mode, and `ld.lld`.
6. Rerun `dropped_lines.py`, with the `splitlines` fix.
7. The `go_lab_rebase_prompt.md` updates.
8. The merge commit.
