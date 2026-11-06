# RC-120: a document PATCH whose reset fails must be completable by a retry (design, 2026-11-06)

Register entry: `docs/develop/production_bug_register.md` RC-120. Lab code: worktree `/home/jo/rf/ragflow_go-rc120`
at `a1a5cb2c5` (branch `fix/rc120-reset-retry`). Fork: `/home/jo/rf/ragflow_p1` at `dc0f8ec53`, read-only. Design
only; no code, no lab writes.

**Runtime path.** Only Go serves the fork-profile PATCH: `handler/document.go:1650-1656` → `UpdateForkDocument`.
The sidecar's `canonical_validate.py` runs the vendored `update_document` only up to `UpdateDocumentReq(**req)`
(`canonical_validate.py:58-66`, "every write ... comes after it"; VALIDATE.md: "reads no store and writes nothing").
The parity question is therefore about the prod steps (§5) only; the vendored route matters for the golden (§4).

## 1. Enumeration

**Fork PATCH, `api/apps/restful_apis/document_api.py` (`update_document`).** Reads: `old_parser_config` :318.
Triggers against the stored row: `document_ocr_override_changed` :338, template group :343; `reparse_needed` :346-351
(`"pipeline_id" in req`, `chunk_method` with `doc.parser_id != method or doc.pipeline_id`, the two config triggers).
Refusals before the first write: validation :303-309, `reparse_blocked` :352, RC-59 stop :356. Writes before the
reset, in order: W1 meta_fields :361-367 (`update_document_metadata`, ES/Infinity doc-meta row `{"id": doc_id}`);
W2 name :370; W3 parser_config :377 (`update_parser_config`); the enrichment trigger :385 only when no reset.
Reset calls: pipeline :390; `update_chunk_method` :394 (`document_api_service.py:106-116` reset, then :117-123 the
method defaults write); same-method config reset :400; config reset :403. `enabled` :408.

