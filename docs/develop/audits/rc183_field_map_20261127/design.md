# RC-183 design: writer for `parser_config.field_map` in the Go table pipeline (v1, 2026-11-27)

Status: design v1 (Fable, read-only, base `b97c6f682`), pending a sol plan review. Not implemented. Reach in the
deployed lab: none — the lab runs the qdrant engine, whose router refuses text-to-SQL; RC-183's target is upstream
datasets on ES/OpenSearch, Infinity, OceanBase/seekdb, SereneDB and Vastbase.

## Verdict

A `field_map` writer alone must not ship: it would give no text-to-SQL and make things worse.

- No queryable row data exists. The Go table pipeline writes neither `chunk_data` nor typed per-column fields.
  `TableChunker` renders each row to HTML and nils `TableData` (`internal/ingestion/component/chunker/table.go:142-215`).
  The only non-engine reference to `chunk_data` is a reader, `indexdoc/process.go:336`, dead today.
- A bare `field_map` costs model calls: `len(fieldMap) > 0` makes every chat turn spend an LLM SQL generation plus a
  repair before falling through (`chat_pipeline.go:530-545`, `useSQL` at 3529).
- On the qdrant router it becomes a hard refusal: a `field_map` on an upstream-surface dataset refuses the chat
  (`chat_pipeline.go:1489-1499`, `fork_qdrant_router.go:417-431`). Those chats work today.

So RC-183 is three coupled parts: row data write, `field_map` write, reset/preserve, all gated on the engine serving
text-to-SQL for the dataset.

## 1. Impact and enumeration

Readers of `knowledgebase.parser_config.field_map` (Go), `codegraph callers GetFieldMap`:

| Reader | Location | Effect |
|---|---|---|
| `KnowledgebaseDAO.GetFieldMap` | `internal/dao/kb.go:483-500` | Union over the chat's datasets; later dataset wins per key; expects `map[string]interface{}` |
| `AsyncChat` phase 6 | `chat_pipeline.go:530` | `useSQL` → `buildSQLPrompts` (4108-4163), `mapColumnName` (4423), `buildSQLReference` |
| `refuseUnservedFeatures` | `chat_pipeline.go:1494` | Non-empty map + engine refusing `FeatureTextToSQL` → chat refused |
| `DatasetService.GetFieldMap` | `internal/service/dataset/lookup.go:28` | Thin wrapper |

Fork profile config (a different store): `forkRowFlag(rows, configs, "field_map")` at `chat_fork.go:369` →
`RefuseSQLRetrieval`, fed by `route.ParserConfigs` (`forkquery/route/datasets.go:15`) from the fork profile row. A new
write to `knowledgebase.parser_config` cannot flip a fork chat; only an imported production map
(`forkquery/labdata/importer.go`) can. (Row source not traced end to end.)

Sidecar (vendored fork code; `vendor/rag/app/table.py` byte-identical to ragflow_p1): readers
`vendor/rag/utils/table_es_metadata.py:193-201`, `vendor/api/db/services/dialog_service.py:1275-1297`,
`vendor/rag/advanced_rag/agentic_rag.py:276`; writers `vendor/rag/app/table.py:598-603`, `delete_field_map` callers at
`vendor/api/db/services/document_service.py:2062` and `file_service.py:792`. None runs in the lab for a table document:
`canonical_plan.py:388-390` refuses every parser except `naive`/`general`, and the sidecar may not contact SQL
(`CANONICAL.md:51`).

Places a table parse could write it (Go): `TableChunkerComponent.invoke` (`chunker/table.go:78`, has headers/cells, no
kb id, ignores `db`); `PipelineExecutor.processOutput` (`ingestion/task/pipeline_executor.go:300-340`, has `Doc.KbID`, all
chunks and the DB; already calls `AggregateTableDocMetadata` at 327). No Go writer exists today.

Whole-value writers of `knowledgebase.parser_config` that would wipe a root `field_map`: `service/dataset/update.go:346-351`
and `:372` (parser switch; `BuildParserConfig` rebuilds from component schemas only, `pipeline_params.go:336-359`;
`preserveDatasetParserConfigState`, `helpers.go:364`, keeps only `metadata` and `parent_child`); `crud.go:318` (create,
harmless); migrations `dao/migration.go:748`, `parser_config_migration.go:134`, `ingestion_parser_config_migration.go:314`
(effect on an unknown root key not verified).

| Dataset kind | Ingestion | Table doc today | Chat with a `field_map` |
|---|---|---|---|
| Fork profile (qdrant, fork surface) | `forkrun` + sidecar | Refused at admission (`parser:table/...`) | `RefuseSQLRetrieval` (imported maps only) |
| Upstream surface on the qdrant router | Go pipeline, `ingestion_pipeline_table.json` | Row HTML chunks, no map | `text_to_sql` feature refusal |
| Upstream on ES/OpenSearch, Infinity, OceanBase/seekdb, SereneDB, Vastbase | Go pipeline | Row HTML chunks, no map | `useSQL` runs — the RC-183 target |

## 2. The write

Fork reference, `rag/app/table.py:526-660`:
- Type per column (`column_data_type`, 356-440): majority vote over text/int/float/datetime/bool; ties prefer
  text > datetime > float > int > bool. Suffix `text→_tks`, `int→_long`, `float→_flt`, `datetime→_dt`, `bool→_kwd`.
- Key base `xpinyin(get_pinyins(re.sub(r"(/.*|（[^（）]+?）|\([^()]+?\))", "", name), "_")[0]).lower()`; columns `id`,
  `_id`, `index`, `idx` dropped; duplicate names de-duplicated; only role `metadata`/`both` (roles apply only with
  `table_column_mode == "manual"`; default `both`); one KB update per document, merged across sheets.

