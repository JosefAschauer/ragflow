# RC-120: a document PATCH whose reset fails must be completable by a retry (design v2, 2026-11-06)

Register entry: `docs/develop/production_bug_register.md` RC-120 (meta_fields loss: RC-121). Lab code: worktree
`/home/jo/rf/ragflow_go-rc120` at `a1a5cb2c5` (branch `fix/rc120-reset-retry`). Fork: `/home/jo/rf/ragflow_p1` at
`dc0f8ec53`, read-only. Design only; no code, no lab writes. v2 folds in review r1 (`review_rc120_design_r1.md`,
`8958ccb95`): F1 prod lock-and-check over every post-reset write, F2 repair selector, F3 one executor, F4 P2's
purger, F5 the M + parser_config cell, F6 the comment list, F7 the re-vendor harness edits.

**Runtime path.** Only Go serves the fork-profile PATCH: `handler/document.go:1650-1656` → `UpdateForkDocument`.
The sidecar's `canonical_validate.py` runs the vendored `update_document` only up to `UpdateDocumentReq(**req)`
(`canonical_validate.py:58-66`; VALIDATE.md: "reads no store and writes nothing"). Parity is about the prod steps
(§5) only; the vendored route matters for the golden (§4) and the re-vendor (§5.5).

## 1. Enumeration

**Fork PATCH, `api/apps/restful_apis/document_api.py` (`update_document`).** Reads: `old_parser_config` :318.
Triggers against the stored row: `document_ocr_override_changed` :338, template group :343; `reparse_needed`
:346-351. Refusals before the first write: validation :303-309, `reparse_blocked` :352, RC-59 stop :356. Writes
before the reset, in order: W1 meta_fields :361-367 (`update_document_metadata`, doc-meta row `{"id": doc_id}` in
`ragflow_doc_meta_<tenant>`); W2 name :370; W3 parser_config :377 (`update_parser_config`,
`document_service.py:1423`, `@DB.connection_context()`, merge :1437-1454, write :1455); enrichment trigger :385
only when no reset. Reset calls: pipeline :390; `update_chunk_method` :394 (`document_api_service.py:106-116`
reset, then :117-123 the method-defaults write, a planner-read write too); same-method config reset :400; config
reset :403. `enabled` :408.

