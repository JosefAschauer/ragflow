# S3e step 1: enumeration of `ImageRefs` reach and the A5 keys (2026-10-25)

Handover: `handover_s3e_slice4.md` step 1. Read-only throughout: lab Qdrant `qdrant-go` (172.20.0.2:6333), lab
MySQL (SELECT), production Qdrant (`localhost:6333`, scroll/count under `timeout`), the vendored fork source, and
the retained W2a/S3b recordings. No code or data changed.

## Result

**The premise of design §2.4's import fix does not hold.** The derivation it proposes (add the derived page-image
ref of every page that has a page-scope unit) would add no new object: every page-scope point's `img_id` already *is*
the derived key (`<kb>-xxh64("vision::<doc>::<page>")`), and `ImageRefs` already copies it. None of the 8 keys
that exist in production comes from current lab or production data. All 8 come from one production conversation's
persisted reference (created 2026-08-05, last updated 2026-09-04), which the W2a/S3b harness replays as the `prior_reference` of case
`low_back_followup`. They are objects of an earlier parse of two documents that were re-parsed on 2026-10-09.

## 1. Reach of `ImageRefs` (CodeGraph impact + reference sweep)

`codegraph impact ImageRefs`: 5 symbols. `ImageRefs` is a plain function and is not passed as a value anywhere
(repository-wide reference sweep: one production call site).

| Site | Role |
|---|---|
| `labdata/selection.go:117` `ImageRefs` | reads `img_id` / `display_img_id` of one point, asserts bucket = dataset and `doc_id` set |
| `labdata/export.go:935` `exportStore` (text and vision stores only) | calls `ImageRefs` per scrolled point, `addRef` each ref (`Kind image`) |
| `labdata/export.go:833` `exportStores` | calls `exportStore` per store |
| `labdata/export.go:991` `exportObjects` | adds source/thumbnail refs, HEADs **every** ref; **any absent object fails the whole export** (`:1026-1035`), then copies each (GET) into `manifest.Objects` |
| `labdata/importer.go:738-745` | one `fork_object_inventory` row per `Kind image` manifest object (phase 2) |
| `labdata/importer.go:~890-930` | object step: Put each manifest object (journaled; resume refuses keys it did not write) |
| Tests | `selection_test.go:65 TestImageRefs`, `export_test.go:299 TestExportStoreReadsThroughTheGuard` |

Readers of the inventory rows the import writes: `forkquery/gateway.go:714` (`serveObject`, the A5 route; a key
with no row answers 404 before any storage read), `ingestion/forkrun/purge.go:68-74` (`PurgeDocument` picks the
objects it deletes from the rows), and the importer's resume (`presentRows`, `importer.go:1042`) and rollback
(`deleteRows`, `importer.go:1218-1222`). Other writers/deleters (not reached by `ImageRefs`):
`ingestion/forkrun/store.go:64` (lab fork runs), `ingestion/forkrun/purge.go:126`, `dao/fork_profile.go:352`,
`admin/user_delete.go:788-791`. Any design that adds rows changes what a purge removes and what resume and rollback
handle.

Consequence for any design that adds derived refs to the export: a derived key absent in production (RC-29) makes
`exportObjects` fail the whole export, so the derivation would also need an "absent is allowed" class.

## 2. Page-scope units per dataset

Full scroll of each vision collection (`id`, `doc_id`, `vision_scope_kwd`, `img_id`, `display_img_id`). Lab and
production are identical on every number.

| Dataset | Docs | Docs with page units | Docs with regions but no page units | Page points | Region points | Distinct image refs | Page points whose `img_id` ≠ `<kb>-<id>` |
|---|---|---|---|---|---|---|---|
| TCM `415b04a6…` | 37 | 34 | 3 (`5e881aaa…`, `4dcff8ae…`, `461e885e…`) | 16,359 | 33,637 | 53,725 | 0 |
| Psychology `119fa2d4…` | 9 | 9 | 0 | 1,470 | 1,695 | 3,196 | 0 |
| music `fb3d6b9e…` | 14 | 14 | 0 | 1,225 | 2,977 | 4,213 | 0 |

The page-unit id is `xxh64("vision::<doc>::<page>")` (`task_executor.py:1309-1311`), the same formula as
`_derived_vision_page_image_id` (`vision_pipeline.py:2763-2772`); checked on one point (doc `69f1d25c…` page 380 →
`dc83e359d97deec6` = its `id` and `img_id` suffix). The last column shows it holds for every page point, so a page that
has a page unit already has its derived image in the lab copy and inventory (lab `fork_object_inventory`: TCM 61,111,
Psychology 4,092, music 4,586 rows; more than the distinct vision refs because the text chunks' `img_id` objects are
inventoried too, not a mismatch).

