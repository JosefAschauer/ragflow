# Lab handover 2026-12-07h → next lab session

Supersedes `handover_20261207g_lab_next.md`. The binding facts of 07g, 07f, 07e, 07d, 07c, 07b, 07, 06o, 06n and
06m stay binding in full. Item 4 of 07g (07c items 3-5) carries forward unchanged.

## Done this session: U7 review closed

- **Sol r2** (gpt-6.2-sol) and the **astra pass** (gpt-6-astra, single pass). Both answered SHIP WITH FIXES. The
  models were confirmed from the rollouts `01a24f28-3b95…` and `01a24f28-ae3b…`.
  - Reports: `u7_diff_sol_r2.md`, `u7_diff_astra.md`.
  - Disposition: `u7_implementation.md`, "Sol r2 and the astra pass".
  - All on `prc267/go`, worktree `/home/jo/rf/ragflow_go-prc267u0`, commit `5b079e042`, not pushed.
  - No code change, so the gate at `666ee6021` stands.
- **The F2 checker fix** (`666ee6021`) is confirmed: the old checker passed a moved fork write, and the new one stops
  generation.
- **Register** (`spike/go-qdrant-rc1` `e01268cf1`, not pushed):
  - **RC-541 and RC-542:** the client reach is withdrawn, and both stay C on a stored-value trigger. The real
    vendored `UpdateDatasetReq` was run in `ragflow-go-lab-app:local` (`/lab-python`, `--volumes-from
    ragflow-go-app-api-1`, `--network none`). It refuses non-string `vision_retrieval_id`, `vision_sparse_mode`
    and `vision_sparse_model_id` values inside `ext`. Go validates before the decision (`fork_routes.go:466`).
  - **RC-543 is widened** to the same-method PATCH, and its proposal is narrowed to "keep the route's `remove_keys`".
  - **RC-540:** the p1 case is marked planner-only.
  - **RC-538:** citations fixed.
  - **New RC-544** (C, Low; astra F1): after a tenant-lock lease lapse, an old-generation run's `SetVisionSettings`
    (no generation check) can overwrite the record a bump cleared. One lapse heals itself; a lasting wedge needs two.
    **It is binding on the U9 design**, and the fix is a new guard whose writer list is reviewed first.
- **Recorded on close:** the PLAN §7 "U7 design amendment" (C3-C7), the U7 register entries (RC-534..544, done),
  and the `u7_design.md` W4 row and R5 corrected per astra F2.

## Next (lab)

1. **Operator decision, still open: relay to prod.** RC-535, RC-534's rename half and RC-543 are prod gaps. RC-543
   now covers the same-method PATCH as well. Do not relay without the operator's OK.
2. **Binding on the next touch of the register.** Neither item blocks U7.
   - RC-541 and RC-542 say "No such writer was enumerated; none is known", but no search was run. Change it to "not
     searched", or run the enumeration of writers that skip `UpdateDatasetReq`.
   - RC-544's `clientFoundRows` clause is unchecked against the lab DSN. Check it or mark it unchecked.
3. 07c items 3-5: U8, U9 (its design must take up RC-544 and R4's lock survey), U10, then U12 → U11b → U11. The
   open Go questions are listed there. 07c item 4's stale `DropDatasetVision` wording waits for U12.

## Facts learned this session

- **Two `codex-code-reviewer` agents run in parallel share one scratch `codex.out`.** The astra Codex thread also
  answered the sol brief in a second turn. When running reviewers in parallel, name a session-unique output file in
  each brief.
- **A reviewer's "probe" can re-declare an annotation instead of running the model.** To get a real
  `UpdateDatasetReq` run, start a throwaway `ragflow-go-lab-app:local` container with `--volumes-from
  ragflow-go-app-api-1 --user 0:1000 --network none --entrypoint /lab-python/bin/python`, with the worktree vendor
  mounted read-only at `/vendor`. Include a control case: the body also needs `dataset_id`.
- **`SetVisionSettings` already reads `RowsAffected == 0` as "no fork profile"**, so a generation-conditional write
  needs its own read.
