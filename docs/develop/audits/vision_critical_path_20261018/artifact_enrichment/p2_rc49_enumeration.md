# P2 enumeration: RC-49, EPUB images dropped on the naive path (2026-11-02)

Deliverable 1 of P2 (`tcm_grouping_plan.md`): every site where an EPUB image is lost, the callers each site reaches,
the lab bounds downstream, the existing tests and the measured reach on the lab's 29 EPUBs. No design or code here.
Register entry: `production_bug_register.md` RC-49 (its "Solution" is the starting point for the design, reviewed with
this enumeration).

## Hard facts

- The three vendored files are byte-identical to ragflow_p1 (`diff -q`): `vendor/deepdoc/parser/epub_parser.py`,
  `vendor/rag/app/naive.py`, `vendor/rag/nlp/__init__.py`. RC-49 is not fixed in the fork (no fork commit names it;
  the prod-fix session fixed RC-46/47/48/50/51/59/61/62 only).
- `vision_sidecar/` is bind-mounted live into the lab app containers; a change goes into its own worktree and reaches
  the lab only at merge.
- An EPUB runs on the fork's single task `(0, 100000000]`: every image of the book lands in one canonical/index call.
- Lab datasets with EPUBs: TCM copy `415b04a6…` (21 EPUBs, chunk 512, delimiter `\n`, no child delimiter, vision on,
  adaptive scope on) and Psychology `119fa2d4…` (8 EPUBs, chunk 512, delimiter `\n`, vision on, adaptive scope unset).
- Chunk images are stored by `rag/utils/base64_image.py` `image2id` as JPEG (Pillow default quality); it converts only `RGBA`/`P` to RGB (`:80`). An encode failure fails the document on a vision-enabled run (`fail_closed`, `:108`) and otherwise drops the image with a log warning (`:115-118`; the same pair for a failed upload at `:126`/`:135`).

## 1. Drop sites (all vendored, all silent to the user)

| # | Site | Condition | Signal |
|---|---|---|---|
| E1 | `epub_parser.py:143-144` | spine item whose HTML yields no section: `continue` before the image loop, every image of the item lost | none |
| E2 | `:150-152` | more than `_MAX_IMAGES_PER_ITEM` = 128 refs in one item: `break` | log warning |
| E3 | `:153-155` via `_load_archive_image` `:194-195` | empty `src` | none |
| E4 | `:205-212` | reference not found in the archive (path and basename both miss) | log warning |
| E5 | `:213-216` | `KeyError` reading the basename match | none |
| E6 | `:217-219` | image bytes > `_MAX_IMAGE_BYTES` = 32 MiB | log warning |
| E7 | `:220-226` | PIL open/load fails | log warning |
| E8 | `:164-167` | slot already stacks `_MAX_STACK_PER_SLOT` = 8 images: `continue` | log warning |
| N1 | `naive.py:1442-1444` | section with empty text dropped with its image | none |
| M1 | `rag/nlp/__init__.py:2195-2196` (default path) | section text is empty or only delimiters: no paragraph, image lost | none |
| M2 | `:2161-2164` (custom-delimiter path) | same for a backquoted custom delimiter | none |
| T1 | `:1087-1088` `tokenize_chunks_with_images` | merged chunk text blank: chunk and image dropped | none |
| T2 | `:442-465` `split_with_pattern` (child delimiter set) | every child segment empty: image dropped | none |

Not losses: missing/empty spine item (no images), text-match miss at `:161` (falls back to the item's first section:
misattribution, not loss), stacking attribute failure `:169-172`.

Other path: `rag/flow/parser/parser.py:1421-1422` (`_epub`, the pipeline/flow parser) calls the legacy
`RAGFlowEpubParser.__call__`, which has no image path at all (text only). The lab runs EPUB only through
`rag/app/naive.py` (fork profile); the flow parser is not reached by the lab's fork-profile ingestion (to confirm in
review).

## 2. Callers (blast radius)

- `parse_with_images`: production caller `naive.py:1439` only (EPUB). Tests: `vendor/test/unit_test/deepdoc/test_epub_images.py`.
- `RAGFlowEpubParser` (`EpubParser` alias, `deepdoc/parser/__init__.py:18`): `naive.py:1439`; `rag/flow/parser/parser.py:1421` (text only).
- `naive_merge_with_images`: `naive.py:1541` only — the non-Markdown branch when `section_images` is set. Which
  parsers set `section_images` there besides EPUB: to confirm in review (Markdown uses its own branch at `:1532`).
- `tokenize_chunks_with_images`: `naive.py:1532` (Markdown with images) and `:1542` (EPUB and any other non-Markdown
  parser that sets `section_images`). **A change here reaches Markdown**, not only EPUB.
