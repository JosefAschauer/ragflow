# Handover 2026-12-11i (lab session): RC-649 r2 folded, operator decided; next: narrow round 3 + U0/U8 build

This handover supersedes 11h. Everything in 10l's "Carried (binding)" section and 10t's open caveats still holds.
The next free register number is **RC-667**.

## Budget rules (unchanged)

- **LIMIT RULE, standing:** the 5-hour window never passes 99.5 % used, counting running agents. The weekly window may
  reach its limit, but not before midnight. Keep the auto-handover.
- **Temporary, until the Fable reset ~2026-12-12 06Z:** at most ~2 live Fable agents. Implementation runs on Opus or
  Sonnet. Weekly was ~76 % at the start of this session.
- **Reviewer route:** Neon is the standing reviewer, but it is out of quota until about 2026-12-12 23:00Z
  (`memory/feedback_neon_default_reviewer.md`). Until then: one `gpt-6.2-sol` run per review, with the lock/retry
  question folded into the brief. No Neon run this session, so the Neon run count is unchanged.

## State

- **Main checkout:** `spike/go-qdrant-rc1`, tip at this file's commit.
  - `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged).
  - `AGENTS.md` belongs to the operator: leave it unstaged.
- **Lab binary:** `214c2c5d6b96108a` (RC-644) in api, ingestor and admin, unchanged.
- The worktree `/home/jo/rf/ragflow_go-rc644` (branch `rc644/qdrant-structure`, fully merged) is still there. It can be
  removed (`git worktree remove`, then delete the branch).
- At the end of 11h the scheduler had 0 backlog and 0 inflight rows, a clean base for U0. Not re-checked this session.

## Done this session

- **RC-649 design revision r2** (`audits/rc649_fix_design_20261211.md`, commits `ead44361bf`, `2830bf5436` and this
  one). The fold table is at the top of that file.
  - **R2-1 (lead-verified):** U1 step 0 now bumps the dirty revision twice: before any destructive step, and again
    after the source delete. A final compiled-row pass holds the verify. New failure state `FINAL-BUMP-FAILED`. Case
    table in §2.1.
    - The kept nav rows are not loaded as sources: they are written with `available_int: 0`, and the toggle skips them.
    - Both Qdrant stores write with `wait=true`.
    - Residual: a stale `doc_completed` from an accepted worker is registered as RC-666. It is pre-existing and
      narrowed; nothing heals it on the delete-only path.
  - **R2-2 (lead-verified):** U5 resolves the variants before the status commit, only where a store write follows,
    and the corrective publish runs on its own detached 15 s context from every revert exit.
    - The success publish is unchanged.
    - New guard `VARIANTS-UNRESOLVED`: a failed early lookup refuses that document's toggle. Its reach is the batch
      route handler, `UpdateDatasetDocument` and `UpdateForkDocument`.
    - C5 is narrowed, not closed (correlated MySQL failure); noted in RC-653.
  - All MINOR items are folded:
    - R2-3: the failed-`Ack` exit, pin T16d.
    - R2-4: K5's hold point.
    - R2-5: `NewQdrantEngineForIntegration` + `InstallForIntegration`, in-package; `go list` shows no `nlp`→`kc` cycle.
    - R2-6: A2.
    - R2-7: G1/G2 fixtures.
    - R2-8: Base cells.
    - R2-9: P0's two-service `integration` tier is a recorded deviation; S8 moved to sqlite plus Qdrant.
  - Pins added or split: R8d (call order in `docsvc`), R8e (unit, final pass), R8f, R8g (refusal in `task`), S10c-g, S11.
- **Register:** RC-662 (C1), RC-663 (C2), RC-664 (C3), RC-665 (C4, class D) and RC-666 (C6) are new. RC-653 notes C5.
  The RC-649 entry records r2 and the operator decision.
- **Operator decision (2026-12-11):** every recommended answer is accepted (design §0).
  - OQ14 (a): one narrow review round 3 on §2.1 step 0 and the §2.5 corrective event only. **U1 and U5 wait for it.**
  - OQ12 (a): RC-662 stays C.
  - OQ11 is open, so U7 stays blocked until D6 is checked.

## Next, in order

1. **Narrow round 3 review**, OQ14 (a). It is authorised by the operator; it is the only extra round. Use the
   `codex-code-reviewer` agent with TIER regular (sol). The brief:
   - **Scope, binding:** §2.1 step 0 (the case table, the order in step 3, the residuals, R8-R8g, `FINAL-BUMP-FAILED`)
     and §2.5's corrective-event bullets with S10c-S10g and S11. No other section.
   - **Hard facts** (lead-read this session; quote them so the reviewer does not re-derive them):
     - `kc/wiki_dirty.go:185-208`
     - `wiring:204-237`, `:361-400`, `:420-452`, `:454-632`
     - `cons:620-672`
     - `document_parse.go:180-200`, `:441-532`, `:1075-1108`
     - `document_ingest.go:292-305`
     - `document_dataset_update.go:113-178`, `:202`, `:215-255`
     - `knowledge_compile_status.go:37-110`
     - `datasetnav.go:1057`, `:1118`, `:1143`
     - `wiki_refresh.go:40-130`, `:171-212`
     - Qdrant `wait=true`: `chunkstore.go:393`, `chunkstore_update.go:45`, `connector.go:533`
   - **Questions:**
     - Q1: does the two-bump barrier meet U1's postcondition for every claim timing?
     - Q2: is any revert exit left that cannot reach the corrective publish, or that publishes on a context the
       restores can expire?
     - Q3: does the `VARIANTS-UNRESOLVED` guard reach any writer beyond the three listed?
     - Q4: are R8d/R8e/R8g and S10c-S11 red on base and buildable as written?
   - **Mechanics:** impact-check first. Output goes incrementally to `audits/rc649_design_review_r3.md`. Fixed failure
     shape (UNIT/VERDICT/REASON/EVIDENCE/SCOPE). Prompt inline, not in a heredoc file. Check the `.serena` md5 before
     and after.
   - **Afterwards:** the lead verifies every finding and folds it. No round 4: what is left goes to the operator as a
     recorded gap.
2. **RC-649 build, U0 and U8 now, in parallel with item 1** (they depend on no r2 or r3 finding).
   - Create `/home/jo/rf/ragflow_go-rc649` (not `isolation: worktree`) and run `codegraph init` there first.
   - One long-lived implementer (Opus or Sonnet).
   - **U0 must be red on the current main before anything else** (P0a-c; harness per design §2.0). `P0-NOT-RED`
     stops the build.
   - Then U8, then U2, U3, U4 and U6 by dependency. U1 and U5 come after round 3 is folded. U7 is blocked (OQ11).
   - Each unit is reviewed on the route above (diff review; U2, U3 and U4 carry the lock/retry question).
3. **RC-650:** the shape X design, after RC-649's design is final.
4. Carried: the corner gold set (C4 in 10l), the E24 write-path design, 10l's unrelated findings, and removing the
   rc644 worktree.
