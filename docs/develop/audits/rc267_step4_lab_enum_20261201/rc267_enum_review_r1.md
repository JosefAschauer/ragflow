# RC-267 step-4 lab enumeration review, round 1

Reviewer: codex gpt-6.2-sol (profile: default; binary 0.172.0), findings merged with an in-model pass. Every finding below was verified against the code by the main reviewer. [C] = Codex, [M] = in-model, [C+M] = both.
Scope: docs/develop/audits/rc267_step4_lab_enum_20261201/README.md (+ hunkclass.py/out, step4_files.txt), uncommitted. Tree unchanged after Codex (`git status --short`).

## Impact checked
- `codegraph callers` VisionCollectionNames, legacyCollectionName, DropVisionCollection (+ --file vision.go), DeleteVisionDocumentPoints, VisionDocumentImageIDs, SetVisionDocAvailability, SetVisionQuantization, DeleteSparseVectorsByDataset, DropDatasetVision, visionCollection, VisionCollectionState, InspectVisionCollection, PurgeDocument. Codex: callers+impact for the same plus planForkVisionSteps, visionAttempt, PrepareEnrich, _vision_collection_names, _is_vision_index, restitch_group_displays.
- Literal greps: `git grep -n '_vision"' -- 'internal/*.go' 'cmd/*.go' ':!*_test.go'` (26 lines; `-o` 28 occurrences); same outside internal/cmd (0); `_vision[^"]|"vision"`; `VisionCollection\b`; `ListCollections|"/collections"|DeleteCollection`; sidecar non-vendor `_vision|vision_index_name`; vendor `vision_index_name|VISION_COLLECTION_SUFFIX|_is_vision_index`; `_hydrate_group_members|_fetch_page_frames|_vision_collection_names`.
- Re-ran hunkclass.py: output identical to hunkclass.out.
- Read-only: GET http://172.20.0.2:6333/collections; prod rc267_step2_enumeration_20261128.md rows N17/N20/N21/N22.

## Findings

