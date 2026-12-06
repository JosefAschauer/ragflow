# U0 slot re-check: fork citations, 55f918263 to de13f98db (2026-12-06)

Scope: the fork-side citations of PLAN.md §1 (Hard facts), §2 D1, D2, D3, D6, D7 and the §2 table of u4_design.md
(prc267 worktree). Lab-side citations (Go files, `vision_sidecar/` files, `canonical_*.py`, `crud.go`,
`fork_vision_settings.go`, `forkindex/`, `ingestion_service.go`, `dao/`) are not fork code and are excluded.

Commit range: `55f918263` (pin, PLAN D5) to `de13f98db` (U0 target). `git -C /home/jo/rf/ragflow_p1 diff --name-only 55f918263 de13f98db`: 92 paths.

Method:
- `git diff -U0 55f918263 de13f98db` for each cited file.
- `git grep -n` of each cited symbol at both commits (the pin line and the new line are both given).
- A file with no diff marks all its rows UNCHANGED, with the line confirmed by `git grep` where a line is given.
- Line numbers cited in u4_design §2 for `task_executor.py` and `task_handler.py` are lab-vendor coordinates (the
  trial vendor carries lab-only lines). The fork blob line is given instead.

Cited fork files and diff size (`git diff --stat 55f918263 de13f98db`):
- `api/apps/services/dataset_api_service.py`: diff 56 lines (+48 -8)
- `api/db/services/document_service.py`: diff 129 lines (stat total, not split)
- `api/db/services/task_service.py`: diff 9 lines (+8 -1)
- `rag/svr/task_executor_refactor/task_handler.py`: diff 19 lines (+14 -5)
- `rag/svr/task_executor_refactor/artifact_enrichment.py`: diff 33 lines (+27 -6)
- `api/db/services/knowledgebase_service.py`: diff none
- `api/db/db_models.py`: diff none
- `rag/svr/task_executor.py`: diff none
- `rag/utils/vision_rag.py`: diff none
- `rag/visual_graph.py`: diff none
- `rag/nlp/search.py`: diff none
- `api/db/services/dialog_service.py`: diff none
- `api/db/services/vision_pipeline.py`: diff none
- `scripts/sweep_vision_generations.py`: diff none
- (`api/db/services/storage_artifact_gc.py`: diff 51 lines (+24 -27); cited only in the u4 "not reached" prose, not a table row)

## Table

