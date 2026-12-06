# U0 (the R2 `--all` re-vendor) at fork `de13f98db`: delta record and unit design (r1, unreviewed)

Inputs: `../revendor_enum_20261205/ENUMERATION.md` §R2 (reviewed at `55f918263`, sol r2 at its cap), P-RC267
`../prc267_go_plan_20261205/PLAN.md` §3 U0 (operator-approved r3c), `u4_design.md` §1.2-§1.4 (the trial on the
`prc267/go` worktree), R1 record `../r1_revendor_20261206/README.md`. This document records what changed since
those were written and how U0 runs. No vendor byte, manifest or Go file changes before it is reviewed.

## 0. Hard facts (verified 2026-12-06 in this session)

- **Target commit `de13f98db`.** Prod HEAD is `744f50cda`; `git diff --name-only de13f98db 744f50cda` lists only
  `docs/` files. RC-472 (`rc472/queue-swap`, `69e758d86`) is not merged into prod HEAD and is not taken.
- **Branch:** `u0/revendor`, worktree `/home/jo/rf/ragflow_go-u0` (CodeGraph indexed), off `spike/go-qdrant-rc1`
  `411318905`, which includes the merged R1 (`r1/revendor` `69bbc96e3`).
  - **U0 never reaches `spike/go-qdrant-rc1` or the main checkout before U12.** `vision_sidecar/` is bind-mounted
    live into the lab app containers, and the vendored step-4 Python against the deployed binary fails every vision
    mode closed (PLAN D4). `prc267/go` is rebased onto U0; the two land together at U12.
  - `ragflow_go-prc267` holds an uncommitted trial vendor (U4) and would fail `verify`; U0 does not run there.
- **Audit at `de13f98db`** (`audit_de13.json`; was `../revendor_enum_20261205/audit.json` at `55f918263`):

  | | `55f918263` (enum) | `de13f98db` (now, after R1) |
  |---|---|---|
  | ahead | 97 | 102 |
  | new | 57 | 59 |
  | lab-changed | 17 | 20 |

  - R1 moved the component-P files, `chunk_service.py` and `sections.py` (11 leave "ahead"; 6 pins leave "new").
  - **New in the delta** (not in the enumeration): 16 files ahead and 8 new pins, from the 10 fork commits on moving
    files in `55f918263..de13f98db` (`commits_55f_de13.tsv`):

    | Commit | What | Inv |
    |---|---|---|
    | `840ffaca9`, `735a17a2d`, `8a41880bd`, `e08592027` | C3: reset deletes its task rows in one transaction with the UNSTART write; running gate; receive of a deleted task | 317 |
    | `73a32b6b2` | C3-F5 U0: `DocStoreConnection.index_exist_strict` on every engine (`doc_store_base`, es/infinity/ob/gaussdb bases, opensearch, serenedb, qdrant) | 318 |
    | `8da920188` | C3-F5 U3: API non-route delete sites probe strictly (`chunk_api`, `dataset_api_service`, `user_account_service`, `document_service`, `qdrant_conn`) | 318 |
    | `e59340677` | C3-F5 U4: executor delete and scan sites probe strictly (`wiki_incremental`, `artifact_enrichment`, `dataset_structure_merger`, `dataset_wiki_generator`, `task_handler`) | 318 |
    | `5013a4380`, `72c7cd722` | C3-F5 U6: storage GC and image-ref audit scans abort on a probe failure | 318 |
    | `cbc680fa2` | RC-417: the backfill script refuses turned pages (the detector half went with R1) | 316 |

  - `index_exist_strict` on Qdrant is `_collection_exists_strict` (fork `qdrant_conn.py:1414-1416`), the same
    existence read `index_exist` already makes. It adds no transport route; in the lab it goes through the Go gateway
    (`ENUMERATION.md` §7 transport). A probe failure (502, Qdrant 5xx) now raises at every guarded site.