**Fork reset, `document_api_service.py` `reset_document_for_reparse` :140.** R0 `reparse_blocked` :157 (the
route's :352 again); R1 **row write** :172 (`run=UNSTART`, progress 0, **parser_id/pipeline_id** :166-169); R2
counters :181 (idempotent, `document_counter_service.py:40-42`); R3 text chunks :186; R4 vision points :191,
`raise_on_error=True` (**fallible**); R5 metadata :199-200 (**fallible**; the row W1 wrote); R6 chunk images :204,
best effort. Every fallible step follows every destructive one and the planner-read row write.

**Fork parse start, `document_api.py` `_run_sync` :1601.** Unlocked snapshot `doc` :1622; the active-parse check
:1627-1631; `update_by_id(run=RUNNING, progress 0)` :1669; `delete` cleanup :1670-1672 (any run state); dispatch
from the snapshot `doc.to_dict()` :1683 (`queue_tasks` splits pages by `doc["parser_id"]`/`parser_config`,
`task_service.py:657-672`); the executor re-reads `Document.parser_id`/`parser_config` at execution (`get_task`,
`task_service.py:297-299`).

**Lab PATCH, `internal/service/document/fork_document_update.go` `UpdateForkDocument` :74.** Reads: fork row :102,
task :111, plan :131. Refusals before the first write: validator :79-84, ownership :86-100, plan refusal :135,
pipeline :138, `Precheck` :155 → `CheckReset` :280 (run lease :285 held to the PATCH's end :148, prior parse :296,
admission :311), `checkRename` :168. Writes: W1 meta_fields :181 (`replaceDocumentMetadata`, engine metadata row
`id=docID`, `document_metadata.go:68`); W2 rename :186; `plan.Execute` :190 (`forksettings/document.go:368`, steps
in plan order): W3 `WriteParserConfig` :452 (fork row merge + `MarkEnrichmentDue` :459) then **Reset** :375.
**Lab reset, `forkPatchEffects.Reset` :375:** L1 `recheckWritten` :381 (re-admission, no write); L2 `Purge` :384 →
`PurgeDocument` `forkrun/purge.go:72`: reads :76-107, **fence bump** :109 (`BumpPurgeTokenUnderFence` :166; refusal
`ErrLeaseUnavailable` :184-185 before any write; the bump :191 is the first write and leaves a purge-open row the
sweep finishes, `ingestion/service/fork_document.go:370-387`, under the run lease), objects :112, text :117-121,
vision :122-126, detach :127-131, metadata :132-140 (W1's row), ledger tx :145-154 (task types `""`,
`artifact_enrichment`, `visual_graph_purging`; W3's `artifact_enrichment_backfill` marker is not purged, today or
after); L3 `resetForkDocument` :419: `resetDocumentTasks` :420 (fails closed on RUNNING/STOPPING), one row tx
:429-443 (progress, **parser_id/pipeline_id**, counters). The lab already writes the planner-read columns last.

**Lab parse start and run.** `IngestDocuments` (`document_ingest.go`) takes no lease: it queues. The ingestor takes
the document's run lease before it runs anything (`ingestion_service.go:584` `leaseForkRun` →
`fork_document.go:280` `HoldRunLease`, before `TransitionTaskToRunning` :595); the task context is built on the
lease context (:648 `runCtx`), the document row is loaded under it (`LoadFromIngestionTask`, :1283, then
`runForkDocument` → `runner.Run` with that row, `fork_document.go:230`) and the runner reads the fork config under
it too (`forkrun/runner.go:265` `Store.DocumentConfig` inside `Run` :234). A task queued during the PATCH is
superseded by `resetDocumentTasks` or runs after the lease is released, reading the post-PATCH row and config.
**The lab has no mixed-state race**: row and config are both read after the lease is held (the F4 window is
prod-only).

**Lab planning, `internal/forksettings/document.go`.** Triggers :500 (`ocr_override`), :502 (template group); steps:
write+trigger :506-507, `configReset` :509, pipeline reset :519, method steps :524 → `chunkMethodSteps` :562 (reset
:566/:569, then the defaults write :578 only without a submitted parser_config), same-method reset :533, config
reset :538. Today M **with** a submitted parser_config is write-first (:506 then :527); M without one is reset-first.

**Register corrections / candidates.** (i) RC-120's "method switch or `pipeline_id` ... do converge" is wrong for
prod: R1 writes `parser_id` before R4/R5, so a retry sees `parser_id == chunk_method`, `pipeline_id == ""` and
`reparse_needed` False (:348); only `"pipeline_id" in req` (:347) always re-plans. (ii) RC-121: W1 then R5 (prod) /
W1 then `purge.go:137` (lab) lose a PATCH's meta_fields on the same store row; the rule fixes it. (iii) Pre-existing
and outside RC-120 (register candidate): the `_run_sync` unlocked snapshot TOCTOU, `document_api.py:1622` read →
`:1669` RUNNING stamp → `:1683` dispatch from the snapshot while the executor re-reads the row
(`task_service.py:297-299`). A settings write committed between :1622 and :1669 (any writer, the PATCH's locked
transaction included, since the row still says UNSTART at that moment) yields tasks split from the old snapshot and
executed with the new config/parser. No lock on the PATCH side can order a parse whose read preceded it; the fix
belongs in `_run_sync` (lock the row across the check and the RUNNING stamp, dispatch from the locked read). The
same pre-existing class on the PATCH side: a parse that stamps RUNNING (:1669) after the route's unlocked `doc`
read (:290-300) and before R1 is clobbered by R1's unconditional `update_by_id(run=UNSTART)` (:172); the
`reparse_blocked` at :352/:157 judged the stale snapshot. Identical today and after this design (the locked check
comes later and sees UNSTART). **Optional hardening, a decision for the coordinator, not in this design's scope:**
make R1 a lock-and-check too (same `for_update` idiom; refuse when `fresh.run` is RUNNING or SCHEDULE), which
closes the PATCH side of the window; the `_run_sync` side stays (iii).

