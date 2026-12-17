# RC-805 stage u1: a lease take creates no kc row for a gone dataset

## Hard facts (verified by the lead, 2026-12-17)

- Worktree `/home/jo/rf/ragflow_go-rc787`, branch `rc787/u1`, HEAD `12b7d425a4` (U1 plus fix round 1, gate-green).
  The unit's base stays `6bcf7caf16`. Untracked `.codegraph/` and `.serena/` exist: never stage them.
- Design: `rc805_design.md` (this directory), closed at Astra r1. This stage is design §2.1, §4 (L6, L6m, L7m and the
  three u1 mutants) and §5. §2.2, §2.3 and X5 belong to later stages: do not touch `crud.go` or `user_delete.go`.
- `internal/ingestion/knowledge_compile/` is identical on `rc787/u1` and `rc787/u5`, so the design's line numbers
  hold here: `beginDatasetLease` is `restore_lease.go:167-231`; `publishPhase2Hook` and `knowledgebaseExistsShared`
  are `scheduler.go:361-378`; publish phase 2 is `scheduler.go:418-448` (your model for the new phase 2).
- Gate: `/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc787u1_gate.sh`. The lead already added
  cells **L6** (`ku`), **L6m** and **L7m** (`ki`), and the mutants `ku-u1-take-creates-without-kb` → L6,
  `ki-u1-take-creates-without-kb` → L6m, `ki-u1-phase2-no-takeover-check` → L7m and
  `ki-u1-take-kb-read-not-locking` → L6m. Do not edit the gate. A cell is the text between `TestRC787` and the
  first `_`, so name the tests `TestRC787L6_<Description>`, `TestRC787L6m_<Description>` and
  `TestRC787L7m_<Description>`.
- Go tests only through the gate (it calls `wp17run.sh`); never raw `go test`/`go build`. Never edit the gate or a
  file under test while a gate run is in flight.
- Non-test callers of the take: none on this branch. Test callers (all of them, grep of
  `Begin(Restore|Delete)Lease` in `*_test.go`): `restore_lease_test.go` (`"ds-1"` at `:88`, `:191`, `:233`),
  `rc649_order_test.go` and `rc649_terminal_test.go` (`orderKB`), `rc787_lease_test.go`,
  `rc787_lease_mysql_integration_test.go`, `task/rc787_dirty_fence_test.go`; `arch_test.go:66` is a comment.
- The existing u1 mutants that touch `restore_lease.go` patch `leaseRefused`, the expiry check, the touch and the
  busy alias, not the take's body. `leaseRefused` serves both phases after the change, so they keep cutting
  both. If one no longer applies, regenerate it with the same semantics.
- Fixtures: `openLeaseTestDB` (`restore_lease_test.go:58`) seeds only `orderKB`'s knowledgebase row.
  `rc787OpenMySQL` (`rc787_lease_mysql_integration_test.go:25`) does not migrate `knowledgebase`.
  `seedKnowledgebases` (`rc787_fixture_test.go:15`) migrates it and inserts rows.
- Repo rules: `/home/jo/rf/ragflow_go/.claude/CLAUDE.md` (AGENTS.md digest). Impact first: `codegraph impact` on
  every symbol you change, run inside the worktree.
- A brief's facts can be wrong. If one does not match the code, stop and say so; do not work around it.

## Files you may change

`internal/ingestion/knowledge_compile/restore_lease.go`, `internal/ingestion/knowledge_compile/*_test.go`,
`internal/ingestion/task/*_test.go`, and mutant patches under `$EV/mutants/`. Anything else is a STOP.

## Change (design §2.1)

1. **`ErrDatasetGone`** (new exported sentinel in `restore_lease.go`): the dataset has no knowledgebase row.
2. **Phase 1** is today's transaction body for a found row: kc `SELECT … FOR UPDATE`, the takeover check, fold,
   save. On a miss it returns with nothing written and commits.
3. **`beginLeasePhase2Hook func()`**, a package var, nil in production, documented like `publishPhase2Hook`. It
   runs **after phase 1's transaction returned on a miss and before phase 2's transaction opens**: outside both
   transactions.
4. **Phase 2** (new transaction, on a miss only):
   1. `knowledgebaseExistsShared(tx, datasetID)`. If it reports gone, return `ErrDatasetGone`; nothing is written.
   2. `Create` with `OnConflict DoNothing`, then the read-back `FOR UPDATE`. A miss is the existing "the
      scheduling row disappeared" error.
   3. The takeover check (`leaseRefused` with the live-expiry condition) on the row as read.
   4. `foldInflightToHead`, then `Save`.

   Share the check, fold and save between the phases (one helper). Do not copy them.
