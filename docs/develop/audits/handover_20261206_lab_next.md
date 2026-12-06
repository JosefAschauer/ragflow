# Lab handover 2026-12-06 → next lab session

Supersedes `handover_20261205z4_lab_next.md`. Its open items carry forward unless settled below.

## Done this session (P-RC267 U1 and U2, worktree only; no deploy, no lab data, no push)

Worktree `/home/jo/rf/ragflow_go-prc267`, branch `prc267/go`:

- **U1 `fd2ae1d0f`**: `vision_generation int32` (`type:int;not null;default:0`) on `entity.Knowledgebase` and
  `entity.Task`.
  - `--migrate` runs `migrateVisionGeneration`, a port of prod's helper (ADD; NULL→0 then MODIFY on MySQL; SET
    DEFAULT).
  - Server modes refuse to start without the column: `requireVisionGeneration`, called next to
    `requireForkSettingsBackfill`.
  - Pins: SQLite unit tests, plus MySQL tests run through `go-lab-mysql-it.sh`, including the real `migrateSchema`.
    All 10 mutants are killed.
  - Observed on lab MySQL: AutoMigrate fails with Error 1138 on a NULL-able column holding NULLs, and
    `autoMigrateSafely` swallows it. Only the helper converges that shape.
  - Recorded gap: the gate's wiring into `InitDB` is unpinned (mutant M11), as in the precedent.
- **U2 `57ad77b26`**: `internal/engine/qdrant/vision_name.go` holds `VisionName`, `LegacyVisionName`,
  `ParseVisionName`, `OwnsVisionCollection` and `IsVisionCollection`.
  - Every name builder and suffix predicate now goes through the codec; the copies are deleted.
  - Golden v2 is bound in full. R1 is enforced by the type system: there is no call without a generation.
  - A grep pin refuses a `_vision` literal anywhere outside the codec.
  - `forkindex.Attempt` and the forkrun attempt structs gain `TenantID`, filled by Go. `New` refuses a missing or
    mismatched tenant. This is not on the sidecar wire, but `tools/golabforkindex` configs now need `"tenant_id"`.
  - Every site still passes generation 0; U3 threads the real value.
  - All 38 mutants are killed.
  - The enrichment rules digest was re-recorded with **version 4 kept** (lead decision: U2 changes no outcome for
    filled attempts). **U3 changes the source of enrich's name to the verdict's generation, so U3 must raise
    `enrichmentRulesVersion` (`forkrun/enrich_failure.go:147`) and re-record the digest.**
- **Trial vendor** (uncommitted on purpose, PLAN §3 default route): the golden
  `vision_sidecar/vendor/test/unit_test/rag/utils/rc267_vision_collection_name_golden.json` (byte-equal to prod
  `55f918263`) and the `vision_sidecar/manifest.json` change. **Never stage them.** The U2 golden tests fail without
  them until the U0 vendor commit lands.
- Suites: `./internal/... ./tools/... ./cmd/...` has 168 `ok`. The build in `build-u2adm/bin-prc267` (the single
  bin dir for every unit) links with LLD 20.1.8, and every mode's help runs.
- Briefs and reports: `/tmp/claude-1000/s/918618845234/scratchpad/` (`u2_brief.md`, `mut/`, `mut2/`). These are
  scratch and may be gone.

## Next (lab)

1. **Design and brief U3** (snapshot + stamps), PLAN.md §2 D2/D3, §3 row U3, §4 row U3.
   - One long-lived `implementer` agent. The U1/U2 agent was session-bound, so start a new one with a full hard-facts
     block.
   - Copy the env and test mechanics from `reference_go_lab_test_from_worktree.md`.
   - U3 shares `forkrun` with U5 and U6, so run them in sequence.
   - Bring threading of the generation into `VisionCollectionNames`, `DropVisionCollection` and
     `labdata.visionCollection` (they still pass 0 internally) into U3/U6/U10 as the plan assigns.
   - The trial vendor must be extended to the step-4 Python files before U4 (the sidecar canonical_* slots).
2. Then U4 → U5, U6, U7 → U8, U9, U10, as in PLAN §3. Diff review per §6, including the §7 binding checks.
3. **Register candidate (not registered):** `internal/ingestion/task/pipeline_e2e_test.go:75,99` calls
   `elasticsearch.NewEngine` and `infinity.NewEngine` without the new `ctx` argument. The all-tags compile check
   (`-tags …,e2e`) fails on it. It was there before at base `b20d77cfc`. Next free number: RC-497.
4. Unchanged from z4: R1 is blocked on prod's RC-417 merge; RC-489 waits for C3-F5 U4; the Phase 8 paid run needs
   the operator's OK.

## Facts and caveats

- The foreign 4-line `AGENTS.md` change is still unstaged in the main checkout.
- The register's state tally table is still stale.
- `TaskDAO.DeleteIngestionTasksByDocIDs` has only test callers, so it is a deletion candidate. It is not
  registered.
