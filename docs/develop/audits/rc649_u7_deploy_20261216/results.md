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
| **A-T** (W, d3) | **PASS** (13/13 claims; observed at return, the in-transaction property rests on the U7 pins, and the plan's backlog `created_at` read was replaced by the post-commit publish log time, `scheduler.go:392/:435`) | **Disable:** request [14.159, 14.322], `doc_disabled` publish at 14.314, and right after the return status=0 with the entry in inflight. **Enable:** request [16.473, 16.613], publish at 16.606, status=1, entry in inflight. Each batch was claimed once and acked once. Merged rows citing d3: 10/10 before, **0/10** after the disable's ack, 10/10 after the enable's ack. W ends `completed 0 0 0`. |
| **A-D** (W, d6 `16f12e7c…`) | **PASS** (9/9) | 9 points with doc_id=d6 before. Delete request [58.043, 58.157]; publish at 58.149. Right after the return the document row is gone and `doc_deleted` is in inflight; it was claimed once and acked once. After the ack: 0 points, and 0 merged rows cite d6 (only or at all; 10 merged rows). **Caveat (review r1 F1, lead-verified in `v6/ad/snap_after.json`): two MAP rows still cite only d6**: `wiki_map_cache:16f12e…` (wiki_map_extract) and `wiki_map_active:16f12e…` (wiki_map_active), both `available_int` 0. The plan's checks (exact doc_id and merged rows) do not see them. This is a candidate register entry (RC-775) for V8. |
| **A-F** (fork `887ed732…`, doc `ad5027e3…`) | **PASS** (8/8), completion side only | The clear's `doc_deleted` was published inside the re-parse request (03.459 in [03.247, 03.666]). `doc_deleted` and `doc_completed` were each claimed and acked. 526 one-SELECT samples at 200 ms: no sample shows `doc_completed` queued before the `ingestion_task` row (`d2beefd6…`) is COMPLETED, and the first COMPLETED sample (07:49:46.507) already shows `doc_completed` in inflight. This is **no ordering violation at 200 ms resolution**. Only one sample caught the entry queued, and sampling cannot tell an in-transaction publish from one a few ms after the commit. The in-transaction property itself rests on the U7 pins. 8 points with doc_id=doc before and after. That count includes any parse chunks of the document (no snapshot split it; X6 counted 8 wiki rows on this route). **The stale-repair `D, C` pair was not exercised** (unreachable by an API re-parse, R2-F1); its evidence is the U7b pins P2, P6, P8a-e. |
| Smoke (`rc736_smoke.sh`) | **PASS** | Retrieval music, Psychology and TCM: 200, 30 chunks each. Chunk list 200; images on the doc and legacy routes 200 JPEG; graph 200. Exit 1 is a script artifact. The script runs `set -uo pipefail` (line 4), and the admin log has no warn or error lines, so the last `grep` of its loop returns 1. |
| Log scan | **PASS** | `scan` since 07:32:00Z (`v6/scanfull/result.txt`; api 86, ingestor 277, admin 322 lines read), which covers the whole window and every V6 run, including the aborted A-D setup: 0 U7 failure markers and 0 `byte drift`/`traceback`/`panic`. Also 0 restarts and 0 error-level lines. Warns are accounted for (below). |

A-T and A-D show, at each request's return, both the status (or row) change and the queued entry, with the publish
time inside the request window. That shows both effects are visible together at the return. It does not show that
they committed in one transaction.

- **Warn: "skip document cleanup event … no routing metadata"** (api 07:42:21.852). d6's first parse cleared a
  document that had no compiled rows yet, so no `doc_deleted` was published. This is the expected case recorded by A5.
- **Warn: "pipeline log … is gone or already terminal"** on d6's parse. This is RC-631, pre-existing in upstream Go.
- The remaining warns are startup warns: embedding token consumption, tokenizers unavailable, and "Admin server is
  available".
- **Harness defect, fixed:** the first A-D run aborted although the ack had been logged (07:42:24.185).
  - Cause, reproduced: `kclines` returned 1 under `pipefail` whenever the api log had no `knowledge_compile` line in
    the window. d6's first parse published nothing from the api (0 lines in 07:42:21-25), so the api `grep` returned
    1 and failed the whole pipeline.
  - Fix:
    - `kclines` guards each filtering `grep`; an empty window now exits 0 and a non-empty one returns its lines (both
      checked by hand after the runs; no recorded run used the guarded version).
    - `ack_c` captures the lines before matching, in `v6_ad.sh` and `v6_af.sh`.
  - The second run reused the parsed d6 (`D6=… TS=…`). The setup's stub run `u7ad074221` closed with 7/7 hits and 0
    misses (`v6/ad/stub_end_setup_run.json`). The first run's output is in `v6/ad/result_abort1.txt`.

## V7 RC-767 holds (`v7/holds_v6.tsv`; root sampler, 100 ms, max tick gap 0.125 s)

- **Holds:** 20 transactions held an X record lock on `knowledge_compile_docs` during the V6 batches. The maximum hold
  was hi 1.111 s (lo 0.103 s), on W, with `rows_modified` 0, from 07:42:24.008 to 24.111. That lies inside d6's
  `doc_completed` claim→ack window (23.249→24.185), so it is a `withWriteLock` candidate.
- **Attribution:** every attributed hold is under 1.2 s, and A-F's `doc_completed` batch has no sample, so its hold
  was under one tick (inconclusive for attribution, plan V7).
- **Verdict:** no hi ≥ 25 s, so the trigger does not fire. This is a **lower bound from stub fixtures** (1-5
  documents). The trigger stays armed: a real-dataset measurement (`music`, real models) needs the operator's OK.

## Review r1 (Terra, `v6_review_r1.md`): SUPPORTS WITH CAVEATS

- Lead-verified and folded into the text above: F1 (the MAP rows), F2 (the points wording), F3 (the scan evidence
  file), F4 (the A-T wording), F7 (the kclines check) and F9 (the V7 wording).
- Script hardening for F5, F6, F8 and F10 was applied after the recorded runs (2026-12-16 afternoon, operator's pick).
  The PASS counts above (13, 9, 8) come from the scripts as they were before that change. The recorded evidence was
  not regenerated.
  - F5: the claim-line fallback of the at-return claims counts only claim lines no later than a timestamp taken
    right after the after-return SELECT (`nbefore`). Using the request's return time as the bound would false-FAIL a
    claim and ack that both land between the return and the SELECT. `claimed-and-acked` still counts the whole run.
  - F6: A-F's `completion-in-transaction` is renamed `no-completion-order-violation-at-200ms`. The one-transaction
    property rests on the pins.
  - F8: A-D removes `snap_after.json` before `snap.py take` and fails the claim if the take fails.
  - F10: `code == 0` claims for both toggles, the A-D parse and delete, and the A-F re-parse (`code0`); a
    `task-completed` claim for the A-F ingestion_task.
  - `EVD` is overridable, and its default stays the recorded directory. A run refuses to start when `result.txt`
    already exists in its directory, so the recorded evidence cannot be overwritten or deleted (review r1 #2).
  - Checks: `bash -n` on all four files. The new predicates were replayed on a copy of the recorded evidence, and each
    one also failed on its mutant: code 102, non-JSON and missing responses; a bound earlier than the claim line; a
    failed take, with no stale file left; empty `only`; a FAILED or empty task. Live stub runs into
    `u7deploy-evidence/v6_hardening_20261216/` all passed: A-T 15/15, A-D 11/11, A-F 10/10, W and the fork smoke
    dataset `completed 0 0 0`.
- Also from F3: `scan` treated a failed `docker logs` as 0 markers. The line counts above show the reads succeeded.
  **Fixed 2026-12-16 (16g):**
  - `scan` now fails when any read exits non-zero. It also fails when api or ingestor returns 0 lines. It logs the
    lines read per container.
  - The basis per container:
    - api and ingestor log `knowledge_compile` lines in every run window. If either read 0 lines, the run's
      publish, claim and ack claims would fail as well.
    - admin logs only a pair of report lines every 12 s, which a 5-9 s window can miss (v6/ad had 0 admin lines). So
      admin is checked on exit status only.
  - Recorded-window line counts (api/ingestor/admin, from Terra r1): v6 at 6/54/2, ad 5/27/0, af 7/63/18; hardening
    at 6/54/2, ad 10/103/2, af 7/48/18. Under the fixed rule every recorded run scans as read.
  - An idle api or ingestor writes no lines, so a scan over an idle window fails closed.
  - Review: `v6_scan_f3_review_terra_r1.md` (Terra r1, SHIP WITH FIXES; #1 and #2 folded). #3 is not folded: a Docker
    message with exit status 0 would count as lines. It was never seen, and splitting stderr off would not fix it,
    because the containers log to stderr too.
  - Not re-run: the V6 batches themselves.
- **V7 final** (`v7/holds_v6_final.txt`), re-run on the complete file after the sampler exited (exit 0, 15000 ticks,
  last tick 08:07:30.537):
  - ticks 15000, span 1520.1 s, max tick gap 0.125 s;
  - 20 transactions, max hold hi 1.111 s (trx 8768714, unchanged);
  - no hold after the V6 batches.

  The verdict stands: no hi ≥ 25 s, and it is a lower bound. A first aggregation at 08:0x read the file while the
  sampler was still writing (11622 ticks, to 08:01:49) and was superseded.
