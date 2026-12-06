# U0-X: CANONICAL.md vendored-file line anchors after the re-vendor

Range: `411318905` (before) to `12169f1a9` (HEAD). Only numbers in `vision_sidecar/CANONICAL.md` changed
(27 lines edited). "Right before" = the anchor pointed at what its sentence describes at `411318905`.
The mechanical line map was only a hint: every anchor was re-resolved by reading the sentence and the HEAD file.
Before/after anchors are in the same file the row names; `v/` stands for `vision_sidecar/vendor/rag/svr/task_executor_refactor/`
for the `task_handler.py`, `artifact_enrichment.py` and `chunk_post_processor.py` rows.

| CANONICAL line | file | before | after | right at 411318905? | evidence (first HEAD line) | flag |
|---|---|---|---|---|---|---|
| 37 | task_handler.py | 995-996 | 1032-1033 | yes (`doc_task_llm_id = ...`) | `doc_task_llm_id = ctx.parser_config.get("llm_id") or ctx.llm_id` | |
| 96 | task_executor.py | 816, 855, 1315 | 908, 981, 1563 | no (816 `chunk_id = chunk.get("id")`, 855 a `"utf-8", "surrogatepass"` arg, 1315 `last_exc = exc`) | `"content_ltks": rag_tokenizer.tokenize(block_text),` (908); `"content_ltks": chunk.get("content_ltks") or rag_tokenizer.tokenize(...)` (981); `"content_ltks": rag_tokenizer.tokenize(page_text),` (1563). The three vision-unit `content_ltks` sites (same three lines as when the anchor was written, commit `b5f37a200`) | |
| 121 | task_handler.py | 1003 | 1089 | no (`bucket, name = File2DocumentService.get_storage_address`) | `if ctx.parser_id.lower() == "naive" and ctx.parser_config.get("toc_extraction", False):` | |
| 125 | task_handler.py | 996 | 1033 | yes | `ctx.raw_task["llm_id"] = doc_task_llm_id` | |
| 171 | task_handler.py | 1002-1004 | 1088-1093 | no (get_storage_address / `_get_storage_binary`) | `toc_thread = None` ... `toc_thread = asyncio.create_task(asyncio.to_thread(self._build_toc, ...))` (the span is 3 lines longer: HEAD adds an F-T-2 comment) | |
| 171 (continuation, sentence on CANONICAL lines 171-176) | task_handler.py | `1061-1066` | `1150-1155` | no (the block was 1113-1118 at `411318905`) | `ctx.progress_cb(msg="Indexing done ...")` (1150) through `await post_processor.insert_toc_chunk(toc_chunk, chunk_service)` (1155) | |
| 201 | task_handler.py | 211 | 248 | no (`def _is_document_ingestion_task`) | `@timeout(60 * 60 * 3, 1)` on `async def handle` | |
| 236 | task_handler.py | 1341 | 1457 | no (`with LLMBundle(...)` in `_build_toc`; the described line was at 1398) | `EmbeddingUtils.attach_sparse_vectors([d])` (the TOC row's sparse re-encode; "Invariant 171" comment from 1452) | |
| 254 | api/db/services/task_service.py | 578-732 | 674-895 | no (middle of `TaskService`; `queue_tasks` was 642-860) | `def queue_tasks(...)` (674, wrapper) ... `_queue_tasks` (736) ends `raise` at 895. The fork split `queue_tasks` into a wrapper plus `_queue_tasks` upstream of this sweep; the range now covers both | |
| 270 | document_service.py | 1296-1318 | 1509-1532 | no (a blank line / `return num`) | `def get_chunking_config(cls, doc_id):` (1509) to `return configs[0]` (1532); decorators at 1507-1508 not included, as before | |
| 306 | task_service.py | 664 | 793 | no (blank line) | `suffix = "common" if doc["parser_id"] != "resume" else "resume"` | |
| 308 | task_handler.py | 1003 | 1089 | no | same predicate line as row 121 | |
| 353 | task_executor.py | 1168-1185 | 1168-1185 (unchanged) | no (an `f"available for .{suffix} files...` string in the unsupported message; the function was 1121-1138) | `def _supports_vision_sidecar_indexing(task: dict) -> bool:` (1168) to `return vision_adaptive_scope(_effective_vision_parser_config(task))` (1185). Correct at HEAD by the re-vendor's shift; the mechanical map (1215-1232) was wrong | |
| 354 | chunk_post_processor.py | 1254-1255 | 1264-1265 | no (`ctx.to_page, chunks_len,` log args) | `if not raptor_cfg.get("do_raptor"):` / `return` | |
| 355 | chunk_post_processor.py | 449-474 | 451-476 | no (2 lines early: `from rag.nlp import search` comment block) | `def _parser_config_compilation_template_group_ids(parser_config) -> list[str]:` ... `return []` | |
| 355 (continuation) | chunk_post_processor.py | 1127-1128 | 1136-1137 | no (a docstring) | `template_ids = _parser_config_compilation_template_ids(ctx.parser_config, ctx.tenant_id)` / `if not template_ids:` (resolves ids through the DB; helper at 478-490) | |
| 357 | task_handler.py | 944-949 | 944-949 (unchanged) | no (the `vlm_lane_failure` progress message block, then 910-915 held the re-embed) | `if ordered_chunks and (hp_enabled or hp_has_markers):` (944) ... `hp_applied, hp_rolled, hp_skipped = await reembed_heading_prefixes_for_doc(` (949). Right at HEAD (the block moved to exactly where the stale number sits); the mechanical map (978-983) was wrong | |
| 357 | document_service.py | 1806 | 2228 | no (`info["progress"] = prg`) | `if not is_artifact_enrichment_enabled_for_doc(getattr(doc, "parser_config", None), kb.parser_config):` in `_maybe_queue_artifact_enrichment` (gate before queueing) | |
| 364 | document_service.py | 1842 | 2155 | yes (`def _maybe_queue_visual_graph`) | `def _maybe_queue_visual_graph(cls, doc_row: dict):` | |
| 364 (continuation) | document_service.py | `:1826-1830` | `:1995-1999` | yes (`if finished and not bad...` to the call) | `if finished and not bad and not cancelled:` (1995) ... `cls._maybe_queue_visual_graph(d)` (1999) | |
| 371 | task_handler.py | 680-919 | 707-1001 | no (`_run_artifact_enrichment` was 690-964) | `async def _run_artifact_enrichment(self) -> None:` (707) through `lock.release()` (1001) | |
| 390 | task_handler.py | 795 | 860 | no (a comment about `**ERROR**` replies; the call was at 833) | `vision_off = not is_vision_enabled_for_doc(ctx.parser_config, ctx.kb_parser_config)` | |
| 398 | artifact_enrichment.py | 1035 | 1044 | no (`return None`; the lookup was at 1041) | `model_config = get_model_config_by_id(tenant_id, LLMType.IMAGE2TEXT, model_id)` | |
| 400 | task_handler.py | 763 | 827-830 | no (a comment about a second run) | `vlm_model = artifact_enrichment_vlm_model_for_doc(...)` (827) and `if vlm_model and ordered_chunks and is_artifact_enrichment_enabled_for_doc(...)` (830); the two predicates of the sentence sit in a 4-line span, so a range replaces the single number | |
| 411 | artifact_enrichment.py | 1157-1163 | 1169-1176 | no (the docstring of the adjudication function) | `if not candidates:` / `return merges` (1169-1170), `resolved = _resolve_adjudication_bundle(...)`, `if resolved is None:` ... `raise ResidualVlmLaneError(...)`, `return merges` (1176). Span is one line longer than before: HEAD has a comment line inside | |
| 430 | task_handler.py (`:707`) | `:707` | `:749` | no (`lock = RedisDistributedLock(...)` was at 732) | `lock = RedisDistributedLock(artifact_enrichment_lock_key(ctx.kb_id, ctx.doc_id), lock_value=..., timeout=1800, blocking_timeout=0)` | file name is implicit in the sentence ("the handler returned before `:707`"); read as task_handler.py |
| 485 | task_handler.py | 741-767 | 805-834 | no (get_by_id / `doc.run` check region; calls were at 778-807) | `ordered_chunks = await load_ordered_chunks_for_enrichment(` (805), `discover_artifact_groups(...)` (810), `discover_abstain_candidates(...)` (834) | |
| 497 | task_handler.py (`:691, :716, :822, :885`) | 691, 716, 822, 885 | 731, 758, 903, 963 | no (all four were stale: get_by_id sites were 714, 741, 875, 929) | each is the `DocumentService.get_by_id(ctx.doc_id)` line of a `doc.run != DONE` re-check: 731 `ok, doc =`, 758 `ok, doc =`, 903 `ok2, doc2 =`, 963 `ok3, doc3 =`. The anchors were written as the get_by_id lines (commit `cff7cbc3e`: 691, 716, 885; 822 was already off from 833) | file name implicit; read as task_handler.py |
| 521 | task_handler.py | 627 | 644 | yes (`async def _run_visual_graph`) | `async def _run_visual_graph(self, embedding_model: LLMBundle) -> None:` | |
| 521 | rag/visual_graph.py | 1970 | 1976 | yes | `async def run_visual_graph_for_kb(` | |
| 538 | task_handler.py | 644-652 | 661-669 | yes (`try:` align_k ... `if align_k > 0 or tv_budget > 0:`) | `try:` (661) / `align_k = max(0, int(parser_config.get("visual_graph_align_k", 0) or 0))` ... `if align_k > 0 or tv_budget > 0:` (669) | |
| 546 | rag/visual_graph.py | 2223 | 2229 | yes | `leftover = await settings.retriever.search(` | |

## Summary

32 table rows (anchors or anchor groups) into vendored files that changed between the two commits; 27 CANONICAL.md lines edited, 30 rows
renumbered, 2 rows left numerically unchanged because HEAD already holds the described code at that number (353:
`task_executor.py:1168-1185`; 357: `task_handler.py:944-949`), 0 rows flagged as "described code gone or claim no longer holds".
Right at `411318905`: 8 rows (37, 125, 364 x2, 521 x2, 538, 546); the other 24 rows were already stale before the re-vendor (the
re-vendor moved targets by 3 to 150 lines; the old numbers were off earlier, e.g. 201, 306, 371, 400, 497). The mechanical line map was wrong or
absent for 353, 357 (task_handler), 96, 171, 236, 254, 270, 306, 355, 400, 411, 430 and 497, so those were resolved by reading the sentence and the HEAD code. No
sentence text was changed.

Judgment calls (all within "change only numbers"): 171 span grew 1002-1004 to 1088-1093 (HEAD adds comment lines inside the block);
254 range now covers wrapper plus `_queue_tasks`; 400 and 411 became ranges because the described code spans 4 and 8 lines at HEAD.
The CANONICAL.md anchors without a file name (430 `:707`, 497) were read as task_handler.py from their sentences.

## Stale anchors into UNCHANGED vendored files (not fixed)

| CANONICAL line | file | anchor | finding |
|---|---|---|---|
| 352 | vendor/rag/app/naive.py | 1432 | stale: points at `layout_recognizer = parser_config.get("layout_recognize", "DeepDOC")` area; the `.epub` filename test is `elif re.search(r"\.epub$", filename, re.IGNORECASE):` at 1541 |
| 360 | vendor/rag/app/naive.py | 1166 | stale: points at image-download error handling; `children_delimiter` is parsed at 1272 (`child_deli = ...`) |
| 360 | vendor/rag/svr/task_executor_refactor/chunk_builder.py | 91-99 | plausible: 91-99 are the table/OCR/vision merges into `parser_config` ending at the "Dataset Element grouping" comment; not checked further |
| 358 | vendor/rag/svr/task_executor_refactor/chunk_service.py | 217 | right: `if ctx.kb_parser_config.get("tag_kb_ids", []):` |
| 362 | vision_sidecar/canonical_plan.py (not vendored) | 430-431 | stale: 430-431 are the VLM-model refusal; the `visual_graph_enabled never gates a document's parse` comment is at 439 |

Outside CANONICAL.md (not touched, no edits allowed in this unit): `vision_sidecar/canonical_index.py` (lines 87, 97, 110, 459, 867, 879, 880, 900, 925),
`test_canonical_index.py:629` and `canonical_plan.py:~433` carry `task_handler.py:NNN` anchors in comments that predate the re-vendor and are likewise stale
(e.g. `task_handler.py:995-996` is now 1032-1033, `:1003` is now 1089). Worth a follow-up unit if comment anchors are in scope.
