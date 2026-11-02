# Review r2: P2 RC-49 design (`p2_rc49_design.md` @ 319c217b5)

Reviewer: codex gpt-6-astra (profile: default), findings verified and extended by the Claude reviewer agent.
Tier: complex. Round 2 (final). Codex left the tree unchanged (`git status --short` checked). Codex's own CodeGraph
impact table (explore/node/callers/impact on every symbol below) agrees with the one here; it notes the graph misses the
`EpubParser` alias at `naive.py:1439`.

## Impact checked (Claude reviewer, CodeGraph CLI from /home/jo/rf/ragflow_go)

| Symbol | Callers found |
|---|---|
| `RAGFlowHtmlParser.parser_txt` | `epub_parser.py` via `__call__`, `rag/app/email.py:96`, html_parser unit tests. The design leaves html_parser unchanged (markers are injected by the EPUB parser), so email/HTML callers are unaffected. |
| `merge_block_text`, `chunk_block` | `parser_txt` only (plus unit tests) |
| `tokenize_chunks_with_positions` | `naive.py:1349` (Excel) only today; EPUB becomes the second caller |
| `append_context2table_image4pdf` | `naive.py:1303` (PDF), `figure_parser.py:144`, mineru test |
| `image2id` | 16 callers incl. chunk upload `task_executor.py:1906` (default `fail_closed=True`) |

Probe (lab image `ragflow-go-lab-app:local`, `/ragflow/.venv/bin/python -B`, html_parser loaded by file, token counter
stubbed to whitespace words; scratch script only): inject `<p>MARK</p>` for each `<img>`/`<image>`, then `parser_txt`:

| Input | Sections |
|---|---|
| `<p>Before the <img/> after words.</p>` | `['Before the\nM0\nafter words.']` |
| `<body>loose text <img/> more loose</body>` | `['loose text\nM0 more loose']` (marker shares a line with loose text) |
| `<p>Intro</p><table>..<td><img/></td>..</table><p>Outro</p>` | `['Intro\nOutro', '<table><tr><td><p>M0</p></td><td>cell</td></tr></table>']` |
| `<ul><li>one <img/></li><li>two</li></ul>` | `['one\nM0\ntwo']` |
| `<figure><img/><figcaption>Cap</figcaption></figure><p>Next</p>` | `['M0\nCap\nNext']` |
| `<p>See <a><span><img/></span></a> here</p>` | `['See\nM0\nhere']` |
| `<div><svg><image href/></svg></div><p>After</p>` | `['M0\nAfter']` |
| `<h2>Title <img/> tail</h2>` | `['## Title\nM0\n## tail\nx']` |
| two consecutive images | `['A\nM0\nM1\nB']` |
| image-free item, `parser_txt(src) == parser_txt(str(BeautifulSoup(src,"html.parser")))` | True (entities, CDATA, `<br/>`, `&nbsp;`, `<pre>`) |

Codex probes (host `python3 -B`, extracted functions; its Docker probe was denied) confirmed: `(k,k,k,k,k)` and
`[[ii]*5]` give identical positions when `k == ii`; both tokenizers apply child delimiters the same way; the positioned
tokenizer only lacks source-block handling, which EPUB string chunks never use.

## Findings

