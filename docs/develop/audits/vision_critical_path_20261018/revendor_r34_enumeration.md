# Lab re-vendor of fork rounds 3 and 4 (inv-172..206): step-2 enumeration

Status: step-2 deliverable of `revendor_r34_plan.md` (plan v3), 2026-10-26. Read-only measurement; nothing in
`vision_sidecar/` changed. To be reviewed before step 3.

- **Target:** fork commit `e2261192e0b4de7d236115fd4da61c65d79ff891` (inv-206, RC-28). The plan measured
  `8d064d14a949791d5a953ef7258325d108dd8de1`; everything below is re-measured against `e2261192e`.
- **Base:** manifest `source_head` `d0cfeec3800d8eb0a584a7ab3424deb4bb0b8ccb` (inv-171).
- **Lab tree:** worktree `/home/jo/rf/ragflow_go-revendor-r34` (branch `revendor/r34`, step 1 committed as
  `b3f5cf17f` and deployed; re-measured on the committed tree with byte-identical results). Its `vendor/` and
  `manifest.json`.
- **Fork bytes:** only `git show`/`git ls-tree`/`git diff`/`git rev-list` on committed trees of `/home/jo/rf/ragflow_p1`.
- **Raw tables:** `revendor_r34/` next to this file (`delta.tsv`, `delta.json`, `commits.tsv`, `plan_update_sim.json`,
  `records/`, `patches/`).

## 1. Impact checked (method)

- **Path set.** `git diff --name-status --no-renames d0cfeec38 e2261192e` (212 paths) united with every allowlisted
  path of `git ls-tree -r e2261192e` and every manifest path (`revendor_r34/delta.json`, script
  `scratchpad/enum/measure.py`). Allowlisting by `vendor_tool.safe_name` imported read-only (`python3 -B`).
- **Position of a lab file.** Its git blob id against every fork revision of the path (`git rev-list e2261192e --
  <path>` + `git rev-parse <c>:<path>`): equal to the target = identical; equal to an older revision = behind-ff
  (that revision is the lab position; pending = `git rev-list <pos>..e2261192e -- <path>`); equal to none =
  behind-merge.
- **`plan_update` simulation.** On a scratch copy of the worktree `vendor/` + `manifest.json`
  (`scratchpad/enum/sim/`): `vendor_tool.plan_update(ragflow_p1, e2261192e, <134 paths>, …,
  allow_lab_change=True)` passed (all 20 identical files match unlisted; 0 dirty; no executable mode; no vendored
  file missing at the commit). Then the 134 blobs written to the scratch copy and `verify` run on the new manifest:
  1,285 files, 19,135,592 bytes, verified. Result in `revendor_r34/plan_update_sim.json`.
- **Lab hunks per record** (`scratchpad/enum/records2.py`, `labonly.py`, `taken.py`):
  1. lab bytes vs the record's own `fork_sha256` revision (the base the lab started from), split into hunks; each
     checked against the target blob with `git apply --check -R` (already in the target) and `--check` (would apply);
  2. a 3-way `git merge-file` (current = target, base = record base, other = lab);
  3. **lab-only lines**: lines of the lab file that occur in no fork revision of the path up to the target, and lines
     present in base and target but dropped by the lab;
  4. for each behind-merge file, every fork commit after its base: how many of that commit's hunks the lab carries.
  Raw: `revendor_r34/records/` (`summary2.json`, `lab_only_lines.json`, `fork_commits_vs_lab.json`,
  `*.lab_vs_base.diff`, `*.lab_vs_nearest.diff`, `*.merge_minus_target.diff`).
- **Reach of new files.** grep over the post-update scratch tree (`sim/vendor`, imports, `load_prompt` names,
  `spec_from_file_location`/`import_module`) and over the sidecar's own modules (`canonical*.py`, harness); fork-wide
  `git grep e2261192e` for script-only modules. CodeGraph has no Python callers for vendored files that grep misses
  here (all reach is static import or a literal prompt name); CodeGraph used for the Go side (section 6).
- **No KEPT hunk was found** (section 3), so `revendor_r34/patches/` holds only two OPTIONAL patches (lab-declined
  fork changes RC-1/RC-2, an operator decision, section 9), each `git apply --check`ed against the target blob.

## 2. Re-measured delta vs `e2261192e`

50 fork commits `d0cfeec38..e2261192e` (`revendor_r34/commits.tsv`); 212 changed paths (126 M, 86 A, 0 D).

| Class | Count | Of which with `lab_change` | vs plan (`8d064d14a`) |
|---|---|---|---|
| identical to target | 20 | 20 | 20; `vision_pipeline.py` now identical (step 1), `vision_rag.py` now behind (inv-206) |
| behind, equals an older fork revision (ff) | 66 | 7 | 63; +3 inv-206 (`patch_grounding.py`, `vision_retrieval_model.py`, `test_patch_grounding.py`) |
| behind, equals no fork revision (merge) | 17 | 17 | 17, same files |
| new, allowlisted (`update` requires `--path`) | 51 | - | 48; +3 inv-206 tests |
| changed, not allowlisted | 58 | - | 53; +5 inv-206 (`scripts/backfill_vision_page_sizes.py`, `design_RC28.md`, `sdk/python/ragflow_sdk/modules/dataset.py`, 2 `web/` files) |

