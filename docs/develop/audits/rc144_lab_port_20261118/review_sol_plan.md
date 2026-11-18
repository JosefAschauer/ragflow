Reviewer: codex gpt-6.1-sol (profile: default). Each finding below was re-verified in this session, and one Codex finding was partly refuted.

## Impact checked
- Codex reports running CodeGraph callers/impact and Serena in /home/jo/rf/ragflow_go-rc144. Lab-owned consumers it found: canonical_answer.py -> dialog_service.async_chat / rag_agent / _extract_visible_answer (lines 645-688), with ANSWER_MODULES = dialog_service, conversation_service, vision_pipeline, user_service (lines 46-49). canonical_probe.py -> vision_pipeline. canonical_query/index/enrich/vg -> LLMBundle; canonical_enrich.py:89 -> chat_model.ProviderReplyError. The harness uses OpenAI_APIChat (chat_env_probe, oracle_run), _expand_query_with_symbols (probe_harness), run_toc_from_text (render_toc_fixtures), vp.* (wp9_store_goldens), and harness/q1e_prod_retrieval.py, which pins source text. On the Go side, forkquery validates reads, forkanswer Event.Data and Persist.{Message,Reference} are json.RawMessage, and forkPersist (internal/service/chat_fork_stream.go:273-301) decodes generically.
- My own checks (grep/diff, which is literal-level and not reachability):
  - 6 top-level defs were removed from vision_pipeline: _prompt_image_data_uris, _prompt_image_data_uris_with_specs, _flatten_image_spec_units, _group_image_specs_by_candidate, _partition_image_specs_into_batches, _select_grounding_regions. No lab-owned Python or Go code references them.
  - The only lab files that pin a moved vendor path are harness/q1e_prod_retrieval.py and test_q1e_prod.py, both on llm_service.py.
- Repetition stop reach: only dialog_service.py:550/556/559 pass stop_on_repetition=True. llm_service.py:626/736 default it to False, so ingestion and enrich LLM calls load the new chat_model.py but never enter the guarded path.

## Findings
1. UNIT harness pins (lab-owned) | VERDICT FIX, High, VERIFIED regression
   REASON: The llm_service.py update moved 5 usage statements by +5 lines. VENDORED_ASSERTIONS in harness/q1e_prod_retrieval.py still pins the old lines, so test_q1e_prod fails on the port and the prod-retrieval harness refuses to run.
   EVIDENCE: Pins are at harness/q1e_prod_retrieval.py:583-587 (llm_service 254/260/343/362/410); the statements now sit at 259/265/348/367/415. `python3 -B -m unittest test_q1e_prod.VendoredAssertionTests.test_every_assertion_holds_on_the_vendored_tree` fails in the worktree ("First list contains 5 additional elements") and is OK in the main checkout. test_q1e_prod is in the 41-module suite (README.md:195), so SIDECAR_RESULT will be red. Check test_q1e_prod.py:282-283 too: it asserts "llm_service.py:343"/":362" in a negative pin.
   SCOPE: harness/q1e_prod_retrieval.py line numbers and test_q1e_prod.py:282-283. Vendor bytes stay untouched. Rerun the 41-module suite after the fix.
2. UNIT E3 acceptance | VERDICT FIX, Medium, VERIFIED (the Codex premise is partly wrong)
   REASON: Codex claimed E3 sets only llm_id, so grounding could fall back to a paid tenant VLM. That is refuted for the existing throwaway 966f337e "rc144-e3-stub-throwaway". Its llm_setting carries tenant_vision_grounding_id 1cf6ecad..., which is tenant_model lab-chat-stub, type bits 9 (CHAT|VISION). That id takes precedence (vision_pipeline.py:5857-5864, get_model_config_by_id returns model_type "image2text", which passes _is_vlm_capable).
   What remains valid: "Expect the turn to complete" is also satisfied by the text fallback when grounding is skipped or fails. port.md:129 also does not record the grounding binding.
   EVIDENCE: lab MySQL read (dialog 966f337e llm_setting; tenant_model 1cf6ecad = lab-chat-stub, OpenAI-API-Compatible). port.md:129-131 and :137.
   SCOPE: port.md E3. Record the chat id and its grounding ids. Acceptance should require a grounding request at the stub carrying image parts (stub <run>.bodies.jsonl), both before and after, besides "no new refusal".
3. UNIT "non-paid" claim | VERDICT CORRECT, Low, VERIFIED
   REASON: port.md:121 says "every model call goes to the lab chat stub". E3's chat has rerank_id jinaai/jina-reranker-m0@default@VLLM (through ragflow-go-egress-answer-rerank-egress-1), and query embedding is real as well. Lab ingest encodes are allowed per operator rule, but the sentence is false as written.
   SCOPE: port.md wording. State that chat and grounding go to the stub, while rerank and embedding use the lab's configured models.
