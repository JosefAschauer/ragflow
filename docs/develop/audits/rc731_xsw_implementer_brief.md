# RC-731 + RC-733 X-SW implementer brief (lead, 2026-12-14, session 14e): the fork chunk switch reaches the bounded engine and mirrors vision regions

X-SW builds `rc731_switch_fix_design.md` (revision 3; Terra r1 folded; Neon r2 folded as stated under "Review
record"). Class: RC-731 is A, RC-733 is B. The work runs under the scripted-steps workflow: run the fixed command list
in order. Each gate command prints `ok` lines or one `STOP step=<name>: <reason>` with a log path. Go back to reasoning
only after a STOP, and then open only the log it names.

**Challenge the brief.** If a hard fact below does not match the code, or a prescribed assertion would still let a
plausible wrong implementation pass, say so under "Brief challenges". Fix it if the fix stays inside SCOPE; otherwise
stop and report it. An empty section is a valid answer.

**Code lookup rules.** CodeGraph first (`codegraph explore/node/callers/impact` in the worktree, indexed), Serena
`find_referencing_symbols` for callbacks and method values, Grep/Read for literals.

## Hard facts (verified by the lead this session at spike `249ee0caf0`; code identical to `f79ddc2fee`)

- **Worktree** `/home/jo/rf/ragflow_go-rc731xsw`, branch `rc731/xsw`, at `f79ddc2fee`, CodeGraph-indexed. Not
  bind-mounted anywhere. **This unit ends at a commit on `rc731/xsw`.** The lead merges and deploys.
- **Runtime repro** (`/home/jo/rf/ragflow-go-lab/build-wp17/rc731-evidence/pre_fix/`): a no-op switch of a music fork
  dataset chunk answers HTTP 500 `qdrant contract operation unsupported: chunk update [available_int id]`.
- **`SwitchChunks`** (`internal/service/chunk/chunk.go:1322-1429`):
  - The read loop `:1361-1378` calls `s.docEngine.GetChunk(ctx, indexName, cid, []string{datasetID})` per id. A
    `GetChunk` error is logged today and the toggle goes on; its comment (`:1354-1360`, "A failed read only costs the
    history entry ...") describes that and must be rewritten for C0.
  - `beginChunkSwitchEE` (`:1395-1400`) is a stub under `!ee` (`stub.go:57-63`): `finish` is nil, the version is 0.
  - The engine write loop `:1402-1420` sends condition `{id: <string>, doc_id: <string>}` and value
    `{id: <same string>, available_int: n}` for **every** requested id, moved or not. On a write error it calls
    `revertChunkSwitches(…, applied)` (`:1413-1415`); the commit path (`:1421-1426`) calls it again, so the line
    occurs twice (the gate's KEEP counts 2). Under `!ee` `chunkSwitchMoves` is always false (`stub.go:47`), so
    `moved` and `applied` are always empty and `revertChunkSwitches` returns at once (`:1439-1441`): in this tree no
    revert ever writes, and nothing ever "moves".
  - `s.markWikiDirty(ctx, targetTenantID, datasetID, documentID, chunkIDs, historyVersion)` (`:1427`) gets all
    requested ids; unit tests capture it with `markWikiDirtyFunc` (`:122`, `:2298-2300`).
  - `revertChunkSwitches` (`:1438-1461`) sends the same map shape.
- **Bounded engine** (`internal/engine/qdrant/docengine.go`):
  - `parseChunkCondition` (`:179-257`): a non-empty string `doc_id` sets `sel.scope.DocID` for every shape
    (`:193-196`); a list `doc_id` is refused for `shapeAvailability` (`:198-200`). `id` goes through `stringList`
    (`:261-283`), which refuses a scalar string (`:208-211`). Two selectors are refused unless the shape is delete
    with a scope doc (`:240-242`).
  - `UpdateChunks` (`:606-647`): the availability branch needs `len(newValue) == 1` (`:617`); everything else falls
    to `default` → `unsupported("chunk update [keys]")` (the observed error). Its doc comment (`:600-605`) lists the
    accepted shapes.
- **Router**: a fork dataset's `UpdateChunks` reaches `DocEngine.UpdateChunks` (`internal/engine/fork_qdrant_router.go:175-184`).
- **Vision**:
  - `qdrant.Client.SetVisionDocAvailability` (`internal/engine/qdrant/vision_lifecycle.go:209-245`): collection pair
    from `VisionCollectionNames`, per-dataset filter `kb_id`+`doc_id`, legacy filter `doc_id` alone, existence skip,
    payload `{available_int}`, `available` not 0/1 is an error.
  - `forkrun.VisionLifecycle` (`internal/ingestion/forkrun/purge.go:28-35`) with `var _ VisionLifecycle =
    (*qdrant.Client)(nil)` (`:37`). `engineVision` (`:71-81`) returns nil when fork mode is off or the engine has no
    `VisionStore() *qdrant.Client`.
  - `forkrun.SetVisionDocAvailability` (`purge.go:347-361`): nil vision or nil `dao.DB` → nil; one
    `GetWithVisionGeneration` read; no profile → nil.
  - The only explicit implementer besides `*qdrant.Client` is `fakeVision` (`purge_test.go:352`).
    `generationVision` (`purge_generations_test.go:27`) and `vgVision` (`purge_test.go:728`) embed `fakeVision`;
    `fork_done_gate_test.go:654` and `fork_purge_open_test.go:70` embed the interface. (The `fakeVision` in
    `vision_generation_lifecycle_test.go` is an unrelated Qdrant HTTP fixture.)
  - Test pattern: `visionStatusEngine` / `visionRecorder` (`internal/service/document/document_vision_status_test.go:20-60`)
    is an engine double exposing a concrete `*qdrant.Client` on `httptest`. It is in another package: the chunk
    pins need their own small copy in `rc731_xsw_test.go`.
- **Existing test C1 changes**: `TestUpdateChunksRefusesOtherShapesBeforeHTTP` (`internal/engine/qdrant/docengine_test.go:526-554`)
  lists `{id:"c1"}`+`{available_int:0}` (`:532`) and `{id:["c1"],doc_id:"docA"}`+`{available_int:0}` (`:536`) as
  refused. C1 accepts both (design S10): remove those two entries there; S10 pins them as accepted. Keep every other
  entry.
- **Existing tests C0 breaks** (both return no row today, so C0 refuses them as `not found`):
  - `TestSwitchChunksUpdatesDocEngineWithAvailableInt` (`chunk_test.go:2715-2790`, `switchChunksEngineMock.rows`
    nil): give `rows` for `chunk-1`/`chunk-2` with `doc_id: "doc-1"`. Keep its assertions.
  - the `switch` op of `chunk_permissions_test.go:83-85` (`updateChunkTestEngine{}`, `existingChunk` nil): set
    `existingChunk` to a `doc-1` row. Keep the permission matrix unchanged.
- **Prod reference** (read-only): write check `ragflow_p1 api/apps/restful_apis/chunk_api.py:392-402`, switch and
  vision mirror `:1637-1685`.
- **Gate** `$S/xsw_gate.sh` (subcommands `go`, `unit [qd|en|fr|ch|is]`, `mutants`). Read its header once. Lead dry run:
  see "Dry run".

## Prescribed change

The design is the spec: C0, C1, C2 as written in `rc731_switch_fix_design.md` §1. In short:

1. **C0** (`chunk.go`): helper `chunkWriteRefusal(row map[string]interface{}, documentID string) string` beside
   `chunkSnapshotAvailability`; reasons `not found`, `not a chunk of this document`, `not a chunk` (non-empty
   `compile_kwd`). The read loop returns `fmt.Errorf("can't switch %s: %s", id, reason)` on a refusal and returns a
   `GetChunk` error, all before `beginChunkSwitchEE` and before any engine write. Rewrite the loop's comment.
2. **C1** (`docengine.go`): availability shape only. Value `{available_int}` or `{available_int, id}` with `id` a
   string equal to a scalar-string condition `id`; payload stays `{available_int: n}`. Condition `id` scalar non-empty
   string accepted for `shapeAvailability` only. `id` + non-empty string `doc_id` accepted for `shapeAvailability`
   (doc scope plus `id` match). Delete and search unchanged. Update the doc comment.
3. **C2**: `qdrant.Client.SetVisionChunkAvailability(ctx, tenantID, datasetID string, generation int64, chunkIDs
   []string, available int) error` beside its doc twin (filters `kb_id` + `source_chunk_ids_kwd` any / legacy
   `source_chunk_ids_kwd` any; empty ids → no request; ids deduplicated keeping order; 0/1 check); add it to
   `VisionLifecycle` and to `fakeVision`; `forkrun.SetVisionChunkAvailability(ctx, docEngine, tenantID, kbID,
   chunkIDs, available)`, the twin of `SetVisionDocAvailability`. In `SwitchChunks`, after `s.markWikiDirty(...)`,
   call it with all requested ids; on error return `fmt.Errorf("vision availability update failed (repeat the switch
   to repair it): %w", err)`. No revert.

## Cells (one pin per cell; test names `TestRC731<cell>_<Words>`)

The design's §2 table is the cell list (S1-S10, V1-V3b, W1-W4); the gate's `CELLS` names them per package. Pins drive
the maps `SwitchChunks` builds: W1 records them and asserts they equal the golden
`internal/engine/qdrant/testdata/rc731_switch_maps.json`; S1, S2 and S9 load
the same file by relative path (design §2 last paragraph, revision 3). W2 and W3e as tightened in revision 3: W2
asserts the error prefix, `errors.Is` the injected mirror error, and exactly one `UpdateChunks` per id; W3e asserts
`errors.Is` the injected `GetChunk` error and that the text is not the `not found` refusal.

**Golden content (Terra brief r1 F2).** Under `!ee` a successful switch never reverts (`applied` is empty), so W1
records the switch maps from `SwitchChunks` and the revert maps by calling `svc.revertChunkSwitches(ctx, idx, ds,
doc, []chunkSwitchTarget{{chunkID: …, existing: row}})` directly (same package). Both halves go into the golden.

**Setup conditions that decide whether a mutant dies (Terra brief r1 X-1):**
- V3b (`fr-forkmode-ignored`, `fr-nil-db`): each case makes every other precondition true: a profile row, fork mode
  on (for the nil-DB case) and an engine exposing `VisionStore`. Otherwise the mutant returns early and survives.
- W4 (`ch-skip-unmoved`): the engine double's `GetChunk` returns the `available_int` last written, so the second call
  sees the requested state already in place.
- W3d (`ch-check-after-first-write`): the valid id comes before the foreign one.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-rc731xsw`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc731-evidence`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT spike/go-qdrant-rc1` | no `DONE` line |
| 2 | Write the pins only (all cells; the `fakeVision` method and the forkrun/qdrant signatures may be added as stubs that return nil so the packages build). `bash $S/xsw_gate.sh unit` per key: expect STOP with the behaviour cells failing (RED). Copy the FAIL lines. Expected GREEN on base: S3 S4 S5 S6 S7 S8 (refusals that hold today) and V3b (no call, which a nil stub also satisfies; Terra brief r1 F1). Every other cell is RED | an existing test fails, or a cell outside S3-S8 and V3b passes on base: fix the pin (at most three cycles), then stop |
| 3 | The production change (C0, C1, C2) and the two existing tests' rows | none |
| 4 | `bash $S/xsw_gate.sh unit` (all five keys) | STOP: fix, rerun 4 |
| 5 | `bash $S/xsw_gate.sh go` | STOP: fix, rerun 5 |
| 6 | Commit, staged by name: "fix(chunk): RC-731 fork chunk switch reaches the bounded engine; RC-733 mirror switch onto vision regions"; body: the write check before the first write, the bounded engine's switch shape, the per-chunk vision mirror; trailers `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3` | `git status --porcelain --untracked-files=no` not empty, or `git ls-files --others --exclude-standard -- internal` not empty (the mutant restore cleans `internal/`) |
| 7 | Write the mutants below as patches: edit, `git -C $WT diff > $EV/mutants/<id>.patch`, `git -C $WT checkout -- .` | none |
| 8 | `bash $S/xsw_gate.sh mutants` | SURVIVED or PARTIAL: strengthen the pin, amend, rerun 4-8. INVALID: fix the patch |
| 9 | Report | none |

**Stop rule.** At most three fix-and-rerun cycles on one step; then stop and report in the fixed shape: UNIT,
VERDICT, REASON, EVIDENCE (log lines), SCOPE. Never edit the gate script. Never merge or push. Never touch the main
checkout, production containers or `localhost:6333`. No deploy: the lead runs the deploy smoke.

**Mutants** (ids are the gate's `MUT_CELLS`; each must make every listed cell fail).

| id | Mutation |
|---|---|
| `qd-no-value-id` | the value-`id` acceptance removed (only `{available_int}` passes) |
| `qd-value-id-unchecked` | value `id` accepted without comparing it to the condition `id` |
| `qd-value-extra-key` | any extra value key accepted next to `available_int` |
| `qd-value-id-list-cond` | value `id` accepted with a list condition `id` |
| `qd-no-scalar-id` | scalar condition `id` refused again |
| `qd-scalar-id-all-shapes` | scalar condition `id` accepted for delete and search too |
| `qd-no-id-docid` | `id` + `doc_id` refused again for the availability shape |
| `qd-docid-dropped` | `doc_id` accepted but not put into the filter scope |
| `qd-empty-docid` | an empty `doc_id` accepted with `id` |
| `qd-id-in-payload` | the payload written includes `id` |
| `qd-vision-no-kb` | the per-dataset vision filter without `kb_id` |
| `qd-vision-legacy-kb` | the legacy vision filter with `kb_id` |
| `qd-vision-no-skip` | a missing collection not skipped |
| `qd-vision-no-dedupe` | ids not deduplicated |
| `qd-side-shapes-refused` | `{id:[list], doc_id}` and `{id:"c"}` with `{available_int}` refused |
| `en-router-store` | the router sends a fork dataset's update to the upstream store |
| `fr-no-profile-check` | the forkrun twin calls vision without a profile |
| `fr-wrong-generation` | the forkrun twin passes generation 0 instead of the profile's |
| `fr-forkmode-ignored` | the forkrun twin ignores `engineVision`'s nil (fork mode off) |
| `ch-no-mirror` | the vision mirror call removed |
| `ch-mirror-moved-only` | the mirror gets only the moved ids |
| `ch-mirror-error-dropped` | the mirror error logged, not returned |
| `ch-mirror-reverts` | on a mirror error, loop over `targets` and `UpdateChunks` each back to `chunkSnapshotAvailability(target.existing)` (an unconditional revert: `revertChunkSwitches(…, applied)` is a no-op under `!ee`) |
| `ch-no-write-check` | `chunkWriteRefusal` never refuses |
| `ch-no-compile-kwd-check` | the `compile_kwd` reason removed |
| `ch-check-after-first-write` | the check runs inside the write loop, per id, after the previous id's write |
| `ch-getchunk-error-logged` | a `GetChunk` error logged and skipped again |
| `ch-skip-unmoved` | the engine write and the mirror skip an id whose `chunkSnapshotAvailability(existing) == availableInt` (`moved` is always empty under `!ee`, so a `moved`-based skip would not test the retry) |
| `qd-empty-scalar-id` | an empty or blank scalar condition `id` accepted |
| `qd-vision-empty-request` | empty `chunkIDs` still sends a request |
| `qd-vision-bad-available` | the 0/1 check on `available` removed |
| `fr-nil-db` | the forkrun twin's nil `dao.DB` check removed (it reads the profile anyway) |
| `ch-mirror-before-mark` | the mirror call moved before `s.markWikiDirty(...)` |
| `ch-error-text` | the mirror error returned without the `vision availability update failed (repeat the switch to repair it): ` prefix |
| `ch-no-docid-check` | the `not a chunk of this document` reason removed (other reasons kept) |

## Scope

The gate's `ALLOW` list: `docengine.go`, `vision_lifecycle.go`, `forkrun/purge.go`, `service/chunk/chunk.go`, the four
new `rc731_xsw_test.go` files, the golden `internal/engine/qdrant/testdata/rc731_switch_maps.json`, `purge_test.go`,
`fork_done_gate_test.go`, `fork_purge_open_test.go`, `chunk_test.go` and `chunk_permissions_test.go` (rows only),
`docengine_test.go` (the two side-shape entries only). A needed change anywhere else: stop and report it.

## Report

Fixed shape per failure. Otherwise: commit id; the RED lines of step 2; the gate's `ok` lines of steps 4, 5 and 8
verbatim; the mutant table; "Brief challenges"; trial numbers (tool calls, wall time, pins and cells, mutants, STOPs).

## Dry run

Lead dry run on base `f79ddc2fee`, 2026-12-14, `CHECK_NAMES=0`, exit 0 for each key: `unit` qd, en, fr, ch (session
14d) and is (session 14e) whole package ok. Logs under `$EV/dryrun/`.

## Review record

- Design: Terra r1 (`rc731_switch_fix_design_review_terra_r1.md`, F1-F7 folded in revision 2), Neon r2
  (`rc731_switch_fix_design_review_neon_r2.md`, R2-1 to R2-7 lead-verified and folded in revision 3 and the gate).
  Round cap reached for the design.
- Brief: Terra r1 (`rc731_xsw_brief_review_terra_r1.md`, SHIP WITH CHANGES; F1-F4, X-1 and X-2 folded).
