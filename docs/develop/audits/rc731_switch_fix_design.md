# RC-731 + RC-733: fork chunk switch reaches the bounded engine and mirrors vision regions (design, 2026-12-14)

Unit: **X-SW** (one Sonnet implementer, own worktree). Ships before the X6 page is briefed: X6's P6.1/P6.2 need a
switch that works on a fork dataset.

## 0. Facts (lead-verified this session)

- **Runtime repro** (`/home/jo/rf/ragflow-go-lab/build-wp17/rc731-evidence/pre_fix/`): a no-op switch
  (`available_int: 1` on an available chunk) of the music fork dataset answers HTTP 500
  `qdrant contract operation unsupported: chunk update [available_int id]`.
- The switch (`internal/service/chunk/chunk.go:1404-1410`) and its revert (`:1448-1454`) send condition
  `{id: <string>, doc_id: <string>}` and value `{id: <same string>, available_int: n}`. The router sends a fork
  dataset to `DocEngine.UpdateChunks` (`internal/engine/fork_qdrant_router.go:175-184`).
- The bounded engine (`internal/engine/qdrant/docengine.go:606-647`) refuses that shape three times over, in this
  order:
  1. Value: the availability branch needs `len(newValue) == 1`, so it falls to `default` (the observed error).
  2. Condition `id`: `stringList` accepts only `[]string` and `[]any`, never a scalar string (`:261-283`, `:206-209`).
  3. Condition `id` and `doc_id` together: refused for every shape except delete (`:240-242`).
- **Other `UpdateChunks` callers** (all ten sites read). Only the switch and its revert send this shape.
  - The status toggle (`internal/service/document/wiki_refresh.go:61`) sends `{id: [..]}` with `{available_int}`,
    which is already accepted.
  - Every other site sends a value with other keys (pagerank, nav, rename, artifact, memory, chunk edit) or a
    `kb_id` or `exists` condition. Its bounded behaviour is unchanged by this design.
- The upstream store (`ChunkStore.UpdateChunks`, `chunkstore_update.go:187`) already takes the switch shape. It writes
  the redundant `id` into the payload, which leaves the value unchanged.
- **RC-733 (new):** prod's switch mirrors availability onto vision region points keyed by `source_chunk_ids_kwd`
  (`ragflow_p1 api/apps/restful_apis/chunk_api.py:1637-1685` → `DocumentService.update_vision_regions_availability`,
  vendored `document_service.py:224-262`, invariant 12). Without it, a disabled chunk keeps answering through vision
  retrieval.
  - Go's `SwitchChunks` is the route (`handler/chunk.go:375`); its body has no vision step.
  - Go mirrors only per document (`forkrun.SetVisionDocAvailability`, `purge.go:347`;
    `qdrant.Client.SetVisionDocAvailability`, `vision_lifecycle.go:209`).
  - Lab vision points carry `source_chunk_ids_kwd` (`forkindex/visiongateway.go:50`, `:319`).
  - Today the gap is hidden because the switch errors first. Fixing RC-731 alone would expose it.
- The chunk-edit twin (`UpdateChunk`'s `available`, prod `chunk_api.py:1506`) belongs to RC-416 (class C, trigger:
  chunk editing in go-live scope) and is not in this unit.

## 1. Change

Revision 2 folds Terra r1 (`rc731_switch_fix_design_review_terra_r1.md`, DO NOT SHIP: F1 blocker, F3 major, F2/F4-F7
minor). Revision 3 folds Neon r2 (`rc731_switch_fix_design_review_neon_r2.md`, DO NOT SHIP; all seven findings
lead-verified): the gate's KEEP counts and ALLOW list (R2-1, R2-2), one golden file (R2-3), W2 and W3e tightened
(R2-4, R2-5), the C1 scope wording (R2-6), S6 and seven more mutants (R2-7). Round cap reached: no further design
round; the brief carries the rest.

**C0, write check before the first write (Terra F1; prod invariant 228, `ragflow_p1 chunk_api.py:392-402`,
`:1661-1665`):** in `SwitchChunks`, every requested id is read (`GetChunk`, as today) and checked **before** any
engine write, version or mirror. A refusal fails the whole request with
`fmt.Errorf("can't switch %s: %s", id, reason)` and writes nothing. The reasons are:
- `not found`: no row;
- `not a chunk of this document`: the row's `doc_id` differs;
- `not a chunk`: the row has a non-empty `compile_kwd`.

