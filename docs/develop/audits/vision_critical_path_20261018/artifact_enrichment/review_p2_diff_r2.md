# Review r2 (final): P2 RC-49 fix diff `4dfd63590..590a34ed3` (branch `lab/p2-epub-images`)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified and extended in-model (2026-11-02).
Tier: regular. Round 2 of 2 (cap reached). Read-only; no docker, no whole-directory pytest. Codex output:
`/tmp/ragflow-go-codex-review-r2.out`. Tree left clean (`git status --short`: only untracked `.codegraph/`, `.serena/`).

## Impact checked

| Symbol | Tool | Callers / readers found |
|---|---|---|
| `RAGFlowEpubParser._caption` | `codegraph callers` | `parse_with_images` (`epub_parser.py:135`, now in the pre-pass); `p2_rc49_reach/post_fix.py:55` (measure). |
| `RAGFlowEpubParser.parse_with_images` | `codegraph callers` + grep (alias `EpubParser`, missed by CodeGraph) | runtime: `naive.chunk` (`naive.py:1531`) only; tests (`test_epub_images.py`); `post_fix.py`. Flow parser `_epub` uses `__call__`, unaffected. |
| `_epub_chunks` | `codegraph callers` | `naive.chunk` (`naive.py:1532`) only. |
| `_epub_image_context` (signature now `(texts, above, below, size)`) | `codegraph callers` + grep | `_epub_chunks` (`naive.py:202`) only; no other caller to update. |
| table detection `startswith("<table")` | read `html_parser.py` `parser_txt` / `read_text_recursively` | table sections are `html.unescape(str(element))` (always start `<table`), appended after the item's prose by `parser_txt`; `split_table` output also starts `<table`. |

