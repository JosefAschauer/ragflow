# U2 layer 6 + repo-level report (implementer, 2026-12-08; condensed by the lead from the agent's reply)

**Result:** all 8 paths are resolved and staged, and `git rerere` has run. Nothing was stopped.

The lead re-ran the check:
- no path outside `web/` is unmerged;
- no markers in `cmd/ragflow_server.go`, `api/server.go`, `AGENTS.md`, `go.mod`, `build.sh`, `entrypoint.sh`,
  `internal/syncer/server.go` or `cmd/fork_mode.go`;
- `git diff --cached --check` is clean;
- `internal/server/syncer/server.go` and `docker/launch_backend_service.sh` are staged as deleted;
- 23 paths are unmerged, all under `web/`.

## `cmd/ragflow_server.go`
- **h1:** import union.
- **h2:** the tag's kingpin flags plus the 8 lab flags. The string flags use `IsSetByUser`, so an unnamed flag stays
  nil.
- **h3, h4, h6:** take-tag. G1-d `--port` is not fixed (U11).
- **h5:** the lab's `forkAbstainArgs`/`repairLinkedFilesArgs`, and `printHelpTo(w, args)` with the lab sections by
  `Mode`. `default:` gives the tag text plus the lab mode lines. HEAD's `parseArgs`, `modeFlag` and `validateLogLevel`
  are dropped (the tag deleted them).
- **h7 is take-tag.** It holds only the admin-port lines; the bindings live in the clean tail.

Edits outside the hunks:
- **`parseArgsFrom`:** the lab arg checks run before the help return, so the lab help sections are reachable. The
  broken clean-merged `seen`/`helpFlag` calls are removed.
- **`runServer`, in order:**
  1. `initForkMode()`.
  2. **Standalone refused while fork mode is on (G1-c)**, before `InitDB`, so standalone never auto-migrates first.
  3. `dao.InitDB()`.
  4. `NeedsMigration`; then **`if needsMigration || serverType == ServerTypeMigrate` → `Migrate`** (G1-a).
  5. `checkForkMode`.
  6. `InitProviderManager`.
  7. `--fork-abstain`/`--repair-linked-files` (`SyncAudit`, then `os.Exit(code)`; repair keeps exit 2).
  8. engine … `InitMessageQueue`.
  9. **`InitializePublisher`** (C3), before any `Run`/`StartServer`.

  Not carried: cmd's `migrateEnrichmentVerdicts` call, `InitDB(ctx, migrate)`, `checkDatabaseVersion`.
- **`cmd/fork_mode.go`:** `ServerTypeChatter` is added to `checkForkMode`.

## The other files
- **`api/server.go`:** keeps `forkeval`; drops `ingestion/task` and the blank `wire` import. The tag's
  `bootstrap.StartHeartbeat` at `:379` is untouched (C46 is U3).
- **`internal/server/syncer/server.go`:** `git rm`. The L32 Admitters comment is re-seated before `NewSyncer` in
  `internal/syncer/server.go` `Run`.
- **`docker/launch_backend_service.sh`:** `git rm` (C32).
- **`build.sh`, `docker/entrypoint.sh`:** take-tag, byte-identical to it.
- **`AGENTS.md`:** the tag's text without the Python lines, plus one clause: the lab runs one mode per container,
  `--migrate` first, and standalone is refused under fork mode. The main checkout's uncommitted `M AGENTS.md` is not
  ours and was not carried.
- **`go.mod`:** the tag's x/exp line; no indirect x/sys line.

## Unruled decisions: lead-accepted 2026-12-08
- **G-a:** the start refusal happens in one place, `NeedsMigration`, through `forkStepsReady`, with the tag's text.
- **G-b:** `checkEnrichmentVerdicts` is no longer called; it is unreachable after `NeedsMigration`. Its scope widens
  from the ingestor alone to every mode, as recorded in layer 2 (an L58 note in U14).
- **G-c:** the placement of the standalone refusal.
- **G-d:** the help line.

## Lead ruling (gap note 5)
- **Standalone with fork mode off, on a DB that holds fork profiles:** `ServerTypeStandalone` joins `checkForkMode`'s
  type list. This is U3, under C2/C5, with a pin.
- It is the same refusal every single-mode type already gets. The case where fork mode is on is refused earlier by
  G1-c.
- The rule is the one res_G1 G1-c already stated ("`checkForkMode` gains `ServerTypeStandalone`"); this is not a new
  ruling.

## U3 items
- **Retarget the tests that read the old wiring:**
  - `fork_mode_wiring_test.go` and `knowledge_compile_wiring_test.go`: they read `func main` and `common.Fatal`. The
    wiring now lives in `runServer`, which returns errors (C4).
  - `fork_abstain_test.go:41,43`: `HelpFlag` is now a `*bool`.
  - `TestReportArgsError`: it pins stdlib `flag` texts. Kingpin reads `-fork-abstain=ab` as `-f`.
  - `vision_replay_manual_test.go:315` (C6).
- **Flags:** `--admin-host`/`--init-superuser` are not tag flags. `compose.go-app.yml:182` drops `--init-superuser`
  (C8).
- **Dead code:** `migrateEnrichmentVerdicts`/`checkEnrichmentVerdicts` and `enrichment_verdicts_test.go` (delete or
  retarget).
- **New and changed pins:**
  - `fork_mode_test.go:82`: add `ServerTypeChatter: true` and `ServerTypeStandalone: true`.
  - A standalone-refusal pin (fork mode on).
  - `--migrate` runs the lab hook on a versioned DB.
