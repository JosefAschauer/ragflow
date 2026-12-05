# P-RC267 Go enumeration r1: sol review findings

Reviewer: codex gpt-6.2-sol (profile: default)

Codex app binary 0.174.0, read-only sandbox, exit 0, tree left unchanged.
The reviewer agent re-opened the cited lines of every finding. It found F6 itself, along with parts of F1 (a, b), F4 (status toggles, legacy points, lock key) and F9 (the plan-row adapter). Items marked SUSPECTED rest on Codex's reading alone.
Target: `ENUMERATION.md` at `32eb918b8` (lab code `377b42f6f`, prod `55f918263`). Raw Codex output:
`/tmp/claude-1000/s/706803645260/scratchpad/codex_prc267_r1.out` (scratch, not durable).

Shape: ID | SEVERITY | UNIT | VERDICT | REASON | EVIDENCE | SCOPE (document fix only). Every finding is VERIFIED except the items marked SUSPECTED.

## Findings

### F1. High. §3 "Consequence" and mode table: index also fails after R2, and enrich and answer each miss a generation input
- VERDICT: incomplete. The sentence is scoped to dataset-generation reads, which index does not make, but read with the index row it implies that index keeps working. The doc calls it "a fact, not a choice".
- REASON:
  - (a) Index: the index row omits that a missing stamp raises. Prod `task_vision_generation` raises on a task dict without an int stamp ("never read as 0"), and the index writers call it unconditionally. Go `forkTask` sends no `vision_generation`, so after R2 the first vision create or insert raises.
  - (b) Enrich reads two values: the task stamp (`task_vision_generation`) and the dataset's current generation (`get_vision_generation`) for the strict re-check before group writes and GC. The row lists only the dataset read.
  - (c) Answer: `annotate_group_displays` reads `kb.vision_generation` through `KnowledgebaseService.get_by_ids`, which answer mode serves from the request-backed `KbRow`. `KbRow` denies any field outside `KB_FIELDS`, so "a real column" does not answer this read. Answer needs a frame field as well. This read refuses; it is not swallowed: `SideEffectDenied` derives from `BaseException`, so the `except Exception` around it (prod `search.py:1312-1320`) does not catch it. `MaskedColumn` and the peewee `deny` raise the same class.
  - (d) SUSPECTED (Codex only, paths not opened): not every path of every mode fails. Text-only retrieval, the probe's pure operations (`canonical_probe.py:4-14`) and enrich dry-run may bypass these reads.
- EVIDENCE: prod `rag/utils/vision_rag.py:150-157`; prod `rag/svr/task_executor.py:1702,1798,1828,1838,3528`; lab `internal/ingestion/forkrun/runner.go:1098-1106` (no `vision_generation` key); prod `rag/svr/task_executor_refactor/artifact_enrichment.py:1550,1778`; prod `task_handler.py:766-771`; prod `rag/nlp/search.py:1313-1316`; lab `vision_sidecar/canonical_query.py:439-449` (`KbRow.__getattr__` raises `SideEffectDenied("kb_field")`); lab `canonical_answer.py:342` (`install_kb_adapters`), `:427-435`; `vision_sidecar/canonical.py:43` (`class SideEffectDenied(BaseException)`), `:52-53` (`deny`); `canonical_answer.py:117-128`.
- SCOPE: §3 Consequence sentence; index, enrich and answer rows; §10 slot item.

### F2. High. §§2-3: the Go delegation is a second carrier for query and answer, and the document does not list it
- VERDICT: missing boundary slot.
- REASON: the query registry builds the gateway allowlist from the delegation's `Datasets` (gen-0 per-dataset name). Query/probe (`route.go`) and chat (`chat_fork.go`) build the delegation separately from `FrameKB`. If a generation goes only into `FrameKB`, the gateway still admits only gen 0 and refuses the gN name.
- EVIDENCE: `internal/forkquery/route/datasets.go:39-48` (`FrameKBs` returns both `[]FrameKB` and `[]forkquery.Dataset{ID, TenantID}`); `internal/forkquery/route/route.go:690-728`; `internal/service/chat_fork.go:166-186` (`Delegations.Register(forkquery.Delegation{... Datasets: datasets ...})`); `internal/forkquery/registry.go:243-247`.
- SCOPE: §3 query and answer rows (add the delegation builders). §10: one source for the generation in both carriers, and what happens when the generation changes between delegation registration and the worker read.

