# Implementer brief: RC-68 R1 (WebDAV lazy fetch, gone sentinel) + RC-745 (Google rate-limit reasons)

Worktree `/home/jo/rf/ragflow_go-rc68r1`, branch `rc68/r1`, base `a1b0d83c5c` (codegraph-indexed, anchors 33/33).
Design (binding, read it whole, the "Brief-time amendments" section included):
`/home/jo/rf/ragflow_go/docs/develop/audits/rc68_sync_20261214/DESIGN.md`.
Gate: `/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc68_gate.sh` (read its header).

## Hard facts (verified by the lead on `a1b0d83c5c`)

- The repo rules are in `/home/jo/rf/ragflow_go/.claude/CLAUDE.md`:
  - Go tests only through the runner below, never raw `go test` or `go build`.
  - New tests are Go tests.
  - Leave `.serena/` and `.codegraph/` alone.
- Code lookup: CodeGraph first (`codegraph explore|callers|impact <symbol>`, run in the worktree). Use Serena
  `find_referencing_symbols` for callbacks and method values; it is the LSP. Grep and Read are for literals and prose.
- The runner is `docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh`. The gate calls it.
  - The test container has no network (unit tier).
  - The `it` key uses the mysql runner: a throwaway database in the lab MySQL, dropped on exit. No Qdrant.
  - Runs are serialized by `flock` (`build-wp17/.unit.lock`). Another unit's run can make yours wait, which is
    normal.
- `recordTaskEvent` is a no-op in this build (`internal/syncer/stub.go:11`, `//go:build !ee`).
  - Do not touch `stub.go`: it is outside the allowlist, and enterprise stubs are AGENTS.md territory.
  - Event text cannot be asserted. R1 pins the outcome.
- `processDocuments` (`sync_runner.go:362-389`) continues after a failed document and returns the first error.
- `processDocument` (`:431`): the inner `blob, err :=` at `:459` shadows the named `err` that the `[ERROR]` defer
  reads (`:434-443`). The gone mapping must `return service.DocumentUpsertResult{DocID: docID, Action:
  service.DocumentActionSkipped}, nil` explicitly.
- WebDAV:
  - `download` returns `&webdavStatusError{status, url}`, a POINTER (`webdav.go:457`). Detect a 404 with
    `errors.As` on `*webdavStatusError`.
  - The body cap is at `:459-465`.
  - The test hook is `c.downloadFile` (`:71`, set at `:101`).
  - `buildDocument` (`:244`) is the only `contentFingerprint` user in `webdav.go`.
- Google:
  - The RC-745 defect is the empty `case` body at `gmail.go:859`.
  - Both classifiers type-assert `googleHTTPError` BY VALUE (`:834`, `:844`). G pins inject
    `googleHTTPError{status: 403, body: …}` by value, never wrapped and never as a pointer.
  - `googleDriveListRetryBaseDelay` is a const of 200 ms with 4 attempts (`google_drive.go:48-49`). G4 uses the real
    delay, about 1.4 s. Add no seam; the table's "shrunk" is overruled.
- Sink (`internal/service/document/sync_document.go`, NOT to be changed):
  - an empty `Fingerprint` is replaced by `contentHashHex(Blob)` (`:87-90`);
  - an equal stored hash goes to `ensureSyncDocumentPostWrite` (`:439-476`): name re-align, file row, metadata,
    and with auto_parse a parse start only when `GetByDocumentID` finds no task.
  - `contentFingerprint` (`connector/fingerprint.go:40`) and `contentHashHex` (`document_upload_helpers.go:10`) are
    both xxh3-128 hex, unexported, in different packages. Hence the FP cell plus a golden literal in IT1.
- IT wiring:
  - storage: `factory := storage.GetStorageFactory(); factory.SetStorage(storage.NewMemoryStorage())`
    (`fork_apply_mysql_integration_test.go:47-49`; restore the previous storage in `t.Cleanup`);
  - MySQL: follow the database setup of an existing `*_mysql_integration_test.go` in the same package;
  - a parse start needs the admission and publisher wiring of `newReparseFixture` (`document_reparse_test.go:238`)
    and `recordingTaskPublisher` (`document_test.go:56`), or a dataset kind that needs no admission. Pick the
    smaller one and say which.
