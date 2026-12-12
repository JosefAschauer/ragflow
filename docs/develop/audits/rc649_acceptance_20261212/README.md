# RC-649 §4 acceptance on the live lab binary (2026-12-12, lab session)

Binary `2956b9f6…` (U4, code `82a40fd791`) in api, ingestor and admin, checked before the run. Preflight: 0 active
`ingestion_task`, compile backlog and inflight 0, `wiki_document_dirty` 0 (`res/preflight.txt`). DB dump before the
first write: `ragflow-go-lab/backups/ragflow_go.pre-rc649acc-20261212T124252Z.sql.gz`.

No live LLM: every model call went to the chat stub in script mode, with no default reply, so a miss fails loudly.
Qdrant was read only through the qdrant-go container IP (172.20.0.2).

## Fixture (throwaway, kept for A2/A6/A7/A8; ids in `res/ids.env`)

- **W** `119e1c20…`: upstream kind, wiki canvas pinned to one wiki template (F9 recipe).
  - Documents: d1 `42aefc18…`, d2 `26323311…`, d3 `f36c5bcc…` (`kestrel_d{1,2,3}.txt`), plus d4 `bf61603b…` from A5.
  - d3 ends enabled (A5b toggled it back).
- **S** `c6bad93d…`: group [knowledge_graph], `doc_struct.txt`. The same-tenant control; its document is now
  disabled.
- **Scripts:**
  - `build.sh` builds the fixture.
  - `lib.sh` holds the helpers.
  - `a1.sh`, `a3.sh` (TAG=a3 or a5b), `a5.sh`, `a5b.sh` and `restore.sh` run the scenarios.
  - Stub scripts: `stub_script.json` (the RC-644 one) and `stub_script_v2.json`, which adds the wiki "final editor"
    rewrite replies the RC-644 script lacked.

## Results

