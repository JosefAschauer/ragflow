# Handover 2026-12-10i (lab session): U13 rows done; 6b fix plan (RC-625 + RC-579) next

Supersedes 10h. This file stands alone.

- **PLAN dir:** `docs/develop/audits/wp17_merge_plan_v110_20261207`.
  - The U13 record is `inputs/u13/checklist.md`. Its closing note, above "Rollback", holds the operator's 6b ruling.
  - Evidence goes under `inputs/u13/<row>/res/`, saved as `.txt`. `out/` and `*.log` are gitignored.
  - **`.gitignore:64` also drops any path holding 10 or more consecutive hex characters**, such as timestamps or
    `f11bc2026…`. Run `git status --ignored` before committing.
- **wp17 worktree:** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, tip `ffdf1d59b`.
  - **FROZEN:** no commit, checkout or reset. Read-only this session.
  - Its `conf/` is live-mounted into the lab app.
  - Checked at handoff: HEAD `ffdf1d59bb`, 0 tracked changes, `.serena/project.yml` md5
    `d6814b433ff906ebda80e2aa1a5791a7`.
- **Main checkout:** `spike/go-qdrant-rc1`, tip = this file's commit. `.serena/project.yml` md5
  `26876eb1f0c84ef9a0595b7e492d5eee`.
- **Lab app:** api, ingestor and admin run `607ad247…` on the wp17 conf override, started 12:14:55Z with 0 restarts.
  Lab web `:13000` serves `dist-ffdf1d59b`.

## Done this session (commits `d14171bbce` … `152aa5380c`, plus this file's)

- **F11b PASS:** the four carried live qdrant tests ran on the lab qdrant-go, one unit each:
  `TestVisionStoreQdrant119`, `TestTextSimilarityVectorDeleteQdrant119`, `TestDocEngineQdrantLive` and
  `TestCountVisionPointsOnLabQdrant`.
  - Plan and runner: `inputs/u13/f11b/plan.md` and `f11b_unit.sh`. Sol r1 and r2 were both SHIP WITH FIXES, all
    findings folded, cap reached.
  - The binary is static (CGO-off, built outside `build.sh` as CONFORMANCE.md forces) and ran on a digest-pinned curl
    image on the private network only.
  - Production Qdrant, both gateways and the name `qdrant` were proven unreachable.
  - All 16 collections showed an empty diff, and the production snapshot was byte-identical before and after.
  - `f11b_unit.sh preflight` is a reusable dry preflight of the lab qdrant-go: no Qdrant contact, mutation-checked.
- **F26 (the gate in step 3 of 10h):** `canvas_service.py:357` is reached by no canonical sidecar mode. Its callers
  are the route modules and `api/channels/bootstrap` via `api/ragflow_server.py`. No RC. Evidence: `f26/res/canvas_reach.txt`.
- **RC-628's unread half:** settled, **D stands**. Go's fork re-parse purge (`forkrun.purgeDocumentAt`) reads
  `img_id`/`display_img_id` from the vision points, at every stamped generation and in the legacy collection, before
  it deletes them. The register is updated.
- **F24 PASS:** 0 `byte drift|traceback|panic` hits; every warn accounted for.
  - RC-631 is refined in the register: it fires only on the upstream-pipeline path. Fork runs fold their log with no
    warn.
- **Unrelated finding to schedule:** `tools/gomigration preflight` is stale against `docker/compose.go-lab.yml`.
  It expects blkio and a 4 GiB cap, a storage `labLink` that is gone, and separate devices, while data and `/` now
  share one filesystem. Evidence: `f11b/res/preflight_tool_drift.txt`.

## OPERATOR DECISION, taken 2026-12-10: gate row 6b = (b), fix before U15

Next, in order:

