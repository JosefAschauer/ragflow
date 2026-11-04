# P2b design: captionless EPUB images stop copying their donor section where vision indexes (2026-11-04, r4)

r4 folds codex design review r3 (`review_p2b_design_r3.md`, SHIP WITH FIXES; R3-1..R3-8 applied by the main session,
marked [R3-n]; no further review round, operator 2026-11-04 "fold fixes, implement"). r3 after review r2
(`review_p2b_design_r2.md`; R2-1..R2-10, marked [R2-n]); r2 after review r1 (`review_p2b_design_r1.md`; F1-F10, marked [Fn]).
Review files: `review_p2b_design_r{1,2,3}.md` beside this design.
Branch `lab/p2-epub-images` @ `13638d1e6` (worktree `/home/jo/rf/ragflow_go-p2epub`, not yet on rc3 `c71bb283b`).
Inputs: `p2b_facts.md` (facts 1-3 incl. the F1 amendment, not restated), `p2_rc49_design.md` (binding, r1/r2 amendments),
`p2_mutation_log.md`, `review_p2_diff_r2.md`, handover r54 Part 2. Paths are under `vision_sidecar/vendor/` unless they
start with `vision_sidecar/`, `docs/` or `internal/`. Nothing here was exercised at runtime; §4 is what exercises it.

**Operator decisions.** (2026-11-03, F1) "A only where vision indexes": a captionless image gets empty text only when the
effective EPUB vision gate is on, so a region unit will be built for it; otherwise it keeps today's fallback text. Prod
effective flag (fact 2 amendment): TCM on (78 EPUBs); Psychology (28), History (3), TCM Test (1) off. (2026-11-04, R2-7)
"count and report": a region image skipped because `id2image` returned None is counted and shown in the progress message
and the log on both runtimes (§3b). On the lab side "progress message" means the index Step text, which goes to the
ingestion lifecycle event (`forkProgress.Step`, `fork_document.go:208`) and the ingestor log; Go runs never write
`document.progress_msg` (`go_migration_execution.md:285-291`) [R3-7]. (2026-11-04, Q6.4) the lab report travels as a new
index-result field in this slice.

## 1. Impact checked

**Rule and readers of the image chunk's text and ordinal.**
- Writer, one: `_epub_chunks` (`rag/app/naive.py:154-216`): `run_first` `:194`, fallback block `:196-203` (`above -= 1`
  `:200`, `below += 1` `:203`), context `:204-206` via `_epub_image_context` (`:129-151`, sole caller `:205`; appends a whole
  split part before checking the budget, `:139-141`, `:148-150` [F2]), `tokenize_table` `:209`, ordinal `:210`,
  `captionless += not text.strip()` `:207`. Sole caller `chunk` (`naive.py:1535`; message/WARNING `:1537-1539`), which reads
  `image_context_size` at `:1272`. CodeGraph `callers` on both: no other caller.
- Pipeline readers: `chunk_identity` (`rag/utils/chunk_identity.py:23-43`; callers `task_executor.py:1869`,
  `chunk_service.py:242`, `document_service.py:2337`; the ordinal passed is `"<from_page>:<index>"`, review r2): empty-text
  image chunks stay distinct. Embedding PB-3 in both embedders [F3]: `task_executor.embedding` `:2244-2253` and
  `EmbeddingService.embed_chunks` (`task_executor_refactor/embedding_service.py:81-84`; the lab index calls it,
  `vision_sidecar/canonical_index.py:783`). Region vision: `_region_chunk_candidates` `:615-636` (text not read),
  `_load_region_vision_units` `:857-897` (copies the text; **skips silently when `id2image` is None, `:866-868`** [R2-7]),
  vision sparse input = doc name + unit text (`:1506-1510`) [F4]. Collapse: `_candidate_key` `search.py:220-234`
  (`vision_scope_kwd == region` keys by region whatever `prefer_regions`, `:230-233`; same-key candidates fuse in
  `add_branch` `:1370-1379`, review r2 [R2-10]), loops `:376-392`, `:637-669`, `:783-803`. Locator text [F4, verified in
  review r1]: `dialog_service.py:2359-2374` → `vision_pipeline.py:2596-2599`, `:3503-3505` skip empty → "[no locator text
  available]".