| # | Sev | Where | Issue | Fix | Status |
|---|---|---|---|---|---|
| R2-1 | High | design :26-31; `html_parser.py:133-141`, `:73-74` | An image inside a `<table>` keeps its marker inside the table's HTML string. `read_text_recursively` returns the whole table as one item without walking it, and `parser_txt` appends tables after the item's prose. Probe: `['Intro\nOutro', '<table>..<td><p>M0</p></td>..</table>']`. If the sections are split at the marker, the image moves to the end of the item and the table splits into two broken HTML text chunks (`<table><tr><td><p>` / `</p></td>..`). If they are not split, the marker leaks into the table chunk. Reach is unmeasured: `per_image.py` does not count images that have a table ancestor. | In the DOM pass, put the marker paragraph for an image with `find_parent("table")` just before the table element, so the table string has no marker. The image then follows the prose before the table. Placing it at the table, which goes to the item end, is pre-existing behaviour. Add a cell for an image in a table cell: no marker characters in the table chunk, and the order is prose, image, then table. `post_fix.py` counts images inside tables per book. | VERIFIED (code + 2 probes) |
| R2-2 | Medium | design :43-44, :51-52 (C16); `nlp/__init__.py:1537-1600` | `append_context2table_image4pdf` fits only if the emitted text chunks are passed as `(text, "", [(k,0,0,0,0)])`, so that `page_bucket[k]` exists. Its upper and lower walks stop at the first page that has no text. In a run of images, only the first image gets context from above and only the last gets context from below. The images in between get none. Codex probe: text(0), img(1), img(2), text(3) gives `Before+cap1` and `cap2+After`. This is the Psychology case without vision that F5 was about. | Specify an EPUB context walk over the ordered text entries that skips image entries. Reuse the helper's sentence-split loop and `image_context_size`. Leave the PDF helper unchanged. Add a run of 3 images to C16. | VERIFIED (code + probe) |
| R2-3 | Medium | design :41-44 (r5 fallback) | Duplicate-text crowding: every image without a caption takes the whole preceding text entry as its text. A plate run of N such images therefore gives N image chunks whose text matches the preceding text chunk exactly. Each has its own pseudo-page, so the `doc::page` collapse no longer removes them. A query that matches that passage can return up to N+1 chunks with the same text, which crowd other evidence out of the top-k. | Give the full fallback text to the first image of a run only. Give the others the caption or the bounded R2-2 context. Alternatively, dedup by `content_with_weight` before ranking, scoped to EPUB image chunks. Treat `alt` equal to the `src` basename as absent. `post_fix.py` reports per book the share of images without a caption and the longest run of them. | VERIFIED (mechanism); impact PLAUSIBLE (caption coverage unmeasured) |
| R2-4 | Medium | design :53-57; `base64_image.py:80-95`; `task_executor.py:1906`; `epub_parser.py:174-183` | `image2id` is fail-closed at chunk upload. Today multi-image slots are protected because `_stack_images` converts them to RGB, and E1/E2/E8 drop many images before upload. After the change, every loaded image is uploaded in its own mode. One image that cannot be encoded fails the whole book: a 0x0 image, or a mode outside the design's list such as `La`, `RGBa`, `LAB`, `HSV`. On the 29 lab books this happens 0 times (`per_image.py` encode_fail 0). | Add a final fallback in `image2id`. Any mode JPEG cannot save, other than the six preserved modes, goes through `convert("RGB")`, so the bytes of every image stored today stay identical. In the parser, count a 0x0 image as a drop reason ("empty image"), not as a failure of the book. Pin one exotic mode and one 0x0 image. | VERIFIED (code); reach 0 on lab |
| R2-5 | Medium | design :53-57 (r8) | The F8 fold is partial. `LA`/`PA` raise today, so they have no byte-identity constraint. The design still routes them through the lossy RGBA-to-RGB path. Codex pixel probe: transparent black `(0,0)` and opaque black `(0,255)` both become RGB black, so line art disappears. | Composite `LA`/`PA` onto white. Leave `RGBA`/`P` unchanged, with the register note kept. C10 checks pixels, not only that the encode succeeds. | VERIFIED (Codex Pillow probe); lab reach 0 |
| R2-6 | Medium | design :28-31 | Decoded memory is unmeasured. The parser keeps every loaded PIL image of the book (`image.load()`) in the entry list until tokenizing and upload. Today E1, E2 and E8 cap the count and stacking merges images. The reach run measured encoded JPEG bytes only (`per_image.py`): 12.2 MiB at most, and 2,036 images for World Century. Decoded pixels are several times larger. | `post_fix.py` reports the peak decoded bytes per book, Σ w·h·bands, and compares it with the ingestor's memory limit. If the margin is thin, keep the raw archive bytes and decode at upload. | PLAUSIBLE |
| R2-7 | Low | design :28-31; `html_parser.py:209-214`, `:271-280`, `:68` | Marker integrity edges. (a) Loose text after a marker joins the marker's block (`'loose text\nM0 more loose'`), so the split must work on substrings, not on lines. (b) The marker counts toward the `chunk_block` budget, and an oversized atom that contains the marker is cut into character windows (Codex, budget 1). With real budgets this is practically unreachable. (c) An image outside `<body>` (`root = soup.body or soup`) gets a marker that never comes back, so the image is lost silently. (d) PUA characters occur in real CJK and TCM text. | Wrap the marker in spaces so it is always its own atom. Split on the exact `delim+digits+delim` pattern, using a nonce for each parse. Report an orphan marker as a drop reason. Add a global pin: no chunk's `content_with_weight` or `content_ltks` contains the delimiters, measured with the real lab `rag_tokenizer` (both probes stubbed or skipped it). | VERIFIED (a, c; b by Codex probe); d PLAUSIBLE |
| R2-8 | Low | design :45-47 (C8 vs C12) | `split_with_pattern` copies the parent's positions into every child chunk. With a child delimiter, siblings share `k`, so C8's "unique 1..n" cannot hold together with C12's "identical to today". The shared `k` is pre-existing behaviour. Separately, `k` must be 0-based (`add_positions` adds 1; `test_canonical.py:1017`, `:1019` check `position_int == [[p, p-1, ...]]`) and must advance only for emitted chunks. | Narrow C8 to "unique per parent chunk; children share their parent's `k` as today". State that `k` is 0-based and advances per emitted chunk. | VERIFIED (Codex probe + code) |
| R2-9 | Low | design :26-31, C12 | The design does not specify the decoding path. `__call__` decodes bytes with `decode_text`, but after BeautifulSoup the parser holds a str. `BeautifulSoup(bytes)` sniffs the encoding itself and may decode differently, for example a GBK XML declaration. The round trip `str(soup)` matched in the probe (entities, CDATA, `<br/>`, `&nbsp;`, `<pre>`), but that is one sample. | Call `decode_text(html_bytes)` first, run `BeautifulSoup(str, "html.parser")`, then call `parser_txt(str(soup))`. Skip the rewrite for items without `<img>`/`<image>`, so C12 holds by construction. Pin an image-free item inside a book with images. | VERIFIED (code); mismatch not shown |
| R2-10 | Low | design :28-31 | An inline image splits its sentence and its heading. `<p>Before the <img/> after</p>` becomes `Before the` \| image \| `after`, and `<h2>Title <img/> tail</h2>` becomes `## Title` \| image \| `## tail`, a false second heading. Books that set rare glyphs or icons as inline images get many short text runs. | Move markers out of `h1-h6` to just after the heading. `post_fix.py` reports inline images per book: images that have text siblings in the same block. Then decide from that count. "Every image is its own chunk" stays as decided. | VERIFIED (probe); reach unmeasured |
| R2-11 | Low | design :71-73 (Verification) | The retained reach scripts `per_image.py` and `measure.py` import `ep._IMG_REF_RE`, which the design deletes. The drop WARNING ("N of M images not stored") does not match the post-deploy log scan `byte drift\|traceback\|panic`. The new EPUB branch has to keep `_normalize_section_text_for_rtl_presentation_forms` (EPUB branch `naive.py:1447`) for text entries. | Mark the two scripts as frozen pre-fix artifacts. Add the WARNING prefix to the deploy log scan. Name the RTL normalization in Shape 2. | VERIFIED |

