# Handover 2026-12-10l (lab session): RC-579 agent-template seed DONE and deployed; U7-U9 per decision B next

Supersedes 10k. This file stands alone.

- **Main checkout:** `spike/go-qdrant-rc1`, tip = this file's commit.
  - It contains the plan `47d14b090`, the fix `c69630d21` (fast-forward) and the docs commit.
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`.
- **`AGENTS.md` is modified and belongs to the operator; leave it unstaged.** It is the operator's 4-line "Review
  instructions" section.
- **Lab app:**
  - api, ingestor and admin run binary `68370bfe…` (LLD 20.1.8) on `docker/compose.go-app.yml` alone. Recreated
    17:37Z, 0 restarts.
  - The api now also binds `internal/agent/templates` read-only.
  - Web `:13000` serves `dist-ffdf1d59b`. The api ping is `/api/v1/system/ping`.
- **Worktree** `/home/jo/rf/ragflow_go-rc579` is removed. Branch `lab/rc579-agent-seed` (`c69630d21`) is kept.

## Done this session

- RC-579 unit, end to end: record `audits/rc579_agent_seed_20261210/` (plan r1, `review_r1.md`,
  `review_diff_r1.md`, `res/`). Ledger checkpoint 2026-12-10 "RC-579 agent-template seed unit".
  - `canvas_template` 15 rows, gallery 15, F7/F22 PASS, retrieval 30/30/30, log scan 0.
- Register:
  - RC-579's agent half is FIXED; only the go-live image COPY stays open.
  - RC-636 is new (C → DONE in the lab; upstream Go: `compiler.json` empty-id row), fixed and deployed.
    The plan's "proposed D" was wrong: the seeder reaches the lab.
  - Summary paragraph line added.
- Rebase prompt: L18 amendment (RC-579), with its removal condition.
- Memory: `reference_go_lab_test_from_worktree.md` now says post-v1.1.0 trees build and test only through
  `audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh` (`build-wp17`). `build-u2adm` cannot build them.

## Next, in order

1. **U7-U9 per decision B** (PLAN `audits/wp17_merge_plan_v110_20261207` U14 row and §8).
   - Decision B puts the first measurement against `vision_rag_goal.md` before U7-U9.
   - Each unit amends its own L-sections in its commit and re-runs the verifier.
2. **Optional:** an upstream PR for RC-636 (the dsl filter). It is outward-facing, so it needs the operator's OK.

## Carried (binding)

- **Rollback of this unit:**
  - Install `ragflow-go-lab/backups/ragflow_server.pre-rc579-20261210T173623Z` (= `607ad247`) via `.new` + `mv -f`.
  - Revert `c69630d21`, then `docker compose -f docker/compose.go-app.yml up -d --force-recreate api ingestor admin`.
  - DB dump: `backups/ragflow_go-pre-rc579-20261210T173623Z.sql`.
  - The older U15 rollback recipe is in `inputs/u15/record.md`.
- **Standing rule:** a lab deploy that changes `internal/agent/templates` runs `--migrate`. Nothing forces it.
- **Builds and tests:** use `WT=<tree> bash …/inputs/u3/wp17run.sh build|test|mysql …`. The binary lands in
  `build-wp17/bin`; copy it to `build-wp17/bin-<topic>`.
- **UNVERIFIED:** `TestSingleProcessStartupAndShutdown` skips without `RAGFLOW_SINGLE_PROCESS_TEST_CONFIG`.
- **Next free register number: RC-637.** The s36 relay reply was delivered, not yet read.
- **Lab leftovers, on purpose:** the RC-582 orphans and the soft-deleted F9 and F21 groups.
- **Smoke helpers:**
  - F7/F22: run a scratch copy of `inputs/u13/rc625_rc579/verify.sh`.
  - Retrieval and log-scan loop: `audits/rc579_agent_seed_20261210/res/smoke_logscan.txt`. The tcm-copy token is
    at `/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token`.
  - Datasets: music `fb3d6b9e…`, Psychology `119fa2d4…`, TCM `415b04a6…`.
  - qdrant-go: by IP `172.20.0.2` only.
  - Lab MySQL: `docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password)
    mysql -ugolab ragflow_go'`.
  - `docker compose config`: always with `--no-env-resolution`.
- **Unrelated findings to schedule:**
  - the comment at `chunk.go:2711-2712`;
  - the cite at `canonical_index.py:928`;
  - the rebase prompt's L68 and the F14 row name the rc192 replay command (use the rc226 copy);
  - PLAN §6 and L69 have no web-bundle step;
  - `tools/gomigration preflight` has drifted from `docker/compose.go-lab.yml`;
  - the image should COPY both template directories for go-live (RC-579).
- **Before trusting new commits:** `git var GIT_AUTHOR_IDENT` is Josh66, and `core.worktree` is unset.
