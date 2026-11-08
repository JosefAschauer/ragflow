# Artifact enrichment in the lab: design (draft r2, 2026-10-30)

Status: DRAFT r2 (amended after Grok review r2; review cap reached). Drafted by a Fable planner agent, edited by the
main agent; no code. Input: `artifact_enrichment/enumeration.md` (amended after review r1), `review_enumeration_r1.md`,
`review_design_r1.md` and `review_design_r2.md` (every finding verified against the code; logs
`review_design_r1_verification.md`, `review_design_r2_verification.md`), D25/D26 (`decisions.md`), the register entries
RC-40, RC-41, RC-45 (`production_bug_register.md`, `ragflow_go 9e3aabfcb`; fork RC-45 fix `ragflow_p1 44c78de3e`).
TIER complex. Fork paths are under `vision_sidecar/vendor/`; every cite was read in this session.

Changes since r0 (finding → section):
- H1 → Q3 (attempt id sets; W1–W6 field names `vision_scope_kwd` / `source_chunk_ids_kwd`; storage ids via
  `visionStorageID`; vision vector keys incl. `sparse`, `vision_global` optional; `available_int` as JSON number; forwarded
  extra payload keys), §4.1 P13/P16/P18.
- H2 → Q2 (request keeps `object_keys`, `embedding_batch_size`, `doc_bulk_size`; `install_adapters` call order named).
- H3 → Q2 (`set_engine_settings` + `settings.docStoreConn` before the loader, no `create_idx`), §3.1 step 4, §4.1 P51/P53
  (P54 is the Go-side vision slot pin).
- H4 → Q2, Q6 (dry run runs loader + discovery itself, never the handler; the wrapper binds
  `artifact_enrichment._adjudicate_candidate`; `task_handler.adjudicate_abstain_candidates` named as the handler binding;
  `encode(["ok"])` probe on the egress list; `reused` counted by the decision store), §4.1 P45.
