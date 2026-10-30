
## Round-1 findings

| ID | Status | Evidence |
|---|---|---|
| H1 | RESOLVED | W1–W6 use `vision_scope_kwd`, `source_chunk_ids_kwd`, `visionStorageID` on HTTP `points`, the external set on payload lists, `available_int` as JSON number `1`, required `sparse`, and optional `vision_global` as a stated non-check (`design.md:244-268`). Region ids, `display_img_id`, ordinals from 0, one stamp per member, GC, and the text-twin delete match the writers. |
| H2 | RESOLVED | The request keeps `object_keys`, `embedding_batch_size`, and `doc_bulk_size`. `install_adapters` runs first. P38 raises `BoundaryError` before the installers; P52 drops one field (`design.md:180-203`, `:592-595`). |
| H3 | RESOLVED | `set_engine_settings` then `settings.docStoreConn = qdrant_connection(...)` before the loader, including the dry run. No `create_idx`. P51 and P53 (`design.md:197-202`, `:217-224`, `:604-606`). |
| H4 | RESOLVED | The dry run never enters the handler. The wrapper is `artifact_enrichment._adjudicate_candidate` (call-time global). `task_handler.adjudicate_abstain_candidates` is named as the binding a patch of that name would miss. `calls == cap` is checked before the call. Cap 0, cache-hit stamp, `reused` via store GETs, and abstain `ids` null match the fork and D26 (`decisions.md:93`, `design.md:217-224`, `:357-372`). The recovery hole below is a new defect, not H4 still open. |
| H5 | RESOLVED | The row id includes the digest. A new digest is a new row. P55, §3.1, and §3.3 agree (`design.md:103-108`, `:519-522`, `:608`). That same rule creates N2. |
| H6 | RESOLVED | Q8 leaves a RUNNING row of the same generation unpublished and abandons only `FAILED`/`STOPPED` or a different `pipeline_log_id`. P7 and P56 (`design.md:422-430`, `:609`). |
| M1 | RESOLVED | The eight `Guard.Purge` sites in §0 match the production `.Purge(` sites. The three FAIL readers stay `task_type = ''` on SELECT. The purge widening deletes rows and does not select a document (`design.md:58`, `:115-126`, `:508-515`). |
| M2 | RESOLVED | GET serves `artifact_enrichment_version`. P57 (`design.md:193`, `:610`). |
| M3 | RESOLVED | W9 allows `ids` as a list or null. PK is `(kb_id, doc_id, field)`. The field is `^[0-9a-f]{16}$`. GET returns `(decision, ids)` including JSON null (`design.md:199`, `:272`, `:374-378`). |
| M4 | RESOLVED | `obj_exist(self, bucket, filename)` and `put(*, bucket, fnm, binary, tenant_id=None)` returning True. P47. `SideEffectDenied` is a `BaseException`, so the panel's `except Exception` does not swallow it (`design.md:201`). |
| M5 | RESOLVED | The outcome contract is `lease_lost`, no terminal row, Go's lease context authoritative, patch on `task_handler.RedisDistributedLock`, signature `(key, timeout=1800, blocking_timeout=0)`. P39 and P58 (`design.md:192`, `:300`, `:497`, `:611`). Observability of `.lost` after return is N3. |
| M6 | RESOLVED | P50–P59 each name a mutation that turns the stated expected column red. P44 is labelled a control. P39 does not force the mode to read `.lost` after the handler returns (N3). |
| L1 | RESOLVED | Interface `forksettings/document.go:341`, `Execute` cited at `:363`, call at `:374`, impl `fork_document_update.go:465` (`design.md:65`). |
| L2 | RESOLVED | `EnrichRecorder.progress` keeps the bound signature and does not raise. The lease-lost `-1` is not `parser_failure` (`design.md:204`). |
| L3 | RESOLVED | W10, §3.2, and P59 name flag-off plus `heading_prefix_kwd` as a refused rollback (`design.md:273`, `:500`, `:612`). |
| L4 | RESOLVED | §0 cites `Runner.Run` through `runner.go:265`, `workerLoop:677`, and `completeTask` only from `runTask:913`. Q4 names the three `HoldRunLease` sites. |

## New findings

### N1 — High. Progress `0.01` plus a failed claim abandons a current generation. REGRESSION

Claim admits only progress `0` with `published`, or a retryable `-1`, and then sets progress `0.01` (`design.md:472-474`). RC-43 says the row stays at `0.01` until terminal (`design.md:674`). Lease loss and a cancelled lease context write no terminal row and leave the message for redelivery (`design.md:300`, `:497`; P58). The fork's lock loss is a normal return after `progress_cb(-1)` (`task_handler.py:915-919`), which Go must not record.

