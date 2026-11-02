# Review r1: tcm_grouping_plan.md (HEAD c054aad60)

Status: complete

## In-model findings (written while Codex gpt-6-astra runs)

F1 High - P4 -> P5 config carry-over. P4 sets chat_model cloud + enrichment_vlm_call_cap 10; P5 step 3 assumes cap 0/stub but no step reverts it.
  Evidence: enrich.go:126-136 (cloud + capUsed = r.VLMCallCap per run); canonical_enrich.py:495-519 (cap counts real calls per run).
  The one conf file /home/jo/rf/config_go/service_conf.go-lab.yaml is mounted into api, ingestor and admin (compose.go-app.yml x-app + api volumes),
  API admission reads the same fork_sidecar.chat_model (internal/server/api/fork_admission.go:98).
  Failure: TCM re-parse runs each PDF's lane in cloud with cap 10 -> up to 10 paid calls per document before the A3 approval.
  Fix: P4 ends with a revert (chat_model stub, cap 0, forwarder stopped, mapping removed, api+ingestor restarted); P5 A0 asserts the live config.

F2 High - P5 step 2 race is not "within 30 s"; the safe order is ingestor stopped.
  Evidence: marker pass runs at ingestor start and every 30 s with arbitrary phase (fork_enrichment.go:223-243, fork_document.go:261);
  DueMarkers selects every marker whose doc has no CREATED/SCHEDULED/RUNNING/STOPPING task (enrichment_marker.go:89-95, constants.go:43);
  ResolveMarker holds the doc's run lease during Plan+Create+publish (enrichment_marker.go:137-160, enrichment.go:746-814);
  the delete:true batch takes one guard over all docs and is refused whole when any lease is busy (document_ingest.go:141-160, purge.go:301-302).
  Failure: pass fires before the batch -> some docs get an enrichment row on the OLD generation planned with the NEW config (chunk_token_num 0),
  published and run over 512-token chunks; its lease makes the batch refuse ("document ... is busy") until it ends.
  Alternatives: re-parse first is impossible (vision-path update refused while any TCM task is active: fork_vision_settings.go:229-236, 248, 259);
  keys in the re-parse impossible (IngestDocumentRequest has no parser_config: document.go:229-237).
  Fix: stop ragflow-go-app-ingestor-1, run the dataset update and the 55-doc delete:true re-parse through the API (admission pool and clear are API-side),
  check 55 markers + 55 ingestion_task CREATED, then start the ingestor (its first pass skips all 55).

F3 Medium - P3 stub decisions are reused by P4 cloud on the same throwaway doc.
  Evidence: decision field = xxh64(lane version, model_id, members, crops, reason, parse_generation) (vendor artifact_enrichment.py:1095-1105);
  stub and cloud share model_id 2c389cc2; get() reuses any stored decision (canonical_enrich.py:473-482).
  Failure: A2 cloud reports calls ~0, reused = N, no tokens per call -> A3 has no measurement.
  Fix: re-parse the throwaway doc (new generation) or use a fresh doc before A2 cloud; assert stats.reused == 0.

F4 Medium - P4 "endpoint on the sidecar allowlist" is not a step; the real requirement is name mapping, and a reviewed procedure exists.
  Evidence: enrich mode allowlists endpoints from the request's model configs per run (canonical.py:424-428, canonical_enrich.py:791-805),
  resolving the host at run start (canonical_bootstrap.py:104-112). cloud keeps the model's https base_url (chatmodel.go:386-391).
  compose.go-egress.yml:89-135 defines chat-cloud-egress (profile cloud-chat, 172.31.250.2, L28) with 4 steps incl. L14 probes and teardown.
  Fix: P4 cites and follows that procedure (CHAT_CLOUD_HOST=openrouter.ai, ingestor on ragflow-go-lab_cloud-chat, extra_hosts openrouter.ai:172.31.250.2,
  key at /run/secrets/chat-model-api-key = runner.go:199 ChatKeyPath, L14 probes) or explicitly decides to share the API's answer-chat forwarder.

F5 Medium - A0 backups do not allow a rollback.
  Evidence: re-parse purges fork objects and chunk images (document_parse.go:255-300 GuardForkDocuments/Purge, deleteDocumentChunkImages) -> MinIO not backed up.
  qdrant-go mounts only /qdrant/storage; /home/jo/rf/config_go/qdrant-go.yaml sets no snapshots_path -> API snapshots land in the container layer.
  Tenant text collection is shared by every lab dataset of the tenant -> restoring it rolls back other datasets.
  Fix: add MinIO TCM bucket copy; download snapshots to ragflow-go-lab/backups; write the rollback procedure (or state "no rollback, re-parse back").

