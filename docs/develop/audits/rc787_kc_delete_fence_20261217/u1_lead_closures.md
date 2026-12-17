# RC-787 U1: lead closures of the implementer's UNVERIFIED items (2026-12-17)

Commit `22f86d6575` (`rc787/u1`, worktree `/home/jo/rf/ragflow_go-rc787`).

## Build, mode help, linker: CLOSED

- `WT=/home/jo/rf/ragflow_go-rc787 bash .../wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh build --go`: EXIT=0,
  "Go server server built successfully". `build-wp17/bin/ragflow_server` mtime moved to 2026-12-17 16:54:45 UTC
  (it was 2026-12-16 07:28), so the binary is fresh, not a stale one.
- Copied to `build-wp17/bin-rc787u1/ragflow_server`, sha256 `af06cebc8de7c2eeaf7faf894d3dcde1019566f44c902a9fb65241d895930daf`.
- `readelf -p .comment`: `Linker: Ubuntu LLD 20.1.8`.
- `--api --help`, `--admin --help`, `--ingestor --help` (app image, `--network none --read-only`, bin dir at `/b`):
  each prints the usage text (reaches `main`), rc=0.

## Serena callback / method-value pass: CLOSED (no extra site)

Run on the main checkout's index (pre-U1 code; the three symbols predate U1, sites the diff adds are covered by the
diff review).
- `mysqlScheduler.publishEntry` (scheduler.go:360): only `mysqlScheduler.Publish` (:343). No method value.
- `mysqlScheduler.EnsureScheduled` (scheduler.go:448): only package `EnsureScheduled` (event.go:223) via the
  `txEnqueuer` interface. Package `EnsureScheduled`: production `ingestion_service.go` `runTask` (:1121); tests
  rc649_u7a_enqueue (A1, P10, A7, A8), document `u7cScheduler`, service `u7bCompletionFixture`.
- `claimWikiDirty` (wiki_dirty.go): production `runWikiDirtyWorker` (:189); tests rc649_dirty_bump (R8g x2),
  restore_lease_test.
- Matches the implementer's CodeGraph impact list; no callback or method-value reach beyond it.

## Still open

- K3, K4 and D10b timing margins (~200 ms): passed in every gate, control and mutant run; not stress-tested.