On redelivery the progress check fails. §3.2 classifies a failed progress check as stale and writes `-1` `"abandoned: reparsed"`, which is not retried (`design.md:494`). Dispatch acks a terminal `-1` (`design.md:134-137`). §3.3 skip #2 blocks a new enqueue of the same `(generation, digest)` (`design.md:527-528`). Q1 makes a duplicate create of that id a no-op (`design.md:105-106`). The sweep republishes `published: false` or a retryable `-1` only (`design.md:424-431`). A crash or lease loss after `0.01` therefore ends the still-current generation as abandoned. P58 stays green: it never performs the second claim.

The `0.01` marker is r0 context in `git diff 0ce61e13b 18fae62ee`. The "no terminal row" rule is an r1 insertion (M5). The combination is the regression.

Fix the design text. Claim treats `published` and `0 <= progress < 1` on the current generation as a resume of the same row. A progress check failure is `"abandoned: reparsed"` only when the generation, `COMPLETED`, or `document.progress` check fails. Add a pin: the handler sets `0.01`, the lease context ends, redelivery claims the same row and can reach progress `1`, and the row is not rewritten to `-1` abandoned.

### N2 — High. `lane_failed` recovery is a no-op for the same digest. REGRESSION

Q8 says the operator raises the cap or fixes the model, then a PATCH or a manual enqueue re-queues through the backfill (`design.md:419-421`). The digest is `xxh64("<doc_id>:<expected_version>")` (`design.md:99-105`). The cap is lab config `fork_sidecar.enrichment_vlm_call_cap`, not part of that version (`design.md:367-370`). Raising it does not change the digest and does not call `TriggerEnrichmentBackfill`. A duplicate create of the same id is a no-op. Errors are not stored, so a cap-0 run caches nothing and does not stamp (`design.md:362-370`). P33 only forbids an automatic re-publish (`design.md:586`). Default cap 0 is what D26 requires (`decisions.md:93`), and the prescribed recovery cannot start the second run. A model-string change does create a new row (P55). A cap change does not.

This is the H5 identity rule left next to the old recovery sentence. The diff adds the one-id rule and does not rewrite Q8.

Fix. Q8 states that a cap change does not change the digest. Recovery from `lane_failed` re-queues that same row: set progress to `0` and publish, only on the operator action. A plain duplicate create of a progress-0 or progress-1 row stays a no-op. Pin: same digest, row `-1` `"lane: capped"`, operator re-queue publishes progress `0`; a create without that action stays a no-op.

### N3 — Medium. `GatewayLease.lost` is not observable after the handler returns, and §3.1 step 5 omits the lease gate. REGRESSION

The lock is a local at `task_handler.py:707`, released in `finally` at `:918-919`. The handler returns `None`. Q2 says the mode reports `outcome = "lease_lost"` from `self.lost`, not from the progress text (`design.md:192`, `:212`), and never says the mode retains the instance. The patch replaces the class (`task_handler.RedisDistributedLock = GatewayLease`). P39 is a sidecar adapter test that can pass by reading the object inside `cancel_check` (`design.md:592`).

§3.1 step 5 writes `-1` `"stamp mismatch"` when `outcome == done` disagrees with the stamp, with no lease exception (`design.md:484-485`). Q4 and P58 say a done lease context writes no terminal row even when the sidecar returns `done` (`design.md:300`, `:611`). An implementer who follows step 5 fails P58. An implementer who follows Q2 cannot read `.lost` after return unless `__init__` stores the instance on a holder the mode reads after `await`.

Fix. The replacement constructor records the instance on a holder that `enrich()` reads after the handler returns. Step 5 starts with: if the Go lease context is done, skip the cross-check and write no terminal row. P39 asserts `outcome` on the mode result after the handler returns, with the test holding the lease only through the mode.

### N4 — Medium. §0 and R6 still describe the r0 enqueue window. REGRESSION

§0 says the enqueue runs after `completeTask` returns nil and a failed `completeTask` enqueues nothing (`design.md:48`). R6 says the crash window between `completeTask` and the enqueue is closed by the sweep (`design.md:690-691`). §3.1 creates the row in `runForkDocument` before `completeTask`, while the ingestion task is still `RUNNING`, and publishes after (`design.md:461-471`). P7 expects the row to exist with `published false` when `completeTask` errors (`design.md` pin table). The sweep only publishes an existing `published: false` row (`design.md:422-430`). `runTask` returns false on `completeTask` error without `markFailed` (`ingestion_service.go:913-915`), so the task can stay `RUNNING` and the sweep correctly leaves that row unpublished.

The diff moves the create before `completeTask` in §3.1 and leaves the §0 cell and R6 as r0 context. An implementer who follows §0 never creates the row before `completeTask`. A crash after `completeTask` and before create is not recovered.

