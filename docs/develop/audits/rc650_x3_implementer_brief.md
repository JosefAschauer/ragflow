# RC-650 X3 implementer brief (lead, 2026-12-13, session 13o): admit a bound fork document

X3 builds the X3 page of `rc650_fix_design_20261213.md` (`### X3. Admission`, lines 262-305). Class: RC-650 is A. The
work runs under the scripted-steps workflow: run the fixed command list in order. Each gate command prints `ok` lines or
one `STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then open only the log it
names.

**Challenge the brief.** If a hard fact below does not match the code, or a prescribed assertion would still let a
plausible wrong implementation pass, say so under "Brief challenges". Fix it if the fix stays inside SCOPE; otherwise
stop and report it. An empty section is a valid answer.

## Hard facts (verified by the lead this session at `9190d45342`)

- **Worktree** `/home/jo/rf/ragflow_go-rc650x3`, branch `rc650/x3`, at spike `9190d45342`. It is **not** bind-mounted
  into any app container (only the main checkout's `vision_sidecar` is), so editing it never touches a running
  ingestion task. **This unit ends at a commit on `rc650/x3`.** Merging it to spike is a deploy (the main checkout's
  `vision_sidecar` is live) and waits for X5, by the design's deploy order (X3 never lands before X5). The lead does the
  merge and its RUNNING-task check.
- **The only references** to `structure_compile` outside `vendor/` (lead grep): `vision_sidecar/canonical_plan.py:419-423`
  (comment `:419-421`, predicate `:422`, `refused.append` `:423`); `test_canonical_plan.py:655` (`test_refusal_predicates`),
  `:851` (`test_epub_other_stages_still_refuse`), `:872` (`test_other_stages_still_refuse_beside_vision`);
  `test_canonical_admit.py:190` (the `corpus()` shared by plan and worker, `:184`, used at `:272`); `CANONICAL.md:363`
  (refusal table row); `docs/develop/go_lab_rebase_prompt.md:1178-1181` and `:1556`. **No Go file and no testdata file
  names it**, so no Go golden changes and Go needs no change (`runner.go:388-389`, `admit.go:292-293` pass on whatever
  the plan refuses; design X3 page).
- **The cross-boundary pin already exists** (design P3.2): the fork-settings golden
  `vision_sidecar/testdata/fork_settings_golden.json`, helper `_parser_config_compilation_template_group_ids`, 8 cases,
  checked by Go (`internal/forksettings/golden_test.go:681`) and by `test_fork_settings_golden.py`. X3 does not touch it.
- **Why nothing replaces the refusal** (design X3 page, lead-read): no lab sidecar mode reaches the fork's
  post-chunking compile (`run_document_post_chunking_if_last`); Go compiles the document after the run (X5).
- **Gate** `$S/x3_gate.sh` (subcommands `host`, `lab`, `mutants`). Evidence:
  `/home/jo/rf/ragflow-go-lab/build-wp17/rc650x3-evidence/`, mutant patches in `.../mutants/`.
  - `host`: the README's offline boundary checks in the worktree: host pytest on `test_canonical.py` and
    `test_vendor.py` (named files only; never a whole-directory pytest), `pyright --project
    vision_sidecar/pyrightconfig.lab.json`, `python3 -B vision_sidecar/vendor_tool.py verify` (design P3.3: the vendored
    files stay byte-identical).
  - `lab`: `test_canonical_plan` and `test_canonical_admit` with `unittest -v`, one process each, in the lab app image
    (`--volumes-from ragflow-go-app-ingestor-1`) with the **worktree's** `vision_sidecar` mounted at `/sidecar`. With
    pins required, at least one test method named `test_rc650_x3_*` must report `ok`.
  - Lead dry run on base: see "Dry run" at the end.
- Always `python3 -B` (bytecode under `vision_sidecar/vendor` is byte drift). No new Python file.

## Prescribed change

1. `canonical_plan.py`: delete `:419-423` (the comment and the two lines). Nothing else in the file.
2. Tests (keep every other stage's cells as they are):
   - Remove the `structure_compile` entry from the three refusal tables (`:655`, `:851`, `:872`).
   - `test_canonical_admit.py` `corpus()` `:190`: rename the case to `"compile group admitted"` (or another name that is
     not a refusal token). Read how `:272` uses the names: if the case name is compared with the refusal list, make the
     expectation "no refusal".
   - New pins in `test_canonical_plan.py`, as methods of the class that holds `test_refusal_predicates`:
     `test_rc650_x3_compile_group_admitted`: for the group id as a list (`["group-1"]`), as a scalar (`"group-1"`) and
     in `ext` (`{"ext": {"compilation_template_group_id": ["group-1"]}}`), each over the same base config: `refused` is
     `[]` and the **whole plan result** equals the result of the same request without the key (compare the full
     outcome dict, not selected fields). `test_rc650_x3_compile_group_beside_vision`: the same equality on the vision
     request (`self.vision(...)`) and on the EPUB request (`self.epub(vision=False, ...)`).
   - New pin in `test_canonical_admit.py`: `test_rc650_x3_compile_group_admitted`: the admit outcome of a request with
     the scalar group id equals the outcome without it (same full-equality rule).
3. `CANONICAL.md`: delete the `structure_compile` row (`:363`). Add one sentence where the admitted stages are listed
   (find that paragraph): a configured knowledge-compilation template group is admitted; the sidecar runs no compile;
   Go compiles the document after its run from the same configuration.
4. `docs/develop/go_lab_rebase_prompt.md:1178-1181` and `:1556`: `structure_compile` is no longer a refusal to keep
   through a rebase. State that the operator's shape-X decision of 2026-12-11 supersedes the 2026-10-08 gate-S decision
   for it (`audits/go_structure_compile_20261008/gate_s_decision.md`); `raptor` stays refused. Edit only those passages.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-rc650x3`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc650x3-evidence`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT spike/go-qdrant-rc1` | no `DONE` line |
