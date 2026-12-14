# RC-731 X-SW diff review, round 1 (Codex gpt-6.1-terra, high)

Reviewer: codex gpt-6.1-terra, reasoning effort high (profile: default; binary 0.177.4). Model named by the
invoker's brief (TIER: regular); the agent file's regular-tier default is gpt-6.2-sol.
Scope: `git diff f3a25d2cad 3d88a3bb8f` (13 files, +989/-23), read only through git. Codex ran `-s read-only`;
`git status --short` of the main checkout unchanged afterwards. Codex raw output kept at
`/tmp/claude-1000/s/550831937270/scratchpad/codex-terra.out` (scratch, not durable).
Every Codex finding below was re-checked by the reviewing agent against the code at 3d88a3bb8f; severity and
status are the agent's after that check.

## Impact checked

- `parseChunkCondition` (CodeGraph callers/impact, base index): `DocEngine.Search`, `DeleteChunks`, `UpdateChunks`
  (+ `DropChunkStore` transitively). Agent check of 3d88a3bb8f docengine.go:179-264: the scalar-id branch is
  gated `shape == shapeAvailability`; the guard `selectors > 1 && (shape == shapeSearch || DocID == "")` is, for
  delete and search, identical to the base guard; availability with a doc_id list is refused earlier (`:201`).
  No widening of delete or search.
- `DocEngine.UpdateChunks` (CodeGraph impact): reached via `forkQdrantRouter.UpdateChunks` (router :175-184) by
  switch/revert, chunk edit, rename, pagerank, wiki/artifact, memory, compile paths. Only the availability case
  changed; pagerank and remove cases untouched; the written payload stays `{available_int: n}` (`:635`).
- `SwitchChunks` (CodeGraph callers): chunk handler PATCH route, service and permission tests. `GetChunk`
  implementations reached through `s.docEngine` (agent read): qdrant `DocEngine.GetChunk` :569-604 and
  `ChunkStore.GetChunk` return `(nil, nil)` for not-found and an error otherwise; ES returns `(nil, nil)` on no hit.
- `VisionLifecycle` (CodeGraph + Serena references): production implementer `*qdrant.Client` only
  (`var _ VisionLifecycle = (*qdrant.Client)(nil)`, purge.go:38); doubles `fakeVision`, `generationVision`,
  `vgVision` embed or implement it. Reader `engineVision` (purge.go:72-82) resolves the concrete client through
  `VisionStore()`, which both `qdrant.DocEngine` (:1306) and `forkQdrantRouter` (:413) expose, so the mirror is
  reached through the API's router engine (same path as `SetVisionDocAvailability` callers in
  document_dataset_update.go:163, document_parse.go:1187).

## Findings

### F1
- UNIT: C0 (`chunkWriteRefusal`, membership)
- VERDICT: parity gap, not reachable today. Severity Low (Codex: Medium). VERIFIED (code), reach UNREACHED.
- REASON: Go reads only `row["doc_id"]`; prod `_chunk_write_refusal` falls back to `document_id` when `doc_id`
  is absent. A row with `document_id` and no `doc_id` would be refused by Go and accepted by prod.
- EVIDENCE: internal/service/chunk/chunk.go:1330 @3d88a3bb8f; ragflow_p1 api/apps/restful_apis/chunk_api.py:398.
  Reach: `git grep '"document_id"'` over `internal/engine` (non-test) finds no engine that returns that key; the
  only non-test writers (`knowledge_compiler/component.go:318` wiki state values, `chunk.go:1224/:2306` response
  maps) do not store chunk rows. Pins W3a-e use `doc_id` rows only.
- SCOPE: chunk.go `chunkWriteRefusal` (optional one-line fallback) plus one W3 pin. Not ship-blocking.

### F2
- UNIT: C0 (`chunkWriteRefusal`, compile_kwd truthiness) and pin W3c
- VERDICT: parity gap, not reachable today. Severity Low (Codex: Medium). VERIFIED (code), reach UNREACHED.
- REASON: Go refuses any non-nil, non-`""` `compile_kwd`; prod refuses only Python-truthy values, so `false`, `0`,
  `[]` or `{}` would be refused by Go and accepted by prod. W3c pins only the truthy string `"wiki"`.
- EVIDENCE: chunk.go:1333 @3d88a3bb8f; chunk_api.py:400; rc731_xsw_test.go:345-353. Reach: every non-test
  `compile_kwd` writer found (`git grep '"compile_kwd"'`: mindmap, tree, structure, knowledge_compile writer and
  wiki stores) writes a kind string or a non-empty kind list; opengauss defaults the column to `''`, which Go
  accepts. No writer of a falsy non-string value was found.
- SCOPE: chunk.go `chunkWriteRefusal` (empty slice/map treated as absent) plus a W3c cell. Not ship-blocking.

## Verified clean (agent-checked)

- C0: every id is read and checked before `beginChunkSwitchEE`, any `UpdateChunks`, the dirty mark or the mirror
  (chunk.go:1383-1395); refusal text `can't switch <id>: <reason>` with the three design reasons; a `GetChunk`
  error is returned unwrapped and distinct from the `not found` refusal (W3e uses `errors.Is`). Prod parity for a
  missing row (`docStoreConn.get` → None → "not found") holds because the Go engines return `(nil, nil)`.
- C1: value `{available_int, id}` only with a scalar condition id equal to it (`availabilityValue` :667-675);
  list condition + value id, differing id, extra key all refused (S3-S5); empty/whitespace selectors refused (S6);
  scalar id still refused for delete and search (S7); existing bodies unchanged (S8); side shapes S10 accepted.
- C2: per-dataset filter `must [kb_id = datasetID, source_chunk_ids_kwd any ids]`, legacy `must
  [source_chunk_ids_kwd any ids]`, payload `{available_int}`, existence skip, order-preserving dedupe, 0/1 check,
  empty ids no request (vision_lifecycle.go:249-288) — exactly revision 3 and the doc-level twin (:209-240).
  Mirror runs after `markWikiDirty` with all requested ids; error wraps with the design text; no revert
  (chunk.go:1445-1453). forkrun twin gates (fork mode, nil DB, no profile) match `SetVisionDocAvailability`.
- Recorded, not findings (design-sanctioned): prod's legacy write first tries a kb-scoped update and falls back to
  kb-less only when it reports no update, Go goes kb-less directly (design C2 binding; chunk ids are per-document
  hashes, so no cross-dataset reach). On a per-dataset mirror error Go returns before the legacy write, prod
  continues and reports failure; identical to the Go doc-level twin, healed by the retry W4 pins.
- Pins (question 4): W1 kills "mirror only moved ids" and "mirror before mark" mutants (exact event order, ids
  `[c1,c2]` with c2 already 0); W2 pins the prefix, `errors.Is` and no write after the mirror; W3d orders the
  valid id first so a per-write check fails it. No plausible wrong implementation passes beyond F2's falsy shapes.

## Tests touched

docengine_test.go (two side shapes moved to S10), chunk_test.go / chunk_permissions_test.go (switch tests now
given a row of the document), purge_test.go (`fakeVision` gains the method), new rc731_xsw_test.go in four
packages, shared golden `internal/engine/qdrant/testdata/rc731_switch_maps.json`. Gate and mutant results are the
lead's/implementer's; this review did not rerun them.

## Verdict

SHIP. Codex said SHIP WITH FIXES on F1/F2; after reach checks both are unreachable prod-parity gaps (Low), worth an
optional one-line fix each, not blockers.
