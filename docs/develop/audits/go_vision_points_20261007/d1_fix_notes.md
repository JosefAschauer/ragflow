# D-1 fix notes (2026-10-07)

Defect: a gateway refusal reached the document only as `runtime_failure:Exception:rag.svr.task_executor`
(`acceptance5_lifecycle.md`, D-1). The sidecar's `failure_code` reduction stays untouched (boundary rule).

## Change (Go only)
- `internal/ingestion/forkindex/gateway.go`: `Refusal` type, `Gateway.Refusal()`, `record`; `refuse` is now a method
  (`refuse`/`refuseErr`) used by `gateway.go`, `visiongateway.go`, `state.go`. First admission refusal (403/405/413/404) is
  kept; check errors stay wrapped. `visiongateway.go`: unit refusals name the unit id.
- `internal/ingestion/forkrun/sidecar.go`: `Index` logs the refusal at warn and returns
  `gateway refused: <reason> (sidecar: <code>)` (both `%w`) when the call failed (not for a lost lease);
  `earlySettingsCheck` (after the vision lease, before the tenant lock, gateway and sidecar process) fails a range whose
  settings differ from the recorded ones with `VisionSettingsMismatch`, recording nothing; `compareVisionSettings` is shared with the gate.

## Where the reason surfaces
`runner.indexRange` (`index: %w`) -> runner range error (`range a-b: ...`) -> `Ingestor.runForkDocument` returns it ->
`ingestion_service.go` ~892: `common.Error("Task <id> failed", err)` (ingestor log) and
`recordTerminalPipelineLog(..., "Task failed: <err>")` (the task/pipeline log the document view reads). `markTerminalProgress`
deliberately leaves the legacy `progress_msg` column alone (comment at `markTerminalProgress`), so the named text is in the pipeline log
and ingestor log, not in `document.progress_msg`.

## Tests and mutation table
Tests: `TestGatewayKeepsItsFirstRefusal` (forkindex), `TestIndexNamesTheGatewayRefusal`,
`TestIndexRefusesChangedVisionSettingsBeforeAnyCall` (forkrun).

| Mutation | Result |
|---|---|
| `record` returns immediately | `TestGatewayKeepsItsFirstRefusal` and `TestIndexNamesTheGatewayRefusal` fail |
| `record` keeps the last refusal | `TestGatewayKeepsItsFirstRefusal` fails |
| unit-id text removed from the unit refusal | `TestGatewayKeepsItsFirstRefusal` fails |
| `Index` does not wrap the refusal | `TestIndexNamesTheGatewayRefusal` fails |
| early check compares the record with itself | `TestIndexRefusesChangedVisionSettingsBeforeAnyCall` fails |

All restored; both packages green afterwards.

## Review round 1 fixes (review_d1_fix.md, findings 1-7)

All seven verified against the code before the fix.

- 1/2 (High): a backend failure inside the vision settings gate is no longer a refusal. `forkindex.Verdict` marks the
  gate's verdicts (`VisionSettingsMismatch`, `ErrVisionSettingsUnrecorded`); `checkVisionSettings` turns any other callback
  error into a flattened `backendError` (`%v` text, no chain) that the gateway serves as 502, which `record` never keeps.
  `refuseErr` keeps a chain only for a `Verdict`. So a cancelled or timed out Qdrant/MySQL call cannot make the Index
  error satisfy `errors.Is(context.Canceled)` (the ingestor would mark the task STOPPED). `record` still takes `g.mu`
  and only 403/404/405/413 reach the lock; `serveCheckpoint`'s 500 under `g.mu` stays outside it.
- 3: the unknown-point-id refusal is a fixed text; a known id mapped to another unit names the mapped (Go-computed) unit,
  never the payload's id. `Refusal.Reason` is capped at 256 bytes on a rune boundary.
- 4: the Index error reads `<sidecar failure> (after gateway refusal: gateway refused: <reason>)`; both reachable with
  `errors.As`. L26 reworded.
- 5: `TestIndexNamesTheGatewayRefusal` asserts no `PUT .../points` reached Qdrant.
- 6: new pins for 5xx/backend errors not recorded (`TestGatewayServesSettingsBackendFailuresAsFailures`,
  `TestIndexServesSettingsBackendFailuresAsFailures`, `TestIndexSettingsVerdictsAreRefusals`), the early check's lock position
  (vision lease taken and released, tenant lock not; tenant lock reached on equal settings) and its pass-through branches
  (`TestEarlySettingsCheckLeavesUnclearStatesToTheGateway`); the wrong "missing lease" comment is gone.
- 7: L26 says after the vision lease, before the tenant collection lock; the `record` comment lists 404; header fixed.

Mutation table (each applied, observed failing, restored):

| Mutation | Failing test |
|---|---|
| `refuseErr` keeps every chain | `TestRefusalsKeepOnlyVerdictChains` |
| backend callback error served 403 with its chain | `TestGatewayServesSettingsBackendFailuresAsFailures`, `TestIndexServesSettingsBackendFailuresAsFailures` |
| gate does not mark the mismatch as a verdict | `TestIndexSettingsVerdictsAreRefusals` |
| gate does not mark the unrecorded error as a verdict | `TestIndexSettingsVerdictsAreRefusals` |
| `record` also keeps 502 | `TestGatewayServesSettingsBackendFailuresAsFailures`, `TestIndexServesSettingsBackendFailuresAsFailures` |
| no reason cap | `TestRefusalsKeepOnlyVerdictChains` |
| cap splits a rune | `TestRefusalsKeepOnlyVerdictChains` |
| unknown point id echoes the payload id | `TestGatewayKeepsItsFirstRefusal` |
| mapped-unit refusal names the payload id | `TestGatewayKeepsItsFirstRefusal` |
| refusal leads, sidecar failure appended | `TestIndexNamesTheGatewayRefusal` |
| refused request still forwarded to Qdrant | `TestIndexNamesTheGatewayRefusal` |
| early check before the vision lease | `TestIndexRefusesChangedVisionSettingsBeforeAnyCall`, `TestVisionRuntimeExcludesTwoTenants` |
| early check after the tenant lock | `TestIndexRefusesChangedVisionSettingsBeforeAnyCall` |
| early check refuses a missing collection | `TestEarlySettingsCheckLeavesUnclearStatesToTheGateway` |
| early check refuses an unreadable record | `TestEarlySettingsCheckLeavesUnclearStatesToTheGateway`, `TestIndexServesSettingsBackendFailuresAsFailures` |
| early check refuses an unrecorded collection | `TestEarlySettingsCheckLeavesUnclearStatesToTheGateway` |
| early check refuses on a Qdrant error | `TestEarlySettingsCheckLeavesUnclearStatesToTheGateway` and the lease-order tests |
| early check records | `TestIndexRefusesChangedVisionSettingsBeforeAnyCall` |

## Review round 2 fix (R2-1, main session)
A backend failure in the settings check (502) left no trace: not recorded, not logged, and the
sidecar reduces its own failure to a code. The gateway now keeps the first backend failure's text
(`BackendFailure()`, capped, text only) and `Index` logs it at warn and appends
`(after gateway backend failure: <text>)` with `%s`, so no context error chain crosses.
Pins: the gateway test asserts the kept text; the Index test asserts the appended text while the
error still neither matches `context.Canceled`/`DeadlineExceeded` nor yields a `*Refusal`.
Mutation: dropping `recordBackend` fails both (shown). Builder: forkindex, forkrun, service ok.
