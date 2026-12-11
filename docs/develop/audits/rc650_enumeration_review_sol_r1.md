# RC-650 enumeration review, sol r1 (2026-12-11)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.177.1, read-only sandbox; findings verified by the
reviewer agent against the code (see "Verified by the agent" per unit). Two units (U10, U11) were added by the
reviewer agent from its own verification pass.

Scope: `docs/develop/audits/rc650_enumeration_20261211.md` and the code it cites, tree `ea88312ed7`
(`spike/go-qdrant-rc1`); Go and sidecar paths cited by the enumeration are unchanged since `619894b37d`.
Operator decisions not re-opened: go-live for fork-profile datasets, shape X, compile on every parse, no fork
retrieval inclusion.

## Impact checked

CodeGraph initialized; `codegraph impact / callers / callees / node / explore` run by Codex for:

- Engine surface: `forkQdrantRouter`, `surfaceOf`, `surfaceOfDataset`, `surfaceOfScope`, `admitCreate`, `DocEngine`
  (`Search`, `searchFilter`, `parseChunkCondition`, `CreateChunkStore`, `ChunkStoreExists`, `InsertChunks`,
  `UpdateChunks`, `DeleteChunks`, `GetChunk`, `DropChunkStore`), `ChunkStore`, `VisitChunkGroups`, `WalkRows`.
- Publication: `runForkDocument`, `Runner.Run`, `forkPipelineResult`, `stagePendingCompileEvent`,
  `publishPendingCompileEvent`, `PublishCompleted`, `PublishDeleted`, `PublishEnabled`, `PublishDisabled`,
  `processClaim`, `processBatch`, `Publisher.Publish`, `NatsEngine.PublishKnowledgeCompile`.
- Admission: `refuseCustomPipeline`, `AdmitDocuments`, `AdmitDocumentsWith`, `AdmitDocumentAs`, `PlanConfigs`,
  `PrepareForkReparseWith`, `StartParseDocuments`, `PlanDocumentPatch`, `DocumentPlan.Precheck`,
  `DocumentEffects.CheckReset`, `admitForkReparseAs`, `resetForkDocument`.
- Binding key: `DatasetParserConfig`, `GetParserConfig`, `DatasetParserConfigBlock`, `mergeParserConfig`,
  `DatasetConfigForDocument`, `UploadSnapshot`, `configDelta.merge`, `ProfileConfig`, `LockProfileConfig`,
  `GetDocumentConfig`, `DocumentConfigs`, `UpdateDocumentConfig`, `SnapshotDocumentConfig`, `backfillForkDataset`,
  `CompilationTemplateFormField`, `buildDatasetUpdateRequestBody`, `useUpdateForkKnowledge`.
- Compile: `compileDirtyWikiDocument`, `loadWikiCompilerParams`, `findCompilerParams`, `resolveWikiTemplateIDs`,
  `loadActiveSourceChunks`, `Invoke`, `ParseParam`, `ResolveDeps`, `kcWikiPageStore`, `ensureInfinityChunkStore`,
  `processOutput`, `reconcileDocumentCompiledProducts`; fields `CompiledVariants`, `WikiPages`, `WikiMapVersions`
  traced through owners (CodeGraph did not resolve them).
- Lifecycle: `prepareWikiContributionDiff`, `LoadDocProductsByDocs`, `WriteMerged`, `datasetArtifactRows`,
  `DeleteDocLevelForDocs`, `StripMergedSources`, `deleteDocEngineData`, `clearParseResults`,
  `documentKnowledgeCompileTypes`, `BatchUpdateDocumentStatus`, `deleteDatasetEngineData`, `CleanupUserExternal`,
  `dropDatasetStoresAfterDelete`.
- Read routes: `GetDatasetCompilationStatus`, `GetWikiAlteration`, `NavService` (`UpsertDoc`, `RemoveDoc`),
  `knowledgeCompilationFilter`, `CompiledServeChunks`, `AsyncChat`.
- Python reference (ragflow_p1 `1a4f1a6d00`, read-only) and vendored tree: `_run_document_post_chunking_if_last`,
  `run_document_structure_compile`, `_parser_config_compilation_template_group_ids`, `load_active_templates`,
  `_load_chunks_for_doc`, `run_wiki_incremental`, `run_index`, `queue_raptor_o_graphrag_tasks`,
  `is_vectorless_bookkeeping_row`, `detach_document_qdrant_ownership`, `reset_document_for_reparse`.

