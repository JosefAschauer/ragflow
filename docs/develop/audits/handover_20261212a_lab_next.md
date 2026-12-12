# Handover 2026-12-12a (lab session): RC-649 U3a + U3b built; U3 review next

Supersedes 11o. Next free register number: **RC-698**.

## State

- **RC-649 U3.**
  - Worktree `/home/jo/rf/ragflow_go-rc649`, branch `rc649/build`, base `6bef17d1a0`, which was fast-forwarded to
    the main checkout's tip before U3. Commits: U3a `128000d5b3` and U3b `227dfcfb12`. Not merged or pushed. The
    worktree's CodeGraph index was synced before U3 and not re-synced after it: run `codegraph sync` there before the
    review.
  - Implementer results are summarized in `docs/develop/audits/rc649_u3_review_brief.md` ("Hard facts"): unit tier
    exit 0; MySQL tier ok, with runner exit 1 only from `internal/deepdoc/native` (gitignored testdata, pre-existing);
    all 43 + 17 mutants killed.
  - The implementer agent finished after U3b; a new one is needed for U3c.
- **Lead work this session:**
  - RC-672 trace `rc672_trace_20261212.md`: wiki and nav are handled, and the residual is structure ghosts plus stale
    non-wiki `source_doc_ids`. It becomes its own unit **U4b**, designed after U4. The trace notes why the obvious fix
    breaks re-parse.
  - U3c T22 premise read (RED holds) and a deploy note in `rc649_u3_implementer_brief.md`: no lab deploy of U3a/U3b
    without U3c.
  - Registered RC-696 (prod relay, prod B / lab D) and RC-697 (lab C: a user delete publishes `doc_deleted` with nil
    variants, which is dropped), plus a `RebuildDataset` record.
- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged). `AGENTS.md` is the operator's
  modification and stays unstaged.

## Operator decisions this session (memory updated)

- **Round-2 reviews go to agy Neon** until told otherwise (`feedback_neon_default_reviewer.md`). Round 1 stays on
  Terra/Sol. This was said in the lab and relayed to prod as "not confirmed for prod".
- **Scripted-steps trial** (`project_scripted_steps_trial.md`, from paper arXiv 2610.32813):
  1. Write one script for fixed command sequences, starting with worktree setup (ff, `codegraph sync`, anchor
     checks).
  2. Give the implementer brief a fixed command list with stop-on-failure guards.
  - Earlier handoffs were rejected.
  - Measure U3c against the baseline, then **summarize to the operator before continuing**. Only after a success
    does prod adopt it.
  - Baseline: the implementer used ~278k subagent tokens and 146 tool calls for U3a alone, and 353k tokens and 190
    tool calls cumulative for U3a+U3b in one agent. The lead side is not counted separately.

## Next

1. `codegraph sync` in the worktree. Then run the U3 review: `codex-code-reviewer` with `TIER: regular` (Sol), using
   the brief `rc649_u3_review_brief.md`. Output goes to `rc649_u3_diff_review_r1.md`. Verify each finding against
   the code. Any round 2 goes to Neon; check its quota in `*.err` first. Its reset was about 12-12 23:00Z to 12-13
   02Z.
2. Write the trial tooling: the worktree-setup script, and the fixed-command-list section for the U3c brief. Then
   write the U3c brief: T21, T22, the status-service `failed` mapping, the stale "Error is NOT a fifth state"
   comment, and the web gate (jest, vite build, bundle load with zero page errors). Spawn the U3c implementer and
   record its turns, tokens and tool calls.
3. Summarize the trial to the operator, then continue.
4. Merge U3 (a, b and c) after review. Before a lab deploy: design §4's queue check, and `--migrate` with the app
   stopped (`claim_attempts` column; servers refuse to start without it).
5. Then U4 (§2.4), U4b (RC-672), U6, U5. U7 stays blocked. RC-673 waits on prod's RC-643 fix.