| # | Result | Evidence |
|---|---|---|
| Fixture | All 4 documents parsed. S `completed`. W's first compile **failed on a stub miss** (the "final editor" rewrite prompt was not scripted; run `rc649acc`, 54 misses). That failure exercised the attempt cap by accident: three claims 3 min apart, then `dataset failed after the claim attempt cap`, backlog kept (3), inflight 0. With stub v2 (run `rc649acc2`) the retry endpoint answered `rearmed:true` and W completed in 1.2 s, one batch of 3, `claim_attempts=0`. | `res/log_incidental_failed.txt`, `res/log_retry0.txt` |
| A1 | **PASS.** Before: 9 points with `doc_id=d1` (1 source chunk, 8 per-document wiki rows). After the re-parse cleanup the count was **0** (three polls over about 0.7 s), then 9 again with source chunks = `chunk_num` = 1. `doc_deleted(d1)` and then `doc_completed(d1)` were each claimed, merged and acked; the row ended `completed`/0. U4's fenced commit had already run at runtime: in the 12:53:22 retry merge (the `:1287` merge path) and in S's toggle (the `:874` exit). Both are inferred from the code path; no log line marks the commit. | `res/a1_poll.txt`, `res/a1_log.txt` |
| A3 | **PASS.** Tenant default chat model set to a missing ref by SQL; the API refuses one with code 101 (`res/a3_break_resp.json`). W, after a `doc_disabled(d3)` toggle: claims at 12:54:47, 12:56:47 and 12:58:47 (`claim_attempts` 1, 2, 3), each failing "dataset-level LLM deduper unavailable". At 13:00:49: `dataset failed after the claim attempt cap`, `state=failed`, `claim_attempts=3`, error kept, backlog kept (1). The control S was claimed and acked at 12:55:07, inside the failure window. Its toggle batch has no wiki contribution and returns before the deduper factory (`consumer.go:873`). So it shows that the scheduler is not stalled by the failing dataset, and nothing about a second tenant's merge path. | `res/a3_result.txt`, `res/a3_log.txt` |
| A5 | **PASS.** Config restored (read back equal through the API). New d4 uploaded and parsed; its `doc_completed` joined the backlog behind `doc_disabled(d3)`. 90 s later: still `failed`, `claim_attempts=3`, and **0** W claim lines since the A5 start. | `res/a5_result.txt` |
| A4 | **PASS.** Retry: `rearmed:true`, then `completed`, `claim_attempts=0`, `error_msg` empty. One batch, in backlog order: `doc_disabled(d3)`, `doc_completed(d4)`. | `res/a4_result.txt` |
| A5b | **PASS.** A3 repeated with a `doc_enabled(d3)` toggle: `failed` at 13:09:11 after 3 claims. Config restored, then d1 re-parsed. Without the endpoint: the API published `doc_deleted(d1)` at 13:09:21.748 and the ingestor claimed at .750 (`claim_attempts` 1, so restarted from 0). The batch was the old `doc_enabled(d3)` before the new `doc_deleted(d1)`; `doc_completed(d1)` came in a later batch; the row ended `completed`/0. `pending` was **not polled** (it lasted about 2 ms). It follows from the ordering: `claimRow` refuses a `failed` row (`scheduler.go:438-439`), and the publish re-arms it (`:347-351`). | `res/a5b_states.txt`, `res/a5b_result.txt`, `res/a5b_api_log.txt` |
| A2 | **PASS** (third ordering). Run `a2.sh`, 13:27:38-13:29:56; preflight: `ingestion_task` by status COMPLETED 213, FAILED 18, STOPPED 4; dump `ragflow_go.pre-rc649a7a2-20261212T132246Z.sql.gz`. (1) `doc_disabled(d2)` acked; graceful stop 0.65 s, exit 0. (2) Ingestor down: row **`pending`**/0, backlog `doc_enabled(d2)`, `doc_deleted(d1)` (A5b's `pending`, observed directly). (3) Start 13:27:46.7; d1's parse finished within about 1.6 s, so the claim at 13:27:48.277 (`claim_attempts` 1) listed `doc_enabled(d2)`, `doc_deleted(d1)`, `doc_completed(d1)`. Hold gate at +10 s: no ack/fail line, token live, 9 stub 500s. `kill -9` 13:27:58.158, exit 137. MySQL: `running`/1, token set, lease to 13:29:48.276, inflight = the three entries. (4) Down: `doc_disabled(d3)` joins the backlog; clean stub run; start 13:28:01.5. (i) First claim 13:29:50.186, after the dead lease expired: `doc_enabled(d2)`, `doc_deleted(d1)`, `doc_completed(d1)`, `doc_disabled(d3)`. (ii) One `reclaimed expired inflight lease` line, at the same millisecond: the claim fold (RC-699), not a sweeper; no other. Scored on the pre-fix binary; the corrected (ii) (one `claim folded unacked inflight entries…` line, `claim_attempts` 1) is pending the post-deploy re-run. (iii) `claim_attempts` 2 on that claim line, 0 after the ack at 13:29:51.654. (iv) d1 progress 1, `chunk_num` 1; scroll by `doc_id=d1`: 1 source chunk, plus 8 wiki rows (third ordering: d1's parse published before the kill, so `doc_completed(d1)` was already in the killed batch and there is no later batch for it). Fixture restored: d3, d4 re-enabled and acked; W `completed`/0, queues empty. Stub runs: 0 misses | `res/a2/result.txt`, `res/a2/wlines.txt`, `res/a2/ingestor_log.txt` |
| A7 | **PASS.** Run `a7.sh`, 13:25:15-13:26:35. Batch `doc_disabled(d4)` held by the editor-500 rule (stub replies 0-2 answer HTTP 500; 12 500s per hold run, gate at claim + 15 s: no ack/fail line, token live). Three `docker stop -t 60`, each 0.6-0.7 s, exit 0 (logged "Received shutdown signal"). After each stop: `state=running`, **`claim_attempts` 0**, `claim_expires_at` equal to the stop time (the release), inflight kept (1). Next claims 13:25:42.094, 13:26:08.603 and 13:26:34.226, each about 3 s after the start, each `claim_attempts` 1, against leases that would have run to 13:27:35, 13:28:02 and 13:28:28: no lease wait. Never `failed`. The third start ran on a clean stub run and acked at 13:26:34.971; then `completed`/0. Each re-claim logged one fold line under the old literal (RC-699: the fold also follows a released claim) | `res/a7/result.txt`, `res/a7/wlines.txt` |
| A6, A8 | Wait for U5 and U6 (design). | — |
| R672 | **PASS** (RC-672 acceptance, U4b design §4 item 5; binary `5751b44e…`; run `r672.sh`, 16:05:22-16:07:40Z; dump `ragflow_go.pre-r672-20261212T160402Z.sql.gz`). Scenario and review: `r672_scenario.md`, `../rc672_s_scenario_review_r1.md` (Terra; F1-F3 folded). New S document s2 `390ef43c…` (`doc_zh.txt`) is the hold carrier. Control: dataset `Tartu` [s] and `located_in` [s] present. Hold: the model was broken, then `doc_enabled(s2)` was claimed (att 1) and failed at the deduper factory, and the model was restored at once. The re-parse of s (stub `r672v`, without `Tartu`/`located_in`) queued `[E(s2) D(s) C(s)]` inside the live lease (window end 16:07:32; 0 claims inside). Release 16:07:34: one fold line (`folded_entries` 1, att 1) and one claim (att 2) with all three entries, acked. 0 claims with D(s) and no C(s). After: dataset rows exactly Orvanta, Lumen Pump, `owns` [s], plus 青松研究所, 云帆水泵, `owns` [s2]; 0 `Tartu`/`located_in` rows; `graph` marker kept; s doc rows 2+1. Scan: 0 panic/traceback/byte drift, exactly 1 error-level line (the hold failure; the script's first count grepped `ERROR` and missed the lowercase level, now fixed), stub 4/4 hits. End: S `completed`/0, s enabled, s2 disabled. Not shown on S: multi-source rows and dropped-kind markers (pins B1, B2) | `res/r672/result.txt`, `res/r672/rows_{before,after}.txt` |

A2 and A7 used the editor-500 hold (`a7.sh`, `a2.sh`); the stub run was swapped only while the ingestor was down.
`a1.sh`, `a2.sh` and `a5b.sh` were edited after these runs (RC-699 Terra r1 F3) to read the new fold message; `a2.sh`'s new fold-line check is first exercised by the post-deploy re-run, and the earlier run's output is now in `res/a2_prefix_2956b9f6/`.

**A2 re-run on the fixed binary `5751b44e…` (RC-699 + U4b, 2026-12-12 15:50-15:52Z): PASS**, including the corrected (ii): 0 old-literal lines and exactly one `claim folded unacked inflight entries to the backlog head` line at the first claim after the restart, with `claim_attempts` 1 (`res/a2/result.txt`; record `../rc672_u4b_deploy_20261212/README.md`).

## Log and data scan (ingestor, api and admin since the deploy, 12:34:56Z)

| Item | Result |
|---|---|
| `reclaimed expired inflight lease` = 0 | **9**: one after each of the 9 failed batches. The fold in `claimRow` logs the removed sweeper's message (`scheduler.go:432-437`), so the criterion is wrong as written. Registered as **RC-699** (lab C). |
| `inflight not empty after ack` | 0 |
| `Qdrant delete verification failed`, verify-pass errors | 0, 0 |
| `batch processing failed` ≤ N per re-arm | 9 for W: 3 per streak (the fixture stub miss, A3, A5b) |
| Every knowledge_compile ERROR accounted for | 9 error lines: 3 from the stub miss, 6 "deduper unavailable" (A3, A5b). api and admin: 0. No `byte drift`, traceback or panic. |
| Rows `completed` with inflight rows | 0 |
| Inflight rows with a lease expired > 2 periods | 0 (inflight empty) |
| `pipeline_operation_log` FAIL ≤ N per task type and streak | W Wiki FAIL 9 = 3 per streak; S none |

Stub run `rc649acc2`: 28 requests, 28 hits, 0 misses. All A3-A5b failures came from the config break. The tenant
default chat model ended equal to its value before the run.
