# Handover 2026-12-13zf (lab session): X7 brief reviewed and folded; next: the Sonnet implementer

This replaces 13ze. The next free register number is **RC-730**. The 12c rules still apply:
- scripted steps;
- `python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13zf: day 1, ok, 0 of 16.7);
- Sonnet for coding agents;
- Terra or Astra for round-1 reviews; round-2 reviews go to Neon.

## State

| Unit | Where | State |
|---|---|---|
| X7 | brief `audits/rc650_x7_implementer_brief.md`, gate `scripted_steps_20261212/x7_gate.sh`, anchors `rc650x7_anchors.txt` (87/87); worktree `/home/jo/rf/ragflow_go-rc650x7`, branch `rc650/x7` at `2e9478af6f` (no code) | **Next: start the `implementer` agent (model sonnet) on the brief.** The brief is self-contained: fixed command list, pins, mutants, scope. Terra r1 brief review: ACCEPT-WITH-EDITS (`rc650_x7_brief_review_terra_r1.md`), all findings verified and folded (commit `79f13e6b3f`), no second brief round. After the implementer: X7 diff review (complex tier), whose narrow question is K11/L1 (the recording-wrapper forwarding list) plus L8. Then merge `--no-ff` into the spike |
| X3 | `rc650/x3` `9f6c2f99fc` | merges after X7 |

## What 13zf settled (all in the brief)

- **Base dry run** (`CHECK_NAMES=0`): `go`, `unit sd|en` and `it` are green on `2e9478af6f`. The cited pins R1, R2,
  F1c and R8b PASS by name on one runner (`wp17run.sh mysql` plus the qdrant env). 3 pre-existing validator SKIPs.
  Evidence: `build-wp17/rc650x7-evidence/`.
- **Run-id length.** The gate's `U7IT_RUN` is 10 characters. F1c's fixture writes `user_tenant.id =
  tenant+"_"+tenant` into 32 characters, and 24 characters failed with MySQL Error 1406. R2's conformance prefix uses
  its own 12-24 character id.
- **L8 (Terra F2, a design change to the table's K5):** `Reset` purges **before** the compiled passes, because a
  refused `Purge` (visual-graph fence) promises nothing was written. New cell P76r, mutant `su-helper-before-purge`.
- **L1:** `recRouter` forwards exactly the router's six optional methods. `recView` forwards the view's one,
  `RefuseDatasetFeature`. The view's comment at `compile_store.go:29` ("implements no optional interface") is wrong.
  It is out of X7's scope: a docs nit for later, not a register entry (no behaviour).
- **Gate:** `mutants` now runs a control first (every listed cell must PASS on HEAD). KEEP ignores comments. F8 (exact
  TSV rows) and F9 (sweep curl errors) are recorded, not fixed.

## Open carry-overs

- X2b F2 is a register candidate, still not verified by the lead: one invalid bound template fails the whole fork
  compile. Check the tenant scoping of a template's `group_id` before registering (13ze text).
- The 13ze state notes stand:
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged);
  - the operator's `AGENTS.md` change stays unstaged;
  - removable merged worktrees: `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x2b`, `-rc650x4`, `-rc650x5`, `-rc650x9`.
- Session 13zf cost: about 75 turns and $8.7. Terra brief review: 172k agent tokens, 49 tool uses, 13 min.
