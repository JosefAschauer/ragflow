# D16 brief: merge upstream v1.0.0 into the lab (2026-11-07)

Operator, 2026-11-07: "Upstream just released version 1.0.0, so we should merge as soon as possible."
This brief starts the D16 session. The method is D15's (`d15_rc3_plan.md` §2-§3 and §6-§9, `d15_rc3_merge_log.md`,
`handover_r56_d15_after_merge.md`): plan first, plan review, per-hunk log, silent-blend hunt, verification, then the
deploy. Memory: "Rebase plan first", "Rebase verifier subagent", "rc2 build.sh wipes native cache", "Post-rebase deps".
Review tiers follow the 11-05 rule: sol for the plan; astra only for one narrow diff pass on wire, guard or
state-machine hunks.

## Hard facts (verified 2026-11-07, about 20:45 UTC)

- Lab tip `spike/go-qdrant-rc1` `4a3e80608`. Merge base with v1.0.0 = rc3 `03c124615` (D15). v1.0.0 = `db1cd5929`
  (2026-11-06, tag fetched from `origin` = infiniflow/ragflow; there is no `upstream` remote).
- rc3..v1.0.0: 222 commits, 1,376 files, +60,123/-19,913 lines. The biggest areas are `web/src` (183 files),
  `internal/service` (174), `internal/entity` (114), `internal/handler` (89), `internal/agent` (49),
  `internal/ingestion` (47), `internal/parser` (45) and `internal/dao` (43).
- `git merge-tree --write-tree HEAD v1.0.0`: **33 files conflict**: 31 Go (18 `internal/service`, 9 `internal/handler`,
  2 `internal/dao`, 1 `internal/common`, 1 `internal/admin`) and 2 web (`web/src/pages/dataset/dataset/
  {dataset-action-cell,parsing-status-cell}.tsx`). The list is in the D16 worktree's merge state.
  99 files changed on both sides, so 66 merge silently and get the D15 §6 silent-blend hunt. Upstream deletes and
  renames no lab-edited file. v1.0.0 changes nothing under `vision_sidecar/`.
- Invariant-bearing conflicts (first in order): `internal/dao/migration.go` and `database.go` (shared schema, AGENTS.md
  "Shared database schema"), `internal/service/document/{document_ingest,document_dataset_update,
  document_apply_parser_config,document_crud,document_upload}.go` and `internal/handler/document.go` (fork guards,
  L18/L32/L36, RC-119/RC-120 fixes), `internal/service/chat*.go` and `internal/handler/chat_session.go` (fork chat
  seam L37), `internal/service/chunk/chunk.go`.
- Dependencies: `office_oxide` 0.1.12 -> **0.1.16** (a native static library; it needs a new download and a separate
  `GO_LAB_BUILD` root), `gorm.io/driver/postgres` v1.5.7 added, the infinity-go-sdk replace moves to
  `20261105024148`, `mscfb` becomes direct. `build.sh` changed (+14/-21): read it before the first build.
- Schema: v1.0.0 commits touch `internal/dao/migration.go` and `internal/entity` (pipeline version on operation logs
  #21916, name and alias length limits #22020, migration regressions #22083, among others). The lab needs one
  `--migrate` with the app stopped (memory "rc3 start does not migrate"). Run a dry run against a lab MySQL copy first.
- Worktree `/home/jo/rf/ragflow_go-v100`, branch `lab/d16-v100` at `4a3e80608`, CodeGraph-indexed. No merge started,
  nothing deployed.
- **Lab constraint:** P5 run 2 is parsing TCM (51 documents, about 30+ h from 15:38 UTC on 11-07; see
  `handover_r72_readiness.md`). The merge, build and tests can run in the worktree meanwhile. The deploy (a binary
  install and an api/ingestor/admin recreate, and the migrate with the app stopped) waits for the parse to drain or
  for the operator's stop rule (a second thread-start failure). `vision_sidecar` in the main checkout is live-mounted;
  the merge does not touch it.

## First steps

1. In the worktree: `git merge --no-ff --no-commit v1.0.0`, then the conflict inventory (per file and per hunk,
   lab side against upstream side, with the invariant each lab hunk carries) as its own deliverable.
2. Plan `d16_v100_plan.md` in the D15 shape: hard facts, decision rules, per-file proposals, schema effects,
   silent-blend list, impact checked (CodeGraph on the worktree index, re-synced after the merge), verification,
   deploy. Sol review, two rounds at most.
3. Resolve in plan order, logging each hunk in `d16_v100_merge_log.md`; compile; then the silent-blend hunt; then web.
4. Verification as D15 §8: `bash build.sh --test` on the touched packages, then all unit tests, the MySQL integration
   pins, the sidecar suites, the wiring suite, help for every mode with LLD 20 checked, and the
   `rebase-invariant-verifier` subagent.
5. The deploy after P5's parse, with backups first, the migrate, smoke and the log scan.

## Working rules (operator reminder, 2026-11-07)

- **Reviews:** every plan and every Claude-authored diff goes through the `codex-code-reviewer` agent. Use
  `TIER: regular` (gpt-6.1-sol) for the plan, the docs and most hunks. Use `TIER: complex` (gpt-6-astra) only for one
  narrow diff pass on guard, wire-contract, migration or state-machine hunks, never for prose. Two rounds at most.
  Reviewers write their findings to a named scratchpad file. Open each brief with a hard-facts block and require an
  "Impact checked" section. Verify every finding against the code before acting on it.
- **CodeGraph first:** use the `codegraph` CLI (`explore/node/callers/callees/impact`) on the worktree index for
  every symbol you change, as the first step of the plan, of each hunk and of each review. Re-sync the index after the
  merge commit.
- **Serena:** use `find_referencing_symbols` for callbacks and method values that CodeGraph misses.
- **MemPalace:** `mempalace search …` for the D14/D15 decisions and invariants before re-deriving them. Verify
  anything correctness-sensitive against Git or the source.
- After the merge, run the `rebase-invariant-verifier` subagent.
