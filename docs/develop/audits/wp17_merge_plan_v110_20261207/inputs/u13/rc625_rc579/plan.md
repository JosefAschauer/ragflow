# Gate row 6b (b): RC-625 + RC-579 compose plan (2026-12-10)

Operator ruling 2026-12-10: gate row 6b = (b), fix before U15 (handover 10i, checklist closing note).

**Scope change, stated up front:** this plan fixes RC-625 and the compile-template half of RC-579 (the F7 and F22
criteria). The agent-template half of RC-579 (the empty `canvas_template` table) cannot be fixed by compose or by any
existing code path on a versioned DB (§2.3). It is split out as a code unit after U15. This narrows the operator's
"(b) fix before U15", whose note names the agent-template binds plus a seed run (checklist closing note).
**Stop (sol r1 F1):** U13 is not called DONE, and U15 does not start, until the operator records a ruling on the
agent half (a recorded gap, or another route). The window in §3 fixes only RC-625 and the compile half, and may run
before that ruling.

## 1. Hard facts (verified this session)

Trees and state:

- **wp17 worktree:** `/home/jo/rf/ragflow_go-wp17`, HEAD `ffdf1d59bb`, frozen.
- **Running app:** binary `607ad247`, started from `docker/compose.go-app.yml` (wp17) plus `inputs/u13/compose.u13-conf.yml`.
- **Lab conf:** `/home/jo/rf/config_go/service_conf.go-lab.yaml`, outside the repo, rendered by golabinfra. It is
  passed with `-f` and read by api, ingestor and admin alike. It sets `admin.host: 0.0.0.0` and `admin.http_port: 9381`.

RC-625 (all citations are wp17 files):

- **The admin listens on every interface.** `internal/admin/server.go:74-80`: `addr := fmt.Sprintf(":%d", HTTPPort)`.
  `admin.host` is not used to bind.
- **`admin.host` has one reader: the heartbeat client.**
  - `internal/service/admin_client.go:60-70` (`InitHTTPClient`, dial target).
  - The other `GetAdminServerConfig()` readers use only the port (`server.go:74`, `ui_desktop.go:58`,
    `cmd/ragflow_server.go:430,731`).
- **An env override exists.** Viper uses `SetEnvPrefix("RAGFLOW")`, the `.`→`_` replacer and `AutomaticEnv`
  (`internal/server/config.go:60-62`). `ParseAdminConfig` reads `admin.host` from the root viper
  (`internal/server/config/admin_config.go:43-45`). `RAGFLOW_ADMIN_HOST` is the override the repo's own tests use
  (`internal/server/bootstrap/admin_heartbeat_test.go:50`, `runtime_test.go:57`).
- **The ingestor already shares a network with the api.**
  - The api is on `lab` (`ragflow-go-lab_qdrant-go-private`) with alias `ragflow-api`, and the ingestor is on `lab`
    too (wp17 `docker/compose.go-app.yml`, ingestor `networks: [lab, model-egress, chat-stub]`).
  - Live probe from `ragflow-go-app-ingestor-1`: `getent hosts ragflow-api` → `172.20.0.8`, and
    `GET http://ragflow-api:9381/api/v1/admin/ping` → HTTP 200.
  - So **no network change is needed**. RC-625's "Where" text ("the ingestor sits on its own network") is wrong on
    that point and is corrected in the register.
- **Liveness is push-based.**
  - `HandleHeartbeat` stores the sender's message (`internal/admin/service.go:1251-1263`).
  - The services list marks a server `alive` when its last heartbeat is less than 5 × the heartbeat interval old
    (`service.go:734-742`). There is no dial-back.
  - The ingestor reports its own first non-loopback IPv4 (`utility.GetLocalIP`), which is only displayed.
- **The sidecar does not inherit the container env.** Its children get an explicit list: conf `fork_sidecar.env`
  (`internal/server/config/fork_sidecar_config.go:384`), copied at `internal/ingestion/forkrun/sidecar.go:220`.
  The sidecar's Python has no `ADMIN_HOST` (grep over `vision_sidecar`).

RC-579 (all citations are wp17 files):

