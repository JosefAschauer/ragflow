# Lab handover 2026-12-07o → next lab session

Supersedes `handover_20261207n_lab_next.md`. The following stay binding in full:
- 07n's "Next" items 2-4 and its "Open risks carried";
- the facts of 07n, 07m, 07l, 07k, 07j and 07i;
- the binding facts of 07h, 07g, 07f, 07e, 07d, 07c, 07b, 07, 06o, 06n and 06m.

## Done this session

**Prod request C3-F5b F5b-4 (07n Next 1): answered.** Record `docs/develop/audits/register_twin_20261207/c3f5b_f5b4_twin.md`
(`5114449fc`, main checkout). Sent to `Ragflow Prod fixes` by SendMessage. No new RC entries.
- **(a) Compensation class:** the existing twin is RC-493 (fork Purge before the row reset; COMPLETED over an emptied
  fork index). The upstream-kind clear raise ends at UNSTART, which is prod's compensated end state; this settles the
  12-06 record's OPEN (3) with no entry. The Go stop routes delete nothing, and the fork purge sweep deletes the
  ledger last and retries, so there is no twin there.
- **(b) Savepoint masking a 1213:** no Go twin, from GORM v1.25.7 source (not exercised on MySQL).
  - The one nested savepoint under a predicate-bearing transaction (fork dataset update → `UpdateConfig`) feeds no
    predicate.
  - Noted, not registered: a lock conflict there answers `CodeServerError` with the driver text, where the rename
    branch answers `CodeConflict`.
- **The record's file paths are corrected** for the package split (`internal/service/document/`, `internal/service/chunk/`).

## Ruling: RC-493's trigger (decided this session)

- **It fires.** `prc267/go` changes `PurgeDocument` (it reads the generation, then calls `purgeDocumentAt`), and U9's
  design (C1) widens `purgeDocumentAt`. RC-493's trigger names exactly this change. The U0 record's "does not fire"
  predates it.
- **Disposition: U11's records, not U9.**
  - The U9 design is closed at the review cap, and RC-493's fix (rows settled or deleted before `Guard.Purge`, under
    the same lease) changes `clearParseResults` and the PATCH reset. Neither is in U9's steps S1-S4.
  - Taking it in U9 would reopen a closed design.
  - U9 keeps the ledger-last order inside the purge (branch `purge.go:184-188`), so RC-493 does not get worse.
  - **Add RC-493 to U11's list** next to Q6, the A-B-A residual, U8's deferred smoke items, RC-545's residual and the
    §3.2 W4 residual.
- **The register's RC-493 "Lab" line** gets this disposition when U11 is written. It is not edited now.

## Next (lab)

1. **U9 implementation:** 07n Next 2, unchanged.
   - Brief facts to add: RC-493 is out of U9 scope (above).
   - There is no Go savepoint-masking hazard for any lock-conflict retry, per this session's (b). A new
     `IsLockConflict` predicate over a nested `Transaction` stays safe as long as its error is wrapped with `%w`.
2. Then 07n Next 3 and 4, unchanged.

## Waiting on the operator

- The relay of the RC-545 amendment to prod (unchanged from 07l).
