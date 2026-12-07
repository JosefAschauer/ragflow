# Lab handover 2026-12-07g → next lab session

Supersedes `handover_20261207f_lab_next.md`. Its item 4 carries forward unchanged. The binding facts it lists, and
those of 07e, 07d, 07c, 07b, 07, 06o, 06n and 06m, stay binding in full.

## Done this session

- **U7 commit 3, U7-G** (`d4da7a894`, `prc267/go`, worktree `/home/jo/rf/ragflow_go-prc267u0`, not pushed). It is
  the regenerated fork-settings golden.
  - **Golden:** sha256 `e5c12dd0…ac32`, 839 cases, 32 helpers.
  - **Generator:** re-anchored; the reset stub's write is recorded; `_vision_change_decision` has 42 cases.
  - **Go side:** a plan-time `get_parser_config` record; a comparator that is strict except for a
    `get_parser_config` multiset; `runVisionDecision`; `PlanVisionGuard` compares the full id;
    `PlanVisionStoreSteps`, `VisionStorePlan` and `stripProvider` are deleted.
  - **Record:** `prc267_go_plan_20261205/u7_implementation.md`, "Ruling at stop (a)" and "Commit 3". Per-case
    listing: `u7g/g5_listing.txt`.
  - **Gate, implementer-run:** G1-G10; the sidecar `test_fork_settings_golden` 31 OK; `test_canonical_validate` 31 OK;
    `./internal/...` 162 ok; the all-tags compile red only on RC-497; the build has LLD 20 and `--help` for all
    four modes; 14 mutants killed.
  - **Lead re-run at the commit:** `./internal/forksettings/... ./internal/service/dataset/...` ok; the golden sha
    and the §5 grep checked.
- **Stop (a) ruling** (lead; the evidence is in the record): the declared deviations of the golden.
  - RC-333: the stage rule, a lab rule.
  - RC-538: the helper port boundary, a lab rule; it marks exactly the 2 residues, and their route twins are EQUAL.
  - RC-539 (F1, a pure call) and RC-540 (G8 and the empty carry, a no-op write): `DECLARED_JOURNALS`, a new
    mechanism with generation stops.
  - G8 and the empty carry share one cause: `document.go:529`, where `hasModel` plans the merged write for a present
    empty map.
- **Sol r1, diff review over commits 2 and 3 plus the register entries.** Findings in `u7_diff_sol_r1.md` in the plan
  directory. Verdict SHIP WITH FIXES (Codex said REVISE; the reviewer lowered it after verifying). The lead verified
  F1, F2, F4 and F5 against the code.
  - F2: the "no-op write" check let a moved fork write pass. Fixed in `666ee6021`. Three mutants now stop
    generation; one passed under the old checker. G2 is unchanged at `e5c12dd0…`; sidecar 31 OK; `TestGolden` ok.
    - Residual: write records carry no arguments, so two writes cannot be told apart; Go's strict order covers it.
      Recorded.
  - F3: a gap in the test recorder (empty or unknown helper `chunk_method`), no case reaches it. Recorded only.
  - F1 → RC-542; F4 → RC-543 plus the RC-538 reach text; F5 → RC-540 and RC-541 text.
- **Register** (`spike/go-qdrant-rc1`, not pushed; no sol pass yet on these texts, see item 1):
  - `1546d7c06`: RC-538..541 and an RC-333 lab-fix note.
  - `3c136012e`: RC-542 and RC-543, and the RC-538/540/541 corrections.
  - **RC-543 is a prod defect** (fork Python, open, candidate): a chunk-method PATCH whose merged config is empty
    loses its `parser_config_reset_keys`, because `update_chunk_method` reads it as defaults-only and replaces
    `remove_keys`. Go behaves as intended. Lab class D.
  - Not relayed to the prod session; RC-535, RC-534's rename half and RC-543 are prod gaps. **The operator decides
    whether to relay them.**

## Next (lab)

1. **Sol r2 (`TIER: regular`), the last allowed round.** Scope:
   - the F2 fix (`666ee6021`, `check_declared_journal`, `gen_fork_settings_golden.py:155-175`);
   - the register texts of RC-538..543 and the RC-333 note (`git show 1546d7c06 3c136012e` on the spike).
   - Output `u7_diff_sol_r2.md`. End with the remaining risk and whether it is a regression or pre-existing.
2. **Astra pass** (design §6, one narrow pass): the count-to-commit window under the tenant lock, §3 row W4, and R5's
   fence relation. The diff is `7291cb22c..666ee6021 -- internal/`.
3. **On close:** record C3-C7 as a PLAN §7 amendment (`u7_design.md` §2, §5 "On close"), and note that the U7
   register entries are done (RC-534..543).
4. 07c items 3-5 are unchanged: U8, U9, U10, then U12 → U11b → U11; open Go questions. 07c item 4's stale
   `DropDatasetVision` wording waits for U12.

## Facts learned this session

- **The worktree CodeGraph index goes stale across commits.** Run `codegraph sync .` in
  `/home/jo/rf/ragflow_go-prc267u0` before briefing a reviewer. It was synced at `d4da7a894`.
- **Serena is not exposed to `implementer` or `codex-code-reviewer` subagents.** They use `git grep` for method
  values.
- **The golden's top level is `header` + `helpers`** (not `cases`). `TestGoldenCases` runs 832 subtests: 839 cases
  minus 7 `portedElsewhere`.
- **Declared deviations now come in two kinds:**
  - lab rules (`DEVIATIONS`), where a case re-runs under the rule;
  - declared journals (`DECLARED_JOURNALS`), where only `calls` are replaced, with kinds "pure call" and "no-op
    write".
  - Both are keyed by register id and allocated by the lead.
- **`fork_profile.go:359-398`:** the document config write reads the row `FOR UPDATE` and skips the `UPDATE` when
  nothing changes.