## 2. State table

Shapes: C config-triggered (`ocr_override`/template group, incl. same-method), M method switch (with or without
parser_config), P `pipeline_id` (lab: empty only, :138), +meta any reset with `meta_fields`. Failure points: F1
refusal before the first write; F2 after the config write, before the reset's first destructive step; F3 inside the
reset after the destructive steps (prod R4/R5; lab engine error after the bump, `resetDocumentTasks`, row tx); F4
(prod only) a parse starts during the reset. "Stuck" = success answered with the document not reset (stale vision
points and/or metadata, chunk images kept).

| Side | Shape | Failure | Today: after attempt 1 → retry | Proposed: after attempt 1 → retry |
|---|---|---|---|---|
| both | C, M, P | none | reset, new settings | unchanged |
| both | C, M, P | F1 | nothing written → retried as is (RC-59) | unchanged; **lab fence refusal joins F1** |
| prod | C | F3 | UNSTART, 0 chunks, counters released, **config new** → no trigger, 200, **stuck** | UNSTART, 0 chunks, **config old** → trigger fires, reset re-runs (idempotent), locked write → **converged** |
| prod | M | F3 | UNSTART, **parser_id new**, config new → `reparse_needed` False, **stuck** (correction i) | UNSTART, **parser_id old, config old** → re-planned → **converged** |
| prod | P | F3 | UNSTART, pipeline new → re-plans → converged | converged |
| prod | C, M, P | F4, parse stamps RUNNING (:1669) **between R1 and the locked write** | parse reads the new config/parser (written before R1); the reset's deletes race its first writes | locked write sees `run != UNSTART` → PATCH error "a parse started during the reset; stop it and retry"; the parse ran the old settings, consistent with the row; retry: `reparse_blocked` while RUNNING, then re-planned (config/parser still old) → **converged** |
| prod | C, M, P | F4, parse stamps RUNNING between the route's `doc` read (:290-300) and R1 | R1's unconditional `update_by_id(run=UNSTART)` :172 clobbers the stamp; the reset proceeds under a running parse | **unchanged** (pre-existing, outside RC-120; see (iii) and the optional hardening) |
| prod | C, M, P | F4, parse snapshot :1622 before the locked write, stamp :1669 after it | pre-existing TOCTOU (iii) | unchanged: PATCH 200 with the new settings; tasks split from the old snapshot, executed with the new settings (register candidate, not RC-120) |
| lab | C | F2 (fence, `purge.go:184`) | doc untouched, **config new** → no reset planned, 200, **stuck** | refused before any write → retried as is → **converged** |
| lab | C | F3 | config new, purge partial (sweep finishes the output, counters zeroed, task row kept) → no reset, **stuck** | config old → re-planned → re-purge (idempotent), row → **converged** |
| lab | M + parser_config | F2/F3 | config new, row old → re-planned → converged (fence pin 5) | converged; steps become **[Reset, Write]** (F5) |
| lab | M without parser_config | F2/F3 | reset first, then the defaults write; converged | unchanged |
| lab | P (empty) | F2/F3 | always re-planned → converged | converged |
| both | +meta | none | meta written (W1) then deleted (R5 / `purge.go:137`): **lost** (RC-121) | meta written after the reset: **kept** |

## 3. The rule

