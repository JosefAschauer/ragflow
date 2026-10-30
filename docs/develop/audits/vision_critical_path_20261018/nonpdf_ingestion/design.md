# Lab ingestion of EPUB documents, text and region-only vision (design, 2026-10-30)

From `enumeration.md` with its review r1 amendments (`review_enumeration_r1.md`, READY WITH FIXES). TIER complex.
Operator decision 2026-10-30: build non-PDF ingestion now; TCM still needs `artifact_enrichment` and `visual_graph`
before its EPUBs can be re-parsed.

## Scope

EPUB only (`naive`/`general`, a `.epub` name, upload type `doc`). Other `naive` branches stay refused by the parser
pair: docx and markdown call `VisionFigureParser` (parse-mode `LLMBundle` deny) and markdown fetches remote images,
csv/xlsx positions are sheet-based, `.doc` needs a Tika server, so each gets its own slice. VISUAL (image files,
parser `picture`) stays out of scope.

## Hard facts (verified 2026-10-30; file:line in the enumeration and its review)

- Fork: one task `(0, 100000000]` for a non-PDF (`_queue_tasks`/`new_task`); the EPUB branch ignores the page range;
  chunk pseudo-page = index + 1; vision for a non-PDF iff the effective `vision_adaptive_scope` (else text-only);
  with it, region units only, no rendering, no-candidate success, all-images-failed raise.
- Lab: stops N1-N11 (enumeration §2). Plan mode loads `vision_rag` and `task_service` and can evaluate the fork's
  gate without the executor. Region object reads and `checkRegionUnit` already work for any captured `img_id`.
- The EPUB branch's imports (stdlib, PIL, bs4, chardet) are in the lab runtime and already loaded with `naive`.

## Design

### 1. Plan mode (`canonical_plan.py`)

1. Parser pair (N1): admitted = (`naive`/`general`, a local layout parser, `type == "pdf"` and a `.pdf` name) **or**
   (`naive`/`general`, a `.epub` name, any `layout_recognize`: the EPUB branch never reads it). Everything else keeps
   `parser:<id>/<layout>`.
2. Vision gate (N2): `vision_admission` decides like the fork: the vision step runs iff the effective config enables
   vision **and** (`doc["type"] in {pdf, visual}` or `vision_rag.vision_adaptive_scope(config)`)
   (`_supports_vision_sidecar_indexing`, `task_executor.py:1062-1079`, pinned equal on a table of type × flag). When
   it does not run there is no vision refusal and no settings (an EPUB without the flag in a vision dataset is
   text-only, as in the fork). When it runs, the existing model-ref and sparse refusals apply unchanged.
   `vision:non_pdf` is removed: a non-PDF that is not an EPUB is already refused by the parser pair, and an EPUB is
   now decided by the fork's gate.
3. `figure_description` (`:411-415`): not raised for an EPUB (the branch never calls `VisionFigureParser`); unchanged
   for PDFs.
4. All other stage refusals (`raptor`, `structure_compile`, `artifact_enrichment`, `visual_graph`, `llm_extras`,
   `parent_chunks`) apply to an EPUB unchanged.
5. The plan's vision flag and settings for an admitted EPUB are the same four recorded settings as for a PDF.

### 2. Parse reader (`canonical.py`)

1. N5: `parser_id` naive/general and the name ends in `.pdf` **or** `.epub`.
2. N6: the local-layout check applies to PDFs only.
3. N4: a PDF keeps `0 ≤ from < to ≤ 100000`; an EPUB task must be exactly the fork's `(0, 100000000)` (the only
   range `_queue_tasks` emits for it), anything else `task_pages`.
4. Caps unchanged: `MAX_CHUNKS` 10,000, `MAX_OBJECTS` 2,048, `MAX_OBJECT_BYTES` 32 MiB aggregate, `MAX_OUTPUT` 64 MiB.
   An EPUB whose surviving images exceed them fails the range with `object_limit` (fail closed). The fork drops
   images past its own per-spine/stack/size limits and keeps going; the lab's aggregate bound is stricter: recorded
   lab gap, named in the ledger's deferred refusals, with the failing document's message naming the limit.

### 3. Index reader (`canonical_index.py`)

1. N7: vision inputs admitted for (`type == "pdf"`, `.pdf`) or (`type == "doc"`, `.epub`). `vision_decision` stays
   the fork's own predicate (`is_vision_enabled` and `_supports_vision_sidecar_indexing`), so an EPUB without the flag
   must arrive without vision inputs (existing `vision_inputs` check).
2. N8: the same page rule as §2.3.
3. Region object reads: unchanged (`object_keys`).

### 4. Go (`forkrun`, `forkindex`)

1. N3 (`runOnlyChecks`): the vision span bound applies to PDF ranges. For a non-PDF (the plan's task type is not
   `pdf`), the vision range is the fork sentinel and is admitted; the bound that matters is the chunk count
   (`MAX_CHUNKS`), enforced by the canonical result.
2. N9/N10 (`initVision`, `classifyVisionUnits`): the vision attempt gains `PageUnits bool` (true for PDF/VISUAL
   tasks, false otherwise; set by `forkrun` from the task type). Without page units: no page-unit ids are allocated
   and the 65,536 span bound does not apply; region and structural ids are classified as today (structural ids need
   block positions inside the range; an EPUB has none). A page-kind vision point is then refused (no such id).
3. N11: unchanged. Region points carry `page_num_int = [index + 1]`, inside `(0, 100000000]`, equal to the chunk's
   `RegionPage`.
4. Ledger, progress and resume: unchanged (`ledgerID` hashes the sentinel bounds; progress prints the fork's
   `Page(1~100000000)`).

### 5. Docs

