# RC-649 U3 diff review brief (lead, 2026-12-12) — DRAFT until U3a/U3b report

Reviewer: `codex-code-reviewer` with `TIER: regular` (Sol, `gpt-6.2-sol`). It is a state-machine diff, and 11n's rule
sends that to Sol. One pass for U3a+U3b together, or one per stage if U3b lands much later. Round 2, if any, goes to agy
Neon (operator, 2026-12-12: "Second review goes to neon from now on until i tell otherwise"). Write findings
incrementally to `docs/develop/audits/rc649_u3_diff_review_r1.md` in the U2 review's shape: Impact checked, then
findings as UNIT / VERDICT / REASON / EVIDENCE / SCOPE, then killed or downgraded findings.

## Hard facts

- Worktree `/home/jo/rf/ragflow_go-rc649`, branch `rc649/build`. Its base is `6bef17d1a0`: the lead fast-forwarded
  it to `spike/go-qdrant-rc1` before U3, and the delta from `4c4c9ee052` was docs-only. Diff range:
  `6bef17d1a0..<U3 tip>` (fill in from the implementer report).
- The worktree has a CodeGraph index (`codegraph sync` run on 2026-12-12). Use the `codegraph` CLI there for
  callers/impact. For callback or method-value sites, Serena `find_referencing_symbols` runs from the main checkout,
  whose code equals the worktree's except for U3.
- Design: `docs/develop/audits/rc649_fix_design_20261211.md` §2.3 (lines 442-546). The A/OQ rows at 150-160 and
  720-765 bind: A3 N=3 counted at claim, one budget per dataset row; OQ8 (b) only `doc_deleted`, `doc_enabled`,
  `doc_disabled` and the retry endpoint re-arm, and `doc_completed` does not.
- Implementer brief: `docs/develop/audits/rc649_u3_implementer_brief.md`.
- `FakeScheduler.WithDatasetLock` does not exclude `Claim` (design §2.4 F7). A fake-tier pin proves that a check
  exists, not that something is excluded. Exclusion claims need the MySQL tier.
- No tests are to be run by the reviewer. The implementer's `-v` PASS/FAIL lines are in its report (paste here).

## Named questions

1. **Lock / retry.** For each write U3 adds or changes (claim cap, terminal transition, `Ack` reset, re-arm in
   `publishEntry`, retry endpoint, `CancelInflight` / `EndRestoreLease` keeping `failed`, every `classifyExit` row,
   `ReleaseClaim`, the shutdown release, the `SetError("ack failed: …")`):
   - is it under the dataset row lock, or does it carry a token check?
   - Can any path refund or charge an attempt for a claim it does not own?
   - Can a row reach `failed` with a live claim token, or leave `failed` without one of the four re-arm triggers?
2. **Retry endpoint gate.** The route `POST /api/v1/datasets/:dataset_id/compilation/retry` and its auth are a lead
   assumption, not design. Check that the gate equals the nearest dataset-write route's dataset access check
   (implementer names it with file:line). Check that a non-failed row is a no-op success and that no other
   mechanism was added.
3. **Writers.** The writer set of `state` and `claim_attempts` on the U3 tip equals W1-W14 plus the U1 publishers.
   Every whole-row `Save` of `KnowledgeCompileDataset` is covered by T3.
4. **Migration.** The `MigrateForkSteps` step and its `ForkStepsReady` check are idempotent, and they leave existing
   rows claimable.

## Recorded gaps (do not report as U3 defects)

RC-670, RC-671, RC-672 (traced in `rc672_trace_20261212.md`; own unit U4b), RC-673. U4's fence of
`commitWikiContributions` is not in U3.

## Rules

Read-only. Verify every finding against the code before reporting it. Report "Impact checked" first. At most two
rounds.
