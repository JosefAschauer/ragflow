# U14 scratch records: R23, R38, R9, R41, R42, R44, R47, R65

Basis: code at tip 3bc93af1a (worktree /home/jo/rf/ragflow_go-wp17). Doc anchors are line numbers in HEAD `docs/develop/go_lab_rebase_prompt.md` (`git show HEAD:...`). The worktree copy of that file has uncommitted edits by another writer (`git status`: M, 124 insertions, 73 deletions), so its line numbers differ and were not used for anchors. Lines marked INFERRED were not run.

Summary of items that did not hold as written:
- R23: the two lock names are not both in tip code. The older name exists only in the pre-merge lab tree (`/home/jo/rf/ragflow_go` HEAD 1f50e7141). The clash is a cut-over between old and new binaries. PLAN.md:717, not 714-716, holds the claim.
- R38: "unreachable after a baseline" holds for a database this build baselined. It does not hold for a versioned database that a build without the lab tables migrated (INFERRED reach; PLAN.md:67 covers foreign DBs). Two runner.go ranges and one database.go range in L38 are stale.
- R9: the claim that `SeedSystemSettings` runs in the unlocked tail of both modes is wrong at tip. It runs only in the baseline, under the lock. The rename was also not recorded in L41.
- R41: "two" tests is stale. Three tag-file tests carry `forkmodetest.Off` at tip, matching R21 (three files). R21 needs no change.
- R42: no test file was deleted. The test function and its fake engine were removed from `document_test.go` in commit 3d9a070f8.
- R44: holds at the code. The record does not yet state the behaviour change.
- R47: holds. Both comments are quoted below.
- R65: the cycle claim holds. The "export shim" claim understates the blocker: the fixture also needs the unexported `deletionStorage`.

---

## R23 — two migrate lock names at cut-over (L18)

Doc anchor: L18 bullet "One migrator at a time" at HEAD :1026-1044 (MySQL sub-bullet :1032-1037). No other text in L18 names the old lock or the cut-over (HEAD grep for `ragflow_migrate` and `cut-over` finds nothing).

Source: PLAN.md:717 (the bullet "The two migrate lock names do not exclude each other at cut-over; the deploy stops the app first."). The brief's PLAN.md:714-716 holds other bullets.

Proposed text (insert as a new sub-bullet after HEAD :1044, the end of the "One migrator at a time" bullet):

  - Cut-over (WP17 U14): the pre-merge lab build locked `GET_LOCK('ragflow_migrate:<database>')` through `withMigrateLock` (name at `migrateLockName`, pre-merge `internal/dao/migration.go:1331-1353` on `/home/jo/rf/ragflow_go` HEAD 1f50e7141). This build takes `CONCAT('ragflow:migrate:', MD5(DATABASE()))` (`internal/migration/lock.go:36`) and, on Postgres, `hashtext(concat('ragflow:migrate:', current_database()))` (`lock.go:153`). The names do not exclude each other, so a pre-merge `--migrate` running beside a merged one is not serialised. The deploy stops the app first (PLAN.md:717; the deploy sequence was not checked in code).

Evidence:
- `internal/migration/lock.go:36` — MySQL name is `ragflow:migrate:` + MD5(DATABASE()); the comment at `:34-35` says named locks are server-wide.
- `internal/migration/lock.go:153` — Postgres key uses the same prefix.
- `internal/dao/migration.go` at tip (3bc93af1a) — no `withMigrateLock`, `migrateLockName` or `ragflow_migrate` (git grep empty). Only the main checkout HEAD 1f50e7141 has them: `git -C /home/jo/rf/ragflow_go show HEAD:internal/dao/migration.go` lines 1327-1353.
- `internal/dao/database.go:641` — `InitDB()` takes no migrate argument at tip; no lock in it.

Disagreement: the brief reads as if two names coexist in tip code. They do not. The clash is between the old binary (old name) and the new binary (new name). Postgres had no lock in the old tree (the old `withMigrateLock` ran fn "without a lock" off MySQL, per that tree's comment), so the cut-over risk on Postgres is the absence of any old lock, not a name clash (INFERRED from the old tree's comment; the metadata Postgres DB is unused by the lab per L41).

---

## R38 — "after a baseline the stamp refusal is unreachable" (L38)

