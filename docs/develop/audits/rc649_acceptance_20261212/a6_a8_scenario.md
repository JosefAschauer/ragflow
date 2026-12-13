# RC-649 A6 and A8 on the lab: scenario (design §4, U5 and U6)

Lead, 2026-12-13, lab session. Binary `98d8478a…` (U5 + U6) in api, ingestor and admin (hash read in-container at
10:21Z; started 10:15:54Z, 0 restarts). The note comes before the scripts. Design rows: A6 "disable then enable a
compiled document quickly, several times → merged products match the final status" (U5); A8 "stop a parse so that it
settles STOPPED → no `doc_completed` for it in the log" (U6).

## Facts that shape it (read this session)

- **Neither row discriminates when run as written.** Sequential API toggles each commit, then publish
  (`document_dataset_update.go:125` → `:177`), so the last event equals the final status and the old event-type
  rule gets it right too. A stop that lands mid-pipeline takes `runTask`'s "cancelled during pipeline" branch, which
  cleared the staged event before U6 (`ingestion_service.go:1060-1081`). Each scenario below therefore has a
  discriminating cell; every other cell is a no-regression check, scored as such.
- **U5 is live in the ingestor.** `newKnowledgeCompileConsumer` passes `WithStorage(e.deps.Engine, e.deps.DB)`
  unconditionally (`ingestion_service.go:569-574`), and `WithStorage` sets `c.db` (`service.go:86-95`). The status
  read (`consumer.go:787-830`) logs nothing. A statement-digest probe was refused (it needs the MySQL root account),
  so the only runtime evidence of the read is an outcome that the event-type rule cannot produce (A6b).
- **The U6 window.** The STOPPED state reaches the new gate only when `runDocumentTask` returns nil and
  `MarkCompleted` then fails on STOPPING, so `settleToTerminal` settles it (`:1101-1120`, `:1241-1280`). The cancel
  poll reads the task every 500 ms (`pollCancelInterval`, `:1411`). The window is therefore at most about the last
  500 ms of the pipeline, plus its tail after the last `ctx.Err()` check. The signature of that path is the
  ingestor line `Task <id> completed` together with `ingestion_task.status=STOPPED` (the run log row then carries the
  cancel status with the message "Task completed.").
- **Publish lines.** `knowledge_compile: published backlog entry` (`scheduler.go:363`) is logged by the publishing
  process after the append commits: the api for toggles, the ingestor for `doc_completed`.
- **Every toggle batch on W calls the chat model** (the wiki "final editor"; A7's hold relied on it). The stub has no
  active run now (`active: null`) and `stub_script_v2.json` has no default, so a run must be active before the first
  write.
- Fixture: W `completed`/0, backlog and inflight 0 for every dataset, d1-d4 status 1, progress 1, chunk_num 1;
  no active `ingestion_task`. W's dataset-level rows (doc_id = W): 3 `wiki_page`, 3 `wiki_entity`, 4
  `wiki_relation`, each with `source_doc_ids` = {d1, d2, d3, d4}.

## Comparison key

A W snapshot = every point of W's collection (qdrant-go by container IP), reduced to
`(id, type_kwd, doc_id, available_int, sorted source_doc_ids)` plus a content hash per row. **Merged products** are
the rows with `doc_id = W`. Two snapshots "match" when the merged rows are equal on the key; content-hash
differences are reported, not scored (the stub is deterministic, so none is expected). d2's own source-chunk
`available_int` is reported separately; it is written by the API's store write, not by the consumer.

## A6 steps (document d2)

0. **Preflight.** Abort unless the above fixture facts hold. DB dump `ragflow_go.pre-rc649a6a8-<ts>.sql.gz`. Begin
   stub run `rc649a6` with `stub_script_v2.json` unchanged. T0 recorded.
1. **References.** `R0` = snapshot now. Disable d2 (one request), wait for W `completed` with empty queues and an
   `acked dataset batch` line after the request: `D_REF`. Enable d2 the same way: `E_REF`. **Gate:** `E_REF` matches
   `R0`, and no merged row of `D_REF` lists d2 while every merged row of `E_REF` does. Otherwise abort (the
   references would not be reproducible).
2. **Sequential rapid series** (no-regression). Each request is sent as soon as the previous returns.
   - S-0: disable, enable, disable, enable, disable (ends 0). Settle. Pass: matches `D_REF`, d2 status 0.
   - S-1: enable, disable, enable, disable, enable (ends 1). Settle. Pass: matches `E_REF`, d2 status 1.
3. **Overlapping rounds** (opportunistic discriminator), 4 rounds from status 1. Each round sends a disable and an
   enable for d2 at the same moment (two concurrent requests from inside the api container). Settle. Read the final
   status; pass: the snapshot matches the reference of that status. Record per round: the commit outcome of each
   request, the api's publish lines for d2 in order, and the entries for d2 in the ingestor's claim lines. A round
   whose last processed d2 event differs from the final status is a discriminating observation; report whether one
   occurred. After the rounds, read d2's status **and** its source-chunk `available_int` (r1 F2: two unlocked toggles
   can leave them disagreeing even when both succeed). If the status is 0, or the two disagree, repair with a real
   disable then enable (settle, match `E_REF`). An abort anywhere in A6 restarts a stopped ingestor and logs d2's
   status and availability for a manual repair.
