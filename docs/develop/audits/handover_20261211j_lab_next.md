# Handover 2026-12-11j (lab session): RC-649 round 3 folded, U0/U8/U2 built; next: U2 diff review, then U1

This handover supersedes 11i. Everything in 10l's "Carried (binding)" section and 10t's open caveats still holds.
The next free register number is **RC-668**.

## Budget rules (unchanged from 11i)

- **LIMIT RULE, standing:** the 5-hour window never passes 99.5 % used, counting running agents. The weekly window may
  reach its limit, but not before midnight. Keep the auto-handover.
- **Temporary, until the Fable reset ~2026-12-12 06Z:** at most ~2 live Fable agents. Implementation runs on Opus or
  Sonnet. Weekly was ~78 % at the end of this session.
- **Reviewer route:** Neon is out of quota until about 2026-12-12 23:00Z. Until then: one `gpt-6.2-sol` run per review
  (`codex-code-reviewer`, TIER regular), with the lock/retry question folded into the brief.

## State

- **Main checkout:** `spike/go-qdrant-rc1`, tip at this file's commit.
  - `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged).
  - `AGENTS.md` belongs to the operator: leave it unstaged.
- **Build worktree:** `/home/jo/rf/ragflow_go-rc649`, branch `rc649/build` (base def92a9830). It has its own CodeGraph
  index. A `.serena/` directory appeared there: never stage it. Nothing is pushed or merged.
  - 593be807c6 U0: P0a, P0b and P0c were red on base, on their named assertions.
  - 8cbcbbd398 U8: notify after a committed append; pins N1a-c.
  - 93853ee221 U2: head fold, `ErrAckIncomplete`, dead `publish` removed; pins O1-O13, FOLD-ABORT, and 17 mutants,
    all killed.
  - 35a4b9dc77: fold of the U0+U8 diff review (sol r1, SHIP WITH FIXES, 5 MINOR). Its F1 fix changed production code:
    `SetScheduler` now also sets or clears `defaultClaimer`.
  - P0 status after U2: P0a and P0b PASS. P0c FAILS only on (ii), the row-id set, as expected until U1. The P0 re-run
    after the fold commit is UNVERIFIED (that commit changed comments only).
  - The two-service P0 run recipe is in the P0 test header: `wp17run.sh mysql` plus
    `BUILDER_EXTRA="-e U7IT_QDRANT_URL=http://<qdrant-go IP>:6333 -e U7IT_RUN=<id>"`. Only `-v` `--- PASS`/`--- FAIL`
    lines count as evidence.
- **Lab binary:** unchanged (`214c2c5d6b96108a`, RC-644). The §4 pre-deploy queue check has not been run.
- The rc644 worktree and branch are removed.
- The implementer agent of this session ends with the session. Start a new one for the next units, with the same brief
  shape: hard facts, the runner, the mutant overlay, staging named files only.

## Done this session

- **Round 3** (`audits/rc649_design_review_r3.md`, sol): 3 MAJOR and 9 MINOR. The lead fold r3 is in design commits
  817081f71c and ca8adc36ff:
  - F1 fix: an owner check at the dirty product write, with its writer list.
  - New pins R8h and R8i; new failure state `SOURCES-REMAIN`; the bumps get a 15 s deadline.
  - R8g moved to `kc`, and the R8 fixture was fixed (a `running` row under the request's owner).
  - D4 closed, with the run evidence.
  - Following the advisor, the OQ16 facts were read: `PublishEnabled` and `PublishDisabled` do not drop an event with
    no variants; only `PublishDeleted` drops one.
- **Operator decision (2026-12-11), commit 064036da18:**
  - OQ15 (a): U1 proceeds; its diff review carries the owner check, the source verify and the bump deadlines.
  - OQ16 (a): U5 routes the enable-path merge by the variants of the loaded products. Before building, U5's
    implementer reads `kc/reader.go`'s load and the use of `completed[].Variants` in `processBatch` to the end. If the
    premise fails, U5 stops and comes back as a design question.
- **Register:**
  - RC-667 (prod relay: Qdrant delete raises on a missing collection; lab C) was added and answered to prod.
  - The RC-649 entry records r3, the build and the decisions.
  - RC-663's revision-reuse wording is updated.

## Next, in order

1. **U2 diff review** (sol, TIER regular): `git -C /home/jo/rf/ragflow_go-rc649 diff 8cbcbbd398..35a4b9dc77`.
   - Questions: lock and retry around the fold inside `claimRow`, `CancelInflight` and `BeginRestoreLease` (FOLD-ABORT
     and rollback). Is `findClaimableID`'s candidate change starvation-free? Does `Ack`'s rollback on
     `ErrAckIncomplete` hold?
   - Also review the `SetScheduler` claimer change (35a4b9dc77) and its writers (`service.go:127`, `:163`), and the
     O9 real-row-lock harness.
   - Impact check first. Findings go to `audits/rc649_u2_diff_review_r1.md`.
2. **U1** (OQ15 (a)), with design §2.1 as folded in r3. Then U3 and U4 (both carry the lock/retry question), U6,
   and U5 (OQ16 (a), premise read first). U7 stays blocked (OQ11). Each unit gets a diff review on the route above.
3. Before any lab deploy: design §4's queue check and `--migrate` steps.
4. **RC-650:** the shape X design, once RC-649 is built.
5. Carried: the corner gold set (C4 in 10l), the E24 write-path design, and 10l's unrelated findings.
