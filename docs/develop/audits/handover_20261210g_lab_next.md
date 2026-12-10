# Handover 2026-12-10g (lab session): U13 F13-F18 PASS, lab web on the merged bundle; F19 onward open

Supersedes 10f. This file stands alone.
- **PLAN dir:** `docs/develop/audits/wp17_merge_plan_v110_20261207`. The U13 record is `inputs/u13/checklist.md`; tick
  rows there, each with its evidence path. Evidence goes under `inputs/u13/f<N>/res/`. Never use `out/` (gitignored);
  `*.log` is gitignored too: save evidence as `.txt`.
- **wp17 worktree:** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, tip `ffdf1d59b`. **FROZEN:** no commit,
  checkout or reset. Its `conf/` is live-mounted into the lab app. Build or run web things on an archive copy, never in it.
  Checked at handoff: no tracked changes (only `.codegraph/`, `.serena/` untracked), HEAD `ffdf1d59bb`,
  `.serena/project.yml` md5 `d6814b433ff906ebda80e2aa1a5791a7` (unchanged).
- **Main checkout:** `spike/go-qdrant-rc1`, tip = this file's commit. `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`.
- **Lab app:** api, ingestor and admin run `607ad247…` on the wp17 conf override (started 12:14:55Z).
- **Lab web:** `:13000` now serves `dist-ffdf1d59b` (F25).

## Done this session (commits `b1e4e46920`, `3a65e8aa26`, `b62b7930e2`, `3970e06aac`)
- **F13 PASS (C47):** `LAB_GAPS["api_4_conversation"]` gains `dsl`, `version_title` (main checkout, the mounted one).
  - Preflight: 0 RUNNING `ingestion_task`. The 31 open `artifact_enrichment` rows are `progress = -1` (failed, from
    November), not active.
  - Only the lab-DB classes discriminate: `--network ragflow-go-lab_qdrant-go-private` plus the answer secret (README
    "Lab-runtime test suite"). After the edit 6/6 OK; with the pre-edit file `a20` FAILS on exactly that table. The
    no-network module (124 tests) passes either way.
  - Sol review: SHIP, no findings.
  - Its open note: vendored agent code (`vendor/api/db/services/canvas_service.py:357`) still reads
    `API4Conversation.dsl`/`version_title`, which the merge dropped. Whether any canonical sidecar mode reaches it is
    not checked: trace it by call path; if reached, register it (next RC-631).
- **F14 PASS (L68):** `XSS_SURVIVORS=0 CODE_TEXT_LOST=0`. The rc192 `pipeline_replay.mjs` refuses the relative
  `./remark-display-math` import since RC-226. **Use the rc226 copy** (`audits/rc226_display_math_20261119/`).
- **F15 PASS (R32):** 32 failed of 2584 tests, 15 of 359 suites; the red set equals the known-red file (0 extra, 0 green).
  - Script `inputs/u13/f15/web_gate.sh` (now calls the rc226 replay): an archive of `ffdf1d59b` at `/home/jo/rf/ragflow-go-lab/build-wp17/u13-work/web`.
  - `deps-e0aeecf4/node_modules` was gone. It is re-installed (`npm ci --legacy-peer-deps=false`, rc 0, lock md5
    equal).
- **F16 done:** memory `feedback_rc3_server_start_does_not_migrate.md` now carries the v1.1.0 mechanism.
  - Servers refuse while `NeedsMigration`.
  - The baseline AutoMigrate runs only on an unversioned DB. The lab DB is versioned now.
  - So a new column needs a `MigrateForkSteps` step.
- **F17 + F18 PASS** (`inputs/u13/f17/browser_f17_f18.py`, read-only):
  - The VLM picker lists `lab-chat-stub`.
  - The datasets footer shows "Total 3", the same as the API `total`.
  - Run on a throwaway `:13001`, then on the deployed `:13000`.
  - Control: the pre-merge bundle showed "Total 0" and never reached the chat Configuration.
