# Handover R54a: merge upstream v1.0.0-rc3 (D15) (written 2026-11-03)

Read first: the repository `CLAUDE.md`/`AGENTS.md` and MEMORY index (especially "Rebase history", "Rebase
verifier subagent", "Fresh upstream rebase", "Revert discipline", "Post-rebase deps", "rc2 build.sh wipes native
cache"). Then this file. Then `d14_rc2_merge_log.md` and `d14_rc2_invariant_verification.md` in this directory
(the rc2 merge is the template), and `docs/develop/go_lab_rebase_prompt.md` (invariants L1-L37).

## State at handover (main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, local, unpushed)

- Tip `b7bbcfab9`. Upstream rc2 (`ac29b4b29`) was merged as D14 (`58fc184ee`, 2026-10-23) and is our merge base.
- **Upstream `v1.0.0-rc3` = `03c124615`** (2026-10-30, fetched 2026-11-03 from `origin`): 467 commits after rc2,
  2,108 files changed. rc3 touches **0** files under `vision_sidecar/`. 115 files changed by both rc3 and us since
  rc2, mostly `internal/service` (44), `web/src` (22), `internal/handler` (8), `internal/server` (6),
  `internal/dao` (6), `internal/agent` (5), `internal/storage` (4), `internal/ingestion` (4).
- The operator asked for this merge "asap" (2026-11-03).
- Running in parallel in another session: P2b (RC-49 EPUB images, `handover_r54_p2b_crowding.md`), on branch
  `lab/p2-epub-images` in `/home/jo/rf/ragflow_go-p2epub`. It touches only `vision_sidecar/` vendored files plus
  docs. Coordinate deploys: only one session restarts lab services at a time. P1 was deployed 2026-11-02 (binary
  `6c68d1a81e08…`, previous kept as `build/bin/ragflow_server.9f894.bak`).

## Steps

1. Merge-over-replay of `v1.0.0-rc3` into a fresh worktree `/home/jo/rf/ragflow_go-rc3` (never `isolation:
   worktree`); `codegraph init` it before briefing any agent. Mergiraf + rerere + zdiff3 are configured; hot files
   are pinned `merge=text`.
2. Resolve hunk by hunk with a per-hunk log `d15_rc3_merge_log.md`: fork/lab code is authoritative, upstream merges
   in; never blunt-checkout a side of a mixed file. Look for silent auto-merge regressions the way D14 found three
   (upstream branches added before fork guards, outer locks, test bodies). Attribute inherited defects to upstream
   (upstream WIP younger than a week is not ours to fix).
3. Migrations: `--migrate` dry run on a lab DB copy (D14 caught a `DropTable` inside the L18 migrate lock this
   way); check dropped/renamed tables against the sidecar's `DROPPED_TABLES` and the step-0 answer boundary.
4. Verification: `rebase-invariant-verifier` subagent against L1-L37; `bash build.sh --test` (unit tier) on a
   separate `GO_LAB_BUILD` root for the rc3 pin set; LLD 20 and each mode's `--help`; sidecar host tests (named
   files only) and `python3 -B vision_sidecar/vendor_tool.py verify`; frontend `package.json` orphan check before
   any lockfile change; frontend lint/type-check.
5. Review: codex `TIER: complex` on the merge resolution, cap 2 rounds.
6. Lab deploy (shared state; get the operator's OK if the classifier blocks): no ingestion RUNNING, backup
   binary + DB dump, one `--migrate`, recreate api/ingestor/admin together; retrieval smoke on the three datasets
   (HTTP 200, 30 chunks); log scan `byte drift|traceback|panic`; step 0 re-run, unpaid scripted variant.
7. Record: ledger checkpoint, `project_rebase_history` memory, new invariants (L38+) in the rebase prompt.
8. Register sweep at session end (`production_bug_register.md`; `git diff` it before staging, another session
   edits it live).

## Rules that bit before

- Never `pytest` the whole `vision_sidecar/` on the host; always `python3 -B`.
- `vision_sidecar` is live-mounted from the main checkout: no ingestion RUNNING before changing it there.
- localhost:6333 is production Qdrant; production (`/home/jo/rf/ragflow_p1`, its containers and data) is
  read-only.
- A pin must fail on its mutant. Review cap 2 rounds, then the operator decides.
