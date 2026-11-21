# RC-209 + RC-232a vendor unit — review r1 (TIER regular, gpt-6.2-sol)

Scope: `git -C /home/jo/rf/ragflow_go-rc209 diff a44056de4 ac7ecdcdb`. Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/26eeac11-993b-4ae7-a202-2e04ae1dcbc7/scratchpad/codex_rc209_sol_r1.out

## Reviewer-side verification (in progress)

- Q1: all 11 vendored files sha256-equal to fork 606afdaa5 blobs; fork commits b3b6e1438 + 606afdaa5 change exactly these 11 non-doc files plus docs and scripts/verify_vision_rebase.sh (not vendored, as in the precedent).
- Q1 closure: test_rc232a imports sibling test_dialog_service_final_answer, test_evidence_unit_stage2_inv231, test_grounding_route_inv231; test_rc209 imports section_evidence.render_repetition_notice. All 1368 manifest files compared with fork 606afdaa5: 32 differ, none in the answer path (all pre-existing parser/document/task-executor drift at 22bb64331).
- Q2(c): internal/forkanswer/contract.go strict decoding applies to frame keys only; `data` is json.RawMessage (contract.go:122-125, 143) relayed as bytes (chat_fork_stream.go:118, 348-352). structure_answer persists only `answer` (conversation_service.py:206-224).

## Codex gpt-6.2-sol (profile: default) result — exit 0, verdict SHIP WITH FIXES

### F1 (Low, VERIFIED mechanically; practical reach negligible)
- UNIT: RC-209 streaming final event through the lab answer worker
- VERDICT: FAIL (Low)
- REASON: `answer_tail` repeats text already inside the final's `answer`; a final event already within a few hundred bytes of the 16 MiB event limit would now exceed it, Frames.event raises output_limit, the turn ends as a boundary instead of a final and the answer is not persisted.
- EVIDENCE: dialog_service.py:4161-4162 (tail set only when streaming_final and non-empty); canonical_answer.py:891-899 (MAX_EVENT check -> SideEffectDenied), :388-397 (boundary terminal); Codex in-memory probe 16,777,216 -> 16,777,323 bytes. Reviewer note: the tail is the notices/suffix/hint text only (tens to hundreds of bytes); the same limit already cuts any final of that size, so this only moves the edge.
- SCOPE: lab-owned vision_sidecar/canonical_answer.py only, if fixed at all (vendored files stay byte-identical). Recommended: record, do not fix.

### Pre-existing (not a regression of this unit)
- harness/w2a_step0.py:86 GAP_MESSAGES "Grounding gaps (ungrounded batches dropped)" matches no log line in vendored dialog_service.py before (a44056de4) or after; that gap check is inert. Lab harness only.

## Verified clean
- Q1: 11 files byte-equal to fork 606afdaa5; fork commits change no other vendorable file; closure (sibling test modules, section_evidence, grounded_evidence_with_prior.md loaded at generator.py:974) vendored and fork-equal; PER_FILE_COMMITS entries match manifest; old RC144 (answer_faithfulness, generator, test_dialog_service_final_answer) and RC211 (dialog_service) entries removed, no duplicates.
- Q2(a): Go chat pipeline refuses fork-profile datasets (chat_pipeline.go:281-297); no lab code imports vendored openai_api.py.
- Q2(b): canonical_answer.py:679 passes **req (incl. quote) to async_chat; pinned by test_canonical_answer.py:1606-1608.
- Q2(c): frame-level strict keys only; data is json.RawMessage relayed as bytes; persist stores only `answer` (conversation_service.py:206-224); no web/src reader of answer_tail.
- Q3: no lab-owned code depends on stream suppression, Stage-2 penalties, revision attribution or line numbers of changed files (test_w2a_step0.py line-number strings are synthetic call-site inputs; the harness classifies by function name).

## Verdict
Codex: SHIP WITH FIXES (F1). Reviewer: SHIP, with F1 recorded as a known Low edge.
