# Handover 2026-12-10w (lab session): U8 design approved; implementation next

This handover supersedes 10v. Every item in 10l's "Carried (binding)" section still holds, and so do 10t's open
caveats. The next free register number is **RC-645**.

- **Main checkout:** `spike/go-qdrant-rc1`; the tip is this file's commit.
  - U8 records: `74f2daff23` (design r2 + review), `6edbb8fbe3` (design r1 + probe controls). Register: `6d912163a9`,
    `2cd32b55d8`.
  - Code is unchanged since U7 `a21c3efdb0`.
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`.
- **`AGENTS.md`** is modified and belongs to the operator. Leave it unstaged.
- **Lab app:** unchanged from 10v. Binary `ac3469b5…` (U7) in api, ingestor and admin; web `current` →
  `dist-a21c3efdb`. Rollback for U8 = this pair.

## Done this session

- **U8 enumeration and design** (`audits/wp17_merge_plan_v110_20261207/inputs/u8/design_u8.md` r2):
  - Scope is two upstream commits: Go `18a0b0b4f` and web `998096ce38`. Production has the timeline view. The PLAN
    U8 row still names only the Go commit; amend it in U8's records commit.
  - Approach (Go): lab files G1-G5 hold the timeline kind maps, the chain check and the orphan drop. There are 11
    one-identifier call-site swaps away from the `!ee` stub symbols. The stubs stay byte-identical, and the
    `additionalBuiltinTemplates` call is kept on purpose (the template yaml stays in the shared dir).
  - Approach (web): W1-W8, restored from `998096ce38^`.
  - Upstream test ruling (§3): delete `common/kinds_oss_test.go`; edit `structure/kinds_oss_test.go`,
    `service/compilation_templates_stub_test.go` and `dataset_log_test.go:96`.
  - Pins P1-P8 and the web pin, each with its named mutant (§4, §5).
- **Sol design review r1** (`review_u8design_sol_r1.md`): APPROVE WITH CHANGES; Codex's raw verdict was REJECT,
  re-rated after code reading. F1-F7 are all applied in r2; no round 2 (U7 precedent).
- **Pre-deploy controls** on `ac3469b5` (`inputs/u8/res/probes_pre.txt`; script `res/u8_probe.sh <label>`):
  - builtins: no timeline;
  - `compilation/status?kind=timeline`: `102`;
  - `artifacts/structure?kind=timeline`: `101`.
- **Lab stored state:** 0 timeline templates, 0 queue rows, 0 `compile_kwd=timeline` points.
- **Register:**
  - RC-634 widened to the dataflow write side. The lab Go writes under the owner (`task_context.go:122-136`).
  - RC-641, RC-642 and RC-643 are new (D, prod relays). RC-643 is a lead-validated prod security issue; the Go
    twin is owner-checked (`agent.go:3421,3444`).
  - **RC-644** (C) is new: dataset-structure compiles fail on Qdrant at the write gate (`writer.go:364-376`).
- Prod was answered by message both times.
- Memory notice from prod: `feedback_reach_query_uses_route_precondition.md` (information).

## Next, in order

1. **U8 implementation**, per design r2 §6:
   - Create the worktree `/home/jo/rf/ragflow_go-u8` (branch `lab/u8-timeline`; never `isolation: worktree`), then
     `codegraph init`.
   - Brief one implementer with the hard-facts block (design §1), the reviewed design and the rules named in
     `.claude/CLAUDE.md`.
   - It does the Go G1-G5, the swaps and P1-P8, then the web W1-W8 and the web pin, applying and reverting every
     mutant with its evidence in `inputs/u8/res/`.
   - Verification: unit tests per package, then `./...`; the web full suite against the 32-line known-red list; tsc
     against base (69); `build --go`, LLD 20, and help for `--api`, `--admin`, `--ingestor` and `--syncer`.
2. Sol diff review, then the verifier scoped to U8's diff (U7's `verify_u7_sol_r1.md` brief is the template; count
   every mode as reach). Then the deploy: binary and web bundle, `res/u8_probe.sh post-u8`, a browser check for the
   Timeline tab, the 3-dataset retrieval smoke and the log scan. The rebase-prompt D7 and seams amendment (design §7)
   goes in the code commit.
3. **U9** (pipeline preview) after U8.
4. **Operator items still open:** the corner gold set (C4) and the E24 write-path design.
5. **Register:** RC-639, RC-640 and RC-644 are C, with no fix unit yet.