## 3. The 12 A5 keys

Source of the key → page mapping: `s3b/out/tcm/worker_stderr.log` ("skipped image load failure"). Source document:
`xxh64` recomputed offline (`docker run --network none ragflow-go-lab-app:local`). Named in: a field walk of
`w2a/cases.json`.

| Key | Kind | Doc / page | Production | Named by |
|---|---|---|---|---|
| `e6e05fe14fa2e431` | page | `0870d1fe…` p552 | present | `low_back_followup` `prior_reference` (`multimodal_prompt_image_specs`, `turn_state`) and `production_reference` |
| `4bf2fe6617960445` | page | `0870d1fe…` p562 | present | same |
| `3b68a7ad88655e66` | page | `0870d1fe…` p648 | present | same |
| `cb102d7419ca43bb` | page | `16c0ee6c…` p411 | present | `prior_reference` only |
| `0f819dab4069cf27` | stored | `0870d1fe…` p562 (region chunk) | present | `prior_reference.chunks[2]` (`id` and `image_id`), `production_reference` |
| `f9a896d081325f66` | stored | `0870d1fe…` p552 | present | `prior_reference.chunks[3]`, `production_reference` |
| `fcf27997930c1185` | stored | `0870d1fe…` p648 | present | `prior_reference.chunks[5]`, `production_reference` |
| `ffb754b903ebcbd6` | stored | `16c0ee6c…` p411 | present | `prior_reference.chunks[0]` |
| `a0844ae424262a33`, `53b8fcc7897f0b6a`, `27794ce599911080`, `4edefb06b31f5860` | page | `4dcff8ae…` p359-362 | absent | no case field: derived at query time from current region chunks of a doc without page units (RC-29) |

Evidence that the 8 present keys are from an earlier parse:

- No point names them: count by `id`, `img_id` and `display_img_id` in the lab and production TCM vision collection
  and the tenant text collection is 0 for all 8 (a control id counts 1).
- `0870d1fe…` has no vision point on pages 552, 562, 648, and `16c0ee6c…` none on page 411, in the lab or in
  production (it has page units on other pages: 108 of its pages for `0870d1fe…`).
- The text chunk that carries the same content today (`abe31941a7de5370`, "DU HUO JI SHENG TANG", p562-563) has
  different positions from the replayed region chunk `0f819dab…` (e.g. `[562,272,376,594,602]` vs `…603`). Current
  text points of both documents carry `create_time` 2026-10-09; the replayed conversation `0a26cb0e…` was created
  2026-08-05 and last updated (each turn writes the reference) 2026-09-04 15:45:08 (read-only SELECT on production
  `rag_flow.conversation`), both before the re-parse.
- The 4 stored keys are region-unit ids of that parse: `kind=stored` is the region chunk's own image
  (`_direct_chunk_image_id`, `vision_pipeline.py:3262-3263`), here the replayed chunk's `image_id`.
- Production MinIO object times (read-only `ls --full-time …/xl.meta` in `rf-minio-1`, physical
  `/data/ragflow/<kb>/<key>`): the 4 page keys and the 4 stored keys of `0870d1fe…` were written 2026-07-05 11:00-11:07,
  those of `16c0ee6c…` 2026-07-13 12:07-12:08. Controls of the current parse: page image `dc83e359…` 2026-10-09 23:55,
  text-chunk image `abe31941…` 2026-10-09 15:22.

Breadth (is this systematic on current data?):

- The July parse of `0870d1fe…` rendered every page; the 2026-10-09 parse has page units for 108 pages. Of the derived
  keys of its 591 unit-less pages 1-699, **562 exist in production MinIO, all dated 2026-07-05**. So production keeps a
  full set of the earlier parse's page images that no current point names, and the lab has none of them.
- Current data never derives one of those keys on the eligibility paths read: derived page context is built only for
  image-eligible chunks (`_has_image_eligible_evidence`, `vision_pipeline.py`: vision `region`/`page` scope with an
  image, or a visual artifact `table`/`figure`/`picture`/`image` with an image). Full scans: region points on a page
  without a page unit exist only in the 3 RC-29 documents (491 doc-pages, all TCM); of the 12,547 TCM visual text
  chunks none with an `img_id` in a vision document touches a unit-less page; Psychology and music have 0 of both.
