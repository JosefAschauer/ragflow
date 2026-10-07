# Production code revision of the D6 oracles (read-only, 2026-10-07)
Operator (2026-10-07): ragflow_p1 holds current production; its history was rewritten by several
rebases. `ragflow_p1_026.4` and `ragflow_p1_027.1` back up former versions. Dated snapshots of the
tree are in `/mnt/backup/ragflow_p1_<mmddyy>/ragflow_p1` and `/mnt/backup/rf-backup-20260401/`.
Production timestamps are UTC (MySQL `*_date` equals `FROM_UNIXTIME(*_time)` in a UTC session;
`ragflow_test` runs Etc/UTC). Production runs the bind-mounted source tree, so the code is the
tree's state when the container last started.

## O2 (Conquest, DeepDOC + vision): `b086aeef2`
- Queued 2026-07-30 14:34:44 UTC; parsed 2026-07-31 00:39–01:56 UTC (59 tasks of 12 pages).
- Docker journal, `ep=ragflow_test` network joins: the last start before the parse is
  2026-07-30 13:32:02 UTC (earlier ones: 08:29:47, 09:38:51 the same day).
- `ragflow_p1` reflog (snapshot 081226): HEAD at 13:32 was `b086aeef2` (13:09:21). The snapshot
  `/mnt/backup/ragflow_p1_073026/ragflow_p1` has HEAD `b086aeef2` and no uncommitted tracked
  changes.
- Commits between that start and the parse (`91b68b65c` retrieval warm-up, `4938334dd` vision
  config keys, `c4019df4a` eval) were not loaded by the running process; none touches the text
  parse path. The last text-parse-path commit before the start is `11ea9942b` (2026-07-28).
- Residual: edits made between 13:09 and 13:32 and reverted before the snapshot cannot be seen.

## O1 (Dividing the Sky, Docling): tree `/home/jo/rf/ragflow`, `4765ff4ee`..`8fc028180`
- Parsed 2026-03-09 15:44:15–15:45:25 UTC. `ragflow_p1` did not exist yet (cloned 2026-03-15,
  first commit cherry-picked from `localsrc` = `/home/jo/rf/ragflow`), so production ran from
  `/home/jo/rf/ragflow` (snapshot `/mnt/backup/rf-backup-20260401/ragflow`).
- That tree was cloned from upstream at 07:28 the same morning (`d0465ba90`, upstream
  2026-03-09 14:16 +0800) on branch `feat/qdrant-docstore`: `4765ff4ee` (11:39) adds the Qdrant
  doc store, `c39313c15`/`8fc028180` (14:18/14:19) fix it.
- Docker journal: containers were stopped at 11:58, 12:00, 12:14, 12:21 and 12:38 UTC (no names
  logged), and no container event follows before the parse. The process therefore loaded the tree
  at or before ~12:38: HEAD `4765ff4ee`, possibly with the work committed at 14:18–14:19
  uncommitted in the tree.
- `git diff 4765ff4ee 8fc028180` touches no text-parse path (`deepdoc/`, `rag/app/`, `rag/nlp/`):
  only the Qdrant store, API routes, graphrag and 3 lines of `task_executor.py`. The parse code
  is the same across the window: upstream `d0465ba90` plus the Qdrant backend.
- Consequence: O1's production oracle predates every fork parse change. Its differences from the
  lab include all fork parsing work since 2026-03-09, not drift of the fork alone.
