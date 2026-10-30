# Lab support for `vision_adaptive_scope` (enumeration, 2026-10-30)

Enumeration only (first-shot rule: reviewed before any design or code). Operator decision 2026-10-30: add
adaptive-scope support to the lab, after the TCM copy's first dataset save was refused with 102 "the lab's vision
runs refuse these settings (vision:adaptive_scope) … (lab refusal fork_vision_settings_unsupported)" (row unchanged;
evidence: session scratchpad `tcm_put.json`, GET before/after byte-identical). TCM stores `vision_adaptive_scope:
true` (copied from production).

## 1. What the fork does with the flag

`vision_rag.vision_adaptive_scope(parser_config)` = `bool(parser_config.get("vision_adaptive_scope", False))`
(`vision_sidecar/vendor/rag/utils/vision_rag.py:372-381`). Read on the effective vision config
(`_effective_vision_parser_config(task)`) at three places, all in `vendor/rag/svr/task_executor.py`, nowhere else in
the vendored runtime (retrieval, answer and grounding never read it):

- **A. Page-unit skipping (PDFs)**, `:1368`: `if native_pages or vision_adaptive_scope(cfg):` then
  `skip_pages = _native_prose_context_pages(chunks, source_pages, native_pages) - region_pages`.
  `_native_prose_context_pages` (`:1174-1203`) returns `(native - unresolved) & <third argument>`, here
  `& native_pages`. When `native_pages` is empty the result is empty, so the flag changes nothing; when it is
  non-empty the branch runs without the flag. **For PDFs the flag is a no-op** (claim to be checked by the review).
- **B1. Sidecar support for reflowable documents**, `_supports_vision_sidecar_indexing` (`:1062-1079`): PDF and
  VISUAL tasks always; any other type only when the flag is on (region-only sidecar: stored embedded images become
  page-less vision units, no page rendering). Its caller `:3260` (`vision_required = vision_enabled and
  _supports_vision_sidecar_indexing(task)`) decides whether the vision step runs.
- **B2. Zero points accepted**, `:1687-1693`: a non-PDF/VISUAL document with the flag and no region candidates
  (`_region_chunk_candidates(chunks)` empty) ends without vision points instead of raising "Vision RAG is enabled
  but no vision points were generated."

Without the flag, a reflowable document in a vision dataset runs text-only in the fork (B1 false → no vision step).

## 2. Where the lab refuses it

