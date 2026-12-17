# RC-805 stage u2: the dataset route treats a gone dataset as already deleted

## Hard facts (verified by the lead, 2026-12-17)

- Worktree `/home/jo/rf/ragflow_go-rc787u2`, branch `rc787/u2`, HEAD `4f0e056e2a` (U2, gate-green on the old U1
  `12b7d425a4`). Untracked `.codegraph/` and `.serena/` exist: never stage them.
- U1 is now at **`fdc92b990e`** on `rc787/u1` (RC-805 stage u1: two-phase take, `ErrDatasetGone`, L6/L6m/L7m).
  It touched only `internal/ingestion/knowledge_compile/` and `internal/ingestion/task/*_test.go`; U2 touched
  neither, so the merge is expected to be clean. A conflict is a STOP.
- Design: `rc805_design.md` (this directory), closed at Astra r1. This stage is design §2.2 only. No new pin: the
  gone branch is pinned on u5 (X4 and `di-u5-dataset-gone-not-consumed`). Do not touch `user_delete.go` or any
  `knowledge_compile` file.
- The take site: `internal/service/dataset/crud.go:656`, inside `deleteDataset` (`:600`), which returns
  `([]string, error)`. The batch loop (`:574-581`) counts a `nil` error as a success. `errors` is already
  imported. `ErrDatasetGone` is returned unwrapped by `BeginDeleteLease` (match with `errors.Is`).
- Gate: `/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc787u23_gate.sh`, run with
  `U=u2 BASE=fdc92b990e`. The lead already added L6, K7 (`ku`) and L6m, L7m (`ki`) to its U1 regression cells and
  filled `KNOWN_FAIL` from a base dry run on `fdc92b990e`. Do not edit the gate. Every run goes through the gate
  (it calls `wp17run.sh`, which serializes on a lock shared with the u3 implementer: waits are normal). Never raw
  `go test`/`go build`. Never edit a file under test while a gate run is in flight.
- The gate stops a subcommand at its first failing key. After a fix, rerun that key, then the keys after it.
- Repo rules: `/home/jo/rf/ragflow_go/.claude/CLAUDE.md` (AGENTS.md digest). Impact first: `codegraph impact` on
  what you change, run inside the worktree after `codegraph sync`.
- A brief's facts can be wrong. If one does not match the code, stop and say so; do not work around it.

## Files you may change

`internal/service/dataset/crud.go` (the §2.2 hunk only), the gate's u2 allowlist test files (only for the fixture
seeds of step 4), and mutant patches under `$EV/mutants/`. Anything else is a STOP.

## Change (design §2.2)

Right after the take at `crud.go:656`, before the existing `if err != nil`:

```go
if errors.Is(err, knowledge_compile.ErrDatasetGone) {
	// <one or two lines: the other delete route already deleted the dataset's rows and ran its own cleanup;
	// nothing is registered with the keeper, and the deferred releases run as on any other return>
	return nil, nil
}
```

Update the comment above the take so it says what a gone dataset answers. The mapper (`deleteDatasetErrorCode`) is
unchanged.

## Fallout rule (step 3)

After the merge and before the route edit, a failing test is one of three cases:

1. **Its fixture never seeded the knowledgebase row** of a dataset it leases. Fix by seeding that row in the
   fixture (the fixture's own kb insert; `seedKnowledgebases` is in `knowledge_compile`'s test package and is not
   visible here). No assertion changes.
2. **The dataset really is gone at the take** (the test's shape deletes the kb row before the route takes the
   lease). Do not seed it. Record it; it must turn green after the route edit (step 6). If it does not, STOP.
3. **Anything that needs an assertion change.** STOP: report it and do not change the assertion.

## Fixed command list (stop on the first failure that the fallout rule does not cover)

Run from `/home/jo/rf/ragflow_go-rc787u2`. `G=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc787u23_gate.sh`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc787u2-evidence`, and `export U=u2 BASE=fdc92b990e`.

1. `cp -a $EV ${EV}-pre-rc805`. It must not already exist; if it does, stop.
2. `git merge --no-ff fdc92b990e -m "merge rc787/u1 (RC-805 two-phase lease take) into rc787/u2"` with the trailer
   `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. Then `codegraph sync`.
3. Fallout run, before any route edit: `bash $G go; bash $G unit; bash $G it`. Classify every failing test by the
   fallout rule, by name and message.
4. Case-1 seeds only. If there were any, rerun the failing keys, then commit with explicit paths:
   `test(dataset): seed the knowledgebase rows RC-805's lease take now reads`.
5. Impact: `codegraph impact deleteDataset` and `codegraph callers BeginDeleteLease`. Then make the §2.2 change.
6. `bash $G go; bash $G unit; bash $G it`. Every key must be `ok`. Case-2 tests from step 3 must now pass.
7. Commit with explicit paths (never `git add -A`):
   `fix(dataset): RC-805 a delete lease on a gone dataset counts as deleted`, trailer as in step 2.
8. `git apply --check` every patch in `$EV/mutants/` against the new HEAD. Regenerate any that no longer applies
   (expected: `dsu-u2-no-lease-take` and `dsi-u2-no-lease-take`, whose hunk you edited) **with the same semantics**
   and list each in the report. Then `bash $G mutants`: 17/17 KILLED.
9. `git status --short` shows no tracked change.

## Report

Append a section `## RC-805 (stage u2)` to `u2_impl_report.md` in this directory. It holds:

- the merge SHA and the fix SHA (and the seed commit's SHA, if any);
- the impact output summary;
- the fallout list from step 3: each test, its case (1, 2 or 3) and, for case 1, the seed;
- every gate `ok`/`STOP` line of steps 6 and 8, verbatim;
- the mutants table and any regenerated patches;
- anything UNVERIFIED;
- every failure in the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (file:line or command output), SCOPE.

Return a short summary.

## Lead amendment A1 (2026-12-17, after the step-3 STOP on `unit-dsu`/`it-dsi`)

Two failures were caused by the reviewed U1 design itself (§2.1: phase 2 reads the knowledgebase row, then locks kb
shared before kc). The lead authorizes exactly these assertion updates (fallout case 4):
- `TestDeleteDatasetsBatchesDatasetQueries`: count the take's existence reads separately (== `len(ids)`); the
  remaining knowledgebase SELECTs keep the old bound `1+DatasetPermissionQueryCount(n)`.
- `TestDeleteDatasetFollowsTheLockOrder`: insert `[knowledgebase knowledge_compile_docs]` after the first
  `[knowledge_compile_docs]`. Any other observed order is a STOP.
Commit them on their own, before the route edit.
