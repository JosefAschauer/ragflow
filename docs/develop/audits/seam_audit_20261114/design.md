# Seam audit: lab divergence in upstream-owned files (design, 2026-11-14)

Operator, 2026-11-14: keep the seam to upstream tight so upstream's new features merge easily; quality supersedes
speed. This audit measures how far the lab has spread into files upstream owns, classifies every divergent hunk, and
produces the work list for untangling. Design only: no code changes in this unit.

## Baseline and measured facts

- Branch `spike/go-qdrant-rc1` at the session start; upstream `origin/main` f9a53a377 (2026-11-13). Merge base
  db1cd5929 (2026-11-06, the v1.0.0 merge, D16). Upstream is 119 commits ahead of the merge base.
- Trial merge (`git merge-tree --write-tree --name-only HEAD origin/main`, read-only): **12 conflicting files**.
  - `internal/admin/service.go`, `internal/admin/user_delete.go`, `internal/dao/database.go`,
    `internal/engine/global.go`, `internal/handler/chat_session.go`, `internal/handler/dataset.go`
  - `internal/ingestion/service/ingestion_service.go`, `internal/server/config/doc_engine_config.go`,
    `internal/server/config/environments.go`, `internal/service/chat_channel_test.go`,
    `internal/service/dataset/crud.go`, `web/src/interfaces/database/dataset.ts`
- Upstream-owned files the lab modified (merge base → HEAD, `--diff-filter=M`):
  - 92 Go files (tests excluded), 7,622 changed lines; the largest is `document_dataset_update.go` (+427/−106);
  - 39 `web/src` files, 1,149 lines;
  - small build/deploy edits: `build.sh` (+5, migrate before start), `docker/entrypoint.sh`,
    `docker/launch_backend_service.sh`, `go.mod` (+1 direct dependency), `.gitignore`, `AGENTS.md`.
- Upstream files the lab deleted (5): `internal/dao/mysql_session.go` (+ test),
  `internal/service/document/sync_document_lock.go` (+ test), `internal/admin/default_admin_password_test.go`. A
  deleted file conflicts whenever upstream edits it. No renames.
- Imports of `internal/engine/qdrant` from upstream-owned files: two (CodeGraph edges confirmed by import):
  `engine/global.go:74-80` (construction, also wires `forkindex.TextWriteFence`), `service/dataset/crud.go:701-706`
  (visual-graph wiper assertion).

## Classification (per hunk; git hunks are the source of truth)

| Class | Meaning | Outcome |
|---|---|---|
| A | Fork feature logic inside an upstream file | Untangle: move to a fork-owned file behind a minimal hook |
| B | Fix of an upstream bug (behaviour wrong upstream too) | Stays; candidate upstream PR; register entry if not yet recorded |
| C | Operator-ruled port into an upstream mechanism (L5-L7, D1, `chunkIndexWriter.Write`, `mergeDocMetadata`, Go-owned schema in `migration.go`) | Stays; cite the invariant |
| D | Minimal hook / call site into fork code (one dispatch line, one registration) | Stays; must be minimal (else split: hook = D, body = A) |
| E | Deletion or Go-only cleanup (AGENTS.md Go-only target) | Stays or upstream PR |

Every hunk not covered by a rebase-prompt invariant (`docs/develop/go_lab_rebase_prompt.md`, L1-L30+) or a ledger
ruling is itself a finding: either it gets an invariant or it is class A.

## Order of enumeration

1. The 12 trial-merge conflict files (they cost on every merge).
2. The 5 deleted upstream files.
3. The rest of the 92 Go files by changed-line count; the 39 web files; the build/deploy files.

## Per-hunk record (enumeration deliverable)

`file | hunk range (HEAD lines) | class | what it does (one line) | owning invariant or ruling, or NONE | conflicts in
trial merge (y/n) | untangle sketch for A (target fork file, hook shape)`. Callers for any symbol a class-A move would
touch come from CodeGraph (`codegraph callers/impact`); Serena `find_referencing_symbols` for method values and
callbacks.

## Outputs and gates

- `enumeration.md` here: the per-hunk table, totals per class, the list of NONE-invariant hunks.
- One sol review of the enumeration (TIER regular, brief scoped to this design and the table; reviewer runs
  `codegraph` in the repo). No code in the same unit.
- Then a separate untangle design per cluster of class-A hunks, reviewed before implementation (first-shot rule:
  audit → review → implement).
- Placement in the readiness plan: preparation for WP17 (upstream merges), done before the next upstream merge.

## Failure states

- A hunk that cannot be classified with evidence: recorded as UNRESOLVED with the question, not guessed.
- Enumeration partial (session end): the table is committed with a `covered up to` line; the next session continues
  from the order above.
