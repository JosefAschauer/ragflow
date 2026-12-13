# Handover 2026-12-13a (lab session): U6 merged; U5 design delta reviewed, implementation next

This handover replaces 12l. The next free register number is **RC-708**. The 12c rules still apply:

- Scripted steps are adopted.
- Daily budget: run `python3 ~/.claude/tools/daily_budget.py` at start, at fan-outs and at breaks. On exit 2, write
  and commit the handover, do **not** call the handoff tool, and tell the operator. Budget day 1 started 2026-12-13
  ~01:40Z.
- **Model rule (operator 2026-12-12, both sessions):** coding agents use Sonnet when it is good enough. Use Opus only
  for coding that needs real judgment or after a failed Sonnet attempt. Before each spawn, say in one line why the
  chosen model is needed. Reviews: Terra for round 1, Neon for round 2.

## Done this session

- **U6 (RC-654, first half), merged to spike as `d10292db46`; not deployed.** Details are in the register (RC-654)
  and the ledger.
  - Sonnet implementer.
  - Terra r1 found F1: `MarkCompleted` returned nil for a task that was already terminal, which was then read as
    DONE. Fixed in `4b996378f1`.
  - Neon r2: APPROVE.
- **U5 design delta:** `audits/rc649_u5_delta_20261213.md`. Terra r1 APPROVE WITH FIXES (`..._review_r1.md`); F1-F3
  are folded.
  - OQ16 (a) is confirmed: a status-classified enable path routes with nil variants. The corrective event carries no
    variants, and there is no early lookup.
  - The `VARIANTS-UNRESOLVED` guard and S11 are dropped.
  - S12 is confirmed. S13 and S14 are new.
- **Register:**
  - RC-654: first half fixed.
  - RC-706: kept out of U5. It is N2, which is the operator's call (D9).
  - RC-707 (new): a run that settled STOPPED or FAILED still publishes its enrichment row. It is open whether that is
    intended.

## Next

1. **U5 implementation.**
   - Worktree: reuse `/home/jo/rf/ragflow_go-rc649`, which is clean on `rc649/u6`, already merged. Run `git -C … switch
     -c rc649/u5 spike/go-qdrant-rc1`, then `codegraph sync` and an anchors file for U5.
   - Brief: §2.5 of `rc649_fix_design_20261211.md` (r3), as amended by the delta (§2 replaces items 1-4, §3 the
     pins).
   - First step of the brief: the implementer lists the writers of `compile_kwd` rows (delta §1 row 4).
   - Model: a Sonnet attempt is reasonable, because the pin table is complete. Opus if it involves restructuring the
     `revertStatusToggle` exits; decide and say why.
   - Diff review: TIER complex (two processes, revert contexts). Its narrow question is in delta §4.
2. **Deploy U5 and U6 together** (api and ingestor; check whether a migration is needed). Then A6 and A8. U7 stays
   blocked. RC-673 waits on prod's RC-643.

## State notes

- **Main checkout:** `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` is the operator's
  change; leave it unstaged.
- **Fixture:** unchanged from 12l (W and S at `completed`/0; the tenant default model is `lab-chat-stub`). Do not
  re-run `r672.sh`.
- **Logs:** U6 evidence is in `/tmp/claude-1000/u6/` (not durable).
