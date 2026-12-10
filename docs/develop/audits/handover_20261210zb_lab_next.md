# Handover 2026-12-10zb (lab session): U9 design r2 closed; U9 implementation next

This handover supersedes 10za. Every item in 10l's "Carried (binding)" section still holds, and so do 10t's open
caveats. The next free register number is **RC-647**.

## State

- **Main checkout:** `spike/go-qdrant-rc1`; the tip is this file's commit.
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`.
  - `AGENTS.md` belongs to the operator: leave it unstaged.
- **Lab app:** unchanged since 10z (U8 binary `3f0e187c…`, web `dist-02c6047b6`).
- **10z items not repeated here** still apply: the web bundle deploy recipe, the rollback pair, and the U8 worktree.

## Done this session (U9 design)

- `inputs/u9/design_u9.md` r1 `65dce51c32`, then r2 in `4bc81ec60b` and this commit. Rulings R1-R10:
  - R1: show the Run button; this diverges from `fc356f03d^`, where CE hid it.
  - R2: keep both `RunAgent` gates and pin them.
  - R3: the preview runs only for `dataflow_canvas`; a mixed canvas stays refused.
  - R4: built-in pipeline preview stays on the stub.
  - R5: the error envelope carries `message_id`, as production does.
  - R6: the two behaviour-equal stubs keep being called.
  - R7: cancel is not restored.
  - R8: dead web endpoints are not restored.
  - R9: the log key goes through `runlog`.
  - R10: Go bodies go into lab-named files; web deletions go back at their old paths.
- Review: sol r1 (`review_u9design_sol_r1.md`) APPROVE WITH CHANGES. Lead verification:
  - F1, F4, F6, F8 and F9 were checked against the code.
  - F2 is a Go language rule.
  - F3, F5 and F7 were accepted as the reviewer cited them. The implementer checks those cites first.
- The dispositions for Q1-Q5 and the advisor's additions are in the r2 header. Among them: pins P-H1 and P-H5 can now
  go red under their mutants; G9 has no import cycle; the F4 unpublish is ruled by design.
- **RC-646** registered (C): `AgentbotLogs` decodes the array log into a map. Production's Go has the same decoder.

## Next, in order

1. **Relay RC-646 to the prod session** (SendMessage, per `feedback_cross_session_protocol.md`): prod Go
   `internal/service/bot.go:181-193` has the same decoder. Prod's reach is SUSPECTED: which backend serves the
   agentbots logs route there was not traced.
2. **U9 implementation.** Create the worktree `/home/jo/rf/ragflow_go-u9` on branch `lab/u9-preview` from the tip,
   then run `codegraph init` on it before briefing. Brief one `implementer` with the hard-facts block from
   `design_u9.md` §1 and the units of §6 in order: U9-C, U9-T (U9-0 right after G3), U9-H, U9-W, U9-V. Every unit's
   failure state is named in §6. Then:
   - the diff review by sol;
   - the records of §8, in the same commit series;
   - the deploy, as U8;
   - the §7 runtime probe, which is part of DONE.
3. **Operator items still open:** the corner gold set (C4 in 10l) and the E24 write-path design.
4. **Register:** RC-639, RC-640, RC-644, RC-645 and RC-646 are C with no fix unit. RC-641 (`_store_get` callers)
   still needs a call-path trace.