**Every write a retry's planner reads (`parser_config`, and in prod `parser_id`/`pipeline_id`) and the meta_fields
write come after every fallible step of the reset; in prod they are one locked transaction that checks the row is
still `UNSTART`.** Candidate (a). Rejected: (b) needs a pending-reset column on both ORMs of the shared schema or a
marker key inside `parser_config` that leaks into the parsers and the API round trip (RC-119 class); (c) has nothing
to compare against: no side stores the parsed configuration.

**Lab.** One ordered executor: `planDocumentPatch` appends the config write (and the trigger) after the reset
steps for every shape; `DocumentPlan.Execute` runs Precheck, then the steps **in plan order**, and calls a new
`DocumentEffects.BeforeWrites()` once, immediately before the first write step (after the last step when the plan
has no write step). `forkPatchEffects.BeforeWrites` does the meta_fields and rename writes (moved out of the route,
:178-188); the golden recorder's is a no-op that records nothing. The route calls `plan.Execute` only, so the plan
order is the single source of truth and P4 guards the route (F3). Lease, purge, task and row steps are unchanged;
`recheckWritten` already folds `e.writes[e.written:]` (`written == 0`, all of them). `checkRename` :168 stays before
the resets (after the purge `DocumentChunksIndexed` answers false; its refusal must precede the first write), so the
rename after a reset is SQL-only in practice. Implementer notes: `applyDocumentRename` with `sqlOnly=false` on a
purged document (`checkRename` answers `(false, nil)` at `document_dataset_update.go:880`/`:889` for engines that
cannot report chunks) must not error on zero chunks: verify; prod `merge_parser_config` keeps `update_parser_config`'s
`:1430` early return (`not config and not remove_keys`).