Doc anchor: L38 `Limits, binding on later work` list; add a new L38-h after L38-g. L38-g is HEAD :3091-3097; the next bullet (`- chunk_method values on the upstream-profile document PATCH`) starts at :3098. Insert before :3098.

Source: inputs/u2/report_layer2.md:55-56 (the bullet "Backfill-marker gap" and its continuation "That is unreachable after a baseline. Record it in L38 (U14)."). The brief said :56; the bullet starts at :55.

PLAN.md:67 (the D2 row) says a foreign v1.1.0 database is a recorded limit, out of scope for this merge, reading "Neon's, not lead-verified".

Code facts (tip):
- `internal/dao/migration.go:1554-1556` — `migrateForkSettingsBackfill` returns nil when `ForkDatasetProfile` or `ForkDocumentConfig` has no table, before `markForkSettingsBackfilled` (`:1582`). No marker is written.
- `internal/dao/migration.go:1494-1501` — `requireForkSettingsBackfill` refuses (`errForkSettingsNotBackfilled`) when the marker is absent, whether or not profiles exist.
- `internal/migration/runner.go:68` — `NeedsMigration` calls `forkStepsReady` (`dao.ForkStepsReady`, `internal/dao/fork_steps.go:38-51`); a pending step makes it true.
- `internal/migration/runner.go:101-103` — a versioned database is not re-baselined; `migrate` skips the baseline when `initialized`.
- `internal/dao/database.go:623-624` — `autoMigrateModels()` lists the two fork tables; AutoMigrate runs only from `MigrateLegacy` (`database.go:719`, reached only as the baseline, `runner.go:110`) and from the SQLite store path. The lab's `--migrate` steps do not create fork tables.

Proposed text (new bullet):

  - L38-h (WP17 U14): on a versioned database with no fork tables, `migrateForkSettingsBackfill` returns before it writes the `fork_settings.backfill` row (`internal/dao/migration.go:1554-1556`). `requireForkSettingsBackfill` (`:1494-1501`) then refuses every server mode through `NeedsMigration` (`internal/migration/runner.go:68`), and `--migrate` does not clear it. The fork tables come only from the baseline's AutoMigrate (`internal/dao/database.go:623-624`, `:761`), so a database this build baselined cannot reach this state. A versioned database that a build without the lab tables migrated can reach it: the foreign-database case of PLAN.md:67 (D2), a recorded limit, not changed in this merge (INFERRED from the code; not run).

Stale cites in L38 (corrections, tip line numbers):
- HEAD :3064 `(database.go:724-741)` — the non-SQLite branch starts at `internal/dao/database.go:737` (`} else {`); the layout call is at `:741`. Correct to `database.go:737-741`. Lines 724-736 are the SQLite branch.
- HEAD :3094 `internal/migration/runner.go:53-76,130-144` — `NeedsMigration` is `:53-73` (`:74-76` are blank or the comment before `migrateForkSteps`); `readVersion` is `:131-145` (`:130` is blank). Correct to `runner.go:53-73,131-145`.
- HEAD :3065 `internal/migration/runner.go:104-116` — correct (`:104` `if !initialized`, `:116` closing brace).

Disagreement: the report's "unreachable after a baseline" holds only for a database this build baselined. The source's wording does not say "versioned, lab-untouched". The code path is reachable on a foreign versioned database (INFERRED).

---

## R9 — SeedSystemSettings and the column-width step (L41)

Doc anchor: L41 bullet "Migrate (`--migrate`, marker `v1.0.0.1`)" at HEAD :3373-3377. Sentence to replace: HEAD :3375-3376 (`migrateNameColumnWidths in RunMigrations, all inside the L18 lock; SeedSystemSettings in the unlocked tail of both modes (the deploy migrates before any server starts, so the seed race of processes starting together cannot occur).`).

Check on L38 (around HEAD :3064-3065): it records baseline-only for `migrateModelTypeLayout` ("since v1.1.0 that baseline runs only on an unversioned database (`runner.go:104-116`)"). It does not name `SeedSystemSettings`. HEAD grep for `SeedSystemSettings|migrateNameColumnWidths` finds only :3376.