A `GetChunk` error now fails the request instead of being logged. Without a row, membership cannot be checked, and
the vision mirror would otherwise act on an unverified id. The rule is one helper, `chunkWriteRefusal(row,
documentID) string`, beside `chunkSnapshotAvailability`. It applies to every dataset kind, as in prod.

**C1, bounded engine (`internal/engine/qdrant/docengine.go`), availability shape only:**

- Value: accept `{available_int}` as today, or `{available_int, id}` when `id` is a string equal to the condition's
  `id` and that condition `id` is a single string. The payload written stays `{available_int: n}`; `id` is never
  written. Any other extra key, a differing `id`, or a value `id` with a list condition stays `unsupported`.
- Condition `id`: a non-empty scalar string is accepted for `shapeAvailability` only (as a one-element match). Delete
  and search keep their current rules.
- Condition `id` plus `doc_id`: accepted for `shapeAvailability` when `doc_id` is a non-empty string (it becomes
  `scope.DocID`, as delete does). The filter is kb + doc scope plus `id` match. `doc_id` is kept in the filter as
  defence in depth beside C0: a row that C0 read and that moved documents before the write is not touched.
- The doc comment of `UpdateChunks` lists the new accepted shape.
- Side shapes this relaxation also admits (Terra F2), with nothing wider than the existing `{id:[..]}`:
  `{id:[list], doc_id}` and `{id:"c"}` with `{available_int}`. Both are defined as accepted and pinned (S10).

**C2, vision mirror:**

