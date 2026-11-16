# Lab handover, 2026-11-16: next session

Written by the lab session that finished the user-delete keep unit. That session stays open as the **coordinator**. It
watches the P5 U2 GPU gate, receives the ragflow_p1 session's messages and is the only writer of the bug register. The
new session does the next work units below. When a unit produces a register entry, send it to the coordinator; do not
edit `production_bug_register.md` yourself.

## Hard facts (verified 2026-11-15/16)

- Branch `spike/go-qdrant-rc1` at `87412ac69`, clean apart from untracked caches.
- **Lab runs binary `7d404394`** (built from `7c2c4c326`), deployed 2026-11-15 20:26Z into api, ingestor and admin.
  - It is a single-file bind mount `/home/jo/rf/ragflow-go-lab/build/bin/ragflow_server`; containers must be recreated
    to pick up a new file.
  - Backup of the previous binary: `backups/ragflow_server.pre-userdel-20261115T202650`.
- **Deploy recipe** (ledger entries of 11-14, 11-15):
  1. offline `build.sh --go` in `ragflow-go-lab-builder:local`, root `build-budget`;
  2. `--help` of every mode exits 1 with usage;
  3. back up the old binary, then copy and `mv` the new one;
  4. `docker compose -f docker/compose.go-app.yml -p ragflow-go-app up -d --force-recreate --no-deps --pull never api
     ingestor admin`;
  5. check the sha inside each container;
  6. smoke `revendor_r34_step3a/datastep/smoke.sh <since-UTC>`. The since-time argument is required; without it the
     script prints "ready 0".
- **Tests:** `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision
  bash docker/go-lab-test.sh <pkgs>`.
  - A worktree needs the mountpoints `.cache/`, `internal/binding/cpp/cmake-build-release/` and
    `deps/cl100k_base.tiktoken` created first, and removed afterwards.
  - Create worktrees as `/home/jo/rf/ragflow_go-<topic>`, never with `isolation: worktree`. Run `codegraph init` on a
    new worktree before briefing anyone.
- **Host memory is tight.** On 11-15 swap was full and about 10 GiB was available; production's `ragflow_test` and
  `jina-hf-runtime` hold most of it.
  - Run `free -g` before any build or test.
  - The last build was capped at `--cpus 4 --memory 7g`, `GOFLAGS=-p=4`.
- **Live API checks with throwaway users** (examples: `audits/rc146_147_linked_files_20261114/userdel_live_e2e.sh`,
  `admin_deluser.sh`):
  - The admin API is `172.31.250.11:9381/api/v1/admin`; the tenant API is `:9380/api/v1`.
  - Admin login sends `base64(ADMIN_DEFAULT_PASSWORD)` from `/home/jo/rf/config_go/secrets/admin-bootstrap.env`.
  - A user must be deactivated (`PUT /users/<email>/activate {"activate_status":"off"}`) before delete.
  - Lab MinIO stores every object in bucket `ragflow-go` under `<parent_id>/<location>`.
  - The SQL helper is `SQL` from `p5_u2_admission_runs/scripts/lib.sh`. Never print tokens.
- **Shared GPU encoder:** `jina-hf-runtime` serves one request at a time and is shared with production. If production
  floods it, the lab TCM vision query times out at 120 s. That is not a lab defect; see register RC-154/155.
- **Production** (`/home/jo/rf/ragflow_p1`, `ragflow_test`, `rf-*`, `qdrant`): read-only, never change it.
  `localhost:6333` is production Qdrant.

## Running in the background (owned by the coordinator)

- **P5 U2 queue, attempt 2** (documents c804462f, a6b6a296):
  - Gate pid 2433276 waits for the GPU to stay at or below 16,500 MiB for 10 min. On 11-16 the GPU was at 16,848 MiB.
  - The gate gives up after 48 h, at about **2026-11-16 18:35Z**. If it expires, the coordinator reports it and the
    operator decides on a re-arm.
  - **While the queue runs, no builds or test runs in any session.** It measures memory, and a parallel build distorts
    the numbers and risks out-of-memory kills. Design, review and doc work are fine.
- **Production:** the RC-146/147 window is done; the fix has been live since 2026-11-16 07:52Z (`c05eedf06`).
  - Still to come from the ragflow_p1 session: its live check of §9 on throwaway datasets. The coordinator records it.

## Work order for the next session

