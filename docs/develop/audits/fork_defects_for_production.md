# Fork defects found by the Go lab, for the production fork

The lab never changes `/home/jo/rf/ragflow_p1` (repository boundary). Defects found in the
vendored fork code are listed here for a production session to fix in the fork. Each entry names
the vendored file at fork commit `3ce39fb67`, the mechanism, the lab evidence and what the lab
does at its own boundary.

The seven fork defects named in the 2026-10-05 session were handed to a production session in
conversation and are not repeated here.

## F-D6-1 — Docling `PARTIAL_SUCCESS` is indexed as a complete parse (2026-10-06)

- **Where:** `deepdoc/parser/docling_parser.py`.
  - `_convert_local_with_retries` (~537–575) and the convert call (~1489) return the
    `ConversionResult`.
  - ~1499 takes `conv_res.document` without reading `conv_res.status` or `conv_res.errors`.
- **Effect:** when Docling cannot convert some pages, it returns `PARTIAL_SUCCESS` with only the
  converted pages. The cause can be memory pressure (`std::bad_alloc` in preprocess) or "pipeline
  terminated early". The fork chunks and indexes that partial document, and the task ends
  COMPLETED with the rest of the document silently missing.
- **Lab evidence:** see the Gate D6 record `go_applier_20261003/d6-real-server-evidence.md`.
  - Dividing the Sky, 38 pages: pages 1–5 indexed, 33 lost, status COMPLETED.
  - The lab's trigger was its own address-space limit, now removed. Production has no such
    limit, so the trigger there is real memory pressure, which is rarer but possible.
- **Fix in the fork:** after the convert, fail the task on any status other than SUCCESS, naming
  the failed pages from `conv_res.errors`. A retry with a smaller page range is an option, but
  never a silent partial index.
- **Lab boundary:** canonical mode turns a non-SUCCESS conversion into a failed range
  (`docling_partial`).

## F-D6-2 — DeepDOC decides "English" from an unseeded random sample (2026-10-06)

- **Where:** `deepdoc/parser/pdf_parser.py`.
  - ~1692: a per-page `is_english` comes from `random.choices` over the page's characters.
  - ~1762: when no page has characters, `is_english` comes from `random.choices` over 30 boxes.
  - Also `rag/nlp/__init__.py` `random_choices` (~363), which `rag/app/book.py` uses for the
    contents-table language check.
- **Effect:** the same PDF parsed twice can be classified differently. The language decision
  drives word spacing, so the text gains or loses single spaces, and chunk ids, image ids and
  `source_blocks_json` change with it. Re-parsing a document changes its chunk ids even when
  nothing else changed.
- **Lab evidence:** Gate D6 record `go_applier_20261003/d6-real-server-evidence.md`.
  - Two recordings of the same DeepDOC run differed: every content difference was one to five
    whitespace characters (`d6_evidence/deepdoc-variance.md`).
  - With `PYTHONHASHSEED=0` they still differed. With `random.seed(0)` in the sidecar one pair
    was identical apart from creation times. The `is_english` sampling is the consistent
    explanation; no other unseeded `random` call is on the DeepDOC path.
  - Seeding does not remove all variance: a rarer source remains, not threading alone
    (`d6_evidence/deepdoc-variance-experiments.md`).
- **Fix in the fork:** decide the language from a deterministic sample (for example every n-th
  character, or a seed derived from the document), or from all characters.
- **Lab boundary:** the sidecar seeds `random` with 0 in `isolate()`, which fixes one outcome the
  fork can produce. Exact lab-versus-production DeepDOC comparisons stay limited by production's
  own variance.
