# U15 record: merge-back of `wp17/merge-v110` into `spike/go-qdrant-rc1` (2026-12-10)

PLAN U15 row and the U15 bullet of the §6 amendment, plus the gate row 6b carry (`inputs/u13/rc625_rc579/plan.md` §2.5).
Evidence is in `res/`.

| Step | Result |
|---|---|
| Freeze check | Merge base `5df5bd9ce`. Main gained 231 commits during the freeze. Its only non-doc change is `vision_sidecar/test_canonical_answer.py` (U13 F13, `3a65e8aa2`). The two branches change no common file, so the PLAN row's stop condition (a conflict) does not apply. |
| Trial merge | `git merge-tree --write-tree`: clean, tree `2d28ac02`. It touches nothing live-mounted (`vision_sidecar/`, `internal/rag/res/`). |
| `AGENTS.md` | The main checkout held an uncommitted edit by the operator, and the merge changes `AGENTS.md`. On the operator's OK: backed up, restored to HEAD, merged, then re-applied with one line of fuzz and left unstaged. |
| Merge | `fef4c4e5d` (`--no-ff`; no fast-forward was possible). `HEAD^{tree}` equals the trial tree. Author Josh66; `.serena/project.yml` md5 unchanged. |
| Build | No rebuild. The merged tree differs from wp17 `ffdf1d59b` outside `docs/` only in the F13 test file. So binary `607ad247…` (installed in U13) and web `dist-ffdf1d59b` are the builds of the merged code. The installed binary's sha256 was re-read before the recreate. |
| `conf/` | `diff -r` of main against wp17: identical. The compile templates are identical too. |
| 6b carry | `7e750daf8`: the ingestor gets `RAGFLOW_ADMIN_HOST: ragflow-api`, the api gets a read-only bind of `internal/ingestion/knowledge_compile/templates`, and the admin header names the ingestor's route. The render diff (main file alone against wp17 plus the U13 override, `--no-env-resolution`) is exactly the four `ragflow_go-wp17` → `ragflow_go` sources: `res/render_and_conf_diff.txt`. Review: sol r1 APPROVE, no findings, L-section claim verified (`review_u15_carry_sol_r1.md`). |
| Preflight | `a1.sql`: 0 active `ingestion_task`; open `task` rows are only 3 idle `visual_graph_due` markers. |
| Recreate | 17:03:38Z: `docker compose -f docker/compose.go-app.yml up -d --force-recreate api ingestor admin` from `/home/jo/rf/ragflow_go`, with no override. Ready 17:03:53Z (api ping 9380, admin ping 9381), 0 restarts. |
| Mounts | `res/mounts_after_recreate.txt`: no `ragflow_go-wp17` source. `conf/` comes from the main checkout, and the api has the template bind. The ingestor env has `RAGFLOW_ADMIN_HOST=ragflow-api`. |
| F7 (U15) | **PASS.** The `ingestor` row is `alive` on two reads 21 s apart; elapsed fell from 9641 to 6685, so the heartbeat advanced (`res/verify_u15.txt`, `services_{1,2}.json`). |
| F22 (U15) | **PASS.** `builtins` 7, `wiki-presets` 6 (`builtins.json`, `wiki_presets.json`). |
| Retrieval smoke | music, Psychology and TCM each return HTTP 200, code 0, 30 chunks (`res/smoke_logscan_u15.txt`). |
| Log scan | 0 `byte drift\|traceback\|panic` in api, ingestor and admin. Warns: "Admin server is available" (api, ingestor) and the pre-existing ingestor "embedding tokenizers unavailable". |
| Worktree | `/home/jo/rf/ragflow_go-wp17` removed (`--force`: only the untracked `.codegraph/` and `.serena/` and an empty ignored `deps/cl100k_base.tiktoken` remained). Branch `wp17/merge-v110` kept. `build-wp17` and the U13 backups live under `/home/jo/rf/ragflow-go-lab/` and are untouched. |

**U15 DONE.** The code freeze is over.

## Rollback after U15

The U13 rollback text no longer holds as written. Main's compose file and `conf/` are now the merged ones, so the
pre-merge binary cannot simply start on them. A full rollback runs these steps on the main checkout:

1. `git revert 7e750daf8`, then `git revert -m 1 fef4c4e5d`. Reverting the merge alone keeps the 6b entries, which
   sit on top of it.
2. Gate: `git diff a0a037e27e HEAD -- conf docker/compose.go-app.yml` is empty. That restores the pre-merge `conf/` and
   the compose file with `--init-superuser`.
3. DROP and CREATE the DB, load `ragflow-go-lab/backups/ragflow_go-pre-u13-20261210T121432Z.sql`, and re-run A1.
4. Install `ragflow-go-lab/backups/ragflow_server.pre-u13-20261210T121439Z` (`.new` and rename).
5. Re-point `/home/jo/rf/ragflow-go-lab/web/current` to `dist-6e07737a9`, then run
   `docker compose -f docker/compose.go-web.yml up -d --force-recreate web`.
6. Run `docker compose -f docker/compose.go-app.yml up -d --force-recreate api ingestor admin`.

The template directory also exists at `a0a037e27e`, so a leftover template bind would not block start-up.

Compose-file readers: the harness windows (`vision_sidecar/harness/q1e_lab_window.py`, and the
`compose.go-app.q1e.yml` and `compose.go-app.image-cloud.yml` overlays) use this file as their base. Overlays merge by
key, so the new env key and bind carry into them unchanged. No test parses the file or asserts on its mounts or env
(grep `compose.go-app` over `*_test.go` and `test_*.py`: none).

`inputs/u13/compose.u13-conf.yml` names the removed worktree and is a U13 record only; never use it again.
