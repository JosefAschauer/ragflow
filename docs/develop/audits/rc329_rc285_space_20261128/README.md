# RC-329 + RC-285 — the PDF text layer's encoded word space (lab, 2026-11-28)

Register RC-329, RC-285. Handover `handover_20261128c_lab_next.md` item 1. Branch `lab/rc329-space` (worktree
`/home/jo/rf/ragflow_go-rc329`), merged as `8f4a5ef6d`.

## Files

- `design.md` (v3) — hard facts, decisions, separator rule, units, pin matrix, mutants, r1/r2 dispositions.
- `review_r1.md`, `review_r2.md` — sol design reviews (both REVISE; v2 and v3 answer them; cap reached at r2).
- `code_review_r1.md` — sol code review (SHIP WITH FIXES), with the disposition (F1 fixed, F2 pinned, F3 gap).
- `reparse/` — backups, admission, chunk exports before/after, `diff_summary.txt`, `timeline.txt`.

## What changed

- Invariant 286 (fork `11db0f569`, Line_Break ID/SA/CJ) in both lab parsers: vendored `_chars_text` and Go
  `LineToTextBox` drop an encoded `" "` after whitespace or an unspaced-script base char, and suppress the next
  geometric gap after a drop. Go reads a Unicode class table generated in the lab image; one 62-cell golden on both
  sides.
- RC-329: the horizontal merge (`_text_merge` / `TextMerge`) restores one space iff an encoded whitespace glyph lies
  between the two boxes' text extents inside the current band and the predicate keeps it. No neighbour is chosen.
- Go `Dehyphenate` keeps a hyphen before a merge-restored space (`pre- and post-`); every other rejoin unchanged.

## Commits

U1 `38e9897e3`, U3/U5 `0ea5bf69e`, U2 `e4c7ba45e`, code review r1 fixes `c93ad9183`, merge `8f4a5ef6d`.

## Verification

- Go `./internal/deepdoc/parser/pdf/...` (worktree route `docker/go-lab-test.sh`): rc=0, all packages ok, after
  every unit and after the review fixes. gofmt clean.
- Sidecar (lab image, one process per module): `test_rc329_boundary_space` 25 OK, `test_text_layer_space` 3 OK,
  `test_pdf_text_layer` 31 OK, `test_vendor` 58 OK; ten neighbouring canonical/prodbug modules OK (U2 run).
  Full sidecar suite after the merge (one container per module): 42/43 OK, `test_q1e_window` 19 failures = baseline
  (environmental). `vendor_tool.py verify` true (`static_dependency_complete: false` is pre-existing on the main checkout).
- Mutants: Py M1, M3-M9, M11, M12 + X1-X3 killed; Go M1, M2 (U1), M3, M4, M6, M7, M8, M10, M11, M12, and the F1
  revert killed; Go M5 and M13attach equivalent.
- UNVERIFIED: the Go manual-tier exact goldens and `TestDehyphenateRealPDF` (fixture PDFs absent on the host; the
  HEAD export fails the same 106 cases for missing files).

## Deploy (2026-11-28)

- Preflight: 0 active `ingestion_task`, `task` rows only the 3 idle `visual_graph_due` markers.
- Binary `0d929eb4` (build-u2adm/bin-rc329, LLD 20.1.8, help per mode exit 1 + usage) in api, ingestor, admin;
  recreated (manifest changed); RestartCount 0. Rollback `ragflow-go-lab/backups/ragflow_server.pre-rc329-20261128T210926`
  (`7ffbd6af`).
- Smoke: retrieval Psychology / music / TCM 30 chunks each, FAILS=0. Logs api/ingestor/admin: `byte drift|traceback|panic`
  0, error lines 0.

## Reparse: the 7 music DeepDOC PDFs

Backups `*_20261128_pre_rc329` (MySQL dump; Qdrant tenant text, doc-meta and music vision snapshots, server and local
size + sha256 equal). Admitted 21:11:42Z, 7/7 COMPLETED by 21:56:53Z, 681 → 681 chunks.

| Doc | Words before → after | Fused runs split |
|---|---|---|
| 2da6d50f Feinberg (DE) | 1541 → 1541 | 0 |
| 73315c2e (RU) | 4127 → 4237 | 87 |
| 945666b1 (RU) | 4107 → 4118 | 8 |
| 989757ea (RU) | 18677 → 19576 | 458 |
| a609de79 nmz (DE) | 1951 → 1951 | 0 |
| ab7cd5ee (RU) | 10099 → 10099 | 0 |
| ffd71d1b Liberman (RU) | 36634 → 36641 | 6 |

Gate (every change is a restored encoded space or an invariant-286 drop): per document, the ordered chunk text with all
whitespace removed is identical before and after for 6 documents; for 989757ea the character multisets are identical
and the one difference is ordering: a chunk boundary moved (the line `вающим движением. Чувствуйте`, page 30 top 349,
joined the preceding chunk, keyed at top 166), so the export order put the standalone notation chunk
`66SKT.点2666rT.` (top 209) after it. Reading-order text is unchanged apart from spaces. Samples
(`diff_summary.txt`): `могутбытьраспространены` → `могут быть распространены`, `2.Изучение` → `2. Изучение`,
`виду:"Занятия` → `виду: "Занятия`. The German documents had no fused boundaries.

## Known gaps (recorded, output equals the previous lab behaviour)

- Go uncovered-run stream keeps stripping whitespace: invariant 286 does not reach Go uncovered runs (design decision 3).
- Go leading in-box `" "` after a Han neighbour keeps `漢 字` (the gap-glyph case gives `漢字`).
- NBSP/tab are outside the predicate on both sides (fork parity on `" "` only).
- Go whole-page OCR boxes (`ocrDetectAndRecognize`) carry no text extent and get no restored space (code review F3).
- A whitespace glyph of a removed box between two merging boxes still yields a space (design residual risk).