**Prod.** Two moves, one transaction. (1) The reparse block (:388-404) runs right after the RC-59 stop (:356),
before W1-W3. (2) `reset_document_for_reparse(doc, tenant_id, parser_id=None, pipeline_id=None, parser_config=None,
remove_keys=None)`: R1 keeps `run=UNSTART`/progress first (a failure must stay visible as "unparsed"; a `DONE` with 0
chunks and released counters would hide it; and today's order keeps the diff to the planner fields); R2-R5
unchanged; then **one `DB.atomic()` that locks the row `FOR UPDATE`, checks `run == UNSTART`, and writes every
planner-read field in one UPDATE**: `parser_id`/`pipeline_id` when given, and `parser_config` merged over the
locked row's config by `update_parser_config`'s pure part (dfs merge :1437-1447, the F-SET-13 raptor rule
:1451-1452, `remove_keys` :1453-1454, extracted into a plain function: `update_parser_config` is
`@DB.connection_context()` and cannot run inside the transaction, `document_counter_service.py:46-50`). **Every
caller that resets passes the config write it would otherwise make afterwards** (the route's :377 for the C/P/M
shapes; `update_chunk_method`'s defaults :117-122 computed before its reset call and passed in); :377/:385 and :123
remain only for the shapes that do not reset. Zero planner fields (a reset with nothing to write) still runs the
lock-and-check. The check fails with `get_error_data_result("Document <id>: a parse started during the reset;
stop it and retry.")`; the parse that started ran the old settings, consistent with the row; a retry is refused by
`reparse_blocked` while the parse runs and re-plans afterwards (config, parser and pipeline are still old) →
converges. Lock-and-check, not `WHERE run = UNSTART` plus affected rows: peewee's `execute()` on MySQL returns
changed rows, so a P-shape re-write of the stored `pipeline_id` would look like a started parse
(`document_counter_service.py:60-64`). The deviation from the brief's "keep M and P unchanged" is deliberate: their
*planning* is unchanged on both sides (`chunkMethodSteps` untouched), but correction (i) shows prod's M does not
converge today and only the write order inside the reset fixes it. RC-59's stop stays before the first write;
RC-67's trigger still fires only when no reset.

**Failure state (both).** The document is reset (lab: run derived UNSTART, purge done; prod: UNSTART, chunks and
counters gone) with the **old** config, parser and pipeline, and the client holds an error. A retry re-plans the
same reset (every step idempotent: prod R2-R5; lab purge, task reset, counter release `document_parse.go:590-591`)
and lands the settings. Lab fence refusal: nothing changed (the purge's reads are read-only; the bump is refused
before it; bump-pending is taken back, `purge.go:170-175`). Lab purge failure after the bump: purge-open row, the
sweep finishes the output under the lease, the retry's purge repeats; config unwritten → re-planned. Prod F4: the
PATCH's error above; the remaining prod risk is (iii), pre-existing. RC-59's "a refused PATCH can be retried as is"
holds for every refusal and now for the fence; failures after the destructive steps are errors whose retry
converges.

**Doc comments that become false (F6), all to be rewritten with the change.** Lab: `fork_document_update.go:64-72`
(`UpdateForkDocument` header: "then meta_fields, the rename, the config path (write, enrichment trigger, reset)"),
`:324-331` (`recheckWritten`: "the config is written, nothing is purged"), `:368-374` (`Reset`: "A failure here
comes after the PATCH's writes"); `forksettings/document.go:305` (`Step`: "in the fork's order"), `:317-321`
(`DocumentPlan`: "and only then writes meta_fields and the name and runs Execute"), `:366-367` (`Execute`: "the
steps in the fork's order"), `:389-397` (`PlanDocumentPatch`: "in its order ... write, enrichment trigger) and the
reparse block"). Fence branch (`/home/jo/rf/ragflow_go-fencetests`, `fork_reset_test.go:274-283`): pin 5's comment
("after the config write landed", "Only this method-switch shape converges ... never retried (register RC-120)").
Prod: `document_api.py:382-384` ("Not when this PATCH resets the document below: the doc is still DONE here" — the
reset now runs above; the `if not reparse_needed` rule itself stays), `document_api_service.py:142-155`
(`reset_document_for_reparse` docstring: say the planner-read fields are written last, under the lock), the
register's RC-120 sentence (correction i).

## 4. Pins (lab, `internal/service/document`, fixture `forkPatchFixture` + `useHeldVGFence`)

| Pin | Shape and assertion | Mutation that must fail it |
|---|---|---|
| P1 `TestForkPatchConfigResetRefusedOnceThenRetryEndsReset` | `forkResetBody` on row `{"chunk_token_num":7}`, fence held: 102 with `ErrLeaseUnavailable`, row **unchanged**, doc untouched (ChunkNum 10, Progress 1, 1 task), fence raised/lowered 1/1, no lease. Fence freed, same body: success, doc reset (0 chunks, Progress 0, 0 tasks), KB counters 0, row holds `ocr_override.scan_policy=force`, fence 2/2 | M1: the plan puts the config write before the reset steps; through the one executor that is the route running the writes before the resets (there is no second path) → attempt 1 stores the override, attempt 2 plans no reset |
| P2 `TestForkPatchMetaFieldsSurviveTheReset` | `{"meta_fields":{"a":"b"},"parser_config":{"ocr_override":{"scan_policy":"force"}}}`: after the PATCH the metadata read is `{"a":"b"}`. The fixture's purger (`document_reparse_test.go:97-113` records only) must delete `{"id": docID}` from the same metadata fake the route writes (or P2 runs `EnginePurger` over it); the implementer confirms M2 turns it red (F4) | M2: `BeforeWrites` called before the resets → metadata empty |
| P3 `TestForkPatchConfigWriteFailureAfterTheResetConverges` | a GORM callback fails the first UPDATE of `fork_document_config` (the `locktest` idiom): attempt 1 errors with the doc reset and the row at `{"chunk_token_num":7}`; attempt 2 succeeds, row has the override, purger called twice, no error from the zero-counter release | M3: `resetForkDocument` errors on ChunkNum 0 → attempt 2 fails |
| P4 `forksettings` `TestPlanOrdersTheResetBeforeTheConfigWrite` | C: `[Reset, Write]`; P + parser_config: `[Reset{Pipeline}, Write]`; **M + parser_config: `[Reset{Parser}, Write]`** (F5); same-method + C on a pipeline doc: `[Reset{Pipeline}, Reset, Write]`; M without parser_config unchanged `[Reset{Parser}, Write(defaults)]`; no-reset shapes unchanged (`ports_test.go:210` keeps `Steps[0]==StepWriteConfig`) | M1 |
| P5 `forksettings` `TestExecuteCallsBeforeWritesAfterTheLastReset` | a recorder: `BeforeWrites` is called exactly once, after every reset step and before the first write step; with no write step, last; with no reset step, first | M2 |
| Pin 5 of the fence branch (`TestForkPatchResetFenceRefusalThenRetryConverges`, `fork_reset_test.go:294-296`) | flip: after the refused attempt the row is `{"chunk_token_num":7}` ("nothing was written"), not `:9` (M + parser_config adds no defaults write); every other assertion holds; its comment per F6 | — |

Golden: the `document PATCH config path` cases that record `[reparse_blocked, update_parser_config,
reset_document_for_reparse]` (28 of 122 by a scan of the committed JSON; the implementer takes the count from the
rule's actual delta). Declare an RC-120 rule in `gen_fork_settings_golden.py` `DEVIATIONS` (:40-43, precedent
F-SET-1/10/11/12/13; `lab_output` asserted by Go, `golden_test.go:225-228`) that swaps the write and the reset calls
for those cases; regenerate on the host (the Python test reproduces the committed JSON there, review r1). The
deviation disappears at the re-vendor (§5.5). Verification: `bash build.sh --test ./internal/service/document/...
./internal/forksettings/...`, then `python3 -B vision_sidecar/test_fork_settings_golden.py`. Nothing live is touched.

## 5. Prod fix steps (fork, for the prod session; needs the operator's OK)

1. `api/apps/restful_apis/document_api.py`: move the reparse block :388-404 to directly after the RC-59 stop
   :356-357, before `if "meta_fields" in req:` :361. Each reset call passes `parser_config=req["parser_config"],
   remove_keys=parser_config_remove_keys` when the parser_config block ran (`update_chunk_method` passes
   `req.get("parser_config")` or the defaults it computes at :117-122). The config write :377 and trigger :385 run
   only `if not reparse_needed`; `update_chunk_method`'s :123 only when it did not reset. Rewrite the comment
   :382-384.
2. `api/apps/services/document_api_service.py` `reset_document_for_reparse`: delete :166-169; after :199-200 and
   before :204 insert the final transaction:
   ```python
   fields = {k: v for k, v in (("parser_id", parser_id), ("pipeline_id", pipeline_id)) if v is not None}
   with DB.atomic():
       fresh = Document.select().where(Document.id == doc.id).for_update().first()
       if fresh is None:
           return get_error_data_result(message="document not found")
       if str(fresh.run) != TaskStatus.UNSTART.value:
           return get_error_data_result(message=f"Document {doc.id}: a parse started during the reset; stop it and retry.")
       if parser_config is not None or remove_keys:
           fields["parser_config"] = merge_parser_config(dict(fresh.parser_config or {}), parser_config or {}, remove_keys)
       if fields:
           Document.update(**fields).where(Document.id == doc.id).execute()
   ```
   `merge_parser_config` is `update_parser_config`'s pure part (`document_service.py:1437-1454`) as a module
   function; `update_parser_config` itself calls it (one path). Then :204 unchanged.
3. Pins (`test/unit_test/api/db/services/`, the `ast` + `SimpleNamespace` pattern of
   `test_reparse_stops_additive_inv219.py`): (a) statement order: the reparse block follows the RC-59 stop and
   precedes the meta/name/config writes; (b) `parser_id`/`pipeline_id`/`parser_config` are written in one
   transaction after `delete_document_metadata`, behind `run == UNSTART`; (c) behaviour: a vision delete raising
   on the first call leaves `parser_config` and `parser_id` unchanged, the second PATCH resets and writes; (d) a
   row stamped RUNNING between the cleanups and the final transaction answers the error and writes nothing.
   Mutations: each move reverted; the check removed.
4. **Data repair (operator-gated).** Victims are documents a reset marked UNSTART and emptied, whose fallible
   cleanup then failed; never-parsed uploads and cleanly reset documents awaiting a parse must be excluded
   (a parse with `delete: true` deletes their doc-meta, `_delete_document_indexes_for_reparse` :101-102, and
   starts a paid parse). Step 1, the read-only inventory (prod MySQL, `document`/`task` tables, `run` `'0'` =
   UNSTART per `common/constants.py:115`; `process_begin_at` is set only by a parse start, `begin2parse`
   `document_service.py:1468`, and never cleared by the reset :161-170; task rows outlive a parse and the reset
   deletes none):
   ```sql
   SELECT d.id, d.kb_id, k.tenant_id, d.name, d.parser_id, d.pipeline_id, d.run, d.progress, d.chunk_num,
          d.token_num, d.process_begin_at, d.update_time,
          COUNT(t.id) AS task_rows, MAX(t.progress) AS max_task_progress, MAX(t.update_time) AS last_task_time
   FROM document d
   JOIN knowledgebase k ON k.id = d.kb_id
   LEFT JOIN task t ON t.doc_id = d.id
   WHERE d.run = '0' AND d.chunk_num = 0 AND d.token_num = 0 AND d.process_begin_at IS NOT NULL
   GROUP BY d.id, k.tenant_id
   ORDER BY d.update_time DESC;
   ```
   Step 2, per candidate, read-only evidence of the prior parse's surviving output, with its strength: **strong** =
   vision points by `doc_id` in `vision_index_name(tenant_id)` or another `_vision_collection_names(tenant_id,
   kb_id)` collection (Qdrant scroll with a `doc_id` filter, `timeout`-bounded; nothing but a parse writes them);
   **weak** = only a doc-meta row `get(doc_id, "ragflow_doc_meta_<tenant>")` (a cleanly reset document given a
   meta-only PATCH :361-367 looks the same). A candidate with neither is a clean reset awaiting a parse: excluded.
   Step 3, snapshot every candidate's doc-meta row (the engine `get`, saved to the audit directory) before anything
   runs. Step 4, the operator sees the list (id, dataset, name, evidence and its strength) and approves per
   document; weak-only candidates default to "leave alone". Step 5, each approved document gets one
   parse with `delete: true` (`:1670-1672`, cleanup raises on failure); the stored config/method is already the
   requested one. Meta_fields lost by RC-121 on the stuck PATCH are not recoverable from the snapshot.
5. **Re-vendor consequences (lab, after the prod fix).** `canonical_validate.py` `ROUTE_FUNCTIONS` pins
   `update_document`'s whole digest: update it (statements up to `UpdateDocumentReq(**req)` unchanged, as
   `revendor_r36.md`). `gen_fork_settings_golden.py` cuts `update_document` by statement position and **hard-fails
   on the new order** (F7): :503-506 requires the meta_fields and rename writes between the precondition and the
   config write; :508-510 requires the reparse block right after the config write; the replay at :899-905 runs
   `parser_config_write` before `reparse_block`; :425-431 pins `update_parser_config`'s shape (changed by the
   extracted pure part). The re-vendor edits those checks and the replay order, decides the recorded call shape
   (a reset call that carries the config write versus a separate `update_parser_config` call; the Go step model
   follows: either `Reset` carries the write or the recorder keeps two calls), regenerates the golden and removes the
   §4 deviation. Not a digest-only step.

## 6. Impact checked (CodeGraph CLI in the worktree; Serena run by review r1 for the handler callback and the config-writer interface)

- `UpdateForkDocument`: handler `document.go:1656` + 3 tests. `PlanDocumentPatch`: route + 7 tests
  (`reset_config_test`, `golden_test:735`, `document_patch_rc67_test`, `ports_test:107/209`,
  `document_patch_pipeline_test`). `DocumentPlan.Execute`: route + the two golden runners (`golden_test.go:716-750`);
  `Precheck`: route, Execute, 2 tests. `DocumentEffects` implementers (gain `BeforeWrites`): `forkPatchEffects`,
  `docRecorder`. `Reset`/`resetForkDocument`: Reset only + `TestForkResetFollowsTheL18LockOrder`.
  `WriteParserConfig`: Execute only. Other `UpdateDocumentConfig` writers (propagation, dataset-config apply,
  `applyForkKB`, ingest vision toggle): contract unchanged.
- Untouched: `Guard.Purge` (10 callers), `GuardForkDocuments` (8), `BumpPurgeTokenUnderFence` (3), the fence, the
  sweep (takes the run lease), the ingestor's lease-then-run order, `MarkEnrichmentDue`.
- Prod reach of the new transaction: every `reset_document_for_reparse` caller (`document_api.py:390/400/403`,
  `document_api_service.py:108/114`); `merge_parser_config` reaches every `update_parser_config` caller unchanged.
- Unverified: the prod race, the pre-R1 clobber and the TOCTOU (iii) by code reading only (no live concurrency
  test); whether a peewee `for_update()` row lock orders against `update_by_id` on the deployed MySQL isolation
  level (expected: yes, InnoDB row lock); the P2 fixture; the golden case count; the re-vendor's recorded call
  shape; `applyDocumentRename` on zero chunks.

## Review cap reached (r2, sol, 2026-11-06): OK WITH RECORDED GAPS (`review_rc120_design_r2.md`)

Binding on the implementation (operator overnight mandate: best practice, no further design round):
- **G1:** `update_chunk_method` receives `remove_keys` (`parser_config_remove_keys`) and passes it into its reset. Add a
  prod pin cell for M with `parser_config_reset_keys` or a legacy `ext`.
- **G2:** the guard is `if parser_config or remove_keys` (the `:1430` condition). The pure `merge_parser_config` always
  returns a dict; the early return stays in the wrapper.
- **G3:** in the double-reset shape (same method on a pipeline document, plus the trigger), the last reset carries the
  write.
- **G4 (lab):** `WriteParserConfig` and `BeforeWrites` run on `e.guard.Context(e.ctx)` (the lease context), not on
  `e.ctx`.
- **G5 (prod):** the raw `Document.update` sets `update_time` and `update_date` in `fields`.
- **G6:** RC-122 also covers `_run_sync` writing the stale snapshot's config back (`enable_vision_rag` / `apply_kb`,
  `document_api.py:1663-1669,1675-1682`), which loses the PATCH's settings. Recorded in the register.

## Diff reviews (2026-11-07): sol r1 SHIP WITH FIXES (folded), astra SHIP WITH FIXES (finding 1 fixed, `9e84f99a1`), sol r2 (cap) SHIP WITH RECORDED GAPS

Recorded gaps (best-practice decision under the overnight mandate; no regression):
- **r2 F1:** a config-only reset (C) whose `commitReset` fails is not re-planned on retry, because its trigger is the
  config row and that row is already written. The config and the reset are in place; only the run check is lost (before
  `9e84f99a1` there was none). The comment in `commitReset` is corrected; no code change.
- **r2 F2 (lab-only, pre-existing, wider window):** a task queued between the reset and `commitReset` logs the old
  method in its run-log input (`ingestion_task_service.go:1074-1082`). It runs with the new row, because the lease comes
  before RUNNING.
- **r2 F3:** a concurrent no-reset PATCH sees the old parser longer. This is RC-123.
