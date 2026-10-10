# Misc fixes 2026-10-09

Base: `spike/go-qdrant-rc1` at `0f9a7ab20` (uncommitted). Five open defects from the plan-before-purge and SV-b records,
each checked against the code before the change. Go runs: pinned offline builder (`build.sh --test`); sidecar runs: lab
runtime (`ragflow-go-lab-app:local` with `--volumes-from ragflow-go-app-ingestor-1`, `--network none`). No lab
ingestion task was RUNNING before the sidecar files were changed (`COMPLETED 15`, `FAILED 8`, `STOPPED 2`).

## 1. Sync race (L32): commit under the parse lock

Defect (verified): `updateSyncDocument` and `insertSyncDocument` committed the hash after `StartParseDocuments`
returned, outside the parse lock. Between attempt A's enqueue and A's commit, attempt B's clear could write its NULL
hash, supersede A's queued task and purge, then fail before its publish; A's commit (its location still matched)
stored A's hash over the purged output. With the superseded task row left (B failing between the supersede and the
task delete), the skip path found a task and never re-enqueued.

Choice: commit inside the parse lock. A task-identity fence is not sound on its own: B's NULL write
(`BeforePurge`) comes before its supersede, so A's commit can pass a task check after B's NULL write and before B's
supersede, and B's later failure leaves A's hash over purged output again. Under the lock, B's whole clear runs either
before A's parse start or after A's commit, so B's NULL write always follows A's commit.

Change:
- `StartParseOptions.AfterEnqueue` (`internal/service/document/document.go`): runs after a successful enqueue, under
  the parse lock; its error is returned with the task enqueued. `StartParseDocuments` calls it
  (`document_parse.go`).
- `sync_document.go`: both paths commit through it (update path with `auto_parse`; insert path with `auto_parse`).
  Without `auto_parse` the commit runs in the publish's lock hold. Retirement now follows the commit (it is storage
  only and best-effort; a crash between them orphans objects, as already recorded). The location fence stays: it
  still misses for a deleted document, an attempt publishing between an insert's publish and its enqueue, or a second
  syncer process.
- L32 (`docs/develop/go_lab_rebase_prompt.md`): the open-deviation bullet is removed; the fix is described under
  "Concurrent attempts"; pins added.

Pins (`internal/service/document`):
- `TestSyncUpsertSupersedingClearFollowsTheCommit` (`sync_document_test.go:891`), subtests `insert=false`
  and `insert=true`: B starts at A's hash-commit statement (`concurrentlyAt`, `Update` before
  `gorm:begin_transaction`, `hashWrite(false)`), B's task delete is faulted once; asserts A's task STOPPED and the hash
  NULL, then the next sync of A's content is `updated`, commits and leaves a SCHEDULED task.
- `TestSyncCommitIsFencedOnTheAttemptsKey` (`:936`): the location fence directly (a stale key stores nothing and
  reports `skipped`). The fence was pinned before by the "B in A's publish-commit window" subtest; that window no
  longer exists in one process.
- `TestSyncUpsertInterleavedAttemptsCommitOnePair` "B in A's publish-commit window" becomes "B in A's retirement"
  (`:814`): A commits under its lock before its retirement, so both attempts report `updated` and B's pair is final.
- `TestStartParseHooksRunInTheirSlots` (`document_reparse_test.go:744`): the order now ends `enqueue,
  after-enqueue`.

Mutations (scratch copies mounted read-only over `/src`, `builder-test-mut.sh`, `-count=1`):

| Mutation | Result |
|---|---|
| M1 update path commits after `StartParseDocuments` returns (no `AfterEnqueue`) | FAIL `TestSyncUpsertSupersedingClearFollowsTheCommit/insert=false` (`task … Status:STOPPED …, hash NULL false`) |
| M2 insert path commits after `StartParseDocuments` returns | FAIL `…/insert=true` (same message) |
| M3 `StartParseDocuments` does not call `AfterEnqueue` | FAIL `TestStartParseHooksRunInTheirSlots` and the `TestSync*` pins (no commit) |
| M4 commit fence without `location = ?` | FAIL `TestSyncCommitIsFencedOnTheAttemptsKey` (`stale commit = {… updated}`) |

