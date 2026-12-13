# RC-650 X3 fix round 1 (lead, 2026-12-13, session 13p)

Folds the Terra r1 review of `1552e2d1df` (`/home/jo/rf/ragflow-go-lab/build-wp17/rc650x3-evidence/review_terra_r1.md`,
SHIP WITH FIXES). The lead verified F1, F2, F3 against the code. The original brief `rc650_x3_implementer_brief.md`
(gate, scope rules, trailers) still applies. The work runs as scripted steps: the fixed list below, in order.

**Challenge the brief.** If a hard fact does not match the code, or an assertion would let a plausible wrong
implementation pass, say so under "Brief challenges". Fix it when the fix stays inside SCOPE; otherwise stop and report.

## Hard facts (lead-verified at `1552e2d1df`, worktree `/home/jo/rf/ragflow_go-rc650x3`, branch `rc650/x3`)

- The worktree is not bind-mounted into any app container. `.codegraph/` and `.serena/` are untracked: never stage
  them. Stage by name.
- **F1 (MINOR).** `test_canonical_admit.py` covers only the scalar binding shape (`:188`, `:296-304`). Design P3.1 asks
  for the list, scalar and `ext` shapes in both suites. `test_canonical_plan.py` already loops the three shapes
  (`COMPILE_GROUPS` or the equivalent there).
- **F2 (MINOR).** `canonical_bootstrap.py:787-794` `PLAN_MODULES` still loads
  `("chunk_post_processor", "rag.svr.task_executor_refactor.chunk_post_processor")`. The deleted predicate was its only
  plan or admit reader: there is no other `fork["chunk_post_processor"]` in the non-vendor sidecar. Two places look
  related but are not, so leave them unchanged:
  - `test_canonical_extras.py` A5 (`foreign_cpp`, `:265-271`) runs the chunk-service loader, not `load_plan_modules`;
  - `test_prodbug_index_writers.py:50` builds its own module map.
- **F3 (NIT, and the handover's open item).** The deletion moved every later line of `canonical_plan.py` up by 6.
  `CANONICAL.md:369` cites `canonical_plan.py:430-431` for the visual-graph admission, which is now at `:437-438`.
  That reference was already wrong at the base. Other `canonical_plan.py:<n>` references may also have gone stale; you
  find and fix them in step 2.
- **Not in scope.**
  - F4: the register prose is the lead's, at merge.
  - F5: the commit trailer names the implementer's model; keep it.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-rc650x3`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc650x3-evidence`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | F1: in `test_canonical_admit.py`, the X3 admit pin loops the three shapes (list, scalar, `ext`), with the same values the plan pin uses, as `subTest` cells. Each cell asserts the document is admitted and its refusal list has no `structure_compile` | none |
| 2 | F3: `rtk proxy grep -rn "canonical_plan.py:[0-9]" $WT --include='*.md' --include='*.py' --include='*.go' \| grep -v /vendor/ \| grep -v docs/develop/audits/`. Read the cited line of every hit and fix each reference that points at the wrong code after the deletion (the lines at the base are `git show 9190d45342:vision_sidecar/canonical_plan.py`). Leave a reference that is still right alone. List every change in the report | none |
| 3 | F2: delete the `chunk_post_processor` entry from `PLAN_MODULES` | none |
| 4 | `bash $S/x3_gate.sh lab` | STOP: fix, rerun 4 |
| 5 | `bash $S/x3_gate.sh host` | STOP: fix, rerun 5 |
| 6 | Commit, staged by name: "fix(sidecar): RC-650 X3 review r1: admit pin covers all binding shapes, drop the unread plan module", body naming F1, F2, F3, trailers `Co-Authored-By: Claude Sonnet 5.5 (the implementer's model) <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3` | `git status --porcelain --untracked-files=no` not empty |
| 7 | Add the mutant `admit-list-refusal`: in `canonical_admit.py`, refuse `structure_compile` for the list shape only (after `admission()`). Write it as `$EV/mutants/admit-list-refusal.patch` (edit, `git -C $WT diff > …`, `git -C $WT checkout -- .`) | none |
| 8 | `bash $S/x3_gate.sh mutants` (all patches, the three old ones included) | SURVIVED or INVALID: strengthen the pin or fix the patch, amend, rerun 4-8 |
| 9 | Report | none |

**Stop rule.** At most three fix-and-rerun cycles on one step, then report the step in the fixed shape (UNIT, VERDICT,
REASON, EVIDENCE, SCOPE). Never edit the gate scripts.

## Scope

`vision_sidecar/test_canonical_admit.py`, `vision_sidecar/canonical_bootstrap.py`, the files holding the stale
references of step 2 (outside `vendor/` and `docs/develop/audits/`), and the new mutant patch. Nothing else.

## Report

The commit id; the `ok` lines of steps 4, 5 and 8 verbatim; the mutant table; the list of reference changes;
"Brief challenges"; trial numbers (tool calls, wall time, STOPs).

Lead correction (sent to the implementer): commit (6) before the mutant (7), so the mutant's checkout cannot wipe the fix. The full lab-runtime suite (canonical_bootstrap.py is loaded by every plan and admit worker) belongs in X3's DONE before the X5 merge.
