# Handover 2026-12-17p (lab session): M0 shape table reviewed and folded; RC-805 found, to register and design next

This replaces 17o. **The next free register number is RC-805, reserved for the defect below; not registered yet.**
The 12c rules still apply: scripted steps, Sonnet for coding agents, Terra or Sol for round 1, Neon for round 2.
Run `python3 ~/.claude/tools/daily_budget.py` before every launch (at 17p: weekly 87-88 %, exit 0).

## Done this session

- **Branch and worktree:** `rc787/u5` = `rc787/u3` (`e6e7978e63`) + `rc787/u2` merged `--no-ff`, commit
  `aeb3d0f4a7` (clean). The worktree is `/home/jo/rf/ragflow_go-rc787u5`, with `codegraph init` done. No code
  change has been made there yet.
- **M0 shape table:** `audits/rc787_kc_delete_fence_20261217/m0_shape_table.md`.
  - It has cells X1-X4 (two hold orders and two stale orders), A1 (the admin handler pin), two mutants, and a
    `U=u5` gate mode.
  - The cells live in `internal/service/document`. Package `service` would be an import cycle, because `dataset`
    imports `service`.
  - The fork-profile variant is excluded as RC-804.
  - In the stale orders X3 and X4, both routes succeed and no row is left.
- **merge_plan.md** M0 is corrected and points to the table.
- **Terra r1:** `review_m0_table_r1.md`, SHIP WITH FIXES. Codex was partial, and the reviewing agent finished it.
  - F1-F3 and F5-F11 are folded into the table: one-shot callbacks, the X2 pause on the revoke's
    `wiki_document_dirty` pluck (never on a kc statement), the X4 pause on the stop phase's `ingestion_task` read,
    and the gate's ALLOW, u5 branch and base dry run.
  - **F4 changed a decision.** The lead re-checked it: publish phase 1 (`scheduler.go:399-414`) appends to any
    existing kc row without a knowledgebase check.
- Commits on spike: `15caf79a79` (the table and the merge plan fix) and this handover's commit (the r1 fold, the
  review file and this handover).

## RC-805 (found 17p; not registered yet; class A, introduced by RC-787, lab-only)

- **The defect.** `beginDatasetLease` (`restore_lease.go:167`) creates a missing kc row with no knowledgebase check.
  That happens when a stale route leases a dataset that is already gone.
- **Two outcomes:**
  - If the route then fails, for example on a second dataset that is busy, `Release` → `EndRestoreLease` leaves an
    **idle kc row for a gone dataset**, with an empty tenant_id. The owner sweep never removes it.
  - A late publish then appends to that row and makes it claimable. This breaks `EnsureScheduled`'s rule
    (`scheduler.go:513-516`, G1/G2).
- **Not traced:** whether a late publish to a gone dataset happens in practice, and what a worker does after it
  claims the row.
- **The fix belongs to U1's lease API.** Details are in table §3.1:
  - A likely shape: create the row only while the knowledgebase row exists, read under a shared lock.
  - X3 and X4 must still succeed with no row left.
  - X5 is the pin. D must sort before E.
  - The design gets one Astra pass, because the lease API is shared by both routes.
- Relay rule: RC-805 is lab-only, so no prod relay is needed. Check it anyway: does prod's Python delete-lease
  equivalent exist?

## Next

1. **Register RC-805** in `production_bug_register.md`, with the reach above and the tally re-count. Diff the
   register before staging.
2. **Design the RC-805 fix** on U1's lease API: a short design, then Astra, then where it lands (a `rc787/u1`
   follow-up, re-merged into u2, u3 and u5).
3. **Gate edits** per table §6 (lead). Then run the u5 base dry run (`CHECK_NAMES=0`, full `unit` and `it` on
   `aeb3d0f4a7`) and fill `KNOWN_FAIL`.
4. **Implementer brief for M0** (Sonnet, scripted steps): X1-X4 + A1 + the two mutants. It needs no Terra re-review
   unless the table changes beyond r1's scope. Then implementer review (Terra).
5. Then M1-M5 per `merge_plan.md`, and the lab deploy after that. Push only with the operator's OK.

## Carried (unchanged from 17o)

- The K3/K4/D10b timing margins are not stress-tested; the populated-table lock plans are not measured; the U11c
  fork-guard release has no pin.
- `codegraph sync` in `-rc787u3`. Keep the untracked `.serena/` in the rc787 worktrees out of staging.
- The 17j carried list: RC-334 (e), RC-68, RC-748/749, RC-771, the U7d D3 mutant, RC-775 and RC-767.
- `Mythos_session` was not checked, and the RC-798 plan request is still unsent. A Sol review of the RC-783/796/797/798
  and RC-777/334 entry text is optional.
- The operator's `AGENTS.md` change stays unstaged.
