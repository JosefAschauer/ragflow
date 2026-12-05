# Re-vendor enumeration 2026-12-05 (r3, after sol r2: SHIP WITH FIXES, applied; review cap reached)

Review: sol r1 (gpt-6.2-sol) answered REVISE: the R1/R2 split holds, but F1-F5 had to change. All five were verified
against code by the main agent and applied in r2 (marked "sol r1 Fn" below). The record is in
`sol_r1_findings.md`.

Handover `handover_20261205x_lab_next.md`, "Next" item 1. This is an enumeration, not a plan. No vendor file, Go
file or manifest changes here, and no code is written until this has been reviewed (sol).

Fork source: `/home/jo/rf/ragflow_p1` at **`55f918263`**, read with `git show`/`git log` only. That HEAD includes
RC-464 Unit 1 (`8bcbe8a28`, invariant 315, committed, not live in prod).

- The first pass ran at `1e53031e0`; its outputs are kept in `at_1e53031e0/`.
- The re-run at `55f918263` differs only in RC-464 U1's rows (section 9).
- RC-417 is still missing (prod's next unit). When it lands, re-run section 0 and diff the outputs.

## 0. How the tables were made (re-run at the final prod HEAD)

All joins are done in code. Every output sits in this directory.

1. `python3 -B vision_sidecar/vendor_tool.py audit --source /home/jo/rf/ragflow_p1 --commit <HEAD>` → `audit.json`.
2. `python3 -B gen_tables.py /home/jo/rf/ragflow_p1 <HEAD> .` → three outputs:
   - `files.tsv`: each moving file, its manifest entry commit, the fork commits since that commit, the RC/inv ids,
     and a diffstat.
   - `commits.tsv`: each fork commit that touches a moving file.
   - `lab_changes.tsv` and `lab/*.{lab,fork}.diff,*.merged`: a three-way `git merge-file` per lab change, with
     ours = lab bytes, base = the fork blob at the entry commit, theirs = the fork HEAD blob.
3. `python3 -B gen_symbols.py /home/jo/rf/ragflow_p1 .` → two outputs:
   - `symbols.tsv`: each changed def, class or assignment (AST).
   - `lab_sites.tsv` and `lab_sites_py.tsv`: each non-vendored file that names a changed symbol (word match,
     which also covers string and attribute patches).
4. `python3 -B dryrun.py <HEAD> <paths> <exclude|-> <out.json>` → `vendor_tool.plan_update` for a path set, with
   the lab changes on those paths retired. It writes nothing to the vendor and returns the closure, the
   retirements and `tests_required`.
   - `dryrun_r1min.json`: unit R1.
   - `dryrun_r1.json`: everything not held, as a counter-check.
   - `dryrun_all.json`: all files. It was refused; the refusal text is recorded in the file (section 3).
5. `python3 -B gen_joins.py .` → these outputs:
   - `components.tsv`: the components (union-find);
   - `split_held.txt` and `split_r1.txt`;
   - `split_commits.tsv`: the commits with files on both sides of R1 (R1 is `split_r1min.txt` plus the RC-410 carry
     files);
   - `triggers.tsv`: the C-list lines, located by the section markers;
   - `triggers_bodies.tsv`: the entry-body "Trigger" lines.
6. `python3 -B check_f1_resolution.py lab/deepdoc__parser__pdf_parser.py.merged`: the R1 `pdf_parser.py`
   acceptance invariants (section 3).

## 1. Hard facts (verified 2026-12-05 in this session)

- **Base correction.** The handover's "vendored base `9b5b74784`" is RC-417's citation, not the manifest's base.
  - The manifest's `source_head` is `22bb64331`. `9b5b74784` is an ancestor of it.
  - Entries sit at 16 different commits: 1,258 files at the base, and the rest at the commits of targeted updates
    (`488e7379c` 56, `317a1ee02` 22, `121177aa2` 10, …).
  - So every per-file history here is `git log <entry.commit>..HEAD -- <path>`, never one log from the base.
- **Audit at `1e53031e0`:** 97 files ahead, 55 new, 0 removed, 1,272 the same. At `55f918263` there are 57 new
  files (the two inv-315 pins). The 17 lab changes split into 11 "fork moved" and 6 "unported".
  - The 6 unported ones keep their bytes: `epub_parser.py`, `text_provenance.py`, `chunk_builder.py`,
    `base64_image.py` and their two tests.
  - 48 fork commits touch a moving file at `1e53031e0`, 49 at `55f918263` (`commits.tsv`).
- **Register cross-check:** `register_status.tsv` (explorer output, one row per (commit, RC)). Spot-checked: RC-410
  A, RC-389 C, RC-442/443/460/461/462/469 D, RC-267/357/266 B (P-RC267). No entry was found for 3 commits:
  `e13a7c0a0` (inv 301), `9bd4b13e3` (inv 300) and `c4ac83413` (inv 231 S-E).
- **Lab runtime dependencies.** `/lab-python` in `ragflow-go-app-ingestor-1` has transformers 5.23.0, tokenizers
  0.23.3 and huggingface_hub 1.33.0. That is exactly what `7d4af3d86` (inv 236) pins in `pyproject.toml`/`uv.lock`.
  Moving those two files is metadata only. RC-173's trigger, "an image rebuild runs uv sync", does not fire.
- **Go names vision collections by generation 0 only.** Examples: `forkrun/runner.go:1017`, `forkrun/enrich.go:201`,
  `forkindex/visiongateway.go:57`, `forkindex/enrichment.go:170`, `forkindex/visualgraph.go:187`,
  `forkquery/registry.go:243-247`, `forkquery/labdata/selection.go:27`, and `qdrant.VisionCollectionNames` (used at
  `service/dataset/fork_vision_settings.go:369`).
  - Every one of these writes `ragflow_{t}_{kb}_vision`.
  - RC-267 step 4 (`6a21c9db9`, inv 291) gives `vision_index_name` a generation (`…_g{N}_vision`, golden
    `rc267_vision_collection_name_golden.json`).
  - It also adds `knowledgebase.vision_generation` and `task.vision_generation` to `api/db/db_models.py` (+58 lines).
- **RC-267 and RC-357 belong to register package P-RC267 (class B).** Register lines 130 and 6114: "The port takes
  RC-267 step 4 together with the RC-357 settings code (D2, D3, D2a, D5), as agreed with prod."
- **The vendor allowlist takes no PDF** (`vendor_tool.safe_name`: `.py` under the roots, `.json` under the test
  data roots, prompts, symbol maps). A prod pin that reads a `.pdf` fixture cannot be vendored with it.

## 2. The delta has two separable parts

The file-commit graph (`commits.tsv` × `files.tsv`, union-find in code) has these connected components:

| Component | Commits | Files | Content |
|---|---|---|---|
| **P (parsers)** | 5: `11db0f569` (RC-129 c1, inv 286), `43ec98994` (RC-389/393/394, inv 295), `a05090c0f` + `1d9c712e9` (RC-344, inv 296), `e167b23bc` (RC-408, inv 297) | 17 | `pdf_parser.py`, `naive.py`, `figure_parser.py`, `mineru_parser.py`, `layout_recognizer.py`, `book/manual/paper.py`, `rag/nlp/__init__.py`, 8 tests |
| **Big** | 34 (all the others, RC-267 step 4 and RC-357 included) | 133 | everything else |
| small | `9bd4b13e3` + `71044b47b` (inv 300, RC-259 wiki) | 6 | wiki `_common.py`, `wiki.py`, `wiki_incremental.py`, 3 tests |
| small | `9d657566c` + `d68f3aa18` (inv 238/239) | 1 | `docker/jina_runtime/server.py` |
| small | `1b6c917a6` (RC-306, inv 289) | 2 | `tts_model.py` + test |
| small | `7d4af3d86` (inv 236) | 2 | `pyproject.toml`, `uv.lock` |
| small | `6165e7991` + `52113c46d` (inv 231) | 1 | `test_grounding_unit_locator_inv231.py` |
| small | `404f33dd4` (RC-469) | 1 | `test_update_document_name_only.py` |

**Finding 1: RC-267 couples every handover carry except RC-389.** The carry seeds were RC-410, RC-442, RC-443,
RC-460, RC-461, RC-462 and inv 302. Each of them reaches the Big component, and in it RC-267 step 4 (`6a21c9db9`,
67 files) or RC-357 (`59f92c557`, 16 files) touches one of the carry's own files. So moving those files to HEAD
takes RC-267 step 4: generation names, the two new columns, and the R4/R5 golden binding.

74 moving files include `6a21c9db9` or `59f92c557` in their history (`split_held.txt`). None of them can move before
the Go half of P-RC267 exists.

- Without it, the vendored peewee models would read `vision_generation` columns that the lab schema lacks.
- And the sidecar would name collections Go does not.

**Finding 2: splitting along "has RC-267 history" is not coherent beyond component P.** `split_r1.txt` (raw, from
`gen_joins.py`: 91 files at `55f918263`, including the 2 RC-464 pins) lists the files without RC-267/357 history. At
`1e53031e0` it held 89, and the dry run took those minus the 5 closure refusals in `split_r1_exclude.txt` (84 paths:
47 updated, 31 new, 6 retired). The static closure passes on that set (`dryrun_r1.json`, introduced `[]`) (sol r2
F7), but 15 fork commits would land half. That count was taken at `1e53031e0` by an inline join, which
`gen_joins.py` now replaces.

R1, by contrast, is coherent. `split_commits.tsv` lists 7 commits that touch both R1 and other files, and their R1
side is always one of the two carry files (`task_executor.py`, `vision_rag.py`). Those take only `5166002f3`'s hunks,
and `5166002f3` itself is not split.

- **Runtime coupling the static check missed (RC-443).** At HEAD, `dataset_skill_generator.py` calls
  `TaskHandler._load_chunks_for_doc(..., raise_errors=True)`. `task_handler.py` is held, and its lab bytes have no
  `raise_errors`. It is a method call, so `plan_update`'s closure does not resolve it.
- **The same shape in other commits.** RC-461 (`task_handler.py`), RC-462 (`dataset_api_service.py`), RC-442
  (`task_service.py`, `task_executor.py`), inv 301/303 (`qdrant_conn.py`), inv 302 (`visual_graph.py`), and the
  file/API commits RC-171/172/146/149/259/280.

Recommendation: two units, below. A third, "everything not held", is rejected for this reason.

## 3. Units (each one job; R2 depends on the Go half of P-RC267)

### R1: the Phase 8 critical path (parsers + RC-410 + RC-417)

- **Input:** component P at prod HEAD; RC-410 (`5166002f3`, `16aaaebdb`); RC-417 once prod commits it.
- **Files moved by the named-file update** (`source_head` unchanged): the 17 files of component P, plus
  `chunk_service.py` and `sections.py`. `sections.py` has only RC-410 in its history.
  - Two of the 5 new files do **not** stay whole: `test_rc344_geometric_word_space.py` and
    `test_text_layer_space_rc129c1.py` become new lab changes (sol r1 F1).
  - `test_rc410_chunk_order.py` is added as a lab change (sol r1 F2).
  - So R1 records 5 re-ported lab changes (`pdf_parser.py`, `naive.py`, `test_pdf_garbled_detection.py`,
    `task_executor.py`, `vision_rag.py`) and 3 new ones (the three tests).
  - Dry run: `dryrun_r1min.json`. 19 paths: 11 updated, 5 new, 3 retired (`pdf_parser.py`, `naive.py`,
    `test_pdf_garbled_detection.py`).
  - Closure: introduced `[]`, resolved `[]`. `missing_local_imports` holds the same two residue entries the manifest
    records today: `dla_cli` and `rag.svr.jina_server`.
  - 299 `tests_required` (`r1min_tests_required.txt`).
- **Re-ports (new lab bytes over the fork HEAD blob; lab changes re-recorded):**

  | File | Lab change today | At fork HEAD | Re-port |
  |---|---|---|---|
  | `deepdoc/parser/pdf_parser.py` (acceptance: `check_f1_resolution.py` PASS) | RC-128, RC-285, RC-329, RC-344, RC-408 | RC-129 c1 (`_keeps_text_layer_space`), RC-344 (`_has_unspaced_script` in `_insert_word_spaces`), RC-408 (`_wrap_separator`), RC-389. No `_chars_text` / `text_provenance` (RC-128) and no RC-329 | Fork HEAD + the RC-128 and RC-329 hunks. (sol r1 F1) The 3 `git merge-file` conflicts are **not** both sides writing the same fix: RC-128 replaces code the fork edited. The lab deletes `_insert_word_spaces`, which the fork edits for RC-344 (`merged:245-360`), and the lab's `_chars_text` replaces the fork's RC-129 c1 char loop (`merged:1118-1156`). Resolve each conflict on the lab side: the lab's RC-285/RC-344 writers live inside `_chars_text` (`pdf_parser.py:890`, register 5881). Only the helper definitions retire to the fork's: they are AST-equal between lab and HEAD (`_keeps_text_layer_space`, `_wrap_separator`, `_UNSPACED_SCRIPT_CHAR`, `_naive_vertical_merge`). Lab pins that must stay green: `test_rc344_gap_guard.py`, `test_rc408_wrap_separator.py`, `test_text_layer_space.py`, `test_rc329_boundary_space.py`. Do not edit `_chars_text`: the RC-343 trigger fires on a lab edit of it. **Resolution rule, checked in code:** take the lab side of every conflict, then drop the fork-placed copies of `_keeps_text_layer_space` and `_wrap_separator`. Those copies are clean-merged and AST-equal to the lab side's. Acceptance invariants (`check_f1_resolution.py`, PASS on the `55f918263` merge): (a) each of `_keeps_text_layer_space`, `_wrap_separator`, `_has_unspaced_script`, `_naive_vertical_merge` and `_chars_text` is defined once; (b) no `_insert_word_spaces` definition or reference remains; (c) `_chars_text` is AST-equal to the lab bytes'. Also checked: all 18 lines `43ec98994` adds to `pdf_parser.py` (RC-389/W3) are present in the resolution. |
  | `rag/app/naive.py` | RC-49 | RC-389 hunk (9 lines) | Clean merge (0 conflicts) |
  | `test/.../test_pdf_garbled_detection.py` | RC-128 | RC-344 (`a05090c0f`, import guard only) | Clean merge; the lab's `_spaced` cases still target `_chars_text` |
  | `test/.../test_rc344_geometric_word_space.py` (new) | none | RC-344 pins on `_insert_word_spaces` (`:29`) plus an AST check for a `self._insert_word_spaces(chars)` call in `__images__` (`:110-126`) | (sol r1 F1) It fails against the RC-128 lab bytes, which have no `_insert_word_spaces`. Becomes a **new lab change**: the cases re-target the `_chars_text` geometric writer, and the AST check is dropped or re-pointed. Its mutant must still bite. |
  | `test/.../test_text_layer_space_rc129c1.py` (new) | none | `:53-55` asserts the literal `if self._keeps_text_layer_space(b["text"]):` | (sol r1 F1) The lab calls `cls._keeps_text_layer_space(text)` (`pdf_parser.py:890`). Becomes a **new lab change** asserting the lab's call site. |
  | `rag/svr/task_executor.py` | RC-49, RC-269 | RC-410 + RC-267/357/442/… | Carry **only** `5166002f3`'s hunks: 14 lines (`vision_page_order` import and call, `docs` by creation index). Three-way merge onto the lab bytes: 0 conflicts. The precedent is RC-269 on 2026-11-28. |
  | `rag/utils/vision_rag.py` | RC-247, RC-269 | RC-410 + RC-267/357/… | Carry only `5166002f3`'s hunk: 35 lines (`_flow_sub_ordinal`, `vision_page_order`, docstring). 0 conflicts. |
  | `test/.../test_rc410_chunk_order.py` (new, `5166002f3` + `16aaaebdb` pin27) | none | Its resync case monkeypatches `KnowledgebaseService.get_vision_state` / `get_vision_generation` (fork `:471-472`). Those come from RC-267 `6a21c9db9`, and the held lab `knowledgebase_service.py` has neither, so `monkeypatch.setattr` raises AttributeError. | (sol r1 F2) A **new lab change**: the resync case is adapted to the held contract (the lab bytes read the dataset via `get_by_id`). It is added to the R1 test gate: it is missing from `r1min_tests_required.txt` because it cannot be named before the carry. The production hunks are self-contained: `vision_page_order` imports `chunk_ordinal` from R1's `sections.py`, every attribute the pin patches exists in the lab bytes, and no `None` slot escapes (`gather` raises on any failure). |
- **RC-417:** prod's fix is expected in `rag/utils/page_orientation.py` (`sideways_line_structure`) and/or
  `deepdoc/parser/landscape.py`. Both are byte-identical to prod today, so the move is whole-file. The pin fixture
  `rc408_wraps.pdf` cannot be vendored (section 1). Choose one:
  - (i) the lab's own sidecar pin reads the fixture from `audits/p_parsers_20261202/rc408_lab/runtime/` or
    `vision_sidecar/testdata/` (no vendor-tool change), or
  - (ii) a narrow allowlist extension (a `vendor_tool.py` change with its own review).

  Recommended: (i).
- **Lab-owned consumers (from `lab_sites_py.tsv`, read):**
  - The `pdf_parser` private helpers are named only by the lab's sidecar pins, listed above.
  - `naive.by_deepdoc`'s signature is unchanged.
  - `figure_parser.vision_figure_parser_pdf_wrapper` gains `section_page_offset=0` (backward compatible).
    `canonical.py:99-100` cites `naive.py:269-280` and `figure_parser.py:123-166` in a docstring; re-check the line
    ranges.
  - `ChunkService` is used only through `build_chunks` (`canonical_bootstrap.py:687`, `canonical_index.py:932`).
    RC-410 is internal to it.
  - (sol r1 F4) `canonical_bootstrap.py` assigns four component-P module globals:
    - `figure_parser.LLMBundle` and `figure_parser.picture_vision_llm_chunk` (`:557-558`);
    - `naive.by_mineru` and `naive.by_paddleocr` (`:571-572`).

    All four are still module globals at HEAD (`figure_parser.py:24,27`, `naive.py:245,435`), so nothing breaks.
    The earlier check grepped only `patch(`/`setattr(`, which misses plain assignment.
  - Not verified (sol r1 F4, the reviewer's suspicion): whether `harness/oracle_run.py:94` and Go's chunk handoff
    (`forkrun/runner.go:980`) depend on chunk order. RC-410 changes the order of `docs`, so R1 checks both.
  - Not established: whether a Go twin of the RC-389/393/394 media-context logic exists under
    `internal/ingestion/component/chunker/` (`general_pdf_media`, `title_media_context`). R1 settles it before its
    tests.
- **Goldens and digests:** no golden in `vision_sidecar/testdata/` pins an R1 file. Two digests do move:
  - The `vision_rag.py` digest in `plan_enrichment_golden.json` and `fork_settings_golden.json`, through the RC-410
    carry.
  - The `test_vendor.py` per-file `(commit, sha256)` rows of the moved files.
- **Go:** no Go change for component P. RC-344/408/329 already have Go twins (DONE). RC-389/393/394 have no Go
  parser twin; class and reach are in the RC-389 entry.
- **Failure state:**
  - If a twin pin fails after a retire: stop and keep the lab hunk for that RC.
  - If the RC-417 commit touches a held file: R1 takes only the RC-417 hunks (lab change) or waits; decide at that
    point.
- **Output:** Phase 8 unblocked: RC-389, RC-410 and RC-417 in the lab sidecar. Re-ask the operator (Q-E).

### R2: P-RC267 together with the rest of the delta (`--all`)

- **Input:** prod HEAD after RC-464 Unit 1, and the Go half of P-RC267 (RC-266/267/332/333/342/357/376), designed
  as its own reviewed plan:
  - generation-aware names in every Go site of section 1;
  - entity columns `knowledgebase.vision_generation` and `task.vision_generation`, with index reconciliation and one
    `--migrate` with the app stopped (`feedback_rc3_server_start_does_not_migrate.md`);
  - the R4/R5 golden binding in Go;
  - the RC-357 settings code.
- **Files:** every remaining moving file. `--all` is viable once these lab changes are decided:
  - `task_executor.py` (RC-49/269 hunks plus the R1 carry);
  - `vision_rag.py` (RC-247/269; the RC-357 `vision_quantization` default conflicts with the lab's RC-269 line: 1
    conflict);
  - `task_handler.py` (RC-49);
  - `dataset_api_service.py` (RC-119/239/247: 5 conflicts, 602 fork-side lines);
  - `dialog_service.py`: **retire**. The fork's `0b46fcc67` carries the lab's RC-139 line verbatim, and fork-side the
    file also gains RC-369;
  - `cv_model.py` (RC-154 re-port, clean merge);
  - `test_dialog_service_final_answer.py` (1 conflict).
- **Refusals seen in `dryrun_all.json`:**
  - `chunk_builder.py` (lab, unported RC-49) imports `merge_vision_indexes_parser_config` from `task_executor.py`,
    and fork HEAD no longer defines it. The `task_executor.py` re-port must keep it.
  - Two prod tests trip the closure checker: `test_rc267_u8_settle_gate.py` (imports `TaskService` from
    `document_service`) and `test_rc267_vision_collection_names.py` (positional `generation`). Settled (sol r2 F6):
    both are checker false positives, not prod defects.
    - `test_rc267_vision_collection_names.py:65-67` makes the positional call on purpose, under
      `pytest.raises(TypeError)`.
    - `test_rc267_u8_settle_gate.py:225` falls back to `task_service.TaskService`.

    R2 keeps both pins and handles them as known closure false positives. Only the `chunk_builder.py` refusal above is
    real.
- **Carries landing here:** RC-442 (`cancel_flag_keeper.py`, `task_service.py` and the `redis_conn.py`
  `connection_params()`), RC-443/RC-460/RC-461/RC-462, inv 300-305, RC-433 (inv 302, `visual_graph.py`), RC-469,
  the strict probe (inv 315), RC-306, the jina `server.py`, and the wiki pair.
- **Failure state:** if the P-RC267 Go plan is not approved, R2 does not start. Nothing in it is on the Phase 8 path.

## 4. Carries per RC (handover list, cross-checked against `commits.tsv`)

| RC | Prod commit | Files | Unit | Notes |
|---|---|---|---|---|
| RC-389 (+393/394) | `43ec98994` | 13 (component P) | R1 | |
| RC-410 | `5166002f3`, `16aaaebdb` (U6 rebuild script: not allowlisted, it is in neither `vendor_tool` EXACT nor TEST_ROOTS; pin27 rides in the test) | `task_executor.py`, `vision_rag.py` (carry), `chunk_service.py`, `sections.py`, test | R1 | RC-410 is class A |
| RC-417 | pending | `page_orientation.py` / `landscape.py` expected | R1 | vision reach traced, section 8 |
| RC-443 | `4f3484646` | `raptor.py`, `dataset_skill_generator.py`, `task_handler.py`, test | R2 | Re-vendor notes (register 7429-7432): drop the RC-141 `CLOSURE_RESIDUE` line (`test_vendor.py:487`); any lab loader for the skill generator accepts `raise_errors`; three digests move. Lab D. |
| RC-442 | `4a3dfbe46` | `task_service.py`, `cancel_flag_keeper.py` (new), `task_executor.py`, `redis_conn.py`, 2 tests | R2 | `RedisDB.connection_params()` is in `redis_conn.py`; the cancel-flag tests need `task_service.py` (closure refusal in `dryrun_r1.json` round 1) |
| RC-460 | `a493df5bb` | `dataset_skill_generator.py`, test | R2 | shares files with RC-443 |
| RC-461 | `72fd31141` | `task_handler.py`, test | R2 | |
| RC-462 | `564fd9a15` | `dataset_api_service.py`, 2 tests | R2 | |
| RC-469 | `404f33dd4` | test only | R2 (or any) | independent |
| RC-433 / inv 302 | `b3508c03b` | `visual_graph.py`, test | R2 | `visual_graph.py` has RC-267 history |
| strict probe (inv 315) | pending (RC-464 U1) | `qdrant_conn.py` expected | R2 | `qdrant_conn.py` has RC-267/357 history; section 7 |

## 5. Register triggers that fire

Sources:
- `triggers.tsv`: C-list lines 137-307.
- `triggers_bodies.tsv` (sol r1 F3): every "Trigger" line in an entry body that names an R1 file, RC-389/410/417,
  `43ec98994`, `5166002f3`, P-PARSERS, table rotation or a re-vendor. 32 rows, each read.

"Fires" means the unit moves the named file, or is the named pass, and the trigger's own condition holds at
`55f918263`.

- **R1, re-run or re-check inside the unit:**
  - RC-389: the trigger is **FIRED** (register 6379). Re-run the T1 oracle fixture after the re-vendor, before the
    Phase 8 re-describe.
  - RC-419, RC-420 and RC-421 (6950, 6961, 6970): re-run the RC-408 fixture after the re-vendor, with the RC-417
    bypass.
  - RC-393 (6406) and RC-394 (6434): "the RC-389 fix unit". RC-393's first source is still open.
  - RC-399 (6473): "or the RC-389 unit takes it". R1 decides whether it takes it.
  - RC-400 (6480): "the RC-389/RC-394 unit".
  - RC-406 (6520): `43ec98994` touches the table-rotation code (`_ocr_rotated_tables`).
  - RC-236: `rag/utils/sections.py` moves.
  - RC-130: its trigger is "P-PARSERS touches `pdf_parser.py`". R1 is a P-PARSERS vendor unit (it carries the
    P-PARSERS RC-128/329 lab changes) and re-ports `pdf_parser.py`, so the condition holds.
  - RC-327 (C-list 255; sol r2 F4): "the lab unit suite runs them in one process after other files". The R1 gate
    holds both files (`r1min_tests_required.txt:213`, `:255`), and `forktest.sh:149` runs one pytest process. Expect
    the `ImportError 'LLM'` order failure, and record it as RC-327, not as an R1 regression.
  - RC-477 (registered 2026-12-05): its trigger names the R1 fixture re-runs (RC-389 T1, RC-408 with RC-417). Record
    any residual sideways fire there.
  - RC-414 (6791; sol r2 F9): its verdict stays "not firing", but its reach note ("once RC-410's D1 mirror lands")
    becomes live with R1's carry. R1 updates that register line.
  - RC-302: the garbled-detection stubs move in R1. The register (5642) records that the file does not collect
    alone in the lab, and the fork's new import guard may change that.
  - RC-343 (5890): fires only if R1 edits `_chars_text`. The re-port must not.
- **Register text to re-point:** RC-433 (7190) names "the RC-417/RC-389 pass" for `visual_graph.py`, but
  `visual_graph.py` is held for R2. Its trigger is now R2 of this enumeration (register edit in the r2 commit).
- **Not firing:**
  - RC-294 waits for a prod RC-294 fix, which the delta lacks.
  - RC-412 and RC-413 (sol r2 F10, each judged on its own condition): RC-412's condition is a U+001C..1F character
    in lab PDF text, or a P-PARSERS unit touching Go `layout.go`. RC-413's is "the next P-PARSERS parity unit" (it
    regenerates the fixtures of the Go test `TestSnapshotStageComparison` or deletes it). R1 changes no Go file, does
    not touch `layout.go`, and is not a Go parity unit, so neither holds.
  - RC-415 (6800/6812; sol r2 F3): its trigger is "the lab gains a vision resync (RC-416) or a mirror of prod's D3
    rebuild". R1 carries neither, because the U6 rebuild script is not allowlisted.
  - RC-414 waits for prod to design an RC-414 fix.
- **R2 (file moves, condition met):**
  - RC-57 (enrichment code: `artifact_enrichment.py` is held);
  - RC-141 (`dataset_skill_generator.py`);
  - RC-189 (`document_service.py`);
  - RC-252, RC-255 and RC-256 (inv 277 `8a8e9c580`);
  - RC-259 (`agent_api`/`canvas`/`chat_model`/`chunk_post_processor` gather sites);
  - RC-270 (`server.py` past `9d657566c`);
  - RC-296 (`test_delete_datasets.py`);
  - RC-307 (`llm_service.py` with RC-255's fix);
  - RC-308 (`cv_model.py`);
  - RC-312, RC-313 and RC-314 (`search.py`);
  - RC-369 / RC-213 (`dialog_service.py` with `59b000647`: **the Go mirror in `think_tag.go` must be in the same
    unit**, per the trigger), and RC-384 with it (`cv_model.py`, its C9 pin; 6257-6265);
  - RC-378 (`test_update_document_name_only.py` moves with RC-469);
  - RC-436 (`qdrant_conn.py` carries `78280760c` and its pins);
  - RC-458 (the store-layer contract fix taken at the re-vendor);
  - RC-390 (8096; the RC-369 `cv_model.py` re-vendor) and RC-392 (8110; the next `chat_model.py` re-vendor), from
    sol r2 F5;
  - RC-95 and RC-142 (test stubs; read each). RC-327 already fires in R1.
- **Condition not met (prod has not fixed it):** RC-31/107 and RC-359/373 (`search.py` without those fixes), RC-108,
  RC-133 and RC-295.

## 6. Lab-owned consumers of changed symbols (R2 inputs; R1 is in section 3)

`lab_sites_py.tsv` lists 90 (file, symbol) pairs with lab sites at `55f918263`: 88 at `1e53031e0`, plus RC-464
U1's `QdrantConnection.search` and `index_exist` (section 7 covers their lab callers). R2 must read these before
code:

- `vision_index_name` (`harness/gen_fork_settings_golden.py`, `test_canonical_enrich.py`): generation argument.
- `VISION_DATASET_DEFAULTED_KEYS` / `VISION_PARSER_CONFIG_KEYS` (`canonical_plan.py`).
- `_effective_vision_parser_config` (`canonical_enrich.py`, `canonical_index.py`, `canonical_plan.py`).
- `has_canceled` / `TaskService` (`canonical_bootstrap/enrich/index/vg.py`): RC-442's cancel flag.
- `CommonService.update_by_id` (`canonical_enrich.py`, `canonical_plan.py`).
- `QdrantConnection` (`canonical_index.py`, `canonical_vg.py`).
- `run_vision_sidecar` / `cleanup_partial_document_index` (`canonical_index.py`).
- `build_and_index_vision_groups` / `gc_stale_group_points` (`canonical_enrich.py`).
- `TaskHandler._run_artifact_enrichment` (`canonical_enrich.py`).
- `Zhipu4V` (`canonical_enrich.py`).
- `session_completion` / `_default_sse_idle_timeout` (`canonical_answer.py`).
- The removed `_vision_schema_settings` / `_apply_vision_store_changes` (`harness/gen_fork_settings_golden.py`).

Golden files that pin an R2 file's digest: `embedding_check_golden.json` and `fork_settings_golden.json`
(`dataset_api_service.py`), `fork_settings_golden.json` (`document_api.py`, `document_api_service.py`,
`document_service.py`, `chunk_post_processor.py`, `vision_rag.py`), `plan_enrichment_golden.json` (`vision_rag.py`),
and 21 `test_vendor.py` rows.

## 7. `search` callers in the lab modes (option (a) precondition, R2)

Full notes: `search_callers.md`, from a read-only trace (AST reach script plus a reverse grep, read by hand). The
main agent spot-checked `canonical_index.py:533`/`:950`, `visual_graph.py:2218-2229`, `gateway.go:1036-1039` and
`artifact_enrichment.py:158-173`.

- **Transport.** In index, enrich and vg mode, the fork's `QdrantConnection` talks REST to
  `gateway_url + "/qdrant"` (`canonical_index.py:607-622`), served by `internal/ingestion/forkindex/gateway.go`.
  - The existence probe is an unchecked read route (`:649`).
  - An admitted but missing collection: Qdrant's 200 `exists:false` passes through, a clean False.
  - A collection that is not admitted: 403 (`:883`, `:913`), recorded as the attempt's refusal.
  - A failed forward: 502 "qdrant unavailable" (`:1038`).
- **Index mode:** no vendored `search` runs. The only reachable caller is `DocumentService.delete_chunk_images` via
  `cleanup_partial_document_index`. Index mode replaces that hook with `keep_partial_index`
  (`canonical_index.py:533`, installed before the call at `:954`).
- **Enrich mode, three callers.** Each is guarded by its own `index_exist`, and every collection is admitted in that
  mode.
  1. `artifact_enrichment.py:172`. Destructive on empty: GC of every GROUP point, then a stamp.
  2. `:1891`, GC of stale group points.
  3. `:1950`, stale member stamps.
- **VG mode, one caller:** `visual_graph.py:2223`, the leftover check through `Dealer.search`, after the marker
  delete. It has no guard.
- **After the strict probe:**
  - A missing collection is still False, so nothing changes there.
  - Only a failing probe call inside `search` (502 / Qdrant 5xx) turns an empty result into a raise:
    - **enrich #1:** no destructive GC and no stamp; Go classifies the run waiting/unavailable
      (`enrich_failure.go:364-369`);
    - **#2 and #3:** they raise the same way;
    - **#4:** the build returns an error and Go wipes the graph rows (`visualgraph.go:262-280`) instead of inserting
      on an unchecked leftover.
  - None of these is a new destructive path. Enrich #1 loses one.
  - A guard that fails is still swallowed by `index_exist` (RC-458, unchanged).
- **Not traced:** dynamic hops (`getattr`, callbacks, objects whose class the module does not import). The reverse
  grep is the only cover for those.
- **R2 consequence:** no Go change is needed for option (a). R2 pins the enrich #1 behaviour (raise, no stamp) and
  the VG #4 error path.

## 8. RC-417 vision reach (the register says "not traced")

Static call path from a canonical mode, read 2026-12-05:

1. `canonical_index.py:954` `executor.run_vision_sidecar(...)` (when `vision is not None`)
2. vendored `task_executor.py:1738` `run_vision_sidecar` → `:1779` `build_vision_points`
3. `:1369` `_build_vision_units` → `:1382` `_render_vision_units` (thread pool)
4. `:1063` `render_pdf_pages_isolated(..., sideways_dpi=DEEPDOC_RASTER_DPI if measure_frames else None,
   with_geometry=True)`
5. `rag/utils/pdf_render_isolated.py:82` `_page_geometry` → `:107` `sideways_line_structure`

So a lab vision index run with a frame parser reaches the detector. Not run at runtime here. Update the RC-417
entry: "reach traced statically, path above".

## 9. Pending prod commits (rows to diff at the final HEAD)

| Prod unit | Expected files | Unit | Check at re-run |
|---|---|---|---|
| RC-464 Unit 1 (inv 315) | **landed `8bcbe8a28`**: `qdrant_conn.py` (+11), `test_qdrant_conn.py`, `test_rc266_multi_kb_stages.py`, 2 new pins (`test_qdrant_strict_probe_inv315.py`, `test_clear_wiki_strict_probe_inv315.py`) | R2 | Confirmed at `55f918263`: only these 5 rows changed; R1's dry run is unchanged (19 paths, introduced `[]`, 299 tests) |
| RC-417 | Prod plan (relayed 2026-12-05): raster only. `page_orientation.py` keeps the `sideways_line_structure` signature (the 3-tuple, bool first); `landscape.py` only if needed; tests. Untouched: `pdf_parser.py`, `pdf_render_isolated.py`, `task_executor.py`. A `.pdf` fixture, if the pin uses one, cannot be vendored. | R1 | The commit touches no held file, and component P stays closed. The signature's only callers are vendored (`pdf_render_isolated.py:107`, `landscape.py:163`), with no lab-owned caller. **Liveness:** `pdf_render_isolated` spawns a fresh child per render and `vision_sidecar/` is bind-mounted live, so the vendored `page_orientation.py` is live for lab vision frames the moment it changes. R1 changes it only with no ingestion task RUNNING. **Scope update (prod plan r2, relayed 2026-12-05):**
- The detector becomes `row_var < col_var` AND `tv_col > tv_row`, a per-raster veto, with the signature and tuple unchanged.
- Plan r2 also adds a refusal to `scripts/backfill_vision_frames.py` `frames_for_document`. That file is held (`6a21c9db9`, `split_held.txt`).

**Lab call:** R1 takes the detector files only (`page_orientation.py`, plus `landscape.py` if touched). The backfill hunk and any new fork pin of the refusal move with R2, as a whole-file update. If R1 needs that pin earlier, it is excluded from R1's `tests_required` with the reason written down.

No lab path runs the backfill script. Its only non-vendor mentions are `vendor_tool.py:25` (allowlist) and `test_vendor.py:390` (digest pin). The existing `test_backfill_vision_frames_inv208.py` is in R1's `tests_required` (`r1min_tests_required.txt:230`) and runs against the unchanged script. Residual false fires and dpi parity are registered as RC-477 and RC-478.

**Prod ack (2026-12-05):**
- Detector pins: `test/unit_test/rag/utils/test_sideways_detector_inv316.py` (P1-P7), R1.
- Backfill pins: their own file, `test/unit_test/rag/svr/test_backfill_turned_at_parse_inv316.py`, R2.
- `landscape.py` is untouched.
- Plan r3 `d9228a528` awaits the operator after two sol REJECTs; there is no source commit yet.

**Binding on R1:** RC-478's new class. The TV conjunct can split the 648 dpi parse decision from the 216 dpi frame probe, so R1 pins or measures that parity on its RC-417 fixtures. |

## 10. Goldens produced by running R1 code (advisor gap, closed 2026-12-05)

- **Python goldens computed from lab code are recomputed by the lab tests that read them, so the R1 gate catches any
  drift:**
  - `figure_verdict_cases.json` and `extras_verdict_cases.json` (generators `harness/gen_figure_verdict.py` and
    `gen_extras_verdict.py`) are recomputed by `test_canonical_plan.py` and `test_canonical_admit.py`. They come
    from plan/admit mode, a config decision (`canonical.describes_figures`), not from a parser run.
  - `go_parse_result_*.json`, `go_vision_index_request.json` and `fork_failure_document.json` are specified wire
    shapes (`test_canonical.py:108`, `:127`), not parser output.
- **Retrieval goldens:** `harness/gen_retrieval_goldens.py` imports `rag.nlp.search`, and `search.py` is held. The
  `rag/nlp/__init__.py` hunks of `43ec98994` change only ingest-side media context (`context_section_page_offset`,
  `append_context2table_image4pdf`). Retrieval goldens do not move in R1.
- **Go chunker goldens:** `internal/ingestion/component/chunker/tool-py/capture_golden.py` runs against an upstream
  Python tree (`PYTHONPATH=$(pwd)`, usage line), not `vision_sidecar/vendor`, so R1 does not touch them.
- **Go text-layer classes:** `gen_text_layer_space_classes.py` → Go `text_layer_space_classes.json`. Its input
  `_UNSPACED_SCRIPT_CHAR` is AST-equal between lab and HEAD (sol r1), so it is unchanged.
- **Order-sensitive consumers of RC-410** (sol r1 F4's open half, closed):
  - The oracle (`harness/oracle_run.py:93-104`) snapshots the chunk list in the order returned. `oracle_compare.py`
    takes point ids as sorted sets (`:100`, `:143`), but it compares vision payloads by value (`:52-63`, `:136-138`;
    sol r2 F8). RC-410 D1b reorders the page text and `source_chunk_ids`, so a baseline recorded before R1 would
    mismatch. **Binding on R1:** the RC-389 T1 oracle re-run records both sides after R1 (`oracle.sh` records the
    vendored TaskHandler).
  - Go's index handoff (`forkrun/runner.go:978-985`) passes `canonical.Chunks` through as given. That order becomes
    the parser's creation order, which is deterministic, instead of the upload completion order.
- **Go twin of RC-389/393/394:** Go's `chunker/title_media_context.go` (`attachTitleMediaContext`) works on line
  records and does no page-base arithmetic. A grep of `chunker/*.go` for `RC-389|RC-393|RC-394|page_base|PageOffset`
  finds nothing. Fork-profile PDFs parse in the vendored DeepDOC, so this is not a twin. Grep level only.

## 11. Decisions recorded (lead, with the advisor, 2026-12-05)

- **Split:** accepted. Sol r1 found no runtime coupling of R1 production code to held files.
- **Q5:** the P-RC267 Go enumeration is the next design unit, started in parallel with R1. R2 is gated on a plan
  that does not exist yet, and the fired RC-369/RC-384 triggers (Go `think_tag.go` mirror) wait behind it.
- **RC-417 fixture:** option (i). If prod's vendored RC-417 pin reads the `.pdf`, R1 either records that pin as a
  lab change that reads the fixture from lab testdata, or excludes it from `tests_required` with the reason written
  down. It may not fail silently.
- **Execution:** R1 runs in its own worktree (`/home/jo/rf/ragflow_go-<topic>`, then `codegraph init`). The vendor
  bytes reach the live bind mount only with no ingestion task RUNNING.

## 12. Review record

- **sol r1:** REVISE, F1-F5 (`sol_r1_findings.md`).
- **sol r2:** SHIP WITH FIXES (`sol_r2_findings.md`). Codex said REVISE; the reviewing agent graded the findings Low
  and overrode it.
- F1-F8 and F10 are applied in r3, each verified against code first:
  - `check_f1_resolution.py` now dedupes class assignments and counts bare names and module-level defs; it passes
    with 3 duplicates dropped, `_UNSPACED_SCRIPT_CHAR` included.
  - F9 is binding on R1 (the RC-414 register line).
- Remaining risk at the cap:
  - RC-417 has not landed. Prod's plan r3 `d9228a528` awaits the operator after two REJECTs, and the R1 fixture and
    behaviour gate stay unverified until it does (pre-existing).
  - RC-407 module-mock leakage can affect the R1 gate (pre-existing).
  - RC-327's order failure is expected in the R1 gate (pre-existing).
- No regression is left open in this document.

### Questions the reviewer was asked (sol r2)

1. (sol r1: the split holds; no runtime coupling of R1 production code to held files.) Is the R1/R2 split right? The alternative is one unit that waits for P-RC267's Go half, which delays Phase 8.
2. Is the R1 RC-410 carry as a lab change on two files acceptable, given the RC-269 precedent?
3. Choose between options (i) and (ii) for RC-417's fixture.
4. Are the trigger verdicts in section 5 right? RC-236 and RC-130 fire in R1.
5. R2 waits on its own reviewed P-RC267 Go plan (section 3). Should that plan start now, in parallel with R1?
