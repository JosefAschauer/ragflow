# Web conflict facts (explorer report, read-only, 2026-11-03; resolutions NOT compiled/linted)

- 10 conflicted web files, 27 hunks. Lab did not change web/package.json or package-lock.json since rc2;
  rc3 bumped lucide-react ^1.48.0->^1.63.0, terser-webpack-plugin ^5.3.11->^5.6.1, vite ^7.2.7->^7.3.7 (lock
  follows). -> take rc3 for both; orphan audit not needed beyond a check.
- Manual/high-risk hunks:
  - dataset-creating-dialog.tsx (6): lab replaced parse-type form with chunk_method (D24a); rc3 added
    ParserTreeSelect + pipeline_version_id + superRefine. Candidate: ours; risk: rc3 create payload keys dropped.
  - chat-prompt-engine.tsx #2: rc3 splits naive/agentic Collapse sections; lab flat list with rerank_blend_alpha,
    answer_faithfulness_check, conversation_memory_context_size, VisionChatRetrievalSettings (hasVision).
    Candidate: rc3 sections, lab keys inside the naive section, RerankFormFields once.
  - chat-settings.tsx #2: rc3 `parameter: deriveModelPreset(llm_setting)`; lab buildChatLlmSettingFormValues has
    no parameter derivation. Candidate: lab builder + rc3 derivation. #1: both (agentic_rag submit + lab merge).
  - use-change-document-parser.ts #3: lab fork-profile branch (setForkDocumentParser) vs rc3 pipelineVersionId on
    the pipeline call. Candidate: fork branch untouched, pipelineVersionId only in the pipeline branch.
  - setting/index.tsx: auto-merged body calls rc3 buildFormSchema; stale lab `formSchema` import must go; keep
    ForkProfileDatasetSetting import.
- Medium: change-parser-dialog.test.tsx (7 hunks, Harness/renderHarness reconcile), parsing-status-cell.test.tsx
  (both test blocks; mocked ReparseDialog props must match), parsing-status-cell.tsx (keep enable_vision_rag, drop
  rc3-removed forceDelete), dataset-table.tsx (both dialog blocks; check JSX nesting).
- Low: change-parser-dialog.tsx imports both.
- Silent both-sides web files (12): every lab-added line present (substring check only). Check first:
  use-knowledge-request.ts (lab rewrote update mutation to omit(params,['kb_id']), dropped normalizeParserConfig
  import) and knowledge-service.ts (a lab-removed line `data: { name?: string },` still at :449, different
  function per the explorer, inferred).
