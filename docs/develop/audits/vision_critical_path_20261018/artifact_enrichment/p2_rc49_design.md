# P2 design: RC-49, every EPUB image becomes its own image chunk (2026-11-02)

Input: `p2_rc49_enumeration.md` (§1 drop sites, §5 reach, §7 review r1 amendments), register RC-49.
Operator decision 2026-11-02: **image chunks** — each EPUB image is its own chunk, like a PDF figure; text chunks carry
no picture. Chosen over "keep images on text chunks plus an overflow split".

## Hard facts

- Vendored files are byte-identical to ragflow_p1; this change is a vendored lab change (manifest `lab_change`, L1)
  and the same fork fix for production (the prod-fix session ports it; the register entry carries the steps).
- `vision_sidecar/` is bind-mounted live: the change is made in worktree `/home/jo/rf/ragflow_go-p2epub`.
- An EPUB is one range; canonical captures every stored object (`ObjectCapture`: 2,048 objects, 32 MiB aggregate).
- Measured fix shape (`p2_rc49_reach/per_image.py`, one object per loaded image, encoded as `image2id` does): every lab
  book fits — largest aggregate 12.2 MiB (Accupressure's Potent Points; 101.6 MiB today), largest object 0.27 MiB,
  largest side 1,936 px; objects: World Century 2,036 images (2,018 distinct) against the 2,048 bound (margin 12).
  0 images fail to load or encode on the 29 books.
- Only the EPUB branch reaches `naive.py:1541` (`naive_merge_with_images`); Markdown uses `tokenize_chunks_with_images`
  at `:1532`. The flow parser `_epub` is not reached by lab ingestion.
- Region vision (`task_executor.py` `_region_chunk_candidates`) takes any chunk with `img_id` and `position_int`
  (non-native provenance), so image chunks become one vision unit each under `vision_adaptive_scope`.

## Shape

1. **Parser** (`epub_parser.py` `parse_with_images`): returns the item's text sections exactly as today, plus an
   ordered list of image entries `(anchor_section_index, image, caption)`. The anchor is today's text-order rule
   (`:157-163`: the section containing the text that precedes the image; a leading image anchors to the item's first
   section; an item with no section anchors to the last section before it, or to the next one if the book has none
   before). Every loaded image is kept: **E1** (text-free item), **E2** (128 per item) and **E8** (8 per slot) go away;
   `_stack_images` and `_stack_count` are deleted. `caption` = the tag's `alt`, else `title`, else the text of the
   enclosing `<figure>`'s `<figcaption>`, else the item's `<title>`, else the image file name — never empty.
2. **naive.py EPUB branch**: text sections are split into runs at image anchors (a text chunk never spans an image);
   each run goes through `naive_merge` (text only, the dataset's delimiter and chunk size); all text chunks go through
   one `tokenize_chunks` call (positions `[[ii]*5]` as today for image-free EPUBs). Images go through the PDF figure
   path `tokenize_table` as `((image, [caption]), poss)`, giving `doc_type_kwd = "image"` chunks; `poss` = the
   anchor text chunk's pseudo-position `[[ii]*5]`, so an image sorts with the text it follows and shares its
   pseudo-page. `section_images` / `naive_merge_with_images` / `tokenize_chunks_with_images` are no longer used by EPUB.
3. **`image2id`** (`base64_image.py:80`, **I1**/F7): convert every mode JPEG cannot save (anything but `1`, `L`, `RGB`,
   `CMYK`) to RGB, not only `RGBA`/`P`. Shared with every image producer (PDF figures, DOCX, Markdown): the change only
   turns today's encode failure into a stored image.
4. **Drop reporting** (E3–E7, the only drops left: empty `src`, not found, unreadable, single image > 32 MiB):
   the parse callback gets one message after parsing, `"N of M images not stored: <reason> xK, …"`, so production's
   `progress_msg` shows it. 0 on the 29 books. The lab has no channel for a completed parse's message (F13): recorded
   as a lab gap in the ledger, not solved here (it needs a canonical result field — a wire change, its own slice).

Removed bounds and why they are not replaced: E2/E8 existed to keep the stacked canvas small; with no stacking a slot
cannot grow. The single-image byte bound E6 stays only as the lab's transport bound (gateway 32 MiB per object, fails
the range with `object_limit`, now visible with P1's message) — the parser no longer skips silently. The 2,048-object
lab bound is a transport bound of one canonical call; World Century sits 12 under it (named in the ledger).

## Not in scope

- `naive_merge_with_images` / `tokenize_chunks_with_images` empty-text guards (M1/M2/T1/T2, F1): EPUB no longer
  reaches them; Markdown keeps its image syntax as text. If EPUB was their only caller of `naive_merge_with_images`,
  the function is dead in the fork after this change — reported to the prod-fix session, not deleted in the vendored
  copy (keeps the vendored diff to the fix).
- V1 (`_load_region_vision_units` skips an image whose `id2image` is None): a storage read failure, not an EPUB drop;
  register note only.
- F9 (references the regex never sees: SVG spine items, `srcset`/`data-src`, `<object>`, CSS) — register note; the
  reach is unmeasured and a broader extractor is a separate change.
- Re-parse of the lab EPUBs: P5 (the TCM switch) re-parses them; Psychology EPUBs on request.

## Cells and pins (one pin per cell; each mutation-checked)

| # | Input | Expect | Mutant that must fail it |
|---|---|---|---|
| C1 | item with text + 1 image | 1 text chunk + 1 image chunk, caption = alt | image attached to text again |
| C2 | text-free plate item with 1 image (E1) | image chunk anchored to the previous section; caption from alt/title/file name | restore `if not item_sections: continue` |
| C3 | item with 130 images (E2) | 130 image chunks | restore the 128 cap |
| C4 | 9 images in one slot (E8) | 9 image chunks, no stacked canvas | restore stacking / the 8 cap |
| C5 | leading image before any text in the book | image chunk with the first text chunk's position | anchor -1 / dropped |
| C6 | caption fallbacks: alt; title; figcaption; item title; file name | each non-empty, in that order | empty caption → `tokenize_table` drops it |
| C7 | text split at an image anchor | no text chunk spans the image; order text, image, text by `page_num_int`/`top_int` | merge across anchors |
| C8 | missing image reference | not stored; callback message "1 of 2 images not stored: not found x1" | message removed |
| C9 | `LA` and `I;16` chunk images through `image2id` | stored JPEG, no exception | restore `("RGBA","P")` only |
| C10 | image-free EPUB | chunks and positions identical to today | any change in the text path |
| C11 | Markdown with images (`naive.py:1532`) | unchanged | n/a (guard that EPUB work did not touch it) |
| C12 | lab canonical run of a generated EPUB with 3 images, vision off | 3 image chunks with `img_id`, 3 captured objects | — |
| C13 | lab canonical/index run with `vision_adaptive_scope` | one region vision unit per image chunk | — |

Plus the reach re-run (`per_image.py` + a new `post_fix.py` that runs the patched naive branch on the 29 books):
images stored = images loaded on every book, aggregate < 32 MiB, objects ≤ 2,048, 0 encode failures.

## Verification

Vendored unit tests touched (named files only, lab image), host pytest on named sidecar files, pyright on the touched
files, `vendor_tool.py verify` with the `lab_change` record, the lab-runtime suite (34 modules), mutation log. No Go
change. Deploy is a merge (bind mount); then a live parse of one image-heavy TCM EPUB on a throwaway dataset (Potent
Points: 419 images) checks objects stored, image chunks, and the log scan.