- Seam and Go [F8]: `vision_sidecar/CANONICAL.md:25` and `canonical.py:354` accept `""`; parse compute stops before embedding
  (`canonical_bootstrap.py:451-452`). Ingest-time Go text-point reader `internal/ingestion/forkindex/gateway.go:942-968`
  accepts no-vector points (review r1); `internal/forkquery/labdata/textvectors.go:26` is the one-shot PB-3 remedy-B migration.
  Empty-text EPUB image chunks already exist on this branch (C5, R2-3); upstream Go readers of `content_with_weight` not each
  traced (SUSPECTED safe). Lab EPUB previewer `web/src/components/document-preview/epub-preview.tsx:26-28` takes only a URL.

**Gate sites (three copies today) [R2-3].** `vision_enabled = is_vision_enabled(_effective_vision_parser_config(task));
vision_required = vision_enabled and _supports_vision_sidecar_indexing(task)` at `task_executor.py:3259-3260`
(`do_handle_task`), `task_executor_refactor/task_handler.py:1041-1042` (lazy import `:1036-1040`), and the lab's
`canonical_index.vision_decision` (`vision_sidecar/canonical_index.py:437-439`, through the executor module; CodeGraph misses
it; its `required != (vision is not None)` guard `:441-442` fails closed as `vision_inputs`). For an EPUB
`_supports_vision_sidecar_indexing` (`:1062-1079`) is `vision_adaptive_scope(_effective_vision_parser_config(task))`
(`vision_rag.py:372-381`, default false). `_effective_vision_parser_config` (`:427-459`; callers: `resolve_vision_runtime`
`:463`, `_vision_page_dpi` `:917`, `_vision_frame_parser` `:922`, `_supports_vision_sidecar_indexing` `:1079`,
`run_vision_sidecar` `:1691`, `do_handle_task` `:3259`, `canonical_index.py:438`, 6 tests) applies the KB value of every
`VISION_PARSER_CONFIG_KEYS` member (`vision_rag.py:286-310`) over the doc snapshot; doc opt-out `:436`, `:458`. The lab plan's
`canonical_plan.effective_vision_config` (`:316-328`) is a copy pinned equal (`test_canonical_plan.py:776-782`); plan vs
index equality is pinned at `:783-792`.

**Chunk-time merge sites.** `chunk_builder.py:92-99` (`merge_table_parser_config_from_kb(ctx.raw_task)` →
`merge_ocr_parser_config_from_kb` → `grouping_effective_parser_config`; the default fork path and the lab path via
`canonical_bootstrap.load_chunk_service` `:369-467` → `ChunkService.build_chunks`) and `task_executor.py:1778-1782`
(legacy, no grouping copy). **`merge_table_parser_config_from_kb` returns `task["parser_config"]` itself for non-table
parsers** (`table_es_metadata.py:35-36`, verified by the main session); only the OCR merge copies (`ocr_config.py:126`) [R2-6].
Callers (review r2): `merge_ocr` — `task_executor.py:1779`, `chunk_builder.py:93`, `canonical_plan.py:450` (mirror, tests
`children_delimiter` only), tests; `merge_table` — `task_executor.py:1778`, `:3322`, `chunk_builder.py:92`,
`post_processor.py:72`, `canonical_plan.py:450`, tests. `parser_config_after_merge` recordings (`chunk_builder.py:118`,
`task_executor.py:1804`) feed the same-path `ContextComparator` (`comparator.py:487-525`) and a spike diagnostic; no golden;
the lab discards them (`NullRecordingContext`, `canonical_bootstrap.py:364-367`, `canonical.py:402`). Direct `naive.chunk`
callers that bypass both merges [R2-8]: `document_service.doc_upload_and_parse` (`:2321-2329`, no vision step),
`FileService.parse` (`file_service.py:722-726`, fixed `parser_config`, no vision), `post_fix.py`, unit tests.

