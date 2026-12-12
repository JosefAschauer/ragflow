# RC-649 U3 implementer brief (lead, 2026-12-11, session 11o)

U3 is built in three committed stages, so a cutoff costs at most one stage. This brief covers **U3a** and **U3b**.
**U3c** (status service and web, T21-T22) gets its own brief once U3b is merged. It has a different gate: jest, then
vite build, then a bundle load with zero page errors (`web/AGENTS.md`, memory `feedback_web_unit_needs_bundle_load`).
The T22 premise was read by the lead on 2026-12-12 at `6bef17d1a0`, and the design's RED holds:

- `useFetchTraceInfo`'s `refetchInterval` (`web/src/hooks/use-dataset-generate.ts:87-95`) polls only `pending` and
  `running`. A `failed` row is not polled.
- `useGenerateStatus` (`:208-221`) returns Failed whenever `compilationError` is set, before it looks at the state.
  `running` / `pending` return Running, `completed` returns Completed, and anything else, `failed` without an error
  included, falls to Start.
- Under OQ4 (a) the fix must:
  - map `failed` to Failed whether or not an error is set;
  - map `running` with an error to Running;
  - poll `failed` slowly.

**Deploy note.** U3a has `claimRow` keep `error_msg` across retries. Until U3c lands, a dataset on attempt 2 or 3
shows Failed in the UI while its state is `running`. A dataset that has gone `failed` without an error shows Start.
Do not deploy U3a/U3b to the lab without U3c.

## Hard facts (verified by the lead in session 11o)

- Every hard fact in `rc649_u1_implementer_brief.md` "Hard facts" applies here: runner, MySQL and qdrant-go recipe
  (never localhost:6333), mutant overlays, evidence rules, staging rules, and the repository rules. The deltas follow.
- Worktree `/home/jo/rf/ragflow_go-rc649`, branch `rc649/build`. It is at `4c4c9ee052`, which is already merged into
  `spike/go-qdrant-rc1` (`037080610c`). First, fast-forward the branch to the main checkout's tip
  (`git merge --ff-only spike/go-qdrant-rc1` inside the worktree; main is ahead by docs-only commits). Then run
  `codegraph sync`.
- The merged tree contains U0, U8, U2 and U1:
  - `foldInflightToHead` is at `scheduler.go:225`;
  - `reclaimOne` is gone (W5 removed);
  - `publishEntry` is at `:277`, `claimRow` at `:368`, and the fake `publishEntry` at `:840`.
- The design cites lines on base `def92a9830`. Re-read every cited site on the tip before you edit.
- Design: `/home/jo/rf/ragflow_go/docs/develop/audits/rc649_fix_design_20261211.md` §2.3, lines 442-546. That covers
  the mechanism items 1-10, the writer table W1-W14 and pins T1-T25. Decisions that bind U3, from the A/OQ rows at
  lines 150-160 and 720-765:
  - A3 (OQ5): N = 3, counted at claim, one budget per dataset row.
  - A5 / OQ8 (b): only `doc_deleted`, `doc_enabled`, `doc_disabled` and the retry endpoint re-arm a failed dataset.
    `doc_completed` appends and does not re-arm.
- U2 left one pin to U3: **O13b** (design §2.2; U2 review r1 F2, `rc649_u2_diff_review_r1.md:24`). Build it in U3a.
- T23 runs on a throwaway MySQL schema created by the test, never on the lab app schema.

## Impact first (the report needs an "Impact checked" section)

Before you edit, run `codegraph callers` on each of `publishEntry`, `claimRow`, `Ack`, `CancelInflight`,
`EndRestoreLease`, `BeginRestoreLease`, `SetError`, `findClaimableID` and `processClaim`. Also run Serena
`find_referencing_symbols` on the `Claimer` interface and on `FakeScheduler`.

- U1 added `doc_deleted` publishers (document delete fence, `RemoveDocumentKeepFile`) after W1-W14 was written.
  List every `doc_deleted` / `doc_enabled` / `doc_disabled` / `doc_completed` publisher on the tip. Confirm the
  re-arm rule applies to each by event type alone.
