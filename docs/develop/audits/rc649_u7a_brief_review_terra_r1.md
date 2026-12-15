## Impact checked

- `appendQueueEntries`: CodeGraph CLI callers (main checkout index; implementation worktree index failed to open with `SQLITE_CANTOPEN`) found `publishEntry`, `claimRow`, and MySQL test O9.
- `publishEntry`, `claimRow`, `foldInflightToHead`, `FakeScheduler.publishEntry`: CodeGraph CLI explore found `Publish` feeding each publisher, `claimRow` and `CancelInflight` and `BeginRestoreLease` calling the fold; `claimRow` consumes backlog and writes inflight. New `appendLocked` and `appendInflightEntries` do not yet exist.
- `Publisher`, `SetScheduler`: CodeGraph CLI explore/callers found `mysqlScheduler`, `FakeScheduler` and test publishers; production installers `InitializePublisher` and `Provision`, plus test installers. Proposed `txEnqueuer`, `EnqueueTx`, `EnsureScheduled`, and `after` do not yet exist.
- `MigrateForkSteps`, `ForkStepsReady`: CodeGraph CLI callers found `internal/migration` wrappers and DAO migration tests; readiness is read by the migration runner. Proposed counter migration and check do not yet exist.
- `KnowledgeCompileDataset`: CodeGraph CLI explore found the scheduling row and queue entity definitions; `publishEntry` and `claimRow` read and save the row.

## F1

- ID: F1
- SEVERITY: MAJOR
- UNIT: Prescribed change, state switch
- VERDICT: Conflicting instructions can re-arm a failed row when rearming is forbidden.
- REASON: The second bullet says that otherwise a row that is not running becomes pending. A failed row is not running, so an ordinary if/else implementation of those bullets changes failed to pending when `NoRearm` is set or no event rearms. This contradicts B1 and cell A5. The existing switch handles failed rows in a separate case and leaves them failed when its inner condition is false.
- EVIDENCE: `docs/develop/audits/rc649_u7a_implementer_brief.md:135-138,208`; `docs/develop/audits/rc649_u7_design_20261214.md:164-166,183`; implementation worktree `internal/ingestion/knowledge_compile/scheduler.go:344-357`.
- SCOPE: Brief state-switch prescription.
- VERIFIED

## F2

- ID: F2
- SEVERITY: MAJOR
- UNIT: Scope and migration
- VERDICT: The allowed file list excludes a required migration documentation update.
- REASON: The prescribed new migration and readiness check change database migration behavior, but the project instructions require the database change log to be updated in the same change. The brief forbids that file, so an implementer cannot satisfy both instructions within the stated scope.
- EVIDENCE: `docs/develop/audits/rc649_u7a_implementer_brief.md:167-184,282-288`; `AGENTS.md:103`. The gate also excludes all docs from its scope scan (`u7a_gate.sh:128`), so updating only its `ALLOW` array would not make it inspect that file.
- SCOPE: Brief and gate allowlist; database change log.
- VERIFIED

## F3

- ID: F3
- SEVERITY: MAJOR
- UNIT: P9c and `au-u7a-no-clamp`
- VERDICT: P9c does not necessarily kill the specified no-clamp mutant.
- REASON: Remove the zero clamp while retaining the required monotonic `WHERE counter < MAX` condition. For ds3, counter 0 is not below a negative maximum, so it remains 0; for ds4, `COALESCE(MAX, 0)` is 0, so counter -2 rises to 0. Both prescribed assertions pass although a dataset with counter -2 and negative maximum -1 would migrate to -1 instead of 0. The gate maps this mutant only to P9c.
- EVIDENCE: `docs/develop/audits/rc649_u7a_implementer_brief.md:174-175,216,276`; `docs/develop/audits/scripted_steps_20261212/u7a_gate.sh:79`.
- SCOPE: P9c fixture and assertion; mutant definition if needed.
- VERIFIED

## F4

- ID: F4
- SEVERITY: MAJOR
- UNIT: Cells A4 and P7c
- VERDICT: Transactional enqueue can drop event payload fields while all prescribed cells pass.
- REASON: A4 asserts ordering and positions for document IDs, and P7c asserts IDs across claims; neither requires non-empty variants or task types and their readback through `EnqueueTx`. An implementation that clears those fields only on the new transactional path preserves those assertions, while losing the compile types and removed-product categories needed by consumers. The Deferred list does not pin this seam behavior.
- EVIDENCE: `docs/develop/audits/rc649_u7a_implementer_brief.md:207,212,221-225`; implementation worktree `internal/ingestion/knowledge_compile/scheduler.go:107-114,139-143,340-341,473-476`; `docs/develop/audits/rc649_u7_design_20261214.md:170-172`.
- SCOPE: Add non-empty payload round-trip assertions to a transactional enqueue cell, including both `Variants` and `TaskTypes`.
- VERIFIED

## F5

- ID: F5
- SEVERITY: MAJOR
- UNIT: Migration readiness and cells P9c/P9d
- VERDICT: The readiness check can accept a negative counter when the backlog table is absent.
- REASON: The brief conditions the entire behind check on the backlog table existing. B1 requires readiness to refuse any negative counter independently of backlog contents. With a kc row at -2 and no backlog table, the prescribed check returns ready, and no cell covers that input. The migration is also instructed to backfill only when the backlog table exists.
- EVIDENCE: `docs/develop/audits/rc649_u7a_implementer_brief.md:170-180,214-219`; `docs/develop/audits/rc649_u7_design_20261214.md:205-210`.
- SCOPE: Brief readiness prescription and a cell for a negative counter with no backlog table; align migration handling if it must repair that state.
- VERIFIED

## Verdict

SHIP WITH CHANGES. The findings above are source and specification comparisons; tests, builds, actual mutants, and database probes were not run. The implementation worktree's CodeGraph database could not be opened, so the impact summary uses the main checkout index and targeted source reads; method-value references in the implementation worktree were not independently enumerated with Serena. The remaining placement choices were not shown to be wrong by this review.