### F3. High. §4 task-row creators G1-G6: incomplete
- VERDICT: missing writer, and some mode reach is wrong.
- REASON:
  - `MarkEnrichmentDue` inserts `entity.Task` rows by whole-struct upsert (`OnConflict DoUpdates`). Dataset and document settings saves call it.
  - G2's `rearmRow` requeues an existing row, so it needs the same stamp policy as the insert.
  - G3 and G4 reach more modes than the table lists. Admin user delete reaches G4 through `Guard.Purge`. The ingestor reaches G3 through `BumpPurgeToken`.
- EVIDENCE: `internal/ingestion/forkrun/enrichment_marker.go:50-71` (`rows = append(rows, entity.Task{...})` ... `.Create(&rows)`); `fork_vision_settings.go:534,553`; `fork_document_update.go:524-533`; `enrichment.go:239-254,296-323` (`rearmRow` `Updates` at about `:323`); `visual_graph_ledger.go:179-194`; `user_delete.go:347-349`; `purge.go:115,490-496`.
- SCOPE: §4 G-table (add a G7 marker row and the re-arm row, correct the mode columns); mark which rows are generation-stamped work and which are bookkeeping markers.

### F4. High. §2 bullet and §9: "every other writer of that collection holds the tenant lock" is false
- VERDICT: wrong claim. The dataset/user-delete candidate itself stands.
- REASON:
  - These writers run outside the tenant index lock:
    - document purge deletes vision points under a run lease only;
    - status toggles and their rollback write vision payloads with no lock;
    - the lab-data importer creates collections and payload indexes, upserts points, and drops collections on rollback.
  - 12-01 §2b, which the doc cites for the claim, does not say these writers hold the lock.
  - `DropDatasetVision` also deletes the dataset's points from the legacy tenant collection.
  - The VG scenario in §9 needs qualifying. The dataset delete bumps the VG purge token under the fence before the drop, so the next fenced mutation of an in-flight build is refused. The settings-save race still stands.
  - Minor: the lock key is `forkindex_` + the text name, not `ragflow_{t}`.
- EVIDENCE: `purge.go:129` (in `PurgeDocument`) via `ingestion/service/fork_document.go:434,450` (`HoldRunLease`); `purge.go:278-286` from `service/document/document_dataset_update.go:146,217` and `document_parse.go:1019`; `vision_lifecycle.go:195-200`; `labdata/importer.go:1089` (CreateCollection), `:1102` (CreateIndex), `:1140` (Upsert), `:1339` (DeleteCollection); `crud.go:547-561` (bump before `:602`); `forkrun/visualgraph.go:488-505` (the fence re-reads the token and refuses with `ErrVisualGraphSuperseded` when it has moved); `forkrun/sidecar.go:117` (`"forkindex_" + collection`). The only places that take the tenant lock are `sidecar.go:390`, `enrich.go:322`, `visualgraph.go:189` and `fork_vision_settings.go:77,268`.
- SCOPE: §2 dataset-delete bullet, §9 candidate text (list the point-level and operator writers; qualify the VG reach).

### F5. High. §7 maps `owns` to the wrong operation, and the plan is missing two lifecycle gates
- VERDICT: wrong mapping, presented as fact.
- REASON:
  - The golden says `owns` means "the whole collection belongs to that dataset and may be dropped whole". Prod uses it only for the delete-time drop: after the row delete, it lists the collections and drops every owned generation.
  - The Go exact-match gates and the query scope are admission checks, not ownership. Go's delete drops only gen 0, before the row transaction. So `owns` binds the Go delete path (a list-and-drop of all generations), and the document does not name that site.
  - Prod also has a DONE gate: document settlement compares each ingestion task's stamp with the dataset generation and returns "stale" on a mismatch. §4 stops at task creation; the Go terminal completion has no listed counterpart.
