# RC-183 design review (sol) — in progress
Codex gpt-6.2-sol launched; local verification running in parallel.

## Local verification (main agent of reviewer), pre-codex
- Q4 off-by-one CONFIRMED at current fork lines file_service.py:1150-1157 (design cites stale 979-988): remove_document -> delete_document_and_update_kb_counts (document_service.py:809) removes the row, count_by_kb_id then excludes it, then -=1. Also counts DONE docs of ANY parser, not table docs.
- Fork run() reset now at document_service.py:2245-2251 (design cites 2233-2243).
- Migrations: all three preserve root field_map (migration.go:688 removes only raptor/graphrag; parser_config_migration only general/naive rows' legacy chunker key; ingestion migration deletes only ingestionOwnedFlatKeys, field_map not listed).
- MISSED writer: update.go:425-438 pipeline/version switch sets updates["parser_config"]=cpDefaults without preserveDatasetParserConfigState -> wipes field_map.
- MISSED writer: dataset/metadata.go:112-175 UpdateMetadataConfig unlocked read-modify-write of whole parser_config -> lost update vs MergeFieldMap.
- MISSED delete path: dao/connector.go:295 RebuildConnector deletes document rows directly (fork rebuild goes through delete_docs -> resets map).
- Gate: every DocEngine implements RunSQL (engine.go:80); "implements RunSQL" is not a capability test. Router RefuseDatasetFeature returns nil for fork-surface datasets.
- Race: map written before InsertChunks, doc DONE later; concurrent delete/reparse counting DONE docs drops map of an in-flight parse.

## Codex sol done (exit 0, REVISE). Merged + verified findings
F1 High writers missed: update.go:425-438 cpDefaults; metadata.go:112/175 unlocked RMW. VERIFIED
F2 High reset entry points missed: RemoveDocumentKeepFile (file_delete.go:181 -> document_crud.go:342/380), delete-only ingest document_ingest.go:218, RebuildConnector dao/connector.go:295 (route POST /:connector_id/rebuild), admin user delete user_delete.go:1160-1170 (surviving dataset). Hook belongs in deleteDocRecordWithCounters + clearDocumentParseResults + the two bulk paths. VERIFIED
F3 High gate: RunSQL on interface (engine.go:80); qdrant stub docengine.go:97; strip must precede AggregateTableDocMetadata (process.go:336 is live, called at pipeline_executor.go:327); debug path collectDebugOutput (pipeline_executor.go:255) bypasses processOutput. VERIFIED
F4 High publish race: map before InsertChunks, DONE later; concurrent delete of last DONE drops in-flight map; index failure leaves map. VERIFIED (by reading design + code order)
F5 High txt tab-separated routes via text&code (template json:72-77), never a table; metadata-only roles excluded from text in fork (table.py:625-628) but Go row HTML keeps all cells. VERIFIED
F6 Medium parser-switch reset criterion (dataset switch drops map while table rows survive; doc parser change hides table output). VERIFIED
F7 Medium SereneDB/Vastbase admitted by gate with no storage contract (chat_pipeline.go:4148 default ES prompt; vastbase schema.go:300 text columns). VERIFIED
F8 Medium lock order: non-fork applyDatasetParserConfig kb->documents (document_apply_parser_config.go:51,97); reset DONE count must be a plain read under kb lock, or taken before kb lock. VERIFIED
F9 Low reader inventory: API list/detail serialize parser_config; sidecar get_field_map omitted. VERIFIED(codex), not independently re-read
F10 Low fork citations stale: now file_service.py:1144-1157, document_service.py:2245-2251. VERIFIED
Q4 off-by-one CONFIRMED. Migrations all preserve field_map (VERIFIED incl. extractorFlatKeys at ingestion_parser_config_migration.go:1130).
