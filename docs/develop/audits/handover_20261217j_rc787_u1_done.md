# Handover 2026-12-17j (lab session): RC-787 U1 committed and gate-green; Sol diff review next

This replaces 17i. The next free register number is **RC-802**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `python3 ~/.claude/tools/daily_budget.py` before every launch. At 17j: weekly 82 %, exit 0.

## Done this session

- **U1** is commit `22f86d6575` on `rc787/u1`, worktree `/home/jo/rf/ragflow_go-rc787`.
  - Implementer report: `docs/develop/audits/rc787_kc_delete_fence_20261217/u1_impl_report.md`.
  - Gate: all 14 keys ok, cells PASS by name, mutants 27/27 KILLED. Evidence is in
    `/home/jo/rf/ragflow-go-lab/build-wp17/rc787u1-evidence/`.
  - Lead artifact check: the tree is clean, and the 17 changed existing tests are fixture-only.
  - Numbers are logged in `scripted_steps_20261212/trial_record.md`.
- **Six implementer deviations**, which the review must judge:
  1. `LiveOperationLease` is exported beyond frozen §B.
  2. Three production seams: `leaseNow`, `publishPhase2Hook` and `wikiDirtyClaimHook`.
  3. G6 forces its deadlock with a third transaction.
  4. `Release` also cancels `leaseCtx`.
  5. Two extra task fixtures.
  6. Two mutants ignore a read's result instead of removing the read.
- **UNVERIFIED by the implementer:**
  - the `build.sh --go` build, the `--api`/`--admin` help and the `ld.lld` check;
  - a Serena pass on callbacks and method values;
  - the K3, K4 and D10b timing margins, about 200 ms each.
- **U2/U3 briefs and the shared gate** are reviewed and committed.
  - Files: `brief_u2.md`, `brief_u3.md` and `scripted_steps_20261212/rc787u23_gate.sh`.
  - Commits: `3e926269b0`, then the Terra r1 fold in `6927cf75ee`. The review file is `review_u23_briefs.md`.
  - Lead corrections to the plan, binding:
    - S10c's lapse comes after `Finish`.
    - S10d is covered by U1 K5.
    - New cells: D10x/U10x (the cause rule), DC (the dirty check), D10k/U10k (keeper cancel, through a route-local
      `newDeleteLeaseKeeper` var) and U12 (`DeleteTx` release).
    - R10's bound is up to **3** lock-wait timeouts.
    - W5 and G4u are characterization pins, with no mutant.
- **Register** (`271ad35933`):
  - RC-798 → **A**. The operator chose to fix it before go-live.
  - Prod B4 status is entered on RC-788, RC-334, RC-795 and RC-797: fixed on `rc788/b4`, not live.
  - New: RC-799 (prod B, lab D), RC-800 (prod C, lab D) and RC-801 (prod C, lab D provisional).
  - Prod has acknowledged them (`d08880e2a1`).
- **Operator decisions on 2026-12-17:**
  - R13 is registered in U4.
  - RC-798 → A.
  - The RC-798 fix plan goes to `Mythos_session`. That session was **not listed** in ListAgents, so the request
    was not sent. Send it when the session is running, or ask the operator.
- New shared memory from prod, already read: `feedback_sqlite_pins_across_threads.md` (Python pins only).

## Next

1. **Sol round-1 review of the U1 diff** `6bcf7caf16..22f86d6575`, using the `codex-code-reviewer` agent with
   TIER regular and Sol.
   - It is a guard and keeper diff.
   - Name `CheckDatasetLeaseTx` and `LockWikiDirtyForDeleteTx` explicitly: U2 and U3 build on them.
   - Ask it to judge the six deviations and the frozen-API change (`LiveOperationLease`).
   - The reviewer writes to `rc787_kc_delete_fence_20261217/review_u1_diff_r1.md`.
   - Then the lead closes the UNVERIFIED items:
     - the build (`build.sh --go`), the `--api`/`--admin` help and `ld.lld`;
     - Serena `find_referencing_symbols` on `publishEntry`, `EnsureScheduled` and `claimWikiDirty`.
2. Fold the findings: a fix round goes to the implementer alone, in the fixed shape. Run Neon round 2 if needed.
3. **Launch U2 and U3 in parallel.**
   - Create the worktrees `/home/jo/rf/ragflow_go-rc787u2` (`rc787/u2`) and `-rc787u3` (`rc787/u3`) from U1's final
     commit. Run `codegraph init` and `index` in each.
   - Fill `<U1>` into both briefs and commit.
   - Run the base dry run: `U=u2 BASE=<U1> CHECK_NAMES=0 bash rc787u23_gate.sh unit|it`. Its `go` step needs touched
     files, so skip it. Fill KNOWN_FAIL if anything is red.
   - Then launch two Sonnet implementers.
4. One Astra pass on the U2/U3 diff, on the narrow questions: the state machine, R3-3, and R3-4/R3-5 on populated
   tables.
5. **U4:** the register and the ledger.
   - Candidates: R2, R6, R8, R11, R12, **R13** (operator OK) and the 3-timeout R10 correction. Check for duplicates
     first.
6. Optional, carried: a Sol review of the RC-783/796/797/798 and RC-777/334 entry text.

## Carried (unchanged)

RC-334 (e); RC-68's deferred live checks; RC-748/749's prod classes; RC-771's lab residual; the U7d D3 mutant;
RC-775's trigger items; RC-767's measurement (needs the operator's OK). The operator's `AGENTS.md` change stays
unstaged.
