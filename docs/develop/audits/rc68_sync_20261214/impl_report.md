# RC-68 R1 + RC-745 implementation report (2026-12-14)

Worktree `/home/jo/rf/ragflow_go-rc68r1`, branch `rc68/r1`, base `a1b0d83c5c`.

## Commit

`5237374e07` `fix(syncer): RC-68 R1 WebDAV lazy fetch + gone sentinel; RC-745 Google rate-limit reasons` (11 files, +952/-42).
After the mutant run `git status --short` shows no tracked changes (only untracked `.codegraph/`).

Source files changed: `internal/syncer/connector/{interface,webdav,gmail}.go`, `connector/mock/mock.go`,
`internal/syncer/sync_runner.go`, `internal/syncer/README.md`.
Tests: `connector/webdav_test.go` (rewritten), new `connector/rc68_webdav_test.go`, `connector/rc68_google_test.go`,
`internal/syncer/rc68_runner_test.go`, `internal/service/document/rc68_sync_skip_integration_test.go`.

## Gate lines (verbatim, last green run of each step)

- `ok   step=scope+gofmt 11 files`
- `ok   step=unit-cu whole package ok, cells PASS: W1 W2 W3 W4 W5 W5r W6 W7 W8 W9 W10 W12 FP G1 G2 G3 G4 G5 G6 G7 G8 G9, cited PASS: 12 (log .../rc68-evidence/unit_cu.log)`
- `ok   step=unit-su whole package ok, cells PASS: R1 R2 R3, cited PASS: 2 (log .../rc68-evidence/unit_su.log)`
- `ok   step=it-di whole package ok (tag integration, mysql runner), cells PASS: IT1 IT2 IT3 IT4, 19 SKIP (log .../rc68-evidence/it_di.log)`
- `ok   step=mutants 22/22 killed by every listed cell`

STOPs met on the way, all fixed in-scope (no design change):

1. `unit-cu`: `TestWebDAVConnectorMountedUnderNonRootPath` and `...RejectsExternalHref` asserted GETs at `OpenSync`.
   They now assert zero GETs at open and fetch through the session (the external-href test fetches without failing,
   because its handler answers GET with 405 and only the request path matters).
2. `it-di` (first draft): SQLite fixture and the wrong column name; replaced by the MySQL fixture below before the commit.

## Mutants (`rc68-evidence/mutants.tsv`; patches in `rc68-evidence/mutants/`)

```
cu-404-not-wrapped	KILLED (failing: W5 W5r)
cu-anchor-over-fetched	KILLED (failing: W10)
cu-any-403-rate-limited	KILLED (failing: G3 G9)
cu-any-error-gone	KILLED (failing: W6)
cu-eager-download	KILLED (failing: W1)
cu-empty-body-accepted	KILLED (failing: W7)
cu-empty-case-body	KILLED (failing: G1 G2 G4 G5 G6 G7 G8)
cu-fingerprint-changed	KILLED (failing: FP)
cu-min-as-max	KILLED (failing: W3)
cu-no-body-size-check	KILLED (failing: W12)
cu-no-min-cap	KILLED (failing: W2)
cu-no-size-gt0	KILLED (failing: W2)
cu-oversize-gone	KILLED (failing: W8)
cu-prune-uses-sync-filter	KILLED (failing: W4)
di-autoparse-ignored	KILLED (failing: IT3)
di-content-hash-changed	KILLED (failing: IT1)
di-hash-skip-bypassed	KILLED (failing: IT1)
di-rename-removed	KILLED (failing: IT4)
di-task-nil-branch-removed	KILLED (failing: IT2)
su-eq-not-errors-is	KILLED (failing: R3)
su-plain-error-skipped	KILLED (failing: R2)
su-sentinel-not-mapped	KILLED (failing: R1 R3)
```

22 KILLED, 0 SURVIVED, 0 PARTIAL, 0 INVALID. The gate's control step (every named cell PASS on clean HEAD) was ok
for all three tiers. The `di-*` patches edit `sync_document.go` and `document_upload_helpers.go`, and
`cu-fingerprint-changed` edits `fingerprint.go`; they exist only as patches.

## Shape table (cell, code path, pin)

All cells of the design plus W5r and FP have exactly one top-level `TestRC68<cell>_*` (R1 has two subtests:
`completes`, `checkpoint`; W6 has three: 403, 500, transport).

