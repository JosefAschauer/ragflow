# Lab handover 2026-12-06h → next lab session

This handover supersedes `handover_20261206g_lab_next.md`. Every open item of 06g carries forward except item 1,
which is now done.

## Done this session

### RC-389 T1 oracle re-run on the deployed lab: PASS

- **Record:** `docs/develop/audits/r1_revendor_20261206/t1_rerun/README.md`. The design is `DESIGN.md`. The sol
  reviews are `review_sol_design_r1.md` (design) and `review_sol_record_r1.md` (record). Both said SHIP WITH FIXES,
  and every fix is applied.
- **Commits** on `spike/go-qdrant-rc1`: `0c27fbe6c` (record, register), `65d294a3a` (review fixes), then the
  ledger, the window fixes and this handover. Nothing is pushed.
- **Result:**
  - The beta figure is now `[[2, 104, 520, 181, 420]]`. Its prompt carries the page-2 section, and its request
    sends the beta chart. Before the fix it was on page 1 with alpha context and a near-black crop.
  - The lab equals the oracle on O1-O3: 3/3 points, 9/9 vectors, equal per-caption chunks and equal request
    multisets.
  - O4 fails in 70 s with the same message as on 12-02.
  - o1s, o2s and o3s bite.
  - RC-477: no fire.
- **Register:**
  - RC-389: lab result recorded.
  - RC-477: the R1 fixture trigger is spent.
  - RC-478: a detector-level 216/648 split on the turned T1 pages. No parse path reaches it, so the class is
    unchanged. The line citations are corrected.
  - R1 §6 and the ledger are updated.
- **Prod relay:** RC-389 confirmation and the RC-478 observation went to "Ragflow Prod fixes". Delivery reached
  its inbox; it is not yet confirmed read. Do not record it as acknowledged.

## Next (lab)

1. **U0** (the R2 `--all` pass), from the R1 manifest.
   - Its exit check re-verifies the P-RC267 slot rows against `de13f98db`.
   - R2 carries `scripts/backfill_vision_frames.py` with `test_backfill_turned_at_parse_inv316.py`.
2. **Rebase `prc267/go` onto U0**, then re-run §6 of the U4 design. Never stage the trial vendor in that worktree.
3. **U5-U10**, then U12 → U11b → U11 (bindings from 06f).
4. **Carried over:**
   - RC-511.
   - The RC-507 remainder (`purge.go:78-150`).
   - The optional delete-route trace.
   - The 06d "Unchanged" list.

## Facts and caveats

- **T1 stub keys.** At `image_context_size` 32, the post-fix beta context loses its leading `BETAMARK.`. Key the
  stub on `alpha section` / `beta section`. The 12-02 `oracle_t1/README.md` still documents the old keys.
- **T1 compare `ok:false` is expected for this tenant.**
  - The lab has an empty `ragflow_doc_meta_108f…` collection, created 2026-12-04.
  - The lab objects are not read, because there is no MinIO credential read.
  - Judge by text points, vectors and per-caption chunks (`scripts/analyze.py`).
- **T1 rerun inputs.**
  - The throwaway user's password exists only in the old scratchpad
    `/tmp/claude-1000/-home-jo-rf-ragflow-go/b53be991-fd56-429b-9c47-573cf0cd3725/scratchpad/t1sec/t1-password`,
    which may be cleared. Without it, a re-run needs the admin API.
  - The runner scripts are in `t1_rerun/scripts/` (`runcase.sh` = defaults → lab → oracle → compare). Their `S`
    points to this session's scratchpad; repoint it.
- **Lab state after the run:**
  - The tenant `108f…` has no datasets, models or defaults.
  - The user and its two empty collections remain.
  - Open `task` rows: 31 `artifact_enrichment` and 3 `visual_graph_due`, as before.
- The foreign 4-line `AGENTS.md` change is still unstaged in the main checkout. Never stage it.
- **Fork datasets list no chunks.** Read chunks back through `POST /retrieval` (06g).
