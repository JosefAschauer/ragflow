# RC-731/RC-733 X-SW design review, round 1 (2026-12-14)

Reviewer: codex gpt-6.1-terra, reasoning effort xhigh (the highest level offered; profile: default). Exit 0.
`git status` showed no tracked change. The design was committed by the lead as 67393f783d during the run. Codex used
Serena, so check `.serena/project.yml` (md5) before staging. Raw output:
/tmp/claude-1000/s/368548778405/scratchpad/codex_rc731.out.
F1-F4 come from codex and were re-verified by the in-model verifier against the code, with severities adjusted where
the code did not support them. F1's invariant-228 and compile_kwd parts, and F5-F7, are the verifier's.

Page: docs/develop/audits/rc731_switch_fix_design.md. Tier: regular. UNIT for every finding: X-SW.

## Impact checked

- UpdateChunks: codegraph callers, reconciled with a literal sweep of `.UpdateChunks(` outside engine/ and tests. There
  are 18 non-test sites: chunk.go:1404, :1448, :1702; wiki_refresh.go:61; chat_session.go:1016; datasetnav.go:1019,
  :1464, :1663, :1809, :1962; dataset/update.go:713, :715; datasetartifact/service.go:564, :953; memory.go:1057, :1212;
  document_dataset_update.go:1183; knowledge_compile/writer.go:272, :1460.
  - CodeGraph missed wiki_refresh.go:61 and writer.go:1460; the sweep found them.
  - The lead's "ten sites" undercounts.
  - All 18 were read. Only the switch and its revert send {id: string, doc_id} + {id, available_int}.
  - UpdateChunk sends the same condition, but it refuses fork datasets first (chunk.go:1494) and its value always holds
    content_with_weight (chunk.go:1538-1541).
  - writer.go:1460 sends {id: string} + {source_doc_ids}, a non-availability value that C1 does not touch.
  - None of the 18 has a wider effect under C1.
- parseChunkCondition (codegraph impact): shared by UpdateChunks, DeleteChunks and Search. C1 must leave delete and
  search unchanged (S7).
- SetVisionDocAvailability (codegraph callers): Client vision_lifecycle.go:209; forkrun purge.go:347; status toggle
  document_dataset_update.go:163; tests in qdrant/ and forkrun/.
- VisionLifecycle (codegraph and Serena via codex):
  - *qdrant.Client implements it.
  - fakeVision (purge_test.go:352-364) must gain the method.
  - The ingestion/service tests embed the interface (fork_done_gate_test.go:654, fork_purge_open_test.go:70). They
    compile, but panic if the new method is called.
- Build tag: internal/service/chunk/stub.go is `//go:build !ee`, and there is no *_ee.go in the package. The unit tier
  runs the stub.
- Q2 point model:
  - The payload carries the external chunk id under "id" (GetChunk checks it, docengine.go:586).
  - The point id is StorageID(chunkID) (codex: connector.go:243, :536).
  - scopedFilter adds kb_id and doc_id (storage.go:65-77).
  - Answer: correct.

## Findings

### F1 — BLOCKER — the switch has no per-chunk write check: the vision mirror is not doc-scoped, and C1 newly reaches compiled rows
REASON: Prod refuses the whole request before any write unless every id is a non-compiled chunk of the document
(`_chunk_write_refusal`, chunk_api.py:392-402, applied at :1661-1665). The refusals are "not found", "not a chunk of
this document" and "not a chunk" (compile_kwd). Go's switch reads every chunk (chunk.go:1363-1378) and never checks
doc_id or compile_kwd. The design replaces the check with a doc_id text filter (C1, §4), which leaves two holes:
  (a) C2 sends every requested id to a vision filter without doc_id. A request on doc A that names a chunk of doc B
      gets a no-op text write but flips B's vision regions, with only a write check on A (chunk.go:1343). The kb-less
      legacy filter extends this reach to the tenant's legacy collection.
  (b) Compiled rows that carry a real doc_id pass C1's doc_id filter. Prod's docstring names skills, wiki state and
      page graph. Once C1 lands, a switch can make such a vector-less row available. Today the bounded engine refuses
      it with a 500.
EVIDENCE: design :47-50, :58-59, :65, :108; chunk.go:1343, :1363-1378; ragflow_p1 chunk_api.py:392-402, :1661-1665.
SCOPE: SwitchChunks plus W-pins.
  - Port invariant 228 before the first write, refusing on: missing, foreign doc_id, compile_kwd set.
  - Decide whether a GetChunk error refuses the request (prod treats a missing row as a refusal; today Go logs a
    warning and continues).
  - Pins: mixed valid/foreign, missing, compiled row.
  - §4's "not a defect" note then goes.
VERIFIED.