- **Compile templates.**
  - `loadBuiltinTemplates` and `LoadWikiPresets` read `<cwd>/internal/ingestion/knowledge_compile/templates[/wiki]`
    (`internal/service/compilation_template_service.go:142-150,300-302`; `utility.GetProjectBaseDirectory` = cwd,
    which is `/ragflow-go`).
  - A missing directory gives `[]`.
  - Their only constructor is the API server (`internal/server/api/server.go:222`). No ingestor or admin reader exists.
- **Agent templates.**
  - The only reader of `internal/agent/templates` is `SeedCanvasTemplates`, through `findAgentTemplatesDir`
    (`internal/dao/canvas_template_seed.go:39-60,189-205`).
  - Its only caller is `MigrateLegacy` (`internal/dao/database.go:846`), which is the baseline and runs only when
    `database_version` is empty (`internal/migration/runner.go` `migrate`/`readVersion`).
- **The lab DB is versioned.** It has `database_version` rows 0 and 1, both 2026-12-10 12:14:49 (F2), and
  `canvas_template` holds 0 rows (SELECT this session).

## 2. Decisions

### 2.1 RC-625: one ingestor env key

- Add `RAGFLOW_ADMIN_HOST: ragflow-api` to the ingestor service. The ingestor's heartbeat then dials
  `ragflow-api:9381` on `lab`.
- Unchanged: the conf file, the networks, the api's heartbeat (still `0.0.0.0` = its own namespace, which the admin
  shares) and the admin's bind.
- Rejected alternatives:
  - **`admin.host: ragflow-api` in the shared conf.** It would also move the api's dial to its own lab IP, and the
    file is golabinfra-rendered and outside the repo.
  - **A new shared network.** The ingestor and api already share `lab`.

### 2.2 RC-579, compile half: one read-only bind on the api

- Bind `<tree>/internal/ingestion/knowledge_compile/templates` to `/ragflow-go/internal/ingestion/knowledge_compile/templates`,
  read-only, on the api only (the only reader, §1).
- Upstream copies the directory into its image (`Dockerfile:320`). The go-live image work does the same (§5).

### 2.3 RC-579, agent half: split out, not in this window

- **No code path seeds a versioned DB.** Re-running the baseline (by clearing `database_version`) is unsafe:
  - `MigrateLegacy`'s data migrations are gated by the legacy marker `system_settings`
    `mysql_migration.database.version` (`GetDatabaseMigrationVersion`/`shouldSkipMigration`, for example
    `internal/dao/migration.go:742-746`, `conversation_history_migration.go:96-100`, `dsl_version_migration.go:92-96`).
  - Step `000001` deleted that marker (`internal/migration/v000001*.go`).
  - A re-run would therefore replay every one of them on the live data.
- **A bind of `internal/agent/templates` would be a dead mount on this DB.** It is not added.
- **The remainder goes to the register** (RC-579 narrowed, or RC-633), with trigger "first code unit after U15".
  The likely mechanism is a `MigrateForkSteps` step, and its design must cover:
  - `forkStepsReady`: the servers refuse to start while a step is pending;
  - the seeder's `DELETE … WHERE id NOT IN (…)`: on a versioned DB it would delete any user-added template.
  - First check whether upstream after v1.1.0 already re-seeds on versioned DBs.
- A fresh DB (go-live is a fresh deployment) seeds through the baseline, provided the image or compose supplies the
  directory (§5).

### 2.4 Where the change lives

- **Until U15:** extend `inputs/u13/compose.u13-conf.yml`, the existing U13 override.
  - The carried rule ("wp17 compose file plus `compose.u13-conf.yml`") stays word for word.
  - No helper hardcodes the pair: grep of `inputs/u13` for `compose.u13-conf.yml` finds only handovers.
  - The bind source is the wp17 tree, which is frozen, so it is stable.
  - The override's header comment gains one line naming RC-625/RC-579 and §2.5.
- **Main's `docker/compose.go-app.yml` is not touched before U15.**
  - The rollback runs the old binary on it, and the change belongs to the merged tree. (Main already has a
    `knowledge_compile/templates` directory, at its pre-merge content: sol r1 F6 corrected an earlier premise here.)

### 2.5 U15 carry (binding on U15)

