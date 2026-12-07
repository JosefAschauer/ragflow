# Lab handover 2026-12-07zzzzzzz → next lab session

This file supersedes `handover_20261207zzzzzz_lab_next.md`. The following stay binding in full:
- 07w's binding line, with everything it carries:
  - 07v's binding line (07u's list: the 07t binding list; 07s "Waiting on the operator" and "Next" item 1; 07n "Open
    risks carried"; the facts of 07s back to 07i; the binding facts of 07h back to 06m, as listed in 07s);
  - the prod pendings RC-535, RC-534's rename half, RC-543 and RC-545;
  - the RC-410 A → DONE register item (07t Next 6);
- the process notes of 07w through 07zzzzzz.

**The D5 lists are discharged.** Each item is a row of `upstream_delta_v110_20261207/d5_ledger.tsv`, and
`d5_report_check.py` checks that `REPORT.md` covers it. **WP17 step 1 is closed.**

## Done this session (WP17 step 1, D5; `audits/upstream_delta_v110_20261207/`)

- **`REPORT.md`.** It covers:
  - the outcome;
  - 8 operator decisions;
  - 5 must-keeps;
  - 9 merge themes, which cover all 26 `yes` rows;
  - the capabilities that leave CE;
  - access changes, both narrowings and widenings;
  - write sets, rerun into `write_sets_out.txt`;
  - the merge-cost map;
  - the U6 rows;
  - the rescore diff against 12-01;
  - method and limits.
- **`d5_ledger.tsv`** has 64 items. **`d5_report_check.py`** exits 1 on:
  - a ledger key missing from the report;
  - a `yes` row missing from the theme table;
  - a `path:line` cite that resolves at neither HEAD nor the tag.

  A mutation run exits 1.
- **The 12-01 `forkTurn` callee check, rerun at the tag:**
  - 25 callees;
  - only `service/chat_session.go` and `common/logger.go` change upstream.
- **Neon r1** (`review_report_neon_r1.md`) gave APPROVE WITH CHANGES, 5/5 valid, all applied. Q1(a) and Q1(b) were
  confirmed:
  - access changes go to D5;
  - `6a449a876` is `guard-weakened`.
- **Advisor close pass:** 7 wording overclaims, all fixed. Examples:
  - `6810f0447` does have lab blocks;
  - the widenings are named as widenings;
  - the RC-555 trace caveat is restored;
  - the scope of "every number regenerated" is narrowed.
- **Ledger checkpoint** at the top of `go_migration_execution.md`. The DESIGN "Review" section is closed.
- **Commits:**
  - `a7f042c45`, the draft;
  - `7ead7646b`, the Neon fixes;
  - the close commit that carries this file.

## Waiting on the operator (merge-plan decisions; REPORT "Operator decisions")

Decisions 1-4 and 8 shape the step 2 plan directly. 5-7 can be decided during it.

1. File commits (`753c8f94e`): keep the lab feature or drop it. RC-157 depends on this.
2. The Scoring bit (`5e5589ddb`): a bit allocation against the lab's `ModelTypeVisionRerank = 1<<8`.
3. WPS formats (`64bc9f3f4`): keep them or accept the loss.
4. `6a449a876` permission row locks: keep them or accept the loss. This is also an astra question.
5. The `0976cf30e` graph-delete CE gap: report it upstream or not. The lab keeps the check either way.
6. Error redaction (`085dc5e88`): keep the lab's or adopt upstream's wrapped errors.
7. The other capabilities that leave CE: keep a lab copy or accept the stub, each in turn.
8. The tag's access model: adopt it as a whole, with the web moved to upstream's shapes (`2caf41445` together with
   `60d466f44`), or keep v1.0.0 semantics in named places.

## Next (lab)

1. **WP17 step 2: the merge plan, with an astra review before any hunk.**
   - Memory: `feedback_rebase_plan_first_astra`, `feedback_merge_only_on_releases`.
   - Inputs:
     - `REPORT.md` (themes, must-keeps, the merge-cost map);
     - `conflict_map.tsv`;
     - the decisions above.
   - Binding on step 2: REPORT's must-keeps 1-5, and the open items, which are:
     - the six unread or unverified ledger rows: L01 `0d202fac1`/`fork_eval`, L16 `4572889e8` version writes, L32,
       L33, L34 WPS content and L49 `9fb2f318d`;
     - RC-68's path;
     - the ten unsettled U6 rows (REPORT "Register rows").
2. **Older binding items, unchanged:**
   - the prod pendings;
   - the RC-410 A → DONE register item.

## Process notes

- **Gate order.** Steps 1-7 from 07zzzz, plus `d3_treediff_check.py $D`, plus `d5_report_check.py $D`. Run all of
  them from the repository root.
- **Neon (report r1).**
  - Setup: 636 s, default mode with a read-only allowlist, `--sandbox`, `--add-dir` the scratchpad, 0 denials, tree
    unchanged.
  - Findings: 5/5 valid. Its unique finds were the U6 15-row mislabel and the `085dc5e88` rule attribution.
  - Its Q1 confirmations were not independent, because the brief stated the rulings.
  - Settings and brief: `/tmp/claude-1000/s/704476475895/scratchpad/neon_settings.json` and
    `neon_brief_report.md`. Tag and v1.0.0 file copies were passed in `refs/`, because `git show` is unreliable in
    the sandbox.
- **Advisor: 2 calls.**
  - Start: ledger first; generate numbers in code; the P-PARSERS write set; the `forkTurn` rerun; RC-494 and RC-68
    stated as open.
  - Close: the 7 overclaims; the handover content.
- **Rule breach.** The lead disposition in `review_report_neon_r1.md` was appended with a shell heredoc, not
  Edit/Write.
- **RTK.** For evidence, use `/usr/bin/git`, `/usr/bin/grep` and Python. This is still not written to
  `feedback_shell_wait_traps.md`.
- `AGENTS.md` in the working tree is not ours, so stage named paths only.
- **Register sweep.** This was audit work only. Every finding is an upstream change at the tag, and lab HEAD keeps the
  v1.0.0 behaviour, so nothing goes to the register. No prod relay arrived.
