# Handover 2026-12-17i (lab session): RC-787 U1 brief and gate ready, implementer not yet launched

This replaces 17h. The next free register number is still **RC-799**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `python3 ~/.claude/tools/daily_budget.py` before every launch. At 17i: weekly 81 %, exit 0.

## Done this session

- **Worktree** `/home/jo/rf/ragflow_go-rc787`, branch `rc787/u1` at `6bcf7caf16`. `codegraph init` and `index` have
  run there. No code changes yet.
- **Gate** `docs/develop/audits/scripted_steps_20261212/rc787u1_gate.sh`.
  - Unit keys (10): `ku tu iu ar su du dsu au hu dau`.
  - Integration keys (4): `ki ti si di`.
  - 28 cells, one mutant each.
  - **Base dry run** (`CHECK_NAMES=0`, evidence `build-wp17/rc787u1-base/`): all 14 keys green, no known failures.
  - A first `it di` failure was the gate's own conformance env. It was fixed (endpoint `http://qdrant-go:6333`,
    prefix `ragflow_conformance_<run>rc787`), and the rerun is green.
- **Brief** `docs/develop/audits/rc787_kc_delete_fence_20261217/brief_u1.md`, committed in `dea7715a21`.
  - It **freezes the U1 API** for U2 and U3.
  - **Lead factoring beyond the plan:** U1 also exports `CheckDatasetLeaseTx` (the commit-time kc check) and
    `LockWikiDirtyForDeleteTx` (the commit-time dirty check, which returns the locked keys for R3-4). Both routes
    share them. Their semantics are those of §2.2/§2.3, and they are cells C1 and C2.
- **Facts found while writing the brief** (all in brief §A):
  - The fixture reach of the creation guard is about 30 test files in 8 packages, most of them without the
    knowledgebase table. The plan named two fixtures; the brief lists them all.
  - The guard reaches three production creators: the `runTask` `EnsureScheduled` before the completion transaction,
    `publishDocumentCleanup`, and the dirty-fence `PublishCompleted`. None of them holds an uncommitted
    knowledgebase write.
  - **New residual R13:** a late completion on a deleted dataset now ends in `COMPLETE-ENQUEUE-FAILED` plus a
    redelivery, instead of COMPLETED plus an orphan kc row. It is reachable only in RC-773's window (R1). It is a
    register candidate for U4; tell the operator.
  - The fence's fork caller `writeForkDirtyWindow` needs the error-path trace; the implementer reports it.

## Next

1. **Launch U1.** Use the `implementer` agent (Sonnet), with no `isolation: worktree`. The prompt points at
   `brief_u1.md` and has it followed verbatim: the fixed command list in §D and the report in §E.
   - It is a large unit (28 pins and mutants). If it STOPs, send the failing step back alone, with the fixed shape.
   - Log the scripted-steps numbers (tokens, calls, wall time, pins, mutants, STOPs) in
     `scripted_steps_20261212/trial_record.md`.
2. **Review the U1 diff.** Terra or Sol in round 1 (a guard and keeper: Sol), Neon in round 2.
3. **U2 and U3** in parallel (disjoint files) on the frozen API, then one Astra pass on the U2/U3 diff. Its narrow
   questions are the state machine, R3-3, and R3-4/R3-5 on populated tables. U2's DONE list includes P-K1's
   end-to-end delete on an empty dataset.
4. **U4:** register and ledger, with R2, R6, R8, R11, R12 and **R13** as candidates (check for duplicates first).
5. Optional, carried: a Sol review of the RC-783/796/797/798 and RC-777/334 entry text.

## Open question for the operator (carried)

- **RC-798:** fix it before go-live (A), or leave it at C? A fix plan would go to `Mythos_session`.

## Carried (unchanged)

- RC-334 (e).
- RC-68's deferred live checks.
- RC-748/749's prod classes.
- RC-771's lab residual.
- The U7d D3 mutant.
- RC-775's trigger items.
- RC-767's measurement (needs the operator's OK).
- The operator's `AGENTS.md` change stays unstaged.
