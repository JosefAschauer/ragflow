Reviewer: codex gpt-6.2-sol (profile: default; Codex app 0.174.0) + lead-agent verification and additions

Scope: docs/develop/audits/p_parsers_20261202/rc411_enum/DESIGN.md (untracked, 101 lines) @ c957bc790. Tree untouched after Codex (git status: only .codegraph/, .serena/, rc411_enum/).

## Impact checked
- codegraph callers (non-test): ocrMergeChars <- processPageBoxes parser.go:319, :338; processPageBoxes <- processPage parser.go:215, :238 (zoom retry); matchCharsToBoxes <- ocrMergeChars parser_ocr.go:341; buildTextBoxes <- ocrMergeChars :342; charsOutsideDetectBoxes <- ocrMergeChars :346; LineToTextBox <- buildTextBoxes parser_ocr.go:677 and CharsToBoxes chars_boxes.go:57; dedupeChars <- GetDedupePageChars adapter:224; GetDedupePageChars <- Engine.ExtractChars engine:142. Codex: CodeGraph initialized, all 11 symbols checked, ParseRaw traced through processPages/runPageWorkers/assembleDocument.
- Read: processPage parser.go:169-272, processPageBoxes :310-364, processPages :641-690, ocrMergeChars..buildTextBoxes parser_ocr.go:336-780, IsGarbledPage/IsScanNoise garbled.go:296-410, adapter GetPageChars/dedupeChars, Engine.ExtractChars, PDFOxideEngine.ExtractChars bridge, LineToTextBox chars_boxes.go:253-335, sidecar _char_lines/_chars_text/_wrap_separator.

## Findings
F1 High VERIFIED (codex 1 + own) M1/M2 route not recorded: parser.go:317 hasCleanChars (isScanNoise, IsGarbledPage) -> ocrDetectAndRecognize discards chars; :338 merge fallback; :344 CharsToBoxes; :229-242 zoom retry overwrites. IsScanNoise (garbled.go:387-393) resets the non-ASCII letter run on Mn, so mark presence itself can affect routing. Fix: record per page/attempt branch, detect result, winning zoom; read S4a/S4b/S5 only on the attempt that won; capture actual processPageBoxes output.
F2 High VERIFIED (codex 2 + own) M1 decision rules overclaim: S4a/S4b parallel; height filter parser_ocr.go:528-533 drops a covered char into neither path (charsOutsideDetectBoxes counts it covered :375); LineToTextBox writes every non-space glyph (chars_boxes.go:315-326) so the proposed LineToTextBox split cannot diagnose mark loss; buildTextBoxes :691-708 can replace native text by OCR; dedupe :263-308 ignores text, sort.Slice unstable on X0 ties, may drop the base. Fix: per-mark trace (bestOverlap, height ratio, assigned/deferred/dropped, uncovered), per-box native-vs-OCR provenance, per-code-point inventory; lead mechanism wording: charBoxOverlapRatio pads cw<=0 to 1 (:646-650), loss is intersection 0 (geometry.go:255).
F3 High VERIFIED ladder ends at ParseRaw (S6) but the 0-vs-70 number is the chunk read-back (runtime_check.py:112-117). Add S7 at chunk or state S6>=70 hands off.
F4 High VERIFIED (codex 3 + own) M2 "Go text != line-split join is the user-visible defect" overclaims: buildTextBoxes OCR replacement, assembly TextMerge/Dehyphenate (parser.go:604ff); positive control itself yields "re- covery" then "recovery" (sameline_spaces_test.go:35-46). Fork joins lines with _wrap_separator (pdf_parser.py:278, :881ff; Go twin text_layer_space.go:113) and uses page mean advance. Fix: per-line text = LineToTextBox(line), join with Go twin; report "candidate multi-line boxes / pre-layout differences"; split whitespace-only vs order/content; buildTextBoxes output is filtered (not index-aligned with boxes), match by geometry.
F5 Medium VERIFIED (codex 4 + own) M2 upright partition impossible: pdf.TextChar has no orientation (types.go:81-92), Engine Char drops it (engine:15-22), adapter hardcodes Upright:true and Matrix (adapter:204-205). Also generated fixtures (T1, RC-408) must not count as real-producer frequency.
F6 Medium VERIFIED (codex 5) go-lab-test.sh:39 runs build.sh --test with tags cgo,static (build.sh:1035); cgo&&integration probe silently excluded. Fix: name the invocation (-tags with integration / -run) and require observing the named test + JSON.
F7 Medium VERIFIED (codex 6 + own) U+093F is Mc (unicodedata). Mn-only counter misses it. Count Mn+Mc+Me / per code point; verify each synthetic PDF contains the marks at S0.
Note (not a finding): reportlab may or may not shape (uharfbuzz); record which.