Reviewer-agent additions: `codegraph callers deleteDocEngineData`, `PublishCompleted`, `PublishDeleted`,
`PublishEnabled`, `PublishDisabled`, `MarkWikiDocumentDirty`, `markDocumentWikiDirty`,
`deleteDocumentGeneratedChunks`; grep (literals) for `compilation_template`, `markWikiDirty(`,
`refuseForkChunkWrite`, `CheckReset`.

## Findings

### U1. Binding read and resolution (A3, B1-B8, H11, X1, X9)

- VERDICT: BLOCKER
- REASON: The Go compile reads the wrong persisted config for a fork document, and the component cannot take the
  fork binding shape as passed. `loadWikiCompilerParams` reads `document.parser_config` then canvas DSL; a fork
  document's own config lives in `fork_document_config` (read by `PlanConfigs`, with a profile fallback when the
  snapshot is absent). `ParseParam` accepts `compilation_template_group_id` only as a string; the fork binding is
  string or list (trimmed, de-duplicated; a present top-level key wins over `ext` even when empty). The dirty-wiki
  path resolves templates first and strips the group keys before `NewKnowledgeCompilerComponent`, but it also
  recognises the two upstream-only keys the fork plain parse ignores. A3's "the whole map is the params" is thus
  wrong for the dirty path and unsafe for a post-run step. `GetWikiAlteration` eligibility reads the upstream
  document config and handles the singular key only as a string. H11's census omits `fork_document_config`, so it
  cannot show the interim refusal breaks no stored binding.
- EVIDENCE (VERIFIED): `internal/ingestion/task/knowledge_compiler_wiring.go:241-256` (group keys deleted,
  `compilation_template_id` set per template), `:276-294` (`doc.ParserConfig`, then canvas);
  `internal/ingestion/component/knowledge_compiler/common/types.go:162-175` (string-only);
  `internal/entity/` `ForkDocumentConfig` (`TableName() "fork_document_config"`);
  `internal/ingestion/forkrun/store.go:39-40`; `forkrun/runner.go:374-384`; vendored
  `chunk_post_processor.py:451-491`; `internal/service/datasetartifact/service.go:1510-1524,1548-1629`; enumeration H11.
- SCOPE: A3, H11, §4, §5 pins. Pin cells: top-level scalar, list, multiple groups with overlapping templates,
  `ext` only, empty top-level over non-empty `ext` x worker plan, post-run Go compile, dirty recompile, alteration
  eligibility; snapshot missing (profile fallback), snapshot differing from profile; missing, inactive or foreign
  group. Upstream-only keys stay inert on fork plain parses. Re-run the census including `fork_document_config`.

### U2. Interim entries (§4 B1-B8; H13 correction)

- VERDICT: MAJOR
- REASON: The dataset create/update claim holds for a valid group binding: both routes validate shape and store the
  key with no group-existence or compile-admission check. But B3's unqualified "no normalisation" is wrong at the API
  boundary (the validator normalises a typed top-level group value before the Go merge). The two SUSPECTED cells
  settle as follows. B1: `CheckReset` admits the would-be config through the sidecar admit before any write
  (`admitForkReparseAs` -> `forkrun.AdmitDocumentAs`), so a new binding is refused at the PATCH door today, but only
  when the fork guard holds the document; it is re-checked under the lease before purge. B2: no admission; it
  writes the binding to an unparsed document and leaves a parsed document needing a reset untouched (counted as
  reparse-required). The migration backfill also completes profile configs and snapshots missing document configs,
  so B3/B4 are not the only writers. B8: the only mounted selector is the canvas Compiler form; the fork settings
  serializer can carry the key through `parser_config.ext`, but no fork settings page mounts a selector.
- EVIDENCE (VERIFIED): `internal/service/document/fork_document_update.go:298-336`;
  `internal/service/document/document_parse.go:409-415`; `internal/ingestion/forkrun/admit.go:191-203`;
  `internal/service/document/fork_apply_parser_config.go:140-180`; `internal/forksettings/dataset.go:258-294`;
  `internal/forksettings/create.go:17-26`; `internal/handler/dataset.go:284-307`;
  `internal/service/dataset/fork_routes.go:229-275`; `vision_sidecar/canonical_validate.py:265-276`;
  `internal/dao/migration.go:1623-1643`; `web/src/pages/agent/form/compilation-form/index.tsx:88`
  (only non-test mount of `CompilationTemplateFormField`).
- SCOPE: §4 table and its "shape of the interim". Writers to list: create, update, bulk apply (parsed/unparsed),
  upload and file link snapshot, migration backfill, frontend serializer. Removal must stay admitted.