| ROW (doc §, id) | FORK CITATION | VERDICT | EVIDENCE (de13f98db file:line, or hunk) |
|---|---|---|---|
| PLAN §1, R1 | `knowledgebase_service.py:495` `get_vision_generations` (strict SELECT) | UNCHANGED | file no diff; line 495 at both commits |
| PLAN §1, R2 | `dataset_api_service.py:699` `_drop_dataset_vision_collections` call, after the row delete | MOVED | call at :701; `FileService.delete_dataset_rows` at :689 precedes it (pin :686 precedes :699); order unchanged |
| PLAN §1, R3 | `dataset_api_service.py:577-608` `_drop_dataset_vision_collections` body | CHANGED | hunks `@@ -603 +604`, `@@ -605 +606`, `@@ -606,0 +608`: `index_exist` becomes `index_exist_strict`; `except Exception:` becomes `except Exception as e:` with `errors.append("Vision points of dataset ... were not removed ({e})")` |
| PLAN §1, R4 | `knowledgebase_service.py:443` `write_locked_dataset`; `dataset_api_service.py:878` `update_dataset` (method value `KnowledgebaseService.update_dataset_locked` passed to `_save_then_submit_converge`) | MOVED | write_locked_dataset UNCHANGED at :443; update_dataset at :880; method-value site at :1075 (pin :1073); no hunk in 880-1103 |
| PLAN §1, R5 | `dataset_api_service.py:460` comment: "the F-SET-17 reset, the stage reset and the sparse wipe are gone" | UNCHANGED | line 460 identical at both commits; no hunk there |
| PLAN §1, R6 | "operator sweep" drops collections (INFERRED mapping to `scripts/sweep_vision_generations.py`, by name) | UNCHANGED | file no diff; `apply_sweep(plan, drop)` at :107 |
| PLAN §1, R7 | "rule 5" (prod refuses only when the collection lacks the vector; INFERRED location, `write_locked_dataset` path) | UNCHANGED | knowledgebase_service.py no diff; dataset_api_service.py no hunk in 880-1103 |
| PLAN §1, R8 | `dataset_api_service.py:1069,1073` `_save_then_submit_converge` (RC-357 converge) | MOVED | :1071 and :1075; no hunk in 1036-1103 |
| PLAN §1, R9 | "RC-333 fix not in 55f918263" (claim still true at de13f98db) | UNCHANGED | `git grep RC-333 de13f98db -- '*.py'` returns no match |
| PLAN D1, R10 | vendored `task_executor.py:1555` (stage-2 points lack the global vector) | UNCHANGED | `rag/svr/task_executor.py` no diff; the lab-vendor line 1555 is not mapped to a fork line |
| PLAN D2, R11 | `db_models.py` `vision_generation = IntegerField(default=0, DEFAULT 0)` (Knowledgebase and Task) | UNCHANGED | :1322 and :1480 at both commits; file no diff |
| PLAN D2, R12 | "no index" on the two columns | UNCHANGED | the field lines at :1322 and :1480 carry no `index=`; file no diff |
| PLAN D3, R13 | query row: `search.py:294` `_vision_collection_names` via `get_vision_generations` | UNCHANGED | `rag/nlp/search.py:283` def, `:294` call, both commits; file no diff |
| PLAN D3, R14 | query row: `knowledgebase_service.py:495-500` prod contract | UNCHANGED | :495 at both commits; file no diff |
| PLAN D3, R15 | enrich row: `KnowledgebaseService.get_vision_generation` | UNCHANGED | `knowledgebase_service.py:419` at both commits; file no diff |
| PLAN D6, R16 | `dataset_api_service.py:806-825` `_save_then_submit_converge` (converge after every committed save) | MOVED | def at :808 (pin :806); body :808-827 (pin :806-825) has no hunk |
| PLAN D6, R17 | `dataset_api_service.py:1096-1102` PageRank write-back | MOVED | :1098-1104 at de13f98db (pin :1096-1102); `KnowledgebaseService.update_by_id(kb.id, {"pagerank": kb.pagerank})` at :1101 (pin :1099); no hunk in 1036-1103 |
| PLAN D7, R18 | prod text "the dataset's vision settings changed during this parse; re-parse" (`document_service.py:2069`) | MOVED | :2138; enclosing def `_fail_stale_generation` :2058 moves to :2127; the only hunk above it is the inserted `_settle_into_running` block (`@@ -2056,0 +2095,31`), so the body is unchanged |
| PLAN D7, R19 | prod settle gate `document_service.py:2008` `_settle_done_gate` body | UNCHANGED | body (pin :2008-2055) has no hunk; the caller hunks `@@ -1949,0 +1978,5` and `@@ -1955,0 +1989,5` (the RUNNING gate and `update_condition`) are outside the cited body |
| PLAN D7, R20 | "prod leaves a drop error to the sweep" (drop error after the commit) | CHANGED | see R3 (the drop now appends its error to the returned list) |
| u4 §2, U1 | `task_vision_generation(task)` reads in `_encode_vision_units` / `run_vision_sidecar` (u4 coords 1769,1869,1899,1909) | UNCHANGED | fork blob `rag/svr/task_executor.py`: :1702, :1798, :1828, :1838 at both commits; file no diff; u4 coordinates are vendor-side |
| u4 §2, U2 | `cleanup_partial_document_index(..., *, vision_generation)` (u4 `:550`) | UNCHANGED | fork `task_executor.py:552` at both commits; file no diff |
| u4 §2, U3 | `task_vision_generation(ctx.raw_task)` `task_handler.py:766` | UNCHANGED | :766 at both commits (first hunk after it is `@@ -917`) |
| u4 §2, U4 | `task_vision_generation(task)` `artifact_enrichment.py:1778` (build_and_index_vision_groups) | MOVED | :1780 (`vindex = vision_index_name(..., generation=task_vision_generation(task))`); def :1752 moves to :1754 |
| u4 §2, U5 | `KnowledgebaseService.get_vision_generation` `task_handler.py:769` (vision_generation_check) | UNCHANGED | :769 at both commits |
| u4 §2, U6 | `vision_stamp` → `gc_stale_group_points(..., vision_generation=)` `task_handler.py:918-920` | CHANGED | hunk `@@ -917,0 +918,3`: a probe is added before the call (`gc_present = probe_group_gc_indexes(..., vision_generation=vision_stamp)`); hunk `@@ -920 +923`: `vision_generation=vision_stamp, present=gc_present,`; the call is now at :921-923 |
| u4 §2, U7 | remint GC naming `vision_index_name(..., generation=vision_generation)` `artifact_enrichment.py:1900` | MOVED | the same expression at :1917 (`for index_nm in (search.index_name(...), vision_index_name(..., generation=vision_generation))`); the function gained `present=` and a strict probe (hunks `@@ -1899`, `@@ -1901 +1918`, `@@ -1931`), the naming line is unchanged |
| u4 §2, U8 | `KnowledgebaseService.get_vision_state` call `task_service.py:807` (`_queue_tasks`) | MOVED | call at :814; hunk `@@ -402 +402` and `@@ -406,0 +407,7` (+7 lines above it); the line content is unchanged |
| u4 §2, U9 | `KnowledgebaseService.get_vision_generation` `visual_graph.py:1924` (`_load_vision_points`) | UNCHANGED | fork path `rag/visual_graph.py:1924` at both commits; file no diff |
| u4 §2, U10 | `KnowledgebaseService.get_vision_generations` `search.py:294` (`_vision_collection_names`) | UNCHANGED | `rag/nlp/search.py:294` at both commits; file no diff |
| u4 §2, U11 | `_vision_collection_names` via `dialog_service.py:2065,2399` | UNCHANGED | `:2065` `_hydrate_group_members(...)` and `:2399` `_fetch_page_frames(` at both commits; file no diff |
| u4 §2, U12 | `_vision_collection_names` via `vision_pipeline.py:3040,5748` | UNCHANGED | `:3040` and `:5748` `retriever._vision_collection_names` at both commits; file no diff |
| u4 §2, U13 | `kb.vision_generation` through `get_by_ids` `search.py:1314` (annotate_group_displays) | UNCHANGED | the fork call is at `rag/nlp/search.py:1315` at both commits (the u4 citation is one line off at the pin already); file no diff |
| u4 §2, U14 | G1 abstain: no generation name in the export and A/B closure of `artifact_enrichment.py` (INFERRED: closure not recomputed) | UNCHANGED | the only changed closure member is `load_ordered_chunks_for_enrichment` (`:161-163`, now `index_exist_strict`); no vision name added there. The new `probe_group_gc_indexes` (`:1876-1877`) is not in the export closure (INFERRED) |
| u4 "not reached" prose, U15 | `restitch_group_displays` `artifact_enrichment.py:1550` get_vision_generation | MOVED | :1552 (def :1533 moves to :1535) |
| u4 "not reached" prose, U16 | `task_service.queue_dataflow:1038` get_vision_generation | MOVED | :1045 (`vision_generation = KnowledgebaseService.get_vision_generation(kb_id) if kb_id else None`) |

