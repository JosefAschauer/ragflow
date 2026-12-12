# RC-699 diff review r1 (commit 49d74d464d, branch rc699/fold-log)

Reviewer: codex gpt-6.1-terra, high effort (profile: default; Codex 0.177.3; read-only; tree unchanged after the run).
Tier: regular. Model per the invoker's brief (operator rule 2026-12-11, Terra for routine reviews), not the agent file's
default gpt-6.2-sol. Every finding below was checked against the code by the agent; Codex's two findings are kept with
narrowed severity, and F3 was added by the agent.

## Impact checked

- `mysqlScheduler.claimRow` (codegraph callers): `Claim` (scheduler.go:517) and `TryClaim` (scheduler.go:841). The
  other `claimRow` hit is an unrelated test helper in internal/agentic_rag.
- Inflight writers (grep of the entity table, Go only): `claimRow` appends (scheduler.go:478). Readers and deleters:
  `foldInflightToHead` (scheduler.go:261), called by `claimRow` (:428), `CancelInflight` (:715) and `BeginRestoreLease`
  (restore_lease.go:126); `Ack` (scheduler.go:553-558); `findClaimableID` (:867).
- Unacked exits that keep inflight for the next claim: shutdown `ReleaseClaim` (consumer.go:366-373, scheduler.go:779-801),
  rebuild-pause release (consumer.go processClaim `paused` branch), lost heartbeat (consumer.go:379), batch error
  (consumer.go:389), ack failed (consumer.go:395), and a worker killed with its lease (expiry).
- Literal readers: `rtk proxy grep -rn "reclaimed expired inflight\|reclaimed_entries\|claim folded unacked"` over the worktree
  (Go: scheduler.go:435 and rc649_order_test.go:522 only; the rest is docs and audits) and over the main checkout's untracked
  acceptance harness `docs/develop/audits/rc649_acceptance_20261212/` (see F3).

## Question 1: the new log

VERIFIED correct against the RC-699 fix shape (register lines 12394-12410).
- Message `knowledge_compile: claim folded unacked inflight entries to the backlog head` is distinct from the removed
  sweeper's and parallel to the cancel and restore siblings (scheduler.go:737, restore_lease.go:145).
- Fields: `dataset_id`, `tenant_id`, `folded_entries` (same key as the siblings), `claim_attempts`.
- `row.ClaimAttempts` is read at scheduler.go:439, before the increment at :495, so it is the value the previous claim left
  (after a shutdown/rebuild-pause release, one less: scheduler.go:795-797). The comment at :433-434 says so.
- Level Warn is kept from the previous claim fold; siblings are Info. Not a defect (the claim fold marks a retried batch).
- Logged inside the claim transaction before commit (pre-existing, noted in rc649_u1_diff_review_r1.md:60); see F2.
- Pin: TestRC649FoldLogsTheFoldedCount asserts message, level, `folded_entries`=1, `tenant_id`, `claim_attempts`=1.

## Findings

### F1
- UNIT: design §4 A2 criterion (ii) (docs/develop/audits/rc649_fix_design_20261211.md:766)
- VERDICT: Low. Correct for the procedure as run; the step-3 gate in the text does not exclude one path that breaks it.
- REASON: (ii) "exactly one fold line at the first claim after the restart, with `claim_attempts` 1" holds when the step-3
  claim is the only unacked claim since the step-1 ack (ack resets attempts, scheduler.go:575; the killed claim leaves 1).
  The text gates the kill only on "before the acked dataset batch line". If the step-3 batch fails first ("batch
  processing failed, leaving batch for retry", consumer.go:389; the lease is kept) and the same ingestor reclaims it after
  the lease expires, that reclaim logs a fold (attempts 1) and the post-restart fold then logs `claim_attempts` 2. Codex's
  other variant (graceful stop releasing another live batch) does not apply: step 1 waits for the ack before the stop.
- EVIDENCE: scheduler.go:428-440, :495, :575; consumer.go:389-394; a2.sh's hold gate already requires
  "ack/fail lines=0" before the kill (res/a2/result.txt: "step 3 gate ... ack/fail lines=0").
- SCOPE: design text only: step 3 reads "before the acked dataset batch or batch processing failed line"; no code change.

### F2
- UNIT: design §4 log-scan item (docs/develop/audits/rc649_fix_design_20261211.md:778)
- VERDICT: Low. The stated one-to-one relation ("one line per claim that follows an unacked batch (failed, released on
  shutdown, or lost with its worker), with no fold line otherwise") is inexact in both directions.
- REASON: (a) More causes produce a claim fold line than the parenthetical lists: a rebuild-pause release
  (processClaim `paused` branch calls releaseClaim), a lost heartbeat (consumer.go:379) and a failed ack (consumer.go:395).
  (b) An unacked batch is followed by no claim fold line when `CancelInflight` (scheduler.go:715, rebuild) or
  `BeginRestoreLease` (restore_lease.go:126) folds it first; those log their own fold lines. (c) A fold at the attempt cap
  logs the line and goes terminal without a claim (scheduler.go:456-471). (d) The line is logged before commit, so a DB
  error later in the claim transaction rolls the fold back and the retry logs it again (pre-existing). The direction that
  matters for a scan, "no fold line without unacked inflight entries", is correct: only claimRow writes inflight and Ack
  deletes it.
- EVIDENCE: scheduler.go:428-440, :456-471, :715, :779-801; restore_lease.go:126, :144-147; consumer.go:366-395.
- SCOPE: design text only: state the scan as "every claim fold line follows an unacked claim of that dataset (any non-ack
  exit), the count is at most the number of unacked claims; cancel and restore folds log their own messages". No code change.

### F3
- UNIT: acceptance harness readers of the old literal (main checkout, untracked:
  docs/develop/audits/rc649_acceptance_20261212/)
- VERDICT: Medium for the A2 re-run. The brief's fact "no script reads it" is wrong.
- REASON: a2.sh:97 counts only `reclaimed expired inflight lease`; on the fixed binary it reports 0 and never checks the
  new half of (ii) (exactly one `claim folded unacked inflight entries to the backlog head`, `claim_attempts` 1).
  a1.sh:34 and a5b.sh:22 select log lines with `grep -aE "...|reclaimed"`; they will silently stop capturing fold lines.
  No Go code, scanner, web code or `reclaimed_entries` reader exists (worktree grep).
- EVIDENCE: `grep -n "reclaimed" a1.sh a2.sh a5b.sh` -> a1.sh:34, a2.sh:97, a5b.sh:22.
- SCOPE: those three scripts (add the new message and its `claim_attempts` to a2.sh's check; add `folded` to the a1/a5b
  patterns) before the A2/scan re-run. Not part of commit 49d74d464d.

## Verified clean
- Message identity, field set, `claim_attempts` timing and pin (question 1).
- No Go, web or script reader of the `reclaimed_entries` key; the old literal survives only in historical audits, the
  ledger and the register (correct as history).
- Codex left the worktree unchanged (`git status --short`: only `.codegraph/`, `.serena/` untracked as before).

## Tests touched
- rc649_order_test.go TestRC649FoldLogsTheFoldedCount (claim subtest). The invoker ran the package unit tier (ok) and
  killed the `claim_attempts+1` mutant; not re-run by this review.

## Verdict
FIX (docs and harness only): the code change and pin SHIP as is. F1 and F2 are one-line design-text corrections; F3 must be
done before the A2 and log-scan re-run, or the re-run cannot observe the new criterion.
