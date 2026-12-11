# Handover 2026-12-11l (lab session): F1 fold designed; implementer running

Supersedes 11k (its budget rules, state and "Next" items 3-5 still hold). Next free register number: **RC-668**.

## Budget (updated by prod notices, 2026-12-11)

- Fable credits may be used up to 03:00 on 2026-12-12, for work worth doing only. The LIMIT RULE binds (5h never past 99.5 %,
  counting running agents). Implementation on Opus; reviews on codex sol (Neon out until ~12-12 23:00Z).

## Done

- F1 facts read and the interleaving table built; advisor-checked. Design addendum "Fold of the U1 diff review r1"
  (design, before §0) and the fold section of `audits/rc649_u1_implementer_brief.md`: commit `5b1b7e708d`.
  Decision: OQ12 (b), the re-parse fence at document delete (B1 → S → B2 → S2 → D → metadata). The report flags it
  to the operator.

## In flight

- An `implementer` agent (Opus) builds the fold in `/home/jo/rf/ragflow_go-rc649` from tip `c2a8051ebd`. It writes its
  report incrementally to `/home/jo/rf/rc649_u1_fold_report.md`. If this session ended before it reported, read
  that file and `git -C /home/jo/rf/ragflow_go-rc649 log --oneline c2a8051ebd..`. Do not relaunch it while it may
  still be running.

## Next

1. Verify the implementer's evidence (PASS/FAIL lines, mutant table, P0a-c), then a U1 re-review r2 (codex sol,
   TIER regular), scoped to `c2a8051ebd..<fold tip>` plus the addendum. This is the last round; after it the operator
   decides.
2. Register: RC-649 build state; RC-662 closed for in-flight writers by the fold; new entries for C7 (dataset delete:
   a late dirty write into a deleted dataset) and C8 (a chunk added during a document delete), from RC-668.
3. Then 11k "Next" items 3-5.