- Continuation path (review r1 F1): `_visual_pages_for_chunk` (`vision_pipeline.py:2679-2741`) extends an eligible
  chunk to the pages of its linked source text chunks, and `_page_context_image_id_for_page` then falls back to the
  derived key for a unit-less page (`:2803-2827`); it runs on every non-catalog turn. The reviewer simulated it over
  full lab scrolls (block pages before positions): eligible vision points, visual-artifact text chunks and an upper
  bound for merged text chunks reach 0 unit-less pages outside the 3 RC-29 documents. This holds **because the
  current source blocks are single-page**: if positions alone decided, the reach would be 1,442 TCM doc-pages
  (951 outside RC-29; 846 of those keys present in production MinIO, none inventoried in the lab), plus Psychology 10
  and music 17. Example: page unit `67f616864835cd66` (`0870d1fe…` p561) links text chunk `a4f5a3f81758553e`
  (p561-562), whose p562 derived key is `4bf2fe6617960445`. A re-parse that produced multi-page blocks, or none,
  would make the earlier-parse page images reachable from current data. Scripts and dumps:
  `/tmp/claude-1000/-home-jo-rf-ragflow-go/face2ead-c68a-470a-9e01-2d345739d21d/scratchpad/s3e/` (not retained).
- So the earlier-parse objects are reached only through references persisted before the re-parse: production
  conversations (here, replayed by the harness). In production such a follow-up turn loads them (they were never
  deleted); in the lab they answer 404 and the fork skips them.

How they reach the lab: the S3b/W2a driver feeds `prior_reference` into the follow-up turn as the conversation's
last reference; the fork replays its chunks and specs. The lab export copies no `conversation` or `dialog` rows
(`export.go` selects neither), so no lab conversation can name them; only the replay of production history does.

## 4. What this means for steps 2-4 (decision needed)

The handover's step 2 ("`ImageRefs` adds the derived page-image refs for documents with page-scope units") would be
a no-op for the 8 keys and for all three datasets. Options:

1. **Record, no data step (recommended).** The 8 keys are a replay artifact of stale production history, not a lab
   copy gap on current data. Since S3c a key the inventory does not list answers 404 (`object_missing`), and the fork
   skips that image and continues; a lab conversation never requests them. Close A5's lab-data part in the ledger with
   the recorded gap: **the `low_back_followup` replay stays different from production on these 8 images** (production
   loads them, the lab skips them). No import change, no pin.
2. **Import the objects named by the replayed references as their own class**: the export reads the case fixtures'
   references, HEADs and copies those objects, and the importer writes them through its journaled object step with
   `fork_object_inventory` rows (owned by the referenced document). This is a fix in the import and needs no
   production mount; it makes the replay match production on these turns. Cost: a new export input (case fixtures)
   and a new inventory class, which purge, resume and rollback then handle (§1). Copying bytes alone, without rows,
   changes nothing: `serveObject` answers 404 for any key without a row before reading storage.
3. Export the objects named by all production conversations' references. The lab copies no conversations, so outside
   the harness replay this has no reader in the lab.

Step 4's acceptance ("the 4 other present-in-production keys land in lab MinIO and `fork_object_inventory`")
cannot be met by the handover's route: no import change driven by current points names those keys. It is met
by option 2 or 3 (an importer change of a different shape than §2.4), which is an operator decision. Review:
`review_s3e_enum_r1.md` (ACCEPT WITH FIXES; F1-F4 applied above).

Register candidate (production, not investigated further): a re-parse leaves the earlier parse's page and region
images in MinIO (562 July page images for one TCM document alone), and persisted conversation references keep naming
them, so a follow-up turn on an old conversation grounds on evidence of a parse that no longer exists (old text and
old images, served because the objects were never deleted). Whether that is intended (references stay renderable) or
a defect (storage leak, stale evidence) is for the register session to decide.

## Not done

- The four "absent" keys are RC-29; no lab data step. RC-29 is fixed in the fork (`ragflow_p1` `45395f75a`, inv-205,
  2026-10-25 12:31 UTC) and live in production (source bind-mounted into `ragflow_test`, server and executors
  restarted 12:56 UTC). The lab's vendored `vision_pipeline.py` does not have it yet (`_page_image_doc_ids` absent), so
  the lab still requests these keys (404, skipped) until inv-205 is re-vendored.
- Presence of the 12 keys in production is taken from `s3b/classify/a5_missing_keys_prod.txt`; this step added only
  the object times and the `0870d1fe…` breadth probe above.
- The eligibility conclusion covers `_has_image_eligible_evidence`, `_visual_pages_for_chunk`,
  `_page_context_image_id_for_page` and `build_specs_for_page`. The reviewer traced the other image loads
  (`search.py:725`, `:2083`, `vision_pipeline.py:5429`, `:5955`): none derives a page key. The production side of the
  Psychology and music totals was scanned by the main agent only (identical to the lab).
