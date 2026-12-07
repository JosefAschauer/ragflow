# Register U7 diff review, sol r1 (2026-12-07)

Scope: `git -C /home/jo/rf/ragflow_go diff -- docs/develop/production_bug_register.md` (154-line patch; AGENTS.md ignored).
Reviewer: codex gpt-6.2-sol (profile: default; binary 0.174.0, `-s read-only`) plus reviewer-side verification of every cited line.
Tree check: the register diff after the Codex run is byte-identical to the captured patch (md5 `9040398b...`); `git status` shows no new change.
Raw Codex output: `/tmp/ragflow-go-codex-review-u7r1.out` (final report at the end).

## Verdict: REVISE (three Medium: C-1 RC-534 content, R-1 tally contradiction, R-3 spike window gap; the rest Low wording; R-2 is a ruling for the lead)

## Impact checked

- Codex ran the `codegraph` CLI (initialized) and pinned `git show` reads; its table: `update_document`/`update_chunk_method`/`reset_document_for_reparse`/`_write_reset_fields` (PATCH route and alias), `update_document_name_only`, `trigger_enrichment_backfill_on_config_change`; Go `UpdateForkDocument` ← `UpdateDatasetDocument`, `DocumentPlan.Execute` → `BeforeWrites`/`WriteParserConfig`, then `commitReset`; `delete_user_data` ← `UserManager.delete_user` only; `DropDatasetVision` (spike dataset and user delete), `DeleteDatasetLegacyVision`/`DropDatasetVisionCollections` (`1b6a53308`); `deleteUserData` → `loadUserDeletionData`, `deleteExternalData`, `deleteDatabaseRows` → `lockDeletedTasks`; `SetVisionSettings` ← `RecordVisionSettings` ← `visionSettingsGate`, `checkSettingsGeneration`; `get_task`, `_sync_progress`, `clear_chunk_num_when_rerun`.
- This reviewer: `git grep`/`git show` at `1b6a53308` and `spike/go-qdrant-rc1`, ragflow_p1 HEAD `85add0133` source reads (no CodeGraph run of its own). Spike creator path confirmed: `SetVisionSettings` `internal/dao/fork_profile.go:68-79`, `visionSettingsGate` `forkrun/sidecar.go:548`, gateway create route `forkindex/gateway.go:652`.

## Reviewer-side findings (verified by reading the cited code)

