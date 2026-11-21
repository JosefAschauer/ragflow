# RC-233 lab implementation and deploy (2026-11-21)

The design (`design.md`, r2) was approved as designed by the operator on 2026-11-21 (prod message).

## Change

- Commit `f1cf072c8` on `lab/rc233-auto-view`, merged as `cb322b026` into `spike/go-qdrant-rc1`.
- Go:
  - `SymbolMapsCache.Cached()` is the old `current()`, now exported.
  - `RefreshAsync()` is new. It is single-flight. It runs on `Lifetime` (the probe's lifetime context, which is
    cancelled in `stop()` before `probe.pool.Stop()`), is bounded by `RefreshBudget = sidecar.Probe.StartupBudget`,
    and clears its in-flight flag on every exit.
  - R3 with no map goes through `autoCoverageMap` and returns the design's five answers. It never calls `Get`.
  - R2 shares `selectAutoMap`.
- Web:
  - The Auto label comes from the Auto read itself.
  - There is one polling observer per key.
  - A start invalidates the dataset prefix.
  - Switching back to Auto refetches.
  - `auto_error` replaces the empty state.
- Added pin cell **G6d** (not in the design table): after a failed refresh, the next miss starts a new refresh.

## Verification

- Go: `docker/go-lab-test.sh -race` with `GO_LAB_BUILD=build-u2adm`:
  - `ok` for `forkquery/route`, `handler` and `server/api`.
  - The design's mutants m1-m12 plus G6d all fail their pins (implementer run).
  - After the review fixes, m6, m6d, m9 and the new m13 (G4 answers the zero reason) were re-run, and each failed its
    pin.
- Web (implementer run): full Jest 231 suites / 1793 tests; 12 mutants killed; oxfmt clean; tsc 61 → 61.
  - After the review fixes: corpus-gaps 21/21, and the F5 mutant (a hidden Auto polls on `auto_ready:false`) failed
    W6.
- Review:
  - sol: SHIP WITH FIXES. F2-F5 were applied (all test-only). F1 went to the RC-237 (b) register text.
  - astra, narrowly on `RefreshAsync`: SHIP WITH FIXES. Both findings were test-only (G6d race, a 200 ms negative
    window) and were applied. No production defect was found.
  - The test-only delta was not re-reviewed.
  - Reports: `review_impl_sol.md` and `review_impl_astra.md`.

## Deploy

- Preflight: 0 active ingestion tasks. The `task` rows are only the 3 idle `visual_graph_due` markers.
- Binary:
  - sha256 `4a5988eab10f8a2d`, built from `cb322b026` with `build.sh --go` (root `build-u2adm`, LLD 20.1.8).
  - `--api`, `--ingestor` and `--admin --help` print usage inside `ragflow-go-lab-app:local`. The host glibc is too
    old to run them.
- Install:
  - The previous binary was backed up as `backups/ragflow_server.pre-rc233-20261121T194612` (`81d4eca3`).
  - The new one was written and renamed into `build/bin`.
  - api, ingestor and admin were recreated at 19:46:14Z (`--no-deps --pull never --force-recreate`). All three run
    `4a5988ea` with 0 restarts.
- Web:
  - `vite build --mode production` with a temporary `deps-dd5208c0` link, output `web/dist-cb322b026`.
  - `current` → `dist-cb322b026` (rollback `dist-7a704da19`); `ragflow-go-web-web-1` was recreated.
  - Checks: `/` 200, version 200, missing assets under `/chunk/` and `/assets/` 404. The served chunk carries
    `auto_ready`; the previous dist has none. The web log has 0 error lines.
- Rollback:
  - Go: restore the backup into `build/bin` (write and rename), then recreate the three services.
  - Web: `current` → `dist-7a704da19`, then recreate the web service.

## Live smoke (`smoke/smoke_rc233.py`, `smoke/smoke_out.txt`, screenshots)

- **The design's form, `throwaway` mode (`smoke/throwaway/smoke_out.txt`, screenshots): 11/11 PASS.**
  - Setup: a new dataset with music's embedding model and `parser_config.symbol_domain = astrology`, stored in
    `fork_parser_config`.
  - The Auto read before any run answers `{status:none, symbol_map:astrology}`.
  - A second client's named `chemistry` start runs.
  - The Auto read then stays on `astrology`.
  - The named read shows chemistry running.
  - The page reads "Auto (astrology)". With chemistry selected it shows the chemistry run, and the label is
    unchanged.
  - The dataset was deleted afterwards.
  - An earlier throwaway attempt failed at setup for two reasons on the smoke's side:
    - it sent back the upstream config, whose component-scoped keys are refused;
    - its dataset had no embedding model.
  - That led to the withdrawn RC-238.
- **`music` mode** (run first; `smoke/smoke_out.txt`, screenshots) uses the lab account's music dataset, whose Auto
  map is `music`. It wrote one `chemistry` coverage run for the lab account.
- Read-only probe (`smoke/probe_auto.py`): the Auto read resolves music → `music` and TCM → `tcm`, and Psychology →
  `auto_error` (unresolved, no `auto_ready`).
- Result: 9/9 PASS.
  - The Auto read before any run answers `{status:none, symbol_map:music}`.
  - A second client's named `chemistry` start runs.
  - The Auto read then stays `{status:none, symbol_map:music}`. The old code would have answered the chemistry run.
  - The named read shows chemistry running. It later finished `done` 32/32 with 0 failed queries.
  - The page's Auto option reads "Auto (music)" with music's empty state. With chemistry selected it shows the
    chemistry run, and the Auto label is unchanged.
- Post-deploy checks:
  - Retrieval smoke 3/3, 30 chunks each (`deploy/retrieval_smoke.txt`).
  - Log scan since 19:46:14Z: api 136, ingestor 53 and admin 42 lines; 0 byte drift, tracebacks or panics; 0 error
    lines.

## Not verified

- No pin covers the wiring of `Lifetime` and `RefreshBudget`, nor the cancel-before-`Stop` order. Only the build and
  the live run cover them.
- A cache miss (`auto_ready:false`) was not observed live: the probe cache was warm.
