# U0 (the R2 `--all` re-vendor) at fork `de13f98db`: delta record and unit design (r3: sol r1 REVISE → r2; sol r2 SHIP WITH FIXES → r3, review cap reached; r3's own text unreviewed)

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
| U0-G | RC-369 Go mirror (§4) | Go `NextThinkDelta` → D-A | pin fails after the change | its own design review; designed in parallel (it reads no vendored output, sol r1 #12), lands on `u0/revendor` |
| U0-X | Gate (§5) and the record | before/after outcome per test id | a changed outcome or added/vanished id not classed: stop | all |

## 2. Vendor changes

### 2.1 U0-T: `vendor_tool.py`, three narrow additions

1. **`--re-port PATH=FILE` (update).** The entry moves to the commit like a retire. `lab_change.fork_sha256` becomes
   the fork blob at the commit, and the landed bytes are FILE's. **Closure runs over the landed bytes**, so refusal 1
   disappears because it is not there, not because it is accepted. This replaces R1's two-step for U0 and later passes.
   - **Metadata is required, never carried** (sol r1 #4): every `--re-port` takes a reviewed `{reason, register, plan}`
     record (a spec file; the same shape `record_lab_changes` checks). After the fork-side merge
     `dataset_api_service.py` keeps only its RC-119 change, so a carried RC-239/RC-247 record would be false; likewise
     `task_executor.py`'s RC-410 hunks become fork bytes. U0-B's spec is reviewed with §2.2's merge output.
   - Refused: a path that is both `--retire-lab-change` and `--re-port`; a path the update does not take (the analogue
     of `:971-972` and `main`'s `:1123-1124`); a path that is not vendored; FILE equal to the fork blob (that is a
     retire); a missing or empty record.
   - The re-ported path is reported in its own bucket and counted in `changed`, so `tests_required` covers it.
2. **`--retire-unmoved-lab-change PATH`, a separate opt-in flag** (sol r1 #3; landing spelled out after sol r2 N2).
   It lands like a moved retire: the fork blob at the commit is written, the entry becomes plain (no `lab_change`),
   and the path is reported under `retired` and counted in `changed`, so `tests_required` covers it. (Today an
   unmoved lab change writes no blob and lands in `unchanged`/`updated`, `vendor_tool.py:987-995`.) Refused: a path
   the update does not take (`:971-972` analogue), and a path named by more than one of `--retire-lab-change`,
   `--retire-unmoved-lab-change`, `--re-port`. Every retire is already named, so
   relaxing `--retire-lab-change` would delete the `"nothing to retire"` refusal (`:988-991`) for every caller and
   invert pin 6b (`test_vendor.py:905-908`). The new flag accepts only a lab change whose fork blob still equals
   `fork_sha256`, and it refuses anything else. `--retire-lab-change` and pin 6b are unchanged.
3. **`--accept-closure KEY=COUNT` (repeatable), exact** (sol r1 #1, #2). Today a refusal prints `closure_message`
   prose (`:910-927`, raised at `:1042-1044`), never the key. So:
   - each refusal also prints its `key_text` and excess count;
   - an acceptance waives exactly that key at exactly that count, and the violation lands in the residue, so
     `test_vendor.py` `CLOSURE_RESIDUE` (pin 21a, `:544-566`) records it as a reviewed edit;
   - a different count, or an accepted key that does not occur, refuses;
   - **`module` keys are never acceptable.** `:1030-1036` demands them on every update when the fork supplies the
     module (review r1 F6), and an acceptance would undo that.
   - Rejected alternative: change the checker's semantics (skip `hasattr`-guarded attributes and calls inside
     `pytest.raises(TypeError)`). It would reach every future update and every vendored file, and it is a broader
     guard change than two reviewed keys.
- **Writers reached** (sol r1 impact): `plan_update` (only caller: `update`; literal callers: the two dry runs);
  `update` (`main`, the `test_vendor.py` helpers `:751-754`, prc267 `u4_trial_vendor/recipe.py:76`). They pass no
  new argument and keep today's behaviour. `record_lab_changes` is unchanged.
- **Pins** (`test_vendor.py`, miniature trees): one per cell, each mutation-checked.
  - re-port: closure over landed bytes (a refusal the fork blob would cause does not fire); `fork_sha256` and commit
    move; the record is the supplied one; each refusal of item 1; the path is in `changed` and `tests_required`.
  - unmoved retire: lands the fork bytes (file bytes change, entry plain, path in `retired`, `changed` and
    `tests_required`); refused for a moved lab change, a plain entry, a path the update does not take, and a path
    named by two flags; pin 6b still holds for `--retire-lab-change`.
  - accept: an accepted key at its count lands and is in `residue`; a different count refuses; an unaccepted refusal
    still refuses; an accepted key that does not occur refuses; a `module` key refuses; the refusal text carries
    `key_text` and the count.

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

- Re-checked by the reviewer (sol r1, `git merge-file` with the `fork_sha256` blob as base): `dataset_api_service.py`
  still has 5 conflicts and keeps only the RC-119 change; `task_handler.py` and `task_executor.py` merge cleanly;
  `vision_rag.py` and `dialog_service.py` resolve to exactly the fork blob.
- A merge whose result now differs from the trial's expectation (a new conflict, or a retire that no longer equals
  the fork blob) is recorded here and re-reviewed before U0-B applies.
- The re-ported bytes are written by the script; nothing is edited by hand.

### 2.3 R1-era adaptations to held bytes

R1 recorded three new lab changes. Each is re-decided once their held neighbours move:

- `test_rc410_chunk_order.py`: patches `KnowledgebaseService.get_by_id` only because `knowledgebase_service.py`
  and `document_service.py` were held (R1 §2). After U0 they are at `de13f98db`, and the fork's
  `document_service.py` calls `get_vision_state` / `get_vision_generation` (fork `:281`, `:309`, `:363`; sol r1 #9;
  fork `vision_rag.py` does not). **Retire** (§2.1 item 2, `--retire-unmoved-lab-change`).
- `test_rc344_geometric_word_space.py`, `test_text_layer_space_rc129c1.py`: they adapt to the lab's `pdf_parser.py`
  (`_chars_text`, RC-128), which U0 does not move. **Keep.**

### 2.4 Accepted closure keys

Exactly refusals 2 and 3 (§0), each at count 1 (the reviewer's reconstruction introduces exactly these two keys,
once each). The keys are read from U0-T's refusal output, not from `dryrun_all_de13.json`, which holds prose. Both go into `CLOSURE_RESIDUE` with the
reason "checker false positive, `ENUMERATION.md` §3 R2 / sol r2 F6".

## 3. U0-P: class-(b) re-pins (`u4_design.md` §1.4)

Owned by U0. Each re-pin names the vendored change that moved it.

| Module | What moves | Rule |
|---|---|---|
| `test_vendor` | per-file commits, lab changes, closure residue, `source_head` | recorded from the U0-B output, never by hand |
| `test_canonical_plan` `test_enrichment_golden_sources_are_the_vendored_files` | `vision_rag.py` digest in `plan_enrichment_golden.json` | the golden has no generator (sol r1 #8). First run `test_enrichment_verdict_equals_the_forks_functions` (`test_canonical_plan.py:986`: the fork's own functions on every golden case, and `plan()` emits exactly the golden) against the U0 vendor; only if it passes, refresh the source digest (`test_enrichment_golden_sources_are_the_vendored_files`, `:230-245`) |
| `test_fork_embedding_check` | `dataset_api_service.py` digest | regenerate |
| `test_canonical_answer` `RouteCopyDriftTests` | the reviewed route copy (`session_completion` vs `_sanitize_json_floats`) | re-copy, and diff the copied functions in the record |
| `test_q1e_prod` | `llm_service.py:416` text | re-point to the moved text; a semantic change is registered, not re-pinned |
| `test_canonical_abstain` | the test double `Conn` has only `index_exist` (`test_canonical_abstain.py:330-336`); the export's loader now calls `index_exist_strict` (inv 318), so it raises `AttributeError` | give the double `index_exist_strict`, recorded under its own name, and re-pin `:513` to `["index_exist_strict", …]` so the record shows which probe ran (sol r2 N5). Add one cell: the strict probe raises → the export reports a sidecar failure and writes no records (the Go abort is pinned generically, `command_test.go:400`). The same fix is binding on `prc267/go`'s `test_canonical_enrich` double (`:1285`) at the rebase (sol r1 #6) |
| `test_canonical_query` RC-464 swallow-site cell | strict probe (inv 315) | re-baseline as ruled after U4 (`b254a7e9f`) |

- **U0-P result (2026-12-06, `u0p_record.md`; amendment after sol u0p r1 F3, read by the U0-X gate):** two class-(b)
  ids stay red on `u0/revendor`, and both are classed here:
  - `test_canonical_plan` `PlanBoundaryTests.test_enrichment_golden_sources_are_the_vendored_files`: (b) blocked
    by (a). Its precondition `:986` needs the S-PLAN slot (D-U4-2). It is refreshed on the `prc267/go` rebase,
    after `:986` passes there (`u0p_record.md` §4).
  - `test_canonical_query` `test_backend_failure_at_a_swallow_site_stays_fork_behaviour`: its RC-464 text half
    moved to the new id `test_backend_failure_at_the_text_exists_raises_as_in_the_fork`, which is class (b) and
    passes. The old id keeps only the relation-scroll half, whose vision ask is class (a) S-QRY (it answers
    `side_effect_denied` until the rebase).
- Not U0's: `test_canonical_validate`'s route drift and `test_fork_settings_golden` (U7/U8), the
  `VISION_DATASET_DEFAULTED_KEYS` cell (RC-357, U8), and every class-(a) slot row (U4, on `prc267/go`). They are
  expected to fail on `u0/revendor` alone. Class (a) passes after the `prc267/go` rebase (U1-U4); the U7/U8 rows pass
  only after those units (sol r2 N5; §5 class (c)).

## 4. U0-G: RC-369 Go mirror

The register's RC-369 entry (`production_bug_register.md:6311-6353`): the lab trigger has fired, and re-vendoring
`dialog_service.py` and `cv_model.py` requires the Go mirror **in the same unit**: Go `NextThinkDelta`
(`internal/service/think_tag.go`) treats every chunk as a delta; the cumulative-prefix check and its
`last_model_full` state go. Pins: the `The`/`There` and `1`/`1` cells (prod C1, C2), each mutation-checked. The
RC-384 cv `Base` tail rides with `cv_model.py` (vendored). U0-G is a Go unit with its own design paragraph and
sol review before code. CodeGraph impact on `NextThinkDelta` first. Its design lists every producer that feeds
`StreamThinkTagDelta` (`think_tag.go:390`), because the register records the prefix check as load-bearing for a
cumulative error tail (C5); the mirror is safe only if no Go producer yields cumulative text (sol r1 #12).

## 5. U0-X: gate

- **Before/after diff of collected and executed ids,** not a green suite (sol r1 #7). "Before" =
  `spike/go-qdrant-rc1` `411318905` (the deployed vendor); "after" = `u0/revendor`.
  - Sidecar: the module list is **discovered** on both sides (`vision_sidecar/test_*.py`: 48 at `411318905`; r1 said
    47), one process each, in the lab image with `-v <worktree>/vision_sidecar:/sidecar:ro` (README "Lab-runtime test
    suite"). Each module records collected, executed, failed and errored counts, so an id that vanishes or a setup
    error is visible, not only a new failure.
  - Go: package unit tests through `docker/go-lab-test.sh`. Also `vendor_tool.py verify` and `provenance`, `pyright
    --project vision_sidecar/pyrightconfig.lab.json`, and the update's `tests_required` set, with its known
    missing-fixture failures listed by id.
- **Outcome per test id** (sol r2 N1): the diff compares each id's outcome (pass, fail, error, skip) on both sides,
  plus the added and vanished ids. A pass→fail on an id present on both sides is a change like any other; counts are
  a cross-check only.
- The update's `tests_required` failures from fixtures the lab cannot vendor (the `.pdf` allowlist rule,
  `ENUMERATION.md` §1) are listed by id in the record before the run, not discovered afterwards.
- Every changed outcome, new or vanished id is classed:
  - (a) a U4 slot: listed by id, cleared by the `prc267/go` rebase;
  - (b) a U0 re-pin (§3): must pass on `u0/revendor`;
  - (c) U7/U8: listed by id and binding on those units, because the U1-U4 rebase does not clear them;
  - (d) unexplained: stop.
- **Exit check (PLAN §3 U0):** U0-S's verdicts. A CHANGED row returns PLAN to review before U1.
- **Fired register triggers** (`ENUMERATION.md` §5 "R2"): each one is re-read at `de13f98db` and answered in the
  record (re-run, re-check, or "does not fire, because …"). RC-433's re-point and the RC-417 backfill pin
  (`test_backfill_turned_at_parse_inv316.py`, in `tests_required`) are among them.
- **Triggers that fire from the 10 new commits** (not in `ENUMERATION.md` §5, written at `55f918263`; sol r1 #5):
  - **RC-489** (A, provisional; register `:178-180`, entry `:8504`): this C3-F5 U4 re-vendor is its fix route. The
    record shows the strict raise before the stamp (`ClassifyEnrichment` Backend → WaitUnavailable,
    `enrich_failure.go:364-369`) and moves the entry's lab status.
  - **RC-488 G** (C; `:8468-8472`): trigger "prod's fix taken at the re-vendor". Re-decide G with the vendored GC.
  - **RC-498** (C; entry `:8673`): disposition (sol r2 N4): the probe half is fixed by the vendored C3-F5 U4 strict
    probe on `gc_stale_member_stamps`, and the record moves that half of the lab status. The search/delete half is
    pre-existing fork code, stays open as class C, and is not fixed in U0.
  - RC-493 does **not** fire: its trigger is a change to the Go fork reset; prod's inv 317 is only its reference
    shape (the reviewer corrected Codex here).
- Twin audits cited for the 10 commits: `twin_c3f5_class.md`, `wiki_twin.md`, `u6_store_twin.md`,
  `twin_c3_family.md`.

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
- **Row 1 wording** (sol r1 #10): `ClassifyEnrichment` returns done on a stamp match before it reads Backend
  (`enrich_failure.go:313` vs `:364`). The verdict holds because the strict raise comes before the stamp.
- **Abstain export** ("Not traced" item 4, closed by sol r1 #6): `canonical_abstain.py:321-324` reaches the strict
  probe; Go aborts the export on any sidecar failure before `WriteArtifactRecords` (`command.go:188-207`). No Go
  change; the test double needs the §3 re-pin.
- The other open items in the "Not traced" list stay recorded gaps. None of them is a C3/C3-F5 write to a Go-owned table.

## 6. Not taken

- Merging U0 into `spike/go-qdrant-rc1` before U12 (PLAN D4).
- RC-472: not in prod HEAD.
- Running U0 in `ragflow_go-prc267`.

## 7. Review record

- **sol r1** (gpt-6.2-sol retry run, exit 0; the first run died on ECONNREFUSED): **REVISE**, 12 findings, all on
  the document; the route holds (`review_sol_design_r1.md`). The lead re-checked #3 (pin 6b at
  `test_vendor.py:905-908`), #5 (RC-489 fix route, RC-488 G trigger), #6 (`Conn` lacks `index_exist_strict`), #7
  (48 modules at `411318905`) and #8 (no generator for the enrichment golden) in code. r2 applied all 12, but #5-#8
  and #10 were only partly closed (sol r2).
- **sol r2** (round 2 of 2, `review_sol_design_r2.md`): **SHIP WITH FIXES**. Codex said REVISE and rated N1 High;
  the reviewer agent rated it Medium after checking it. N1-N7 are document-only. The lead re-checked N2
  (`vendor_tool.py:984-995`), N3 (`:986`), N5 (`test_canonical_abstain.py:513`) and N6 (`reach_trace.md:31`, item 4).
  All are applied in r3, together with the partial closures of #5-#8 and #10. The review cap is reached.
- **Remaining risk (binding on the next steps):**
  - N1, N2: the gate rule and the new flag's spec were introduced by U0 r2 and are fixed in r3's text. They bind on
    U0-T's tool review (sol, on the code diff) and on U0-X.
  - The abstain strict-probe failure cell: new exposure from inv 318. Pinned in U0-P (§3).
  - The RC-498 search/delete half: pre-existing in the fork, stays in the register.
  - r3's own wording is unreviewed; U0-T's code review checks §2.1 against the code.
- Answers: Q1 the tool change is needed and narrow after #1-4/#11; Q2 the decisions hold; Q3 the reach trace
  suffices with #5, #6, #10; Q4 RC-369 belongs in U0; Q5 the gate was insufficient (#7).

## 8. Review questions (r1)

Sol (TIER regular for this record; U0-T's tool diff is a guard change: sol, with the writer list of §2.1).
Questions:
1. Is `--re-port` + unmoved retire + exact `--accept-closure` the narrowest tool change that lets `--all` land, or is
   there a route without a tool change that still moves `source_head`?
2. Is the U0-R reach trace a sufficient answer to the 10 unreviewed commits, or must they go back through the
   enumeration's §0-§5 at `de13f98db`?
3. Is the RC-369 Go mirror correctly inside U0 (register: "in one unit")?
