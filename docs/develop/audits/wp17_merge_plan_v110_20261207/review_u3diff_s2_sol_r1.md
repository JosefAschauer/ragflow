## Impact checked

Reviewer: codex gpt-6.2-sol (profile: default; newest Codex app binary, `-s read-only`, `-C /home/jo/rf/ragflow_go-wp17`, exit 0). The reviewer agent re-checked every Codex finding at T3 and added its own items (marked "agent").

CodeGraph is initialized on the main checkout (pre-merge). Codex ran `callers`, `callees` and `impact` over the slice's symbol candidates (it reports 184 definitions resolved), then re-read them at T3. The agent ran `codegraph callers` for the named-question symbols and re-read each at T3 with grep and Read.

| Symbol | Tool | Callers / readers found |
|---|---|---|
| `runServer` (T3 only; HEAD has the body in `main`) | codegraph (main: not present), T3 read | `main` (`cmd/ragflow_server.go:397`). The three `TestRunServer*` pins and `knowledge_compile_wiring_test.go` read its source through `parseRunServer`. |
| `checkForkMode` | codegraph callers: main `main:690`, `TestCheckForkModeRunsInTheFourUpstreamProcesses` | T3: `runServer:558`, `fork_mode_test.go:84` |
| `initForkMode` | codegraph callers: main `main:671`, two tests | T3: `runServer:526`, `fork_mode_test.go:43`, `fork_mode_runtime_test.go:43` |
| `StartHeartbeat` → `StartAdminHeartbeat` | codegraph callers on main: syncer, ingestor, api; T3 read (codegraph miss) | T3: `api/server.go:381`, `ingestion/ingestor/server.go:209`, `syncer/server.go:133`, `chatter/server.go:54`. The pin reads the same packages the binary imports (`cmd/ragflow_server.go:44,49,51,59`). `internal/server/syncer/server.go` is gone at T3. |
| `newAFileFromDataset`, `mergeDuplicateFolders(Tx)` | codegraph + T3 read (Codex; agent re-read) | `FileService.listFiles` → `initDatasetDocs` (`service/file/file_folder.go:99`) → `FileDAO.InitDatasetDocs` → `newAFileFromDataset` (`dao/file.go:578`) → `mergeDuplicateFolders` |
| `withMySQLMigrationLock` (HEAD `withMigrateLock`) | codegraph (HEAD helper), T3 read | T3: `runServer` → `migration.Migrate` → `withMigrationLock` → `withMySQLMigrationLock` |
| `SplitCombinedMetadataValues`, `GetDocumentStorageAddress` | codegraph + T3 read (Codex) | metadata setters and normalisation tests; document resolver (downloads, previews, parse admission) |
| `SetAPIServerHTTPPort`, `ResolvePort` | codegraph callers: main `main:600,605,607`, three config tests | T3: `runServer:450,459` only. The tag drops `ResolvePort`. |

All mutants in this file were traced by reading the pin code against the source. None was run.

## Recorded, not a finding

- `cmd/ragflow_server.go:447-473`: `var port int` is never assigned. `--port N` therefore fails with "invalid port 0", and the default API/admin name is `api_server_0` / `admin_server_0` unless a name is configured. HEAD used `ResolvePort`. This is the tag's code, recorded as G1-d with owner U11 (`PLAN.md:78`, `PLAN.md:340`). The lab compose commands pass no `--port` (`docker/compose.go-app.yml:82,150,182`).
- The tag drops the `--name` flag (`runServer:467` overwrites `arguments.Name` from the config). This is recorded in `inputs/res_G1.md:69`.
- `handler/file.go`: the four `operationLog.Code/Error` lines are gone because the tag removes `operationLog` from the file entirely (0 hits at the tag and at T3). `handler/dify_retrieval_handler.go`: `filterDifyRecords` now also runs on `retrievalFork`; at T3 it is the CE no-op stub (`handler/stub.go:38`).

