# RC-408 lab port: deploy record (2026-12-04)

Unit: fork `e167b23bc` (invariant 297, the wrapped-line separator follows the script) on all three lab writers: Go
`mergeTwoBoxes` (`wrapSeparator`), the vendored `_chars_text` line join and the vendored `_naive_vertical_merge` join
(the fork's two hunks, byte-for-byte). Register RC-408, now DONE in the lab. Design `DESIGN.md`, record
`IMPLEMENTATION.md`.

AUTH: the user said "start at docs/develop/audits/handover_20261204a_lab_next.md"; its "Next" item 1 names the route
(implementer → sol review → merge, recreate, smoke). Lab merge and recreate are advisor-sequenced (operator rule
2026-12-04, memory `feedback_ask_fable_before_operator.md`).

## Branch and review
- `p-parsers/rc408` in `/home/jo/rf/ragflow_go-p-parsers`: `37262874b` (fix, pins, manifest), `2dc424fc8` (record),
  `a79d0fc1e` + `c77b6a54e` (sol diff r1 fixes), `2da494104` (sol r2 and record correction).
- Design: sol r1 (`review_design_sol_r1.md`) APPROVE WITH CHANGES; F1 became RC-411, F2-F6 applied.
- Diff: sol r1 (`review_diff_sol_r1.md`) APPROVE WITH CHANGES: F1 (Go trim set, now `IsTextLayerSpace`), F2 (README
  worktree mount), F4 (compatibility-jamo wording) fixed; F3 (quadratic line join) accepted. Sol r2
  (`review_diff_sol_r2.md`) APPROVE; R2-3 (record wording) fixed; R2-1 and R2-4 (pre-existing `TrimSpace` in
  `shouldMergeBoxes`/`mergeColumnBoxes`) registered as RC-412. The review cap (two rounds) was reached.
- Mutants (implementer, `IMPLEMENTATION.md`): G1-G9 and S1-S6 each killed by named cells; HEAD is the control.

## Lead's own verification before the merge (tree `2da494104`)
- Go, `docker/go-lab-test.sh -v ./internal/deepdoc/parser/pdf/layout/ ./internal/deepdoc/parser/pdf/` from the
  worktree under the `.unit.lock` flock: rc=0, 712 PASS, 0 FAIL, 1 SKIP (`TestAssignColumnCombined_Labeled`,
  pre-existing). `TestWrapSeparatorCells`, `TestMergeTwoBoxes*`, `TestNaiveVerticalMergeWrapSeparator` PASS.
- Sidecar, lab image with `-v "$PWD/vision_sidecar:/sidecar:ro"` (worktree): `test_rc408_wrap_separator` 6 OK,
  `test_vendor` 58 OK (4 skipped), `test_rc344_gap_guard` 7 OK, `test_text_layer_space` 3 OK,
  `test_rc329_boundary_space` 25 OK, `test_pdf_text_layer` 31 OK.
- The `+`/`-` lines of the vendored `pdf_parser.py` diff contain both `e167b23bc` hunks verbatim; the only other lines
  are the `_chars_text` join and its docstring (D3).
- Binary: offline `build.sh --go` from the worktree at `2da494104` into `build-u2adm/bin-p-parsers-rc408`, rc=0,
  sha256 `20682f601fa5d373…`, Ubuntu LLD 20.1.8; `--api`, `--ingestor`, `--admin --help` each print their usage
  (exit 1, the intended help exit).

## Deploy window (10:54:38 to 10:55:11Z)
- Preflight 10:54:38Z: `ingestion_task` COMPLETED 187, FAILED 16, STOPPED 4, nothing queued or running; open `task`
  rows 31 `artifact_enrichment` at -1 (lane-capped) and 3 `visual_graph_due` at 0.
- Main was `fe590f30e`, clean. Stopped api, ingestor and admin at 10:54:48Z.
- `git merge --no-ff p-parsers/rc408` → `a481822de`; `git diff --quiet 2da494104 HEAD` true (the binary's tree);
  `vendor_tool.py verify` true. No schema change.
- Binary: backup of `2da35f01aa34ffd2` (T2) at
  `/home/jo/rf/ragflow-go-lab/backups/ragflow_server.pre-rc408-20261204T105507Z`; swapped with `.new` + `mv -f`;
  `up -d --no-deps --pull never --force-recreate api ingestor admin`.

## After
- api, ingestor, admin running, 0 restarts, binary `20682f601fa5d373` in all three; `/sidecar/manifest.json` (md5
  `3fd4c018`) and `/sidecar/vendor/deepdoc/parser/pdf_parser.py` (md5 `bafb06b2`) equal the repo in all three.
- Retrieval smoke (`smoke_retrieval.txt`): Psychology, music and TCM http 200, 30 chunks each.
- Log scan from 10:55:08Z (`logs_*.txt`): 0 hits for `byte drift|traceback|panic|stack overflow`, 0 error lines.
- **Not verified at runtime:** the parse path. All three writers run at parse time, and no document was parsed
  after the deploy. Neither the retrieval smoke nor the module loop runs the deployed Go binary's merge. The
  sidecar writers are exercised by the post-merge modules against the live mount (below); the Go writer only by
  its unit tests. A post-deploy parse of a PDF with CJK and Latin wraps on throwaway datasets (fork profile → sidecar
  writers 2 and 3; upstream kind → Go writer 1) is the open runtime check.
- **Runtime check, 2026-12-04 ~12:30-12:50Z (binary `20682f60`, live `/sidecar` at `a481822de`):** script
  `runtime_check.py`, fixture `runtime/rc408_wraps.pdf` (`runtime/make_pdf.py`, reportlab in the lab image; one page,
  a 170 pt column, a Latin paragraph over 7 lines, a Han one over 5 and a Thai one over 4, embedded text layer; the
  pdfplumber lines are the wrap points). Two throwaway datasets each run (deleted afterwards): fork profile (plain
  create: DeepDOC, vision off, no extras, chat model = the lab stub) and `?dataset_kind=upstream` (naive). No paid
  model ran. Run 1 (`runtime/run1/`) read the fork side through the chunk list, which refuses fork datasets by name
  (`retrieval search (fork datasets are retrieved through POST /api/v1/retrieval)`); run 2 (`runtime/run2_stdout.txt`,
  `runtime_check_log.txt`, `chunks_*.json`) reads it through `/retrieval`.
  - **Go writer (upstream kind): PASS.** One chunk; all 6 Latin wraps join with `" "`, all 4 Han wraps and all 3
    Thai wraps with `""` (fork invariant 297). Run 1 gave the same text.
  - **Sidecar writers (fork profile): NOT VERIFIED by this fixture.** The parse COMPLETED with one chunk, but that
    chunk (its `content` and `content_ltks` agree) holds only part of the Han paragraph, lines out of order and each
    line's last glyph missing (`墙给每一个花坛浇水，春天的早晨，园丁沿着 / 充满了泥土和青草的味道 /
    光慢慢照亮整个花园儿在树枝上唱歌，空 / 气里`); the Latin and Thai paragraphs are absent, and its positions
    (`x 511-607`) do not match the 60-230 pt column. No wrap of the fixture appears, so no separator can be judged.
    This was the first fork-profile parse since RC-344 and RC-408 changed `pdf_parser.py`, so a regression is not
    ruled out. Registered UNSETTLED; the RC-408 runtime check stays open for the fork side until a control parse
    names the cause. The control: the vendored parse of this fixture offline on the live tree against a worktree at
    `dc630a3e3^` (before RC-344), plus `fe590f30e` (RC-344 only). If the old tree is clean, RC-344/RC-408 are a
    regression and the rollback question returns; if not, prod's read-only probe settles fork vs lab-only. A lead:
    read as (page, x0, x1, top, bottom), the positions look like a 90° turn (top/bottom 66-220 fits a line's
    x-extent; x 511-607 fits 842 − y of the Han paragraph, and 607 exceeds the 595 pt page width). Look first at the
    rotation branch (the lab still vendors the pre-`43ec98994` rotated-table re-OCR, RC-389 W3), and dump the layout
    labels and whether the text came from OCR.
  - **Control result (2026-12-04, `rc417_control/README.md`): pre-existing.**
    - `dc630a3e3^`, `fe590f30e` and the live tree give the same chunk.
    - Cause: the fork's sideways detector (`sideways_line_structure`) turns the upright one-column page 90°, and the
      page is then OCR'd.
    - RC-344/RC-408 stay closed. RC-417 is class A (provisional), and RC-419 is new.
    - The fork-side separator check still needs a fixture that the detector leaves upright.
  - **Fork side, fixture 2 (2026-12-04 14:20-14:23Z, binary `20682f60`, live `/sidecar` at `a481822de`): PASS.**
    Record `runtime2/`.
    - Fixture `runtime2/rc408_wraps2.pdf` (`runtime2/make_pdf.py`): one A4 page, a 475 pt column, the three scripts
      longer, no paragraph-final punctuation (RC-419 cannot touch a wrap). The generator takes the wrap points from
      pdfplumber's lines and writes them to `runtime2/wraps.json`: 4 Latin, 3 Han and 3 Thai wraps. It also checks
      that each paragraph's text layer round-trips. `runtime_check.py` reads `wraps.json` when it sits beside the
      fixture.
    - Offline first (`rc417_control/control.py`, live tree): `SIDEWAYS (1786, 2526) False row_var=22072
      col_var=3286`, `page_sources` `text`/`visible_text_layer`. All 10 wraps take the fork rule, and all three
      paragraphs are verbatim in the one chunk (`runtime2/live_fx2.json`).
    - Control on `dc630a3e3^` (before RC-344/RC-408, `pdf_parser.py` md5 `64753fb5…`; `runtime2/base_fx2.json`): the
      same decision and source. The Latin wraps are `" "`, but all 3 Han and 3 Thai wraps are `" "` too. The fixture
      therefore reaches the changed code: a PASS on it is not vacuous.
    - The `PARSER`/`SIDEWAYS`/`PAGE_SOURCES` lines of both offline parses are in `runtime2/live_fx2_stdout.txt` and
      `runtime2/base_fx2_stdout.txt`, from a re-run (14:40Z) whose chunks equal the committed JSON files.
    - Runtime (`runtime2/run1_stdout.txt`, `run1/`): fork profile, 17/17 PASS. The chunk read back through
      `/retrieval` is byte-equal to the offline live chunk, so the deployed parse took the same upright text-layer
      path. The Thai paragraph is verbatim (70 of 70 combining marks); OCR of a turned page garbles Thai, so this
      also shows that no turn happened. Both throwaway datasets were deleted.
    - Not observable: the `upright_sideways_raster … → rotate` line. The ingestor's docker log does not carry the
      sidecar children's parser log. The fixture-1 window (12:25-12:55Z), whose page did turn, has no such line
      either. The byte-equality above stands in for it. The ingestor log from 14:20:15Z has 0 hits for
      `byte drift|traceback|panic`.
    - Writer scope: the per-stage dumps show that the boxes reach `_naive_vertical_merge` as one box per line (13
      boxes → 3). So every wrap of this fixture is joined by **writer 3** (`_naive_vertical_merge`). Writer 2 (the
      `_chars_text` line join) joins no wrap here; that writer's coverage remains its unit pins
      (`test_rc408_wrap_separator`) and the post-merge module loop. Writer 1 (Go) passed again on the
      upstream-kind dataset (16/16).
    - RC-418 seen again: the Go chunk keeps 0 of the 70 Thai combining marks, while the fork chunk of the same file
      keeps all 70.
    - Review (sol, regular): SHIP WITH FIXES, 3 findings, all fixed. The fork count is corrected to 17. The control
      stdouts above are now committed. The wrap check now requires exactly one match of each pair: before the fix, a
      pair that also occurred away from the wrap could pass on the wrong match. Re-applied offline to the committed
      chunks after the fix: fork 10/10, upstream 10/10, base control 4/10. A synthetic duplicate placed before a
      broken wrap now fails (9/10). The live run predates the fix, but every pair matches exactly once in its
      chunks.
    - With this, the RC-408 runtime check is closed: writer 1 and writer 3 are verified at runtime, and writer 2 by
      its pins only.
  - **Go text layer drops Thai combining marks:** the upstream chunk keeps 0 of the paragraph's 17 marks
    (`น้ำ` → `นำ`, `ไม้` → `ไม`), although pdfplumber extracts them from the same file. Mechanism not located.
    `dedupeChars` (`internal/deepdoc/parser/pdf/pdfoxide/pdf_oxide_adapter.go:263`) ignores the text, but a
    zero-width mark has no overlap area there and is never a duplicate, so it is not shown to be the cause. The
    discriminator is the mark count of `GetPageChars` against `GetDedupePageChars` on this fixture. Registered as a
    candidate.
- Known divergence (sol design F6): the `cgo && manual` parity tests score Go text against upstream-Python goldens
  with `" "` at CJK wraps, so their `CharSimilarity` moves. Not a gate; not run.
- Prod: RC-344 and RC-408 went live in `ragflow_test` at 10:50:17Z (relayed by the prod session, audit `be561dac2`),
  so fork-vs-lab oracle runs no longer differ at CJK/SA wraps for newly parsed documents.

## Post-merge modules

On main `a481822de`, lab image, the running ingestor's mounts (the live `/sidecar`), one module per process. The loop
started 10:56Z and ended (`DONE`) about 12:40Z: 47 modules, 46 OK. `test_q1e_window` fails 19 cells on
"production network inspect failed" (`result=FAIL (discovery)`): the known exception, because it needs the host
docker, which the module container lacks. `test_q1e_prod` ends OK; its last output line is its state-diff JSON.
Summary and per-module logs: `/tmp/claude-1000/s/652049359054/scratchpad/modloop/` (scratchpad, not kept).

| Module | Result |
|---|---|
| `test_answer_stub` | 10 OK |
| `test_auth_goldens` | 2 OK |
| `test_canonical_abstain` | 30 OK |
| `test_canonical_admit` | 16 OK |
| `test_canonical_answer` | 121 OK (skipped=3) |
| `test_canonical_enrich` | 102 OK |
| `test_canonical_extras` | 25 OK |
| `test_canonical_figure` | 13 OK |
| `test_canonical_index_chat` | 58 OK |
| `test_canonical_index_language` | 13 OK |
| `test_canonical_index` | 34 OK |
| `test_canonical_index_toc` | 36 OK |
| `test_canonical_index_vision` | 72 OK |
| `test_canonical_plan` | 51 OK |
| `test_canonical_probe` | 46 OK |
| `test_canonical` | 80 OK (skipped=1) |
| `test_canonical_query` | 72 OK |
| `test_canonical_validate` | 31 OK |
| `test_canonical_vg` | 30 OK |
| `test_chat_stub` | 36 OK |
| `test_fork_embedding_check` | 6 OK |
| `test_fork_settings_golden` | 28 OK |
| `test_form_goldens` | 2 OK |
| `test_hf_runtime_embed_golden` | 2 OK |
| `test_pdf_text_layer` | 31 OK |
| `test_prodbug_evidence_text` | 7 OK (skipped=1) |
| `test_prodbug_index_writers` | 79 OK |
| `test_prodbug_qdrant_fork` | 2 OK |
| `test_prodbug_qdrant_write` | 18 OK |
| `test_prodbug_rerank_refusal` | 10 OK |
| `test_prodbug_synonym_order` | 6 OK |
| `test_q1e3_prodbug` | 67 OK |
| `test_q1e3` | 106 OK (skipped=1) |
| `test_q1e_driver` | 27 OK |
| `test_q1e_prod` | 102 OK |
| `test_q1e_servers` | 48 OK (skipped=2) |
| `test_q1e_window` | 48 run, 19 FAILED: known exception (host docker), see above |
| `test_rc329_boundary_space` | 25 OK |
| `test_rc344_gap_guard` | 7 OK |
| `test_rc408_wrap_separator` | 6 OK |
| `test_retrieval_goldens` | 13 OK (skipped=1) |
| `test_text_layer_space` | 3 OK |
| `test_vendored_inv171` | 1 OK |
| `test_vendor` | 58 OK (skipped=4) |
| `test_w2a_step0` | 98 OK (skipped=8) |
| `test_wp9_abstain_goldens` | 6 OK |
| `test_wp9_store_goldens` | 2 OK |
