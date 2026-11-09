# RC-128 lab reparse (2026-11-09): the 7 music DeepDOC PDFs

Scope: every lab PDF of the real datasets whose `fork_document_config.layout_recognize` is DeepDOC: 7 in music.
TCM (34) and Psychology (9) PDFs are Docling and never reach the changed path. Throwaway test datasets (gv-*, o1-*,
o2-*, s*) are not reparsed. Timeline: `timeline.txt`.

## Steps

1. Chunks before exported (`export_chunks.sh` → `chunks_before.jsonl`, 640 rows = `chunk_num`).
2. Backups `*_20261109_pre_rc128` (`backup_pre_rc128.sh`): MySQL dump, snapshots of the tenant text, doc-meta and
   music vision collections; server and local size and sha256 equal for all three.
3. Admission round 0 (17:08, `admit.sh`, `run 1, delete true`): all 7 FAILED, "canonical transport: invalid result".
   Cause: recording the vendored change rewrote `manifest.json`; the ingestor computes the manifest sha256 once per
   process (`fork_document.go:67-77`) and refused results carrying the new digest. Reproduced by running
   `canonical.py` on Liberman range 0-12 (valid JSON, new `manifest_sha256`). Fix: recreate api, ingestor and
   admin. The 7 documents were purged at task start and stayed empty until round 1.
4. Round 1 (17:21-18:01): 7/7 COMPLETED, 681 chunks. Comparison found split words in letter-spaced captions
   ("Ш опен", "З а к аз"): the word-space threshold used the line's mean glyph advance. Fix `0b75f3e2e` (page-level
   reference, pin `test_tracked_caption_keeps_its_words_whole`, mutant M29 killed); containers recreated again.
5. Round 2 (18:09-18:48): 7/7 COMPLETED, 681 chunks (`chunks_after.jsonl`; round 1 in `chunks_after_r1.jsonl`).
6. Smoke 4/4 (TCM 9.7 s, Psychology 3.8 s, music 1.4 s, 30 chunks each; TCM reranked 21.7 s, top 0.996); app logs
   50 min: `byte drift|traceback|panic` 0, `error` 0.

## Before / after (round 2)

| Doc | Chunks | Cyrillic letters | Umlauts | Isolated letters |
|---|---|---|---|---|
| 2da6d50f Feinberg (DE) | 7 → 7 | – | 0 → 115 | 0 → 0 |
| 73315c2e (RU) | 21 → 26 | 25,244 → 25,244 | – | 1 → 2 |
| 945666b1 (RU) | 22 → 25 | 23,651 → 23,676 | – | 2 → 1 |
| 989757ea (RU) | 187 → 199 | 107,440 → 108,017 | – | 11 → 7 |
| a609de79 nmz (DE) | 15 → 16 | – | 56 → 196 | 0 → 0 |
| ab7cd5ee (RU) | 67 → 67 | 63,678 → 61,882 | – | 6 → 7 |
| ffd71d1b Liberman (RU) | 321 → 341 | 209,352 → 202,748 | – | 26 → 83 |

- German: the old parse dropped umlauts and glued words ("Fernsehgesprachen",
  "ermoglichtes,problematischeFragenzuerorternund…"); the new one keeps both.
- Russian: body text is equal or better ("Всёэто" → "Всё это", "е" → "ё" in "её", "ещё"). The character drop is the
  vision model's figure descriptions of the sheet-music images ("The image displays a segment of sheet music…",
  73 in Liberman, partly in Russian: "содержит", "нотами"). The earlier parse ran with a real vision model; the lab now
  runs `chat_model: stub` (P5), so the reparse wrote none. Restoring them needs a parse with a real vision model.
- Remaining isolated letters (Liberman 83, about 0.04 % of its letters): line-break hyphens and heavily letter-spaced
  justified lines ("случайнос\xad т и", "клавиату\xad р е"), music-notation glyphs, and the cover's vertical spine
  title (stacked upright letters, design gap G5; the old OCR read it as "ПЕ d0中 Ы EKPET"). Same mechanism as the old
  non-English path (26). Gap G7: a line-relative letter-spacing signal would remove them.

## Suite after the deploy

Full sidecar unittest suite in the lab image (one container per module): 35/36 modules OK, including
`test_pdf_text_layer` (31) and `test_vendor` (22). `test_q1e_window` fails 19 tests with `docker: Permission denied`:
it drives the docker CLI, which the suite container does not have (environmental, same as before RC-128).