Each unit follows the usual route:
1. impact analysis (CodeGraph, Serena) and an enumeration, reviewed as its own deliverable;
2. a design, sol review, at most 2 rounds;
3. implementation in its own worktree, with one pin per input-shape cell and a mutation check;
4. code review (sol);
5. merge;
6. deploy, only with the operator's OK.

**New rule (operator, 2026-11-16):** the planning of critical security fixes goes to **Claude-Mythos-5-2**. How to
invoke it is not yet confirmed; it is not an Agent model option here. Ask the operator before units 1 and 2, and do not
substitute another model. Memory: `feedback_security_planning_mythos.md`.

1. **RC-153 item 2 (security, lab).** File commits authorise only Read on the commit folder. Any team member with Read
   can rewrite `location` and `size` of every File in the tree (`handler/file_commit.go:137-147`,
   `service/file/file_commit.go:351-406`).
   - Add the RC-149 residual: no source-type check, so `knowledgebase` Files can be modified or renamed.
   - Planning goes to Claude-Mythos-5-2.
   - Upstream origin: PRs #21795 and #21796, so this is an upstream PR candidate.
2. **RC-149 (security, production fork).** The fork's Python file-commit API acts on any caller-supplied `file_id`,
   with no check of folder, tenant or source type.
   - The ragflow_p1 session owns the fork unit.
   - The lab's job: design the shared rule with unit 1, so lab and fork end up with the same checks.
   - Planning goes to Claude-Mythos-5-2.
3. **RC-153 items 1 and 3 (lab):** a subfolder's commit content goes to the wrong bucket (`file_commit.go:212` vs
   `file_content.go:50-57`), and `MoveFiles` copy-then-delete removes an object sibling Files still use
   (`file_folder.go:805`). One design unit each.
4. **Lab counterpart of RC-154/155:**
   - Does lab enrichment restart a whole document after a transient encoder failure with no back-off?
   - Does any lab process keep CUDA memory while idle?
   - Enumeration first. Production's report is in the register.
5. **Small lab fixes:**
   - The repair mode's JSON report shares stdout with the log lines; give the report its own stream.
   - Lab U1 linking is not atomic.
6. **Seam work:**
   - the fork-predicate implementation (`audits/seam_audit_20261114/fork_predicate_design.md` v1.2) with the
     per-cluster untangle designs;
   - the 8 merge defects (WP17);
   - then the upstream PRs: the Qdrant connector, and RC-147 with L0-L2 and pins K1-K12, K20, K24-K26.

Merged worktrees that can be removed with the operator's OK: `ragflow_go-userdel`, `ragflow_go-u6`,
`ragflow_go-rc146`, `ragflow_go-forktest`.

## Decisions waiting for the operator

None of these blocks units 1-5.

1. **Web "create dataset" form (decision list #17, `seam_audit_20261114/all_dataset_decisions.md`; #18 follows).** The
   lab's create dialog always makes a fork-style dataset. The standard upstream dataset types can no longer be created
   from the web. Recommendation: offer both, with a choice of type at creation.
2. **Stored number for "decision" models (`ModelTypeDecision`, L38).** The lab gave the fork's two vision model types
   the numbers upstream uses for "decision" models, and moved upstream's decision type to a new number. A database
   written by upstream would read its decision models as vision models. The lab database is fresh, so nothing is
   affected today. Recommendation: accept it as a lab deviation, and record that adopting an upstream-written
   database needs a one-time renumbering.
3. **Lighter review route (memory `feedback_review_policy.md`, 2026-11-14 OPEN).** Agreed on 11-14 for low-risk
   changes, then possibly withdrawn by "good work supersedes hurry"; never confirmed. The full route applies until
   answered.
4. **OCR setting on a file-manager link (`rc146_147_linked_files_20261114/design.md` §9-§10).** A dataset-to-dataset
   link now carries the source document's OCR setting. A link from the file manager has no single source document, and
   one file can feed several documents with different OCR settings. Recommendation: the new document takes the target
   dataset's setting (today's behaviour). Production must apply the same rule.
5. **How to reach Claude-Mythos-5-2** (above).

## Where things are

- Ledger: `docs/develop/go_migration_execution.md`; the latest entries are in the 11-14 section near the top.
- Register: `docs/develop/production_bug_register.md`, RC-146 to RC-155.
- User-delete keep unit: design, reviews, mutations and live evidence in `audits/rc146_147_linked_files_20261114/`.
- Rules: global and project `CLAUDE.md`, `AGENTS.md`, and the memory index
  (`~/.claude/projects/-home-jo-rf-ragflow-p1/memory/MEMORY.md`).