**Counter path (new, [R2-7]).** Writer: the skip at `_load_region_vision_units` `:866-868`. Callers: `build_vision_points`
`:1346` (signature `(task, binary, chunks, vision_model, sparse_model, progress_callback=None)` `:1282`), tests
`test_task_executor.py:907`, `:938`. `build_vision_points` callers: `run_vision_sidecar` `:1669`, 6 vendored tests, the lab
C15 harness (`test_canonical_index_vision.py:1143-1160`, direct call). `run_vision_sidecar` (`:1631`; returns None, bare
returns `:1689`, `:1694`; emits `progress_callback(msg=…)` `:1677-1680`, `:1703`) callers: `do_handle_task` `:3300`,
`task_handler.py:1049`, lab `canonical_index.py:814` (with `ProgressRecorder.progress` `:422-426`, which **keeps only negative
progress**), lab tests `:479`, `:1024`, `:1107`. Result wire: `serialize_index_result` (`canonical_index.py:848-876`),
Go `IndexResult` (`internal/visioncanonical/index.go:149-165`), consumed by `Runner.Run` (`internal/ingestion/forkrun/
runner.go:330-347`; Step text `:338-339` with `tocReport` `:521-527` as the pattern). CodeGraph callers: `vision_decision` ←
`canonical_index.index` `:752`, `test_canonical_index_vision.decision` `:695`; `serialize_index_result` ← `canonical.run_index_mode`
`:451`, `test_canonical_index_toc.py:403`. `id2image` (`base64_image.py:189-212`, 15 callers) is not changed; it returns None
for an invalid id, a missing/empty object or a decode error; it catches `Exception` only. `img_id_exists` (`:215`) **does**
have runtime callers through `thread_pool_exec` (CodeGraph misses them): `task_executor.py:1886`, `chunk_service.py:250`,
`artifact_enrichment.py:1072`; chunk build fails closed on a stale `img_id`, in the lab against the capture's `obj_exist`
(`canonical.py:259-262`) [R3-4]. The counter therefore sees only loss after upload: an object deleted or emptied later, a
storage read error, or a decode error. In the lab a **missing** object makes the gateway answer 403/500
(`visiongateway.go:455-480`) and `Storage.get`/`Gateway.get_object` raise `SideEffectDenied` (a `BaseException`,
`canonical.py:40`), which escapes `id2image` and fails the range; only zero-length or undecodable objects reach the lab
counter [R3-2] (pre-existing divergence from the fork, which skips). `_load_structural_region_vision_units` (`:1344`) skips on
page-crop conditions (`page_image_map`, `frame_pages`, `_crop_page_region` None), never on `id2image`: the counter covers the
stored-image loader only, structural crops are out of its scope.

## 2. Shapes

| Shape | Duplicate text | Text-only retrievability | Collapse, text loop `prefer_regions=False` (chat) | Collapse, `prefer_regions=True`; region unit [F5] | "Image chunks" + one ordinal | Tests |
|---|---|---|---|---|---|---|
| **A-gated** (recommended): captionless → `""` iff the gate is on; else today's fallback; context applies either way | None at context 0 where gated; off datasets keep today's copy. Context on: whole split parts (§3) | Gated: vision only, via the region unit, **when it is built**; a skipped region (`id2image` None) is counted and reported [R2-7]. Losses on gated datasets [F4]: (a) no locator prose for a vision-cited captionless image; (b) doc-name-only vision sparse input when vision sparse is on (magnitude not checked); (c) a text hit on the donor prose brings no figure | Unchanged | Unchanged; the image chunk and its region unit share the region key and fuse, as today | Exact fit | Existing fallback tests stay as the off half [F7]; on twins added (§4) |
| **B** captionless image shares the donor's pseudo-page | Stored twice | Yes | One survivor per page in the text loop = best score (fact 1); the shorter image chunk usually erases the donor's other sections; plus the image's region unit (keys by region) → two candidates [R2-10] | The image text chunk and its region unit share `doc::region::<img_id>` and fuse (`:230-233`, `:1370-1379`); the donor keys by page → two candidates, duplication intact [R2-10] | Breaks one ordinal per chunk; `test_canonical.py:1019`, C8/M8 red | C8, lab `:1019` |
| **C** attach the image to the preceding text chunk's `img_id`, no twin | None | Yes | One candidate (text chunk keys by page) | The text chunk keys by page, its region unit by region → two candidates with the same 512-token text | Re-opens E8: `P, img1, table, img2` (R2-2 shape) → two images, one `img_id` field; `test_canonical.py:1035` red; C1/M1 split | C1, C14 `:1035`, C15 |

## 3. Recommendation: A gated on the vision decision, one rule, one derived key

Premise: an empty-text image chunk is retrievable only through its region unit, which for an EPUB exists only when
`vision_required` is true. The chunker takes the gate's own boolean; an absent value means fallback. B and C rejected as in r1.