- **The `--all` dry run at `de13f98db`** (`dryrun_all.py` → `dryrun_all_de13.json`; `plan_update(all_files=True)`,
  writes nothing). Lab-change decisions raise one per run, so the script retires each in turn until the refusal is no
  longer a decision. **Eight decisions**, then **three closure refusals**:
  - Decisions (the fork moved the file): `dataset_api_service.py`, `dialog_service.py`, `cv_model.py`,
    `task_executor.py`, `task_handler.py`, `vision_rag.py`, `test_dialog_service_final_answer.py`,
    `test_task_executor.py`. Same eight as the U4 trial (`u4_design.md` §1.2).
  - Refusal 1 (real, transient): `chunk_builder.py` (lab RC-49, unported) imports `merge_vision_indexes_parser_config`
    from `task_executor.py`. The function is lab-only (absent from the fork at `22bb64331` and at `de13f98db`), so the
    retire of `task_executor.py` to the fork blob removes it. The re-ported bytes keep it.
  - Refusals 2-3 (checker false positives, settled in `ENUMERATION.md` §3 R2 / sol r2 F6):
    `test_rc267_u8_settle_gate.py:225` (`hasattr`-guarded attribute) and
    `test_rc267_vision_collection_names.py:65-67` (a positional call under `pytest.raises(TypeError)`).
- **What the tool cannot do today** (`vendor_tool.py:942-1057`):
  1. `--all` has no exclusion and refuses on any introduced closure violation. Refusals 2-3 block it with no lab
     fault, and there is no recorded way to accept a reviewed false positive.
  2. Closure is checked over the fork blobs of retired files, never over the bytes that land after a re-port. R1's
     two-step (retire, then `record_lab_changes`) works only when the intermediate tree closes; here it does not
     (refusal 1).
  3. A lab change whose fork blob did not move cannot be retired (`"nothing to retire"`, `:989-991`). U0 needs that
     for `test_rc410_chunk_order.py` (§2.3).
  - The U4 trial worked around 1 and 2 by leaving `--all` (a named-path update plus a hand merge). U0 must move
    `source_head`, so it cannot.

## 1. Units

Each unit is one job; each failure state stops the units after it.

| Unit | Job | Input → output | Failure state | Needs |
|---|---|---|---|---|
| U0-S | Exit-check half that can run first: re-verify PLAN §1 slot rows, D3 and the `u4_design.md` §2 table against `de13f98db` (read-only; `slot_recheck.md`) | plan rows → verdicts | a CHANGED row returns PLAN to review before U1+ are rebased (PLAN §3 U0) | — |
| U0-R | Reach trace of the 10 new commits (§0 table) from the lab's canonical modes (`feedback_lab_reach_is_call_path`): which C3/C3-F5 sites a canonical mode reaches, what a strict-probe raise does there, and whether Go must react (as `ENUMERATION.md` §7 did for inv 315) | commits → reach rows | a reached site whose raise Go mishandles: a Go item is added to U0 or a register entry is opened before U0-B | — |
| U0-T | `vendor_tool.py` change (§2.1) with pins and mutants; own sol review | tool → `--all` that can land | a pin it cannot hold: U0 stops; no hand-made manifest | review of this document |
| U0-B | The `--all` update at `de13f98db` with the §2.2 re-ports and §2.3 retire, recorded in one tool run | prod blob → vendored bytes, manifest (`source_head` = `de13f98db`) | the tool refuses: stop, record the refusal, decide by this document's review | U0-T, U0-R |
| U0-P | Class-(b) re-pins (§3) | stale digests and copies → re-pinned | a re-pin that hides a behaviour change: stop, register it | U0-B |
| U0-G | RC-369 Go mirror (§4) | Go `NextThinkDelta` → D-A | pin fails after the change | U0-B |
| U0-X | Gate (§5) and the record | before/after failure ids | a new failure id not classed: stop | all |

## 2. Vendor changes

### 2.1 U0-T: `vendor_tool.py`, three narrow additions

