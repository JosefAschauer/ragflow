# Lab handover 2026-12-04 (g) → next lab session

Supersedes `handover_20261204f_lab_next.md`; its notes section (probe route) still applies. The runtime is
unchanged (binary `20682f60`, sidecar `a481822de`, manifest md5 `3fd4c018`, web `dist-6e07737a9`). This was a docs and
register session, with code reads only.

## Done since (f)
- **Item 2b, the RC-429/430 lab reach trace: done.** Commit `bf02acc36`; record in
  `audits/rc429_430_reach_20261204/` (README, the caller table, and `review_sol_r1.md`: sol APPROVE WITH CHANGES, all
  findings applied).
  - **RC-429 lab C → D.** The basis is the forkindex gateway guards:
    - `overwrite_payload` is `PUT …/points/payload`, which no route admits;
    - upserts are scoped to the attempt;
    - no canonical mode reaches any vendored `update`.
  - **RC-430 stays C, provisional, with a named lab residual.**
    - A fork insert reads the document status per insert. Go's status toggles (`BatchUpdateDocumentStatus`,
      `updateDocumentStatusOnly`) take no run lease. Nothing re-applies availability after the attempt.
    - Fix shape: the Go-native `stampDocumentAvailability` re-read (`pipeline_executor.go:646-658`). Either re-apply
      at range completion, or have the toggle take the lease.
  - **New RC-431 (C):** the fork insert's upsert retry can briefly undo a `RemoveChunks` delete issued during a parse.
  - **New RC-432 (C, provisional):** `deleteDataset` leases a document-id snapshot, and its vision drop precedes the
    late-document recheck.
  - Prod was told about these (the RC-430 twin, the wider RC-429 reach through dataset_nav `get()` rows, and the
    RC-431 twin).

## Next (lab)
1. Unchanged: wait for prod's RC-417 fix, then one re-vendor pass with RC-410 (A) and RC-389, then trace RC-417's
   reach into the vision frame.
2. Optional, the operator's call: a P-PARSERS Go text-layer unit for RC-418, RC-424 and RC-428 (see (f)).
3. Optional, the operator's call: a small availability unit for RC-430's residual. Decide whether it is A for go-live
   (leakage of disabled documents). RC-432 could ride along (move the vision drop after the recheck).
4. Register housekeeping (sol F6 from (d)): the recount is 434 records against the tally's 400. This is not a fix
   loop.
5. The remaining items of (c): the oracle user, T3, Phase 8 (cost estimate first), and the later list.