Plumbing (design, not code):
1. **One gate function** [R2-3], e.g. `epub_vision_indexes(task) -> bool` beside `_supports_vision_sidecar_indexing` in
   `task_executor.py`, body = the two-line expression. **All three** gate sites call it: `:3259-3260`, `task_handler.py:1041-1042`,
   and `canonical_index.vision_decision` `:437-439` (as `executor.epub_vision_indexes(task)`; its `vision_inputs` guard
   `:441-442` stays). `vision_required` keeps its meaning for PDFs.
2. **One derived key**, e.g. `parser_config["epub_vision_indexes"]`, attached at both merge sites by one helper in the
   `merge_*_parser_config_from_kb` pattern. **Write order** [R2-6]: compute the boolean from the raw task (its `type`,
   `parser_config`, `kb_parser_config`), then attach it to the **copy returned by `merge_ocr_parser_config_from_kb`**, never to
   `merge_table`'s return (the task's own dict) and never before the OCR merge at the legacy site; `task["parser_config"]`
   stays unchanged (cell P8f). `chunk_builder` imports the helper lazily like `task_handler.py:1036-1040` (lab parse mode
   already imports the executor, `canonical_bootstrap.py:387`). Not copying the raw vision keys: a caller bypassing the merge
   would then read a stale doc snapshot.
3. **Reader**: `naive.chunk` reads the key beside `image_context_size` (`:1272`), `bool(parser_config.get(..., False))`, and
   passes it to `_epub_chunks`; the fallback condition becomes `if not text and run_first and prose and not vision_indexes:`.
   F3/F4/R2-3 logic stays for the off case. The lab path needs no own plumbing (vendored `chunk_builder` on
   `task["kb_parser_config"]`); `canonical_plan.effective_vision_config` stays a pinned copy.
4. Direct `naive.chunk` callers (`doc_upload_and_parse`, `FileService.parse` [R2-8], `post_fix.py`, tests): key absent →
   fallback, the designed outcome (neither API path runs vision; settled in review r2).

Can the parse disagree with the gate? (1) Same `task` dict within one run → consistent. (2) Gate on, runtime missing:
`run_vision_sidecar` raises at `:1661-1664`; the fork settles the failed parse with a best-effort purge
(`document_service.py:1656-1661`, review r2), the lab leaves cleanup to Go (`canonical_index.py:493-509`): visible failure,
universal purge UNVERIFIED (pre-existing). (3) [R2-1] Plan and parse are **two Go requests**: the plan request carries
`kb_parser_config` at top level (`canonical_plan.py:21`), the parse request only inside `task` (`canonical.py:129` rejects a
top-level key), so no in-request comparison exists. Consistent by construction in Go: `planConfigs` `runner.go:258` feeds both
`planRequest` `:260` and `forkTask` `:322`, and parse (`:323`) and index (`:330`) share one task map; drift fails closed at
index time (`vision_inputs`, `canonical_index.py:441-442`). P9 becomes a **Go unit pin** (chosen over citing the guard alone:
the guard fires only at index time, after the parse already wrote chunks with the key; the pin catches the drift where it
would be introduced and documents the invariant; today only `plan_manual_test.go` constructs these, so the pin is new and
unit-tier). (4) Flag toggled after the parse: frozen like any parser_config; re-parse restores. (5) Doc opt-out: in the rule.

**Fact 3: record, do not fix [F2].** The context walk adds whole split parts (`_CONTEXT_SPLIT_RE` `:123`) before checking the
budget, so a one-sentence section or one without a split delimiter is copied in full into every image of a run. Accepted:
the size is 0 on all four datasets. P2 pins the multi-sentence bound; P2b pins the one-sentence case as documented behaviour.

### 3b. Skipped region images: count and report [R2-7]

**Where counted.** In the only writer, the loop at `_load_region_vision_units` `:862-869`: for each region candidate whose
`id2image` is None, record `(chunk id, img_id, text empty?)` instead of a bare `continue`. The report is
`{"candidates": M, "skipped": N, "skipped_without_text": K}` and one WARNING carries the counts and **at most the first 20
img_ids** (`"N of M region images skipped: image unavailable (K without text, unretrievable); img_id=… (+R more)"`). The
cap keeps lab index mode inside the 64 KiB stderr budget (`caller.go:82-87`, `sidecar.go:50`; no log handler there, so the
WARNING goes to stderr via `logging.lastResort`) [R3-5].

