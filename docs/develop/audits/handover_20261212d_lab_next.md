# Handover 2026-12-12d (lab session): U3 deployed; U4 built, review next

Supersedes 12c. The next free register number is still **RC-698**. The 12c rules all still bind:
- scripted steps adopted;
- daily budget: run `python3 ~/.claude/tools/daily_budget.py` at start, before fan-outs and at breaks. On exit 2,
  write and commit the handover, do **not** call the handoff tool, and tell the operator. Last reading: day 0, 8.0
  of 16.7 points; the day ends about 01:40Z.

## Done this session

- **U3 deployed to the lab** (ledger entry `a3c4b0fe00`):
  - binary `247638d2…`;
  - `--migrate` added `claim_attempts`;
  - web `dist-2eacc7a1d`, which loaded with 0 page errors;
  - smoke 3/3 code 0 and a clean log scan;
  - the answer worker is ready, and its masked set has no knowledge_compile entry (Go-only table).

  Backups:
  - `ragflow-go-lab/backups/ragflow_go.pre-rc649u3-20261212T115526Z.sql.gz`;
  - `ragflow-go-lab/backups/ragflow_server.pre-rc649u3-20261212T115526Z`.
- **U4 docs** (`8ab68ee146`):
  - brief `rc649_u4_implementer_brief.md`;
  - gate `scripted_steps_20261212/u4_gate.sh` (go | mysql | mutants);
  - anchors `rc649u4_anchors.txt`;
  - design "Build note U4", which corrects the K2/K5 fixture: a page-less prior contribution, because a contribution
    with pages routes the delete to `:1287`;
  - the trial size note.
- **U4 built** (`dc1762d38d` on `rc649/build`, worktree `/home/jo/rf/ragflow_go-rc649`; not merged):
  - Both `commitWikiContributions` calls are now in `withWriteLock`.
  - Pins K1-K4 on the fake tier (`rc649_fence_test.go`), and K4m, K5a and K5b on MySQL
    (`rc649_fence_mysql_integration_test.go`).
  - Gates green. The lead verified the production diff, which is the two fences only, +14/−2. Both `.kc` blocks
    have 0 FAIL lines and the package is `ok`. 7/7 mutants were killed on the first run.
  - Evidence: `ragflow-go-lab/build-wp17/rc649u4-evidence/`.
- **Trial numbers** (`5c03bc514d`, `trial_record.md` "U4 result"):
  - 765k weighted; 109k per pin (−26 %, the line is −30 %); 1.49 min per pin (U3a 1.38).
  - So credits and time miss, confounded by the stage size. Quality: 0 fix cycles, 0 first-run survivors, 3 brief
    challenges.

## Next

1. **U4 diff review**, one round. `codex-code-reviewer`, `TIER: complex` (`gpt-6-astra`), one narrow pass: lock and
   fence code. Write a review brief modelled on `rc649_u3_review_brief.md`:
   - Diff range: `8ab68ee146..dc1762d38d`.
   - Hard facts: the gate scopes to the kc block, because the deepdoc native suites fail under the integration tag
     in the runner. The fake tier proves the check; MySQL proves the exclusion.
   - Named questions:
     - (1) Both fences: the token is checked inside the row lock, no write escapes, and there is no new MySQL lock
       order (the engine store only).
     - (2) Implementer brief challenge 3: no pin proves exclusion at `:1287`, because a check-then-commit mutant there
       passes K1/K4/K4m. Should a K5c cell (MySQL, completion path) be added, or recorded as a gap?
     - (3) Do K1/K2/K4/K5a/K5b actually assert what the design rows claim? Check that the hold is once-guarded and
       outside the lock.
     - (4) Is the lock-hold growth acceptable: engine Put/Delete per document under the row lock?

   Write the findings to `rc649_u4_diff_review_r1.md`. Round 2, if any: Neon, if its quota is back (check `*.err`);
   otherwise Sol.
2. Fold the review, then ff-merge `rc649/build` into `spike/go-qdrant-rc1` (no push).
3. **Deploy U4** to the lab: recipe `reference_lab_go_binary_deploy.md`, as for U3 in the ledger.
   - No `--migrate` needed (no schema change). No web change.
   - Preflight the queues and task rows; smoke; log scan.
4. Record the review cost and findings by origin in `trial_record.md`. Then tell the operator: U4 is weak evidence
   for credits (size note). They decide whether a larger stage is needed.
5. **Open acceptance items** (design §4):
   - A1, A2, A3, A4, A5, A5b and A7 isolate U1-U3 and can run on the deployed lab.
   - A6 waits for U5; A8 waits for U6.
   - A3, A5 and A5b need a deliberately broken model config. A3 is a lab write: back it up and use a throwaway
     dataset.
6. Then U4b (RC-672; design first, trace in `rc672_trace_20261212.md`), U6 and U5. U7 stays blocked. RC-673 waits on
   prod's RC-643 fix.

## State notes

- `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee` in the main checkout. The worktree's is
  `56e15ee7…`; it is untracked there and never staged.
- `AGENTS.md` is the operator's change and stays unstaged.
- `build-wp17/u4-work` belongs to the WP17 U4 unit, not RC-649; RC-649's evidence is under `rc649u4-*`.
