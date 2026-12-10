# Handover 2026-12-10e (lab session): U13 smokes F7-F11 run; F12 onward open; one operator decision blocks U15

Supersedes 10d. This file stands alone.
- **PLAN dir:** `docs/develop/audits/wp17_merge_plan_v110_20261207`. The U13 record is `inputs/u13/checklist.md`; tick
  rows there, each with its evidence path. Evidence goes under `inputs/u13/f<N>/res/`. Never use `out/`: it is
  gitignored, and F8's first commit lost its evidence that way.
- **wp17 worktree:** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, tip `ffdf1d59b`.
  - **FROZEN:** no commit, checkout or reset. Its `conf/` is live-mounted into the lab app.
  - Checked 12:50Z: clean, `.serena/project.yml` md5 `d6814b433ff906ebda80e2aa1a5791a7`.
- **Main checkout:** `spike/go-qdrant-rc1`. `.serena` md5 `26876eb1f0c84ef9a0595b7e492d5eee`.
- **Lab app:** api, ingestor and admin run `607ad247…` on the wp17 conf override. Started 12:14:55Z, 0 restarts.

## Done this session (commits `c41a70412a`..`4bd19c7dda`)
- **F7 FAIL for the ingestor (pre-existing, RC-625 C); PASS for api.**
  - The real admin listing (`f7/f7_admin_services.sh`) shows 5 services plus `api`, and no ingestor row.
  - Cause: the ingestor runs in its own netns (`ragflow-go-lab_chat-stub`) and dials `0.0.0.0:9381`.
  - The same ingestor line is in the deploy logs since 2026-11-19.
  - Admin login: `admin@ragflow.io` with `base64(ADMIN_DEFAULT_PASSWORD)` from `secrets/admin-bootstrap.env`. The hash
    covers the base64 form (`bootstrap.go:280-281`). Never guess credentials.
- **F8 PASS:** a canvas Retrieval on TCM through `/agents/<id>/run`. Refs match `/retrieval`. The path was traced to
  `wireForkRetrievalEntries` (checklist row).
- **F9 PASS:** the wiki fixture was rebuilt on the merged binary (`f9/f9_build.sh`, stub run `u13f9wiki`: 4/4 hits).
  - A Save wrote commit `67392e90…` and the `/commits` listing went from 1 to 2.
  - The fixture was deleted afterwards. RC-582's orphans remain and are recorded there.
- **F10 PASS:** the stamp `u7-lexical-2-fnv1a32` is on 1 of 1 points, 0 points are off-stamp across `chunks_*`, and
  retrieval hits. The dataset was deleted.
- **F11 PARTIAL:**
  - `go-lab-qdrant-it.sh`: `TestChunkStoreLiveGates` PASS.
  - The wrapper still exits 1, because `build.sh --test` also runs `deepdoc/native` under the `integration` tag
    (RC-583 facet).
  - The conformance-gated tests are now **F11b**.
- **Added to the checklist:**
  - F11b;
  - F17-F19: the 08y browser deferrals, and the native PDF smoke from L108 E-f;
  - F20-F24 from the explorer sweep: merge-changed endpoints, RC-580 re-check, RC-579 re-check, record-only F23
    (done), and the log re-scan.
- **Register:**
  - RC-625 new.
  - RC-626 new: agent delete leaves sessions. Upstream Go and prod Python; C. Prod fixes it as its own unit.
  - RC-627 new, prod relay: `audit_vision_image_refs --requeue`; lab D.
  - RC-598 gained the store-delete facet (prod relay).
  - RC-582 gained the merged-binary observation.
  - RC-583 gained the qdrant-tier facet.
  - RC-611 is marked deployed, and RC-590's trigger did not fire.
  - F6's "start-order" wording was corrected.

## OPERATOR DECISION (blocks U13 DONE, and therefore U15)
- **Gate row 6b (F7):** the ingestor row is missing (RC-625, pre-existing lab topology). Choose:
  - (a) merge with a recorded gap;
  - (b) a fix before U15, which means a compose and conf plan and a sol review.
- Ask it when U13's other rows are done. Do not change compose in the U13 window.

## Next, in order
1. F12: RC-619 smoke (a), (b) and (c), in a throwaway fork dataset.
2. F13: C47 at `vision_sidecar/test_canonical_answer.py:395`. Run the bind-mount preflight first: no RUNNING
   ingestion. The main checkout is mounted.
3. F14 (L68 `pipeline_replay.mjs`) and F15 (R32 web red set), both on the deploy tree.
4. F16: the memory update (L30).
5. F17 and F18: browser checks (memory `reference_lab_dataset_kind_upstream`; one browser job at a time).
6. F19: the native PDF smoke (upstream kind, one PDF).
7. F20: the merge-changed endpoints.
8. F21: RC-580. Use the F9 recipe, but without `embedding_model` in the template config.
9. F22: RC-579.
10. F11b: plan the run under `CONFORMANCE.md` §Execution gate first (preflight, runner image, fresh prefix).
11. F24: log re-scan.
12. Then the operator decision on 6b, then U15 per handover 10d.

## Carried (binding)
- **Until U15 or a rollback:** every `ragflow-go-app` compose call uses the wp17 compose file plus
  `inputs/u13/compose.u13-conf.yml`. No `q1e_lab_window`, no image-cloud overlay.
- **Rollback:** DROP and CREATE the database, load `backups/ragflow_go-pre-u13-20261210T121432Z.sql`, re-run A1, then
  the old binary (`backups/ragflow_server.pre-u13-20261210T121439Z`) on the main compose file.
- **Next free register number: RC-628.**
- **Lab leftovers, on purpose:**
  - RC-582 orphans: 12-08's set, plus F9's 4 commits, 4 items and 1 `knowledge_compile_docs` row.
  - The soft-deleted F9 group `eb5079aa…` (status 0).
- **Smoke helpers:**
  - API calls pass the tcm-copy token on stdin into `docker exec ragflow-go-app-api-1 … curl 127.0.0.1:9380`;
    see `f8/` and `f10/`.
  - qdrant-go only by IP `172.20.0.2`, never `localhost:6333`.
  - Lab MySQL: `docker exec ragflow-go-stack-mysql-go-1`, user `golab`.
- **Unrelated findings to schedule:**
  - the comment at `chunk.go:2711-2712`;
  - the cite at `canonical_index.py:928`;
  - pre-existing: the merged canvas-template seeder runs only in the baseline.
- **`AGENTS.md` in the main checkout:** modified and not ours. Leave it unstaged.
- **Before trusting new commits:** `git var GIT_AUTHOR_IDENT` is Josh66, and `core.worktree` is unset.
- **Reviewers:** Codex sol. Neon is out until about 2026-12-12 23:00Z.
- **Process notes:**
  - Checklist and register edits made with Python replace scripts asserted a unique match.
  - Two `sed -i` edits were made: F8 permission in the script, and the res path in the script and checklist. Each
    was verified with grep.
  - A `ScheduleWakeup` fallback from this session may fire, asking to fold in the sweep. That is already done;
    ignore it.
