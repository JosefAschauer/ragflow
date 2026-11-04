# P2b facts pinned before the crowding design (2026-11-03)

Branch `lab/p2-epub-images` at `13638d1e6` (not yet on the rc3 tip `c71bb283b`). Paths are under
`vision_sidecar/vendor/`. Each fact was read from source or queried read-only. None was exercised at runtime.

## Fact 1: collapse survivor rule

- Text loop `rag/nlp/search.py:376-392` (`_unique_text_candidates`) walks `valid_idx`, which is
  `np.argsort(-sim, kind="stable")` filtered by threshold (`search.py:2803-2808`). The first key seen is the
  **best-scoring** chunk under it. Every later chunk under that key is **dropped silently, with no merge**.
- Vision loop `search.py:637-669` (`to_candidates`): first hit per key in backend result order, later ones dropped
  (debug log only).
- Visual-graph neighbour loop `search.py:783-803`: a neighbour whose key is already present is skipped.
- Consequence for shape B: in chat (`prefer_regions=False`) a captionless image chunk and its donor text chunk on
  one pseudo-page leave exactly one survivor. When the image chunk scores higher, the rest of the donor text chunk
  (all of its other sections) is lost from that query.

## Fact 2: region-vision encoding of an empty-text image chunk; EPUB datasets

- `rag/svr/task_executor.py:615-636` (`_region_chunk_candidates`) does not read text. It needs `img_id` and a
  non-empty `position_int`, and it skips `source_region_provenance.kind == "native"` unless `doc_type_kwd` is
  image/figure/table/…
- An EPUB image chunk comes from `tokenize_table` with positions `[ordinal]*5` and `doc_type_kwd = "image"`
  (`rag/app/naive.py` `_epub_chunks`, `rag/nlp/__init__.py` `tokenize_table`). It therefore reaches
  `_load_region_vision_units` (`task_executor.py:857-897`) whatever its text. The region unit copies
  `content_with_weight` (empty under shape A).
- PB-3 (`task_executor.py:2244-2253`): an empty-text chunk is stored without text vectors.
- Prod (read-only SELECT on `rf-mysql-1`): EPUBs live in four datasets: TCM (78), Psychology (28), History (3) and
  TCM Test (1). All have `enable_vision_rag = true`. **No EPUB is in a text-only dataset.** The 29 reach books
  (`p2_rc49_reach/docs.tsv`) sit in TCM and Psychology. Lab dataset rows were not queried separately (the lab DB
  is the migrated copy).

- **Amendment after design review r1 (F1):** `enable_vision_rag` is not the EPUB gate. For EPUB,
  `_supports_vision_sidecar_indexing` (`task_executor.py:1062-1079`) builds vision units only under the effective
  `vision_adaptive_scope`, where the dataset value overrides the document's (`task_executor.py:438-441`). Read-only
  prod SELECT: **TCM `true` (78 EPUBs); Psychology (28), History (3) and TCM Test (1) unset at both dataset and
  document level**, so false by default. Under shape A, a captionless image in those three datasets would have
  neither text vectors nor a vision point.

## Fact 3: `image_context_size`

- `naive.py:1272` reads `parser_config["image_context_size"]`. It is **0 on all four EPUB datasets**
  (`image_table_context_window` is 0 too). Context is therefore not a lever today unless the operator changes the
  dataset config.
- When context is on, the captionless branch decrements `above` only when it takes the preceding section as text
  (`_epub_chunks`). Under shape A, which takes no text, `above` stays at `prose_before`. The context walk
  (`_epub_image_context`) then starts at the preceding section itself, so up to `image_context_size` tokens of that
  section are repeated. The duplication is bounded, not removed.
