# Review r1: fence-refusal caller pins (8fbb2f778)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified in-model. Tier: regular. Round 1 of 2.
Scope: `git show 8fbb2f778` (4 test files, no production change).

## Impact checked
- Codex ran the `codegraph` CLI (impact/callers/callees/node) on Guard.Purge, EnginePurger.PurgeDocument,
  BumpPurgeTokenUnderFence, VGFenceLocks, Purgers, RunLocks, Raise/LowerBumpPending and the five callers.
- Verified in-model with `codegraph node BumpPurgeTokenUnderFence` (purge.go:166): Raise, then a deferred Lower,
  then VGFenceLocks and AcquireWithin; `!acquired` yields ErrLeaseUnavailable (purge.go:184-185). Callers:
  PurgeDocument (purge.go:109), deleteDataset (dataset/crud.go:525), plus one test. PurgeDocument calls it before
  any object, chunk or vision removal (purge.go:108-129).
- Serena was not run.

## Findings
| # | UNIT | Severity | VERDICT | REASON | EVIDENCE | SCOPE | Status |
|---|---|---|---|---|---|---|---|
| 1 | Pin 5 PATCH Reset | Low | FIX | The test does not say it covers only the converging method-switch shape, and it does not cite RC-120. The name "ThenRetryConverges" reads as general. The post-refusal assertion `forkRow == {"chunk_token_num":9}` freezes config-before-reset with no marker telling a later RC-120 fix to flip it. The register (RC-120) says the pin covers the method switch only. The test source does not. | fork_reset_test.go:275-281, :294-296 | Comment and failure message only: cite RC-120, state that a config-only trigger (ocr_override, template group) does not converge, and mark the :294 assertion as flipping when RC-120 is fixed. | VERIFIED |
| 2 | Pin 4 keep-file delete | Low | FIX | The pin is labelled "known ordering" but names no register entry or enumeration finding. A fix that moves removeFileObject after the purge fails the `exists` assertion, and its message reads as an intended contract. | document_test.go:5808-5812, the `ObjectExists ... exists` check after the first DeleteFiles | Comment and failure message only: cite fence_caller_enumeration.md finding 1 (or a register id, see 3) and say that a fix flips this assertion. | VERIFIED |
| 3 | Process (not a test defect) | Low | NOTE | Enumeration finding 1 (keep-file delete removes the source object before the purge, also on engine errors) has no entry in production_bug_register.md. No register line matches keep-file or removeFileObject. | fence_caller_enumeration.md:39-41; grep of the register | Register only, if the operator treats it as a defect. | VERIFIED |

## Verified clean
- Q1 real fence path: every pin installs `forkrun.Purgers` as a real `EnginePurger` and replaces only VGFenceLocks,
  Raise and Lower. `errors.Is(err, ErrLeaseUnavailable)` together with raised==lowered==1 shows the refusal comes
  from AcquireWithin in BumpPurgeTokenUnderFence. A run-lease refusal raises nothing. A missing table raises a
  different error. Each pin asserts the caller's outcome: return code, rows, publishes, chunk deletes, file mapping,
  storage object, leases.
- Q2 seams: every replaced package var (getSyncerTaskPublisher, getSyncCheckpointDeleter, forkrun.RunLocks, Purgers,
  Raise/LowerBumpPending, VGFenceLocks, storage factory) is restored in t.Cleanup. The document package has no
  t.Parallel. In the service package, only canvas_decode_test.go uses t.Parallel. Those tests replace none of these
  vars, and Go runs paused parallel tests only after the serial tests finish. The helpers' unlocked counters and
  `locks.held` reads are therefore safe today. They would race if a pin ever became parallel.
- Q4 vacuity: the reparse snapshot covers documents, KB counters, ingestion tasks, the ledger and inventory
  (document_reparse_test.go:309-328). The connector snapshot covers connectors, mappings, sync logs, documents and
  the ledger. A swallowed purge error lets the caller continue and change those rows, which matches the reported
  mutation kills. `chunkDeleteCountingEngine` is the service's docEngine, separate from the purger's engine. It
  therefore observes the caller's own chunk cleanup. Each "want one kept" check also asserts err == nil, so a
  missing table cannot pass it.

## Tests touched
- internal/service/connector_syncer_test.go
- internal/service/document/document_reparse_test.go
- internal/service/document/document_test.go
- internal/service/document/fork_reset_test.go

The reviewer ran no tests. Codex's build.sh attempt failed in its sandbox: missing BPE and office_oxide. The green
run and the five mutation kills are the implementer's report.

## Verdict
SHIP WITH FIXES (findings 1 and 2 change only comments and failure messages; finding 3 is a register decision).