## 2. Provenance pins

Decided per line by what each value feeds (`grep -rn 2d3c63ea internal/`: these four sites only):
- `forkrun/runner_test.go:32` and `ingestion/service/fork_redelivery_test.go:123` (was `:121`) pass through
  `ValidateResult`, which compares the recorded result's provenance with the expectation
  (`validate.go:178`). They are the recording's true provenance (`2d3c63ea4…`/`e7050632…`) and stay, as does
  `forkrun/testdata/fork_canonical_docling_outline.json` (the recorded output). `recordedForkResult` got a doc comment
  saying so.
- `forkrun/runner_test.go:260` (`testRunner`) and `fork_redelivery_test.go:191` (fake runner): `Runner.Provenance`
  only reaches `Expected` (`runner.go:331`), which the fake sidecars check with `ValidateRequest` (format only) or
  ignore. They represent the running vendor, so they now carry the current head
  `d0cfeec3800d8eb0a584a7ab3424deb4bb0b8ccb` and manifest sha256
  `2b505a549674094e20db97bb4ec00ffaba81f13536f845b49f5be3ea7946a8a6` (verified: `manifest.json` `source_head`;
  `sha256sum vision_sidecar/manifest.json`).

No behaviour depends on these values (both packages pass); no mutation applies.

## 3. Refusal-label bound shared by plan and admit

Defect (verified): `validatePlanResult` bounded refusal labels with `identifier(stage, limits)` (255 bytes), while
`admission()` (used by both modes) can emit `parser:` + 64-byte id + `/` + 128 four-byte characters = 584 bytes, which
admit mode already accepted (`maxAdmitLabelBytes`). `inspectJSON` bounds no string length, so only the stage check
mattered.

Change (`internal/visioncanonical`): one constant `maxRefusalLabelBytes` and `refusalLabel` in `plan.go`, used by
`validatePlanResult` and `checkVerdict` (`admit.go:251`); `maxAdmitLabelBytes` removed. `vision_sidecar/CANONICAL.md`
Admission states the bound.

Pins: `TestValidatePlanResult` (`plan_test.go:38`): the 584-byte label (64 `p`, 128 × U+1F600) is a refusal, 585 bytes
is `ErrResult`. `TestCheckAdmitResult` (`admit_test.go:56-63`): the existing longest-label case plus the 585-byte
rejection.

| Mutation | Result |
|---|---|
| M6 bound 255 | FAIL `TestCheckAdmitResult`, `TestValidatePlanResult` |
| M7 plan mode back to `identifier(stage, limits)` | FAIL `TestValidatePlanResult` (`longest label (584 bytes): … invalid result`) |
| M8 bound + 1 | FAIL `TestCheckAdmitResult`, `TestValidatePlanResult` |

## 4. Sidecar test isolation

Defect (verified, both directions): `load_plan_modules()` activates the vendor with `/lab-assets` as
`RAG_PROJECT_BASE`; `ForkValidatorTests` activates it with the vendor tree. Whichever class ran first left its value
in `os.environ`, and the other's `lab_imports.activate` raised `Foreign project base: RAG_PROJECT_BASE`. Three classes
leaked: `test_canonical_plan.ForkPlanTests`, `test_canonical_admit.AdmitModeTests`,
`test_fork_settings_golden.ForkValidatorTests`.

Change (test files only; `lab_imports.py`/`canonical_bootstrap.py`, which the ingestor runs, are untouched):
- `test_canonical_plan.load_fork_plan_modules(cls)`: `patch.dict(os.environ)` started before the load and stopped by
  `addClassCleanup`; the inert config and the cwd as before. Used by `ForkPlanTests` and `AdmitModeTests`. Because the
  modules load once per process, it also sets `RAG_PROJECT_BASE=/lab-assets` after a load, the value the first load
  set (a cached load does not activate again).