1. **`--re-port PATH=FILE` (update).** The entry moves to the commit like a retire. `lab_change.fork_sha256` becomes
   the fork blob at the commit, and the landed bytes are FILE's. The reason, register and plan come from the existing
   lab record, or from a spec when the file had none. **Closure runs over the landed bytes**, so refusal 1 disappears
   because it is not there, not because it is accepted. This replaces R1's two-step for U0 and later passes; a path
   cannot be both `--retire-lab-change` and `--re-port`.
2. **Retire of an unmoved lab change** (`--retire-lab-change` when the fork blob equals `fork_sha256`). Allowed only
   when named explicitly, and reported under `retired`. The `"nothing to retire"` refusal stays for a path that
   carries no lab change.
3. **`--accept-closure KEY` (repeatable), exact.** KEY is the violation key the refusal prints (`key_text`). The tool
   still computes the violation, and an accepted one lands in the residue, so `test_vendor.py`
   `CLOSURE_RESIDUE` (pin 21a, `:544-566`) records it as a reviewed edit. Any other refusal still refuses. An accepted
   key that does not occur is itself a refusal, so a stale acceptance cannot linger.
   - Rejected alternative: change the checker's semantics (skip `hasattr`-guarded attributes and calls inside
     `pytest.raises(TypeError)`). It would reach every future update and every vendored file, and it is a broader
     guard change than two reviewed keys.
- **Writers reached:** `plan_update` and `update` (CLI and `dryrun.py`/`recipe.py` callers, which pass no new
  arguments and keep today's behaviour). `record_lab_changes` is unchanged.
- **Pins** (`test_vendor.py`, miniature trees): one per cell, each mutation-checked.
  - re-port: closure over landed bytes (a refusal the fork blob would cause does not fire); `fork_sha256` and commit
    move; metadata kept; re-port and retire on one path refused; re-port of a path that is not a lab change and
    carries no spec refused.
  - unmoved retire: allowed when named; still refused for a plain entry.
  - accept: an accepted key lands and is in `residue`; an unaccepted refusal still refuses; an accepted key that does
    not occur refuses.

### 2.2 U0-B: the eight decisions

The U4 trial resolution (`u4_design.md` §1.2, its sol r1 APPROVE WITH CHANGES) is re-derived at `de13f98db` by a
committed script, `u0_recipe.py` (from `u4_trial_vendor/recipe.py`; base = the entry's `fork_sha256` blob, ours = the
lab bytes, theirs = the fork blob at `de13f98db`):

| File | Expected | Note |
|---|---|---|
| `vision_rag.py`, `dialog_service.py`, `test_dialog_service_final_answer.py` | retire | the merge equals the fork blob. `vision_rag.py` also carries R1's RC-410 hunks, which are fork hunks |
| `dataset_api_service.py` | re-port | 5 conflicts to the fork side (RC-247 drop and stage reset → the step-4 bump; Go owns the route in the lab, PLAN D1). **Changed since the trial:** `8da920188` (inv 318) edits it; re-merge and re-count |
| `task_handler.py` | re-port | **changed since the trial:** `e59340677` (inv 318) |
| `cv_model.py`, `task_executor.py`, `test_task_executor.py` | re-port | `task_executor.py` keeps `merge_vision_indexes_parser_config` and R1's RC-410 hunks become fork hunks |

- A merge whose result now differs from the trial's expectation (a new conflict, or a retire that no longer equals
  the fork blob) is recorded here and re-reviewed before U0-B applies.
- The re-ported bytes are written by the script; nothing is edited by hand.

### 2.3 R1-era adaptations to held bytes

R1 recorded three new lab changes. Each is re-decided once their held neighbours move:

- `test_rc410_chunk_order.py`: patches `KnowledgebaseService.get_by_id` only because `knowledgebase_service.py`
  and `vision_rag.py` were held (R1 §2). After U0 they are at `de13f98db`, and `vision_rag.py`'s resync reads
  `get_vision_state` / `get_vision_generation`. **Retire** (§2.1 item 2).