### F1 [M] Low
UNIT: §2 header (and the brief's hard fact)
VERDICT: WRONG COUNT
REASON: The command returns 26 lines (28 occurrences: vision_lifecycle.go:14 and visualgraph.go:187 carry two), not 27. All 26 lines are covered in §2a/§2c.
EVIDENCE: `... | wc -l` = 26; `git grep -o ... | wc -l` = 28.
SCOPE: §2 line 54.

### F2 [C+M] Medium
UNIT: §7 W6
VERDICT: CONTRADICTED
REASON: After process death between a store step and the commit, row, propagated document configs and record all stay old (record + generation are written in the same tx as the row, fork_vision_settings.go:514-537). The next run's snapshot comes from the plan (runner.go:360, 668, 840), so it is the old settings, equal to the old record: visionSettingsGate and earlySettingsCheck admit it (sidecar.go:548-566, 592-607). The existing-collection schema check on the vendored create path ignores quantization (qdrant_conn.py:1150-1175 `_vision_schema_matches`: multivector config and sizes only). So no VisionSettingsMismatch; the run writes into a collection whose quantization (or sparse state) differs from record and row. Only the user's repeat of the settings change converges (idempotent steps; equal mode is a no-op, vision.go:180-182).
EVIDENCE: as cited.
SCOPE: §7 W6 row (and the §4 "Collection settings record" sentence if it is meant to cover this).

### F3 [C+M] Medium
UNIT: §2a row forkrun/enrich.go:198 (fence column) / §2 completeness
VERDICT: MISSING SITE + FENCE INCOMPLETE
REASON: PrepareEnrich reads the gen-0 name BEFORE the tenant lock: CollectionExists (enrich.go:297) and documentPointIDs (:312); the lock is at :319, the generation check at :327. With a gN-only dataset the gen-0 probe returns false and the enrichment proceeds without its vision part (vision GC skipped silently).
EVIDENCE: internal/ingestion/forkrun/enrich.go:296-333.
SCOPE: §2a enrich.go row or a §2b bullet.

### F4 [C+M] Medium
UNIT: §2b completeness (consumers of the runner.go:837 attempt name)
VERDICT: MISSING SITES
REASON: Only qdrant-helper consumers are listed. Missing: sidecar.go:550 visionSettingsGate (existence of vision.Collection decides RECORD vs compare; a gen-0 absent => the snapshot is recorded), sidecar.go:596 earlySettingsCheck (absent => pass, runs before the tenant hold, :274-288), the collectionReady probe Codex cites (sidecar.go:401/440, not re-read by me: SUSPECTED), forkindex/gateway.go:340 (initVision trigger), :899 (admission match; cited only in §3), :1343-1347 (VisionUpserted journal).
EVIDENCE: as cited.
SCOPE: §2b new bullets.

### F5 [C+M] Medium
UNIT: §3 bullets 1-3, §5 rows N12/N13/N21/N22
VERDICT: MISCLASSIFIED + MISSING
REASON: vision_pipeline.py:3038 (N21, _hydrate_group_members) and :5748 (N22, _fetch_page_frames, absent from §3) call search.py's _vision_collection_names (:278-291). Both are called by vendored dialog_service.py:2065, :2399; canonical_answer.py imports dialog_service and vision_pipeline (ANSWER_MODULES :46-50) and runs the turn (run_turn :559). So N21/N22 are reached via canonical_answer, not "not reached because Go owns the route". §3's "every canonical entry point receives only the text collection" holds for index/vg/enrich only; canonical_answer gets tenant_ids/kbs. Codex also names search.py:628,688,782,960 as further readers of the same builder (not re-read by me).
EVIDENCE: as cited; Codex traced canonical_answer.py:426,651 → async_chat.
SCOPE: §3, §5.

### F6 [C] Medium
UNIT: §3 bullet 2 and §5 rows N15-N17, N18-N20
VERDICT: MISCLASSIFIED
REASON: N17 (cleanup_partial_document_index → DocumentService.delete_vision_points_by_doc_id, task_executor.py:532, :1841) is replaced by a no-op in canonical_index (install_vision_adapters sets executor.cleanup_partial_document_index = keep_partial_index, canonical_index.py:493-509): not reached. N20 (artifact_enrichment.py:1546) is inside restitch_group_displays, which has only a test caller in the lab tree (prod: script caller, rc267_step2 row N20); canonical_enrich does not reach it.
EVIDENCE: as cited; `git grep restitch_group_displays` in vision_sidecar = def + test only.
SCOPE: §3, §5.

### F7 [C] Medium
UNIT: §5 P1/P2, §7 W1/W2 and RC-358
VERDICT: WRONG ROUTE CITED (verdicts hold)
REASON: PUT /datasets/<id> for fork-profile datasets goes handler/dataset.go:595 → UpdateForkDataset (fork_routes.go:461) → updateForkDatasetVision (:482). The cited update.go:260-266 and :354 / :518-521 are the upstream route. Fork-route equivalents: lock conflict → CodeConflict refusal fork_routes.go:602-604; pagerank compare n != kb.Pagerank :691 before commit; store write after commit :745-748 returning a refusal. RC-358 "core: no" is overbroad: the shared helper updateDatasetPagerankChunks swallows ErrIndexNotFound (update.go:603-607), which the Qdrant doc engine returns when the text collection is absent (docengine.go:615-616), so a save succeeds without applying PageRank there.
EVIDENCE: as cited.
SCOPE: §5 P1/P2 row, §7 W1/W2 and RC-358 rows.

### F8 [C] Medium
UNIT: §7 W3
VERDICT: OVERBROAD
REASON: The "store steps already ran ... nothing else was saved, retry" suffix (fork_vision_settings.go:302-306) is added to any RouteError from the second pass, including errors after the commit (pagerank store error fork_routes.go:745-748, forkDatasetResponse :750-753), where row and record WERE saved.
EVIDENCE: as cited.
SCOPE: §7 W3 row.

### F9 [C] Medium
UNIT: §7 W8 (and W9)
VERDICT: DECIDABLE FROM CODE, left open
REASON: PlanVisionStoreSteps returns an empty plan whenever the STORED config has vision off (forksettings/dataset.go:364-368), including on an enable request; quantize is planned only for a present collection (fork_vision_settings.go:450-452). So a retained populated collection keeps its old mode while the row changes, and an enable records the requested mode without a PATCH. W9 (Codex, not re-read by me: SUSPECTED): an absent dataset key lets the document's quantization win (canonical_plan.py:327, vision_rag.py:330), matching pinned prod; D5 is the change.
EVIDENCE: as cited.
SCOPE: §7 W8/W9 rows. W4 not verified by either reviewer.

### F10 [C+M] Low
UNIT: §2a vision.go:232 fence; §2b completeness (legacy and lab-data)
VERDICT: INCOMPLETE
REASON: DropVisionCollection is also reached via Client.DropDatasetVision (vision_lifecycle.go:196) from dataset delete (crud.go:602) and user delete (user_delete.go:455,471); the fence column names only the settings route. Not listed: DeleteLegacyDocumentPoints / DeleteLegacyDatasetPoints (vision_lifecycle.go:94-119), planForkVisionSteps' VisionCollectionState (:396) and legacy exists (:442), labdata importer rollback DeleteCollection(e.Key) (importer.go:1339) and manifest-driven create/upsert (Codex: importer.go:971,993), exporter absent-collection error (Codex: export.go:855).
EVIDENCE: codegraph callers DropVisionCollection --file internal/engine/qdrant/vision.go; reads.
SCOPE: §2a/§2b.

### F11 [C] Low
UNIT: §3 qdrant_conn / scripts / harness
VERDICT: INCOMPLETE
REASON: Vendored qdrant_conn methods that take an explicit name (create/schema check :1150-1175, :1201, :1237, :1298, retrieve_vision_vectors :1373, get_points_payloads :1476) and per-script behaviour (backfill_vision_structural.py:492 asserts the gen-0 name; audit_vision_image_refs.py:86-87 probes gen 0 + legacy; text_lexical_migration.py:153-155 excludes `_vision`) are folded into "scripts/*" and the :146 bullet. Harness: probe_harness.py:125 is_vision, oracle_export.py:85 listing not listed.
EVIDENCE: vendor grep output; Codex rows.
SCOPE: §3 lists.

### F12 [M] Low
UNIT: line citations
VERDICT: MIS-CITE
REASON: §2b ":376" is the error text (call :374, used at :388/:442). §4 "fence enrichment.go:327" is forkrun/enrich.go:327 (forkrun/enrichment.go:327 is fenceToken). §7 W8 449-451 → 450-452; W5 489-491 → 490-494.
SCOPE: line numbers only.

### Rejected
- [C] §2c "QueryHybrid misclassified": query_advanced.go:22 refuses every `_vision` name, gen 0 included; a gN name is treated exactly like gen 0, which is what §2c claims. Not a contradiction.

## Verified clean
- §1: hunkclass.py re-run is identical to hunkclass.out; 35 / 13 (9+3+1) / 5 / 31 = 84; older-base and lab-change line counts match.
- §2a: runner.go:837, visiongateway.go:57, forkindex/enrichment.go:170, visualgraph.go:187, registry.go:243/247 with gateway.go:159 RefusalCollection, vision_lifecycle.go:14/21, sidecar.go:294-299 fence.
- §2b: PurgeDocument callers (runner.go:381, fork_document.go:433, purge.go:493 hold guard; user_delete.go:578 reaches it via HoldGuard(EnginePurger), a different call form); SetVisionDocAvailability callers; DeleteSparseVectorsByDataset only from :497.
- §3: vendored builder lines (task_executor 1717/1822, visual_graph 1921-1922, artifact_enrichment 1767/1884, search 288/291/1291, dataset_api_service 436/497/667/674, storage_artifact_gc 44, document_service 67-276/808); canonical text-collection checks; storage GC not imported by any canonical module.
- §6: qdrant-go 14 collections, 9 `_vision`, all per-dataset gen 0 (3 + 6 tenants).
- §7: W7 (vision.go:173-178); SetVisionQuantization strict.

## Overall verdict
REVISE: F2-F9 change reach verdicts or add missing sites. The fixes touch only the doc.
