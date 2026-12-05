# Lab handover 2026-12-05 (z3) → next lab session

Supersedes `handover_20261205z2_lab_next.md`. Its open items carry forward unless settled below.

## Done this session (docs and register only; no Go, vendor or manifest change, no deploy)

- **P-RC267 plan: third review round, operator's choice.**
  - The operator chose a Neon round beyond the cap.
  - Neon (agy `gemini-4-neon-high`, default mode + read-only allowlist, about 9 min, tree unchanged) answered
    **APPROVE WITH CHANGES**: F1 High, F2-F4 Medium, F5-F7 Low.
  - The lead re-read every finding and its sub-claims; all held.
  - r3c applies them (`aef18a287`, addendum `4c56bdab7`). Record: `prc267_go_plan_20261205/neon_r3_findings.md`;
    PLAN.md §7, "Neon r3".
  - The main r3c changes:
    - D7's DONE gate is now `IngestionTaskService.MarkCompletedIfGeneration(ctx, taskID, kbID, stamp)`. It owns its
      transaction (the `stopUnstartedTask` pattern), emits after the commit and locks the `knowledgebase` row first.
      A **status × generation table** gives the write, return, event, Ack/Nack and stamped purge per cell.
      STOPPING settles STOPPED, and the user's stop wins.
    - The stamp travels in a `pendingVisionStamp` slot, not a `runDocumentTask` signature change (63 test refs). The
      fork path errors when it has no stamp.
    - The stamped purge runs **before** `markFailed`, whatever `markFailed` does next, under the delivery's run lease
      (`ingestion_service.go:587-597`, `:651`).
    - RC-377's PageRank port is **fork-route-only**: the shared `updateDatasetPagerankChunks` and the upstream
      `UpdateDataset` are unchanged, and a pin covers that.
    - U3 names the backfill and its pins; D2 says "no generation read"; D3 adds the parse run as a G2 writer.
    - The `get_vision_generations` contract (omit absent, drop empty) and its pin move to U4. U12 needs U0-U10.
  - **r3c's own text is unreviewed.** §7 lists what the diff review must check (the status table and the lock-order
    survey, the slot clears, the fork-route-only port).
- **Register (`6820c7e79`, sol r1 REVISE applied before the commit):** RC-480 to RC-495, from prod's C3 and C3-F5
  relays and two lab twin audits (`audits/register_c3_relay_20261205/`).
  - **RC-489 (F45) is A, provisional.** In canonical enrich, a probe whose error is swallowed empties the GROUP load,
    and the unconditional GC then deletes every GROUP point of the document. The run reports done and is never
    re-enriched.
    - Fix route: re-vendor prod's C3-F5 U4 before go-live enrichment. That becomes B in whichever re-vendor package
      takes it. Prod has been asked to say when U4 merges.
  - **New lab-Go entries:**
    - RC-493: the fork reset purges the stores before it deletes the task rows, so a row-reset failure leaves
      COMPLETED over an empty index. **C.**
    - RC-494: NATS `MaxDeliver: 16` exhaustion leaves a task stuck RUNNING or STOPPING with no reconciler. **C,
      provisional.**
    - RC-495: storage `ObjExist` swallows, log-only blob removes, hidden rows deleted before the image scan, and
      `RemoveChunks` image leaks. **C, Low.**
  - Prod's C3 Go-twin claim was refuted: the Go reset deletes its rows. Prod was told, with the RC numbers.
  - RC-472 and RC-458 were widened in place. **Next free number: RC-496.**
  - Unrelated, not registered: `TaskDAO.DeleteIngestionTasksByDocIDs` (`dao/task.go:98-105`) has test callers only,
    so it is a deletion candidate.

## Next (lab)

1. **Operator: approve P-RC267 r3c**, or ask for a sol pass on the r3b→r3c delta. The cap is long past; it is the
   operator's call. R2 and the implementer wait on it.
2. **R1:** still blocked. Prod RC-417 (`8188b2d27`) is on `rc417/sideways-detector`, not in prod main (checked
   2026-12-05). Prod will message the merge.
3. **RC-489:** when prod reports C3-F5 U4 merged, plan the re-vendor unit (or attach it to R2). Go-live enrichment
   waits on it.
4. Unchanged from z2: U0 in `/home/jo/rf/ragflow_go-prc267` after approval and R1; one long-lived implementer;
   the diff review (agy Neon + sol on a byte-identical brief, then astra on U7/U8/U9); the Phase 8 paid run only with
   the operator's OK.

## Facts and caveats

- The foreign 4-line `AGENTS.md` change is still unstaged and untouched.
- The register's state tally table is still stale (last updated at RC-444/445). The new entries are listed in the
  "registered after the pass" block, the A list and the trigger list.
- Neon trial data point (for `reference_agy_neon_headless_review.md`): plan r3, 7/7 valid. Unique finds: the
  cross-package emitter (implementability), the shared PageRank helper, and the stale U12 dependency. Not yet added to
  that memory file.
