# Handover 2026-12-11k (lab session): U2 reviewed and folded, U1 built; U1 review r1 is BLOCK on F1; next: the F1 fold

This handover supersedes 11j. Everything in 10l's "Carried (binding)" section and 10t's open caveats still holds.
The next free register number is **RC-668**.

## Budget rules (unchanged)

- **LIMIT RULE, standing:** the 5-hour window never passes 99.5 % used, counting running agents. The weekly window may
  reach its limit, but not before midnight. Keep the auto-handover.
- **Until the Fable reset ~2026-12-12 06Z:** at most ~2 live Fable agents. Implementation runs on Opus or Sonnet.
  Weekly was ~80 % at the end of this session.
- **Reviewer:** Neon is out of quota until ~2026-12-12 23:00Z. Until then use one `gpt-6.2-sol` run per review
  (`codex-code-reviewer`, TIER regular), with the lock/retry question folded into the brief.

## State

- **Main checkout:** `spike/go-qdrant-rc1`, tip at this file's commit.
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`.
  - `AGENTS.md` belongs to the operator: leave it unstaged.
- **Build worktree:** `/home/jo/rf/ragflow_go-rc649`, branch `rc649/build`, tip `c2a8051ebd`. Nothing is pushed or
  merged. Never stage `.serena/` or `.codegraph/`.
  - U0, U8 and U2 are built and reviewed (U2 sol r1: SHIP WITH FIXES). The fold is `000e12d8f1`.
  - U1 is built: `421e064d8a`, `0c5e079cf6` and four test and style commits up to `c2a8051ebd`.
  - The last full evidence was read by the lead:
    - P0a, P0b and P0c all PASS on lab MySQL plus qdrant-go.
    - The kc and docsvc packages are `ok`. The only FAILs are native deepdoc tests (unrelated: missing testdata).
    - The mutant sweep is red: `/tmp/claude-1000/s/711544628736/scratchpad/final/sweep.out` (scratch, may vanish).
  - The implementer brief, reusable for the fold: `audits/rc649_u1_implementer_brief.md`. It holds the runner, the
    U7IT/qdrant-go recipe, the mutant overlay and the staging rules.
- **Lab binary:** unchanged (`214c2c5d6b96108a`). Nothing deployed.

## Done this session

- U2 diff review r1 (sol): `audits/rc649_u2_diff_review_r1.md`. F1 (the fold-count log) and F3 (N1c) were folded by
  the implementer in `000e12d8f1`. F2 is recorded in the register: O13b waits for U3.
- U1 was built. The implementer found a false premise, and the lead verified it: the `nav_doc` row
  (`available_int: 0`) is deleted at re-parse by the unchanged step-2 delete, on base too. The design gained a
  "Build note U1" section: R4 is dropped, and R1, A1, case-table row 5 and the set arithmetic are reworded.
- U1 diff review r1 (sol): `audits/rc649_u1_diff_review_r1.md`, **BLOCK on F1**.
- Register: RC-649 build state (U2, U1, the BLOCK). RC-667 prod fix LIVE relay recorded. Prod's Go question is
  answered in the entry (the Go stores probe `CollectionExists` first; S1 does not apply). **The SendMessage reply
  to prod is still owed**: one line saying the register is updated, plus the Go answer.

## Next, in order

1. **Reply to prod** (SendMessage to "Ragflow Prod fixes"): RC-667 recorded, and the Go answer above.
2. **F1 fold of the U1 review.** This is round 2, the last; after it the operator decides. The advisor checked
   these steps:
   - Read three facts first:
     - (a) Where the MySQL document-row delete sits relative to `deleteDocEngineData`, and whether the dirty
       compiler's document load (`task/knowledge_compiler_wiring.go` ~:204) fails for a deleted document. This decides
       whether only already-loaded workers matter, or late claimers too.
     - (b) What `replaceDirtyWikiProducts` does on a missing dirty row: the reviewer says it returns nil with no write.
     - (c) A table of the base and tip interleavings: worker commit, worker publish, delete sweep, consumer claim. If
       base is also wrong when the worker commits after the `doc_deleted` batch finished, the pin's base cell is RED
       and no consumer-side backstop is a fix.
   - Choose between option 1 (bump, sweep, bump and final compiled pass in `deleteDocEngineData`, the re-parse
     pattern) and option 2 (delete the dirty row before the sweep, which the owner/state check then refuses, plus a
     final pass for a racing mark). Do not call it C1.
   - The fix brief needs:
     - a stated failure state (`deleteDocEngineData` only warns and continues today);
     - the writer list: every caller of `deleteDocEngineData`, plus any batch or dataset delete that sweeps rows and
       publishes `doc_deleted`;
     - an end-state pin through the real consumer: delete, then an accepted late write, then a `doc_completed` after
       the `doc_deleted`, and nothing of the document in the merged products (the empty-load path was never read);
     - the residual: a chunk-edit mark recreating the dirty row mid-delete (check whether those entry points refuse a
       deleted document).
   - Same fold:
     - F2: the stale comment at consumer.go:733.
     - F3: the "navigation rows stay" comment at `wiki_refresh.go:241-245`. R1 must assert that the nav row is gone,
       not log it. R8d's nav row (`available_int: 1`) is not a production shape; name it as a skip-only pin or
       reshape it.
     - F4: R6 asserts through `source_doc_ids`.
     - F5: R8b's comment.
     - F7: the rebase-notes half of the doc_deleted contract.
   - Write the design addendum for F1 into the design (a short section, lead-authored).
   - Then one implementer, with the brief file plus a fold section.
   - Then a U1 re-review r2 (sol), scoped to the fold diff.
3. Then U3 and U4 (both carry the lock/retry question), U6, and U5 (OQ16 (a), premise read first). U7 stays blocked
   (OQ11).
4. Before any lab deploy: design §4's queue check and `--migrate`.
5. RC-650 shape X design once RC-649 is built. Carried: C4 gold set, the E24 write-path design, and 10l's unrelated
   findings.
