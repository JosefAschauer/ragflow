# Handover 2026-12-15k (lab session): U7d implemented, reviewed (Sol r1 + Neon r2), gate 23/23; RC-768..772 classed

This replaces 15j. The next free register number is **RC-773**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `python3 ~/.claude/tools/daily_budget.py` before every fan-out. At 15k it said ok: day 3, weekly 64 % against an
allowance of 66.7, headroom +1.2. A STOP means do not launch: write it down and tell the operator.

## Done this session

### U7d: one commit, `b96c53e068` on `rc649/u7` (worktree `/home/jo/rf/ragflow_go-u7`, unpushed)

- **Implementer:** Sonnet, brief `audits/rc649_u7d_implementer_brief.md`.
  - First commit `d988c14639`: the gate was green and 22/22 mutants were killed.
  - Step 2 was RED as expected (see the implementer report).
- **Lead re-check:**
  - The gate was green at `d988c14639`.
  - Serena `find_referencing_symbols` on `deleteDocRecordWithCounters`, `deleteDocEngineData` and
    `publishDocumentCleanup` (run in the main tree, at base). The caller sets match the implementer's list, with no
    method-value references.
- **Sol r1** (`audits/rc649_u7d_diff_review_sol_r1.md`): **REWORK, tests and docs only, no production defect.**
  - F1 MAJOR, lead-verified: the D4e store-set probe hit the profile read of `GuardForkDocuments` (`document_crud.go:376`)
    before `documentRowStores`.
  - F2: D3 had no row owned by d2.
  - F3: D12 counted any read error as "row gone".
  - F4: stale doc cites and two missing conditions.
- **Fix round:** the same implementer amended to `480aeaf9ec`.
  - It added a new mutant, `du-u7d-besteffort-store-set`. The lead added it to `u7d_gate.sh` `MUT_CELLS` (D4e) and
    copied the patch into `u7d-evidence/mutants/`.
  - The lead re-ran go, unit du, unit kcu, it di and the mutants: all green, **23/23 killed** (log in the session
    scratchpad, `lead_gate2.out`).
- **Neon r2** (`audits/rc649_u7d_diff_review_neon_r2.md`): **APPROVE**.
  - F1, F3 and F4 are resolved. F2 was partial, and Neon raised it as a NIT: D3 did not forbid a delete by `doc_id`.
  - The lead folded the NIT into the amend `b96c53e068`: D3 now asserts there are no scoped engine deletes. Gate go
    and unit kcu were re-run: ok.
  - **Not done:** a mutant for the new D3 assertion. It only tightens the check; the existing
    `kcu-u7d-unscoped-skips-retraction` still targets D3. Record this as a gap, not a blocker.
- **Open risk carried:** the delete now holds the `document`, `knowledgebase` and fork-config X locks while it waits
  on the kc row, up to 50 s. This is RC-767's shape, and D10m observes it once on MySQL. It is the RC-767 hold
  measurement on the U7 deploy checklist.
- **Scripted-steps trial numbers (U7d):**
  - Implementer run: about 59 tool calls, 934 s, 206k subagent tokens. The fix round took 7 calls and 348 s.
  - 4 STOPs, all expected REDs or fixture fixes; no cycle needed more than one fix.
  - Review rounds: 2 (Sol r1 REWORK on tests and docs; Neon r2 APPROVE).

### Register

- RC-768..771 are lab **D**, light reach (`c9836d2216`). RC-771 has a residual, not read: `CheckCanvasDependencies`
  returns nil when there is no canvas id.
- RC-772 (prod relay, session 85) covers two prod unit files that are red when run alone. Prod C, lab C
  (`af45062e98`). The number and the RC-768..771 classes were sent to the prod session.

### Commits (main tree)

`c9836d2216`, `af45062e98`, `d29bd780c4` (r1 record and gate), then the Neon r2 record together with this handover.

## Next

1. U7e2 (P7b only).
2. The U7 deploy checklist, including RC-767's hold measurement.
3. T6 at the U7 merge.
4. RC-383.
5. Optional: a D3 mutant that issues a delete by `doc_id` in both runs, to prove the new assertion bites.

## Carried

- RC-68's deferred live checks run at the P-SYNC syncer deploy.
- RC-748/749: their prod classes are still to come.
- RC-771's lab residual: which canvas-less retrieval callers exist, and Go DSL-save validation of `memory_ids`.
  Neither was read.
- Merged worktrees that can be removed: the 14u list and `-rc68r1`.
- MEMORY.md is about 19.6 KB; compacting it is due.

## Housekeeping

- The operator's `AGENTS.md` change stays unstaged.
- In `/home/jo/rf/ragflow_go-u7`, `.serena/project.yml` (untracked) has md5 `cfe3994d…`. That worktree has no tracked
  `.serena`, so there is nothing to restore.
- opus/medium was enough for this lead work.
