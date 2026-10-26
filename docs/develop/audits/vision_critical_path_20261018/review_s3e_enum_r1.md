# Review r1: s3e_enumeration.md (2026-10-25)

Target: `s3e_enumeration.md`. TIER complex. Reviewer: codex gpt-6-astra (profile: default), every finding verified
against code and live stores (read-only) by the Claude reviewer. Verdict: **ACCEPT WITH FIXES**.

## Impact checked

- `codegraph impact ImageRefs`: 5 symbols (selection.go:117, export.go exportStore:884 / exportStores:833,
  TestImageRefs, TestExportStoreReadsThroughTheGuard). Literal sweep of `\bImageRefs\b` over internal/ and cmd/:
  one production call (export.go:935) plus selection_test.go; never used as a value.
- `fork_object_inventory` writers/readers (literal sweep of the entity/table name): writers importer.go:742-744,
  forkrun/store.go:64; readers gateway.go:714 (serveObject), forkrun/purge.go:68 (PurgeDocument), importer
  presentRows :1042 (resume); deleters purge.go:126, dao/fork_profile.go:352, admin/user_delete.go:788-791,
  importer rollback deleteRows :1218-1222.
- Fork derivation readers: `_derived_vision_page_image_id` is called only from `_page_context_image_id_for_page`
  (vision_pipeline.py:2825; dialog_service.py:139 imports it, no use). Spec builders `_build_prompt_image_specs`
  callers :5404, :5529 and dialog_service.py:2312/:2471/:2577/:2802. Image loads: search.py:725 (payload img_id),
  :2083 (ranked_chunk image_id/img_id), vision_pipeline.py:5429 (specs), :5955 (`_chunk_visual_image_id`: stored
  fields or `expansion_image_id` from follow_up.py:308 ledger / search.py:415 region image).

## F1 (Medium, VERIFIED): the "current data never derives those keys" scan omits the continuation path; conclusion holds, but only because of source-block structure

s3e_enumeration.md:97-104 checks region points and visual text chunks on unit-less pages. It does not trace
`_visual_pages_for_chunk` (vision_pipeline.py:2679-2741), which extends an eligible region/page chunk to the pages of
its linked source text chunk (structural block pages first, else source `position_int` pages);
`_page_context_image_id_for_page` then falls back to the derived key for a continuation page (:2803-2827).
`prefer_source_chunk_crops` is True on every non-catalog, non-symbol turn (:2199-2214) and the payloads carry
`position_int` and `source_blocks_json` (dialog_service.py:2264-2269, vision_pipeline.py:5361).

Live check (lab, full scroll, all three datasets; prompt chunk = every vision region/page point with an image):
modelling the block path as in the code, the only unit-less pages
reached are 491 TCM (doc, page) pairs, all in the 3 RC-29 documents; Psychology and music 0. So the central claim
survives. The same simulation over the other eligible class (visual-artifact text chunks with `img_id`, and an upper
bound for text chunks merged with a vision payload on any of their pages, search.py:385-421) also reaches 0 unit-less
pages outside RC-29 in all three datasets. It rests on single-page source blocks: the counterfactual positions-only
reach (not current behaviour) would be 1,442 TCM pairs (951
outside RC-29; 846 of those keys present in production MinIO, 0 inventoried in the lab), Psychology 10, music 17 (all
17 present in production). Concrete instance: page unit `67f616864835cd66` (`0870d1fe…` p561) links text chunk
`a4f5a3f81758553e` (`page_num_int` 561-562); derived key for p562 = `4bf2fe6617960445`, one of the 8 keys. It is
not reached today only because the chunk's source block on p561 is single-page.
Fix: add this path and the numbers to §3 "Breadth" and drop the "not re-traced" caveat for the paths now covered;
state that the conclusion depends on source_blocks_json and would change if a re-parse produced multi-page or no blocks.

## F2 (Medium, VERIFIED): §4 option 2 as written cannot work, and an importer-based option is missing

s3e_enumeration.md:119-127. `serveObject` answers 404 for any key without an inventory row before reading storage
(gateway.go:714-727), so copying bytes into lab MinIO "outside the importer" leaves the replay unchanged unless
inventory rows are written too (by hand, against the design's rule). Missing option: an explicit, separately
classed set of reference-named objects (from the replayed fixtures/production references) exported and imported
through the importer's journaled object step plus inventory rows; this is "fix in the import" and does not mount
production. The step-4 sentence "met only by option 2" should name this option too. If option 1 is chosen, record
that `low_back_followup` replay permanently diverges from production on those 8 images (a harness-fixture
limitation), so the ledger does not read as "gap closed".

## F3 (Low, VERIFIED): inventory reach table omits readers/deleters

s3e_enumeration.md:31-34 lists gateway.go:714 as the only reader. Also: `EnginePurger.PurgeDocument` reads inventory
rows to decide which objects to delete (forkrun/purge.go:68-74, listed only as deleter at :126); importer resume
`presentRows` (importer.go:1042) and rollback `deleteRows` (:1218-1222) read/delete the phase-2 rows. Any design that
adds inventory rows changes what a purge removes and what resume/rollback manage.

## F4 (Low, VERIFIED): chronology evidence uses the conversation's create time

s3e_enumeration.md:13 and :83-84 date the persisted reference by `create_time_ms` (2026-08-05). A reference is
written per turn. Production `conversation` row `0a26cb0e…` (read-only SELECT): update_time 2026-09-04 15:45:08,
still before the 2026-10-09 re-parse, so the claim holds; cite update_time instead.

## Verified clean (spot checks against live stores, read-only)

- Production TCM vision page/region counts 16,359/33,637 = lab (exact count).
- Lab TCM/Psychology/music: page/region counts 16,359/33,637, 1,470/1,695, 1,225/2,977; TCM 37 docs, 34 with page units.
- Lab inventory rows 61,111 / 4,092 / 4,586.
- `0870d1fe…`: 108 page units, 591 unit-less pages in 1-699.
- `4bf2fe6617960445`: 0 points by id in lab and production text and TCM vision; prod xl.meta 2026-07-05 11:02.
- xxh64(`vision::0870d1fe…::561`) = `67f616864835cd66` = its page unit id (formula matches task_executor.py:1309-1311).
- Rerank loads (search.py:725, :2083) and vision expansion (:5955) derive no page keys.
- ImageRefs reach rows and exportObjects all-or-nothing HEAD (export.go:1026-1035) match the code.
