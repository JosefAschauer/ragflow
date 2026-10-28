# Lab re-vendor r34: second enumeration pass (core copies)

Status: complete, 2026-10-26; to be reviewed before the step-3a design. Read-only measurement (review findings R4,
R5 of `review_revendor_r34_enum_r1.md`). Nothing in `vision_sidecar/` or `internal/` changed; all runs used scratch
copies.

- **Target:** fork `e2261192e0b4de7d236115fd4da61c65d79ff891`. **Lab:** main checkout `3af443589` (code identical to
  worktree `/home/jo/rf/ragflow_go-revendor-r34` at `fb7ad743c`: `git diff --stat fb7ad743c 3af443589 -- vision_sidecar
  internal` is empty).
- **Post-update vendor:** scratch tree `scratchpad/enum/sim/vendor` (from step 2). Re-checked this pass: all 134
  `--path` files equal `git show e2261192e:<path>` byte for byte (0 differences).
- **Raw material:** `revendor_r34/core/`.

## 1. Impact checked (method)

All commands are read-only; scripts and outputs are in `revendor_r34/core/` (scripts run with `python3 -B -I` from the
scratchpad, outputs copied).

1. **Changed-symbol universe** (`changed_syms.py` -> `changed_syms.json`/`.txt`). For every non-test `.py` path of
   the 134-path update set, `ast` source segment of every top-level function, class, class method and module
   assignment in the current vendor (`vision_sidecar/vendor`) vs the target scratch vendor. 322 symbols differ
   (204 changed, 113 new, 5 gone). A lab copy of a fork symbol that is not in this list is **UNCHANGED** by
   construction (its source is identical at the target).
2. **Python reach** (`refsweep.py` -> `refs.json`). Every `import`/`from … import`/`import_module("…")`/dotted string
   literal (`mock.patch` targets) in `vision_sidecar/*.py` and `vision_sidecar/harness/*.py` that names a vendored
   module, plus attribute chains on those aliases, resolved to the symbol and compared current vs target.
3. **Name reach** (`leaf_hits.txt`). `grep -rlw` of every changed/gone symbol's leaf name over `vision_sidecar/`
   (vendor excluded) and `internal/` (`*.py`, `*.go`). Generic names (`Agent`, `Base`, `Search`, `Section`,
   `create`, `get`, `run`, `handle`, `_group_id`, `__init__`) are name collisions and were resolved by reading the
   hit, not counted.
4. **Citation sweep.** Every `<file>.py[:lines]` citation in `vision_sidecar/canonical*.py`, `lab_imports.py`, and in
   Go files that also mention "fork" (120 files). Each citation was mapped to the function name **at the lab
   position of that file** (`revendor_r34/delta.tsv`), then looked up in the changed-symbol list.