- EVIDENCE: prod golden `rc267_vision_collection_name_golden.json:19` ("ownership"); prod `dataset_api_service.py:577-606` (`owned_by` at `:593`, only non-script caller); prod `document_service.py:2000-2033` (`_settle_done_gate`, `:2028-2031`); lab `crud.go:602,650`; `ingestion_service.go:981-988`; `runner.go:488-493`.
- SCOPE: §7 row-set mapping; §§2/4 add the delete list-and-drop site and the DONE gate counterpart; §10 entries for both.

### F6. Medium. §2 table, §4 and Q1: the lab-data export and import tool is missing as a reader of the column and a derivation site
- VERDICT: missing Go sites.
- REASON:
  - Export reads prod `knowledgebase` with `SELECT *`, and the import column map fails on any production column it neither reads nor drops. `vision_generation` is in neither list, so dataset import fails once prod's table carries the column.
  - Export derives the gen-0 name (`selection.go:27`) to read prod Qdrant. A prod dataset at gN has no such collection, so export errors.
  - The importer creates the `knowledgebase` row and the collections under the manifest's names, so a gN name can land next to a row that has no generation.
- EVIDENCE: `labdata/statements.go:29,32` (`SELECT * FROM knowledgebase ...`); `labdata/columns.go:168-179` (`done()`), `:208-235` (`mapKnowledgebase` read/drop lists); `selection.go:26-28`; `export.go:855-871` (absent-collection error `:864`, per `trace_wire.md` Q1f); `importer.go:654,971-979`. Not probed: whether prod MySQL already has the column.
- SCOPE: §2 importer row (add export); §4 (the lab-data column map as a reader); §10 carrier constraints.

