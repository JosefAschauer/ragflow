# RC-19 caller audit (2026-10-18)

Enumeration of every caller that may rely on the process-wide `json.dumps` patch at
`vision_sidecar/vendor/api/utils/api_utils.py:54` (register entry RC-19), reviewed before any design.

- `audit_v1.md`: first audit. Review round 1 (`review_r1.md`, gpt-6-astra): REJECT.
- `audit_v2.md`: the correction round.
- `review_r2.md`: review round 2 (the cap): ACCEPT-WITH-GAPS. The Codex model voted REJECT; the reviewer accepted with
  three required corrections M1-M3, which the main agent confirmed in the source. They supersede `audit_v2.md`
  wherever the two disagree:
  - M1: `agent/tools/code_exec.py:112` moves S → R.
  - M2: `agent/component/invoke.py:87` moves P3 → R.
  - M3: `rag/utils/redis_conn.py:203` (`set_obj`) moves S → U.
  - Counts: R 15 / U 21 / P3 11 / D 19 / S 309 = 375.
- Not kept here:
  - The scratchpad `S_list.txt` is still the v1 list, so it must be regenerated before the design uses it.
  - The raw Codex transcript is not kept either.
- `review_r2.md` lists the remaining risks, separated into regressions the fix would introduce and pre-existing
  defects, and the must-cover items for the design.
- Round 3 (operator 2026-10-18: another audit round, measured at runtime instead of re-read):
  - `round3_design.md`: the lab execution-map design (v3).
  - `review_round3_r1.md`: REJECT, 16 findings.
  - `review_round3_r2.md`: the cap round, ACCEPT-WITH-CHANGES. Codex voted REJECT. F1-F11 were verified and written
    into v3.
  - Not implemented yet.
