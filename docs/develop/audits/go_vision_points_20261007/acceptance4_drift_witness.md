# Gate V acceptance 4, drift witness: production O2 vs the lab DeepDOC run (pages 97-108) - 2026-10-07

Verdict: **PAGE UNITS EQUAL, REGION/TEXT DIFFERENCES ATTRIBUTED, CUDA-vs-CPU SPLADE ELIMINATED AS A CAUSE.**
Read-only on production (Qdrant scroll over HTTP, MinIO `get_object`/`stat_object`, MySQL SELECT) and on the lab (the existing
`deepdoc/lab-final/export`). No Jina call, no writes outside the scratchpad and this file. Not committed.

- Production: document `a01897d88c2011f183980f225967c07d`, KB `44a6b4348c2011f183980f225967c07d`, collection
  `ragflow_18ae692a25c011f0b40b0242ac140007_44a6b4348c2011f183980f225967c07d_vision`, code revision `b086aeef2` (refactored executor,
  `prod-index-revision.md`), config `prod-oracle-config.md` (DeepDOC, vision on, dpi 144, `vision_quantization` int8, SPLADE v3 distilbert).
- Lab: dataset `17ba796baf8645e88ee2798c1a63ae2d`, document `f21f833aaaa64f7493c4270622afe256` (same PDF bytes, sha256 `b932e06e...7d1b`),
  `acceptance3_o2_deepdoc.md`, binary b261b0749.
- Scratch: `.../scratchpad/a4/` (`run.sh` = read-only python in the lab image on `rf_ragflow-network`; `dump.py`, `fetch.py`, `cmp_pages.py`,
  `cmp_pl.py`, `cmp_reg2.py`, `cmp_txt.py`, `splade_cpu.py`, `cmp_splade.py`; extracts in `a4/out/`). The MinIO credential file used for the read
  was removed afterwards; no credential is recorded here.

## Method

```
a4/run.sh /scratch/a4/dump.py      # scroll doc_id=O2, page_num_int 96..109, with_vector=true: 32 vision + 19 text points (neighbour-task points at pages 96/109 excluded below)
a4/run.sh /scratch/a4/fetch.py     # MinIO bucket `ragflow`, key `<kb_id>/<unit id>` for every img_id: 32/32 objects read
python3 a4/cmp_pages.py            # page units: JPEG bytes, decoded size, dense/late vectors
python3 a4/cmp_reg2.py             # region units matched by box proximity: boxes, text, image bytes, vectors
a4/run.sh /scratch/a4/dump.py ...  # (the lab side is read from deepdoc/lab-final/export, not re-exported)
docker run --network none ... splade_cpu.py   # SPLADE on CPU (lab image, offline, OMP_NUM_THREADS=2) over production's own sparse inputs
```
Quantization check: the production collection's `quantization_config` is `scalar{int8, always_ram}` with `on_disk` multivectors. Qdrant scroll with
`with_vector` returned the original float32 vectors (24 of 24 compared page vectors are bit-equal to the lab's unquantized floats), so int8 affects
only the search copy, not the stored vectors compared here.

## 1. Page units (layout-independent): EQUAL

All 12 page units (pages 97-108) match on every check. Each production page has 1 `vision_page` point; the lab has the same 12.

| Page | prod/lab JPEG bytes | sha256 (12) | decoded WxH (RGB JPEG) | dense (32x128) | late (tokens x128) |
|---|---|---|---|---|---|
| 97 | 108689 = 108689, **equal** | 3d3c2ea1a5ab | 700x1119 | exact | 746, exact |
| 98 | 124360 = 124360, **equal** | 1e8f25773b85 | 692x1151 | exact | 746, exact |
| 99 | 120226 = 120226, **equal** | f556a1d0c480 | 700x1124 | exact | 746, exact |
| 100 | 128058 = 128058, **equal** | 9c440662a117 | 690x1156 | exact | 746, exact |
| 101 | 120402 = 120402, **equal** | ceb56c8d3049 | 700x1125 | exact | 746, exact |
| 102 | 129766 = 129766, **equal** | 00c9a988746e | 690x1159 | exact | 746, exact |
| 103 | 115441 = 115441, **equal** | b03805d1654a | 704x1119 | exact | 725, exact |
| 104 | 122027 = 122027, **equal** | 122b7159602f | 696x1151 | exact | 746, exact |
| 105 | 118288 = 118288, **equal** | 6dc8eeb1739f | 704x1119 | exact | 725, exact |
| 106 | 119848 = 119848, **equal** | c71dfc2b381a | 700x1141 | exact | 746, exact |
| 107 | 127193 = 127193, **equal** | 9f99e67cfeee | 700x1128 | exact | 746, exact |
| 108 | 109834 = 109834, **equal** | 6f97ad508de5 | 696x1149 | exact | 746, exact |

Consequences, by class:
- Render library/version, DPI (144) and autocrop settings: **no difference** (bytes identical, so also the JPEG encoder and quality). Nothing to attribute.
- Runtime/model difference (Jina v4 on production's `jina-hf-runtime`, same runtime both sides; production `vision_batch_size` 1, lab 8; model row
  `max_tokens` 4096 vs 32768): **no effect on page vectors** (exact), consistent with `runtime-calibration.md`.
- Upright landscape encoding (fork commit `900149481`, 2026-09-19, after `b086aeef2`): **not exercised**. All 12 pages are portrait (width < height);
  this class is neither confirmed nor excluded by this range. A landscape page would be needed.
- Page unit ids: production page ids equal `xxh64("vision::<doc_id>::<page>")` for 14 of 14 page points, the lab's 27 of 27 unit ids (12 page +
  15 region) equal the fork formulas with the lab doc id, production's 18 of 18 region ids equal `xxh64("vision::<doc_id>::region::<chunk id>")`.
  The id formulas are unchanged between `b086aeef2` and the vendored fork. The ids themselves differ across systems because `doc_id` differs.

