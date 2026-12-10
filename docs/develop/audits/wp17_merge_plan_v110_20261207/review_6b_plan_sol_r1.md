VERDICT: APPROVE WITH CHANGES

# Review: gate row 6b plan (RC-625 + RC-579 compose), round 1 of 2

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.175.0, read-only sandbox, exit 0, tree unchanged.
Every finding below was re-checked by the agent against wp17 `ffdf1d59bb` and the main checkout.
Plan: `inputs/u13/rc625_rc579/plan.md` @ `cebc357f09`. Raw Codex output: `/tmp/claude-1000/s/962636883654/scratchpad/codex_6b.out` (scratch; not durable).

## Impact checked

| Symbol / path | Tool | Callers, readers, writers found |
|---|---|---|
| `admin.host`, `ParseAdminConfig`, `GetAdminServerConfig` | CodeGraph (wp17 index, per Codex) + rg/read in wp17 | `server.Init` (`internal/server/config.go:113`) is the only caller of `ParseAdminConfig`, and it passes the root viper. Readers of `.Host`: only `AdminClient.InitHTTPClient` (`internal/service/admin_client.go:62-76`). Port-only readers: `admin/server.go:74`, `desktop/ui_desktop.go:58`, `cmd/ragflow_server.go:430,731`. `internal/cli` `AdminHost` is the CLI's own config, not viper `admin.host`. No `Sub("admin")` or `UnmarshalKey("admin")` anywhere. |
| `RAGFLOW_ADMIN_HOST` env path | read: `internal/server/config.go:60-62`, viper 1.18.2 | Prefix `RAGFLOW`, replacer `.`→`_`, `AutomaticEnv`. `IsSet`/`GetString` on the root viper see an env-only key and prefer it over YAML. Other uses in the tree are tests only (`admin_heartbeat_test.go:50`, `runtime_test.go:57`). The sidecar gets an explicit env (`forkrun/sidecar.go:219-220`), so the variable does not leak into it. |
| `internal/ingestion/knowledge_compile/templates` | rg + read | `loadBuiltinTemplates` (`compilation_template_service.go:300-302`) and `LoadWikiPresets` (`:142-143`). The service is constructed only in `api/server.go:222`, and the routes are `router.go:674-675`. No ingestor or admin reader, and no reader under `internal/ingestion/knowledge_compile/*.go`. |
| `internal/agent/templates`, `SeedCanvasTemplates`, `MigrateLegacy` | rg + read | `SeedCanvasTemplates` ← `MigrateLegacy` (`dao/database.go:846`) ← `migration.migrateLegacy` (`migration/legacy.go:12`). It runs only as the `baseline` in `migrate()` when `!initialized` (`migration/runner.go:107-121`). `migrateForkSteps` (`fork_steps.go:21-34`) has no seeder. |
| `StartAdminHeartbeat`, `SendHeartbeat`, `SetAdminStatus`, `ListServices` alive rule | rg + read | Callers: api, ingestor (`ingestion/ingestor/server.go:209-214`), syncer, and chatter. `ScheduledTask.Start` runs the job immediately (`utility/scheduled_task.go:64`). After a success, `SendHeartbeat` skips 3 ticks (`admin_client.go:89-94`). `alive` means age < 5 × interval (`admin/service.go:738`), with a 3 s default interval (`general_config.go:41`). The lab conf sets no `heartbeat_interval`. |
| compose merge / helpers | read `docker/compose.go-app.yml` (wp17), rg over `inputs/u13`, `docker/`, `vision_sidecar/harness` | The x-app anchor and the ingestor have no `environment` block. Nested read-only binds under `/ragflow-go/internal/...` already exist (`ner.json`/`synonym.json`, lines 34-35/114-115/158-159). `Dockerfile.go-lab-app:16` sets `WORKDIR /ragflow-go`. Only `q1e_lab_window.py` hardcodes the main compose file, and PLAN §6 already excludes it during U13. |

## Findings