**What is counted: every skipped region chunk, with the empty-text subset reported.** Reasons: the skip is one code path
with one meaning (a chunk references an image storage cannot return), and a captioned chunk that loses its region unit is
also a lost vision point, only masked by its text; scoping to "gated empty-text" would need the chunker's key at index
time, which the region loader does not have, while "text empty" is a property of the chunk itself; K is the dead-chunk
number the operator asked for, N-K is the masked loss. Both come from the same loop. No doc-level hard-fail is added: the
existing one (`:1677-1697`) fires only when no point at all is built, and a skip is reported, not fatal.

**Reach of the new message (every writer it reaches).** `_load_region_vision_units` runs for every vision-indexed document
with region candidates: PDF figures/tables carrying `img_id` as well as EPUB image chunks, on all three `run_vision_sidecar`
callers (`do_handle_task` `:3300`, `task_handler.py:1049`, `canonical_index.py:814`). Kept unscoped by document type: a
silently lost vision point is the same defect on a PDF, and scoping would hide it there. To keep prod `progress_msg` clean,
the progress message and the WARNING are emitted **only when `skipped > 0`** (pinned by P10b's zero input); the lab result
field is present whenever the vision step ran, zeros included (the field is machine-read, the message is human-read).

**How it reaches the progress message.** The report travels upward without changing any positional signature: an optional
out-parameter (`report: dict | None = None`) on `_load_region_vision_units` and `build_vision_points`, filled in place; the
implementer may return a pair instead but then adjusts the 6 vendored `build_vision_points` tests and the C15 harness, and
states the choice. `run_vision_sidecar` creates the dict before any work and **returns it from every return point**, the
legitimate text-only exits `:1689` and `:1694` included (zeros), so the lab invariant below holds on the no-candidates case.
**Emission point [R3-3]:** the message and the WARNING are emitted **inside `build_vision_points`, right after the region
load at `:1346`** (it already takes `progress_callback`, `:1282`), so a later failure cannot lose them: the all-skipped raise
at `:1695-1697`, an encode failure inside `build_vision_points` (`:1492`), cancellation or errors (`:1718-1744`). Because the
dict is filled in place, the `-1` failure texts of the except handlers at `:1718` and `:1736` and the all-skipped
`RuntimeError` text **prefix the skip count when `skipped > 0`** (the all-skipped case then reads "N of N region images
skipped …; no vision points were generated"). That `-1` text is the only failure channel that reaches Go (lab:
`canonical_index.py:820-822` → fork-failure.v1).
- fork path: `progress_callback(msg=<the text above>)` (the channel of `:1677-1680`, `:1703`, which reaches prod
  `progress_msg` like the parse-time "images not stored" message) and the WARNING; returns the report (callers `:3300`,
  `task_handler.py:1049` ignore the return as today);
- lab path: `ProgressRecorder` drops non-negative messages (`canonical_index.py:422-426`), so the message cannot travel as
  progress. `canonical_index.py:814` takes the return into the outcome; `serialize_index_result` emits
  `"vision_region_skips": {"candidates", "skipped", "skipped_without_text"}`. **Presence rule [R3-1], identical on both
  sides:** present iff `vision_model_config != null && chunk_count > 0` (an empty range with vision admitted returns before
  the vision step, `canonical_index.py:771-773`, and carries no field); zeros included otherwise; a None return from
  `run_vision_sidecar` in that case is rejected by the serializer, so a dropped field is detectable. Go: add the key to
  `validateIndexResult`'s **exact top-level field list** (`index.go:279-300`) under the same presence rule, check it as
  `exactObject(raw, "candidates", "skipped", "skipped_without_text")` with non-negative ints and
  `skipped_without_text <= skipped <= candidates`, reject it when the rule says absent; struct field
  `IndexResult.VisionRegionSkips` (`index.go:149-165`) and a `regionSkipReport(result)` in the `tocReport` pattern
  (`runner.go:521-527`) appended to the index Step text (`:338-339`) when `skipped > 0`, plus a Go WARN log line with the
  same text. Wire change on both sides: `CANONICAL.md` index-result section updated, one shared golden tested in both halves
  (cross-boundary rule). F13 (no lab channel for a completed **parse**'s message) is unchanged; this is the index-time channel.

Also in the change: docstring `naive.py:155-161`; message wording of the parse message unchanged; L1 bullet
(`go_lab_rebase_prompt.md:132-135`); `p2_rc49_design.md` Shape 3 / R2-3 amended by reference; manifest re-recorded for
`naive.py`, `task_executor.py`, `chunk_builder.py`, `task_handler.py`, the test files; `canonical_index.py`, `CANONICAL.md`,
`internal/visioncanonical/index.go`, `internal/ingestion/forkrun/runner.go` (+ tests) on the lab side; the lab test doubles
of `run_vision_sidecar` that return None (`test_canonical_index_vision.py:464`, `test_canonical_index_toc.py:275`) must
return a report [R3-8]; the existing no-vision golden `testdata/go_toc_index_result.json` stays valid (field absent there);
mutation-log section "P2b". Design reviews closed at r3 (operator); implementer in this worktree after the rc3 merge, then
codex diff review.

## 4. Cells × code paths and pins (one pin per cell; each mutant must turn it red)

Unit cells use `_chunk(epub, **config)` (`test_epub_images.py:58`); "on" = the derived key true in `parser_config`.

| # | Input shape | Path | Expect | Mutant |
|---|---|---|---|---|
| P1 | `<p>Preceding.</p><img/><p>Following.</p>`, context 0, **on** | gated branch | image `""`; text chunks unchanged; message "1 of 1 stored images have no text" | `and not vision_indexes` dropped (fallback always) |
| P1-off | same, key absent (today's `_chunk`) | fallback | `"Preceding."`, no message = `test_c6_caption_sources_in_order[…<img src="pic.png"/>-Preceding section.]` as is [F7] | fallback block deleted (A unconditional) |
| P2 | on; preceding section of 3 sentences **each longer than the budget**; `image_context_size=8` | context walk from `prose_before` | **contains** the preceding section's last sentence and the following section's first; does **not** contain the section's first sentence (containment) | (a) fallback restored (whole section + context); (b) context ignored. `test_f3`'s fixture cannot be this pin |
| P2b [F2, R2-4] | on; one-sentence preceding section of 30 tokens, run of 2, `image_context_size=8` | whole-part rule | both images' text == that sentence + following head (documented repetition) | reject a part whose prospective size exceeds the budget (`num_tokens(part + upper) > size` before appending), or truncate the part → text no longer contains the sentence |
| P3 | on; captionless run of 3 between prose, context 0 | | all `""`; message "3 of 3" | first-of-run fallback restored |
| P3b | on; `P, img1, <table>, img2` (R2-2 shape) | table in the text run | both `""`; table chunk intact | fallback restored (both → `P`) |
| P3c | on; C9 fixture (`alt="A"` on `a.png` is no caption, `epub_parser.py:181-186`; then a captionless SVG image) | drop + captionless counts | `"3 of 5 images not stored: …; 2 of 2 stored images have no text …"` (existing `test_c9…` stays as the off half: "1 of 2") | fallback restored |
| P4 [F10] | on; leading `<img/>`; context 0 and `=8` with a following section of **several short sentences totalling well over 8 tokens** | `prose_before == 0` | `""`; with context: the first sentence(s) only | following fallback restored; bound dropped |
| P5 | on; table-only item before the image, context `=64` | `_TABLE_HTML_RE` feeds context only | `""` at context 0; with context no table HTML in the text | MF3 |
| P5b | on; `<p>&lt;table is an incomplete…</p>` then image, context `=64` | R2-1 predicate | that prose is the upper context | prefix check restored |
| P6 control | on; alt / title / figcaption; `alt` = file name → `""`; C16 run with context | caption path | as today; M6a, M6b, M16, M16b stay red | — |
| P6b [F9] | on; captionless image, context `=8`, prose both sides | counting rule `:207` | message **absent** | count by `not caption` |
| P7a [F3] | lab: `epub_bytes` variant with one captionless image, `EPUB_PARSE`, `kb_parser_config` `{enable_vision_rag: true, vision_adaptive_scope: true}` | `canonical.compute` (`:397`, runs no `vision_admission`) → `chunk_builder` merge → `naive.chunk` | chunk present, `content_with_weight == ""`, `img_id`, object captured | merge removed (fallback text appears); M5 at the boundary |
| P7a-twin [R2-5] | same image, the C15 fixture's **task config** (`epub_vision_request(flag=True)` puts the flag and model ref in `task["parser_config"]`, KB `{}`, `test_canonical_index_vision.py:45-47`, `:58-62`), which the rule resolves to **on** | same | `""` | merge reads the KB only (doc value dropped when the KB key is unset) |
| P7a-off [R2-9] | same, `kb_parser_config` `{}` and no flag in the doc config | merge → key false | fallback text present | fallback block deleted (A unconditional) |
| P7b [F3] | the P7a output through `EmbeddingService.embed_chunks` (stub encoder) | PB-3 refactored | the empty-text chunk is not encoded; the others are | PB-3 filter removed (`embedding_service.py:82-83`) |
| P7c [F3] | the P7a output through `build_vision_points` as C15 does (flag forced on) | region units | one region unit for the empty-text chunk | `_region_chunk_candidates` skips empty text |
| P7d [R2-3] | lab index request for the P7a output with the flag on and an admitted vision model config | `vision_decision` through the shared helper | no `vision_inputs` refusal; the region unit is built | helper inverted **alone**: `vision_decision` (calling the helper) computes `required` False while the request carries a vision config → `:441-442` raises `vision_inputs` → red; this proves the third site uses the shared function |
| P8a | task with KB `{enable_vision_rag: true, vision_adaptive_scope: true}`, doc snapshot without the keys | merge helper | key true at both merge sites, equal to the gate | merge reads the doc snapshot |
| P8b | KB on, doc snapshot `vision_adaptive_scope: false` | KB wins (`:438-441`) | key true | doc value preferred |
| P8c | KB on, doc `enable_vision_rag: false` (opt-out) | `:436`, `:458` | key false → fallback kept; message absent | opt-out ignored |
| P8d [R2-2] | doc `{enable_vision_rag: true, vision_adaptive_scope: true}`, KB `{}` | doc value stands when the KB key is unset | key **true** == gate | KB-only read (doc value dropped) → false |
| P8e [R2-9] | legacy vs refactored merge on the same task **with the gate on** | both sites | key present and true at both, equal to the gate (whole configs already differ: grouping at `chunk_builder.py:99`) | one site skipped (key absent there) |
| P8f [R2-6] | any P8 task; before/after both merges | write order | `task["parser_config"]` unchanged (same object identity and equal content); the key lives only on the returned copy | attach before the OCR merge (onto `merge_table`'s return) |
| P9 [R2-1, R3-6] | Go unit pin: drive `Runner.Run` with a **recording fake Sidecar**; compare the recorded plan request's nested doc and chunking `parser_config` and its KB record with the recorded parse task's | `runner.go:258-330` (both embed the maps verbatim, `:671-702`, review r3) | equal | `forkTask` at `:322` built from a different config, or `planConfigs` called twice with different inputs |
| P10a [R2-7] | fork unit: 3 image chunks (one captionless), storage stub returns None for one of them (the captionless) | `_load_region_vision_units` `:862-869` | 2 units; report `{candidates 3, skipped 1, skipped_without_text 1}` | the skip records nothing (bare `continue`) |
| P10b [R2-7] | `run_vision_sidecar` with the P10a stub and a recording `progress_callback`, `caplog` | fork message + log | callback receives `"1 of 3 region images skipped: image unavailable (1 without text, unretrievable)"`; one WARNING with the img_id; return == the report. **Zero input** (stub returns every image): no skip message in the callback, no WARNING, return `{3, 0, 0}` | message emitted only when `skipped == candidates`; WARNING removed; message emitted at zero |
| P10c [R2-7, R3-2] | lab index request with **two** region images (one captionless), one object served as **zero-length or undecodable bytes** through the real gateway double (not the C15 `objects[key]` lambda, whose KeyError is an ordinary Exception) | `canonical_index.py:814` → `serialize_index_result` | result `vision_region_skips == {candidates 2, skipped 1, skipped_without_text 1}`; with both objects valid `{2, 0, 0}` (field present); with no region candidate `{0, 0, 0}` | field omitted → serializer/Go validation red; skip unrecorded → `{2,0,0}` |
| P10c-miss [R3-2] | same, one object **removed** from the store | gateway 403/500 → `SideEffectDenied` | the range fails `gateway_refused`; no result | `SideEffectDenied` caught inside `id2image` (range succeeds) |
| P10c-empty [R3-1] | lab index, vision admitted, `chunk_count == 0` | early return `:771-773` | field **absent**; Go accepts; Go **rejects** the same result with the field added | presence rule "whenever `vision_model_config` is set" |
| P10d [R2-7] | Go: `Run` over an `IndexResult` with `skipped 1` and one with `skipped 0` | `regionSkipReport` in the Step text (`runner.go:338-339`) | step text contains `", region images skipped: 1 (1 without text)"`; nothing appended at 0; WARN logged at 1 | report dropped; appended at 0 |
| P10d-val [R3-1] | Go `validateIndexResult`: field missing where required; extra key in the object; `skipped > candidates`; negative int | exact field list `index.go:279-300` | each → `ErrResult`; the P10c result → accepted | key not added to the field list (valid result rejected); inequality check dropped |
| P10e [R2-7] | a **new** shared golden built from the corrected P10c result (vision run) | cross-boundary | Python serializer output and Go decoder agree byte-for-byte on the field; the no-vision golden stays green | one side renames the field |
| P10f [R3-3] | fork: `run_vision_sidecar` where **every** region image is skipped (EPUB, no page units) | message emitted in `build_vision_points`; raise `:1695-1697` | callback received the skip message **before** the failure; the raised text starts with "N of N region images skipped"; lab: the fork-failure text carries it | emission moved after `build_vision_points` returns (message lost); prefix dropped |
| C8, C12, C14, C15, `test_task_executor.py:907`, `:938` | unchanged (optional out-parameter) | | green by construction | existing mutants |

## 5. Reach acceptance [F6]

`post_fix.py` calls `naive.chunk` directly, so it must set the derived key per book from its dataset (TCM `415b04a6…` on,
Psychology `119fa2d4…` off) or it measures the off branch only. Re-run on all 29 books (lab image, same `CONFIG`), rebuild
`post_fix_table.txt`, keep today's as `post_fix_table_r2.txt`. Expectations to verify by the re-run, not by arithmetic: TCM
`prec` 1,353 → **0** on all 21 books, `empty` 335 → **1,688**, 14 books change text, 15 carry the message,
`longest_empty_run` rises; Psychology **unchanged** (44 `prec`, 2 `empty`, 2 message books); `found`/`stored`/`txt_bef`/
`txt_aft`/`chunks`/`objects`/`inTab`/`inline` identical everywhere. The live-parse smoke (Potent Points on a throwaway
dataset) must run with the flag on; its index Step text (ingestion lifecycle event) and the ingestor log carry the skip
count when skips > 0 and nothing otherwise, and the run's index result carries `vision_region_skips` [R3-7]; the
post-deploy log scan adds `region images skipped`.

## 6. Open questions for the operator

1. **Gated losses accepted on TCM?** 1,688 images vision-only; no locator prose for a vision-cited captionless image, doc-name-
   only vision sparse input when vision sparse is on [F4]; a text hit on the donor prose returns no figure. If not, track a
   follow-up (visual-graph neighbour or pseudo-page adjacency) rather than re-adding text.
   **Decided 2026-11-04: losses accepted for P2b.** Figure/text adjacency (visual-graph neighbour or pseudo-page) is a
   separate follow-up in the ledger, gated on TCM eval evidence; it does not block the merge.
2. **Psychology/History/TCM Test stay on the fallback** (today's crowding) until their flag is set and they are re-parsed.
   Intended end state, or should P5 include a flag + re-parse for Psychology?
   **Decided 2026-11-04: P5 includes the flag + re-parse for Psychology** (`tcm_grouping_plan.md` P5 step 6).
   History and TCM Test stay on the fallback.
3. **`image_context_size`** on TCM: bounded neighbour text for captionless images at the price of whole-part repetition and a
   change for every PDF figure there. Dataset config, not proposed here.
   **Decided 2026-11-04: no; stays 0 on all EPUB datasets.** The Q1 adjacency follow-up is the lever.
4. ~~Skip report channel on the lab side~~ **Decided 2026-11-04: result field in this slice** (review r3 evidence: success
   messages and stderr are dropped on success, so no existing channel can carry it).

Remaining risk at close (review r3), to be retired by the pins above: R3-1 whitelist (P10d-val, P10c-empty), R3-2 (P10c,
P10c-miss), R3-3 (P10f), R3-5 (id cap), R3-6 (P9). Pre-existing, for the register: lab fails a range on a missing object
where the fork skips; purge after a vision failure is best-effort; `id2image` writes a traceback per decode failure into
the 64 KiB stderr budget; Go runs never write `progress_msg`.