### U3. Completion publication (A7, X8)

- VERDICT: BLOCKER
- REASON: Supplying `CompiledVariants` is not a reliable hand-off. `runTask` publishes the pending compile event
  even when `completeTask` settled the task to STOPPED; the pending event is in memory, removed before publication,
  and a publish error is only logged after the parse has settled. RC-649 covers work that reached the scheduler,
  not an event lost before the backlog append. The inventory also omits the second Go `doc_completed` producer,
  `replaceDirtyWikiProducts` (dirty-wiki path), which keeps its durable dirty row through a publish failure.
- EVIDENCE (VERIFIED): `internal/ingestion/service/ingestion_service.go:1101-1117` (publish after a settle that may be
  STOPPED), `:1641-1677`; `internal/ingestion/task/knowledge_compiler_wiring.go:440-452`;
  `internal/ingestion/knowledge_compile/event.go:108-119`; codegraph callers of `PublishCompleted`:
  `knowledge_compiler_wiring.go:452`, `ingestion_service.go:1675`.
- SCOPE: A7, §5. Pin: bound parse -> one completion after COMPLETED; concurrent stop or lost lease -> no publication;
  rejected vision generation -> no publication; failed append or restart at the hand-off -> eventual publication.
  The dirty recompile pins the same binding read and store selection through its own publisher.

### U4. Source selection (A4, X2, X3)

- VERDICT: MAJOR
- REASON: The proposed fixture is weaker than the prod loader. Prod selects available rows of the document, excludes
  both `compile_kwd` and `artifact_group_kind` rows, and orders by chunk order, page and top; it also recovers
  historical source rows mislabelled `wiki_doc_page_source`. The bounded Go `Search` returns Qdrant scroll order.
  Moving only the availability and `compile_kwd` tests into Go admits artifact-group rows and loses the order.
- EVIDENCE (VERIFIED by Codex; prod lines not re-read by the agent): ragflow_p1 `task_handler.py:1225-1327`;
  `internal/ingestion/task/knowledge_compiler_wiring.go:361-399`; `internal/engine/qdrant/docengine.go:430-482`.
- SCOPE: A4, X2, X3. Pin exact input ids and order across a page boundary with ordinary, unavailable, compile,
  artifact-group and TOC rows and a point-id order that differs from chunk order.

### U5. Lifecycle cells (T2-T5, X7, X9, X12-X16)

- VERDICT: BLOCKER
- REASON: The enumeration merges paths with different cleanup contracts and T4 contradicts the code. Full delete
  purges fork output before the variant lookup; remove-keep-file reads variants first; both reach
  `deleteDocEngineData`. Ingest re-parse, connector re-parse and delete-only reach `clearParseResults`, which
  after the fork purge runs `documentKnowledgeCompileTypes`, deletes the document's generated rows
  (`{doc_id, kb_id, available_int: 0}`) and publishes `doc_deleted` synchronously. So X15's expected value ("old
  per-document rows still in the compile store between purge and new compile") is the opposite of the current
  re-parse contract; `pipeline_executor.go:936-940` describes pipeline reconcile only. Settings PATCH has a separate
  purge and reset path. X9 covers only a never-bound document: a previously compiled document whose new compile
  yields zero products still needs its old variants routed (upstream unions old and new variants and task types).
  Both status paths update availability through the current engine; routing only the variant read leaves final
  non-wiki rows in the compile store outside the availability update.
- EVIDENCE (VERIFIED): `internal/service/document/document_parse.go:441-529`;
  `internal/service/document/wiki_refresh.go:198-211`; `internal/service/document/document_crud.go:375-406,454-481,615-655`;
  `internal/service/document/document_ingest.go:218-251`; `internal/service/document/fork_document_update.go:494-512`;
  `internal/ingestion/task/pipeline_executor.go:476-538,936-970`; codegraph callers of `PublishDeleted`:
  `document_crud.go:655`, `document_parse.go:529`, `user_delete.go:301`.
- SCOPE: §2.4, §5. Separate cells: full delete, remove-keep-file, ingest re-parse, connector re-parse, delete-only,
  PATCH reset. Pin: compiled document x binding cleared or zero-output compile; single and batch toggles x staged
  wiki and final structure rows; both stores and a shared merged page, including a failed compile or cleanup retry.

### U6. Dataset and admin deletion (T2, T5, X16)