## Findings (UNIT | VERDICT | TAG | REASON | EVIDENCE | SCOPE | STATUS)

### F1
S2 | **High** | MERGE-INTRODUCED | A root file listing merges a real dataset folder into an older same-owner **regular file** of the same name under `.knowledgebase`. It reparents the folder's children under the file and deletes the folder. After that, every root listing of the tenant fails. | Evidence:
- `dao/file.go:601`: the candidate query filters on `tenant_id/parent_id/name` and has no `type = 'folder'` filter.
- `:607-623`: the owned rows are deduplicated into `owned[0]`, ordered by `create_time ASC`.
- `dao/file_object.go:325-353`: `mergeDuplicateFoldersTx` checks the parent, name, tenant and owner, but not the type. It reparents the children and deletes the duplicate.
- Reachability:
  - `service/file/access.go:62-64` allows `OperationCreate` on the shared `.knowledgebase` row, so a regular file can be uploaded there.
  - `service/document/document_upload.go:375` (`newAFileFromKB`) filters `type = folder`, so the dataset's first upload creates a newer folder next to the file.
  - `InitDatasetDocs` now runs the per-dataset loop on every listing (`dao/file.go:572-594`).
- Aftermath:
  - `addFileFromKB` → `LockParentFolder` rejects a non-folder (`file_object.go:255`).
  - `InitDatasetDocs` returns the error, and `file_folder.go:99-101` fails the listing.
- HEAD (`72032afa8:internal/dao/file.go:529-535`) returned early once `.knowledgebase` existed, so it never re-ran the per-dataset dedup.
- The tag (`43ee1ef65:internal/dao/file.go:626-643`) could pick the regular file, but it never merged or deleted.
- Rulings: C11 (`PLAN.md:226`) is "the tag's owner match plus the L49 same-owner dedupe", and drop row 2552 is RULED on it. L49 (`go_lab_rebase_prompt.md:3541`) is "Duplicate-folder merges" throughout. The resolution follows C11 in form, but it widens the reach in two ways: the dedup now runs on every listing, and it runs over untyped candidates. Neither ruling covers merging a folder into a non-folder, so the RULED class does not cover this effect.
- Reach links, agent-checked at T3:
  - `FileService.UploadFile` checks the parent only with `OperationCreate` (`service/file/file_upload.go:52`). That check passes on the shared `.knowledgebase` row (`access.go:62-64`).
  - The uploaded row has `UserID = CreatedBy = uploader` (`file_upload.go:~143-146`), so `ownedBy` matches when the uploader owns the dataset.

| SCOPE: `newAFileFromDataset` candidate selection (`type = 'folder'`), and a type check in `mergeDuplicateFoldersTx`'s locked validation; a pin for an older regular file next to a newer dataset folder through `InitDatasetDocs`. | VERIFIED (agent read the full path at T3. Codex also replayed it in SQL. The agent did not run it.)

### F2
S2 | **Low** (Codex: Medium) | PRE-EXISTING | A successful `--migrate` can report failure. If `cancel(nil)` lands while the lock watcher's `IS_USED_LOCK` query is in flight on the pinned session, go-sql-driver v1.7.0 closes that socket. `RELEASE_LOCK` then fails, and `err` becomes "release database migration lock". | Evidence:
- `migration/lock.go:104-126`: the watcher queries with `runCtx`, and `cancel(nil)` runs right after `run` returns.
- `:132-145`: the release runs on the same `conn`.
- The driver's `startWatcher` calls `mc.cancel` on ctx done (`go-mod/github.com/go-sql-driver/mysql@v1.7.0/connection.go:605-625`).
- HEAD has the identical sequence (`72032afa8:internal/dao/migration.go:1396-1425`).

The lock itself is freed when the session closes, and the migration is idempotent, so a rerun succeeds. That is why the agent grades it Low. | SCOPE: the watcher shutdown in `withMySQLMigrationLock` (stop the watcher before cancelling an in-flight query, or run the health query on a context that is not cancelled at completion). Production bug register, not this merge. | VERIFIED

