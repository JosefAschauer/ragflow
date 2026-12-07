# Lab handover 2026-12-07s → next lab session

Supersedes `handover_20261207r_lab_next.md`. The following stay binding in full:
- 07r's "Waiting on the operator";
- 07n's "Open risks carried";
- the facts of 07r, 07q, 07p, 07o, 07n, 07m, 07l, 07k, 07j and 07i;
- the binding facts of 07h, 07g, 07f, 07e, 07d, 07c, 07b, 07, 06o, 06n and 06m.

## Done this session: P-RC267 is closed (U11 records)

Commits on main `spike/go-qdrant-rc1`: `ca76b4a5e`, `c2b9a67e8`, `bab860360`, `61e15f8f4` and `7d2079502`; the
handover `a40a7bd51`; then `b8a7d4a89`, which holds the advisor's fixes:
- the register header supersede line;
- RC-266/342 prod-fix ancestry checked (`b92b6e154` and `781ac44d0` are ancestors of `de13f98db`);
- L107's verdict-decode exception;
- L26's gateway name.

- **U8's deferred smoke ran live and PASSED** (`prc267_go_plan_20261205/u11/README.md`). On a throwaway dataset with
  1 point, a `vision_quantization` none→int8 change converged in place:
  - both vectors are int8, the row stays at g0, and `settings_generation` went 0→1;
  - retrieval returned `vision_hit`, the delete was clean, and no `RC-357` line or error/warn line was logged.

  U12 and U11b had not covered this item.
- **Register:**
  - The U12 deploy moves: the P-RC267 and P-RC267/U0 B entries go to DONE, with RC-554; RC-544 goes C → DONE.
  - Per-entry U11 statuses for RC-267 (with the **corrected writer list**), 332/333, 357, 376, 377, 479, 430, 493,
    536, 544, 545 and 554.
  - New entries:
    - **RC-555** (D): the `dialog.top_k` `--migrate` churn. It is upstream code (`e8fcc7b15`): gorm reads `type:int`
      on an `int64` as `bigint`, and AutoMigrate runs after the manual ALTER. Upstream fixed it in `05c239a8c`
      (#22506), which is not in our base. It closes with the first GA merge that contains it.
    - **RC-556** (C): a batch dataset delete stops at the first failure (U6-02).
    - **RC-557** (C): the U9 W4-class residuals.
- **Ledger** checkpoint "P-RC267 closed" (top of `go_migration_execution.md`).
- **PLAN §7** closing record for U0-U12, U11b and U11, including where each residual now lives.
- **Rebase prompt:** new **L107** (the vision generation). L27, L31, L81 and L105 are amended to the as-built code:
  - no pre-commit store steps;
  - no `VisionCollectionState` or `DropDatasetVision`;
  - the purge covers the current generation as well as the ledger and enrichment generations;
  - the current pin names.
- **Review:** Neon r1 on the records diff, SHIP WITH CHANGES. All 5 findings were lead-verified valid and fixed
  (`u11/README.md`). The fixes are unreviewed (one docs round).
- U12's rollback stays valid: `MAX(vision_generation)` is 0.

## Next (lab)

1. Pending from prod (unchanged): RC-535, RC-534's rename half, RC-543, RC-545, RC-553. When one arrives, set that
   entry's production status.
2. The next lab work package after P-RC267. Choose it from the register's triage section (its A and B lists) and the
   ledger, following the approved order of work in `feedback_fix_all_branch_bugs`.

## Prod relays received this session

- C3-F5b / invariant 320 (and A2) is LIVE in `ragflow_test` at `ad1f5fb5f` since 2026-12-07 16:43Z (prod audit
  "C3-F5b LIVE", `5ae1d06b9`). Real-MySQL interleavings and the compensation path are still UNVERIFIED in prod.
  Prod's next steps: the RC-553 stub-fix commit, then R3. No lab action yet. When RC-553's commit arrives, set that
  entry's production status.
- A memory notice: `reference_verify_gate_invocation.md` gained a timing line (the prod gate takes about 46 min).
  No lab change.

## Waiting on the operator

- The relay to prod of the RC-545 amendment (unchanged since 07l). It is now joined by the relay of the RC-332 and
  RC-333 lab rules (PLAN line 129). Both relays wait for an OK, like the earlier operator-approved relays.
- `AGENTS.md` in the main checkout still has the uncommitted 4-line change this session did not make. It is left
  unstaged.

## Process notes

- Neon run quality (the operator asked for reports on the first runs): 511 s, 5/5 valid, all line-level
  contradictions with the code. Its unique finds were the L107 DONE-gate event and purge path, and the L81 legacy
  count. It made no false claims.
- This session edited the register once with a Python string replace (2 citation fixes), against the
  Edit/Write-only rule. The result was diff-checked before the commit.