Shape: a flat object `{key: display}` at the root of `knowledgebase.parser_config`, string → string.

| Engine family | Key (must equal stored key) | Value | Row storage |
|---|---|---|---|
| ES / OpenSearch | `<pinyin_base><suffix>`, e.g. `unit_price_flt` | `str(col).replace("_"," ")` | Top-level chunk fields; text columns also `<base>_raw` |
| Infinity, OceanBase/seekdb, SereneDB | Raw column name verbatim (fork #18287) | same | `chunk_data` JSON keyed by raw name |
| GaussDB (fork only) | `<pinyin_base>` | Raw name | Not in Go |

Upstream's old Python keyed Infinity by pinyin and updated per sheet; follow the fork.

Where:
1. `TableChunker` emits engine-neutral row data for spreadsheet-origin tables (csv, xls, xlsx, tab-separated txt) with
   exactly one header row: `chunk_data` (raw name → typed value) via `ChunkDoc.Extra`, plus a transient
   `_table_columns` `[{name, type}]`. PDF/markdown/HTML tables, the `emitOne` paths and `HeaderRows != 1` emit neither.
2. `processOutput`, next to :327: read and strip `_table_columns`; on ES-family engines move `chunk_data` into typed
   top-level fields; compute the document's map; call new `KnowledgebaseDAO.MergeFieldMap(ctx, db, kbID, add)`.
3. Gate: only when `engine.RefuseDatasetFeature(ctx, eng, FeatureTextToSQL, [kb])` is nil and the engine implements
   `RunSQL` (qdrant returns `unsupported`); otherwise strip both — today's behaviour unchanged.
4. Order: write the map before `InsertChunks` (a map without rows costs one wasted SQL attempt; rows without a map are
   invisible).

Merge: fork deep-merges unlocked (lost updates possible). Go: merge, never overwrite, in its own short transaction:
`SELECT … FOR UPDATE` on the knowledgebase row (bind `"id = ?"`), re-read, `existing ∪ add` (add wins per key), skip the
write when equal (`ForkProfileDAO.UpdateConfig` pattern). Only the kb row lock (consistent with L18; serialises with
`UpdateDataset`'s `lockedKB`). `preserveDatasetParserConfigState` carries `field_map` from `existing`, never from the
client's `incoming`.

Reset/delete: fork drops the map on run when no DONE document remains (`document_service.py:2233-2243`); on delete
(`file_service.py:979-988`) it counts after the removal and decrements again — by reading, one document early (register
candidate). Fork never removes single keys. Go: under the same kb row lock, drop the key when a table document is deleted
(`deleteDocumentFull`, after its rows are gone) or re-parsed (`StartParseDocuments` clear step) and no other DONE document
remains (correct count; stated deviation from the fork). A parser switch away from `table` drops the map.

## 3. Pins (shape × path; one pin per cell, each with a mutant)

| # | Input shape | Path | Expected |
|---|---|---|---|
| 1 | csv, 3 typed columns, ES | chunker + `processOutput` | Keys `<base>_tks/_long/_flt`; chunks carry them plus `_raw`; no `chunk_data` |
| 2 | Same, Infinity/OceanBase | same | Raw-name keys; chunk has `chunk_data` with the same keys |
| 3 | Multi-sheet xlsx, different columns | same | One merged map, one write |
| 4 | Manual roles, one column `indexing` | same | Column absent from map and stored data |
| 5 | `id`/`idx`, duplicate headers, `a/b(x,y)` header | key function | Golden from vendored `table.py` |
| 6 | Han header | key function | Golden pinyin key (D1) |
| 7 | Two docs, disjoint columns, concurrent | `MergeFieldMap` (MySQL IT, pause point) | Both key sets present |
| 8 | Parse concurrent with dataset settings PATCH | `MergeFieldMap` vs `UpdateDataset` | Map and settings both survive |
| 9 | Settings PATCH / parser config rebuild with a map | `preserveDatasetParserConfigState` | Map kept; client `field_map` ignored |
| 10 | Delete one of two DONE table docs | delete | Map kept |
| 11 | Delete the last; re-parse the only one | delete / rerun | Map removed, then rewritten |
| 12 | Upstream dataset on the qdrant router | gate | No map, no `chunk_data`; chat not refused |
| 13 | PDF table, `HeaderRows` 0 or 2, markdown `emitOne` | chunker | No map, chunks unchanged |
| 14 | Unchanged map on re-parse | `MergeFieldMap` | No UPDATE |
| 15 | Stored map → chat | `GetFieldMap` → `buildSQLPrompts` | Prompt lists exactly the stored keys per engine |

## 4. Risks and open decisions

- D1 pinyin: Go has no pinyin library. Python-era datasets carry xpinyin keys; a different Go slug mixes two key
  families after a re-parse. Recommendation: xpinyin parity via a golden generated from the vendored `table.py`
  (`gen_fork_settings_golden.py` pattern) with an embedded Han reading table. ASCII pass-through unverified.
- Type inference parity: Go hands cell strings; native xlsx types read by pandas may infer differently. Golden;
  document deviations.
- Unverified: `Extra` keys through the Tokenizer into `InsertChunks`; each engine's acceptance of new typed fields.
- SereneDB/Vastbase: `buildSQLPrompts` gives both the ES prompt, but `serenedb/schema.go:65` has `chunk_data` and the
  fork treats SereneDB as a `chunk_data` engine. Decide per engine or gate off.
- Behaviour change on SQL engines: every chat over a table dataset spends one SQL-generation call, as the fork does.
- Task ranges: if Go splits a large sheet into row-range tasks, per-range type inference can give a column two
  suffixes. Not checked.
- Adjacent gap, out of scope: nothing in Go writes `table_column_names`.
- Stale keys remain until the map is dropped, as in the fork.