### F2 — MINOR (codex: MAJOR) — C1 admits shapes beyond the exact switch maps, but none is wider
REASON: As written, C1 also admits {id: [list], doc_id} + {available_int} and {id: "c"} + {available_int}. Each is equal
to or narrower than the already-accepted {id: [..]} + {available_int}, and no caller sends them. The spec leaves them
undefined and unpinned.
EVIDENCE: design :42-48; docengine.go:208-218, :240-242.
SCOPE: Design text, plus one S-cell for each shape (accepted with its filter, or refused).
VERIFIED.

### F3 — MAJOR — no pin proves the retry that the no-revert choice depends on
REASON: Today the loop writes every target whatever `moved` says (chunk.go:1403-1420). There is no equal-state early
return, unlike F-V-2 (document_dataset_update.go:158-162). Nothing pins this, though. A later skip of unmoved ids, or a
mirror restricted to moved ids, would pass W1/W2 and leave a disabled chunk answering through vision.
EVIDENCE: design :68-70, :89-90.
SCOPE: Tests only. Add a stateful W-pin:
  - First call: the per-dataset mirror succeeds and the legacy mirror fails.
  - A same-direction second call repeats the engine write and both mirror requests for every id.
VERIFIED.

### F4 — MINOR (codex: MAJOR) — W2 "version committed" and S2 "revert maps" describe the ee build only
REASON: Under the `!ee` stub, chunkSwitchMoves is always false and beginChunkSwitchEE returns a nil finish (stub.go:17,
:47, :59-63). In the unit tier no switch version exists and revertChunkSwitches never runs, because applied stays empty.
A W2 that asserts a committed version cannot be written. S2 remains a valid engine-shape pin.
EVIDENCE: design :78, :90; stub.go:45-63.
SCOPE: Design text. Restate W2 as: error with the prefix, markWikiDirtyFunc ran, no revert UpdateChunks call. Mark the
version clause ee-only.
VERIFIED.

### F5 — MINOR — the no-revert challenge: the retry works, but nothing prompts it
REASON: The retry mechanics are right (F3), and prod also errors after the text writes without reverting
(chunk_api.py:1666-1679). Healing, though, needs the user to repeat a switch whose text half has landed. The web
mutation does not refetch on a non-zero code (use-chunk-request.ts:334-340), and after a reload the card shows the new
state. Text disabled with regions enabled (the RC-733 symptom) persists until that chunk is switched again.
A revert does not fix this cleanly:
  - Under `!ee` an engine-write failure midway is not reverted either.
  - Moving the mirror before the commit plus a text revert can produce the same divergence on an enable whose mirror
    half-landed.
EVIDENCE: chunk.go:1403-1427; stub.go:47; use-chunk-request.ts:334-340.
SCOPE: Design text. Record the residual divergence as an accepted gap in §4 (prod parity), and make the error message
say that repeating the switch repairs it. markWikiDirty stays where it is.
VERIFIED from code. The UI behaviour on error was read from source, not observed.

### F6 — MINOR — S1/S9 restate SwitchChunks' maps by hand
REASON: engine tests cannot import service/chunk, so S1 and S9 use copies of the maps. If SwitchChunks' maps drift, S1/S9
stay green and the lab gets a 500 again.
EVIDENCE: design :77, :85, :92-93.
SCOPE: Tests only. W1's fake engine records the exact maps and compares them with one shared golden. S1 and S9 load the
same golden.
VERIFIED.

### F7 — MINOR — pin-table gaps for C2's gates and the W harness
REASON: These cells are missing:
  - V3 has no cell for fork mode off or a nil DB, C2's "nil vision or nil DB → nil". The doc twin pins this at
    forkmode_off_test.go:61.
  - W1/W2 need a harness. engineVision requires forkmode.Enabled() and an engine exposing a concrete *qdrant.Client
    (purge.go:66-77). No chunk-package fake has one.
  - With the new method on the interface, the embedded-interface doubles in ingestion/service tests would panic if
    called.
EVIDENCE: design :88-92; purge.go:66-77; document_vision_status_test.go:26-45 (visionStatusEngine, httptest Qdrant,
ForkDatasetProfile row), which carries over to service/chunk.
SCOPE: Tests only. Add the V3 cell, and name the visionStatusEngine pattern for W1/W2.
VERIFIED.

## Verified clean

- Q2 (above).
- Q3 collections:
  - The per-dataset filter (kb_id + source ids) and the kb-less legacy filter match the doc twin
    (vision_lifecycle.go:224-226).
  - Prod tries kb_id first and falls back to kb-less only on a false result (document_service.py:240-251). Once F1 is
    fixed, that difference matters only on a chunk-id collision.
- One GetWithVisionGeneration read matches prod get_vision_generation. Ids are deduplicated in order, and the payload
  is {available_int} only. Prod and the design both pass all requested ids.
- markWikiDirty keeps its place. Ordering is observable through markWikiDirtyFunc (chunk.go:2299-2301).

## Tests touched

None (design review).

## Verdict

DO NOT SHIP as written. F1 must be fixed in the design, and F3 needs its pin. F2 and F4-F7 are design-text and pin-spec
fixes. Round 2 can be a regular-tier, diff-scoped check.