Code facts (tip):
- `internal/dao/database.go:827` — the only call to `SeedSystemSettings`. It sits inside `MigrateLegacy` (`database.go:719`, `:824-829` after the SQLite/non-SQLite split).
- `internal/dao/system_settings_seed.go:51` — `SeedSystemSettings` definition. Its comment (`:47-50`) talks of "restarts", but the only call graph is the baseline.
- `internal/migration/legacy.go:11-12` — `migrateLegacy` wraps `dao.MigrateLegacy`.
- `internal/migration/runner.go:84-89` — `Migrate` runs `migrate(ctx, locked, migrateLegacy, ordered)` under `withMigrationLock`.
- `internal/migration/runner.go:104-116` — the baseline runs only when `!initialized`; `:110` calls `baseline` (MigrateLegacy).
- `database.go:749` — `RunMigrations` is called from `MigrateLegacy`, so `migrateColumnWidths` is baseline-only too.
- `internal/dao/migration.go:87` — `migrateColumnWidths(ctx, db)` inside `RunMigrations` (`:41`). Definition at `:166` (comment `:158-165`). The old name `migrateNameColumnWidths` is gone at tip (git grep empty).
- `cmd/ragflow_server.go:560-563` — server modes refuse on `NeedsMigration`, so no server mode runs the baseline. There is no "unlocked tail of both modes" at tip; `dao.InitDB()` (`database.go:641`) has no migrate branch.

Proposed replacement for HEAD :3375-3376:

  `migrateColumnWidths` (was `migrateNameColumnWidths`, `internal/dao/migration.go:166`, called at `:87`) in `RunMigrations` (called from the baseline at `internal/dao/database.go:749`), all inside the L18 lock; `SeedSystemSettings` (`internal/dao/database.go:827`) also runs only in the baseline `MigrateLegacy`, under the same lock (`internal/migration/runner.go:84-89`, `:104-116`). It is not in an unlocked tail: no server mode runs it, because they refuse on `NeedsMigration` (`cmd/ragflow_server.go:560-563`).

Disagreement: the seed-race reasoning ("the deploy migrates before any server starts") is correct in conclusion but the stated mechanism is wrong. No seed runs outside the lock at tip.

---

## R41 — "Two upstream tests run with forkmodetest.Off" (Q-TT)

Source: handover_20261208f_lab_next.md:83 ("The tag's two upstream tests run with `forkmodetest.Off` (Q-TT).").

Doc anchor: R21 at HEAD :4995-4998 (three files, not two).

Tip facts: three tag-file tests call `forkmodetest.Off` (`git grep` on the tip, each name also present in the tag 43ee1ef65):
- `internal/ingestion/service/doc_state_test.go:93` — `TestRemoveDroppedChunksDeletesTheRowsAReparseLeftOut` (enclosing func at `:92`; tag `doc_state_test.go:72`). The same file carries lab cells, e.g. `TestRemoveDroppedChunksKeepsForkProfileRows` (`:123`, the lab cell, not Off-marked by itself; its own `forkmodetest.On` is at `:124`).
- `internal/agent/tool/retrieval_batch_test.go:103` — `TestNLPRetrievalAdapterBatchesDatasetAuthorization` (enclosing `:102`; tag `:101`).
- `internal/server/bootstrap/retrieval_test.go:85` — `TestWorkflowRetrievalUsesSharedDatasetEmbedding` (enclosing `:84`; tag `:83`).

Provenance of the count: report_layer5_r2.md:158-159 named two (`TestNLPRetrievalAdapterBatchesDatasetAuthorization` and `TestRemoveDroppedChunksDeletesTheRowsAReparseLeftOut`). report_layer5_r3a.md:145-146 added the bootstrap test. report_layer5_r3b.md:28 lists "the three tag tests". So the handover's "two" predates r3a.

Proposed text: no change to R21 (its three files and lines match tip). Add to R41 record: "The handover's 'two' (12-08f) is superseded: three tag tests carry `forkmodetest.Off` (R21)."

Disagreement: the handover count is stale, not the doc. Also: report_layer5_r2.md:140-142 describes four tag-origin files already carrying `forkmodetest.Off` (`handler/dataset_list_test.go`, `service/dataset/create_test.go`, `service/dataset/list_test.go`, `service/document/document_applykb_chain_test.go`). Those four are also in the tag (checked), so the precedent claim holds (INFERRED beyond the tag check).

---

## R42 — the deleted "author kept when SearchMetadata is stale" test (L6)