- 20 + 66 + 17 + 51 = 154 allowlisted + 58 = 212. Records: 20 + 7 + 17 = 44 (unchanged). No vendored file differs
  from the fork outside the changed set, and no unrecorded lab edit exists (the simulation's precondition passed).
- `update` `--path` set: 66 + 17 + 51 = **134** paths (list in `plan_update_sim.json`). Manifest after update: 1,285
  files (1,234 + 51), all 44 records erased.
- Closure at the target (simulation): **2 missing local imports** (`deepdoc/vision/layout_recognizer.py:
  deepdoc.vision.dla_cli`, `rag/llm/chat_model.py: rag.svr.jina_server`); `document_service.py`'s
  `mind_map_extractor` is gone. New `external_import_roots`: `test_dialog_service_final_answer`, `test_qdrant_conn`
  (sibling tests imported by bare name in new pins: `test_llm_setting_penalties_round3.py:22`,
  `test_dialog_service_nonstream_first_event.py:29`, `test_dialog_service_chat_tail_round3.py:32`,
  `test_qdrant_filter_indexes.py:30`, `test_qdrant_get_missing_collection_inv204.py:24`); no new third-party root.
  New `dynamic_import_files`: `test/unit_test/rag/utils/test_prodbug_text_vectors_store.py` (`:488`
  `import_module("scripts.migrate_pb3_text_vectors")`).
- **What inv-206 (`e2261192e`) adds.** Allowlisted, runtime: `api/db/services/llm_service.py` (+5, `LLMBundle.patch_layout`;
  record, behind-ff), `api/utils/validation_utils.py` (`vision_patch_percentile` default 75 -> 90),
  `rag/llm/vision_retrieval_model.py` (+35, `jina_v4_patch_layout`, `Base/HuggingFaceVisionRetrieval.patch_layout`),
  `rag/nlp/search.py` (+21/-17; record, behind-merge), `rag/svr/task_executor.py` (+6, `build_vision_points` stores
  `image_width`/`image_height` on page points; record), `rag/utils/patch_grounding.py` (+72/-36, exact layout, box
  rule), `rag/utils/vision_rag.py` (`VISION_PATCH_PERCENTILE_DEFAULT = 90`; record). Allowlisted tests: new
  `test/unit_test/rag/llm/test_vision_patch_layout_inv206.py`, `test/unit_test/rag/nlp/test_page_grounding_inv206.py`,
  `test/unit_test/rag/utils/test_backfill_vision_page_sizes_inv206.py`; changed `test_query_prodbug_fixes.py` (new
  file anyway), `test/unit_test/rag/svr/test_task_executor.py`, `test/unit_test/rag/utils/test_patch_grounding.py`.
  Not allowlisted: `scripts/backfill_vision_page_sizes.py` (new), `scripts/verify_vision_rebase.sh`, sdk, web, docs.
- **Per-path table** with lab position and pending commits (invariant labels): `revendor_r34/delta.tsv`;
  not-allowlisted list: `revendor_r34/not_allowlisted.txt`.

## 3. The 44 `lab_change` records: lab hunks and verdicts

**Result: 44 of 44 SUPERSEDED; no KEPT hunk.** Every lab-authored line now has a fork counterpart at the target
that does the same job, so step 3 takes the fork bytes for all 44 paths and re-applies nothing. This matches the
standing rule in `go_lab_rebase_prompt.md` ("On a re-vendor of a fork commit at or after `109e9bfbf`: the four
changed files' fork side equals or supersedes the lab side; take the fork bytes … and drop the 'not taken' notes").

Evidence classes:
- **27 records: lab bytes equal a committed fork revision** (column "Lab = fork rev"; 20 of them the target
  itself, 7 an ancestor of it). They carry no lab-authored line; the lab hunks vs the record base are that fork
  commit's own hunks. The non-zero `merge_conflicts` in `summary2.json` for `section_evidence.py`, `sections.py`,
  `test_section_evidence.py`, `test_dialog_service_final_answer.py` and `test_dialog_service_rag_agent_messages.py`
  are artifacts of the stale record base (the fork later amended the same lines: inv-201 `0626b62bc`, inv-194..198
  `6a7dadf60`), not lab content.
- **17 behind-merge records.** Lab-only lines (in no fork revision up to the target): 30 lines in 7 files, all PB-3
  remedy B phrasings the fork ported in `109e9bfbf` ("Ported from the lab", inv-184) in its own form; 0 lines in
  the other 10. Lines dropped by the lab that base and target both keep: none (the 3 in `sparse_vector.py` are the
  lab's rewrite of the same statement). The other differences are fork commits the lab does not carry yet
  (`fork_commits_vs_lab.json`), which `update` brings in.

| # | Path | Class | Register | Base (fork digest) | Lab = fork rev | Lab hunks vs base (in target) | Lab-only lines | Covering fork commit(s) (lab-carried hunks / commit hunks) | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `api/apps/restful_apis/chat_api.py` | behind-merge | RC-24 | 8226e37e9 | - | 1 (1) | 0 | f65316eb6 (inv-189, inv-190) 1/1 | SUPERSEDED |
| 2 | `api/apps/restful_apis/chunk_api.py` | behind-merge | PB-3 | 3ce39fb67 | - | 3 (0) | 3 | 109e9bfbf (inv-184) 1/3 | SUPERSEDED |
| 3 | `api/db/joint_services/tenant_model_service.py` | identical | RC-23 | 6067fd9a8 | 0a4c54fae | 1 (1) | 0 | 0a4c54fae (inv-185d, inv-187) | SUPERSEDED |
| 4 | `api/db/services/dialog_service.py` | behind-merge | RC-24, RC-25, RC-26 | cc916f926 | - | 21 (18) | 0 | f65316eb6 (inv-189, inv-190) 13/15; cac6e0b38 (inv-191) 8/8 | SUPERSEDED |
| 5 | `api/db/services/document_service.py` | behind-merge | PB-3 | 2d3c63ea4 | - | 4 (2) | 9 | 109e9bfbf (inv-184) 3/5 | SUPERSEDED |
| 6 | `api/db/services/llm_service.py` | behind-ff | PB-1 | 8226e37e9 | 462a10720 | 1 (1) | 0 | 462a10720 (inv-173..175) | SUPERSEDED |
| 7 | `api/db/services/section_evidence.py` | behind-ff | PB-5 | f3f9f399c | e6910184f | 7 (1) | 0 | e6910184f (inv-162f) | SUPERSEDED |
| 8 | `api/db/services/vision_pipeline.py` | identical | RC-24, RC-25, RC-29 | 78cb73de6 | 45395f75a | 24 (24) | 0 | 45395f75a (inv-205) | SUPERSEDED |
| 9 | `common/string_utils.py` | identical | PB-3, PB-4 | 3ce39fb67 | 109e9bfbf | 1 (1) | 0 | 109e9bfbf (inv-184) | SUPERSEDED |
| 10 | `rag/advanced_rag/knowlege_compile/raptor.py` | behind-merge | PB-3 | 8a19c6aa5 | - | 2 (2) | 0 | 109e9bfbf (inv-184) 2/2 | SUPERSEDED |
| 11 | `rag/flow/extractor/extractor.py` | identical | RC-16 | 8226e37e9 | d6e3f9d53 | 1 (1) | 0 | d6e3f9d53 (inv-186) | SUPERSEDED |
| 12 | `rag/flow/parser/parser.py` | identical | RC-14, RC-17, RC-18 | 8226e37e9 | d6e3f9d53 | 6 (6) | 0 | d6e3f9d53 (inv-186) | SUPERSEDED |
| 13 | `rag/flow/tokenizer/tokenizer.py` | identical | PB-3 | 6a77523bf | 109e9bfbf | 2 (2) | 0 | 109e9bfbf (inv-184) | SUPERSEDED |
| 14 | `rag/llm/chat_model.py` | behind-merge | RC-24 | 8226e37e9 | - | 1 (1) | 0 | f65316eb6 (inv-189, inv-190) 1/1 | SUPERSEDED |
| 15 | `rag/llm/rerank_model.py` | behind-merge | PB-1 | 8226e37e9 | - | 3 (3) | 0 | 462a10720 (inv-173..175) 3/4 | SUPERSEDED |
| 16 | `rag/nlp/search.py` | behind-merge | PB-1, PB-2, PB-3, RC-3 | 23cca3726 | - | 11 (10) | 0 | 462a10720 (inv-173..175) 6/7; 109e9bfbf (inv-184) 4/5 | SUPERSEDED |
| 17 | `rag/nlp/synonym.py` | identical | PB-2 | 6a4b9be42 | 462a10720 | 1 (1) | 0 | 462a10720 (inv-173..175) | SUPERSEDED |
| 18 | `rag/prompts/vision_multimodal_grounding.md` | identical | RC-25 | 13e49e849 | f65316eb6 | 2 (2) | 0 | f65316eb6 (inv-189, inv-190) | SUPERSEDED |
| 19 | `rag/svr/task_executor.py` | behind-merge | PB-3, RC-13, RC-14 | 2d3c63ea4 | - | 13 (8) | 6 | 109e9bfbf (inv-184) 4/7; 054755be8 (inv-185) 4/7 | SUPERSEDED |
| 20 | `rag/svr/task_executor_refactor/artifact_enrichment.py` | behind-merge | PB-3 | af8c056ba | - | 5 (4) | 0 | 109e9bfbf (inv-184) 4/5 | SUPERSEDED |
| 21 | `rag/svr/task_executor_refactor/chunk_post_processor.py` | behind-merge | PB-3 | d0cfeec38 | - | 3 (2) | 0 | 109e9bfbf (inv-184) 2/3 | SUPERSEDED |
| 22 | `rag/svr/task_executor_refactor/dataflow_service.py` | identical | PB-3, RC-13, RC-14 | d0cfeec38 | 054755be8 | 7 (7) | 0 | 054755be8 (inv-185) | SUPERSEDED |
| 23 | `rag/svr/task_executor_refactor/embedding_service.py` | identical | PB-3 | d0cfeec38 | 109e9bfbf | 2 (2) | 0 | 109e9bfbf (inv-184) | SUPERSEDED |
| 24 | `rag/svr/task_executor_refactor/embedding_utils.py` | identical | PB-3, RC-13, RC-15, RC-22 | d0cfeec38 | 0a4c54fae | 7 (7) | 0 | 0a4c54fae (inv-185d, inv-187) | SUPERSEDED |
| 25 | `rag/svr/task_executor_refactor/raptor_service.py` | behind-merge | PB-3 | d0cfeec38 | - | 2 (0) | 1 | 109e9bfbf (inv-184) by content (lab phrasing; 0 hunks byte-equal) | SUPERSEDED |
| 26 | `rag/svr/task_executor_refactor/task_handler.py` | behind-merge | PB-3 | d0cfeec38 | - | 2 (2) | 0 | 109e9bfbf (inv-184) 2/2 | SUPERSEDED |
| 27 | `rag/utils/qdrant_conn.py` | behind-merge | PB-3 | 90ca91295 | - | 7 (7) | 0 | 109e9bfbf (inv-184) 7/7 | SUPERSEDED |
| 28 | `rag/utils/sections.py` | behind-ff | PB-5 | 78cb73de6 | e6910184f | 3 (0) | 0 | e6910184f (inv-162f) | SUPERSEDED |
| 29 | `rag/utils/sparse_vector.py` | behind-merge | PB-3 | d0cfeec38 | - | 1 (0) | 5 | 109e9bfbf (inv-184) by content (lab phrasing; 0 hunks byte-equal) | SUPERSEDED |
| 30 | `rag/utils/text_lexical_migration.py` | behind-merge | PB-3 | a1ec55458 | - | 2 (1) | 1 | 109e9bfbf (inv-184) 1/2 | SUPERSEDED |
| 31 | `rag/utils/text_sparse_migration.py` | behind-merge | PB-3 | d0cfeec38 | - | 2 (0) | 5 | 109e9bfbf (inv-184) by content (lab phrasing; 0 hunks byte-equal) | SUPERSEDED |
| 32 | `rag/utils/vision_rag.py` | behind-ff | RC-24 | 4f83817cc | f65316eb6 | 2 (2) | 0 | f65316eb6 (inv-189, inv-190) | SUPERSEDED |
| 33 | `test/unit_test/api/db/joint_services/test_tenant_model_service.py` | identical | RC-23 | bab0de076 | 0a4c54fae | 1 (1) | 0 | 0a4c54fae (inv-185d, inv-187) | SUPERSEDED |
| 34 | `test/unit_test/api/db/services/test_dialog_service_final_answer.py` | behind-ff | RC-24, RC-25, RC-26 | 78cb73de6 | cac6e0b38 | 2 (1) | 0 | cac6e0b38 (inv-191) | SUPERSEDED |
| 35 | `test/unit_test/api/db/services/test_dialog_service_prompt_sanitization.py` | identical | RC-24 | 78cb73de6 | f65316eb6 | 1 (1) | 0 | f65316eb6 (inv-189, inv-190) | SUPERSEDED |
| 36 | `test/unit_test/api/db/services/test_dialog_service_rag_agent_messages.py` | behind-ff | RC-26 | cc916f926 | cac6e0b38 | 3 (2) | 0 | cac6e0b38 (inv-191) | SUPERSEDED |
| 37 | `test/unit_test/api/db/services/test_grounding_table_glue.py` | identical | RC-24 | e778517e9 | f65316eb6 | 3 (3) | 0 | f65316eb6 (inv-189, inv-190) | SUPERSEDED |
| 38 | `test/unit_test/api/db/services/test_mixed_evidence_grounding.py` | identical | RC-25 | 78cb73de6 | f65316eb6 | 1 (1) | 0 | f65316eb6 (inv-189, inv-190) | SUPERSEDED |
| 39 | `test/unit_test/api/db/services/test_section_evidence.py` | behind-ff | PB-5 | f3f9f399c | e6910184f | 2 (1) | 0 | e6910184f (inv-162f) | SUPERSEDED |
| 40 | `test/unit_test/api/db/services/test_vision_toggles.py` | identical | RC-24 | 4274aa7f4 | f65316eb6 | 1 (1) | 0 | f65316eb6 (inv-189, inv-190) | SUPERSEDED |
| 41 | `test/unit_test/rag/svr/task_executor_refactor/test_artifact_enrichment.py` | identical | PB-3 | af8c056ba | 109e9bfbf | 1 (1) | 0 | 109e9bfbf (inv-184) | SUPERSEDED |
| 42 | `test/unit_test/rag/svr/task_executor_refactor/test_dataflow_service.py` | identical | RC-14 | 6a4b9be42 | 054755be8 | 1 (1) | 0 | 054755be8 (inv-185) | SUPERSEDED |
| 43 | `test/unit_test/rag/svr/task_executor_refactor/test_embedding_utils.py` | identical | PB-3 | 8226e37e9 | 109e9bfbf | 4 (4) | 0 | 109e9bfbf (inv-184) | SUPERSEDED |
| 44 | `test/unit_test/rag/svr/task_executor_refactor/test_text_sparse_inv171.py` | identical | PB-3 | d0cfeec38 | 109e9bfbf | 4 (4) | 0 | 109e9bfbf (inv-184) | SUPERSEDED |

### 3.1 Behind-merge records: lab-authored content and its target counterpart

Target line numbers are `git show e2261192e:<path>`.

- `api/apps/restful_apis/chunk_api.py` (PB-3). Lab-only: `_attach_chunk_vectors(…, title_weighted=True)` with
  `_attach_chunk_sparse_vector(embd_mdl, d, doc.name, text)` (lab :116, :126, :1397). Target :120
  `_attach_chunk_vectors(…, title_weighted=True, stored=None)` (109e9bfbf; `stored=` is inv-172's canonical sparse
  input), callers :1254 and :1432; the target also checks the insert/update result (:1256-1264, inv-198
  `6a7dadf60`). SUPERSEDED.
- `api/db/services/document_service.py` (PB-3). Lab-only: `embed_upload_chunks` encodes model sparse inline (lab
  :2227-2244). Target :2261 `embed_upload_chunks` (dense only, PB-3 rule `row_has_evidence_text`), then :2400
  `EmbeddingUtils.attach_sparse_vectors(cks)` (inv-172 `26c8d8013`, canonical text sparse, skips the same rows).
  SUPERSEDED (the inline sparse was the lab's stand-in for the missing inv-172, which step 3 vendors).
- `rag/svr/task_executor.py` (PB-3, RC-13, RC-14). Lab-only: `embed_dataflow_chunks` model-sparse inline attach (lab
  :2214, :2238-2247; recorded in `go_lab_rebase_prompt.md` as "Not applicable, the lab keeps it … which the lab
  lacks [inv-172]") and RAPTOR `chunk_list(…, sort_by_position=True)` without the fork's extra arguments (lab :2665,
  :2726). Target :2231 `embed_dataflow_chunks` (docstring: "no sparse vector here; `run_dataflow` attaches it …
  (invariant 172)") and :2404 `thread_pool_exec(EmbeddingUtils.attach_sparse_vectors, chunks)`; RAPTOR :2688, :2750
  through `raptor_source_chunks` with `exclude_fields=RAPTOR_LEAF_EXCLUDED_FIELDS, available_only=True,
  retrieve_all=True` (6f5cfe3c6 inv-180..183, 750acf7cb inv-183 F-R-3). RC-13/14 hunks: 054755be8 4/7 carried, the rest
  context. SUPERSEDED. Precondition: the text sparse config of SV-c is set in the lab (ledger Gate SV-c), else
  `attach_sparse_vectors` is a no-op for legacy dataflow rows exactly as for the refactored executor.
- `rag/svr/task_executor_refactor/raptor_service.py` (PB-3). Lab-only: the same `chunk_list` call (lab :332). Target
  :59 `raptor_source_rows` (109e9bfbf), :333 and :365 with the fork's extra arguments. SUPERSEDED.
- `rag/utils/sparse_vector.py` (PB-3). Lab-only: `sparse_source_text` returns `""` when `chunk_embedding_text` is
  empty (lab :154-160). Target :149-171: returns `""` when `not row_has_evidence_text(payload)` (:164, 109e9bfbf) and
  prefixes `heading_prefix_kwd` (inv-172). The rebase prompt already marks the lab side "Not applicable". SUPERSEDED.
- `rag/utils/text_lexical_migration.py` (PB-3). Lab-only: one-line `vector = … if without_text else …` (lab :562).
  Target :562-567 the same branch (109e9bfbf), plus `payload_language` (F-Q-15, 6f5cfe3c6). SUPERSEDED.
- `rag/utils/text_sparse_migration.py` (PB-3). Lab-only: verify refuses any stored sparse vector on a row without
  evidence text; rewrite empties it (lab :146-176). Target :147-150, :173: same rule, but an explicitly empty sparse
  vector (`indices == []`, the shape `_make_point` writes) counts as none (109e9bfbf's deliberate deviation), plus
  `payload_language`. SUPERSEDED (the fork's form is the stricter-correct one for points written by the new
  `_make_point`).
- `rag/svr/task_executor_refactor/artifact_enrichment.py` (PB-3). No lab-only line; the lab lacks the fork's inv-172
  `EmbeddingUtils.attach_sparse_vectors([point])` after the re-embed (recorded "not taken: the lab does not vendor
  inv-172"). Target :922 has it. SUPERSEDED: step 3 vendors inv-172, so the reason for the omission is gone.
- `rag/svr/task_executor_refactor/chunk_post_processor.py` (PB-3). No lab-only line; the lab's
  `row_has_evidence_text` import sits one line higher. Target :40, :888, :909. SUPERSEDED (the duplicate import in
  the merge output is a merge artifact).
- `api/db/services/dialog_service.py` (RC-24/25/26). No lab-only line. The lab equals fork `cac6e0b38` except the
  four `tenant_ids = list(dict.fromkeys(…))` lines of 6f5cfe3c6 (F-Q-10, request order), which the lab lacks
  (`dialog_service.py.lab_vs_nearest.diff`). Pending at step 3: 6f5cfe3c6, 6a7dadf60, 0626b62bc (the 3-value unpack
  of `assemble_section_groups`), 14b4a7fed. SUPERSEDED.
- `rag/nlp/search.py` (PB-1, PB-2, PB-3, RC-3). No lab-only line. Lab = 462a10720 minus its RC-1 hunk, plus
  109e9bfbf's RC-8 `"vector": []` (target :3033, :3116). 6/7 hunks of 462a10720 and 4/5 of 109e9bfbf carried; merge
  is clean and equals the target. SUPERSEDED; RC-1 enters with the update (lab-declined, section 9).
- `rag/llm/rerank_model.py` (PB-1). No lab-only line; 3/4 hunks of 462a10720 carried (F-Q-19 `image_refusal`); the 4th is
  RC-2 (WARNING on encode failure, target :576-580), lab-declined (section 9). SUPERSEDED.
- `rag/utils/qdrant_conn.py` (PB-3). No lab-only line; 109e9bfbf 7/7 carried (target :977, :1822
  `unexpected_text_vector`). The record's "query-time clause (`c1c88e247`) removed" refers to a lab commit; the fork
  never had the clause and the target lacks it. SUPERSEDED.
- `rag/advanced_rag/knowlege_compile/raptor.py` (PB-3): target :405 `has_evidence_text(None, cnt)`, 109e9bfbf 2/2.
  `rag/svr/task_executor_refactor/task_handler.py` (PB-3): target :63/:1340 `toc_source_row`, 109e9bfbf 2/2.
  `rag/llm/chat_model.py` (RC-24, comment only): target :1084 carries the lab's comment (f65316eb6).
  `api/apps/restful_apis/chat_api.py` (RC-24): target :281 `"vision_grounding_request_timeout_seconds": 600`
  (f65316eb6). All SUPERSEDED.

### 3.2 Lab-declined fork changes that `update` brings in

These are not lab hunks (the lab never wrote them) but fork hunks the lab deliberately did not take; at step 3
they arrive with the fork bytes unless the operator declines them again:
- **RC-1** (`rag/nlp/search.py` target :1782-1783, `462a10720`): citations in chunk order instead of
  `list(set(…))[:4]`. Register: "Not taken into the lab: it changes which citations an answer gets … needs its own
  decision." Optional decline patch: `revendor_r34/patches/OPTIONAL_decline_RC-1.rag__nlp__search.py.patch`
  (`git apply --check` on the target blob: OK). Declining also breaks the fork pin
  `test/unit_test/rag/nlp/test_hash_seed_order.py` (new, `462a10720`) cell
  `test_insert_citations_keeps_the_first_four_tied_chunks` (:148); it would have to be edited and recorded too.
- **RC-2** (`rag/llm/rerank_model.py` target :576-580, `462a10720`): WARNING when a rerank image cannot be encoded.
  Register: "Not taken into the lab yet." Optional decline patch:
  `revendor_r34/patches/OPTIONAL_decline_RC-2.rag__llm__rerank_model.py.patch` (`--check` OK).
- **inv-172** (`26c8d8013`, canonical heading-prefix text sparse, in 9 runtime files + `heading_prefix_sparse_reconcile.py`):
  the 2026-10-08 Gate SV exception re-vendored only `d0cfeec38` "(later P1 commits, e.g. inv-172 `26c8d8013`, are
  not)". The whole-tree `update` cannot exclude it (it is interleaved with every PB-3 file). This needs the
  operator's per-commit re-copy decision like every other commit here (`go_lab_rebase_prompt.md`).
- Recommendation: take all three (fork authoritative; RC-1/RC-2 are deployed production fixes since 2026-10-19).

## 4. New non-test files: reach and closure

Of the 51 new allowlisted paths, 4 are not tests. Correction to the plan: only **3 are needed at runtime**;
`heading_prefix_sparse_reconcile.py` is a library of an operator script.

| New file | Pending commits | Importers / readers (post-update tree, `sim/vendor`) | Lab worker reach |
|---|---|---|---|
| `common/liveness.py` | 2d6ed6e86 (inv-199) | `rag/llm/chat_model.py:36` (`report_liveness`, calls :600-607), `rag/nlp/search.py:32` (`@reports_liveness` :2544), `api/db/services/llm_service.py:30` (:619, :697, :757), `api/apps/restful_apis/chat_api.py:61` (`liveness_reporter` :1824) | Import-time for query and answer workers (chat_model, search, llm_service). No reporter is installed outside `chat_api` (not imported by the workers), so every `report_liveness()` is a no-op there (`_reporter` default None, `liveness.py:30-37`). Pin: `test/unit_test/api/test_sse_producer_liveness.py`. |
| `rag/utils/dataset_language.py` | 6f5cfe3c6 (inv-180..183, F-Q-15) | `rag/utils/text_lexical_migration.py:34`, `rag/utils/text_sparse_migration.py:49`, `rag/utils/heading_prefix_sparse_reconcile.py:42` | Import-time for the index worker (`canonical_index.py:537` imports `text_lexical_migration`; `qdrant_conn` imports it lazily at :168, :865, :1078, :1266). The DB read (`KnowledgebaseService.get_by_id`, `dataset_language.py:38-40`) runs only inside `payload_language`, used by `TextLexicalMigrator._backfill_point` (:566, driven by `apply(writes_paused=…)`) and `TextSparseSpaceMigrator` verify/rewrite (:147-176): operator migration paths, not worker paths. Pins: `test_tokenizer_language_context.py`, `test_query_prodbug_fixes.py`, `test_settings_prodbug_fixes.py`. |
| `rag/prompts/agentic_rag_router.md` | 20e407852 (inv-202 d) | `load_prompt("agentic_rag_router")` at `rag/advanced_rag/agentic_rag.py:375` (`RAGTools.sys_prompt`), called by `dialog_service.py:5186, :5188, :5316, :5318` (rag_agent path) | Answer worker on an agentic dialog (`RAGTools` imported at `dialog_service.py:25`). Without the file the call raises `FileNotFoundError` (`template.py:13-14`); it is in the `--path` set. The ingestor's `vendor/rag/prompts` mount carries it too. Pin: `test/unit_test/rag/llm/test_agentic_rag_router_prompt.py`. |
| `rag/utils/heading_prefix_sparse_reconcile.py` | 26c8d8013, 6f5cfe3c6, 109e9bfbf | No vendored importer. Fork-wide (`git grep e2261192e`): `scripts/reconcile_heading_prefix_sparse.py` (not allowlisted) and two tests | None at runtime. Allowlisted (`rag/**.py`), so `update` requires it. Pins `test_heading_prefix_sparse_reconcile.py`, `test_prodbug_text_vectors_store.py` import it directly. |

- **inv-206's new file** `scripts/backfill_vision_page_sizes.py` is not allowlisted. No vendored runtime file
  references it; only `test/unit_test/rag/utils/test_backfill_vision_page_sizes_inv206.py:27-28` loads it by path
  (`parents[4] / "scripts" / …`, `spec_from_file_location`). That pin cannot run in the lab tree (the file is
  absent), and the AST closure does not see a path load. Same for `test_prodbug_text_vectors_store.py:488`
  (`import_module("scripts.migrate_pb3_text_vectors")`, not allowlisted, inv-184).
- **Closure at the target (simulation):** missing local imports **2** (`layout_recognizer.py: deepdoc.vision.dla_cli`,
  `chat_model.py: rag.svr.jina_server`), both pre-existing; none involves a new file. All runtime imports of the
  three runtime files resolve inside the 1,285-file tree.
- No sidecar module outside `vendor/` (`canonical*.py`, `lab_imports.py`, `harness/`) references any of the four
  (grep: no hits).

## 5. `canonical_answer.py` route copies

`RouteCopyDriftTests.REVIEWED` (`test_canonical_answer.py:1641-1681`) digests 7 functions (sha256 of
`ast.get_source_segment`) of the vendored `chat_api.py` and `api_utils.py`. Recomputed on the target blobs
(`revendor_r34/route_copy_digests.json`; diffs `revendor_r34/route_*.lab_vs_target.diff`):

| Function | Target lines | Changed | Fork commit | New digest | Recommendation |
|---|---|---|---|---|---|
| `chat_api.session_completion` (copied as `run_turn`) | 1650-1872 | yes | 2d6ed6e86 (inv-199) | `ba63150bcdf2c1061ce2706e102a4083a69b7356e48518aa38e93bb86ead66d1` | **No change to `run_turn`; re-review and update the digest.** The two hunks are route machinery the copy does not carry: (1) the producer loop over `_iter_sse_payloads()` wrapped in `with liveness_reporter(_queue_liveness_reporter(out_queue))`; (2) `_relay_sse_with_keepalive(…, idle_timeout=_sse_idle_timeout_for(dia.llm_setting))`. In the lab Go owns the relay: a keepalive comment after every 15 s of silence from its own timer, independent of the producer (`internal/service/chat_fork_stream.go:68-75, 303-327`; `internal/forkanswer/laberror.go:202-211`), so it cannot be starved, and the turn is bounded by the fixed `fork_sidecar.answer.timeout` (`laberror.go:175-181, 221-232`), not a per-dialog idle bound. The vendored `report_liveness()` calls stay no-ops in the worker (section 4). Recorded difference, not a port: the Go budget does not scale with a dialog's `vision_grounding_request_timeout_seconds`. |
| `api_utils.server_error_response` (copied as `error_body`, `canonical_answer.py:661-678`) | 138-155 | yes | 90ca91295 (inv-176..179) | `e7d5d15f0a7a3589d77fd7c5c7a5d6331eb41efc0458acb7a50f3d20f76de4d2` | **Re-copy (port into `error_body`) and update the digest.** The fork now answers Unauthorized only for a structured `getattr(e, "code", None) == 401`; a message mentioning "401"/"unauthorized" (a provider's credential error) no longer logs the user out, and the try/except around the check is gone. The lab copy still has the message test (`canonical_answer.py:664-669`), so a model-provider 401 in an answer turn would map to HTTP 401 `Unauthorized`. Also re-check Go's own `serverErrorResponse` in `internal/forkquery/route` (section 6). |
| `chat_api._get_bool_request_flag` | 468-476 | no | - | unchanged | none |
| `chat_api._sanitize_json_floats` | 67-96 | no | - | unchanged | none |
| `api_utils.get_json_result` | 255-257 | no | - | unchanged | none |
| `api_utils.get_error_data_result` | 410-421 | no | - | unchanged | none |
| `api_utils.get_data_error_result` | 123-135 | no | - | unchanged | none |

The line comments in `REVIEWED` (e.g. `chat_api.py:1599-1815`, `api_utils.py:138-156`) and the `run_turn`/`error_body`
docstrings (`canonical_answer.py:477`, `:662`) name the old lines and need the new ones (1650-1872 with decorators
:1648-1649; 138-155). UNVERIFIED: the exact decorator lines of the target `session_completion` (not read).

### 5.1 Other copies pinned outside the vendor (found by this enumeration)

- **`canonical_validate.py` `ROUTE_FUNCTIONS` / `EXTRACTED` (`:53-78`)**: digests (from the first decorator,
  dedented) of 6 vendored route functions; `check_routes` raises `BoundaryError("route_drift")` at worker start
  on any mismatch (`:175-197`), so **the validate pool would not start after step 3** without an update.
  Recomputed on the post-update scratch tree (`revendor_r34/validate_route_digests.json`, diffs
  `revendor_r34/validate_*.lab_vs_target.diff`):
  - `dataset_api.create` CHANGED (6f5cfe3c6, F-SET-15): new digest
    `3fb133d1203c7083e4789976a72073e77ecfa303fb63577219e998ccfa9a9ebf`. After the first
    `validate_and_parse_json_request(request, CreateDatasetReq)` the route parses again with `exclude_unset=True`
    and replaces `req["parser_config"]` with only the keys the client sent. This is inside the statements the
    worker mirrors "up to the model call" (`canonical_validate.py:62-66`), so the worker's output changes:
    **port** (re-review the mirrored statements and the Go consumer of the validated `parser_config`).
  - `document_api.update_document` CHANGED (6f5cfe3c6, F-SET-10/F-OCR-2/F-SET-12): new digest
    `d9321ced4f260815f6980379343d81b9d46fc1f6ef08d47d0ffb52f6a23e5739`; the null-name refusal text is still in
    the function (the second `check_routes` condition holds). The changes reorder writes after the mirrored
    `UpdateDocumentReq(**req)`; re-review whether the worker's cut point is before all of them, then update the
    digest (likely no code change; UNVERIFIED until that review).
  - unchanged: `get_request_json`, `_coerce_request_data`, `_normalize_legacy_raptor_config`, `dataset_api.update`.
  - `ROUTE_BINDINGS` (`:79-87`) all still hold at the target (each name has exactly one top-level binding of the
    pinned kind; checked on `sim/vendor`).
- **`testdata/fork_settings_golden.json`** (`test_fork_settings_golden.py:77-88`, Go `internal/forksettings/golden_test.go`,
  `forksettings.go`): its header pins `manifest_source_head` = `d0cfeec38` and 14 vendored source digests; 10 of the
  14 change at the target (`document_api.py`, `dataset_api_service.py`, `document_api_service.py`,
  `document_service.py`, `api_utils.py`, `validation_utils.py`, `metadata_utils.py`, `chunk_post_processor.py`,
  `ocr_config.py`, `vision_rag.py`). Step 3 must regenerate it (`harness/gen_fork_settings_golden.py`) and re-check
  the Go ports against the new file (`vision_patch_percentile` default 75 -> 90 is one visible change; the golden
  has 57 cells with 75).
- `testdata/q1_retrieval_goldens.json` records `vendored_source_head` `d0cfeec38` (`harness/gen_retrieval_goldens.py:1607`);
  no test found comparing it with the manifest (grep). Regeneration is needed only if the retrieval path's output
  changes (RC-1 citation order does not touch `/retrieval`; inv-180..183/199/206 `search.py` changes might).
  UNVERIFIED: whether `test_retrieval_goldens.py`/Go `golden_test.go` still pass on the new tree.
- `test_canonical_admit.py:235` and `test_canonical_validate.py:302` compare `provenance.fork_commit` with the
  manifest's `source_head` dynamically: no edit needed.

## 6. Route-layer fork changes vs the lab's Go API

Delegated to a read-only sub-agent (CodeGraph on the worktree; every row read in code); its file is kept as `revendor_r34/section6_routes_raw.md`. Caller note: the lab stores no `vision_patch_percentile` in any of its 27 datasets (section 6.1), so the inv-206 percentile migration is not needed in the lab.

### Facts that decide many rows (verified by reading the code)

- **F1. Content writes on Qdrant are refused.** The lab's doc engine is `qdrant` (`docker/config_go/service_conf.go-lab.yaml.tmpl:6`, `internal/engine/global.go:72-82`).
  - `qdrant.DocEngine.InsertChunks` always returns `ErrUnsupported` (`internal/engine/qdrant/docengine.go:84-86`).
  - `UpdateChunks` accepts only three shapes: an `available_int` toggle, pagerank set, and pagerank remove. Anything else is `unsupported` (`docengine.go:532-567`).
  - This is recorded invariant L17 (`docs/develop/go_lab_rebase_prompt.md:691-711`, "Refused with ErrUnsupported: content-bearing inserts and updates").
  - Consequence: the lab's Go `POST .../chunks` (add) and content `PATCH .../chunks/<id>` (update) always answer an error.
- **F2. `Search` on Qdrant is filter-only.** It refuses any match expression, rank feature or order, and any filter other than exactly `{doc_id}` (`docengine.go:350-366`).
  - Go's chunk `List` always sends either an `OrderBy` (no keywords) or `MatchExprs` (keywords), plus a `must_not` filter (`internal/service/chunk/chunk.go:865-928`).
  - So `GET .../documents/<id>/chunks` is refused on the lab.
- **F3. Go refuses fork-profile datasets on its own search routes.**
  - `POST /datasets/search` and `POST /datasets/<id>/search` go to `DatasetService.SearchDatasets` → `forkGuard` (`internal/service/dataset/search.go:139-144`).
  - `POST /searchbots/retrieval_test` goes to `ChunkService.RetrievalTest` → `forkGuard` (`internal/service/chunk/chunk.go:204-209`).
  - Both answer `dao.ErrForkRetrieval`, "fork datasets are retrieved through POST /api/v1/retrieval (Gate Q1)" (`internal/dao/fork_profile.go:382`). The refusal is pinned by `TestRetrievalRoutesAnswerTheForkRefusal` (`internal/handler/searchbot_fork_test.go:120`).
  - Only `/api/v1/retrieval` runs fork retrieval (`internal/router/router.go:211-212`, `internal/forkquery/route`).
- **F4. Fork settings are a Go port plus a validator worker.**
  - Dataset create/update and document PATCH on fork-profile datasets run Go ports in `internal/forksettings` and `internal/service/dataset/fork_routes.go` / `internal/service/document/fork_document_update.go`.
  - Request validation runs the vendored `api/utils/validation_utils.py` in the sidecar validate worker (`vision_sidecar/canonical_validate.py:240-247`).
  - So `validation_utils.py` changes reach the lab by re-vendor. `dataset_api_service` / `document_api_service` changes do not, unless Go ports them.
  - The worker also pins the digests of the route functions `dataset_api.create`, `dataset_api.update` and `document_api.update_document` (`canonical_validate.py:67-74`; any change stops the worker at start-up).
  - Checked with `ast` (vendored vs e2261192e): `create` CHANGED, `update` same, `update_document` CHANGED. **The re-vendor stops the validate worker until those two digests and the worker's replay of the routes are updated.**
- **F5. No proxy fallback.** The router has no proxy to Python. Unmatched routes go to `engine.NoRoute(r.noRoute)` (`router.go:743-757`).

### Table

Classes: **IN-GO** = already in Go; **PORT** = Go port needed; **GAP/NA** = recorded gap or not applicable; **RE-VENDOR** = reaches the lab through the vendored code the sidecar runs.

| commit | invariant / item | fork file:lines (e2261192e) | behaviour | class | Go evidence | notes |
|---|---|---|---|---|---|---|
| 90ca91295 | inv-176 F-SET-8 top-level `ext` | `api/apps/services/dataset_api_service.py:305-325, 449-451, 705-707` | `ext` admits only `similarity_threshold`/`vector_similarity_weight` in [0,1]; anything else is refused | IN-GO (security), **differs** | validator ext rule `vision_sidecar/canonical_validate.py:270-294` (only request-model fields, minus `EXT_RESERVED` :49, re-validated); Go applies the validated values `internal/forksettings/dataset.go:24-32`, `fork_routes.go:379-381` | Server-owned columns (id, tenant_id, counters, status) are not model fields, so the lab refuses them. The admitted set still differs: the lab admits any model field (name, permission, parser_config, pagerank…), which the fork now refuses. The lab refuses `similarity_threshold`/`vector_similarity_weight` as `unknown_field`, because `CreateDatasetReq` has no such fields (`validation_utils.py:762ff`), while the fork admits them. Parity decision. |
| 90ca91295 | inv-177 F-Q-13 structured 401 only | `api/utils/api_utils.py:138-147` | only `e.code == 401` maps to HTTP 401; text "401"/"unauthorized" no longer does | **PORT** | `internal/forkquery/route/answers.go:108-112` and `internal/forksettings/validate/route.go:114` still map text containing "401"/"unauthorized" to HTTP 401 | Caller excluded `canonical_answer.error_body`, but the two Go copies are live (`/api/v1/retrieval` error path via `route.go:89`, `answers.go:128`, `handler.go:56,87`, `decode.go:25`; the settings validator route). Pins that must flip: `route_test.go:121-129` ("401 in repr", "unauthorized in repr") and the `unauthorized_text` golden case (`golden_test.go:555`). |
| 90ca91295 | inv-178 F-ADM-1 bootstrap password file | `admin/server/auth.py:178-210` | mkstemp (O_EXCL, 0600) + fsync + os.replace; temp file removed on failure | IN-GO, equivalent | `internal/admin/bootstrap.go:126-161` (`replaceWithPrivateFile`: O_EXCL 0600 temp, rename) | Catalogue: lab fixed first (L33). |
| 90ca91295 | inv-179 F-ADM-2 (a) password file before account | `admin/server/auth.py:232-243` | no superuser is created unless its generated password was persisted | **PORT** | `internal/admin/bootstrap.go:310-339` writes the file after the commit; on failure it logs "NOT recoverable" and keeps the admin. Pinned the old way by `TestBootstrapPasswordFileWriteFailureStillCreatesTheAdmin` (`bootstrap_test.go:369`) | Admin mode is Go in the lab (fork admin server not vendored). |
| 90ca91295 | inv-179 (b) failed tenant step leaves no superuser | `admin/server/auth.py:244-253, 341-352` | undo the rows | IN-GO, equivalent | `bootstrap.go:310-320` (user + tenant + membership in one transaction) | |
| 90ca91295 | inv-179 (c) idempotent tenant + membership repair every start | `admin/server/auth.py:278-280, 309-338` | backfill a missing tenant and a missing owner membership; log a wrong role | **PORT** (minor) | `bootstrap.go:236-255` backfills only a missing tenant and returns on an existing tenant without checking membership | Reach: only a DB whose membership row is missing (Go itself creates both atomically). |
| 6f5cfe3c6 | inv-180 F-Q-17 agent session delete, null id | `api/apps/restful_apis/agent_api.py:563-566` | refuse null/blank ids ("Invalid session id …") | GAP/NA | Go ids come from the query string, split and trimmed, empty dropped (`internal/handler/agent.go:1008-1017`); service refuses empty (`internal/service/agent_sessions.go:461-465`) | A null cannot be expressed in Go's request shape. |
| 6f5cfe3c6 | inv-180 F-Q-17 chat session delete, null id | `api/apps/restful_apis/chat_api.py:1298-1302` | refuse null id before lookup | IN-GO, **message differs** | `internal/service/chat_session.go:346-376` (null → "None"), `:300-304` "The chat doesn't own the session None"; pin `TestDeleteSessionsNonStrIDDeviations` (`chat_duplicate_ids_test.go:152`) | Nothing is deleted in either. Fork now says "Invalid session id None". |
| 6f5cfe3c6 | inv-180 F-Q-10 tenant order in `/retrieval` | `api/apps/restful_apis/chunk_api.py:552` | `dict.fromkeys` over `get_by_ids` rows (first appearance over the datasets in primary-key order; the fork's "request order" comment is wrong, register RC-35) | IN-GO, **differs** → parity PORT | `internal/forkquery/route/route.go:496-502` `distinctInOrder` over the id-sorted rows; worker checks the fork's order `vision_sidecar/canonical_query.py:243-245` | Both are deterministic. The fork uses id order and Go used sorted order. Ported in 3b slice F-Q-10 (`r35_3b/fq10_record.md`): Go sends the fork's order and the worker's `tenant_order` check derives it. The fork's multi-tenant parent lookup is in `search.py` (re-vendor). |
| 6f5cfe3c6 | inv-181 F-Q-15 dataset language on add/update chunk | `chunk_api.py:1205-1207, 1380-1382` | tokenise in the dataset language | IN-GO, but GAP/NA on lab | Go tokenises with `datasetLanguageOf(kb)` (`internal/service/chunk/chunk.go:1439-1456`, `1131`, `1949`) | On the lab the insert/update is refused anyway (F1, L17). |
| 6f5cfe3c6 | inv-182 F-SET-15 create keeps only sent parser_config keys | `api/apps/restful_apis/dataset_api.py:152-158` | second `exclude_unset=True` dump; only sent keys override `get_parser_config` | **PORT** (worker + Go) | Go uses the full create dump (`fork_routes.go:163-197`, `forksettings.DatasetParserConfig`); catalogue: "lab mirrors the fork" | The route function changed, so the validate worker digest stops the worker (F4). The worker must return the sent keys and Go must use them. |
| 6f5cfe3c6 | inv-182 F-SET-10/F-OCR-2 PATCH: precondition before first write | `api/apps/restful_apis/document_api.py:347-376` | `reparse_blocked` before meta/name/config writes | IN-GO, equivalent | `internal/service/document/fork_document_update.go:27, 72-73, 166` (precondition and admission before meta_fields, rename, config) | The route function changed, so the worker digest needs an update (F4). |
| 6f5cfe3c6 | inv-182 F-SET-12 reset keys removed from the stored row | `document_api.py:331-337, 374` (`remove_keys`) | stored row loses reset keys | IN-GO, equivalent | `internal/forksettings/parser_config.go:304-386` (`ResetKeys` deleted) | |
| 6f5cfe3c6 | inv-182 F-SET-6 document `ext` flattened; stored `ext` removed | `document_api.py:336-337`; `document_api_service.py:31-50` | fold a literal `ext` into the top level; the submitted envelope wins; the stored `ext` key is deleted | **PORT** | `internal/forksettings/parser_config.go:293-302` "`ext` stays a key"; `ApplyConfigWrite` never removes `ext` | 121 production documents carry `ext` (catalogue). |
| 6f5cfe3c6 | inv-182 F-SET-1 chunk-method PATCH keeps stored keys | `document_api_service.py:116-123` | `deep_merge(defaults, flatten(stored))`, remove `ext` | IN-GO, **differs** | `parser_config.go:357-368` (`DefaultsFor`: stored keys win) | Differs only in the `ext` flatten/removal (see F-SET-6). |
| 6f5cfe3c6 | inv-183 F-V-2 status toggle reapplies stores when status is equal; store failure is an error | `document_api.py:2205-2232`; `document_api_service.py:209-256` | retry reconciles | IN-GO, **differs** | `internal/service/document/document_dataset_update.go:69-127` and `document_parse.go:729-760`: failure reverts status and availability (`revertStatusToggle` :157ff); the equal-status early return stays (:73) | Both make a retry correct after a failure. Go does not repair a drift that had no failed request. |
| 6f5cfe3c6 | inv-183 F-T-1 toggle skips TOC rows | `document_api_service.py:241-252` | `must_not exists [compile_kwd, toc_kwd]` | **PORT** | `internal/service/document/wiki_refresh.go:68-106` selects every non-navigation, non-wiki row; no `toc_kwd` exclusion | Catalogue F-T-1: "lab mirrors the fork (L28)". After disable and enable, the TOC row is available. |
| 6f5cfe3c6 | inv-182 F-SET-14 auto_metadata_config mapping | `dataset_api_service.py:325-331`, used at create/update | map `metadata`/`built_in_metadata` | **PORT** | `internal/forksettings/dataset.go:63-104` still reads `fields`/`enabled`, so it writes `metadata: []` and `enable_metadata: true` | Catalogue: body path "belongs to the metadata gate"; the Go code still runs it on both create (`dataset.go:47`) and update (`:25`). |
| 6f5cfe3c6 | inv-182 F-SET-5 parent_child flatten only when the request is about child chunking | `dataset_api_service.py:723-741` | a partial update no longer clears parent-child | **PORT** | `internal/forksettings/dataset.go:126-149` ("F-SET-5 mirrored") | |
| 6f5cfe3c6 | inv-182 F-SET-9 store steps after every refusal | `dataset_api_service.py:826-832` | | IN-GO, equivalent | `fork_routes.go:318-351` (first pass answers every refusal and rolls back); `fork_vision_settings.go:26-35` | |
| 6f5cfe3c6 | inv-182 F-SET-16 a failed vision store step refuses | `dataset_api_service.py:346-423` (`_apply_vision_store_changes`) | error refuses the update | IN-GO, **order differs** | `internal/service/dataset/fork_vision_settings.go:404-430` (`fork_vision_store` refusal, nothing saved) | Go runs sparse wipe then quantization. The fork runs quantization then sparse wipe, putting the irreversible step last. Parity/robustness note. |
| 6f5cfe3c6 | inv-182 F-SET-17 empty-dataset collection reset; refused while parsing | same function, first block | drop the empty per-dataset collection on a schema change; refuse while RUNNING/SCHEDULE | IN-GO, equivalent | `fork_vision_settings.go:343, 404-416` (drop when `ChunkNum == 0`), `:78-79` `refusalVisionRunning` | |
| 6f5cfe3c6 | inv-182 F-SET-11 `audio` defaults; unknown method | `api/utils/api_utils.py:529-533` | `audio` gets the base defaults; unknown method raises ValueError | **PORT** (parity) | `internal/forksettings/forksettings.go` `ErrAudioDefaults`; `fork_routes.go:269-277` refuses `audio` by name | The lab refuses `audio`, which the fork now admits. For an unknown method the validator's `chunk_method` Literal refuses first. Not separately verified. |
| 6f5cfe3c6 | inv-183 F-L-4 dataset delete keeps the dataset while a document settles | `dataset_api_service.py:534-562` | | IN-GO, **differs** | `internal/service/dataset/crud.go:428-438` `forkrun.GuardForkDocuments` refuses before any removal (L24) | Go refuses the whole request, which is stricter. Fork logs vision-drop failures (`:577-587`); Go returns them as errors. |
| 6f5cfe3c6 | inv-183 F-L-4 file delete: docs first, blob/folder/skill index kept while settling | `api/apps/services/file_api_service.py:236-240, 318-347, 408-435` | | IN-GO (guard), skill-index order UNVERIFIED | `internal/service/file/file_delete.go:62-81, 141-153` (guard before blob removal; `RemoveDocumentKeepFile` `document_crud.go:320-338`) | Did not check where Go deletes the skill index relative to children. |
| 6f5cfe3c6 | inv-182 F-SET-2 `overlapped_percent` float; typed `parser_config.ext` check | `api/utils/validation_utils.py:559, 661-669` | | RE-VENDOR | validator imports the vendored `validation_utils` (`canonical_validate.py:240-247`) | Did not check that Go's downstream accepts a float `overlapped_percent` (generic `json.Number` values; likely fine). |
| 6f5cfe3c6 | inv-182 F-SET-3 vision-model check moved to `CreateDatasetReq`; update checks the merged config | `validation_utils.py:780-787, 1077-1081` | | RE-VENDOR + IN-GO | Go checks merged config on update (`fork_routes.go:585-591`) and create (`:213-217`) | |
| 750acf7cb | inv-182 F-SET-4 embedding-model change refused on a dataset with chunks unless `check_embedding` passes | `dataset_api_service.py:816-823` | | **PORT** | `fork_routes.go:471-489` resolves and stores `embd_id` with no chunk-count/compatibility guard; no guard anywhere in `internal/service/dataset` (grep) | Go has `CheckEmbedding` (`internal/service/dataset/embedding.go:40`). Did not check whether it can sample fork-profile Qdrant chunks (F2 may refuse its search). |
| 109e9bfbf | inv-184 PB-3 no vectors for chunks without evidence text (add/update chunk) | `chunk_api.py:120-132, 1254, 1432` | | GAP/NA | F1 (L17): content insert/update refused on Qdrant | Go AddChunk always embeds (`chunk.go:1519-1540`); only relevant if L17 is lifted. |
| 26c8d8013 | inv-172 sparse vector from the merged stored payload (`sparse_source_text`) | `chunk_api.py:104-117` | | GAP/NA | F1 (L17) | Go AddChunk writes no sparse vector at all. |
| 6a7dadf60 | inv-197 rerank marker `/api/v1/retrieval` | `chunk_api.py:550, 617-627` | `{"code":0,"data":ranks,"rerank_fallback":true}` on success only | IN-GO, equivalent | `internal/forkquery/route/route.go:627-628, 704-706, 711ff`; `frame.go:167-172` | Register RC-21 R1 deployed 2026-10-23. The worker derives records from the fork's WARNING text (`canonical_query.py:55, 581, 602, 662-666`). The fork keeps those WARNINGs byte-identical, so the mechanism should survive the `search.py` re-vendor. Re-check after re-vendor. |
| 6a7dadf60 | inv-197 marker `POST /datasets/search`, `POST /datasets/<id>/search` | `dataset_api.py:549-565, 588-601` | | GAP/NA | F3: `search.go:139-144` refuses fork datasets; router `router.go:418-419` | Upstream Go retrieval for non-fork datasets has its own reranker. Did not check whether it falls back silently (outside the fork route layer). |
| 6a7dadf60 | inv-197 marker `POST /searchbots/retrieval_test` | `api/apps/restful_apis/bot_api.py:487-502` | | GAP/NA | F3: `chunk.go:204-209`; router `router.go:225` | Same note. |
| 6a7dadf60 | inv-198 add_chunk insert refusal: no credit, image removed | `chunk_api.py:1255-1264` | | IN-GO (refusal, no credit); **PORT** (image cleanup) | `chunk.go:1544-1551`: insert error returns before `incrementChunkStats`; handler hides it as "Failed to add chunk" (`internal/handler/chunk.go:648-654`). The image is stored first (`chunk.go:1502-1516`) and not removed on the refused insert | On the lab every add-chunk is refused (F1), so every add-chunk with `image_base64` leaves an orphan object in MinIO. This is a lab defect, not a regression from the fork; candidate for the register. |
| 6a7dadf60 | inv-198 update_chunk update refusal answered | `chunk_api.py:1434-1435` | | IN-GO, equivalent | `chunk.go:1270-1273` returns "failed to update chunk" | Refused on the lab anyway (F1). |
| 2d6ed6e86 | inv-199 SSE liveness (`chat_api.session_completion`) | `chat_api.py` (whole diff) | | excluded (caller) | caller: `internal/service/chat_fork_stream.go:68-75, 303-327` | No other hunk in this commit. |
| 20e407852 | inv-202 f deprecated `DELETE /datasets/<id>/knowledge_graph` envelope | `api/apps/backward_compat.py:183-208` | | GAP/NA | Go router has no DELETE `knowledge_graph` or `/graph` route (`router.go:356-433`; only GET `/:dataset_id/graph`); NoRoute (F5) | |
| 20e407852 | inv-202 g `list_chunks`: raw `content` + separate `highlight` | `chunk_api.py:711-727` | | GAP/NA | F2: Qdrant `Search` refuses Go `List`'s order/match/compound filter (`docengine.go:350-366`; `chunk.go:865-928`) | Go's List shape also differs (`content_with_weight`, no highlight; `chunk.go:944-1015`). Relevant only if Qdrant listing is served. |
| 20e407852 | inv-202 e add_chunk stamps dataset pagerank | `chunk_api.py:1225-1228` | | GAP/NA (L17) | F1; Go AddChunk sets no `pagerank_fea` (`chunk.go:1474-1500`) | If L17 is lifted, Go also needs this. |
| e2261192e | inv-206 `vision_patch_percentile` default 75 → 90 | `validation_utils.py:610`; runtime `rag/utils/vision_rag.py:428` | | RE-VENDOR; Go/web GAP/NA | grep finds no `vision_patch_percentile` in `internal/` or `web/src`. The lab's Go settings page does not serve fork settings (`fork_routes.go:293-296` `errForkSettingsPage`) | After re-vendor: regenerate `vision_sidecar/testdata/fork_settings_golden.json` (57 values of 75), and run the fork's percentile migration on lab fork datasets that store 75. Did not check which lab datasets store it. |

### Counts (one row per hunk group; the inv-199 row is excluded)

- IN-GO equivalent: 9 (inv-178; inv-179b; F-SET-10; F-SET-12; F-SET-9; F-SET-17; inv-197 `/retrieval`; inv-198 update; F-SET-3 Go half).
- IN-GO with a difference: 8 (inv-176 admitted set; F-Q-17 chat message; F-Q-10 order; F-SET-1 ext; F-V-2; F-SET-16 order; F-L-4 dataset; F-L-4 file, skill-index order not checked). Also inv-181, which Go has but which the lab cannot reach (F1).
- PORT: 10, listed below.
- GAP/NA: 9 (agent null id; inv-184; inv-172; inv-197 ×2 routes; inv-202 e/f/g; inv-206 Go/web).
- RE-VENDOR only: 2 (F-SET-2; inv-206 default). Plus the validate-worker digest work (F4).

### Go ports needed

1. inv-177: drop the text-401 rule in `internal/forkquery/route/answers.go:110` and `internal/forksettings/validate/route.go:114`, and flip their pins and goldens.
2. inv-179a: write the bootstrap password file before the account and refuse when it fails (`internal/admin/bootstrap.go:278-339`). Flip `TestBootstrapPasswordFileWriteFailureStillCreatesTheAdmin`.
3. inv-179c: repair a missing owner membership on start (`bootstrap.go:236-255`).
4. F-SET-15: create keeps only the sent parser_config keys. This needs the validate worker's `create` replay and digest updated, plus `CreateForkDataset`.
5. F-SET-14: `mapAutoMetadataConfig` must map `metadata`/`built_in_metadata` (`internal/forksettings/dataset.go:63-104`).
6. F-SET-5: parent_child flatten only when the request carries `parent_child`/`enable_children` (`dataset.go:126-149`).
7. F-SET-6: flatten document `ext` and remove the stored `ext` key (`parser_config.go:293-302` plus the `ConfigWrite` remove list).
8. F-T-1: exclude `toc_kwd` rows from the status toggle (`internal/service/document/wiki_refresh.go:68-106`).
9. F-SET-4: embedding-model change guard on fork-profile update (`fork_routes.go:471-489`).
10. F-SET-11 parity: admit `audio` with base defaults (`forksettings` `ErrAudioDefaults`).
- Smaller items:
  - inv-198: remove the stored chunk image when the insert is refused (`internal/service/chunk/chunk.go:1502-1546`). This is live on the lab: every add-chunk with an image orphans it.
  - Parity-only: F-Q-10 request order (Go `route.go:500` plus the worker `canonical_query.py:240-242`), and the inv-176 ext admitted set.
- Re-vendor blocker: the validate worker digests for `dataset_api.create` and `document_api.update_document` (`canonical_validate.py:67-74`).

### Impact checked

Each row was confirmed by reading the code; for literals I used grep and Read.

- **CodeGraph `codegraph_explore` (projectPath = the r34 worktree):**
  - "ChunkHandler AddChunk UpdateChunk ChunkService AddChunk UpdateChunk insert error". Callers: handler AddChunk ← router (7); service `UpdateChunk` ← 9 callers in `internal/handler/chunk.go`.
  - "DatasetsHandler SearchDatasets SearchDataset SearchBotHandler RetrievalTest forkGuard ErrForkRetrieval". Callers: `RetrievalTest` ← router + `ask_service.go`; `ForkGuard` sites.
  - "DocumentService BatchUpdateDocumentStatus loadAvailabilityToggleChunkIDs vision availability revert". `loadAvailabilityToggleChunkIDs` ← `updateDocumentChunkAvailability` ← `BatchUpdateDocumentStatus`, `updateDocumentStatusOnly`, `revertStatusToggle`.
  - "DatasetService DeleteDatasets delete documents fork purge failure keep dataset". `deleteDataset` ← `DeleteDatasets`; `GuardForkDocuments` callers.
- **Grep-based caller sweeps:**
  - `serverErrorResponse` callers: `route.go:89`, `answers.go:128`, `handler.go:56,87`, `decode.go:25`.
  - forksettings port callers: `fork_routes.go`, `fork_vision_settings.go`, `fork_document_update.go`, `handler/document.go`, `dao/fork_profile.go`, `dao/migration.go`.
  - `GuardForkDocuments`/`HoldGuard` callers: `connector.go`, `document_dataset_update.go`, `document_parse.go`, `document_crud.go`, `fork_document_update.go`, `dataset/crud.go`, `admin/user_delete.go`.
  - `updateDocumentChunkAvailability` / `SetVisionDocAvailability` callers.
- **Serena:** not used (Go-only LSP; callers were resolved with CodeGraph and grep above). No callback or method-value sites were relevant to these rows.

### 6.1 Lab couplings outside the vendor that step 3 must carry (register "Lab steps" lines)

Swept from `production_bug_register.md` ("Lab steps"/"Lab:" lines of the invariants in this delta) and checked
against the worktree code:

| Item | Register | Code today | Needed with step 3 |
|---|---|---|---|
| A4 vision late-vector read (inv-206 reader: `qdrant_conn.retrieve_vision_vectors`, by-id `with_vector: ["vision_late"]`) | RC-28 "Lab coupling … must admit A4 in the same commit; otherwise every grounded turn fails with `with_vector`" | refused: `internal/forkquery/gateway_test.go:1948-1966` `TestVisionVectorReadStaysRefused` (403 `with_vector`); the by-id `POST /points` read of a vision collection is checked by `shapes.go:929-950` `checkNeighbourFetch` (via `serveQdrant`), which requires `with_vector` false (corrected 2026-10-26, step-3a design review r1 F1: not `readEnvelope`, which serves query/scroll) | admit A4 in `checkNeighbourFetch` in the same lab commit; the pin flips (done in step 3a: `TestVisionLateVectorRead`) |
| inv-200 filter payload indexes at collection create | RC-10 "Lab steps: before re-vendoring `qdrant_conn.py`, widen the gateway's `checkPayloadIndex` … Otherwise every new lab collection refuses its own indexes" | `internal/ingestion/forkindex/gateway.go:567-588` admits only `text_lexical_generation_kwd` and `content_with_weight` | widen to the inv-200 fields/schemas (text: `kb_id`, `doc_id`, `artifact_group_kind`, `navigation_kind_kwd`, `compile_kwd`, `knowledge_graph_kwd` keyword, `available_int` integer; vision: `kb_id`, `doc_id`, `available_int`, `artifact_group_kind`, `navigation_kind_kwd`, `vision_context_only_b` bool) and the L-invariant in `go_lab_rebase_prompt.md`; existing lab collections stay unindexed unless `scripts/ensure_qdrant_filter_indexes.py` (not vendored) is run |
| inv-204 doc-meta reads | RC-27 "drop the lab deviation for the doc-meta `PUT` refusal on reads (W2c audit §5 D3) … Check that the gateway's by-id read of a missing collection answers 404" | UNVERIFIED (not traced) | remove the deviation; pin the 404 mapping |
| inv-205 `Document.type` read | RC-29 "The lab answer worker needs read access to the `document` table's `type`" | in place since step 1 (plan hard facts: `document.type` not masked by `narrow_models`) | none |
| inv-206 writer | RC-28 lab steps: dataset form default, backfill dry run | lab: 27 datasets, none stores `vision_patch_percentile` (read-only SELECT on `ragflow-go-stack-mysql-go-1`, 2026-10-26), so the default 90 applies without a migration; `web/src/pages/dataset/setting/python/...` default is a frontend change; `scripts/backfill_vision_page_sizes.py` is not allowlisted | operator decision (section 9) |
| inv-206 page payload keys `image_width`/`image_height` | - | `internal/ingestion/forkindex/visiongateway.go:266-389` checks named payload fields only (no key allowlist seen) | none expected; UNVERIFIED until a lab ingest |
| inv-193 vector-less bookkeeping rows | RC-6/RC-5 "Re-vendor them" | `forkindex/gateway.go:754-786` `checkUpsert` admits only canonical rows and the TOC point of an attempt | none if the lab index worker never runs the structure merger (UNVERIFIED) |
| inv-199 relay | "The relay (`chat_api`) is not vendored; the lab's Go gateway has its own stream path" | section 5 | recorded difference |
| inv-172 + PB-3 lab data | rebase prompt: take the fork side | existing lab heading-prefix points carry the pre-inv-172 sparse vector | whether to run the heading-prefix reconcile on lab data (script not vendored), section 9 |

## 7. Pins per invariant and one mutant each

Per-commit pin files: `revendor_r34/pins_per_commit.txt` (allowlisted tests are all vendored by step 3, since
`update` must take every allowlisted file). "Mutant" is the hunk to revert in a scratch copy of the post-update
vendor, with the pin expected to fail; none executed in this read-only step (UNVERIFIED until step 3). For
invariants the lab does not carry yet, the current pre-update vendor is itself a mutant (as measured for inv-205 in
review r2: 12/12 fail).

| Invariant (commit) | Vendored runtime touched | Pins (vendored at step 3) | Mutant (revert) | Cannot run in the lab |
|---|---|---|---|---|
| 172 (26c8d8013) | sparse_vector, artifact_enrichment, document_service, task_executor, chunk_api, dataset_structure_merger, heading_prefix_sparse_reconcile | `rag/svr/task_executor_refactor/test_text_sparse_inv172.py`, `test_structure_merger_inv172.py`, `rag/utils/test_heading_prefix_sparse_reconcile.py` | `sparse_source_text` without the `heading_prefix_kwd` prefix (`sparse_vector.py:167-169`) | `test/testcases/.../test_chunk_routes_unit.py` (not allowlisted) |
| 173-175 (462a10720) | llm_service, rerank_model, search, synonym, qdrant_conn | `rag/nlp/test_hash_seed_order.py`, `rag/nlp/test_rerank_image_refusal.py`, `rag/utils/test_qdrant_conn.py` | RC-1 `list(set(...))[:4]` (= `OPTIONAL_decline_RC-1` patch) -> `test_insert_citations_keeps_the_first_four_tied_chunks` | - |
| 176-179 (90ca91295) | admin/server/auth, dataset_api_service, knowledgebase_service, api_utils, qdrant_conn | `admin/test_auth_hardening.py`, `api/apps/services/test_dataset_api_service.py`, `api/utils/test_server_error_response_auth.py` | message-based 401 in `server_error_response` (`api_utils.py:138-155`) | - (route-layer code, tested in-process) |
| 180-183 (6f5cfe3c6) | 35 files (query, settings, ingestion) | `test_session_delete_null_id.py`, `test_ingest_prodbug_fixes.py`, `test_settings_prodbug_fixes.py`, `test_pdf_parser_determinism.py`, `rag/nlp/test_ingest_prodbug_rag.py`, `test_query_prodbug_fixes.py`, `test_tokenizer_language_context.py`, + 9 changed | `payload_language` removed from `text_lexical_migration._backfill_point` (`:566`) -> `test_tokenizer_language_context.py` (cell UNVERIFIED) | `test_chunk_routes_unit.py` (not allowlisted) |
| 182/183 (750acf7cb) | dataset_api_service, search, task_executor, raptor_service | `test_settings_prodbug_fixes.py`, `test_ingest_prodbug_rag.py`, `rag/test_search_pagination.py` | re-cap RAPTOR leaves (`retrieve_all=True` dropped in `raptor_service.py:333-334`) | - |
| 184 (109e9bfbf) | 18 files (PB-3) | `test_prodbug_text_vectors_writers.py`, `rag/utils/test_prodbug_text_vectors_store.py`, + 6 changed | `sparse_source_text` without the `row_has_evidence_text` guard (`sparse_vector.py:164`) | `test_prodbug_text_vectors_store.py` cells importing `scripts.migrate_pb3_text_vectors` (`:488`; script not allowlisted) |
| 185 (054755be8) | task_executor, dataflow_service, embedding_utils | `test_prodbug_dataflow_vectors.py`, `test_dataflow_service.py` | all-or-nothing vector fill in `dataflow_service` | - |
| 185d/187 (0a4c54fae) | tenant_model_service, embedding_utils | `test_tenant_model_service.py` (`test_rc23_*`), `test_prodbug_dataflow_vectors.py` | drop `compile_kwd` from `dataflow_stored_view` | - |
| 186 (d6e3f9d53) | flow extractor, flow parser | `rag/flow/test_prodbug_email_extractor.py` | drop the TOC None guard (`extractor.py:108-109`, `if toc:`) | - |
| 162f (e6910184f) | section_evidence, sections | `test_section_evidence.py` | lab carries it; mutant: single-page fetch per query in `PageChunks` | - |
| 188 (6fdb3e945, 633103494) | chat_model, cv_model, llm_service, answer_faithfulness, generator, wiki, dataset_skill_generator | `rag/llm/test_provider_reply_errors.py` (36) | `check_empty_answer` returns silently (fork: 29 cells fail on the old code) | - |
| 189/190 (f65316eb6) | lab carries all (records) | `test_llm_bundle_langfuse_cancel.py` (new), 6 changed grounding tests | grounding call without the timeout bound | - |
| 191 (cac6e0b38) | dialog_service | `test_dialog_service_final_answer.py`, `test_dialog_service_rag_agent_messages.py` | `strip_answer_penalties` a no-op | - |
| 192 (854b8510c) | none (web only) | none in the vendor | - | not a vendored invariant |
| 193 (0919d8ad5) | qdrant_conn, dataset_structure_merger | `rag/utils/test_qdrant_bookkeeping_rows.py` (20) | bookkeeping kinds without the zero dense vector in `_make_point` (fork M1-M9) | - |
| 194-198 (6a7dadf60) | 16 files | 194 `test_terminal_tool_short_circuit.py`, `test_rag_tool_answer_round3.py`; 195 `test_llm_setting_penalties_round3.py`, `agent/component/test_llm_cited_penalties.py`; 196 `test_dialog_service_chat_tail_round3.py`; 197 `rag/nlp/test_rerank_fallback_record_inv197.py`, `api/apps/restful_apis/test_dataset_search_rerank_fallback_marker_inv197.py`, `test_searchbots_rerank_fallback_marker_inv197.py`; 198 `test_mother_chunk_insert_inv198.py`, `rag/utils/test_bookkeeping_insert_results_inv198.py` | one per sub-item: 194 `_terminal_tool_answer` accepts an empty result; 195 drop the `<key>_enabled` skip in `_llm_generation_config`; 196 drop the finished-answer shape; 197 `_record_rerank_fallback` no-op; 198 ignore the parent-chunk insert error list | `test/testcases/.../test_chunk_write_refusals_inv198_unit.py`, `test_retrieval_rerank_fallback_marker_inv197_unit.py` (not allowlisted) |
| 199 (2d6ed6e86) | llm_service, chat_model, search, common/liveness | `api/test_sse_producer_liveness.py`, `api/test_sse_response_timeout.py` | `reports_liveness` without the `report_liveness()` in `finally` | - |
| 200 (37ba8bbf8) | qdrant_conn | `rag/utils/test_qdrant_filter_indexes.py`, `test_qdrant_conn.py` | no filter indexes at collection create (fork M1-M12) | operator script `scripts/ensure_qdrant_filter_indexes.py` not vendored |
| 201 (0626b62bc) | dialog_service, section_evidence, sections | `rag/utils/test_section_units.py`, `test_section_span_evidence.py`, `test_section_evidence.py`, `test_sections.py` | bookmark anchoring by whole-chunk title equality (pre-inv-201 rule) | - |
| 202 (20e407852) | backward_compat, chunk_api, db_models, agentic_rag, runner, `agentic_rag_router.md` | `test_agentic_rag_router_prompt.py`, `api/db/test_dialog_default_llm_setting.py`, `api/apps/test_backward_compat_targets.py`, `rag/utils/test_structure_graph_rebuild_visibility.py` | router prompt inline again / Dialog default with 0.7/0.4 | 5 `test/testcases/...` files (not allowlisted) |
| 203 (14b4a7fed) | dialog_service | `test_dialog_service_nonstream_first_event.py` (9) | yield the placeholder unconditionally (fork's own mutant) | - |
| 204 (b21d55431) | doc_metadata_service, qdrant_conn | `test_doc_metadata_tenant_reads_inv204.py`, `rag/utils/test_qdrant_get_missing_collection_inv204.py` | `_search_metadata` creates the collection when missing; `QdrantConnection.get` retries a 404 | - |
| 205 (45395f75a) | vision_pipeline (in the lab since step 1) | `test_vision_page_image_docs_inv205.py` (12) | the pre-step-1 `vision_pipeline.py` (measured: 12/12 fail) | - |
| 206 (e2261192e) | llm_service, validation_utils, vision_retrieval_model, search, task_executor, patch_grounding, vision_rag | `rag/llm/test_vision_patch_layout_inv206.py`, `rag/nlp/test_page_grounding_inv206.py`, `test_patch_grounding.py`, `rag/svr/test_task_executor.py` | drop the page-unit `image_width`/`image_height` copy in `build_vision_points` (`task_executor.py:1447-1452`) | `rag/utils/test_backfill_vision_page_sizes_inv206.py`: loads `scripts/backfill_vision_page_sizes.py` by path (`:27-28`), not allowlisted |

Also not runnable as before: the 2 `test_vision_toggles.py` frontend-wiring cells (web files absent; pre-existing).
Whether every other pin imports and passes in the lab image with the inert environment is UNVERIFIED (run at
step 3, as in review r2 R2-8).

## 8. Tests outside the vendor that change at step 3

| Test | Pin today | At the target | Update |
|---|---|---|---|
| `test_vendor.py:32` | `3 == len(missing_local_imports)` | 2 (simulation) | 3 -> 2 |
| `test_vendor.py:38-118` `LAB_CHANGES` | 44 records | 0 records if no KEPT hunk (section 3) | empty dict, or the operator-declined RC-1/RC-2 files (`rag/nlp/search.py`, `rag/llm/rerank_model.py`) with their target fork digests if those patches are applied |
| `test_prodbug_evidence_text.py:146` | reads `manifest["files"]["common/string_utils.py"]["lab_change"]["fork_sha256"]` | no record: `KeyError` | compare against the manifest `sha256` (the vendored file is now the fork's), or drop the fork-vs-lab comparison |
| `test_prodbug_qdrant_fork.py:29-30` | reads `rag/utils/qdrant_conn.py` `lab_change.fork_sha256` | no record: `KeyError` | same |
| `test_canonical_answer.py:1654, :1660` (`RouteCopyDriftTests`) | 2 of 7 digests | `ba63150b…`, `e7d5d15f…` (section 5) | new digests after the `error_body` port and the `run_turn` re-review; line comments |
| `canonical_validate.py:63-76` (`ROUTE_FUNCTIONS`; a module, enforced at worker start; its tests `test_canonical_validate.py`) | `create`, `update_document` digests | `3fb133d1…`, `d9321ced…` (section 5.1) | port + new digests |
| `test_fork_settings_golden.py` + `testdata/fork_settings_golden.json` | `manifest_source_head` and 14 source digests | 10 change, head changes | regenerate; re-check `internal/forksettings` (Go golden test) |
| `test_vendored_inv171.py:27` `EXPECTED_PASSED = 29` | 16 + 13 test defs | both files unchanged at the target (`test_text_sparse_inv171.py` identical; `test_embedding_service.py` untouched since the base): 16 + 13 | none expected (UNVERIFIED by a run: the code under test changes) |
| `test_prodbug_index_writers.py` (79 tests of the lab's PB-3 writers) | lab writer shapes | predicted failures: `B8ChunkApiTests` (execs `_attach_chunk_vectors`/`_attach_chunk_sparse_vector` with the old signature; target uses `stored=` and `EmbeddingUtils`), `test_b15_the_legacy_dataflow_path_takes_the_same_rule` (`len(model.sparse_inputs) == len(TAKES_DF)`: the target encodes no inline sparse); B2/B4/B12/B13 possibly | re-baseline against the fork bytes or retire the cells the fork's own pins (`test_prodbug_text_vectors_writers.py`) now cover; UNVERIFIED (not run) |
| `test_q1e3_prodbug.py` / `harness/q1e_prodbug.materialise_oracle` | oracle = vendor with the lab-changed files restored to their fork blobs | 0 records: the oracle equals the vendor (`restored: []`) | check the cells asserting a non-empty restored set (UNVERIFIED) |
| `harness/q1e_prodbug.py:78` `PB3_PREDICATE_DIGEST` | digest of the PB-3 predicate functions in `common/string_utils.py` | `string_utils.py` identical to the target | none |
| `test_prodbug_rerank_refusal.py`, `test_prodbug_synonym_order.py`, `test_prodbug_qdrant_write.py` | lab PB-1/2/3 behaviour (fork-equal by the records) | RC-1 changes citation order if taken | run; UNVERIFIED |

`grep -E '[0-9a-f]{64}'` over `vision_sidecar/*.py` and `harness/*.py` found no other vendored-file digest
(the remaining literals are evidence/selection digests: `test_q1e3.py:976`, `test_q1e3_prodbug.py:456`,
`harness/f_h_acceptance.py:72-83`).

## 9. Open questions for the operator

1. **`--allow-lab-change` with no KEPT hunk.** Step 3 erases all 44 records and re-applies none (section 3), so
   `LAB_CHANGES` becomes empty unless (2) declines something. Confirm.
2. **RC-1 and RC-2** (fork `462a10720`, deployed in production 2026-10-19) were "not taken into the lab" pending a
   decision. A whole-tree `update` brings both in. Take them (recommended: fork authoritative, and RC-1 is PB-2's
   hash-seed defect class on the answer path), or keep the lab behaviour via the two optional patches in
   `revendor_r34/patches/` (then both files stay records, and `test_hash_seed_order.py` needs a matching edit)?
3. **Per-commit re-copy decisions.** `go_lab_rebase_prompt.md` requires an operator decision per re-copied fork
   commit. This batch re-copies all 50 commits `d0cfeec38..e2261192e`, among them inv-172 (`26c8d8013`), which the
   Gate SV exception explicitly left out. The `update` is whole-tree, so the decision is all-or-nothing.
4. **Operator scripts the pins and the lab data need, none allowlisted**: `scripts/backfill_vision_page_sizes.py`
   (RC-28: existing lab vision page points have no sizes, so patch grounding stays off on them until backfilled;
   pin `test_backfill_vision_page_sizes_inv206.py` loads it), `scripts/migrate_pb3_text_vectors.py` (pin
   `test_prodbug_text_vectors_store.py:488`), `scripts/ensure_qdrant_filter_indexes.py` (inv-200 indexes on existing
   collections), `scripts/reconcile_heading_prefix_sparse.py` (inv-172 sparse on existing heading-prefix points).
   Options: add them to `vendor_tool.EXACT` (as the three existing `scripts/` entries; a reviewed `vendor_tool`
   change) or leave them out and record the two pins as not run in the lab.
5. **Scope of step 3 beyond the vendor**: the Go-side couplings of section 6.1 (A4 admitted in `internal/forkquery`,
   `checkPayloadIndex` widened, RC-27 deviation removed), the `canonical_validate.py` port for
   `dataset_api.create` (section 5.1), the `canonical_answer.error_body` port (section 5), the fork-settings golden
   regeneration with the Go forksettings re-check, and the Go ports of section 6. These go in the same lab commit
   (the register says so for A4 and `checkPayloadIndex`), which makes step 3 a multi-package change (`TIER: complex`
   review).
6. **Turn budget vs grounding timeout (inv-199).** The fork bounds silence per dialog
   (`max(LLM_TIMEOUT_SECONDS, vision_grounding_request_timeout_seconds) + keepalive`); the lab's Go relay has a
   fixed turn budget (`fork_sidecar.answer.timeout`). Record as a gap, or port the per-dialog bound?
7. **The 10 Go ports of section 6** (inv-177 text-401 in `internal/forkquery/route/answers.go:110` and
   `internal/forksettings/validate/route.go:114`; inv-179a/c bootstrap; F-SET-15/14/5/6/4/11; F-T-1) and the
   lab defect found by the way (a refused add-chunk orphans its stored image, `internal/service/chunk/chunk.go:1502-1546`;
   register candidate). Port them in step 3, in their own slice, or record them as gaps? F-SET-15 cannot wait: the
   validate worker refuses to start on the changed `dataset_api.create` digest.
8. **F-Q-10 tenant order**: the fork now orders tenants by request order (`dict.fromkeys`), Go and the query
   worker by sorted order (`internal/forkquery/route/route.go:496-500`, `canonical_query.py:240-242`). Port for exact
   parity, or record the difference?

## 10. Review round 1 and operator decisions (2026-10-26)

Review: `review_revendor_r34_enum_r1.md` (codex gpt-6-astra, verdict "ready after fixes"). The main agent verified
R1 (`internal/ingestion/forkindex/gateway.go:495` has no `visionCheck` on `/index`, so `:626-633` refuses it on the
vision collection) and R3 (`harness/gen_fork_settings_golden.py:369` anchors on `ext_fields = req.pop("ext", {})`;
the target has `_dataset_ext_fields(req.pop("ext", {}))` at `dataset_api_service.py:449`, `:705`).

### Corrections to this enumeration

- Section 6.1 and Q5: the path is `internal/ingestion/forkindex/gateway.go`, and the `/index` route also needs a
  vision check for the 6 inv-200 vision fields (R1), not only the `checkPayloadIndex` widening.
- Section 8: the retrieval golden is regenerated and byte-compared (`test_retrieval_goldens.py:163-190`, `:81`;
  generator `gen_retrieval_goldens.py:1607` writes `vendored_source_head`; Go `route/golden_test.go:28` reads it),
  with the inv-177 401 flip (R2). The fork-settings generator must be ported to the target's extraction before it
  can regenerate (R3). The q1e3 "lab" mutants M0-M41 no longer apply (R9).
- Section 3.2: declining RC-2 would also break the fork pin `test_rerank_image_refusal.py:231-232` (R6; moot, RC-2 is
  taken).
- Section 2: `knowlege_compile/conftest.py` also leaves `dynamic_import_files` (R8).
- Not yet compared: the sidecar's and Go's copies of fork core code (not routes) against the target. Found by the
  review: F-Q-4 (`search.py:470-486` `VisionSettingsConflict`; the legacy `tenant_vision_retrieval_id` case in
  `decideVision`, `internal/forkquery/route/vision.go:84-100`) and F-T-2 / F-Q-15 in `canonical_index.py` (R4, R5).
  A second enumeration pass covers every such copy before the step-3 design.

### Operator decisions

1. RC-1 and RC-2 are taken (no decline patch). With no KEPT hunk, `LAB_CHANGES` becomes empty; `--allow-lab-change`
   was approved on 2026-10-25.
2. The re-copy covers all 50 commits `d0cfeec38..e2261192e`, inv-172 included.
3. The four operator scripts are added to `vendor_tool.EXACT` (a reviewed `vendor_tool` change, in step 3a).
4. All 10 Go ports of section 6 are done.
- Assumption (not asked; reversible): the parity items are ported too, under the full-parity goal: inv-199 per-dialog
  bound (Q6), F-Q-10 request order (Q8), the inv-176 ext set, and the inv-198 orphan-image cleanup.

### Step 3 split (review recommendation, adopted)

- **3a, one commit, never deployed without its couplings:** the vendor update; `vendor_tool.EXACT` + the four
  scripts; the validate-worker digests and the F-SET-15 replay; A4 admission in `internal/forkquery`; text and vision
  `/index` admission (R1); the Go inv-177 401 port with the retrieval golden (R2); the settings-generator port and
  golden (R3); the F-Q-4 fixes (R4) and any other core-copy fix the second pass finds; `canonical_answer`
  digests and the `error_body` port; the test updates of section 8.
- **3b, separate reviewed slices after 3a:** the remaining Go parity ports (inv-179a/c, F-SET-14/5/6/4/11, F-T-1,
  F-Q-10, inv-176 set, inv-198 cleanup, inv-199 bound) and the F-T-2 copy port.
