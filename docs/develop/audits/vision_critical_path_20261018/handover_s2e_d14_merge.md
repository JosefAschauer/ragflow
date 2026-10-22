# Handover S2e: W2b landed; next the upstream rc2 merge (D14), then R1, then W2c (written 2026-10-22)

Read first: the repository `CLAUDE.md`/`AGENTS.md` and MEMORY index (especially "Rebase history", "v0.27.2
merge", "Rebase verifier subagent", "Fresh upstream rebase", "Revert discipline", "Post-rebase deps"). Then this
file. Then, in this directory: `decisions.md` (D14 row), `w2b_design.md` §2 (the R1 spec) and §11 (W2b remaining
risk), and `docs/develop/go_lab_rebase_prompt.md` (invariants L1-L35; L35 is new with W2b).

## State at handover (main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, all local, unpushed)

- **W2b merged** (`79a67ca62`): `vision_sidecar/canonical_answer.py` `main()` and the `fork-answer.v1` frames,
  drain/retire (`TurnTasks`), reviewed copies of the route's error helpers, `SetupAnswer`, the answer-mode half of
  RC-21 (`rerank_fallback` on `final`/`error`); contract `vision_sidecar/ANSWER.md`; pins A1-A21 + A12a + A19b,
  each mutation-checked. Reviews: design r1/r2, implementation r1/r2 (`review_w2b_*.md`), two fix rounds.
  Verified after the merge: no ingestion RUNNING, vendor verify true, retrieval smoke on the three datasets HTTP
  200 with 30 chunks each, api/ingestor logs clean. Go does not start answer mode yet (W2d).
- **W2b gaps recorded** (`w2b_design.md` §11): a fire-and-forget child's ordinary exception that ends while the
  turn runs is not judged (accepted); A12a's row-name half unexercised (the lab has no `conversation` row);
  pre-existing: an async generator collected between turns closes in the next turn's binding; the harness
  `run_turn` path has no drain/retire.
- **Production defects** RC-24/25/26 are lab-merged; RC-24/25 deployed in production 2026-10-22 (fork
  `f65316eb6`); RC-26 fixed in the fork (`cac6e0b38`, inv-191), not deployed. RC-21: lab answer half done, query
  half is R1, Go marker is W2d (register entry carries the split).
- **Upstream:** `v1.0.0-rc2` (`ac29b4b29`, 2026-10-16) was the newest tag when checked on 2026-10-22; our merge
  base with it is `14bb02ee4` (rc1), 448 commits behind. D14 survey: rc2 touches no fork seam package and not
  `vision_sidecar/`, overlaps 94 of our changed files (incl. `internal/service/chat*.go`, `dataset/*`,
  `document/*`).

## Next steps, in order

1. **D14: merge upstream rc2** (new session; long).
   - `git fetch origin --tags` first; if an rc3 or final exists, take the newest instead and record why.
   - Merge-over-replay into a fresh worktree under `/home/jo/rf/` (never `isolation: worktree`), `codegraph
     init` it. Mergiraf + rerere + zdiff3 are configured; hot files are pinned `merge=text`.
   - Resolve hunk by hunk: fork/lab code is authoritative, upstream merges in. Never blunt-checkout a side of a
     file that mixes both. Attribute every inherited defect to upstream or to us (fresh-upstream rule: upstream
     WIP younger than a week is not ours to fix).
   - Then the `rebase-invariant-verifier` subagent against L1-L35; `bash build.sh --test` (unit tier) and the
     binary's `--help` per mode (check the LLD version); sidecar host tests and `python3 -B
     vision_sidecar/vendor_tool.py verify`; frontend `package.json` orphan check before any lockfile change.
   - Lab deploy only with no ingestion RUNNING: rebuild/recreate api, ingestor, admin together; retrieval smoke on
     the three datasets; log scan `byte drift|traceback|panic`; **step 0 re-run** (`vision_sidecar/harness/
     w2a_step0.py`, unpaid scripted variant) — paid turns need an operator OK and a budget.
   - Record the merge in the ledger, `project_rebase_history`, and new invariants in the rebase prompt.
2. **R1** (after the merge): query-mode half of RC-21 per `w2b_design.md` §2 — worker field, Go
   `WorkerResult.RerankFallback`, WARNING log, `/retrieval` envelope `"rerank_fallback": true` next to
   `code`/`data`. Rollout: the Go decoder is strict, so build and restart the api from the R1 worktree **before**
   the sidecar change reaches the live mount, then merge.
3. **W2c**: Go gateway shapes S26/S27 in `internal/forkquery` — audit → review → implement.
4. End S2 with `handover_s3_go_chat_stream.md`.

## Open items (unchanged unless noted)

- RC-26 follow-ups, RC-25 remaining risk, RC-24 Langfuse note, the S2c items — see `handover_s2d_w2b.md`.
- `test_q1e_window` fails inside the lab container (no docker there); it runs on the host by design (README).
- Removable merged worktrees: `/home/jo/rf/ragflow_go-{w2a-step0,section-prefetch,w2a-paid,audit-sendmsg,
  w2a-budget,w2a-record,grounding-timeout,grounding-per-region,answer-penalties,w2b}`.
- Host memory: two OOM kills on 2026-10-22 (17:18, 18:14) driven by `mempalace` at ~25 GB took lab sidecar
  workers with them. Check `free -g` / `journalctl -k` before long runs.
- Lab DB: one document has been at progress 0.5 since 2026-10-06 (`8784571674aa4b4fbc3a0d1c11d65a7b`); no
  ingestion task is RUNNING (`ingestion_task` statuses COMPLETED/STOPPED/FAILED only). The ingestion check reads
  `ingestion_task.status` and `document.progress` with the root password from `$MYSQL_ROOT_PASSWORD_FILE` inside
  `ragflow-go-stack-mysql-go-1`.

## Rules that bit in this phase

- Never `pytest` the whole `vision_sidecar/` on the host; always `python3 -B`, named modules only.
- `vision_sidecar` is live-mounted from the main checkout: no ingestion RUNNING before changing it there.
- Key-scan evidence before committing; the key never printed, scripts read it from stdin.
- Review cap 2 rounds, then the operator decides (this phase: the operator asked for one more fix round).
- A pin must be shown to fail on its mutant; timing-based pins can silently stop biting under load — use
  handshakes or step counts.
- Production read-only; register entries carry production fix steps as hunks.
