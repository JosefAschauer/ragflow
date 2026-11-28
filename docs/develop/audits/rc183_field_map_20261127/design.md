# RC-183 design v2: writer for `parser_config.field_map` in the Go table pipeline (2026-11-28)

Status: design v2 (Fable, read-only; code read at lab `bb2d5cfbf`, fork RC-280 read at ragflow_p1 `291da421b`,
`document_service.py:1252-1291`). Supersedes v1 (`b601c3785`, sol plan review REVISE F1-F10, record
`review_rc183_sol.md` in the 2026-11-27 lab session scratchpad; its findings are restated per decision below). Not
implemented. Reach in the deployed lab: none (the lab runs the qdrant engine, which refuses text-to-SQL); target =
upstream datasets on Elasticsearch, Infinity, OceanBase/seekdb.

## Verdict

A `field_map` writer alone must not ship:
- The Go table pipeline stores no queryable row data: `TableChunker` renders rows to HTML and nils `TableData`
  (`chunker/table.go:142-215`); nothing produces `chunk_data` or typed column fields.
- A bare map costs one SQL-generation model call plus a repair per chat turn (`chat_pipeline.go:530-545`).
- On the qdrant router a map on an upstream-surface dataset turns a working chat into a refusal
  (`chat_pipeline.go:1489-1499`, `fork_qdrant_router.go:417-431`).

RC-183 is four coupled parts: row data, map merge, preserve, reset; all behind an explicit text-to-SQL capability.

## 1. Impact and enumeration

Readers of `knowledgebase.parser_config.field_map`:

| Reader | Location | Effect |
|---|---|---|
| `KnowledgebaseDAO.GetFieldMap` | `dao/kb.go:483-500` | Union over the chat's datasets; expects `map[string]interface{}` |
| `AsyncChat` phase 6 | `chat_pipeline.go:530` | `useSQL` → `buildSQLPrompts` (4108-4163), `mapColumnName` (4423) |
| `refuseUnservedFeatures` | `chat_pipeline.go:1494` | Non-empty map + refused `FeatureTextToSQL` → chat refused |
| `DatasetService.GetFieldMap` | `service/dataset/lookup.go:28` | Wrapper |
| Dataset list/detail API (F9) | serialises `parser_config` whole (`service/dataset/utils.go:83,123`) | Map client-visible, as in Python |

Other stores and the sidecar (F9): `forkRowFlag(..., "field_map")` (`chat_fork.go:369`) reads the fork profile's config
(`forkquery/route/datasets.go:15`), not `knowledgebase.parser_config`; the new write cannot flip a fork chat. Vendored
readers: `KnowledgebaseService.get_field_map` (`vendor/api/db/services/knowledgebase_service.py:420`, called from
`dialog_service.py:1275`), `agentic_rag.py:276`, `table_es_metadata.py:193-201`. Vendored writers (`table.py:598-603`,
`delete_field_map` callers) do not run in the lab for a table document (`canonical_plan.py:388-390`).

Whole-value writers of `knowledgebase.parser_config` (F1):

| Writer | Location | Keeps a root `field_map` today |
|---|---|---|
| Settings PATCH | `dataset/update.go:346-351` | No (`BuildParserConfig` + `preserveDatasetParserConfigState`) |
| Parser switch | `update.go:367-372` | No |
| Pipeline/version switch | `update.go:432-444` (`cpDefaults`, no preserve) | No |
| `UpdateMetadataConfig` | `dataset/metadata.go:112-175` | Yes, but unlocked RMW of the whole column |
| Create | `dataset/crud.go:318` | n/a |
| Three migrations | `dao/migration.go:748`, `parser_config_migration.go:134`, `ingestion_parser_config_migration.go:314` | Yes (per the review) |

Removers of a document's output (F2):

