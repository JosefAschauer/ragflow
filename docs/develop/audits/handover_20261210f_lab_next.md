# Handover 2026-12-10f (lab session): U13 F12 PASS; F13 onward open; one operator decision blocks U15

Supersedes 10e. This file stands alone.
- **PLAN dir:** `docs/develop/audits/wp17_merge_plan_v110_20261207`. The U13 record is `inputs/u13/checklist.md`; tick
  rows there, each with its evidence path. Evidence goes under `inputs/u13/f<N>/res/`. Never use `out/`: it is
  gitignored.
- **wp17 worktree:** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, tip `ffdf1d59b`.
  - **FROZEN:** no commit, checkout or reset. Its `conf/` is live-mounted into the lab app.
  - Checked 13:1xZ: no tracked changes (only untracked `.codegraph/`, `.serena/`), `.serena/project.yml` md5
    `d6814b433ff906ebda80e2aa1a5791a7`.
- **Main checkout:** `spike/go-qdrant-rc1`. `.serena` md5 `26876eb1f0c84ef9a0595b7e492d5eee`.
- **Lab app:** api, ingestor and admin run `607ad247…` on the wp17 conf override (started 12:14:55Z).

## Done this session
- **F12 PASS (RC-619 smoke)**, `inputs/u13/f12/f12_rc619_smoke.sh`, evidence `f12/res/`:
  - The fork-profile dataset is a plain create. Its first parse COMPLETED with 1 chunk in `ragflow_<tenant>`.
  - (a) The ingest with `run:1, delete:true` returned `code 0` and went SCHEDULED → COMPLETED.
    - It logged `document_parse.go:524`. That line comes after `ChunkStoreExists` and after the RC-619 read.
  - (b) The status toggle 0 → 1 returned `code 0` each time, and `available_int` followed.
    - 0 resolve-variants WARN lines.
  - (c) Delete removed the row (0 rows left) and the point (0 left).
  - Dataset deleted. RC-619's "still open: that U13 smoke" line is replaced by the result.
- **Learned, for fork-profile smokes:**
  - The fork profile admits only a naive/general PDF or EPUB (`vision_sidecar/canonical_plan.py:395-403`). A `.txt`
    is refused with `parser:general/DeepDOC`.
  - The fork dataset create refuses `parser_id` ("Extra inputs").
  - Use `test/benchmark/test_docs/Doc1.pdf`, which has 1 page.
  - The document listing carries `ingestion_status`, not `run`.
  - No MySQL `task` row appeared for the document.
- **Sweep:** it was already folded in (F20-F24, `4bd19c7dda`) by the prior session. Nothing more to fold.

## OPERATOR DECISION (blocks U13 DONE, and therefore U15)
- **Gate row 6b (F7):** the ingestor row is missing (RC-625, pre-existing lab topology). Choose:
  - (a) merge with a recorded gap;
  - (b) a fix before U15, which means a compose and conf plan and a sol review.
- Ask it when U13's other rows are done. Do not change compose in the U13 window.

## Next, in order
1. F13: C47 at `vision_sidecar/test_canonical_answer.py:395`. Run the bind-mount preflight first: no RUNNING
   ingestion. The main checkout is mounted.
2. F14 (L68 `pipeline_replay.mjs`) and F15 (R32 web red set), both on the deploy tree.
3. F16: the memory update (L30).
4. F17 and F18: browser checks (memory `reference_lab_dataset_kind_upstream`; one browser job at a time).
5. F19: the native PDF smoke (upstream kind, one PDF).
6. F20: the merge-changed endpoints.
7. F21: RC-580. Use the F9 recipe, but without `embedding_model` in the template config.
8. F22: RC-579.
9. F11b: plan the run under `CONFORMANCE.md` §Execution gate first (preflight, runner image, fresh prefix).
10. F24: log re-scan.
11. Then the operator decision on 6b, then U15 per handover 10d.

## Carried (binding)
- **Until U15 or a rollback:** every `ragflow-go-app` compose call uses the wp17 compose file plus
  `inputs/u13/compose.u13-conf.yml`. No `q1e_lab_window`, no image-cloud overlay.
- **Rollback:** DROP and CREATE the database, load `backups/ragflow_go-pre-u13-20261210T121432Z.sql`, re-run A1, then
  the old binary (`backups/ragflow_server.pre-u13-20261210T121439Z`) on the main compose file.
- **Next free register number: RC-628.**
- **Lab leftovers, on purpose:**
  - RC-582 orphans: 12-08's set, plus F9's 4 commits, 4 items and 1 `knowledge_compile_docs` row.
  - The soft-deleted F9 group `eb5079aa…` (status 0).
  - F12 left nothing: both of its datasets are deleted.
- **Smoke helpers:**
  - API calls pass the tcm-copy token on stdin into `docker exec ragflow-go-app-api-1 … curl 127.0.0.1:9380`;
    see `f10/` and `f12/`.
  - qdrant-go only by IP `172.20.0.2`, never `localhost:6333`.
  - Lab MySQL: `docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql
    -ugolab ragflow_go'`.
- **Unrelated findings to schedule:**
  - the comment at `chunk.go:2711-2712`;
  - the cite at `canonical_index.py:928`;
  - pre-existing: the merged canvas-template seeder runs only in the baseline.
- **`AGENTS.md` in the main checkout:** modified and not ours. Leave it unstaged.
- **Before trusting new commits:** `git var GIT_AUTHOR_IDENT` is Josh66, and `core.worktree` is unset.
- **Reviewers:** Codex sol. Neon is out until about 2026-12-12 23:00Z.
- **Process notes:**
  - Checklist and register edits were made with Python replace scripts that asserted a unique match.
  - A `ScheduleWakeup` fallback from an earlier session may fire, asking to fold in the sweep. That is already
    done; ignore it.
