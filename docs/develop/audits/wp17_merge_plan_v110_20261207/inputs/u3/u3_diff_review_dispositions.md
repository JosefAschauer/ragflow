# U3 diff review r1: lead dispositions (2026-12-09)

Brief: `u3_diff_review_brief.md`. Reviews, round 1:
- `../../review_u3diff_s1_sol_r1.md`, `_s2_sol_r1.md`, `_s3_sol_r1.md`, `_s4_sol_r1.md`: each ACCEPT-WITH-FIXES (Codex said REVISE on S1 and S2).
- `../../review_u3diff_astra_r1.md`: ACCEPT-WITH-FIXES per Codex; ACCEPT if A1 goes to the register.

Every reviewer re-checked `git diff --quiet` rc 0 and `write-tree` == T3 after its run.

Lead check column: **LV** = the lead re-read the code at T3 this session. **RV** = reviewer-verified only, so the lead must read it before acting on it.

## Fix batch, r1 provisional (superseded: the final batch and tags are in "Fix batch after the tag check" below)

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

## Tag check (lead, 2026-12-09, handover 09g steps 0-1; HEAD `72032afa8`, tag `43ee1ef65`, T3 = the wp17 worktree index)

| Id | HEAD | Tag | Result |
|---|---|---|---|
| S2-F1 | `dao/file.go:576-590` returns `existingFiles[0]` of a name-only select and passes every other same-name row to `MergeDuplicateFolders`; `mergeDuplicateFoldersTx` has no type check | `file.go:626-645`: name-only select, returns the first owned row of any type | **PRE-EXISTING code, reach from the merge** (corrected at registration, RC-592). The untyped select and merge are at HEAD, but HEAD's only caller, `InitDatasetDocs`, returned at `:535` once `.knowledgebase` existed and ran the per-dataset loop only under a just-created, empty container, so no row could collide. The tag never merges. The merge runs the per-dataset dedup on every listing over untyped candidates: that widening is what makes it reachable |
| S1-F4 | `chunk.go:1356` removes the object named by the chunk id (fixed key); no id comparison | never removes a replaced picture (content-addressed keys) | **MERGE** stands: the T3 comparison is merge-built |
| S3-C2 | `completeOrSettle` returns `error` only; `:997` records DONE for every completed task, fork or not | `:1017` records the persisted status (non-fork path) | Log half: **PRE-EXISTING** for fork runs. Snapshot half: **MERGE**, the same integration gap as S3-C1. HEAD had no snapshot. `MarkTerminal` (`ingestprogress/progress.go:334`) lets the first terminal write win, and the worker is its only caller. So when a fork task is STOPPED by another writer and the run then finishes, its snapshot reads DONE. A STOPPING task is settled correctly: the gate refuses it and `settleToTerminal` runs |
| S1-F2 | `var inThink` outside the callback (`:1226`) | upstream `530fbd88c` (#22732) moved it inside `onToolDelta`; the tag's `chat_tools.go:308-335` (identical at T3) sends `<think>` as its own delta, then each reasoning delta through `sender(reason, nil)` | **UPSTREAM-OWN, regresses lab: failure confirmed by reading.** Every reasoning delta after `<think>` arrives in a fresh closure with `inThink=false` and goes out as answer text. Fix deviates from the tag: L108 text |
| S3-C1 | no `markProgressTerminal` (0 hits) | `markProgressTerminal` on every terminal path; no fork path | **MERGE** stands (integration gap) |
| S1-F3 | `ensureSyncDocumentPostWrite` (`:416-441`) re-reads the row under the parse lock but never re-checks the hash before the file-row and metadata writes | renames outside any lock (`:94-102`), no re-check | **PRE-EXISTING** (file row, metadata) **plus UPSTREAM-OWN** (the rename). The merge moved the rename under the lock. This is the open item at `go_lab_rebase_prompt.md:2786-2788` |
| S2-F3 | (the test was in `internal/admin`, which can import `service/document`) | — | the move into `package service` turns the production call into an import cycle **for an in-package test** (`document` imports `service`). An external `service_test` package could call it, but it would need an export shim for the unexported fixture (`newKeepFixture`). The DAO mirror is documented in the test. **Not restored in U3**; the external-package form is recorded for U14 |
| S2-F4 | — | the tag test feeds `[7,"a\|b",map,""]` and expects 4 elements, so `""` is dropped | **Not restored: the test pins the tag's `""` drop, which contradicts L7** (Python keeps `""`). The lab's `TestSplitCombinedMetadataValues` (`""` kept, maps, Python str() dedupe) and `_MixedList` (non-strings in position) cover the rest |
| Astra retry/cancel flag | `clearCancelFlag` on retry (`:980`); a Redis flag set by `RequestStop` (`:424`) and read by the worker | upstream `03c422f7a` (#23281) "make DB STOPPING the single cancel signal" removed the setter, the reader and the clearer | **Closed, not a regression**: at T3 no Go code sets or reads `{task}-cancel` for ingestion (`defaultCancelCheck`, `ingestion_service.go:1389`). The sidecar's vendored setters and readers (`task_api.py:59`, `dataset_api_service.py:1754`, `document_service.py:1624`, `canvas.py:320`) are not reached from a canonical mode: the canonical runs stub `has_canceled` to False (`canonical_bootstrap.py:619,728`; `CANONICAL.md:487`) |

## Fix batch after the tag check (final for Phase A round 3; a non-doc fix reopens Phase B in full: freeze 3, new snapshot name)

Every production fix adds no lock, no query and no reorder (handover 09g, step 3). B = class B ride-along (`feedback_fix_all_branch_bugs`): code this merge rewrites, fixed here, with a register row.

| # | Id | Tag | Fix |
|---|---|---|---|
| 1 | S1-F2 | UPSTREAM-OWN, regresses lab; **deviates from the tag (L108 text)** | Declare `inThink` beside `fullAnswer`, outside `onToolDelta`. Reset it in the failover attempt closure with `fullAnswer` and `thinkState` (`chat_pipeline.go:1553-1556`). Pin: `<think>`, then a reasoning delta, then `</think>`, then an answer delta; check how each is routed |
| 2 | S3-C1 | MERGE | `failVisionGenerationChanged`: `markProgressTerminal(ctx, task, Fail)` inside `if ok`; pin |
| 3 | S3-C2 | MERGE (snapshot) + PRE-EXISTING (log) | The gate returns the status it read on the row it already locked: `(persisted string, err error)` from `MarkCompletedIfGeneration`, the locked status for COMPLETED/STOPPED/FAILED, and COMPLETED after its update. `completeOrSettle` maps it as `settleToTerminal` does. Lock order and permanent cases are unchanged. Impact (CodeGraph): one production caller (`completeOrSettle`, concrete type, no interface); 7 unit gate tests, plus `runGate` in the mysql integration test. Pin: an already-STOPPED stamped task gives CANCEL in both the log and the snapshot |
| 4 | S1-F4 | MERGE | Compare `ImageObjectName(ds, replaced)` with `ImageObjectName(ds, new)`; pin for an unprefixed old id equal to the new key |
| 5 | S2-F1 | PRE-EXISTING code, reach widened by the merge (tag check row, corrected); **B** (RC-592) | `type = 'folder'` in `newAFileFromDataset`'s select (a predicate on the existing query), and `.Type == "folder"` on keep and dup in `mergeDuplicateFoldersTx` (the rows it already locked). Pin plus mutant for each site |
| 6 | S1-F3 | PRE-EXISTING + UPSTREAM-OWN, **B** (register row; closes the open item at `go_lab_rebase_prompt.md:2786-2788`) | `ensureSyncDocumentPostWrite` takes the attempt's `contentHash`. When the row it re-reads under the parse lock no longer carries that hash, it skips the rename, the file row, the metadata and auto-parse: a newer revision owns the row. Pin: interleave a newer revision between the unlocked check and the lock |
| 7 | S1-F6 | MERGE (test) | restore the "insert refused" check; assert that the put happened |
| 8 | S4-1 | MERGE (test) | mock the router search params instead of `useIsPipeline` |
| 9 | P6 | pin gap | the pin must require a non-nil error |
| 10 | P2 | pin gap | kill the `if !needsMigration { return nil }` mutant |

Not in the batch: S2-F3 and S2-F4 (recorded above, with reasons); the astra cancel flag (closed).

## Bug register (pre-existing or upstream-own; RC-584 onward, class by `feedback_fix_all_branch_bugs`; 10 rows after the tag check)

Registered 2026-12-09 (lab, handover 09h step 1), in table order: S4-3 = RC-584, S1-F1 = RC-585, S1-F5 = RC-586,
S3-C3 = RC-587, S3-C4 = RC-588, A1 = RC-589, S2-F2 = RC-590, S4-2 = RC-591 (all C); S2-F1 = RC-592 and S1-F3 =
RC-593 (B, batch #5 and #6). Next free number: RC-594.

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
| S2-F1 | PRE-EXISTING code, reach from the merge (class B, fixed in batch #5) | a non-folder row named like a dataset under `.knowledgebase` is taken as its folder and merged into or from (tag check above) |
| S1-F3 | PRE-EXISTING + UPSTREAM-OWN (class B, fixed in batch #6) | an overtaken sync attempt writes the name, file row and metadata of an older revision (tag check above) |

## Recorded, no action in U3

- Astra: the MySQL migrate lock name differs between HEAD and T3. U13 must run the one-off `--migrate` with the old app stopped (PLAN §6 step 6 already does).
- Astra: `DeleteTx`'s comment still offers an outer transaction; the limit is recorded (`res_G3.md:179`). Stale sentence: U14.
- Astra, out of scope: upstream's retry branch no longer clears the Redis cancel flag. **Closed** (tag check above): `03c422f7a` removed the flag mechanism entirely.
- S2: `--port` never assigned (G1-d, U11); `--name` dropped (`res_G1.md:69`); `operationLog` gone in the tag too.
- S3 cosmetic: `handleAndExecute` repeats a comment paragraph (`:720-733`). U14.
- Row 12 closed (`fae8c42b0`); seam check clean; C46 N1-N3 closed on T3; astra named items C17 and done-gate clean; the three skipped lock pins are supported by reading.