5. **Go scope rule.** In scope: `internal/forkquery/**`, `internal/forkanswer`, `internal/forksettings/**`,
   `internal/ingestion/forkindex`, `internal/ingestion/forkrun`, `internal/visioncanonical`,
   `internal/server/api/fork_*`, `internal/service/**/fork_*` and `chat_fork*.go`, `internal/engine/qdrant/*`
   (Qdrant is the fork's engine), `internal/admin/bootstrap.go`, `internal/common/metadata_utils.go`,
   `internal/server/config/fork_sidecar_config.go`. Out of scope: upstream Go ports of upstream Python (e.g.
   `internal/service/chat_pipeline.go` cites `dialog_service.py` 69 times, `internal/service/nlp/retrieval.go` cites
   `search.py`), because fork-profile datasets never reach them: `ChatPipelineService` refuses fork-profile
   datasets by name (`forkGuard`, `chat_pipeline.go:256-270`; `chat_channel.go:267-270`), and the upstream search
   routes refuse them (`ErrForkRetrieval`, enumeration §6 F3).
6. **CodeGraph / Serena** for the Go callers of every copy that has a delta (listed per row in section 2).

7. **Scratch replays (read-only).** Two scratch sidecar trees under the session scratchpad `core/`:
   `sidecar_control` (a copy of the main checkout's `vision_sidecar/`) and `sidecar_target` (the same with
   `vendor/` = the target scratch vendor and `manifest.json` = the simulated post-update manifest; `vendor_tool.py
   verify` passes: 1,285 files, 2 missing local imports). Generators and the sidecar unittest modules ran in the lab
   image with `--network none --read-only`, every mount read-only, the scratch tree at `/sidecar`
   (`revendor_r34/core/gen_run.sh`; the suite runner mounts the same plus the repo's `conf/` and `internal/rag/res`
   read-only). Every control run reproduces the committed file byte for byte (except `q1_auth_goldens.json`, whose
   tokens carry the minting time by design), so a target difference is the vendor's.
8. **Fork lab-data reach** (read-only `SELECT` on `ragflow-go-stack-mysql-go-1`): 27 fork-profile datasets
   (`fork_dataset_profile` joined with `knowledgebase`, status 1); 9 vision-enabled, all with a string
   `vision_retrieval_id` and no `tenant_vision_retrieval_id`; all 27 have `language` English.
9. **Partitions.** Three read-only sub-passes, disjoint by lab file, wrote `revendor_r34/core/A_ingestion.md`
   (ingest side, rows A1-A36), `B_query.md` (query side, B1-B25), `C_answer_settings.md` (answer and settings,
   C1-C25). Their rows were spot-checked against the code and, where a golden or test decides, against the scratch
   replays (section 3). The cross-cutting items (F-Q-4, the LLM cache, the tokenizer language, F-T-2,
   `section_evidence`) and every golden are in this file (rows M1-M7, section 3). Raw run evidence:
   `revendor_r34/core/runs/` (suite logs `t1.log` batch 1, `t2.log` batch 2, `t3.log` settings golden,
   `suite_*.log` the single-process runs, generator outputs), `gen_retrieval_goldens.scratch_stub.diff` (the only
   scratch edit to a generator, needed for `q1_retrieval_goldens.target.json`), `suite_run.sh`, `fn.py`,
   `task_handler.diff`.

## 2. Inventory: cross-cutting copies (rows M1-M7)

Lab position and pending commits per fork path are from `revendor_r34/delta.tsv`.

| id | lab copy | fork source (lab position) | pending commits | verdict | evidence |
|---|---|---|---|---|---|
| M1 | `canonical_query.py:338-366` `check_vision_models`; `internal/forkquery/route/vision.go:45-100` `decideVision` | `rag/nlp/search.py:Dealer._resolve_vision_context` (behind-merge, `fork_digest@23cca3726`) | 6f5cfe3c6 (F-Q-4, inv-180..183) | **PORT NEEDED (3a)**, see M1 detail | target `search.py:460-504`, `:113` |
| M2 | `canonical_index.py:652-703` `LLMCacheAdapters.get/set` (replace the fork's functions by name, `:705-718`) | `rag/graphrag/utils.py:get_llm_cache/set_llm_cache` (behind-ff `2b8613e9d`) | 6f5cfe3c6 (F-T-3) | **PORT NEEDED (small; no test breaks)** | target `utils.py:201-232`: `_is_llm_error_answer` (`:216-219`) makes `get` answer a miss for a stored `**ERROR**…` value and `set` skip one. The lab's adapters bypass both. The caller `gen_json` (target `generator.py:1472-1500`) no longer writes an error answer, so new entries are clean; the gap is a stale error entry written before 3a (pre-3a `gen_json` cached the error text), served by the lab for up to the 24 h TTL where the fork answers a miss. Port: in `get`, `return None` when `value.lstrip().startswith("**ERROR**")`; in `set`, return before the PUT for such a value (call the vendored `graphrag_utils._is_llm_error_answer`, saved before the names are replaced). Pin: `test_canonical_index_chat.py`, new `test_an_error_answer_is_neither_served_nor_written` (a gateway hit with `**ERROR** x` answers None; `set` of one sends no PUT). Mutant: drop either check. Recommended in 3a (sidecar-only, three lines), legal in 3b. |
| M3 | `canonical_index.py:720-731` `set_task_language` (index mode) | `rag/nlp/rag_tokenizer.py:RagTokenizer` (behind-ff `6a4b9be42`); `task_handler.py:TaskHandler.handle` (`fork_digest@d0cfeec38`) | 6f5cfe3c6 (F-Q-15) | **RE-VENDOR + docstring and pin edits (3a)** | target `rag_tokenizer.py:30-85`: the language is a `ContextVar`; `set_language` of a language without a Snowball stemmer now **resets to English** (was: keeps the previous state); `thread_pool_exec` and `asyncio.to_thread` copy the context. Target `task_handler.py:218-220` sets `ctx.language` at the top of `handle`. Index mode still sets the same value before `embed_chunks`, in the same task context, and the TOC thread (`asyncio.to_thread`) inherits it, so index-mode tokenisation equals the fork's. The docstring (`:721-730`: "never calls set_language itself", "keeps the process's state") is false at the target. Pins that assert the old rule, measured at the target (section 3.2): `test_canonical_index_language.py:296` `test_an_absent_language_keeps_the_previous_state_as_the_fork` FAILS (English where the old state was kept) and the vendored-setter census `:216` FAILS (`task_handler.py: 1` now); `:227` (`…tokenises_with_a_language_only_in_artifact_enrichment`) passes. |
| M4 | `canonical_bootstrap.py:448-458` `load_chunk_service.build` (chunk mode: `ChunkService(context).build_chunks`, "no TaskHandler") | `task_handler.py:TaskHandler.handle` (`d0cfeec38`), `rag_tokenizer` (above), `rag/app/naive.py:chunk` | 6f5cfe3c6 (F-Q-15) | **PORT NEEDED (3a)** | At the target the fork's chunking runs after `handle` set `ctx.language` in the task context (`task_handler.py:220`); `chunk_builder.py:105` runs the parser through `thread_pool_exec`, which copies that context. `naive.chunk` tokenises the title first (target `rag/app/naive.py:1182-1183`, `title_tks`/`title_sm_tks`), before its own per-chunk `tokenize(..., language)` (`rag/nlp/__init__.py:432`) sets the language inside the thread. Lab chunk mode sets nothing, so after 3a its title tokens are English-stemmed for a non-English dataset, where the fork stems them in the dataset language. Before 3a both used the process-global state. Port: call `rag_tokenizer.tokenizer.set_language(context.language)` in `build` before `build_chunks` (the fork's `handle` order). Pin: `test_canonical_index_language.py` (or the chunk-mode tests), new `test_chunk_mode_tokenises_the_title_in_the_task_language` (a German task: `title_tks` equals the fork's German stem); also widen `:192` `test_the_adapter_is_the_only_setter_in_the_sidecar` (passes today; fails once `canonical_bootstrap` holds a second setter). Mutant: drop the call. No current lab data reaches it (all 27 fork datasets are English), but it is a 3a regression against the fork. |
| M5 | `canonical_index.py:774-778` TOC thread over the shared `chunks` list; pin `test_canonical_index_toc.py:374-377` | `task_handler.py:_run_standard_chunking_impl` (`d0cfeec38`) | 6f5cfe3c6 (F-T-2) | **PORT NEEDED (3b-eligible)** | target `task_handler.py:1008-1011`: `asyncio.to_thread(self._build_toc, ctx, [dict(c) for c in chunks], …)`. Lab mirror passes `chunks`. Port: pass the same shallow snapshot at `canonical_index.py:778`; Go's `tocDigest` check is unaffected (A5: between snapshot and upsert the insert changes only `available_int`, which the digest excludes). Pin: replace the identity assertion at `test_canonical_index_toc.py:374-377` with a snapshot-isolation cell (an in-place change to a chunk dict after the thread starts does not reach the TOC row). Mutant: pass `chunks` again. Whether `fork_toc_upserts.json` moves: section 3. |
| M6 | `internal/forkquery/shapes.go:46, 254-256` S29 (`sectionPagesLeaf`) | `api/db/services/section_evidence.py:PageChunks.prefetch`, `_prefetch_segment_pages`, `_MEMBER_FIELDS` (behind-ff `e6910184f`) | 0626b62bc (inv-201) | **UNCHANGED (Go); RE-VENDOR (behaviour)** | target `section_evidence.py:83-120`: the filter is the same (`doc_id`, `page_num_int` list, `available_int` 1, `must_not exists [artifact_group_kind, compile_kwd, navigation_kind]`), `with_payload` stays true (Go admits only `true`, `shapes.go:207-213`), so S29 admits it. New: `source_blocks_json` in `_MEMBER_FIELDS` (client-side field pick), rows filed under every page they cover, page spans `(first, last)`. No lab code references `assemble_section_groups` (its 2->3 tuple change is internal to the vendor). |
| M7 | `vision_sidecar/harness/gen_retrieval_goldens.py:703-718` `VisionStub` | `api/db/services/llm_service.py:LLMBundle.patch_layout` (new, behind-ff `462a10720`) | e2261192e (inv-206) | **PORT NEEDED (3a, generator)** | The generator **cannot run at the target**: case "V4 vision points with image_width/height (grounding gate, F-Q-8)" reaches `LLMBundle.patch_layout` -> `getattr(self.mdl, "patch_layout", None)`, and `VisionStub.__getattr__` raises `Unmapped` (exit 2, "UNMAPPED crossings: … model.vision_retrieval.patch_layout"). Port: give `VisionStub` a `patch_layout`. Both choices tried in scratch (`None`, and `rag.llm.vision_retrieval_model.jina_v4_patch_layout`, the lab's HuggingFace jina-v4 class at target `vision_retrieval_model.py:1002-1007`) give byte-identical output; the jina one describes the lab. |

**M1 detail (F-Q-4, R4).** Target `_resolve_vision_context` derives one id per vision-enabled config as
`str(vision_retrieval_id or tenant_vision_retrieval_id or "")`, raises `VisionSettingsConflict` (a `ValueError`) when
any id is `""` or when ids, sparse modes or sparse model ids differ, and otherwise resolves the first row's model inside
the old `except Exception` swallow (target `:471-499`). The conflict is raised in `Dealer.retrieval` (`:2653`) inside
the route's `try`, so the route answers code 100 with the repr. Cases (lab outcome = 3a with no mirror change):

| case | fork at target | lab after 3a, mirrors unchanged | verdict |
|---|---|---|---|
| no vision dataset | text-only | text-only | same |
| one id, modes equal | vision | vision | same |
| ids or modes differ (the F-Q-4 golden) | code 100 `VisionSettingsConflict(…)` | Go plans text-only (`vision.go:84`), worker check passes (`consistent` false, no models), vendored run raises the same -> code 100 | same answer; the comments at `vision.go:84` and `canonical_query.py:353` ("answer text-only") and the pin name `test_f_q_4_inconsistent_vision_settings_answer_text_only` (`test_canonical_query.py:935`) become false |
| an enabled row names no model | code 100 `VisionSettingsConflict("A selected dataset has Vision RAG enabled but no vision retrieval model.")` | Go: text-only plan or `VisionLookupError`; worker passes; vendored raise -> same code 100 | same answer |
| only `tenant_vision_retrieval_id` (legacy) | vision, model by `get_model_config_by_id` | Go text-only plan (ids empty); worker passes; the run calls `get_model_config_by_id`, which the worker denies (`canonical_query.py:539-540`, `SideEffectDenied("vision_legacy_model")`, a `BaseException` the swallow cannot catch) -> boundary refusal | refusal instead of an answer (before 3a both answered text-only). Recorded refusal; the R4 fix (derive ids with `or tenant_vision_retrieval_id` in both mirrors) moves it to Go's existing early `RefuseVisionModel` (`vision.go:94-97`). Lab reach: none (no lab dataset has a legacy id). |
| first row legacy, another row a name | code 100 conflict (two different ids) | Go `RefuseVisionModel` | refusal vs code 100; both non-answers; record |
| `vision_retrieval_id` a list (golden "in-try vision_retrieval_id unhashable") | `str(list)` is one id; the name lookup raises `AttributeError("'list' object has no attribute 'rsplit'")` inside the swallow (scratch replay stderr: "Skip Vision RAG because vision retrieval model ['jinaai/…'] could not be loaded: 'list' object has no attribute 'rsplit'") -> **code 0, text-only** (2 chunks, total 3) | worker `check_vision_models` still builds a `set` of the list (`canonical_query.py:348`) -> `TypeError` -> code 100 `TypeError("unhashable type: 'list'")`; Go returns a text-only plan for `[]any`/`Dict` (`vision.go:66-70`) | **PORT NEEDED (3a)** |

Port (3a, both mirrors together, so Go's plan and the worker's check agree): `check_vision_models` derives
`vision_ids = {str(cfg.get("vision_retrieval_id") or cfg.get("tenant_vision_retrieval_id") or "") for cfg in configs}`;
`""` in it or more than one id/mode/sparse id = the fork's conflict (no models expected; the vendored run raises it);
otherwise vision with the first row. `decideVision` mirrors the same derivation: a list or dict id is one id whose
lookup fails with the fork's text (`VisionLookupError{"'list' object has no attribute 'rsplit'"}`, `'dict' …` for a
dict), a legacy id keeps `RefuseVisionModel`, a conflict plans text-only with no models (or refuses early by name: an
operator choice; the answer is a non-answer either way). Pins: rename `test_f_q_4_inconsistent_vision_settings_answer_text_only`
to `…_answer_code_100` and assert the conflict repr; `test_canonical_query.py:954-961` (the unhashable cell now
answers the golden's code 0); `test_retrieval_goldens.py:120-122` (code 0); the Go frame expectation for the unhashable
case (`golden_test.go` `visionLookup`, the case is in `throughWorker` at `:220`); a new Go cell for a legacy-only row
(`RefuseVisionModel`). Mutant: keep the `set` comprehension of raw values in the worker (the unhashable cell fails),
and in Go drop the `tenant_vision_retrieval_id` fallback (the legacy cell answers a text-only plan).

## 3. Goldens in `vision_sidecar/testdata/`

### 3.1 Generator replays (scratch, control vs target)

| golden | generator | control run | target run | verdict |
|---|---|---|---|---|
| `toc_cases.json` | `harness/gen_toc_cases.py` (vendored `TaskHandler._build_toc`, model replaced) | byte-identical to committed | **byte-identical** | UNCHANGED (settles review r1's unreplayed item) |
| `chat_resolution_cases.json` | `harness/gen_chat_resolution.py` (vendored `resolve_model_config` over a world DB) | byte-identical | **byte-identical** | UNCHANGED (settled) |
| `q1_form_goldens.json` | `harness/gen_form_goldens.py` | byte-identical | byte-identical | UNCHANGED |
| `q1_auth_goldens.json` | `harness/gen_auth_goldens.py` | differs only in token mint timestamps (by design; `test_auth_goldens.py` compares decoded) | same as control | UNCHANGED |
| `q1_retrieval_goldens.json` | `harness/gen_retrieval_goldens.py` | byte-identical | **exit 2** (unmapped `model.vision_retrieval.patch_layout`, row M7); with the scratch stub fix: 12 of 240 cases change plus `vendored_source_head` | **REGENERATE in 3a + generator port (M7)**; target output kept as `revendor_r34/core/q1_retrieval_goldens.target.json` |
| `fork_settings_golden.json` | `harness/gen_fork_settings_golden.py` | not run | not runnable (R3; 7 anchors break, `C_answer_settings.md`) | **generator PORT (3a)**, see C |

**The 12 retrieval cases that change at the target** (seed 0; seeds 4 and 8 give the same case bytes as seed 0):

| case | committed (fork at lab position) | target | consequence in 3a |
|---|---|---|---|
| meta_data_filter unknown method | code 0 | code 100 `ValueError("Unknown meta_data_filter method 'fancy'; …")` | B6: `q1_deviations.json` row `fork` text (the lab keeps its `meta_data_filter_method` refusal) |
| meta_data_filter unknown method with document_ids | code 0 | code 100 (same) | B6, same |
| meta_data_filter without method | code 0 | code 100 `ValueError('Unknown meta_data_filter method None; …')` | B6, same |
| meta_data_filter unknown before an invalid similarity_threshold | code 102 | code 100 (the ValueError now comes first) | B6, same |
| in-try exception mentioning Unauthorized | HTTP/code 401 | code 100 `RuntimeError('golden-injected: Unauthorized')` | R2 (known) |
| embedding id containing 401 unknown | 401 | code 100 `LookupError('Tenant Model with id 4010… not found')` | R2 (known); `test_retrieval_goldens.py:81` |
| in-try vision_retrieval_id unhashable | code 100 `TypeError(unhashable)` | **code 0**, text-only | M1 port; `test_retrieval_goldens.py:120-122` |
| two vision datasets with different vision settings (F-Q-4) | code 0 text-only | code 100 `VisionSettingsConflict(…)` | M1 bookkeeping (pin rename, comments) |
| V4 vision points with image_width/height (grounding gate, F-Q-8) | code 100 `TypeError("'>' not supported …")` | **code 0** (4 chunks) | `test_retrieval_goldens.py:79` asserts `(200, 100)`: flip |
| T2 with equal scores across tenants (F-Q-10) | code 0, tenant B first (hash seed 0) | code 0, tenant order of the datasets in id order (c1 first; KB1 sorts before KB2) | F-Q-10 (B7): the case is now **deterministic** |
| team + children (F-Q-10) | 8 chunks, A's children | 7 chunks, A's parent `p1` replaces `ch1`/`ch2` (parent lookup in every tenant) | B4 |
| VG2 visual-graph neighbours with document_ids [DV] | 7 chunks incl. `vcb1` of `<DVB>` | 6 chunks, `<DV>` only | B5: equals `q1_lab_answers.json`'s VG2 answer chunk for chunk (same ids and similarities, total 6, doc_aggs `<DV>` 6) |

Consequences beyond the rows already in B, C and R2:

- **NOT_EXACT is empty at the target.** Both F-Q-10 cases are byte-identical under seeds 4 and 8, so
  `test_goldens_are_what_the_vendored_route_answers` (`test_retrieval_goldens.py:200-202`, `moved == NOT_EXACT`) fails
  unless the generator marks both cases `exact=True` (`gen_retrieval_goldens.py:1450`, `:1461`, and drops their notes)
  and `NOT_EXACT` (`test_retrieval_goldens.py:26`) becomes empty; the docstring "seeds 4 and 8 move all four" and the
  `determinism` text (`gen_retrieval_goldens.py:1612-1614`) change with it. 3a.
- **VG2 is no longer a lab fix.** The fork's own answer now equals the lab's, so `runLabFix` fails both ways ("the fork's
  answer … want the shell's scope failure" and "the lab answer equals the fork's golden", `golden_test.go:1022-1055`)
  and `test_visual_graph_goldens_pin_the_expansion_and_its_document_ids_defect` (`test_retrieval_goldens.py:115-118`,
  asserts `<DVB>` and `vcb1` in VG2) fails. Retire the row, `q1_lab_answers.json` and the lab-answer branch, move VG2
  to `throughWorker`. 3a (B5).
- **Go side.** `golden_test.go` uses a fake worker that answers the golden, so Go cells move only where the shell's
  own decision changes: the 401 cases (R2), the four meta_data_filter deviation rows (B6), VG2 (B5), and the
  unhashable frame expectation (M1). The Go golden runner checks the frame's tenant order (`assertFrame`; since 3b slice F-Q-10, the fork's id-order rule).

### 3.2 Sidecar unittest modules on the scratch target tree (the "vendor moved, nothing else changed" state)

`sidecar_target` with the regenerated retrieval golden in place (the state after the vendor update and the R2
regeneration, before any other 3a edit). 26 modules (every `test_*.py` except the q1e window/prod/servers/driver,
`test_q1e3` and `test_w2a_step0` harness suites). Control (`sidecar_control`, same modules): 715 tests, 1 error
(`test_q1e3_prodbug…test_n8a_the_digests_reproduce_the_go_golden`: the scratch mount has no `internal/` tree; same
error on the target, harness artefact, not a finding).

**Finding X1: a target run of the module list aborts at `test_fork_settings_golden`.** Its regeneration test runs the
settings generator in-process; the generator's anchor miss (R3) ends in `SystemExit("expected one \`ext_fields =
req.pop(\"ext\", {})\` in update_dataset, found 0")`, which stops the whole unittest process (exit 1, no summary), so
every later module silently does not run. The lab-image suite of step 3 would report one exit code and hide the rest.
Re-run per batch with `-v`:

- `test_fork_settings_golden` alone: `test_source_digests_equal_the_manifest` FAIL, then the `SystemExit` (R3, C).
- Batch 2 (`test_form_goldens` … `test_vendor`, 227 tests): 8 failures, 3 errors:

| test | failure | owner |
|---|---|---|
| `test_retrieval_goldens…test_committed_goldens_cover_the_required_rows` | V4 is `(200, 0)`, the pin says `(200, 100)` (`:79`); the two 401 rows (`:81`, R2) | 3.1, R2 |
| `…test_unhashable_vision_retrieval_id_answers_code_100_with_the_repr` | golden now code 0 | M1 |
| `…test_visual_graph_goldens_pin_the_expansion_and_its_document_ids_defect` | no `<DVB>` in VG2 | B5 |
| `…RetrievalGoldenTests.test_goldens_are_what_the_vendored_route_answers` | `moved` is empty, `NOT_EXACT` has the two F-Q-10 cases | 3.1 (exact flags) |
| `test_vendor…test_lab_changes_are_exactly_the_recorded_ones`, `…test_real_manifest_bytes_and_origins` | `LAB_CHANGES` / closure count | §8 (known) |
| `test_prodbug_index_writers…B8ChunkApiTests.test_b8_markup_only_chunks_get_no_encode_and_no_vector_keys` | ERROR `NameError: name 'sparse_source_text' is not defined` (the cell execs the target `_attach_chunk_*` without its new imports) | §8 (predicted) |
| `…B15DataflowTests.test_b15_the_legacy_dataflow_path_takes_the_same_rule` | `(6, 4, 0) != (6, 4, 6)` | §8 (predicted) |
| `…B16RaptorTests.test_b16_the_live_raptor_input_counts_rows_without_evidence_text_apart` | ERROR: the cell's fake `Retriever.chunk_list()` has no `exclude_fields` keyword; target `raptor_service._load_doc_chunks` passes `exclude_fields=RAPTOR_LEAF_EXCLUDED_FIELDS, available_only=True, retrieve_all=True` | **new** (not in §8): a stub signature copy of `Dealer.chunk_list` |
| `…B9MigrationTests.test_b9_verify_expects_no_sparse_vector_without_evidence_text` | `RuntimeError` not raised (target `TextSparseSpaceMigrator.verify`) | **new** (not in §8): `verify` semantics changed |
| `test_q1e3_prodbug…test_n8a…` | scratch mount artefact (also in control) | - |

Passed at the target and settled: `test_vendored_inv171` (29 passed: §8 "UNVERIFIED by a run" closed),
`test_prodbug_rerank_refusal`, `test_prodbug_synonym_order` (and so `synonym_order_golden.json` holds),
`test_prodbug_qdrant_write`, `test_q1e3_prodbug` apart from n8a, `test_form_goldens`. The two `fork_sha256` readers
(`test_prodbug_evidence_text.py:146`, `test_prodbug_qdrant_fork.py:29`) skip in the image (no git); their host-pytest
`KeyError` (§8) is not re-run here.

- Batch 1 (`test_answer_stub` … `test_chat_stub`, 463 tests): 13 failures, 43 errors:

| test | failure | owner |
|---|---|---|
| `test_canonical_validate` (40 errors: `ValidateWorkerTests.*` "worker closed its output", `test_ready_frame` `KeyError: 'protocol'`, `ExtractionTests.test_route_functions_are_pinned` `BoundaryError: route_drift`; 1 failure `ProtocolTests.test_protocol_error_after_ready_ends_the_worker_and_eof_is_clean`) | the validate worker refuses to start on the two changed route digests | §5.1 / C9-C10 (known): confirms "the validate pool would not start" |
| `test_canonical_answer…RouteCopyDriftTests.test_the_copied_route_functions_are_the_reviewed_ones` | `session_completion`, `server_error_response` digests | §5 (known) |
| `test_canonical_index_language…test_an_absent_language_keeps_the_previous_state_as_the_fork` | `kind ergebnis` (English) where the pin expects the kept German state `kinder ergebniss` | M3 (the target resets) |
| `test_canonical_index_language…test_the_vendored_setters_are_the_parsers_and_the_legacy_executor` | the census now has `task_handler.py: 1` | M3 |
| `test_canonical_index_toc…LabTocTests.test_a_cached_chat_failure_is_reused_for_the_next_run` | an extra `levels` call on the rerun: the failure is no longer cached (target `gen_json` F-T-3) | **new**: RE-VENDOR, pin rewrite ("a chat failure is not cached; the rerun calls the model") |
| `…test_every_chat_failure_gives_no_toc_and_a_successful_range` [allfail], [levelsfail] | the run makes one call more than pinned (`['batch','batch']` vs `['batch']`; `['batch','levels','levels']` vs `['batch','levels']`): target `gen_json` treats an `**ERROR**` reply as a failed attempt and retries (`continue`, `generator.py:1484-1490`) instead of returning the repaired `''` | **new**: RE-VENDOR, pin update |
| `…test_one_failed_batch_gives_a_partial_toc` | one `batch` call more than pinned (same cause) | **new**: RE-VENDOR, pin update |
| `test_canonical_query…test_f_q_4_inconsistent_vision_settings_answer_text_only` | worker answers `ok: False`, `rag.nlp.search.VisionSettingsConflict` (= the golden's code 100) | M1 (rename + assert the conflict) |
| `…test_request_content_never_ends_the_worker` | the unhashable cell: worker `TypeError("unhashable type: 'list'")` (code 100) vs the golden's code 0 | **M1 port confirmed by a run** |
| `…test_team_and_children_looks_parents_up_in_the_first_sorted_tenant` | the run now reads tenant B's collection (`ragflow_b2b2…`) | B4 |
| `…test_the_query_tokenises_in_english_whatever_the_datasets_language` | the query is stemmed in the dataset's language | B3 |
| `…test_vg2_cross_document_neighbour_under_document_ids_is_dropped` | no `<DVB>` in the golden | B5 |

**The four goldens review r1 left unreplayed are settled UNCHANGED at the target:** `toc_cases.json`
(`test_toc_cases_fixture_is_what_the_vendored_fork_computes` passes, and the generator output is byte-identical),
`chat_resolution_cases.json` (`test_chat_resolution_oracle_fixture_is_current` passes; generator byte-identical),
`llm_cache_keys.json` (`test_adapter_inputs_hash_to_the_vendored_keys_and_gen_json_uses_the_cache` passes: the key
derivation `xxh64(str(llmnm)+str(txt)+str(history)+str(genconf))` is unchanged), `fork_toc_upserts.json`
(`test_the_wire_bodies_are_what_go_replays` passes: the fork's TOC upsert bodies through `_make_point` are byte-equal).
Caveat for `fork_toc_upserts.json`: it is produced by the lab's index-mode mirror, which does not yet take the F-T-2
snapshot (M5); re-run the test after the M5 port (expected unchanged: the snapshot is taken before any in-place change
the TOC row copies, A5). Also passing at the target: `go_toc_index_result.json`/`go_toc_index_request.json`/
`go_vision_index_request.json` readers, `q1_rerank_fallback_result.json` (`test_rerank_fallback_on_every_result`,
B1's WARNING texts byte-identical), `q1_auth_goldens.json`, `q1_form_goldens.json`, `synonym_order_golden.json`.
`fork_settings_corpus.json` is a generator input (C).

Not run here: Go tests (`bash build.sh --test`) against the regenerated goldens; host pytest; pyright. The Go
consequences above are read from the Go test code.

## 4. Counts, PORT NEEDED list, pins

Rows: A1-A36 (`core/A_ingestion.md`), B1-B25 (`core/B_query.md`), C1-C25 (`core/C_answer_settings.md`), M1-M7 here.
93 rows. A and B counts are the sub-passes' own tallies (B's 13 UNCHANGED + 3 re-cite rows are folded into one
UNCHANGED cell); C was recounted row by row.

| verdict | A | B | C | M | total |
|---|---|---|---|---|---|
| UNCHANGED (incl. comment/line re-cites only) | 24 | 16 | 12 | 1 (M6, Go) | 53 |
| RE-DIGEST only | 0 | 0 | 1 (C10) | 0 | 1 |
| RE-VENDOR (behaviour arrives with the vendor; pins/goldens follow) | 3 | 1 (B21) | 2 (C4, C11) | 1 (M3) | 7 |
| PORT NEEDED | 3 (A1, A2, A23 = R1) | 4 (B3-B6) | 9 (C5, C9, C13-C17, C24, C25) | 5 (M1, M2, M4, M5, M7) | 21 |
| IN-GO, differs (recorded) | 0 | 0 | 1 (C18) | 0 | 1 |
| GAP/NA (not on a lab path) | 6 | 0 | 0 | 0 | 6 |
| already-known reference rows (B7, B9, B13, B19) | - | 4 | - | - | 4 |

C's own count says 13 UNCHANGED; its table has 12 (C1-C3, C6-C8, C12, C19-C23). Of the 21 PORT NEEDED rows, 10
restate enumeration §5/§6/§10 items (A23, C5, C9, C13, C14, C16, C17, C24, C25, M5) and 11 are new to this pass.

**New PORT NEEDED (this pass), with the pin and the mutant:**

| id | step | lab file:line | behaviour delta (target evidence) | pin | mutant |
|---|---|---|---|---|---|
| A1 | **3a** | `internal/ingestion/forkindex/visiongateway.go:282` `checkVisionPoint` (`available_int` must be 1) | F-V-1: `run_vision_sidecar` writes `available_int` 0 on every vision point of a document disabled while its vision step runs (target `task_executor.py:1520-1525` `_document_disabled`, `:1596-1600`); Go refuses them and the attempt fails | new `TestVisionUpsertCarriesDisabledDocumentAvailability` (status "0" served: 0 admitted, 1 refused; and the reverse) | constant "1" back |
| M1 | **3a** | `canonical_query.py:338-366`; `route/vision.go:59-100` | id = `str(vision_retrieval_id or tenant_vision_retrieval_id or "")`; list/dict ids no longer raise TypeError (the fork answers code 0 text-only); conflicts raise `VisionSettingsConflict` (target `search.py:460-504`) | `test_canonical_query.py:935` (rename, assert conflict), `:954-961` and `test_request_content_never_ends_the_worker` (unhashable = code 0), `test_retrieval_goldens.py:120-122`, Go `visionLookup` frame for the unhashable case, new Go legacy-id cell | worker keeps the raw-value `set`; Go drops the `tenant_vision_retrieval_id` fallback |
| M4 | **3a** | `canonical_bootstrap.py:448-458` chunk-mode `build` | the fork sets `ctx.language` at the top of `handle` (target `task_handler.py:218-220`); the contextvar tokenizer no longer leaks a language process-wide (`rag_tokenizer.py:30-85`), so lab chunk mode tokenises `title_tks` English (`naive.py:1182-1183`) | new chunk-mode cell: a German task's `title_tks` is the German stem | drop the `set_language` call |
| M7 | **3a** | `harness/gen_retrieval_goldens.py:703-718` `VisionStub` | new crossing `LLMBundle.patch_layout` (inv-206); the generator exits 2 at the target | `test_goldens_are_what_the_vendored_route_answers` (regenerated) | remove the stub method (generator exits 2) |
| M2 | 3a recommended (3b legal) | `canonical_index.py:652-703` `LLMCacheAdapters` | F-T-3 `get`/`set` skip `**ERROR**` values (target `graphrag/utils.py:201-232`); the adapters replace both functions | new `test_an_error_answer_is_neither_served_nor_written` | drop either check |
| B3 | **3a** (pin) | `test_canonical_query.py:786-797` | the query is stemmed in the dataset language (`Dealer._set_query_language`, target `search.py:2591`, `:865-872`) | flip the pin; add a mixed-language cell | remove the call |
| B4 | **3a** (pin) | `test_canonical_query.py:835-848` | parents looked up in every tenant (`_get_parent_chunk`, target `search.py:3050-3094`) | rewrite (both collections read; B's parent replaces B's children) | first tenant only |
| B5 | **3a** (golden/table) | `route/testdata/q1_deviations.json` VG2 row, `golden_test.go:1013-1060` `runLabFix`, `testdata/q1_lab_answers.json`, `test_canonical_query.py:895-915`, `test_retrieval_goldens.py:107-118` | the fork drops out-of-scope visual-graph edges itself (target `search.py:724-738`, `:757-759`); its VG2 answer equals the lab's | retire the lab-fix row/file, VG2 -> `throughWorker`, rewrite the two VG2 pins | (gateway drop stays as a second line; pin by the golden) |
| B6 | **3a** (table) | 4 `q1_deviations.json` meta_data_filter rows | unknown/missing method raises `ValueError` before the route's `try` (target `metadata_utils.py:225-228`) -> code 100 | update the rows' `fork` text | - |
| C15 | 3b (but see section 5, item 1) | `internal/forksettings/parser_config.go:347-382` `ApplyConfigWrite` | F-SET-13: the stored `raptor` is deleted only for an explicit falsy `raptor`; F-SET-1: `deep_merge(get_parser_config(method), flatten(stored))` fills nested defaults (target `document_service.update_parser_config`, `document_api_service.update_chunk_method`) | two `ports_test.go` cells | drop the explicit-clear rule; top-level merge |
| A2 | 3b | `internal/engine/qdrant/docengine.go:490-525` `GetChunk` | inv-204: a missing collection reads as None, no retry (target `qdrant_conn.py:1292-1335`) | docengine 404 -> `nil, nil` cell | drop the 404 branch |

**Test-only updates found by the runs, not in enumeration §8:**
`test_canonical_index_toc.py` `LabTocTests` `test_a_cached_chat_failure_is_reused_for_the_next_run`,
`test_every_chat_failure_gives_no_toc_and_a_successful_range`, `test_one_failed_batch_gives_a_partial_toc` (F-T-3
`gen_json` retry; RE-VENDOR); `test_canonical_index_language.py:216`, `:296` (M3);
`test_prodbug_index_writers.py` `B9MigrationTests` (target `TextSparseSpaceMigrator.verify` no longer raises "has no
evidence text") and `B16RaptorTests` (its fake `chunk_list` lacks the target's `exclude_fields`/`available_only`
keywords, a stub signature copy); `test_retrieval_goldens.py:26` `NOT_EXACT` and `:79` (V4), and the generator's
`exact=False` at `:1450`, `:1461`.

**Correction to enumeration §6 (C9), checked:** F-SET-15 needs no Go change. `CreateForkDataset` takes the
validator's `req["parser_config"]` (`internal/service/dataset/fork_routes.go:192`) into
`forksettings.DatasetParserConfig` -> `GetParserConfig(method, requested, …)` (`forksettings/create.go:17-26`), which
puts the defaults under the requested values; once the worker returns only the sent keys (the C9 replay port), Go
stores what the fork stores. Only the worker replay and its digest change.

## 5. What this changes for step 3a and the 3a/3b split

1. **The settings golden pulls Go parity ports into 3a, or needs temporary lab rules (decision).** The golden must be
   regenerated in 3a (`test_fork_settings_golden.py:77-88` pins the vendored source digests: confirmed FAIL in the
   target run). Once regenerated, `internal/forksettings/golden_test.go` compares Go with the fork's new output for
   every case without a lab rule, so every unported §6 settings item (F-SET-6, F-SET-14, F-SET-5, F-SET-1 nested
   keys, F-SET-11, F-SET-13, the inv-176 ext set, the store-step order) fails in 3a. Either those ports move from 3b
   into 3a, or the regenerated generator records each as a temporary `DEVIATIONS` entry that its 3b slice retires
   (C, 3a blocker 1). Not run: the Go test against a regenerated golden (the generator cannot run before its R3 port).
2. **3a additions beyond enumeration §10:** A1 (vision ingest of a document disabled mid-parse fails its attempt),
   M1 (both vision mirrors), M4 (chunk-mode language), M7 (retrieval generator stub), B3-B6 (pins, VG2 lab-fix
   retirement, four deviation rows), the F-Q-10 `exact` flags, the TOC and prodbug test updates above, and M2
   (recommended). F-Q-10's Go request-order port can stay in 3b: the Go golden runner does not check tenant order.
3. **Gate blindness (X1).** In one unittest process, the settings generator's `SystemExit` ends the run at
   `test_fork_settings_golden` with no summary, so every later module (retrieval goldens, prodbug writers, vendor
   pins) never reports. Step 3a's lab-image gate must run the modules one by one (or the R3 port must land first in
   the same commit), and count the runs.
4. **Unchanged by this pass:** the query gateway needs no new admission beyond A4 (B17-B20); the ingest gateway needs
   R1 and A1 only; `section_evidence` S29 holds (M6); the doc-meta 404 path (RC-27) is a comment and register change
   (B20).

## 6. UNVERIFIED

- Go tests (`bash build.sh --test ./internal/forkquery/... ./internal/forksettings/... ./internal/ingestion/...`)
  were not run against the regenerated retrieval golden; the Go consequences (R2, B5, B6, M1 frame) are read from
  `golden_test.go`.
- The regenerated `fork_settings_golden.json` and its Go comparison (generator blocked by R3).
- Host pytest (`test_prodbug_evidence_text.py:146`, `test_prodbug_qdrant_fork.py:29` `KeyError`, §8): skipped in the
  image (no git), not re-run on the host.
- M4's effect is reasoned from the target code (`naive.py:1182`), not run; no lab dataset is non-English.
- M1's legacy-id refusal path is reasoned (worker denial at `canonical_query.py:539-540`); no lab dataset has a legacy id.
- A5 (Go `tocDigest` with the F-T-2 snapshot) and A16 (deterministic PDF sampling may move canonical chunk digests):
  reasoned, not run; the canonical-index and plan tests passed at the target except the rows listed.
- Live lab behaviour after 3a (ingest of a disabled document, a grounded turn) is not exercised here.