- List every whole-row `Save` of a `KnowledgeCompileDataset` on the tip. T3 must cover each one.
- If a new writer of `state` or of `claim_attempts` turns up that is not in W1-W14, **stop and report it** (fixed
  shape below). Do not extend the guard on your own.

## Stage U3a: schema, migration, scheduler (one commit, or a few small ones)

Design §2.3 items 1-5, 7 and 8:

- the column and the `failed` constant;
- the claim cap and terminal transition, with `claimRow` no longer clearing `error_msg`;
- the `Ack` reset on success only;
- `findClaimableID` excluding `failed`;
- the re-arm in `publishEntry` by event type;
- `CancelInflight` and `EndRestoreLease` keep `failed`;
- the `MigrateForkSteps` step with its `ForkStepsReady` check;
- the `database_change_log.md` entry (item 8);
- every `FakeScheduler` twin (W14).

**Retry endpoint (W12).** The design fixes its behaviour: under the row lock, `failed` → `pending`, attempts 0,
notify. It does not fix the route or the auth.

- Assumption (stated, reversible): `POST /api/v1/datasets/:dataset_id/compilation/retry`, registered in the same
  router group as `GET /:dataset_id/compilation/status` (`internal/router/router.go:395`).
- Gate: the same dataset access check the nearest dataset-write route uses. Find it, copy it, and name it in your
  report.
- A non-failed row returns success with no change.
- Add no other mechanism. Anything beyond this is a design change: stop and report it.

Pins: T1-T14, T20, T23, T24, T25, and O13b. T4, T10 and T23 run on the MySQL tier; the rest are sqlite + fake. T24
runs the listed rows against both implementations through one helper. Kill every mutant in the design's Mutant
column.

Gate: the knowledge_compile unit tier and the MySQL tier, both green; `internal/dao` too for the migration step.

## Stage U3b: consumer exits (separate commit)

This is design §2.3 item 6: the `classifyExit` pure function, evaluated at the `select` exit and again after a failed
`Ack` with `ctx.Err()` read after it returns. Also:

- `ReleaseClaim` as an optional interface asserted on the scheduler. `Claimer` does not change, and
  `recordingClaimer` in `restore_lock_test.go` must still compile.
- The 5 s detached release on shutdown.
- The new `SetError("ack failed: …")`.

Pins: T15, T16, T16b, T16c (200 iterations), T16d, T17, T18, T19.

**The lock/retry question** goes into the U3 diff review brief; this note is so you build toward it. Every new write
must happen under the dataset row lock or carry a token check, as the W-table says. No path may refund or charge an
attempt for a claim it does not own. Answer it for each exit row in your report.

## Recorded gaps U3 does not close (do not fix; the reviewer must not re-find them as U3 defects)

- **RC-670, RC-671** (document delete with an empty or late variant snapshot; retry after `DELETE-BUMP2-FAILED`).
  Closing option registered: re-resolve variants after B1 and B2.
- **RC-672** (`consumer.go:620-660` on the tip: a `doc_completed` after a `doc_deleted` in one batch wins, so strip
  and structure-ghost cleanup do not run for that document).
  - U3 does not touch the coalescing block.
  - U2's fold and U3's bounded retries make same-batch delete-then-complete somewhat more frequent.
  - U1's re-parse already deletes the document's compiled rows publisher-side.
  - The wiki contribution's fate is still untraced. The lead traces it before U4, the other consumer unit, and
    decides there whether it folds into U4 or stays its own unit.
- RC-673 (file delete dataset gate) is unrelated to U3.

## Report shape

Commits with ids, the pin × mutant table, `-v` PASS/FAIL lines of anchored test names per tier, "Impact checked", and
the retry-endpoint gate you copied.

Report any failure in the fixed shape UNIT, VERDICT, REASON, EVIDENCE (file:line or command output), SCOPE. Never
push or merge.
