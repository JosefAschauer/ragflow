# Review: p2b_crowding_design.md, round 2 (final)

Reviewer: codex gpt-6-astra (profile: default). Exit 0, tree untouched (git status: only the two untracked design files + .codegraph/.serena).
Raw Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/55e9773e-cb7c-4836-96ce-6199d1db676f/scratchpad/codex_p2b_r2.out
Every Codex finding was re-checked in-model against the code; R2-6..R2-9 are in-model additions.
Paths are under vision_sidecar/vendor/ unless they start with vision_sidecar/, docs/ or internal/. D = the design doc.

## Impact checked
CodeGraph index present in the worktree. `codegraph callers` (in-model, plus Codex callers/callees/impact):
- `merge_ocr_parser_config_from_kb` (ocr_config.py:116): build_chunks task_executor.py:1779, run_chunking chunk_builder.py:93, test_ocr_config.py:61. Plus the plan mirror canonical_plan.py:450 (calls it via fork module dict, not seen by CodeGraph).
- `merge_table_parser_config_from_kb` (table_es_metadata.py:32): task_executor.py:1778, :3322 (post-index table metadata), chunk_builder.py:92, post_processor.py:72, aggregate_table_doc_metadata, canonical_plan.py:450, tests. Returns task["parser_config"] BY REFERENCE for non-table parsers (:35-36).
- `grouping_effective_parser_config` (element_grouping.py:50): chunk_builder.py:99, task_handler.py:741 (enrichment loader), canonical_enrich.py:714 (dry run), canonical_plan.py:452, tests. Copies.
- `_effective_vision_parser_config` (task_executor.py:427): resolve_vision_runtime :463, _vision_page_dpi :917, _vision_frame_parser :922, _supports_vision_sidecar_indexing :1079, run_vision_sidecar :1691, do_handle_task :3259, 6 tests; plus lab canonical_index.vision_decision :438 (via executor module).
- `_supports_vision_sidecar_indexing` (task_executor.py:1062): do_handle_task :3260, task_handler.py:1042, test :1087-1089; plus canonical_index.py:439 (missed by CodeGraph, module attribute access).
- Direct `naive.chunk` callers outside the merges: document_service.py:2329 (doc_upload_and_parse), file_service.py:726 (FileService parse for attachments), post_fix.py, tests.
- Go: runner.go:258 planConfigs -> :260 Plan(planRequest(..., parserConfig, kbParserConfig)) -> :322 forkTask(..., parserConfig, kbParserConfig) -> :323 canonicalRange (parse) and :330 indexRange (index) with the SAME task map.
- Recording consumer of parser_config_after_merge: ContextComparator (task_executor_refactor/comparator.py:487-525, prod vs dry-run of the same path) and the spike oracle snapshot (spikes/visioncontract/capture/python_oracle_trial.py:270, diagnostic). No golden hashes it.

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| R2-1 | Medium | D:61-62 (premise), D:101-103 (case 3), D:144 (P9) | P9 compares `request["kb_parser_config"]` with `task["kb_parser_config"]` inside one parse request, but those live in two different requests: the plan request (canonical_plan.py:21 REQUEST_FIELDS) and the parse request (canonical.py:129 `fields(request, ("schema","request_id","scope","profile","source","task"))`; a top-level kb_parser_config is rejected by that strict field check). The proposed check cannot be written in canonical.read_request, and its mutant "check removed" has nothing to remove. Go builds both from the same variables (runner.go:258-260, :322) and parse+index share one task map (:323, :330); plan/task drift already fails closed at index time (canonical_index.py:441-442 `vision_inputs`). | Rewrite case 3 as "consistent by construction in Go (runner.go:258-330) and fail-closed by vision_decision:441-442". Replace P9 by a Go unit pin that planRequest and forkTask receive identical configs (mutant: feed one constructor a different config), or drop it and cite the existing guard. | VERIFIED |
| R2-2 | Medium | D:142 (P8d) | P8d's input does not enable vision and its mutant is equivalent: with KB `{}` and doc `{vision_adaptive_scope: true}` only, `is_vision_enabled` reads the doc's absent enable_vision_rag (vision_rag.py:125-126, task_executor.py:438-441) -> gate FALSE, not "true"; and with KB `{}` the effective config equals the raw doc, so "one side reads the raw doc" yields the same boolean and stays green. | Fixture: doc `{enable_vision_rag: true, vision_adaptive_scope: true}`, KB `{}` -> key true == gate. Mutant: "KB-only read" (doc value dropped when the KB key is unset) -> false, red. | VERIFIED (Codex probe + in-model read) |
| R2-3 | Medium | D:39-42, D:80-82 (plumbing 1) | "computed twice" is wrong: the lab's actual EPUB vision decision is a third copy, canonical_index.vision_decision (vision_sidecar/canonical_index.py:437-439), which the design neither lists nor collapses. P7c bypasses it (calls build_vision_points directly). No present divergence (it calls the executor's own two functions). | List it among the gate sites; have it call the new `epub_vision_indexes`-style helper too (one function, three callers), or state why it stays. Optionally a lab cell: index request for the P7a output with the flag on must not raise vision_inputs and must yield the region unit. | VERIFIED |
| R2-4 | Low | D:126 (P2b) | The stated mutant "budget check moved before the append" survives: upper is "" at the first part (naive.py:133-141), so a pre-append `num_tokens(upper) > size` check passes and the whole 30-token part is still appended; P2b stays green. | Mutant: reject a part whose prospective accumulated size exceeds the budget (`num_tokens(part + upper) > size` before appending), or truncate the part. | VERIFIED (Codex probe; traced in-model) |
| R2-5 | Low | D:135 (P7a twin) | The "realistic twin" takes `epub_vision_request(flag=True)`'s kb_parser_config, but that fixture puts the flag and model ref in `task["parser_config"]` and leaves `kb_parser_config={}` (vision_sidecar/test_canonical_index_vision.py:45-47, :58-62). Copying the KB config literally exercises the off branch. | Say "the fixture's task config (doc parser_config with the KB `{}`)", which the rule resolves to on, or build an admitted KB config with vision_retrieval_id. | VERIFIED |
| R2-6 | Low | D:84-85 (plumbing 2) | Write-order constraint not stated: merge_table returns task["parser_config"] itself for non-table parsers (table_es_metadata.py:35-36); only the OCR merge copies (ocr_config.py:126). A helper that writes the key onto merge_table's result (or before the OCR merge at the legacy site, which has no grouping copy) mutates the task's doc snapshot in place. Not persisted in-tree, but it breaks "runtime snapshot only". | State: compute the boolean from the raw task, attach it to the copy after merge_ocr (both sites), and pin that task["parser_config"] is unchanged. | VERIFIED (code); impact SUSPECTED-benign |
| R2-7 | Low | D:68 (A-gated "region unit per image"), D:9-10 | "a region unit will be built for it" is not unconditional: _load_region_vision_units skips a chunk silently when id2image returns None (task_executor.py:866-868), so under the gate that image is text-empty AND vision-absent with no error (doc-level hard-fail only fires when no points at all, :1677-1697). Today the fallback text masks it. | Record as an accepted residual (or a follow-up counter/warning for skipped region images). Not a blocker. | VERIFIED (code path); frequency not measured |
| R2-8 | Low | D:94-96 (plumbing 4) | Direct-caller list omits FileService.parse (file_service.py:726, fixed parser_config, no KB merge, no vision). Outcome is correct (key absent -> fallback) but the enumeration is incomplete. | Add it to §3.4. | VERIFIED |
| R2-9 | Low | D:136 (P7a-off), D:143 (P8e) | Mutant wording ambiguous: P7a-off "condition removed" — dropping only `and not vision_indexes` gives fallback always and stays GREEN on the off input; only "A unconditional" turns it red. P8e's "one site skipped" bites only if the fixture has the gate on (absent key == False == gate when off). | P7a-off mutant: "fallback block deleted (A unconditional)". P8e: fixture with the gate on, assert key present at both sites. | VERIFIED (traced) |
| R2-10 | Low | D:69 (shape B collapse) | "region unit is a third candidate in both modes" is wrong: with prefer_regions=True the image text chunk (region-like, img_id) and its region unit share `doc::region::<img_id>` (search.py:230-233) and fuse in add_branch (search.py:1370-1379); with False, the text loop leaves one page survivor plus the region unit -> two, not three. B is rejected anyway. | Fix the cell text; no effect on the recommendation. | VERIFIED |

