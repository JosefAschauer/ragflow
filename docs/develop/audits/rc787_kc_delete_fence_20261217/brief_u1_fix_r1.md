# RC-787 U1 fix round 1 (from Sol diff review r1)

## Hard facts (verified by the lead, 2026-12-17)

- Worktree `/home/jo/rf/ragflow_go-rc787`, branch `rc787/u1`, HEAD `22f86d6575` (U1, gate-green, 27/27 mutants).
  Base of the unit stays `6bcf7caf16`. Untracked `.codegraph/` and `.serena/` exist: never stage them.
- Review: `review_u1_diff_r1.md` (this directory). Verdict SHIP WITH FIXES. The lead verified F1-F3 against the code.
  F4 is not taken (the gap of at most the ~50 s lock wait sits inside the TTL/6 margin); record nothing for it.
- Gate: `/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc787u1_gate.sh`. The lead already added
  cell **K7** to `CELLS[ku]` and mutant **`ku-u1-expiry-ignores-stopped` → K7** to `MUT_CELLS`. Do not edit the gate.
- Go tests only through the gate (it calls `wp17run.sh`); never raw `go test`/`go build`. Never edit the gate or a
  file under test while a gate run is in flight.
- Build, `--api/--admin/--ingestor` help and LLD 20.1.8 were checked by the lead on `22f86d6575`
  (`u1_lead_closures.md`); you do not repeat them.
- Repo rules: `/home/jo/rf/ragflow_go/.claude/CLAUDE.md` (AGENTS.md digest). Impact first: `codegraph impact` on every
  symbol you change, run inside the worktree.

## Files you may change

`internal/ingestion/knowledge_compile/lease_keeper.go`, `internal/ingestion/knowledge_compile/wiki_dirty.go`
(comments only), `internal/ingestion/knowledge_compile/rc787_lease_test.go`,
`internal/ingestion/knowledge_compile/rc787_lease_mysql_integration_test.go`,
`internal/ingestion/task/rc787_dirty_fence_test.go`, and mutant patches under the evidence `mutants/` dir.
Anything else is a STOP.

## Fixes (each in the fixed shape)

**F1.** UNIT keeper. VERDICT FIX. REASON: `halt` calls `timer.Stop()` (`lease_keeper.go:221`), which does not stop
a callback that already started; that callback calls `lost` → `k.cancel(ErrDatasetLeaseLost)` (`:99-101`) without
checking `stopped`, so `leaseCtx` can be cancelled after `Finish` returned nil, and U2's folder read on `leaseCtx`
then fails. SCOPE: `lease_keeper.go` only.
- Make the expiry callback a named method (e.g. `expire(datasetID)`): it takes `k.mu`, returns if `k.stopped`,
  otherwise cancels while holding `k.mu`. `armTimer` uses it. The renewal goroutine's own loss path is unchanged
  (`halt` joins it before `Finish` reads the cause).
- Check that nothing cancelling under `k.mu` can deadlock: no `leaseCtx` callback (e.g. `context.AfterFunc`) may take
  `k.mu` synchronously. State what you found in the report.
- New cell **K7** in `rc787_lease_test.go`, named `TestRC787K7_<Description>`: an expiry callback that runs after
  `halt` (call `expire` directly after `Finish`/`halt`, deterministic, no sleeps) leaves `context.Cause(leaseCtx)`
  nil; and a control in the same test: `expire` before `halt` cancels with `ErrDatasetLeaseLost`.
- Mutant `ku-u1-expiry-ignores-stopped`: removes the `stopped` check from `expire`. K7 must fail.

**F2.** UNIT G6 pin. VERDICT FIX (test). REASON: the rival's `Exec` and `Commit` errors are ignored
(`rc787_lease_mysql_integration_test.go:362-363`); if the rival were the deadlock victim, G6 would pass without any
retry. SCOPE: that test file.
- Capture both errors and fail the test (`t.Error`, from the goroutine through a channel or after `rivalDone`) if
  either is non-nil.

**F3.** UNIT W9 worker subtest. VERDICT FIX (test). REASON: `Provision` installs the real scheduler, so
`publisher.calls != 0` (`rc787_dirty_fence_test.go:174`) can never fail. SCOPE: that test file.
- Read `publishEntry` to see what a `Publish` writes. Snapshot that state for the dataset before the compile (the
  lease row itself exists: do not assert "no kc row"), and assert it is unchanged after the refusal. Drop the vacuous
  `publisher.calls` term from that subtest only.
- The existing mutant `tu-u1-fence-no-lease-check` must now make **this subtest** fail too (check its `--- FAIL:`
  line by subtest name in `mutant_tu-u1-fence-no-lease-check.log`). Quote it in the report.

**F5.** UNIT comment. VERDICT NIT. `wiki_dirty.go:219` (and the same wording at `LockWikiDirtyForDeleteTx`'s doc or
`lockDirtyRows` if present): "no gap lock" is not always true; a row deleted between the plain read and the locking
read leaves a gap lock on its key. Reword to say so (bounded wait, no cycle found).

**F6.** UNIT comment. VERDICT NIT. `wiki_dirty.go:270` (and `:296` if it repeats it): "only a claim taken after a
lapse can be" running is too narrow. A claim statement whose snapshot predates the lease also gets there, and the
check then returns a retryable `ErrDatasetLeaseLost` under a live lease. Reword.

## Fixed command list (stop on the first failure)

Run from `/home/jo/rf/ragflow_go-rc787`, `G=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc787u1_gate.sh`.

1. `cp -a /home/jo/rf/ragflow-go-lab/build-wp17/rc787u1-evidence /home/jo/rf/ragflow-go-lab/build-wp17/rc787u1-evidence-r0`
   (keep round-0 evidence).
2. Impact: `codegraph impact` on `DeleteLeaseKeeper.armTimer`, `DeleteLeaseKeeper.lost`, `DeleteLeaseKeeper.halt`.
3. Implement F1, F2, F3, F5, F6.
4. `bash $G go`; `bash $G unit ku`; `bash $G unit tu`; `bash $G it ki`; `bash $G it ti`.
5. Commit a **new** commit (do not amend) with explicit paths:
   `fix(kc): RC-787 U1 review r1 (keeper expiry after halt, G6 rival errors, W9 worker assertion)`, trailer
   `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
6. Mutants: write `ku-u1-expiry-ignores-stopped.patch` as a `git diff` against the new HEAD. Then check every existing
   patch with `git apply --check`; for any that no longer applies, regenerate it against the new HEAD **with the same
   semantics** (same step removed) and list it in the report. Then `bash $G mutants`: 28/28 KILLED.
7. `git status --short` shows no tracked change.

## Report

Append a section `## Fix round 1` to `u1_impl_report.md`: the new SHA; every gate `ok`/`STOP` line verbatim; the
mutants table; regenerated patches; the deadlock check of F1; the F3 subtest's FAIL line under its mutant; anything
UNVERIFIED; failures in the fixed shape UNIT, VERDICT, REASON, EVIDENCE, SCOPE. Return a short summary.