| # | Site | Role |
|---|---|---|
| L1 | `vision_sidecar/canonical_plan.py:341-342` (`vision_admission`) | run-time refusal `vision:adaptive_scope` for every document of a vision-enabled config |
| L2 | `vision_sidecar/canonical_plan.py:339-340` | `vision:non_pdf` for every non-PDF document of a vision-enabled config, flag or not (stricter than the fork, which runs such documents text-only without the flag) |
| L3 | `internal/forksettings/vision.go:30-31` (`VisionAdmission`, the Go port of L1's settings-level part) | save-time refusal; caller `internal/service/dataset/fork_vision_settings.go:173` (the refusal TCM hit) |
| L4 | `vision_sidecar/canonical_index.py:432-455` (`vision_decision`) | no adaptive refusal: uses the fork's `_supports_vision_sidecar_indexing` and `is_vision_enabled`, then `executor.run_vision_sidecar` (`:813`) verbatim, so A/B1/B2 run as the fork once admitted |
| L5 | `internal/service/dataset/fork_vision_settings.go:89` `visionRunKeys` | the flag is a run key: a change takes the vision write path (settings generation, propagation); not a refusal, stays |
| L6 | null rule (`go_lab_rebase_prompt.md:1799-1805`, `fork_vision_settings_null`) | a null/absent flag is refused on save; stays (independent of support) |

Pins that assert the refusal and change with support: `internal/forksettings/vision_test.go:37-38`;
`internal/service/dataset/fork_vision_settings_test.go:336-337` ("adaptive scope the run refuses");
`vision_sidecar/test_canonical_plan.py:527`, `:543-544`; `vision_sidecar/test_canonical_admit.py:185` (to read);
the settings golden `vision_sidecar/testdata/fork_settings_golden.json` / corpus (24 + 4 mentions; whether any case
records the refusal, to read). Docs: `go_lab_rebase_prompt.md:1205`, `:1251` (recorded deviation "the plan refuses
`vision_adaptive_scope` (the fork would only drop page units)", from `9c9aa99f5` Gate V slice 4a), `:1799`.
Frontend `web/src/pages/dataset/setting/fork-profile/form-defaults.ts:131` (`false`) and `form-schema.ts:266`
(nullish boolean): a control and default exist; no frontend refusal.

## 3. Options (for the design, not decided here)

- **Leg A only**: drop L1 and L3 (and their pins and the recorded deviation). Admits the flag for PDFs (a no-op by
  §1 A) and unblocks the TCM save. Non-PDF documents stay refused by L2 exactly as today, so no behavior changes
  for any document the lab runs now. Small; Go + sidecar plan + docs.
- **Leg B (reflowable region-only)**: additionally admit non-PDF documents when the effective flag is on (lift L2
  for them) and run the fork's region-only pass. Open questions (unverified): whether Go's vision run inputs
  (source object, page images, object keys, the paired byte cap) assume a PDF; whether region images
  (`_load_region_vision_units` `:855-885`, `settings.STORAGE_IMPL.get` of each chunk's `img_id`) are already
  served by the index worker's object reader for PDFs (they run for PDFs too); whether the gateway admits vision
  units without a page; which reflowable parsers the lab admits (the fork profile is PDF-only for stages today,
  per handover r44 "Fork stage admission is PDF-only"). Larger; needs its own enumeration of the Go run path.
- **L2 strictness without the flag** (non-PDF in a vision dataset refused where the fork runs it text-only) is a
  separate pre-existing gap; recorded, not part of this item unless the design folds it in.

## 4. Facts to settle in review

1. §1 A's no-op claim (the third argument of `_native_prose_context_pages` and the `& region_pages` intersection
   in its body, with `native_pages` passed).
2. That L1-L3 are the only refusal sites (Go ingestion `internal/ingestion/forkrun` takes the plan's refusals;
   `ErrNotAdmitted`, `runner.go:40`).
3. Settled (read-only SELECT on the lab DB, 2026-10-30): TCM `415b04a6…` holds 34 PDF and 21 EPUB documents
   (`suffix epub`, `type doc`). With the flag on, production runs region-only vision for those EPUBs (§1 B1), so
   Leg B is needed for TCM parity on any lab re-parse of an EPUB; Leg A alone only unblocks the save.
4. For Leg B: the Go run path from plan admission to the index request for a non-PDF document (inputs, caps, the
   gateway's vision-unit admission, object reads of chunk images), listed with file:line.

## Review r1 (`review_enumeration_r1.md`, Grok, NOT READY for Leg B; Leg A verified) — amendments

- §1 A verified on the vendored executor and on production (`ragflow_p1/rag/svr/task_executor.py:1379-1384`, same
  lines). `_native_prose_context_pages` returns `(native - unresolved) & <third parameter>`; the call passes
  `native_pages`. The old layout gate `_textual_only_pages` (`:1143`) has no production caller, so the recorded
  deviation `go_lab_rebase_prompt.md:1251` ("the fork would only drop page units") describes removed behavior.
- §2: L1-L3 are the only emitters of `vision:adaptive_scope` and `vision:non_pdf`; `forkrun.Runner.Run` forwards
  `plan.Refused` (`runner.go:239-240`). Pins asserting the token: `internal/forksettings/vision_test.go:37-38`,
  `internal/service/dataset/fork_vision_settings_test.go:336-337`, `vision_sidecar/test_canonical_plan.py:527`,
  `:543-544`. `test_canonical_admit.py:185` follows `plan()`; the settings golden and corpus hold the key only.
  `_load_region_vision_units` is `:857-897`.
- **Leg B is a different item: lab ingestion of non-PDF documents.** Besides L2, an EPUB is refused by the parser
  pair (`canonical_plan.py:374-377`, even with vision off), the parse reader (`canonical.py:123-127` page cap,
  `:135` `.pdf` name) and the index reader (`canonical_index.py:179-180` `unsupported_type`, `:184-188` page cap);
  the fork's non-PDF task range is `(0, 100000000]` (`task_service.py:690-691`), over the readers' 100,000 and the
  vision gateway's 65,536-page bounds (`runner.go:385-389`, `visiongateway.go:59-61`); the gateway admits a vision
  unit only with a page inside the task window (`visiongateway.go:333-344`, `:375-376`), and EPUB image chunks carry
  pseudo-page `chunk_index + 1`. `figure_description` and `parent_chunks` are not PDF-scoped
  (`canonical_plan.py:414-415`, `:425-426`). Full findings in the review.

## Decision and Leg A design (2026-10-30)

Leg A now (unblocks the TCM save; no behavior change for any document the lab runs, by §1 A). Leg B is recorded as
the separate item "lab ingestion of non-PDF documents (EPUB), incl. the adaptive-scope region-only vision leg", to
be enumerated from the review's §4 path; until then TCM's 21 EPUBs cannot be re-parsed in the lab (as today).

Leg A changes:
1. `vision_sidecar/canonical_plan.py` `vision_admission`: drop the `vision:adaptive_scope` refusal and the "and no
   adaptive scope" docstring clause; L2 (`vision:non_pdf`) stays.
2. `internal/forksettings/vision.go` `VisionAdmission`: drop the same refusal and its mention in the doc comment.
3. Pins: the four sites above change from "refused" to "admitted": a PDF with the flag on is admitted with the same
   settings as without it (plan and Go), and an every-refusal-in-order case keeps its other tokens. The settings
   update test case "adaptive scope the run refuses" becomes an admitted save. A non-PDF with the flag on is still
   `vision:non_pdf` (pin, so L2 is not lifted by accident).
4. Docs: `go_lab_rebase_prompt.md:1205`, `:1251`, `:1799` and the plan's invariant text name the flag as admitted
   for PDFs (a no-op there, `native_pages or flag` with the intersection on `native_pages`); the non-PDF leg is the
   open item above.
5. Deploy: sidecar + binary together (plan mode and Go admission must agree), 0 RUNNING, api and ingestor recreate.
   Then the TCM save (operator script, unchanged).
