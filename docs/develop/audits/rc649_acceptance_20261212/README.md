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
| A2 | **NOT RUN yet, runnable.** A clean stub merge takes about 1 s, too short for a manual kill. But batch merges call the wiki "final editor" rewrite (run 2: editor requests inside the retry, A1 and A5b batches), and a 500 on that call holds the claimed batch for about 62 s of retries. The fixture incident shows this: claims at 12:46:55.9 and 12:49:57.9, failures at 12:47:58.6 and 12:51:00.7. A stub run with an `http500` rule on the editor replies therefore gives the kill window, with no stub change. Switch to a clean run before the restart that must complete. Score criterion (ii) against RC-699. | — |
| A7 | **NOT RUN yet, runnable** the same way: restart within about 30 s of each claim line, and switch to a clean run before the last restart. | — |
| A6, A8 | Wait for U5 and U6 (design). | — |

A2 and A7 need no stub change: the editor-500 hold above gives the window. Redo the preflight before the first
ingestor stop. Count `ingestion_task` grouped by `status` first: this run's preflight filter used guessed status
strings. A5b's `pending` can be observed directly in A2's step 2 (the ingestor is down while the API publishes).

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