Fix. §0 and R6 say the create is inside `runForkDocument` before `completeTask`, the publish is after, and the sweep recovers only an already-created unpublished row.

### N5 — Medium. Refusal and a non-zero exit have no precedence. PRE-EXISTING

`SideEffectDenied` is a `BaseException` and kills the process after `gateway.Refusal()` is set. Q3 records `-1` `"gateway refused"` (`design.md:288-289`). That row is not retried (`design.md:499`). Q8 retries a sidecar failure other than a refusal (`design.md:415-417`). §3.2 also has `"sidecar failure code | process error, deadline, refusal code"` with retry yes (`design.md:504`). Both can be true on one call. The gateway-refusal row is context in the r0-to-r1 diff, and the changes-since list does not touch this precedence.

Fix. If `gateway.Refusal() != nil`, the row is `-1` `"gateway refused: …"` and is not retried, whatever the process exit code is. The sidecar-failure row covers a non-zero exit with `Refusal() == nil` only.

### N6 — Low. The DryRun mutation choke is incomplete. REGRESSION

Q2 and Q6 say `DryRun: true` refuses every mutation route (`design.md:222-223`, `:387-388`). The read list keeps `POST|PUT|DELETE /state/` writes admitted as in index mode (`design.md:281-282`). Those handlers live in `serveState` (`internal/ingestion/forkindex/state.go`), outside `routes` (`gateway.go:492-509`). `/objects/put` is also outside that table (`gateway.go` ServeHTTP). P45's only mutation probe is `PUT .../points` (`design.md:598`). P28 forwards retrieve on a DryRun attempt (`design.md:580`). A choke that refuses only the points route, and still accepts `/objects/put` or `POST /state`, turns no pin red. The dry-run split is new in this diff.

Fix. Name the choke for every mutation, including state and objects. Add a pin: a DryRun attempt refuses `/objects/put` and `POST /state`, and still forwards the loader scroll and retrieve.

### N7 — Low. W11 and §6 overstate what insert indexes. PRE-EXISTING

W11, the §0 `checkPayloadIndex` row, and §6 say every text insert ensures the filter indexes through `_ensure_text_indexes` at `insert:1700` (`design.md:57`, `:274`, `:660-664`). That function indexes only `TEXT_INDEX_FIELDS = ("content_with_weight",)` (`qdrant_conn.py:61`, `:881-896`). Vision inserts skip it (`qdrant_conn.py:1699-1700`). `TEXT_FILTER_INDEX_FIELDS`, which already contains `artifact_group_kind` (`qdrant_conn.py:67-71`), is created with a new collection and never on a request (comment `:63-66`). `checkPayloadIndex` already admits those filter fields. P31's "admitted (existing)" is true of the Go map. No current enrichment request is refused because of this wording.

Fix. W11's request is the `content_with_weight` text index on a non-vision insert. Filter indexes are not sent by `_ensure_text_indexes`. RC-40 widening matters only if a re-vendor starts sending those fields.

## W-table re-check (task 2)

W1–W10 and W12–W13 each match one real writer. Ordinary and vision inserts set `vision_scope_kwd = "group"`, `source_chunk_ids_kwd`, `available_int = 1`, and `img_id = ""`. Vision adds `artifact_group_region_ids` and always sends `sparse`. `vision_global` is optional. HTTP point ids are `visionStorageID` of 16-hex xxh64 ids, which matches Python uuid5 because those ids are not UUIDs. Payload lists stay external ids. Member stamps are one `set_payload` per member, keys exactly `{artifact_group_id, artifact_group_ord}`, ordinals from 0. GC searches by `vision_scope_kwd` then deletes storage ids. The text-twin delete is the same rule. Display keys are `^[0-9a-f]{16}\.display\.v3$`. Extra payload keys are forwarded. `textVectorShape` covers the ordinary vector map.

`restitch_group_displays` is not called from the handler. `update()` is not called. Scroll, count, collection exists, and retrieve are reads. W11 is the only wording miss (N7) and it does not refuse a real request.

## Side effects, fences, pins, AGENTS (tasks 3–7)

The replacement table names the binding that actually takes effect: from-imports patched on `task_handler` (`RedisDistributedLock`, `DocumentService`, the three embedding resolvers), call-time module globals patched on `artifact_enrichment` (`_DecisionStore`, `_adjudicate_candidate`) and on `tenant_model_service.get_model_config_by_id`. `install_adapters` runs first and the enrichment overrides of `get_by_id`, `STORAGE_IMPL`, and `update_by_id` run after it. `set_engine_settings` runs before the loader. `install_model_construction` covers `LLM4Tenant.__init__`. `set_task_language`, `TaskContext`, and the limiters do not touch Redis or SQL. No run-path call is left unreplaced and denied, given that install order. `acquire()` returning False is unreachable because the replacement always returns True. That is stated.