Manifest: sha256 of `epub_parser.py`, `naive.py`, `test_epub_images.py` match the updated `manifest.json` entries.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| R2-1 | Low | `vision_sidecar/vendor/rag/app/naive.py:165`, `:186` | The table test is a string prefix, so a prose section that itself begins with a literal `<table` that BeautifulSoup does not parse as a tag (e.g. `<p>&lt;table is an incomplete HTML start tag.</p>`) is dropped from fallback and context. Scenario: that paragraph, then a captionless image, then another paragraph: the image takes the following paragraph instead of the preceding one (empty text if none follows). A complete `&lt;table&gt;` literal is re-parsed into a real table by `read_text_recursively`, so the residue is incomplete-tag text only; reach in the 29-book corpus is nil by the reach diff (only F3 table cases changed). | Optional: identify tables structurally (e.g. `re.match(r"<table[\s>]", s)` and `s.rstrip().endswith("</table>")`), or carry the section kind from the parser. Record otherwise. | VERIFIED (predicate read; codex probe with the real parser reproduced; I could not rerun it, no bs4 on host) |
| R2-2 | Low | `naive.py:186-196` | Two captionless images separated only by table entries now take the same prose fallback: stream `P, img1, T(table), img2` gives img1 = P and img2 = P (before the fix img2 took T's HTML). `run_first` is true for img2 because its predecessor is a text entry. Not a contract violation (R2-3 limits reuse within consecutive images), but it duplicates the fallback text the r5 crowding risk is about. Reach: at most Western Herbs' 1 changed image; unmeasured whether it is this shape. | Optional: treat an image as non-first when no prose entry was added since the last fallback (`prose_before` unchanged), or record. | VERIFIED (by construction; codex probe reproduced) |
| R2-3 | Low (pin gap) | `naive.py:193-195`; `test_epub_images.py:155` | The implementer's symmetric F4 extra (`below += 1` when the fallback takes the following entry) has no pin: the only leading-image pin (`test_c6_a_leading_...`) runs without `image_context_size`, so a mutant dropping `below += 1` (text `"Following section.Following section."`) survives. | Add the C6 leading-image case with `image_context_size=64`, expect `"Following section."` + the next prose only; log its mutant. | VERIFIED (read; mutant reasoned, not run) |

No finding against F1, F2, F4 closure.

## Fix closure (r1 F1-F6)

- **F1 closed.** Captions of all in-body tags are computed in a pre-pass before any marker is inserted (`epub_parser.py:128-135`); markers replacing tags inside a figcaption cannot reach a caption. Pin `test_f1_...` asserts captions `First, Caption, Caption` and no marker char in any chunk field; operator observed MF1 red.
- **F2 closed.** `_caption` filters only `alt`/`title` against the file name/stem; the figcaption is returned whitespace-folded (`:178-190`). New C6 case pins it (MF2 red).
- **F3 closed** for real tables (`prose` filter at `:165`, `prose_before` at `:186`); pin covers with and without context (MF3 red). Residue: R2-1, R2-2.
- **F4 closed.** Indices checked: preceding branch `text = prose[prose_before-1]`, `above = prose_before-1`, lower from `prose_before` (no repeat); following branch `text = prose[0]`, `below = 1` (no repeat). Image first in the book: `i == 0` -> `run_first`, `prose_before == 0` -> following branch; no prose at all -> empty text, no IndexError. Pin `test_f4_...` bites for the preceding branch (MF4 red); the following branch is R2-3.
- **F5 closed** as a claim correction in `p2_mutation_log.md` (gap-free ordinals).
- **F6 closed**: 12 GiB `mem_limit` stated with the measured peak (1,985 MiB). Live limit not re-measured by this review.

## Implementer extras judged

- Symmetric F4 (lower walk starts after a following-entry fallback): correct and consistent with the r1 F4 intent; needs the R2-3 pin.
- `_epub_image_context(texts, above, below, size)`: single caller updated; non-fallback images pass `above == below == prose_before`, identical to the old `split` behaviour.
- Acupuncture Physical Medicine 79 images table-HTML -> empty (291 empty, longest run 132): intended consequence of F3 (the old text was raw table HTML with `<img>` tags, duplicating the table chunk). The book has no prose entry, so these images are vision-only; text-only datasets store dead image chunks. This deepens the r1 "in-table images" design risk (R2-1 of the design: images get no cell text) rather than creating a new defect.
- Western Herbs 1 image table HTML -> prose: intended.

## Verified clean

- Pre-pass skips outside-body tags before computing a caption; failed-load tags compute a caption harmlessly.
- `prose` and `prose_before` use the same predicate on the same RTL-normalised stream, so indices align (no off-by-one).
- Text runs for `naive_merge` still include table entries (text chunking unchanged).
- Rebase prompt entry (`go_lab_rebase_prompt.md:130-135`) matches the new behaviour.
- `post_fix_table.txt` rows for the two changed books consistent with the mutation log's reach note (trailing whitespace only, cosmetic).

## Tests touched

`vendor/test/unit_test/deepdoc/test_epub_images.py`: new C6 figcaption-stem case, `test_f1_...`, `test_f3_...`, `test_f4_...`. Not run by this review (vendor conf missing on host); operator ran the vendored EPUB/base64/naive tests in the lab image (89 passed) and observed MF1 red. Gap: R2-3.

## Verdict

**SHIP** (the three Low items may be fixed or recorded; none blocks deploy). Codex's verdict was SHIP WITH FIXES on R2-1; I rate R2-1 as record-or-fix given nil corpus reach.

## Remaining risk

| Risk | Class |
|---|---|
| R2-1 prefix false positive on incomplete-tag `<table` prose | regression (introduced by the P2 fix round, F3) - Low, nil measured reach |
| R2-2 same prose fallback across a table-only gap | regression (introduced by the P2 fix round, F3; before it the image took table HTML, itself an r1 defect) - Low |
| R2-3 unpinned following-entry context branch | regression in test coverage (P2 fix round extra) - Low |
| In-table / table-only books: images with empty text (Acupuncture 291, run 132) | introduced by P2 (design R2-1, accepted), widened by F3 |
| Captionless fallback crowding, inline-glyph splitting (World Century 4x text chunks), Fromm/World Century bound margins | introduced by P2 (design-level, r1 operator items; unchanged by this round) |
| `tokenize_chunks` ordinal gap behaviour difference (F5) | introduced by P2, recorded, harmless |