## r1 findings disposition
| r1 | Status in r2 | Evidence |
|---|---|---|
| F1 | Resolved (operator decision) | D:9-12, D:72-104; facts amendment p2b_facts.md:33-38. Plumbing defects R2-1..R2-3 remain. |
| F2 | Resolved (text) | D:19, D:106-110 state the whole-part rule; P2b mutant defective (R2-4). |
| F3 | Resolved | D:24-25, D:135-138 split parse / embed / region; R2-5 fixture wording. |
| F4 | Resolved | D:27-31, D:68, D:159-160; verified dialog_service.py:2359-2374, vision_pipeline.py:2596-2599, :3503-3505, task_executor.py:1506-1510. |
| F5 | Partly | D:28, D:69-70 scope to the text loop; B cell still miscounts (R2-10). |
| F6 | Resolved | D:149-154; TCM 1,353/335, 14 change, 15 message (Codex recount of saved reach data). |
| F7 | Resolved | D:68, D:124 keep fallback tests as the off half. |
| F8 | Resolved | D:32-37 (gateway.go:942-968, textvectors.go migration, epub-preview.tsx). |
| F9 | Resolved | P6b D:134. |
| F10 | Resolved | P4 D:130. |

## Verified clean (plumbing, scope item 2)
- One source of truth: yes, provided the helper computes the boolean from the raw task with the gate's own two functions (no second merge of vision keys). Both merge sites have task["type"], ["parser_config"], ["kb_parser_config"] (chunk_builder uses ctx.raw_task; lab parse mode already imports task_executor, canonical_bootstrap.py:387, so the lazy import works there).
- Disagreement cases: (1) sound; (2) sound — runtime missing raises at :1661-1664, failed parse purges at settle (document_service.py:1656-1661; deletion errors logged, not guaranteed); lab replaces Python cleanup by Go (canonical_index.py:493-509 per Codex); (3) wrong (R2-1); (4) sound; (5) doc opt-out sound (:436, :458; key false, fallback kept).
- doc_upload_and_parse: settled — no vision step (embeds + inserts only), so key absent -> fallback is correct.
- Leakage: chunk ids hash text/doc/positions/ordinal only (chunk_identity.py:23-43); merged config is a runtime copy (subject to R2-6); parser_config_after_merge consumer is the comparator over the same path (adding the key at both prod and dry-run is neutral) and a spike diagnostic; no golden. The canonical_plan mirror (canonical_plan.py:449-453) needs no change (it only tests children_delimiter). No non-EPUB reader of the key.