- `test_rc344_geometric_word_space.py`, `test_text_layer_space_rc129c1.py`: they adapt to the lab's `pdf_parser.py`
  (`_chars_text`, RC-128), which U0 does not move. **Keep.**

### 2.4 Accepted closure keys

Exactly refusals 2 and 3 (§0), printed keys in `dryrun_all_de13.json`. Both go into `CLOSURE_RESIDUE` with the
reason "checker false positive, `ENUMERATION.md` §3 R2 / sol r2 F6".

## 3. U0-P: class-(b) re-pins (`u4_design.md` §1.4)

Owned by U0. Each re-pin names the vendored change that moved it.

| Module | What moves | Rule |
|---|---|---|
| `test_vendor` | per-file commits, lab changes, closure residue, `source_head` | recorded from the U0-B output, never by hand |
| `test_canonical_plan` `test_enrichment_golden_sources_are_the_vendored_files` | `vision_rag.py` digest in `plan_enrichment_golden.json` | regenerate with its generator |
| `test_fork_embedding_check` | `dataset_api_service.py` digest | regenerate |
| `test_canonical_answer` `RouteCopyDriftTests` | the reviewed route copy (`session_completion` vs `_sanitize_json_floats`) | re-copy, and diff the copied functions in the record |
| `test_q1e_prod` | `llm_service.py:416` text | re-point to the moved text; a semantic change is registered, not re-pinned |
| `test_canonical_query` RC-464 swallow-site cell | strict probe (inv 315) | re-baseline as ruled after U4 (`b254a7e9f`) |

- Not U0's: `test_canonical_validate`'s route drift and `test_fork_settings_golden` (U7/U8), the
  `VISION_DATASET_DEFAULTED_KEYS` cell (RC-357, U8), and every class-(a) slot row (U4, on `prc267/go`). They are
  expected to fail on `u0/revendor` alone and to pass after the rebase.

## 4. U0-G: RC-369 Go mirror

The register's RC-369 entry (`production_bug_register.md:6311-6353`): the lab trigger has fired, and re-vendoring
`dialog_service.py` and `cv_model.py` requires the Go mirror **in the same unit**: Go `NextThinkDelta`
(`internal/service/think_tag.go`) treats every chunk as a delta; the cumulative-prefix check and its
`last_model_full` state go. Pins: the `The`/`There` and `1`/`1` cells (prod C1, C2), each mutation-checked. The
RC-384 cv `Base` tail rides with `cv_model.py` (vendored). U0-G is a Go unit with its own design paragraph and
sol review before code. CodeGraph impact on `NextThinkDelta` first.

## 5. U0-X: gate

- **Before/after failure-id diff,** not a green suite. "Before" = `spike/go-qdrant-rc1` `411318905` (the deployed
  vendor); "after" = `u0/revendor`. Sidecar: the 47 `vision_sidecar/test_*.py` modules, one process each, in the lab
  image with `-v <worktree>/vision_sidecar:/sidecar:ro` (README "Lab-runtime test suite"). Go: package unit tests
  through `docker/go-lab-test.sh`. Also `vendor_tool.py verify` and `provenance`, `pyright --project
  vision_sidecar/pyrightconfig.lab.json`, the `tests_required` set of the update.
- Every new failure id is classed: (a) a U4 slot (passes after the `prc267/go` rebase), (b) a U0 re-pin (must pass on
  `u0/revendor`), (c) U7/U8 (listed), or (d) unexplained (stop).
- **Exit check (PLAN §3 U0):** U0-S's verdicts. A CHANGED row returns PLAN to review before U1.
- **Fired register triggers** (`ENUMERATION.md` §5 "R2"): each one is re-read at `de13f98db` and answered in the
  record (re-run, re-check, or "does not fire, because …"). RC-433's re-point and the RC-417 backfill pin
  (`test_backfill_turned_at_parse_inv316.py`, in `tests_required`) are among them.