- VERDICT: MAJOR
- REASON: T5 settles: the bounded `DropChunkStore` deletes `{kb_id}` from the tenant collection and never drops a
  per-dataset store; ordinary dataset delete takes the per-dataset drop only for datasets without a fork profile.
  Admin user deletion has its own pre-stage and post-commit path; for documents deleted from a surviving dataset it
  calls `PublishDeleted` with nil variants, which queues nothing (`PublishDeleted` returns early on empty variants).
  A selector on ordinary document delete leaves this path uncovered.
- EVIDENCE (VERIFIED): `internal/engine/qdrant/docengine.go:669-674`; `internal/engine/fork_qdrant_router.go:197-206`;
  `internal/service/user_delete.go:288-301`; `internal/ingestion/knowledge_compile/event.go:124-131`;
  `internal/service/dataset/crud.go:659-687,869-883` (Codex).
- SCOPE: T2, T5, X16. Pin ordinary and admin deletion x compiled fork dataset (including an empty dataset with
  residual compile rows and a worker in flight); admin deletion of one contributor of a surviving fork dataset,
  asserting per-document cleanup and shared-page retraction; tenant collection and neighbour datasets intact.

### U7. Sequencing with RC-649 (C7, T3, §3.4)

- VERDICT: BLOCKER
- REASON: RC-649 is a correctness dependency, not only a retry cap. A later `doc_completed` can overtake a failed
  in-flight `doc_deleted`; the reclaimed delete runs with a fresh token and matches by document id alone. Under X
  that destructive match moves from source chunks to fresh compile rows (T3, `DeleteDocLevelForDocs`). With U5 the
  ordinary re-parse itself emits `doc_deleted` then `doc_completed` for the same document, so the race is on the
  main path, not an edge. The design must be written against RC-649's resulting contract (which synchronous
  publisher owns per-document deletion). The status API's kind-filtered branch resets state and error to idle when
  it counts no entries, which would hide a terminal failure.
- EVIDENCE (VERIFIED by Codex): `docs/develop/production_bug_register.md:11748-11769,11803-11804`;
  `internal/ingestion/knowledge_compile/scheduler.go:352-389,437-452,675-733`; `consumer.go:743-776`;
  `compilation_status.go:67-91`.
- SCOPE: §3.4 sequencing (state "after RC-649", not "with"), §5. Pin a failed old delete followed by a fresh parse
  x reclaim, fresh source and compile rows surviving; permanent batch failure x terminal state and retained error,
  status with `kind=wiki`.

### U8. Read and write scopes (E1, E5, E6, §2.6, X17-X23)

- VERDICT: MAJOR
- REASON: A missed selector does not always fail closed (contradicts §3.3 "a missed site fails closed"): a `{doc_id}`
  read answers zero variants, `GetChunk` misses a compiled row, and `ChunkStoreExists` answers true from the tenant
  collection when the compile collection is absent. Navigation is an omitted consumer dependency: a wiki completion
  with no navigation input calls `removeNavLocked` -> `RemoveDoc`, whose `nav_cluster` filter the bounded surface
  refuses. E1 misses the keyword feature gates on navigation and wiki graph. E5's fork agentic selector is
  unnecessary: the Go chat pipeline guards classic and agentic dispatch and fork sessions bypass it. X18 must tell
  an empty list from a missing page; X19 needs a populated structure result (an empty answer passes on the wrong
  store).
- EVIDENCE (VERIFIED for the consumer branch; rest Codex): `internal/ingestion/knowledge_compile/consumer.go:861-868`;
  `internal/service/nlp/datasetnav.go:240` (`nav_cluster` filter; Codex cited it as `nlp/datasetnav.go`);
  `internal/engine/fork_qdrant_router.go:208-216`; `internal/engine/qdrant/docengine.go:126-130`;
  `chat_pipeline.go:419-435,1163-1171`; RC-644 worktree `rc644_structure_qdrant_integration_test.go:318-336`.
- SCOPE: §2.5, §3.3, §5. Enumerate navigation reads, upserts and removals. Pin a compiled row id absent from the
  source store, tenant collection present with compile collection missing, list/detail/HEAD on a never-compiled
  dataset. Replace P14 with a populated fork structure test; carry RC-644 guard, keyword fallback and RC-648 pins.

### U9. Reference corrections (H15, R4, R10/S3, R14, C4)

- VERDICT: MINOR
- REASON: H15 mixes the fork's page and entity schemas (entity rows are `compile_kwd = wiki_entity`, relations
  `wiki_relation`, `wiki_page` is the page row); `writer.go:183-185` is a delete filter, Go's merged stamp is in
  `mergedChunkMap`. R4 can be settled: the non-wiki pass invokes wiki PLAN and REFINE when synthesis is enabled with
  an example (`runner.py:620-694`). R10/S3 omit the vendored no-evidence text branch (empty vector map). R14: prod's
  settings reset deletes by `doc_id` before re-parse. C4: the bounded engine also serves scoped PageRank updates and
  removal.
