# 3b slice F-T-1: the document status toggle leaves the TOC row alone (design, 2026-10-27)

Port list item 8 of `revendor_r34_enumeration.md`; defect `fork_defects_for_production.md:148-164`.

## Hard facts (verified this session)

- Main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1` at `4ec0a6fbd`; fork bytes at `9b5b74784`.
- Fork `api/apps/services/document_api_service.py:237-255`: `DOCUMENT_TOGGLE_EXCLUDED_FIELDS = ["compile_kwd",
  "toc_kwd"]`; `apply_document_availability_to_stores` updates `{"doc_id", "must_not": {"exists": [...]}}`. The
  TOC row is stored at `available_int` 0 and read by `doc_id` + `toc_kwd`. Added by `6f5cfe3c6` (inv-180..183);
  the `compile_kwd` exclusion dates from upstream `62f94cd59` (#16515).
- Fork `exists` on Qdrant is `must_not IsEmpty(key)` (`rag/utils/qdrant_conn.py:591-592`); `IsEmpty` matches a
  missing key, `null` and `[]` alike, so any other value, `""` included, "exists".
- Go `internal/service/document/wiki_refresh.go:68-106` `loadAvailabilityToggleChunkIDs`: projects `id`,
  `compile_kwd`, `type_kwd`; skips navigation rows and wiki/unknown compile variants; includes every other row,
  the TOC row too. Its writer `updateDocumentChunkAvailability` (:39-60) sets `available_int` by id.
- The Qdrant `Search` (`internal/engine/qdrant/docengine.go:349-412`) admits any non-vector projection and has no
  default availability filter, so the TOC row (at 0) is listed and toggled.
- Pin of the lab mirror: `internal/service/document/document_toc_status_test.go:57`
  `TestDocumentStatusToggleLeavesTheTOCRowAvailableAfterDisableAndEnable` (TOC row 0 → 0 → 1).

## Impact checked

`codegraph callers updateDocumentChunkAvailability`: `BatchUpdateDocumentStatus` (`document_dataset_update.go:29`),
`revertStatusToggle` (`document_dataset_update.go:157`), `updateDocumentStatusOnly` (`document_parse.go:729`), and
`TestUpdateDocumentChunkAvailabilityTogglesFinalProducts` (`document_test.go:2787`). All three writers set a
document's status, and none of them may raise the TOC row: the exclusion is right at each. `loadSourceChunkIDs`
(:108-144) is a separate reader (it already skips every `compile_kwd` row); not in this slice.

## Out of scope, recorded

Go toggles a document's final compiled products (tree, structure, mindmap) with its status, by upstream Go
`bd58e961d` (#19845, "hide a disabled document's knowledge-compiled chunks from retrieval"); the fork excludes
every `compile_kwd` row. The lab keeps the upstream Go behaviour (follow upstream). Whether this is a production
defect (a disabled document's compiled rows stay retrievable in the fork) is to be verified before it goes to the
register; not done here.

## Design

- Project `toc_kwd` too; skip a row whose `toc_kwd` is present and neither `nil` nor an empty list (the fork's
  `exists`). One helper `tocRow(row)`, used only by `loadAvailabilityToggleChunkIDs`.
- Rewrite the pin: TOC row stays 0 through disable and re-enable; rename it
  `TestDocumentStatusToggleLeavesTheTOCRowAlone`; doc comment states the fork's rule, not the old defect.

## Shape table

| # | row | toggles 1 → 0 → 1 | expected `available_int` |
|---|---|---|---|
| T1 | source chunk | yes | 1 → 0 → 1 |
| T2 | TOC row `toc_kwd: "toc"` at 0 | yes | 0 → 0 → 0 |
| T3 | row with `toc_kwd: ""` | yes | untouched (fork `exists`) |
| T4 | row with `toc_kwd: []` / `null` | yes | follows status (not "exists") |
| T5 | compiled `tree` | yes | follows status (unchanged upstream rule) |
| T6 | wiki staging | yes | untouched (unchanged) |

Mutants: drop the `toc_kwd` skip (T2 fails); skip on any key presence (T4 fails); skip only `"toc"` (T3 fails).

## Verification

`GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc2 bash docker/go-lab-test.sh -count=1 ./internal/service/document/...`,
the Go all-unit run. Register: none (fork fixed in inv-180..183; lab gap).

## Amendments after review r1 (`review_ft1_design_r1.md`, SHIP WITH FIXES)

1. (F1, accepted) The predicate is engine-neutral: a TOC row is one whose `toc_kwd` has a non-blank value — a
   string non-empty after `TrimSpace`, or a `[]string`/`[]any` with a non-blank string element. Infinity and
   Vastbase store `toc_kwd` as varchar defaulting to `''` (`conf/infinity_mapping.json:42`,
   `internal/engine/vastbase/schema.go:111`), and the fork's Infinity `exists` means "differs from the default", so
   `""` must not count. It differs from the fork's Qdrant `IsEmpty` only on a literal `""`, which no writer
   produces (the TOC writer only accepts `"toc"`, `internal/ingestion/forkindex/toc.go:445-449`).
2. (F2) T3 flips to "follows status"; added T7 `toc_kwd: []any{"toc"}` → 0, 0, 0 (seeded as `[]any`, as Qdrant
   Search returns arrays). Mutants: drop the skip (T2, T7); treat `""` as TOC (T3); string-only (T7).
3. Impact (reviewer's sweep): every other `UpdateChunks` writer of `available_int` writes explicit chunk ids or
   other collections; none raises the TOC row.
