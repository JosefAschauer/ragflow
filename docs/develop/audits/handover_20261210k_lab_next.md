# Handover 2026-12-10k (lab session): U15 DONE (v1.1.0 merged and deployed); RC-579 agent-half seed unit next

Supersedes 10j. This file stands alone.

- **PLAN dir:** `docs/develop/audits/wp17_merge_plan_v110_20261207`.
  - U15 record: `inputs/u15/record.md`, with evidence in `inputs/u15/res/`.
  - The PLAN U15 row is marked DONE.
  - The ledger has a 2026-12-10 checkpoint for U13 and U15.
- **Main checkout:** `spike/go-qdrant-rc1`, tip = this file's commit.
  - It contains merge `fef4c4e5d` (wp17/merge-v110) and 6b carry `7e750daf8`.
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`.
- **`AGENTS.md` is modified and belongs to the operator; leave it unstaged.**
  - It is the operator's 4-line "Review instructions" section. It was backed up before the merge and re-applied after
    it, with the operator's OK.
- **The code freeze is over.**
  - The wp17 worktree is removed. Branch `wp17/merge-v110` (`ffdf1d59b`) is kept.
  - Branches parked by decision (`rc19/detector`, `lab/rc192-c-dompurify`) rebase onto the merged branch if revived.
- **Lab app:**
  - api, ingestor and admin run binary `607ad247…` on `docker/compose.go-app.yml` alone, with no override.
  - Started 17:03:47Z, 0 restarts.
  - All mounts come from the main checkout. The ingestor has `RAGFLOW_ADMIN_HOST=ragflow-api`, and the api binds the
    compile templates read-only.
  - Web `:13000` serves `dist-ffdf1d59b`.
  - The api ping is `/api/v1/system/ping`.

## Done this session (commits `fef4c4e5d` … this file's)

- Merge-back with a clean trial merge first. Main's only non-doc change during the freeze was U13's F13 test.
- No rebuild was needed: the merged tree differs from wp17 outside `docs/` only in that test file.
- `conf/` and the templates are `diff -r` identical to wp17.
- Gate row 6b carry: the render diff is exactly the four wp17 to main source swaps. Sol r1 APPROVE, no findings, and
  the "no L-section reach" claim was verified.
- After the recreate:
  - F7 PASS: the ingestor row is alive on two reads 21 s apart, and its heartbeat advanced.
  - F22 PASS: builtins 7, wiki-presets 6.
  - Retrieval on music, Psychology and TCM: 30 chunks each.
  - Log scan: 0 hits.

## Next, in order

1. **The RC-579 agent-half seed unit, as a plan first.**
   - `canvas_template` has 0 rows, and no code path seeds a versioned DB.
   - First check whether a later upstream tag already re-seeds on versioned DBs. Note the "merge only on GA tags" rule.
   - The register entry names the design constraints.
   - The plan goes to codex-code-reviewer.
2. **Then U7-U9 per decision B** (PLAN U14 row and §8). Each amends its own L-sections in its commit and re-runs the
   verifier. Decision B also puts the first measurement against `vision_rag_goal.md` before U7-U9.

## Carried (binding)

- **Rollback** (record §"Rollback after U15" has the full recipe):
  - `git revert 7e750daf8`, then `git revert -m 1 fef4c4e5d`. Gate: `git diff a0a037e27e HEAD -- conf
    docker/compose.go-app.yml` is empty.
  - DROP and CREATE the DB, load `ragflow-go-lab/backups/ragflow_go-pre-u13-20261210T121432Z.sql`, and re-run A1.
  - Install `backups/ragflow_server.pre-u13-20261210T121439Z`.
  - Re-point web `current` to `dist-6e07737a9`, then run
    `docker compose -f docker/compose.go-web.yml up -d --force-recreate web`.
  - Recreate api, ingestor and admin on `docker/compose.go-app.yml`.
  - `inputs/u13/compose.u13-conf.yml` names the removed worktree. Never use it again.
- **Next free register number: RC-636.** Prod relay session 36 is registered (`2f4472b5c`): RC-633 is widened to the
  RR-9 family (D), and RC-635 is new (D). The reply was delivered, not yet read.
- **Lab leftovers, on purpose:** the RC-582 orphans and the soft-deleted F9 and F21 groups.
- **Smoke helpers:**
  - `inputs/u13/rc625_rc579/verify.sh` (F7 and F22). It writes into its own `res/`, so run a scratch copy to keep the
    U13 evidence.
  - Retrieval and log scan: the loop recorded in `inputs/u15/res/smoke_logscan_u15.txt`, with the tcm-copy token from
    `/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token` on stdin.
  - Test datasets (tenant `18ae692a…`): music `fb3d6b9e…`, Psychology `119fa2d4…`, TCM `415b04a6…`.
  - qdrant-go: by IP `172.20.0.2` only.
  - Lab MySQL: `docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql
    -ugolab ragflow_go'`.
  - `docker compose config`: always with `--no-env-resolution`.
- **Unrelated findings to schedule:**
  - the comment at `chunk.go:2711-2712`;
  - the cite at `canonical_index.py:928`;
  - the rebase prompt's L68 and the F14 row still name the rc192 replay command (use the rc226 copy);
  - PLAN §6 and L69 have no web-bundle step;
  - `tools/gomigration preflight` has drifted from `docker/compose.go-lab.yml`;
  - the image should COPY both template directories for go-live (RC-579).
- **Before trusting new commits:** `git var GIT_AUTHOR_IDENT` is Josh66, and `core.worktree` is unset.