- EVIDENCE (Codex VERIFIED; not re-read by the agent): ragflow_p1 `dataset_wiki_generator.py:800-810,841-853`,
  `runner.py:620-694`, `document_service.py:2331-2349`; Go `writer.go:1193-1216`; `docengine.go:619-641`; vendored
  `qdrant_conn.py:990-1023`.
- SCOPE: the cited cells only.

### U10. Missed trigger: chunk switch and remove mark wiki dirty on fork datasets (reviewer-agent finding)

- VERDICT: MAJOR
- REASON: The enumeration names "the dirty-wiki compile" as a scope but lists no publisher of it. `SwitchChunks` and
  `RemoveChunks` call `markWikiDirty` -> `MarkWikiDocumentDirty`, and neither refuses a fork-profile dataset (only add
  and update do, via `refuseForkChunkWrite`); their engine calls (`UpdateChunks {id, doc_id}` availability,
  `DeleteChunks {id, doc_id}`) are served by the bounded engine. So once a fork document is bound, a chunk toggle or
  delete queues a dirty-wiki recompile that runs `compileDirtyWikiDocument` with the wrong config (U1) and publishes
  through `replaceDirtyWikiProducts` (U3). Under operator decision "compile on every parse" this is an additional
  trigger the design must either serve or refuse explicitly. `markDocumentWikiDirty` (`wiki_refresh.go:214`) has no
  callers (CodeGraph).
- EVIDENCE (VERIFIED): `internal/service/chunk/chunk.go:1404-1427` (switch), `:1833-1875` (remove), `:2298-2305`;
  refusals only at `:1494`, `:1952`, `:2046`; `internal/ingestion/knowledge_compile/wiki_dirty.go:79`.
- SCOPE: §2.1 (A8 trigger cells), §3.3 entry-scope list, §5 (pin: chunk switch and remove on a bound fork document
  x dirty recompile on the compile store with the fork config, or a named refusal).

### U11. Citation accuracy (question 1)

- VERDICT: NIT
- REASON: The spot-checked file:line cites hold at `ea88312ed7`: H13 (`canonical_plan.py:419-423`,
  `runner.go:388-389`, `admit.go:292-293`), B1-B5 forksettings lines, router `admitCreate :124-140`, bounded
  `CreateChunkStore/InsertChunks :84-89`. Only Codex's own cite `nlp/datasetnav.go` was wrong (path is
  `internal/service/nlp/datasetnav.go`). Incorrect claims are the content errors in U1, U2 (B3), U5 (T4/X15), U8
  (§3.3 fail-closed) and U9, not line drift.
- EVIDENCE: reads in this run.
- SCOPE: none beyond the units above.

## Verified clean

- H13's correction holds: a recognised group binding on the effective config yields `structure_compile` in plan;
  the worker turns it into `ErrNotAdmitted`; re-parse admission refuses the named document before purge; a PATCH
  that binds is refused before any write when the guard holds the document. A dataset-level save succeeds and the
  next parse fails with a named reason.
- §4 interim claim: dataset create and update store the binding key with no group or admission check (true; see U2
  for the normalisation nuance and the other writers).
- Ingestion boundary: the Go fork result carries no compile variants; the canonical index mode ends after index,
  vision and TOC; prod compiles non-wiki kinds on the plain last-chunk path and wiki on the operator run action.
- Storage premise: router selects per dataset and refuses mixed reads; bounded engine refuses compile inserts and
  store creation; the document-scoped variant read is served; C1's `{doc_id, exists}` read is refused; the
  per-dataset store answers missing collections as empty on reads.
- Shape X is sound under the operator decisions provided the binding (U1), publication (U3), lifecycle (U5, U6),
  sequencing (U7), scope (U8) and trigger (U10) requirements are carried into the design. It keeps Go out of the
  fork's tenant collection and does not import or mount ragflow_p1.

## Interaction with RC-644 and RC-649

- RC-644: X replaces P14 (needs a populated structure test, U8) and reuses RC-644's guard and keyword-fallback pins
  on the selected store.
- RC-649: hard prerequisite (U7). Re-parse under X emits `doc_deleted` then `doc_completed` for one document (U5),
  so the stale-delete replay hits fresh compile rows on the normal path.

## Verdict

REVISE
