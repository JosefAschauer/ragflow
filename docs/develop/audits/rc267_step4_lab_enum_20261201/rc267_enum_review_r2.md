# RC-267 step-4 lab enumeration review, round 2 (final)

Reviewer: codex gpt-6.2-sol (profile: default; binary 0.172.0, exit 0), merged with an in-model pass. Every finding below was re-read against the code by the main reviewer. [C] = Codex, [M] = in-model, [C+M] = both.
Scope: docs/develop/audits/rc267_step4_lab_enum_20261201/README.md, the sections round 1 touched (§2 header, §2a, §2b, §3, §4 enrichment fence, §5 N12-N22 and P1/P2, §7, §8 last bullet). Tree unchanged after Codex (`git status --short`: no tracked changes).

## Impact checked
- `codegraph callers`: PrepareEnrich (runEnrich + tests), UpdateForkDataset (handler/dataset.go), updateDatasetPagerankChunks (updateForkDatasetPass fork_routes.go:746 + upstream UpdateDataset). Codex: callers+impact for PrepareEnrich, visionSettingsGate, earlySettingsCheck, UpdateForkDataset, updateForkDatasetVision, updateDatasetPagerankChunks, PlanVisionStoreSteps, DropDatasetVision, restitch_group_displays (test callers only), keep_partial_index (installed by install_vision_adapters).
- Reads: forkrun/enrich.go:196-335; forkrun/sidecar.go:270-300, 400-446, 540-610; forkindex/gateway.go:336-342, 895-901, 1340-1348; runner.go:358-362, 666-670, 835-842; fork_vision_settings.go:296-308, 396-425, 446-454, 486-540; forksettings/dataset.go:312-370; fork_routes.go:98-100, 461, 598-606, 688-693, 740-756; handler/dataset.go:590-598; update.go:598-610; engine/qdrant/docengine.go:72-76, 610-618; labdata/export.go:853-866; crud.go:536-542; sidecar canonical_answer.py:44-51, 557-561; dialog_service.py:168-171, 2063-2066, 2397-2400; vision_pipeline.py:3036-3039, 5746-5749; search.py:278-292; canonical_index.py:493-510; artifact_enrichment.py:1544-1547; qdrant_conn.py:146, 1150-1177; vision_rag.py:326-334; canonical_plan.py:322-335; audit_vision_image_refs.py:84-88; text_lexical_migration.py:153-155; manifest.json.
- `git grep -n '_vision"' ... | wc -l` = 26.

## Round-1 application check
F1 applied (26). F3 applied (enrich.go:297/312/319/327 verified). F5 applied (canonical_answer chain verified: ANSWER_MODULES :46-50, run_turn :559, dialog_service :2065/:2399 call _hydrate_group_members/_fetch_page_frames, which call search._vision_collection_names). F6 applied (keep_partial_index :493-509; restitch test-only). F7 applied (handler :595 -> fork_routes :461; CodeConflict :603-604; pagerank :691, :745-748; ErrIndexNotFound swallow update.go:603-607; docengine :615-616, :74). F8 applied (suffix fork_vision_settings.go:302-306 wraps any RouteError from updateForkDatasetPass, which contains the post-commit pagerank write). F12 applied. F2, F4, F9, F10, F11: applied with the residuals below.

## Findings

### R2-1 [C+M] Low
UNIT: §2b attempt-name consumers (F4 residual)
VERDICT: MIS-CITE
REASON: `sidecar.go:401,440 (collectionReady)` points to the wrong lines. collectionReady is defined at :425; its vision existence check is :444 (text :429); it is called from holdTenant at :407 and :412, where the result decides a shared vs an exclusive tenant hold. A gN-only dataset makes the gen-0 probe false, so the call takes the exclusive hold (not silent data loss; a lock-mode effect).
EVIDENCE: internal/ingestion/forkrun/sidecar.go:401-446.
SCOPE: §2b line 80-81: replace the cite and drop "not re-read".

