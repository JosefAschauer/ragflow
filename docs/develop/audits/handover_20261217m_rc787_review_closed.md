# Handover 2026-12-17m (lab session): RC-787 U2/U3 Astra review closed (SHIP); U4 is next

This replaces 17l. The next free register number is still **RC-803**. The 12c rules still apply: scripted steps,
Sonnet for coding agents, Terra or Sol for round 1, Neon for round 2. Run `python3 ~/.claude/tools/daily_budget.py`
before every launch (at 17m: weekly 86 %, exit 0; resets in about 1 day 7 h).

## Done this session

- **Astra diff pass on U2 (`12b7d425a4..4f0e056e2a`) and U3 (`12b7d425a4..1597ecc188`): SHIP, no fix**
  (`rc787_kc_delete_fence_20261217/review_u23_diff_r1.md`, committed `11cb34902f`).
  - Q1 (lease state machine), Q2 (R3-3 / lease context), Q3 (R3-4/R3-5 locking): CLEAN, static only. The
    populated-table lock plans were not measured.
  - The NO FIX records:
    - N1: `leaseCtx` is not cancelled on commit (harmless).
    - N2: U3 locks the kc rows in two passes (no rival takes several of them).
    - N3: the backlog/inflight delete by `dataset_id` uses the leading `queue` index. Its gap lock can make a
      neighbour's insert wait until commit. The lead verified that the index is leading (`entity` line 82). An
      `EXPLAIN DELETE` on a populated lab table is optional.
  - K1e, U11c (`AddError`), U10k, §F, §F3 and the U2 lock-order test were all judged sound, with nothing weakened.
    The U11c fork-guard release holds by code (`user_delete.go:310` `fail` calls `forkGuard.Release()`, lead-read).
    No test proves it.
  - **No Neon round 2:** there are no fixes.
  - Gap: the U3 worktree's CodeGraph index is stale (`leasedDatasetIDs` not found). Run `codegraph sync` in
    `/home/jo/rf/ragflow_go-rc787u3` before any further graph work there. Codex left an untracked `.serena/` in
    `-rc787u2`; keep it out of staging.
- **U4 prep:** `u4_dup_check.md`, section "Lead verification, session 17m" (committed). It proposes the shape:
  - R2: update RC-792;
  - R8: update RC-777;
  - R10: update RC-751 (`:1186`, G4u);
  - R11: no entry (check whether U2 closes RC-668);
  - R12: update RC-734;
  - R13: a possible new RC-803.

## Next

1. **U4: the register and the ledger.**
   - Re-read each RC at its current line before editing.
   - Add the **admin handler 500 mapping** (`internal/admin/handler.go:346`). Busy and lost-lease errors become
     a 500. Is it a new RC or a fix?
   - R13 is still open: `runTask` returns false on the `EnsureScheduled` error (`ingestion_service.go:1122-1126`),
     and `settleMessage` (`:1005`) handles it. Read what a false return does there (a nak, the redelivery bound, a
     terminal state) before deciding whether RC-803 is a defect.
   - Record RC-787/RC-777/RC-792's lab fix status (U1+U2+U3 on `rc787/u2` and `rc787/u3`, not merged).
   - Follow the register rules: the lab is the only writer, and you must `git diff` the register before staging.
2. **Merge and integration plan** for `rc787/u2` and `rc787/u3` onto the integration branch. Both are based on U1
   `12b7d425a4`, and they touch disjoint production files. Merge only with the operator's OK if it is a shared
   branch push.
3. Optional, carried: a Sol review of the RC-783/796/797/798 and RC-777/334 entry text.

## Carried (unchanged)

- The K3, K4 and D10b timing margins (~200 ms) are not stress-tested.
- From 17j:
  - RC-334 (e);
  - RC-68's deferred live checks;
  - RC-748/749's prod classes;
  - RC-771's lab residual;
  - the U7d D3 mutant;
  - RC-775's trigger items;
  - RC-767's measurement (needs the operator's OK).
- `Mythos_session` not checked; the RC-798 plan request is still unsent.
- The operator's `AGENTS.md` change stays unstaged.
