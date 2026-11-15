Reviewer: codex gpt-6.1-sol (profile: default). Exit 0; `git status --short` shows no tracked changes afterwards. Raw output: /tmp/claude-1000/-home-jo-rf-ragflow-go/d17595e5-cd67-4759-9ae0-88f880357782/scratchpad/codex_r2_d175.out. Codex found findings 1-4. Findings 5-8 come from my own pass. I checked every finding against the code.

Scope: fork_predicate_design.md v1.1 at 75c82d26d, measured against fork_predicate_review_r1.md. Only Q1 and Q2 are answered.

## Impact checked
- codegraph callers: deleteDocumentFull, DeleteDocument, DeleteDocuments, GuardDocumentsByID, PrepareForkReparse(With), Ingest, StartParseDocuments, leaseForkRun, forkProfileOf, checkForkKB, checkForkDocumentRow, applyForkVisionToggle, applyForkKB, refuseForkMetadataConfig, startForkPurgeSweep, startForkVisualGraphSweep, forkPurgeCandidates, purgeForkDocument, sweepForkEnrichment, start/sweepForkEnrichmentMarkers, guardForkDocuments, InsertDocument, deleteDocRecordWithCounters, DeleteFiles. Codex also ran codegraph callers and node on the new-row symbols.
- Method values: Codex's Serena confirmed chunk.go:847 (PrepareForkReparse). My own grep found chunk.go:866 (StartParseDocuments) and syncer.go:61 (documentService passed as SyncDocumentDeleter).
- Literal greps: ForkSettingsMode, "qdrant", DocEngineType(), VisionStore() holders, DOC_ENGINE and env_file in docker/, doc_engine in /home/jo/rf/config_go/service_conf.go-lab.yaml, assertNoLabWork.

## Q1: r1 folds
- r1 #1 (missing sites): folded as rows 7, 15, 22-26, 35 and 36, plus the "not fork-table reads" list. The sweep gate sits at their start and the tx of the apply helpers is kept. Folded, with the cell errors in findings 3, 4 and 6.
- r1 #2 (cell corrections):
  - Folded: row 24 (pluck, lease, before the tx), the :1102 and :1105 deletes in row 34, S on rows 19, 29 and 30, ListDatasets moved to row 37, and the ForkSettingsMode sites in F4 and row 40.
  - NOT folded: row 17 (finding 2).
- r1 #3 (D3 shapes): folded. The early-return list and the sweep start gate are in place.
- r1 #4 (F2 wording): folded. The comment fix is deferred to the implementation unit.
- r1 #5:
  - (a) and (b): folded correctly.
  - (c) DocEngineType precedence: folded. F4 then adds a wrong lab provenance (finding 1).
- r1 #6 (importer): folded as P2. The supporting sentence overstates (finding 5).
- r1 #7: folded as P1 with a wrong mechanism (finding 1).
- Q4 D4 wording: folded.

## Findings (UNIT / VERDICT / REASON / EVIDENCE / SCOPE)
1. UNIT F4 + D2 P1 | VERDICT wrong deployment premise, Medium, VERIFIED (Codex + own)
   REASON: the lab does not take its mode from docker/.env.
   - api, ingestor and admin share one bind-mounted service_conf.go-lab.yaml through the x-app anchor, with `doc_engine: qdrant`.
   - compose.go-app.yml sets no DOC_ENGINE and no env_file .env.
   - docker/.env:36 is `DOC_ENGINE=${DOC_ENGINE:-elasticsearch}`, injected only by the upstream compose files.
   So a runbook step "change DOC_ENGINE in docker/.env" would do nothing in the lab. P1's conclusion still holds, because one file serves all processes.
   EVIDENCE: design:40-42, :146-148; docker/compose.go-app.yml:31, :87, :131; /home/jo/rf/config_go/service_conf.go-lab.yaml:6; docker/.env:36; docker/docker-compose-base.yml:14 (env_file .env).
   SCOPE: the provenance sentences in F4 and P1. P1 names the shared service_conf (and DOC_ENGINE only where a deployment sets it). The D2 message names the same knob. The precedence statement and the whole-stack-stop rule stay.