### R2-2 [C] Low
UNIT: §7 W6 (F2 edit)
VERDICT: OVERBROAD (conditional stated as universal)
REASON: "the next run's snapshot ... matches the old record" holds only when that document's plan equals the record. By W9 a dataset without the quantization key keeps the document's value (canonical_plan.py:327-333), so a later document can carry a different value and is refused by compareVisionSettings (sidecar.go:573-575, 604-605) rather than admitted. Silent admission is the common case, not the only one. Also, the drop step's crash case leaves no collection; the next run records and creates with the old snapshot (sidecar.go:554-555), so record and collection agree there; the "differs" outcome is the quantize/wipe case.
EVIDENCE: as cited; fork_vision_settings.go:486-503.
SCOPE: §7 W6 row wording ("when the snapshot equals the old record"; name quantize/wipe).

### R2-3 [C+M] Low
UNIT: §7 W8 (F9 edit)
VERDICT: MISSING REACH CONDITION
REASON: An enable toggle is refused whenever the dataset's chunk count is non-zero (PlanVisionGuard, forksettings/dataset.go:322-327). So "populated collection kept through vision-off, then enable" reaches only when chunk_num is 0 while the collection still holds points (the count is best-effort, fork_vision_settings.go:405-408; §6 shows six lab datasets with chunk_num 0). In that case planForkVisionSteps keeps the populated collection (`present` stays true, :404-415) and the record is replaced without a PATCH, as the row says. Codex's further claim that a missing record or a different retrieval model is refused on this path was NOT confirmed: the :404 branch drops only an empty collection and refuses nothing (SUSPECTED, unverified). Cite nit: PlanVisionStoreSteps is :366-369, not :364-368.
EVIDENCE: as cited.
SCOPE: §7 W8 row: add the chunk_num-0 condition.

### R2-4 [C] Low
UNIT: §2b lab-data and delete guard (F10 residual)
VERDICT: MIS-CITE + resolvable open point
REASON: export.go:855 is the store loop; the absent-collection error is at :864. The "NOT verified" guard on dataset delete is decidable: crud.go:539-542 takes forkrun.GuardForkDocuments over the documents' run leases (not the tenant index lock); per Codex it acquires nothing for an empty document list (purge.go:337/404, not re-read by me: SUSPECTED).
EVIDENCE: internal/forkquery/labdata/export.go:853-866; internal/service/dataset/crud.go:536-542.
SCOPE: §2b lines 84-85, 95-97.

### R2-5 [C+M] Low
UNIT: §3 script/helper inventory (F11 residual)
VERDICT: INCOMPLETE + MISCLASSIFIED
REASON: audit_vision_image_refs.py:84-88 (probes per-dataset gen-0 and legacy names) is still not listed. text_lexical_migration.py is under vision_sidecar/vendor/rag/utils/ and in manifest.json, yet §3 lists it under "Further non-vendor sites".
EVIDENCE: vision_sidecar/vendor/scripts/audit_vision_image_refs.py:84-88; vision_sidecar/vendor/rag/utils/text_lexical_migration.py:153-155; `grep -c text_lexical_migration vision_sidecar/manifest.json` = 2.
SCOPE: §3 lines 135-143.

## Verified clean (new claims)
§2a enrich.go row; §2b visionSettingsGate :550 / earlySettingsCheck :596 / pre-hold :274-288 / gateway :340, :899, :1343-1347; §3 canonical_answer chain, N17 no-op, N20 test-only, _vision_schema_matches ignores quantization; §4 fence enrich.go:327; §5 N12-N22 and P1/P2; §7 W3 suffix scope, W5 :490-494, W9 (vision_rag.py:330 keys, canonical_plan.py:327-333), RC-358 row; §8 last bullet.

## Remaining risk
All five residuals are Low and doc-only (citations, a missing reach condition, two inventory gaps). R2-2 and R2-3 were introduced by the round-1 edits (overstated W6 universality, W8 missing the chunk_num-0 condition); R2-1, R2-4, R2-5 are incomplete applications of round-1 findings. None changes a reach verdict (W6 and W8 still reach). The underlying code behaviour (W3 suffix, W6, W8, RC-358 swallow) is pre-existing and already listed as register candidates in §8.

## Verdict
APPROVE WITH CHANGES.
