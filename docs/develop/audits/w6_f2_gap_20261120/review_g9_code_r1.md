Reviewer: codex gpt-6.2-sol (profile: default)
(Codex raw output: g9_codex_r1.out beside this file, exit 0; every finding re-checked in-model.)

## Impact checked
- HasActiveIngestionTasks: codegraph callers -> iface handler/document.go:89, one caller ListDocuments :656; service test. Calls CountActiveByDatasetID then CountActiveEnrichmentByDatasetID (document_active.go:15-24). Only wire reader: web use-document-request.ts:230.
- CountActiveEnrichmentByDatasetID: callers HasActiveIngestionTasks :20, DAO test.
- projectForkDocumentList: one caller ListDocuments :730.
- mapDocumentListItem: ListDocuments :727, mcp_retrieval.go:153 (fixed field copy, no stamp), tests.
- DocumentListItem.ArtifactEnrichmentVersion: filled by dao ListByKBIDWithOptions `document.*` (dao/document.go:227); service passes items through (document_list.go:184-200); json:"-".
- EnrichmentTaskType alias: readers enrichment.go:158/253/255/321/339/610, enrichment_hold.go:131/163, purge.go:159, enrichment_migration.go:32, fork_visual_graph.go:199. Same untyped string const value -> no behaviour change.
- ArtifactGroupingMark: ParsingStatusCell sole host, rendered by use-dataset-table-columns.tsx:251; TooltipProvider at app.tsx:97-106.
- Serena: used by Codex (field refs); in-model pass used codegraph CLI + reads.

## Findings
F1 Low (Codex said Medium; downgraded) ordering window for off-page ingestion start.
F2 Low (informational) extra COUNTs on error paths.
F3 Low pin gap: cell test lacks null/"" cells (design P12 lists them at cell level).
F4 Low comment placement locale-keys.test.ts:82.
