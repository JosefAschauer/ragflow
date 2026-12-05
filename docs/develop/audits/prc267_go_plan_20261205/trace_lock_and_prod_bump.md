# Trace: prod RC-267 bump as built, and the lab "every vision writer holds the tenant lock" claim (2026-12-05)

Read-only trace. Lab HEAD `b91015db0`; prod read via `git show 55f918263:<path>`. Nothing was run (no containers, no
databases). Impact checked: see the last section.

## VERDICT

1. Prod bumps `knowledgebase.vision_generation` in exactly one place: `KnowledgebaseService.write_locked_dataset`
   (`knowledgebase_service.py:443-456`), reached from the two row writers of the settings route
   (`update_dataset_locked` `:474`, `FileService.update_dataset_and_rename_folders` `file_service.py:927`). The bump is
   decided by `_vision_save_decision` / `_vision_change_decision` (`dataset_api_service.py:423-499`) and fires only when
   a V7 input changed AND the current generation holds exactly 0 points. Quantization on a non-empty collection never
   bumps. The route no longer drops an empty collection or wipes sparse vectors; the bump replaces both.
2. The register's 2026-11-26 claim "every writer of a vision collection holds the tenant lock" is FALSE in the lab. Five
   writer groups hold no tenant lock. Three are SAFE against every tenant-lock holder (the lock holders are excluded by
   the document run lease, or the operations commute). Two have a concrete interleaving: dataset/user delete (a document
   that arrives after the delete read its document list) and the two lease-free availability toggles (enrichment group
   write, same-doc re-index). All of these are pre-existing and none of them is caused by a generation.
3. Go writes no vision generation and no generation-bearing name today (Part C).

## PART A: prod as built (55f918263)

### A1. write_locked_dataset, bump conditions, quantization, drop/wipe

ROWS (callers of `write_locked_dataset`, non-test):

| Caller | Site | How it gets `bump_from` |
|---|---|---|
| `KnowledgebaseService.update_dataset_locked` | `knowledgebase_service.py:474` | `prepare(row, data)` returns `(data, refusal, bump_from)`; `bump_from` = `int(row.vision_generation)` read under `lock_dataset_for_update` (row `FOR UPDATE`) |
| `FileService.update_dataset_and_rename_folders` | `file_service.py:927` | same `prepare`, run after the tenant row lock and the dataset row lock and after every name/folder refusal |

Both writers are reached only from `update_dataset` (`dataset_api_service.py:1069`, `:1073`) through
`_save_then_submit_converge`. With `bump_from` None `write_locked_dataset` is a plain `update_by_id_in_transaction`.
With it, the UPDATE sets `vision_generation = vision_generation + 1 WHERE id=? AND vision_generation=<read>`; a row
count != 1 raises `GenerationMoved` -> rollback -> refusal (`knowledgebase_service.py:474-478`; file_service `:928-929`).
`scripts/verify_vision_rebase.sh:3017-3019,3311-3312` pin both call lines.

EXACT BUMP CONDITIONS (`_vision_change_decision`, `dataset_api_service.py:423-452`; `_vision_save_decision`
`:455-499`), evaluated in this order on the LOCKED row's config (the request is re-merged onto it by `config_builder`,
`:1035-1055`):

| Step | Condition | Result |
|---|---|---|
| 0 | no `parser_config` in the request, or `old_inputs == new_inputs`, or `_vision_off_change_is_inert` (vision off before and after, model and sparse unchanged: only quantization/stages differ) | `none`: no Qdrant read, no bump, no refusal |
| 0b | store has no `count_points_exact` (not Qdrant) | `none` |
| read | one exact count of the current generation's collection and one of the dataset's legacy points, in the 4-worker executor, one 10 s deadline; only a 404 is "absent"; timeout or error | refusal "could not be read ... Retry", nothing saved |
| 1 | V7 inputs = `enable`, FULL `vision_retrieval_id` (P-1), `quantization`, `(sparse mode, sparse model id)`, effective `stages` (`_vision_schema_inputs` `:371-381`) differ | proceeds, else step 0 |
| 2 | model changed and (current + legacy points) > 0 | refuse |
| 3 | S2/N-F: sparse (mode, model) changed, OLD mode != off, points > 0 | refuse (off -> on is allowed) |
| 4 | `current_points == 0` (legacy points do not count here) | `bump`, whatever V7 input changed, enable included; but `_dataset_parse_active` (a document RUNNING or SCHEDULE) -> refusal `_VISION_PARSE_ACTIVE` |
| 5 | stages old < 3 <= new, current points > 0, collection has no global vector | refuse |
| 6 | otherwise | `in_place`: no bump, no refusal |

