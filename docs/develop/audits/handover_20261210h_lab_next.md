# Handover 2026-12-10h (lab session): U13 F19-F22 done; F11b next

Supersedes 10g. This file stands alone.
- **PLAN dir:** `docs/develop/audits/wp17_merge_plan_v110_20261207`. The U13 record is `inputs/u13/checklist.md`; tick
  rows there, each with its evidence path. Evidence goes under `inputs/u13/f<N>/res/`. Never use `out/` (gitignored);
  `*.log` is gitignored too: save evidence as `.txt`.
- **wp17 worktree:** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, tip `ffdf1d59b`. **FROZEN:** no commit,
  checkout or reset. Its `conf/` is live-mounted into the lab app. Build or run web things on an archive copy, never in it.
  Read-only reads only this session. Checked at handoff: HEAD `ffdf1d59bb`, no tracked changes, `.serena/project.yml` md5
  `d6814b433ff906ebda80e2aa1a5791a7` (unchanged).
- **Main checkout:** `spike/go-qdrant-rc1`, tip = this file's commit. `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`.
- **Lab app:** api, ingestor and admin run `607ad247…` on the wp17 conf override (started 12:14:55Z).
- **Lab web:** `:13000` serves `dist-ffdf1d59b` (F25).

## Done this session (commits `a7407727f1`, `963d9f668e`, `a149407a57`, `f53434f21b`, and the amendment after this file)
- **F19 PASS (native PDF smoke):** upstream-kind dataset, `Doc1.pdf` ran COMPLETED with 1 chunk.
  - The ingestor log shows `parse_method: DeepDOC`, then render, ocr and `dla_tsr done`.
  - The dataset was deleted; 0 qdrant-go points remain for it.
  - Limit: one page, so only the cold DLA path ran; the session-cache reuse was not exercised.
  - Side finding **RC-631 (C, new)**: every successful run writes its terminal pipeline log twice.
    - The writers: executor `pipeline_executor.go:400`, then ingestor `ingestion_service.go:1114`.
    - The second write logs "pipeline log … is gone or already terminal; 3 entry dropped".
    - The row keeps the mid-run `progress` (0.2 for a DONE run).
    - Pre-existing at lab HEAD (`:276`/`:997`), so not from the merge.
    - Pre-existing too: pre-deploy DONE rows carry 0.2, 0.8 and 0.96.
    - No web reach: the overview renders `progress_msg` only, and the merged progress endpoint takes `percent` from
      the progress store (`progress.go:149`).
    - **F24 must expect this warn once per successful run.**
- **F20 PASS:** providers and instances by id and by name, recent-apps, ingestion progress, and admin users all
  answer code 0. The admin user list has no `role_id`, and `?role=` is ignored.
  - `GET /providers/<provider_id>` answers 404: `ShowProvider` looks up names only, unlike its sibling instance routes.
    **RC-632 (C, new)**, no web reach.
  - Admin roles: the community web gates `/admin/roles*` behind `IS_ENTERPRISE`; on `!ee` the route answers NoRoute
    404.
- **F21 PASS, RC-580 closed:** the F9 fixture ran without `embedding_model` in the template, for tcm-copy with no tenant
  default embedding (`user_tenant.embd_id ''`).
  - The compile ran with `embed_ready: true`, made 3 pages, and logged 0 errors. Stub run `u13f21wiki`: 4/4 hits.
  - The throwaways were deleted. This run's RC-582 orphans were left, as in F9.
- **F22 FAIL, RC-579 still open:** `builtins` and `wiki-presets` answer `[]`, and both template directories are absent
  in the app.
  - The fix: read-only binds of wp17 `internal/ingestion/knowledge_compile/templates` and `internal/agent/templates`,
    plus a seed run (the seeder runs only in the baseline migration).
  - The fix is a compose change, so it joins the 6b plan below.

## OPERATOR DECISION (blocks U13 DONE, and therefore U15)
- **Gate row 6b (F7):** the ingestor row is missing (RC-625, pre-existing lab topology). **Now also RC-579 (F22).**
  Choose:
  - (a) merge with recorded gaps;
  - (b) a fix before U15: one compose and conf plan covering RC-625 and RC-579, plus a sol review.