### 5.1 U0-S result (read-only half, `slot_recheck.md`, 2026-12-06)

36 rows: 22 UNCHANGED, 11 MOVED (line numbers only), **3 CHANGED**. The lead re-checked the two source hunks in
`git diff 55f918263 de13f98db`:

- **PLAN §1 / D7, dataset delete** (`dataset_api_service.py` `_drop_dataset_vision_collections`): the shared legacy
  collection is now probed with `index_exist_strict(legacy_v, kb_id)`, and a failure is appended to the returned
  errors (`"Vision points of dataset … were not removed (…)"`) instead of only being logged (`8da920188`, inv 318).
  The row order (drop after the row delete) is unchanged. Affected: the D7 sentence that prod "leaves it to the
  sweep".
- **`u4_design.md` §2 row `vision_stamp → gc_stale_group_points`** (`task_handler.py`): a new
  `probe_group_gc_indexes(tenant_id, kb_id, vision_generation=vision_stamp)` runs before the first GROUP delete,
  and both GC calls pass `present=gc_present` (`e59340677`, inv 318). The naming claim (the generation reaches the
  GC) holds. Affected: the row text and the Q4 remint-GC pin wording on `prc267/go`.
- **Consequence (PLAN §3 U0, binding):** PLAN returns to review for these rows before `prc267/go` is rebased onto
  U0 (U1+). The lead's reading is that neither changes a decision (D7's Go behaviour already reports the drop
  error; U4's slot still carries the generation), but that is the review's call, not U0's.

### 5.2 U0-R result (`reach_trace.md`, 2026-12-06)

28 rows: 27 NO GO CHANGE, 0 GO ITEM, 1 REGISTER NOTE.

- Reached from a canonical mode: Qdrant `index_exist_strict`; the four enrich strict-probe sites
  (`load_ordered_chunks_for_enrichment`, `probe_group_gc_indexes`, `gc_stale_group_points`,
  `gc_stale_member_stamps`) and the `_run_artifact_enrichment` GC block; `delete_chunk_images` (reached, cut by
  `keep_partial_index`); and the RC-417 detector.
- None of them writes a Go-owned table. An enrich probe failure reaches Go as a backend failure: `gateway.go:1036`,
  `:1043` record it, `:1038` returns 502, and `enrich_failure.go:364-369` classes it WaitUnavailable. This is the
  same path as inv 315 (`ENUMERATION.md` §7).
- Not reached: routes, admin, CLI scripts, the `handle()` wiki, skill and structure branches, dataflow, and the
  Redis receive loop.
- The register note: the RC-417 detector (vendored by R1, live) is reached through `run_vision_sidecar` →
  `build_vision_points` (`task_executor.py:1354`) → `_build_vision_units` → render child → `_page_geometry` →
  `sideways_line_structure`. The lead checked that hop at `de13f98db`. The RC-417 register line gets "reach traced"
  in U0-X's register edit, as `ENUMERATION.md` §8 asked.
- The open items in the "Not traced" list stay recorded gaps. None of them is a C3/C3-F5 write to a Go-owned table.

## 6. Not taken

- Merging U0 into `spike/go-qdrant-rc1` before U12 (PLAN D4).
- RC-472: not in prod HEAD.
- Running U0 in `ragflow_go-prc267`.

## 7. Review

Sol (TIER regular for this record; U0-T's tool diff is a guard change: sol, with the writer list of §2.1).
Questions:
1. Is `--re-port` + unmoved retire + exact `--accept-closure` the narrowest tool change that lets `--all` land, or is
   there a route without a tool change that still moves `source_head`?
2. Is the U0-R reach trace a sufficient answer to the 10 unreviewed commits, or must they go back through the
   enumeration's §0-§5 at `de13f98db`?
3. Is the RC-369 Go mirror correctly inside U0 (register: "in one unit")?
