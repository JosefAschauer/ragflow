# Handover 2026-12-16c (lab session): RC-649 U7 closed (V7 final, V8 register, design and ledger); next RC-383

This replaces 16b. The next free register number is **RC-776**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `daily_budget.py` before every launch. At the end of 16c it said ok: weekly 67 %, headroom +14.8.

## Done this session (commits `f909181be8`, `5825919763`, `aaf2043efc`, `64d62e04a8`)

- **V7 final:** re-run on the complete sampler file (exit 0, 15000 ticks, last tick 08:07:30). Max hold hi 1.111 s.
  - The first aggregation read a file that was still being written. It is superseded and recorded in results.md.
  - Lesson: an empty `ps` grep is not proof that the sampler has ended. Check the tail time of the evidence file, or
    the task's exit.
- **V8 register** (paragraph "RC-649 U7 close 2026-12-16 (16b)" before the tally):
  - RC-649, RC-653 and RC-654 are DONE, each with a State 2026-12-16 line. RC-649's line names the accepted residuals,
    the pin-only pair and the review-cap default.
  - RC-652 was a stale list item: U4 fixed it on 12-12.
  - RC-762 and RC-763's user-delete half are DONE (both commits are ancestors of trunk).
  - RC-767: V7 is a lower bound and the trigger stays armed.
  - **RC-775** is new: lab C provisional, prod D provisional, lead-read and unreviewed.
    - A deleted document's `wiki_map_cache:` and `wiki_map_active:` rows stay until the dataset is dropped.
    - `compilationKindFilter` matches them on dataset-scoped Wiki kind filters.
    - The full list of those filters is open.
  - Open A: none. Open B: RC-68 remainder, RC-383, RC-411. RC-746..774 were checked: none is lab A or B.
- **Design record:** the OQ-U7-1 premise, B2 and B8 are corrected in `rc649_u7_design_20261214.md`.
- **Ledger:** 16b checkpoint, covering the 12-15 build table and 16a/16b.
- **Slip:** one register citation was fixed with `sed -i`, against the Edit-only rule. The result was checked; don't
  repeat it.

## Waiting for the operator (told in the 16c report)

1. The deploy plan review defaulted under the cap rule: Neon r2 ended DO NOT SHIP, the lead folded it, and no third
   round was run.
2. The OQ-U7-1 premise was wrong. (b′) is still right, but it covers a rarer case.
3. RC-767: measure on `music`? Its compile uses real, paid models.

## Next, in order

1. **RC-383:** the stub-oracle design (OQ-R383 → a scripted MinerU stub). Impact analysis first.
2. Optional, at the next unit that touches the delete path or `wiki_map_store.go`: RC-775's full list of
   dataset-scoped Wiki kind filters, then its re-class.

## Carried

- RC-68's deferred live checks at P-SYNC.
- RC-748 and RC-749: their prod classes.
- RC-771's lab residual.
- The optional U7d D3 mutant. The gap is now also in the ledger.
- Worktree cleanup: the 14u list, `-rc68r1` and `-u7` (merged).
- MEMORY.md compaction is due.
- The operator's `AGENTS.md` change stays unstaged.
- Script hardening that was not folded: review F5, F6, F8, F10.