- Ask when U13's other rows are done. Do not change the app compose in the U13 window.

## Next, in order
1. **F11b:** plan the run under wp17 `internal/engine/qdrant/CONFORMANCE.md` §Execution gate first, and get the
   plan a sol review before running anything.
   - Tests: `TestTextSimilarityVectorDeleteQdrant119` and `TestVisionStoreQdrant119`; also read the opt-in env of
     `TestDocEngineQdrantLive` and `TestCountVisionPointsOnLabQdrant`.
   - Each needs:
     - the lab runtime preflight and the negative production-reachability checks;
     - a fresh `ragflow_conformance_<12-24>` prefix;
     - endpoint `http://qdrant-go:6333`;
     - a static `-c` binary on a digest-pinned runner image, on `ragflow-go-lab_qdrant-go-private` only;
     - one suite at a time.
2. **F24:** re-scan the logs (`byte drift|traceback|panic`; api, ingestor, admin). Expect the RC-631 warns.
3. **Gates U13 DONE:** trace by call path whether a canonical sidecar mode reaches the vendored agent code
   `vendor/api/db/services/canvas_service.py:357`. It reads `API4Conversation.dsl`/`version_title`, which the merge
   dropped. If a mode reaches it, the breakage is merge-introduced: register it (next RC-633) and fix it before U15.
4. **RC-628's unread half:** does Go's re-parse cleanup remove images that only vision-collection points reference?
   A vision PDF re-parse with delete is a go-live route. Settle the class: D with the twin check, or C.
5. Then the operator decision on 6b (+RC-579), then U15 per handover 10d.

## Carried (binding)
- **Until U15 or a rollback:** every `ragflow-go-app` compose call uses the wp17 compose file plus
  `inputs/u13/compose.u13-conf.yml`. No `q1e_lab_window`, no image-cloud overlay.
- **Rollback:**
  - DROP and CREATE the database, load `backups/ragflow_go-pre-u13-20261210T121432Z.sql`, and re-run A1.
  - Then start the old binary (`backups/ragflow_server.pre-u13-20261210T121439Z`) on the main compose file.
  - **Also** re-point `/home/jo/rf/ragflow-go-lab/web/current` to `dist-6e07737a9` and run
    `docker compose -f docker/compose.go-web.yml up -d --force-recreate web`.
- **Next free register number: RC-633.**
- **Lab leftovers, on purpose:**
  - RC-582 orphans: 12-08's set, F9's 4 commits, 4 items and 1 `knowledge_compile_docs` row, plus F21's 3 commits, 3 items
    and 1 `knowledge_compile_docs` row.
  - The soft-deleted F9 and F21 groups.
- **Smoke helpers:**
  - API calls: copy `inputs/u13/f19/f19_pdf_smoke.sh` (`AJ`, `_tok`). The tcm-copy token goes on stdin into
    `docker exec ragflow-go-app-api-1 … curl 127.0.0.1:9380`.
  - Admin API: `f20/f20_endpoints.sh` (bootstrap admin, port 9381 in the api netns).
  - Wiki fixture: `f21/f21_build.sh`.
  - qdrant-go only by IP `172.20.0.2`.
  - Lab MySQL: `docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql
    -ugolab ragflow_go'`.
  - Browser login: `tcm-copy@lab.invalid`, password file `secrets/identity/tcm-copy-password`; run under
    `/usr/bin/python3 -B`; one browser job at a time.
- **Unrelated findings to schedule:**
  - the comment at `chunk.go:2711-2712`;
  - the cite at `canonical_index.py:928`;
  - rebase prompt L68 and the F14 row name the rc192 replay command, stale since RC-226 (use the rc226 copy);
  - PLAN §6 and L69 have no web-bundle step in the deploy sequence (F25 did it ad hoc).
- **`AGENTS.md` in the main checkout:** modified and not ours. Leave it unstaged.
- **Before trusting new commits:** `git var GIT_AUTHOR_IDENT` is Josh66, and `core.worktree` is unset.
- **Reviewers:** Codex sol. Neon is out until about 2026-12-12 23:00Z.
- **Ignore:** a stale `ScheduleWakeup` asking to fold in the sweep (already done).
