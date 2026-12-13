# Handover 2026-12-13zd (lab session): X7 table r2 folded; X2b implemented and gate-green; next: X2b Terra r1 diff review, X7 brief

This replaces 13zc. The next free register number is **RC-730**. The 12c rules still apply:
- scripted steps;
- `python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13zd start: day 1, ok, 37 %);
- Sonnet for coding agents;
- Terra or Astra for round-1 reviews; round-2 reviews go to Neon.

## State

| Unit | Where | State |
|---|---|---|
| X7 | table `audits/rc650_x7_cell_table.md`, commit `41a882ce18`; worktree `/home/jo/rf/ragflow_go-rc650x7`, branch `rc650/x7` at `f879595af8` (no code) | **Table done, round cap reached.** Neon r2 (`rc650_x7_cell_table_review_neon_r2.md`, REVISE, R2-1 to R2-8, 632 s, 0 denials, tree unchanged) was lead-verified against the code; every finding was folded. **K11 was rewritten (R2-1 BLOCKER)** and has had no review since; it is the remaining risk, carried as binding on the brief and the diff review. **Next: write the X7 brief** with the table's "Harness preconditions" section, build an `x7_gate.sh` plus anchors from the `x5_gate.sh` and `wt_setup.sh` templates, then a Sonnet implementer |
| X2b | worktree `/home/jo/rf/ragflow_go-rc650x2b`, branch `rc650/x2b`; commit `e3abf0fa64` over docs `1ad9c045ed` | Implemented by Sonnet. Lead re-ran the gate at HEAD: `gofmt 5 files`, `unit-datasetartifact`, `unit-forkprofile`, `da-pins 18/18`, `fp-pins X2b 1/1 + X2 2/2`, `mysql X2 1/1 PASS, 0 SKIP`, all `ok`. Mutants are 16/16 killed (implementer-run; patches and `mutants.tsv` in `build-wp17/rc650x2b-evidence/`). **Next: Terra r1 diff review** (`git diff 1ad9c045ed e3abf0fa64`), then merge into the spike |
| X3 | `rc650/x3` `9f6c2f99fc` | merges after X7 |

## X2b notes for the reviewer brief

- **Accepted out-of-scope edit.** `service_wiki_alteration_test.go` `newWikiAlterationTest` now also migrates
  `ForkDatasetProfile`, `ForkDocumentConfig` and `CompilationTemplateGroup` (+6 −1). The brief wrongly said the 12
  existing tests take the unchanged path: `forkprofile.Of` now runs first. This is a lead brief error, a test-only
  fixture. The lead accepted it.
- Query forms were captured from the real run with bound vars, not with `DryRun`:
  - ``fork_document_config WHERE doc_id IN (?…)``;
  - ``SELECT id, kind FROM compilation_template WHERE id IN (?) AND tenant_id = ? AND status = ?``.
- Open risks the implementer named:
  - The union query never runs on MySQL (the unit tier is SQLite).
  - `fp-row-empty-falls-back` runs only in the `fp-` tier (P10 and X2's P1); no `da-` copy exists.
- Trial numbers (scripted-steps record): 110k subagent tokens, 30 tool calls, 497 s. 21 pin functions (about 36
  cells), 16 mutants (1 INVALID before its fix, 0 survivors). STOPs: 2 red runs (a fixture `NOT NULL`, and `no such
  table` from the brief error). Brief-origin defects: 1 (the fixture premise).

## Done this session (besides the above)

- Prod relays registered and acked:
  - in `1ad9c045ed`: RC-647 prod fix LIVE (`f9882c2df0`), and RC-726 to RC-729, all four D;
  - in `50c8376901`: RC-669 prod twin closed; RC-633 partly fixed (S1 and S4 open); RC-630 widened to K26; RC-605
    K28 store half open.
- Process note: the first X7 fold edits were applied with a Python script, against the operator rule "Edit/Write
  for docs". Use Edit.

## State notes

- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged). The operator's `AGENTS.md` change
  stays unstaged.
- Neon r2 setup: scratchpad `884763867733/neon_settings.json`; brief `neon_brief.txt`. Default mode, no `--sandbox`,
  `--add-dir` for the worktree, the main checkout and the scratchpad.
- Removable worktrees (merged): `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x4`, `-rc650x5`, `-rc650x9`. Keep
  `-rc650x3`, `-rc650x7`, `-rc650x2b`.
