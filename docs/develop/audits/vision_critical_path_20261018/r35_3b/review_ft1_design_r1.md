# Review r1: ft1_design.md (F-T-1 status toggle leaves the TOC row alone)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified and extended in-model.
Scope: docs/develop/audits/vision_critical_path_20261018/r35_3b/ft1_design.md at 4ec0a6fbd. Read-only.

## Impact checked

`codegraph callers` (CLI):
- updateDocumentChunkAvailability (wiki_refresh.go:39): BatchUpdateDocumentStatus (document_dataset_update.go:29), revertStatusToggle (:157), updateDocumentStatusOnly (document_parse.go:729), TestUpdateDocumentChunkAvailabilityTogglesFinalProducts (document_test.go:2787).
- loadAvailabilityToggleChunkIDs (:68): only updateDocumentChunkAvailability.
- BatchUpdateDocumentStatus: handler documentServiceIface (handler/document.go:85) <- DocumentHandler.BatchUpdateDocumentStatus (:528) <- route POST /:dataset_id/documents/batch-update-status (router.go:364); handler fake (handler/document_test.go:314).
- revertStatusToggle: BatchUpdateDocumentStatus, updateDocumentStatusOnly; it re-calls updateDocumentChunkAvailability (document_dataset_update.go:183), so the new skip covers the revert too.
- updateDocumentStatusOnly: UpdateDatasetDocument (document_dataset_update.go:199), UpdateForkDocument (fork_document_update.go:75), three tests in document_vision_status_test.go.
- loadSourceChunkIDs: only deleteSourceChunks (wiki_refresh.go:146): a delete, not an availability writer.
Other available_int writers on a document's text rows (UpdateChunks call sites, grep for literals): rename (document_dataset_update.go:869, docnm only), chunk switch/update by explicit chunk id (chunk/chunk.go:1101, :1270, user-named ids, same as fork), chat_session.go:993 by id, datasetnav/knowledge_compile (nav and compile_kwd rows only), vision availability (forkrun/purge.go:165, vision collection, not the text collection). TOC writer admits only toc_kwd == "toc" (string) at available_int 0 (forkindex/toc.go:445-449). None raises the TOC row except the toggle under review.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | ft1_design.md:42-43, :52 (T3); engine: conf/infinity_mapping.json:42, internal/engine/vastbase/schema.go:111 | The rule "present and not nil/[]" (`""` counts as a TOC row) is the fork's Qdrant semantics only; the helper sits in engine-neutral service code, and Infinity/Vastbase store toc_kwd as varchar default `''`, so every row would come back with toc_kwd `""` and be skipped: the toggle silently becomes a no-op there. The fork itself treats `''` as absent on Infinity (fork infinity_conn_base.py `exists(cln)` = column differs from its default, :320-324/:444). Infinity filter-only Search does not split a `""` kwd (infinity/chunk.go:1970-1972) and adds no availability default without a match expr (:1052-1067). | Define a TOC row as a toc_kwd with a non-blank value (non-empty string after TrimSpace, or a list with a non-blank string element), mirroring the existing compile_kwd test at wiki_refresh.go:91. Identical to the fork on every value a writer produces (toc.go:445 admits only "toc"); differs from fork-Qdrant only for a literal `""` nobody writes. Flip T3 to "follows status" and drop the "skip only toc" mutant in favour of "treat \"\" as TOC". | SUSPECTED (Infinity returning `""` for an unset varchar not run; lab doc_engine is qdrant, service_conf.go-lab.yaml.tmpl:6, so the lab is unaffected) |
| 2 | Low | ft1_design.md:49-56 | Shape table has no non-empty list value, so a string-only predicate passes every row; Qdrant Search returns arrays as `[]any` (docengine.go:479-484), and the test fake returns whatever was seeded. | Add T7 `toc_kwd: []any{"toc"}` at 0 → 0 → 0 and a "string-only" mutant; seed lists as `[]any` (Qdrant's type), not `[]string`; the helper handles string, []string and []any (like documentStoreString, wiki_refresh.go:198). | VERIFIED (codex finding, confirmed) |

## Verified clean
- Premise: Qdrant Search has no default availability filter (docengine.go:346-349), so the TOC row at 0 is listed and raised by re-enable; the current pin (document_toc_status_test.go:57, want toc 1 after re-enable) documents exactly that.
- toc_kwd from Qdrant: string "toc" (JSON string kept by normalizeNumbers, docengine.go:460); TOC writer admits only the string (toc.go:445).
- Fork rule: DOCUMENT_TOGGLE_EXCLUDED_FIELDS = ["compile_kwd","toc_kwd"], update `{"doc_id", "must_not": {"exists": [...]}}` (document_api_service.py:240-249 at 9b5b74784); Qdrant must_not exists = IsEmpty per field (qdrant_conn.py:591-592); in-memory matcher `payload.get(f) not in (None, [])` (:520-524). The design's Qdrant reading is accurate.
- Out-of-scope note: accurate. bd58e961d (#19845) replaced the source-only loader with loadAvailabilityToggleChunkIDs (toggles tree/structure/mindmap); fork excludes every compile_kwd row (exclusion introduced by 62f94cd59).
- All three writers reach the change through the single loader; no writer needs a separate edit.

## Tests touched
Design only. Planned: rewrite of document_toc_status_test.go:57. Command forwards correctly through docker/go-lab-test.sh (codex read; not run).

## Verdict
SHIP WITH FIXES (finding 1 decides the predicate; finding 2 completes the shape table).