| Cell | Path | Pin result |
|---|---|---|
| W1 | OpenSync lazy | PASS, killed by eager-download |
| W2, W3 | sync filter | PASS, killed by no-size-gt0, no-min-cap, min-as-max |
| W4 | prune filter | PASS, killed by prune-uses-sync-filter |
| W5, W5r | Fetch 404 (pointer; real client via httptest) | PASS, killed by 404-not-wrapped |
| W6, W7, W8 | Fetch other errors, empty, oversize | PASS, killed |
| W9 | Fetch bytes (positive) | PASS, no mutant |
| W10 | resume anchor, failing download | PASS, killed by anchor-over-fetched |
| W11 | existing `...ResumeRejectsMissingCheckpoint` | PASS (cited) |
| W12 | real body cap at fetch | PASS, killed by no-body-size-check |
| FP | `contentFingerprint` golden `2b38d6a6a608a53332157607e60a5cdf` | PASS, killed |
| G1-G3 | classifier | PASS, killed |
| G4-G8 | Drive list/folder/prune/prune-folder, Gmail thread | PASS, killed by empty-case-body |
| G9 | Drive permission 403 still skips the scope | PASS, killed by any-403-rate-limited |
| R1-R3 | runner mapping | PASS, killed |
| IT1-IT4 | real sink on MySQL | PASS, killed |

## Impact checked

The first `codegraph impact` run was before the edits but cut at 40 lines and never reached the WebDAV and mock
definitions; the `--file` runs for those were completed after the edits:

- `processDocument` (sync_runner.go:431): callers `processDocumentWithRetry` -> `processDocuments`. Nothing else.
- `WebDAVConnector.OpenSync` (webdav.go): the WebDAV tests (all rewritten or re-run), `openSyncSession`
  (sync_runner.go:198), and the `Connector` interface. Only WebDAV tests read `Blob` from `OpenSync`.
- `isGoogleRateLimited`: `isGooglePermissionDeniedOrNotFound`, `isGoogleForbiddenOrNotFound`,
  `listFilePageWithRetry`, Drive `nextDocumentPage`, `finishScope` (sync and prune), prune `nextSlimPage`, Gmail
  `nextDocumentPage`. Each has a G cell.
- `mock.SyncSession.Fetch`: used by the connector tests through `FetchBlobs`; outside the mock and my runner test no
  test sets `FetchBlobs`, and no test sets `FetchErrors`, so the nil map is today's behaviour for all of them.
- `buildDocument` (WebDAV): single caller `OpenSync`; the Dropbox and Sitemap `buildDocument` are different methods.
- Method value `connector.downloadFile = connector.client.download` (webdav.go:101): its only reader now is
  `webdavSyncSession.Fetch` (webdav.go:312), plus the test overrides. I read the three occurrences with grep and did
  not run Serena `find_referencing_symbols` on it (UNVERIFIED by LSP; the file has three `downloadFile` hits).

## IT parse wiring chosen

`newSyncFixture` (which wraps `newReparseFixture`: forkrun admission stub, recording task publisher, in-memory sized
object store), with its database swapped for MySQL in `rc68MySQLFixture`: `mysqltest.Open(t, "rc68_sync_it", "")`,
the AutoMigrate list of `setupServiceTestDBWithDSN`, `dao.DB`, `f.db` and `f.adm.Store = forkrun.SQLStore{DB: db}`,
then tenant and owner rows. The dataset is the fork dataset that wiring admits (`f.forkDataset`). I picked it as
the smaller of the two options because it reuses `syncFixture` as it is and needs no new publisher or admission code.
The unused SQLite database that `newReparseFixture` also opens is never read. The IT cells are verified on MySQL
(`TestRC68IT*` ran in about 0.5 s each, a SQLite-only run was 0.03 s, and the MySQL-only
`TestForkApplyRacing...OnMySQL` shows PASS, not SKIP, in the same log).

## Challenged facts and deviations

1. `.serena/project.yml` does not exist in the worktree (`md5sum: No such file or directory`), so the brief's md5
   check could not run. I did not create it; `.serena/` was never touched or staged.
2. Brief: "`processDocument` ... inner `blob, err :=` shadows the named `err`". Confirmed; the mapping returns
   explicitly.
3. Design/gate say the `[ERROR]` "no pin needed": R1 completion covers it, as amended. Nothing to challenge.
4. Gate's "mysql runner ok" is a name check only. The tier is only truthful because the IT file builds its own
   MySQL fixture; a SQLite fixture would have passed the same gate line.
5. Drive prune with permission 403 (G9 style) is pinned for sync only; the prune-side permission skip keeps its
   existing behaviour and has no new pin (not in the design table).

## UNVERIFIED

- The `[WARN]` text `[WARN] File <docID> no longer exists at the source; skipped`. `recordTaskEvent` is a no-op in
  the `!ee` build (`internal/syncer/stub.go:11`), so no test can read it. The OQ-D2 acceptance and the deferred live
  check "expect `[WARN]`" rest on an event this build discards. The Neon r2 question stands: should the skip also log
  through `common.Warn`?
- Live WebDAV behaviour (P-SYNC deferred checks): a file deleted between listing and fetch, a failing file with a
  retry, one prune run.
- Serena LSP reference check of the `downloadFile` method value (see Impact checked).

## Failures in the fixed shape

None open. The two earlier STOPs are listed above with their fixes.