- R-1 Medium. Claim: register :172-176 now reads "RC-417 moved UNSETTLED → A ... and A → DONE on 2026-12-07 ... The tally includes every move." Evidence: the table at :190-199 is unchanged (A 2, DONE 171), and the new note at :158-160 says "RC-417 moved A → DONE. The tally does not count these." The two sentences contradict, and :176 is false for the RC-417 move. Fix: either drop "and A → DONE on 2026-12-07 ..." from :174 (keep it in the :158-160 note), or update the table (A 1, DONE 172) and drop "The tally does not count these" for RC-417.
- R-2 RULING FOR THE LEAD (not counted; Codex judged C fits). Claim: RC-535 "Lab: **C**". Evidence: the vendored `delete_user_data` has only the admin caller (`vision_sidecar/vendor/admin/server/services.py:108` at `1b6a53308`); `vision_sidecar/CANONICAL.md` lists no admin mode; the lab Go user delete drops the vision data on both branches (spike `internal/admin/user_delete.go:455,471`; prc267 `:175`, `:612-623`). Its lab residual is filed separately (RC-536). By the class rules (:41-45, "D: closed for the lab, with reach evidence") and the register's own pattern for prod-only Python defects with a fixed or absent Go twin (e.g. RC-482 E9 "Lab: Python D ... Go: no twin"), the lab class is D, not C; C leaves no lab action for its trigger to start. Fix: "Lab: **D** (reach evidence as given); the lab residual is RC-536 (C)", and change the :158-159 note to "RC-535 (D, ...)".
- R-3 Medium. Claim: RC-536 is scoped to `prc267/go` and RC-535 says "Its lab residual is RC-536". Evidence: on `spike/go-qdrant-rc1` the user delete drops vision data in `deleteExternalData` before the row transaction (`internal/admin/user_delete.go:154`, drops at `:455,471`; row transaction `:166`), with the same snapshot-only lease (`:149`) and snapshot-id document delete (`:1047`). The creator path is the same on spike (`SetVisionSettings` `fork_profile.go:68-79`, `visionSettingsGate` `sidecar.go:548`, create route `gateway.go:652`). A late document whose run records its settings and creates its collection any time between that drop and the commit of the profile delete leaves the collection orphaned: the same residual with a wider window, and the same RC-286 row twin. RC-479's delete half covers the opposite direction (a late document's points dropped). On spike, where `prc267/go` has not landed, no entry names this. Fix: add one sentence to RC-536: "On `spike/go-qdrant-rc1` the drop runs before the row transaction (`user_delete.go:455,471`), so the window is wider (drop → profile delete commit); U6 (D7) narrows it to the one above." No new entry needed.
- R-4 Low. Claim (RC-514 extension): "It purges once re-enabled only when its rows are ingestion rows alone". Evidence: prod `api/db/services/document_service.py:1907-1914` (ragflow_p1 HEAD `85add0133`): `parse_stands = all_ingestion_complete and additive_row_exists`; the purge branch is `elif has_ingestion_task and not parse_stands`. An enrichment row beside incomplete ingestion rows gives `parse_stands` False, so that document purges too. "only when ... alone" is too strong. Fix: "It purges once re-enabled unless an enrichment row stands beside complete ingestion rows (`parse_stands`, `:1910-1914`): then the settle never purges it (RC-491; twin review F14)."
- R-5 Low. Claim (RC-535): "Prod drops vision data only on a dataset delete (`dataset_api_service.py:577`, `:701`)." Evidence: prod's reset deletes a document's vision points too (vendored `api/apps/services/document_api_service.py:273-280` per `reg_facts_A1.md:29`). The cited lines are the per-dataset collection drop. Fix: "Prod drops a dataset's vision collections only on a dataset delete (...)".
- R-6 Low. Claim (RC-536): "The drop after the commit (...) takes no tenant lock and no lease." Evidence: prc267 `internal/admin/user_delete.go:149-153` holds the snapshot documents' leases (`defer forkGuard.Release()`) across the drop at `:175`. The drop takes none of its own and the late document is not leased, which is the point; the sentence reads as if no lease is held. Fix: "takes no tenant lock, and the leases it runs under cover only the snapshot documents."
- R-7 Low. Claim (RC-536): "the settings fence (`sidecar.go:124-129`) fails on a missing profile too." Evidence: `internal/ingestion/forkrun/sidecar.go:124-129` at `1b6a53308` is only the `ErrSettingsChanged` declaration; the missing-profile error is `ForkProfileDAO.SettingsGeneration` (`internal/dao/fork_profile.go:85-95`). The fence itself is `checkSettingsGeneration` under the tenant lock (`sidecar.go:295-299`). Fix: cite `sidecar.go:295-299` for the fence and `fork_profile.go:85-95` for its missing-profile failure (one cite fix, replacing `:124-129`).
- R-9 Low. Claim (RC-536): "the lab twin of RC-286". Evidence: register `:462` (triage, which wins over entry text per `:40`) already lists RC-286 among "Go twins found (class C)", and `audits/register_triage_20261201/table.md:266` records it as the user-delete row orphan (`user_delete.go` snapshot load, `removeIDs(documents, ...)`, no `kb_id` re-read). The row half is not new. Fix: "the Go twin of RC-286, already recorded as C (triage `:462`)", so RC-536's new content is the vision collection only.
- R-8 Low. Claim (RC-536 header): source `audits/prc267_go_plan_20261205/u6_diff_sol_r1.md`. Evidence: that file lists U6-01 only as "Pre-existing (recorded)" (`:69`); the finding and the "forwards without a row check" wording the entry answers are in `u6_sol_r1_findings.md:25-31` (per `reg_facts_A1.md:78`). Fix: cite `u6_sol_r1_findings.md` U6-01 (and keep the diff review as the record that carried it).

