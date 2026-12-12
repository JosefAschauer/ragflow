# RC-649 U3c-f1 implementer brief (lead, 2026-12-12, session 12c): scripted-steps trial, second stage

U3c-f1 fixes the two findings of the U3c review r1 (`rc649_u3c_diff_review_r1.md`): F1 (Medium) and F2 (Low). It runs
under the scripted-steps workflow, which the operator adopted on 2026-12-12 (`project_scripted_steps_trial.md`).
**Run the fixed command list below in order.** Each command prints `ok` lines or one `STOP step=<name>: <reason>`
with a log path. Go back to reasoning only after a STOP, and then open only the log it names.

**Challenge the brief.** Both U3c review findings came from wrong or weak facts in the lead's brief, which were
carried out literally. If a hard fact below does not match the code, or a prescribed assertion would still let a
plausible wrong implementation pass, say so in the report under "Brief challenges". Fix it if the fix stays inside
the SCOPE below; otherwise stop and report it. An empty "Brief challenges" section is a valid answer.

## Hard facts (verified by the lead this session)

- Worktree `/home/jo/rf/ragflow_go-rc649`, branch `rc649/build`, HEAD `40c866d6ef` (U3c). `wt_setup.sh` passed
  this session: clean tree, CodeGraph synced, 8 of 8 anchors. `spike/go-qdrant-rc1` moved ahead by docs only. Do not
  merge it.
- Every hard fact of `rc649_u1_implementer_brief.md` "Hard facts" still applies: runner, evidence rules, staging
  rules and the repository rules. `u3cf1_gate.sh` is a copy of `u3c_gate.sh` with new names, evidence directory
  `/home/jo/rf/ragflow-go-lab/build-wp17/u3cf1-evidence/`, mutant patch directory `.../u3cf1-evidence/mutants/` and
  `BASE=40c866d6ef`. The lead dry run on the base: `go` passes 3 of 3 pins, and `web` stops at jest with only the
  six F1 titles missing. To fix an oxfmt STOP, run `bash $S/u3cf1_gate.sh fmt` and then rerun `web`. Never run
  prettier.
- **F1.** `useRunEndEffect` (`web/src/pages/dataset/compilation/hooks/use-run-end-effect.ts:20-25`) fires only on a
  change out of `Running`. Since U3c, a failed dataset is polled every 30 s. A retry that re-arms and drains within
  one poll goes `Failed` → `Start`, or `Failed` → `Completed` when no kind is given. The refresh is then skipped and
  polling stops. The fix fires the debounced run end when either rule holds:
  - **(a)** the previous status is `Running` and the new one is not `Running`. This is unchanged, and it includes
    `Running` → `Failed`.
  - **(b)** the previous status is `Failed` and the new one is neither `Running` nor `Failed`.

  `Failed` → `Running` must not fire. That run's own end fires later through (a).
  - Update the header comment (`:5-9`). It must name the Failed case. It must also state the real debounce: the
    code waits 2000 ms (`:15`) and the comment says 1 s.
  - No consumer changes. The four consumers only pass a callback: `use-compilation-nav.ts`,
    `dataset-structure-view.tsx`, `llm-wiki-view.tsx` and `skills-view.tsx`.
  - `GenerateStatus` has four values: `running`, `completed`, `start` and `failed` (`web/src/constants/knowledge.ts`,
    around `:199-204`).
- **No test of `useRunEndEffect` exists yet.** The new suite is
  `web/src/pages/dataset/compilation/hooks/__tests__/use-run-end-effect.test.ts`. It uses `renderHook` with
  `rerender` to step the status and a `jest.fn()` callback.
  - Use jest fake timers. The hook is debounced, so **advance the timers by at least 2500 ms before every
    assertion**, the "does not fire" rows included. Otherwise those rows pass without testing anything.
  - Each row asserts the exact call count. Use exactly these test titles:
    - `F1 Failed to Start fires the run end`
    - `F1 Failed to Completed fires the run end`
    - `F1 Failed to Failed does not fire`. Use a rerender with the same status, then a rerender to a new object
      identity if needed. It asserts 0 calls.
    - `F1 Failed to Running does not fire`. It asserts 0 calls after the advance.
    - `F1 Running to Completed fires the run end`. The existing path has no test today.
    - `F1 Running to Failed fires the run end`