- After the merge-back, before U15's recreate, one commit on the merged branch adds the same two entries to
  `docker/compose.go-app.yml`, with sources repointed to `/home/jo/rf/ragflow_go/…`:
  - `environment: {RAGFLOW_ADMIN_HOST: ragflow-api}` on the ingestor, with a comment: the heartbeat's dial target;
    the admin shares the api's namespace and listens on all interfaces.
  - the compile-template bind on the api, with a comment citing RC-579.
- That commit also amends the header line "the API reaches the admin server on 0.0.0.0:9381 as configured" to name
  the ingestor's route.
- No L-section changes reach: no network or egress is added, and L14 is untouched. The reviewer checks this claim.
- After U15's recreate, re-run F7 and F22 (§4) as U15 rows.
- The U15 bullet in the checklist's closing note and the next handover carry this.

## 3. The window

Preconditions (preflight, read-only):

1. `a1.sql`'s `active_ingestion` and `task_open` queries: 0 active `ingestion_task` and 0 open
   `artifact_enrichment` (idle `visual_graph_due` markers are allowed, as at C1).
2. wp17 HEAD `ffdf1d59bb` with 0 tracked changes, and the main checkout clean apart from `AGENTS.md`.
3. `ls` the bind source on the host. It has 8 YAMLs plus `wiki/`.

Steps:

1. Edit `compose.u13-conf.yml` (Edit tool) to exactly the §6 text, then commit it alone.
2. Render proof:
   - Run `docker compose -f <wp17>/docker/compose.go-app.yml -f <override> config --no-env-resolution` at the
     previous commit and at the new one, both rendered into the session scratchpad (never `res/`), and diff the two.
     `--no-env-resolution` keeps the admin's `env_file` secret out of the rendered files (sol r1 F4).
   - **Pass:** exactly one added api volume (the template bind) and one added ingestor `environment` key.
   - Pre-checked this session on a scratch copy: exactly those 10 diff lines. That run did not use
     `--no-env-resolution`, and its rendered files were deleted after the diff. Only the diff is kept, under `res/`.
3. Recreate api, ingestor and admin from the wp17 tree (`cd /home/jo/rf/ragflow_go-wp17`), with
   `docker compose -f docker/compose.go-app.yml -f <override> up -d --force-recreate api ingestor admin`.
   - All three are recreated, because the admin's `network_mode: service:api` binds it to the api's container.
   - No `--init-superuser` (as at F3).
4. Wait for readiness, bounded at 180 s: api ping on 9380 and admin ping on 9381 inside the api netns. 0 restarts.

## 4. Verification

- **F7 (RC-625):**
  - The ingestor log has `Heartbeat HTTP client initialized` with `admin_host=ragflow-api`.
  - Status lines (sol r1 F2):
    - One `Admin server is unavailable` at boot is allowed. The first heartbeat runs at once, and the admin is
      recreated at the same moment.
    - Pass: the ingestor's last status transition after admin readiness is `Admin server is available`, with no
      `unavailable` line after it. The initial state is `NotInitialized` (`internal/server/local/admin_status.go`),
      so a first success does log `available`.
  - The admin `GET /api/v1/admin/services` (`f20/f20_endpoints.sh` route) lists an `ingestor` row with status
    `alive`, next to `api`.
  - A second read at least 20 s later still shows the ingestor row `alive`, with a later timestamp than the first
    read (sol r1 F3). After a success the sender skips three ticks (`admin_client.go:89-94`), so a report arrives
    about every 12 s, and `alive` lasts under 15 s.
  - `docker inspect` (State only, via `--format`) shows the ingestor running, with 0 restarts.
- **F22 (RC-579, compile half):**
  - `GET /api/v1/compilation-templates/builtins` returns a non-empty list. By sol r1's source check, 7 of
    the 8 file templates survive the kind filter (`timeline` is dropped), plus the additional built-ins.
  - `GET /api/v1/compilation-templates/wiki-presets` returns a non-empty list.
  - Both go through the F19 helper's token route.
- **Regression:**
  - F24-style scan of the api, ingestor and admin logs since the recreate: 0 `byte drift|traceback|panic`.
  - One retrieval smoke on a test dataset (CLAUDE.md after-deploy rule).
  - `GET /pipelines?type=builtin` still lists 2.
