Reviewer: codex gpt-6.2-sol (profile: default), findings verified by the lead reviewer against code and JSON
Scope: c957bc790..5659ac42f, rc411_enum ENUMERATION.md + run1-3 JSON + probe; register RC-411/RC-418 addenda, RC-424, header.

## Impact checked (codegraph CLI callers/explore)
- matchCharsToBoxes (parser_ocr.go:472): ocrMergeChars + 6 tests
- usableNativeChar (parser_ocr.go:389): charsOutsideDetectBoxes (:367) only
- IsScanNoise (util/garbled.go:339): processPage (parser.go:187), IsGarbledPage (garbled.go:310 unguarded-by-alphabet, :321 guarded)
- ocrDetectAndRecognize: processPageBoxes, OCRImage, tests
- OcrCanRepresent: IsGarbledPage, buildTextBoxes
- processPageBoxes: processPage (default + retry zoom); reaches ocrMergeChars, ocrDetectAndRecognize, CharsToBoxes
- Fork: vendored pdf_parser.py:912 _assign_chars (centre rule); prod ragflow_p1 pdf_parser.py:877-887 find_overlapped + lefted_chars (read-only)

## Findings
See final report (F1-F7).

## Findings (UNIT / VERDICT / REASON / EVIDENCE / SCOPE)

F1 Medium VERIFIED
UNIT: RC-418 reach claim (ENUMERATION.md "Classes" RC-418 bullet; register RC-418 "Lab: B" bullet "every Go DeepDOC parse of such a text layer")
VERDICT: overstated
REASON: loss is proven only on the merge route (ocrMergeChars with >=1 detect box, native-text boxes). When detection yields no boxes, ocrMergeChars returns nil (parser_ocr.go:338-339) and processPageBoxes falls to CharsToBoxes (parser.go:~344-346), whose LineToTextBox writes every glyph text (chars_boxes.go:315-326), so zero-width marks survive. Within the merge route there is no survival path for a native zero-width mark: charBoxOverlapRatio intersection is 0 (geometry.go:255 x0>=x1), usableNativeChar rejects X0>=X1 (parser_ocr.go:394). Probe trace 70/70 neither:no-box-overlap confirms.
EVIDENCE: run1/paddleocr_pages.json route none->CharsToBoxes; run3/rc408_wraps2.json Marks
SCOPE: wording in ENUMERATION.md Classes and the register RC-418 Lab bullet: "on the merge route (>=1 detect box)".

F2 Medium SUSPECTED (prod twin) / VERIFIED (wording)
UNIT: RC-418 "the fork keeps them" (register RC-418 addendum; ENUMERATION "Why the fork keeps them")
VERDICT: attribution needs narrowing; prod twin unchecked
REASON: RC-128 _assign_chars (centre rule) is in the vendored sidecar (vision_sidecar/vendor/deepdoc/parser/pdf_parser.py:912; :983 is the call). Prod ragflow_p1 (branch feat/artifact-enrichment-p1) still assigns by Recognizer.find_overlapped and sends unmatched chars to lefted_chars (ragflow_p1 deepdoc/parser/pdf_parser.py:877-887); overlapped_area returns 0 when x1-x0==0 (recognizer.py:107-123). If pdfplumber reports a mark with zero width, prod would drop it too. pdfplumber mark widths were not recorded (census_fixtures.json has counts only).
SCOPE: say "the vendored sidecar (RC-128) keeps them"; route a prod twin check (pdfplumber width of the marks on rc408_wraps2/census + prod output) to the prod session. Outside this diff's fix.

F3 Low VERIFIED
UNIT: RC-411 denominator wording (register RC-411 addendum "0 multi-line detect boxes out of 148"; ENUMERATION "Reading": "line-level boxes on everything measured")
REASON: probe measures lines only on detect boxes that received glyphs (probe :497-500). ENUMERATION says "86 glyph-carrying boxes" (correct); register drops the qualifier. Of 86 real-producer boxes, 37 come from one-line pages (stux 7 boxes of 3 runes; thirty-pages 30 boxes of 50-51 runes), so the effective real-producer sample is 49 boxes on 3 pages.
EVIDENCE: run1/stux_p138-161.json pages 10,12,15,17,19,21,23 DetectBoxes 5-15, BoxesWithGlyphs 1, S3 Runes 3; run1/thirty-pages.json S3 Runes 50-51
SCOPE: register wording "glyph-carrying detect boxes"; supports "stays B".