**Fork reset, `api/apps/services/document_api_service.py` `reset_document_for_reparse` :140.** Steps in order:
R0 `reparse_blocked` :157 (same check as the route's :352, unreachable there); R1 **row write** :172
(`run=UNSTART`, progress 0, and **parser_id/pipeline_id** when given, :166-169); R2 counters released :181 (idempotent:
`document_counter_service.py:40-42` returns on zero); R3 text chunks deleted :186; R4 vision points deleted :191,
`raise_on_error=True` (**fallible**); R5 metadata deleted :199-200 (**fallible**, returns an error result; same
doc-meta row W1 wrote); R6 chunk images :204, best effort. Every fallible step comes after every destructive one and
after the planner-read row write.

**Lab PATCH, `internal/service/document/fork_document_update.go` `UpdateForkDocument` :74.** Reads: fork row :102,
task :111, plan :131 (`forksettings.PlanDocumentPatch`). Refusals before the first write: validator :79-84, ownership
:86-100, plan refusal :135, pipeline :138, `Precheck` :155 → `CheckReset` :280 (run lease :285, prior parse :296,
admission :311), `checkRename` :168. Writes: W1 meta_fields :181 (`replaceDocumentMetadata`, engine metadata row
`id=docID`); W2 rename :186; `plan.Execute` :190 runs the steps in the plan's order (`forksettings/document.go:368`):
W3 `WriteParserConfig` :452 (fork row merge + `MarkEnrichmentDue` :459) then **Reset** :375.
**Lab reset, `forkPatchEffects.Reset` :375:** L1 `recheckWritten` :381 (re-admission, no write); L2 `Purge` :384 →
`Guard.Purge` `forkrun/purge.go:484` → `PurgeDocument` :72: reads :76-107, **fence bump** :109
(`BumpPurgeTokenUnderFence` :166; refusal `ErrLeaseUnavailable` :184-185 before any write; the bump :191 is the first
write and leaves a purge-open row the sweep finishes, `ingestion/service/fork_document.go:370-387`), objects :112,
text :117-121, vision :122-126, detach :127-131, metadata :132-140 (same row as W1), ledger tx :145-154 (task types
`""`, `artifact_enrichment`, `visual_graph_purging`: the `artifact_enrichment_backfill` marker W3 writes is not
purged, today or after); L3 `resetForkDocument` :419: `resetDocumentTasks` :420 (fails closed on RUNNING/STOPPING),
one row tx :429-443 (progress, **parser_id/pipeline_id**, counters). The lab already writes the planner-read columns
last; prod writes them first.

**Lab planning, `internal/forksettings/document.go`.** Triggers against the stored config: :500 (`ocr_override`),
:502 (template group); steps: write+trigger :506-507, `configReset` :509, pipeline reset :519, method steps :524
(`chunkMethodSteps` :562: reset :566/:569 then the defaults write :578), same-method reset :533, config reset :538.

**Second defect found (register candidate).** A PATCH carrying `meta_fields` and a reset loses the meta_fields on
both sides: W1 writes the doc-meta row (`doc_metadata_service.py:596-660` insert/replace `{"id": doc_id}`), R5
deletes `{"id": doc_id}` from the same index (:721-760); lab `SetDocumentMetadata` → `UpdateMetadata(docID)`
(`document_metadata.go:68`), `PurgeDocument` → `DeleteMetadata({"id": docID})` (`purge.go:137`). Pre-existing;
the rule below fixes it.

**Register correction.** RC-120's "a method switch or `pipeline_id` reset is planned from the document row ... so
those shapes do converge" is wrong for prod: R1 writes `parser_id`/`pipeline_id` before R4/R5, so a retry sees
`doc.parser_id == chunk_method` and `pipeline_id == ""` and `reparse_needed` is False (:348). Only `pipeline_id`
(`"pipeline_id" in req`, :347) always re-plans. The lab's method-switch pin converges because of the lab's order.

## 2. State table

Shapes: C config-triggered (`ocr_override`/template group, incl. same-method), M method switch, P `pipeline_id`
(lab: empty only; non-empty refused :138), +meta any reset with `meta_fields`. Failure points: F1 refusal before the
first write; F2 after the config write, before the reset's first destructive step; F3 inside the reset after the
destructive steps (prod R4/R5 fail; lab: engine error after the bump, `resetDocumentTasks`, row tx). "Stuck" = the
PATCH answers success with the document not reset (stale vision points and/or metadata, chunk images kept; prod: a
parse with `delete: true` heals it, `document_api.py:88-103`).

| Side | Shape | Failure | Today: after attempt 1 → retry | Proposed: after attempt 1 → retry |
|---|---|---|---|---|
| both | C, M, P | none | reset, new config | unchanged |
| both | C, M, P | F1 | nothing written → retried as is (RC-59) | unchanged; **lab fence refusal joins F1** |
| prod | C | F3 | UNSTART, 0 chunks, counters released, **config new** → no trigger, 200, **stuck** | UNSTART, 0 chunks, **config old** → trigger fires, reset re-runs (idempotent), config written → **converged** |
| prod | M | F3 | UNSTART, **parser_id new**, config new → `reparse_needed` False, **stuck** (correction) | UNSTART, **parser_id old** → reset re-runs, final write → **converged** |
| prod | P | F3 | UNSTART, pipeline new → `"pipeline_id" in req` re-plans → converged | converged (final write repeats) |
| prod | any | parse starts between R1 and the final write | parse runs with the new row (config written at :377 before R1); benign | final write affects 0 rows → PATCH error; the parse ran the old method/config, consistent with the row; retry hits `reparse_blocked` (RUNNING) |
| lab | C | F2 (fence, `purge.go:184`) | doc untouched, **config new** → no reset planned, 200, **stuck** (register) | refused before any write → retried as is → **converged** |
| lab | C | F3 | config new, purge partial (sweep finishes output; counters zeroed by `ApplyDocCounts`, task row kept) → no reset, **stuck** | config old → trigger fires → re-purge (idempotent), row → **converged** |
| lab | M | F2/F3 | config new (defaults or merged), row old → parser_id ≠ method re-plans → converged (fence pin) | converged; defaults written after the reset |
| lab | P (empty) | F2/F3 | always re-planned → converged | converged |
| both | +meta | none | meta written (W1) then deleted (R5 / `purge.go:137`): **lost** | meta written after the reset: **kept** |

## 3. The rule

**Every write the planner reads on a retry (`parser_config`, `meta_fields`, and in prod `parser_id`/`pipeline_id`)
comes after every fallible step of the reset.** That is candidate (a). Rejected: (b) needs a pending-reset column in
the shared Go+Peewee schema (a migration on both sides, AGENTS.md "Shared database schema") or a marker key inside
`parser_config` that leaks into the config the parsers and the API round trip read (the RC-119 class); (c) has
nothing to compare against: no side stores the parsed configuration.

- **Lab:** the plan's reset steps run before W1, W2 and W3. `planDocumentPatch` appends the config write (and the
  trigger) after the reset steps for every shape (method switch is already reset-first, `chunkMethodSteps`); the
  route runs the plan's reset steps, then meta_fields, the rename, then the plan's write steps (`Execute` stays
  Precheck → resets → writes for the golden runners). `recheckWritten` already folds `e.writes[e.written:]` (all of
  them, `written == 0`). Lease, purge, task and row steps are unchanged. The rename after a reset is SQL-only in
  practice: `checkRename` :168 refuses a document with indexed chunks before the first write (`errRenameIndexed`).
  Doc comments that become false and must change: `recheckWritten` ("the config is written, nothing is purged"),
  `Reset` ("A failure here comes after the PATCH's writes"), `DocumentPlan` ("the steps in the fork's order").
