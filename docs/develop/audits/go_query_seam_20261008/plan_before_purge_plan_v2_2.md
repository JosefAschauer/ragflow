# Plan-before-purge v2.2: decisions after the v2.1 review (2026-10-09)

Amends `plan_before_purge_plan_v2.md` + `plan_before_purge_plan_v2_1.md` for the nine findings of
`review_plan_before_purge_v2_1.md` (SHIP WITH FIXES; Codex DO NOT SHIP). The review approves A1, A2, A3, A5, A9, A10
and A11 for steps 1-3 as written; #1, #5, #6 and Q2 must be settled before step 3b. These decisions follow the
reviewer's recommendations (operator instruction 2026-10-09: "use best practices"). The implementation diff is
reviewed by `codex-code-reviewer` as §7 step 5 requires; no further plan round.

## Open questions

- **Q1 (A1 scope): lease before the transition for every status.** The narrow variant (CREATED/SCHEDULED only)
  reopens the FAILED→CREATED race through the re-read in `TransitionTaskToRunning`. Findings #2 and #4 are recorded
  in L24 (below).
- **Q2 (A4 hash invalidation): the pre-purge hook replaces A4's step 2b.** `content_hash` is set to NULL inside the
  clear, after the RUNNING/STOPPING refusal, the guard and the admission, immediately before `forkGuard.Purge()` /
  `SupersedeUnstartedTask`. Without `auto_parse` there is no clear: the publish write itself sets NULL. A refusal or
  a busy lease therefore changes nothing (the refusal pin asserts H0 again); N1 and the post-publish reversion stay
  closed. 2b's write before the RUNNING refusal (`document_parse.go:145`) is dropped.
- **Q3 (A7 retirement point): "after the publish write" stays, gated by #1's reference check.** Crash orphans stay
  recorded (A7).

## Findings

| # | Decision |
|---|---|
| 1 | Before removing a superseded key K, refuse the removal (keep K, record an orphan) when any `document` row or any `file` row anywhere has `location = K` (indexed point lookups, no bucket listing). Covers OSS with a configured bucket, where `resolveBucketAndPath` drops the dataset id. Record the race with a concurrent `convertFiles` in L32. Pin: two datasets sharing one physical key; K survives. |
| 2 | Correct A1.1's sentence (each later redelivery is counted); extend L24's MaxDeliver deviation to CREATED, SCHEDULED and STOPPING deliveries that meet a held lease. No code change. |
| 3 | Record in L32: with both an id-keyed and a legacy fingerprint row, `Resolve` falls back to the new id's value when the legacy row is `""`; Go's own resolver never creates both. No upstream change. |
| 4 | State in A1.1 and L24: the fork-profile read now runs before the transition for every status; a read error nacks a non-fork terminal or STOPPING delivery (today acked/finalized). Pin sub-case. |
| 5 | The insert path writes NULL explicitly in its location write (not `ContentHash = nil` before `Create`, which GORM's `default:''` turns into `''`); the pin asserts `content_hash IS NULL`. Correct the caller count of `newDatasetDocument` (three other callers). |
| 6 | v2's step list gets "4b retire (on success or failure)" before step 5 commit; the end-state table splits rows by `auto_parse`, adds the `addFileFromKB` rollback, the crash row's precondition (file row updated) and the failed `ensureRunIdentity` rollback (task stays CREATED). |
| 7 | Move the two never-failing mutation pairings to the post-publish failure pins. |
| 8 | A non-`BoundaryError` exception from `admission()`/`toc_requested()` for one document is answered per document as `invalid:"admission_error"` (fixed code, no message echo), as `canonical_validate.py:331-340` does; pinned on both sides. |
| 9 | A8: both the in-memory overlay and the persisted `apply_kb` merge target the record `planConfigs` reads (`runner.go:225-238`), not `document.parser_config`; the F-e pin asserts it. |