The S2 refusal is step 3 (old sparse mode != off and any point, current or legacy). The point-count guards are steps
2-5. Correctness does not depend on `_dataset_parse_active` (a parse admitted between the count and the commit is
caught by the settle gate U8: its stamp != generation -> document FAIL; astra N1 in the ledger).

QUANTIZATION: it is a V7 input.
- Current generation empty (0 points): it is part of a bump (step 4), like any other input.
- Non-empty: `in_place`. Per RC-357 (invariant 292, `vision_quantization_converge.py`) the route writes NO store state
  under the row lock any more. After a committed save the writer's thread submits `submit_vision_converge(dataset_id)`
  (`_save_then_submit_converge` `:806-825`); `converge_vision_quantization` re-reads the row (autocommit), and when the
  row enables vision it brings the current generation's collection (if present) to the row's mode on `vision_dense` and
  `vision_late`, with a stall rule (UNCONVERGED/UNKNOWN end states reported in the response text,
  `_converge_response_text` `:835-865`). The route awaits it with a bounded deadline and never cancels it. The sweep
  script runs it too. So: no bump, converge in place, after commit. (The impl ledger's U9 "in-place quantization update
  under the row lock" deviation, `ledger:28`, is superseded by RC-357 at 55f918263.)

DROP / WIPE IN THE ROUTE: gone. `_apply_vision_store_changes`, `_reset_empty_vision_collection`,
`_vision_schema_settings`, `_vision_stage_change_refusal` removed (ledger U9); `grep` of the 55f918263 file finds no
`wipe` / `_reset_empty` / `delete_idx(vision...)` in the route. The only `delete_idx` left in the file is the TEXT index
drop in dataset delete (`:682`, text only). Vision collections are dropped only by `_drop_dataset_vision_collections`
(`:578-600`; listing + `owned_by` + `drop_vision_collection`, after `delete_dataset_rows` returned "deleted") and by
`scripts/sweep_vision_generations.py`. The sparse wipe is replaced by the bump (0 points: nothing to wipe; off -> on:
no sparse vectors exist).

EVIDENCE: files above at 55f918263; `rc267_step4_plan_20261129.md:47` ("The sparse wipe in the route: removed ...
Its replacement is the bump").

### A2. As-built vs plan (ledger vs plan, units U1-U13)

Sources: `rc267_step4_impl_ledger_20261130.md` (table `:18-33`, residuals `:35-100`), `rc267_step4_plan_20261129.md`
(units `:70-84`, decisions `:41-48`).

| Unit | Plan | As built (differs) |
|---|---|---|
| U1 | `IntegerField(default=0)`; ALTER in `migrate_db` + script | also `SQL("DEFAULT 0")` constraint, pure `int_column_not_null_default_zero_statements`, `migrate_db` logs critical on error; lab-MySQL DDL check done (ledger `:32`) |
| U2 | optional until U12 | as planned; `kb_id == ""` with a generation raises; parser bounds digit count before `int()` |
| U3 | a T1 read error "raises as any DB error" | T1: read gone/failed -> `queue_tasks` marks the document FAIL and inserts nothing (closes C-7, no fail-open reuse); T2 read before delete/begin2parse; T6 explicit 0 |
| U4 | case (d) falls through | as planned; adds `TaskService.receive_generation_state`, `settle_stalled_task(append=True)`, ACK for 1 or 0 rows |
| U5 | enrichment: compare before any text-index change and before GC | adds `generation_check` after EACH GROUP insert, before the text twin delete and member stamps; mismatch -> `_EnrichmentVisionGenerationChanged` -> -1, no GC, no version stamp (settle re-sweep re-queues); `task_vision_generation` shared helper refuses a task dict without an int stamp; `cleanup_partial_document_index(..., *, vision_generation)` on all 3 callers |
| U6 | carriers get `generation` | N9 re-reads strictly and takes sparse settings from one `get_vision_state` (sol F-G); N12 search map one select; N14 gone -> raise; async callers moved onto `thread_pool_exec`; 12 stub files updated |
| U7 | drops via the existing drop | NEW `QdrantConnection.list_collection_names` and `drop_vision_collection` (only 404 = gone, confirmed by a strict `collection_exists`) because `delete_idx`'s existence check swallowed errors (sol F-A); the sweep uses it too |
| U8 | gate on DONE transition | as planned, plus: `_computes_done` (8-cell pin), periodic path logs 1213/1205 and retries next cycle, `immediate` path wraps the gate in `retry_db_operation` and raises `SettleGateLockError` for VIRTUAL; `_fail_stale_generation` FAIL write conditional on the run read; residual: a re-parse between the gate and the stale-FAIL write/purge (RC-331 class) |
| U9 | one count per collection; quantization stays in place; guard = exact count; remove F-SET-17 reset, stage reset, sparse wipe | counts submitted as TWO parallel futures, one deadline; adds `_dataset_parse_active` refusal of a bump, `_vision_off_change_is_inert` (sol r2 R2-2), "vision off before and after = none" (F-C); PageRank doc-store write moved after the save with write-back on failure (F-E, R2-1); on the rename path the decision runs after the name/folder refusals (F-F); `count_points_exact` one call, only 404 -> 0; in-place quantization under the row lock (ledger deviation, later superseded by RC-357, see A1); R2-5 recorded: the rename path's deadlock retry re-runs `prepare` |
| U10 | scripts | adds `KnowledgebaseService.current_vision_collections` for the 3 enumerators; `_ensure_target` refuses instead of dropping; `not_the_datasets_current_generation` in `FAILURES` (F-B); legacy collection own non-failure reason; `--collection` of an old generation refused in frames/page-size backfills (F-I); `audit_vision_image_refs --requeue` reads generation first (F-H, R2-3); migration `still_current` before creating a target (R2-4) |
| U11 | as planned | as planned (`/documents/ingest` accepts `run` RUNNING/CANCEL only; R3/R4/R5 write only their keys) |
| U12 | activation | as planned; golden v2 `rules.open = []`, 2 decided rules, rows R4/R5 (`kb_id=""`) |
| U13 | records | gate block 291, invariant 291 in the rebase prompt, reviews: astra r1 SHIP (2 notes), sol r1 SHIP WITH FIXES (F-A..F-I), sol r2 SHIP WITH FIXES (R2-1..R2-4, cap reached) |
| not in plan | "MySQL checks" row | NEW: lab MySQL 8.4.5 EXPLAIN (PK equality, no gap locks) and DDL checks, read-only plus a temporary table (`ledger:32`) |
| deploy | stop container -> merge -> start (plan `:116-124`) | not in the ledger (no deploy step recorded) |

Recorded residuals as built (ledger `:35-100`): N1 (a parse admitted between the save's count and its commit can write
into G while the bump moves to G+1; that document cannot end DONE, its points in G are orphans until the sweep; closing
it would need a dataset-row lock on parse admission, not taken); RC-334; RC-331 class on the FAIL path; the R2-1/R2-2
fixes had no further review; live two-writer MySQL/Qdrant concurrency not run.

## PART B: lab, per writer outside the tenant lock

Lock facts (code):
- Tenant index lock = Kvrocks slotted lock `forkindex_ragflow_<tenant>` (`forkrun/sidecar.go:117`). Index calls hold it
  shared on a ready collection (multi-slot), exclusive otherwise (`holdTenant` `sidecar.go:391-423`); enrichment, the
  visual-graph build and the settings route hold it exclusive (`sidecar.go:108-113`;
  `fork_vision_settings.go:268`).
- Document run lease = Kvrocks lock `forkrun_<doc_id>` (`forkrun/lease.go:35-46`), held by the index run
  (`fork_document.go:333`), every enrichment run, marker and sweep (`fork_enrichment.go:117,285`,
  `enrichment_marker.go:151`), and every purge/guard (`purge.go:404`, `fork_document.go:434`).
- Settings route: refuses while an ingestion task is active, twice, once before and once under the lock
  (`refuseActiveForkRuns`, `fork_vision_settings.go:245-257,268-275`). Its vision steps act on the per-dataset
  collection `ragflow_<t>_<kb>_vision` and the legacy one: drop of an EMPTY collection (exact count 0 and
  `chunk_num == 0`), in-place quantization, sparse wipe by `vectors/delete` filtered by `kb_id` (`storage.go:390-410`),
  all under the lock; then `applyInTx` commits `state.Generation++` (`:514-540`).
- Index/enrich/vg writers in the lab only ever write the gen-0 name (`runner.go:1017`, `enrich.go:201`,
  `visiongateway.go:57`).

### B1. Dataset delete drop (`service/dataset/crud.go:602`, `forkrun.DropDatasetVision` -> `qdrant.DropDatasetVision`)

- Writes: DELETE of the per-dataset collection `ragflow_<t>_<kb>_vision` if it exists (`vision.go:231-246`), then
  scroll + `points/delete?wait=true` by `kb_id` on the legacy collection (`vision_lifecycle.go:105-117`).
- Holds: the run lease of every document of the dataset, taken before anything is changed (`GuardForkDocuments`,
  `crud.go:540-548`, `purge.go:373-421`) and held to the end; the visual-graph purge token is bumped under the fence
  BEFORE the drop (`crud.go:557-567`). No tenant lock. The row transaction (folders, documents, knowledgebase row) comes
  AFTER the drop (`crud.go:650`); the drop is not re-checked against a late document.
- Against the tenant-lock holders, same dataset:
  - settings route: it either plans a drop of the same empty collection (our drop sees "absent", returns nil), or runs
    quantize/wipe against a collection that vanishes (Qdrant error -> the route refuses, "retry"), or commits
    `Generation++` for a dataset that is deleted next (harmless). A delete that finds a 404 on its DELETE returns an
    error (loud, retry). Commuting or loud.
  - index/enrichment/purge of an EXISTING document: excluded by that document's run lease (the delete holds all of
    them); enrichment group points carry the document's `doc_id` (`forkindex/enrichment.go:204`) and run under the same
    lease. VG: purge token bumped first (VG writes the text collection, reads vision: `forkindex/visualgraph.go:187`).
  - other datasets of the tenant (index writers hold the tenant lock): the drop names only this dataset's collection;
    the legacy filter is `kb_id = <this dataset>`; disjoint.
- Interleaving that goes wrong (UNSAFE, narrow): a document created AFTER `deleteDataset` read its document list
  (`crud.go:524-528`) has no lease. If its parse runs (index writer under the tenant lock, shared) and the drop lands
  after the run's last vision upsert and before its DONE, the document ends DONE with its vision points gone and no
  error. The delete's row transaction then finds the document (`ErrDatasetChanged`, `crud.go:668-676`) and refuses, so
  the dataset survives with the collection dropped. A drop landing mid-run makes the later upserts fail (loud). The
  late document is the only trigger; its window is the whole delete (object removal loops in between). Prod closed
  this by dropping AFTER the row delete returned "deleted" (U7) and by a document re-check before the text-index drop
  (`dataset_api_service.py:670-672`).
- VERDICT: SAFE for every existing document and every other dataset; UNSAFE for a late document (narrow).

### B2. User delete (`admin/user_delete.go:455` owned datasets, `:471` datasets in another tenant)

- Writes: the same `DropDatasetVision` (collection drop + legacy points by `kb_id`) for each of the user's datasets.
- Holds: run leases of all the user's fork-profile documents (`guardForkDocuments` -> `HoldGuard`,
  `user_delete.go:515-557`), no tenant lock; the rows are removed in a transaction later.