- `ForkValidatorTests.setUpClass`: the same `patch.dict` around `activate()`.

Runs (lab runtime):

| Command (`-m unittest …`) | Result |
|---|---|
| `test_canonical_plan test_fork_settings_golden` | `Ran 59 tests in 84.190s` `OK` |
| `test_canonical_plan test_canonical_admit test_fork_settings_golden` | `Ran 72 tests in 175.167s` `OK` |
| `test_fork_settings_golden test_canonical_plan test_canonical_admit` | `Ran 72 tests in 170.609s` `OK` |

Mutations (HEAD copies of the test files mounted read-only over `/sidecar/<file>`):

| Mutation | Command | Result |
|---|---|---|
| HEAD `test_canonical_plan.py` + `test_canonical_admit.py` | `test_canonical_plan test_fork_settings_golden` | `ERROR: setUpClass (test_fork_settings_golden.ForkValidatorTests)` `Foreign project base: RAG_PROJECT_BASE`; `Ran 58` `FAILED (errors=1)` |
| HEAD `test_fork_settings_golden.py` | `test_fork_settings_golden test_canonical_plan` | `ERROR: setUpClass (test_canonical_plan.ForkPlanTests)`, same error; `Ran 37` `FAILED (errors=1)` |
| HEAD `test_canonical_admit.py` | `test_canonical_admit test_fork_settings_golden` | `ERROR: setUpClass (…ForkValidatorTests)`, same error; `Ran 37` `FAILED (errors=1)` |
| `RAG_PROJECT_BASE=/lab-assets` line removed | `test_canonical_plan test_canonical_admit` | `Ran 47` `OK`: survives. The line keeps a cached load's environment equal to the first load's; no current test depends on it (not pinned). |

## 5. Standard suite command

No in-repo file documented the full sidecar suite: `grep -rn "test_chat_stub test_retrieval_goldens"` finds only the
session briefs under `.claude/` (excluded) and dated audit reports (historical, not rewritten). The command is now in
`vision_sidecar/README.md` ("Lab-runtime test suite"), with the four missing modules (`test_canonical_admit`,
`test_canonical_validate`, `test_vendored_inv171`, `test_auth_goldens`) and `test_form_goldens`, which is tracked
(Q1-d1, the multipart-decoding golden that `internal/forkquery/route/decode.go` is pinned against, twin of
`test_auth_goldens`) and was in no suite list. Plan and admit run before `test_fork_settings_golden`.

The README command, run as written in the lab runtime (16 modules, one process): `Ran 394 tests in 1246.963s`
`OK (skipped=2)`. The SV-b run of the brief's list had ended `FAILED (errors=1)` on the `ForkValidatorTests` pollution
(item 4). The run included the concurrent, uncommitted Gate F edits to `gen_fork_settings_golden.py` and
`fork_settings_golden.json`, which were in the tree at that time.

Go (`builder-test.sh ./internal/service/document/ ./internal/ingestion/... ./internal/visioncanonical/ -count=1`,
rc 0): every package `ok`, among them `internal/service/document 13.172s`, `internal/ingestion/forkrun 3.290s`,
`internal/ingestion/service 4.707s`, `internal/visioncanonical 0.151s`. The new and changed pins also passed in a
targeted `-v` run.

## Not verified / notes

- Not reviewed by the repository reviewer (`codex-code-reviewer`); the diff is uncommitted.
- `go vet` through the builder fails on cgo headers outside `build.sh` (`office_oxide.h`), unrelated; `gofmt -l` on
  the four changed Go packages is clean.
- The ledger (`go_migration_execution.md`) has no checkpoint for these fixes.
- The `AfterEnqueue` case in `document_reparse_test.go` was written with a Python heredoc instead of Edit. The
  result is gofmt-clean and the test passes.
- Concurrent work in the tree (not part of this change): `internal/forksettings/`, `internal/forkquery/labdata/`,
  `vision_sidecar/harness/gen_fork_settings_golden.py`, `vision_sidecar/testdata/fork_settings_golden.json`.
