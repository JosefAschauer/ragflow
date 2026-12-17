# Handover 2026-12-17l (lab session): RC-787 U2 and U3 done; the Astra diff pass is next

This replaces 17k. The next free register number is **RC-803**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `python3 ~/.claude/tools/daily_budget.py` before every launch. At 17l: weekly 86 %, exit 0. The weekly window
resets in about 1 day 7 h, so spend carefully.

## Done this session

- **Launch** (`59afdfe7f5`):
  - `<U1>` = `12b7d425a4` is filled into both briefs.
  - §A of both briefs now carries the U1 contracts as shipped (Sol r1): the empty token refuses, so `dao.DB` must be
    set; F5 (not always gap-free); F6 (a W9-window refusal is intended).
  - The base dry run (`CHECK_NAMES=0`, EV `build-wp17/rc787u23-basedry`) was all green, so KNOWN_FAIL stays empty.
  - The worktrees `/home/jo/rf/ragflow_go-rc787u2` and `-rc787u3` are CodeGraph-indexed.
- **U2 is done: `4f0e056e2a`** on `rc787/u2`.
  - Every gate step is ok and the mutants are 17/17 KILLED (lead-checked `rc787u2-evidence/mutants.tsv`). Report:
    `u2_impl_report.md`.
  - Facts the implementer challenged, all lead-checked:
    - **K1e** forces second precision with an `ALTER … claim_expires_at DATETIME` on its own throwaway database.
      The real column is `datetime(3)`: it has no precision tag, and Go's AutoMigrate is its only creator. The
      same-value touch is therefore rare (the same millisecond) but possible. Accepted as a forcing technique.
      U1 K1 covers the case with a fixed clock.
    - **`TestDeleteDatasetFollowsTheLockOrder`'s expectation was extended.** It is now: lease take
      (`knowledge_compile_docs`), bump (`task`), `Finish` (kc), then the row transaction ending in
      `knowledge_compile_docs`. That is the plan's "kc check last", and the pin is not weakened.
    - **The fixtures migrate six entities, not five.**
- **U3 is done: `1597ecc188`** on `rc787/u3`.
  - Every gate step is ok and the mutants are 13/13 KILLED (lead-checked). Report: `u3_impl_report.md`.
  - The `deepdoc/native` FAIL lines in mysql mode match the base dry run (the same counts), so they pre-date U3.
  - Three STOPs, decided by the lead in `brief_u3.md` §F, §F2 and §F3 (`d7406444ef`, `bac5d0eac3`, `4d0cfeaca7`):
    - **§F** rewrites `TestDeleteUserTxDefersExternalCleanupUntilCommit` on `dao.DB`. An outer transaction handle
      is documented as unsupported, and the old test hung on SQLite's single connection.
    - **§F2/§F3:** the RC-649 U7e2 race pin's P-A is anchored on the base row transaction's first query
      (`dialog`). The lease and revoke transactions now run before it on the marked context. The F2 prefix skip
      was too broad, and F3 corrected it. P-A now matches the base statement.
  - During the mutant step, U5 gained an assertion (`userDeleteLeasedSeam` has not run while the worker holds the
    row), because `si-u3-no-lease-take` was PARTIAL.
  - **R10 measured (G4u):** 3 attempts, 3.24 s with a 1 s lock-wait timeout, ending in `Error 1205`.
- **U4 duplicate check:** `u4_dup_check.md` (committed in `d7406444ef`), by a Haiku explorer.
  - The lead verified R6 = RC-697 (the register's `:301` is stale; it is `:326` on base) and R10's line (`:1186`
    is `commit_id`, not `:1189`).
  - The other verdicts (R2, R8, R10, R11, R12 PARTIAL; R13 NEW) are not yet verified.

## Next

1. **One Astra pass (gpt-6-astra, `codex-code-reviewer`, TIER complex) on both diffs:** `12b7d425a4..4f0e056e2a`
   (U2) and `12b7d425a4..1597ecc188` (U3).
   - Narrow questions:
     - the delete-lease state machine on both routes;
     - R3-3;
     - R3-4/R3-5 on populated tables.
   - Also name these in the brief:
     - the K1e forcing technique;
     - U3's accepted deviations (U11c uses a gorm `AddError` hook; U10k uses a qdrant-typed test engine);
     - the U11c fork-guard release, which is UNVERIFIED (no fork lease in the fixture);
     - the two rewritten existing tests (§F, §F3).
   - Then a Neon round 2 if there are fixes.
2. **U4: the register and the ledger.**
   - Re-read every RC cited in `u4_dup_check.md` first.
   - Candidates: R2, R6 (update RC-697's line), R8, R10 (`:1186`, 3 timeouts), R11, R12, R13, and the **admin
     handler 500 mapping**. `internal/admin/handler.go:346` turns every user-delete error into a 500, busy and
     lost-lease included (U3's report).
3. Optional, carried: a Sol review of the RC-783/796/797/798 and RC-777/334 entry text.

## Carried (unchanged)

- The K3, K4 and D10b timing margins (~200 ms) are not stress-tested.
- From 17j: RC-334 (e); RC-68's deferred live checks; RC-748/749's prod classes; RC-771's lab residual; the U7d D3
  mutant; RC-775's trigger items; RC-767's measurement (needs the operator's OK).
- `Mythos_session` was not checked at 17l, so the RC-798 plan request is still unsent.
- The operator's `AGENTS.md` change stays unstaged.