| Path | Location |
|---|---|
| Single delete, keep-file delete, sync delete | `deleteDocRecordWithCounters` (`document_crud.go:544`; callers 321, 380, 580, `sync_document.go:198`) |
| Re-parse, delete-only ingest | `clearParseResults` (`document_parse.go:497`; delete-only caller `document_ingest.go:226`) |
| Connector rebuild (bulk) | `ConnectorDAO.RebuildConnector` (`dao/connector.go:295`) |
| Admin user delete, surviving dataset (bulk) | `admin/user_delete.go:1150-1172` |

| Dataset kind | Ingestion | Table doc today | Chat with a map |
|---|---|---|---|
| Fork profile (qdrant, fork surface) | `forkrun` + sidecar | Refused at admission | `RefuseSQLRetrieval` |
| Upstream surface on the qdrant router | Go pipeline | Row HTML chunks | Feature refusal |
| Upstream on Elasticsearch, Infinity, OceanBase/seekdb | Go pipeline | Row HTML chunks | `useSQL` — target |
| Upstream on SereneDB, Vastbase | Go pipeline | Row HTML chunks | gated off in v2 (F7) |

## 2. Decisions per finding

- **F1 writers.** One carry step in `UpdateDataset` at the choke point (`update.go:449-466`, before
  `tx.Model(...).Updates(updates)`): if `updates["parser_config"]` is set, copy `field_map` from
  `lockedKB.ParserConfig`. Covers 351, 372, 444. Never from the request (`BuildParserConfig` drops unknown root keys,
  `pipeline_params.go:336-359`). `UpdateMetadataConfig` becomes a locked RMW (`SELECT … FOR UPDATE` on the kb row,
  re-read under the lock); it reaches one writer (`metadata.go:175`) and can wait, never refuse.
- **F2 reset hooks.** One helper `DropFieldMapWithoutHolder(tx, kbID, excludeDocIDs)`, called from
  `deleteDocRecordWithCounters` (in its transaction, after the counter update locked the kb row);
  `clearDocumentAndKBCountersForRerun` (`document_parse.go:467`, excluding the cleared document); `RebuildConnector`
  and the admin user delete as a separate short transaction after their commit (their transactions read before the
  lock; the fork does the same, `document_service.py:1287-1291`, `user_account_service.py:290`).
- **F3 capability, strip, preview.** New `engine.ServesTextToSQL(ctx, eng, kbID) bool`: false for the qdrant router on
  every surface; false when `RefuseDatasetFeature(FeatureTextToSQL)` refuses or errors (logged, never fails the run);
  otherwise true only for `GetType()` ∈ {`elasticsearch`, `infinity`, `oceanbase`, `seekdb`}. One shared step
  `indexdoc.FinalizeTableRows(chunks, capable, engineType, roles)` runs in `processOutput` before
  `AggregateTableDocMetadata` (:327) and in `collectDebugOutput` (:286): always strips `_table_columns`; not capable →
  strips `chunk_data` too (stored chunks, document metadata and preview unchanged); capable → preview equals what would
  be stored, no DB write. On capable engines `AggregateTableDocMetadata` gets input for the first time (reads
  `chunk_data` before the ES conversion, strings only, `process.go:345`): fork parity in intent; pinned.
- **F4 publish/reset race.** Merge after `indexWriter.Write` succeeds (`pipeline_executor.go:352`); an index failure
  writes no map. Reset predicate aligned with fork RC-280 (`document_service.py:1259-1282`): drop only when no holder
  remains; holder = a document of the dataset with `parser_id = table` and run state DONE or RUNNING, other than the
  excluded ids. A RUNNING document that later fails keeps the map until the next reset event (accepted
  over-retention). To verify in implementation: Go's run state is continuous from merge to DONE; the Go names of
  DONE/RUNNING; the fork's reusable-task holder rule at run reset (`document_service.py:2290-2295`) — port it or always
  exclude the document.
