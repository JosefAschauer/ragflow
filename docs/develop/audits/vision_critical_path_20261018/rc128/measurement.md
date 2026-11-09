# RC-128 measurement (2026-11-09)

Claim: born-digital pages lose no text layer character, gain no duplicates, and parse faster; hidden or broken
layers still go to OCR. Per sample, the middle 6 pages through `RAGFlowPdfParser.__images__` in the lab image
(`OMP_NUM_THREADS=2`, CPU), boxes read right after `__images__` (before layout drops headers or tables). Truth: the
pages' pdfplumber chars after `_has_color`, clipped to the CropBox, non-space characters as a multiset. Recall and
precision are multiset overlaps of box characters against that truth. Old = main checkout (`bcb4aacb2`), new =
`lab/rc128-text-layer` (`ce4717170`). Script: `measure.py` (scratchpad, session 91d1fd47).

| Sample | Old s | New s | Truth chars | Old recall / precision | New recall / precision | New recognised chars | New page sources |
|---|---|---|---|---|---|---|---|
| doc (fb0d696d, EN) | 35.4 | 8.2 | 13,121 | 0.996 / 0.997 | 1.000 / 1.000 | 0 | visible layer |
| duke (EN) | 35.2 | 5.6 | 12,132 | 0.997 / 0.998 | 1.000 / 1.000 | 0 | visible layer |
| sun (EN) | 47.4 | 10.4 | 19,562 | 0.984 / 0.987 | 1.000 / 1.000 | 0 | visible layer |
| bert (EN) | 19.2 | 5.2 | 7,523 | 0.964 / 0.981 | 1.000 / 1.000 | 0 | visible layer |
| yuan (EN) | 50.2 | 13.3 | 23,015 | 0.995 / 0.996 | 1.000 / 1.000 | 0 | visible layer |
| fromm (DE) | 30.5 | 3.8 | 10,841 | 0.984 / 0.984 | 1.000 / 1.000 | 0 | visible layer |
| riemann (DE) | 30.7 | 3.5 | 13,118 | 0.978 / 0.978 | 1.000 / 1.000 | 0 | visible layer |
| neyg (RU, ABBYY visible text over erased background) | 5.5 | 4.4 | 11,018 | 0.990 / 0.997 | 1.000 / 0.997 | 32 | visible layer |
| stux (EN, CID-garbled layer) | 13.5 | 12.3 | 25,141 | 0.030 / 0.197 | 0.030 / 0.197 | 3,800 | no layer (cleared as garbled), rotated |
| inv (synthetic scan + invisible scrambled layer) | 11.7 | 10.2 | 2,520 | n/a | n/a | 2,520 | rotated |

Reading:
- Born-digital (7 books, EN and DE): every layer character lands in a box, nothing is recognised, 4-9× faster.
- `stux`: the layer is CID garbage (`(cid:15)(cid:23)…`); the existing page garble check clears it and the page is
  OCRed, old and new alike (recall against the garbage layer is meaningless there). Its odd pages are figure pages
  the existing sideways heuristic (`upright_sideways_raster`) rotates; rotation sends them to OCR.
- `inv`: its scrambled layer is an anagram of the scan text, so the multiset metric cannot separate them; both read
  "Scanned line … reads clearly" from the scan. The existing sideways heuristic also rotated this synthetic raster,
  so the hidden-layer rule is pinned by the synthetic fixtures of `test_pdf_text_layer` instead.
- `neyg`: 32 recognised characters come from raster marks with no layer char inside.

Observation (pre-existing, not changed here): `upright_sideways_raster` judges near-empty or synthetic pages
sideways; on a text page that now means OCR instead of the layer (cost: time on such pages).
