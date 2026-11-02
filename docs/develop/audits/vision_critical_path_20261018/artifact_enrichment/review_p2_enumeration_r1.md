# Review r1: P2 RC-49 enumeration and register RC-49 Solution (2026-11-02)

Reviewer: codex gpt-6.1-sol (profile: default)
F7-F13 added in-model; each verified against the vendored code / host Pillow 11.1 probe (lab image Pillow version
not checked). Codex output: /tmp/ragflow-go-codex-review-p2.out.
Scope: `p2_rc49_enumeration.md`, `p2_rc49_reach/{measure.py,reach.jsonl,reach_table.txt}` (commit 1de83c711),
`production_bug_register.md` RC-49 (lines 1556-1585). Read-only; no pytest; Codex left the tree unchanged.

## Impact checked

CodeGraph is initialized (`codegraph callers`, run from /home/jo/rf/ragflow_go); Codex also ran `impact`/`callees`.

| Symbol | Tool | Callers / reach |
|---|---|---|
| `parse_with_images` | CodeGraph + grep (alias) | 3 tests in `vendor/test/unit_test/deepdoc/test_epub_images.py`; production `naive.py:1439` via the `EpubParser` alias (`deepdoc/parser/__init__.py:18`, grep). |
| `EpubParser` alias | grep | `naive.py:47,1439`; `rag/flow/parser/parser.py:1415,1421` (`__call__`, text only). |
| `naive_merge_with_images` | CodeGraph | `naive.chunk:1541`; tests in `test_naive_merge.py`; audit scripts `epub_parse_check.py`, `measure.py`. |
| `tokenize_chunks_with_images` | CodeGraph | `naive.chunk:1532` (Markdown branch), `:1542` (non-Markdown branch). |
| `split_with_pattern` | CodeGraph | `tokenize_chunks:1015`, `tokenize_chunks_with_positions:1050`, `doc_tokenize_chunks_with_images:1072`, `tokenize_chunks_with_images:1095`. |
| `image2id` | CodeGraph | `chunk_service.upload_to_minio:264,268` (lab canonical path), `task_executor.upload_to_minio:1906,1910`, `build_vision_points:1573`, `artifact_enrichment._stitch_group_display:1483`, `pdf_chunk_metadata.restore_pdf_text_previews:328`, tests. |