Rebase prompt: the admitted scope (EPUB text, EPUB region-only vision under adaptive scope), the removed
`vision:non_pdf`, the `figure_description` scoping and the object-budget gap. Ledger deferred refusals: non-PDF
narrowed to "naive branches other than EPUB, VISUAL", plus the EPUB object-budget gap.

## Shape table

| # | case | expected | pin |
|---|---|---|---|
| P1 | EPUB, vision off | admitted, `vision` false, one range `(0, 100000000)` | plan unit |
| P2 | EPUB, vision on, flag off | admitted text-only: no vision refusal, `vision` false | plan unit |
| P3 | EPUB, vision on, flag on, valid ref + sparse | admitted, `vision` true, the four settings | plan unit |
| P4 | EPUB, flag on, legacy ref / bm25 | `vision:legacy_model` / `vision:sparse_mode` | plan unit |
| P5 | EPUB with layout `MinerU` (non-local) | admitted | plan unit |
| P6 | EPUB, DeepDOC + tenant `img2txt_id` | no `figure_description` | plan unit |
| P7 | PDF, DeepDOC + `img2txt_id` | `figure_description` (unchanged) | plan unit |
| P8 | docx / md / txt, vision on or off | `parser:naive/<layout>` only (no `vision:non_pdf`) | plan unit (existing pins updated) |
| P9 | EPUB with `parent_child` / `raptor.do_raptor` / enrichment / visual graph | those refusals | plan unit |
| P10 | gate table: type {pdf, visual, doc} × flag {on, off} | equals the executor's `_supports_vision_sidecar_indexing` | lab-image test against the vendored executor |
| R1 | parse reader: `.epub` with `(0, 100000000)` | parses (lab image, a generated EPUB with text and one image) | canonical unit |
| R2 | `.epub` with another range; `.docx` | `task_pages`; `unsupported_parser` | canonical unit |
| R3 | `.epub` with layout `MinerU` | admitted by the reader | canonical unit |
| R4 | EPUB whose images exceed 2,048 objects or 32 MiB | `object_limit` (fail closed) | canonical unit |
| I1 | index reader: EPUB vision inputs with the flag | `vision_decision` runs; region points with `page_num_int [index+1]` | index-vision unit (lab image, stub encoder) |
| I2 | EPUB vision inputs without the flag | `vision_inputs` | index-vision unit |
| I3 | EPUB with the flag and no image chunk | vision step ends with no points, success | index-vision unit |
| G1 | `runOnlyChecks`: vision EPUB range `(0, 100000000)` | admitted; PDF range > 65,536 still refused | forkrun unit |
| G2 | `initVision` without page units: sentinel range | no page ids, no span refusal; region id admitted with page `index+1` | forkindex unit |
| G3 | page-kind point on a no-page-unit attempt | refused | forkindex unit |
| G4 | `PageUnits` set from the task type (pdf → true, doc → false) | as stated | forkrun unit |

## Acceptance (operator OK needed: lab data, GPU encodes)

On a throwaway dataset of the `ingest-check` tenant: a small EPUB with text and two images, (a) vision off → parsed
text-only, chunk count = the fork parser's; (b) vision on, flag off → text-only; (c) vision on, flag on → region
points = image chunks, retrieval returns them. Then delete the dataset.

## Deploy

Sidecar + binary together, 0 active ingestion **before** the merge into the main checkout, api/admin/ingestor
recreate, smoke, log scan.

## Review r1 amendments (`review_design_r1.md`, Grok, SHIP WITH FIXES) — these override the sections above

1. **`PageUnits` on both attempt structs** (High): `forkrun.VisionAttempt` (`runner.go:90-102`) and the gateway's
   attempt (`forkindex/gateway.go:115-118`), copied in `newGateway` (`sidecar.go:345-352`). The zero value must not
   weaken a PDF: the field is set explicitly by `visionAttempt` (`runner.go:574`), and every existing PDF test fixture
   that builds an attempt sets it true (`visiongateway_test.go:42`, `forkrun/vision_test.go:544`). An unclamped PDF
   `ToPage = 100000000` with `PageUnits` true stays a span refusal (cell G5).
2. **The document type comes from `in.Doc.Type`** (High), passed into `runOnlyChecks` and `visionAttempt`; no new
   `PlanResult` field.
3. **One EPUB predicate** in plan, parse reader and index reader: parser `naive`/`general`, `type == "doc"`, name ends
   in `.epub` case-insensitively.
4. **The span waiver and the page-id skip are both exactly `PageUnits == false`**; `PageUnits = type in {pdf, visual}`
   (visual is not admitted in this slice, but must keep page units if a later slice admits it).
5. **P8 split**: a docx/md/txt with vision off → `["parser:naive/<layout>"]`; with vision on and the flag off →
   `["parser:…"]`, `vision` false; with the flag on and a valid ref → `["parser:…"]` and the vision decision the fork
   makes (vision true, settings) — the parser refusal already stops the document; with the flag on and a legacy ref /
   bm25 → `["parser:…", "vision:legacy_model" / "vision:sparse_mode"]`. **P10** pins `is_vision_enabled(config) and
   _supports_vision_sidecar_indexing(task)` over type {pdf, visual, doc} × flag × enabled.
6. **PDF regression cells** (new, existing tests kept): G5 above; R5 parse reader PDF `to_page 100001` → `task_pages`;
   R6 parse reader PDF layout `MinerU` → `unsupported_parser_model`; I4 index reader PDF `to_page 100001` (existing pin
   kept).
7. **Output cap**: R7 a canonical result over `MAX_OUTPUT` → `output_limit` (pinned).
8. Recorded (Low): the EPUB branch reaches no model and no network; a crafted OOXML embed member inside an EPUB could
   be re-chunked and fail closed when `img2txt_id` is set (`naive.py:1190-1201`); no change in this slice.