- Interleaving: identical to B1 per dataset. In addition the user's tenant is being removed, so a tenant-lock holder
  that survives is another user's dataset in the same tenant (a team dataset): the drops name only the deleted
  datasets' collections and `kb_id` filters. Disjoint.
- VERDICT: SAFE for existing documents and other datasets; UNSAFE for a late document, same narrow window as B1 (the
  window is longer: many datasets, buckets and chunk stores are dropped between the document read and the drops).
  Note `:471` also drops vision for datasets in a tenant the user does not own, with the same guard.

### B3. Document purge (`forkrun/purge.go:129` `DeleteVisionDocumentPoints`; callers `fork_document.go:434` sweep and `:450` `PurgeDocument`; also the reset path of the fork PATCH and the dataset-delete guard)

- Writes: delete points by `(kb_id, doc_id)` from the per-dataset collection and by `doc_id` from the legacy collection
  (`vision_lifecycle.go:116-137`); reads image ids first (`:140-185`).
- Holds: the document's run lease (all callers) and bumps the VG purge token under the fence first
  (`purge.go:105-107`). No tenant lock.
- Against the tenant-lock holders:
  - index run of the same document: excluded by the lease; of another document: disjoint filter.
  - enrichment group writer: its points carry this document's `doc_id` and the run holds this document's lease
    (`fork_enrichment.go:117`): mutually exclusive.
  - VG build: the token bump makes its next mutation refuse; it writes the text collection.
  - settings route: the route only drops a collection it counted empty (nothing left to purge), wipes sparse vectors by
    filter, or sets quantization; a point delete commutes with all three (`vectors/delete` is filter based,
    `storage.go:405`, not a read-modify-write). A stale "non-empty" count at the route is conservative (no drop).
