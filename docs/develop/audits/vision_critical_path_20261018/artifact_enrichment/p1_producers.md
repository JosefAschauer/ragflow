# P1 producers of negative progress (vision_sidecar, read-only)
> Reach marks below are superseded by `p1_range_failure_enumeration.md` §4 (codex r1 F1, F2): only the admitted canonical and index paths count.

## 1. Wiring of progress into fork code
- canonical.py:304 `def progress(...)` raises SideEffectDenied("parser_failure") on prog<0 (msg dropped).
- canonical.py:365 `load_chunk_service(request, capture, metadata, progress)` passes it in.
- canonical_bootstrap.py:458 TaskCallbacks(progress=progress) -> TaskContext.progress_cb, then
  canonical_bootstrap.py:450-462 `build()` -> chunk_service.ChunkService(context).build_chunks(binary). Chunk path (no TaskHandler).
- canonical_index.py:412-428 ProgressRecorder.progress records `failed=True`, drops msg, never raises; check() at ~427 raises.
- canonical_index.py:768 TaskCallbacks(progress=recorder.progress, ...) builds ctx; line 788 passes ctx.progress_cb onward (INFERRED: into chunk build/embedding path, not read in full).
- canonical_index.py:799-801 recorder.check() after insert; 813 `run_vision_sidecar(..., ctx.progress_cb, ...)` hands the callable to vision step (task_handler vision sites).
- canonical_index.py:816 `ctx.progress_cb(-1, msg=f"Vision indexing failed: {error}")` (interpolates exception text; msg is dropped by recorder).

## 2. Negative-progress emission sites (vendor, tests excluded)
Legend: C = reachable from canonical chunk path (chunk_builder -> naive/picture/audio/flow), I = index mode path, unclear = not traced.
Callable names: callback / progress_callback / ctx.progress_cb / self._progress / self._task_context.progress_cb / set_progress / progress / TaskService.update_progress (DB write).