## Summary

Counts: 36 rows. UNCHANGED 22, MOVED 11 (R2, R4, R8, R16, R17, R18, U4, U7, U8, U15, U16), CHANGED 3 (R3, R20, U6). R20 is the D7 sentence that depends on R3, recorded separately so that it is checked on its own.

Not covered:
- Lab-side citations (Go files, sidecar files) are not fork code and are not checked against the fork diff.
- The u4 "not reached" prose beyond U15 and U16 (`do_handle_task:3609`, `document_service.py` delete helpers, `canvas_app.py`, `agent_api.py`, `storage_artifact_gc` scans) is not checked, except that `storage_artifact_gc.py` changed (51 lines).
- Fork line numbers for `task_executor.py` and `task_handler.py` cited in u4 are lab-vendor coordinates, so the fork lines given are the ones checked.

## CHANGED rows (UNIT, VERDICT, REASON, EVIDENCE, SCOPE)

- UNIT: PLAN §1 R3 (dataset delete, `_drop_dataset_vision_collections`)
  VERDICT: CHANGED
  REASON: The drop now uses `index_exist_strict` on the shared legacy collection and reports a failure into the returned error list instead of only logging it.
  EVIDENCE: `dataset_api_service.py` hunks `@@ -603 +604 @@` (`-        if settings.docStoreConn.index_exist(legacy_v, kb_id):` / `+        if settings.docStoreConn.index_exist_strict(legacy_v, kb_id):`), `@@ -605 +606 @@` (`-    except Exception:` / `+    except Exception as e:`), `@@ -606,0 +608 @@` (`+        errors.append(f"Vision points of dataset {kb_id} in the shared collection {legacy_v} were not removed ({e})")`).
  SCOPE: PLAN D7 sentence "A drop error after the commit is logged and reported ... (prod leaves it to the sweep)". The prod comparison in that sentence needs re-wording. The drop order (after the row delete) is unchanged, so the delete ordering in D7 holds.

- UNIT: PLAN D7 (drop error comparison, same change as R3)
  VERDICT: CHANGED
  REASON: Prod now reports a drop error through the delete's error list; the sentence "prod leaves it to the sweep" is no longer a full description of prod.
  EVIDENCE: same hunks as R3 (`dataset_api_service.py:604-608`).
  SCOPE: the single D7 comparison sentence. No Go code is affected by the fork change itself.

- UNIT: u4_design §2 row "vision_stamp → gc_stale_group_points" (task_handler.py:918-920)
  VERDICT: CHANGED
  REASON: The call now passes `present=gc_present`, and a probe runs before the first GROUP delete. The slot claim (the remint GC names gN) still holds: the naming expression at `artifact_enrichment.py:1917` is unchanged (row U7).
  EVIDENCE: `task_handler.py` hunk `@@ -917,0 +918,3` (adds `gc_present = probe_group_gc_indexes(tenant_id=ctx.tenant_id, kb_id=ctx.kb_id, vision_generation=vision_stamp)`), hunk `@@ -920 +923 @@` (`vision_generation=vision_stamp, present=gc_present,`), hunk `@@ -926,0 +930 @@` (`present=gc_present,`); `artifact_enrichment.py` hunks `@@ -1868 +1870,11`, `@@ -1899,0 +1915,2`.
  SCOPE: the u4_design §2 row text and the U6 pin (Q4 "remint GC" cell) need the new `present=` argument noted. Its behaviour (strict probes before deletes) is a U0 concern for the GC, not a slot change.

## Gaps (for the caller)

- No CodeGraph index was used: the fork is not indexed (per brief). All checks are `git grep`/`git diff`/`git show` on the two commits.
- PLAN D1 `task_executor.py:1555` (R10) is recorded UNCHANGED at file level only; the lab-vendor line was not mapped to a fork line.
- U14 closure membership is INFERRED; the 37-function AST closure was not recomputed.
