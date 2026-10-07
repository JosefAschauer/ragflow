# Production code revision of the D6 oracles (read-only, 2026-10-07)
Operator (2026-10-07): ragflow_p1 holds current production; its history was rewritten by several
rebases. `ragflow_p1_026.4` and `ragflow_p1_027.1` back up former versions. Dated snapshots of the
tree are in `/mnt/backup/ragflow_p1_<mmddyy>/ragflow_p1` and `/mnt/backup/rf-backup-20260401/`.
Production timestamps are UTC (MySQL `*_date` equals `FROM_UNIXTIME(*_time)` in a UTC session;
`ragflow_test` runs Etc/UTC). Production runs the bind-mounted source tree. The code that parsed a
document is the tree as the parsing task-executor process loaded it; the entrypoint restarts the
executor inside the container, so the executor log's process starts are the evidence, and Docker
journal container starts only corroborate them.

Reading caveat: plain `git status` refreshed the stat cache in `.git/index` of three backups
(`ragflow_p1_073026`, `rf-backup-20260401/ragflow`, `ragflow_p1_081226`) on 2026-10-07; HEAD and
working trees are unchanged. Use `git --no-optional-locks` on backups.

## O2 (Conquest, DeepDOC + vision): `b086aeef2`, refactored executor
- Queued 2026-07-30 14:34:44 UTC; parsed 2026-07-31 00:39–01:56 UTC (59 tasks of 12 pages).
- Executor log `/mnt/backup/ragflow_p1_081226/ragflow_p1/logs/task_executor_4a87a874e986_0.log`:
  process starts (`log path:` lines) at 2026-07-30 13:32:33 (PID 71) and next at 2026-08-01
  10:43:44 (PID 74). Every O2 line is PID 71. Docker journal: `ragflow_test` network join at
  2026-07-30 13:32:02.
- `ragflow_p1` reflog (snapshot 081226): HEAD at 13:32 was `b086aeef2` (13:09:21). The snapshot
  `ragflow_p1_073026` (taken 13:12 UTC) has HEAD `b086aeef2` and no uncommitted tracked changes.
- O2 ran the refactored executor (`TE_RUN_MODE=0`, `task_executor.py:3063` at `b086aeef2`), i.e.
  `rag/svr/task_executor_refactor/`, while the lab sidecar runs the original `build_chunks`.
  The last commit before the load touching the text-parse path, refactored executor included,
  is `3a4a115af` (2026-07-29; `chunk_builder.py`/`chunk_post_processor.py` metadata only, chunk
  text unaffected); before it `11ea9942b` (2026-07-28).
- Commits after the load (`91b68b65c`, `4938334dd`, `c4019df4a`) were not loaded by PID 71.
- Residual: an uncommitted edit made between the snapshot (13:12) and the load (13:32) is not
  visible.

## O1 (Dividing the Sky, Docling): tree `/home/jo/rf/ragflow`, uncommitted state between `4765ff4ee` and `8fc028180`, Docling 2.71.0
- Parsed 2026-03-09 15:44:15–15:45:25 UTC (an earlier run of the same document began 12:22).
  `ragflow_p1` did not exist yet (cloned 2026-03-15, first commit cherry-picked from
  `localsrc` = `/home/jo/rf/ragflow`).
- Executor log `/mnt/backup/rf-backup-20260401/ragflow/logs/task_executor_6749bf0f6781_0.log*`:
  process starts on 03-09 at 12:21:30 and 12:38:37 (PID 22, log path `/ragflow-src/logs`, i.e.
  the mounted `/home/jo/rf/ragflow` tree); the 15:44 O1 lines are PID 22 with no restart between.
  The journal's 03-09 stop events carry the container ids that match the log hostnames.
- That tree was cloned from upstream at 07:28 that morning (`d0465ba90`, upstream 2026-03-09
  14:16 +0800) on branch `feat/qdrant-docstore`: `4765ff4ee` (11:39) adds the Qdrant doc store,
  `c39313c15`/`8fc028180` (14:18/14:19) fix it. HEAD at the 12:38 load was `4765ff4ee`.
- The stored O1 points match neither commit: uuid5 point ids (from `8fc028180`), payload `id`
  kept (`4765ff4ee` pops it), no `available_int` (added by `8fc028180`). The inserting code was an
  uncommitted state between the two. Residual: the points carry `sparse_recreated_bool`, so they
  may have been rewritten later; other uncommitted edits are not visible.
- `git diff 4765ff4ee 8fc028180` touches no text-parse path (`deepdoc/`, `rag/app/`, `rag/nlp/`;
  `task_executor.py` changes 3 lines of an error message). The parse code is upstream
  `d0465ba90` plus the Qdrant backend throughout.
- Docling: the March entrypoint pins `docling==2.71.0`
  (`/mnt/backup/rf-backup-20260401/rf_entry/host_entrypoint.sh:210`, `DOCLING_VERSION` default)
  and the tree's `.venv` holds `docling-2.71.0.dist-info`; the lab pins 2.107.0
  (`vision_sidecar/vendor/pyproject.toml`). That the process imported 2.71.0 is strongly
  indicated, not logged.
- Consequence: O1's production oracle predates every fork parse change and ran an older Docling.
  Its differences from the lab include all fork parsing work since 2026-03-09 and Docling
  library drift. A drift witness for O1 must pin Docling 2.71.0.
