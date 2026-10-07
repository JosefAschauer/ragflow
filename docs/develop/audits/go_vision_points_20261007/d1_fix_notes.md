# D-1 fix notes (2026-10-07, not committed)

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
