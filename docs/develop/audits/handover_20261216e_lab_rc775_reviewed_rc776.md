# Handover 2026-12-16e (lab session): RC-775 filter list reviewed (lab C reviewed); RC-776 registered

This replaces 16d. The next free register number is **RC-777**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `daily_budget.py` before every launch. In 16e it said ok: weekly 68 %, headroom +13.8.

## Done this session

- **RC-775** (operator picked it as the next unit).
  - The filter list is in `audits/rc775_wiki_kind_filters_20261216.md`, with a lead-verification section. The review is
    `audits/rc775_wiki_kind_filters_review_terra_r1.md`: Terra r1, overall SUPPORTS WITH CAVEATS.
  - The register entry was updated (`fcaa3457cd`). The lab class stays C and is now reviewed.
  - The one effect is the A1 compiled-tool probe. On upstream-kind or non-Qdrant datasets, after the last Wiki document
    is deleted, the residue makes the probe true and the compiled-knowledge tools are injected.
  - Still open in the entry: the RC-644 marker scan and the variant snapshots. No test covers the upstream-kind leg.
- **RC-776** (prod relay): a successful DataFlow debug run never finalizes its task row. Prod C, lab D: Go writes no
  task row for debug runs (`fd87c81200`). Prod was told. The tally is now 454.
- **Operator decision 2:** acknowledged the OQ-U7-1 premise correction (`86c76533b8`).
- The 16e ledger checkpoint is written.

## Still waiting for the operator

1. The deploy-plan review cap: Neon r2 ended DO NOT SHIP, the lead folded it, and no third round was run. The
   consequences were explained in 16e: accepting changes nothing, since the plan has run and passed acceptance.
2. RC-767: measure on `music`? Its compile uses real, paid models.

## Next

No open A. Open B: RC-68's remainder (P-SYNC) and RC-411 (unscheduled); neither is actionable. Ask the operator.
Candidates, in the lead's suggested order:
1. The script hardening that was not folded: review F5, F6, F8, F10.
2. Worktree cleanup (the 14u list, `-rc68r1`, `-u7`, all merged) and MEMORY.md compaction.

## Carried

- RC-68's deferred live checks at P-SYNC.
- RC-748 and RC-749: their prod classes.
- RC-771's lab residual.
- The optional U7d D3 mutant.
- RC-775's RC-644 marker scan and variant snapshots, at its trigger.
- The operator's `AGENTS.md` change stays unstaged.
