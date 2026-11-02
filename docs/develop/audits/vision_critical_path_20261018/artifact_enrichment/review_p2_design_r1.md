# Review r1: P2 RC-49 design (`p2_rc49_design.md` @ 832ffcb2e)

Reviewer: codex gpt-6-astra (profile: default), findings verified and extended by the Claude reviewer agent.
Tier: complex. Codex left the tree unchanged (`git status --short` checked). Raw Codex output was kept only in the session scratchpad.

## Impact checked

CodeGraph is initialized (CLI `explore`/`callers`/`impact`/`node`, run by Codex). CodeGraph misses the `EpubParser` alias
(`deepdoc/parser/__init__.py:18`); grep confirmed it. Serena does not index the vendored Python tree.

| Symbol | Callers / readers found |
|---|---|
| `parse_with_images` | `naive.py:1439` (EPUB branch) only; tests `vendor/test/unit_test/deepdoc/test_epub_images.py:58,73,84`; audit scripts `epub_parse_check.py`, `p2_rc49_reach/measure.py` |
| `_stack_images` | `parse_with_images` only |
| `RAGFlowEpubParser` / `EpubParser` | `naive.py:1439`; flow parser `rag/flow/parser/parser.py:1421` (text only, not reached by the lab) |
| `naive_merge` | naive/book/email chunking, token chunker, tests; per-run calls change nothing for other callers |
| `naive_merge_with_images` | `naive.py:1541` only (also in ragflow_p1); `section_images` is set only by EPUB (`:1441`) and Markdown (`:1370`, own branch `:1532`) |
| `tokenize_chunks` / `tokenize_chunks_with_images` | text: all naive paths; with-images: `naive.py:1532` (Markdown), `:1542` (EPUB) |
| `tokenize_table` | naive/manual/QA/book/paper/table; input `((img, rows), poss[, meta])` via `unpack_table_artifact` (`nlp/__init__.py:1102`) |
| `image2id` | both upload paths, vision-point builder, flow parser, PDF preview restore, artifact display stitching (all producers: PDF, DOCX, Markdown, EPUB) |
| `add_positions` | chunk/table tokenizers, artifact metadata, dataflow, navigation backfill, resume/paper/QA |

Consumers of the changed EPUB chunk fields:

| Consumer | Result |
|---|---|
| `search.py:220-234` `_candidate_key`, `:376-386` `_unique_text_candidates` | **position-sensitive**: dedups text hits by `doc::page` unless region-like with `prefer_regions` (F1) |
| `search.py:2994-2998` sort by `page_num_int`, `position_int`, `top_int` | ties under shared positions (F3) |
| `test_canonical.py:1018-1019` | asserts one pseudo-page per chunk, `1..n` (F3) |
| `task_executor.py:615` `_region_chunk_candidates`, `:857` units | keyed by chunk id; region id includes source chunk id; no position uniqueness |
| `chunk_identity.py:23-38` | id hashes text + positions + ordinal: repeated captions/positions do not collide |
| `canonical.py` `ObjectCapture` (:225-252), `canonical_index.py` (:165, :219, :385-406) | parse-side aggregate bound (2,048 / 32 MiB); index side streams per object; `MAX_CHUNKS` 10,000 |
| `canonical_enrich.py`, `artifact_enrichment.py` | grouping needs flow ordinals; EPUB stays ungrouped (no change) |
| `attach_media_context` (`naive.py:1584` commented out), `append_context2table_image4pdf` (`:1302`, PDF only) | EPUB image chunks get no context (F5) |
| TOC thread (`canonical_index.py:823` note) | sorts by page/top; consumes chunk text incl. captions |
| `vision_pipeline.py:3289` (inv 205) | a page-less region is its own stored image: works for image chunks |
| Go `internal/forkquery`, `internal/ingestion/forkrun`, `internal/visioncanonical/validate.go:182-203,318-321` | forward fields; validate checks counts (`MaxChunks`, `MaxObjects`), per-object and total bytes, and that top-level `img_id`/`display_img_id` reference returned objects; no position checks (read by the reviewer) |
| Web EPUB viewer (`web/src/components/document-preview/epub-preview.tsx`) | navigates TOC hrefs; does not read chunk positions |

## Findings