`section_images` writers in `naive.chunk` (grep of assignments): `:1186` init, Markdown `:1370/:1402`, EPUB `:1441/:1449`,
`:1538`. DOCX returns at `:1252`. So only EPUB reaches `:1541` (answers §2's open question). The canonical
build is `ChunkService.build_chunks` (`canonical_bootstrap.py` `load_chunk_service`), not `DataflowService`, so the
flow parser `_epub` is not reached by lab fork-profile ingestion (answers §1/§6.6).

## Findings

| # | Severity | File:Line | Issue | Fix to the document | Status |
|---|---|---|---|---|---|
| F1 | High | register:1576-1578 | Step 4 guards `naive.py` and `tokenize_chunks_with_images` but not `naive_merge_with_images` between them: a kept empty/delimiter-only section yields no paragraph at `nlp/__init__.py:2195-2196` (and `:2161-2162` custom), so the image is still lost. The register's "Where" ("when it is the last section") is stale: the current `_merge_paragraph_groups` path loses it at any position. Whitespace-only text (`" "`) passes M1 and is then dropped at T1. | Add merge preservation to step 4; correct the "last section" wording; pins for empty, whitespace-only, delimiter-only image sections under default and custom delimiters, plus a Markdown non-regression pin for the shared tokenizer. | VERIFIED |
| F2 | High | register:1572-1573 | Step 2's "real bounds already exist downstream: decoder pixel limit and `concat_img`" is wrong. `concat_img` (`nlp/__init__.py:2227-2271`) and `_stack_images` (`epub_parser.py:179-189`) grow canvases without bound; the pixel limit only applies to decoded source images. The lab adds an aggregate 32 MiB `ObjectCapture` bound per range (`canonical.py:248-249`), and an EPUB is one range. | Make the lab transport bounds (Python 32 MiB aggregate, 2,048 objects, `MAX_OUTPUT` 64 MiB, Go `MaxTotalObjectBytes` 64 MiB and `maxResult` 64 MiB, `internal/ingestion/forkrun/sidecar.go:33-49`) a stated prerequisite of step 2, and distinguish "fail with a reason" from "silently drop". | VERIFIED |
| F3 | Medium | measure.py:94; enumeration:99-103 | The JPEG estimate converts every non-RGB image to RGB; `image2id` (`base64_image.py:80-92`) converts only `RGBA`/`P` and saves `L`/`CMYK` as is (Codex probe: grayscale 457 B stored vs 821 B estimated). "3 of 21 TCM EPUBs would fail" is therefore an estimate; Quantum (35.6 MiB) is 11 % over and Emotional Healing (31.4 MiB) 2 % under, both within the error. | Reuse `image2id`'s encoder (call `image2id` with a capturing put) and re-run; until then say "estimated to exceed". Note the margin. | VERIFIED (direction per book unmeasured) |
| F4 | Low | enumeration §1; `nlp/__init__.py:2257-2260` | `concat_img` returns `img1` when `tobytes()` match, without comparing size/mode: two different images with equal raw bytes (e.g. uniform spacers of equal area, different shape) collapse to one. Identical repeated images are a benign dedupe. | List as a reconstruction drop site (rare); §6 should say when dedupe is allowed. | VERIFIED (Codex executed the body; reach on lab books unmeasured) |
| F5 | Low | measure.py:62; enumeration:25 | E2 counts loaded images (`item_image_count` increments after a successful load, `epub_parser.py:153-156`, stack-skipped ones included); measure counts references. Equal here because load failures are 0, and per-book `stack_drop` equals the logged `stack_cap` count for all 29 books (checked from reach.jsonl), so E3/E5 (unlogged) are also 0. | Correct E2's condition; note the remainder check as the evidence for E3/E5 = 0. | VERIFIED |
| F6 | Medium | enumeration §1 (missing); `task_executor.py:866-868`, `base64_image.py:178-184` | Vision-unit loss: `_load_region_vision_units` `continue`s when `id2image` returns None (empty blob, decode error, ordinary exception). In the lab gateway refusals raise `SideEffectDenied` (BaseException, `canonical_index.py:305-306`) and escape, but transport exceptions and decode failures are swallowed. | Add as V1 (vision unit lost, chunk image kept). | VERIFIED |
| F7 | High | enumeration §1 (missing); `base64_image.py:80-99`, `chunk_service.py:264` | Encode failure is a book-level failure site: an EPUB image in mode `LA`, `PA`, `I`, `I;16` that is neither stacked in its slot (`_stack_images` builds an RGB canvas) nor merged with another image in its chunk (`concat_img` pastes onto `Image.new("RGB")`) reaches `image2id` unchanged (`open_image_for_processing` returns a PIL input as is, `lazy_image.py:121-122`) and `img.save(JPEG)` raises OSError ("cannot write mode LA as JPEG", host Pillow probe) → `encode_image` returns None → `image2id` fail-closed `RuntimeError` → the whole EPUB parse fails (lab and production). measure.py's blanket RGB conversion hides this, so §5 cannot say it is 0 on the lab books. | Add site S1 (encode refusal, book fails); measure it by encoding exactly as `image2id` does; step 2/§6 must decide conversion vs. failure. | VERIFIED (code + probe); reach unmeasured |
| F8 | High | register step 2; enumeration §6.3 | JPEG cannot exceed 65,500 px per side (host probe: a 10×70,000 RGB save raises OSError). Stacks (`_stack_images`) plus chunk-level `concat_img` already grow vertically; removing `_MAX_STACK_PER_SLOT` makes a tall canvas reachable, which fails `image2id` fail-closed and kills the whole book. | Name the 65,500 px limit in step 2 and §6.3 as a hard downstream bound; the "split a slot into several image chunks" alternative becomes a requirement, not an option. Add a pin. | VERIFIED (probe); reach unmeasured |
| F9 | Medium | enumeration §1 (missing); `epub_parser.py:280-283`, `:38-43` | Images never seen by the parser: spine items whose media type is not XHTML/HTML (e.g. an `image/svg+xml` cover/plate spine item) are skipped; `<img>` with an unquoted `src`, only `srcset`/`data-src`, `<object data>`, CSS `background-image` do not match `_IMG_REF_RE`. measure.py walks the same spine and regex, so `refs` (6,269) undercounts by an unknown amount. | Add as E0 (unseen references) with "not measured"; count manifest image items vs. referenced images in measure.py to bound it. | VERIFIED (code); reach unmeasured |
| F10 | Medium | enumeration §5 ("objects = stored chunk images") | A section's image rides every paragraph of that section (`nlp/__init__.py:2197`); when the paragraphs land in different chunks the same image is stored once per chunk. reach.jsonl shows objects > attached on 5 books (e.g. 319 attached → 352 objects). With a child delimiter (`split_with_pattern` deep-copies `d` incl. `image`, `nlp/__init__.py:455-461`) each child chunk stores its own copy. This multiplies bytes against the 32 MiB aggregate. `sum_jpeg` already counts per merged chunk, so the §5 MiB figures include these duplicates (do not add them again). | State the duplication in §5 and §3; add it to §6.1 (store once per section vs. per chunk). | VERIFIED |
| F11 | Low | register step 4 | Keeping an empty-text chunk with an image as `doc_type_kwd="image"` sends empty `content_with_weight` to the text embedder (`embedding_utils.py:132`) and BM25; whether every provider accepts an empty input is unverified. Step 1's fallback text already gives such chunks text. | Prefer "every image section carries fallback text" over empty-text image chunks, or state the embedding behaviour with a pin. | PLAUSIBLE |
| F12 | Low | register step 1 ("reaches ... vision encoding"); enumeration hard facts | EPUB image chunks become vision units only under `vision_adaptive_scope` (`task_executor.py:1060-1077`); Psychology has it unset, so its stored EPUB images are never vision-encoded. Not a drop of the stored image, but step 1's claim is conditional. | Qualify step 1; list as a §6 question (enable adaptive scope on Psychology or not). | VERIFIED |
| F13 | Medium | register step 3; enumeration §6.5 | Step 3 (report drops via the parse callback message) is sound in production but has no channel in the lab: canonical `progress` (`canonical.py:338-343`) keeps only negative progress and discards every other message; index mode's `ProgressRecorder` likewise records only failures (`canonical_index.py:411-428`). A non-failing drop report would vanish. After steps 1/2/4 the remaining "not attached" cases are E0 (F9), E3-E7 and V1 (F6). | State in step 3 that the lab needs a result field or ingestion event for a non-terminal report (answer §6.5 in the design), with a pin that the report reaches the document. | VERIFIED |

## Verified clean

- §1 line numbers E1-E8, N1, M1, M2, T1, T2 match the code; E3-E7 = 0 on the 29 books (remainder check, F5).
- §2: only EPUB reaches `naive.py:1541`; `tokenize_chunks_with_images` is shared with Markdown (`:1532`).
- §3/§5 mechanism: canonical mode installs `ObjectCapture` as `STORAGE_IMPL` (`canonical_bootstrap.py:390`), and chunk images go `_prepare_docs_and_upload → image2id → capture.put`, so the aggregate 32 MiB applies to EPUB chunk images. Vision-on adds no canonical objects for EPUB: region units reuse the chunk `img_id` (`task_executor.py:1583-1584`); index-mode puts go through the gateway with only a per-object bound.
- `_merge_paragraph_groups` assigns every paragraph to a group; `tokenize()` does not touch `d["image"]`.
- Flow parser `_epub` is not reached by the canonical build.
- reach.jsonl totals reconcile with §5 (6,269 / 93 / 525 / 534 / 5,117).

## Tests touched

None (documentation review). No pytest run; Pillow probes ran on the host with `python3 -B -I` outside the repository.

## Verdict

SHIP WITH FIXES: fix F1, F2, F7, F8, F13 in the register Solution and §1/§6 before the design; correct F3's wording; add
F6, F9, F10 to the enumeration. F4, F5, F11, F12 are small document corrections.