- Existing tests the gate cites by name must still PASS (see `CITED` in the gate):
  - `TestWebDAVConnectorOpenSyncRejectsOversizedResponse` becomes W12 (replace it; don't keep both);
  - `TestWebDAVConnectorOpenSyncFull` and `…IncludesSizedFileWithoutLastModified` are rewritten to assert the
    `FetchRef` and fetch through the session;
  - the other cited tests change only where they read `Blob` from `OpenSync`.
- If a fact here or in the design looks wrong against the code, stop and report it with evidence. Don't work around
  it: two earlier units' review defects came from the lead's brief.

## Test naming and files

- Every new pin is `TestRC68<cell>_<Description>`, where `<cell>` is from the design's table or the amendments: W1-W10,
  W5r, W12, FP, G1-G9, R1-R3, IT1-IT4. W9 is a positive cell and has no mutant.
- W11 is the existing `TestWebDAVConnectorOpenSyncResumeRejectsMissingCheckpoint`, kept.
- Subtests are allowed. The gate matches the top-level `--- PASS: TestRC68<cell>_`.
- Files:
  - `internal/syncer/connector/rc68_webdav_test.go` and `rc68_google_test.go`;
  - `internal/syncer/rc68_runner_test.go`, which reuses `setupSyncerDB`, `insertTaskContext`, `newCoordinator*`
    and `fakeSink` from `syncer_test.go`;
  - `internal/service/document/rc68_sync_skip_integration_test.go`, whose first line is `//go:build integration`.
- Allowed source files: exactly the gate's `ALLOW` list. A need beyond it: STOP and report.

## Fixed command list (stop on the first failure; reason only on a STOP)

Set `G=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc68_gate.sh` and run every command from
the worktree.

1. Impact first. Run `codegraph impact` on `processDocument`, `WebDAVConnector.OpenSync`, `isGoogleRateLimited`
   and `mock.SyncSession.Fetch`. Note every caller that a `FetchErrors` field must leave unchanged (nil map = today's
   behaviour). Put the result in the report's "Impact checked" section.
2. Implement D1-D6 and the amendments: `interface.go` (the sentinel, with its doc comment), `webdav.go` (the sync
   filter helper, lazy docs, `Fetch` on the session, prune unchanged), `gmail.go` (`case …: return true`),
   `mock.go` (`FetchErrors map[string]error`, checked before `FetchBlobs`), `sync_runner.go` (the mapping plus the
   `[WARN]` `recordTaskEvent`) and the README `Fetcher` section.
3. Write the pins.
4. `bash $G go`.
5. `bash $G unit cu`.
6. `bash $G unit su`.
7. `bash $G it`.
8. Commit with explicit paths (never `git add -A` or `.`): `git add <files> && git commit -m "fix(syncer): RC-68 R1
   WebDAV lazy fetch + gone sentinel; RC-745 Google rate-limit reasons"`. Before staging, check that
   `md5sum .serena/project.yml` is `26876eb1f0c84ef9a0595b7e492d5eee` and that `.serena/` is not staged. Keep
   the commit's author as configured in the worktree. Add this trailer:
   `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
9. Mutants. Write each mutant named in the gate's `MUT_CELLS` as a `git diff` patch against the commit, into
   `/home/jo/rf/ragflow-go-lab/build-wp17/rc68-evidence/mutants/<id>.patch`. Each patch is the smallest edit that
   realizes the "Kill" clause. The `di-*` mutants edit `sync_document.go`; that is allowed for a mutant only. Then
   run `bash $G mutants`. Every mutant must be KILLED. A SURVIVED or PARTIAL mutant means a pin gap: fix the pin,
   re-run steps 4-7, amend the commit, and re-run `mutants`.
10. `git -C /home/jo/rf/ragflow_go-rc68r1 status --short` must show no tracked changes. Report.

Never edit a file while a gate run is in flight: bash reads the script incrementally.

## Report (write it to `/home/jo/rf/ragflow_go/docs/develop/audits/rc68_sync_20261214/impl_report.md`, then return a short summary)

- The commit SHA.
- Every gate step's `ok` or `STOP` line, verbatim.
- The mutants table (`rc68-evidence/mutants.tsv`).
- Impact checked.
- Which IT parse wiring you chose.
- Any fact you challenged.
- Anything UNVERIFIED (at least the `[WARN]` text).
- Failures in the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (file:line or command output), SCOPE.