- H5 → Q1, §3.1 step 2a, §3.3 (one row identity: the id includes the digest), §4.1 P55.
- H6 → Q8, §3.1 step 2, §4.1 P7/P56 (sweep abandons only a terminal non-COMPLETED task or a different generation).
- M1 → §0 `PurgeDocument` row, Q1 (purge callers `document_crud.go:337`, `fork_document_update.go:385`, `dataset/crud.go:436`).
- M2 → Q2 (GET returns `artifact_enrichment_version`), §4.1 P57.
- M3 → Q3 W9, Q6 (ids nullable, PK `(kb_id, doc_id, field)`, store signatures).
- M4 → Q2, Q3 W7, Q7 (`EnrichStorage.obj_exist(bucket, filename)`, `put(*, bucket, fnm, binary, tenant_id=None)`), §4.1 P47.
- M5 → Q2, Q4, §3.2 (`lease_lost` outcome, Go's lease context authoritative, no terminal row), §4.1 P39/P58.
- M6 → §4.1 (a mutation in every cell; P44 labelled control; new cells P50–P59).
- L1, L4 → §0 cites (`Execute:363` call `:374`; `Runner.Run:265`; `workerLoop:677`).
- L2 → Q2 (`EnrichRecorder.progress` keeps the bound signature).
- L3 → Q3 W10, §3.2 (flag off + marker → refused rollback upsert, named), §4.1 P59.
- LLMBundle parent note → Q2 (`LLM4Tenant.__init__` is covered by `install_model_construction`).

Changes since r1 (review r2, finding → section):
- N1 → Q1 (row progress states; the claim predicate), §3.1 step 3, §3.2 stale row, §6 RC-43 note, §4.1 P60 (a
  redelivery after `0.01` resumes the same row; only a generation / COMPLETED / `document.progress` failure abandons).
- N2 → Q1 writers, Q6, Q8, §3.2 lane rows, §3.3, R3, §4.1 P61 (a cap change keeps the digest; the operator re-queues
  the same row, under the run lease; a plain duplicate create stays a no-op).
- N3 → Q2 (`GatewayLease` holder read after the handler returns), Q4 ordering, §3.1 step 5 (lease gate first), §3.2
  lease-lost row, §4.1 P32/P39.
- N4 → Summary, §0 `runTask`/`completeTask` and `runForkDocument` rows, R6 (create before `completeTask`, publish
  after; the sweep publishes an existing unpublished row only).
- N5 → Q3 refusal policy, Q8, §3.2 (a refusal has precedence over the exit code), §4.1 P62.
- N6 → Q2, Q3 reads, Q6 (DryRun admits a read allow-list; everything else refused, named), §4.1 P45/P28/P63.
- N7 → §0 `checkPayloadIndex` row, Q3 W11, §6 RC-40 (an insert sends the `content_with_weight` text index only;
  filter indexes are created with a new collection).
- Review r2 "Impact checked" → §0 `checkSettingsGeneration` cell (callers corrected).
- RC-45 fork fix (`44c78de3e`, invariant 210) → §3.2, §6, §4.1 P11/P12 (a cancelled document is never turned DONE).
- New §7 "Remaining risk after round 2".

S4 design line (2026-11-01, main agent, before the S4 code; a deviation from the reviewed r2, for an explicit review
verdict): the N2 operator re-queue (an admin/CLI write) is replaced by a rule on the existing sweep. The handler records
on a lane -1 row, in its `chunk_ids` JSON, `lane: {cause: capped|error|unresolvable_model, cap_used: <the cap this run
sent>}` (a field, never parsed from `progress_msg`; the cap is read when the run starts, not at row create). The sweep
re-publishes a -1 row of the current generation with `lane.cause == capped` and `lane.cap_used < ` the configured
`enrichment_vlm_call_cap`: progress 0, `published true`, `retry_count` unchanged, one message. Each re-publish needs a
strictly larger cap than the last run used and the next run records the configured cap, so the rule cannot loop.
Why: the cap is lab config read when the ingestor starts, so raising it already takes an operator restart; the CLI
action added no operator gate the restart does not give, while adding a new write surface with its own generation and
cause checks (§7). Cost: one cap raise re-publishes every capped row of the current generation on the next sweep pass
(batch 100), so the cap is raised after the A3 estimate, not before. Stated assumption (reversible): `lane.cause ∈
{error, unresolvable_model}` with an unchanged model id is recovered by a re-parse of the document
(`resetDocumentForRun` clears the stamp, S1; the new generation creates its own row) or a model change (a new digest,
P55); an operator re-queue for those causes is deferred to a later slice if the acceptance shows a need. Sections
changed: Q1 writers, Q6, Q8, §3.1 step 3, §3.2 lane rows, §3.3, §4 tiers, P33, P61, R3, §7.

S4 review r1 amendments (2026-11-01, main agent): (F2) the sweep also re-queues a published `0`/`0.01` row older than
the enrichment budget + 15 min under the run lease (`retry_count + 1`, exhausted at the max), which replaces "the
sweep never touches a `0.01` row"; (F1, F7) the sweep's batch is keyset-paged per kind with a cursor kept across
passes and the eligibility rule applied before any lease; (F3) a new expected version supersedes every unfinished row
of its generation, -1 included (not one already superseded); (F5) a gateway backend failure is retryable whatever
the outcome; (F8) a retry carries the dataset's live settings generation. Sections changed: Q8, §7.

Summary of the shape: a second NATS task type carried by a ledger `task` row (`task_type = artifact_enrichment`),
created by Go inside the parse run before `completeTask`, published after it, and claimed under the document's run
lease; a sidecar mode
`fork-enrich.v1` that runs `TaskHandler._run_artifact_enrichment` unmodified with its side effects replaced at the
same boundaries index mode uses; a gateway attempt kind `Enrichment` that admits exactly the fork's enrichment
writes scoped to the document; Go stamps `document.artifact_enrichment_version` and clears it at run start; the
VLM lane is a second credential-free model slot with a per-run call cap and stop-on-error enforced in the sidecar
wrapper and evidenced in the result. Vendored changes: none. Harness changes: one (chat stub rule for the lane).

## 0. Impact checked

CodeGraph `callers`/`impact` run 2026-10-30; interface and method-value sites grepped (CodeGraph misses them).
"Hook" = a new call or branch added; "change" = an edit of the symbol itself.

| Symbol | Kind | Callers / blast radius | How the design treats it |
|---|---|---|---|
| `Ingestor.handleAndExecute` `ingestion_service.go:458` | hook | `workerLoop:677` (the NATS consumer); branches by `TaskType` (`:481` memory, `:497-501` acks every other type) | a third branch for `TaskTypeForkEnrichment`; the existing ingestion branch is untouched |
| `Ingestor.runTask` `:846` / `completeTask` `:944` | hook | `runTask` from `executeTaskWithHeartbeat`; `completeTask` only from `runTask:913` | the publish half of the enqueue runs after `completeTask` returns nil, beside `publishPendingCompileEvent` (`:917`); the row was already created inside `runForkDocument` (next row). A failed `completeTask` returns false without `markFailed` (`:913-915`), so the task stays RUNNING and the created row stays unpublished until the sweep sees the task's terminal state (Q8) |
| `Ingestor.runForkDocument` `fork_document.go:205` | hook | `defaultRunDocumentTask:1226` | after `runner.Run` returns and before `docState.apply`: create the enrichment row with the plan's verdict (§3.1 step 2a), while the ingestion task is still RUNNING; the parse path itself is not touched |
| `forkrun.Runner.Run` `runner.go:206` | hook (plan result consumer) | `runForkDocument`, 9 runner tests; `admitModels:434` also from `admit.go:325` (`admitResources`) | reads the plan's new `enrichment` field; `admitModels` unchanged |
| `visioncanonical.PlanResult` `plan.go:65` / `canonical_plan.py` serializer | change | `CallPlan:81`, `Runner.Run`, `admitResources`, plan tests, `test_canonical_plan.py` | one new optional field; the refusal `artifact_enrichment` (`canonical_plan.py:403-405`) is removed |
| `canonical.main` `canonical.py:420-460` | hook | the sidecar entry; dispatch by `schema` `:434-441` | a third schema `fork-enrich.v1` |
| `canonical_index` adapters (`Gateway:251`, `Storage:375`, `ProgressRecorder:411`, `install_vision_adapters:501`, `set_engine_settings:511`, `install_model_construction:522`, `install_adapters:530`, `qdrant_connection:581`, `install_chat_adapters:708`, `endpoints:882`) | reuse | `index:740` | reused by `canonical_enrich.py` through their `__all__`; `EnrichStorage` (new class in the new module, index mode's `Storage` untouched) adds `obj_exist` and the enrichment allow-set |
| `canonical_bootstrap.BUDGETS` `:217`, `load_index_modules` `:484` | change | `isolate:246`, `index:740` | a new budget key `enrich`; the module loader is reused (no SQL, no Redis, as index mode) |
| `forkindex.Attempt` `gateway.go:100`, `forkindex.New`, `routes` `:492-509` | change | `ProcessSidecar.newGateway` `sidecar.go:341-372`; `toc_test.go:664` `forkAttempt`; gateway tests | a new optional `Enrichment *EnrichmentAttempt`; three new Qdrant routes (retrieve, payload set, payload delete) whose checks refuse without that field |
| `Gateway.checkUpsert` `:807-839`, `checkVisionUpsert` `:245-258`, `checkDelete` `:963-977` | change (method values, registered `:503-504`, `:508`; no CodeGraph callers) | every index attempt (TOC branch `toc.go:329-355` inside `checkUpsert`) | each gains a branch taken only when `attempt.Enrichment != nil`; the canonical/TOC/vision-unit paths are unchanged and pinned |
| `checkPayloadIndex` `:617-641` | none | every non-vision insert: `qdrant_conn.insert:1697-1700` → `_ensure_text_indexes:881-896`, which sends the `content_with_weight` text index only (`TEXT_INDEX_FIELDS` `:61`); the filter indexes (`TEXT_FILTER_INDEX_FIELDS` `:67-75`) are created by `ensure_filter_indexes:905` from the collection-create paths (`:1093`, `:1119`, `:1181`) and the operator script, never on an insert (comment `:63-66`) | enrichment group inserts (W1) send the same text index request the parse inserts send, already admitted. The RC-40 fields reach this check only through a collection create, which the enrichment path never performs (W13); the `textFilterIndexes` widening belongs to the re-vendor slice for the parse path's create (§6) |
| `EnginePurger.PurgeDocument` `purge.go:65-130` | change (interface `runner.go:138`) | `runner.go:270` (rerun), `fork_document.go:366` (sweep), `purge.go:379` `Guard.Purge` ← `admin/user_delete.go:240`, `service/connector.go:1243`, `document/document_dataset_update.go:365`, `document/document_parse.go:260`, `document/document_crud.go:281` (delete), `document/document_crud.go:337` (`RemoveDocumentKeepFile`), `document/fork_document_update.go:385` (`Reset`), `dataset/crud.go:436` (`deleteDataset`); 7 purge tests. Grepped `\.Purge(` (interface calls; CodeGraph lists only the interface and tests) | the ledger delete `:129` widens to the enrichment row kind and the decisions rows; the display object is already covered through the inventory (§2 Q7). All eleven callers reach the widened delete; each is a document purge that already removes every point and object of the document, so none is out of scope. The whole-row task deletes beside them (`document_crud.go:352` `DeleteByDocIDs`, `user_delete.go:695`, `dataset/crud.go:496`, `dao/connector.go:330`, `dao/task.go:99`) already drop every `task` row of the document and need no change |
| `forkPurgeCandidates` `fork_document.go:303-319` | none | `sweepForkPurges:321`, `purgeForkDocument:349`, one test | unchanged: `t.task_type = ''` keeps an enrichment row out of the candidate set (RC-45 evidence, §3) |
| `SQLStore.Ledger` `store.go:34-38` | none | `Runner.Run:265` through the interface `runner.go:114` | unchanged: `task_type = ''` keeps enrichment rows out of the prior-run ledger |
| `entity.Document` `document.go:22-45` | change | 1182 symbols by CodeGraph (every reader of the struct); the column is additive and nullable, no reader changes | add `ArtifactEnrichmentVersion *string` (size 32) |
| `resetDocumentForRun` `ingestion_task_service.go:277-300` | change | `:311` (run queue) | clears the version in the same UPDATE (the fork's `begin2parse` clear, `document_service.py:1462-1476`) |
| `labdata` document copier `columns.go:256` (`drop ... artifact_enrichment_version`) | none | the copier manifest `:44` | keeps dropping, now deliberately (§2 Q5) |
| `forkrun.Models` `runner.go:142-150`, `ChatModelResolver` `chatmodel.go:52-78` (`byID:83` refuses a model without the chat bit) | change | `admitModels`, `admitResources`, the ingestor wiring | a new `Image2TextConfig(ctx, tenant, id)` for the KB's 32-hex `artifact_enrichment_vlm_model` (IMAGE2TEXT capability bit) |
| `forkPatchEffects.TriggerEnrichmentBackfill` `service/document/fork_document_update.go:465-484` | change | the interface method `forksettings/document.go:341`, called from `DocumentPlan.Execute` (`:363`) at `:374`; one test fake | the "lab deferral fork_enrichment_backfill" warning becomes an enqueue (same decision function `forksettings.EnrichmentBackfill:238-266`) |
| `forkrun.HoldRunLease` `lease.go:42-48`, `ProcessSidecar.Index` `sidecar.go:157-290`, `checkSettingsGeneration` `:293-305` | reuse | `HoldRunLease`: `leaseForkRun` `fork_document.go:267`, `HoldGuard` `purge.go:291`, `purgeForkDocument` `fork_document.go:350`; `checkSettingsGeneration`: `Index` only (`sidecar.go:184`, `:193`, `:207`) | the enrichment call holds the same leases in the same order and is the fence's second caller |
| fork `TaskHandler._run_artifact_enrichment` `task_handler.py:667-917` and helpers | none (runs unmodified) | `handle:213`, branch `:244-246` | side effects replaced by name at module boundaries (§2 Q2); no vendored edit. Its from-imports that matter for binding: `adjudicate_abstain_candidates` and friends `:56`, `RedisDistributedLock` `:58`, `DocumentService` `:39`, the three model resolvers `:43-47`, `LLMBundle` `:48` |

Not reached: `docStateUpdater.apply` (`doc_state.go:59-81`, document counts), `ingestion_task` rows, the canvas
pipeline, query mode, `web/`.

## 1. Goals / non-goals

Goals
- G1 Remove the plan refusal `artifact_enrichment` (`canonical_plan.py:403-405`) by running the fork's settle-time
  follow-up in the lab (D25): the sidecar runs `_run_artifact_enrichment` unmodified; Go is the only applier
  (every store write passes the validating gateway, the document stamp is a Go write).
  Sequencing: the refusal removal is a live switch (`vision_sidecar/` is bind-mounted into the lab, and a new
  `PlanResult` field may fail the deployed binary's plan validation), so every slice stays on the worktree branch and
  lands in one merge + one deploy after all slices pass, the refusal removal included in that merge.
- G2 Parity of outcome with the fork for a DONE document: the same group points (ordinary or vision), member
  stamps, GC, display panels and version stamp; a -1 follow-up never changes the parsed document's state.
- G3 Bounded VLM lane (D26): scripted responses in pins and unit tiers; live only at acceptance, after a sample and
  an estimate, under a per-run call cap and stop-on-error; a bounded re-queue of failed follow-ups.
- G4 Existing lab mechanisms first: ledger `task` row kind, NATS task type dispatch, run lease, tenant index lock,
  settings fence, gateway attempt kinds, the chat slot pattern, the object inventory, the purge.

Non-goals
- Visual graph (its own design after the RC-42 re-vendor, D25).
- The P3 heading-prefix re-embed: refused by the plan (`artifact_heading_prefix`), see Q10.
- The fork's resweep loop and its unbounded retry; the fork's Redis lock and decisions hash as such. Qualified by S6
  (`s6_backfill_marker_design.md`): config-change backfills (document PATCH and dataset update) are covered by the
  event-driven enrichment-due marker; a vendored enrichment-version constant bump is not (§7, S6 r1 F8).
- Web UI for enrichment state; `DocumentListItem` and `web/` untouched.
- Compensation of a failed enrichment attempt beyond what the fork's own idempotent re-run gives (§3).

## 2. Answers to the enumeration's open questions

### Q1 Task carrier: ledger `task` row + NATS type `fork_enrichment`

Decision: one row in the ledger `task` table (`entity/task.go:22-35`) per (document, expected version, parse
generation), `task_type = "artifact_enrichment"` (the fork's `ARTIFACT_ENRICHMENT_TASK_TYPE`), `from_page = to_page
= 100000000`, `digest = xxh64("<doc_id>:<expected_version>")` (the fork's digest, `document_service.py:1836-1838`),
`progress` 0 (queued) → 0.01 (claimed, "enrichment started") → 1 or -1 (terminal); every re-queue (the sweep's
bounded retry, the sweep's lane re-publish after a cap raise, Q8) sets it back to 0. `progress_msg` the handler's terminal text,
`retry_count` the re-queue counter (Q8), and
`chunk_ids` (longtext, unused by this row kind in the fork) holding the row's verdict as JSON:
`{"generation": <ingestion task pipeline_log_id>, "settings_generation": <profile generation>, "expected_version":
..., "vlm_model": ..., "vision_for_doc": bool, "published": bool}`, plus `"lane": {"cause": ..., "cap_used": N}`
on a lane -1 row (written by the handler with the terminal row) — the values every later reader needs (claim
checks, the document and stamp routes, the sweep) and that `entity.Task` has no column for. One row identity: the row
id is derived `ledgerID`-style from (ingestion task id, generation, digest, "enrich"), where the digest is the fork's
`xxh64("<doc_id>:<expected_version>")`. A row is therefore unique per (generation, expected version): a duplicate create
of the same id is a no-op; a new expected version on the same generation (a model pick, an analysis bump: the backfill
path) is a new digest, a new id and a new row, and the old row of that generation is marked -1 "superseded" by the
creator in the same transaction (one live row per generation). The NATS message is `TaskMessage{TaskID: <row id>,
TaskType: "fork_enrichment"}` on `tasks.RAGFLOW` (`common/task.go:24`), a wake-up only, like memory tasks (`:37-41`).

Why not a field on `ingestion_task`: it is one row per document (`uniqueIndex` `ingestion_task.go:22`), its status
machine is the parse's (claim, RUNNING, COMPLETED, purge candidates), and a follow-up that re-runs on a config
change without a re-parse needs its own status and digest.

How existing filters treat the row (all three are reasons to use this table, none needs a change):
- `SQLStore.Ledger` (`store.go:36`, `task_type = ''`): the enrichment row is not a "prior run" range; `Runner.Run`
  purges and re-ledgers ranges only (`runner.go:263-285`).
- `forkPurgeCandidates` (`fork_document.go:310`, `t.task_type = '' AND it.status IN (FAILED, STOPPED)`): an
  enrichment row at -1 never makes the document a purge candidate (the RC-45 shape, §3).
- `PurgeDocument` ledger delete (`purge.go:129`, `task_type = ''`): today it would leave enrichment rows behind
  after a delete or rerun. Change: `task_type IN ('', 'artifact_enrichment')` in the same transaction, plus the
  decisions rows (Q6). Reach: every purge caller in §0 (rerun, sweep, and the eight `Guard.Purge` sites: admin user
  delete, connector, dataset update, parse route, document delete, `RemoveDocumentKeepFile`, the PATCH `Reset`,
  dataset delete). Each is a document purge that already removes every point of the document, so removing its
  follow-up rows with them is the right scope; no caller is excluded. The widening deletes rows only; it never selects
  a document for purge (RC-45, §3.2).

Writers of the row: the enqueue (create, progress 0; -1 "superseded" on the generation's older row) in Go; the
publish and the sweep (`published`, -1 "abandoned", re-publish with progress 0 and `retry_count + 1`; the lane
re-publish of a capped row after a cap raise with `retry_count` unchanged, Q8) in Go; the handler
(progress 0.01 at claim, then -1/1, `progress_msg`, `process_duration`, `lane` on a lane -1) in Go; the purge (delete). Readers: the
handler's claim, the enqueue's in-flight check, the bounded sweep (Q8), acceptance queries. The sidecar never sees the
row (`TaskService` stays `Closed()`).

Dispatch: `handleAndExecute` gets a branch before `:497`: load the row (`task_type` must be `artifact_enrichment`,
else ack-skip), take the document's run lease (`leaseForkRun` as `:520-530`; `ErrLeaseUnavailable` → renew the
broker handle and return, as a duplicate delivery), claim (§3.1 step 3: the row is `published` with `0 <= progress <
1` on the current generation — a `0.01` row left by a crashed or lease-lost handler is a resume of the same row, not a
new need and not a stale row), run `runForkEnrichment` under the heartbeat, ack on a terminal row (1 or -1), nack on
an infrastructure error before any write (DB read, lease). A row already terminal at claim is acked as a duplicate
delivery. The heartbeat and `registerLease` are reused unchanged.

### Q2 Sidecar mode: `fork-enrich.v1`, the index-mode pattern

Decision: a new module `vision_sidecar/canonical_enrich.py` with `read_enrich_request`, `enrich`,
`serialize_enrich_result`, `endpoints`, dispatched from `canonical.main` by schema (`canonical.py:434-441`), isolated
with a new budget `BUDGETS["enrich"]` (`canonical_bootstrap.py:217`; proposed 3 h like index: a vision-ON TCM
document reads up to all its lates; the fork's lock lease is 1800 s but renewable). The mode loads
`load_index_modules()` (`:484-522`: Peewee denied, `REDIS_CONN = Closed()`, `set_progress`/`close_connection`
denied, `has_canceled` false) and runs, in this order:

```
gateway = Gateway(request["gateway_url"])
install_adapters(request, gateway)                       # canonical_index.py:530-578, unchanged, FIRST
set_engine_settings(settings, request["settings"]["qdrant"])  # :511-520: DOC_ENGINE_QDRANT True, settings.QDRANT
settings.docStoreConn = qdrant_connection(request["gateway_url"])   # :581; no create_idx (:790 is index-only)
install_vision_adapters(request, executor, TenantLLMService)  # :501-508, when vision_model_config is set
<enrichment overrides of Q2's table, after the two installers>
ctx = TaskContext(task=request["task"], limiters=..., callbacks=TaskCallbacks(progress=recorder.progress,
                  has_canceled=executor.has_canceled), recording_context=...)
set_task_language(ctx, rag_tokenizer)            # as index mode
if request["vlm_dry_run"]: return dry_run(ctx)   # loader + discovery only, never the handler (below)
await TaskHandler(ctx)._run_artifact_enrichment()  # the fork's run, unmodified
```

`set_engine_settings` and `docStoreConn` come before anything that reads the store: `DOC_ENGINE_QDRANT` defaults to
false in the sidecar process (`common/settings.py:172-177`), `resolve_vision_runtime` returns `(None, None)` while it
is false (`task_executor.py:464-465`) and the handler raises at `task_handler.py:808-809` for every vision-ON document
with groups; `_sparse_config` (`sparse_vector.py:85-94`) also keys the text sparse vector that `embedding([point])`
attaches to an ordinary group (`artifact_enrichment.py:1605`) on the same flag; the loader scrolls through
`settings.docStoreConn` (`:171`). Index mode does the same at `canonical_index.py:753` and `:789`.

Request (`REQUEST_FIELDS` of index mode minus `chunks` and `source`; plus the new fields):
`schema, request_id, scope, profile, task, collection, model_config (embedding), gateway_url, settings, object_keys,
embedding_batch_size, doc_bulk_size, vision_model_config|null, vlm_model_config|null, vlm_call_cap (int ≥ 0),
vlm_dry_run (bool), parse_generation (str)`. The three index-mode fields stay because `install_adapters` is called
unchanged: `Storage.__init__` reads `request["object_keys"]` and `request["vision_model_config"]`
(`canonical_index.py:384-385`) and the installer reads `embedding_batch_size` / `doc_bulk_size` (`:577-578`). Go
passes `object_keys` = the document's `fork_object_inventory` pairs (the same set `EnrichStorage` admits), and the two
batch sizes from the ingestor config as index mode does; index `Storage` is then replaced by `EnrichStorage` (below).
Every other `request[...]` the reused installers read is in the list: `CreditLedger.__init__` reads `task.id`,
`scope.doc_id`, `scope.kb_id` (`canonical_index.py:327-329`); `install_adapters` itself reads `scope` and `task.id`
(`:547`, `:557`, `:564`); `vision_model_lookup` reads `scope` and `vision_model_config` (`:459-460`);
`set_engine_settings` reads `settings.qdrant`. `install_chat_adapters` / `install_chat_resolver` (`chat_model_config`,
`:636-637`, `:713`) and index mode's `endpoints` (`:882-893`) are not called: the VLM slot is `vlm_model_config` and
the enrich module has its own `endpoints`. Neither `chunks` nor `source` is read by anything the mode reuses.
`task` is the fork task dict `forkTask` builds for a range (`runner.go:302`) with the sentinel pages; the handler
reads `ctx.parser_config`, `ctx.kb_parser_config`, `ctx.name`, `ctx.language`, `ctx.raw_task`, `ctx.embd_id`,
`ctx.tenant_embd_id`.

Side effects replaced by name (the boundaries the fork's own run crosses; none is an algorithm):

| Fork call | Where | Lab replacement |
|---|---|---|
| `RedisDistributedLock(key, timeout=1800, blocking_timeout=0)` `task_handler.py:707` | name from-imported into `task_handler` (`:58`), looked up there at the call | `task_handler.RedisDistributedLock = make_gateway_lease(holder)`: a factory with `RedisDistributedLock`'s call signature `(key, timeout=1800, blocking_timeout=0)`, bound to this call's holder, returning a `GatewayLease` (patching the bare class would lose the holder): `acquire()` True (`:708`), `renew()` = `GET /enrichment/lease` 200 → True (Go answers while the run lease context is alive); a lost lease answers 409 → `False` → the fork raises `_EnrichmentLeaseLost` (`:732`) and ends by the normal `except` at `:915-917` (progress -1 "lost the document lock", `lock.release()` no-op). `GatewayLease` sets `self.lost = True` on the 409. The fork keeps the lock as a local (`:707`), releases it in `finally` (`:918-919`) and the handler returns `None`, so the flag is unreachable from the return value: the replacement constructor records every instance on a per-call holder (`enrich()` creates it, passes it to the constructor's closure, and reads it after `await ..._run_artifact_enrichment()` returns); the mode reports `outcome = "lease_lost"` when the holder's instance has `lost` set, not from the progress text. A holder without an instance (the handler returned before `:707`) is not a lost lease |
| `DocumentService.get_by_id` `:691`, `:716`, `:822`, `:885` | `task_handler` imports the class (`:39`) | `DocumentService.get_by_id = staticmethod(enrich_doc)` → `GET /enrichment/document`: Go answers `run = "3"` (DONE), `process_begin_at = request["parse_generation"]` and `artifact_enrichment_version` (the stored column) only while `ingestion_task.status == COMPLETED`, `pipeline_log_id == generation`, `document.progress == 1`; otherwise `run = "1"`. The fork's three re-checks then abandon by themselves (-1, no stamp). The version is served because the stamp's rows-changed-0 path (`:905-913`) is a success only when `doc3.artifact_enrichment_version == stamp_version` (`doc3` = the `:885` read): a redelivery after Go wrote the column but before the terminal row would otherwise raise at `:913` |
| `DocumentService.update_by_id(doc, {"artifact_enrichment_version": v})` `:903` | same | `PUT /enrichment/version {version}` → Go re-checks the generation under the lease and writes the column (the only document write), returns rows-changed (0 when the column already equals `v`, as MySQL does); a refusal raises in the fork (`:904-913`) |
| `_bind_embedding_model` `:367-416` (`get_model_config_by_id`, `resolve_model_config`, `get_tenant_default_model_by_type` from the `task_handler` namespace `:43-47`; then `LLMBundle(...)` and the probe `encode(["ok"])` `:413`) | `task_handler` namespace | `task_handler.get_model_config_by_id` / `resolve_model_config` / `get_tenant_default_model_by_type` = request-answered resolvers returning `model_config` (embedding) with `api_key = model_key()`; any other (tenant, type, ref) → `SideEffectDenied`. (Index mode never calls `_bind_embedding_model`; it builds `LLMBundle` itself, `canonical_index.py:775-777`.) The probe is one embedding request before the ordinary writer (`:800`) and before the vision fallback writer (`:819`); the embedding endpoint is on the egress list for it. `install_model_construction` as index mode |
| `LLMBundle(tenant, config, lang)` (`llm_service.py:72-74`, embedding `:412`, vision `task_executor.py:478`, VLM `artifact_enrichment.py:1040`) | `LLM4Tenant.__init__` (`tenant_llm_service.py`) | its two side effects are `TenantLLMService.model_instance` (the `@DB.connection_context()` wrapper) and `TenantLangfuseService.filter_by_tenant`; `install_model_construction` (`canonical_index.py:522-526`) unwraps the first and makes the second return None. The parent body was read: nothing else in it touches Peewee or Redis, so one install covers all three bundles |
| `resolve_vision_runtime(ctx.raw_task)` `:807` → `get_vision_model_config_by_name` `task_executor.py:473` | `executor` namespace (from-imports `:90-99`) | `install_vision_adapters(request, executor, TenantLLMService)` (`canonical_index.py:501-508`), unchanged; sufficient only with `set_engine_settings` (above): the resolver returns `(None, None)` while `DOC_ENGINE_QDRANT` is false (`:464-465`) |
| `_resolve_adjudication_bundle` `artifact_enrichment.py:1026-1044` imports `get_model_config_by_id` from `tenant_model_service` at call time (`:1035`) | `api.db.joint_services.tenant_model_service` module attribute | `tenant_model_service.get_model_config_by_id = vlm_lookup(request)`: (tenant, IMAGE2TEXT, model id == `vlm_model_config.ref`) → the credential-free config + `chat_model_key(mode)`; else denied. A distinct patch point from the embedding one above and from `executor.get_model_config_by_id` (which `install_vision_adapters` sets to deny) |
| `_DecisionStore(kb_id, doc_id)` `:1108-1137` (Redis hash; constructed at `:1170`) | `artifact_enrichment` module attribute, looked up at `:1170` | `artifact_enrichment._DecisionStore = GatewayDecisionStore(kb_id, doc_id)`: `get(field) → (decision, ids) | None` via `GET /enrichment/decisions/{field}`, `put(field, decision, ids)` via `PUT`; `ids` is a list of strings or null (abstain stores `None`, `:1016-1023`, put at `:1182-1183`); same failure semantics as the fork (a failed read re-asks, a failed write is logged, `:1133-1137`). It counts the `stats.vlm.reused` hits (Q6) |
| `_adjudicate_candidate` `:1046-1091` (one `bundle.async_chat` per candidate `:1079`) | module attribute, looked up at `:1181` | `artifact_enrichment._adjudicate_candidate = bounded(orig, cap, stop_on_error)` (Q6). Nothing patches `adjudicate_abstain_candidates`: it is from-imported into `task_handler` (`:56`) and only `task_handler.adjudicate_abstain_candidates` would bind there; its call sits inside `except Exception` (`:778-780`), so no exception from it can stop the handler |
| `settings.STORAGE_IMPL.get(bucket=, fnm=)` (crops: `id2image` `base64_image.py:179` from `:1066`, `:1460`), `.obj_exist(bucket=, filename=)` (`img_id_exists` `base64_image.py:203` from `:1181`/`:1072`), `.put(bucket=, fnm=, binary=)` bound as `partial(put, tenant_id=tenant_id)` (`image2id` `base64_image.py:122` from `:1485-1491`) | `common.settings` | `EnrichStorage` (new class, same method shapes as index `Storage` `canonical_index.py:375-409`): `get(self, bucket, fnm, *a, **kw)` admitted for objects in the document's inventory (`object_keys`); `obj_exist(self, bucket, filename)` → `GET /objects/exists`, same set (index `Storage` has no `obj_exist`: `partial(settings.STORAGE_IMPL.obj_exist)` at `:1181` raises `AttributeError` out of the lane; a wrong keyword would be caught by `img_id_exists` as False → `no_crop` → a stamped skip, `:1072-1075`); `put(self, *, bucket, fnm, binary, tenant_id=None)` admitted for bucket `kb_id`, `tenant_id == scope tenant`, key `^[0-9a-f]{16}\.display\.v3$` (`GROUP_DISPLAY_VERSION = "v3"`, `:1372`), returns True (`image2id` fails closed on None only with `fail_closed=True`; the panel passes False); `delete` denied. A refusal is `SideEffectDenied` (a `BaseException`), so the panel's best-effort handler cannot swallow it (R4) |
| `settings.docStoreConn` | `common.settings` | `qdrant_connection(gateway_url)` (`:581-597`), assigned by the mode (above); `set_engine_settings` before it |
| `SqlMigrationStateStore` seams (`_assert_text_lexical_writable` runs on every insert `qdrant_conn.py:1687`, set `:1419` and delete `:1435`; reads `/state/<name>`) | `install_adapters(request, gateway)` `:530-578` | called first, unchanged; it also sets `DocumentService.get_by_id` (`:566`) and `settings.STORAGE_IMPL` (`:576`), so the enrichment overrides above are installed **after** it |
| `ctx.progress_cb` = `partial(callbacks.progress, task id, from_page, to_page)` (`task_context.py:283-288`); calls are `progress_cb(prog=-1, msg=...)` and `progress_cb(1.0, msg)` | TaskCallbacks | `EnrichRecorder.progress(self, task_id, from_page=0, to_page=-1, prog=None, msg="Processing...")` — the bound signature of `ProgressRecorder` (`canonical_index.py:421-423`); records every `(prog, msg)`, never raises. A -1 is an outcome, not `parser_failure` (index mode's `check()` `:426-428` would fail the call), and the lease-lost -1 (`:916`) is not a terminal outcome at all (Q4) |
| `ctx.has_canceled_func` | `executor.has_canceled` | false (Go cancels by killing the process and the gateway refuses mutations of a cancelled attempt, as index mode) |
| `DocumentService.credit_task_chunks`, `TaskService.*` | `install_adapters` | not reached by the enrichment run; left as index mode installs them (deny on a foreign task) |

Result: `{schema, request_id, scope, profile, outcome: "done"|"abandoned"|"lane_failed"|"lease_lost"|"dry_run",
progress_msg, stamp_version|null, stats: {chunks, unplaced, groups, vlm_groups, vision_written, ordinary_written,
gc_removed, stamps_cleared, vlm: {calls, reused, errors, stopped_at_cap, candidates}}, executed}`. `done` requires a
stamp the gateway accepted (Go cross-checks the stamp it wrote against `stamp_version`, as `checkTOCResult` does for
the TOC id). `lease_lost` comes from the `GatewayLease.lost` flag read through the holder after the handler returned;
Go treats its own lease context as authoritative regardless of the string (Q4). `stats.vlm.calls/errors/stopped_at_cap` come from the wrapper, `reused` from
`GatewayDecisionStore.get` hits (the fork's `stats` dict is local to `adjudicate_abstain_candidates` and surfaces only
inside `ResidualVlmLaneError`).

Dry run (`vlm_dry_run` true): the mode does not call the handler. After the installers it runs, itself,
`load_ordered_chunks_for_enrichment(tenant, kb, doc, grouping_effective_parser_config(...))` (the loader, a scroll),
`discover_artifact_groups(ordered_chunks, doc_id)` and `discover_abstain_candidates(ordered_chunks, doc_id,
grouped_ids)` (pure, `:642-789`) — the same three calls the handler makes at `:741-767` — and returns `outcome =
"dry_run"` with `stats.chunks/unplaced/groups` and `stats.vlm.candidates`. No model call, no writer, no lock, no
`get_by_id`; the gateway attempt for a dry run carries `Enrichment` with `DryRun: true`, under which the gateway admits
a read allow-list only — `GET /`, `GET /collections/<c>`, `GET /collections/<c>/exists`, `POST .../points/count`,
`POST .../points/scroll`, the retrieve `POST .../points`, `GET /state/<name>`, `GET /objects/get`, `GET
/objects/exists` — and refuses everything else before any check runs (including `GET /document/status`, the index-mode
answer to `DocumentService.get_by_id` at insert time, `state.go:207`: the enrichment run never reaches it, because the
enrichment override of `get_by_id` replaces index mode's and the group writers call no `chunk_service` insert, they
hard-code `available_int` 1): every `mutation: true` route of `routes`
(`gateway.go:492-509`: collection create and PATCH, `PUT .../index`, `PUT .../vectors/<n>`, `PUT .../points`, `POST
.../points/delete`), the three enrichment Qdrant routes (payload set, payload delete, retrieve excepted), and the
handlers outside that table (`ServeHTTP` `:334-353`): `POST|PUT|DELETE /state/<name>` (`serveState`, `state.go:68`,
`:79`), `PUT /task/chunk_ids` (`serveCheckpoint:123`), `/objects/put`, `/objects/delete`, `PUT /llm_cache`
(`llmcache.go:155`), `PUT /enrichment/version`, `PUT /enrichment/decisions/<field>`. The choke is one predicate at the
top of `ServeHTTP`, not a flag on the Qdrant table, so "zero mutations" is enforced by Go, not only by the mode's
control flow (pin P63). (r0's `DryRunStop` raised from the adjudicator could not stop the handler: the call is inside
`except Exception` at `:778-780`.)

Egress allow list (`endpoints`): the gateway, the embedding endpoint (the `_bind_embedding_model` probe
`encode(["ok"])` `:413` and the ordinary writer's `embedding`), the vision endpoint when `vision_model_config` is set,
the VLM endpoint when `vlm_model_config` is set (`allow_endpoint` per pair as `run_index_mode` `canonical.py:406-414`).
A dry run allows the gateway only.

Vendored changes: none. Everything above is a module-attribute replacement at the same kind of boundary index mode
already uses (`install_adapters`, `install_chat_resolver`, `install_vision_adapters`).

### Q3 Gateway attempt kind `Enrichment`

`forkindex.Attempt.Enrichment *EnrichmentAttempt` with, computed by Go before the call under the leases:
`TextChunkIDs` (every text point of the document that is not a group and not compiled: a scroll with
`doc_id`, `must_not exists artifact_group_kind, compile_kwd`, payload `id` only, paged), `VisionPointIDs` (every vision
point of the document, payload `id` only), `ObjectKeys` (the inventory rows), `VisionCollection`, `VisionSettings`
(snapshot), `VLM *ChatModel` (for the decisions route, nil when the lane is off), `DryRun bool`. `Chunks`/`Objects` of
the canonical kind stay empty; `pointIDs` is therefore empty and every canonical-path check falls through to the
enrichment branch.

Two id sets per point, never one. The fork's external id is xxh64 hex (chunk `chunk_identity.py:38`, group
`artifact_enrichment.py:608`, region `:1655-1666`) and stays in payload `id` (`qdrant_conn.py:955-957`); the HTTP point
id is `uuid5(NAMESPACE_URL, "ragflow:"+external)` unless the external id already parses as a UUID
(`_to_qdrant_point_id` `:213-225`). Upsert bodies carry both; `set_payload`, `delete_payload` and `delete` bodies carry
storage ids only (`:1421`, `:1437`, `:1897-1904`, each from `_fetch_scoped_payload` `:1383-1400` or the scroll's
`_extract_storage_point_id`). So `TextChunkIDs` and `VisionPointIDs` are external sets read from payload `id` by Go's
scroll, and every check on an HTTP `points` list compares against `{visionStorageID(x) | x ∈ set}` (`visionunits.go:89-91`
is the same uuid5); every check on a payload list (`source_chunk_ids_kwd`, `artifact_group_region_ids`) compares
against the external set.

Payload checks of this kind are required-keys-and-scope checks, not `StrictObject` over the payload: the fork sends
more (`docnm_kwd`, `display_members_json`, `artifact_group_n`, `artifact_group_ord`, the `tokenize` fields
`content_with_weight`, `content_ltks`, `content_sm_ltks`, and the `*_vec` fields `_make_point` pops into the vector map)
and those are forwarded. The vector map is strict (the existing `textVectorShape` `gateway.go:872-886`: dense, sparse
and text_lexical, all three or none with the generation marker; and the vision `StrictObject`).

Every writer the fork's run makes, the route it uses, and the verdict (W = new admission, R = already admitted):

| # | Fork writer | Qdrant/gateway request | Verdict |
|---|---|---|---|
| W1 | ordinary group insert `build_and_index_ordinary_groups:1585-1608` (`insert` → `_make_point:948`) | `PUT /collections/ragflow_<t>/points` | `checkUpsert` enrichment branch, per point: payload `vision_scope_kwd == "group"` (`VISION_SCOPE_FIELD`, `vision_rag.py:41`, `:54`; set at `:1591`), `artifact_group_kind` non-empty, `artifact_group_id == payload.id` (`:1587`, `:1592`), HTTP point id `== visionStorageID(payload.id)` (`visionunits.go:89-91` is exactly `uuid5(NAMESPACE_URL, "ragflow:"+id)`, the storage id `qdrant_conn.py:225`), `kb_id`/`doc_id` of the attempt, `available_int` the JSON number `1` (compared as `json.Number`, as `gateway.go:826-828`; the fork hard-codes `1` at `:1597`), `source_chunk_ids_kwd` (`VISION_SOURCE_CHUNK_IDS_FIELD`, `:40`; set at `:1596`) a non-empty list of external ids ⊂ `TextChunkIDs`, `img_id == ""` (`:1598`), `display_img_id` either `""` or `<kb_id>-<key>` of an object this attempt's `/objects/put` journaled, `textVectorShape`; other payload keys forwarded. The gid itself is not recomputed: `_member_key` (`:333-346`) needs `docling_self_ref` and tag-matched blocks of each member; membership ⊂ this document's chunks plus the uuid5 binding is the scope guarantee (the TOC check recomputes its id because it can, `toc.go:345`) |
| W2 | vision group insert `build_and_index_vision_groups:1763-1791` | `PUT /collections/<vision>/points` | `checkVisionUpsert` enrichment branch (the unit branch `:261-325` refuses an unknown id, which a group id always is): W1's payload rules (`:1768`, `:1773-1776`) plus `artifact_group_region_ids` (`:1774`) a non-empty list of external ids ⊂ `VisionPointIDs`; vector map by the existing vision rule (`visiongateway.go:297-299`): `StrictObject` over `vision_dense`, `vision_late`, `sparse`, `vision_global`, with `vision_dense` and `vision_late` required — `_make_point` always adds `sparse` to a vision point (`qdrant_conn.py:963-966`) and `vision_global` only when `vision_search_stages(pc) >= 3` (`:1714`, `:1785-1787`). The gateway does not tie `vision_global` to the stage: the settings snapshot carries `vision_quantization, vision_sparse_mode, vision_sparse_model_id, vision_retrieval_id` only (`visionSettingKeys` `:37`), and a `vision_global` vector on a collection whose schema lacks it is a Qdrant error, not an admission gap (stated non-check). `available_int == 1` (hard-coded for both writers; a disabled document loads no chunks, loader condition `:165`, so it mints no group — the unit path's live-status rule `:283-290` does not apply here); `visionSettings: true` keeps the create-time settings fence (`checkVisionSettings:222-240`) |
| W3 | text-twin delete `:1796` (`delete({"id": gid})` → scroll then `POST .../points/delete` with a `points` list of storage ids, `qdrant_conn.py:1885-1906`) | `POST /collections/ragflow_<t>/points/delete` | `checkDelete` enrichment branch: for each storage id not in the journal, a backend retrieve of the id on that collection; admitted iff the point does not exist (a twin that was never written: the fork's scroll returns nothing, so no delete is sent, but the check must still be defined) or its payload has `doc_id == attempt.DocID` and `vision_scope_kwd == "group"`. A tier0 chunk id or another document's group is refused |
| W4 | GC of stale groups `gc_stale_group_points:1836-1862` (search filter `{"doc_id": [doc], "vision_scope_kwd": ["group"]}` `:1848`, then `delete({"id": [stale...], "doc_id": [doc]})`, both collections) | same route, text and vision | W3's rule (the fork's own `doc_id` condition is re-read by Go from the points) |
| W5 | member stamps `set_payload_fields:1421` (`:1614-1618`, `:1798-1802`) | `POST /collections/ragflow_<t>/points/payload` (new route) | body `{points: [storage id], payload: {...}}` with keys exactly `{artifact_group_id, artifact_group_ord}`, `points` ⊂ `{visionStorageID(x) | x ∈ TextChunkIDs}` (one point per request: `_fetch_scoped_payload` then `set_payload(points=[storage_id])`), `artifact_group_id` a gid whose W1/W2 point this attempt journaled, `artifact_group_ord` a non-negative integer (the fork's `enumerate` from 0, `:1614`) |
| W6 | stale stamp clear `delete_payload_fields:1437` (`gc_stale_member_stamps:1921-1925`) | `POST /collections/ragflow_<t>/points/payload/delete` (new route) | body `{points: [storage id], keys: [...]}` with keys exactly `{artifact_group_id, artifact_group_ord}` and `points` ⊂ `{visionStorageID(x) | x ∈ TextChunkIDs}` |
| W7 | display panel `image2id` `:1485-1491` → `EnrichStorage.put(bucket=kb, fnm=<gid>.display.v3, binary=, tenant_id=)` | `POST /objects/put?bucket=<kb>&key=<gid>.display.v3` | admitted when the key matches `^[0-9a-f]{16}\.display\.v3$` and the bucket is `kb_id`; Go `RecordObject` before the put (`visionAttempt` pattern `runner.go:588-593`) with `task_id` = the enrichment row id |
| W8 | version stamp `:903` | `PUT /enrichment/version` | Go-only write (Q5) |
| W9 | decisions `_DecisionStore.put(field, decision, ids)` `:1182-1183` | `PUT /enrichment/decisions/{field}` | field `^[0-9a-f]{16}$` (`_decision_field` xxh64, `:1095-1105`), value `{decision ∈ merge|split|abstain, ids: [str] | null}` (abstain stores `None`, `:1016-1023`), size-bounded; refused when `VLM == nil` |
| W10 | heading-prefix re-upsert of existing chunk ids `reembed_heading_prefixes_for_doc:944-952` | `PUT .../points` of a canonical id | **not admitted** (Q10): refused by the plan when the flag is on; with the flag off the branch still runs when any loaded chunk carries `heading_prefix_kwd` (`task_handler.py:865-867`: `hp_enabled or hp_has_markers`), as the rollback of a toggled-off flag — the gateway refuses that upsert and the attempt ends -1 "gateway refused: heading-prefix rollback" (named refusal, §3.2; pin P59). Not reached on TCM (D22 and Q10: no lab point carries `heading_prefix_kwd`) |
| W11 | `_ensure_text_indexes` on every non-vision insert (`qdrant_conn.py:1699-1700`): the `content_with_weight` text index only (`TEXT_INDEX_FIELDS` `:61`, loop `:881-896`); the filter indexes are not sent by an insert (`ensure_filter_indexes:905` runs on a collection create and from the operator script, never on a request, comment `:63-66`) | `PUT .../index` for `content_with_weight` | R: `checkPayloadIndex` (`:617-641`), the same request the parse inserts send. The RC-40 fields reach `checkPayloadIndex` only through a collection create, which this path never performs (W13); nothing in this slice depends on the `textFilterIndexes` widening (§6) |
| W12 | `_ensure_sparse_schema` on insert (`:1698`) | `PATCH /collections/<c>` | R: `checkSparsePatch` / `checkVisionSparsePatch` |
| W13 | `create_idx` of the vision collection | — | not reached: the vision writer inserts into an existing collection; a missing collection makes `index_exist` false and the vision writer fall back (`retrieve_vision_vectors:1341`) |

Reads the run makes, admitted as reads on both collections (as scroll and count are today, `gateway.go:505-506`):
`POST .../points/scroll` (loader `:170-179`, GC `:1841-1844`, stamp GC `:1900-1903`, delete's own scroll), `POST
.../points/count`, `GET /collections/<c>` (`index_exist`), `GET /state/<name>` (the migration state seams
`install_adapters` installs; the `POST|PUT|DELETE /state/` writes stay admitted as in index mode on a real run, they
are the fork's own text-lexical marker bookkeeping, and are refused on a `DryRun` attempt like every other write, Q2),
and the new `POST /collections/<c>/points` (retrieve:
`get:1300`, `retrieve_vision_vectors:1347`, `_fetch_scoped_payload:1388` before every set/delete, `get_points_payloads:1454`).
Retrieve is admitted unscoped like scroll: the body names ids, the sidecar already sees every payload through scroll,
and the Python scope check (`_fetch_scoped_payload:1407`) is defence in depth. `GET /objects/get` admitted for
`ObjectKeys` (the document's inventory, not a range's canonical objects); `GET /objects/exists` new, same set.

Refusal policy for this kind: any refusal fails the attempt (`gateway.Refusal()` non-nil → `outcome` is not
`done`, Go records -1 "gateway refused: …"). Precedence: Go reads `gateway.Refusal()` before it classifies the process
result. A refused request that raised `SideEffectDenied` (a `BaseException`, `canonical.py:40`) ends the sidecar
process with a non-zero exit and no result document; that case is the refusal row, never the retryable "sidecar
failure" row (§3.2, Q8, pin P62). The sidecar-failure row covers a non-zero exit, a deadline or a missing result with
`Refusal() == nil` only. Index mode tolerates refusals the fork swallows; here the one swallowed path is the panel put
(`fail_closed=False`), and a refused put is an admission gap that must surface, not an OCR-only panel.

Compensation: none for this kind (§3). The journal still records every admitted mutation (`journalIntent`) for the
W3/W5 checks and for the audit log (`OnForward`).

### Q4 Single-flight and fences without Redis

| Fork mechanism | Lab mechanism | Where |
|---|---|---|
| Redis lock `artifact_enrichment::{kb}::{doc}` (1800 s, renewed by `cancel_check`) | the document's run lease `forkrun_<doc>` (`lease.go:19-48`), held by the enrichment handler for the whole call; the same lease every parse run (`fork_document.go:267`), the purge (`purge.go:291`) and the sweep (`fork_document.go:350`) take through `HoldRunLease`, and that the backfill's row create (Q1 supersede) takes too, so a reparse, a purge, a supersede or a second enrichment cannot interleave. `GatewayLease.renew()` is answered from the lease context (`held.Err()`): 200 while alive, 409 once lost. Go's decision is authoritative: when the lease context is done at the end of the call (`LeaseLost(ctx, err)` / `held.Err() != nil`) the handler writes no terminal row and leaves the message for redelivery, as `runTask:875-878` does, whatever the sidecar's outcome string says; the fork's own path on a 409 is `_EnrichmentLeaseLost` → `progress_cb(-1, "lost the document lock")` → normal return (`task_handler.py:915-917`), which the recorder sees as a -1 that is **not** a terminal outcome (`outcome = "lease_lost"` from the `GatewayLease.lost` flag, read through the holder of Q2 after the handler returned). The redelivered message claims the same row at `0.01` and resumes it (Q1, §3.1 step 3) | handler |
| `doc.run == DONE` (`TaskStatus.DONE = "3"`, `constants.py:118`) re-checks and `process_begin_at` parse generation | `ingestion_task.status == COMPLETED` and `pipeline_log_id == row.generation` (from the row's `chunk_ids` JSON, Q1) and `document.progress == 1`, read by Go at claim (abandon -1 "stale" before any sidecar call), served live on `GET /enrichment/document` (`run = "3"` while they hold, else `"1"`), and re-read inside `PUT /enrichment/version` under the lease (the fork's re-check "immediately before the stamp", `:887-892`). The generation is the ingestion task's `PipelineLogID` at row create (`Scope.Generation`, `runner.go:218`) | row create, handler, gateway |
| tenant index lock `forkindex_<collection>` | held as index mode (`sidecar.go:216-225`): the settings fence needs it, and the fork's `_ensure_*` calls on insert touch collection schema | sidecar `Enrich` |
| vision runtime lease | **not taken**: the vision writer makes no encode; `pool_multivector_rows` / `pool_multivector_toolkit` are numpy over stored lates (`vision_retrieval_model.py:782-830`) and `retrieve_vision_vectors` is a Qdrant read. The vision endpoint stays on the egress list only because `LLMBundle` construction for `vision_retrieval` may probe it; the acceptance run reads the Jina runtime's request log for the document's window and, if any encode request appears, the lease is added before the tenant lock as index mode does (`sidecar.go:166-180`) | sidecar `Enrich` |
| settings generation | `checkSettingsGeneration` with `SettingsGeneration` read at enqueue; mismatch → -1 "settings changed; re-run" (a retryable cause, Q8) | sidecar `Enrich` |

Ordering: run lease (handler) → claim checks → tenant lock → settings fence → gateway → sidecar → stop gateway →
lease gate (`held.Err() != nil` → no terminal row, return for redelivery) → refusal check → process result → outcome/stamp
cross-check (§3.1 step 5 (i)–(iv), the same order) → terminal row write → release.

Amendment 2026-11-02 (A1, operator): the vision-runtime-lease rule above is scoped to **vision (image) encodes**.
A1's vision-on run showed 65 text encodes and 0 image encodes on the shared jina runtime in the enrichment window:
the ordinary GROUP writer embeds the group text (a figure with its caption or legend, stitched text) with the
dataset's text model, which is part of enrichment by design. Text encodes take no vision runtime lease, as index mode
does for a vision-off range; the lease stays not taken. The acceptance criterion is "no image encode in the window"
(`acceptance/acceptance.md`).

### Q5 Version column, clear on reparse, copier

- `entity.Document.ArtifactEnrichmentVersion *string` `gorm:"column:artifact_enrichment_version;size:32"`
  (the fork's column size; the Peewee side already declares it in `db_models.py`; shared-schema rule: both sides
  recreate by column, no index involved).
- Writers: (1) the gateway's `PUT /enrichment/version` (success path only, value `^[0-9A-Za-z.]{1,32}$` and the
  generation re-check); (2) `resetDocumentForRun` (`ingestion_task_service.go:277-300`) sets it to `""` in the same
  UPDATE as `process_begin_at` — the fork's `begin2parse` clear (`document_service.py:1462-1476`) at every real parse
  start, including a non-fork document (harmless: the column is nullable and unread there); (3) the purge does not
  touch it (the fork's `_purge_document_chunks` does not either). No other writer: the sidecar's
  `update_by_id` is the gateway call above.
- Readers: the enqueue and the sweep (`stored == expected` → skip, the fork's skip-queue #1 `:1812-1814`);
  acceptance queries.
- Expected version: not ported to Go. Plan mode runs the fork's `expected_artifact_enrichment_version`
  (`vision_rag.py:207-234`) and `is_artifact_enrichment_enabled_for_doc` (`:149-179`) already (the refusal reads
  them); `PlanResult` gains `enrichment: {enabled: bool, expected_version: str, vlm_model: str, vision_for_doc:
  bool}` (`plan.go:65-76`, `canonical_plan.py` serializer, `CallPlan` validation: version pattern as above, model
  `^[0-9a-f]{32}$|^$`). `vision_for_doc` is the raw `is_vision_enabled_for_doc(doc, kb)` the vision writer gates on
  (`task_handler.py:797`), not `plan.Vision` (which also requires `_supports_vision_sidecar_indexing`,
  `canonical_index.py:435`): a vision-ON KB with a document type the sidecar does not render has `plan.Vision`
  false but still needs the vision model resolved for the writer, or `resolve_vision_runtime` (`:807`) would fall
  into the denied lookup and raise at `:809` whenever groups exist. Go resolves the vision model on
  `vision_for_doc`; the enrich request reader refuses `vision_inputs` by name when `vision_for_doc` and
  `vision_model_config` disagree.
- Where the verdict is kept: the parse run records the plan's `enrichment` verdict on the enrichment ledger row
  (`chunk_ids` JSON, Q1) when it creates the row, before `completeTask` (§3.1). A plan request carries the full
  source (`planRequest`, `runner.go:655-660`, `Source` = base64 of up to 128 MiB), so neither the row sweep nor the
  claim ever re-plans a row: they read it. Amended by S6: the marker pass plans pending enrichment-due markers only
  (one plan per marker, written by a document PATCH or a dataset update that changes an enrichment key, because the
  expected version changed with the config); rows are never re-planned. That one source read per marker is accepted
  (no config-only plan variant: new machinery).
- Copier: keeps dropping the column (`columns.go:256`), now on purpose: a copied document's stored points are
  re-parsed in the lab, and a copied stamp would skip the follow-up on content the lab never enriched. The manifest
  text `:44` gets the reason.
- `DocumentListItem` (`document.go:48`) and `web/` unchanged.

### Q6 VLM slot, per-run call cap, stop-on-error, decisions cache

Slot. `vlm_model_config` in the enrich request, the chat slot's shape (`CHAT_MODEL_FIELDS`, `canonical_index.py:53`:
`ref, llm_factory, llm_name, model_type, api_base, max_tokens, mode`) with `model_type = "image2text"`. Go resolves
the KB's `artifact_enrichment_vlm_model` (a 32-hex `tenant_model` id, TCM `62812a38b00c11f1b27127838a5dd4f4`) through
a new `Models.Image2TextConfig` that shares `ChatModelResolver.byID` internals but requires the IMAGE2TEXT capability
bit (the fork's `get_model_config_by_id(tenant, IMAGE2TEXT, id)`); `ChatEndpoint(config, ChatMode, ChatStubURL)`
applies stub/cloud exactly as the TOC slot (`chatmodel.go:312-330`); cloud requires the chat key file before any
work (`requireChatKey`, `runner.go:474-488`); the sidecar reads the key with `chat_model_key(mode)` (`:618-630`).
`vlm_model_config` is null when the lane is off (`artifact_enrichment_vlm_model` empty) and the fork's own gate
(`:763`) then skips the lane. The plan's `enrichment.vlm_model` tells Go whether to resolve it. The gateway attempt
carries `VLM = &ChatModel{Name, Mode, InputLimit}` for the decisions route.

Cap and stop-on-error (D26; the fork has neither). Where: the sidecar wrapper installed as
`artifact_enrichment._adjudicate_candidate` (looked up in that module at `:1181`, so the patch binds; the model calls
leave the sidecar directly, not through the gateway, so Go cannot count them; the wrapper is the one place that sees
each call). Not `max_calls`: it is positional over candidates (`:1167`, `:1173-1175`), counts reused decisions as
slots, and its overflow **abstains and still stamps** the version — a silent permanent truncation. Wrapper semantics:
a counter of real calls (a cache hit never reaches the wrapper: `store.get` at `:1178` precedes `:1181`); when `calls
== cap` or after the first `error` decision, every further candidate returns `("error", None)` without a call; `error`
is not a settled decision, so nothing is stored for it (`:1182`); the fork then raises `ResidualVlmLaneError` at the
end (`:1193-1197`), the handler keeps the settled merges, writes the groups, ends -1 and does not stamp (`:896-902`).
Result stats: `calls`, `errors`, `stopped_at_cap` from the wrapper; `reused` from `GatewayDecisionStore.get` hits
(the fork's `stats` dict is local to `adjudicate_abstain_candidates` and surfaces only inside the error). `vlm_call_cap`
comes from the lab config `fork_sidecar.enrichment_vlm_call_cap` (default 0: a document with a VLM model and at least
one cache miss ends -1 "lane: capped", with `lane.cap_used` recorded on the row, until the operator raises the cap
(an ingestor restart: the config is read at start) and the sweep re-publishes the row (Q8: the cap is not part of the
expected version, so raising it changes neither the digest nor the row id); the deterministic groups are
still written; a document whose every candidate is already settled in the store stamps under cap 0, which is the
intended reuse). A -1 for cap or error is not auto-retried at the same cap (Q8). Nothing patches `adjudicate_abstain_candidates` itself; if a later slice
needs to, the binding is `task_handler.adjudicate_abstain_candidates` (from-import at `task_handler.py:56`).

Decisions cache. `GatewayDecisionStore(kb_id, doc_id)` with `get(field) → (decision, ids) | None` and `put(field,
decision, ids)` (the fork's `_DecisionStore` shape, `:1108-1137`) over `GET|PUT /enrichment/decisions/{field}`; Go
stores rows in a new table `fork_enrichment_decision (kb_id, doc_id, field, decision, ids_json NULL, model_name,
BaseModel)` with primary key `(kb_id, doc_id, field)`, `field` `^[0-9a-f]{16}$`, `decision ∈ merge|split|abstain`,
`ids_json` a JSON list of strings or NULL (abstain) — SQL rather than
the Kvrocks LLM cache route because the fork's hash has no TTL (`:1197-1200`: kept across complete runs) and the
purge must delete it with the document (the field already encodes `parse_generation`, so a reparse never hits; the
rows are dead weight after it and the purge removes them). Writers: the gateway PUT (attempt with `VLM` set, field
pattern, value shape), the purge DELETE. Readers: the gateway GET, the acceptance estimate (count of settled
decisions per document = what a re-run will not pay for).

Estimate before the full TCM run (D26). `vlm_dry_run = true`: the mode itself runs the loader, `discover_artifact_groups`
and `discover_abstain_candidates` (pure, `:642-789`) and returns `stats.vlm.candidates` per document; it never enters
`_run_artifact_enrichment`, makes no model call and no write, and the gateway attempt (`DryRun: true`) admits the read
allow-list of Q2 only: every write, on the Qdrant table or outside it (`/objects/put`, `/state/` writes, the
enrichment routes), is refused (pin P63). The estimate is `Σ_docs max(0, candidates − settled decisions) × (tokens per call measured on the
sample)`.

Scripted responses. Pins (Go): an `httptest` VLM endpoint in the sidecar tests' fake and in the gateway tests (the
Go side never calls the model; its pins cover the slot, the cap plumbing and the result shape). Unit tier (sidecar,
lab image unittest): the chat stub (`vision_sidecar/harness/chat_stub.py`) in strict mode. The stub hashes the whole
canonical body (`request_hash`), which for this lane includes the member crops as data URIs — a fixture per crop set
is brittle. Harness change (the one in this design): a stub rule kind `adjudication` keyed on the user message's
locator JSON (`{"member_ids", "reason"}`, `:1077`) that answers a scripted `merge|split|abstain` body, plus the
existing `http500` / `error_text` rules for the stop-on-error pin. Fixtures and transcripts stay in the stub's
directories.

### Q7 Display panel object: purge and inventory

The put is `EnrichStorage.put(*, bucket, fnm, binary, tenant_id=None)` (`image2id` binds `tenant_id` and calls
`bucket=, fnm=, binary=`, `base64_image.py:122`, `artifact_enrichment.py:1487`) → `/objects/put` with
`RecordObject(doc, kb, enrichment row id, bucket, key)` before the store (W7), so the
object is in `fork_object_inventory` whether or not the group point is later written, and `PurgeDocument` removes it
from the inventory (`purge.go:68-74`) as well as through the point's `display_img_id` (`imageRefs:142-157`). Window:
after a remint, the old group's panel is unreferenced (the GC deletes the point, not the object) and stays in the
bucket until the next purge of the document; stated as accepted (the fork leaks it forever: `restitch_group_displays`
has no caller). A refused put fails the attempt (Q3), never an OCR-only panel.

### Q8 Re-queue bound

The fork re-queues at every settle poll with no backoff and no cap (`_resweep_artifact_enrichment:1988-2011`). Lab:
- In-run: stop-on-error and the call cap (Q6).
- Across runs: `task.retry_count` on the enrichment row. A -1 with a retryable cause (gateway backend failure,
  settings changed, sidecar failure with `gateway.Refusal() == nil` — process error, deadline, missing result —,
  transient store error) is re-published by the sweep as the same row: progress back to 0, `retry_count + 1`, after
  the sweep interval, up to `enrichment_max_retries = 3`; then the row stays -1 "retries exhausted" and a warning
  names the document. A lease lost mid-run writes no terminal row at all (Q4): the redelivered message resumes the
  `0.01` row, which is neither a retry nor a `retry_count` increment. Not retried by the sweep: `abandoned` (stale
  generation: the new parse enqueues its own row), `lane_failed` by cap (except the cap-raise rule below), model error
  or unresolvable model, a gateway refusal (an admission gap: a bug, not a transient; a refusal has precedence over the
  process exit code, Q3). The sweep reads a -1 row's class from a `cause` field the handler writes into the row's
  `chunk_ids` JSON with the terminal row (`retryable`, `lane`, `refused`, `abandoned`, `superseded`, `exhausted`), never
  from `progress_msg`.
- Recovery of `lane_failed` (S4 design line): the cap is lab config, not part of the expected version, so raising it
  leaves the digest and the row id unchanged, and a model fix that keeps the model id does the same; the backfill path
  (Q5) therefore cannot start the second run — a duplicate create of the same id is a no-op (Q1). The sweep, under the
  document's run lease (`HoldRunLease`, like the backfill create, §3.3), re-publishes a -1 row of the current
  generation (ingestion task COMPLETED, `pipeline_log_id == row.generation`) whose `lane.cause == capped` and
  `lane.cap_used <` the configured cap: progress 0, `published true`, `retry_count` unchanged (the lane failure was
  not a transient), one message; the next claim treats it as a queued row and the run records the new `cap_used`. Only
  that rule returns a lane row to 0; a plain duplicate create of a progress-0, `0.01` or progress-1 row, and any create
  for an id that already exists, stay no-ops (pins P61, P6). `lane.cause ∈ {error, unresolvable_model}` is not
  re-published at all; with the same model id it is recovered by a re-parse of the document (a new generation and row),
  and a model **change** (new id) is a new digest and a new row through the backfill, as before (P55).
- Crash window between the row create and the publish: the row is created with the plan verdict before
  `completeTask` and `published: false`; the publish happens after `completeTask` returned nil and sets
  `published: true`. A bounded sweep beside `sweepForkPurges` (`fork_document.go:321-342`, same ticker) handles rows
  with `published: false` by the ingestion task's state, read under the document's run lease:
  - `status == COMPLETED` and `pipeline_log_id == row.generation` → publish (set `published: true`);
  - `pipeline_log_id != row.generation` (a newer parse owns the document), or `status ∈ {FAILED, STOPPED}` (the
    parse of this generation ended without completing) → -1 "abandoned";
  - otherwise (`RUNNING`, or any non-terminal status, with the row's generation) → leave the row unpublished; this
    is the live parse's own row in the window between its create (step 2a, task still RUNNING) and its publish.
  The sweep also re-publishes -1 rows with `retry_count < max` and a retryable cause (progress back to 0,
  `retry_count + 1`, the dataset's live settings generation: a vision-settings change re-parses no parsed document,
  so the parse's generation would fail every retry's fence), never a refusal row, and a lane row only by the
  cap-raise rule above. A published `0` or `0.01` row is normally the broker's (the redelivery resumes it, Q4); the
  sweep takes one only when its `update_time` is older than the enrichment budget (3 h) + 15 min (amended after S4
  review r1, F2: a broker that gave up its redeliveries left such a row with no message): under `HoldRunLease`
  (the handler holds that lease from its claim to its terminal write, so holding it proves no live handler) it
  re-reads the row and, still stale: a `0.01` row (a handler claimed it and never finished) is set to progress 0 with
  `retry_count + 1` and re-published, and at the retry max ends `cause exhausted` with the warning; a `0` row is only
  re-sent, `retry_count` unchanged and never exhausted (amended after S4 review r2 #1: the lease proves no live
  handler, not an empty queue, so its wake-up may still be waiting behind a backlog and the re-send is a harmless
  duplicate). Batch (amended after S4 review r1, F1): per kind (unpublished, retryable,
  capped, stale), keyset pages of 100 in id order from a per-kind cursor kept across passes, each row's verdict
  decoded and the rule above applied before any lease is taken (an unpublished row of a running parse and a capped
  row at the configured cap are not candidates), stopping at 100 eligible rows (the fork's resweep batch,
  `constants.py:266`) or 10 pages; a kind whose scan reached its last row starts over on the next pass. The row sweep
  never calls plan mode; the marker pass plans pending markers only (Q5, S6 §3); `stored == expected` (from the row)
  skips.

### Q9 Loader fields and EPUB

Settled by the enumeration and review r1: the lab stores what the fork chunker set; TCM PDFs carry the ordinals and
most carry `source_blocks_json`; EPUB chunks carry none, as in the fork. Consequence in the run: an EPUB document
loads all chunks as unplaced, `discover_artifact_groups` yields no group, the writers do not run, GC removes any
stale group, and the version is stamped (`:907`: "N unplaced … 0 groups"). No sidecar or gateway change; the
acceptance expects the EPUB stamp with 0 groups and the warning `has N/N chunks without reading-order ordinals`.

### Q10 Heading prefix

The P3 re-embed (`reembed_heading_prefixes_for_doc:933-973`) is a full upsert of existing canonical ids with
changed vectors (W10), reached when `artifact_heading_prefix_enabled` is on or any loaded chunk carries
`heading_prefix_kwd` (`task_handler.py:866-868`). Lab TCM copy, read 2026-10-30: the flag is unset on the KB's `fork_dataset_profile.parser_config` and on all 55
documents (the fork's default is off, `vision_rag.py:237-241`), and 0 text points of the KB carry
`heading_prefix_kwd` (lab Qdrant count). So the branch is not reached on TCM. Decision: plan mode refuses `artifact_heading_prefix` when the flag is on
(`is_artifact_heading_prefix_enabled_for_doc`), the same way other unported slices are refused; the gateway does not
admit W10. If a dataset has it on, the operator decides between turning it off on the lab copy (the fork's expected
version then drops the `.hp1` suffix) and a later slice that admits W10 (content fields fixed against the stored
point, vector shape, id ∈ `TextChunkIDs`). Not a vendored change.

## 3. Sequencing, failure states, idempotency

### 3.1 Happy path

1. Parse. `Runner.Run` plans (`runner.go:233`); the plan carries `enrichment{enabled, expected_version, vlm_model}`
   and no longer refuses `artifact_enrichment`. Ranges run as today. `runForkDocument` → `docState.apply` →
   `completeTask` (`ingestion_service.go:913`).
2. Enqueue, two halves. (a) Row create (Go, in `runForkDocument` after `runner.Run` returned, before
   `docState.apply`/`completeTask`, while the ingestion task is still RUNNING): if `enrichment.enabled` and the
   document's stored version ≠ `expected_version`: create the ledger row with id derived from (ingestion task id,
   generation, digest, "enrich") (progress 0, digest, `retry_count 0`, `chunk_ids` JSON with generation = the ingestion
   task's `PipelineLogID`, the profile's settings generation, the plan's verdict, `published false`); a duplicate of
   that id is a no-op; a different digest for the same generation is a new row and marks the generation's older
   live row -1 "superseded" (Q1). (b) Publish (Go, after `completeTask` returned nil, `:917`): set `published true`,
   publish `TaskMessage{row id, "fork_enrichment"}`. The publish is after the ingestion task is COMPLETED, so the
   handler's claim check holds immediately; a crash between (a) and (b) leaves the sweep to publish (Q8), and the sweep
   leaves the row alone while the task is still RUNNING with this generation. The marker pass (S6 §3: the
   enrichment-due marker a config PATCH or a dataset update writes with the config) plans once and does (a)+(b) for
   a COMPLETED task, re-arming an existing done or superseded row of the same id (S6 §3a); the sweep does (b) only.
3. Claim (`handleAndExecute` branch): run lease → row read: the row must be `published` with `0 <= progress < 1` (0
   = queued, by the enqueue, a sweep retry or the sweep's cap-raise re-publish, all of which set 0; `0.01` = a previous claim
   whose handler crashed or lost the lease without a terminal row, resumed as the same row); a terminal row (1 or -1)
   is acked as a duplicate delivery → generation checks (Q4: `ingestion_task.status == COMPLETED`, `pipeline_log_id ==
   row.generation`, `document.progress == 1`; only these three abandon, -1 "abandoned: reparsed"; the row's own
   progress value is never a stale signal) → the enrichment ledger row's `progress` set to 0.01 "enrichment started"
   (never `ingestion_task` or `document`). Pin P60.
4. Run (`runForkEnrichment`): load doc/KB/tenant as `LoadFromIngestionTask` does; plan-equivalent inputs
   (`planConfigs` for `parser_config`/`kb_parser_config`); resolve models (`admitModels` for embedding and vision
   with `modelNeeds{vision: is_vision_enabled_for_doc}`, plus `Image2TextConfig` when `vlm_model` set); scroll
   `TextChunkIDs`/`VisionPointIDs` (payload `id`), read inventory; tenant lock; settings fence; gateway with
   `Enrichment`; sidecar call `fork-enrich.v1` with the request of Q2 (`object_keys`, both batch sizes, `settings`:
   the mode applies `install_adapters`, `set_engine_settings`, `docStoreConn` before the loader); stop gateway.
5. Apply. During the call the gateway applied W1–W9 as they came (Go is the applier: every write is Go's forward of
   an admitted request, the stamp is Go's own UPDATE). The stamp route compares the sidecar's value with the row's
   `expected_version` and refuses a mismatch before writing (one check, no compensating write; the fork then raises
   at `:902-906` and the attempt ends -1 "stamp refused"). After the call, in this order: (i) lease gate — if the run
   lease context is done (`LeaseLost(ctx, err)` / `held.Err() != nil`), skip every check below, write no terminal row
   and return the message for redelivery, whatever the sidecar returned (`done`, `lease_lost` or nothing; Q4, P58);
   (ii) refusal — `gateway.Refusal() != nil` is -1 "gateway refused: …" whatever the exit code (Q3, P62); (iii) the
   process result — a non-zero exit, deadline or missing result is -1 "sidecar: <code>" (retryable, Q8); (iv) the
   cross-check `outcome == done` ⇔ the gateway wrote the stamp (as `checkTOCResult` cross-checks the TOC id); a
   disagreement is -1 "stamp mismatch" (P32, with the lease alive).
6. Stamp and terminal row: progress 1, `progress_msg` = the fork's final message (`:907`), `process_duration`.
   Document counts are not touched (groups are not counted chunks in the fork either: the enrichment task has a
   `task_type`, so `_sync_progress` never credits it).

### 3.2 Failure states

| State | Trigger | Row | Document | Retry |
|---|---|---|---|---|
| stale | one of the three document checks fails at claim or inside the run: `pipeline_log_id != row.generation`, `ingestion_task.status != COMPLETED` (FAILED, STOPPED, RUNNING under a newer parse), `document.progress != 1` (`run = "1"` served → fork abandons `:693`, `:718`, `:824`, `:889`). The row's own progress (`0.01` from an earlier claim) is not a stale signal: that row is resumed (§3.1 step 3) | -1 "abandoned: reparsed" | untouched (still DONE under its new run, or still FAILED/STOPPED: the handler never writes `document.run`/`progress`) | no; the new parse enqueues its own row |
| resumed | redelivery after a crash or lease loss left the row at `0.01` with no terminal row (lease-lost row below) | claimed again, `0.01` → terminal | as the run converges | not a retry: `retry_count` unchanged (pin P60) |
| superseded | the backfill creates a row with a new digest for the same generation (Q1), under the run lease | the generation's older live row -1 "superseded" | untouched | no; the new row carries the need |
| lease unavailable | another holder (parse, purge, backfill create, sweep, enrichment) | none | untouched | broker redelivery (duplicate handling as `:521-523`) |
| lease lost mid-run | `GatewayLease.renew()` 409 → the fork's `_EnrichmentLeaseLost` (`task_handler.py:732`) → `progress_cb(-1, "lost the document lock")` and a normal return (`:915-917`); the gateway refuses further mutations; or the call is cancelled by the lease context | none: the lease gate is the first step after the call (§3.1 step 5 (i)); Go decides by its lease context (`LeaseLost`/`held.Err()`), not by the sidecar's -1 or outcome string (read through the Q2 holder, for the result only); the -1 the recorder saw is not a terminal row (as `runTask:875-878`); the row stays at `0.01` | partial groups/stamps possible; the next run's GC and idempotent writes converge; the version is not stamped | redelivery resumes the same row (row "resumed" above) |
| settings changed | `checkSettingsGeneration` | -1 "settings changed" | untouched | yes (retryable) |
| gateway refusal | any W1–W9 refused (`gateway.Refusal() != nil`), whether the sidecar swallowed it, returned a non-`done` outcome, or died of `SideEffectDenied` with a non-zero exit: the refusal has precedence over the exit code (Q3, step 5 (ii)) | -1 "gateway refused: <reason>" | partial as above | no (admission gap → bug register / fix); pin P62 |
| heading-prefix rollback | flag off and a loaded chunk carries `heading_prefix_kwd` (`task_handler.py:865-867`): the fork re-upserts canonical ids (W10) | -1 "gateway refused: heading-prefix rollback" | groups and GC done, no stamp | no; the operator clears the markers or a later slice admits W10 (Q10). Not reachable on TCM |
| backend failure | Qdrant/DB error inside a check or forward | -1 "backend: <text>" | partial as above | yes |
| lane capped / model error | wrapper (Q6) → `ResidualVlmLaneError` | -1 "lane: <stats>" | deterministic groups written, GC done, no stamp (the fork's own path `:894-900`) | capped (`lane.cause capped`, `cap_used` recorded): the sweep re-publishes **the same row** once the configured cap exceeds `cap_used` (an operator restart with a raised cap; Q8: same digest, progress 0, `published`, `retry_count` unchanged; pins P33, P61). Model error (`lane.cause error`): not re-published; a re-parse or a model change (new row, P55) |
| lane unresolvable model | `_resolve_adjudication_bundle` None with a model set (`:1156-1160`); also a model Go's resolver refuses from its rows (S5 review r1 F1: the request carries `vlm_unresolvable`, the sidecar's lookup raises inside the fork, so the fork decides by candidates; a document without candidates stamps; a failed store read is a retryable setup failure instead, F2) | -1 "lane: unresolvable_model" | as above | not re-published; after the model is fixed, a re-parse (new generation, new row); a changed model id is a new row (P55) |
| sidecar failure code | process error, deadline (`BUDGETS["enrich"]`), missing result — with `gateway.Refusal() == nil`; a refusal is the refusal row above whatever the exit code (step 5 (ii)) | -1 "sidecar: <code>" | partial as above | yes, bounded |
| ingestor shutdown | ctx cancelled | none | partial as above | redelivery |
| user stop | there is no stop for a follow-up in the lab UI; a document delete or re-parse takes the run lease and waits/refuses as it does for a parse | — | — | — |

RC-45 (register entry; fork fix `44c78de3e`, invariant 210, not deployed): the fork's `_sync_progress` counted a
per-document non-ingestion -1 row as `bad`, FAILed the parsed document and `_purge_document_chunks` wiped it. The fork
rule after the fix: when every ingestion row of a document is complete, an additive row (enrichment is the only live
kind; per-document RAPTOR has no caller) never FAILs or purges it; a non-cancelled document becomes DONE; a CANCELLED
document stays CANCEL and its purge is skipped — a cancelled document is never turned DONE by an additive row. Lab
consequence, both halves: the lab has no settle loop, so the first half is structural — the settle of the parsed
document is `runTask` → `completeTask` on the `ingestion_task` row only; the enrichment row is in the ledger `task`
table with `task_type = artifact_enrichment`, and the three readers of that table filter it out (`SQLStore.Ledger`
`store.go:36`, `forkPurgeCandidates` `fork_document.go:310`, `PurgeDocument` `purge.go:129` — the last one widened only
to delete rows with the document, never to select a document for purge). The second half holds because the handler
has no document-state writer at all: it writes its own row and, through `PUT /enrichment/version`, the stamp column
only, and that route re-checks `ingestion_task.status == COMPLETED` under the lease (Q4); a STOPPED or FAILED task
fails the claim (stale row above) and makes the sweep abandon an unpublished row (Q8); `markFailed`, `markStopped`,
`ApplyDocCounts`, `UpdateRunState`, `docStateUpdater.apply` are not on its path (§0 "Not reached"). A -1 enrichment
row therefore cannot FAIL, zero or purge the parsed document, and no enrichment outcome changes `document.run` or
`document.progress` of a cancelled one. Pins P11 (STOPPED shape) and P12.

### 3.3 Idempotency

- Row identity: one row per (document, generation, digest), the id derived from all three (Q1). The digest
  `xxh64(doc:version)` changes with the expected version (model pick, analysis bump), which the backfill treats as a
  new need: a new id, a new row, the generation's older live row superseded. A duplicate create of the same id is the
  no-op; a same-generation digest change never is (pin P55).
- The fork's run is idempotent by construction: group id = hash of ordered member keys (`:608`), insert is an upsert,
  stamps are set-payload merges, GC deletes only what is not in the keep set, the decisions cache is keyed by
  candidate content. A re-run after any partial state converges; this is why the kind has no compensation.
- The stamp is written once per successful run; a duplicate delivery after a terminal row is acked at the claim; a
  redelivery of a `0.01` row resumes it (step 3). The sweep's cap-raise re-publish of a capped row (Q8) changes neither
  id nor digest: it is the only writer that returns a lane -1 row to 0 (the sweep's retry does the same for retryable
  causes only), needs `lane.cap_used <` the configured cap, runs under the run lease, and is never implied by a create.
- The enqueue skips when `stored == expected` (fork skip #1) or a row for the same (generation, digest) is in flight
  (fork skip #2; a different digest supersedes, Q1); the fork's skip #3 (the lock) is the run lease at claim. The
  backfill's create runs under the document's run lease (`HoldRunLease`, the lease the handler holds for a running
  row), so a supersede never races a handler mid-run: the create waits for or refuses against the in-flight run.

Cancellation: Go kills the sidecar process on context cancel; the gateway's `canceled` refuses in-flight mutations
and `Stop` drains (as index mode). Member stamps already set cannot be undone by compensation; they are consistent
(they point at a group this attempt journaled) and the next run restamps or clears them.

## 4. Test plan

Tiers: Go unit (`bash build.sh --test ./internal/ingestion/forkindex/... ./internal/ingestion/forkrun/...
./internal/ingestion/service/... ./internal/visioncanonical/... ./internal/entity/...` plus the packages that host the
purge and the backfill, `./internal/service/...`), sidecar host pytest on named
files only (`vision_sidecar/test_canonical_enrich.py`, `test_canonical_plan.py`, never the directory), `pyright
--project vision_sidecar/pyrightconfig.lab.json`, `python3 -B vision_sidecar/vendor_tool.py verify`, and the lab-image
unittest suite for the parts that import the fork (`canonical_enrich` adapters, the chat stub rule). Every pin is
mutation-checked: the table names the mutation that must turn it red.

### 4.1 Pin table (input shape × code path, one pin per cell)

| # | Code path | Input shape | Expected | Mutation that must fail it |
|---|---|---|---|---|
| P1 | plan result | TCM KB config (enabled, VLM model), doc config inherit | `enrichment{enabled true, expected "7.vlm1.<hash>", vlm_model id}`; no `artifact_enrichment` refusal; golden shared with the fork's `expected_artifact_enrichment_version` (cross-boundary golden) | hash the model without `[:10]` |
| P2 | plan result | doc `artifact_enrichment_enabled: false` | `enabled false`, no enqueue | drop the doc-False-wins branch |
| P3 | plan result | `artifact_heading_prefix_enabled` true | refused `artifact_heading_prefix` | remove the refusal |
| P4 | enqueue | parse COMPLETED, enabled, stored version ≠ expected | row created (type, digest, pages, generation), message published | write digest of doc only |
| P5 | enqueue | stored == expected | no row, no message | compare with `!=` inverted |
| P6 | enqueue | in-flight row for the same (generation, digest) | no second row | drop the in-flight filter |
| P7 | enqueue | `completeTask` error | row exists with `published false`, no message; the sweep does not publish it while the task is not COMPLETED, and marks it -1 "abandoned" once the task is FAILED or its `pipeline_log_id` differs | publish before `completeTask` |
| P8 | dispatch | message type `fork_enrichment` for a row with `task_type ''` | ack-skip, nothing runs | drop the type check |
| P9 | claim | run lease held elsewhere | broker handle renewed, row untouched | ack instead of renew |
| P10 | claim | `pipeline_log_id` ≠ row generation | row -1 "abandoned", no sidecar call, document untouched | skip the generation check |
| P11 | claim | ingestion task FAILED; ingestion task STOPPED (cancelled document, `document.run` CANCEL) | same as P10 in both shapes; in the STOPPED shape `document.run` and `document.progress` are unchanged after the claim and after a `PUT /enrichment/version` attempt (refused): a cancelled document is never turned DONE (RC-45, second half) | check only pipeline_log_id; serve `run "3"` and accept the stamp on a STOPPED task |
| P12 | RC-45 | inject a -1 enrichment row for a COMPLETED fork document; run `sweepForkPurges`, `forkPurgeCandidates`, `SQLStore.Ledger`, then `PurgeDocument` of another document | document progress stays 1, `run` unchanged, `chunk_num` unchanged, points intact, not a candidate, not a ledger range; after a purge of THIS document the enrichment row is gone | widen `forkPurgeCandidates` to any `task_type` / narrow the purge delete back to `''` |
| P13 | gateway W1 | the fork's upsert body: payload `vision_scope_kwd: "group"`, `source_chunk_ids_kwd` ⊂ doc external ids, `available_int` number 1, `img_id ""`, extra keys `docnm_kwd`/`display_members_json`/`artifact_group_n`, HTTP id = uuid5(gid) | admitted and journaled, extras forwarded | compare HTTP point id to the raw gid |
| P13a | gateway W1 | same body with `source_chunk_ids_kwd` holding the members' storage uuids instead of external ids | refused | compare the membership list through `visionStorageID` |
| P14 | gateway W1 | a member id of another document | refused | drop the membership check |
| P15 | gateway W1 | `display_img_id` naming an object not journaled by `/objects/put` | refused | admit any `<kb>-` prefix |
| P16 | gateway W1 | `vision_scope_kwd` missing; `vision_scope_kwd: "group"` under the r0 key name `vision_scope`; `img_id` non-empty; `available_int` the string `"1"` | refused, each | accept any key spelled `vision_scope*`; skip the `img_id` check; compare `available_int` as a string |
| P17 | gateway W1 | same body on a canonical (index) attempt without `Enrichment` | refused "point id outside this attempt" (the existing path, unchanged) | take the enrichment branch when `Enrichment == nil` |
| P18 | gateway W2 | vision group with `source_chunk_ids_kwd` ⊂ doc text ids, `artifact_group_region_ids` ⊂ doc vision external ids, vectors `vision_dense`+`vision_late`+`sparse` (+`vision_global`), settings equal | admitted; settings gate called before body | region ids unchecked |
| P18a | gateway W2 | `artifact_group_region_ids` given as storage uuids | refused | compare region ids through `visionStorageID` |
| P18b | gateway W2 | vector map without `sparse`; with an extra `foo` vector | refused, each | allow any key set with dense+late present |
| P19 | gateway W2 | settings snapshot differs | refused by the fence, no body evidence recorded | `settingsBeforeBody` false |
| P20 | gateway W3/W4 | delete of ids whose payload is `doc_id == attempt, vision_scope_kwd group` (points named by storage uuid) | admitted | skip the retrieve |
| P21 | gateway W3/W4 | delete of a tier0 chunk id of the same document | refused | admit any id of the document |
| P22 | gateway W3/W4 | delete of another document's group id | refused | compare `vision_scope_kwd` only |
| P23 | gateway W5 | payload set `{points: [uuid5(member)], payload: {artifact_group_id: journaled gid, artifact_group_ord: 0}}` on a doc chunk | admitted | admit a non-journaled gid |
| P23a | gateway W5 | `points` holding the member's external xxh64 id | refused | compare `points` against the external set |
| P24 | gateway W5 | an extra key (`artifact_group_kind`) | refused | allow superset |
| P25 | gateway W6 | payload delete `{points: [uuid5(member)], keys: [artifact_group_id, artifact_group_ord]}` on a doc chunk; the same with a third key; the same on another document's chunk | admitted / refused / refused | allow superset keys; drop the membership check |
| P26 | gateway W7 | `/objects/put` key `<gid>.display.v3` bucket kb | inventory row written before the store (fake store fails → inventory present, as `TestRunnerStoresNoObjectItCouldNotInventory`) | put before record |
| P27 | gateway W7 | key `foo.jpg` | refused; attempt outcome not `done` | admit any key |
| P28 | gateway reads | `POST /collections/<c>/points` (retrieve) on text and vision; the same on a canonical attempt without `Enrichment`; the same on a `DryRun` attempt | forwarded / refused / forwarded (a read on the DryRun allow-list, Q2) | forward retrieve for every attempt kind |
| P29 | gateway W8 | `PUT /enrichment/version` with the row's expected version and current generation; then with a changed `pipeline_log_id`; then with another version string | written / refused, column unchanged / refused, column unchanged | drop the generation re-check; drop the value comparison |
| P30 | gateway W9 | decisions PUT `{decision: abstain, ids: null}` then GET; PUT `{merge, ids: [a,b]}` then GET; PUT without `VLM`; PUT with a 15-hex field | stored and returned with `ids` null / stored and returned / 403 / refused | require a list for `ids`; skip the `VLM == nil` check; drop the field pattern |
| P31 | gateway W11 | `PUT .../index` for `artifact_group_kind` keyword on an `Enrichment` attempt; the same for `foo_kwd` | admitted (existing) / refused | admit any field name on an enrichment attempt |
| P32 | handler result | `outcome done` while the gateway recorded no stamp write, the run lease context alive | row -1 "stamp mismatch" (the cross-check runs only after the lease gate, step 5 (i); the lease-done case is P58) | skip cross-check |
| P32a | plan/enrich reader | `vision_for_doc` true with `vision_model_config` null (and the converse) | `BoundaryError("vision_inputs")` before any work | resolve vision on `plan.Vision` |
| P33 | handler result + sweep | `outcome lane_failed` (capped) under cap N; then a sweep pass with configured cap N; the same with `lane.cause error` and a configured cap N+1 | row -1 "lane: …" with `cause lane`, `lane {cause capped, cap_used N}`, `retry_count` unchanged; the sweep does not re-publish it in either shape | retry on lane failure; record the cap at row create instead of the run's cap; re-publish an `error` row on a cap raise |
| P34 | handler result | sidecar backend failure | re-published with `retry_count + 1` up to 3, then "retries exhausted" | unbounded |
| P35 | `resetDocumentForRun` | document with a stamped version | version `""` after the reset UPDATE | drop the column from the update map |
| P36 | copier | production document row with a version | dropped, manifest text names the reason | copy it |
| P37 | `Image2TextConfig` | TCM VLM tenant_model id (image2text bit), a chat-only id, a vision_retrieval id | config / refused / refused | reuse `ChatConfig` |
| P38 | sidecar mode (pytest) | request shape: missing `vlm_model_config` with `vlm_call_cap` > 0; `vision_model_config` present while the task's vision is off; request without `object_keys` / `embedding_batch_size` / `doc_bulk_size` | `BoundaryError` by name, before any installer | accept the request without the field (the KeyError then comes from `install_adapters`, a different error) |
| P39 | sidecar mode (lab unittest), through `enrich()` only | the fake gateway answers `GET /enrichment/lease` 409 on the second `renew()` of the real run; the test holds no reference to the `GatewayLease` instance (it is constructed inside `_run_artifact_enrichment` at `:707` and released at `:918-919`) | the mode's result after the handler returned: `outcome lease_lost`, the recorded -1 "lost the document lock", no stamp request; a second case where the handler returns before `:707` (`run "1"` at `:691`) reports `outcome abandoned`, not `lease_lost` | the replacement constructor does not record the instance on the holder (the result falls to the -1 text class and `outcome` is not `lease_lost`); renew always True |
| P40 | sidecar adapters | `get_by_id` served `run "1"` before GC | fork abandons `:824`, no delete requests, no stamp, `outcome abandoned` | serve `run "3"` unconditionally |
| P41 | VLM wrapper | 5 candidates, cap 3, all answered `merge` by the stub | 3 calls, 2 `error`, `ResidualVlmLaneError`, groups written, no stamp, `stats.stopped_at_cap true` | cap off-by-one |
| P42 | VLM wrapper | candidate 2 answers `**ERROR**` | calls stop after 2, lane failed | continue after error |
| P43 | VLM wrapper + store | 3 candidates with 2 settled decisions in the store | 1 call, `reused 2` (counted by `GatewayDecisionStore.get`) | count reused as calls |
| P44 | overflow parity (control, not a pin) | the same 5-candidate shape through the fork's `max_calls=3` | the fork stamps (documents the pre-existing truncation the wrapper replaces) | none: a control run that records the fork's behaviour |
| P45 | `vlm_dry_run` | TCM-shaped fixture document | `outcome dry_run`, `stats.vlm.candidates` returned, zero model calls, `_run_artifact_enrichment` never entered (spy), zero mutations at the fake gateway (the gateway-side choke itself is P63) | route the dry run through the handler with a patched adjudicator (r0's shape): the spy fires and a write reaches the gateway |
| P46 | EPUB (Q9) | chunks without ordinals | 0 groups, stamp requested, warning text | treat an unplaced chunk as a singleton group |
| P47 | `EnrichStorage` | `obj_exist(bucket=, filename=)` on an inventoried key / not inventoried; `img_id_exists("<kb>-<key>", partial(obj_exist))` on the same; `get(bucket=, fnm=)` outside inventory; `put(bucket=, fnm="<gid>.display.v3", binary=, tenant_id=scope)` / with another `tenant_id` / key `foo.jpg`; `delete` | True / False; True / False; denied; True / denied / denied; denied | name the parameter `fnm` on `obj_exist` (the fork's `filename=` then TypeErrors into False → P47's True cell goes red) |
| P48 | egress | request with/without VLM slot; dry run | endpoint list includes/excludes the VLM pair; dry run allows the gateway only | always include the VLM pair |
| P49 | existing index path | the full `forkindex` and `forkrun` suites | green, unchanged behaviour of canonical, TOC and vision unit checks | set `Enrichment` on an index attempt in the gateway constructor (P17 and the canonical upsert tests go red) |
| P50 | gateway W1 | membership key spelled `source_chunk_ids` (no `_kwd`) with a valid list | refused "source_chunk_ids_kwd missing" | accept either key |
| P51 | sidecar mode | request with `vision_model_config` set, groups present, the fake vision endpoint | `set_engine_settings` ran before the loader (spy: `settings.DOC_ENGINE_QDRANT` true at the loader call) and `build_and_index_vision_groups` is reached (vision upsert at the fake gateway) | drop the `set_engine_settings` call (the handler raises `vision runtime unavailable` at `:809`) |
| P52 | sidecar mode | request fields | `install_adapters` received `embedding_batch_size`, `doc_bulk_size`, `object_keys` (settings `EMBEDDING_BATCH_SIZE`/`DOC_BULK_SIZE` set; index `Storage.allowed` built) before `EnrichStorage` replaces it | drop one field from the request builder (Go side: the request golden; sidecar: `BoundaryError`) |
| P53 | sidecar mode | `vlm_dry_run` true | `settings.docStoreConn` assigned before the loader (the loader scroll reaches the fake gateway) | assign `docStoreConn` only on the handler path |
| P54 | handler (Go) | vision-on document with groups, scripted sidecar | the request carries `settings.qdrant` and `vision_model_config`; the result's `vision_written > 0` | send `vision_model_config` null when `vision_for_doc` is true |
| P55 | enqueue | same generation, the stored verdict's expected version changed (model picked) | a second row with a new id and digest; the first row -1 "superseded"; one live row | derive the id without the digest |
| P56 | sweep | unpublished row whose ingestion task is RUNNING with the row's generation | row untouched (`published false`, progress 0) | abandon any non-COMPLETED task |
| P57 | gateway W8 + sidecar | the column already equals the stamp (crash after the UPDATE, redelivery); GET serves `artifact_enrichment_version` | `PUT /enrichment/version` returns 0 rows-changed; the fork's `:905-913` branch passes; progress 1 reported; `outcome done` | drop `artifact_enrichment_version` from the GET body (the fork raises at `:913`) |
| P58 | handler (Go) | the run lease context cancelled mid-call; the sidecar returns `outcome lease_lost` (and, in a second case, returns `outcome done` after the lease was lost) | no terminal row in either case; message left for redelivery | write the terminal row from the sidecar's outcome string |
| P59 | sidecar + gateway | flag off, one loaded chunk with `heading_prefix_kwd` | the fork enters `reembed_heading_prefixes_for_doc` (`:865-867`); the gateway refuses the canonical-id upsert; row -1 "gateway refused: heading-prefix rollback" | admit a `PUT .../points` of an id ∈ `TextChunkIDs` on an enrichment attempt |
| P60 | claim + redelivery (Go) | the handler sets `0.01`, the run lease context ends mid-call (no terminal row, as P58); the message is redelivered with the same row, the ingestion task still COMPLETED on the row's generation, the scripted sidecar now returning `done` with the stamp | the second claim takes the `0.01` row (no new row, no `-1`), the run reaches progress 1, `retry_count` unchanged; a third delivery is acked as a duplicate | treat `progress != 0` as stale (-1 "abandoned: reparsed"); refuse the claim for `progress > 0` |
| P61 | cap-raise re-publish (Go sweep) | a -1 capped row (`cap_used` N) of the current generation; (a) a plain enqueue/create for the same (generation, expected version); (b) a sweep pass with configured cap N+1; (c) the same as (b) on a row whose `pipeline_log_id` is no longer current; (d) the re-published row run again and capped at N+1, then another sweep pass at N+1 | (a) no-op: same id, row still -1, no message; (b) the same row at progress 0, `published true`, `retry_count` unchanged, one message; (c) not re-published (-1 "abandoned" or untouched, never progress 0); (d) `cap_used` N+1 recorded, not re-published | let a create reset a -1 row (then (a) publishes); derive the digest from the cap; skip the generation check in the rule; compare `<=` instead of `<` ((d) loops) |
| P62 | handler result (Go) | the sidecar process exits non-zero after a refused `PUT .../points` (the fake gateway recorded a `Refusal`); the same exit with no refusal recorded | -1 "gateway refused: …", `retry_count` unchanged, no re-publish / -1 "sidecar: <code>", re-published once by the sweep with `retry_count 1` | classify by exit code before `Refusal()` (the first case becomes retryable) |
| P63 | gateway DryRun choke | on a `DryRun` attempt: `POST /objects/put` with a valid `<gid>.display.v3` key, `POST /state/<name>` with a valid marker body, `PUT .../points` with a valid W1 body, `POST .../points/payload`, `PUT /enrichment/version`; then the loader `POST .../points/scroll` and the retrieve `POST .../points` | each write refused with a `DryRun` reason and nothing journaled, inventoried or forwarded; scroll and retrieve forwarded | implement the choke as a flag on the `routes` table only (`/objects/put` and `POST /state` then pass); drop retrieve from the allow-list |

### 4.2 Mutation checks

Each Go pin is run once against the listed mutation (a temporary edit in the worktree, reverted) and must fail; the
review brief requires the mutation log per pin. Every cell names its mutation; P44 is a control run (the fork's own
behaviour, recorded, no mutation). For the gateway, the mutation set also includes "return nil from the enrichment
branch" (every W pin must go red) and "set `Enrichment` on an index attempt" (P17/P49 must go red).

### 4.3 Scripted VLM responses

Stub rule `adjudication` (harness change): `{kind: "adjudication", match: {member_ids: [...]}, answer: {decision:
"merge"|"split"|"abstain", ids: [...]}}`, plus the existing `http500` and `error_text` actions for P42. Transcripts
give the per-run call count the acceptance compares with `stats.vlm.calls`.

## 5. Acceptance plan (D26)

A0 Preconditions. Lab deploy of the slice (ingestor + sidecar image), `fork_sidecar.chat_model: stub`,
`enrichment_vlm_call_cap: 0`; no ingestion task RUNNING before touching `vision_sidecar/` (bind mount); Qdrant is
`qdrant-go` (172.20.0.2:6333) only. Re-read the TCM copy's `artifact_heading_prefix_enabled` (Q10; off on 2026-10-30) and record it.

A1 Throwaway dataset, no VLM. Create a fork-profile dataset with `artifact_enrichment_enabled` true, no VLM model,
vision off; upload one TCM PDF with figures/tables and one EPUB; parse. Expect: parse COMPLETED → enrichment row 1
for both; PDF: groups > 0 in the text collection (`vision_scope_kwd group`, `doc_id`), member stamps on the listed
members only, panels present as inventory rows and objects; EPUB: 0 groups, stamped. Retrieval smoke on the dataset:
group points excluded from candidates (`_exclude_group_points`, `search.py:1165`) and `annotate_group_displays`
hydrates a cited member's group. Delete the PDF: panels, group points and the enrichment row gone. Re-parse the
EPUB: version cleared at run start, new row for the new generation, stamped again. Logs: no `byte drift|traceback|
panic`. Vision ON variant on a second throwaway dataset (jina-v4 tenant model, D24 precedent): vision groups in
the vision collection, text twins absent, Jina request log shows no encode during the enrichment window (Q4).

A2 Small VLM sample under caps. Same dataset, set `artifact_enrichment_vlm_model` to the TCM VLM id (a dataset
update: it writes the enrichment-due marker of every document of the dataset, and the marker pass queues the parsed
ones, S6 W-b); first
`vlm_dry_run` on both documents (candidates count); then stub mode with the `adjudication` rule (P41-P43 live in
the lab); then, with operator OK, `chat_model: cloud` for the ingestor, `enrichment_vlm_call_cap: 10`, one PDF:
expect calls ≤ 10 (transcript/OpenRouter), `stats` in the row message, a `lane: capped` -1 if candidates > 10 with
groups still written, and tokens per call measured from the provider's usage. No other document is enriched with
the VLM in this step (the cap is per run; the dataset holds the two documents).

A3 TCM estimate and run. `vlm_dry_run` over all TCM documents (plan + enrich dry run, no writes): Σ candidates,
minus settled decisions (0 at first) → calls; × measured tokens per call → tokens; written to the audit directory
with the per-document table. Operator approves calls and tokens and the per-run cap (sized to the largest
document's candidates). Then the backfill for TCM: the dataset update with the model writes the markers (S6 W-b; if
the copy already carries the model, an update that changes an enrichment key and one that restores it before the pass
plans each document once, M20c), and the marker pass queues 100 documents per pass; the sweep runs the rows
with the lab's concurrency; stop rule: any `lane_failed` beyond the first document stops the operator's run (no
auto-retry of lane failures). Smoke one retrieval per test dataset afterwards.

## 6. Open risks; regression vs pre-existing

Re-vendor dependencies (register `ragflow_go 9e3aabfcb`; fork `ragflow_p1 3269f0be9` for RC-40/RC-41, `44c78de3e` for
RC-45; the lab re-vendor scope is RC-42, RC-40 with the `checkPayloadIndex` widening, RC-41 and RC-45 together; none of
the three fork fixes is deployed in production, RC-41 and RC-45 go live together)
- RC-40 (fixed in the fork, `3269f0be9`, invariant 200 amended): `source_doc_ids`, `source_id` and `doc_ids_kwd` join
  `TEXT_FILTER_INDEX_FIELDS` (`qdrant_conn.py:67-75` holds the seven current fields, which Go's `textFilterIndexes`
  `gateway.go:577-579` already admits). An insert sends only the `content_with_weight` text index
  (`_ensure_text_indexes:881-896`, `TEXT_INDEX_FIELDS` `:61`); the filter indexes are created by `ensure_filter_indexes`
  on a collection create (`:1093`, `:1119`, `:1181`) and by the operator script, never on a request (comment `:63-66`).
  So the widening of `textFilterIndexes` belongs to the re-vendor slice for the parse path's collection create; the
  enrichment path never creates a collection (W13) and no enrichment request is refused with or without it. This design
  does not change `checkPayloadIndex`.
- RC-41 (fixed in the fork, `3269f0be9`, invariant 209; not deployed, goes live with RC-45): the cancel-branch settle
  (`task_executor.py handle_task`) and `settle_stalled_task(append=)` (`task_service.py`) are vendored in the lab and
  change with the re-vendor; neither is on the lab's enrichment path (`TaskService` is `Closed()`/denied, the lab
  has no settle loop). This design does not depend on it.
- RC-45 (fixed in the fork, `44c78de3e`, invariant 210, design `prodbug_round4_20261025/design_RC45.md` `f6c3c9ba5`
  §6; not deployed): when every ingestion row of a document is complete, an additive non-ingestion row never FAILs or
  purges it; a non-cancelled document becomes DONE; a cancelled document stays CANCEL and its purge is skipped. Per-document
  RAPTOR has no caller, so enrichment rows are the only live additive rows. Lab consequence (§3.2): the lab has no
  settle loop, the three ledger readers exclude the row (P12), and the enrichment handler has no document-state writer
  — it never turns a cancelled or STOPPED document DONE and never FAILs a parsed one (P11 STOPPED shape). The vendored
  `document_service.py` changes with the re-vendor and is not executed on this path.
- RC-43 (no progress reported during enrichment) is inherited: the lab's row shows 0.01 from the claim until the
  terminal write (a resumed row keeps it, §3.1 step 3); the fork's `progress_cb` calls are recorded by `EnrichRecorder`
  and could be forwarded to the ingestion progress sink later. RC-44 (stale per-document lock after a crash) is
  structurally closed in the lab by the run lease (TTL 5 min, renewed) replacing the 1800 s Redis key; a crashed
  handler's lease expires, the message is redelivered and the `0.01` row is resumed (P60).

Risks, with their class
- R1 (regression risk, new machinery) Gateway admission gaps: a fork write shape not listed in W1–W13 refuses and
  fails the attempt; the acceptance A1 is the only full exercise. Mitigation: the gateway's audit log (`OnForward`)
  and refusal text name the route and reason; P49 keeps the index path unchanged.
- R2 (regression risk) Two readers of the ledger `task` table change meaning for one row kind (purge delete widened);
  P12 pins the three readers.
- R3 (pre-existing, fork) Positional `max_calls` overflow stamps the version; the lab replaces it with the wrapper
  (P41/P44). The fork's lane has no cap at all; a lab cap of 0 by default ends every VLM document with a cache miss at
  -1 "lane: capped" until the operator raises the cap (restart) and the sweep re-publishes the row (Q8, P61).
- R4 (pre-existing, fork) `_stitch_group_display` is best effort; in the lab a refused put fails the attempt (a
  deliberate deviation, stated in §2 Q3). A genuine PIL failure still degrades to OCR-only as in the fork.
- R5 (pre-existing, fork parity) EPUB documents are wholly unplaced; no groups.
- R6 (new) The row is created inside `runForkDocument` before `completeTask` and published after it (§3.1 step 2);
  the window between the two is closed by the sweep (Q8), which publishes only an already-created unpublished row once
  the task is COMPLETED on that generation, not by a transaction; a document can be enriched one sweep interval late. A
  crash before the create loses nothing new: the parse itself is not complete.
- R7 (new) The decisions table grows per (doc, candidate, generation) and is purged only with the document; a
  reparse leaves dead rows until a delete. Bounded by candidates per document.
- R8 (settled 2026-10-30) `artifact_heading_prefix_enabled` is off on the TCM copy (KB and every document) and no
  point carries `heading_prefix_kwd`; the Q10 refusal does not fire on TCM. Another dataset with the flag on is refused
  by name until a later slice admits W10.
- R9 (open) Whether `LLMBundle(vision_retrieval)` construction contacts the Jina runtime; A1's log check decides the
  vision lease (Q4).
- R10 (open) The chat stub's request hashing versus crop data URIs: the harness rule (Q6) is a change to
  `chat_stub.py`; until it lands the sidecar lane tests run against a local fake endpoint in the test process.
- R11 (scope) `DocumentListItem`/web do not show the enrichment state; operators read the ledger row. Deferred.
- R12 (pre-existing, lab) `TriggerEnrichmentBackfill` logged a deferral. Since S6 the PATCH writes the
  enrichment-due marker in the config transaction and the ingestor's marker pass enqueues; the effect is a no-op and
  the port `EnrichmentBackfill` stays the golden oracle (its predicate is `EnrichmentKeysChanged`).
- R13 (stated non-check) W2 admits `vision_global` as optional without tying it to `vision_search_stages`: the
  settings snapshot does not carry the stage (`visionSettingKeys`), the existing unit rule is the same, and a vector
  the collection schema lacks fails at Qdrant. Widening the snapshot is a separate settings-fence change, not this slice.
- R14 (new) Cap 0 lets a document whose candidates are all settled in the decisions table stamp without a call; that
  is the store's purpose (reuse), and the acceptance estimate subtracts settled decisions for the same reason.

What the review should check first: the W-table against `_run_artifact_enrichment` line by line (one missing shape
fails every TCM document), the three `task` readers (P12), the stamp route's generation re-check (P29), and the
wrapper's cap semantics (P41-P44).

## 7. Remaining risk after round 2

Review cap reached (two rounds); N1–N7 are amended above and drop out. What stays open, with its class:

| Item | Class | Where |
|---|---|---|
| The lease holder: an implementer who reads `GatewayLease.lost` from anywhere but the per-call holder, or treats an empty holder as lost, reports the wrong outcome; the Go lease gate (step 5 (i)) makes that a logging error, not a row error | REGRESSION risk of the N3 amendment, bounded by P39 and P58 | Q2, §3.1 step 5 |
| The cap-raise re-publish (S4 design line, replacing the N2 operator re-queue): a sweep rule that reads `lane.cause`/`cap_used` from the row; a mistake re-runs a capped row at a cap the operator did not raise (bounded: it needs `cap_used <` configured, and the claim's generation checks still abandon a stale row). A raise re-publishes every capped row of the current generation at once (cost: raise only after the A3 estimate). `error`/`unresolvable_model` rows with an unchanged model id need a re-parse | REGRESSION risk of the S4 design line, bounded by P33, P61 and P10 | Q8, §3.3 |
| The DryRun choke is a predicate at the top of `ServeHTTP`; a route added later outside the allow-list is refused by default, a read added later must be listed | REGRESSION risk of the N6 amendment, bounded by P63 | Q2 |
| R1 gateway admission gaps: a fork write shape not in W1–W13 | REGRESSION (new machinery); A1 is the full exercise | Q3, §5 |
| A `0.01` resume has no counter within one redelivery run: a handler that fails the same way on every delivery without a terminal row is bounded by the broker's redelivery policy (`MaxDeliver` 16); once the broker gives up, the sweep's stale rule (Q8, S4 review r1 F2) re-queues the row after the budget + 15 min with `retry_count + 1`, exhausted at the max | PRE-EXISTING lab mechanism (`runTask:875-878`), newly reached by this row kind; bounded by the stale rule | Q1, Q4, Q8, P60 |
| R9 whether `LLMBundle(vision_retrieval)` construction contacts the Jina runtime | REGRESSION class (new machinery), open until A1's log check decides the vision lease | Q4 |
| R10 chat stub hashing versus crop data URIs; the `adjudication` rule is a harness change | REGRESSION class (new harness rule), open until the rule lands | Q6, §4.3 |
| R14 cap 0 stamps a fully cached document | Stated, intended | Q6 |
| W10 heading-prefix rollback refused by name; R8 settled off on TCM | PRE-EXISTING (fork feature not admitted); another dataset with the flag on waits for a later slice | Q10 |
| RC-40, RC-41, RC-45 fork fixes not deployed; lab re-vendor pending (RC-42, RC-40 + `checkPayloadIndex` widening, RC-41, RC-45) | PRE-EXISTING, outside this design; nothing in this slice depends on the re-vendor | §6 |
| RC-43 no progress during enrichment | PRE-EXISTING (fork), inherited | §6 |
| R7 decisions table grows until the document purge | REGRESSION class (new table), bounded by candidates per document | Q6 |
| R11 no web view of the enrichment state | SCOPE, deferred | — |
| (S4 r1 F6) A backfill that could not take the run lease, whose plan failed, or whose PATCH request ended was lost after one warning; a PATCH during a parse was lost; a dataset-level change enqueued nothing. **Closed by S6**: the marker commits with the config (document and dataset writers), waits out a non-terminal parse and a held lease, survives a rerun purge, and is retried up to three attempts. Pins M1, M4, M7, M8, M13, M14a, M14b, M18, M23, M24 (`s6_mutation_log.md`) | Closed (was REGRESSION vs the fork) | Q5, §3.1 step 2, R12 |
| (S4 r1, `vlm_model_ref` residual) A dataset lane-model pick that changes between row create and claim was refused `vlm_model_ref`, retried and exhausted with nothing re-planning. **Closed by S6**: the pick is a dataset update that writes the markers; the marker pass's plan creates the new-digest row and supersedes the generation's old live row (the old row's own refusal no longer matters). Pins M24, M6 (older live row superseded), M14b, M20 | Closed (was REGRESSION vs the fork) | Q6, Q8 |
| (S4 r1 F9) The backfill ran plan mode synchronously in the PATCH request. **Closed by S6**: no plan runs in the API (`startForkEnrichmentBackfill` and `forkrun.EnrichmentBackfills` deleted, the effect is a no-op); the PATCH writes only the marker. Pins M1, M2, M3 | Closed | R12 |
| (S6) Dataset-wide markers plan N documents one after another in the marker goroutine (100 per pass, ⌈N/100⌉ passes); plan cost per document (source read up to 128 MiB, `PlanBudget` 170 s) not measured. The purge sweep runs on its own goroutine and is not delayed | REGRESSION class (new machinery), bounded by M25 | S6 §3, §6 |
| (S6) The marker delete after `Create`, the revision guard on every marker write and the backfill-only `Create` re-arm are new invariants | REGRESSION class (new machinery), pinned by M6, M15, M19-M21, M20a/b | S6 §1, §3, §3a |
| (S6 r1 F8) A re-vendor that bumps a vendored enrichment-version constant leaves DONE documents at the old version: markers are written by config changes only; the fork's settle re-sweep re-enriches them. Lab recovery: a re-parse or a dataset enrichment-key round-trip; the rebase prompt's re-vendor checklist carries the line | PRE-EXISTING vs the fork (§1 non-goal), recorded | S6 §6 |
| (S6) A→B→A where the A row had failed (capped, lane error, exhausted, refused, retryable, abandoned): the marker pass leaves the failed row, the document keeps B's groups and stamp while the config says A; recovery as for any failed row (cap raise, re-parse) | Stated residual (S6 r2 R2-1 trade-off: no paid re-run of a failed row) | S6 §3a |
| (S6) A crashed RUNNING ingestion task with no lease holder keeps its document's marker until a re-parse (the selection skips non-terminal tasks); a lease that cannot be checked or is lost during an attempt is no attempt either (the marker stays for the next pass) | PRE-EXISTING (stuck parse); harmless | S6 §3 |
| (S6) The marker upsert (`ON CONFLICT`), the `NOT EXISTS` selection and the keyset paging are verified on SQLite only (unit tier); MySQL not run | REGRESSION class, verification gap (as S4/S5) | S6 §6 |
| (S4 deviation 9) Deterministic setup failures (vision settings unrecorded, an inventoried object outside the dataset's bucket, a `vlm_model_ref` refusal; the 2048 object-count bound was removed from enrich mode on 2026-11-08, `p5_bounds_design.md` U1) are classified retryable and burn the three retries before `exhausted` | REGRESSION class (new machinery), bounded by `MaxEnrichmentRetries` | Q8 |