- **F2.** The two rune-cut pins assert only `utf8.ValidString` and `<= 4000` runes:
  - `TestRC649F1TerminalMessageCutsOnRuneBoundary` (`internal/ingestion/knowledge_compile/rc649_terminal_test.go:533-543`);
  - `TestRC649F1SetErrorCutsOnRuneBoundary` (`:546-569`).

  Each must also assert **exactly 4000 runes** and that the result is **a prefix of the full input**. For the
  terminal pin the full input is the prefix string plus `lastErr`; for the SetError pin it is `errMsg`. Production
  code is unchanged; both cuts already call `utility.TruncateRunes(…, 4000)` (`scheduler.go:93`, `:617`).
- Scope: `use-run-end-effect.ts`, the new jest suite, and `rc649_terminal_test.go`. Nothing else. A needed change
  outside this scope is a design change: stop and report it.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`. Run from any directory.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh /home/jo/rf/ragflow_go-rc649 spike/go-qdrant-rc1 $S/u3cf1_anchors.txt` | no `DONE` line |
| 2 | Impact, run in the worktree: `codegraph callers useRunEndEffect`, plus a literal grep for `use-run-end-effect` under `web/src` | a caller other than the four consumers in the hard facts: report it in the fixed shape and stop |
| 3 | Read only the anchored sites (`$S/u3cf1_anchors.txt`), one `Read` per file | none |
| 4 | Edit web: the F1 rule and the header comment in `use-run-end-effect.ts`; the new suite with the six titles | none |
| 5 | Edit Go: the F2 assertions in both pins | none |
| 6 | `bash $S/u3cf1_gate.sh go` | STOP: fix, rerun 6 |
| 7 | `bash $S/u3cf1_gate.sh web` | STOP: fix, rerun 7 |
| 8 | Commit: one commit, message below. Stage only the three files, by name. Never stage `.codegraph/` or `.serena/` | `git status --porcelain --untracked-files=no` not empty after the commit |
| 9 | `bash $S/u3cf1_gate.sh bundle` | STOP: fix, amend, rerun 6-9 |
| 10 | Write the mutants below as patches. For each: edit, then `git -C /home/jo/rf/ragflow_go-rc649 diff > /home/jo/rf/ragflow-go-lab/build-wp17/u3cf1-evidence/mutants/<id>.patch`, then `git -C /home/jo/rf/ragflow_go-rc649 checkout -- .`. A patch is a plain `git diff` of tracked files against HEAD | none |
| 11 | `bash $S/u3cf1_gate.sh mutants` | SURVIVED: strengthen the pin, amend, rerun 6-11. INVALID: fix the patch |
| 12 | Report | none |

**Stop rule.** Run at most three fix-and-rerun cycles on one step. After the third failure, stop and report that
step in the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (log lines), SCOPE. Never edit the gate scripts. If a gate
step itself is wrong, as opposed to your change, report it and stop.

**Mutants.** The id is the file name, and its prefix picks the tier:

| id | Mutation | Must fail |
|---|---|---|
| `web-f1a-running-only` | restore the Running-only gate (drop rule b) | Failed to Start, Failed to Completed |
| `web-f1b-failed-to-failed-fires` | rule (b) without the `!== Failed` exclusion | Failed to Failed |
| `web-f1c-failed-to-running-fires` | rule (b) without the `!== Running` exclusion | Failed to Running |
| `web-f1d-running-rule-dropped` | rule (a) removed, keep only rule (b) | Running to Completed, Running to Failed |
| `go-f2a-terminal-2000` | `terminalClaimMessage` cuts at 2000 runes | terminal pin |
| `go-f2b-seterror-2000` | `SetError` cuts at 2000 runes | SetError pin |
| `go-f2c-terminal-suffix` | `terminalClaimMessage` keeps the last 4000 runes, not the first | terminal pin (prefix) |

**Commit message:**

```
fix(knowledge_compile): RC-649 U3c-f1 refresh views after a failed run re-arms

U3c review r1 F1: useRunEndEffect also fires when a failed run moves to
start or completed, so a re-arm that drains between two slow polls still
refreshes the open views. Failed to running waits for that run's own end.
The header comment names the failed case and the real 2 s debounce.

F2: the rune-cut pins assert exactly 4000 runes and a prefix of the input.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
```

## Report shape

Return the following:

- the commit id;
- the `ok` lines from steps 6, 7, 9 and 11, verbatim;
- the mutant table (`u3cf1-evidence/mutants.tsv`), with the first-run result per mutant and any rerun;
- "Impact checked" from step 2;
- the number of STOPs per step and what fixed each;
- "Brief challenges": what you found wrong or weak in this brief, or "none".

Never push or merge.
