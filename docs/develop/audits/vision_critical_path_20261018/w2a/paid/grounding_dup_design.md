# Grounding: each batch grounds only its own regions (2026-10-21, v2 after review r1)

Operator (2026-10-21): "copying the same locator text into several batches sounds like a bug"; after the audit:
"of course ok" (design the fix). Audit: `grounding_dup_audit.md` (same directory; scripts in
`grounding_dup_audit_scripts/`). Pre-existing in production since at least 2026-07-13; not caused by a register fix.

## Hard facts (verified this session)

- `vision_sidecar/` is bind-mounted live into the lab api/ingestor. The vendored grounding code equals production's
  (ragflow_p1 HEAD) except RC-24 (timeout) and the inv-180 tenant order. No ingestion RUNNING (checked 2026-10-21).
- Locator built once per turn (`dialog_service.py:2258-2345`):
  - The main locator comes from `_multimodal_locator_text_from_source_chunks(multimodal_prompt_chunks, …,
    max_tokens=main_locator_budget)` (`vision_pipeline.py:3780`). It loops over **all** prompt chunks
    (per-block budget = budget // len(chunks), `:3804-3805`) with `[Page P | locator]` headers, no chunk id. It falls
    back to `_multimodal_supporting_text`.
  - The text-only section comes from `_text_only_locator_blocks(…, region_anchor=True)` (`:4686`): `[Region idx |
    text-only]` plus the **full** chunk content, budgeted by `_mixed_locator_token_budgets` and
    `_join_locator_sections_preserving_secondary`.
  - `grounder_locator_text = _locator_text_for_grounder(locator_text)` (`:2333`).
  - `locator_text` itself has other readers: the extraction cleaner `_clean_multimodal_grounded_text(…,
    locator_text=)` and the condensed fallback.
- Batched path (`:2437-2627`), not taken in extraction mode (`:2437-2441`):
  - Batches come from `_partition_image_specs_into_batches` (`:2473`). Every `_ground_one_batch` renders the
    template with the **same** `grounder_locator_text` (`:2527`).
  - Valid regions = the batch's image chunk indices ∪ **all** `text_only_indices` (`:2558-2563`).
  - `_parse_grounded_regions` (`vision_pipeline.py:4753`) drops only region numbers outside the valid set. It never
    checks that a block's text belongs to its region.
  - The merge (`:2585-2600`) joins the parts in batch order, with no dedupe.
- Single-call path (`:2634-2740`): one call with all selected images, `grounding_prompt` built with the same locator,
  valid = sent chunks ∪ text-only (`:2734-2738`). Extraction mode uses it natively.
- `_fallback_evidence_blocks` (`vision_pipeline.py:4970`) already emits owned blocks with the retrieved chunk text:
  `[Evidence idx, Text K | Identifier: NOT_APPLICABLE] <full content>` for text-only chunks, `[Evidence idx, Page P |
  …]` for image chunks.
- Fix B (2026-05-19/20) added the text-only section so text-only chunks get an `EvidenceLedger` record and `[ID:N]`
  discipline (comment `:2302-2311`). Slice 1 spec (`ragflow_p1/docs/develop/vision_rag_json_citation_spec.md:62-67`)
  says `valid_regions = {chunk_index for spec in specs_b}` and requires "one block per region". The implementing
  commit `51dda5f47` added `∪ text_only_indices` with no stated rationale.
- Effect (audit Q2):
  - Lab qi_blood_stagnation: 104 of 160 grounder blocks misattributed; Stage 2 carries 117 duplicate and 100
    misattributed blocks.
  - A final answer cites 7 chunks for "Table 5.4" that do not contain it, and faithfulness passed.
  - Production records show the same (sinusitis_b 2026-09-04: 32 misattributed blocks).
  - About 17k text-only tokens are sent in each of the 25 batches.
- Downstream citation alignment repair and faithfulness read the grounded text through the ledger (`:2906`), so they
  cannot detect misattribution (audit Q1).

## Change (v2)

Anchors (review r1): valid set D:2559-2564, merge D:2595-2605, `grounder_locator_text` D:2339, prompt render
D:2340-2345 (D = dialog_service.py, V = vision_pipeline.py).

1. **Main locator built once, handed out per chunk (K2/K4; r1 F5, F6).** Keep the single build of
   `_multimodal_locator_text_from_source_chunks` over all prompt chunks: same budget, same `seen_locator_keys` dedupe,
   same `max_matches_per_chunk`. Additionally return a `chunk_index → [blocks]` map from that same build, by a keyword
   flag, so that the joined string stays byte-identical for its other readers. A batch's grounder locator = the blocks
   of its own chunks, joined as today, then `_locator_text_for_grounder`. Each chunk's excerpt is therefore exactly
   today's, and no chunk's text reaches another chunk's batch. The rule applies only when `should_build_locator_text`
   is true. When it is false (catalog without crops), batches get the text they get today minus the text-only section.
   Budget semantics are unchanged: None = unbounded, 0 = no main locator. When a batch's own blocks are empty, it falls
   back to `_multimodal_supporting_text` over the batch's chunks with the per-chunk share of `main_locator_budget`
   (None → unbounded). This is a behaviour change, listed (r1 F10): today the fallback fires only when the whole
   locator is empty.
2. **Image batches cite only their own regions (K5, the spec).** `valid_regions_b` = the batch's image chunk indices.
   `_reassign_explicit_evidence_to_owner` stays as today (r1 F3): it may move an accepted EXPLICIT block to another
   visual chunk on the same document page, which is an owner repair and is listed and pinned.
3. **Text-only chunks are grounded per region, like image regions (Fix B kept; r1 F1, F8, F9, F11).**
   - The text-only indices whose text-only locator block is non-empty are partitioned by the same
     `regions_per_batch` rule: each text-only chunk counts as one region, 0 means all in one call. With TCM's
     `regions_per_batch=1`, that is one call per text-only chunk.
   - Each call has no images, the same template and gen_conf, an evidence summary rendered with `image_specs=[]`, and
     the text-only locator blocks of its own chunks only as its locator. Its valid regions = its chunks.
   - The calls run in the same semaphore and gather as the image batches, and only when `grounding_batches` is
     non-empty.
   - `_ground_one_batch` takes its region set and fallback indices as parameters, not derived from `specs_b`.
   - Template and history wording for image-free calls ("from the provided images", rules 1/17/19) is adjusted
     through the template's existing mode variables or a flag, listed in the diff.
4. **Per-region omission fallback (r1 F1), all batches.** After parsing, each valid region of the call that has no
   block gets `_fallback_evidence_blocks([idx])` and a gap entry `{batch, chunks: [idx], reason: "region_omitted"}`
   (`_text_fallback` suffix when a block was produced). This generalises today's whole-batch rule ("never silently
   drop reranker-approved evidence") to region granularity. With one region per batch it is today's rule.
5. **Merge (K8; r1 F7).** All parts' blocks are split by the `[Evidence N,` header regex (never by blank lines) and
   grouped by evidence index in ascending order: index order is rank order, and today's batch order already equals it
   except the edge cases r1 Q2 names. Within an index, the order is stable. An exact duplicate block (same index, same
   text) is kept once and counted in the "Grounding map-reduce" log. One Stage-2 unit (`KNOWLEDGE_SEPARATOR`) = one
   evidence index's blocks, joined as today's part content. `pre_indexed_evidence` and `grounded_visual_evidence` are
   both set from this one merge, so persisted `used_excerpts` and follow-up readers see exactly the Stage-2 evidence.
6. **Recovery (r1 F4, F8).** The batched → single-call recovery fires when **no image batch** produced evidence,
   grounded or fallback, whatever the text-only calls returned. The text-only results are then discarded and the
   single call redoes everything. The batched `except Exception` (D:2622) stays, but pins assert that the new code
   paths do not reach it.
7. **Single-call path (r1 F4).** Same locator rule: its grounder locator = the main-locator blocks of the chunks it
   actually sends, plus the text-only section. It is one call, so no cross-batch duplication arises. Its valid set
   stays sent ∪ text-only. Extraction mode is untouched.

Not chosen: (a) owned text-only blocks with no grounder call, which loses identifier extraction (fallback blocks are
`NOT_APPLICABLE`) and costs more Stage-2 windows; (b) a lexical "text belongs to region" parser check, which cannot
work for image regions and would be a threshold cliff; (c) prompt-only rules, which the model already breaks.

## Expected effect (hypothesis and control; narrowed per r1 F2)

Hypothesis: with `regions_per_batch=1`, Stage-2 blocks whose text comes from another page or another document fall to
about 0. Duplicate blocks fall to about 0. Same-page relabelling stays possible, because the full page image shows
other chunks' content, and is reported separately (g3 split: same page / other page / other document). Input tokens
per turn fall by about the text-only section × (image batches − 1), minus the new small text-only calls. Fewer
replies run to the completion limit, and the slowest calls shorten. Answer citations point to chunks that contain the
cited content.

Cost to measure: one extra short call per text-only chunk (TCM about 20-30), which raises the number of calls per
turn. Latency with parallel 6 is measured, not assumed.

Control: the same W2a cases and harness, paid mode, the same dialog settings, metrics g1/g3 (split)/g4 against
step23/step23c. Cases: qi_blood_stagnation, herpes_table, governor_vessel, insomnia_acupoints. About 2-2.5 M tokens of
the remaining W2a 5.76 M; operator OK given 2026-10-21.

## Impact (what each change reaches)

- Change 1: the grounder prompt of the batched path only. `locator_text` keeps being built as today for its other
  readers (extraction cleaner, condensed fallback, single call).
- Change 2: `_parse_grounded_regions` callers: the batched path only (single call unchanged).
- Change 3: a new call in the batched path, plus the gap logging. The W2a harness classifies G calls by stack frames
  (`_ground_one_batch` → G1). If the text-only call runs through `_ground_one_batch`, it stays G1, with no harness change.
- Change 4: `pre_indexed_evidence` → `EvidenceLedger.from_indexed_evidence` (`:2906`), citations, citation_attribution,
  faithfulness, persisted `turn_state.evidence_ledger` / `used_excerpts`, follow-up reuse (`follow_up.py:725`). Every
  reader then sees fewer, correctly owned blocks with the same header format.
- Tests pinning current behaviour (audit Q4): mixed `:531` (a text-only region accepted in a batch's set),
  budget-reservation pins `:1587/:1617`, `test_batched_grounding_*` (`:830/:864`, which mirror an obsolete loop and are
  replaced by live-loop pins), and the RC-24 flow pins (`test_dialog_service_final_answer.py`). Production: same files;
  a register entry RC-25 with the fix steps.

## Pins (shape × path)

| Shape | Expected |
|---|---|
| main locator with the chunk map flag | joined string byte-identical to today's; map blocks concatenate to it |
| image batch, 1 chunk; prompt has other image and text-only chunks | locator = its own map blocks only; no text-only section |
| image batch, 2 chunks | both chunks' map blocks |
| two chunks sharing a source block | the block appears once, as today (on the first chunk) |
| `should_build_locator_text` false (catalog without crops) | no main locator; no text-only section in image batches |
| budget None / 0 / tight | unbounded / no main locator / today's trimming |
| own blocks empty | `_multimodal_supporting_text` over the batch's chunks |
| image batch reply cites a text-only region | dropped and logged |
| EXPLICIT block reassigned to a same-page chunk outside the batch | lands at that chunk's index in the merge; dedupe keeps it |
| text-only chunks, `regions_per_batch=1` / 0 | one call per text-only chunk / one call for all |
| text-only call | no images, `image_specs=[]` summary, locator = own text-only blocks, valid = own chunks |
| text-only block empty (budget 0 or empty content) | no call for it, as today |
| no image batches | no text-only calls |
| a call omits one of its valid regions | owned fallback block plus `region_omitted` gap for that region |
| text-only call errors / times out / returns nothing | retried / not retried / fallback plus gap |
| two regions in one batch cross-attribute | both kept under their cited regions (remaining risk, documented) |
| merge: parts out of index order | blocks grouped by ascending index, stable within an index |
| merge: identical block twice under one index | kept once, counted |
| merge: one Stage-2 unit per index; windows | `partition_evidence_windows` packs per-index units; no overflow abort for a set that fit before |
| persisted `used_excerpts` | equals the Stage-2 evidence string |
| no image batch produced evidence, text-only succeeded | single-call recovery runs; text-only results discarded |
| single call | locator = blocks of the sent chunks plus the text-only section |
| extraction mode | unchanged |
| end-to-end (real `async_chat`, scripted grounder that copies every passage it is shown under its own region, `regions_per_batch=1`) | batched path completed (no recovery, no exception); no Stage-2 block carries text from another page's or document's chunk; each text-only block appears once |

Mutation-check each pin. Verification: vendored tests in the lab image; the changed vendored files recorded as
`lab_change` RC-25 (with test files); `test_vendor` LAB_CHANGES; `vendor_tool verify`; settings golden if digests
move; merge with no ingestion RUNNING; retrieval smoke on the three datasets plus a log scan; then the paid control
run (operator OK).

## Review r1 → v2 (`review_gdup_r1.md`, ACCEPT WITH CHANGES; every finding verified by the reviewer against code)

| # | Change |
|---|---|
| F1 | text-only chunks partitioned per region like images; region set and fallback indices passed into `_ground_one_batch`; per-region omission fallback |
| F2 | hypothesis narrowed to cross-page / cross-document; same-page reported separately; end-to-end pin narrowed |
| F3 | reassignment listed and pinned |
| F4 | single call uses the per-sent-chunk locator; end-to-end pin asserts no recovery |
| F5 | gated on `should_build_locator_text`; None and 0 semantics defined |
| F6 | main locator built once with a chunk map (exact parity) |
| F7 | Stage-2 unit = one evidence index; both evidence strings from one merge; split by header |
| F8 | text-only calls only with image batches; recovery when no image batch produced evidence |
| F9 | no call for an empty text-only block |
| F10 | per-batch supporting-text fallback listed as a behaviour change |
| F11 | `image_specs=[]` pinned |
