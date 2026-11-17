# Unit 7 enumeration review r1

Reviewer: FALLBACK, in-model review (Claude). The Codex gpt-6.1-sol run exited 0 but reviewed the wrong document
(the unit 4 enumeration at 5ce3b607b), so its output was discarded. Scope: `enumeration.md` at 3b6e1954c, read
against HEAD eaa1268ea (docs-only commits since 3b6e1954c). Nothing was built or run.

## Impact checked

- `ForkSettingsMode` (both implementations): grep over non-test Go for the call sites, and for `GetType() == "qdrant"`
  as a literal. CodeGraph was not re-run: this is a doc review, and the enumeration's own CodeGraph table was
  spot-checked instead. Readers found: handler `dataset.go:254` (create), `:501` (update), `:1040` (CheckEmbedding);
  `document.go:1144` (upload name), `:1705` (PATCH); `crud.go:64` (create refusal), `:869` (list fork keys);
  `fork_models.go:22`; `document_dataset_update.go:600` (validateDocumentName). Engine literal also at
  `document_dataset_update.go:895` (checkRename) and `admin/user_delete.go:378, 609`.
- `forkProfileOf` → `runForkDocument` (`ingestion_service.go:1290-1293`): checked, dispatch is per dataset.
- Qdrant `DocEngine.CreateChunkStore/InsertChunks` (`qdrant/docengine.go:82-87`): checked, both `unsupported`.
- Serena was not run (the web `onOk` callbacks are not changed by a doc).

## Findings

### 1. The engine-dispatch list in section 0 is incomplete
- UNIT: section 0 items 1-4, D3, Q4.
- VERDICT: fix (Medium, VERIFIED).
- REASON: three more engine-keyed branches that a profile-less dataset on Qdrant would reach are not listed:
  `CheckEmbedding` takes the fork route for every dataset; `validateDocumentName` (document rename through the upstream
  update path) applies the fork byte rule; `checkRename` treats every Qdrant document as fork-indexed. `ListDatasets`
  (`crud.go:869`) is already per dataset (it reads profiles for the listed ids) and is benign, but should be named as
  checked. Section 1 lists `CheckEmbedding` but section 0, D3 and Q4 drop it.
- EVIDENCE: `internal/handler/dataset.go:1040`; `internal/service/document/document_dataset_update.go:600, 895`;
  `internal/service/dataset/crud.go:869`.
- SCOPE: add these to section 0, D3 and Q4's per-dataset dispatch list; Q4 should say "every `ForkSettingsMode`
  reader", with the list.

### 2. Main claim confirmed
- UNIT: section 0, items 1-5. VERDICT: correct (VERIFIED). Create, update, upload-name and PATCH dispatch by engine at the
  cited lines; `crud.go:64-68` refuses with the cited message; ingestion dispatches by profile; Qdrant rejects
  `CreateChunkStore`/`InsertChunks`. SCOPE: none.

### 3. Defects D1-D8
- UNIT: section 8. VERDICT: attributions correct where checked (VERIFIED for D1, D2, D3, D5, D6). D5: the upstream
  `useUpdateKnowledge` body uses `name` without destructuring it (`db1cd5929` lines 373-385), so it resolves to the
  global; `additionalFields` spread after overrides it when present. D6: `"create_dataset"` in `UpdateDataset` at
  both HEAD `dataset.go:472` and `db1cd5929:dataset.go:440`. D4, D7 and D8 were not re-traced (SUSPECTED as written,
  and the document already marks them that way). SCOPE: none.

### 4. Design questions: one missing
- UNIT: section 9. VERDICT: add (Low, SUSPECTED).
- REASON: Q1 covers indexing and retrieval for one dataset, but not a chat or search that selects a fork dataset and an
  upstream dataset together. Once both kinds exist on one engine, the retrieval seam has to decide whether mixed
  selections are allowed and which path answers them. Q5 (sequence after the fork predicate) is right: Q4 changes the
  predicate's premise, so the predicate design amendment must come first.
- EVIDENCE: section 9 Q1/Q4/Q5; the fork-predicate design premise quoted in section 0 item 6.
- SCOPE: add a Q9 for mixed-kind selection; no other change.

### 5. Wire suite
- UNIT: section 6. VERDICT: correct (VERIFIED). Both Jest files exist
  (`web/src/pages/datasets/__tests__/dataset-creating-dialog.test.tsx`,
  `web/src/pages/dataset/setting/fork-profile/__tests__/save-body.test.tsx`); `web/package.json` test script is as
  quoted; `fork_routes_integration_test.go` carries `//go:build integration`; the goldens are referenced by
  `fork_settings_golden_test.go` and the integration test. The Go commands follow AGENTS.md. The gap noted (no
  upstream goldens) is real. SCOPE: none.

## Verdict

ACCEPT WITH FIXES: fold in finding 1 (complete the engine-dispatch list) and finding 4 (Q9).
