# Lab handover 2026-12-05 (w) → next lab session

Supersedes `handover_20261204v_lab_next.md`. Its open items carry forward unless settled below.

## Done since (v): register relay only (no lab code, no deploy)
- Prod fixes recorded: RC-459 (`78e44c1e5`, inv 311), RC-460 (`a493df5bb`, inv 312), RC-461 (`72fd31141`, inv 313,
  settled as a defect), RC-462 (`564fd9a15`, inv 314), RC-469 (`404f33dd4`, test only). RC-460/461 are not live until
  the executors restart, RC-462 until the API server restarts; prod has no restart authorisation.
- New entries, all lab **D** with call-path reach and Go twin checks: RC-462 to RC-468 (`clear_wiki` family), RC-469
  (prod test harness), RC-470 (GraphRAG graph replace), RC-471 (wiki REDUCE cache), RC-472 (rerun task-row order),
  RC-473 (artifact GC vision orphans), RC-474 (wiki incremental duplicates). Register commits `5f7d83491` to
  `aaa0698c4`. Every relay is acked to prod. Next free number: **RC-475**.
- RC-464 / RC-458: prod enumerated the `search` callers (prod `enumeration_rc464_search_callers.md`, unreviewed
  subagent output; 155 sites, 32 destructive on empty). The strict probe inside `QdrantConnection.search` is now
  **option (a) of RC-458's contract decision**, which needs the operator: under (a) prod chat errors for the whole
  of an outage (`Dealer.search` has no guard), and RC-472 is a further cost of (a).
- Lab answer to prod on (a), recorded under RC-464: on the query gateway a refusal already raises `GatewayRefused`
  (a `BaseException`, `canonical_query.py:67`, `:470-473`) and Go fails the response. Only backend failures change
  (empty → raise). Enrich and abstain search only admitted collections. Not enumerated: `search` callers on index
  mode's vendored insert path.

## Next (lab)
1. **Blocked:** the Phase 8 paid run for the 23 waits for the RC-389 re-vendor, which waits for RC-417. Prod will
   not start RC-417 until the operator or the lab asks. The operator was asked whether prod should take RC-417 next
   and has not answered. Prod's own queue: RC-463, then `enumeration_p1_rest.md`.
2. **Operator decisions pending:** RC-417 priority; RC-458 option (a); the P-PARSERS text-layer unit; the RC-430/432
   unit; the oracle user `t1-oracle@lab.invalid`; the migrator question.
3. **Re-vendor carries:** the RC-443 notes (CLOSURE_RESIDUE line, `raise_errors`, three digests), RC-442's
   `RedisDB.connection_params()`, and the prod fixes for RC-460/461/462/469.
4. **Reviews:** the next code or diff review goes to agy Neon, with sol in the same turn and a byte-identical brief.
   Prod appended its RC-459 and RC-460/461 Neon scores to `reference_agy_neon_headless_review.md`; re-read it first.

Facts: as in (t). Foreign change: the 4-line `AGENTS.md` change from another session, never staged.