### F7. Low. §3 "Unit assignment ... recorded as a fact": this is a design choice
- VERDICT: a design choice presented as a fact (Codex rated it Medium; downgraded).
- REASON: `REQUEST_FIELDS` and the closed VG/query sets have to change only if the plan adds wire fields. The validators do not decide which unit lands the change. The carrier half of Codex's point is already answered by §1 ("not a decision"). Landing the Go golden binding inside R2 does not conflict with R2's input, which requires the Go half to be designed, not landed.
- EVIDENCE: `canonical_plan.py:21`, `canonical_vg.py:80-96`, `canonical_query.py:339-345`; `revendor_enum_20261205/ENUMERATION.md:192-196`.
- SCOPE: §3 "Unit assignment" heading and wording (state it as a constraint the plan's cutover must meet).

### F8. Low. §4 whole-value `parser_config` writers and DDL helpers: incomplete
- VERDICT: incomplete (Codex rated it Medium; downgraded because neither carrier option is stored in `parser_config`).
- REASON: the fork settings route replaces `fork_dataset_profile.parser_config` through `UpdateConfig`, and a Go migration rewrites `knowledgebase.parser_config`. The DDL bullet gives only the MySQL branch (the lab is MySQL, so this does not matter).
- EVIDENCE: `fork_routes.go:543-575`; `dao/fork_profile.go:245-271`; `dao/migration.go:735-748`; prod `db_models.py:2009-2023`.
- SCOPE: §4 whole-row writers bullet.

### F9. Low. §§2-3 detail errors
- VERDICT: wrong details.
- REASON:
  - `QueryHybrid` refuses any `_vision` name, so "accepted unchanged" is only true of the predicate's classification, not of the operation.
  - `runForkVisionSteps` (settings route) also calls the gen-0 drop, and the "Drops gen 0 only" row does not list it.
  - Plan row: the adapter method is `get_by_id` (bound to the helper `get_kb`), and `plan.go:28` is the `KBParserConfig` field; `PlanRequest` starts at `:21`. The deny conclusion for `get_vision_state` holds: `Closed.__getattr__` returns `deny`, and instances are installed.
- EVIDENCE: `engine/qdrant/query_advanced.go:21-23`; `fork_vision_settings.go:483-491`; `canonical_plan.py:193,248-249,256-258`; `canonical.py:56-58`; `visioncanonical/plan.go:21-37`.
- SCOPE: the cited cells.

## Verified clean

Opened by the reviewer agent at the pins (rows not marked ✓):

- §2 builders: `runner.go:1017`, `enrich.go:201`, `visiongateway.go:57`, `forkindex/enrichment.go:170`, `visualgraph.go:187`, `registry.go:243,247`, `vision.go:232`, `vision_lifecycle.go:14,21`.
- §2: `enrichment.go:311` is in `journaledGroup` (the journal-lookup correction holds); `enrich.go:300` `CollectionExists`.
- §3: prod T1 `task_service.py:807,856`; plan adapter `deny` via `Closed` (`canonical.py:56-58`, `canonical_plan.py:248-258`).
- §4: `kb.go:138`, `document.go:82`, `task.go:38,46`, `database.go:443`, `migration.go:1464`, `cmd/ragflow_server.go:674-679`; bootstrap DB deny `canonical_bootstrap.py:588-589,714-715,769-770,804-805`; G6 `memory_task.go:56` (table `task`).
- §6 RC-333: `fork_vision_settings.go:428`, `vision.go:213`, `visiongateway.go:309-311`.
- §9 delete reach: `purge.go:337-339`, `user_delete.go:541-542`, `crud.go:602` before `:650`.

Confirmed by Codex only:

- `gateway.go:899-905`; `canonical_index.py:233-241`; `canonical_enrich.py:290-291`; `canonical_vg.py:264-274`; `canonical_plan.py:294-300`.
- Prod `db_models.py:1322,1480,2713-2718`; prod `task_service.py:1035-1041`; `memory_message_service.py:394`; G5 `visual_graph_ledger.go:314`.
- Prod `dataset_api_service.py:806-825,1069,1073`; `vision.go:168-185`; vendored `task_executor.py:1555`.

## Impact checked

Codex (it reported CodeGraph initialized; it used `codegraph callers|callees|impact|node|explore` and pinned `git show`/`git grep` on prod):

- index/enrich/VG/plan request builders: `visionAttempt`, `PrepareEnrich`, `forkTask`, `planRequest`, `visualGraphRequest`;
- gates and query: `initVision`, `initEnrichment`, `initVisualGraph`, `Registry.build`, `frameKB`, `TextCollection`, `visionCollection`, `vision_index_name`;
- vision lifecycle: `VisionCollectionNames`, `planForkVisionSteps`, `runForkVisionSteps`, `DropVisionCollection`, `DropDatasetVision`, `VisionDocumentImageIDs`, `DeleteVisionDocumentPoints`, `SetVisionDocAvailability`, `SetVisionQuantization`;
- sidecar adapters: `install_kb_adapters`, `dataset_lookup`, `PlanRecorder.install`, `_run_artifact_enrichment`, `_load_vision_points`, `_vision_collection_names`, `annotate_group_displays`;
- task creators: `CreateLedger`, `EnrichmentRows.Create`, `rearmRow`, `MarkEnrichmentDue`, `upsertMarkers`, `BumpPurgeToken`, `ArmBuild`, `CreateWithTask`, `TaskDAO.Create`, `CreateMany`;
- whole-row writers and the applier: `KnowledgebaseDAO.Update`, `DocumentDAO.Update`, `UpdateConfig`, `InitDB`, `migrateSchema`, `migrateForkSettingsGeneration`;
- delete, locks and import: `GuardForkDocuments`, `Guard.Purge`, `PurgeDocument`, `IndexLockKey`, `Gateway.Compensate`, `Importer.run`, `writeCollection`, `rollback`.

Reviewer agent: `codegraph callers` for `SetVisionDocAvailability` and `DeleteLegacyDatasetPoints` only (the interface-method calls were missed, so they were taken from grep). All other checks were grep for literals (`DropDatasetVision`, `.SetVisionDocAvailability(`, `IndexLockKey|SlotLock`, `entity.Task{` and `.Create(` sites, `SELECT * FROM`) and line reads with `sed -n` at lab `377b42f6f` and `git show 55f918263:` on prod. These reads covered `task_vision_generation`, `_queue_tasks`, `_drop_dataset_vision_collections`, `_settle_done_gate`, `annotate_group_displays`, `artifact_enrichment.py`, `task_handler.py:755-775` and the golden "ownership" text. This impact check was mainly grep-based, which is a gap.

## Verdict

REVISE: F1, F2, F3, F5 and F6 change the inputs the plan reads (mode consequences, carriers, writers, golden mapping); F4 corrects the §9 candidate text.