## Mutant coverage (scope item 3)
P1-off, P6b, P7a (main), P7b, P7c, P8a, P8b, P8c: discriminating. P8e: discriminating with gate-on fixture (R2-9). P8d: fails (R2-2). P9: fails (R2-1). P2b: fails as worded (R2-4). P7a-off: ambiguous (R2-9). No mutant executed (no implementation).

## UNVERIFIED items settled
- doc_upload_and_parse runs vision: NO (settled).
- Which ordinal task_executor.py:1869 passes: "<from_page>:<index>" (Codex: task_executor.py:1924-1925, chunk_service.py:282-283).
- Goldens over parser_config_after_merge: none; comparator compares same-path recordings (settled).
- Module-level import of the gate in chunk_builder: not settled; lazy form works in lab parse mode.
- Purge removes already-inserted text chunks in every mode: partly — fork settle purges on parse failure, best-effort; lab delegates to Go. Remains UNVERIFIED for universal success (pre-existing).
- Upstream Go readers of content_with_weight: not traced (pre-existing, SUSPECTED safe).

## Verdict
SHIP WITH FIXES. The gated shape and the derived-key plumbing are sound. Fix before implementation: R2-1 (P9/case 3), R2-2 (P8d), R2-3 (third gate site). R2-4..R2-10 are wording/pin fixes.
Remaining risk:
- Regression introduced by P2b: dead captionless images where id2image fails under the gate (R2-7); pins that would pass a broken implementation if R2-2/R2-4/R2-9 are not fixed; in-place mutation of the task's doc config if R2-6 is ignored.
- Pre-existing: best-effort purge on vision failure; untraced upstream Go readers of content_with_weight; Psychology/History/TCM Test keep today's crowding until their flag is set (operator question 6.2).

## Tests touched
None run (plan review). Read: test_task_executor.py:495-530, :1080-1100; vision_sidecar/test_canonical_index_vision.py:43-66, :1112-1160 (refs).
