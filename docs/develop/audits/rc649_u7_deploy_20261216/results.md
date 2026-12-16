# RC-649 U7 deploy and acceptance: results (lead, 2026-12-16)

Evidence: `/home/jo/rf/ragflow-go-lab/build-wp17/u7deploy-evidence/{v2,v3,v4,v5,v6,v7}/`. Plan: `plan.md`. Review cap:
round 2 ended DO NOT SHIP and the lead folded it; no third round was run (cap rule). The recorded gaps bind V8: the
stale-repair pair is pin-only.

## V4 build (M2 `1fdd1c106b`)

- Trunk was merged into `rc649/u7` again as M2 `1fdd1c106b`.
  - Non-docs diff `3890c2615b..M2`: empty.
  - Non-docs diff `4f5afaead1..M2`: empty. The V2/V3 evidence at M therefore carries to M2.
  - Trunk was fast-forwarded to M2; the operator's `AGENTS.md` change stays unstaged.
- `wp17run.sh build --go`:
  - `build-wp17/bin` mtime 07:28:22Z (new);
  - `Linker: Ubuntu LLD 20.1.8`;
  - sha256 `bc9f9f71dd8a211c366ea677a2cb83c044c044094ed4b933602c16be39cfc44a`, copied to `bin-rc649u7`;
  - help for `--api --ingestor --admin --migrate`: exit 0 with usage each (`v4/help_*.txt`).

## V5 window (`v5/window.txt`), 07:31:43Z-07:32:19Z

- Rollback premise checked before the window:
  - `migrateQueueCounter` is a fork step (`fork_steps.go:30`, readiness `:48`) and bumps no `database_version`;
  - the column is `NOT NULL DEFAULT 0`;
  - so the old binary starts on the migrated DB and its inserts get the default. Binary-only rollback is sound.
- Window steps:
  - Preflight: active ingestion 0, running task rows 0, wiki dirty 0.
  - Dump: `backups/ragflow_go.pre-rc649u7-20261216T073143Z.sql.gz` (27M, `Dump completed`).
  - In-window queues: backlog 0, inflight 0, orphans 0/0. There are 7 kc rows without a kb (recorded, kept).
  - Old binary `1110a8b4530d6b23…` backed up to `backups/ragflow_server.pre-rc649u7-20261216T073143Z`.
  - `--migrate`: exit 0, "Added knowledge_compile_docs.last_queue_position". Counter check: column=1, behind=0.
  - api, ingestor and admin each run `bc9f9f71…`, RestartCount 0, running.

## V6 acceptance (stub v2 with the default removed; every stub run had 0 misses)

| Check | Result | Key evidence |
|---|---|---|
| **A-T** (W, d3) | **PASS** (13/13 claims) | **Disable:** request [14.159, 14.322], `doc_disabled` publish at 14.314, and right after the return status=0 with the entry in inflight. **Enable:** request [16.473, 16.613], publish at 16.606, status=1, entry in inflight. Each batch was claimed once and acked once. Merged rows citing d3: 10/10 before, **0/10** after the disable's ack, 10/10 after the enable's ack. W ends `completed 0 0 0`. |
| **A-D** (W, d6 `16f12e7c…`) | **PASS** (10/10) | 9 points with doc_id=d6 before. Delete request [58.043, 58.157]; publish at 58.149. Right after the return the document row is gone and `doc_deleted` is in inflight; it was claimed once and acked once. After the ack: 0 points, and 0 merged rows cite d6 (only or at all; 10 merged rows). |
| **A-F** (fork `887ed732…`, doc `ad5027e3…`) | **PASS** (10/10), completion side only | The clear's `doc_deleted` was published inside the re-parse request (03.459 in [03.247, 03.666]). `doc_deleted` and `doc_completed` were each claimed and acked. 526 one-SELECT samples at 200 ms: no sample shows `doc_completed` queued before the `ingestion_task` row (`d2beefd6…`) is COMPLETED, and the first COMPLETED sample (07:49:46.507) already shows `doc_completed` in inflight. 8 compile rows before and after. **The stale-repair `D, C` pair was not exercised** (unreachable by an API re-parse, R2-F1); its evidence is the U7b pins P2, P6, P8a-e. |
| Smoke (`rc736_smoke.sh`) | **PASS** | Retrieval music, Psychology and TCM: 200, 30 chunks each. Chunk list 200; images on the doc and legacy routes 200 JPEG; graph 200. Exit 1 is a script artifact: the admin log has no warn lines, so its final `grep` returns 1. |
| Log scan | **PASS** | 0 U7 failure markers, 0 `byte drift`/`traceback`/`panic`, 0 restarts, 0 error-level lines. Warns are accounted for (below). |

- **Warn: "skip document cleanup event … no routing metadata"** (api 07:42:21.852). d6's first parse cleared a
  document that had no compiled rows yet, so no `doc_deleted` was published. This is the expected case recorded by A5.
- **Warn: "pipeline log … is gone or already terminal"** on d6's parse. This is RC-631, pre-existing in upstream Go.
- The remaining warns are startup warns: embedding token consumption, tokenizers unavailable, and "Admin server is
  available".
- **Harness defect, fixed:** the first A-D run aborted although the ack had been logged (07:42:24.185).
  - Cause: under `pipefail`, `kclines | grep -q` fails, because `grep -q` closes the pipe and the parser takes SIGPIPE.
  - The fix captures the lines before matching, in both `v6_ad.sh` and `v6_af.sh`.
  - The second run reused the parsed d6 (`D6=… TS=…`). The setup's stub run `u7ad074221` closed with 7/7 hits and 0
    misses (`v6/ad/stub_end_setup_run.json`). The first run's output is in `v6/ad/result_abort1.txt`.

## V7 RC-767 holds (`v7/holds_v6.tsv`; root sampler, 100 ms, max tick gap 0.125 s)

- **Holds:** 20 transactions held an X record lock on `knowledge_compile_docs` during the V6 batches. The maximum hold
  was hi 1.111 s (lo 0.103 s), on W, with `rows_modified` 0, from 07:42:24.008 to 24.111. That lies inside d6's
  `doc_completed` claim→ack window (23.249→24.185), so it is a `withWriteLock` candidate.
- **Attribution:** every attributed hold is under 1.2 s, and A-F's `doc_completed` batch has no sample, so its hold
  was under one tick.
- **Verdict:** no hi ≥ 25 s, so the trigger does not fire. This is a **lower bound from stub fixtures** (1-5
  documents). The trigger stays armed: a real-dataset measurement (`music`, real models) needs the operator's OK.
