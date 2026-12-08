# WP17 U3 layer 6: Neon diff review r1 (agy gemini-4-neon-high, 2026-12-08)

Run: default mode + read-only allowlist (`/tmp/claude-1000/s/347646448452/scratchpad/neon/settings.json`), `--add-dir` worktree and scratchpad, stream-json; 336 s, rc 0, worktree tree unchanged (600ab8b2b before and after), 0 `search_web` calls. Diff: staged change against tree 974747904 (`u3-work/l6/l6_final.diff`). Brief: narrow question (pin assertions vs comments; starter vs HEAD; C5 cell isolation).

Lead check: F5 verified (`service/admin_client.go:89-93`). Rulings in `inputs/u3/report_layer6.md`.

---

VERDICT: SHIP WITH FIXES

UNIT: `cmd/fork_mode_wiring_test.go` — `TestRunServerWiresForkModeAroundInitDB`
VERDICT: FIX
SEVERITY: MEDIUM
REASON: Against current `cmd/ragflow_server.go`, the five calls and error return match, but the pin stays green when the commented property breaks in two ways: (1) the `checkReturned` check never inspects `node.Cond` or `assign.Lhs`, and `mentionsIdent(result, "err")` matches any identifier named `err` anywhere in a return expression (including a selector field `x.err`), so INFERRED from the AST walk, `if err = checkForkMode(...); err == nil { return fmt.Errorf("...", err) }`, `if err = checkForkMode(...); false { return err }`, or `if _ = checkForkMode(...); err != nil { return err }` all stay green while a `checkForkMode` error no longer stops startup; (2) `callPositions(fn.Body)` and `ast.Inspect(fn.Body, ...)` walk `defer` statements, closures, and nested `if` blocks without checking top-level execution, so INFERRED from the AST walk, moving `checkForkMode` inside `if needsMigration || serverType == common.ServerTypeMigrate` (after `migration.Migrate`) or inside `if serverType == common.ServerTypeMigrate`, or deferring `initForkMode()` before `dao.InitDB()`, keeps both order and `checkReturned` green while breaking runtime order or skipping `checkForkMode` on migrated startups.
EVIDENCE: [cmd/fork_mode_wiring_test.go:43-54](file:///home/jo/rf/ragflow_go-wp17/cmd/fork_mode_wiring_test.go#L43-L54), [cmd/fork_mode_wiring_test.go:57-66](file:///home/jo/rf/ragflow_go-wp17/cmd/fork_mode_wiring_test.go#L57-L66), [cmd/fork_mode_wiring_test.go:76-110](file:///home/jo/rf/ragflow_go-wp17/cmd/fork_mode_wiring_test.go#L76-L110), [cmd/ragflow_server.go:526-560](file:///home/jo/rf/ragflow_go-wp17/cmd/ragflow_server.go#L526-L560)
SCOPE: `cmd/fork_mode_wiring_test.go`

UNIT: `cmd/fork_mode_wiring_test.go` — `TestRunServerMigratesOnEveryMigrateRun`
VERDICT: FIX
SEVERITY: MEDIUM
REASON: Against current `cmd/ragflow_server.go`, `guard` matches line 545 and `flatten` properly rejects `&&` or `!` wrapping `serverType == common.ServerTypeMigrate`, but the pin stays green when `--migrate` skips `migration.Migrate` in two ways: (1) `ast.Inspect(fn.Body, ...)` checks only the innermost `*ast.IfStmt` whose `Body.List` directly holds `migration.Migrate`, not that `guard` is a top-level statement of `runServer`, so INFERRED from the AST walk, wrapping `guard` inside an outer `if needsMigration { ... }` or placing `if serverType == common.ServerTypeMigrate { return nil }` above `guard` stays green while `--migrate` never runs `Migrate` when `needsMigration` is false; (2) statements in `guard.Body` preceding `migration.Migrate` are unchecked—in `cmd/ragflow_server.go`, `if !requireMigration { return ... }` runs before `migration.Migrate`, so dropping `common.ServerTypeMigrate` from `requireMigration` (or inserting `if !needsMigration { return nil }` before line 549) keeps the pin green while `--migrate` refuses or skips `Migrate`.
EVIDENCE: [cmd/fork_mode_wiring_test.go:123-143](file:///home/jo/rf/ragflow_go-wp17/cmd/fork_mode_wiring_test.go#L123-L143), [cmd/ragflow_server.go:540-557](file:///home/jo/rf/ragflow_go-wp17/cmd/ragflow_server.go#L540-L557)
SCOPE: `cmd/fork_mode_wiring_test.go`

UNIT: `cmd/knowledge_compile_wiring_test.go` — `TestRunServerInstallsKnowledgeCompilePublisherAfterQueue`
VERDICT: FIX
SEVERITY: LOW
REASON: The pin accurately enforces that `knowledge_compile.InitializePublisher(dao.DB, engine.GetMessageQueueEngine())` is a single plain top-level statement in `runServer`, and every listed `before`/`after` name matches current `cmd/ragflow_server.go`. However: (1) `before` (`dao.InitDB`, `engine.InitMessageQueue`) relies on `callPositions(fn.Body)` lexical order only, so INFERRED from the AST walk, deferring `engine.InitMessageQueue()`, placing it in a closure, or guarding it with `if serverType == common.ServerTypeIngestion` lexically before line 601 stays green while other modes install the publisher before queue init; (2) the comment says "before the servers start and any mode runs", while `deepdoc.StartServer`, `--migrate`, `runForkAbstain`, and `runRepairLinkedFiles` already execute before line 601 and any newly added serving mode or helper-dispatched mode before line 601 is invisible to the hardcoded `after` list.
EVIDENCE: [cmd/knowledge_compile_wiring_test.go:8-15](file:///home/jo/rf/ragflow_go-wp17/cmd/knowledge_compile_wiring_test.go#L8-L15), [cmd/knowledge_compile_wiring_test.go:50-60](file:///home/jo/rf/ragflow_go-wp17/cmd/knowledge_compile_wiring_test.go#L50-L60), [cmd/ragflow_server.go:503-505](file:///home/jo/rf/ragflow_go-wp17/cmd/ragflow_server.go#L503-L505), [cmd/ragflow_server.go:555-576](file:///home/jo/rf/ragflow_go-wp17/cmd/ragflow_server.go#L555-L576), [cmd/ragflow_server.go:593-601](file:///home/jo/rf/ragflow_go-wp17/cmd/ragflow_server.go#L593-L601), [cmd/ragflow_server.go:625-668](file:///home/jo/rf/ragflow_go-wp17/cmd/ragflow_server.go#L625-L668)
SCOPE: `cmd/knowledge_compile_wiring_test.go`

UNIT: `internal/server/bootstrap/admin_heartbeat_test.go` — `TestServerRunsStartAdminHeartbeat`
VERDICT: FIX
SEVERITY: MEDIUM
REASON: Against the four current server files, each `Run` calls `bootstrap.StartAdminHeartbeat` once with `common.ServerType*` before its shutdown wait and has no `StartHeartbeat` call, but the pin stays green when the commented property breaks in three ways: (1) `ast.Inspect(run.Body, ...)` ignores control flow and position, so INFERRED from the AST walk, moving `StartAdminHeartbeat` inside the immediately preceding `if serverType == common.ServerType...` banner block (disabling heartbeats in standalone mode), inside `if false`, inside a `defer`/uncalled closure, or after the blocking shutdown `select` / `<-ctx.Done()` stays green; (2) arg 0 checks `sel.Sel.Name != c.serverType` without checking `sel.X` is `common` (contrary to its failure message `not common.%s`), so any selector `x.ServerTypeAPI` of type `common.ServerType` with a different value passes; (3) `pkg.Name == "bootstrap"` and `run.Body`-only scope miss any `StartHeartbeat` call made via a helper function or a second aliased import.
EVIDENCE: [internal/server/bootstrap/admin_heartbeat_test.go:136-158](file:///home/jo/rf/ragflow_go-wp17/internal/server/bootstrap/admin_heartbeat_test.go#L136-L158), [internal/server/api/server.go:381-402](file:///home/jo/rf/ragflow_go-wp17/internal/server/api/server.go#L381-L402), [internal/ingestion/ingestor/server.go:196-230](file:///home/jo/rf/ragflow_go-wp17/internal/ingestion/ingestor/server.go#L196-L230), [internal/syncer/server.go:120-152](file:///home/jo/rf/ragflow_go-wp17/internal/syncer/server.go#L120-L152), [internal/server/chatter/server.go:46-64](file:///home/jo/rf/ragflow_go-wp17/internal/server/chatter/server.go#L46-L64)
SCOPE: `internal/server/bootstrap/admin_heartbeat_test.go`

UNIT: `internal/server/bootstrap/admin_heartbeat.go` — `StartAdminHeartbeat` doc comment
VERDICT: FIX
SEVERITY: LOW
REASON: Implementation matches HEAD's `StartHeartbeat` (`/home/jo/rf/ragflow_go/internal/server/bootstrap/runtime.go:80-106`) apart from the three stated changes (local `client`, closure's own `err :=`, Warn+nil on lookup error) plus the ruled rename and test seam `startAdminHeartbeat(..., utility.GetLocalIP)`. The synchronous first-report claim is accurate: INFERRED from `utility.ScheduledTask.Start`, `t.runSafely()` executes synchronously before the ticker goroutine starts, and the `GetLocalIP`, nil-return, `Stop`+`Wait`, and `local.InitAdminStatus` claims are accurate. However, "later reports follow at the interval" is slightly inaccurate: INFERRED from `AdminClient.SendHeartbeat`, after a successful heartbeat the next 3 ticks return `nil` without sending an HTTP report (`h.attemptCount < 3 && h.lastSuccess`), so healthy reports are sent every 4th interval while retries after failure follow at every interval.
EVIDENCE: [internal/server/bootstrap/admin_heartbeat.go:30-72](file:///home/jo/rf/ragflow_go-wp17/internal/server/bootstrap/admin_heartbeat.go#L30-L72), [/home/jo/rf/ragflow_go/internal/server/bootstrap/runtime.go:80-106](file:///home/jo/rf/ragflow_go/internal/server/bootstrap/runtime.go#L80-L106), [internal/utility/scheduled_task.go:51-83](file:///home/jo/rf/ragflow_go-wp17/internal/utility/scheduled_task.go#L51-L83), [internal/service/admin_client.go:87-96](file:///home/jo/rf/ragflow_go-wp17/internal/service/admin_client.go#L87-L96), [internal/service/admin_client.go:181](file:///home/jo/rf/ragflow_go-wp17/internal/service/admin_client.go#L181)
SCOPE: `internal/server/bootstrap/admin_heartbeat.go`

Files that pass:
- [cmd/enrichment_verdicts.go](file:///home/jo/rf/ragflow_go-wp17/cmd/enrichment_verdicts.go) (deleted)
- [cmd/enrichment_verdicts_test.go](file:///home/jo/rf/ragflow_go-wp17/cmd/enrichment_verdicts_test.go) (deleted)
- [cmd/fork_abstain_test.go](file:///home/jo/rf/ragflow_go-wp17/cmd/fork_abstain_test.go)
- [cmd/fork_mode.go](file:///home/jo/rf/ragflow_go-wp17/cmd/fork_mode.go)
- [cmd/fork_mode_test.go](file:///home/jo/rf/ragflow_go-wp17/cmd/fork_mode_test.go)
- [docker/compose.go-app.yml](file:///home/jo/rf/ragflow_go-wp17/docker/compose.go-app.yml)
- [internal/ingestion/ingestor/server.go](file:///home/jo/rf/ragflow_go-wp17/internal/ingestion/ingestor/server.go)
- [internal/migration/fork_steps_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/migration/fork_steps_test.go) (INFERRED from [internal/migration/fork_steps.go:21-48](file:///home/jo/rf/ragflow_go-wp17/internal/migration/fork_steps.go#L21-L48), [internal/dao/fork_steps.go:19-51](file:///home/jo/rf/ragflow_go-wp17/internal/dao/fork_steps.go#L19-L51), [internal/dao/migration.go:1494-1532](file:///home/jo/rf/ragflow_go-wp17/internal/dao/migration.go#L1494-L1532), and [internal/dao/vision_generation_migration.go:43-87](file:///home/jo/rf/ragflow_go-wp17/internal/dao/vision_generation_migration.go#L43-L87): each of the three new cells—plus existing `TestSecondMigrateAppliesAPendingLabStep` for the backfill marker—makes exactly one lab step pending on a fresh migrated SQLite DB, so each per-step check or migrate mutant reddens only its own cell)
- [internal/server/api/server.go](file:///home/jo/rf/ragflow_go-wp17/internal/server/api/server.go)
- [internal/server/chatter/server.go](file:///home/jo/rf/ragflow_go-wp17/internal/server/chatter/server.go)
- [internal/syncer/server.go](file:///home/jo/rf/ragflow_go-wp17/internal/syncer/server.go)

