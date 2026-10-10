# Review: export release gate 2 (commit 97e017657)

Reviewer: codex gpt-6.1-sol (profile: default). Each Codex claim was checked by hand (VERIFIED / SUSPECTED / REJECTED), and the in-model review added its own findings and the production probes.
Scope: `git diff 9df735f51 97e017657 -- internal/forkquery/labdata` (latest commit touching the package: `97e017657`).
Codex output: `/tmp/ragflow-go-codex-review-expgate-7640e619.out` (exit 0). Codex left the tree unchanged: `git status --short` afterwards shows only this file as new.
Nothing was exported or imported. No `manual` test ran. The tool was not connected to production or the lab. The production probes were read-only (2026-10-09 23:55 to 2026-10-10 00:05): SELECTs through `docker exec rf-mysql-1 … mysql`, one Qdrant count and one Qdrant scroll on localhost:6333, plus `docker inspect` and `docker stats` of `rf-minio-1`. No credential was printed.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low (pre-existing; Codex said Medium) | `objects.go:43-46`, `guard.go:113-129` | `net/http.Transport` resends a replayable request (GET/HEAD, or a POST with `GetBody` when nothing was written) on a fresh connection after a reused one fails, inside the one `inner.RoundTrip` call. The resend does not pass through `guardedTransport` again, so two wire attempts carry one ledger entry. | Doc only: state in the `Ledger`/`guardedTransport` comment that an entry is one admitted request, which `net/http` may resend once on a new connection with the same method and path. Nothing to change in code: the resend is the same admitted read. | VERIFIED (Codex #1; `transport.go:844` `shouldRetryRequest`, `request.go:1561` `isReplayable`). Not a write escape and not new: the old code also used `http.DefaultTransport` (`9df735f51:objects.go:41`). Downgraded because no check relies on the wire-attempt count. |
| 2 | Low (Codex said Medium) | `export.go:1018-1022`, `:1039-1046`; `export.go:202-204`; report "Request rate on production MinIO" | `Pause/25` runs once per logical Stat/CopyTo, not per HTTP attempt. minio-go retries a retryable error (up to `MaxRetry` 10) inside the call with full-jitter backoff `rand[0, min(1 s, 200 ms·2^i)]`. Each retry does go through the guard and the ledger, but its spacing is minio-go's and not `Pause/25`. Separately, "at most workers / (request time + Pause/25) ≈ 220/s" is an estimate, not a ceiling. The only hard bound in the code is workers / (Pause/25) = 400/s at the defaults, reached as request time goes to 0. | Doc: state that the pause is per object operation, that SDK retries follow minio-go's backoff (mean ≥ 100 ms, so the pause is not the binding constraint), and give 400/s as the hard bound. Optional code: `minio.Options.MaxRetries: 1`, so a struggling production MinIO fails the export instead of absorbing 10 retries per worker. | VERIFIED (Codex #2; `minio-go@v7.0.99/retry.go:34-84`, `api.go:691`). Downgraded: on average the retry backoff waits far longer than 10 ms, and every retry is ledgered and guarded. |
| 3 | Low (comment) | `export.go:1077-1079` | `forEachIndex` says "no index is handed out after it [the first error]". When a worker is waiting to receive and the context is already cancelled, `select` picks `indexes <- i` or `<-ctx.Done()` at random, so a few more indexes can be handed out. Each of those calls gets a cancelled context. minio-go's `newRetryTimer` (`retry.go:76-81`) then returns before the first attempt, and `executeMethod` returns `ctx.Err()`, so no request is built, ledgered or sent. The only cost is one `Pause/25` sleep per extra index. | Either say "at most a few more indexes are handed out, each with a cancelled context", or check `ctx.Err()` at the top of the worker loop. | VERIFIED (Go `select` semantics plus minio-go v7.0.99 source). It does not affect the result: `once` keeps the first error. |
| 4 | Low (pre-existing) | `objects.go:43-46`, `minio.New` (`objects.go:65-70`) | The production MinIO client sets no per-request deadline. minio-go's `http.Client` has no `Timeout`, and the cloned transport sets no `ResponseHeaderTimeout`. The manual test runs with `-timeout 0` and `t.Context()`. A GET whose server stops answering mid-body therefore hangs that worker indefinitely. The run does not fail. Qdrant has a 10-minute `Timeout` per request (`qdrant.go:26`). | Set `inner.ResponseHeaderTimeout` (for example 60 s), or give each Stat/CopyTo a `context.WithTimeout`, so a stall fails closed. | VERIFIED (code). Not new: prod3b ran 130k requests without a stall. The hang is an operator-visible stop, never a wrong copy. |

## Gate answers

**(1) Production isolation: holds.**

- MySQL: there are exactly 16 `newSelectTemplate` declarations (`statements.go:27-50`). `selectTaskStates` uses only `{ids}` (quoted 32-hex). The path is unchanged: `ProdMySQL.Select` renders, then guards, then ledgers, then calls `QueryContext` on the one pinned `sql.Conn` (`prodmysql.go:97-110`). A broken connection fails closed, because a pinned `sql.Conn` does not reconnect into a session that lacks the read-only SET. Production names only 32-hex `*_task_id` values: TCM's `graphrag_task_id 586a97c6…` and `visual_graph_task_id fefd8e2c…`. All other `*_task_id` columns of the three datasets are NULL (read 2026-10-10 00:00). The render will therefore not refuse at the before snapshot.
- Qdrant: codegraph shows `ScrollFields` has one caller, `sourceDigest` (`export.go:538`). It calls the shared `scroll` with the same path `/collections/<c>/points/scroll`, no query string and a POST body. `QdrantRouteGuard` admits only GET of a collection and POST to scroll or count. There is no write route.
- MinIO: the export reaches only `Stat` (HEAD, `export.go:1020`) and `CopyTo` (GET, `export.go:1064`). Codegraph shows `ListKeys`, `Put` and `Remove` are reached only from the importer's lab interface. `Region` is set, so no `?location` request is made. minio-go disables redirects (`api.go:276-278`, `ErrUseLastResponse`). Every minio-go retry calls `RoundTrip` again, so the guard and the ledger see it.
- Ledger before send under concurrency: `Record` holds `l.mu` for `Write` and then `Flush` (a write(2)). `RoundTrip` calls `inner.RoundTrip` only after `Record` returns nil (`guard.go:126-129`). Each concurrent request writes its own entry before it is sent, so no interleaving lets a request leave before its entry. The one gap is finding 1, where net/http resends an already admitted read on a new connection.

**(2) Ledger durability: correct, and the -race run is clean.**

- Every field is touched under `l.mu`, including the `AfterFunc` callback.
- A failed sync is sticky in `l.err`. A failed write is sticky in `bufio.Writer`.
- A second `Close` is a no-op.
- A timer that fires after `Close` sees `closed` and does nothing.
- Stale-callback case: a callback that `syncLocked` was too late to stop can set `l.timer = nil` after a newer timer exists. This orphans the newer timer, which costs one extra fsync later. No entry is left unsynced beyond about 1 s plus the fsync time.
- The "at most 256 entries or about 1 s" text in `ledger.go:31-37` and in the report is accurate. The 1 s is the timer target, not a deadline for a completed fsync.
- "No request is sent after durability failed" (`ledger.go:45`) holds for new requests. It does not cover reads that were admitted before the failure and are still in flight, or finding 1. Neither can send an unadmitted operation.
- `Export` closes every ledger on every exit through `defer closeLedgers`, and `run` syncs at each phase end.

**(3) Copy consistency: correct.**

- `snapshotTasks` sorts and deduplicates the named ids and records an id without a row as `Absent`. It refuses a repeated or unexpected row, an unparsable progress, and an unparsable or NULL `update_time` on a running row. `compareSnapshots` compares the task rows in both directions (`export.go:610-619`).
- The snapshot digest and the copy digest use the same `parsePoint`, then `sourcePoint`, then `Digester`. A missing `source_id` digests as null on both sides, and the digest is sorted by id, so page order does not matter.
- `checkCopiedSources` refuses a store whose digest is missing or differs, in both directions. `loadExport` re-applies `checkCachedRows`, `compareSnapshots(Before, After)` and `checkCopiedSources` (`importer.go:476-484`). It refuses any format other than `labdata-export-3` (`importer.go:445`).
- Live confirmation of the previous review's finding 4: the two documents that were parsing finished, and TCM is now 55 `run = '3'` documents. The stale VG task still reads `0.392398` with `update_time` 1785607798002 (2026-08-01 18:09:58), so their finish queued nothing.

**(4) Object worker pool: correct.**

- Results go into slices indexed by the sorted key order, so the manifest is deterministic.
- The first error is kept by `once` and cancels the context. The feeder stops, `indexes` is closed, and `wg.Wait` joins every worker. There is no leak or deadlock.
- An object is streamed through `io.MultiWriter(file, sha256)`. A read error, a close error and a size different from HEAD all refuse.
- A partial file can remain after a failure. But `Export` returns before `finish`, no `manifest.json` is written, the import needs a manifest whose sha256 the operator confirms, and `Export` refuses a non-empty directory. A partial file can therefore never be accepted.
- `*minio.Object` has no `WriteTo` (`api-get-object.go`), so `io.Copy` uses `Read`, the same GET path prod3b used.

**(5) Production load.**

- Each worker sleeps `Pause/25` after each Stat and each copy, in both passes.
- The hard bound in code is workers / (Pause/25): 400/s at 4 workers and 200/s at 2 workers. The "≈ 220/s" figure assumes the inferred 8 ms request time.
- Probe at 2026-10-09 23:59: `rf-minio-1` at 7.9 % CPU. Its data is on the docker volume `rf_minio_data` on the NVMe root disk. The export writes to the rotational `sda2`, so the two do not share a disk. The GET pass at about 220/s of about 134 KiB objects is about 29 MB/s of reads, small for NVMe. Writing to the HDD will probably throttle the GET pass before MinIO notices.
- **Recommendation: `LABDATA_OBJECT_WORKERS=2` with the default `LABDATA_PAUSE` (250 ms) for the first run from this code.** That gives a hard bound of 200/s and about 110/s estimated. The cost: by the report's own arithmetic, about 10 min per pass instead of about 5, so roughly 10 more minutes on a run of about 1.5 h. The run is dominated by the roughly 65-minute Qdrant phase, so halving the peak MinIO rate costs little time. It also halves the rate of retry bursts (finding 2) if production MinIO struggles.
- 4 workers is defensible and stays acceptable as the code default. Take 4 once one run has shown MinIO request times.

**(6) Late-failure risks.**

- **The source_id scroll is cheap.** One read-only probe at 2026-10-10 00:00: the TCM VG filter (55 documents), limit 1024, payload `source_id` only, no vectors. It answered in 0.31 s with 113 KB, 1,024 points, every `source_id` a list. The exact count under the same filter is 323,835 and took 10.9 s; the report's figure was 318,884. Estimate: about 317 pages × (about 0.31 s + 0.25 s pause) ≈ 3 min per snapshot, about 6 min for before and after together. The report estimated 10 to 45 min. Even a 10× slower page stays far below the 10-minute timeout per request. Only the first page was measured; later pages scan from an offset and can cost more.
- **Exact counts:** about 11 s per VG count, taken in each snapshot and after each store scroll. That is acceptable.
- **MySQL:** the pinned connection sits idle for about 1.5 h, and `wait_timeout` is 28800 s (8 h). prod3b kept it for 4.7 h.
- **MinIO stall:** see finding 4.
- **The main exposure is unchanged and by design.** The after snapshot refuses when a selected document is re-parsed, which is what ended prod3b. A FAIL or CANCEL of TCM's one non-selected document now parsing (`69f1d25c7e0911f1acc2755379fdd7ca`, `run = '1'`, progress 0.353, updated 2026-10-10 00:00) refuses through the source_id digest if it detaches shared VG rows. At 00:00 no task of a selected document was in flight (count 0).
- The selection grew to 55 TCM documents and 323,835 VG points, so the runtimes scale up slightly. `finish` hashes about 26 GB on the HDD, which was not measured.

## Verified clean

- **Codex's per-gate passes**, checked:
  - 16 templates.
  - `ScrollFields` caller.
  - Redirects disabled.
  - Explicit region.
  - No `ListKeys` in the export.
  - Shared digest path.
  - Format refusal.
  - Joined workers.
  - Partial files never accepted.
- **Rejected Codex claims:** none. Both of Codex's findings are accurate but overstated. They concern accounting and pacing of requests that are already admitted, not what reaches production. That is why this verdict differs from Codex's "should not run from this commit".
- **Concurrent writes:** `sizes`, `present` and `records` are written at distinct indexes and read after `wg.Wait`. `copied` is atomic. `cfg.log` runs `t.Logf`, which is safe from several goroutines, and every worker has ended before the test returns.
- **Manual driver:** `LABDATA_OBJECT_WORKERS` is parsed strictly. `0` falls back to the default 4. A value outside 1–8 refuses before any connection is opened. The default `LABDATA_EXPORT_DIR` (`…/2026-10-09-prod3`) is not empty, so it refuses early. Pass a new directory.

## Tests touched

- Ran (pinned offline builder, `--network none`):
  - `builder-test.sh ./internal/forkquery/labdata/ -count=1`: `ok ragflow/internal/forkquery/labdata 1.447s`.
  - Same with `-race` (forwarded to `go test` by `build.sh:879`): `ok … 10.125s`, `grep -c "DATA RACE"` = 0.
  - Logs: `gate2-test.log` and `gate2-race.log` in the session scratchpad.
- New pins read: `export_speed_test.go` and `export_snapshot_test.go`. Both are untagged unit tests on SQLite, fakes and `roundTripFunc`, with no external service, as the test-tier rules require.
- Flake risk, not a defect: `TestLedgerSyncsWithinTheInterval` (20 ms and 10 ms timers, sleeps) and `TestExportObjectsReadsConcurrentlyAndDeterministically` (asserts more than one request in flight, using 2 ms sleeps) depend on timing. They passed here on a host with load average 16.
- No pin covers findings 1 to 4. All four are doc fixes or optional hardening.

## Verdict

**SHIP WITH FIXES.** The fixes are text only:

- the rate comment at `export.go:202-204` and the report's "Request rate on production MinIO" paragraph: hard bound workers / (Pause/25), pause per object operation, SDK retries on their own backoff;
- the `Ledger`/`guardedTransport` comment: net/http may resend an admitted read;
- the `forEachIndex` comment.

Finding 4 (a MinIO per-request deadline) is recommended hardening, not a precondition.

**The next production export may run from this commit (97e017657)** under these conditions:

- a new, empty `LABDATA_EXPORT_DIR`;
- `-timeout 0`;
- `LABDATA_OBJECT_WORKERS=2` recommended (4 acceptable);
- at start, the stale VG task `fefd8e2c…` still at 0.392398 / 2026-08-01;
- at start, no in-flight task of a selected document.

The doc fixes do not need to land first.