## Cited lines confirmed (reviewer side; content faults are in the findings)

- RC-534 prod: vendored `document_api.py` at `1b6a53308`: resets `:361-388`, `meta_fields` `:389-396`, rename `:397-400`, config write `:405-414`, deferred defaults `:415-417` (both under `not reparse_needed`); `_write_reset_fields` `document_api_service.py:195-214`; trigger early return `document_service.py:2330`. Retry plans no reset except with `pipeline_id` (`:347-352`). Convergence holds for a metadata failure; not for a post-write rename failure (C-1).
- RC-534 Go: `forksettings/document.go:376-411` and `fork_document_update.go:190-197` identical on both branches; pin `fork_rc120_test.go:94-136` on both, injecting only the config write. Golden claim matches `u7_design.md:145-153`.
- RC-535: `delete_user_data` `:155-311` vendored, byte-identical to ragflow_p1 `85add0133`; text delete `:204`; no vision call; Qdrant `delete` `qdrant_conn.py:2022-2060` acts on `index_name` only; only caller `admin/server/services.py:108`; dataset drop `dataset_api_service.py:577`, `:701`.
- RC-536 at `1b6a53308`: `crud.go:696-709`; `user_delete.go:222-245`, `:570-575`, `:944`, `:1070`, `:175` → `purge.go:357-381`; `fork_profile.go:68-81`. Distinct from RC-432 (dataset delete), RC-479 (late document's points dropped, opposite direction), RC-172 (dataset delete rows; user delete only an accepted lock-order inverse); row half is RC-286's twin (R-9).
- RC-417 A → DONE: entry `:7149` "FIXED and deployed 2026-12-06"; RC-477 holds the residual. Only the tally wording is wrong (R-1).
- RC-489 note: `cd3cc3bad` ancestor of `1b6a53308`, not of spike; `LabProbeFailureTests` `:1943`, test `:1957`; absent on spike.
- F14 line cites: ragflow_p1 `document_api.py:1815-1823`; `task_service.py:411`, `:430`, `:432`; `document_service.py:1910-1914`. Wording faults: C-5, C-6/R-4, C-7.
- RC-524 preconditions were checked for the batch route (`document_api.py:1815-1823`) only, not for `canvas_app.py:343-356` or `agent_api.py:1301-1315`.
- Spike truth: no edit is false on spike except R-1; R-3 is a spike gap. prc267-only claims carry the branch name.

## Tests touched

None (docs-only diff; no tests run).

## Codex findings (each re-checked against the code)

- C-1 Medium, VERIFIED. Claim (RC-534): on a failure "in `meta_fields` or the rename", prod leaves "the name and metadata ... not applied", and a retry converges on both sides. Evidence: prod writes `meta_fields` before the rename (vendored `document_api.py:389-400`), so a rename failure leaves the metadata applied. The rename itself commits the document name first and then updates the linked File and the index (ragflow_p1 `api/apps/services/document_api_service.py:65-90`; Go `internal/service/document/document_dataset_update.go:942-951`, file rename error after the document write). A retry then sees `req["name"] == doc.name` (prod `document_api.py:397`; Go `fork_document_update.go:174`) and skips the rename, so the File row keeps the old name on both sides: the convergence claim fails for that failure point. Fix: split the failure points (metadata failure; rename failure before the document name write; failure after it, in the File or index update) and qualify "converges" to the first two; add the post-write rename failure to the proposed pin (and note it as a shared pre-existing gap).
- C-2 Low, VERIFIED. Claim (RC-534): "Each carries the config write". Evidence: the same-method plus config-reset branch runs `update_chunk_method(..., carry_config=not reset_again)` and then a carrying reset (`document_api.py:376-384`); `_write_reset_fields` writes only the fields it is given (`document_api_service.py:198-213`). Fix: "The last reset carries the config write".
- C-3 Low, VERIFIED. Claim (RC-535 effect): the vision collections "stay in Qdrant with no owner". Evidence: prod's operator sweep drops every per-dataset vision collection whose dataset row is gone, with `--apply` (ragflow_p1 `scripts/sweep_vision_generations.py:54-68`, `:133-136`); legacy-collection points are outside it. Fix: say the per-dataset collections stay until an operator runs the sweep with `--apply`; the legacy points have no cleanup. Consider whether Medium still fits.
- C-4 Low, VERIFIED. Claim (RC-536): the race description. Evidence: a late document's task seen RUNNING or STOPPING by the transaction's read refuses the delete (`user_delete.go:944`, locked at `:813-820` via `:1082`); the settings write runs only when the collection is absent at the gateway probe (`forkrun/sidecar.go:548-559`). Cited ranges opened at `1b6a53308` (`sidecar.go:548-559`, `user_delete.go:813-820`, `:1082`). Overlaps R-6 and R-7. Fix: name both gates in the window sentence (task created or started after `:944`; collection of the run's generation absent).
- C-5 Low, VERIFIED (wording). Claim (RC-482 E9): "needs the receipt to pass the row-existence re-read (`:411`)". Evidence: `task_service.py:411` short-circuits when the receipt UPDATE changed a row (`not received and ...`). Fix: "needs the receipt UPDATE to land or, when it changes no row, the re-read (`:411`) to find the row".
- C-6 Low, VERIFIED (same as R-4). RC-514 "only when its rows are ingestion rows alone" is false: a failed ingestion row beside an enrichment row gives `parse_stands` False and purges (`document_service.py:1907-1914`; prod test `test/unit_test/api/db/services/test_document_service_purge.py:480`, not opened by this reviewer).
- C-7 Low, VERIFIED (wording). Claim (RC-526): "a raise between `:1816` and `:1823`". Evidence: a failure of the `:1823` write itself also leaves the document counters for the retry. Fix: "a failure after `:1816` committed and before or at the `:1823` write".
- C-8 = R-1 (tally contradiction); Codex rated it Low, this review Medium because it makes a sentence false today.

## Disposition summary

| ID | Severity | Entry | Status |
|---|---|---|---|
| C-1 | Medium | RC-534 | VERIFIED |
| R-1 / C-8 | Medium | RC-417 tally | VERIFIED |
| R-3 | Medium | RC-536 / RC-535 (spike window) | VERIFIED |
| R-2 | ruling | RC-535 class C vs D | for the lead |
| C-2 | Low | RC-534 | VERIFIED |
| C-3, R-5 | Low | RC-535 | VERIFIED |
| C-4, R-6, R-7, R-8, R-9 | Low | RC-536 | VERIFIED |
| C-5 | Low | RC-482 E9 | VERIFIED |
| R-4 / C-6 | Low | RC-514 | VERIFIED |
| C-7 | Low | RC-526 | VERIFIED |

## Lead disposition (2026-12-07)

All findings re-read against the cited code and applied:
- C-1: RC-534 split into three failure points; the post-write rename failure is recorded as non-converging on both sides.
- R-1: the RC-417 move was taken out of the move paragraph. It stays in the 2026-12-07 triage note, which does not count in the tally.
- R-2 (ruling): RC-535 is Lab D, with reach evidence; RC-536 is its lab residual (C).
- R-3: RC-536 now covers both lab branches and gained the spike-window sentence.
- C-2, C-3/R-5, C-4, C-5, C-6/R-4, C-7, R-6 to R-9: applied as worded. RC-535's severity is lowered to Low, and the sweep is noted.
- New in the same batch: RC-537, the `--migrate` backfill's sparse-pair completion. It was found by U7 pin B22 and ruled by the lead; lab MySQL has 27/27 rows with both keys.
