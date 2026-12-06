# Lab handover 2026-12-06g → next lab session

This handover supersedes `handover_20261206f_lab_next.md`. The open items of 06f, 06e and 06d carry forward unless
they are settled below.

## Done this session

### R1 re-vendor from prod `de13f98db`: merged, deployed and smoked

- **Record:** `docs/develop/audits/r1_revendor_20261206/README.md`. §1 is the delta, §2 what was applied, §3
  evidence and mutants, §4 the before/after runs, §5 the register triggers and §6 the deploy.
- **Branch:** `r1/revendor` (worktree `/home/jo/rf/ragflow_go-r1`) was fast-forwarded into `spike/go-qdrant-rc1`:
  `787650f7f` → `69bbc96e3`. On top of it are the deploy record and register commit `9f053a4ec`, then this
  handover. Nothing is pushed. The worktree can be removed once nothing more is needed from it.
- **Scope:**
  - 22 paths at `de13f98db`, plus the RC-410 carry (`5166002f3` hunks on `task_executor.py` and `vision_rag.py`).
  - 5 new lab changes, among them the pins `test_rc410_chunk_order`, `test_rc344_geometric_word_space` and
    `test_text_layer_space_rc129c1`.
  - The new lab module `vision_sidecar/test_rc417_sideways_detector.py`, whose fixture is in `testdata/rc417/`.
- **Moved to R2:** `scripts/backfill_vision_frames.py` does not travel with R1, contrary to what 06f said. Its lab
  entry predates RC-267 step 4.
- **Review:** sol r1 found one Low finding (the docstring on the 648 dpi retry). It is fixed. Record:
  `review_sol_r1.md`.
- **Evidence:**
  - `vendor_tool.py verify` passes (1393 files).
  - Mutants M1-M5 are all killed.
  - The Go golden packages are ok.
  - Comparing failure ids before and after R1 gives one new failure only: the vendored inv316 P1 cell. Its fixture is
    not vendorable, so this is by design.
  - The sidecar suite runs 48 modules and only `test_q1e_window` fails, with the same 19 ids as before (it needs
    docker inside the container).
- **Deploy (14:46Z):**
  - Preflight was clean: 0 active ingestion tasks, and only the 3 idle `visual_graph_due` markers.
  - api, ingestor and admin were recreated. The in-container md5s equal the repo.
  - Smoke: 12/12. The 3 retrievals pass. A fork-profile parse of `rc408_wraps.pdf` keeps all three paragraphs.
  - The logs are clean.
- **Register (`9f053a4ec`):**
  - RC-417, RC-389 and RC-410 are FIXED for the lab and deployed.
  - Notes were added on RC-302 (the garbled test now passes alone), RC-414 (its reach is now live), RC-419 (the `。`
    is kept but lands at the wrap), RC-420/421 (not seen in the lab after R1), RC-477 (no residual fire) and RC-478
    (the pin runs).
  - The RC-478 premise and the RC-419 observation were sent to the prod session. Prod confirmed RC-478 in its
    source (no prod action).
  - Prod relayed RC-521 (a fork test-only failure: `test_doc_sdk_routes_unit.py`, 10/15 alone), registered as lab
    D provisional (`e9d567b9f`). RC-472's merge and restart wait for the operator's OK on the prod side.

## Next (lab)

1. **RC-389 T1 oracle re-run on the deployed lab** (`audits/p_parsers_20261202/oracle_t1/`, O1-O4 plus the bite
   checks). It is deferred from R1 §6 and is the last R1 trigger. It costs nothing (chat stub), but it needs the
   fork oracle exports. Record the result in R1 §6, RC-389 and RC-477.
2. **U0** (the R2 `--all` pass). It now starts from the R1 manifest. Its exit check re-verifies the P-RC267 slot rows
   against `de13f98db`. R2 carries `scripts/backfill_vision_frames.py` together with
   `test_backfill_turned_at_parse_inv316.py`.
3. **Rebase `prc267/go` onto U0.** Re-run §6 of the U4 design afterwards. The trial vendor in that worktree is still
   uncommitted on purpose; never stage it.
4. **U5-U10** as in PLAN §3, then U12 → U11b → U11 (bindings from 06f: U5 `k.vision_generation`, U12 `--migrate`,
   O8 gap).
5. **Carried over:** RC-511, the RC-507 remainder (`purge.go:78-150`), the optional delete-route trace, and the
   "Unchanged" list of 06d.

## Facts and caveats

- **Fork datasets list no chunks.** `GET /datasets/{id}/documents/{doc}/chunks` answers 500 by contract. Read the
  chunks back with `POST /retrieval` and `document_ids` (see `r1_revendor_20261206/deploy/smoke.py`).
- **Test passes:** one forktest run that mixes `rag/` and `deepdoc/` files stubs the PDF parser (the RC-407 shape),
  so deepdoc files run in their own pass. The runner scripts are in `r1_revendor_20261206/scripts/`.
- **Baselines:** this session's scratchpad holds `suite_before/` and `suite_after/`
  (`/tmp/claude-1000/s/407834385707/scratchpad/`). It may be cleared; the numbers are in R1 §4.
- **Go runs from a worktree:** use the command of 06f; first `mkdir -p .cache internal/binding/cpp/cmake-build-release`
  and `touch deps/cl100k_base.tiktoken`.
- The foreign 4-line `AGENTS.md` change is still unstaged in the main checkout. Never stage it.
