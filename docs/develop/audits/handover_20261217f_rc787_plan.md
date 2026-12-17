# Handover 2026-12-17f (lab session): RC-787/777/792 delete-fence plan r1, round 2 next

This replaces 17e. The next free register number is still **RC-799**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `python3 ~/.claude/tools/daily_budget.py` before every launch. At 17f: weekly 79 %, exit 0.

## Done this session

- **Plan r0 → r1** for the shared compile-claim fix: `docs/develop/audits/rc787_kc_delete_fence_20261217/`.
  - Commits: `9051110511` (r0 + `writer_enumeration.md`), `671043357a` (r1 + `review_r1.md`).
  - Mechanism: a `delete:` dataset lease built on `BeginRestoreLease`'s body.
    - It is taken before the first destructive step and renewed by a keeper.
    - The wiki-dirty worker skips it and has its running claims revoked by key.
    - The row transaction checks the token, with the kc row still the last lock (A4), then deletes the kc,
      backlog and inflight rows, the dirty rows and `file_commit` rows (dataset route).
    - The kc row is created only under a knowledgebase row read `FOR SHARE`.
  - Sol r1 verdict SHIP WITH FIXES (Codex said REWORK). All eight findings were verified by the reviewer and
    applied in r1.
- Advisor-checked before writing; the fable method (plan mode) was followed.

## Surprises found

- `BeginRestoreLease`, `RebuildDataset` and `WithDatasetRewriteLock` have no production caller in this tree. They
  are an enterprise-repository contract, so their exported names stay.
- The wiki-dirty worker (`wiki_dirty.go`) is a second compile writer. It skips only `restore:` leases and
  publishes, which recreates the kc row. The dataset delete never removes its rows.
- Residuals R1-R8 are in plan §5. R2 (the dataset delete leaves `pipeline_operation_log` rows by `kb_id`), R6
  (`PublishDeleted(..., nil, nil)` at `user_delete.go:326` is dropped) and R8 (owner-tenant kc rows) are register
  candidates. Check for duplicates, then register them.

## Next

1. **Round-2 review of plan r1, the last one (cap 2).** Lab rule (memory `feedback_neon_default_reviewer.md`):
   round 2 goes to Neon (agy headless; recipe in `reference_agy_neon_headless_review.md`). Scope the brief to the
   r1 diff (`git diff 9051110511 671043357a -- docs/develop/audits/rc787_kc_delete_fence_20261217/plan.md`).
   Questions:
   - Is the kc-row creation guard sound? It reads the knowledgebase row `FOR SHARE` before the kc row `FOR UPDATE`,
     in `publishEntry` and `EnsureScheduled`. Weigh the contention on the knowledgebase row against a
     create-path-only variant, which reverses the lock order.
   - Does the keeper close F3/F4?
   - Does the commit-time running-dirty check close S10c?
   Round 2 ends with the remaining risk, classed as regression or pre-existing. The operator then decides.
2. After round 2: implement U1 (Sonnet implementer, worktree `/home/jo/rf/ragflow_go-rc787`, `codegraph init`
   first). Then U2 and U3 in parallel (disjoint files), then one Astra pass on the U2/U3 diff (state machine).
3. Optional, carried: a Sol review of the RC-783/796/797/798 and RC-777/334 entry text.

## Open question for the operator (asked in 17f's report; still unanswered)

- **RC-798:** fix before go-live (A) or leave it at C? A fix plan is a security plan, which routes to
  `Mythos_session`. That session is not listed in `ListAgents`; never substitute it silently.

## Carried (unchanged from 17e)

- RC-334 (e), the lab residual: not traced.
- RC-68's deferred live checks at P-SYNC.
- RC-748 and RC-749's prod classes.
- RC-771's lab residual.
- The optional U7d D3 mutant.
- RC-775's trigger items.
- RC-767's measurement (needs the operator's OK).
- The operator's `AGENTS.md` change stays unstaged.
