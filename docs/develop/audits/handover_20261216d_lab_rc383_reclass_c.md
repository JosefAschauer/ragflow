# Handover 2026-12-16d (lab session): RC-383 re-check, moved B → C; no actionable open B

This replaces 16c. The next free register number is still **RC-776**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `daily_budget.py` before every launch. At the start of 16d it said ok: weekly 67 %, headroom +14.8.

## Done this session

- **RC-383 reach re-check** (`audits/rc383_reach_20261216.md`, prod read-only, bounded, no key values printed).
  - The B premise "prod falls back to MinerU and succeeds" was false. Every `mineru-from-env` instance points at
    `mineru-api:8000`, which exited 7 months ago and does not resolve from `ragflow_test`.
  - `check_available` fails, so prod ends the document with "MinerU server not accessible".
  - 0 of 4,668 task rows show the fallback. The 4 MinerU-layout documents were never parsed.
  - `by_paddleocr` is unreachable in the loop.
- **Operator decision:** RC-383 → **C**. Trigger: a MinerU endpoint for prod, or one planned for go-live.
  - The entry's State 2026-12-16 line lists T-OCR's open design points for when the trigger fires (advisor input):
    - an independent oracle source;
    - both hosts (API, and the `MINERU_SERVER_URL` HEAD);
    - a slot shaped like the `MINERU_*` payload;
    - the second VISION read at `naive.py:376`.
  - The 16b paragraph's open-B list and the tally were updated: B 9, C 167.
- **Prod told** by SendMessage ("Ragflow Prod fixes"). This is runtime/config state, so there is no new RC.
- **Ledger:** 16d checkpoint.
- **Commits:** `cdc279d832` (audit and State line) and the 16d commit (decision, tally, ledger, this handover).

## Open B

- RC-68's remainder: its deferred live checks at P-SYNC (no syncer deployed).
- RC-411: not census-used, and the operator has not scheduled it.

Neither is actionable now. The next session should ask the operator which unit is next. Candidates from the carried
list, in the lead's suggested order:
1. RC-775: the full list of dataset-scoped Wiki kind filters, then its re-class (lead-read and unreviewed so far).
2. The script hardening that was not folded: review F5, F6, F8, F10.
3. Worktree cleanup (the 14u list, `-rc68r1`, `-u7`, all merged) and MEMORY.md compaction.

## Still waiting for the operator (from 16c)

1. The deploy plan review defaulted under the cap rule: Neon r2 ended DO NOT SHIP, the lead folded it, and no third
   round was run.
2. The OQ-U7-1 premise was wrong. (b′) is still right, but it covers a rarer case.
3. RC-767: measure on `music`? Its compile uses real, paid models.

## Carried

- RC-68's deferred live checks at P-SYNC.
- RC-748 and RC-749: their prod classes.
- RC-771's lab residual.
- The optional U7d D3 mutant (recorded in the ledger).
- The operator's `AGENTS.md` change stays unstaged.