| # | Sev | Where | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | High | design :34-35; `search.py:220-234`, `:376-386`; `dialog_service.py:1269`, `:1575` | An image chunk with its anchor's `[[ii]*5]` has the same `doc::page` candidate key as its anchor text chunk; the main chat retrieval runs with `prefer_vision_regions=False`, so `_unique_text_candidates` keeps only the higher-ranked of the two. Either the image or the anchor prose disappears from the text candidates. The page-key dedup is the fork's page-as-candidate rule and applies to PDFs too; it is NOT the defect. The regression comes from the pseudo-page assignment: today EPUB pseudo-pages are 1:1 with chunks. Fix the assignment, not the dedup. | One ordinal sequence over text and image chunks in reading order (an image gets its own `ii`, right after its anchor). `tokenize_chunks_with_positions` (`nlp/__init__.py:1036`) already takes `(text, pos)` pairs; the image side passes the same ordinal as `poss` to `tokenize_table`, so neither tokenizer has to change. This also fixes F3 and keeps `test_canonical.py:1018` true. If a shared page is wanted for continuation fetches, pin the collapse explicitly. Add a pin: text query hits both the anchor text and the image chunk -> both are ranked. | VERIFIED |
| F2 | High | design :24-31; `html_parser.py:294-317` | `RAGFlowHtmlParser` already merges blocks up to `chunk_token_num` into one section, so an image between two paragraphs sits inside a section. A section-index anchor cannot keep "a text chunk never spans an image" (C7); it only places the image after the ~chunk-sized section that contains its preceding text. Probe: `<p>Before</p><img/><p>After</p>` -> one section `"Before image\nAfter image"`. | Cheapest: `RAGFlowHtmlParser.parser_txt` (`html_parser.py:47-76`) builds `block_txt_list` (`merge_block_text`) before `chunk_block` merges it. Have the EPUB parser anchor images at block granularity, then merge each run of blocks (`chunk_block` or `naive_merge`). Note that tables are appended after an item's text (`:74-75`). Alternatives: carry the image's in-section boundary (ordered text/image events or a character offset, then split there), or drop the claim and pin section granularity ("image follows the section that contains its preceding text"). Add pins for an image between short blocks and an image inside a paragraph. | VERIFIED (Codex probe; code read) |
| F3 | Medium | design :35, :72; `search.py:2994-2998`; `test_canonical.py:1018-1019` | Text and image chunks tie on all three sort keys, so text/image and image/image order after readback is storage order, not reading order. C7 cannot be checked by `page_num_int`/`top_int`. The existing lab test that requires unique pseudo-pages `1..n` fails and is not listed in Verification. | F1's single ordinal sequence. Otherwise a persisted occurrence key used by every ordering path. List `test_canonical.py:1018` in "tests touched". Pin with shuffled readback and several images at one anchor. | VERIFIED |
| F4 | High | design :24-31 (anchor rule) | No anchor exists for an image-only book (every item text-free: `html_parser` returns `[]`), nor when the anchor section produces no emitted text chunk (delimiter-only section dropped by `naive_merge`; whitespace-only chunk skipped by `tokenize_chunks:964-965`). The design does not say what happens; the likely implementation drops or crashes. Also: naive removes empty sections (`naive.py:1443`) before merging, so the parser's raw anchor indices need remapping. | Define image positions independent of surviving text: the reading-order ordinal (F1) handles all of these. Cells: image-only book, delimiter-only anchor section, whitespace-only anchor chunk, empty section removed before the anchor, child delimiter set. | VERIFIED (code read) |
| F5 | Medium | design :33-35; `naive.py:1302-1314`, `:1584-1585` | An image chunk's text is only its caption. PDF figures get surrounding text via `append_context2table_image4pdf` (`image_context_size`); EPUB gets none. Where the caption falls back to the file name, the chunk's text is noise and it is reachable only through vision (TCM: adaptive scope on; Psychology: unset, so no vision unit at all, F12). Today the image rides on the text chunk that explains it; after the change on Psychology it is effectively unretrievable. The item `<title>` fallback is often the book title on every item: many identical image chunks then match title queries and crowd the top-k (PLAUSIBLE, unmeasured). | Build the image chunk text from the caption plus the anchor's neighbouring text, honouring `image_context_size` (the existing knob); do not use the file name or the item title as retrievable text (keep them as metadata if wanted). Pin context propagation into `content_with_weight` and the ranked citation. Measure before/after on one TCM and one Psychology question set. | VERIFIED (code); impact PLAUSIBLE |
| F6 | Medium | design :40-43; `canonical.py:338-343`, `canonical_index.py:422-426` | The drop report for a completed parse never reaches the lab (F13). The design records it as a gap. It is pre-existing for every completed-parse message and 0 images are affected on the 29 books, but "no hiding problems" asks for a visible signal. | At minimum, log the summary at WARNING with a fixed prefix the post-deploy log scan matches, and pin it. The result field/ingestion event can stay its own slice. (Codex rated High; downgraded because it is a pre-existing channel gap with 0 reach.) | VERIFIED |
| F7 | Low | design :45-48; `canonical.py:248` | A book with more than 2,048 images will fail the lab range (`object_limit`, visible), where today it parses with stacked images. All 29 lab books fit (World Century has a margin of 12). An EPUB added to the lab later is unmeasured. | In the ledger, say that the bound has not been measured for EPUBs added later. Optionally record the image counts of the production EPUBs (read-only). | VERIFIED (bound) |
| F8 | Low | design :37-39; probe in `ragflow-go-lab-app:local` | JPEG saves `1`, `L`, `RGB`, `RGBX`, `CMYK`, `YCbCr`. The design leaves out `RGBX` and `YCbCr`, so it would re-encode images that encode fine today. Converting alpha modes to RGB discards alpha and keeps the underlying colour (probe: `LA (255,0)` becomes white, `(0,0)` becomes black). Line art whose transparent pixels carry L=0 therefore becomes a black square (PLAUSIBLE; no real EPUB PNG probed). `RGBA`/`P` already convert this way (`base64_image.py:80`); the design extends it to `LA`/`PA`. `I;16` -> RGB clips at 255. `La` -> RGB raises `ValueError` (not reachable from file decode). | Keep the six modes as they are. Composite alpha modes onto white before RGB. Scale 16-bit/`I`/`F` modes into 8 bits. Pin: preserve the six modes; `LA`/`RGBA` transparent -> white; `I;16`. The blast radius is every producer, so pin one PDF figure and one DOCX image with an unchanged mode. | VERIFIED (mode table, probe in `/ragflow/.venv/bin/python`); black-square effect PLAUSIBLE |
| F9 | Low | design :71 (C6); `nlp/__init__.py:1169` | `tokenize_table` skips an empty `rows` list, not `[""]`: an empty caption gives an image chunk with empty text. It never drops the image. The C6 mutant "empty caption -> dropped" cannot fail. | Assert a non-empty, stripped caption and the exact fallback order directly; cells: absent, empty, whitespace-only `alt`. | VERIFIED |
| F10 | Low | design :40, :46-47 | E6 is listed as a remaining reported drop ("single image > 32 MiB") and also as "the parser no longer skips silently; lab transport bound". The parser bound is on raw archive bytes; the transport bound is on encoded JPEG bytes. | State which one: keep `_MAX_IMAGE_BYTES` in the parser (then it is reported) or remove it (then only the transport bound fails the range). Pin whichever is chosen. | VERIFIED |
| F11 | Low | design :80-81 | The reach re-run does not count chunks. Splitting into runs and adding one chunk per image raises chunk counts toward `MAX_CHUNKS` 10,000 (`canonical.py:26`). | `post_fix.py` reports text/image/total chunks per book against 10,000. | VERIFIED (bound); growth unmeasured |