F6 Medium - Cap raise is lab-wide, not TCM-scoped.
  Evidence: SweepCandidates has no kb filter (enrichment.go:505-560); capped rows with cap_used < configured cap are re-published (design.md:54-56).
  Failure: P4's throwaway doc capped at 10 (or any other capped row) is re-published at the P5 cap raise -> paid calls outside the A3 estimate.
  Fix: before the raise, list capped rows lab-wide (task_type artifact_enrichment, lane.cause capped) and delete throwaway datasets or include them.

F7 Medium - Step 4 stop rule has no mechanism; error/unresolvable rows are not covered by the cap-raise rule.
  Evidence: one sweep pass re-publishes all (<=100) capped rows at once; design.md:60-62 leaves error/unresolvable_model rows to re-parse or model change;
  exhausted rows stay unenriched (fork_enrichment.go:204-206).
  Fix: stop action = set cap 0 (or stub) + restart ingestor; queued rows then end capped again. Count rows per lane.cause before the raise; list per-doc re-parse for error/unresolvable.

F8 Low - Step 1 precondition too weak: the update is refused if any TCM doc is CREATED/SCHEDULED/RUNNING/STOPPING (CountActiveByDatasetID, ingestion_task.go:270-295), not only RUNNING.
  During the 30+ h every vision-path TCM dataset update is refused (settings frozen); no settings-generation fence is reachable mid-run.

F9 Low - "before" retrieval baseline must be captured in A0 (step 1), not in step 5; the old index is gone after step 2.

## Additions after Codex (gpt-6-astra, default profile, exit 0, tree unchanged) and verification

C4 (Codex, VERIFIED) Medium - P1 targets index mode, but Docling chunking (where OCR refusals arise) runs in canonical mode:
  canonical.py:304-307 progress() raises SideEffectDenied("parser_failure") on prog < 0 and drops msg; wired as TaskCallbacks(progress=progress)
  in canonical_bootstrap.py:452-457; chunk_builder.py:122-128 reports the exception text only through progress_cb; runner.go:323 canonicalRange precedes indexRange.
  Fix: P1 scope = canonical-mode callback + subprocess error transport (runProcess) + index-mode ProgressRecorder.

Q2 missed state (VERIFIED): a cloud-mode run without a readable key or without the host mapping fails before the lane:
  requireChatKey error (enrich.go:131-134) -> ClassifyEnrichment setup error -> cause retryable (enrich.go:409-411); allow_endpoint failure -> call.Err -> retryable;
  MaxEnrichmentRetries 3 (enrichment.go:465) -> exhausted (fork_enrichment.go:204-206). No groups, no lane.cause capped -> never re-published by a cap raise.
  Fix: step 3 = stub mode AND cap 0 (drop "or"), asserted in A0.

C2 (Codex) folds into F3 + "remove 'or stub'": stub with a positive cap writes scripted decisions and stamps on TCM (stamp makes Create a no-op, enrichment.go:165-167).

Extra Low items:
  - P3 states no cap: cap 0 in stub observes no adjudication; cap > 0 triggers F3 reuse. Pin P3's cap.
  - One 55-doc delete:true request: one 60 s AdmitBudget (admit.go:21) and serial per-doc clears in the handler; with the ingestor stopped (F2 fix), batch it.
  - A0 should assert no document-level overrides of chunk_token_num / children_delimiter / enrichment keys in fork_document_config for the 55 docs.
  - Queued status: CREATED (ingestion_task_service.go:126-131), SCHEDULED after publish; both in ActiveTaskStatuses.

## Impact checked
codegraph node: startForkEnrichmentMarkers (caller Ingestor.start ingestion_service.go:268), sweepForkEnrichment (caller startForkPurgeSweep fork_document.go:297,306).
codegraph callers: Queue <- ResolveMarker only; supersede <- Create, rearmRow; requireChatKey <- Enrich (enrich.go:132), runOnlyChecks (runner.go:424);
ChatEndpoint <- admitModels (runner.go:479), Enrich (enrich.go:128); SweepCandidates <- sweepForkEnrichment only; ProgressRecorder <- index (canonical_index.py:760);
runProcess <- Call, CallPlan, CallIndex, CallEnrich; sweepEnrichmentRow <- sweepForkEnrichment; ResolveMarker/DueMarkers <- sweepForkEnrichmentMarkers (+tests);
markDatasetEnrichmentDue <- applyInTx only. Create (name ambiguous, 42 defs) read directly (enrichment.go:149-195); marker writers via grep: dataset applyInTx and
document PATCH fork_document_update.go:459. Bodies read with sed. Serena not used by me (Codex used it for Go refs).

Verdict: SHIP WITH FIXES (plan; no code). Ordering fixes F1/F2 and backups F5 are prerequisites for P5.
