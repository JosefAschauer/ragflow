# Artifact enrichment acceptance A1 (2026-11-02)

Verdict: every A1 check passed on the Docling run. The criterion "no Jina encode during the enrichment window"
(vision-on variant) was not met as first written (65 text encodes, 0 image encodes); operator 2026-11-02: text in
enrichment is by design (a figure needs its caption/legend), so the criterion is amended to "no image encode" and Q4's
lease stays scoped to vision encodes (`design.md` Q4 amendment). Under the amended criterion A1 passed.

Design `design.md` §5 A1, handover r52. Binary `9f894dacc39d…` (merge `7a03d8884`). Lab only: stub chat model,
`enrichment_vlm_call_cap` unset (Go default 0), no VLM model on any dataset. Tenant `ingest-check`, a temporary
`api_token` (source `a1e5c0de`) deleted at the end; five throwaway datasets `a1e5c0de-enrich-*`, all deleted (cleanup
5 PASS: 0 text points, vision collections 404, 0 task/inventory/knowledgebase rows). Script `a1_accept.sh` (phases
setup/parse/check/toggle/delete_reparse/vision/cleanup), run from the session scratchpad.

## A0

- No ingestion task RUNNING before the run (`ingestion_task`: COMPLETED 120, FAILED 9, STOPPED 2). Nothing in
  `vision_sidecar/` was changed.
- TCM copy (`fork_dataset_profile`, read 2026-11-02): `artifact_enrichment_enabled` true, `artifact_enrichment_vlm_model`
  `62812a38…`, `artifact_heading_prefix_enabled` absent (off), `chunk_token_num` 512, `layout_recognize` Docling,
  `ocr` auto. All 55 documents `artifact_enrichment_version` NULL.

## Test inputs

- PDF: pages 138-161 of the TCM copy's "Acupuncture. Textbook and Atlas" (Stux), cut with pypdf (`cut.py`): the
  lab's existing chunks of that book put figures and tables on these pages; the cut keeps 10 image pages (`pages.py`).
  Docling offline (`docling_check.py`, lab image, `--network none`): 116 sections, 16 tables, 132 chunks, all with
  reading-order ordinals.
- EPUB: "Acupuncture Physical Medicine" (Seem) from the TCM copy.

## Runs

The fork forms groups only when a document is parsed with Docling (the only parser that writes
`chunk_order_int`/`chunk_sub_ord_int`) and `chunk_token_num` 0 with no child delimiter
(`enrichment_ungrouped_by_config`, `artifact_enrichment.py` ~93; `rag/nlp/__init__.py` ~1019, ~1144). The first two
runs used other configs and show that gate; the third shows the OCR refusal; the fourth is the acceptance run.

