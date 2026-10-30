# EPUB ingestion acceptance on lab data (2026-10-30)

Operator OK (handover r45 step 1: lab data and GPU encodes). Binary `3dd3ee43…` (EPUB merge `80c81b6a5`). Script
`epub_accept.sh` (run from the session scratchpad; paths inside are that scratchpad), EPUB from `make_epub.py`.
Tenant `ingest-check`, a temporary `api_token` (source `acc0f5e4`) deleted at the end, three throwaway datasets
`acc0f5e4-epub-{a,b,c}-<ts>` deleted at the end. Evidence: `run1/`, `run2/` (API answers, Qdrant scrolls, log).

## Test document

Two spine chapters, one 640×420 PNG figure each. Offline in the lab image (`epub_parse_check.py`, vendored
`EpubParser.parse_with_images` + `naive_merge_with_images`, chunk_token_num 128, `--network none`): 4 sections,
2 images; 4 chunks, 3 carrying an image (a figure is copied onto each split piece of its section).

## Run 1 (no parse)

The create dump fills `raptor.use_raptor` and `graphrag.use_graphrag` true when the request omits them. The
script's no-LLM gate stopped every case before upload; the three datasets were deleted (cleanup PASS, token gone).

## Run 2: 22 PASS, 0 FAIL

Every case sets `toc_extraction` false, `auto_keywords`/`auto_questions` 0, `use_raptor`/`use_graphrag` false; the
stored config was checked before upload.

| Case | Config | Task | chunks / tokens | text points (with `img_id`) | vision points (region) |
|---|---|---|---|---|---|
| a | vision off | COMPLETED (~116 s) | 4 / 394 | 4 (3) | 0 |
| b | vision on, `vision_adaptive_scope` false | COMPLETED, no refusal | 4 / 394 | 4 (3) | 0 |
| c | vision on, `vision_adaptive_scope` true | COMPLETED | 4 / 394 | 4 (3) | 3 (3) |

- (c) region points = text chunks with `img_id` = 3, matching the offline merge.
- (c) retrieval (`red lantern room drawn as a circle in the lighthouse keeper's logbook`, no LLM options): code 0,
  7 chunks, the top 3 `modality: vision`, `vision_scope: region`, then the 4 text chunks.
- Cleanup: DELETE success_count 3; per dataset 0 text points, vision collection 404, 0 `knowledgebase` rows;
  0 temporary tokens left.

## Notes

- Images are stored (`img_id`) for (a) and (b) as well; only the vision step is gated, as in the fork.
- Not covered: the all-images-fail and no-image-chunk cells (unit tier I3 and its sibling), the 2,048-object lab gap.
- Observed, not investigated: a dataset created without `raptor`/`graphrag` gets `use_raptor`/`use_graphrag` true
  in `fork_parser_config`. Whether that is the fork's create default or a lab defect, and whether such a dataset's
  parse is refused by the `raptor` stage refusal, is unchecked.
