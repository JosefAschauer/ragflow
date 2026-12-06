# R1 re-vendor review, round 1 (TIER regular)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.174.0, `-s read-only`, exit 0; every finding re-verified by Claude.
Scope: `git diff 787650f7f..ffa85c26f` (branch `r1/revendor`, worktree `/home/jo/rf/ragflow_go-r1`).
Tree after the run: only untracked `.codegraph/`, `.serena/` and this file.

## Impact checked

| Symbol | Tool | Callers / readers |
|---|---|---|
| `_chars_text` | codegraph callers (4) + source | production: `RAGFlowPdfParser.__ocr` (`pdf_parser.py:1005`) only; tests: garbled `_spaced`, rc344 `_join`, rc129c1 source check |
| `vision_page_order` | codegraph callers (17) + source | production: `_build_vision_units` (`task_executor.py:1461`) only; rest are RC-410 pins |
| `_flow_sub_ordinal` | codegraph (missed local call) + source | `vision_page_order` only (`vision_rag.py:664`) |
| `sideways_line_structure` | codegraph callers/impact | `upright_sideways_raster` (`landscape.py:163`), `_page_geometry` (`pdf_render_isolated.py:107`); signature and `(bool, float, float)` shape unchanged |
| `page_chars` (fork `_insert_word_spaces` mutated it) | grep, literal | no reader outside `pdf_parser.py` in the vendor; lab writes word spaces only via `_chars_text` |

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | `vision_sidecar/test_rc417_sideways_detector.py:11-13` | Docstring says the parse retries at 648 dpi "when its 216 dpi pass finds no box"; `self.boxes` is pre-allocated one list per page (`pdf_parser.py:2014`), so `len(self.boxes) == 0` (`:2028`) holds only for a zero-page window and the retry is unreachable for any real page. Same shape in the fork (`self.boxes.append([])` per page, fork `:865/:962`, guard `:1852`). The 648 cells pin a raster property, not a runtime path. | Reword the docstring (648 cells = raster parity, retry guard practically unreachable); add a note to RC-478 in the register that its premise (retry on "no boxes") does not hold in fork or lab. Pre-existing, so register, not fix loop. | VERIFIED |

## UNIT records

- UNIT Q1 pdf_parser re-port — VERDICT SHIP. REASON: lab = fork de13f98db + RC-128 (`_upward`, `_advance_gap`, `_char_lines`,
  `_mean_advance`, `_chars_text`, `_assign_chars`, `_page_sources`, page_sources gating) + RC-329 (`_space_glyphs`, `_boundary_space`,
  `text_x0/x1`). Also, by design: fork `_insert_word_spaces` and its `__img_ocr` call replaced by `_chars_text`;
  `_UNSPACED_SCRIPT_CHAR` moved above `_has_unspaced_script`; 3 stray blank lines at 295-297 (cosmetic). The 8 lab helpers have
  identical AST source to 787650f7f. The old-lab -> new-lab delta is RC-389 W3 only (window-local page_number, `_restore_boxes`
  by index, zero-accept restore). No duplicate definitions in any class. RC-344/RC-408/RC-129c1 rules are active in `_chars_text`.
  EVIDENCE: `diff <(git -C ragflow_p1 show de13f98db:deepdoc/parser/pdf_parser.py) vendor/.../pdf_parser.py`; AST hash comparison. SCOPE: none.
- UNIT Q2 RC-410 carry — VERDICT SHIP. REASON: the +/- lines of `git show 5166002f3 -- rag/svr/task_executor.py rag/utils/vision_rag.py`
  are identical to the lab diff (14 and 43 lines). `upload_to_minio` is AST-identical to the fork at 5166002f3; `build_chunks`
  differs only by the pre-existing lab line `merge_vision_indexes_parser_config`. `docs` has one writer (`docs[index] = d`,
  `task_executor.py:2044`). New code reaches only `sections.chunk_ordinal`; nothing RC-267. Lab resync
  (`document_service.py:229`) replays the stored source-id order through `vision_page_text`, matching the new docstring.
  SCOPE: none.
- UNIT Q3 re-targeted pins — VERDICT SHIP. REASON: rc344: all decision cells and expected values unchanged; the writer is `_chars_text`,
  and the call-site check is stricter (it also binds `page_chars=chars`). rc129c1: value cells unchanged; the source check is moved to the lab writer.
  rc410: only the dataset-lookup patch changed (`get_by_id`, which the lab reader calls at `document_service.py:256`); all assertions
  kept; the resync case passes on the lab reader (`mutants/m5.txt`: it is not among the 12 failures and passes, as expected). SCOPE: none.
- UNIT Q4 lab RC-417 module — VERDICT SHIP WITH FIXES (finding 1). REASON: P1 mirrors the fork's P1 cell for cell (md5, components (True, False),
  detector False, `upright_sideways_raster` keeps size, frame probe False). Not vacuous: the components and sideways values come through JSON from a
  real vendored run, and M1 fails 3 of 4 (`mutants/m1_lab_module.txt`). Optional: `kept` could assert identity (`upright_sideways_raster`
  returns `page_img` itself when not sideways, `landscape.py:165`), which the parser's `rotated` uses (`pdf_parser.py:1896`). Size already
  separates 90/270 turns on the non-square fixture. SCOPE: docstring of the module only.
- UNIT Q5 bookkeeping — VERDICT SHIP. REASON: for every changed manifest entry, the lab bytes match sha256/bytes. `lab_change.fork_sha256` equals
  the fork blob at the entry commit (`task_executor.py`/`vision_rag.py` at 22bb64331). Non-lab entries equal the de13f98db blob. The 23 R1 rows
  and 8 LAB_CHANGES rows in `test_vendor.py` agree with the manifest. Both goldens differ from 787650f7f only by `6e84eced…` -> `359fa474…`,
  the sha256 of the new `vision_rag.py`. SCOPE: none.

## Verified clean
Q1, Q2, Q3, Q5 as above; Codex and Claude agree independently.

## Tests touched
Only reviewed, none run in this review (relied on the record's runs and on `mutants/m1_lab_module.txt` and `mutants/m5.txt`).

## Verdict
SHIP WITH FIXES: one Low doc correction (finding 1), plus a register note for RC-478's premise (pre-existing, fork and lab).
