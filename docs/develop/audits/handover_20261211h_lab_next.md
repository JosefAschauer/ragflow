# Handover 2026-12-11h (lab session): RC-644 accepted; RC-649 design review r2 returned (REVISE, narrow)

This handover supersedes 11g. Everything in 10l's "Carried (binding)" section and 10t's open caveats still holds.
The next free register number is **RC-662**.

## Budget rules (unchanged)

- **LIMIT RULE, standing:** the 5-hour window never passes 99.5 % used, counting running agents. The weekly window may
  reach its limit, but not before midnight. Keep the auto-handover.
- **Temporary, until the Fable reset ~2026-12-12 06Z:** at most ~2 live Fable agents. Implementation runs on Opus or
  Sonnet. Weekly was ~76 % at 11:15Z.

## State

- **Main checkout:** `spike/go-qdrant-rc1`, tip at this file's commit.
  - `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`.
  - `AGENTS.md` belongs to the operator: leave it unstaged.
- **Lab binary:** `214c2c5d6b96108a` (RC-644) in api, ingestor and admin, unchanged this session.
- The worktree `/home/jo/rf/ragflow_go-rc644` (branch `rc644/qdrant-structure`, fully merged) is no longer needed. It
  can be removed: `git worktree remove`, then delete the branch.
- Lab data after the run:
  - The throwaway datasets, canvases and groups are deleted (the groups are soft-deleted, status 0). The stub run
    `rc644acc` is ended.
  - The scheduler has 0 backlog and 0 inflight rows. That is a clean base for RC-649 U0.
  - Idle `knowledge_compile_docs` rows of deleted datasets remain. They are already registered as dataset-delete
    orphans.

## Done this session

- **RC-644 §4 acceptance: PASS** (`audits/rc644_acceptance_20261211/README.md`, commit `40c747f4f8`).
  - Steps 1-4 pass.
  - The keyword cases K1-K8 pass on both routes, including the Chinese-KB cell. Its limit: both analyzers segment
    CJK, so the cell shows that the query was tokenized, not which analyzer did it.
  - RC-648 passes at runtime.
  - **RC-644, RC-648 and G2 are FIXED (DONE in the lab).** The tally is not counted.
  - New C entries: RC-659 (wiki MAP rows orphaned on document delete), RC-660 (a no-match structure search says "compiler not
    configured" and hides the selector) and RC-661 (the dataset route returns the template id as `template_name`).
  - **RC-645 re-check:** no stale graph. The handler drops the empty shells, so the hook state is not reached on
    this route. It stays C, with a new trigger.
  - Reusable fixture recipe for compiles driven by the chat stub, with a structure group on one canvas: `build.sh` +
    `stub_script.json` there.
- **RC-649 design review sol r2, the final round:** `audits/rc649_design_review_sol_r2.md` (committed). Verdict:
  **REVISE, narrowly.** The reviewer subagent checked every finding against the code; **the lead has not verified
  them yet.**
  - **R2-1, MAJOR (U1 step 0 / A9):** the dirty-revision bump runs once, before the scan. `claimWikiDirty`
    (`wiki_dirty.go:185-208`) has no parse-state condition, so a dirty row claimed after the bump:
    - still loads the old source chunks;
    - passes the revision check (`knowledge_compiler_wiring.go:440-447`);
    - inserts its rows after the verify pass.

    The barrier must hold until the source chunks are gone, and the last verify must run after the last bump. As
    written, OQ12's reason for option (a) does not hold. D15 (an out-of-order `doc_completed`) stays open.
  - **R2-2, MAJOR (U5 / A10):** the corrective status event is lost in the failure that triggers it. The revert
    fires on a store write failure, and the corrective publish then looks up variants on the same failing
    `s.docEngine` (`knowledge_compile_status.go:37-43,59-74`), logs, and returns. Fix: resolve the variants before
    the first store write, and publish on a detached, bounded context. Add S10 cells for both.
  - MINOR:
    - R2-3: a cancel during `Ack` is not covered by U3's give-back rule.
    - R2-4: K5 cell a needs its hold point after the last fenced write, and it does not kill the "token read before
      the lock" mutant.
    - R2-5: the U0 harness should use `engine.NewQdrantEngineForIntegration` plus `InstallForIntegration`.
      `tryClaimAndProcess` is unexported.
    - R2-6: A2's log-order criterion gives false fails.
    - R2-7: U6's G1 is GUARD as written.
    - R2-8: Base-column corrections (R8, O13, G1, T7; tighter fixtures for O9, K1/K2 and R2).
    - R2-9: P0 and S8 use two real services under `integration`; record it.
  - Q1: CLOSED F1/F3/F4/F5/F10; PARTIAL F2/F6/F7/F8/F9. Writer lists: complete for the swept sites; D13 stays open.
  - **U0 and U8 depend on no r2 finding and can start.**

## Next, in order

1. **Fold RC-649 r2** into `audits/rc649_fix_design_20261211.md`. There is no round 3 by default.
   - Lead-verify R2-1 and R2-2 against the code before folding. Read `wiki_dirty.go:185-251`,
     `knowledge_compiler_wiring.go:420-452`, `knowledge_compile_status.go:37-110`,
     `document_dataset_update.go:113-178` and `document_parse.go:1075-1108`.
   - Then redesign U1 step 0 (a barrier held until the source delete, with the final verify after the final bump)
     and U5's corrective event (variants resolved early, detached bounded publish).
   - Spot-check the r1 BLOCKER/MAJOR folds while you are in those sections (11g carried this).
   - Fold the MINOR items as text and pin edits.
   - Register the candidates C1-C4 from the design's last section (C5 is closed by U5), plus anything R2 adds
     (C1, C3 and U7's best-effort publishes are pre-existing).
   - The R2-1/R2-2 redesigns are mechanism changes that no reviewer will see. **Put that to the operator** together
     with the OQs: merge with the recorded gap, or authorise one narrow round 3 on those two sections only.
2. **Put OQ1-OQ13 to the operator** (§3 table, with recommendations), adjusted by the R2-1 change to OQ12. Read §1
   and the §2 "blocked" marks for what each blocks.
3. **RC-649 build:** U0 first (it must be red on the current main). Then U8, then the rest by dependency (U0 →
   U1/U2; U8 → U1; U2 → U3; U2/U3 → U4; U5 and U6 independent; U7 blocked on OQ11). Use one long-lived implementer
   in `/home/jo/rf/ragflow_go-rc649` (`codegraph init` first). U0 and U8 may start before the operator answers.
4. **RC-650:** the shape X design, after RC-649's design.
5. Carried: the corner gold set (C4 in 10l), the E24 write-path design, and 10l's unrelated findings.
