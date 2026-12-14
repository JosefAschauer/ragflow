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

**C1, bounded engine (`internal/engine/qdrant/docengine.go`), availability shape only:**

- Value: accept `{available_int}` as today, or `{available_int, id}` when `id` is a string equal to the condition's
  `id` and that condition `id` is a single string. The payload written stays `{available_int: n}`; `id` is never
  written. Any other extra key, a differing `id`, or a value `id` with a list condition stays `unsupported`.
- Condition `id`: a non-empty scalar string is accepted for `shapeAvailability` only (as a one-element match). Delete
  and search keep their current rules.
- Condition `id` plus `doc_id`: accepted for `shapeAvailability` when `doc_id` is a non-empty string (it becomes
  `scope.DocID`, as delete does). The filter is kb + doc scope plus `id` match. `doc_id` is kept in the filter on
  purpose: Go has no pre-write membership check like prod's invariant 228, so the scope is what keeps a switch
  inside its document.
- The doc comment of `UpdateChunks` lists the new accepted shape.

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
  `fmt.Errorf("vision availability update failed: %w", err)`.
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
| S6 | engine/qdrant | `{id:"c",doc_id:""}` | `unsupported` |
| S7 | engine/qdrant | scalar `id` in a delete and in a search condition | still refused as before |
| S8 | engine/qdrant | existing shapes `{id:[..]}`/`{doc_id}` + `{available_int}`, delete `{id:[..],doc_id}` | request bodies unchanged (existing pins stay green) |
| S9 | engine (router) | `SwitchChunks`'s maps through the real `forkQdrantRouter` for a fork dataset | reaches the bounded engine and succeeds (no `unsupported`) |
| V1 | engine/qdrant | `SetVisionChunkAvailability` with both collections present | two requests, filters and payload as in C2 |
| V2 | engine/qdrant | per-dataset missing / legacy missing / empty ids / available=2 / duplicate ids | skip / skip / no request / error / one entry each |
| V3 | ingestion/forkrun | no fork profile; profile at generation g | no call; call with g |
| W1 | service/chunk | `SwitchChunks` success | the mirror gets all requested ids (moved or not) and `availableInt`, after the dirty mark |
| W2 | service/chunk | mirror error | error returned with the prefix; no revert call; dirty mark ran; version committed |

Use each package's existing fakes and `httptest` Qdrant pattern. Pins drive the maps `SwitchChunks` builds, not a
hand-made sibling shape (S9, W1).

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
- Prod's invariant-228 membership pre-check: Go scopes by `doc_id` instead (C1). Not a defect; noted for parity.
