# U3 fix plan: the 10-item batch after the tag check (Phase A round 3; lead, 2026-12-09; r2)

Source: `u3_diff_review_dispositions.md`, "Fix batch after the tag check" (#1-#10). Handover 09i step 1.
This plan replaces nothing in the dispositions; it adds the per-site impact, the reach rulings, the units and the pins.

**r2 (sol r1, `../../review_u3fix_plan_sol_r1.md`, REVISE; every finding re-read by the lead at the worktree):** Q2
→ F5 picks the skills folders by type; Q3 → R1's upload sentence corrected, RC-601 registered (C); Q4 → R5 tells
old-null from new-null by the location the unlocked read saw; Q6 → R6 keeps two scenarios open; Q7 → the R2 mutant
gets its own pin, F6 pins get a doc engine and a task-less fixture, F2/F3 assert run status and snapshot label
apart, F5's container pin asserts `parent_id`. Q1 and Q5 OK. Round 2 (sol, the r1→r2 diff only) is the cap.

## 0. Hard facts (lead-verified this session unless marked)

- **Worktree** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, HEAD `72032afa8`, MERGE_HEAD `43ee1ef65`,
  merge uncommitted. `git write-tree` = T3 `3e38ece76`; `git diff --quiet` rc 0 (worktree = index).
- **Index danger** (`u3_end_plan.md` §0): edits outside conflict hunks live only in the index. Never `merge --abort`,
  `reset`, `checkout`, `restore`, `stash` or `add -A`. Stage named paths only. Recovery: `git read-tree <snapshot>`.
- **Runner** `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/end/wp17run.sh` (`WT` defaults to the worktree):
  `test <go-lab-test.sh args>` (`--network none`; `build.sh --test` runs `go test <args>` then always the native
  tests), `mysql <go-lab-mysql-it.sh args>` (live lab MySQL container, throwaway DB), `build <build.sh args>`.
  Runners mount the worktree files, not the index.
- **Mutants:** read-only overlay of a scratch copy only (`BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/<path>,readonly"`;
  `u3-work/mutate.sh`). Never edit a worktree file to mutate it.
- **CodeGraph** has an index in the worktree (`.codegraph/`, untracked); the impact below ran there. Serena indexes the
  main checkout (pre-merge); in its place a whole-tree `git grep` of each changed name at T3 (a superset for Go
  method values and callbacks, which must name the method) found no reference beyond the CodeGraph callers.
- **No new lock, no new query, no reorder** in any production fix (handover 09g step 3). A fix that needs more needs
  the operator's OK for a second astra pass.
- The lab app runs the pre-merge binary; no unit talks to the live lab API or app DB, or writes `vision_sidecar/`.
- `ingestionTaskSvc` is the concrete `*servicepkg.IngestionTaskService` (`ingestion_service.go:135`): no interface,
  no fake implements the gate.
- Unit-test `deps.KV` is `kvrocks.Get()` (`test_helpers_test.go:47`), nil without kvrocks, and
  `markProgressTerminal` returns early on a nil KV or a nil `PipelineLogID` (`progress_kv.go:84`). miniredis v2 is in
  `go.mod:21` and used by other package tests.

## 1. Impact (CodeGraph callers at T3, plus `git grep`)

| Symbol | Production callers | Test callers |
|---|---|---|
| `MarkCompletedIfGeneration` (`service/ingestion_task_service.go:761`) | `completeOrSettle` (`ingestion_service.go:1222`) only | 7 in `ingestion_task_gate_test.go` (132,167,184,201,217,225,249); `runGate` in `ingestion_task_gate_mysql_integration_test.go:73` (**`integration` tag**); a stack-frame name match in `fork_done_gate_test.go:239` (name unchanged) |
| `completeOrSettle` (`ingestion_service.go:1220`) | `completeTask` (`:1205`) only | none direct |
| `failVisionGenerationChanged` (`:1137`) | `runTask` (`:1108`) only | via `fork_done_gate_test.go` mismatch tests |
| `ensureSyncDocumentPostWrite` (`document/sync_document.go:435`) | `Upsert` (`:98`, the unchanged-content skip) only | via `sync_document_test.go`, `sync_realign_lock_test.go` |
| `newAFileFromDataset` (`dao/file.go:601`) | `InitDatasetDocs` (`:566` container create, `:578` per dataset) | `file_object_test.go:626,673,686,707` |
| `mergeDuplicateFoldersTx` (`dao/file_object.go:311`) | `mergeDuplicateFolders` (`:305`) | `file_object_test.go:749` (dry-run lock order) |
| `mergeDuplicateFolders` (`:288`) | `MergeDuplicateFolders` (`:281`); `newAFileFromDataset` (`file.go:626`, with `ownedBy`) | — |
| `MergeDuplicateFolders` (`:280`) | `InitDatasetDocs` (`file.go:554`, `.knowledgebase` container); `initSkillsFolder` (`service/file/file_folder.go:198`) | `file_object_test.go:524,545,562`; `file_object_mysql_integration_test.go:227` |
| `onToolDelta` closure (`service/chat_pipeline.go:1474`) | the stream branch of the chat completion; the only `var inThink` inside a callback in `internal/` (`git grep inThink`) | `fork_visible_answer_test.go` (`runScriptedTurn`, `toolKwargs`) drives the tool path |
| the replaced-image compare (`chunk/chunk.go:1748`) | `UpdateChunk` | `chunk_image_restore_test.go` |

Every test fixture that reaches the folder merge creates its rows with `Type: "folder"`
(`file_object_test.go:475-478,559,582-591,652-661`; `file_object_mysql_integration_test.go:204-207`;
`service/file/file_move_test.go:523-525`; `service/file/file_object_mysql_integration_test.go:344-346`), so the type
guard turns no existing pin red. The sync sibling `DocumentService.newAFileFromKB` (`document/document_upload.go:375`)
already selects `type = 'folder'`: #5's predicate matches it.

## 2. Rulings that settle the plan's content

- **R1 (#5 guard reach, per caller).** The guard (`keep.Type == "folder"`, `dup.Type == "folder"` on the rows
  `mergeDuplicateFoldersTx` already locked) refuses; it never writes. Each caller:
  - `newAFileFromDataset`: its select gets `type = 'folder'`, so the guard is a second line only.
  - `InitDatasetDocs` container (`file.go:543`): the select filters `source_type = 'knowledgebase'` but not type, and
    `existing[0]` becomes the parent of every dataset folder (`:564`). **The same `type = 'folder'` predicate goes on
    this select** (a predicate on the existing query, as in `newAFileFromKB`); no reach evidence is attempted.
  - `initSkillsFolder`: `fileDAO.Query` (`file.go:457`) is name/parent/tenant only. A regular file named `skills`
    under the root plus the skills folder makes `len(existing) > 1`, and T3 then deletes whichever row is not
    `existing[0]` (`file_object.go:338`, unscoped), or re-parents the folder's children under a file. HEAD has the
    same code (`72032afa8:service/file/file_folder.go:215-227`): **PRE-EXISTING lab code, not rewritten by the merge.**
    Reach is SUSPECTED, race-only: the JSON create makes names unique before it takes the parent lock
    (`file_folder.go:476-498`; upload checks inside the lock, `file_upload.go:151-156`), and `initSkillsFolder` is
    check-then-insert, so a concurrent first listing and a create of `skills` can leave a file and a folder. The
    guard closes it. **RC-594, class B ride-along**, its own pin, its own review question.
  - `initSkillsFolder` (r2, sol Q2): `Query` has no ORDER BY, so `existing[0]` is arbitrary; with the guard alone a
    file there would refuse every merge of two real skills folders. **`initSkillsFolder` picks the kept row and the
    duplicates from the folder-typed rows of the result it already fetched** (no new query); the early return on a
    non-empty result stays, so a lone entry named `skills` keeps suppressing the folder as today. That suppression
    (no race needed, already at HEAD) is **RC-601, class C** (sol Q3), not fixed here.
  - Log: a guard refusal returns `ErrDedupSkipped`, logged at Info as "changed placement; merge skipped". With the
    typed selects and the typed skills pick no caller feeds the guard a non-folder; it is a second line only. No new
    sentinel.
- **R2 (#6 against the existing pin).** `TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow` case 1 ("change after
  the skip's read", `sync_document_test.go:1110-1132`) interleaves a newer revision between the unlocked hash check
  and the parse lock: exactly #6's cell. After the fix the skip writes nothing there (the change wrote the file row
  itself); the test's assertions (skip = Skipped, change = Updated, `assertCommitted` blob1) still hold, but its name
  and comment describe the old mechanism. The unit rewords case 1 to the new rule; case 2 (change held by the parse
  lock after the re-read) is unchanged. After F6 the old mutant (file row from the attempt's stale unlocked row)
  survives both cases (sol Q7: case 1 returns early, case 2 re-reads the same revision). **New pin that kills it:**
  H0 → H1 → H0 interleaved after the skip's unlocked read (both changes run there), so the re-read hash equals the
  skip's but the location moved: the file row must name the current location. L32's skip-path sentence is
  reworded in the doc unit.
- **R3 (#1 failover reset dropped).** The batch row also resets `inThink` in the failover attempt closure. A retry
  runs only when `fullAnswer == "" && thinkState.fullText == ""` (`chat_pipeline.go:1567`), and `fullAnswer += text`
  (`:1483`) runs before `inThink = true` (`:1486`): at a retry `inThink` is always false, so the reset is dead code
  with no killable mutant. Not added; recorded in L108.
- **R4 (#3 compile tier).** `runGate` is behind `//go:build integration`; plain `--test` does not compile it. The
  unit's DONE includes the integration-tier compile of `./internal/service/` (and the MySQL tier run of the gate
  test, which exists for this gate).
- **R5 (#6 cells, r2).** Every changed-source write of a synced document runs under the parse lock (auto-parse:
  `StartParseDocuments` takes it, `document_parse.go`; otherwise `sync_document.go:301`), so the skip's locked
  re-read sees only end states. The skip proceeds (today's rename, file row, metadata, auto-parse) when the re-read
  row **carries the attempt's `contentHash`**, or **has a NULL hash and still names the location the unlocked read
  saw** (end state "old-null": a failed update cleared the parse and NULLed the hash before its publish failed, so
  the row still holds this attempt's content; today the skip re-starts its parse, `:456-467`, and that heal is
  kept). Otherwise ("new-null": the row names another attempt's object; a different hash) it skips all four and
  returns Skipped. Row gone: unchanged (`ErrRecordNotFound` returns as today). The location is from the row
  `Upsert` already read (`existing.Location`): no new query.
- **R6 (open item at `go_lab_rebase_prompt.md:2786-2788`, L36, r2).** The tag's "metadata across revisions" is
  publish against publish (`43ee1ef65:sync_document_test.go:351-426`); the lab covers it already by writing metadata
  under the parse lock. F6 settles the skip path's stale writes. **Still open, named in the item:** a metadata-only
  change with an unchanged hash, and the ack of an overtaken revision (the lab answers Skipped,
  `commitSyncDocument` `:324-334`; the tag's test expects an error, `:302-322`). The doc unit narrows the item to
  these two; it is not closed.

## 3. Units

One implementer, sequential, in the worktree. Units touch disjoint production files except F2/F3
(`ingestion_service.go`). Each unit: edit, package-scoped test green, pin red under its mutant (overlay), stage its
named paths. Failed record shape: UNIT, VERDICT, REASON, EVIDENCE, SCOPE.

**F1 — S1-F2 tool-path think state** (`internal/service/chat_pipeline.go`; test in `internal/service/`).
- Input: `:1474-1538`. Output: `var inThink bool` declared beside `fullAnswer` (`:1435`), removed from the closure;
  no failover reset (R3).
- Pin: tool path (`toolKwargs`), script `<think>`, reasoning delta `T`, `</think>`, answer delta `A` as separate
  deltas; collect the streamed results: `T` arrives as `Reasoning` (not `Answer`), `A` as `Answer`, the start and end
  markers once each. Mutant: the declaration back inside the closure → red.
- Failure state: if the scripted harness cannot emit the markers as separate tool deltas, stop and report; do not
  add a production seam.

**F2 — S3-C1 snapshot on the vision-generation failure** (`internal/ingestion/service/ingestion_service.go`).
- Output: in `failVisionGenerationChanged`, `e.markProgressTerminal(ctx, task, string(entity.TaskStatusFail))` inside
  `if ok`, after `recordTerminalPipelineLog`.
- Pin: the mismatch path with a miniredis-backed `deps.KV` and a set `PipelineLogID`: the run log records FAIL and,
  asserted apart, the snapshot carries the terminal label `progressTerminalStatus` gives for it (a FAILED label,
  not the run status string). A
  lease-lost mismatch and a failed `markFailed` write leave it RUNNING. Mutant: delete the call → red. A pin without
  KV and `PipelineLogID` is vacuous (DONE check: the mutant must go red).
- Failure state: no way to build a KV-backed Ingestor in the unit tier → report; no production seam.

**F3 — S3-C2 the gate returns the persisted status** (`internal/service/ingestion_task_service.go`,
`internal/ingestion/service/ingestion_service.go`, the gate tests). Depends on F2's KV fixture.
- Output: `MarkCompletedIfGeneration(ctx, taskID, stamp) (string, error)`: the locked row's status for
  COMPLETED/STOPPED/FAILED (no write, as today), `common.COMPLETED` after its update; `""` with every error. The
  conflict branch is unchanged. `completeOrSettle`'s stamped branch maps COMPLETED → Done, STOPPED → Cancel,
  FAILED → Fail through one helper that `settleToTerminal` uses too (its three terminal cases; STOPPING stays in
  `settleToTerminal`). The helper returns an error for any other status, as `settleToTerminal`'s default does. Lock
  order, the transaction body and the permanent cases are unchanged.
- Test updates: the 7 unit gate tests and `runGate` (its `done <- …` channel carries both results) take the new
  result; each asserts the status where it already asserts the outcome.
- Pin: an already-STOPPED stamped task: the run log records CANCEL and the snapshot carries the STOPPED label
  (asserted apart); already-FAILED → FAIL / FAILED label; RUNNING → DONE / COMPLETED label (control). Mutant: map the gate's terminal status to Done → red.
- DONE also: integration-tier compile of `./internal/service/` and the MySQL tier run of
  `ingestion_task_gate_mysql_integration_test.go` (R4).
- Failure state: a needed change to the transaction or a second read → stop, report (operator OK needed).

**F4 — S1-F4 replaced-image compare** (`internal/service/chunk/chunk.go:1748`).
- Output: remove when `chunkversion.ImageObjectName(ds, replacedImageID) != chunkversion.ImageObjectName(ds, newImageID)`
  (an empty new id names "" and still removes).
- Pin cells: unprefixed old id equal to the new key → no removal (the bug); prefixed old id, same key → no removal;
  different key → removal; image removed (new id "") → removal. Mutant: compare the raw ids → the first cell red.

**F5 — S2-F1 typed dataset folders and the guard; RC-592, RC-594** (`internal/dao/file.go`,
`internal/dao/file_object.go`; tests in `internal/dao/`, `internal/service/file/`).
- Output: `type = ?` "folder" on `newAFileFromDataset`'s select (`:603`) and on `InitDatasetDocs`' container select
  (`:543`); in `mergeDuplicateFoldersTx` `keep.Type != "folder"` → `ErrDedupSkipped`, and a dup with
  `Type != "folder"` is skipped like any other mismatch. Use the DAO's existing folder literal or constant.
  `initSkillsFolder` (`service/file/file_folder.go:185-200`): when `existing` is non-empty, keep = the first
  folder-typed row, duplicates = the other folder-typed rows; merge only with two or more folders; return nil as
  today (R1 r2).
- Pins, one per site:
  - select (newAFileFromDataset): one same-name regular file under `.knowledgebase` (owned by the dataset owner) →
    a new folder is created and returned, the file is untouched. Mutant: drop the predicate → red.
  - select (container): a regular file named `.knowledgebase` with `source_type` knowledgebase under the root, older
    than the folder → the folder is the container: the dataset folders' `parent_id` is the folder, the file is
    untouched. Mutant → red.
  - guard, through `MergeDuplicateFolders`: keep = folder, dup = same-name file (with a child row pointing at it if
    the schema allows) → `ErrDedupSkipped`, file kept; keep = file, dup = folder → `ErrDedupSkipped`, folder and its
    children kept. Mutant: drop each half of the guard → its cell red.
  - RC-594, through `initSkillsFolder`: a regular file `skills` and the skills folder under the root → both rows
    survive, the folder's children stay; with the file listed first and two real skills folders behind it, the
    folders still merge. Mutants: drop the guard with the typed pick also dropped → the first cell red; drop the
    typed pick → the second cell red.
- The dry-run lock-order pin (`file_object_test.go:737-761`) stays green unchanged: the guard adds no statement.

**F6 — S1-F3 overtaken skip; RC-593** (`internal/service/document/sync_document.go`; tests in that package).
- Output: `ensureSyncDocumentPostWrite` also takes the attempt's `contentHash` and the location of the row `Upsert`
  read (`existing.Location`). After the re-read under the parse lock it proceeds per R5 (hash equal, or NULL with the
  same location); otherwise it unlocks and returns nil: no rename, no file row, no metadata, no auto-parse. `Upsert`
  still answers Skipped.
- Fixture needs (sol Q7): the metadata cells need a doc engine on the service (`writeSyncMetadata` is a no-op
  without one, `:425`), else drop the metadata assertion and say so; the auto-parse cells need a document with no
  ingestion task (the seed inserts a COMPLETED one, `sync_document_test.go:227`).
- Pins (R5 cells), the skip always carrying a different `SemanticIdentifier` and metadata from the row:
  - different hash (case 1 interleave): name, file row and metadata stay the change's; no parse started.
  - new-null (hash NULL, location moved): nothing written, no parse.
  - old-null (hash NULL, location unchanged, no task): today's writes and a parse is started.
  - equal (control): today's behaviour; `TestSyncSkipRealignsTheNameUnderTheParseLock` stays green.
  - the R2 pin (H0 → H1 → H0, equal hash, moved location): the file row names the current location.
  Mutants: drop the re-check → the different-hash cell red; treat NULL as equal regardless of location → new-null
  red; skip on every NULL → old-null red; file row from the unlocked row → the R2 pin red.
- Existing pin per R2: reword case 1 of `TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow`.

**F7 — test-only items** (no production file).
- S1-F6 (`internal/service/chunk/chunk_image_restore_test.go:273-286`): require the "insert refused" message and
  assert the put happened. Mutant: the production error replaced by another → red.
- S4-1 (`web/src/pages/agent/version-history/index.test.tsx`): mock the router search params (`?category=`), not
  `useIsPipeline`; the real hook runs. Run with the layer-7 web jest set-up (`u3-work/l7`, `l7/lead/notes.md`).
- P6 (`cmd/fork_mode_wiring_test.go:268-316`): the refusal's return must be a call (`errors.New`/`fmt.Errorf`), not a
  bare ident. Mutant `g1c-nilerr` (`return err`) → red.
- P2 (`cmd/fork_mode_wiring_test.go:232-260`, `migrateGuard` `:104`): the guard body's first statement is
  `if !requireMigration { return <error> }` and its second is the `Migrate` call. Mutant `n2-skip`
  (`if !needsMigration { return nil }` before `Migrate`) → red. The other P2 mutant and P1, P3, P4, P5, P7 stay
  binding on U14.

**D — doc unit** (`docs/develop/go_lab_rebase_prompt.md` in the worktree; the register in the main checkout).
- L108: S1-F2 deviates from the tag (`inThink` per stream, not per delta; the failover reset omitted, R3); the gate
  now returns the persisted status (S3-C2); the vision failure writes the snapshot (S3-C1); the replaced-image
  compare is by object name (R03's sentence `:1748-1749` updated).
- L32: the skip-path sentence (re-read under the lock; proceed on the same hash, or a NULL hash with the same
  location; else skip), RC-593; R6: the open item in L36 (`:2786-2788`) narrowed to its two remaining scenarios.
- L49: dataset folders are selected by type; the skills dedup picks folders by type; the merge refuses a
  non-folder; RC-592, RC-594; RC-601 named as open (C).
- Citation re-check: every L108/L32/L49 line number that cites a file F1-F6 changed, re-read at the new tree.
- Register (main checkout, lead): RC-592 and RC-593 FIXED with their rebase-prompt entries; RC-594 (registered
  `104f7f38e`, class B) FIXED. RC-601 (C) registered with r2. `git diff` the register before staging.

## 3a. Binding records from sol r2 (`../../review_u3fix_plan_sol_r2.md`, ACCEPT-WITH-FIXES; review cap reached)

These override §2-§3 where they differ; the implementer brief carries them verbatim.
- **R5 and the L32 text:** "the skip's locked re-read sees only end states" holds within one syncer process: the
  parse lock is an in-process mutex (`document_parse.go:44-80`), and L32 already assumes one syncer process
  (`go_lab_rebase_prompt.md:2474-2476`). Qualify R5 and the L32 sentence with that assumption. Across processes, a
  NULL hash at the same location may be another process's update in flight; pre-existing (today the skip writes
  unconditionally), not fixed.
- **R6:** "the lab covers metadata across revisions" holds within one process only (the tag serialised with a MySQL
  session lock, `43ee1ef65:sync_document.go:83`). The narrowed L36 item also names cross-process publish ordering.
- **F5 `initSkillsFolder`:** move the "Found duplicate folders" Warn under the two-or-more-folders condition and log
  the folder count.
- **F5 second skills cell:** `Query` has no ORDER BY, so the cell asserts as a precondition that the file is
  `existing[0]` (fail the test if not, or seed so the dialect's order puts it first and check), else the
  drop-the-typed-pick mutant can survive.
- **F6 metadata:** no fallback. Use the package's observing engine (`metadataLockFixture`,
  `metadata_lock_test.go:74-88`) so the metadata assertions bite.
- **F6 different-hash cell:** drop "no parse started" (the change creates its own task), or build it as an
  auto-parse skip over a non-auto-parse change on a fixture with no task; the latter is preferred.
- **R2 pin:** assert the file row's location equals the document's location (not that L0 was removed).
- Residual risks, all pre-existing (recorded in L32/L36 by the doc unit, none fixed here): cross-process NULL at the
  same location; cross-process metadata ordering; a metadata-only change under an unchanged hash; the Skipped vs
  error ack; a failed update that NULLs the hash but leaves the old task row (the skip then starts no parse); the
  window between the skip's unlock and its task check (`sync_document.go:452-467`); RC-601.

## 4. Verification (per unit, then for the batch)

- Package-scoped: `wp17run.sh test ./internal/service/` (F1, F3), `./internal/ingestion/service/` (F2, F3),
  `./internal/service/chunk/` (F4, F7), `./internal/dao/ ./internal/service/file/` (F5),
  `./internal/service/document/` (F6), `./cmd/` (F7). Logs under `build-wp17/u3-work/fix/`.
- Integration tier: compile `./internal/service/ ./internal/dao/` with the `integration` tag; MySQL tier for the gate
  test and `file_object_mysql_integration_test.go` (both reach changed code).
- Web: the S4-1 file under jest, then oxfmt/oxlint on it (A5 gates).
- Each mutant: overlay run log showing red, recorded in a mutant table (unit, mutant, test, rc).
- After staging: `git diff --quiet` rc 0, `git write-tree` = the new tree T4; `git diff --stat 3e38ece76 T4` lists
  only the files named above.
- Then 09g steps 4-6: freeze 3 (`refs/wp17/u3-end-code-3`), A3 rerun, A5 (web changed), Phase B in full on T4,
  round 2 (sol, `git diff 3e38ece76 T4` only), merge.

## 5. Questions for the sol review (r1, answered in `../../review_u3fix_plan_sol_r1.md`; round 2 checks the r2 rules)

Round 2 questions: (a) does R5's location rule tell old-null from new-null in every L32 end state, with no new
query; (b) does `initSkillsFolder`'s typed pick change anything beyond the merge's inputs; (c) does each Q7 pin now
fail under its mutant.

r1 questions:

1. F3: does the new gate result keep the lock order, the transaction body and every permanent case; is the mapping
   identical to `settleToTerminal`'s?
2. F5 / RC-592: is any caller of the folder merge left treating a non-folder as the folder?
3. F5 / RC-594: is the `initSkillsFolder` reach ruling (R1) right, and is leaving `initSkillsFolder` unfiltered
   correct?
4. F6 / RC-593: is skipping on a moved or NULL hash right in every L32 end state (R5), including an attempt
   mid-publish; does it change auto-parse for a document whose newer revision is still publishing?
5. R3: is the dropped failover reset really unreachable?
6. R6: what of the L36 open item does F6 settle?