4. UNIT deploy ordering / rollback | VERDICT FIX, Medium, VERIFIED
   REASON: vision_sidecar is a directory bind of the main checkout (docker/compose.go-app.yml:35,41-42,91,97-98,135,141-142). The merge in step 3 is therefore live before the recreate, and the running api/ingestor/admin see new vendor bytes and a new manifest under an old manifest_sha256 until they are recreated.
   - Preflight (step 1) runs before the baseline turns, not right before the merge.
   - Rollback "re-checkout of the previous vendor" (port.md:138-139) does not name the manifest (Codex F3) and does not remove the 13 added files.
   SCOPE: port.md steps 1, 3 and 4. Re-run the preflight (no RUNNING ingestion, task-row count) immediately before the merge, then merge and recreate back to back. For rollback, `git revert` the merge commit (vendor + manifest + added files together), run vendor_tool verify, then recreate.
   Verified clean on this unit: no single-file bind mount covers a changed file. The only single-file mount is harness/chat_stub.py (compose.chat-stub.yml:45), which is not in the diff.
5. UNIT lab-services comparison | VERDICT CORRECT, Medium, VERIFIED
   REASON: port.md:103-106 presents port = baseline as equal behaviour. Both runs end at "32 tests collected, 8 errors ... collection failed", so no lab-services test executed in either run. The real-Qdrant tier gives zero signal for this port, and E3 is the only runtime check of the readers.
   SCOPE: port.md Tests section wording. E3 becomes load-bearing (see finding 2).
6. UNIT evidence record | VERDICT CORRECT, Low, VERIFIED
   REASON: port.md:151 lists update_488e7379c.json and sidecar_suite.txt; the folder has update_488e7379c_last_step.json and no suite file. port.md:112 still has the SIDECAR_RESULT placeholder. The folder also holds closure_paths.txt, ddmin.sh, ddmin_out.txt, tests_required.txt and forktest_golden_with_fixture.txt, which are not listed.
   SCOPE: port.md:112 and :151.
7. UNIT test-run provenance | VERDICT CORRECT, Low, SUSPECTED
   REASON: follow_up.py and prior_section_unit_header.md entered the closure late (ddmin; worktree mtime 22:37). The forktest outputs carry no tree digest, and the evidence files were copied at 22:48, so the record cannot show that forktest_default_port.txt ran on the final 34-file tree. Its two golden failures are missing-file errors that occur on either tree. The fixture run (90/90) needs follow_up, so it ran on the final tree.
   SCOPE: Record manifest_sha256 (or the closure list hash) in the evidence, or rerun the default set on the final tree.
8. UNIT E1 acceptance wording | VERDICT CORRECT, Low, VERIFIED
   REASON: E1 expects the answer to "carry the repetition_stopped note". repetition_stopped is a template kind and not an emitted key: the visible note is render_repetition_notice() (section_evidence.py:722-725, appended at dialog_service.py:4084-4085).
   SCOPE: port.md:135. Name the rendered text from section_note_units.md.

## Verified clean
- Q1 query shapes (static): no new doc-store/Qdrant call and no changed arguments.
  - No +/- diff line in section_evidence, vision_pipeline, follow_up or dialog_service touches data_store/dataStore/docStoreConn/get_points/retriever./settings.
  - The dialog_service fetch block (base 2270-2300 vs port 2357-2387) is byte-identical.
  - The _fetch_source_chunk_fields field lists are unchanged; only indentation differs.
  - _fetch_page_frames, _page_image_doc_ids_for_chunks and _hydrate_group_members are identical; _fetch_source_chunk_payloads_for_specs changed only its docstring. _MEMBER_FIELDS and _PAGE_BATCH are unchanged.
  - evidence_units and grounding_fragments make no store calls. grounding_waves only uses STORAGE_IMPL.get through id2image, which vision_pipeline already did at base.
  - Codex mapped the readers to existing shapes S21/S25/S29/S30 with the functions unchanged.
- Q1 coupling:
  - Every vendored rag/prompts/*.md equals fork 488e7379c. Every literal load_prompt name resolves on disk, and no prompt name is computed.
  - Only 19 non-test vendored .py differ from 488e7379c. The fork-ahead ones are file/document/permission APIs plus chat_api.py and rag/utils/vision_rag.py (c4ac83413 S-E, vision_section_panel_max_pages), which moved code does not read.
  - The set of llm_setting keys read by the moved modules is identical before and after.
  - Function-local imports resolve, except rag.svr.jina_server, which was already missing at base (chat_model.py:1228).
  - Every vendored test importing follow_up is in tests_required.txt.
- Q2: the default-set failure diff is exactly +2 golden and -4 gaussdb (recomputed from the FAILED lines). The baseline has 228 files and the port 232, so it is not "same files". Treating the golden failures as fixture-only is sound: both are missing-JSON errors, and the file passes 90/90 with the fixture.
- Go wire: forkanswer is strict on the envelope and raw on data and persist. forkPersist decodes generically, so new event and reference keys pass through.
- No evidence file is git-ignored (`git check-ignore` rc=1). Codex left the tree unchanged.

## Tests touched
- The diff changes only vendored fork tests and test_vendor.py PER_FILE_COMMITS (34 entries at RC144_COMMIT).
- Missing: the lab-owned q1e harness pins (finding 1).

## Verdict
SHIP WITH FIXES. Before the merge: fix finding 1, rerun and record the 41-module suite, and tighten E3 acceptance and the deploy and rollback order (findings 2 and 4). The rest is documentation. Finding 1 is a regression the port introduces; the others are plan gaps.
