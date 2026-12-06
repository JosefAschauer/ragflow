# Lab handover 2026-12-06k → next lab session

Supersedes `handover_20261206j_lab_next.md`; every open item of 06j carries forward. Item 1 (U0-B) is done; item 3
(U0-G) has its producer list.

## Done this session

- **U0-B** on branch `u0/revendor` (worktree `/home/jo/rf/ragflow_go-u0`). Nothing is pushed or merged.
  - Commits: `57ca88bd9` (recipe, merges, records, dry run), `ab9f14455` (sol r1 fixes), `9e30ccf8e` (sol r2 fixes),
    `e7dde84b8` (the vendor run).
  - Recipe `docs/develop/audits/u0_revendor_20261206/u0_recipe.py` has four modes: `merge`, `plan`, `stage DIR`,
    `apply`. `apply` lands only the bytes pinned in `REVIEWED`.
  - Outputs in `u0b/`: merges, residuals, records, plan/stage/update results, and the staged forktest log.
  - Reviews: `review_sol_u0b_r1.md` (REVISE) and `review_sol_u0b_r2.md` (APPROVE WITH CHANGES). Both rounds'
    fixes are applied, and the cap is reached.
  - Result: `verify` true, 1452 files, `source_head` `de13f98db`. `update_result.json` equals the stage run, and all
    1452 vendored files are tracked.
  - `test_vendor.py`: pin 21a `CLOSURE_RESIDUE` is updated (two accepted keys in, RAPTOR keyword out) and passes.
    Three pins fail and belong to U0-P (DESIGN §3 row 1, record from `u0b/update_result.json`):
    `test_real_manifest_is_format_2_with_a_commit_per_entry` (BASE_COMMIT), `test_per_file_commits_are_exactly_the_recorded_ones`,
    `test_lab_changes_are_exactly_the_recorded_ones`.
- **U0-G producer list:** `u0_revendor_20261206/u0g_producers.md` (committed in `ab9f14455`, **not yet reviewed**).
  - No Go producer of `NextThinkDelta` yields cumulative text. The only in-band error tail is Jina
    (`jina.go:168-178`), and it is already delta-shaped. So D-A is unblocked, once the list is reviewed.
  - Two side findings, not investigated:
    - `google.go:576-580` sends `Parts[0].Text` as reasoning without checking `Part.Thought`.
    - The eager-mode guard at `component/agent.go:463` may stream only the first delta (INFERRED).
    Each needs a register decision.

## Next (lab)

1. **U0-P**, the re-pins of DESIGN §3:
   - the three `test_vendor` pins above, recorded from `update_result.json`;
   - the enrichment golden digest, only after `test_enrichment_verdict_equals_the_forks_functions` passes;
   - the `test_fork_embedding_check` digest;
   - the `RouteCopyDriftTests` re-copy;
   - the `test_q1e_prod` re-point;
   - the abstain double, with `index_exist_strict` and the strict-failure cell;
   - the RC-464 cell.
2. **U0-X gate** (DESIGN §5): outcome per test id over the 48 discovered modules, before = `411318905`; and the full
   `tests_required` (649 files, `u0b/update_result.json`) with `harness/forktest.sh`. List the missing-fixture
   failures by id before the run.
3. **Review of `u0g_producers.md`** (sol, regular), then the U0-G design and code (DESIGN §4).
4. **PLAN re-review of the 3 CHANGED rows** (DESIGN §5.1), before step 6.
5. **Register edit** (lab is the only writer), by the cross-session protocol. Queued from the prod session:
   - RC-472 / invariant 319 is LIVE in prod (code `4ac209e1b`, head `00365f069`). Update RC-512..520 and the RC-486/487
     extensions to their LIVE state. Still UNVERIFIED in prod: real-MySQL interleavings.
   - R3 enumeration candidates (`ragflow_p1` `docs/develop/audits/aftermath_cleanup_20261204/enumeration_r3_no_rows_wipe.md`
     r2, `d82631d91`): (1) RC-485 extension, re-parse routes never delete chunk images; (2) new,
     `delete_chunk_images` stops at the first image-less page; (3) new, SUSPECTED: the legacy vision delete runs only
     when the kb_id delete returned 0; (4) new, the chunk route's reparse delete has no metadata delete; (5)
     queue_dataflow entry extension. Go twin checks are ours.
   - From sol u0b r1 #3 (Low, not lab-reached, because Go owns the route): the RC-119 Python echo check reads the
     unlocked `kb.parser_config`. Check whether Go `DatasetParserConfigBlock` decides on an unlocked read.
   - The two U0-G side findings above.
6. **Rebase `prc267/go` onto U0**, as in 06j item 5.
7. **Carried over:** RC-511, the RC-507 remainder, the optional delete-route trace, and the 06d "Unchanged" list.

## Facts and caveats

- U0 never reaches `spike/go-qdrant-rc1` or the main checkout before U12 (PLAN D4). The main checkout's
  `vision_sidecar/` was checked clean after the run.
- U0 stays pinned at `de13f98db`; RC-472 (now in prod) comes with the next re-vendor after U12.
- From sol u0b r1, binding on U7/U8: the merge removes `_apply_vision_store_changes`,
  `_reset_empty_vision_collection` and `_vision_stage_change_refusal`, which `harness/gen_fork_settings_golden.py`
  and Go `PlanVisionStoreSteps` (`internal/forksettings/dataset.go:345-366`) still mirror.
  `vision_quantization` becomes a dataset-defaulted key: do not deploy U0 bytes ahead of U8 without checking that
  the Go route writes it.
- forktest on a worktree needs `LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision`.
- The 06j facts still hold: `vendor_tool.py update` writes to its own `BASE/vendor`; `ragflow_go-prc267` holds
  an uncommitted trial vendor that must never be staged; the foreign `AGENTS.md` change in the main checkout must
  never be staged.
