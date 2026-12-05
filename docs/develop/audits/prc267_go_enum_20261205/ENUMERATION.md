# P-RC267 Go enumeration 2026-12-05 (r3: sol r1 REVISE F1-F9 and sol r2 REVISE R2-1..6 applied; review cap reached, gaps binding on the plan, §11)

Handover `handover_20261205y_lab_next.md`, "Next" item 1. This is an enumeration: no design, no code. It is the
input to the P-RC267 Go plan, which gates R2 of `revendor_enum_20261205/ENUMERATION.md`.

It supersedes `rc267_step4_lab_enum_20261201/README.md` (the "12-01 enumeration"). That one was pinned at prod
`108911185`, before prod's RC-357 code, and its line numbers are stale (`runner.go:837` is now `:1017`, `enrich.go:198`
is now `:201`). Every row here was re-read at the pins below. Nothing was carried forward on trust.

## 0. Pins, sources, and how to re-run

- Lab: `spike/go-qdrant-rc1` at `377b42f6f`. Prod (read only): `/home/jo/rf/ragflow_p1` at **`55f918263`**, the
  re-vendor enumeration's pin. Prod HEAD is `d9228a528`. `git diff --name-only 55f918263 d9228a528` lists 8 files,
  all under `docs/`, so the pin holds.
- The prod commits on package files since the 12-01 pin (`git log 108911185..55f918263` over `dataset_api_service.py`,
  `task_service.py`, `vision_rag.py`, `qdrant_conn.py`, `file_service.py`, `vision_quantization_converge.py`,
  `sweep_vision_generations.py`, `db_models.py`, `knowledgebase_service.py`, `search.py`):
  - **`59f92c557` RC-357 (inv 292): new since the 12-01 enumeration, which had only the design.**
  - `5166002f3` RC-410, `e13a7c0a0` inv 301 (`_vision_schema_matches` raises on a read error and still ignores
    quantization), `78280760c`, `4a3dfbe46` RC-442, `564fd9a15` RC-462, `8bcbe8a28` RC-464 U1: R1/R2 carries.
- Scripts and outputs in this directory:
  - `gen_name_sites.sh` → `name_sites.txt` (26 production lines, unchanged in count since 12-01) and
    `name_sites_tests.txt` (30 test files);
  - `gen_triggers.py` → `triggers.tsv` (section 8);
  - `scan_d5.py`: a JSON scan of `vision_sidecar/testdata/*.json` for D5 flips (section 5).
- Read-only traces, one per question set. Each carries VERDICT/rows/evidence and an "Impact checked" list. The main
  agent spot-checked the load-bearing rows (marked ✓):
  - `trace_columns.md`: the shared columns, task creators, whole-row writers, the migration applier, Peewee reads.
  - `trace_rc357.md`: prod's RC-357 code, its Go counterparts, W1-W9 at current lines, RC-332/333/376/377, D5.
  - `trace_wire.md`: the consumers of each name builder, the Go→sidecar request shapes, vendored name derivation,
    lab-owned Python sites, and the suffix predicates.

## 1. Hard facts

- **The golden is unchanged.** Golden v2 (`test/unit_test/rag/utils/rc267_vision_collection_name_golden.json`) has
  sha256 `afdcd4ef…a6249a` at `55f918263`, the same as at `108911185`.
  - The lab does not vendor it. It is in `split_held.txt:69` (R2), together with its test `:71`.
  - `vendor_tool.safe_name` allows it: a `.json` under `test/unit_test/rag`.
- **Go tests read sidecar goldens by relative path under `vision_sidecar/testdata/`.** For example
  `forksettings/golden_test.go:22` reads `fork_settings_golden.json`. No Go test reads `vision_sidecar/vendor/test/`.
- **Every Go name builder produces generation 0 or the legacy name.** The vendored `vision_index_name`
  (`vendor/rag/utils/vision_rag.py:114-122`) takes no generation (`trace_wire.md` Q3).
  `git grep vision_generation -- vision_sidecar internal cmd` returns nothing.
- **Lab runtime (read only, 2026-12-05):**
  - `qdrant-go` (172.20.0.2) holds 16 collections, 9 of them vision. All 9 are generation-0 per-dataset names. There is
    no legacy tenant-wide collection and no `_g{N}` name.
  - All 9 `kb_id`s have a `knowledgebase` row, status 1. Their `chunk_num` values are 16119, 333854 and 3352; six
    have 0.
  - Lab MySQL has 0 columns named `vision_generation`.
- **The generation carrier is still open.** The 12-01 enumeration (§8) and handover `20261201a` (line 52) left it open:
  the shared `knowledgebase`/`task` columns as in prod, or `fork_dataset_profile` next to `settings_generation`. No
  later document decides it. The y-handover's "entity columns" wording is the re-vendor enumeration's R2 input list,
  not a decision. Sections 3 and 4 give the constraints the choice must meet.

## 2. Go name sites and their consumers (`trace_wire.md` Q1, Q5)

Builders: `name_sites.txt`. Each is hardcoded to generation 0 or legacy:

- `forkrun/runner.go:1017`;
- `forkrun/enrich.go:201`;
- `forkindex/visiongateway.go:57` (exact-match gate);
- `forkindex/enrichment.go:170`;
- `forkindex/visualgraph.go:187` (read set: per-dataset and legacy);
- `forkquery/registry.go:243`, `:247`;
- `forkquery/labdata/selection.go:27`;
- `engine/qdrant/vision.go:232`;
- `engine/qdrant/vision_lifecycle.go:14`, `:21`.

What a generation-N name meets at each consumer today:

| Behaviour on a gN name | Sites |
|---|---|
| Refused (exact match) | `visiongateway.go:57`; `forkindex/gateway.go:899,901,905`; `forkquery/registry.go:243,247` (query scope, then `RefusalCollection`) |
| Silently skipped: the reader checks the gen-0 name and skips when it is absent (INFERRED end to end) | the enrichment probe `forkrun/enrich.go:300`; `vision_lifecycle.go:125,156,210` (purge, image ids, availability) |
| Accepted unchanged: suffix-only predicates, none of which parses an owner | the `HasSuffix(…, "_vision")` rows, except `QueryHybrid` (`query_advanced.go:21-23`), which refuses every `_vision` name, gen 0 included (sol r1 F9a). `docengine.go:107` `TextCollection` treats gN as not text. Pre-existing: a tenant id ending in `_vision` would make its text collection look like vision (`connector.go:26` admits `_`). This does not depend on gN |
| Drops gen 0 only | `vision.go:232` (`DropVisionCollection`): from the settings route's `runForkVisionSteps` (`fork_vision_settings.go:486`, sol r1 F9b), and via `DropDatasetVision` from dataset delete `crud.go:602` and user delete `admin/user_delete.go:455,471`. `DropDatasetVision` also deletes the dataset's points from the legacy collection (`vision_lifecycle.go:195-200`) |
| Takes names from a manifest, never derives them | lab-data import `labdata/importer.go:971,993`; its rollback drops only journalled names (`:1339`) |
| Lab-data tool (sol r1 F6, corrected by sol r2 R2-6) | export builds the gen-0 name (`selection.go:27`) and fails only when that collection is absent (`export.go:859-865`, ✓). Prod keeps old generations until the operator runs the sweep (`sweep_vision_generations.py:18-29`), so a bumped dataset can **silently export stale gen-0 data**. Export reads `SELECT * FROM knowledgebase` (`labdata/statements.go:29,32`). The column map `mapKnowledgebase` runs at **import** (`importer.go:644`, ✓) and fails on any column it neither reads nor drops (`columns.go:168-179`, ✓). So importing a prod table that has `vision_generation` fails until the map names it. Whether prod MySQL has the column today was not probed (prod's ALTER of 2026-11-30 says it does). The importer creates the `knowledgebase` row (`importer.go:654`) |

Corrections to the 12-01 enumeration and rows it left open (each now resolved):

- `forkindex/enrichment.go:311` is a journal lookup (`journaledGroup`), not a compensation delete. `Compensate`
  refuses enrichment attempts.
- Vendored `search.py:628,688,782,960` all call `_vision_collection_names`. They sit on the query path.
- **✓ The dataset delete drops the vision collection without the tenant index lock.**
  - `GuardForkDocuments` returns an empty guard for an empty document list (`forkrun/purge.go:337-339`).
  - With documents, it holds one run lease per document (`:373-421`).
  - The drop (`crud.go:602`) runs before the row-lock transaction (`:650`).
  - User delete behaves the same way (`user_delete.go:541-542`, `:578`).
  - The lock key is `IndexLockKey(collection)` = `forkindex_ragflow_{t}` (`forkrun/sidecar.go:117`, ✓), built from
    the text name, never a vision name (sol r1 F4f).
  - **Not the only writer outside the tenant lock** (sol r1 F4, the r1 claim was wrong):
    - document purge holds the document's run lease only (`purge.go:129`, via `fork_document.go:434,450`);
    - the availability toggles and their rollback hold no tenant lock (`document_dataset_update.go:146,217`,
      `document_parse.go:1019`). On the PATCH-with-reset path a toggle can run under the reset's run lease
      (`fork_document_update.go:203-210`; sol r2 R2-4);
    - the lab-data importer creates, upserts and drops collections with no lock (`importer.go:1089,1102,1140,1339`).
  - **Register candidate** (section 9).

## 3. Go↔sidecar boundary: where a generation would have to travel (`trace_wire.md` Q2, Q3; `trace_columns.md` Q2, Q6)

No request carries a vision collection name or a settings generation.

- Index, enrich and vg send only the text collection, and both sides check it:
  - Go: `visioncanonical/index.go:187`, `enrich.go:172`, `visualgraph.go:188`;
  - sidecar: `canonical_index.py:240`, `canonical_enrich.py:300`, `canonical_vg.py:96`.
- The settings generation is a Go-side fence only (`runner.go:985`, `enrich.go:206`, `forkrun/visualgraph.go:190`).
- The vendored code derives the vision name itself, and Go's gateway compares names exactly.
- ✓ The sidecar's `fields()` (`canonical.py:65-67`) checks an exact key set. Today's sidecar refuses a new key in any
  checked dict.

Each mode, at the lab bytes and as it changes when R2 vendors prod step 4 (the prod side is INFERRED from
`6a21c9db9`):

| Mode | Vendored name sites reached today | Prod step 4 reads the generation from | Lab slot that could carry it | Golden pinning the shape |
|---|---|---|---|---|
| index | `task_executor.py:1717` (create), `:1822` (insert), via `canonical_index.py:954` | `task_vision_generation(task)` (prod `vision_rag.py:150-157`, ✓), which **raises** when the task dict carries no int stamp; the index writers call it unconditionally (prod `task_executor.py:1702,1798`; `:1828` is the cancellation cleanup, sol r2 R2-1b). Go's `forkTask` sends none, so index fails too (sol r1 F1a) | the task dict. Its key set is open; Go builds it in `forkTask` (`runner.go:1098-1106`). The key `generation` is taken by the parse generation (checked at `canonical_enrich.py:290`); prod's key is `vision_generation` | `go_vision_index_request.json`, `go_toc_index_request.json` (22-key task) |
| enrich | `artifact_enrichment.py:1767` (group write), `:1884` (GC), via `canonical_enrich.py:992` | two values (sol r1 F1b): the task stamp (prod `artifact_enrichment.py:1778`; `task_handler.py:766`, ✓) and the live dataset re-check `KnowledgebaseService.get_vision_generation` (prod `task_handler.py:768-771`, ✓), which is not adapted, so `deny`. (r1 cited `artifact_enrichment.py:1550`, which sits in `restitch_group_displays`, script-only; sol r2 R2-1a) | the task dict (open) | `go_enrich_request_lane_unresolvable.json` |
| vg | `visual_graph.py:1921-1922`, via `canonical_vg.py:455` | `_load_vision_points`. Only `get_by_id` is adapted, so the read is denied | closed sets only: `TASK_FIELDS`/`VisualGraphTask`, `scope` (`canonical_vg.py:22,84,88`), or the `dataset_lookup` row (`:264-274`: id, tenant_id, parser_config) | none (pinned inline in the tests) |
| query, probe | `search.py:288,291` via `:628,688,782,960`, and `:1291`; `canonical_query.py:682` | `get_vision_generations`: not adapted. ✓ Query mode denies the DB (`canonical_bootstrap.py:768-770`) | two carriers, both closed (sol r1 F2): the sidecar frame `KB_FIELDS`/`FrameKB` (`canonical_query.py:39,344`; `frame.go:96-107`), and the Go registration `[]forkquery.Dataset`. Chat builds both through `FrameKBs` (`route/datasets.go:39`, ✓; `chat_fork.go:166-186`); query builds both slices itself (`route.go:690-722`; sol r2 R2-2). The registry then admits only the gen-0 per-dataset name and the legacy name (`registry.go:243-247`), so a generation in `FrameKB` alone is still refused at the gateway. Query and probe also serve `get_by_ids` through `KbRow` (`canonical_query.py:529-550`, ✓), so `annotate_group_displays` refuses here too (sol r2 R2-1c) | `probe_frames.json` (10 KB fields) |
| answer | `vision_pipeline.py:3038,5748`; `search.py` via `dialog_service.py:1636` | the same reads, plus `annotate_group_displays`, which reads `kb.vision_generation` (prod `search.py:1313-1316`, ✓) | a live SELECT-only ORM narrowed to the lab schema (`canonical_answer.py:171-208`; a vendored column the lab lacks becomes `MaskedColumn`, `:117`). **But** `annotate_group_displays` reads its rows through `KbRow` (`canonical_query.py:439-449`, ✓), which refuses any field outside `KB_FIELDS`. A real column does not answer that read (sol r1 F1c). `SideEffectDenied` is a `BaseException` (sol r1, not re-read by the main agent), so the surrounding `except Exception` does not swallow it | `answer_tenant_defaults.json`, `answer_dialog_columns.json` |
| **plan** (missing in 12-01) | none today | **T1 stamp:** `_queue_tasks` makes one strict read `KnowledgebaseService.get_vision_state(kb_id)` (prod `task_service.py:804-810`) and writes `task["vision_generation"]` (`:856`) | the `Knowledgebases(Closed)` adapter answers only `get_by_id` (`canonical_plan.py:249`, bound to `get_kb` at `:193`; sol r1 F9c), so `get_vision_state` resolves to `deny`. The plan request is `REQUEST_FIELDS` (`canonical_plan.py:21`) / Go `visioncanonical/plan.go` (`:28` is its `KBParserConfig` field). The plan result returns page bounds and a digest per range, so no stamp comes back to Go | `plan_enrichment_golden.json` |

Consequence for any design (a fact, not a choice; corrected by sol r1 F1): after R2, **every** mode that reaches a
vision write or read fails closed until the lab answers it.

- Index and enrich fail on the missing task stamp.
- Enrich, plan, vg and query also fail on the dataset reads.
- Answer, query and probe fail on `KbRow` (`annotate_group_displays`; sol r2 R2-1c).

The design must give each mode its answer: a request slot and its golden, or an adapter method. For answer, query and
probe that includes the `KB_FIELDS` frame field, because a column alone is not enough.

SUSPECTED, not traced (sol r1 F1d): text-only retrieval, the probe's pure operations and enrich dry-run may bypass
these reads. Codex r2 says the probe's pure frames and enrich dry-run do bypass them (R2-1e), and also says answer's
bulk generation read is missing from its bullet (R2-1d). Neither was re-read; both are binding on the plan to
confirm.

Lab-owned Python that builds or parses vision names (`trace_wire.md` Q4):

- No `canonical_*.py` production code builds or parses one.
- Harness: `gen_fork_settings_golden.py:321` (vendored `vision_index_name`), `f_h_acceptance.py:212`,
  `gen_retrieval_goldens.py`, `q1_fake_gateway.py`, the `q1e_*` drivers.
- Tests: `test_canonical_enrich.py:1209`, `test_canonical_{index,index_vision,query,vg}`, `test_prodbug_qdrant_write`,
  `test_q1e*`.
- JSON fixtures with literal names: `probe_retrieve_goldens.json`, `recorded_requests.json`,
  `rc247_stages3_requests.json`, `vision_qdrant_bodies.json`, `fork_settings_golden.json` (placeholders).

**Cutover constraint on the lab-owned Python** (a constraint, not a unit assignment; sol r1 F7):

- From the moment the vendored `task_service.py`/`visual_graph.py`/`search.py`/`task_executor.py`/
  `artifact_enrichment.py` carry step 4, the adapters and closed sets (`canonical_plan.py`, `canonical_vg.py`,
  `canonical_query.py`) and the Go slots must answer the new reads. Otherwise the refusals above fire.
- Which unit lands them (the P-RC267 Go unit before R2, or together with R2) is a plan decision (section 10).

## 4. Shared columns: prod DDL, writers, readers, applier (`trace_columns.md`)

- **Prod model** (`db_models.py` at `55f918263`):
  - Fields: `Knowledgebase.vision_generation` `:1322` and `Task.vision_generation` `:1480`, both
    `IntegerField(default=0, constraints=[SQL("DEFAULT 0")])`.
  - DDL helpers `:1993-2023`:
    - missing column: `ADD COLUMN c INTEGER NOT NULL DEFAULT 0`;
    - nullable column: `UPDATE … SET c=0 WHERE c IS NULL`, then `MODIFY COLUMN c INT NOT NULL DEFAULT 0`;
    - wrong default: `ALTER COLUMN c SET DEFAULT 0`.
  - `RC267_VISION_GENERATION_COLUMNS` `:2026`. The `migrate_db()` loop `:2713-2718` logs critical on a failure and
    continues.
  - **No index on either column.** So the index reconciliation by column set has nothing to add for these columns.
- **Prod writers:**
  - `knowledgebase.vision_generation`: only the compare-and-set bump `KnowledgebaseService.write_locked_dataset`
    (`knowledgebase_service.py:446-456`).
  - `task.vision_generation`, the stamp:
    - T1 `_queue_tasks`;
    - T2 `queue_dataflow` (`task_service.py:1035-1041`);
    - `queue_raptor_o_graphrag_tasks` (`document_service.py:2511-2514`);
    - `queue_per_doc_raptor_task` (`:2565-2568`);
    - the enrichment task dict (`:2200`);
    - the memory task, which stamps a literal 0 (`memory_message_service.py:394`).
  - 127 non-test prod lines in total (rows in the trace).
- **Lab Go task-row creators.** All are whole-struct `Create` calls with no Select or Omit, and there is no raw-SQL
  insert:

  | # | Site | Writes | Mode |
  |---|---|---|---|
  | G1 | `forkrun/store.go:54` `SQLStore.CreateLedger` (rows `runner.go:431-435`) | parse range ledger | `--ingestor` |
  | G2 | `forkrun/enrichment.go:254` `EnrichmentRows.Create` | enrichment task row | `--ingestor` |
  | G3 | `dao/visual_graph_ledger.go:153` `upsertMarkers` (on conflict: named columns) | vg due markers (marker) | `--api` (`fork_routes.go:571`), `--admin`, `--ingestor` and `--syncer` (via `BumpPurgeToken`, `purge.go:115`; sol r1 F3c, r2 R2-3) |
  | G4 | `visual_graph_ledger.go:194` `BumpPurgeToken` | purge-open row (marker) | `--ingestor`, `--api` (DeleteDatasets and document delete), `--admin` (user delete via `Guard.Purge`, `user_delete.go:347`, `purge.go:490-496`; sol r1 F3c), `--syncer` (sync prune: `syncer.go:61` → `DeleteStale` → `deleteDocumentFull` → `GuardForkDocuments`/`Purge`, `document_crud.go:217,292-297`; sol r2 R2-3, traced through the code, not run) |
  | G5 | `visual_graph_ledger.go:314` `ArmBuild` (on conflict: do nothing) | vg build row (stamped work) | `--ingestor` (sweep start INFERRED) |
  | G6 | `dao/memory_task.go:56` `MemoryTaskDAO.CreateWithTask` | memory task row (stamped work; prod stamps a literal 0) | `--api` |
  | G7 (sol r1 F3a) | `forkrun/enrichment_marker.go:50-71` `MarkEnrichmentDue` (✓): a whole-struct `Create` of `entity.Task` with an on-conflict update of `chunk_ids`, times, `process_duration`, `progress_msg` | enrichment-due marker (marker) | `--api`: dataset settings save (`fork_vision_settings.go:553`), document settings save (`fork_document_update.go:532`) |

  - G1, G2 and G5 create the rows that carry work: the rows prod stamps. G3, G4 and G7 are markers.
  - Re-arm (sol r1 F3b): `rearmRow` (`forkrun/enrichment.go:296-323`) requeues an existing enrichment row instead
    of creating one. A stamp design must say whether a re-arm re-stamps.
  - `TaskDAO.Create`/`CreateMany` (`task.go:38,46`) have no production caller.
  - No Go code writes task rows for `queue_dataflow` or the raptor/graphrag queues.
  - Zero values (INFERRED): a zero `VisionGeneration` is stored as 0, whether through the DB default (with a
    `default:` tag) or written explicitly.
- **Whole-row writers.**
  - None live: `KnowledgebaseDAO.Update` `kb.go:138` (✓ codegraph: 0 callers) and `DocumentDAO.Update`
    `document.go:82` have no callers.
  - Task updates are single-column updates or literal maps.
  - The whole-value `parser_config` writers are:
    - `dataset/update.go:470` (locked read `:187`);
    - `dataset/metadata.go:175` (unlocked);
    - the fork profile's `UpdateConfig` (`fork_routes.go:543-575`);
    - a Go migration (`dao/migration.go:735-748`).

    The last two were added by sol r1 F8 (Low: neither carrier option lives in `parser_config`).
  - The RC-338/339 sites cited at 2026-11-28 (`kb.go:491,505`, `document_ingest.go:128`, `document_crud.go:128`) are
    lines in **prod's** Go tree. In the lab, `kb.go:483,506` are readers; `document_ingest.go` has no `run` write;
    `UpdateDocument` writes only the name (`document_crud.go:145`). No lab analogue of RC-338/339 was found.
- **Applier.**
  - ✓ No lab process runs the vendored `migrate_db`/`init_database_tables`. Their only vendored callers are
    `api/db/init_data.py:303` and `api/ragflow_server.py:117`, and no canonical mode imports either.
  - Index, enrich, vg, plan, admit, query and probe deny the Peewee connection (`canonical_bootstrap.py:588-589`,
    `714-715`, `769-770`, `804-805`).
  - The app image runs the Go binary (`compose.go-app.yml:82,150,182`).
  - **Go `--migrate` is the only applier** (`cmd/ragflow_server.go:674-679` → `dao.InitDB` → `migrateSchema`,
    `dao/database.go:443`; `migrateForkSettingsGeneration` is at `dao/migration.go:1464`).
  - Exception: `harness/oracle_run.py:313-314`, which migrates the throwaway `oracle_rag` database.
- **Peewee reads in lab modes.**
  - In the non-answer modes the KB/Task reads are adapted, so no SELECT on `knowledgebase` or `task` reaches MySQL.
  - Answer mode: masked, as above.
  - PARTIAL: answer mode's transitive imports were not walked. The recorded answer SQL (`vision_critical_path_20261018/
    w2a/*`) touches `knowledgebase` only through `document JOIN knowledgebase` (`id`, `tenant_id`), at the older
    vendor `d0cfeec`.

## 5. RC-357 code against the lab route (`trace_rc357.md`)

Prod `59f92c557` implements D1 (no Qdrant write before the row commits), the converge step C, the strict reader, D3,
D5 and D2a:

| Item | Prod | Lab Go counterpart |
|---|---|---|
| D1 | `_vision_save_decision` (`dataset_api_service.py:455`) makes no store write (`:496-498`) | **✓ inverse order:** `runForkVisionSteps` PATCHes under the tenant lock at `fork_vision_settings.go:293`, before the second pass commits at `:296` |
| C trigger | `_save_then_submit_converge` `:806-825`, wired at `:1069` (rename) and `:1073`. It runs after a commit only (rows ≥ 1, no refusal) | none. Go plans a quantize from a diff (`PlanVisionStoreSteps`, `forksettings/dataset.go:366-378`) only when the stored config has vision on and the collection exists (`fork_vision_settings.go:450-452`). A resend of the same values plans nothing (`decideForkVision` `:179-182`) |
| C loop | `vision_quantization_converge.py:73-134`: an autocommit row read (`_read_row` `:57-70`, refuses to run inside a transaction), a strict read, the stall rule (`(generation, mode)` unchanged twice → UNCONVERGED, `:109-110`, `:126-129`), a write, then always another read. It runs on a pool of 4 (`:46`) and never raises | none. `SetVisionQuantization` (`engine/qdrant/vision.go:168-185`) reads before its PATCH and treats an equal mode as a no-op. It makes no read after the PATCH |
| Strict reader | `vision_quantization_state` (`qdrant_conn.py:1246-1280`): both vectors, a collection-level fallback (`unknown-collection-level`), `bool(on_disk)` == `mode != "none"`. Only a REST 404 means absent (gRPC NOT_FOUND raises: RC-380) | `quantMode` (`vision.go:130-153`): an exact config shape including `always_ram`; vectors that disagree are an error (prod reads `mismatch` and writes); no collection-level decode. RC-380 cannot reach Go (REST only; absence comes from the `/exists` flag) |
| D3 | texts at `:828-832` and `:861-862`; `_VISION_CONVERGE_DEADLINE_S = 10.0` (`:791`); `asyncio.wait`, never cancelled (`:843-849`); `_post_commit_result` `:868-875` | none. A store failure answers `"Vision quantization '%s' was not applied to %s (%v)."` (`fork_vision_settings.go:492`) and saves nothing |
| D5 | `vision_quantization` in `VISION_DATASET_DEFAULTED_KEYS` (`vision_rag.py:393`), consumed at `task_executor.py:499` | no Go mirror (the run takes its settings from the sidecar plan). `canonical_plan.py` receives the set as an argument (`:356-357`) and needs no code change |
| D2a | `sweep_vision_generations.py` `plan_quantization` `:80-104`, `--apply` `:137-152` | none. The script is not vendored, and there is no Go sweep |

Where prod's code differs from its design:

- The entry gate is `vision_quantization_state`, not `count_points_exact`.
- There is an UNKNOWN end.
- The D3 text drops "save again".
- `_read_row` refuses inside a transaction.
- The deadline returns `(False, text)`.

**D5's lab footprint** (R2 vendor pass):

- vendored `vision_rag.py:326-330` (+2 lines);
- `manifest.json:4222-4234`;
- `fork_settings_golden.json:694` (the file digest), plus the shifted spans `:657`, `:665`;
- `plan_enrichment_golden.json:12`;
- `test_canonical_plan.py:850` (exact-set assert);
- vendored `test_rc269_dataset_defaulted_keys.py:34,45`.

`scan_d5.py` finds no recorded golden output that flips. INFERRED: whether the shifted symbol entries keep their
sha256.

**RC-357 windows at current lines.** Every 12-01 verdict holds:

| Window | Verdict | Evidence |
|---|---|---|
| W1, W2 | no | the only retry loop is the embedding one (`fork_routes.go:478-497`); a folder conflict refuses (`:603-604`) |
| W3 | reaches | the error suffix is at `fork_vision_settings.go:302-306`. It overstates for the errors raised after the commit (`fork_routes.go:745-748`, `:750-752`) |
| W4 | reaches narrowly, now traced | the store calls use a lock-held context from the request (`handler/dataset.go:580-595`). A cancel, the 15 s HTTP timeout (`connector.go:69-70`) or a lease lapse (`slot_lock.go:212`) aborts the client side; the user sees "not applied" and nothing commits. The tenant lock is released with `context.WithoutCancel` (`slot_lock.go:251-264`); after a process death the 5 min lease expires (`:68`). Whether Qdrant applied the PATCH is server-side (INFERRED) |
| W5 | reaches | `:490-494`. A repeat converges |
| W6 | reaches, silently | `applyInTx` `:514-538`; the gate compares the record with the snapshot only (`sidecar.go:548-567,572-584,592-608`) |
| W7 | no | `vision.go:39-51` |
| W8 | reaches narrowly | `forksettings/dataset.go:322-327,368-370`; `fork_vision_settings.go:404-416,450,456-464` |
| W9 | reaches | vendored `vision_rag.py:330`; `canonical_plan.py:328-333`; `sidecar.go:554-555` |

## 6. Package RCs: lab reach by call path

| RC | Lab reach | Where the fix sits |
|---|---|---|
| RC-266 | **Reaches.** `canonical_query.py:611,682` → vendored `Dealer.retrieval` → `search.py:524` `parser_config = parser_configs[0]` → `:601` `stages = vision_search_stages(parser_config)`. Go `forkquery` picks no stages (`git grep -i stages internal/forkquery` has one comment hit, `shapes.go:48`), so there is no Go twin | prod `b92b6e154` in `search.py`, a held file (history `6a21c9db9 b92b6e154`): R2's whole-file move |
| RC-267 | The register's 2026-11-26 note says the lab's check-then-write race is closed by the tenant lock and the `settings_generation` fence. That note was **not re-verified** against the writers section 2 lists outside the tenant lock (document purge, the availability toggles, the lab-data importer, dataset and user delete). The note rests on the point-adding writers (index, enrichment), which hold the lock. Step 4's lab work is name and schema parity plus the boundary of section 3. The dataset-delete drop without the tenant lock (section 2) is a separate candidate | this package |
| RC-332 | **Reaches** (✓). `forksettings/dataset.go:337` `if stripProvider(newS) != stripProvider(oldS)` cuts at the first `@` (`:380-383`); `fork_vision_settings.go:460` `modelName(...)` has the same cut (`:471-474`) | Go: this package |
| RC-333 | **Reaches, premise traced.** The raise to 3 passes the empty `case s.hasGlobal:` (`fork_vision_settings.go:428`); `hasGlobal` checks only the schema (`vision.go:213`). A stage-2 ingest writes no global vector: vendored `task_executor.py:1555` `compute_global = vision_search_stages(...) >= 3`, via `canonical_index.py:954`. The gateway accepts a point without `vision_global` (`visiongateway.go:309-311`) | Go: this package |
| RC-342 | **Does not reach.** Plan mode's `get_tasks` returns None (`canonical_plan.py:184-191`), so no reuse runs and the fail-open gate (`task_service.py:796`) has nothing to reuse. After R2 the T1 strict read replaces the gate (section 3, plan row) | closes with R2 |
| RC-357 | see section 5. The lab form is RC-376 | this package (Go) + R2 (vendored D5) |
| RC-376 | **Reaches:** W5, W6, W8, W9 (section 5) | this package |

## 7. Golden v2 binding: what Go must satisfy

Golden v2 has four row sets:

- `encode`: 5 rows. E1 legacy, E2 gen0, E3 gen1, E4 gen10, E5 gen max.
- `encode_refused`: 5 rows. R1 kb without a generation, R2 negative, R3 above max, R4 empty kb without a generation,
  R5 empty kb with a generation.
- `parse`: 31 rows. P1-P5 accepted; X1-X26 rejected: explicit g0, leading zero, empty, sign, non-ASCII digit, case,
  id length, suffix position, text and doc-meta names, whitespace, prefix, double generation, legacy with a
  generation, range, non-hex.
- `owns`: 11 rows (O1-O11).

Which Go code each row set maps to (facts for the plan):

- **Go encodes names** (section 2 builders), so `encode` and `encode_refused` bind every builder that gains a
  generation.
- **`owns` binds the delete path, not the gates** (sol r1 F5a, the r1 mapping was wrong).
  - The golden defines `owns` as "the whole collection belongs to that dataset and may be dropped whole" (✓).
  - Prod uses it only in the dataset delete, after the row is deleted, to list and drop every owned generation
    (prod `dataset_api_service.py:577-606`).
  - The Go counterpart is the delete's drop, which today drops gen 0 only, before the row transaction (`crud.go:602`,
    `:650`).
  - The Go exact-match gates (`visiongateway.go:57`, `gateway.go:899`) and the query scope (`registry.go:247`) are
    admission checks: they compare a name against the one Go built.
- **Prod's DONE gate compares stamps** (sol r1 F5b, narrowed by sol r2 R2-5). Before it settles a document DONE,
  it compares the stamps of the document's **ingestion** tasks (not every task) with the dataset's current generation
  (prod `document_service.py:2000-2031`). In Go, `completeTask` is called at
  `ingestion/service/ingestion_service.go:981-988` and defined at `:1014`; it has no generation check. Codex
  r2 says the comparison belongs where Go settles the document DONE. That site was not located (section 10, E3). It is a plan
  input, together with the delete list-and-drop.
- **Go has no parser, so `parse` binds only if Go gains one** (an `owns` check is a parse plus a comparison). The suffix predicates of section 2 classify, but they do not parse.
- **Ordering fact:** the golden file is an R2-held file, and the Go half gates R2. So the Go binding needs the
  golden's bytes before R2 vendors them. The plan must pick the route:
  - a targeted vendor of the one JSON (pure data; its only "history" is `6a21c9db9`/`9d6823345`, the commits that
    created it);
  - or a lab copy under `vision_sidecar/testdata/`, read the way `forksettings/golden_test.go:22` reads its golden;
  - or landing the Go binding in the same unit as R2.

  This is not decided here.

## 8. Register triggers (`triggers.tsv`, from `gen_triggers.py`)

- **Fires if the design touches the named code:**
  - RC-377 (C-list 289): "P-RC267 touches `updateDatasetPagerankChunks` / the settings-save error suffix". Any D3
    analogue changes the route's error text, so the plan takes RC-377 or records why not.
  - RC-71 (158): "the next change to forksettings `PlanDocumentPatch`".
  - RC-272 (226): "a writer other than the validated settings route can store a non-finite
    `vision_search_stages`", if the design adds a sweep or migration writer of `parser_config`.
- **Fires with R2:** RC-436 (body 7281, the `qdrant_conn.py` re-vendor carries `78280760c`). Already listed in the
  re-vendor enumeration §5.
- **Not firing:**
  - RC-373 (286): needs a go-live mixed-quantization dialog or a prod fix. P-RC267 makes quantization mutable per
    dataset but meets neither condition.
  - RC-140 (193): a pattern hit on `canonical_plan` only, not related.
  - RC-380 arrives with the R2 re-vendor of prod's RC-357 code. Its condition (`prefer_grpc: true`) does not hold in
    the lab config, and Go is REST-only.
- Register lines 2814 and 3547 are pattern hits in unrelated entries (an RC-146 data repair; RC-148).

## 9. Register candidates (lab is the register writer; registered in a separate register commit)

- **New:** the dataset delete and the user delete drop a fork dataset's vision collection without the tenant index
  lock. With no documents they hold nothing (`purge.go:337-339`, `crud.go:602`, `user_delete.go:541-542`); with
  documents they hold only run leases.
  - The index and enrichment writers and the settings route hold the tenant lock. The visual-graph build holds it
    too (`forkrun/visualgraph.go:188`). Codex r2 says it never writes the vision collection, so it would not count
    as a writer (R2-4, not re-read). Document purge, the
    availability toggles and the lab-data importer do not (section 2, sol r1 F4).
  - The 12-01 enumeration recorded the leases, but the empty-list case was not read.
  - A concurrent settings save on the same dataset meets a collection dropped under it.
  - For a running VG build the case is narrower: the purge-token bump comes before the drop (`crud.go:547-561`,
    `visualgraph.go:488-505`), so its next fenced mutation is refused (sol r1 F4e).
  - Severity is not assessed here. The register entry should also name the unlocked toggles, purge and importer
    writers, or state why they are safe.
- **Not new:**
  - RC-332, RC-333, RC-376 and RC-377 are confirmed at current lines. Their reach notes can be updated with the rows
    of sections 5 and 6.
  - RC-342: "Lab: not checked" becomes "does not reach (plan mode supplies no prior tasks)".

## 10. Open items for the plan (not decided here)

- The generation carrier (section 1). Constraints:
  - Answer mode reads `knowledgebase` through a live ORM (section 3).
  - Go `--migrate` is the only applier (section 4).
  - The vendored models gain the field in R2 whatever the choice.
- The answer per mode (section 3 table):
  - the task stamp for index and enrich;
  - the dataset reads for enrich, plan, vg and query;
  - the `KB_FIELDS` field for answer, query and probe;
  - the plan-mode stamp, which has no return path to Go today.
- One source for the generation in both query carriers (`FrameKB` and the registered `forkquery.Dataset`), and what
  happens when it changes between registration and the worker read (sol r1 F2).
- Which task rows get stamped (G1, G2, G5; whether G6 does), and whether `rearmRow` re-stamps (section 4).
- The delete's list-and-drop of every owned generation (where `owns` binds) and a DONE-gate stamp comparison in
  `completeTask` (section 7).
- The lab-data tool: the export name (today a bumped dataset exports stale gen-0 data), and the import column map
  for `vision_generation` (section 2).
- The cutover: whether the adapters, closed sets and Go slots land before R2 or together with it (section 3).
- The golden route (section 7).
- The RC-357 shape in Go: whether the route keeps its "store step before commit under the tenant lock" order, with
  RC-376's windows, or moves to D1/C. Plus the D3 response text and RC-377 (section 8).
- From the 12-01 enumeration, still open and not re-traced here:
  - E1: chunk edits leave vision points unchanged; no Go counterpart of prod N7-N9.
  - E2: no Go storage GC of vision collections found.
  - E4: lab counterparts for prod's scripts (sweep, legacy migration, backfills).
  - E3 is answered only in part: section 4 covers the task-row creators. The run writers and the settle gate (prod
    R1-R5) are not traced. Where Go settles a fork document's `run` to DONE was not located (a grep over
    `forkrun/` and `ingestion/service/` for run/status writes found only the task completion at
    `ingestion_service.go:986`). **Open and binding on the plan.**

## 11. Review record

- sol r1 (gpt-6.2-sol, `sol_r1_findings.md`): **REVISE**, F1-F9 (F1-F5 High, F6 Medium, F7-F9 Low).
  - The main agent re-read the load-bearing lines before applying them (✓ in the text): F1a (`task_vision_generation`
    raises), F1c (`KbRow`), F2 (`FrameKBs`), F3a (`MarkEnrichmentDue`), F4f (`IndexLockKey`), F5a (the golden's
    `ownership` text), F5b (the Go completion path), F6 (`colReader.done`).
  - All nine were applied; sol r2 found F1 applied only in part and F2-F6 with gaps (below).
  - Not re-read: F1d (kept SUSPECTED); F1c's `BaseException` claim.
- sol r2 (`sol_r2_findings.md`, on the r1→r2 diff; **review cap reached**): **REVISE**, R2-1..R2-6 (R2-1, R2-3 and
  R2-6 Medium, the rest Low). All six are text corrections inside existing sections.
  - The main agent re-read R2-1a/c, R2-3 (the syncer wiring), and R2-6 (export and import) at the pins (✓).
  - R2-1a was re-read after the commit: prod `rag/svr/task_executor_refactor/artifact_enrichment.py:1533` is
    `restitch_group_displays`, and `:1550` is its `get_vision_generation`.
  - All six were applied in r3 (a docs-only commit, with no third review).
  - Post-cap author corrections (r3b, advisor):
    - §10 `KB_FIELDS` names query and probe too;
    - E3 is marked open (the DONE settle site was not located);
    - the DONE-gate placement is attributed to Codex;
    - §6 RC-267 now says the 11-26 lock claim was not re-verified against the §2 unlocked writers.
  - **Binding on the P-RC267 plan (recorded gaps):**
    - R2-1d (answer's bulk generation read) and R2-1e (the probe's pure frames and enrich dry-run bypass the reads)
      are Codex-only claims, not re-read;
    - the visual graph as a non-writer (R2-4) is not re-read;
    - the plan re-verifies the section 3 and section 4 rows it builds on before code.
  - Remaining risk:
    - regressions of this document: none known after r3;
    - pre-existing in the code: gen-0 names everywhere; no generation-aware boundary or DONE settlement; dataset and
      user delete outside the tenant lock (section 9); purge, toggles and importer outside it;
    - not probed: prod's current MySQL/Qdrant state (only the 11-30 deploy record was read).