- VERDICT: SAFE (run lease excludes same-document writers; the rest is disjoint or commutes).
  Caveat for a generation design: the gen-0 name is hard-coded (`vision_lifecycle.go:14`); after a name bump this purge
  would see an absent collection, skip silently and leave the document's points in gN searchable.

### B4. Availability toggles (`document/document_dataset_update.go:146` batch toggle, `:217` revert; `document/document_parse.go:1019` single toggle; `document/fork_document_update.go:203-210` PATCH `enabled`)

- Writes: `points/payload?wait=true` setting `available_int` on the per-dataset points of `(kb_id, doc_id)` and the
  legacy points of `doc_id`, only when `chunk_num > 0`, only on existing collections (`vision_lifecycle.go:200-232`).
  The revert restores it on failure (`:217`).
- Holds: nothing at `:146`, `:217`, `:1019`. At `fork_document_update.go:203-210` the write runs under the reset's run
  lease (`effects.guard.Context`), so only that path is lease-excluded.
- Against the tenant-lock holders:
  - settings route: payload set vs drop of an empty collection (nothing to set), vs sparse wipe or quantization
    (commute): SAFE.
  - index run of another document / other datasets: disjoint filter: SAFE.
  - enrichment group writer of the SAME document: the group points are forced `available_int = 1`
    (`forkindex/enrichment.go:216`) and the loader reads only `available_int = 1` members
    (`artifact_enrichment.py:167,1628`). A lease-free toggle that disables the document between the loader's read and
    the group insert leaves the new group points available on a disabled document, because the toggle's filter ran
    before they existed. UNSAFE (wrong availability, until the next toggle).
  - index re-run of the SAME document: the toggle has no lease; a status flip racing a run's final upserts can leave
    points with the other availability. UNKNOWN (depends on where the sidecar reads the document status; not traced).