### F1 — High — VERIFIED
- UNIT: §2.3 / scope statement (plan.md:5-8, 82-97); DONE claim for U13.
- VERDICT: CHANGE.
- REASON: The checklist makes gate row 6b release U13 only on "a fix or an explicit recorded-gap ruling by the operator before U15". F22 explicitly includes the agent templates. The operator's (b) ruling named the agent-template bind plus a seed run. The plan narrows that ruling on its own and only announces the narrowing in the final report. The technical reason for the split is sound (see Q2). The release condition is the problem: U13 DONE/U15 must not proceed on F7 + compile-half F22 alone until the operator records the agent half as a gap.
- EVIDENCE: `inputs/u13/checklist.md:63` (F7 row: "Blocks U13 DONE ... until a fix or an explicit recorded-gap ruling by the operator before U15"); `checklist.md:76` (F22 asks about "compile-template YAMLs and agent templates"); `checklist.md:87-89` (operator decision text: "read-only binds of the wp17 compile-template and agent-template directories, plus a seed run"); `handover_20261210i_lab_next.md:44ff`.
- SCOPE: Add to the plan an explicit stop. Present the agent-half split to the operator for a recorded-gap ruling before U13 is declared DONE or U15 starts. No compose change follows from this.

### F2 — Medium — VERIFIED
- UNIT: §4 F7 verification (plan.md:150-157) and §7 F7 failure branch (plan.md:212-214).
- VERDICT: CHANGE.
- REASON: The criterion "no `Admin server is unavailable` after the start" can false-fail on a healthy start. The ingestor's first heartbeat runs immediately. Admin is recreated at the same time and depends only on api being started, so it may not listen yet. That first failure logs the unavailable transition once, and the next tick recovers. §7 covers only "no ingestor row", so this outcome has no branch. The plan's rationale for not waiting on the "available" line is also wrong. The initial state is `NotInitialized`, so the first success is a transition and does log `Admin server is available` (Warn). That line is a usable positive signal. The checklist's F24 already records "admin unavailable at boot" as a pre-existing startup warn.
- EVIDENCE: `utility/scheduled_task.go:64` (`t.runSafely()` before the ticker); `admin_heartbeat.go:66-72`; `server/local/admin_status.go:51-53` (initial `NotInitialized`), `:79-87` (log on every transition, including the first `Available`); `compose.go-app.yml` admin `depends_on: [api]`; `checklist.md:80` F24 ("admin unavailable at boot").
- SCOPE: plan §4 F7 bullets and §7. Make the criterion "the last admin-status transition line in the ingestor log after the admin's readiness is `Admin server is available`, with no `unavailable` after it".

### F3 — Medium — VERIFIED
- UNIT: §4 F7 "second read at least one heartbeat interval later" (plan.md:155).
- VERDICT: CHANGE.
- REASON: After a success the sender skips 3 ticks, so healthy reports arrive about every 4 × 3 s = 12 s. `alive` holds for < 15 s. A second read 3 s later can show the same report, so it does not prove a continuing heartbeat. An ingestor that reported once and then exited would also pass, and with `restart: "no"` the "0 restarts" check would not catch it.
- EVIDENCE: `service/admin_client.go:89-94` (skip while `attemptCount < 3 && lastSuccess`); `admin/service.go:738` (`< 5*GetHeartbeatInterval()`); `general_config.go:41` (3 s default); `compose.go-app.yml:13` (`restart: "no"`).
- SCOPE: plan §4 F7. Space the second read by at least 15 s (5 intervals), or compare the row's timestamp or elapsed field between the reads and require it to advance. Also check that the ingestor container is still running.

### F4 — Medium — VERIFIED
- UNIT: §3 step 2 render proof (plan.md:136-141).
- VERDICT: CHANGE.
- REASON: A full `docker compose config` inlines the admin `env_file` (the bootstrap password) into the rendered files, and the plan deletes them only afterwards. An interruption between render and delete leaves the secret on disk. The installed Compose (v5.0.2) supports `--no-env-resolution`, which avoids rendering the secret at all and leaves the volume and `environment` diff intact.
- EVIDENCE: `docker compose config --help` → `--no-env-resolution  Don't resolve service env files`; `compose.go-app.yml` admin `env_file: [/home/jo/rf/config_go/secrets/admin-bootstrap.env]`.
- SCOPE: plan §3 step 2. Use `config --no-env-resolution` for both renders, and write them to the session scratchpad, not to `res/`.

### F5 — Low — VERIFIED
- UNIT: §7 rollback claim "no DB change is made anywhere in this plan" (plan.md:210).
- VERDICT: CHANGE (wording of a claim).
- REASON: The F7 and F22 helpers log in. Each login rewrites the user's `access_token` and `last_login_time`, and admin login runs the same path. A compose revert therefore does not restore "today's state exactly". This has no functional impact: the earlier U13 rows did the same, and it is not a schema or data change. The claim is still stronger than the evidence.
- EVIDENCE: `service/user.go:333-340` (`completePasswordLogin` → `Updates(access_token, last_login_time)`); `inputs/u13/f20/f20_endpoints.sh:43`, `f7/f7_admin_services.sh` (login per run).
- SCOPE: plan §7 wording ("no schema or data change, apart from login session fields").