2. UNIT §2 row 17 (r1 #2 not folded) | VERDICT process omitted, Low, VERIFIED (Codex + own)
   REASON: syncer prune reaches deleteDocumentFull, so the cell should read A, S.
   EVIDENCE: syncer.go:61 → sync_prune_service.go:62 DeleteStale → document_crud.go:216 DeleteDocument → deleteDocumentFull → guard at document_crud.go:290.
   SCOPE: row 17's Proc cell.
3. UNIT §2 row 15 | VERDICT wrong role, Low, VERIFIED (Codex + own)
   REASON: by §2's own definitions this is a lease, not a dispatch. leaseForkRun reads the profile, then calls HoldRunLease.
   EVIDENCE: fork_document.go:302, :309-313.
   SCOPE: row 15's role cell. The D3 shape (Of) is unchanged.
4. UNIT §2 row 23 | VERDICT caller missing, Low, VERIFIED (Codex + own)
   REASON: ChunkService also reaches the GuardDocumentsByID JOIN through the stored method value PrepareForkReparse. The D3 gate at GuardDocumentsByID covers it, but §4's "through their entry points" pins would not include it. Further, smaller entry: skill_space.go:575/580 → DeleteFiles → row 22.
   EVIDENCE: chunk.go:845-853 → document_reparse.go:26 → :39; skill_space.go:575, :580.
   SCOPE: the Site cells of rows 22 and 23, and the §4 pin list.
5. UNIT D2 P2 supporting sentence | VERDICT overstated, Low, VERIFIED (own)
   REASON: "The import already requires a quiet lab (assertNoLabWork for rollback)" claims more than the code does.
   - assertNoLabWork is a data check, run on rollback only, that the lab has not touched imported rows. It does not check that the app is stopped.
   - The import phase has no such check.
   The precondition itself stands. Only its "already" support is wrong.
   EVIDENCE: importer.go:1317-1319, :1363-1371.
   SCOPE: that one sentence. P2 is a runbook precondition, not an existing check.
6. UNIT §2 row 25 | VERDICT process over-inclusive, Low, VERIFIED (own)
   REASON: the syncer's StartParseDocuments calls pass neither ApplyKB nor EnableVisionRAG, so checkForkKB, applyForkVisionToggle and applyForkKB run in A only. This is harmless for the design, since D2 covers the syncer anyway.
   EVIDENCE: sync_document.go:187, :273-280, :440; document_parse.go:139, :155, :173.
   SCOPE: row 25's Proc cell.
7. UNIT D1 wording | VERDICT imprecise, Low, VERIFIED (own)
   REASON: D1 says Enabled() "replaces" the two VisionStore probes, but those probes return the vision client handle that the purge and settings code use. Enabled() can gate them; it cannot replace them.
   EVIDENCE: forkrun/purge.go:63-70; service/dataset/fork_vision_settings.go:53-60.
   SCOPE: D1 says "gates" for the probes.
8. UNIT §4 pin coverage | VERDICT gap, Low, VERIFIED (own)
   REASON: the fork-off pins cover "sites 1-36", but D1 moves the gate of rows 37-39 (ForkSettingsMode and the VisionStore probes) onto Enabled(). Those rows then lose their off-mode pin.
   EVIDENCE: design:203-204, :112-115, :131-133.
   SCOPE: the §4 pin range is 1-39.

## Verified clean
- New rows 7, 22, 24, 26, 35, 36 and 37: every file:line, role and process is correct.
  - metadata.go:32/:128 → fork_routes.go:765, unconditional ProfileConfig.
  - file_delete.go:73/:154.
  - user_delete.go:547, the pluck on dao.DB.
  - fork_document_update.go:612/:619 (and :569/:663 in row 25).
  - ingestion_service.go:292/:294.
  - forkPurgeCandidates JOIN at fork_document.go:357, forkSweepInterval 30 s (:290). purgeForkDocument is reached only from the sweep.
  - visualGraphSweep flag at fork_visual_graph.go:106; crud.go:869.
- F4 split:
  - Fork-mode spellings: fork_routes.go:38, fork_document_update.go:32, handler/dataset.go:254/501/1040, handler/document.go:1144/1705, crud.go:64/869, document_dataset_update.go:600, fork_models.go:22.
  - Capability checks: document_dataset_update.go:895, user_delete.go:316, :572.
  - DocEngineType precedence: general_config.go:105-109, environments.go:151-155.
- D3 early returns match today's no-profile results:
  - forkRoute returns (nil, false, nil) (chat_fork.go:75-77, :108-109).
  - GuardDocumentsByID returns a non-nil &Guard{} (purge.go:460-479). admitGuarded on that empty guard returns nil with no reads.
  - guardForkDocuments returns &forkrun.Guard{}.
  - checkForkDocumentRow returns (false, nil); applyForkVisionToggle returns nil. applyForkKB runs only after checkForkKB reported fork.
  - Implementation constraint: the early return must be a non-nil empty Guard, because callers use Holds, Release and Context.

## Tests touched
None (design review).

## Remaining risk (final round)
- 1 (F4/P1 provenance): regression in v1.1. The wording came from r1 #7, and the operational instruction would point at the wrong file.
- 2 (row 17 S): fold miss of an r1 item. The gap itself is pre-existing.
- 3 (row 15 role): regression in v1.1 (new row).
- 4 (row 23 and chunk caller): regression in v1.1 (new row, incomplete). The functional coverage holds through the shared gate.
- 5 (P2 "already"): regression in v1.1 (new wording).
- 6 (row 25 S): regression in v1.1 (new row). Harmless.
- 7 (D1 "replaces"): regression in v1.1 (new wording).
- 8 (§4 range): regression in v1.1.
None of these breaks the design's mechanism. All fixes are cell-level or text-level edits.

## Verdict
SHIP WITH FIXES (design only). Fix finding 1 before the runbook and D2 message are written. Findings 2-8 are cell and wording edits and can be folded without another review round.
