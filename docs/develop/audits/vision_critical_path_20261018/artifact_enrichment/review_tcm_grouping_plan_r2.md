# Review r2 — tcm_grouping_plan.md (HEAD bed391ce1)

Status: in progress

## In-model findings (written while Codex gpt-6.1-sol runs)

N1 Low - P5 step 2 "check 55 ingestion tasks CREATED" is wrong: the API publishes and moves the task to SCHEDULED itself.
  Evidence: CreateForDocuments -> createAndEnqueueWithKBCache -> enqueueTask (NATS publish) -> markScheduledAfterPublish CREATED->SCHEDULED
  (internal/service/ingestion_task_service.go:701-716, 734-745). Stream RAGFLOW_TASKS is WorkQueue, FileStorage, no MaxAge
  (internal/engine/nats/nats.go:95-102) -> SCHEDULED messages survive the stopped ingestor; a CREATED leftover (publish failure)
  is republished by ScheduleCreatedTasks at ingestor start (internal/ingestion/service/ingestion_service.go:255-259).
  So waiting works; only the check is wrong. Fix: "55 tasks SCHEDULED (or CREATED), none RUNNING; RAGFLOW_TASKS pending == 55".

N2 Low - stopping ragflow-go-app-ingestor-1 is lab-wide but A0 only checks TCM tasks.
  Evidence: Ingestor.Stop cancels in-flight work, leftovers are redelivered (ingestion_service.go:1385-1413); the ingestor also owns
  enrichment lanes, sweeps, compile consumers, memory reconciler (ingestion_service.go:262-266). Read 2026-11-02: 0 active ingestion
  tasks, 0 artifact_* task rows lab-wide (so no current impact). Fix: A0 asserts no active ingestion task and no live enrichment row lab-wide.

N3 Medium - F5 rollback set is incomplete: the purge also deletes each document's row in the tenant metadata store.
  Evidence: EnginePurger deletes metadata by doc id (internal/ingestion/forkrun/purge.go:117-124); lab collection
  ragflow_doc_meta_18ae692a... holds parse-derived meta_fields.outline for TCM docs (sampled point kb_id 415b04a6, 63 points).
  Failure: restore of MySQL + text + vision leaves doc_meta with the new parse's outline (or none) against restored old chunks.
  Fix: snapshot + download ragflow_doc_meta_<tenant> too (tenant-wide, rolls back other datasets like the text collection);
  take dump and all snapshots at one quiescent point (ingestor stopped, no active task) so they are mutually consistent.

N4 Low - revert lists are partial.
  P4 revert names forwarder + mapping but not procedure steps 2-3's other pieces (ingestor network ragflow-go-lab_cloud-chat,
  key mount) (docker/compose.go-egress.yml:97-104). P5 step 4 has a stop action but no end-of-run revert to stub/cap 0/forwarder down,
  although R1 says "reverted after each". Fix: one revert checklist reused at P4 end and step 4 end, with live config read-back.

Verified clean (in-model):
  - P3 tenant: TCM knowledgebase 415b04a6 tenant_id = created_by = 18ae692a25c011f0b40b0242ac140007 (lab MySQL read), same tenant as P3 throwaway; 2c389cc2 row active, type 9.
  - Grouping override claim: element_grouping.py:50-58 forces chunk_token_num 0 / children_delimiter "" / enable_children False for *.pdf when dataset grouping active; chunk_builder.py:99 applies it.
  - Markers survive the re-parse: purge deletes task rows of type "" and artifact_enrichment only (purge.go:136); resetDocumentTasks deletes ingestion_task rows only.
  - Admission is API-side (forkrun admit pool, fork_sidecar.admit; admit.go:18-31); clear/guard/purge in API process (document_parse.go:217-300). No ingestor dependency found.

## Additions after Codex (gpt-6.1-sol, default profile, exit 0, tree unchanged) and verification

C1 (Codex, VERIFIED) High - P5 step 4 stop action "cap 0 or stub + ingestor restart" (plan line 101-102): stub with the raised cap still
  adjudicates. Runner.Enrich sets capUsed = r.VLMCallCap in both modes (internal/ingestion/forkrun/enrich.go:127-136); stub decisions are
  stored and the doc stamped (r1 C2). Failure: operator stops via stub -> TCM docs get scripted decisions + stamps, later cloud run reuses/skips.
  Fix: stop action = cap 0 (stub optional in addition). Same "drop the or" fix r1 Q2 applied to step 3.
C2 (Codex) = N1, graded Medium by Codex (the CREATED check cannot pass and would block the planned restart). Accept Medium.
C3 (Codex) = N3 (doc_meta collection missing from the backup set). Same fix.
Also verified: F2 post-parse claim. Marker pass uses RearmSupersededOrDone, but rearmRow re-arms only progress 1 or superseded -1
  (enrichment.go:216); a capped row is -1 with cause capped -> left; stamped doc -> Create no-op (enrichment.go:165-167). Holds.
  lane_failed is an emitted outcome (internal/visioncanonical/enrich.go:60) -> F7 stop rule observable.

Status: complete. Verdict: SHIP WITH FIXES (C1, N1/C2, N3/C3 before P5; N2, N4 Low).