- Non-vendor: no caller in `vision_sidecar/*.py`; `nonpdf_ingestion/acceptance/epub_parse_check.py` (audit script).

## 3. Lab bounds downstream (fail the call, never skip an image)

- Python: `canonical.py:24` `MAX_OBJECT_BYTES` 32 MiB (`canonical_index.py:404-405` put_object raises
  `SideEffectDenied("object_limit")`; pinned by `test_put_object_refusal_is_not_swallowed`), `canonical.py:25`
  `MAX_OBJECTS` 2048 (`canonical_index.py:165-166` `BoundaryError("object_keys")`), `MAX_CHUNKS` 10000.
- Go: `forkrun/sidecar.go:49` `MaxObjects` 2048, `MaxTotalObjectBytes` 64 MiB, per-object
  `forkindex.MaxObjectBytes` 32 MiB (`visiongateway.go:20`); `visioncanonical/validate.go:182-203` `ErrLimit`.
- These bound one index call. Because an EPUB is one task, **removing the parser caps (register solution step 2)
  moves an over-bound book from "images silently dropped" to "range fails"** unless the counts in §5 show every lab
  book stays inside the bounds. This is the main design question for P2.

## 4. Existing tests

- `vendor/test/unit_test/deepdoc/test_epub_images.py`: attach-to-preceding, leading image, missing image skipped,
  legacy call unchanged. None covers E1, E2, E8, N1.
- `vendor/test/unit_test/rag/test_naive_merge.py`: image cases (custom delimiter, mismatched lengths → empty, shared
  LazyImage, split, strict cap, empty delimiter). None has an empty-text image section.
- `vendor/test/unit_test/rag/nlp/test_tokenize_chunks.py`: leading-newline cases only.
- Lab: `test_canonical_plan.py` EPUB admission/vision (`:670`, `:685`, `:699`), `test_canonical_index_vision.py`
  `:136`, `:330`, `:342`.

## 5. Measured reach (lab EPUBs, offline)

