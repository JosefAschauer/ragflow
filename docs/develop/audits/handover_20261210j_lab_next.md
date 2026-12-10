# Handover 2026-12-10j (lab session): U13 DONE (gate row 6b applied); U15 next

Supersedes 10i. This file stands alone.

- **PLAN dir:** `docs/develop/audits/wp17_merge_plan_v110_20261207`.
  - The U13 record is `inputs/u13/checklist.md`; its closing note records the 6b outcome.
  - Evidence goes under `<row>/res/`, saved as `.txt`. `.gitignore:64` drops any path with 10 or more consecutive hex
    characters. Run `git status --ignored` before committing.
- **wp17 worktree:** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, tip `ffdf1d59bb`.
  - Still FROZEN until U15's merge-back.
  - Checked 16:4xZ: HEAD `ffdf1d59bb`, 0 tracked changes, `.serena/project.yml` md5
    `d6814b433ff906ebda80e2aa1a5791a7`.
- **Main checkout:** `spike/go-qdrant-rc1`, tip = this file's commit. `.serena/project.yml` md5
  `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` is modified and not ours: leave it unstaged.
- **Lab app:**
  - api, ingestor and admin run binary `607ad247…` on the wp17 compose file plus `inputs/u13/compose.u13-conf.yml`,
    at override commit `6ba0898afa`.
  - Started 16:32:30Z, 0 restarts. Lab web `:13000` serves `dist-ffdf1d59b`.
  - The recreate swapped the `lab` IPs: api `172.20.0.7`, ingestor `172.20.0.8`. Use the names, not the IPs.
  - The api ping is `/api/v1/system/ping`. `/v1/system/ping` is a 404; that bad path is the source of the 36 warns in
    the api's 16:32 log.

## Done this session (commits `cebc357f09` … `55ef300ce4`, plus this file's)

- **6b plan:** `inputs/u13/rc625_rc579/plan.md`.
  - Sol r1 APPROVE WITH CHANGES (`review_6b_plan_sol_r1.md`). F1-F6 were verified and folded. There was no round 2.
- **RC-625 FIXED in the lab.**
  - The ingestor sets `RAGFLOW_ADMIN_HOST=ragflow-api`. No network change was needed: the ingestor already shares
    `lab` with the api, and the admin listens on `:9381` on all interfaces.
  - F7 PASS: the `ingestor` row is `alive` on two reads 21 s apart, and its heartbeat advanced.
- **RC-579 compile half FIXED in the lab.**
  - A read-only bind of the wp17 compile templates on the api.
  - F22 PASS: `builtins` returns 7 (`timeline` is dropped by the kind filter) and `wiki-presets` returns 6.
- **RC-579 agent half: a recorded gap, by operator ruling (2026-12-10).**
  - `canvas_template` has 0 rows, and no code path seeds a versioned DB.
  - Follow-up: a code unit after U15. The register entry names its design constraints.
- **Smokes and scan:** retrieval on music, Psychology and TCM returned 30 chunks each, and the log re-scan has 0 hits.
- **U13 is DONE.**
- **Register:** RC-625 is FIXED and RC-579 is split. Prod relays RC-633 (D, RR-8) and RC-634 (D) are new. Both
  replies were sent to prod; delivery was confirmed, reading was not.

## Next, in order

1. **U15**, per PLAN.md's U15 bullet (around line 343), which now includes the **6b carry**:
   - merge back `wp17/merge-v110` into `spike/go-qdrant-rc1` (PLAN U15 row: a conflict with a commit landed during
     the freeze means stop);
   - `diff -r` the two `conf/` directories;
   - **before the recreate, one commit adds to `docker/compose.go-app.yml`:**
     - the ingestor's `environment: {RAGFLOW_ADMIN_HOST: ragflow-api}`;
     - the api's read-only bind of `/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/templates` to
       `/ragflow-go/internal/ingestion/knowledge_compile/templates`;
     - the admin header comment amended (plan §2.5);
   - recreate on the main compose file without the override;
   - re-check the mounts;
   - retrieval smoke on all three test datasets;
   - the log scan;
   - **re-run F7 and F22 with `inputs/u13/rc625_rc579/verify.sh`;**
   - then remove the wp17 worktree.
   - Check the bound binary path and the build per the PLAN's U15 row before the recreate.
2. After U15: the RC-579 agent-half seed unit, as a plan first. Check first whether a later upstream tag already
   re-seeds on versioned DBs.
3. Then U7-U9 per decision B (PLAN U14 row).

## Carried (binding)

- **Until U15 or a rollback:** every `ragflow-go-app` compose call uses the wp17 compose file plus
  `inputs/u13/compose.u13-conf.yml`. No `q1e_lab_window`, no image-cloud overlay.
- **Rollback:**
  - DROP and CREATE the database, load `backups/ragflow_go-pre-u13-20261210T121432Z.sql`, and re-run A1.
  - Start the old binary (`backups/ragflow_server.pre-u13-20261210T121439Z`) on the main compose file.
  - Re-point `/home/jo/rf/ragflow-go-lab/web/current` to `dist-6e07737a9`, then
    `docker compose -f docker/compose.go-web.yml up -d --force-recreate web`.
  - The 6b change sits only in the override, which the rollback does not use.
- **Next free register number: RC-635.**
- **Lab leftovers, on purpose:** the RC-582 orphans (12-08's set, F9's and F21's commits, items and
  `knowledge_compile_docs` rows) and the soft-deleted F9 and F21 groups.
- **Smoke helpers:**
  - `rc625_rc579/verify.sh`: F7 and F22.
  - `f19/f19_pdf_smoke.sh`: API calls with the tcm-copy token on stdin.
  - `f20/f20_endpoints.sh`: the admin API.
  - Test datasets (tenant `18ae692a…`): music `fb3d6b9e…`, Psychology `119fa2d4…` and TCM `415b04a6…`.
  - qdrant-go: by IP `172.20.0.2` only.
  - Lab MySQL: `docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql
    -ugolab ragflow_go'`.
  - `docker compose config`: always with `--no-env-resolution`, because the admin `env_file` holds the bootstrap
    password.
- **Unrelated findings to schedule:**
  - the comment at `chunk.go:2711-2712`;
  - the cite at `canonical_index.py:928`;
  - the rebase prompt's L68 and the F14 row still name the rc192 replay command (use the rc226 copy);
  - PLAN §6 and L69 have no web-bundle step;
  - `tools/gomigration preflight` has drifted from `docker/compose.go-lab.yml` (`f11b/res/preflight_tool_drift.txt`);
  - the image should COPY both template directories for go-live (RC-579).
- **Before trusting new commits:** `git var GIT_AUTHOR_IDENT` is Josh66, and `core.worktree` is unset.
- **Process note:** this session edited two checklist rows with a Python string replace instead of Edit. The diff
  was verified (rows F7 and F22 only), but the rule stands: Edit/Write only for docs and the register.