| 2 | In `$WT`: `grep -rn structure_compile --include='*.py' --include='*.md' --include='*.json' --include='*.go' . \| grep -v '/vendor/'` | a hit not listed in the hard facts: report it and stop |
| 3 | Write the new pins only (step 2 of the change, pins part). `bash $S/x3_gate.sh lab`: expect `STOP step=lab` with the new `test_rc650_x3_*` methods failing (RED: the plan refuses `structure_compile`). Copy the FAIL lines to the report | a new pin passes on base, or another test fails: fix the pin (at most three cycles), then stop |
| 4 | The deletion (1) and the table edits (2) | none |
| 5 | `bash $S/x3_gate.sh lab` | STOP: fix, rerun 5 |
| 6 | `bash $S/x3_gate.sh host` | STOP: fix, rerun 6 |
| 7 | The two doc edits (3, 4) | none |
| 8 | Commit, staged by name: "fix(sidecar): RC-650 X3 admit a document bound to a compile template group", body: the refusal stated a parity gap, no lab mode compiles, Go compiles after the run (X5); deploys with X5, never before; trailers `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3` | `git status --porcelain --untracked-files=no` not empty |
| 9 | Write the mutants below as patches: edit, `git -C $WT diff > $EV/mutants/<id>.patch`, `git -C $WT checkout -- .` | none |
| 10 | `bash $S/x3_gate.sh mutants` | SURVIVED, or KILLED without an X3 pin failing: strengthen the pin, amend, rerun 5-10. INVALID: fix the patch |
| 11 | Report | none |

**Stop rule.** At most three fix-and-rerun cycles on one step. After the third failure, stop and report that step in
the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (log lines), SCOPE. Never edit the gate scripts. Never merge or push.

**Mutants** (each must fail at least one `test_rc650_x3_*` pin).

| id | Mutation |
|---|---|
| `refusal-back` | the two deleted lines restored |
| `refusal-ext-only` | refuse only when the key is in `ext` (`(pc or {}).get("ext", {}).get("compilation_template_group_id")`) |
| `plan-field-leak` | when the group ids are non-empty, the plan result carries one extra key (for example `outcome["compile_groups"] = ids`), or one existing field changes |

## Scope

`vision_sidecar/canonical_plan.py` (the deletion), `vision_sidecar/test_canonical_plan.py`,
`vision_sidecar/test_canonical_admit.py`, `vision_sidecar/CANONICAL.md`, `docs/develop/go_lab_rebase_prompt.md` (the two
passages). Nothing under `vendor/`. A needed change anywhere else: stop and report it.

## Report

Fixed shape per failure. Otherwise: commit id; the RED lines of step 3; the gate's `ok` lines of steps 5, 6 and 10
verbatim; the mutant table; "Brief challenges"; trial numbers (tool calls, wall time, pins and cells, mutants, STOPs).

## Dry run

Lead dry run on base (`9190d45342`), 2026-12-13: `x3_gate.sh host`: `ok step=host-pytest` (143 passed, 8 skipped),
`ok step=pyright 0 errors`, `ok step=vendor-verify`; `CHECK_NAMES=0 x3_gate.sh lab`: `ok step=lab 2 modules OK (Ran 16
tests ... Ran 61 tests ...)`. The `host` step links the main checkout's `.runtime/vision/site-packages` into the worktree
(`pyrightconfig.lab.json` reads it; `/.runtime/` is gitignored, so the link never shows as untracked).
