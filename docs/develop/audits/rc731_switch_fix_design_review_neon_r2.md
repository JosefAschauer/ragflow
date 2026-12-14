Revision 2 of [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md) and [xsw_gate.sh](file:///home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/xsw_gate.sh) cannot ship as written: two hard gate blockers make `xsw_gate.sh go` and `xsw_gate.sh unit` mutually unsatisfiable (the `KEEP` check fails unconditionally because `revertChunkSwitches` already appears twice, and `ALLOW` omits three existing test files that C0 and C1 break), alongside three major design/gate defects in the F6 golden mechanism, `ch-mirror-reverts` under `!ee`, and W3e's assertion against `ch-getchunk-error-logged`.

---

## Impact checked

- **`SwitchChunks`**:
  - [chunk.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk.go#L1322-L1429) (`(*ChunkService).SwitchChunks`): production caller is [chunk.go](file:///home/jo/rf/ragflow_go/internal/handler/chunk.go#L333-L384) (`(*ChunkHandler).SwitchChunks` at `:375`, via `chunkService` at `:42`, wired in `internal/router/router.go`).
  - Direct test callers: `TestSwitchChunksUpdatesDocEngineWithAvailableInt` ([chunk_test.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk_test.go#L2715-L2796)) and `TestChunkManagementDatasetPermissions` ([chunk_permissions_test.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk_permissions_test.go#L82-L85)). `internal/handler/chunk_test.go` mocks `chunkService`.
  - Internal helpers: `chunkSnapshotAvailability` ([chunk.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk.go#L1315-L1320), 1 caller in `revertChunkSwitches` at `:1453`); `chunkSwitchMoves` ([stub.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/stub.go#L47), 1 caller at `chunk.go:1375`, always `false` under `!ee`); `beginChunkSwitchEE` ([stub.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/stub.go#L59-L63), 1 caller at `chunk.go:1396`, returns `(nil, 0, nil)` under `!ee`).
- **Bounded engine `UpdateChunks`**:
  - [docengine.go](file:///home/jo/rf/ragflow_go/internal/engine/qdrant/docengine.go#L606-L654) (`(*qdrant.DocEngine).UpdateChunks`), dispatched via [fork_qdrant_router.go](file:///home/jo/rf/ragflow_go/internal/engine/fork_qdrant_router.go#L175-L184) (and `internal/engine/compile_store.go:53`).
  - `DocEngine.UpdateChunks` (`internal/engine/engine.go:54`) has 18 non-test callers (confirmed in codegraph and Terra r1); only `SwitchChunks` (`:1404`) and `revertChunkSwitches` (`:1448`) send `{id: <string>, doc_id: <string>}` + `{id: <string>, available_int: n}`.
  - Shared helper `parseChunkCondition` ([docengine.go](file:///home/jo/rf/ragflow_go/internal/engine/qdrant/docengine.go#L179-L259)) serves `shapeDelete`, `shapeAvailability`, and `shapeSearch`.
  - Direct unit tests: `TestUpdateChunksAvailabilityAndPagerankWire` and **`TestUpdateChunksRefusesOtherShapesBeforeHTTP`** ([docengine_test.go](file:///home/jo/rf/ragflow_go/internal/engine/qdrant/docengine_test.go#L526-L554), which asserts `ErrUnsupported` at `:532` and `:536` for C1's two newly admitted side shapes), plus `fork_qdrant_router_test.go:197-199`.
- **`SetVisionDocAvailability`**:
  - `(*qdrant.Client).SetVisionDocAvailability` ([vision_lifecycle.go](file:///home/jo/rf/ragflow_go/internal/engine/qdrant/vision_lifecycle.go#L209-L240)): called via `VisionLifecycle` from `forkrun.SetVisionDocAvailability` ([purge.go](file:///home/jo/rf/ragflow_go/internal/ingestion/forkrun/purge.go#L359)); tested in `vision_lifecycle_test.go` and `vision_generation_lifecycle_test.go`.
  - `forkrun.SetVisionDocAvailability` ([purge.go](file:///home/jo/rf/ragflow_go/internal/ingestion/forkrun/purge.go#L347-L360)): called by `BatchUpdateDocumentStatus` ([document_dataset_update.go](file:///home/jo/rf/ragflow_go/internal/service/document/document_dataset_update.go#L163)), `revertStatusToggle` ([document_dataset_update.go](file:///home/jo/rf/ragflow_go/internal/service/document/document_dataset_update.go#L200)), and `updateDocumentStatusOnly` ([document_parse.go](file:///home/jo/rf/ragflow_go/internal/service/document/document_parse.go#L1187)); tested in `forkmode_off_test.go:61`, `purge_test.go`, `vision_lifecycle_generation_test.go`, `document_vision_status_test.go`, and `rc653_u5_status_test.go`.
- **`forkrun.VisionLifecycle`** ([purge.go](file:///home/jo/rf/ragflow_go/internal/ingestion/forkrun/purge.go#L28-L37)):
  - Production implementer: `*qdrant.Client` (checked at `purge.go:37`), exposed through `VisionStore() *qdrant.Client` on `*qdrant.DocEngine` ([docengine.go](file:///home/jo/rf/ragflow_go/internal/engine/qdrant/docengine.go#L1286)) and `*forkQdrantRouter` ([fork_qdrant_router.go](file:///home/jo/rf/ragflow_go/internal/engine/fork_qdrant_router.go#L413)).
  - Test implementers/embedders (all in `internal/`): `fakeVision` ([purge_test.go](file:///home/jo/rf/ragflow_go/internal/ingestion/forkrun/purge_test.go#L320-L371), must gain the method); `vgVision` ([purge_test.go](file:///home/jo/rf/ragflow_go/internal/ingestion/forkrun/purge_test.go#L728)) and `generationVision` ([purge_generations_test.go](file:///home/jo/rf/ragflow_go/internal/ingestion/forkrun/purge_generations_test.go#L27)), both embedding `fakeVision` (inherit automatically); `generationVision` ([fork_done_gate_test.go](file:///home/jo/rf/ragflow_go/internal/ingestion/service/fork_done_gate_test.go#L653-L657)) and `openPurgeVision` ([fork_purge_open_test.go](file:///home/jo/rf/ragflow_go/internal/ingestion/service/fork_purge_open_test.go#L69-L73)), both embedding `forkrun.VisionLifecycle`.
- **`GetChunk`**:
  - `DocEngine.GetChunk` (`internal/engine/engine.go:57`) has 20 callers across `internal/service/` (including `ChunkService.Get` at `chunk.go:773`, `SwitchChunks` at `:1364`, `UpdateChunk` at `:1506`, `storedChunkForEdit` at `:2016`), `dataset/fork_embedding_check.go`, `datasetartifact/service.go`, `chat_session.go`, `memory.go`, etc.
  - Implementations (`qdrant.DocEngine` `:563`, `qdrant.ChunkStore` `:428`, `elasticsearch` `:2147`, `infinity`, `oceanbase`, `opengauss`, `vastbase`, `serenedb`) all return `(nil, nil)` for an absent chunk row. None is modified by C0.

---

## 1. Resolution table (Terra r1 F1–F7)

| ID | Status | Evidence |
|---|---|---|
| **F1** | **PARTIAL** | C0 (`design:43-53`), W3a–e (`design:108-109`), mutants (`xsw_gate.sh:58-59`), and §4 cleanup (`design:131-137`) address the missing write check. **Remaining:** C1 (`design:63-65`) still claims Go has no invariant-228 check (R2-6); C0 breaks two existing `SwitchChunks` tests missing from `ALLOW` (R2-2); W3e as written can let `ch-getchunk-error-logged` survive (R2-5). |
| **F2** | **PARTIAL** | C1 defines both side shapes (`design:67-68`), S10 (`design:111`) and `qd-side-shapes-refused` (`xsw_gate.sh:56`) pin them. **Remaining:** `docengine_test.go:532,:536` explicitly asserts `ErrUnsupported` for both shapes and is missing from `ALLOW` (R2-2). |
| **F3** | **RESOLVED** | W4 (`design:110`) and `ch-skip-unmoved` (`xsw_gate.sh:59`) pin the stateful retry argument (see §3 for mutant-authoring note under `!ee`). |
| **F4** | **PARTIAL** | W2 (`design:107`) drops the `!ee` version claim and notes `revertChunkSwitches` never runs under `!ee`. **Remaining:** `xsw_gate.sh:57` still keeps `[ch-mirror-reverts]="W2"`, which is a no-op under `!ee` if written with `revertChunkSwitches(..., applied)` (R2-4). |
| **F5** | **RESOLVED** | C2 (`design:84`) adds the retry hint to the error text, §4 (`design:134-137`) records the residual divergence as an accepted prod-parity gap, and `markWikiDirty` stays in place (`design:88`). |
| **F6** | **PARTIAL** | W1/S1/S2/S9 prose (`design:106,:116-118`) adopts a shared golden, **but** both listed mechanisms fail under Go package rules and `xsw_gate.sh` `ALLOW` (R2-3). |
| **F7** | **RESOLVED** | V3b (`design:112`, `xsw_gate.sh:45,:56`), the `visionStatusEngine` harness (`design:114-116`), and all `VisionLifecycle` doubles (`design:118-119`, `xsw_gate.sh:33-34,:41,:47`) are covered. |

---

## 2. C0 assessment

- **Ordering before every write:** **Yes (INFERRED).** Placing `GetChunk` + error return + `chunkWriteRefusal` inside the existing pre-write loop ([chunk.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk.go#L1363-L1378)) runs after read-only validation/permission checks (`:1323-1350`) and **before** `beginChunkSwitchEE` (`:1396`), `UpdateChunks` (`:1403-1420`), `finish(nil)` (`:1422`), `markWikiDirty` (`:1427`), and C2's vision mirror (after `:1427`).
- **Refusal set parity with prod invariant 228 ([chunk_api.py](file:///home/jo/rf/ragflow_p1/api/apps/restful_apis/chunk_api.py#L392-L402), `:1661-1665`):** **Matches for a Go switch**, with one implementation detail to keep tight:
  - `row == nil` → `"not found"` matches prod `chunk is None`. (Non-map `existingChunk` collapses to `existing == nil` at `chunk.go:1372` and also returns `"not found"`.)
  - `row["doc_id"] != documentID` → `"not a chunk of this document"` matches prod's `doc_id` check across all Go engines (which return raw `"doc_id"` on `GetChunk`, consistent with `ChunkService.Get` at `chunk.go:784`, `UpdateChunk` at `:1520`, and `PrecheckUpdateChunk` at `:2058`).
  - Non-empty `compile_kwd` → `"not a chunk"`: implementing this with `!utility.IsEmpty(row["compile_kwd"])` (matching `ChunkService.Get` at [chunk.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk.go#L787) and [convert.go](file:///home/jo/rf/ragflow_go/internal/utility/convert.go#L157-L174)) matches Python truthiness for both string and slice `_kwd` representations.
  - Note: prod uses capital `"Can't switch ..."` (`chunk_api.py:1665`) whereas C0 uses lowercase `"can't switch ..."` (`design:46`, Go convention).
- **Failing on a `GetChunk` error:** **Correct (INFERRED).** Matches prod (`chunk_api.py:1663` aborts `_switch_sync` before any write) and `ChunkService.Get` (`chunk.go:774-779`) / `UpdateChunk` (`:1507-1509`). Logging and continuing would either turn a transient engine outage into `"not found"` (when `existing == nil` hits `chunkWriteRefusal`) or bypass invariant 228 and let the kb-less legacy vision mirror mutate unverified IDs. (The stale comment at `chunk.go:1358-1360` must be updated.)
- **Impact on other callers (`GetChunk`, `chunkSnapshotAvailability`):** **None.** Neither `GetChunk` nor `chunkSnapshotAvailability` changes; `chunkWriteRefusal` is a new private helper beside `chunkSnapshotAvailability`. However, C0 changes `SwitchChunks` itself for all dataset kinds (`design:53`), which breaks two existing `SwitchChunks` tests whose engine fakes return `(nil, nil)` from `GetChunk` (see R2-2).

---

## 3. W4 retry argument

**Confirmed (INFERRED):** reading [chunk.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk.go#L1361-L1428), [stub.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/stub.go#L47), and [vision_lifecycle.go](file:///home/jo/rf/ragflow_go/internal/engine/qdrant/vision_lifecycle.go#L220-L238):
- Every requested `cid` is appended unconditionally to `targets` (`chunk.go:1374`).
- The engine write loop (`chunk.go:1403-1420`) calls `UpdateChunks` for every `target` in `targets` regardless of `moved` (there is no equal-state early return like `document_dataset_update.go:117-120` or `document_parse.go:1167-1169`; `moved` only gates `beginChunkSwitchEE` and `applied` at `:1417`).
- C2 calls `forkrun.SetVisionChunkAvailability` with all `chunkIDs` (`design:82-83`), and `Client.SetVisionChunkAvailability` issues payload writes to both the per-dataset and legacy collections whenever each exists (`design:72-76`, mirroring `SetVisionDocAvailability`).
- Therefore, when a first call lands the text write and per-dataset mirror but fails on the legacy mirror, a second identical call sees no chunk moving (so EE writes no version, and `!ee` never writes one), passes C0, and repeats both the engine `UpdateChunks` write and both vision mirror writes.

---

## 4. Gate assessment (`xsw_gate.sh`)

- **`KEEP` broken unconditionally:** `xsw_gate.sh:39,:99-103` requires `s.revertChunkSwitches(ctx, indexName, datasetID, documentID, applied)` to appear once in `chunk.go`; it already appears twice (`:1414`, `:1423`) (R2-1).
- **`ALLOW` missing files:** All `VisionLifecycle` implementers/doubles are covered (`vision_lifecycle.go`, `purge_test.go`, `fork_done_gate_test.go`, `fork_purge_open_test.go`; `vgVision` and `forkrun`'s `generationVision` inherit from `fakeVision`). However, `ALLOW` misses **three existing test files** broken by C0 and C1/S10 (`docengine_test.go`, `chunk_test.go`, `chunk_permissions_test.go` — R2-2) plus any shared golden file needed for F6 (R2-3).
- **Mutants failing to bite:**
  - `ch-mirror-reverts` → `W2` fails to bite under `!ee` if implemented via `revertChunkSwitches(..., applied)` because `applied` is always empty (`stub.go:47`, `chunk.go:1417,:1439`) (R2-4).
  - `ch-getchunk-error-logged` → `W3e` can survive because `chunkWriteRefusal(nil, ...)` still fails the request with `"not found"` and zero writes, satisfying W3e's current `"request fails; no write"` spec (R2-5).
  - Note on `ch-skip-unmoved` → `W4`: under `!ee`, `moved` is always empty, so to exercise W4's second-call retry specifically (rather than failing Call 1 trivially), the mutant must skip on `chunkSnapshotAvailability(target.existing) == availableInt`.
- **Unmutated behaviors:** Several C0/C1/C2 clauses lack mutants (and empty scalar `id` lacks a pin) — detailed in R2-7.

---

## Findings

### R2-1
- **VERDICT:** BLOCKER
- **REASON:** `xsw_gate.sh go` requires every entry in `KEEP` to occur **exactly once** outside comments (`[ "$n" = 1 ]`). `s.revertChunkSwitches(ctx, indexName, datasetID, documentID, applied)` already occurs **twice** in `internal/service/chunk/chunk.go` (`:1414` on `UpdateChunks` failure and `:1423` on version-commit failure), so `xsw_gate.sh go` will unconditionally fail with `STOP step=keep ... (found 2)` (INFERRED).
- **EVIDENCE:** [xsw_gate.sh](file:///home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/xsw_gate.sh#L36-L40), [xsw_gate.sh](file:///home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/xsw_gate.sh#L99-L103); [chunk.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk.go#L1414), [chunk.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk.go#L1423).
- **SCOPE:** [xsw_gate.sh](file:///home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/xsw_gate.sh) (`KEEP` format/check — expect count `2` for `revertChunkSwitches`, `1` for `markWikiDirty`).

### R2-2
- **VERDICT:** BLOCKER
- **REASON:** `xsw_gate.sh unit` runs each package in full and fails on any `--- FAIL:`, while `xsw_gate.sh go` rejects any modified file outside `ALLOW`. Revision 2 breaks three existing unit tests whose files are omitted from `ALLOW` (all INFERRED):
  1. C1/S10 admits `{id: "c1"}` + `{available_int: 0}` and `{id: ["c1"], doc_id: "docA"}` + `{available_int: 0}`, which `TestUpdateChunksRefusesOtherShapesBeforeHTTP` explicitly asserts return `ErrUnsupported` (`docengine_test.go:532,:536`).
  2. C0 refuses when `GetChunk` returns `(nil, nil)`, breaking `TestSwitchChunksUpdatesDocEngineWithAvailableInt` (`chunk_test.go:2764-2773`, `switchChunksEngineMock.rows == nil`).
  3. C0 breaks the `"switch"` subtest in `TestChunkManagementDatasetPermissions` (`chunk_permissions_test.go:82-85`, `updateChunkTestEngine.existingChunk == nil`) for the two authorized cases (`"owner private"` `:41`, `"member team"` `:43`).
- **EVIDENCE:** [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md#L43-L53), [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md#L67-L68), [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md#L111); [xsw_gate.sh](file:///home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/xsw_gate.sh#L29-L35), [xsw_gate.sh](file:///home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/xsw_gate.sh#L72), [xsw_gate.sh](file:///home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/xsw_gate.sh#L90-L92); [docengine_test.go](file:///home/jo/rf/ragflow_go/internal/engine/qdrant/docengine_test.go#L532-L536); [chunk_test.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk_test.go#L2594-L2599), [chunk_test.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk_test.go#L2764-L2773), [chunk_test.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk_test.go#L2833-L2836); [chunk_permissions_test.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk_permissions_test.go#L41-L44), [chunk_permissions_test.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk_permissions_test.go#L82-L85), [chunk_permissions_test.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk_permissions_test.go#L122-L125).
- **SCOPE:** Add `internal/engine/qdrant/docengine_test.go`, `internal/service/chunk/chunk_test.go`, and `internal/service/chunk/chunk_permissions_test.go` to `ALLOW` in [xsw_gate.sh](file:///home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/xsw_gate.sh), and document the required test-fixture updates in [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md).

### R2-3
- **VERDICT:** MAJOR
- **REASON:** Both F6 golden-map options in `design:117-118` fail: (a) `testdata/rc731_switch_maps.json` is not in `xsw_gate.sh`'s `ALLOW` list (so `xsw_gate.sh go` rejects it), and placing a copy "beside each test" creates three unlinked files; (b) "one shared Go var in a `_test.go` per package, kept equal by W1" is impossible in Go because `internal/service/chunk` cannot import `_test.go` files from `internal/engine/qdrant` or `internal/engine` (INFERRED).
- **EVIDENCE:** [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md#L106), [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md#L116-L118); [xsw_gate.sh](file:///home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/xsw_gate.sh#L29-L35), [xsw_gate.sh](file:///home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/xsw_gate.sh#L84-L93).
- **SCOPE:** Pick one single golden path (e.g. `internal/engine/qdrant/testdata/rc731_switch_maps.json`), add it to `ALLOW` in [xsw_gate.sh](file:///home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/xsw_gate.sh), and update [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md#L116-L118) so S1/S2, S9, and W1 all read that one file by relative path.

### R2-4
- **VERDICT:** MAJOR
- **REASON:** `xsw_gate.sh:57` retains `[ch-mirror-reverts]="W2"`. Under the `!ee` build that the gate runs (`stub.go:17,:47`), `chunkSwitchMoves` always returns `false`, so `applied` is always empty (`chunk.go:1417-1419`) and `revertChunkSwitches` returns immediately at `:1439` without issuing any `UpdateChunks` call. A realistic `ch-mirror-reverts` mutant calling `s.revertChunkSwitches(ctx, indexName, datasetID, documentID, applied)` on mirror error will therefore produce zero revert writes, W2 will pass, and the mutant will survive (INFERRED).
- **EVIDENCE:** [xsw_gate.sh](file:///home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/xsw_gate.sh#L57); [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md#L107); [stub.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/stub.go#L17), [stub.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/stub.go#L47); [chunk.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk.go#L1375-L1377), [chunk.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk.go#L1417-L1419), [chunk.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk.go#L1438-L1441).
- **SCOPE:** [xsw_gate.sh](file:///home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/xsw_gate.sh) (`MUT_CELLS`) and [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md) — either drop `ch-mirror-reverts` from the `!ee` mutant table or specify that the mutant writes an unconditional revert over `targets` (explicitly noting that the real `applied` path is EE-only).

### R2-5
- **VERDICT:** MAJOR
- **REASON:** W3e specifies only `"request fails; no write"` (`design:109`). If `ch-getchunk-error-logged` (`xsw_gate.sh:59`) restores the old log-only `getErr` branch (`chunk.go:1366-1370`), `existing` remains `nil`, and the immediately following `chunkWriteRefusal(existing, documentID)` call still fails the request with `"can't switch <id>: not found"` and performs no write — letting `ch-getchunk-error-logged` survive W3e (INFERRED).
- **EVIDENCE:** [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md#L51-L53), [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md#L109); [xsw_gate.sh](file:///home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/xsw_gate.sh#L59); [chunk.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk.go#L1364-L1374).
- **SCOPE:** [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md#L109) — tighten W3e to assert that the returned error wraps/is the injected `GetChunk` error (not `"not found"`), with no writes.

### R2-6
- **VERDICT:** MINOR
- **REASON:** C1 (`design:63-65`) still states `"Go has no pre-write membership check like prod's invariant 228, so the scope is what keeps a switch inside its document"`, directly contradicting C0 (`design:43-53`), which now implements invariant 228.
- **EVIDENCE:** [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md#L43-L53), [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md#L63-L65).
- **SCOPE:** [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md#L63-L65) (reword as defense-in-depth alongside C0).

### R2-7
- **VERDICT:** MINOR
- **REASON:** Several specified C0/C1/C2 behaviors lack mutants in `MUT_CELLS`, and one C1 boundary has no pin:
  - C1 (`design:60`) requires a non-empty scalar string for condition `id`, but `{id: "", doc_id: "d"}` (and whitespace `" "`) is neither pinned in S6 nor mutated.
  - C2 `Client.SetVisionChunkAvailability` (`design:77`, V2): `empty chunkIDs → no request` and `available not 0/1 → error` have no mutant.
  - C2 `forkrun.SetVisionChunkAvailability` (`design:80`, V3b): `nil DB → nil` has no mutant (only `fr-forkmode-ignored`).
  - C2 `SwitchChunks` (`design:82,:84`, W1/W2): mirror-after-`markWikiDirty` ordering and the F5 retry-hint error text have no mutant (`ch-mirror-error-dropped` drops the error entirely).
  - C0 (`design:48`, W3a): `doc_id` mismatch has no single-branch mutant analogous to `ch-no-compile-kwd-check` (only whole-check removal `ch-no-write-check`).
- **EVIDENCE:** [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md#L48), [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md#L60), [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md#L77-L84), [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md#L104-L112); [xsw_gate.sh](file:///home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/xsw_gate.sh#L49-L59).
- **SCOPE:** [rc731_switch_fix_design.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc731_switch_fix_design.md) (add empty scalar `id` to S6) and [xsw_gate.sh](file:///home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/xsw_gate.sh) (`MUT_CELLS`).

---

*Caveat:* Static read-only review per tool limits (no commands or tests executed); all runtime and mutant-killing outcomes are marked `INFERRED` from source inspection and CodeGraph impact queries.

**DO NOT SHIP**