## 2. Page-unit sparse and text

Page-unit `content_with_weight` is the join of the chunk texts touching the page, so it follows the parse. It is equal on none of the 12 pages.

| Page | text chars prod/lab | sparse nnz prod/lab | index Jaccard | value corr on common | dominant cause |
|---|---|---|---|---|---|
| 97 | 3443/2899 | 372/339 | 0.526 | 0.825 | prod figure description (VLM) leads the page text |
| 98 | 5788/5244 | 372/339 | 0.526 | 0.825 | same first 512 SPLADE tokens as p97 (shared leading chunk) |
| 99 | 4732/4736 | 398/401 | 0.862 | 0.982 | OCR character variance (e.g. one-character differences) |
| 100 | 2387/2391 | 467/480 | 0.832 | 0.969 | OCR variance |
| 101 | 2825/2828 | 488/498 | 0.758 | 0.926 | OCR variance |
| 102 | 5722/5460 | 455/519 | 0.214 | 0.585 | different chunk partition / chunk order |
| 103 | 5413/5418 | 348/508 | 0.299 | 0.657 | chunk partition |
| 104 | 4888/5162 | 440/504 | 0.151 | 0.566 | chunk partition |
| 105 | 3589/2375 | 528/504 | 0.301 | 0.648 | production figure chunk + description absent in lab |
| 106 | 5987/4610 | 546/494 | 0.337 | 0.667 | figure descriptions |
| 107 | 5431/4569 | 647/506 | 0.210 | 0.519 | figure descriptions / partition |
| 108 | 3600/2312 | 615/613 | 0.295 | 0.692 | figure descriptions |