5. **Error mapping:** `ErrDatasetGone` is returned as is (`"", ErrDatasetGone`, matchable with `errors.Is`), like
   the busy path. It must not be wrapped as "take the … lease" or mapped by `isLeaseConflict`. Busy and conflict
   handling are otherwise unchanged. No retry loop.
6. **Doc comments:** `BeginDeleteLease`, `BeginRestoreLease` and `beginDatasetLease` say what a gone dataset
   answers and that the take creates no row for it. Remove the sentence about rolling back "a row it just created".

## Pins (design §4)

- **L6** (`rc787_lease_test.go`, sqlite): no kc row and no kb row for a fresh dataset id. `BeginDeleteLease` and
  `BeginRestoreLease` both return `ErrDatasetGone` (`errors.Is`) and an empty token, and no kc row exists for the
  id after each.
- **L6m** (`rc787_lease_mysql_integration_test.go`): template G3 (`:245`). Seed the kb row, no kc row. A held
  transaction deletes the kb row, uncommitted. `BeginDeleteLease` runs in a goroutine and
  `mysqltest.AwaitLockWait` must see it waiting, otherwise fail. Commit the delete. The take returns
  `ErrDatasetGone`, and no kc row exists.
- **L7m** (`rc787_lease_mysql_integration_test.go`): seed the kb row, no kc row. Set `beginLeasePhase2Hook`
  (restore it in `t.Cleanup`) to commit, on `db` outside the take, a kc row for the dataset with
  `ClaimOwner = DeleteLeaseOwnerPrefix+"other"`, a token and a live expiry. Run the hook once only. Then
  `BeginDeleteLease` returns `ErrDatasetLeaseBusy`, and the row still carries the `delete:other` owner, token and
  expiry (not overwritten).

## Mutants (patches as `git diff` against your new HEAD)

| File | Patch | Must fail |
|---|---|---|
| `ku-u1-take-creates-without-kb.patch` | phase 2 skips the knowledgebase check | L6 |
| `ki-u1-take-creates-without-kb.patch` | the same diff | L6m |
| `ki-u1-phase2-no-takeover-check.patch` | phase 2 skips the takeover check on the row it read back (phase 1's check stays) | L7m |
| `ki-u1-take-kb-read-not-locking.patch` | phase 2 reads the knowledgebase row without `FOR SHARE` (a plain read, inline in the take; `knowledgebaseExistsShared` itself stays unchanged for publish) | L6m |

If the not-locking mutant survives L6m, stop and report the statement log (design §7). Do not change L6m to make
it die.

## Fixed command list (stop on the first failure)

Run from `/home/jo/rf/ragflow_go-rc787`. `G=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc787u1_gate.sh`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc787u1-evidence`.

1. `cp -a $EV ${EV}-pre-rc805` (keep the fix-round-1 evidence). It must not already exist; if it does, stop.
2. Impact: `codegraph impact beginDatasetLease`, `codegraph impact BeginDeleteLease`,
   `codegraph impact BeginRestoreLease`.
3. Implement the change (no pins yet). Measure the blast radius (design §5):
   `bash $G go; bash $G unit ku; bash $G unit tu; bash $G it ki; bash $G it ti`. The cells L6/L6m/L7m do not
   exist yet, so each step reports them missing. Record every *other* failing test by name and message in the
   report as the §5 list.
4. Fix each listed failure **by seeding the knowledgebase row only**: `seedKnowledgebases` in the test or its
   fixture, and migrating `knowledgebase` in `rc787OpenMySQL` (or seeding there). A failure that needs any
   assertion change is a STOP: report it and do not change the assertion.
5. Add L6, L6m and L7m.
6. `bash $G go; bash $G unit; bash $G it ki; bash $G it ti`. `unit` with no key runs all ten unit keys.
7. Commit a **new** commit with explicit paths (never `git add -A`):
   `fix(kc): RC-805 lease take creates no scheduling row for a gone dataset (two-phase take, L6/L6m/L7m)`, with
   the trailer `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
8. Write the four patches. Check every patch in `$EV/mutants/` with `git apply --check`. Regenerate any that no
   longer applies against the new HEAD **with the same semantics** and list it in the report. Then
   `bash $G mutants`: 32/32 KILLED.
9. `git status --short` shows no tracked change.

## Report

Append a section `## RC-805 (stage u1)` to `u1_impl_report.md` in this directory. It holds:

- the new SHA;
- the impact output summary;
- the §5 list from step 3, and for each entry the seed that fixed it;
- every gate `ok`/`STOP` line, verbatim;
- the mutants table and any regenerated patches;
- anything UNVERIFIED;
- every failure in the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (file:line or command output), SCOPE.

Return a short summary.