F4 Low VERIFIED
UNIT: stux route (ENUMERATION RC-411 "17 of the 24 stux pages take detect+recognize")
REASON: run1 label is "detect+recognize(or merge fallback)"; stux was not re-run in run3 with the split label. Indirect evidence supports OCR (S5 runes 3-4x S3 runes on all 17 pages; merge fallback cannot exceed the text layer), but it is an inference.
SCOPE: one clause in ENUMERATION.

F5 Low VERIFIED
UNIT: RC-424 Vietnamese "loses every diacritic" (ENUMERATION and register)
REASON: run3 census_vietnamese S5Text "tiéng" keeps U+00E9 (wrong but present). Also "precomposed (NFC) text has no combining marks": NFC of the Hebrew S3 text still has 19 Mn (verified with unicodedata).
SCOPE: "loses all but one diacritic (tiếng -> tiéng)"; limit the NFC note to Latin/Vietnamese.

F6 Low VERIFIED
UNIT: RC-424 mechanism text
REASON: IsScanNoise returns false for nonSpace<30 and for digit share >=10% (garbled.go ~398-407) before the run test; the doc's "one run of >=4 anywhere clears it / short pages trip it" omits both exits. IsGarbledPage also calls IsScanNoise unguarded at garbled.go:310 (conjoined with PdfOxideUnmappedGarbled), so "guards its own scan-noise call (:313-321)" covers only the second call.
SCOPE: mechanism bullets in ENUMERATION and register.

F7 Low VERIFIED
UNIT: register class tally
REASON: the B list (production_bug_register.md:92-96, P-PARSERS) names RC-411 but not RC-418 or RC-424, though the header (lines 63-64) records both as B.
SCOPE: add both to the P-PARSERS B line ("not in the tally" like RC-411).

## Q3 replay faithfulness
Probe replay (probe :411-421) mirrors parser.go:316-339 (same label rule, same img/zoom, retry=false for all four). Independently corroborated by output: Arabic/Devanagari S5 == S3 minus Mn exactly (native = merge fallback); Hebrew S5 digits and Vietnamese precomposed é (OCR). Codex's nondeterminism concern does not change the census attribution.

## Q4 classes
B for RC-418/RC-424 and provisional B for RC-411 are defensible in kind (P-PARSERS already carried Go parser ride-alongs RC-408/RC-344). Gap: no P-PARSERS design (T1_DESIGN/T2_DESIGN/ENUMERATION.md in p_parsers_20261202) mentions matchCharsToBoxes, usableNativeChar, IsScanNoise or processPageBoxes; T3 is ingestor egress. So "a go-live package that rewrites the code" is not shown; B rests on a future P-PARSERS unit that does not yet exist. If the Go upstream-kind DeepDOC path is in go-live use, RC-418 (deterministic loss on every merge-route page with zero-width marks) meets A.

## Verified clean
0/148 (86 = 49+30+7; 62 = 16+13+18+15); 70/70 Thai Mn at S0-S3, 0 at S5/S6, Thai base 189 constant, 13 detect boxes all native; dedupe 0 drops; Mn per script 9/25/11/19/19 match census text_marks and pdfplumber_marks; Devanagari Mc 9/9 assigned; routes per run3; scan_noise_strings 8 entries, only hebrew_pointed (154) true, range 101-288; controls; Arabic/Devanagari/Latin S5 == S3 minus Mn rune for rune (Thai fixture equal as multiset only: reading order differs); all cited code lines (parser_ocr.go 389/394/472/483-487/646-650, geometry.go:255, parser.go 187/316-317/338, garbled.go 249/339) match. RC-424 no fork twin: neither vendored nor prod pdf_parser.py has a scan-noise route.

## Verdict: APPROVE WITH CHANGES