### F3
S2 | **Low** | MERGE-INTRODUCED | The moved user-delete keep test no longer calls the production `GetDocumentStorageAddress`; it re-implements the lookup with DAO reads. A resolver regression would no longer fail this test. | Evidence:
- HEAD `72032afa8:internal/admin/user_delete_keep_test.go:168-171` called the resolver.
- T3 `internal/service/user_delete_keep_test.go:168-178` re-implements it. Its comment cites the `service/document` → `service` import cycle.
- The move follows C24 (`PLAN.md:239`: "Move to package `service`"), and drop row 1024 is FILE-GONE/RULED with "Moved by C24." C24 rules on the move, not on replacing the resolver call. The recorded class is right for the file, but it does not cover the weakened assertion.

The user-delete effect itself (F kept, P/f.pdf) is still asserted. The resolver has its own tests in `service/document`. The path overlaps S1. | SCOPE: that test only (for example, an external `_test` package that can import both). | VERIFIED

### F4
S2 | **Low** | MERGE-INTRODUCED | The tag's `TestSplitCombinedMetadataValues_MixedListKeepsNonStrings` is gone. No retained test pins a map element keeping its position next to split strings in one list. | Evidence:
- The tag has the test at `43ee1ef65:internal/common/metadata_utils_test.go:138-163`.
- T3 `metadata_utils_test.go:68-130` (`_MixedList`) covers strings and numbers only. The map case at `:76` is a list of maps only.
- There is no row in `dropped_final_explained.tsv`; it covers lab-side drops only.
- Production keeps the order today (Codex). L7 (`go_lab_rebase_prompt.md:324-352`) requires `SplitCombinedMetadataValues` to follow the fork's `_split_combined_values` exactly. Its "empty strings are values" line is about `UpdateMetadataTo`. The agent did not check whether the tag's `""` cell matches the fork. | SCOPE: re-add the map-position cell; take the `""` cell only if it matches the fork. | VERIFIED (test absence and coverage; the production order and the reason for the drop are CODEX-ONLY)

## Named questions: pin robustness (all Low, MERGE-INTRODUCED)

These pins were written by U3 layer 6. HEAD had only `TestMainWiresForkModeAroundInitDB` (`72032afa8:cmd/fork_mode_wiring_test.go:15-80`), with no Migrate-guard, standalone or heartbeat pin. Every pin below checks the merged code's real shape: each passes on T3 (lead gate `lead/g3_cmd_r4.log`; Codex cites `u3-work/end/b2.test.log:68`). The question each item answers is which mutant of T3 it misses. "r2" marks the five recorded Neon r2 gaps (`report_layer6.md:115-121`). "beyond r2" marks a miss outside the recorded wording.

### P1 (r2-1): `mentionsIdent` accepts any `err` identifier
`cmd/fork_mode_wiring_test.go:58-67`, used at `:215`.
- T3 shape: `ragflow_server.go:558-560` is `if err = checkForkMode(ctx, serverType); err != nil { return fmt.Errorf("fork mode check: %w", err) }`, which matches.
- Missed mutant: `return (&struct{ err error }{err: nil}).err` (Codex), or `return fmt.Errorf("…: %w", holder.err)`. The process then exits 0 after a failed profile check.
- Plausibility: contrived. Every realistic swallow (a log first, `return nil`) is red. SCOPE: `mentionsIdent` → require the plain `err` ident as an argument. VERIFIED.

### P2 (r2-2, plus beyond r2): statements in the Migrate guard before `Migrate` are unchecked
`migrateGuard` `:104-126`; pin `:232-260`.
- T3 shape: `:545-554`.
- Missed mutants:
  - `n2-skip`: insert `if !needsMigration { return nil }` (or `if serverType == common.ServerTypeMigrate && !needsMigration { return nil }`) before `:549`. Explicit `--migrate` then skips the versionless lab hook: the P-M6c regression this pin is named for. Plausible as a fast path copied from version-based migration.
  - **beyond r2**, `n2-flip`: `:546` `if !requireMigration` → `if requireMigration`. Effect: `--migrate` and standalone are refused, and `--api`/`--ingestor`/`--admin` migrate a pending database. The pin checks the `requireMigration` assignment (`:251-254`) but not its use. Low plausibility, high impact.
