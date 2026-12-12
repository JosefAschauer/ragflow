# RC-672 lab acceptance on S: scenario (U4b design §4 item 5)

Lead, 2026-12-12, lab session. Binary `5751b44e…` (U4b + RC-699) in api, ingestor and admin. The scenario note comes
before the script (handover 12k, Next 1).

## Facts that shape it (read this session)

- S (`KB_S`) holds doc-level structure products for s (`DOC_S`): 3 `entity` and 2 `relation` rows of kind `graph`,
  `scope_kwd=doc`. It holds no dataset-level rows, because s is disabled.
- The compile consumer runs `kcConcurrency` (default NumCPU) worker loops, polls every 2 s and also claims on a NATS
  notify (`consumer.go:121`, `:160-190`; `ingestion_service.go:547-559`). There is no debounce. A re-parse with a free
  worker therefore claims `D(s)` alone, usually before the parse publishes `C(s)`: that is the two-batch path, not
  RC-672. Saturating the workers is not practical.
- **The hold used here is a broken tenant default chat model (A3's SQL).** Every claim of a batch that needs the
  dataset-level deduper fails with "dataset-level LLM deduper unavailable", and its entries stay queued in order
  (A3, A5b). A batch that holds only retractions returns before the deduper factory (`consumer.go:873`), so it would
  not hold. The holder is therefore a completion of a second document, s2, that sits at the head of the queue.
- **Trap: the retraction block runs before the deduper factory** (`consumer.go:846-900`, factory `:915`). A held
  claim in which s's winner is `doc_deleted` (for example `[E(s2), D(s)]`) strips s and then fails. After that, even
  the unfixed binary ends correct, so the run would prove nothing. `D(s)` and `C(s)` must first be claimed together.
- **The window.** A failed batch does not release its lease. `SetError` writes only the message
  (`scheduler.go:616-634`), and `claimRow` and `findClaimableID` refuse a live lease (`:424-427`, `:869-871`). The
  scheduler stamps the lease end from `leaseTTL` (`scheduler.go:491`; 2 min, `service.go:127`), and the heartbeat can
  only extend it. The window end is therefore read from the row's `claim_expires_at` (step 2.4). The release claim
  comes on the next poll or sweep after the expiry. A publish inside the window is queued but not claimed.
- **Do not reach the cap.** At `claim_attempts` 3 the row goes `failed`, and `doc_deleted` re-arms a `failed` row
  (`rearmsFailed`, `scheduler.go:73-80`; A5b's immediate claim). The re-parse is therefore issued inside the window of
  the **first** failure.
- The structure merge is union-only (`writer.go:901`). Only a new parse that **drops** an old product tells the fixed
  binary from the unfixed one: the unfixed binary keeps s on the dropped rows. The re-parse runs on a stub script
  whose entity and relation replies for "Orvanta" omit `Tartu` and `located_in`. The script uses this one run
  (`r672v`) throughout: the setup parses only s2 and toggles s, so the Orvanta replies are used only by the
  re-parse, and the run is never swapped.

## Steps

0. **Preflight.** T0 = the script start, recorded in `res/r672/t0.txt`. The setup's claims hold no `doc_deleted`,
   so T0 is a strict start for gate 4.3. The ingestor is running; S is `completed`/0 with empty queues; no active `ingestion_task`; DB dump
   `ragflow_go.pre-r672-<ts>.sql.gz`. Begin the stub run `r672v`.
1. **Setup.**
   1. Upload s2 (`doc_zh.txt` from the RC-644 fixture) to S. Parse it and wait for the ack.
   2. Enable s and wait for the ack.
   3. Disable s2 and wait for the ack.
   4. **Control gate ("before"), hard.** Abort unless S's dataset rows hold `Tartu` with `source_doc_ids` [s] and a
      `located_in` relation with [s]. Also record `Orvanta Foundry` and `Lumen Pump`, `owns`, the `graph` marker, and
      the absence of s2 rows. Without this control, an "after" without `Tartu` proves nothing.
2. **Hold.**
   1. Break the tenant default chat model (A3's SQL; `ROW_COUNT` must be 1).
   2. Enable s2. Wait for the first `batch processing failed` line for S, from a claim that lists `doc_enabled(s2)`.
   3. **Restore the model at once** (read back equal). The hold is the live lease, not the broken model, so the parse
      never runs under the break.
   4. Gate: the row has a token set and `claim_expires_at` in the future. That timestamp is the window end (W_END).
      Abort if the lease is not live.
3. **Re-parse inside the window.**
   1. Re-parse s through `POST /datasets/S/chunks`.
   2. Wait until the parse has settled (s progress 1) and the S queues (backlog ∪ inflight) hold, in order,
      `doc_enabled(s2)`, `doc_deleted(s)`, `doc_completed(s)`. The bound is W_END − 5 s.
   3. Gate: S has no claim line between the failure and this point.
4. **Release.**
   1. The lease expires, and the next poll or sweep claims.
   2. Gate: one fold line (`claim_attempts` 1 on the fold line), and that claim line lists `doc_enabled(s2)`,
      `doc_deleted(s)` and `doc_completed(s)` in one batch. Its `claim_attempts` is 2, as on A2 (iii). The claim is
      acked.
   3. **Gate: no S claim between T0 and the ack lists `doc_deleted(s)` without `doc_completed(s)`.**
5. **Check ("after").**
   - Expected, matching the two-batch reference: entities `Orvanta Foundry` and `Lumen Pump` [s], `青松研究所` and
     `云帆水泵` [s2]; relations `owns` (Orvanta→Lumen) [s] and `owns` (青松→云帆) [s2]; the `graph` marker.
   - **No row with `Tartu` or `located_in`.** On the unfixed binary they would survive with [s].
   - s's doc-level rows are the new parse's: 2 entities, 1 relation.
6. **Scans.** Ingestor log since T0: no `panic|traceback|byte drift`. The S ERROR lines are only step 2's single hold
   failure. No `inflight not empty after ack`. Stub run: 0 misses.
7. **Restore.** Disable s2 (s2 is kept, as with S's fixture). End state: S `completed`/0 with s enabled.

## What S cannot show (rests on the integration pins)

Every S row has a single source, and the kind never changes.

- A multi-source row that keeps its other document rests on **B1** (and B10).
- Removal of the marker of a dropped kind rests on **B2**.

S shows the strip and the ghost delete of single-source rows in one D…C batch on the live binary, real Qdrant and
the real scheduler.

## Failure states

- `lease not live after the failure` (2.4): abort. Nothing is published yet, and the model is already restored.
- `D and C not in one claim` (the 4.2 or 4.3 gate fails, for example because the parse outlasted the window): record the
  claim lines. The run is then not RC-672 evidence; do not score it. **No repeat on this fixture:** once D(s) has been
  queued, s's doc-level rows are the Tartu-less parse, and any later D(s)-only claim strips on both binaries. A
  second attempt needs the S fixture restored from the step 0 dump and a fresh step 1.4 control. (A plain re-run of
  `r672.sh` aborts at 1.4, because the control no longer finds `Tartu` [s].) Review r1 F1.
- `parse failed` (s progress -1), or any bound passing once D(s) is queued: abort and record it. Not evidence, and no
  repeat (as above).
- Any step's wait bound passes: abort, recording the row, the queues and the log tail. The abort path restores the
  model if it is still broken.
