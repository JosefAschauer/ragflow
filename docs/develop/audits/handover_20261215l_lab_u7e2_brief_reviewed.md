# Handover 2026-12-15l (lab session): the U7e2 brief is written, Terra r1 is folded and the dry run is green; RC-773 is registered

This replaces 15k. The next free register number is **RC-774**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `python3 ~/.claude/tools/daily_budget.py` before every launch. At 15l it said ok: day 3, weekly 65 %, stop line 65.2,
headroom +0.2. Its allowance grows by 16.7 about 11 h after 15:00Z. A STOP means do not launch: write the handover and
tell the operator, with no auto-handoff.

## Done this session

- **U7e2 brief**, `audits/rc649_u7e2_implementer_brief.md`, with the gate `scripted_steps_20261212/u7e2_gate.sh` and
  `u7e2_anchors.txt`. Commits `093ad017b0` and `899db3b3e7`.
  - What it pins: P7b on MySQL, in one new file `internal/service/document/rc649_u7e2_user_delete_race_mysql_integration_test.go`.
    There is no production change.
  - Cells: P7bd is user delete against M6 (`deleteDocumentFull`). P7bc is user delete against M1
    (`MarkCompletedIfGeneration`).
  - Interleaving: two context-keyed pauses inside `DeleteTx`'s row transaction.
    - P-A comes after the transaction's first query. At that point the test commits `doc-late` or `task-late`, outside
      the snapshot.
    - P-B comes after the first DELETE on `knowledge_compile_docs`.
    - At P-B, M6 or M1 must be seen waiting on the knowledgebase row while holding the document or task row X.
  - A recorder keeps the MySQL error numbers. The cells forbid both 1213 and 1205.
  - One mutant, `di-u7e2-kc-delete-early`. The gate scores it KILLED only when the log has
    `recorder: mysql error 1213`.
  - The pin lives in package `document` because `document` imports `service`, so the other direction is an import
    cycle.
- **Advisor before launch.** It caught two blockers, both fixed:
  - the gate's `it` branch was broken by the derive script;
  - P-B would have fired on the owner's plain kc read at `:1014`.
- **Dry run** at `b96c53e068`. `go` was ok. For `it di`, the document package was ok: 0 FAIL, 556 PASS, 3 SKIP, and the
  3 cited tests passed. The runner also runs `deepdoc/native`, which has 13 FAILs from absent model files; the gate
  ignores them. Evidence: `build-wp17/u7e2-dryrun/`.
- **Terra r1**, `audits/rc649_u7e2_brief_review_terra_r1.md`: REWORK on the brief text only. Q1 and Q2 were verified
  clean. Folded:
  - F1: on HEAD, M6 returns `knowledgebase kb-1 not found` and `doc-late` survives. The cell pins this.
  - F2: the wait check is precise.
  - F3: 1213 and 1205 are told apart.
- **RC-773**: lab **C**. A document committed after user delete's snapshot survives as an orphan. The prod class was
  asked for by SendMessage to "Ragflow Prod fixes" and is still pending.

## Next

1. **Launch the U7e2 implementer.** Use Sonnet and the `implementer` agent, with the brief as the prompt's spec.
   - Worktree: `/home/jo/rf/ragflow_go-u7`, HEAD `b96c53e068`.
   - The brief's fixed command list starts with `wt_setup.sh`.
   - Re-run `daily_budget.py` first.
2. Diff review after U7e2: Terra or Sol for r1, Neon for r2.
3. The U7 deploy checklist. It includes RC-767's hold measurement and the lab-DB orphan-queue check (U7e1 LA).
4. T6 at the U7 merge.
5. RC-383.
6. Optional: a D3 mutant for U7d's tightened D3 assertion.

## Carried

- RC-773's prod class, when the prod session replies.
- RC-68's deferred live checks, at the P-SYNC syncer deploy.
- RC-748 and RC-749: their prod classes are still to come.
- RC-771's lab residual, not read.
- Merged worktrees can be removed: the 14u list and `-rc68r1`.
- MEMORY.md compaction is due.
- The operator's `AGENTS.md` change stays unstaged.

## Notes

- Background-task notifications for `wp17run` gate runs fired before the run ended, with empty output. Wait on the
  log's `RUNNER-EXIT` line instead. The `it di` run takes about 1 min.
- opus/medium was enough for this lead work.