| Run (evidence) | Config | Result |
|---|---|---|
| `run_ctn512/` | DeepDOC, 512 | both COMPLETED; rows 1, stamped `7`; enrichment "0 chunks … 0 groups" (ungrouped by config) |
| `run_deepdoc_ctn0/` | DeepDOC, 0 | rows 1, stamped; "27 chunks (27 unplaced — no reading-order ordinals)", "447 chunks (447 unplaced)", 0 groups |
| `run_docling_ocr_refused/` | Docling, 0, OCR auto | PDF range 12-24 FAILED `parser_failure`; offline repro: `OCR_REVIEW_REQUIRED: automatic language confidence 0.314 is below 0.700` (the fork's designed refusal on atlas pages); EPUB COMPLETED |
| `run_final/` (A) | Docling, 0, OCR explicit `en`, vision off | see below |
| `run_final/` (B) | same, vision on (jina-v4, adaptive scope, int8, SPLADE) | see below |

## Acceptance run (dataset A, vision off)

Parse 08:21:16 → both COMPLETED 08:26:47 → enrichment rows terminal 08:27:33 (`check-final.txt`).

- PDF: one row, progress 1, `generation` = `ingestion_task.pipeline_log_id`, `vlm_model` "", `vision_for_doc` false,
  stamp `7` = `expected_version`. "132 chunks (0 unplaced), 34 groups (0 VLM-formed), 0 vision + 34 ordinary GROUP
  points" (kinds: `caption_bind`, `section`). 108 stamped members = the 108 ids listed in the groups'
  `display_members_json`, and every (member, group) pair matches (`pairs-listed.txt` = `pairs-stamped.txt`).
- Panels: 34 `display_img_id` objects, 34/34 present in MinIO (`<kb>/<key>.display.v3`) and in `fork_object_inventory`.
  Three further `.display.v1` objects are the parse's own display images of tier0 chunks (referenced by `img_id`).
- EPUB: one row, progress 1, stamped `7`; 447 chunks all unplaced (no Docling ordinals for EPUB), 0 groups, 0
  stamped members — as designed.
- Retrieval smoke (`retrieval-a.json`, question "Influential Points Hui Xue location indication", no LLM options):
  code 0, 15 chunks, 0 group points (`_exclude_group_points` holds), 11 members returned and 11 hydrated with
  `group_display_image_id`, `group_display_kind` and `group_display_highlight` (`annotate_group_displays`).
- Dataset-level toggle (S6 W-b on MySQL): `artifact_enrichment_enabled` false, then true. Each PUT wrote one
  `artifact_enrichment_backfill` marker per document (2; the second PUT re-armed the same ids with a new revision),
  the marker pass cleared them (81 s and 61 s after the PUT, 30 s ticker; `timeline.txt`), no enrichment row was created, stamps unchanged. The first
  attempt was refused by the lab rule `fork_vision_settings_null` (`vision_quantization`, `vision_adaptive_scope`
  unset on a dataset created through the API; `toggle-refused.txt`); the passing run sends them with the fork
  defaults (`none`, false) in the same request.
- Delete the PDF: 0 points of the document (groups and members), 0 enrichment rows, 0 inventory rows, 0 of the 34
  panel objects left.
- Re-parse the EPUB (`delete: true`): version cleared to "" at run start (`ingestion_task_service.go:292`), new
  generation, exactly one row (the old one purged), progress 1, stamped again.

## Vision-on variant (dataset B, PDF only)

Parse 08:35:06 → COMPLETED 08:38:57; enrichment row 08:38:54.558 → 08:39:44, progress 1, `vision_for_doc` true:
"132 chunks (0 unplaced), 34 groups, 2 vision + 32 ordinary GROUP points" (32 OCR-only fallbacks: under adaptive scope
only region chunks have lates). Vision groups are in the vision collection, 0 of them has a text twin.

Jina runtime log (`jina-hf-runtime`, read for the row's window): 65 `POST /embed` from the lab egress
(172.18.0.16), all "Encoding texts", 0 "Encoding images". **The A1 criterion "no encode during the enrichment
window" is not met as written.** The vision writer itself encodes nothing (its lates are pooled from storage); the
65 requests are the ordinary GROUP writer embedding the 32 fallback groups with the dataset's text model, which here is
jina-v4 on the same runtime. Q4's rule for this case: "if any encode request appears, the lease is added before the
tenant lock as index mode does". Index mode (`forkrun/sidecar.go` `Index`, ~157-200) takes the vision runtime lease
for a range with vision and holds it for the whole range, its text embedding included; a vision-off range embeds
text on the same runtime without it. So the enrichment of a vision-on document embeds text unleased where index mode
would hold the lease: an operator decision between adding the lease to `Enrich` for vision-on documents (index-mode
parity) and amending Q4 to scope the lease to vision encodes. Not observed to conflict in this run.

## Logs

Ingestor and API, 07:50-08:45 UTC: 0 `byte drift|traceback|panic`. One `error`: the OCR refusal above. The sidecar
writes no `canonical: <code>` line other than that one.

## Findings

1. **RC-57 (production register):** "Artifact grouping" on a dataset that is not in element-grouping mode
   (`chunk_token_num` ≠ 0) or not parsed with Docling does nothing, stamps the document and reports success.
   Production read-only: all 263 enrichment tasks of TCM, Psychology and music ended "0 chunks … 0 groups". The lab
   TCM copy is faithful (512, Docling), so **A2/A3 on TCM as configured would make no VLM call and form no group**.
   Operator decision before A2/A3: switch the TCM copy to element grouping (a re-parse of every document, chunk size
   changes) or accept enrichment as a no-op on TCM.
2. **Lab gap (not production):** a range that fails with the fork's `progress(-1, msg)` ends as `parser_failure` and
   the fork's message is dropped: the document's `progress_msg` stays NULL and the log says only "processor failed:
   parser_failure" (`canonical_index.py` `ProgressRecorder` keeps a flag; `caller.go` keeps only the last stderr
   line). In production the fork's `set_progress` writes that message to the task (code read, not observed here),
   which is what tells the user to set an OCR language (here `OCR_REVIEW_REQUIRED … select a per-document OCR
   language`).
3. The `fork_vision_settings_null` refusal also applies to enrichment-key updates (S6: the three keys are vision
   keys). A dataset whose `vision_quantization`/`vision_adaptive_scope` are unset must send them in the same request.
   The TCM copy has both set (`"none"`, true).
4. **The TCM copy's VLM id `62812a38…` exists in no lab model table** (`tenant_model`, `_instance`, `_provider`,
   `tenant_llm`: 0 rows). In production it is `Qwen/Qwen2.5-VL-3B-Instruct-AWQ` (`tenant_model`, type 9, read-only
   probe). Any A2/A3 run with it ends `lane: unresolvable_model`; the model and a reachable endpoint must be
   registered in the lab first (and `ingest-check` has no image2text model at all).
5. Retrieval on the vision-off dataset labels table chunks `vision_scope: "region"` with `modality: "text"`: the
   fork's ranker marks text chunks with an `img_id` and a table/figure type as region-like for display
   (`search.py` ~212-217, ~370). Response shape, not a defect.
6. Script notes: the document DELETE route answers `{"message": …}` without `code` (the check expected `code 0`; the
   effects were verified). A detached check of the OCR-refused run ran late against the final dataset's state after
   the PDF delete and overwrote the PDF's group/member/row files with empty results; those files were removed, the
   original check output is `run_final/check-final.txt`, and the pair/MinIO/retrieval/point files were written by
   separate commands before the delete. The committed point and retrieval dumps were trimmed to ids, keys and
   60-character snippets (no book text).

## Not covered

- A2 (VLM sample) and A3 (TCM estimate/backfill): blocked on finding 1.
- The marker → new enrichment row path (needs an expected-version change, i.e. a VLM model pick: A2).
- A heading-prefix toggle (plan refusal path, Q10).