- **F25 (new row) done:** the web bundle deploy, built by the L69 recipe.
  - `current` points at `dist-ffdf1d59b`, and the web container was recreated on the unchanged compose file.
  - The PLAN had no web step; the old bundle mis-read the merged API.
- **Register:** RC-628 (RR-4), RC-629 (RR-5) and RC-630 (RR-6), all D, with the not-read Go-twin parts named.
  RC-628 has a trigger. The RC numbers were sent to prod ("Ragflow Prod fixes").

## OPERATOR DECISION (blocks U13 DONE, and therefore U15)
- **Gate row 6b (F7):** the ingestor row is missing (RC-625, pre-existing lab topology). Choose:
  - (a) merge with a recorded gap;
  - (b) a fix before U15: a compose and conf plan plus a sol review.
- Ask when U13's other rows are done. Do not change the app compose in the U13 window.

## Next, in order
1. F19: the native PDF smoke (upstream kind `?dataset_kind=upstream`, one PDF, e.g. `test/benchmark/test_docs/Doc1.pdf`):
   parse COMPLETED with chunks > 0. Delete the throwaway dataset after.
2. F20: the merge-changed endpoints.
3. F21: RC-580. Use the F9 recipe, without `embedding_model` in the template.
4. F22: RC-579.
5. F11b: plan the run under `CONFORMANCE.md` §Execution gate first.
6. F24: the log re-scan.
7. **Gates U13 DONE:** the F13 note above, the `canvas_service` reach by call path. If a canonical mode reaches it, the
   breakage is merge-introduced: register it and fix before U15.
8. **RC-628's unread half:** trace whether Go's re-parse cleanup removes images that only vision-collection points
   reference (a vision PDF re-parse with delete is a go-live route). Settle the class: D with the twin check, or C.
9. Then the operator decision on 6b, then U15 per handover 10d.

## Carried (binding)
- **Until U15 or a rollback:** every `ragflow-go-app` compose call uses the wp17 compose file plus
  `inputs/u13/compose.u13-conf.yml`. No `q1e_lab_window`, no image-cloud overlay.
- **Rollback:**
  - DROP and CREATE the database, load `backups/ragflow_go-pre-u13-20261210T121432Z.sql`, and re-run A1.
  - Then start the old binary (`backups/ragflow_server.pre-u13-20261210T121439Z`) on the main compose file.
  - **Also** re-point `/home/jo/rf/ragflow-go-lab/web/current` to `dist-6e07737a9` and run
    `docker compose -f docker/compose.go-web.yml up -d --force-recreate web`.
- **Next free register number: RC-631.**
- **Lab leftovers, on purpose:**
  - RC-582 orphans: 12-08's set, plus F9's 4 commits, 4 items and 1 `knowledge_compile_docs` row.
  - The soft-deleted F9 group `eb5079aa…`.
- **Smoke helpers:**
  - API calls pass the tcm-copy token on stdin into `docker exec ragflow-go-app-api-1 … curl 127.0.0.1:9380` (see
    `f10/`, `f12/`).
  - qdrant-go only by IP `172.20.0.2`.
  - Lab MySQL: `docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql
    -ugolab ragflow_go'`.
  - Browser login: `tcm-copy@lab.invalid`, password file `secrets/identity/tcm-copy-password`; run under
    `/usr/bin/python3 -B`; one browser job at a time.
- **Unrelated findings to schedule:**
  - the comment at `chunk.go:2711-2712`;
  - the cite at `canonical_index.py:928`;
  - the merged canvas-template seeder runs only in the baseline;
  - rebase prompt L68 and the F14 row name the rc192 replay command, stale since RC-226 (use the rc226 copy);
  - PLAN §6 and L69 have no web-bundle step in the deploy sequence (F25 did it ad hoc).
- **`AGENTS.md` in the main checkout:** modified and not ours. Leave it unstaged.
- **Before trusting new commits:** `git var GIT_AUTHOR_IDENT` is Josh66, and `core.worktree` is unset.
- **Reviewers:** Codex sol. Neon is out until about 2026-12-12 23:00Z.
- **Ignore:** a stale `ScheduleWakeup` asking to fold in the sweep (already done).
