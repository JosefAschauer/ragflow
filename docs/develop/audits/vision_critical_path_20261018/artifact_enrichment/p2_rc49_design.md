# P2 design: RC-49, every EPUB image becomes its own image chunk (2026-11-02, amended after codex r1)

Input: `p2_rc49_enumeration.md` (§1 drop sites, §5 reach, §7 review r1 amendments), register RC-49, design review
`review_p2_design_r1.md` (SHIP WITH FIXES; F1–F11 verified by the main agent and folded in below — marked [rN]).
Operator decision 2026-11-02: **image chunks** — each EPUB image is its own chunk, like a PDF figure; text chunks carry
no picture. Chosen over "keep images on text chunks plus an overflow split".

## Hard facts

- Vendored files are byte-identical to ragflow_p1; this change is a vendored lab change (manifest `lab_change`, L1)
  and the same fork fix for production (the prod-fix session ports it; the register entry carries the steps).
- `vision_sidecar/` is bind-mounted live: the change is made in worktree `/home/jo/rf/ragflow_go-p2epub`
  (branch `lab/p2-epub-images`, CodeGraph-indexed).
- An EPUB is one range; canonical captures every stored object (`ObjectCapture`: 2,048 objects, 32 MiB aggregate).
- Measured fix shape (`p2_rc49_reach/per_image.py`, one object per loaded image, encoded as `image2id` does): every lab
  book fits — largest aggregate 12.2 MiB (Accupressure's Potent Points; 101.6 MiB today), largest object 0.27 MiB,
  largest side 1,936 px; objects: World Century 2,036 images (2,018 distinct) against the 2,048 bound (margin 12).
  0 images fail to load or encode on the 29 books.
- `RAGFlowHtmlParser.parser_txt` merges blocks into chunk-sized sections (`chunk_block`, `html_parser.py:294-317`)
  before the EPUB parser sees them [r2]: a section-index anchor cannot keep an image out of a text chunk.
- Retrieval collapses text candidates by `doc::page` (`rag/nlp/search.py:219-234`, `_page_key`); the chat path runs
  with `prefer_vision_regions=False` (`dialog_service.py:1269`, `:1575`) [r1]. EPUB text chunks today each have their
  own pseudo-page (`tokenize_chunks` `[[ii]*5]`); `test_canonical.py:1018-1019` pins unique pseudo-pages 1..n [r3].
- Only the EPUB branch reaches `naive.py:1541` (`naive_merge_with_images`). The flow parser `_epub` is not reached.
- Region vision (`task_executor.py` `_region_chunk_candidates`) takes any chunk with `img_id` and `position_int`, so
  image chunks become one vision unit each under `vision_adaptive_scope` (TCM on, Psychology unset).
- `tokenize_table` accepts `((img, [caption]), poss)` and gives `doc_type_kwd = "image"` chunks; chunk ids include the
  ordinal (`chunk_identity.py`), so equal captions do not collide.

## Shape

1. **Parser: one reading-order stream** (`epub_parser.py` `parse_with_images`). Per spine item, BeautifulSoup finds
   every `<img>` and SVG `<image>` in document order; each is replaced by its own paragraph holding a unique marker
   (Unicode private-use delimiters around the image's ordinal, never present in source text), and its caption is
   recorded: `alt`, else `title`, else the enclosing `<figure>`'s `<figcaption>` text, else empty. The modified item
   goes through `RAGFlowHtmlParser` exactly as today; the returned sections are split at the markers [r2]. Output: an
   ordered list of entries, each either `("text", section)` or `("image", image, caption)`. A text-free item, a
   leading image and an image-only book need no anchor [r4]. Every loaded image is kept: **E1**, **E2**, **E8** go
   away, and with them `_stack_images`, `_stack_count`, `_IMG_REF_RE`, `_MAX_IMAGES_PER_ITEM`, `_MAX_STACK_PER_SLOT`.
   **E6** (32 MiB per image) is removed too: production has no such bound, and in the lab the transport bound fails the
   range visibly with `object_limit` [r10]. Images that cannot be stored (E3 empty `src`, E4 not found, E5, E7
   unreadable) are counted by reason.
2. **naive.py EPUB branch**: consecutive text entries form a run; each run goes through `naive_merge` (the dataset's
   delimiter and chunk size), so a text chunk never spans an image. **One reading-order ordinal `k` across text and
   image chunks** [r1, r3]: text chunks go through `tokenize_chunks_with_positions` with `(k, k, k, k, k)`
   (`rag/nlp/__init__.py:1036`); each image goes through `tokenize_table` as `((image, [text]), [[k]*5])`. Every chunk
   keeps its own pseudo-page (as today), the order is text, image, text, and `test_canonical.py:1018` stays green.
   `section_images` / `naive_merge_with_images` / `tokenize_chunks_with_images` are no longer used by EPUB.
3. **Image chunk text** [r5]: the caption when present, else the nearest text entry before the image in reading order
   (the whole parsed section, a structural unit — no token cut), else the nearest after it. Never the file name or the
   item title. With the dataset's `image_context_size` > 0, the surrounding text is appended as PDF figures get it
   (`append_context2table_image4pdf` semantics) — the implementer reuses that helper or states why it does not fit.
   An image-only book with no caption keeps an empty text: `tokenize_table` keeps `[""]` [r9]; reported as below.
4. **`image2id`** (`base64_image.py:80`, I1, [r8]): today's conversions stay byte-identical (`RGBA`/`P` →
   `convert("RGB")`; `1`, `L`, `RGB`, `RGBX`, `CMYK`, `YCbCr` saved as is). Modes that raise today are converted:
   `LA`/`PA` → via `RGBA` like today's `RGBA`; 16-bit and 32-bit (`I;16*`, `I`, `F`) → scaled to 8-bit `L`. No change
   for any image that is stored today (shared with PDF/DOCX/Markdown producers). The lossy alpha handling of today's
   `RGBA` path (transparent pixels keep their underlying colour) is pre-existing: register note, not changed here.
5. **Drop reporting** (E3–E7 and captionless image-only cases): the parse callback gets one message after parsing,
   `"N of M images not stored: <reason> xK, …"`, so production's `progress_msg` shows it, and the parser logs one
   WARNING with the same text. The lab has no channel for a completed parse's message (F13 / [r6]): recorded in the
   ledger as a lab gap with its reach (0 on the 29 books), solved by a later result-field slice (wire change).

## Not in scope

- `naive_merge_with_images` / `tokenize_chunks_with_images` empty-text guards (M1/M2/T1/T2): EPUB no longer reaches
  them; their only remaining naive caller path (`naive.py:1541`) becomes unreachable — reported to the prod-fix session,
  not deleted in the vendored copy.
- V1 (`_load_region_vision_units` skips an image whose `id2image` is None): register note; C13 asserts one unit per
  image chunk, so a V1 skip fails the pin.
- F9 (references the parser never sees: non-XHTML spine items such as an SVG cover, CSS backgrounds, `<object>`):
  register note; BeautifulSoup now also finds unquoted `src`. `srcset`/`data-src`-only images stay unseen.
- The 2,048-object lab bound (World Century margin 12; EPUBs added later are unmeasured) [r7]: ledger note.
- Re-parse of the lab EPUBs: P5 re-parses TCM; Psychology on request.
- Pillow in the lab venv is 12.2.0 while `vendor/pyproject.toml:207` pins `>=12.3.0`: unrelated, ledger note.

## Cells and pins (one pin per cell; each mutation-checked)

| # | Input | Expect | Mutant that must fail it |
|---|---|---|---|
| C1 | item with text + 1 image with `alt` | text, image, text entries; image chunk text = alt; `doc_type_kwd` image | image attached to a text chunk |
| C2 | text-free plate item with 1 image (E1) | image chunk in order after the previous item's text | skip items without sections |
| C3 | item with 130 images (E2) | 130 image chunks | a 128 cap |
| C4 | 9 images in one paragraph gap (E8) | 9 image chunks, no stacked canvas | stacking / an 8 cap |
| C5 | image-only book, images without caption | image chunks kept, empty text, reported in the callback message | drop when no text |
| C6 | caption sources: alt; title; figcaption; none (→ preceding section; → following section) | each as listed; never file name or item title | swap the fallback order / file name fallback |
| C7 | image inside a long paragraph run (one `chunk_block` section around it) | text before and after are separate chunks; order text, image, text by `page_num_int` | split only at section boundaries |
| C8 | ordinals | `page_num_int` 1..n unique across text and image chunks; `test_canonical.py:1018` green | image reuses its anchor's ordinal |
| C9 | missing reference + unreadable image + empty `src` | not stored; callback "3 of 5 images not stored: not found x1, unreadable x1, empty src x1"; WARNING logged | message removed |
| C10 | `LA`, `PA`, `I;16`, `I`, `F` images through `image2id` | stored JPEG, no exception | restore the RGBA/P-only conversion |
| C11 | `RGBA`, `P`, `L`, `RGB`, `CMYK` images through `image2id` | bytes identical to today | any change in those paths |
| C12 | image-free EPUB | chunks, text and positions identical to today | any change in the text path |
| C13 | Markdown with images (`naive.py:1532`) | unchanged | — (guard) |
| C14 | lab canonical run of `epub_bytes(images=3)`, vision off | 3 image chunks with `img_id`, 3 captured objects | — |
| C15 | lab canonical + index run with `vision_adaptive_scope`, real parse output | one region vision unit per image chunk | — (also catches V1) |
| C16 | `image_context_size` > 0 | image chunk text = caption + context, as for PDF figures | context ignored |

Plus the reach re-run (`p2_rc49_reach/post_fix.py`, the patched branch on the 29 books): images stored = images loaded
on every book, aggregate < 32 MiB, objects ≤ 2,048, chunks ≤ 10,000 [r11], 0 encode failures; text chunk count before
and after per book (the run split adds boundaries at images).

## Verification

Vendored unit tests touched (named files only, lab image), host pytest on named sidecar files, pyright on the touched
files, `vendor_tool.py verify` with the `lab_change` record, the lab-runtime suite (34 modules, incl.
`test_canonical.py:1018`), the mutation log. No Go change. Deploy is a merge (bind mount, 0 active ingestion); then a
live parse of Accupressure's Potent Points (419 images) on a throwaway dataset with vision on: objects stored, image
chunks, region units, retrieval of one figure by its caption, log scan.

## Amendments after codex review r2 (`review_p2_design_r2.md`, SHIP WITH FIXES; binding for the implementation)

These rules override the Shape and Cells above where they differ. Review cap reached (2 rounds); the diff review
checks them.

- **R2-1 images inside a table:** `html_parser` returns a table as one HTML string appended after the item's prose
  (`html_parser.py:73-74`, `:133-141`). The marker for an image inside a `<table>` goes immediately **before the
  table element**, not inside it; the table HTML stays intact (the image tag stays in it). The image chunk therefore
  sorts before the item's tables, which are appended after the prose as today (pre-existing reorder, unchanged).
  Cell C17: an image in a table cell → one image chunk, the table chunk is valid HTML and contains no marker.
- **R2-2 context:** `append_context2table_image4pdf` stops at pages without text. For EPUB, context (when
  `image_context_size` > 0) is collected by walking **text entries only** before and after the image, with the same
  token budget semantics. C16 uses a run of 3 images; each gets context.
- **R2-3 captionless runs:** in a run of consecutive images without caption, only the **first** image takes the
  preceding text section as its text; the others keep the empty text (retrievable through vision only, reported in the
  count of captionless images). An `alt` or `title` equal to the image's file name (or its stem) counts as absent.
  `post_fix.py` reports caption coverage per book (alt/title/figcaption/preceding/empty).
  Amended by P2b (`p2b_crowding_design.md` r4, section 3): where the effective EPUB vision gate is on (derived key
  `epub_vision_indexes`), no captionless image takes the preceding section; the fallback above stays for the off case.
- **R2-4 encode safety:** the parser excludes zero-size images (reason "empty image", reported). `image2id` gets a final
  fallback: if the JPEG save still raises after the mode rules, retry once with `convert("RGB")`; only then fail as
  today.
- **R2-5:** `LA`/`PA` are composited onto white (new modes only; today's `RGBA`/`P` path stays byte-identical, C11).
- **R2-6:** `post_fix.py` reports the peak RSS of the parse per book (all images decoded); the design accepts the
  result only if the largest book stays well below the canonical worker's memory bound — the implementer states that
  bound and the numbers.
- **R2-7 markers:** each parse uses a random nonce in the marker (not a fixed private-use string), the split is by
  substring (loose text may share the marker's line), and every image tag the soup finds outside the parsed root
  is counted with reason "outside body". A global pin asserts no chunk text, table HTML or token field contains the
  nonce, with the real tokenizer.
- **R2-8:** with child delimiters, C8's uniqueness holds for parent chunks (children share their parent's position,
  as today).
- **R2-9:** items are decoded with `decode_text` as `RAGFlowHtmlParser.__call__` does; an item without image tags is
  parsed exactly as today (no soup rewrite), so C12 holds by construction.
- **R2-10:** an inline image splits its sentence or heading into text before/after (accepted; C7 documents it).
- **R2-11:** the reach scripts are rewritten against the new parser output (no `_IMG_REF_RE`); the post-deploy log scan
  adds `images not stored`; the RTL normalization (`naive.py:1447`) stays on the text entries.

Remaining risk after r2 — pre-existing, not blocking: `RGBA`/`P` alpha loss; tables sorted after prose; no lab channel
for a completed parse's message (F13); V1; unseen reference types (F9); the 2,048-object bound.
