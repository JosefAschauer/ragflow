# Lab handover 2026-12-07n → next lab session

Supersedes `handover_20261207m_lab_next.md`. The following stay binding in full:
- the facts of 07m, 07l, 07k, 07j and 07i ("Facts settled from the prod port source");
- the binding facts of 07h, 07g, 07f, 07e, 07d, 07c, 07b, 07, 06o, 06n and 06m.

## Done this session

**U9 design written and reviewed** (worktree `/home/jo/rf/ragflow_go-prc267u0`, branch `prc267/go`):
- Record: `docs/develop/audits/prc267_go_plan_20261205/u9_design.md`, r2b at `c98933be5`.
- Neon r1 (`u9_design_neon_r1.md`, REVISE) and Neon r2 (`u9_design_neon_r2.md`, APPROVE WITH CHANGES) are both
  applied. The review closed at the two-round cap; r2b's own edits (pins and wording) are unreviewed.
- **Departures from PLAN D7 (C1-C5):**
  - C1: no stamped purge in the ingestor. `purgeDocumentAt` also deletes at every distinct `vision_generation` of the
    document's ledger and enrichment rows, and the 30 s sweep cleans a mismatched run. This closes D7's orphan gap.
  - C2: the task row first, then `knowledgebase` (L18).
  - C3: the dataset id comes from the locked task row.
  - C4: added cells for an absent task row, an absent `knowledgebase` row, and CREATED/SCHEDULED.
  - C5: the lost-compare-and-set cell is dropped.
- **Review changes on top:**
  - CREATED/SCHEDULED is `backoff.Permanent`, without `settleToTerminal`;
  - `markTerminalProgress` runs in the mismatch branch;
  - a nil-DB guard and the not-found mapping;
  - pins P1-P35 (P27b included), with the MySQL cells P12 and P23b.
- **RC-544 is taken** (§4): `RecordVisionSettingsAt`, a profile-row `FOR UPDATE` plus a generation compare. The refusal
  is a verdict, so it reaches `errors.Is(…, ErrSettingsChanged)` on the index path. The enrichment refusal is left
  unclassified, with the reason in §4.
- **RC-545's two-failure residual is not taken** (§5). Its trigger is prod's fix; U11 records it.
- **EXPLAIN on lab MySQL 8.4.5:** all three locking reads are `const` on `PRIMARY` (§9). The live lab schema has no
  `vision_generation` until U12, so P12 re-runs the real statements in the MySQL tier.

**Register** (main checkout, `spike/go-qdrant-rc1`):
- RC-551 (`439732856`, lab C): a parse settled to STOPPED at completion still gets the DONE log and its events. It
  is the design's O1.
- RC-552 (`525c4f8d0`, prod relay, lab D): unit-test collection in `ragflow_test` runs the `api.apps` init against
  prod Redis.

**Memory:** `reference_agy_neon_headless_review.md` has the worktree `.git` trap. Neon's `read_file` of a worktree's
`.git` is denied and the run ends empty; the fix is the diff as a scratchpad file plus `--add-dir` and `read_file`
rules. The working settings are in the lab scratchpad `333695324155/neon_settings_r2.json`. The prod session was told.

## Waiting on the operator

- The relay of the RC-545 amendment to prod (unchanged from 07l).

## Next (lab)

1. **Prod request (C3-F5b F5b-4, prod `c3f5b/compensation` `2fc8fa5e2`): two Go twin checks.** Report each as RC
   entries or as "no twin" by SendMessage.
   - (a) Go's re-parse and stop cleanup routes against prod's new compensation class. Prod now runs one locked
     transaction (rows → document → dataset) on a failed cleanup at W1-W7/S1/S2, ending B0-B3, instead of a stale
     DONE over half-deleted stores. Records: `spec_c3f5b_effective.md`, `plan_c3f5b_compensation.md` and the audit
     entry "2026-12-07 — C3-F5b / invariant 320", all on that prod branch (read-only).
   - (b) Does any Go transaction nest a savepoint around an insert whose 1213 a retry predicate must see? (prod D1:
     a 1213 was masked as 1305.)
   - Use the lab-reach rule (`feedback_lab_reach_is_call_path`). Prod probes are read-only and bounded, and never a
     bare `docker inspect`.
2. **U9 implementation:** one implementer agent in `/home/jo/rf/ragflow_go-prc267u0`, steps S1-S4 of `u9_design.md`
   §7, each its own commit, with pins first and every pin mutation-checked. Tests go through `build.sh` only, the MySQL
   cells through `--test-integration`.
   - The brief carries the design's §0 as its hard-facts block, the codegraph main-tree caveat, the no-Serena note
     and the `docker inspect` line.
   - Then the diff review: Neon, plus one astra pass on S2/S3 with §10's narrow question.
3. Then U10, then U12 → U11b → U11. U11's records include Q6, the A-B-A residual, U8's deferred smoke items, RC-545's
   residual and the §3.2 W4 residual.
4. **Pending from prod:** a commit for each of RC-535, RC-534's rename half, RC-543 and RC-545. When one arrives, set
   that entry's production status.

## Open risks carried

- Everything in 07l's "Open risks carried".
- The gate's W4 residual (§3.2): a stale run can complete or fail a replacement delivery's RUNNING row. It is
  pre-existing and the same as `MarkCompleted` today; excluding it needs a per-delivery fencing token.