**SPLADE CUDA vs CPU is not a cause.** The lab's CPU SPLADE (`SentenceTransformersSparseModel("naver/splade-v3-distilbert")`, lab image, offline,
`OMP_NUM_THREADS=2`, `CUDA_VISIBLE_DEVICES=`) was run over production's own sparse inputs (`docnm_kwd` + "\n" + `content_with_weight`, the fork's
`combine_sparse_text([task["name"], content])`) for all 27 production vision points of the range, and over the lab's own 27:
- production inputs on CPU vs production's stored (CUDA) sparse vectors: 27 of 27 identical, index Jaccard 1.0, value correlation 1.0, **maximum
  absolute value difference 0.0**;
- lab inputs on CPU vs the lab's stored vectors: 27 of 27 identical (sanity).
So production's CUDA SPLADE output is bit-identical to CPU on these inputs, and every sparse difference above is an input-text difference. A second
input difference is the document name: production `docnm_kwd` carries a folder prefix (`history_/<file name>`), the lab's does not; the fork prepends the
name to every sparse input, so even equal chunk text would give different sparse vectors until the names match (class: dataset/document naming,
not port).

## 3. Region units

Counts (production points with first page 97-108 vs the lab's):

| Kind | Production | Lab |
|---|---|---|
| `vision_page` / scope `page` | 12 | 12 |
| `image` / scope `region` | 15 | 15 |
| structural units (`::` in `vision_region_chunk_id_kwd`, caption/formula) | 0 | 0 |
| `vision_scope_kwd` `group`, `caption`, `table`, `formula` kinds | 0 | 0 |

Region units per first page (production / lab): 97 2/2, 98 1/1, 99 1/1, 100 0/0, 101 1/1, 102 2/2, 103 1/1, **104 1/2, 105 1/0**, 106 2/2, 107 2/2, 108 1/1.
Text points (first page 97-108): 15 / 15, document type `image` 6 / 6, same payload keys except production-only `sparse_recreated_bool=True`,
`sparse_space_int=4294967296` (all 15; fork commit `3ce39fb67`, inv-169, 2026-10-01, a post-index rewrite of stored text sparse vectors, not an
ingestion difference).

Region matching by box proximity (15 of 15 matched). `eq` = JPEG bytes equal; late = token count prod/lab; late cos = per-token cosine min/mean for
equal token counts:

| prod first box [page,l,r,t,b] | lab first box | #boxes prod/lab | image prod WxH vs lab | bytes eq | dense | late tokens / cos | text char ratio |
|---|---|---|---|---|---|---|---|
| [97,31,290,161,299] | same | 2/2 | 841x472 vs 837x470 | no | differs | 521/521, min -0.04 mean 0.68 | 0.63 (prod figure description) |
| [97,93,230,20,30] | [97,94,229,21,29] | 9/11 | 845x1745 vs 841x1721 | no | differs | 752/752, min -0.11 mean 0.78 | 0.982 |
| [98,40,321,437,462] | [98,41,320,438,461] | 8/10 | 864x2142 vs 840x2141 | no | differs | 742/759 | 0.994 |
| [99,21,301,480,500] | [99,22,300,481,499] | 8/10 | 851x2040 vs 842x2014 | no | differs | 725/725, min -0.12 mean 0.71 | 0.996 |
| [101,43,277,25,35] | [101,44,276,26,34] | 8/11 | 852x2229 vs 844x2278 | no | differs | 759/731 | 0.989 |
| [102,36,324,183,258] | [102,36,323,184,257] | 7/6 | 864x2189 vs 859x2153 | no | differs | 759/742 | 0.996 |
| [102,147,169,507,519] | same | 2/2 | 837x155 vs 834x152 | no | differs | 191/161 | 0.665 |
| [103,18,297,299,310] | [103,19,297,300,310] | 7/8 | 864x2305 vs 851x2461 | no | differs | 731/763 | 0.947 |
| [104,42,324,369,429] | [104,43,324,431,501] | 9/12 | 850x2150 vs 841x2314 | no | differs | 759/731 | 0.876 |
| [105,29,289,117,313] | [104,148,169,510,522] | 1/2 | 777x585 vs 831x88 | no | differs | 599/101 | 0.113 (different chunk) |
| [106,52,201,182,226] | same | 1/1 | 446x134 | **yes** | **exact** | 91/91, cos 1.0000 | 0.071 (prod description) |
| [106,212,331,166,262] | [106,52,202,253,269] | 14/14 | 855x2389 vs 844x2107 | no | differs | 747/742 | 0.94 |
| [107,19,299,303,339] | [107,20,298,304,339] | 6/8 | 879x1788 vs 867x1831 | no | differs | 752/771 | 0.985 |
| [107,82,238,228,515] | same | 1/1 | 469x860 vs 470x861 | no | differs | 538/538, min -0.14 mean 0.87 | 0.10 (prod description) |
| [108,48,326,113,315] | same | 1/1 | 834x606 | **yes** | **exact** | 671/671, cos 1.0000 | 0.058 (prod description) |

Reading: where the stored crop bytes are equal (2 of 15: the pages 106 and 108 figures), the vision vectors are bit-equal even though the text
differs, so the image path (crop, JPEG, Jina) is equal; where they differ, the crop box differs by a pixel or more or the chunk's box set differs,
and the vector differences follow the image. Late vectors with the same token count but cosine near 0 (97/31, 107/82) are different pixels, not a
runtime difference: the image sizes differ by 1-4 px (the stored `position_int` is integer-rounded while the crop uses float boxes).

Differences by class (not gated):
- **Layout variance (F-D6-2)**: DeepDOC box/OCR jitter: boxes differ by +-1 px, character-level OCR differences, chunk partitions that differ at
  pages 104/105 (the lab has a footer-number chunk at page 104 [148,169,510,522], production a figure chunk at page 105 [29,289,117,313]; production's
  footer-number chunk is at page 102 in both). This accounts for the region count shifting 104 1/2 and 105 1/0 and for every non-equal crop.
- **Figure description (VLM) / `llm_id`**: 5 of the 15 production region texts (97/31, 105/29, 106/52, 107/82, 108/48) begin with a model-written
  figure description; the lab's range has none (the lab config carries no `llm_id`; `figure_description` is a refused stage, plan v3 and
  `acceptance3_o2_docling.md` line 81). It changes region and page text and so the sparse input; it does not change the crop or its vectors. The
  production-only figure chunk at 105 cannot be separated from layout variance without a second lab parse: UNRESOLVED between these two causes.
