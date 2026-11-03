# Handover R54b: P2b, captionless-image crowding, then merge P2 (RC-49) (written 2026-11-03)

Read first: the repository `CLAUDE.md`/`AGENTS.md` and MEMORY index ("Go-lab enrichment/VG next"). Then this file.
Then, in `artifact_enrichment/`: `tcm_grouping_plan.md` (order P1-P5), `p2_rc49_design.md` (binding, with its r1/r2
amendments), `p2_mutation_log.md`, `review_p2_diff_r1.md`, `review_p2_diff_r2.md`,
`p2_rc49_reach/post_fix_table.txt`.

## State at handover

- **P1 deployed** 2026-11-02 (merge `86179fe2b`, ledger entry `58f2bdced`).
- **P2 (RC-49, every EPUB image its own image chunk)** is implemented in worktree `/home/jo/rf/ragflow_go-p2epub`,
  branch `lab/p2-epub-images`: `4dfd63590` (implementation), `590a34ed3` (diff review r1 F1-F6), `13638d1e6` (r2
  follow-up R2-1/R2-3, R2-2 recorded). Diff reviews r1 SHIP WITH FIXES, r2 SHIP (cap reached). Verified by the
  main session: lab-image vendored tests 142 passed (EPUB, base64, every `test_naive_*`), host
  `test_vendor`/`test_canonical`/`test_canonical_index_vision` 113 passed 14 skipped, pyright lab config 6 errors
  = baseline, `vendor_tool verify` true; the F1, R2-1, R2-3 mutants re-run and red. Reach: 6,269/6,269 images
  stored on the 29 lab books, max 12.24 MiB/range, max 2,036 objects (limit 2,048), max 8,511 chunks. Not merged.
- **Operator decision 2026-11-03: "Fix crowding first"** before merging. The problem: a captionless image takes
  the nearest preceding prose section as its text (`naive.py` `_epub_chunks`), and that section also sits in the
  preceding text chunk; both survive retrieval (different pseudo-pages) and nothing dedupes content. Affected
  (column `prec` in the reach table): Potent Points 415, Acupressure (Unbekannt) 318, Mastering Yang 296,
  Complete Book 147, Acupuncture Physical Medicine 79, Western Herbs 65, Healing Your Eyes 70, ...

## Facts already pinned (main session, 2026-11-03)

- Collapse key (`vendor/rag/nlp/search.py:220-234` `_candidate_key`): with `prefer_regions=False` (chat;
  `dialog_service.py:1269`) an image chunk keys to `doc::page_num_int` like a text chunk; with
  `prefer_regions=True` a region-like payload (`img_id` + doc_type image/figure/table) keys to
  `doc::region::<img_id>`. Consumers: `search.py:383`, `:644`, `:798`.
- Embedding (`task_executor.py:2244-2253`, PB-3): a chunk whose embedding text is empty is still stored but is
  not encoded and has no text vectors.

## Facts still to pin before the design (each picks between shapes)

1. Collapse survivor rule: read the loops at `search.py:383/644/798`: on a shared key, best score, first seen, or
   merge? It decides whether shape B silently drops the rest of a merged text chunk.
2. Does an empty-text image chunk still reach region-vision encoding on a vision dataset
   (`_region_chunk_candidates`)? Is any EPUB in a text-only dataset? Lab `list.tsv`/`docs.tsv` and a read-only
   prod SELECT of the EPUB documents' knowledgebase `parser_config` (vision on/off, `image_context_size`).
3. `image_context_size` on those datasets: with context on, an empty-text image still gets bounded neighbour
   text without copying its own section; this is a dataset-config lever, not code.

## Shapes for the one-page design (`p2b_crowding_design.md`)

One row each: duplicate text, text-only retrievability, collapse with `prefer_regions` True/False, fit with the
operator's "image chunks" decision.
- **A, captionless → empty text, context still applies.** Keeps every image its own chunk. Lead with it unless
  fact 2 shows a text-only EPUB dataset.
- **B, captionless image shares its donor text chunk's pseudo-page.** Dedupes in chat only; reverses the r1
  "one ordinal per chunk" rule for that pair, which the design must justify; risk set by fact 1.
- **C, attach the captionless image to the preceding text chunk's `img_id`, no twin.** No duplication,
  text-retrievable everywhere; a scoped departure from "every image its own chunk"; only the first of a run
  attaches.

Then: codex review `TIER: complex` (cap 2) → resume an implementer in the same worktree → diff review.

## Implementation consequences (put in the implementer brief)

- `test_f3`, `test_f4`, `test_r2_1`, `test_r2_3` and the C6 fallback cases assert fallback text: replace them,
  supersede their mutation-log rows; R2-2 becomes moot under A or C.
- Cells: captionless image with and without context; captionless run; leading image; table-only book. One pin per
  cell, each mutant red.
- Reach acceptance: re-run `post_fix.py` on all 29 books; `prec` = 0 (A/C), report the no-text count.
- Manifest re-record with `vendor_tool.record_lab_changes`, then write with `render_manifest` (sorted keys); the
  L1 bullet in the rebase prompt; a new mutation-log section.
- Lab-image test runs need a writable copy of `vision_sidecar` and `-v <scratch>/p2epub/conf:/lab-assets/conf:ro`
  (the minimal `service_conf.yaml`); copies made by root-run containers can't be deleted afterwards, so use a
  fresh directory per run.

## After P2b: merge gate

- Operator decides merge with recorded gaps: World Century's 2,035 inline glyphs (text chunks 552→2,224, 2,036
  region units on TCM vision); table-only books with empty-text images (Acupuncture PM 291 of 326); the
  2,036/2,048 object margin; F13 (no lab channel for a completed parse's message).
- Merge into the main checkout only with no ingestion RUNNING (bind mount). If the rc3 merge
  (`handover_r54_rc3_merge.md`) runs in parallel, one session restarts lab services at a time.
- Live parse of Potent Points (419 images) on a throwaway dataset with vision on; smoke retrieval including a
  query at a formerly captionless-image paragraph; log scan incl. `images not stored`; delete the throwaway.
- Ledger entry (with the lab gaps: F13, object margin, Pillow 12.2.0 vs pinned `>=12.3.0`); register notes on
  RC-49 (RGBA alpha loss, V1, F9, the now-unreached `naive_merge_with_images`/`tokenize_chunks_with_images`
  path); tell the prod-fix session which files the fork port touches (`deepdoc/parser/epub_parser.py`,
  `rag/app/naive.py`, `rag/utils/base64_image.py`, the two vendored tests) and answer its earlier re-vendor and
  RC-35 B question; how prod's `progress_msg` shows the extra `callback(0.8, msg)`.
- Then P3 (A2 stub on a throwaway), P4 (cloud egress, operator OK), P5 (TCM switch + re-parse, operator go).
  Register sweep at session end.
