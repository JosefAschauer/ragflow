# RC-805 stage u3: the user route skips a gone dataset's lease

## Hard facts (verified by the lead, 2026-12-17)

- Worktree `/home/jo/rf/ragflow_go-rc787u3`, branch `rc787/u3`, HEAD `e6e7978e63` (U3 plus the admin 409 fix,
  gate-green on the old U1 `12b7d425a4`). Untracked `.codegraph/` and `.serena/` exist: never stage them.
- U1 is now at **`fdc92b990e`** on `rc787/u1` (RC-805 stage u1: two-phase take, `ErrDatasetGone`, L6/L6m/L7m).
  It touched only `internal/ingestion/knowledge_compile/` and `internal/ingestion/task/*_test.go`; U3 touched
  neither, so the merge is expected to be clean. A conflict is a STOP.
- Design: `rc805_design.md` (this directory), closed at Astra r1. This stage is design §2.3 only. No new pin: the
  gone branch is pinned on u5 (X3 and `di-u5-user-gone-not-skipped`). Do not touch `crud.go` or any
  `knowledge_compile` file.
- The take site: the lease loop in `internal/service/user_delete.go:321-331` (`BeginDeleteLease` at `:322`), over
  the sorted `data.datasetIDs`. `common.Info` with `zap` fields is the file's info log (`:152`); `errors` is
  imported. `ErrDatasetGone` is returned unwrapped by `BeginDeleteLease` (match with `errors.Is`).
- What follows from `continue` (design §2.3, §3): no `keeper.Add`, no `leaseTokens` entry, no revoke for that id;
  `leasedDatasetIDs` omits it, so neither `CheckDatasetLeaseTx` nor `LockWikiDirtyForDeleteTx` runs for it.
  `data.datasetIDs` and `data.datasets` are unchanged.
- Gate: `/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc787u23_gate.sh`, run with
  `U=u3 BASE=fdc92b990e`. The lead already added L6, K7 (`ku`) and L6m, L7m (`ki`) to its U1 regression cells,
  added `internal/admin/handler.go` (the admin 409 commit's file) to the u3 allowlist, and filled `KNOWN_FAIL` from
  a base dry run on `fdc92b990e`. Do not edit the gate. Every run goes through the gate (it calls `wp17run.sh`,
  which serializes on a lock shared with the u2 implementer: waits are normal). Never raw `go test`/`go build`.
  Never edit a file under test while a gate run is in flight.
- The gate stops a subcommand at its first failing key. After a fix, rerun that key, then the keys after it.
- Repo rules: `/home/jo/rf/ragflow_go/.claude/CLAUDE.md` (AGENTS.md digest). Impact first: `codegraph impact` on
  what you change, run inside the worktree after `codegraph sync`.
- A brief's facts can be wrong. If one does not match the code, stop and say so; do not work around it.

## Files you may change

`internal/service/user_delete.go` (the §2.3 hunk only), the gate's u3 allowlist test files (only for the fixture
seeds of step 4), and mutant patches under `$EV/mutants/`. Anything else is a STOP (`internal/admin/handler.go`
is allowlisted for the earlier commit, not for edits).

## Change (design §2.3)

In the lease loop, right after the take and before the existing `if err != nil`:

```go
if errors.Is(err, knowledge_compile.ErrDatasetGone) {
	// <one or two lines: the dataset route already deleted it; it is not leased, so the commit-time
	// checks skip it, and the row deletes by id match nothing>
	common.Info("user delete: dataset already deleted, no delete lease taken", zap.String("dataset_id", id))
	continue
}
```

Update the loop's comment so it says what a gone dataset answers. `deleteUserErrorCode` is unchanged.

## Fallout rule (step 3)

After the merge and before the route edit, a failing test is one of three cases:

1. **Its fixture never seeded the knowledgebase row** of a dataset it leases. Fix by seeding that row in the
   fixture (`rc787uEnv.create` or the test's own kb insert; `seedKnowledgebases` is in `knowledge_compile`'s test
   package and is not visible here). No assertion changes.
2. **The dataset really is gone at the take** (the test's shape deletes the kb row before the route takes the
   lease). Do not seed it. Record it; it must turn green after the route edit (step 6). If it does not, STOP.
3. **Anything that needs an assertion change.** STOP: report it and do not change the assertion.

## Fixed command list (stop on the first failure that the fallout rule does not cover)

Run from `/home/jo/rf/ragflow_go-rc787u3`. `G=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc787u23_gate.sh`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc787u3-evidence`, and `export U=u3 BASE=fdc92b990e`.

1. `cp -a $EV ${EV}-pre-rc805`. It must not already exist; if it does, stop.
2. `git merge --no-ff fdc92b990e -m "merge rc787/u1 (RC-805 two-phase lease take) into rc787/u3"` with the trailer
   `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. Then `codegraph sync`.
3. Fallout run, before any route edit: `bash $G go; bash $G unit; bash $G it`. Classify every failing test by the
   fallout rule, by name and message.
4. Case-1 seeds only. If there were any, rerun the failing keys, then commit with explicit paths:
   `test(user): seed the knowledgebase rows RC-805's lease take now reads`.
5. Impact: `codegraph impact preStage` (`userDeletionData.preStage`, `user_delete.go:289`, owns the lease loop) and
   `codegraph callers BeginDeleteLease`. Then make the §2.3 change.
6. `bash $G go; bash $G unit; bash $G it`. Every key must be `ok`. Case-2 tests from step 3 must now pass.
7. Commit with explicit paths (never `git add -A`):
   `fix(user): RC-805 the user delete skips the lease of a dataset that is already gone`, trailer as in step 2.
8. `git apply --check` every patch in `$EV/mutants/` against the new HEAD. Regenerate any that no longer applies
   (expected: `su-u3-no-lease-take`, `si-u3-no-lease-take` and possibly `su-u3-add-after-revoke`, whose hunk you
   edited) **with the same semantics** and list each in the report. Then `bash $G mutants`: 13/13 KILLED.
9. `git status --short` shows no tracked change.

## Report

Append a section `## RC-805 (stage u3)` to `u3_impl_report.md` in this directory. It holds:

- the merge SHA and the fix SHA (and the seed commit's SHA, if any);
- the impact output summary;
- the fallout list from step 3: each test, its case (1, 2 or 3) and, for case 1, the seed;
- every gate `ok`/`STOP` line of steps 6 and 8, verbatim;
- the mutants table and any regenerated patches;
- anything UNVERIFIED;
- every failure in the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (file:line or command output), SCOPE.

Return a short summary.

## Lead amendment A1 (2026-12-17, after the step-3 STOP on `it-si`)

`TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL` paused on U1's phase-2 `SELECT id FROM knowledgebase … FOR
SHARE` (the take), outside the row transaction, so the run request never waited (`rc787u3-evidence/it_si.log:6759-6762`).
**Fallout case 4 (harness pause point):** arm the pause after the lease loop through `userDeleteLeasedSeam` (precedent
`rc787_user_delete_mysql_integration_test.go:75`), no assertion change. Before the merge the take's only locking read
was on the kc table, which is not in `lockOrderRanked`, so this restores the old pause point. The same fix is allowed
for another test of the same shape inside the allowlist; anything else is a STOP. Commit the fix on its own.