- VERDICT: `:146/:217/:1019`: UNSAFE against the enrichment group writer (and UNKNOWN against a same-document
  re-index); `fork_document_update.go:203-210`: SAFE (reset lease). Not caused by, and not fixed by, a generation. If a
  name bump is adopted the toggle also needs the generation or it skips an absent gen-0 name silently.

### B5. Lab-data importer (`forkquery/labdata/importer.go:1089,1102,1140,1339`)

- Writes: `CreateCollection` + payload indexes (`:1089`, `:1102`), `Upsert` of exported points (`:1140`), and on
  rollback `DeleteCollection` of the journaled names (`:1339`). Names come from the manifest, never derived
  (`:971,993`).
- Holds: no lock, but the order and the preconditions are the fence: `assertAbsent` (ModeImport) requires that no row,
  no collection and no bucket of the manifest exists (`:923-962`), including the tenant, user and knowledgebase rows,
  and `writeCollection` refuses an existing collection the journal did not begin (`:1065-1085`). Collections and points
  are written BEFORE the SQL rows (`:966-1008`), so while it writes there is no dataset row, hence no route, task or
  lease that can target it.
- Interleaving: a tenant-lock holder needs a dataset that exists; before `writeSQL` none exists. After it the importer
  writes no vision collection (resume skips what the journal marks done, after checking presence). Rollback runs
  `assertNoLabWork` (tasks, run logs, documents, extra datasets of the imported tenant, `:1371-1416`) and then deletes;
  a lab write that lands between that check and `DeleteCollection` (a settings change, an enrichment) is not fenced and
  would fail loudly or be deleted with the dataset. It is an offline operator tool whose runbook says to stop work first.