- **Fork commits after `b086aeef2`**, visible in the payload field sets: production lacks `source_pdf_sha256`, `source_region_provenance`,
  `vision_context_only_b` (page and region), and `artifact_boundary_json`, `artifact_label`, `artifact_relation`, `artifact_relation_ver`,
  `display_img_id`, `display_position_int` (region); the lab has no production-only vision payload field. Others on the commit list (native-prose
  page dropping, `navigation_kind_kwd`, new chunk ids `51c788c8d`, upright landscape `900149481`) are not observable in this range: no
  `navigation_kind_kwd` on either side, no landscape page, and chunk ids cannot be compared across different doc ids (the first-chunk ids differ by
  construction).
- **max_tokens 4096 vs 32768** and `vision_batch_size` 1 vs 8: no observable effect (page and equal-crop vectors are exact).
- **SPLADE CUDA vs CPU**: none (section 2); index Jaccard/correlation between production and lab sparse vectors measures the text differences only
  (matched region pairs: text ratio >= 0.98 gives Jaccard 0.76-0.87, correlation 0.93-0.99; the five production figure-description chunks give
Jaccard 0.17-0.51, correlation 0.71-0.87; the remaining partition-shifted pairs 0.60-0.64, 0.82-0.84).
- **Production-only text-point fields** `sparse_recreated_bool`, `sparse_space_int`: later maintenance rewrite (inv-169), not ingestion.

UNRESOLVED: none of the page-unit checks; the sub-pixel crop differences (e.g. 107/82, same integer box, 1 px different crop) are attributed to
layout variance on the strength of the integer rounding, not separately measured; the page-105 figure chunk (above); the upright-landscape class
(no landscape page in range).
