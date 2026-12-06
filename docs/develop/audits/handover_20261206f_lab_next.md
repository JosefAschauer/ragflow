# Lab handover 2026-12-06f → next lab session

This handover supersedes `handover_20261206e_lab_next.md`; the open items of 06e and 06d carry forward unless they
are settled below.

## Done this session

### P-RC267 U4 (boundary) closed on `prc267/go` (worktree `/home/jo/rf/ragflow_go-prc267`)

- **Commits:**
  - `07c7402df`: the builder enumeration.
  - `05d0c7f67`: the slots.
  - `d1d3c624f` and `aa76c0d8a`: the record and mutants.
  - `75318b0d5`: the sol r1 fixes.
  - `009dd17a9`: the review close and lead rulings.
  - `b254a7e9f`: the design §1.4 correction.
  - Nothing is pushed or deployed.
- **Record:** `docs/develop/audits/prc267_go_plan_20261205/u4_implementation.md`. §8 holds the rulings and §7 the
  gaps. The enumeration is `u4_builder_enum.md` (lead decisions O1-O11 in `u4_implementation.md` §6). The review
  is `u4_diff_sol_r1.md`: r1 SHIP WITH FIXES, r2 SHIP, cap reached.
- **Evidence:**
  - Go unit set: 168 ok.
  - All-tags compile: only RC-497.
  - LLD 20 build in `build-u2adm/bin-prc267`.
  - Sidecar suite, 47 modules, compared test id by test id with the §1.4 trial baseline: 6 modules turned green. Plan
    is down to its 2 class-(b) ids and query to 1 (RC-464, ruled class (b)). The other 7 red modules fail
    byte-identical id sets.
  - Mutants: 17 Go and 30 sidecar, all killed.
- **Binding on later units:**
  - **U5:** select `k.vision_generation` in `DBStore.knowledgebases` and the chat path. Then re-record
    `probe_frames.json` and the route golden at N≠0 (O3). Until then live frames carry 0.
  - **U12:** `w2a_step0.go_rows` reads the column, so it needs the U1 `--migrate` (O7).
  - **Recorded gap (O8):** `q1e_driver.py:1393`, `q1e_data_gates.py:295` and `f_h_acceptance.py:212` spell the g0
    vision name by string format.
  - **U0:** re-baselines the class-(b) ids, including the RC-464 query cell.
- The trial vendor in the worktree is still **uncommitted on purpose** (`vision_sidecar/manifest.json`,
  `vision_sidecar/vendor/**`). Never stage it.

### RC-417 fixed in prod; R1 unblocked (register `49551ac9f`, main checkout)

- **Relayed by the prod session and checked read-only:**
  - The fix is `cbc680fa2` (invariant 316). `8188b2d27` changes only the `landscape.py` docstring.
  - Both are on prod main (`feat/artifact-enrichment-p1`) at **`de13f98db`**, which has the pin `55f918263` as an
    ancestor. Live in `ragflow_test` since 10:55Z.
  - Pin files at `de13f98db`: `test/unit_test/rag/utils/test_sideways_detector_inv316.py`,
    `test/unit_test/rag/svr/test_backfill_turned_at_parse_inv316.py` and the fixture
    `test/unit_test/rag/utils/fixtures/rc408_wraps.pdf`.
  - The prod full main-tree gate on `de13f98db` was still running; prod reports only a failure.
- **Register:**
  - The RC-417 entry reads: Prod FIXED and live; Lab open, R1 vendors from `de13f98db`.
  - Prod's note on the broken gate block 209 is under RC-442. The fix is `0508fbf76`, merged into main through
    `9f3e98352`. The lead traced that attribution and asked prod to correct it if wrong.

## Next (lab)

1. **R1 re-vendor from prod `de13f98db`** (`audits/revendor_enum_20261205/ENUMERATION.md` §R1; plan and dry run
   reviewed).
   - **New since the enumeration:** `cbc680fa2` also changes `scripts/backfill_vision_frames.py`, which is in the lab
     manifest. R1 carries it as well as `page_orientation.py` and `landscape.py`. §R1 names only the latter two.
     Re-run the dry run at `de13f98db` before applying, because the delta has moved since `dryrun_r1min.json`.
   - **Fixture route:** §R1 option (i), lab testdata; no `vendor_tool.py` change. The lead proposed it to the
     operator, who has not answered; it stands unless the operator decides otherwise.
   - **Settle before tests** (open in §R1): whether `harness/oracle_run.py:94` and Go's chunk handoff
     (`forkrun/runner.go:980`) depend on chunk order (RC-410), and whether a Go twin of the RC-389/393/394 media
     context exists.
   - **Branch:** not settled in this session. Read the enumeration's and PLAN §3's U0/R1 text for where R1's vendor
     commit lands. It is not `prc267/go`, which is rebased onto U0 afterwards. `vision_sidecar` in the main checkout is bind-mounted live: check 0 RUNNING ingestion tasks
     before touching it, and recreate api/ingestor/admin on a manifest change (memory
     `feedback_vendor_change_needs_recreate`).
2. **U0** (the R2 `--all` pass). Its exit check re-verifies the P-RC267 slot rows (PLAN §1, design §2) against
   `de13f98db`, well past the plan pin. A changed row sends the plan back to review.
3. **Rebase `prc267/go` onto U0.** Rebuild the trial from the new manifest (design §1.1) or drop it when U0 carries
   the step-4 files. Re-run §6 of the U4 design on the rebased branch.
4. **U5-U10** as in PLAN §3, then U12 → U11b → U11.
5. **Carried over:** RC-511, the RC-507 remainder (`purge.go:78-150`), the optional trace of the single-document
   delete routes, and the "Unchanged" list of handover 06d.

## Facts and caveats

- **Baselines:** this session's scratchpad holds `suite_base/`, `suite_trialp/`, `suite_u4/` and `run_suite.sh`
  (`/tmp/claude-1000/s/126315575755/scratchpad/`). The scratchpad may be cleared; the runner's command is in the
  U4 record.
- **Go runs from the worktree:** `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm
  LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision timeout 5400 flock
  /home/jo/rf/ragflow-go-lab/build-u2adm/.unit.lock bash docker/go-lab-test.sh <pkgs>`, after `mkdir -p .cache`.
- **Pyright** with the lab config needs `.runtime` reachable from the worktree. A temporary symlink to the main
  checkout's works; remove it afterwards.
- The foreign 4-line `AGENTS.md` change is still unstaged in the main checkout. Never stage it.
