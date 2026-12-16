# Handover 2026-12-16g (lab session): prod relays registered; F3 scan fix; worktree cleanup

This replaces 16f. The next free register number is **RC-785**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `daily_budget.py` before every launch. In 16g it said ok: weekly 72 %, headroom +9.8.

## Done this session

- **Register** (`3e6d6cd0e2`):
  - Prod status on RC-773, RC-776 and RC-768, all FIXED in prod and not live yet.
  - The RC-768 mechanism is corrected.
  - RC-777 to RC-784 are numbered: RC-779 lab C, RC-781 prod B, the rest lab D.
  - The `7.vlm1` candidate is not a defect.
  - Prod has the numbers.
- **F3** (`9e1232803d`): the V6 `scan` fails on a failed or empty log read. Admin is checked on exit status only. Terra
  r1 findings are folded, and the 8 shim cells pass as designed.
- **Cleanup:** 13 merged worktrees are removed (the 14u list, `-rc68r1`, `-u7`); their branches are kept.
- MEMORY.md was already compacted by prod.
- The 16g ledger checkpoint is written.

## Next (ask the operator)

No open A. Open B: RC-68's remainder (P-SYNC) and RC-411; neither is actionable. Possible picks:
1. Remove 9 more merged worktrees, which were not on the approved list: `-p-parsers`, `-prc267u0`, `-r1`, `-rc507`,
   `-rc650x6`, `-rc710`, `-u0`, `-u14t`, `-u8`. Two are unmerged and stay: `-prc267` (97 dirty) and `_rc19_detector`.
2. Any new prod relays. Prod plans fixes for RC-781 to RC-784, which will need status updates.

## Carried

- RC-68's deferred live checks at P-SYNC.
- RC-748 and RC-749: their prod classes.
- RC-771's lab residual.
- The optional U7d D3 mutant.
- RC-775's RC-644 marker scan and variant snapshots, at its trigger.
- RC-767's real-dataset measurement, which needs the operator's OK.
- The operator's `AGENTS.md` change stays unstaged.