## Answers
Q1: No glyph filter between S3 and S4 (same slice parser.go:178->215); bridge pdfoxide_bridge.go:48-60 is a plain copy. Not unambiguous: routing (F1), parallel S4a/S4b + height filter (F2), stage after ParseRaw (F3).
Q2: Exact on coordinates if same render, same zoom passed to detectBoxes, same chars, MedianCharHeight threshold; no extra transform (engine rotates/crops chars; detectBoxes divides by zoom). Misses zoom retry and buildTextBoxes post-processing (F1, F4).
Q3: Controls validate line grouping only; insufficient for user-visible and per-script claims (F4, F5, F7, F2).

## Verdict
Codex: REVISE. Reconciled: REVISE (all changes additive and local to DESIGN.md; approach sound).

## r2 (lead verification; codex r2 pending)
- F1 CLOSED: DESIGN.md:21-26, 63-67, 154-155 vs parser.go:229-242, 317, 338, 344.
- F2 CLOSED: DESIGN.md:76, 80-84, 91 vs parser_ocr.go:528-533, 691-708, adapter:263-308.
- F3 CLOSED by explicit hand-off DESIGN.md:78. Low fact error DESIGN.md:42: Go chunk is read via GET /datasets/{kb}/documents/{doc}/chunks, fork via /retrieval (runtime_check.py:107-116).
- F4 OPEN (mechanism): DESIGN.md:122 "Go twin of _wrap_separator" = layout.wrapSeparator, unexported (text_layer_space.go:122, package layout; only callers mergeTwoBoxes layout.go:706 and a layout test). Not callable from a package-pdf probe; its right-side check needs textLayerSpace.Classes.Unspaced (unexported). Overclaim part closed (107-109, 115-117).
- NEW High (r2): positive control DESIGN.md:137-138 "split text differs" is wrong for TestSameLineSpacesMultiLineDetectBox: both cases give Go-as-is "re- covery" (sameline_spaces_test.go:31-41) and split "re-"+wrapSeparator("re-","covery")=" " (KeepsTextLayerSpace keeps after narrow punct, text_layer_space.go:86-105) +"covery" = same. A real-wrap box (line 2 starting left of line 1's end) gives Go "re-covery" (gap<0, chars_boxes.go:300-303) vs split "re- covery".
- F5 CLOSED: DESIGN.md:118-119, 133.
- F6 CLOSED: go-lab-test.sh:39 expands ${BUILDER_EXTRA} into docker run; build.sh:32-41 RAGFLOW_GO_TAGS -> EXTRA_TAGS_COMMA; :1290 passes args[@]:1 (-v -run ... pkg) to run_go_tests -> :1035 go test -tags cgo,static,integration. Side effect: run_native_tests (:1037, :1053) also runs ./internal/deepdoc/native/... with integration tag and no -run (extra model-backed tests; their failure makes exit non-zero though the probe gate holds). SUSPECTED: bind-mounting a NEW file under the read-only /src bind (go-lab-test.sh:25) needs a mountpoint docker cannot create; overlay the whole package dir copy instead.
- F7 CLOSED: DESIGN.md:80, 94-101.

## r2 codex (gpt-6.2-sol, default profile) reconciled
- F1 CLOSED. F5 CLOSED. F6 CLOSED (codex: native tests under integration tag exit early in TestMain without fetch_testdata, testdata_skip_test.go:63; not lead-verified). F7 CLOSED.
- F2 OPEN (minor, codex, lead-verified): "deferred" is intermediate (parser_ocr.go:535-549 re-keeps only if box has normal text) -> record final disposition; native/OCR flag cannot come from TextBox.IsOCR (parser.go:352-355 sets it on every box when merge succeeds) -> capture in buildTextBoxes (needOCR, parser_ocr.go:699-709).
- F3: codex OPEN, lead CLOSED-as-scoped: DESIGN.md:78 states the hand-off; residual risk only.
- F4 OPEN (both): wrapSeparator unexported in package layout; needs a stated bridge (e.g. a layout-package probe file computing joins from dumped per-line texts, or a copy pinned against TestWrapSeparatorCells).
- NEW High (both, VERIFIED): positive control DESIGN.md:137-138 cannot pass; use an unindented two-line Latin box without encoded space (Go "re-covery" vs split "re- covery").
- Low (lead): DESIGN.md:42 Go chunk read via GET .../chunks, fork via /retrieval (runtime_check.py:107-116).
- SUSPECTED (lead): new-file bind mount under read-only /src may fail to create a mountpoint; overlay a dir copy.
Verdict r2: APPROVE WITH CHANGES.
