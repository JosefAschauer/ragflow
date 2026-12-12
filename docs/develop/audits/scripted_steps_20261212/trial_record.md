# Scripted-steps trial record (operator 2026-12-12; `project_scripted_steps_trial.md`)

The paper is arXiv 2610.32813, "HarnessMinusMinus". Its claim: tool steps that are already decided need no fresh LLM
turn. The trial tests two changes:

- (1) **One script for fixed command sequences.** `wt_setup.sh` does the clean check, the base check or
  fast-forward, `codegraph sync`, the Serena md5 check and the anchor checks.
- (2) **A fixed command list in the implementer brief.** `u3c_gate.sh` wraps go, web, bundle and mutants with
  stop-on-failure guards, and the brief (`rc649_u3c_implementer_brief.md`) lists 12 numbered steps with a stop rule.

## Baseline (U3a, one implementer agent, no scripts)

| Stage | Subagent tokens | Tool calls | Reviewer defects |
|---|---|---|---|
| U3a alone | ~278k | 146 | pending (U3 review r1, `rc649_u3_diff_review_r1.md`) |
| U3a+U3b cumulative | 353k | 190 | same review |

U3a is a larger stage than U3c: schema, scheduler, migration, 25 pins and 43 mutants, against about 2 code files, 2
test files and 9 mutants for U3c. Raw totals therefore favour U3c. The comparison is normalized as follows:

- tool calls per mutant and per pin;
- the share of calls spent on fixed sequences (setup, test runs, log reading) against reasoning and edit calls;
- STOP cycles per step.

## Lead-side setup, this session (the scripts replace these turns)

- `wt_setup.sh` on the worktree: **1 call, about 1 s**. It replaced the ff, sync, md5 and anchor re-read turns, 5-10
  lead turns in 11o.
- The first run caught a wrong anchor line written by the lead (`compilation_status.go:87` → `85`). The anchor guard
  works on real input.
- Gate baseline on the pre-U3c HEAD (`227dfcfb12`):
  - `web`: STOP at jest. The 8 existing tests pass, and all 6 T22 titles are missing, as expected. The
    `node_modules` link was removed on exit.
  - `go`: STOP at go-unit, a **gate bug**. The `ok` line is followed by a tab and the regex expected spaces. Fixed
    (`^ok[[:space:]]+`) and re-run; the result is below.
  - `go` re-run: go-unit passes (both packages ok). go-pins: 7 of 8 pins PASS and STOP on the missing T21, as
    expected.
  - `bundle`: vite build ok. The first load failed with a **gate bug**: the bundled Playwright shell is absent. The
    fix is `channel="chrome"`, as the U9 and RC-644 browser scripts use. The re-run passed: 0 page errors, `#root`
    has 3 children.
    - Guard check: a dist whose script throws gives `page_errors=1`, exit 1.
  - `mutants` dry run, using `CHECK_NAMES=0`, a lead-only switch:
    - a comment-only patch: SURVIVED;
    - a `useTraceRunData` mapping mutant: KILLED;
    - after both, STOP, a clean tree and no `node_modules` link.
    - The dry run also found that `completed` → Start and `running` → Start **both survive** the current suites:
      `useGenerateStatus` has no direct test, and the nav-tree suite mocks the hook module. U3c now pins every
      mapping row.
- Advisor pass before the spawn (scope, wiring pin, dry run of mutants): its points were folded in, with one
  exception. Its prediction that `nav-tree-left-panel.test.tsx:152` would break was wrong, because that suite mocks
  the hook.
- U3 review r1 (Sol): 1 High (F1, a UTF-8 byte cut), verified by the lead and folded into U3c as step 4b.
  Codex's other 3 findings were killed or downgraded with reasons (`rc649_u3_diff_review_r1.md`). Reviewer cost:
  104k subagent tokens, 30 tool calls.
- Lead cost to build the tooling: about 25 lead turns, including the 3 gate-bug fixes found by the baseline runs.
  That is a one-off cost; a later stage reuses `wt_setup.sh` as is and copies `u3c_gate.sh` with new name lists.

## U3c result (filled after the implementer reports)

| Measure | U3c | Notes |
|---|---|---|
| Subagent tokens | | |
| Tool calls | | |
| Duration | | |
| STOPs per step | | |
| Reviewer defects (U3c review) | | |
