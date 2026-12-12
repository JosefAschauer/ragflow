# RC-649 U4 diff review brief (lead, 2026-12-12, session 12e)

Reviewer: `codex-code-reviewer` with `TIER: complex` (Astra, `gpt-6-astra`). One narrow pass on lock and fence code
(CLAUDE.md "Reviewer strength": concurrency, a strong reviewer is allowed once, on a diff, with named questions).
Round 2, if any: agy Neon if its quota is back, else Sol. Write findings incrementally to
`docs/develop/audits/rc649_u4_diff_review_r1.md` in the U3 review's shape: "Impact checked" first, then each finding
as UNIT / VERDICT / REASON / EVIDENCE (file:line) / SCOPE, then killed or downgraded findings.

## Hard facts (verified by the lead)

- Worktree `/home/jo/rf/ragflow_go-rc649`, branch `rc649/build`. Diff range `8ab68ee146..dc1762d38d`: one commit,
  3 files, +715/−2. The production change is `internal/ingestion/knowledge_compile/consumer.go`, +14/−2: both
  `commitWikiContributions` calls (`:875` retraction-only exit, `:1294` after `ProjectWikiGraph`) now run inside
  `c.withWriteLock(ctx, kb, token, …)` (`consumer.go:444-451`). The rest is two new test files:
  `rc649_fence_test.go` (fake tier: K1, K2, K3, K4) and `rc649_fence_mysql_integration_test.go`
  (`//go:build integration`: K4m, K5a, K5b).
- The worktree's CodeGraph index was synced this session. `codegraph callers commitWikiContributions` returns only
  `processBatch` at `:875` and `:1294`. Use the `codegraph` CLI in the worktree for callers/impact; Serena
  `find_referencing_symbols` from the main checkout `/home/jo/rf/ragflow_go` (its code equals the worktree's except
  for U4).
- `commitWikiContributions` (`wiki_contribution.go:442-460`) does `Put`/`Delete` per document on the engine-backed
  contribution store. It writes no MySQL.
- `mysqlScheduler.WithDatasetLock` (`scheduler.go:388-404`) holds the dataset row `FOR UPDATE` for the whole callback;
  `claimRow` takes the same row lock. `FakeScheduler.WithDatasetLock` (`:1132-1147`) holds a per-row mutex that
  `Claim` does not take: a fake-tier pin proves the token check at the site, not exclusion. Exclusion claims need the
  MySQL tier.
- Design: `docs/develop/audits/rc649_fix_design_20261211.md` §2.4 (from line 554), the row at line 178, and "Build
  note U4" (lines 77ff.), which corrects the K2/K5 fixture: only an absent or page-less stored contribution reaches
  the `:875` exit; a contribution with pages routes a delete to `:1294`.
- Implementer brief, with the pin table and the hold rules: `docs/develop/audits/rc649_u4_implementer_brief.md`.
- Gate evidence (lead-verified): `/home/jo/rf/ragflow-go-lab/build-wp17/rc649u4-evidence/`. The gate reads only the
  knowledge_compile block of each log (`*.kc`), because the deepdoc native suites fail under the integration tag in
  this runner (pre-existing, 13 FAIL lines on the base). Both `.kc` blocks: 0 FAIL, package `ok`. `mutants.tsv`: 7/7
  killed on the first run, including `my-check-then-commit-874` (killed by K5b). Every RED pin failed on the base.
- Implementer's brief challenges: (1) `wikiContributionTestProduct` hardcodes `doc-1`; (2) K5b's prescribed lease
  expiry would deadlock under the row lock on fixed code, so the implementer changed its timing; (3) no pin proves
  row-lock exclusion at `:1294`.
- No tests are to be run by the reviewer. Read-only.

## Named questions

1. **Fences.** At both sites: is the token compared inside the row lock and before any store write, so no
   `Put`/`Delete` escapes on a superseded or terminal claim? Does the error path return without acking, as the other
   `errClaimSuperseded` sites do? Is any new MySQL lock order introduced (the callback should touch the engine store
   only)? Is the deferred `flushArtifactVersion` correctly left unfenced (§2.4 D5)?
2. **Coverage gap at `:1294`.** A check-then-commit mutant at `:1294` (empty locked callback, commit outside) would
   pass K1, K4 and K4m. Should a K5c cell (MySQL, completion path, claim observed waiting while the commit is held)
   be added before merge, or recorded as a gap? Give the concrete failure the gap allows and how likely a future edit
   reintroduces it.
3. **Pin truth.** Do K1, K2, K4, K5a and K5b assert what their rows in the implementer brief claim? In particular:
   the hold is once-guarded, fires outside the lock (after the last fenced write before the commit has returned),
   and only worker 1 is held; K2 proves the `:875` exit (worker 1 never called its deduper factory); K5a reads
   `claim_token` and checks it is worker 2's before worker 1 is released; K5b proves the order with a sequence
   counter, not sleeps, and its changed lease-expiry timing (challenge 2) still proves that `Claim` waited on the row
   lock. Flag any pin that could pass on a wrong implementation, and any nondeterminism (timeouts, sleeps).
4. **Lock hold.** The commit now runs engine `Put`/`Delete` per document under the dataset row lock. Is that hold
   growth acceptable for batch sizes the consumer produces? Name the bound (batch size cap, store call latency) with
   file:line, and whether any claim or `WithDatasetLock` path has a timeout that a long commit could hit.

## Recorded gaps (do not report as U4 defects)

RC-670, RC-671, RC-672 (own unit U4b), RC-673, and the U3 gaps recorded in `rc649_u3_diff_review_r1.md`.

## Rules

Read-only. Verify every finding against the code before reporting it. Report "Impact checked" first. At most two
rounds.