4. **A6b, induced mismatch** (the discriminator). It holds back nothing from the consumer except by stopping the
   ingestor, and it writes `document.status` by SQL, a writer the design names as not followed by an event (§2.5
   writer table), the way A3 broke the model by SQL.
   1. `docker stop -t 60` the ingestor (no active `ingestion_task` first). Disable d2 through the API (status 0,
      `doc_disabled(d2)` queued). SQL `UPDATE document SET status='1' WHERE id=d2` (`ROW_COUNT` 1). Gate: the backlog
      for W is exactly `doc_disabled(d2)`. Start the ingestor; settle.
      Pass: matches `E_REF` (d2 merged). The event-type rule would strip d2 and match `D_REF`.
   2. Ingestor down again. Disable d2 then enable d2 through the API (status 1 → 0 → 1; backlog `doc_disabled(d2)`,
      `doc_enabled(d2)`). SQL `status='0'` (`ROW_COUNT` 1). Start; settle. Pass: matches `D_REF` (d2 retracted). The
      event-type rule would merge d2.
   3. Restore: enable d2 through the API (status 0 → 1, store write, event); settle. Pass: matches `E_REF`, d2's
      source chunk `available_int` 1, status 1.
   The source chunk's `available_int` disagrees with the status between 4.1 and 4.3; that is the SQL injection's
   artifact and is not scored.
5. **Scan and end.** Stub run ended with 0 misses. Ingestor and api since T0: 0 panic, traceback, `byte drift`;
   every error-level line accounted for; 0 `inflight not empty after ack`; W `completed`/0, queues empty.

## A8 steps (a new document d5 in W, after A6)

0. Same preflight; the stub run stays `rc649a6` (or a fresh `rc649a8` with the same script). Upload d5 (Kestrel text,
   "copy 5"), recorded as `DOC_D5`.
1. **Calibration.** Two clean parses of d5. From inside the api container, time from the parse request to the
   ingestor's `Task <id> completed` line (log timestamps) and to the task's `update_time` at COMPLETED. Each clean
   parse also publishes `doc_completed(d5)`: that is the positive control for the grep in step 3, which must find
   exactly one per clean parse.
2. **Sweep**, at most 12 attempts. Each attempt runs one `docker exec` in the api container: parse request, `sleep X`,
   stop request (`POST /datasets/W/documents/stop`). X walks the last 700 ms of the calibrated duration in 100 ms
   steps, then repeats the band around any hit. After each attempt wait for the task to be terminal and W to settle.
3. **Classify each attempt** by the task's ingestor line and final status:
   - **U6 data point:** `Task <id> completed` and `ingestion_task.status=STOPPED`, **and** d5 holds compiled rows
     (`compile_kwd` set, `doc_id = d5`) after the attempt (r1 F1: the stager drops an event with no compiled
     variants, `ingestion_service.go:1646-1653`, and then the old code publishes nothing either; the re-parse cleanup
     deletes d5's compiled rows before the pipeline, so rows present afterwards were written by this attempt). Pass:
     no `published backlog entry … doc_completed` for d5 between the attempt start and the next attempt, and no
     claimed entry `doc_completed(d5)` from that attempt. Without compiled rows the attempt is "settle path
     exercised, not discriminating".
   - **Nack class** (r1 F3, SUSPECTED from code): the poll sees STOPPING during `completeTask`, `MarkCompleted` runs
     on a cancelled context, `Task <id> update status failed` (ERROR), the staged event is dropped, the message is
     nacked, and the redelivery settles STOPPED. Scored for no `doc_completed`, never a U6 data point; its ERROR lines
     are expected in the scan.
   - `cancelled during pipeline` or `Task <id> cancelled`, status STOPPED: "gate not exercised" (the base path), still
     checked for no `doc_completed`.
   - Status COMPLETED (the stop came too late; the API answers "Can't stop…"): exactly one `doc_completed(d5)`, a
     second positive control.
   If no attempt lands on the U6 path within the bound, A8 is reported as **not exercised at runtime**, with G1-G4 as
   its evidence.
4. **End.** One final clean parse of d5 (positive control); W `completed`/0; queues empty; scan as A6 step 5.

Review: Terra r1 (`../rc649_a6_a8_scenario_review_r1.md`), APPROVE WITH FIXES; F1-F3 folded above.

## Not covered here

- U5's corrective event (S10-S10g) needs a store-write failure during a toggle; no lab fault injector exists. It is
  not exercised; S10 pins are its evidence.
- The overlapping rounds may never produce a commit/publish inversion; A6b is the scored discriminator.