- VERDICT: forward import SAFE (target absent by construction); rollback UNKNOWN-but-operator-fenced (check-then-delete
  gap, no lock). Separate pre-existing items for a bump: the export builds the gen-0 name (`selection.go:27`), and
  `mapKnowledgebase` fails on an unmapped `vision_generation` column at import (`columns.go:168-179`), both already in
  ENUMERATION section 2.

### B summary table

| Writer | Lock/lease held | Interleaves with tenant-lock holder? | VERDICT |
|---|---|---|---|
| B1 dataset delete drop | all docs' run leases + VG token; no tenant lock | only through a document created after the list read | SAFE (existing docs, other datasets) / UNSAFE (late document, narrow) |
| B2 user delete drops | all user docs' run leases; no tenant lock | same, wider window | SAFE / UNSAFE (late document) |
| B3 document purge | doc run lease + VG token | no: lease excludes same-doc, rest disjoint/commutes | SAFE |
| B4 toggles (`:146`,`:217`,`:1019`) | none | enrichment group insert (stale availability); same-doc re-index UNKNOWN | UNSAFE / UNKNOWN |
| B4 toggle under reset lease (`fork_document_update.go:203-210`) | doc run lease | no | SAFE |
| B5 lab-data import | none; absent target + collections-before-rows | not possible before SQL phase | SAFE (import) / UNKNOWN (rollback gap) |

Consequence for the register claim: replace "every writer of a vision collection holds the tenant lock" with "index,
enrichment, visual-graph and the settings route hold it; delete, purge, toggles and the importer are fenced by run
leases, the purge token or target absence, and have the two gaps above".

## PART C: does Go write a vision generation or change the collection name?

VERDICT: no.
- `grep -rniE "vision_generation|visionGeneration" --include=*.go internal cmd`: no match. `vision_sidecar`, `internal/entity`
  and `internal/dao` also have no `vision_generation`.
- Every Go name builder yields the gen-0 name only: `qdrant.VisionCollectionNames` (`vision_lifecycle.go:10-15`),
  `legacyCollectionName` (`:18-23`), `DropVisionCollection` (`vision.go:232`), `forkrun/runner.go:1017`,
  `forkrun/enrich.go:201`, `forkindex/visiongateway.go:57` (exact match), `forkindex/enrichment.go:170`,
  `forkindex/visualgraph.go:187`, `forkquery/registry.go:243-247`, `forkquery/labdata/selection.go:27`. No `_g%d`/`_g`
  suffix exists in `internal/engine/qdrant/*.go`. `grep Generation internal/engine/qdrant` is empty.
- The `Generation` identifiers in forkindex/forkrun are the parse generation (`pipeline_log_id`,
  `forkindex/enrichment.go:35-63,139,486`) and the settings generation (`state.Generation`,
  `fork_vision_settings.go:514-540`, `ErrSettingsChanged` `sidecar.go:122`); neither enters a collection name.
- `codegraph callers VisionCollectionNames`: 6 callers, all in `internal/engine/qdrant/vision_lifecycle.go` (purge image
  ids `:156`, delete points `:125`, toggle `:210`), `fork_vision_settings.go:369` (`planForkVisionSteps`) and two tests.

## Impact checked

- `codegraph callers VisionCollectionNames` (6 callers, listed above); `codegraph`-index run only for this symbol.
- Callers of `DropDatasetVision` by grep: `crud.go:602`, `user_delete.go:455,471`, `purge.go:293-301` (the wrapper),
  `vision_lifecycle.go:195`. Callers of `SetVisionDocAvailability`: the four toggle sites in B4 plus the wrapper
  `purge.go:278`. Callers of `HoldRunLease`: `purge.go:404`, `fork_enrichment.go:117,285`, `fork_document.go:333,434`,
  `enrichment_marker.go:151`. Callers of `forkSettingsLock`/`IndexLockKey`: `fork_vision_settings.go:268`,
  `sidecar.go:391` only (so no vision-collection writer other than the index call and the routes listed takes it).
- Prod: `git grep write_locked_dataset|update_dataset_locked|update_dataset_and_rename_folders 55f918263`: the two
  production call sites plus gate lines. Serena `find_referencing_symbols` was not used (no callback/method-value site
  was in question). Not verified: live behavior (no run), the sidecar's availability source for B4's re-index case, and
  whether index-run start admission refuses a document of a dataset under delete (none found in the read paths).