Round-1 folds: [r1]/[r3] resolved for chunks without children (R2-8 covers children). [r2] is partial (R2-1, R2-7, R2-10).
[r4] resolved, as long as the markers survive (R2-7c). [r5] resolved except context runs and duplicates (R2-2, R2-3).
[r6] resolved as far as a log line goes (R2-11). [r7], [r9], [r10], [r11] resolved. [r8] partial (R2-5; R2-4 is new).

## Verified clean

- Markers survive as their own block in lists, `<figure>`, inline `<a>`/`<span>`, SVG `<image>` under body, consecutive
  images, and `<div>`. html_parser itself is unchanged, so the HTML and email callers are unaffected.
- With the same `k`, the `tokenize_chunks_with_positions` positions and child handling equal those of `tokenize_chunks` for string chunks.
- `tokenize_table` with `[""]` keeps the image chunk. Distinct ordinals remove the F1 collision of `doc::page` keys.

## Remaining risks

| Risk | Regression / pre-existing | Blocks implementation |
|---|---|---|
| Images in tables (R2-1) | regression (new mechanism) | yes (design amendment) |
| Context across image runs (R2-2) | regression against F5's intent | yes (specify the walk) |
| Duplicate fallback text (R2-3) | regression | yes (choose the rule); measure the reach |
| Fail-closed encode on any image (R2-4) | new exposure of a pre-existing contract | no if the fallback lands with the slice; reach 0 |
| LA/PA alpha (R2-5) | new output path | no (cheap; fold it in) |
| Decoded memory (R2-6) | regression risk | no; must be measured before deploy |
| Marker edges / PUA (R2-7), C8 wording (R2-8), decode (R2-9), inline splits (R2-10) | new | no; fold them in as pins or wording |
| RGBA/P alpha loss, table reordering, completed-parse channel (F13), V1, unseen reference types, 2,048 object bound | pre-existing | no (register and ledger notes as listed) |

## Verdict

SHIP WITH FIXES. The operator's shape holds. Amend R2-1, R2-2 and R2-3 in the design before code. Fold R2-4 through
R2-11 in as stated rules and pins. The design does not need a third review round. The implementer's diff review checks
the amendments.