## Not-in-scope list

- `naive_merge_with_images` / M1/M2/T1/T2: not needed for correctness once EPUB bypasses them. Correct.
- V1 (`task_executor.py:866-868`): a pre-existing silent skip. C13 ("one region unit per image chunk") must check
  that every unit's image was read, or the pin can pass while a unit is missing.
- F13: see F6.
- F9 (unseen references): acceptable as a register note.

## Cells and pins

Missing cells: F2 (image inside a section/paragraph), F4 (image-only book; delimiter-only, whitespace-only and removed
anchor sections; child delimiter), F1 (anchor text and image both ranked), F3 (several images at one anchor, shuffled
readback), F8 (preserved modes, alpha onto white, `I;16`), F5 (context in content). Fix the C6 mutant (F9) and the C7
expectation (F2/F3). C12/C13 can run in the lab suite: `test_canonical.py:45` `epub_bytes(images=N)` exists. C13 has
to feed real canonical parse output into the stubbed vision path, because the existing rows use distinct pages.

## Verified clean

- `tokenize_table` accepts `((image, [caption]), poss)` (len-2 artifact). A one-element `rows` list gives exactly one
  `doc_type_kwd="image"` chunk with `image`, positions and `content_with_weight=caption`.
- Chunk ids include the ordinal (`chunk_identity.py:36-37`), so identical captions or positions do not overwrite each
  other. Region-unit ids include the chunk id.
- `_region_chunk_candidates` accepts EPUB image chunks (img_id + position_int, non-native).
- Index-side vision puts stream per object (`canonical_index.py:385-406`) and do not add to the 2,048 parse capture.
- Only EPUB reaches `naive.py:1541`. The flow parser `_epub` is not in the lab path.

## Other observations (out of scope)

- The lab image venv (`/ragflow/.venv/bin/python`, confirmed via `sys.executable`) runs Pillow 12.2.0 while `vendor/pyproject.toml:207` pins `pillow>=12.3.0,<13`. Codex reports 12.3.0 from
  a different interpreter (probably the host). It does not change the JPEG mode table.

## Verdict

SHIP WITH FIXES. The operator's shape holds. F1, F2, F4 and F5 must be settled in the design before any code: one
reading-order ordinal across text and image chunks fixes F1, F3 and F4 together. F2 needs either a real in-section
boundary or an honest section-granularity contract.
