# U3 diff review r1: lead dispositions (2026-12-09)

Brief: `u3_diff_review_brief.md`. Reviews, round 1:
- `../../review_u3diff_s1_sol_r1.md`, `_s2_sol_r1.md`, `_s3_sol_r1.md`, `_s4_sol_r1.md`: each ACCEPT-WITH-FIXES (Codex said REVISE on S1 and S2).
- `../../review_u3diff_astra_r1.md`: ACCEPT-WITH-FIXES per Codex; ACCEPT if A1 goes to the register.

Every reviewer re-checked `git diff --quiet` rc 0 and `write-tree` == T3 after its run.

Lead check column: **LV** = the lead re-read the code at T3 this session. **RV** = reviewer-verified only, so the lead must read it before acting on it.

## Fix batch (Phase A round 3; a fix to a non-doc path reopens Phase B in full, freeze 3, new snapshot name)

| Id | Sev | Tag | Defect | Lead check | Fix scope |
|---|---|---|---|---|---|
| S2-F1 | High | MERGE | `dao/file.go:601` `newAFileFromDataset` selects by name with no `type = folder` filter, and `file_object.go:325-353` `mergeDuplicateFoldersTx` re-parents and deletes with no type check. A regular file named like a dataset in `.knowledgebase` absorbs that dataset's folder, and later root listings fail (`LockParentFolder` rejects a non-folder). | LV (both sites read) | a folder-type filter in candidate selection and in the locked validation; pin plus mutant |
| S3-C1 | Low | MERGE | `ingestion_service.go:1137-1151` `failVisionGenerationChanged` calls the lab's `markTerminalProgress` (document run state) but not upstream's `markProgressTerminal` (`:83`, the progress snapshot), so the snapshot stays RUNNING for up to 24 h | LV | call `markProgressTerminal(…, Fail)` inside `if ok`; pin |
| S3-C2 | Low | MERGE | The stamped branch of `completeOrSettle` (`:1222-1224`) maps the gate's nil to DONE. The gate returns nil without a write for COMPLETED/STOPPED/FAILED (`ingestion_task_service.go:776-778`), so a stopped fork task gets a DONE log and snapshot. Upstream's persisted-status fix is lost for fork runs. | LV | return the persisted terminal status; keep the gate's lock order and permanent cases; pin |
| S1-F2 | Medium | UPSTREAM-OWN, regresses lab | `chat_pipeline.go:1478` `var inThink bool` sits inside `onToolDelta` (the tag's form), so it resets on every delta. HEAD and the merge base declared it outside the callback. | LV (base, HEAD, tag and T3 read) | move the declaration out of the callback; pin |
| S1-F4 | Medium | MERGE | `chunk.go:1748` compares image-id strings, not object names (R03), so an unprefixed old id equal to the new key deletes the live object. Reach is SUSPECTED. | LV (site read) | compare `ImageObjectName` values; pin |
| S1-F6 | Low | MERGE (test) | `chunk_image_restore_test.go:273-286` accepts any error. HEAD required "insert refused". | LV (HEAD and T3 read) | restore the message check, and assert that the put happened |
| S4-1 | Low | MERGE (test) | `agent/version-history/index.test.tsx` mocks `useIsPipeline`. HEAD ran the real hook through `useSearchParams` (`?category=`). | LV | mock the router search params instead of the hook |
| S2-F3 | Low | MERGE (test) | the moved `user_delete_keep_test.go:168-178` swaps the production `GetDocumentStorageAddress` call for DAO reads | RV | restore the production call |
| S2-F4 | Low | MERGE (test) | the tag's `TestSplitCombinedMetadataValues_MixedListKeepsNonStrings` was dropped | RV (the test's absence only) | the lead checks production order first; then restore the test or record why it is not restored |
| S1-F3 | Medium | MERGE | `sync_document.go:93-101`: the "content unchanged" check runs outside the parse lock, and the rename the merge added under the lock (`:435-448`) never re-checks the hash, so an overtaken revision can rename back. Ties to `go_lab_rebase_prompt.md:2786-2788`. Reach is SUSPECTED. | **RV: lead read pending** | decide after reading: fix (re-check under the lock) or rule as the recorded open item |

## Pin gaps (S2 P1-P7, layer 6 Neon r2 + G1-c). All are MERGE-era test robustness, and every pin matches the current code.

- **P6** (G1-c `return err` while `err` is nil means a standalone start exits 0): **strengthen in the batch.** The pin must require a non-nil error value.
- **P2's `if !needsMigration { return nil }` mutant** (the regression the pin is named for): strengthen in the batch.
- **P1, P3, P4, P5, P7 and P2's `!requireMigration` flip**: recorded, binding on U14.

**Tags are provisional** until the lead reads HEAD and the tag blob for S2-F1, S1-F4, S3-C2 and S1-F2 (handover 09g step 0).

## Bug register (pre-existing or upstream-own; RC-584 onward, class by `feedback_fix_all_branch_bugs`)

| Id | Tag | Item |
|---|---|---|
| S4-3 | PRE-EXISTING | `use-document-request.ts:367` sends `page_size: ids.length`; `ParsePagination` rejects more than 100 (`pagination.go:65`, HEAD `:49`), so a wiki page with more than 100 source docs shows no references (LV) |
| S1-F1 | UPSTREAM-OWN | a connector sync with `auto_parse` clears the parse and publishes the source before the `run` permission check (`document_parse.go:180-200`) |
| S1-F5 | UPSTREAM-OWN | with citations off, the stream filter can strip `ref=` from a URL that is split across deltas (`citation.go:488-503`) |
| S3-C3 | PRE-EXISTING | a STOPPED-settled task records "Task completed." (`ingestion_service.go:1118`) |
| S3-C4 | PRE-EXISTING | the scoped deep read pages by offset with no unique tiebreaker; past 10k results ES skips tied rows (`grep_service.go:190-214`) |
| A1 | UPSTREAM-OWN | the terminal-event writer locks run then task (`ingestion_task_service.go:1617,1630,1679`); user delete locks task then run (`user_delete.go:1123,1197`). The tag has the same order, so a 1213 is possible; the terminal writer only logs it. |
| S2-F2 | PRE-EXISTING | `migration/lock.go:104-145`: when cancel hits an in-flight `IS_USED_LOCK`, the session closes and `RELEASE_LOCK` fails, so a successful `--migrate` reports failure |
| S4-2 | UPSTREAM-OWN (test) | `pipeline-connection.test.ts:129-138` cannot catch a mutant that drops the `chunkerSlotTaken` guard |

## Recorded, no action in U3

- Astra: the MySQL migrate lock name differs between HEAD and T3. U13 must run the one-off `--migrate` with the old app stopped (PLAN §6 step 6 already does).
- Astra: `DeleteTx`'s comment still offers an outer transaction; the limit is recorded (`res_G3.md:179`). Stale sentence: U14.
- Astra, out of scope: upstream's retry branch no longer clears the Redis cancel flag. **Open: the lead checks it in the next session** (a lab regression or not).
- S2: `--port` never assigned (G1-d, U11); `--name` dropped (`res_G1.md:69`); `operationLog` gone in the tag too.
- S3 cosmetic: `handleAndExecute` repeats a comment paragraph (`:720-733`). U14.
- Row 12 closed (`fae8c42b0`); seam check clean; C46 N1-N3 closed on T3; astra named items C17 and done-gate clean; the three skipped lock pins are supported by reading.