- **F5 input scope and roles.** Scope: csv, xls, xlsx with exactly one header row. Tab-separated `.txt` routes
  through `text&code` into `emitOne` (template suffixes) and yields no rows: separate parity gap, recorded, not fixed.
  Roles from `resolveTableColumnConfig(Doc.ParserConfig)` (`process.go:370`), honoured only in `manual` mode
  (`table.py:528-531`); `metadata`/`both` stored and mapped. Indexed text unchanged (Go row HTML keeps every cell, the
  fork leaves `metadata`-only columns out, `table.py:625-628`): named deviation, pinned, separate entry.
- **F6 reset follows output removal.** A dataset parser switch never drops the map; it goes when the last holder's
  output is removed. Residual as in the fork: a document whose `parser_id` changed away from `table` without a
  re-parse stops counting as a holder while its rows survive (Go's document parser change not checked).
- **F7 per engine.**

  | Engine | Decision | Key | Row storage |
  |---|---|---|---|
  | Elasticsearch | On | `<pinyin_base><suffix>` | Typed top-level fields + `<base>_raw` for text |
  | Infinity | On | Raw column name | `chunk_data` JSON (`infinity/chunk.go:308-330`) |
  | OceanBase / seekdb | On | Raw column name | `chunk_data` JSON (`oceanbase/schema.go:91`) |
  | SereneDB | Off | — | has `chunk_data` (`serenedb/schema.go:65`) but gets the ES prompt (`chat_pipeline.go:4148`) |
  | Vastbase | Off | — | dynamic fields are text columns (`vastbase/schema.go:300-306`) |
  | qdrant router | Off | — | text-to-SQL refused |

- **F8 lock order.** The holder count is a plain read after the kb row lock, no document lock: fits document → kb
  (`deleteDocRecordWithCounters`) and kb → documents (`applyDatasetParserConfig`, `document_apply_parser_config.go:51-97`,
  L18's recorded exception). In `deleteDocRecordWithCounters` and the clear transaction it must be the transaction's
  first plain read; the bulk paths use their own transaction for this reason. `MergeFieldMap` takes only the kb row
  lock.
- **F9** folded into section 1. **F10** fork citations: map write `rag/app/table.py:598-603`; delete-path reset
  `document_service.py:1252-1255`; predicate `:1259-1282`; run reset `:2284-2295`; account cleanup
  `api/db/joint_services/user_account_service.py:290`. The old off-by-one (`file_service.py`) is RC-280, fixed in the
  fork `fc9848db9`.

## 3. The write

Shape: flat string→string `{key: display}` at the root of `knowledgebase.parser_config`; display
`str(col).replace("_"," ")`; suffixes `text→_tks`, `int→_long`, `float→_flt`, `datetime→_dt`, `bool→_kwd`; key base =
xpinyin of the header with `/…` and parenthesised parts removed, lowercased (`table.py:546`); `id`, `_id`, `index`,
`idx` dropped; duplicates de-duplicated. ES: `{"field_map":{"name_tks":"name","unit_price_flt":"unit price"}}`;
Infinity/OceanBase: `{"field_map":{"name":"name","unit_price":"unit price"}}`.

Flow: (1) `TableChunker` emits, for in-scope tables, `chunk_data` (raw name → typed value) and transient
`_table_columns` (`[{name,type}]`) via `ChunkDoc.Extra`; (2) `FinalizeTableRows` filters by role, strips/converts per
engine, returns the document's map; (3) after the index write, `KnowledgebaseDAO.MergeFieldMap(ctx, db, kbID, add)` in
its own short transaction: `SELECT … FOR UPDATE` on the kb row (bound `"id = ?"`), `existing ∪ add` (add wins per
key), no UPDATE when unchanged. Keys only accumulate until the map is dropped, as in the fork (which merges unlocked).

## 4. Pins (shape × path; one pin per cell, each with a mutant)

| # | Input shape | Path | Expected |
|---|---|---|---|
| 1 | csv, 3 typed columns, ES | chunker + finalize | Typed keys in map and chunks, `_raw` for text, no `chunk_data` |
| 2 | Same, Infinity/OceanBase | same | Raw-name keys; `chunk_data` with the same keys |
| 3 | Multi-sheet xlsx, different columns | same | One merged map, one write |
| 4 | Manual mode, one column `indexing` | finalize | Absent from map and stored data |
| 5 | Auto mode with stale roles | finalize | Roles ignored |
| 6 | Manual mode, one column `metadata` | chunker text | Stored and mapped; still in indexed text (named deviation) |
| 7 | `id`/`idx`, duplicate headers, `a/b(x,y)` | key function | Golden from vendored `table.py` |
| 8 | Han header | key function | Golden pinyin key (D1) |
| 9 | Two docs, disjoint columns, concurrent | `MergeFieldMap` (MySQL IT, pause point) | Both key sets |
| 10 | Merge vs settings PATCH | merge vs `UpdateDataset` | Both survive |
| 11 | Merge vs `UpdateMetadataConfig` | merge vs locked RMW | Both survive |
| 12 | Settings PATCH with client `field_map` | carry | Stored map kept, client value ignored |
| 13 | Dataset parser switch | `update.go:372` | Map kept |
| 14 | Pipeline/version switch | `update.go:444` | Map kept |
| 15 | Index write fails | `processOutput` | No map written |
| 16 | Delete one of two DONE table docs | `deleteDocRecordWithCounters` | Kept |
| 17 | Delete the last holder | same | Dropped |
| 18 | Delete the last DONE while another RUNNING has merged | same (pause point) | Kept; RUNNING doc ends DONE with its keys |
| 19 | Two concurrent deletes of the last two holders | same | Second drops |
| 20 | Remaining DONE docs all non-table | predicate | Dropped |
| 21 | Re-parse the only holder | clear, then merge | Dropped, then rewritten |
| 22 | Delete-only ingest of the only holder | `document_ingest.go:226` | Dropped |
| 23 | Keep-file delete; sync delete | `document_crud.go:380`, `sync_document.go:198` | Predicate applied |
| 24 | Connector rebuild removes the holders | `RebuildConnector` + post-commit drop | Dropped |
| 25 | Admin user delete, surviving dataset loses holders | `user_delete.go` + post-commit drop | Dropped |
| 26 | qdrant router, upstream surface | capability | No map, no `chunk_data`; chat not refused |
| 27 | SereneDB, Vastbase | capability | No map, no `chunk_data` |
| 28 | `RefuseDatasetFeature` errors | capability | Not capable, run succeeds |
| 29 | Not capable | finalize before aggregate | Document metadata unchanged |
| 30 | Capable | aggregate | Table metadata from `chunk_data` |
| 31 | Debug run | `collectDebugOutput` | No `_table_columns`; stored row shape; no DB write |
| 32 | Tab `.txt`; PDF table; `HeaderRows` 0 or 2; markdown | chunker | No map; chunks unchanged |
| 33 | Unchanged map on re-parse | `MergeFieldMap` | No UPDATE |
| 34 | Stored map → chat | `GetFieldMap` → `buildSQLPrompts` | Prompt lists exactly the stored keys per engine |

## 5. Risks and open decisions

- D1 pinyin: no Go pinyin library; xpinyin parity via a golden from the vendored `table.py` with an embedded Han
  reading table; ASCII pass-through unverified.
- Type inference parity (Go cell strings vs pandas native types): golden, documented deviations.
- Unverified: `Extra` keys through the Tokenizer into the index writer; ES dynamic mapping for new typed fields.
- Row-range tasks: per-range inference could give one column two suffixes; not checked.
- Run-state continuity and the fork's reusable-task holder rule (F4) to check in implementation.
- Cost: on capable engines every chat over a table dataset spends one SQL-generation call, as in the fork.
- Out of scope, separate entries: `.txt` table input; `metadata`-only columns in indexed text; no Go writer of
  `table_column_names`; SereneDB/Vastbase text-to-SQL contract.