Doc anchor: L6 bullet on `BatchUpdateDocumentMetadatas` at HEAD :297-301; the sentence "no test pins the opposite. Register RC-564 (C) records the loss." is at :300-301.

Sources: inputs/u3/report_layer4_r1.md:88 (Q7, the question only, no file named). inputs/u3/u14_lsection_items.md:187 (R22: "the test file was deleted"). The second claim is wrong.

Git facts:
- Commit 3d9a070f8 (`fix(metadata): correct type conversion and save behavior (#22655)`, in the range 72032afa8..3bc93af1a) edits `internal/service/document/document_test.go`. Its diff removes `type staleSearchMetadataDocEngine` (merge-base :519), its `SearchMetadata` method (:523), and `func TestBatchUpdateDocumentMetadatasDoesNotReplaceWhenCurrentSearchIsStale` (merge-base :4387). `git show 3d9a070f8 -- internal/service/document/document_test.go` shows the removed lines.
- `git log --diff-filter=D --name-only 72032afa8..3bc93af1a -- 'internal/service/document/*'` lists no deleted file. The file `document_test.go` still exists at tip (`git cat-file -e 3bc93af1a:internal/service/document/document_test.go` succeeds).
- Tip grep for `DoesNotReplaceWhenCurrentSearchIsStale` and `staleSearchMetadataDocEngine`: empty.
- The removed test asserted `got["author"] == "alice"` after a batch update with a stale search, and `category == "paper"` (merge-base `document_test.go:4387-4413`).

Proposed text (replace "no test pins the opposite" with):

  ... did not return are lost; no test pins the opposite. The test that asserted the opposite (`TestBatchUpdateDocumentMetadatasDoesNotReplaceWhenCurrentSearchIsStale`, with its fake `staleSearchMetadataDocEngine`, in `internal/service/document/document_test.go` at the merge base) was removed by commit 3d9a070f8; no file was deleted. Register RC-564 (C) records the loss.

Disagreement: R22's "the test file was deleted" is wrong. It was a test function plus its fake engine inside a file that stays.

---

## R44 — unknown chunk_method no longer joins the multi-field error (L34)