RC-45 holds. The three ledger readers stay on `task_type = ''` for selection (`store.go:36`, `fork_document.go:310`, `purge.go:129`). The purge change deletes rows only. `dao/task.go:77` and `memory.go:1947` are not document FAIL paths. The enrichment path does not call `TaskService`.

AGENTS.md: no violation. New Python is `vision_sidecar/canonical_enrich.py` plus the named harness change in `chat_stub.py`. No vendored edit, no second grouping implementation, no Python schema owner for `fork_enrichment_decision`. The word "fallback" in the design is the fork's vision OCR fallback writer.

Pins P50–P59 bite the cells they name, except the gaps inside N1 (no second claim), N2 (no operator re-queue of the same id), N3 (P39 can read `.lost` on a held instance), and N6 (P45 probes only `PUT .../points`).

## Impact checked

Queried in this review, before compaction, with CodeGraph `callers`/`impact`. This round's shell command was `git diff 0ce61e13b 18fae62ee -- docs/develop/audits/vision_critical_path_20261018/artifact_enrichment/design.md` (253 insertions, 122 deletions). `mempalace wake-up` failed earlier: permission denied on the Docker socket. No palace context.

| Symbol | Result against §0 |
|---|---|
| `handleAndExecute` | Production consumer is `workerLoop` at `ingestion_service.go:677`. The table has it. |
| `completeTask` | Only `runTask:913`. The table has it. |
| `runTask` | Production caller `executeTaskWithHeartbeat:796`. The table has it. |
| `runForkDocument` | Only `defaultRunDocumentTask:1226`. The table has it. |
| `PurgeDocument` | Interface `runner.go:138`, `Run:270`, `purgeForkDocument:366`, `Guard.Purge:379`. CodeGraph does not see the method values. `rg '\.Purge('` matches the eight sites in §0 and no other production caller. |
| `HoldRunLease` | `leaseForkRun` `fork_document.go:267`, `HoldGuard` `purge.go:291`, `purgeForkDocument` `fork_document.go:350`. Q4 has these. |
| `checkSettingsGeneration` | Only `Index` at `sidecar.go:184`, `:193`, `:207`. §0's blast-radius cell says "ingestor, purge, admission worker" (`design.md:66`). That over-lists this symbol. The enrich path is a new reuse, which is what the design does. No existing caller is missed. |
| `checkUpsert` | Impact is itself. Registered as a method value at `gateway.go:503`. The table says so. |
| `resetDocumentForRun` | Only `PrepareValidatedRun` at `ingestion_task_service.go:311`. The table has it. |
| `TriggerEnrichmentBackfill` | Interface `document.go:341`, call inside `Execute` at `:374`, impl `fork_document_update.go:465` (log only today). The table has it. |
| `forkPurgeCandidates` | `sweepForkPurges:322`, `purgeForkDocument:355`. The table's `:321` and `:349` are the enclosing functions. No extra caller. |

Not queried: `Runner.Run`, `PlanResult`, `canonical.main`, `forkindex.Attempt` / `New`, `checkVisionUpsert`, `checkDelete`, `checkPayloadIndex`, `SQLStore.Ledger`, `entity.Document`, `ProcessSidecar.Index`, `ChatModelResolver`, `Models`. The findings above do not depend on those queries. `entity.Document`'s "1182 symbols" figure is the design's, not re-counted here.

## Remaining risk

| Issue | Class |
|---|---|
| N1 progress `0.01` redelivery abandons the generation | REGRESSION (r1 lease contract against the existing `0.01` marker) |
| N2 `lane_failed` same-digest re-queue is a no-op | REGRESSION (r1 one-id rule against the existing recovery sentence) |
| N3 `.lost` not visible; step 5 omits the lease gate | REGRESSION (M5 amendment) |
| N4 §0 and R6 describe the old enqueue window | REGRESSION (stale text the H6 edit left behind) |
| N5 refusal versus exit precedence | PRE-EXISTING |
| N6 DryRun choke covers the points route only | REGRESSION (new dry-run split) |
| N7 insert indexes `content_with_weight` only | PRE-EXISTING (fork comment and current code) |
| §0 over-lists `checkSettingsGeneration` callers | PRE-EXISTING wording; no missed caller |
| Cap 0 stamps a fully cached document (R14) | Stated, intended |
| RC-40/RC-41 absent until re-vendor `3269f0be9` | PRE-EXISTING, outside this design |
| RC-45 in the fork | PRE-EXISTING; the lab's three readers still exclude the enrichment row |

Round 2 of 2. The two Highs block an implementer: a capped document and a lease-loss redelivery cannot resume.
