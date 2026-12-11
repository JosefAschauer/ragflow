# Handover 2026-12-11c (lab session): WP17 PLAN exhausted; RC-641 traced

This handover supersedes 11b. Every item in 10l's "Carried (binding)" section still holds, and so do 10t's open
caveats. The next free register number is still **RC-648**.

## State

- **Main checkout:** `spike/go-qdrant-rc1`; the tip is this file's commit.
  - RC-641 commits: `2043aa7b5d` (trace record, sol r1 review copy, register line) and `46c8ae21ed` (follow-up).
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged).
  - `AGENTS.md` belongs to the operator: leave it unstaged.
- **Lab app:** unchanged since 11b. Binary `b781929f…`, web `dist-f9fbdd678`.
- **Leftovers from 11b, still deletable:**
  - the worktree `/home/jo/rf/ragflow_go-u9`;
  - `build-wp17/u9-work` and `u9fix-work`.

## Done this session

- **The WP17 PLAN is exhausted.** Every unit row in `PLAN.md` §7 (U0-U15) is done or folded. §8 and §9 hold no
  open unit.
  - The evidence that the deferred checks are recorded is the U13 checklist
    (`inputs/u13/checklist.md`): F11 PARTIAL on the known RC-583 native reds, F7 under RC-625.
  - Still UNVERIFIED: U7's sync path (no syncer in the lab) and U8's runtime compile (RC-644).
  - Also UNVERIFIED: `TestSingleProcessStartupAndShutdown` skips (10l).
- **RC-641 traced:** `audits/rc641_store_get_trace_20261211.md`; the review copy is `audits/rc641_review_sol_r1.md`.
  - Lab stays **D**. Every chain of the vendored `_store_get` ends at a vendored route, the vendored executor or
    server `main`, or a canonical guard. The only other runner is the Gate V oracle compose, on throwaway stores.
  - The Go twin `NavService` (`internal/service/nlp/datasetnav.go`) returns every store-read error.
  - Sol r1 came back REVISE with the conclusion held; F1-F7 are folded.
  - §4 (the Go twin) is a lead read that no reviewer has checked.
  - Not read: whether an engine's `Search` turns a missing collection into empty rows.

## Next, in order

1. **RC-644 as a proposed fix unit** (lab Go: every dataset-structure compile fails at the Qdrant gate). Not started.
   It is what keeps U8's runtime compile UNVERIFIED. Propose it with an enumeration first; class rules in
   `feedback_fix_all_branch_bugs.md` (a C entry needs a work order before a fix unit).
2. **Operator items:** the corner gold set (C4 in 10l) and the E24 write-path design.
3. **10l's "Unrelated findings to schedule"** (small doc and config drifts), each as its own small unit.
4. **Register:**
   - RC-639, RC-640, RC-644, RC-645 and RC-646 are C, with no fix unit.
   - RC-647 is D.
