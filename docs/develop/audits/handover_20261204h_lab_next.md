# Lab handover 2026-12-04 (h) → next lab session

Supersedes `handover_20261204g_lab_next.md`; the probe-route notes of (f) still apply. The runtime is unchanged
(binary `20682f60`, sidecar `a481822de`, manifest md5 `3fd4c018`, web `dist-6e07737a9`). This was a docs-only session.

## Done since (g)
- **Item 4, register housekeeping (sol F6 from (d)): done.** Commits `798edd274` and `e6ec2b847`; record in
  `audits/register_recount_20261204/` (README, `recount.py`, per-id `classes.tsv`, `review_sol_r1.md`: sol APPROVE,
  optional L1 applied).
  - The tally now covers every record: **447 = DONE 171 + A 2 + B 10 + C 166 + D 94 + UNSETTLED 2 + parent 2**.
  - Cause: from `3d90f92ba` on, edits bumped the tally for some post-pass records (RC-408, RC-410, RC-414..421)
    but not for others. The (d) figure "434" was the RC record count. No record changed class.
  - **From now on:** a class change or a new RC edits `POST` or `MOVES` in `recount.py`, re-runs it from the repo
    root (exit 0), and copies the tally into the register's table. The triage C/D lists cover only the 392 pass
    records; later records are classed in their own entries.
- Prod's RC-417 fix had not landed at session start (prod HEAD `56813ae48`, RC-410 U6 enumeration). No queued
  messages.

## Next (lab)
1. Unchanged: wait for prod's RC-417 fix, then one re-vendor pass with RC-410 (A) and RC-389, then trace RC-417's
   reach into the vision frame.
2. Optional, the operator's call: a P-PARSERS Go text-layer unit for RC-418, RC-424 and RC-428 (see (f)).
3. Optional, the operator's call: a small availability unit for RC-430's residual (A for go-live?), with RC-432
   riding along (see (g)).
4. The remaining items of (c): the oracle user (needs the admin login, operator), T3 (cloud egress for parse, Q4,
   D8's cloud-key gap; compose diff with one astra pass), Phase 8 (cost estimate to the operator first; it comes after
   the RC-410/RC-389 re-vendor), and the later list in (c) item 7.