Method: `p2_rc49_reach/measure.py` (copied beside this file) runs the vendored parser and merge in the lab app image
(`--network none`, sidecar volumes, the bootstrap's isolated `service_conf.yaml`) on the 29 lab EPUBs fetched read-only
from lab MinIO, with the datasets' config (chunk 512, delimiter `\n`, no child delimiter). Per document it counts each
drop site; `objects` = merged chunks that carry an image (= stored chunk images), `sumJPEG` = their JPEG bytes as
`image2id` encodes them exactly as `image2id` does after review r1 F3 (only `RGBA`/`P` converted; re-run `reach.jsonl`), not read back from storage.
Cross-check: "Quantum Acupuncture" gives 45 stack-cap drops computed and 45 logged by the parser.

| Site | Images lost (29 books) | Books hit |
|---|---|---|
| refs (all `<img>`/`<image>` references) | 6,269 | 29 |
| E1 text-free spine item | 93 | 25 |
| E2 128-per-item cap | 525 | 3 (World Century 213, Chinese Physical Exercises 179, Yang Style Taijiquan 133) |
| E8 8-per-slot stack cap | 534 | 17 (max World Century 171, Yang Style 118) |
| E3–E7 load failures | 0 | 0 |
| N1, M1, T1 (empty-text section/chunk) | 0 | 0 (latent on these books) |
| attached after the parser | 5,117 (82 %) | |

So 1,152 of 6,269 images (18 %) are dropped today, all at E1/E2/E8. Mastering Yang Style Taijiquan keeps 48 of 303.
Full per-book table: `p2_rc49_reach/reach_table.txt`.

**Lab bound reach (today's code, before any RC-49 change).** Canonical mode captures every chunk image of the range
(`canonical.py` `ObjectCapture`: `MAX_OBJECTS` 2,048, aggregate `MAX_OBJECT_BYTES` 32 MiB, `object_limit`), and an
EPUB is one range. Estimated stored bytes per book: Accupressure's Potent Points 101.6 MiB, Acupressure (Unbekannt)
39.8 MiB, Quantum Acupuncture 35.6 MiB — **3 of 21 TCM EPUBs would fail a lab re-parse with `object_limit` now**;
Acupressure for Emotional Healing is at 31.4 MiB. Largest single chunk image 5.0 MiB (under the 32 MiB per-object
bound). Most objects: World Century 496 (under 2,048). The Go result check (`validate.go:182-203`, 64 MiB total) and
`MAX_OUTPUT` 64 MiB (base64 inflates by 4/3) sit above the 32 MiB aggregate.

**Production reach.** Production has 110 EPUBs, parsed 2026-05-09..2026-10-09 (read-only). The sampled book
(`116af3f5…`, parsed 2026-05-21) has 57 chunks and 0 `img_id` in production and in the lab copy — parsed before the
image path (2026-07-05), so stored chunks say nothing about RC-49; a re-parse produces the measured drops. Production
has no aggregate object bound; the parser caps are its only bounds.

## 6. Questions for the design (not answered here)

1. Lab aggregate bound vs. the register's "remove the caps" (step 2). Removing E2/E8 adds ~1,059 images to bytes that
   already exceed 32 MiB on 3 books. The design must say what bounds a single-range EPUB in the lab (per-object
   streaming to the gateway instead of capture, a larger aggregate, or failing with the reason) and why that is not
   a hard cap in the core-contract sense.
2. E1 fallback text (register step 1): alt/title/figcaption vs. the item title vs. file name, and whether such a
   section should join the neighbouring text chunk instead of standing alone.
3. E8: a stack of up to N images in one chunk image grows the stored JPEG (max 5 MiB now with ≤ 8); without the cap a
   slot of 20+ images is one tall image. Alternatives: split a slot into several image chunks.
4. N1/M1/T1/T2 are latent on these books; the register wants them guarded. `tokenize_chunks_with_images` is shared
   with Markdown (`naive.py:1532`) — a change there reaches Markdown.
5. Reporting (register step 3): the parse callback message is the channel; since P1 the lab shows the terminal
   message, but a completed parse's progress text is not a terminal failure — where does the drop report land in the
   lab (ingestion event message)?
6. The flow parser (`rag/flow/parser/parser.py:1421`, text-only EPUB) — out of scope if the lab never reaches it.

## 7. Amendments after codex review r1 (`review_p2_enumeration_r1.md`, SHIP WITH FIXES)

All findings verified against the code by the main agent; the reach was re-run with `image2id`'s exact encoding.

- **F1 (§1, register step 4):** M1 drops an empty or delimiter-only section's image at any position, not only the
  last; a whitespace-only section passes M1 and is dropped at T1. Keeping such a section in `naive.py` alone does not
  save its image: the design must cover `naive_merge_with_images` too.
- **F2 (register step 2):** `concat_img` and `_stack_images` grow without bound; "pixel limit + `concat_img`" is not a
  bound. The real bounds today are the lab's (§3) and JPEG's 65,500 px per side (F8).
- **F7 (new site I1):** a chunk image in a mode other than RGB/L/CMYK/1/RGBA/P (e.g. `LA`, `I;16`) that is not stacked
  or merged reaches `image2id` unchanged and the JPEG save raises: the document fails on a vision run, the image is
  dropped otherwise (`base64_image.py:80`, `:108`, `:115-118`). The lab books hold only RGB 2,161, L 167, P 79, 1 2,
  RGBA 2 chunk images: 0 encode failures (latent here).
- **F8 (new site I2):** JPEG refuses a side above 65,500 px. Merging stacks member images vertically, so this is
  close today: tallest chunk image 62,666 px (Accupressure's Potent Points), 56,532 (Acupressure, Unbekannt), 47,842,
  46,420. Removing the 8-per-slot cap or merging more images per chunk crosses it and fails the book (vision run) or
  drops the image. A design that keeps every image needs a split rule for tall stacks, not a bigger stack.
- **F13 (§6.5):** canonical `progress` (`canonical.py:338-343`) keeps only a failure message; a drop report on a
  completed parse has no lab channel. The design needs a result field or an ingestion event.
- **F3:** re-run with exact encoding: the same three books exceed 32 MiB (101.6, 39.8, 35.6 MiB); Emotional Healing
  31.3 MiB; max objects 496; max single object 5.0 MiB. The capture mechanism is confirmed
  (`canonical_bootstrap.py:390` → `ObjectCapture`).
- **F6 (new site V1):** `_load_region_vision_units` skips an image whose `id2image` returns None
  (`task_executor.py:866-868`) — a vision-unit loss downstream of a stored chunk image.
- **F9:** `refs` undercounts: non-XHTML spine items (an SVG cover, `epub_parser.py:280-283`) and references the regex
  does not match (unquoted `src`, `srcset`/`data-src` only, `<object>`, CSS backgrounds) are never seen. Not measured.
- **F10:** a section's image is stored once per chunk it spans (5 books have more objects than attached images, e.g.
  319 → 352); `sumJPEG` includes these copies. A child delimiter would copy it into every child.
- **F12:** EPUB image chunks are vision-encoded only under `vision_adaptive_scope` (TCM on, Psychology unset).
- F4 (`concat_img` merges distinct images with equal raw bytes), F5 (E2 counts loaded images; equal to refs here
  because nothing failed to load), F11 (an empty-text image chunk would embed empty text) — Low, noted for the design.
- Callers settled: only EPUB reaches `naive.py:1541`; the flow parser `_epub` is not reached by lab fork-profile
  ingestion (canonical runs `ChunkService`).