- **Prod:** two moves. (1) The reparse block (:388-404) runs right after the RC-59 stop (:356), before W1-W3.
  (2) Inside `reset_document_for_reparse`, `parser_id`/`pipeline_id` leave R1 and are written last, after R5, by
  one transaction that locks the row, checks `run == UNSTART` (a parse started during the reset = an error result)
  and writes them. This deviates from the brief's "keep the method-switch and pipeline_id paths unchanged" on
  purpose: their *planning* is unchanged on both sides (lab `chunkMethodSteps` untouched), but the verified
  coordinator finding that prod's R1 writes `parser_id` before R4/R5 means the prod M shape does not converge
  today, and only the write order inside the reset fixes it. R1 keeps `run=UNSTART`/progress first (the coordinator's "whole row last" variant is rejected:
  a failure would leave `run=DONE` with 0 chunks and released counters, which hides the problem and lets a
  retry-less user believe the document is parsed; UNSTART-first is also today's order, so the diff is one field
  pair). RC-59's stop stays before the first write; RC-67's "the doc is still DONE here" window is unchanged
  (the reset now runs earlier, the trigger still fires only when no reset).
- **Failure state (both):** the document is reset (lab: run derived UNSTART, purge done; prod: UNSTART, chunks and
  counters gone) with the **old** config, parser and pipeline, and the client holds an error. A retry re-plans the
  same reset, every step of which is idempotent (prod R2-R5; lab purge, task reset, counter release), and lands the
  config. A fork retry-less plain parse runs the old settings, which is what the row says. Lab fence refusal:
  nothing changed (the purge's reads are read-only, the bump is refused before it). Lab purge failure after the bump:
  purge-open row, the sweep finishes the output, the retry's purge repeats; config unwritten → re-planned.
- RC-59's "a refused PATCH can be retried as is" holds for every refusal and now for the fence; failures after the
  destructive steps are errors whose retry converges.

## 4. Pins (lab, `internal/service/document`, fixture `forkPatchFixture` + `useHeldVGFence`)

| Pin | Shape and assertion | Mutation that must fail it |
|---|---|---|
| P1 `TestForkPatchConfigResetRefusedOnceThenRetryEndsReset` | `forkResetBody` on row `{"chunk_token_num":7}`, fence held: 102 with `ErrLeaseUnavailable`, row **unchanged**, doc untouched (ChunkNum 10, Progress 1, 1 task), fence raised/lowered 1/1, no lease. Fence freed, same body: success, doc reset (0 chunks, Progress 0, 0 tasks), KB counters 0, row holds `ocr_override.scan_policy=force`, fence 2/2 | M1: config write back before the reset steps (plan order) → attempt 1 stores the override, attempt 2 plans no reset |
| P2 `TestForkPatchMetaFieldsSurviveTheReset` | `{"meta_fields":{"a":"b"},"parser_config":{"ocr_override":{"scan_policy":"force"}}}`: after the PATCH the metadata read is `{"a":"b"}` (needs the metadata-capable engine fake of `metadata_lock_test.go`) | M2: meta write before the resets → metadata empty |
| P3 `TestForkPatchConfigWriteFailureAfterTheResetConverges` | a GORM callback fails the first UPDATE of `fork_document_config` (the `locktest` idiom): attempt 1 errors with the doc reset and the row at `{"chunk_token_num":7}`; attempt 2 succeeds, row has the override, purger called twice, no error from the zero-counter release | M3: `resetForkDocument` errors on ChunkNum 0 → attempt 2 fails |
| P4 `forksettings` `TestPlanOrdersTheResetBeforeTheConfigWrite` | C, P and same-method+C shapes: `Steps` = resets then `StepWriteConfig`; M unchanged | M1 |
| Pin 5 of the fence branch (`TestForkPatchResetFenceRefusalThenRetryConverges`, `fork_reset_test.go:294-296`) | flip: after the refused attempt the row is `{"chunk_token_num":7}` ("nothing was written"), not `:9`; every other assertion holds | — |

Golden: 28 of the 122 `document PATCH config path` cases record `[reparse_blocked, update_parser_config,
reset_document_for_reparse]`. Declare an RC-120 rule in `gen_fork_settings_golden.py` `DEVIATIONS` (header
`deviations` is empty today; the mechanism gives those cases a `lab_output` Go asserts, `golden_test.go:735`) and
regenerate; the Python test stays on the fork's `output`. The deviation disappears at the re-vendor after the prod
fix. Verification: `bash build.sh --test ./internal/service/document/... ./internal/forksettings/...`, then the
sidecar golden test (`python3 -B vision_sidecar/test_fork_settings_golden.py`, host). Nothing live is touched.

## 5. Prod fix steps (fork, for the prod session; needs the operator's OK)

1. `api/apps/restful_apis/document_api.py`: move the reparse block :388-404 (`if "pipeline_id" in req ... elif
   update_doc_req.chunk_method ... elif <config triggers>`) to directly after the RC-59 stop :356-357, before
   `if "meta_fields" in req:` :361. Leave :377-385 (config write, `if not reparse_needed` trigger) and :408 where
   they are. `update_chunk_method` keeps its inner order (reset :106-116, defaults :117-123 reading the untouched
   `doc.parser_config`).
2. `api/apps/services/document_api_service.py` `reset_document_for_reparse`: delete :166-169; after :199-200 insert
   ```python
   planner_fields = {k: v for k, v in (("parser_id", parser_id), ("pipeline_id", pipeline_id)) if v is not None}
   if planner_fields:
       with DB.atomic():
           fresh = Document.select().where(Document.id == doc.id).for_update().first()
           if fresh is None:
               return get_error_data_result(message="document not found")
           if str(fresh.run) != TaskStatus.UNSTART.value:
               return get_error_data_result(message=f"Document {doc.id}: a parse started during the reset; stop it and retry.")
           Document.update(**planner_fields).where(Document.id == doc.id).execute()
   ```
   then :204 (chunk images) unchanged. Lock-and-check, not `WHERE run = UNSTART` + affected rows: peewee's
   `execute()` on MySQL returns changed rows, so a P-shape PATCH re-writing the stored `pipeline_id` would answer
   0 and look like a started parse (the trap `document_counter_service.py:60-64` documents; its :40-42 idiom).
3. Pins (`test/unit_test/api/db/services/`, the `ast` + `SimpleNamespace` pattern of
   `test_reparse_stops_additive_inv219.py`): (a) statement order: the reparse block precedes the meta/name/config
   writes and follows the RC-59 stop; (b) `parser_id`/`pipeline_id` are written after `delete_document_metadata`
   and under `run == UNSTART`; (c) behaviour: a vision delete raising on the first call leaves `parser_config` and
   `parser_id` unchanged, the second PATCH resets and writes. Mutations: the two moves reverted.
4. Data repair: list `UNSTART` documents with `chunk_num = 0` whose vision collection or doc-meta index still holds
   rows (read-only first); repair each by a parse with `delete: true` (`_delete_document_indexes_for_reparse`,
   :88-103, raises on failure). The stuck config/method is already the requested one, so the parse applies it.
5. Lab consequence of the prod fix: `canonical_validate.py` `ROUTE_FUNCTIONS` pins `update_document`'s whole
   digest; the next re-vendor updates it (statements up to `UpdateDocumentReq(**req)` unchanged, as `revendor_r36.md`)
   and regenerates the golden, removing the §4 deviation.

## 6. Impact checked (CodeGraph CLI in the worktree; Serena not run)

- `UpdateForkDocument`: handler `document.go:1656` + 3 tests. `PlanDocumentPatch`: route + 7 tests
  (`reset_config_test`, `golden_test:735`, `document_patch_rc67_test`, `ports_test:107/209`,
  `document_patch_pipeline_test`). `DocumentPlan.Execute`: route + the two golden runners; `Precheck`: route, Execute,
  2 tests. `DocumentEffects` implementers: `forkPatchEffects`, `docRecorder` (golden). `Reset`/`resetForkDocument`:
  Reset only + `TestForkResetFollowsTheL18LockOrder`. `WriteParserConfig`: Execute only.
- Untouched: `Guard.Purge` (10 callers), `GuardForkDocuments` (8), `BumpPurgeTokenUnderFence` (3), the fence, the
  sweep, `MarkEnrichmentDue` (marker type not purged, so its timing relative to the purge changes nothing).
- Unverified: the prod race window (code reading only); the metadata-capable fixture for P2; whether
  `gen_fork_settings_golden.py` runs on the host (README "Offline boundary checks"); Serena callback sweep.