| file:line | callable | message | interpolates | reach |
|---|---|---|---|---|
| rag/app/naive.py:308 | callback | "Docling not found." | no | C (by_docling, mapped at naive.py:606) |
| rag/app/naive.py:418 | callback | "OpenDataLoader not found." | no | C (parser-selected branch) |
| rag/app/naive.py:426 | callback | "TCADP parser not available..." | no | C |
| rag/app/naive.py:473 | callback | "PaddleOCR not found." | no | C |
| rag/app/naive.py:516 | callback | f"Failed to parse pdf via SoMark ({somark_llm_name}): {e}" | yes: exception + LLM name | C |
| rag/app/naive.py:520 | callback | "SoMark not found." | no | C |
| rag/app/naive.py:575 | callback | f"Failed to parse pdf via Mistral OCR ({name}): {e}" | yes: exception + name | C |
| rag/app/naive.py:579 | callback | "Mistral OCR not found." | no | C |
| rag/app/naive.py:1327 | callback | "TCADP parser not available..." | no | C (chunk()) |
| rag/app/audio.py:56 | callback | str(e) | yes: exception | C if audio chunker selected; else unclear |
| rag/app/picture.py:76, 119 | callback | str(e) | yes: exception | C if picture chunker selected |
| rag/app/picture.py:203 | callback | str(e) | yes | C (picture) |
| rag/app/resume.py:2525 | callback | f"Resume parsing failed: {e}" | yes | C if resume chunker selected |
| rag/flow/base.py:54 | self.callback | str(e) | yes | unclear (dataflow pipeline; not on chunk path as read) |
| rag/flow/pipeline.py:176 | TaskService.update_progress (DB) | f"..." | yes | neither (DB write in pipeline; canonical has no DB) |
| chunk_builder.py:127 (rag/svr/task_executor_refactor) | ctx.progress_cb | "Internal server error while chunking: %s" % str(e) | yes: exception text (quotes stripped) | C: catches every chunk exception, then re-raises (ChunkService build path) |
| task_handler.py:1061 | ctx.progress_cb | f"Vision indexing failed: {e}" | yes | I (vision step via run_vision_sidecar) |
| task_handler.py:996, 417, 1021, 1077 | ctx.progress_cb | error_message / "Task has been canceled." | error_message may carry exception | I (vision/task handler; error_message origin unclear) |
| chunk_service.py:161 | self._progress | "File size exceeds( <= %dMb )" | config value only | C (chunk path size guard) — INFERRED reach |
| chunk_service.py:419,424,431,467,474,482,492 | self._task_context.progress_cb | canceled / error_message / f"Chunk updates failed since task {id} is unkn..." | id / error | unclear (insert/persist path; index mode uses insert_chunks at canonical_index.py ~800) |
| chunk_post_processor.py:109,151,232,339,350,1231,1297 | ctx.progress_cb | "Task has been canceled." | no | I/C unclear |
| post_processor.py:140 | self._task_context.progress_cb | "Task has been canceled." | no | unclear |
| dataflow_service.py:158,166 | self._progress | "Task has been canceled." | no | neither (dataflow) — INFERRED |
| dataflow_service.py:305 | ctx.progress_cb | f"[ERROR]: {e}" | yes | neither (dataflow) — INFERRED |
| task_handler.py:435,460,542,577,617,651 | ctx.progress_cb prog=-1.0 | RAPTOR / GraphRAG / visual_graph config messages | no | neither (task types outside chunk/vision path) — INFERRED |
| task_handler.py:689-917 | ctx.progress_cb prog=-1 | "Artifact enrichment: ..." (fixed strings; 899 multi-line) | no | neither — INFERRED |
| dataset_skill_generator.py:467,503,513,627 | progress(-1,...) | "skill: task has been canceled" | no | neither |
| dataset_structure_merger.py:890,898,937,957,1001,1011,1015 | progress(-1,...) | fixed text, plus f-strings with counts / {e} (898) / failed lookup names (937, 1015) | yes (898: exception; 937/957/1015: dataset/lookup names) | neither |
| dataset_wiki_generator.py:1159,1260 | progress(-1,...) | f"Wiki MAP failed for {n} chunk(s)." / f"Wiki incomplete: {n} page(s) failed" | counts only | neither |
| rag/svr/task_executor.py:276, 1716, 1737, 1750, 1765-1772, 1832, 1952-2139, 2466, 2946-3085, 3022, 3098-3177 | progress_callback / set_progress | includes f"Vision indexing failed: {e}", "Get file from minio: %s" % str(e), f"[ERROR]: {e}", f"Chunk updates failed since task {id} is unkn..." | yes (exception text, ids) | neither for canonical/index (legacy task_executor.py; not imported by canonical modules as read) — INFERRED |
| api/db/services/task_service.py:313,324,349,554,567,573,791 | TaskService.update_progress / model.update (DB) | fixed or "Task could not be queued: {e}" (791) | 791 yes | neither (DB writes; canonical has no DB writes as read) |
| task_executor.py:373,389 | TaskService.model.update (DB) | fixed strings | no | neither |
| api/apps/services/memory_message_service.py:112,230,244,250,481 | TaskService.update_progress (DB) | fixed | no | neither |
| api/apps/services/dataset_api_service.py:1484,1544 | DB update | fixed | no | neither |
| rag/graphrag/cancel.py:21 | docstring only | — | — | neither (comment, not emission) |
| deepdoc/parser/mineru_parser.py:1060 | callback | f"[MinerU] PDF not found: {pdf}" | yes: file path | unclear (MinerU; reached only if MinerU parser selected via naive) |
| deepdoc/parser/paddleocr_parser.py:517, 599 | callback | reason / f"[PaddleOCR] submit failed: {exc}" | yes: exc | unclear (reached via naive PaddleOCR branch) |
| deepdoc/parser/somark_parser.py:709 | callback | f"[SoMark] PDF not found: {pdf_path}" | yes: path | unclear |
| deepdoc/parser/tcadp_parser.py:413, 461, 468, 486 | callback | f"[TCADP] PDF file does not exist: {file_path}" / error_msg / fixed | yes: path, error_msg | unclear (via naive TCADP branch) |
| deepdoc/parser/docling_parser.py | none found with callback(-1 | — | — | — (Docling uses raise; see §3) |

Notes: the grep was `callback|progress|set_progress...(-1|prog=-1)`; 106 distinct file:line hits after filtering, some lines (e.g. task_executor.py 1-26 of the grep tail) were truncated by rtk and not individually read. Anything in task_executor.py beyond the rows above is "neither" by INFERRED reach.

### OCR_REVIEW_REQUIRED path (deepdoc/parser/ocr_language.py)
- ocr_language.py:45 `class OcrLanguageReviewRequired(RuntimeError)`.
- ~20 sites raise it directly (lines 287, 305, 314, 328, 334, 343, 365, 382, 389, 426, 434, 442, 554, 627, 649, 689, 749, 771 ...). Messages are fixed strings or f-strings embedding `script`, `detected`, `exc` (lines 306, 329, 383) — no file names.
- It is RAISED, never callback(-1, ...). No `callback` reference in ocr_language.py.
- Only caller found: deepdoc/parser/docling_parser.py:1396 `resolve_ocr_language(...)`, inside `try ... except Exception: unlink temp files; raise` (docling_parser.py ~1396-1408). Re-raised unchanged.
- It propagates up parse_pdf -> rag/app/naive.py:by_docling (naive.py:~322-336). by_docling's except only swallows for invalid-input patterns when tenant_id set; otherwise bare `raise` (naive.py:336). OcrLanguageReviewRequired does not match those patterns ("input document", "is not valid", "could not load document"), so it re-raises.
- It then reaches ChunkService / chunk_builder.py:127, which converts it to progress_cb(-1, "Internal server error while chunking: <str(e)>") and re-raises (chunk path). So the user-facing OCR_REVIEW message reaches the callback ONLY as embedded in the "Internal server error while chunking" text, and then is re-raised (INFERRED from read code; not executed).
- Canonical mode: the progress() at canonical.py:304 raises SideEffectDenied("parser_failure") on that callback, so the message is dropped; the exception still propagates from naive by_docling. Index mode: ProgressRecorder drops msg (canonical_index.py:421-425), original exception re-raised via the except at ~canonical_index.py:800-803 or check().

## 3. Raise-instead-of-callback sites on the Docling/OCR path
- deepdoc/parser/ocr_language.py: OcrLanguageReviewRequired raises (listed above). Primary user-facing OCR message.
- deepdoc/parser/docling_parser.py:99 `raise RuntimeError("[Docling] conversion {status}{pages}: {details}. Re-parse, or use a smaller task page size...")` — conversion failure; details = Docling error_message[:500] (no user file name).
- docling_parser.py:594 `raise last_error` (after retries; invalid-input re-raise).
- docling_parser.py:1171 RuntimeError "[Docling] DOCLING_SERVER_URL is not configured."
- docling_parser.py:1182 FileNotFoundError(f"PDF not found: {src_path}") — includes path.
- docling_parser.py:1286 RuntimeError("[Docling] remote convert failed: " + errors)
- docling_parser.py:1002-1022 ValueError messages (artifact context) — internal, no user data.
- rag/app/naive.py:336 bare `raise` in by_docling (re-raises the Docling exception).
- rag/app/naive.py:1327 / 426 / 473 / 520 / 579: callback(-1,...) then return (not raise) — these are callbacks, see §2.
- rag/svr/task_executor_refactor/chunk_builder.py:127 converts an exception to callback(-1) then re-raises.

## Impact checked
Not performed through CodeGraph/Serena (read-only grep and direct read per brief; codegraph not queried). Callback/method-value sites not enumerated via Serena. INFERRED wiring for index-mode chunk build at canonical_index.py ~770-790.

## Gaps
- Full line-by-line of task_executor.py negative sites (≈50 lines) was truncated by rtk output; enumerated by grep pattern only.
- Not verified: whether naive.chunk's default parser (DeepDOC) reaches any callback(-1) on the canonical path besides the listed ones.
