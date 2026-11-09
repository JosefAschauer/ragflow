# RC-128 design v2 review r2 (final round)
Reviewer: codex gpt-6.1-sol (profile: default), findings verified and re-graded in-model. Raw codex output: rc128_codex_r2.out (same dir).

## Impact checked
codegraph CLI (/home/jo/rf/ragflow_go-rc128, initialized): __images__ callers = base __call__, parse_into_bboxes (P:1821,1834), self-retry P:1777, rag/app manual/laws/paper/qa/naive/presentation/book/one __call__. __ocr: only __img_ocr (P:1713,1715). _assign_column: _text_merge P:983, _final_reading_order_merge P:1104 (no live caller; naive.py:1021 commented). _text_merge: manual/paper/qa/naive/_parse_loaded_window P:1855. classify_pdf: tests only. upright_sideways_raster: base P:1649 + VisionParser P:2138. Attributes (literal grep, codegraph cannot resolve): page_chars read only inside __images__; mean_height/boxes as enumeration. Serena: not usable on vendored Python (ignored path, Go LSP).

## R1 disposition
R1-1 RESOLVED (residual Low: byte proxy vs CID fonts)
R1-2 RESOLVED
R1-3 RESOLVED
R1-4 RESOLVED
R1-5 NOT RESOLVED -> new N2
R1-6 RESOLVED
R1-7 PARTLY (whole-box keep/drop) Low/Medium
R1-8 RESOLVED
R1-9 RESOLVED in intent; new N5 (overrides rotated-raster gate)
R1-10 RESOLVED (extend 'unmeasured' to depth limit / inline images)
R1-11 RESOLVED
R1-12 PARTLY -> M1 (U3 words counted as duplicates; no raster truth)
R1-13 RESOLVED
R1-14 registered (pre-existing)
R1-15 RESOLVED
R1-16 NOT RESOLVED (Low, pre-existing, more short segments)
R1-17 RESOLVED
R1-18 RESOLVED for chaining; new N1
R1-19 NOT RESOLVED (enumeration E:29,E:33 unchanged), Low
R1-20 RESOLVED

## New
N1 High U2 drop-cap rule shatters every heading glyph (D:56-57; P:1000,1013, P:914-973)
N2 High U2 0.5 em gutter split over-splits loose word gaps; _assign_column gives fragment another col_id; _text_merge refuses (P:1000); _naive_vertical_merge detach (P:1077) keeps it separate. codex reproduced with real methods.
N3 Medium U1 occluder test: no clip/translation/intersection; /Mask arrays and gs ca/SMask/BM ignored -> born-digital -> ocr (and reverse for SMask scans)
N4 Medium U1/U2 partial occlusion (vector fill redaction, whiteout, opaque image <0.8) -> hidden text emitted (privacy); today English OCR / non-English lefted drop
N5 Medium U1 keep rule overrides rotated-raster -> U2 boxes in wrong frame
M1 Medium Measurement: duplicate metric counts U3 raster words as duplicates
Low: byte proxy (V2-1), Tr1/ca vs CA and gs SMask (V2-4), inline image / Form depth (V2-5), U3 partial box, CJK trailing space, Latin keep (page-level coverage; ocr.res lacks ö ß Ł ł ź ç č ř).
Verdict: REWORK scoped to U2 (line grouping/splitting and its contract with _assign_column) and U3 whole-box rule; U1 with one-line fixes, U4, CropBox, indexed storage, seed band stand. R1-7, R1-12 NOT RESOLVED; R1-9 keep rule = operator decision.