- **Evidence:** `inputs/u13/rc625_rc579/res/*.txt`, with names under 10 hex characters. Run `git status --ignored`
  before committing.

## 5. Out of this window (recorded)

- **Agent-template seeding** (§2.3): register, code unit after U15.
- **The image:** `docker/Dockerfile.go-lab-app` should COPY both template directories as upstream does
  (`Dockerfile:315,320`). That makes the compose bind unnecessary at go-live and lets a fresh DB seed agent
  templates. It is recorded under RC-579's trigger for the go-live image work. Not done here, because no image
  rebuild is in scope.

## 6. Exact override text after the edit

```yaml
# U13 window only (wp17 PLAN §6 amendment, 2026-12-10): run the merged binary on the merged tree's conf/.
# Use with the wp17 worktree's docker/compose.go-app.yml (no --init-superuser), from /home/jo/rf/ragflow_go-wp17:
#   docker compose -f docker/compose.go-app.yml -f <this file> ...
# Compose merges volumes by target, so each entry replaces the main-checkout conf source. Removed at U15, which
# recreates on the main checkout's compose file without this override.
# Gate row 6b (b), 2026-12-10 (inputs/u13/rc625_rc579/plan.md): the ingestor's heartbeat dials the admin through the
# api's lab alias (RC-625), and the api reads the compile templates from the merged tree (RC-579). U15 moves both
# into docker/compose.go-app.yml (plan §2.5).
services:
  api:
    volumes:
      - {type: bind, source: /home/jo/rf/ragflow_go-wp17/conf, target: /ragflow-go/conf, read_only: true, bind: {create_host_path: false}}
      - {type: bind, source: /home/jo/rf/ragflow_go-wp17/internal/ingestion/knowledge_compile/templates, target: /ragflow-go/internal/ingestion/knowledge_compile/templates, read_only: true, bind: {create_host_path: false}}
  ingestor:
    environment:
      RAGFLOW_ADMIN_HOST: ragflow-api
    volumes:
      - {type: bind, source: /home/jo/rf/ragflow_go-wp17/conf, target: /ragflow-go/conf, read_only: true, bind: {create_host_path: false}}
  admin:
    volumes:
      - {type: bind, source: /home/jo/rf/ragflow_go-wp17/conf, target: /ragflow-go/conf, read_only: true, bind: {create_host_path: false}}
```

## 7. Failure states and rollback

- **Preflight finds an active ingestion:** stop and wait. No partial step has been taken.
- **The render diff differs from §3 step 2:** stop and do not recreate. Revert the override commit.
- **A service fails readiness, or restarts:**
  - `git revert` the override commit and recreate the three services on the pair as it was.
  - This restores today's deployment state. The plan makes no schema or data change. The only DB writes are the
    helper logins' `access_token` and `last_login_time` updates (sol r1 F5), which have no functional effect.
  - Record the logs.
- **F7 fails, with no ingestor row:**
  - Capture the ingestor's heartbeat lines and a `curl ragflow-api:9381/api/v1/admin/ping` from the ingestor.
  - Keep the change, which is harmless, and diagnose it. This is the first of at most three fix-verify cycles.
- **F22 is still empty:**
  - Check the mount inside the api (`ls /ragflow-go/internal/ingestion/knowledge_compile/templates`) and the api's cwd.
  - Same rule as F7.
- **The U13 full rollback (§6.8) is unchanged.** It runs the old binary on main's compose file, which this plan does
  not touch.

## 8. Register edits (main checkout, same session, Edit tool only)

- **RC-625:**
  - Correct "Where": the ingestor shares `lab` with the api and resolves `ragflow-api`, and the admin listens on
    all interfaces.
  - Fix: the env override, plus the U15 carry.
  - Status after F7.
- **RC-579:**
  - Compile half fixed by the api bind, plus the U15 carry.
  - Agent half: no seed path on a versioned DB (§2.3). Remains C, with trigger "first code unit after U15, or a
    fresh DB".
  - The image COPY is noted for go-live.
- **Not in the register:** the `gomigration preflight` drift is already in the unrelated-findings list.