1. **Plan one compose and conf change** for RC-625 and RC-579 (register entries for both).
   - **RC-625:** the ingestor's admin heartbeat dials its own `0.0.0.0:9381`.
     - The admin shares the api's namespace (`docker/compose.go-app.yml`, admin `network_mode: "service:api"`).
     - The ingestor sits on its own network (`ragflow-go-lab_chat-stub`).
     - The fix needs a shared network and a routable admin host in the ingestor's conf.
     - Sender: `internal/server/bootstrap/admin_heartbeat.go`.
   - **RC-579:** the app lacks `internal/ingestion/knowledge_compile/templates` and `internal/agent/templates`, so
     `builtins` and `wiki-presets` are empty.
     - The fix is read-only binds of the wp17 directories plus a seed run.
     - The seeder runs only in the baseline migration. Find, in code, how to seed on an already-migrated DB.
   - Impact analysis comes first: CodeGraph and the conf readers (`inputs/u13/conf_readers.md`).
   - Read `AGENTS.md`'s Docker section before touching compose.
   - The plan names the window: no ingestion RUNNING, recreate api, ingestor and admin, then the F7 and F22 re-checks.
   - It also keeps the rollback in mind.
2. **Sol review** of the plan (`codex-code-reviewer`, TIER regular; Neon is out until about 2026-12-12 23:00Z). At
   most two rounds.
3. **Apply it in its own window**, then re-run F7 (the admin services list shows the ingestor row) and F22
   (`builtins` and `wiki-presets` non-empty).
   - The compose change must go where the carried rule allows. Today every `ragflow-go-app` compose call uses the
     wp17 compose file plus `inputs/u13/compose.u13-conf.yml`, and wp17 is frozen.
   - So the plan must say where the binds and network live, for example an added override file, and the reviewer
     must check that against the U15 and rollback steps.
4. U13 is DONE. Then U15, per handover 10d (`handover_20261210d_lab_next.md`).

## Carried (binding)

- **Until U15 or a rollback:** every `ragflow-go-app` compose call uses the wp17 compose file plus
  `inputs/u13/compose.u13-conf.yml`. No `q1e_lab_window`, no image-cloud overlay.
- **Rollback:**
  - DROP and CREATE the database, load `backups/ragflow_go-pre-u13-20261210T121432Z.sql`, and re-run A1.
  - Start the old binary (`backups/ragflow_server.pre-u13-20261210T121439Z`) on the main compose file.
  - Re-point `/home/jo/rf/ragflow-go-lab/web/current` to `dist-6e07737a9`, then run
    `docker compose -f docker/compose.go-web.yml up -d --force-recreate web`.
- **Next free register number: RC-633.**
- **Lab leftovers, on purpose:**
  - RC-582 orphans: 12-08's set, F9's 4 commits, 4 items and 1 `knowledge_compile_docs` row, and F21's 3 commits,
    3 items and 1 `knowledge_compile_docs` row.
  - The soft-deleted F9 and F21 groups.
- **Smoke helpers:**
  - API calls: `inputs/u13/f19/f19_pdf_smoke.sh` (`AJ`, `_tok`; the tcm-copy token goes on stdin into
    `docker exec ragflow-go-app-api-1 … curl 127.0.0.1:9380`).
  - Admin API: `f20/f20_endpoints.sh` (bootstrap admin, port 9381 in the api netns).
  - Wiki fixture: `f21/f21_build.sh`.
  - qdrant-go: only by IP `172.20.0.2`.
  - Lab MySQL: `docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql
    -ugolab ragflow_go'`.
  - Browser login: `tcm-copy@lab.invalid`, password file `secrets/identity/tcm-copy-password`; run under
    `/usr/bin/python3 -B`; one browser job at a time.
- **Unrelated findings to schedule:**
  - the comment at `chunk.go:2711-2712`;
  - the cite at `canonical_index.py:928`;
  - rebase prompt L68 and the F14 row name the rc192 replay command, stale since RC-226 (use the rc226 copy);
  - PLAN §6 and L69 have no web-bundle step;
  - the `gomigration` drift above.
- **`AGENTS.md` in the main checkout:** modified and not ours. Leave it unstaged.
- **Before trusting new commits:** `git var GIT_AUTHOR_IDENT` is Josh66, and `core.worktree` is unset (both checked at
  handoff).
- **Process note:** this session once used `sed -i` on the register to fix a one-character line number. The diff was
  verified clean, but the rule stands: Edit/Write only.