Doc anchor: L34 paragraph "The `chunk_method` vocabulary on this upstream-profile PATCH route..." at HEAD :2753-2764. Insert after :2764 (the paragraph's last line).

Sources: inputs/u3/report_layer4b_r3.md:76-79 (F-R3-3, the behaviour change). inputs/u3/report_layer4b_r5.md:25-28 is the QL34 addendum (padded name trimmed, `"   "` refused). It is not the unknown-chunk_method claim. HEAD :2756-2759 already records the padded case (`TestUpdateDatasetDocumentPaddedChunkMethod`, HEAD :2758-2759).

Code facts (tip):
- `internal/service/document/document_dataset_update.go:618-620` — `req.fieldErrors(present)` returns before the chunk_method registry check. An error there ends the PATCH.
- `internal/service/document/document_dataset_update.go:874-934` — `fieldErrors` checks chunk_method only for a type error (`:888-889`) and the max_length 65535 constraint (`:892-897`, via `maxLengthField` `:942-952`). It never calls the registry.
- `internal/service/document/document_dataset_update.go:638-658` — the registry check (`pipelinepkg.DefaultRegistry()`, `registry.IsValid`, error `unknown builtin parser_id: <trimmed>` at `:655-657`). It is reached only when `fieldErrors`, `validateImmutableDocumentFields` and the name check pass.
- `internal/service/document/document_dataset_update.go:604` — `validateDatasetDocumentUpdate`; caller `:277`.

Proposed text (append after HEAD :2764):

  Behaviour change (WP17 U3, F-R3-3): on this route an unknown non-empty `chunk_method` is not a field-error line. With another field error, the PATCH answers the multi-field message (`document_dataset_update.go:618-620`, `fieldErrors` `:874-934`) and the registry check (`:655-657`) is not reached. Alone, it answers `unknown builtin parser_id: <value>` (`:655-657`). The fork-vocabulary expectations that listed it were dropped (`inputs/u3/report_layer4b_r3.md:76-79`).

Disagreement: none. The source's "answered by the tag's own check" refers to the registry check at `:651-657`; I did not verify it against the tag's file, so it is not claimed as tag code.

---

## R47 — router comment at the wiki-version registration (L-section doc HEAD :5029-5030)

Doc anchor: HEAD :5029-5030 (the seams list, bullet for `internal/router/router.go:537`). Its sentence "the comment `router.go:534-536` says so" should quote both comments.

Source: inputs/u3/report_layer5_r3a.md:134-137 (C46 comment reword: "The tag text names workspace commit routes as enterprise-only, which is false once the lab serves them").

Verbatim, lab (tip, `internal/router/router.go:534-537`):

  // The lab serves the file commit routes above itself (D1). Only the
  // wiki page version routes are enterprise-only; the community build
  // registers none here.
  registerWikiPageVersionRoutesEE(v1)

Verbatim, tag (`git show 43ee1ef65:internal/router/router.go`, line 438-439):

  // Wiki page history and workspace commit routes are enterprise-only.
  registerWikiPageVersionRoutesEE(v1)

Proposed doc text (replace "the comment `router.go:534-536` says so" with): "the comment at `router.go:534-536` says the lab serves the file commit routes itself (D1) and that only the wiki page version routes are enterprise-only. The tag's comment at the same call (`43ee1ef65:internal/router/router.go:438`) reads 'Wiki page history and workspace commit routes are enterprise-only.' and is kept out of the merged file."

Disagreement: none. Note the tag comment is not kept verbatim; the lab comment is merged.

---

## R65 — S2-F3, external-package form of the keep test (no doc anchor given)

Sources: inputs/u3/u3_diff_review_dispositions.md:44 (S2-F3 "Not restored in U3; the external-package form is recorded for U14"). /home/jo/rf/ragflow_go/docs/develop/audits/handover_20261209h_lab_next.md:17.

Doc anchor: none exists for this test at HEAD (grep for `user_delete_keep`, `newKeepFixture`, `import cycle`, `GetDocumentStorageAddress` finds nothing). Proposed home: a new bullet in the L108 R-list (HEAD :4878-5070; the R-list starts near :4995), next to R21 (:4995).

Code facts (tip):
- `internal/service/user_delete_keep_test.go:17` — `package service` (in-package test). The moved span is `:164-178`; the comment at `:168-170` says "(service/document imports service, so this package's tests cannot call it: import cycle.)". The production call is `document.GetDocumentStorageAddress` (`internal/service/document/document_crud.go:27`, method on `DocumentService`).
- `internal/service/document/document.go:23` and `internal/service/document/document_list.go:13` — both import `"ragflow/internal/service"`. So an in-package test in `service` that imports `service/document` is a cycle. Confirmed.
- `internal/service/*.go` (non-test) — no file imports `ragflow/internal/service/document` (grep count 0). The cycle is only for an in-package test, as stated.
- `internal/service/user_delete_commit_mysql_integration_test.go:4` — `package service_test`. So an external test package already exists in that directory (precedent for the external form).

Disagreement: the disposition says the external form "would need an export shim for `newKeepFixture`". The fixture also depends on the unexported test type `deletionStorage` (`internal/service/user_delete_test.go:79`, with methods at `:88-97`) and on `k.mustDelete` in the same file. So the external form needs more than one shim (or a copy of the fixture and the storage double into `service_test`). The cycle claim itself holds.

Proposed R65 text (new bullet): "S2-F3 (WP17 U3, not restored): `internal/service/user_delete_keep_test.go` (package `service`, tip :164-178) reads D2's storage address by DAO calls instead of `document.GetDocumentStorageAddress` (`internal/service/document/document_crud.go:27`), because `service/document` imports `service` (`document.go:23`, `document_list.go:13`), so an in-package test cannot import it. An external `service_test` package would need the unexported fixture (`newKeepFixture`, `:40`) and the storage double (`user_delete_test.go:79`) exported or copied. Recorded for a later unit, not in U3."

---

## Impact checked
Not a code change; no edits made. Read-only: git show, git grep, git log, awk/grep on source and doc. Symbol lookups used grep and git grep (CodeGraph not queried; these are literal and history checks).

## Notes on the run
- The worktree doc `docs/develop/go_lab_rebase_prompt.md` was modified by another writer during this run (`git status`: M, 124 insertions, 73 deletions). I used `git show HEAD:` line numbers for every anchor.
- I briefly wrote a temporary copy of HEAD's doc into the u14 directory and deleted it; no residue (`ls` count 0).