### F6 — Low — VERIFIED
- UNIT: §2.4 rationale (plan.md:108-109).
- VERDICT: CHANGE (factual premise).
- REASON: "The template directory does not exist in main's tree before the merge-back" is false. Main's checkout has `internal/ingestion/knowledge_compile/templates` (8 YAMLs + `wiki/`). The decision not to touch main's compose before U15 still holds on the rollback ground alone.
- EVIDENCE: `ls /home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/templates` → `wiki/ knowledge_graph.yaml mind_map.yaml ...`.
- SCOPE: plan §2.4 second sub-bullet only.

## Answers to the six questions

1. **RC-625: correct and complete.** `ParseAdminConfig` reads `admin.host` with `IsSet`/`GetString` on the root viper, which carries `AutomaticEnv` with prefix `RAGFLOW` and replacer `.`→`_` (`admin_config.go:43-45`, `config.go:60-62`). `RAGFLOW_ADMIN_HOST` overrides the YAML value, and no Sub/Unmarshal path bypasses it. The only consumer of `Host` is the heartbeat client. The admin binds `:port` (`admin/server.go:74-80`). The sidecar child env is explicit. No other reader changes.
2. **Seeding claim: right for this DB.** With `database_version` rows 0 and 1, `migrate()` skips the baseline (`runner.go:107-121`), and `migrateForkSteps` has no seeder. Step `000001` deletes the legacy marker (`v000001_remove_legacy_database_version.go:13-14`). Those data migrations treat an empty marker as "do not skip" (`migration_version.go:117-123`), so clearing `database_version` would replay them. Codex notes that "every one of them" slightly overstates this, because steps carry their own checks and can advance the shared marker. That does not make a re-run safe.
3. **Compile bind: sufficient for the compile half of F22.** `WORKDIR /ragflow-go` (`Dockerfile.go-lab-app:16`), `GetProjectBaseDirectory` = `os.Getwd()` (`convert.go:50-56`), and the api is the only reader. The nested read-only bind has a precedent (`ner.json`/`synonym.json` under `/ragflow-go/internal/rag/res`). By Codex's source check, 7 of the 8 YAMLs survive the community kind filter (`timeline` is dropped), and all 6 wiki presets parse. That is consistent with the plan's "non-empty" criterion.
4. **Placement: consistent.** The carried pair rule is unchanged. The ingestor has no existing `environment` block, and compose merges environment by key and volumes by target. U15 (PLAN §6 amendment, PLAN.md:~343) recreates on main's file without the override, so the §2.5 carry commit must land before that recreate, as planned. The §6.8 rollback runs the old binary on main's unchanged compose; RC-625 reappears there, as before. No U13 helper hardcodes the pair. `q1e_lab_window.py` uses the main file but is already excluded for the U13 span. See F6 for the wrong premise.
5. **Window, verification and rollback:** see F2-F5. The log line `Heartbeat HTTP client initialized` with the `admin_host` field exists (`admin_client.go:73-76`). A failed send retries on the next tick, with no backoff.
6. **Split and L-sections:** the technical split is justified, but it needs the operator's recorded-gap ruling (F1). No L-section needs amending. L14 governs model egress, and both changes add no network or reach. The v1.1.0 D7 heartbeat bullet (`go_lab_rebase_prompt.md:4992-4998`) names callers and the 3 s default, not `admin.host`, and stays accurate. The compose header cites L17-L22, and none of them constrains env keys or source-tree binds.

## Verified clean
- Env override mechanics, the single `admin.host` reader, the sidecar env isolation.
- The api is the only reader of the compile templates; the cwd and the nested-bind precedent hold.
- Migration gating (baseline only when unversioned) and the marker deletion by `000001`.
- Compose merge semantics for the override; no helper misses the change.
- L14/L17-L22/D7 need no amendment.

## Tests touched
None. This is a plan review: no code, no tests, no containers or DB touched.

## Verdict
APPROVE WITH CHANGES. The two compose entries are correct. Before the window: F1 (operator recorded-gap ruling for the agent half), F2 and F3 (the F7 criteria), F4 (render without env resolution). F5 and F6 are wording fixes.