- `qdrant.Client.SetVisionChunkAvailability(ctx, tenantID, datasetID string, generation int64, chunkIDs []string,
  available int) error` in `vision_lifecycle.go`, beside `SetVisionDocAvailability`, with the same collection pair
  and the same existence skip:
  - per-dataset collection: `must [kb_id = datasetID, source_chunk_ids_kwd match any chunkIDs]`;
  - legacy collection: `must [source_chunk_ids_kwd match any chunkIDs]` (the doc-level twin's kb-less legacy rule);
  - payload `{available_int}` only; empty `chunkIDs` → no request; `available` not 0/1 → error;
  - ids deduplicated, keeping order (prod `dict.fromkeys`).
- Add it to the `forkrun.VisionLifecycle` interface. Add `forkrun.SetVisionChunkAvailability(ctx, docEngine,
  tenantID, kbID, chunkIDs, available)`, the twin of `SetVisionDocAvailability`: nil vision or nil DB → nil, no fork
  profile → nil, else one `GetWithVisionGeneration` read.
- `SwitchChunks`: after `s.markWikiDirty(...)`, call `forkrun.SetVisionChunkAvailability(ctx, s.docEngine,
  targetTenantID, datasetID, chunkIDs, availableInt)` with **all** requested ids. On error return
  `fmt.Errorf("vision availability update failed (repeat the switch to repair it): %w", err)` (Terra F5).
  - No revert, as in prod. The text switch and its version stand, and the dirty mark has already run.
  - A retry heals: the chunk no longer moves, so no version is written, while the engine write and the mirror run
    for every id again.
  - `markWikiDirty` does not move. X6's F3 fold may relocate it.

## 2. Pins (input shape × path; one pin per cell; each mutated)

| Pin | Package | Input | Expect |
|---|---|---|---|
| S1 | engine/qdrant | the exact switch maps: `{id:"c",doc_id:"d"}`, `{id:"c",available_int:0}` | one `POST /points/payload?wait=true`; filter carries kb scope, `doc_id=d`, `id` any `[c]`; payload is `{available_int:0}` only |
| S2 | engine/qdrant | the revert maps (`available_int` 1) | as S1 with 1 |
| S3 | engine/qdrant | value `id` ≠ condition `id` | `unsupported`, no request |
| S4 | engine/qdrant | value `{id, available_int, content_with_weight}` | `unsupported`, no request |
| S5 | engine/qdrant | condition `{id:["c"]}`, value `{id:"c",available_int:0}` (list condition + value id) | `unsupported` |
| S6 | engine/qdrant | `{id:"c",doc_id:""}`; `{id:"",doc_id:"d"}`; `{id:" ",doc_id:"d"}` | `unsupported`, no request |
| S7 | engine/qdrant | scalar `id` in a delete and in a search condition | still refused as before |
| S8 | engine/qdrant | existing shapes `{id:[..]}`/`{doc_id}` + `{available_int}`, delete `{id:[..],doc_id}` | request bodies unchanged (existing pins stay green) |
| S9 | engine (router) | `SwitchChunks`'s maps through the real `forkQdrantRouter` for a fork dataset | reaches the bounded engine and succeeds (no `unsupported`) |
| V1 | engine/qdrant | `SetVisionChunkAvailability` with both collections present | two requests, filters and payload as in C2 |
| V2 | engine/qdrant | per-dataset missing / legacy missing / empty ids / available=2 / duplicate ids | skip / skip / no request / error / one entry each |
| V3 | ingestion/forkrun | no fork profile; profile at generation g | no call; call with g |
| W1 | service/chunk | `SwitchChunks` success | the mirror gets all requested ids (moved or not) and `availableInt`, after the dirty mark (`markWikiDirtyFunc`); the exact engine maps are recorded and equal the shared golden |
| W2 | service/chunk | mirror error | error returned, text starts with `vision availability update failed (repeat the switch to repair it): ` and wraps the injected error; `markWikiDirtyFunc` ran; the engine got exactly one `UpdateChunks` per requested id (none after the mirror). Under `!ee` (`stub.go:47`) `chunkSwitchMoves` is false, so `applied` is empty and `revertChunkSwitches` writes nothing: the "no revert" assertion is the write count (Terra F4, Neon R2-4) |
| W3a/b/c/d | service/chunk | a foreign-doc id / a missing id / a `compile_kwd` row / one valid plus one foreign id | refused with the C0 reason; **no** engine write, mirror call or dirty mark |
| W3e | service/chunk | `GetChunk` error | the returned error wraps the injected error (`errors.Is`) and is not the `not found` refusal; no write (Neon R2-5) |
| W4 | service/chunk | stateful: per-dataset mirror succeeds, legacy fails; second identical call | the second call repeats the engine write and both mirror writes (Terra F3: pins the retry argument) |
| S10 | engine/qdrant | `{id:["a","b"],doc_id:"d"}` and `{id:"c"}` with `{available_int}` | accepted; filter as S1 (Terra F2) |
| V3b | ingestion/forkrun | fork mode off / nil DB | no call (twin of `forkmode_off_test.go:61`) |

Use each package's existing fakes and `httptest` Qdrant pattern. For W1-W4, use the `visionStatusEngine` pattern
(`document_vision_status_test.go:26-45`): `forkmode` on and an engine that exposes a concrete `*qdrant.Client` over
`httptest` (Terra F7). Pins drive the maps `SwitchChunks` builds, not a hand-made sibling shape. W1 records them, and
S1, S2 and S9 load the same golden (`testdata/rc731_switch_maps.json` beside each test, or one shared Go var in a
`_test.go` per package, kept equal by W1; Terra F6). **Revision 3 (Neon R2-3):** one file only,
`internal/engine/qdrant/testdata/rc731_switch_maps.json`; S1/S2 read it as `testdata/…`, S9 as `qdrant/testdata/…`,
W1 as `../../engine/qdrant/testdata/…` (Go runs a test in its package directory). Existing tests this design
changes: `TestUpdateChunksRefusesOtherShapesBeforeHTTP` (`docengine_test.go:532`, `:536` list the two side shapes as
refused: move them to S10) and the two switch tests that return no row (`chunk_test.go:2715`,
`chunk_permissions_test.go:83-85`: give them a row of the document). Test doubles that embed `VisionLifecycle` (`purge_test.go:352`
`fakeVision`; `fork_done_gate_test.go:654`, `fork_purge_open_test.go:70`) gain or tolerate the new method.

## 3. Verification and deploy smoke

- `bash build.sh --test` on `./internal/engine/...`, `./internal/ingestion/forkrun/...`, `./internal/service/chunk/...`.
  Mutate each pin (C1's three relaxations one at a time, the value-id equality, the payload strip, the doc scope, the
  mirror call, the error return).
- Deploy smoke (`rc731-evidence/`): rerun `repro_switch.sh` (expect 200). Then on one music chunk that has vision
  region points (find one by a qdrant-go scroll on `source_chunk_ids_kwd`, container IP, never `localhost:6333`),
  switch it to 0 and back to 1. After each step, `/retrieval` and the region points' `available_int` must agree.
  Scan the logs.

## 4. Out of scope (recorded)

- RC-416 (chunk edit vision resync, its `available` twin).
- Accepted gap, prod parity (Terra F5): when the mirror fails after the text switch, the chunk reads disabled while
  its regions stay enabled until it is switched again. The web client does not refetch on error. A revert is not a
  clean fix: `!ee` has none, and a mirror-before-commit order can diverge the same way on an enable. The error text
  tells the user to repeat the switch.
