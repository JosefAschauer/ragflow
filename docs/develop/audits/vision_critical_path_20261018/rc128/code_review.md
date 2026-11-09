# RC-128 code review (ce4717170) — working notes
Reviewer: codex gpt-6.1-sol (profile: default), findings verified in-model.
Codex raw: /tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/codex.out

F1 BooleanObject(False) truthy -> /ImageMask false, /IM false treat opaque scan as stencil. text_provenance.py:295,306. VERIFIED (pypdf 6.16.2 in lab, no __bool__).
F2 non-upright chars grouped by y band -> rotated label "H E L L O"; leftovers one box per char. pdf_parser.py:757-776, 829-847. VERIFIED by reading.
F3 box text stripped; _text_merge concatenates -> "helloworld" across split detections. pdf_parser.py:799/1066. VERIFIED; same as old OCR path, regression vs old non-English text path.
F4 _page_sources: non-IndexError from reader.pages / cropbox escapes -> whole range page_sources=[] (all OCR) and total_page stays 0. pdf_parser.py:1679-1684,1777-1778. VERIFIED by reading.
F5 design says one Form level, code allows 8 (_MAX_FORM_DEPTH). Doc/code mismatch. Low.
F6 pin gaps: columns cell does not bite segmentation; cropbox fixture symmetric (bottom 40 == H-760) so a pypdf-frame ctop mutant survives; no /ImageMask false pin.
F7 perf (SUSPECTED): pypdf walk of every page runs under LOCK_KEY_pdfplumber.

Verification addenda: F1 probe in lab /lab-python (pypdf 6.16.2): bool(DictionaryObject.get('/ImageMask' -> BooleanObject(False))) == True; ==True is False. VERIFIED.
F3 downgraded to Medium: design hard-facts acknowledge _text_merge concatenation; OCR path already glues; regression only vs old non-English char path. Register candidate.
Impact: codegraph index of rc128 worktree stale (_page_sources/_assign_chars not found); reachability completed by grep - gap, reindex.
__images__ overridden in docling/mineru/mistral/opendataloader/paddleocr/somark; base body reached by rag/app naive/manual/presentation/laws/book + pdf_parser internal callers.
Verdict: SHIP WITH FIXES.