- SCOPE: the pin; require `if !requireMigration { return <error> }` as the guard body's first statement and `Migrate` as its second. VERIFIED.

### P3 (r2-3, plus beyond r2): heartbeat position relative to the shutdown wait is unchecked
`internal/server/bootstrap/admin_heartbeat_test.go:115-180`.
- T3 shape: all four sites are the Init of a top-level `if`, before the wait.
- Missed mutants:
  - `n3-late`: move `chatter/server.go:54-57` below `<-ctx.Done()` (`:64`). No heartbeat is sent while serving. Plausible in a reorder.
  - **beyond r2**, `n3-defer`: at any site, swap to `defer hb.Stop(); defer hb.Wait()`. Deferred calls run last-in first-out, so `Wait` runs first and blocks on `done`. Only the loop's `<-stop` branch closes `done` (`utility/scheduled_task.go:64-80`), and `Stop` is what closes `stop` (`:109-119`), so shutdown hangs. The pin never reads the `if` body. A deferred-pair swap (or dropping the defers) is a plausible slip.
- SCOPE: the pin; require that the heartbeat statement index is below the wait statement's index, and that the body is `Stop` then `Wait` in run order. VERIFIED.

### P4 (r2-4): `topLevelCalls` counts a call on the right of `&&`/`||` in an if Cond
`:72-100`.
- Reach: in `runServer`, only `dao.InitDB` and `engine.InitMessageQueue` can sit in a Cond (`initForkMode` has no result, `NeedsMigration` has two, `checkForkMode` is shape-checked).
- T3 shape `:532`, `:593` matches.
- Missed mutant (Codex, stronger than the agent's `dao.InitDB` one): `if serverType == common.ServerTypeIngestion && engine.InitMessageQueue() != nil { return … }`. API and admin then skip queue init, but `knowledge_compile_wiring_test.go:52-58` still passes "unconditionally before the publisher". Plausible if queue init is mistaken for ingestor-only.
- The same hole lets `cond && dao.InitDB() != nil` pass the Wires pin and G1-c's `initDBAt` (`:293`).
- SCOPE: `topLevelCalls` → record Cond calls only when they are not under a short-circuit operand. VERIFIED.

### P5 (r2-5, plus beyond r2): the pre-guard `--migrate` return check
`:243-250`.
- T3 shape: no `--migrate` return before `:545`. The only one is `:555-557`, after the guard, which is correct.
- Missed mutants, each of which skips `Migrate` for `--migrate`:
  - `if (serverType == common.ServerTypeMigrate) { return nil }`;
  - `… || ctx.Err() != nil`;
  - a log statement before the `return`;
  - **beyond r2**: `if serverType == common.ServerTypeMigrate && !needsMigration { common.Info("up to date"); return nil }`. A `&&` condition is not `isServerTypeMigrate` either. This is the most plausible real regression (a "skip when up to date" shortcut).
  - **beyond r2**: `switch serverType { case common.ServerTypeMigrate: return nil }`.
- SCOPE: the pin; reject any pre-guard statement that can return while `serverType == Migrate`, for example by requiring that no top-level statement before the guard contains a `return` whose enclosing conditions mention `common.ServerTypeMigrate`. VERIFIED.

### P6 (G1-c, first review): `TestRunServerRefusesStandaloneUnderForkMode`
`:268-316`.
- T3 shape matches: `initForkMode()` ExprStmt `:526`, refusal `:529-531`, `if err = dao.InitDB()` `:532`.
- `forkmode.Enabled()` is set by `initForkMode` from the config's doc engine only (`fork_mode.go:17-20`), and nothing before `:529` opens the database (`dao.DB` is assigned only in `dao.InitDB`, `dao/database.go:693`; the basis is a read of `runServer` plus that grep), so the pinned position really is "before the database opens".
- The lab starts each mode explicitly (`compose.go-app.yml:82,150,182`), so the refusal does not touch the lab runtime.
- Missed mutant `g1c-nilerr`: `:530` → `return err`. At that point `err` is nil: its last assignments at `:441`, `:450`, `:459`, `:468`, `:493` and `:498` are each nil-checked. The pin rejects only a literal `nil` ident (`:305`). Effect: a standalone start under fork mode exits 0 without a message (`main:397`). The database stays safe, but supervisors see success. Plausible as a copied error return.
- False reds (the pin is stricter than needed; not a gap): the reversed operand `common.ServerTypeStandalone == serverType` (`isStandalone` is one-sided, unlike `isServerTypeMigrate`), and `err = dao.InitDB()` as a plain statement (`initDBAt` stays -1).
- SCOPE: the pin; require that the returned expression is a call (`errors.New` / `fmt.Errorf`) or is otherwise not a bare ident. VERIFIED (agent and Codex independently).

### P7 (beyond r2, agent): `checkForkMode` has no upper bound
- The Wires pin orders `checkForkMode` after `Migrate` only.
- Missed mutant: move `:558-560` below `server.StartServer` (`:625`). The fork profiles are then checked after the services start.
- Plausibility: low. SCOPE: the pin; require that it comes before `engine.InitDocEngine` or `server.StartServer`. VERIFIED.

## Coverage
- The agent read:
  - the merged `runServer`, `standaloneRun` and `startStandaloneService` in full;
  - the remerge hunks of `handler/{dify_retrieval_handler,document,document_apply_parser_config_test,error,file}.go`, `docker/entrypoint.sh`, and part of `dao/database.go`;
  - the F1-F4 code paths.
- Codex reports covering the 119-path, 273-hunk slice. The agent read Codex's final report, not its whole 14k-line log, so every other hunk is CODEX-ONLY clean. The agent did not independently re-review `admin/service.go`, `server/api/server.go`, `bootstrap/args.go`, `dao/file.go` outside F1, or the entity and storage hunks.
- Every Codex finding was re-checked at T3 (all VERIFIED; F4's production-order claim is CODEX-ONLY). Every named-question answer was traced by both reviewers, with no disagreement.

## Tree state after the review
- `git -C /home/jo/rf/ragflow_go-wp17 diff --quiet`: rc 0.
- `git -C /home/jo/rf/ragflow_go-wp17 write-tree`: `3e38ece769197c678821e66a28105d976cd41188`.
- `git --no-optional-locks status --short`: the only untracked entries are `.codegraph/` and `.serena/`. Their birth times (2026-12-07 22:12, 2026-12-08 09:26) predate this run. Codex's CodeGraph tooling started a daemon and wrote `daemon.pid`, `daemon.sock`, `writer.pid` and the db WAL/SHM inside the existing `.codegraph/` at 11:37:56-58 (the Codex start). These are untracked tool state, not tree content. The staged entries are the merge state against HEAD.

## Verdict
**ACCEPT-WITH-FIXES.** F1 is a High, merge-introduced, localised fix in `dao/file.go` / `dao/file_object.go`, and it needs a pin. F3 and F4 are Low test restorations. F2 goes to the production bug register (pre-existing). P1-P7 are Low pin-robustness gaps; the strongest are P2 `n2-skip`, P5 `&& !needsMigration`, P3 `n3-defer` and P6 `g1c-nilerr`. Codex's own verdict was REVISE, driven by F1. The agent grades it ACCEPT-WITH-FIXES because the fix is confined to one DAO path and needs no resolution rework.

Counts: High 1, Medium 0, Low 10 (F2-F4, P1-P7). MERGE-INTRODUCED 10, PRE-EXISTING 1, UPSTREAM-OWN 0.
