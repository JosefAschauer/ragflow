# Sidecar re-vendor 2026-11-28: unit plan (RC-127, RC-265, RC-131, RC-284, RC-269, R-10)

Handover `handover_20261128a_lab_next.md` item 1. Worktree `/home/jo/rf/ragflow_go-vendor1128`, branch
`lab/vendor-1128` from `628736c01`. Fork source: `/home/jo/rf/ragflow_p1` at `317a1ee02` (read-only, `git show` only).
Status: r1 after sol r1 REVISE (file `scratchpad/vendor1128_plan_sol_r1.md` of session 54838137): F1 (C depends on
A), F2-F6 (unit C redesigned per consumer), F7-F9 (unit B) applied; all nine verified against code/fork first.
Units A, B, C remain; C now depends on A.

## Hard facts (verified 2026-11-28 in this session)

- **Audit** (`vendor_tool.py audit --source ragflow_p1`, commit `317a1ee02`, base `22bb64331`): 53 files ahead, 31
  new, 0 removed; lab changes: `dataset_api_service.py`, `pdf_parser.py`, `cv_model.py`, `task_executor.py`,
  `vision_rag.py` "fork moved", 10 "unported". This plan moves only the files named below; the rest stays at its
  recorded commit (named-file updates, `source_head` unchanged).
- **Per-file fork history** since each vendored commit (`git log <commit>..317a1ee02 -- <path>`):
  - `vision_pipeline.py` (@`1a9bd5660`): `32e0cbfe3` (RC-127 keyed merge, line-anchored header) and `fc9848db9`
    (R-10: `known_symbol_domains(values, lexicon=None)`, default reads `get_symbol_lexicon()` as before, so it needs no
    other new file).
  - `dialog_service.py` (@`8985087cc`): `32e0cbfe3` only (RC-127 fallback keyed, RC-265 sink context).
  - `think_log.py` (@base): `32e0cbfe3` only (RC-265: `context_with_think_log_sink`, token API removed).
  - `chunk_feedback_service.py` (@base): `d2cc87e96` only (RC-131).
  - `redis_conn.py` (@base): `b92b6e154` only (RC-284 `thread_local=False`).
  - `symbol_lexicon.py` (@`20f1a44f6`), `coverage_api.py` (@`1a9bd5660`): `fc9848db9` only (R-10).
  - `vision_rag.py` (lab change RC-247 on base): `7639b5cf2` (ported), `c4ac83413` (held, L74), `b92b6e154`
    (+`VISION_DATASET_DEFAULTED_KEYS`, 6 lines, no other hunk).
  - `task_executor.py` (lab change RC-49 on base): `b92b6e154` only (+import, +9 lines in
    `_effective_vision_parser_config`).
  - `pdf_parser.py` (lab change RC-128 on base): `11db0f569` (RC-285).
- **Probe update** (worktree, uncommitted): `update --commit 317a1ee02 --path` the five A files: verified true,
  closure `introduced: []`, `new: []` (pins not yet added), 199 `tests_required` (list kept with the unit record).
- **Lab-owned callers of changed fork names** (grep of `vision_sidecar/` minus `vendor/`, `internal/`, `spikes/`):
  - `_merge_grounded_parts`, think-log sink API, `known_symbol_domains`, `_allocate_deltas_relevance`: none.
  - `_iter_symbol_map_paths`: `canonical_probe.read_symbol_maps:68` and `harness/probe_harness.py:366` iterate its
    return value. At `fc9848db9` it returns `(paths, errors)`: vendoring `symbol_lexicon.py` without unit C breaks the
    probe worker's start (`ProbeWorker.__init__:150`). So `symbol_lexicon.py` belongs to unit C, not A.
  - `RedisDistributedLock`: the sidecar replaces it in both lab users (`canonical_enrich.py:891` patches
    `task_handler.RedisDistributedLock`, `canonical_vg.py:383` patches `redis_conn.RedisDistributedLock`). RC-284
    reach in the lab: none; vendored for parity.
- **RC-269 overlay sites.** `canonical_plan.effective_vision_config` (`:316`, used by `vision_admission:349`;
  pinned equal to the vendored `_effective_vision_parser_config` by `test_effective_config_equals_the_forks:770`;
  `test_effective_config_takes_the_datasets_ingest_keys:786`). `canonical_index.py:438` and `canonical_enrich.py:337`
  call the vendored `_effective_vision_parser_config` directly. Go: no ingest code reads `vision_search_stages` or
  `vision_use_toolkit` (`internal/` grep: only `forksettings` key tables and `VisionSearchStages`, a dataset read);
  `forkrun.PlanConfigs` already sends the profile's `parser_config` as `kb_parser_config` on every task (RC-247 plan
  hard facts). Go's null refusal `visionRunKeys` (`fork_vision_settings.go:98`) covers four other keys; the two
  RC-269 keys are not in it and need no Go change once the overlay mirrors the dataset.
- **Golden digests.** `testdata/plan_enrichment_golden.json` pins `vision_rag.py`'s sha256 (`test_canonical_plan`);
  `testdata/embedding_check_golden.json` pins `dataset_api_service.py` (not touched here).
  `test_canonical_probe.py:222` pins the digest of the vendored `coverage_api._available_symbol_maps` and the copy's
  statements (`fork_eval_copy.py`).
- **R-10 in Go.** The probe worker reads the maps once at start (`ProbeWorker.__init__`: `available`, `maps`); Go
  caches the `symbol_maps` answer (`route.SymbolMapsCache`). Consumers: R2 `StartCoverage` (`handler/fork_eval.go:251`,
  an `Await` error answers `refuseNotReady`), Auto `selectAutoMap` (`:290`, `Detect` read error → `ReadFailure`,
  transient), R3 `GetCoverage`/`autoCoverageMap`, the job gate (`forkeval/jobs/runner.go:475`, error → not ready with
  the lab code). Today a failed listing reads as an empty `available` and empty `known_domains`, so Auto answers the
  zero-candidate reason: R-10 reaches the lab (register).
- **Not in this plan:** RC-285 (`pdf_parser.py`): the lab is not affected (register 2026-11-28) and the fork patch
  targets the old `__ocr` loop the RC-128 lab change replaced; porting would newly drop the encoded space after Han.
  It goes with RC-329 (Go split gap) as its own design. RC-261 (`dataset_api_service.py` nav lease): no lab reach (Go
  owns the nav delete). The other 40+ ahead files (prod batches 1-2) stay for a later whole-tree update.

## Impact checked

`codegraph impact effective_vision_config`: `vision_admission`, `admission`, two tests. `read_symbol_maps`:
`ProbeWorker.__init__`, `test_w12_w13_coverage_plan_and_symbol_maps`. Vendored-file callers are the fork's own; the
closure check covers static names. Go symbols touched only in unit C (see there; impact to be run on
`selectAutoMap`, `StartCoverage`, `SymbolMapsCache.Get` before editing).

## Units

Units A, B, C are independent (no unit reads another's output) and run in parallel in this one worktree on disjoint
files, except `manifest.json` and `test_vendor.py`, which are regenerated/edited once, in order A → B → C, by the main
agent. One merge, one deploy.

### A — re-vendor five files with their pins (RC-127, RC-265, RC-131, RC-284)
- Input: fork `317a1ee02`. Output: vendored bytes, manifest entries, `test_vendor.py` records.
- `update --commit 317a1ee02 --path` `api/db/services/vision_pipeline.py`, `api/db/services/dialog_service.py`,
  `rag/advanced_rag/think_log.py`, `api/db/services/chunk_feedback_service.py`, `rag/utils/redis_conn.py`, and the
  pins: `test/unit_test/api/db/services/test_evidence_header_anchor_rc127.py`,
  `test/unit_test/rag/advanced_rag/test_rc265_think_log_sink_context.py`,
  `test/unit_test/api/db/services/test_chunk_feedback_unscored_rc131.py`,
  `test/unit_test/rag/utils/test_rc284_lock_token_threads.py` (imports `redis_conn` only),
  `test/unit_test/api/db/services/test_dialog_service_rag_agent_messages.py` (ahead, `32e0cbfe3`).
- `vision_pipeline.py` carries `fc9848db9`'s `lexicon=None` parameter (backward compatible). Recorded, accepted.
- **Widened during implementation (forktest r2, 2026-11-28):** RC-284's `redis_conn.py` made the vendored
  `test_lock_lease.py` (at `395392803`) fail: its `_Lock` stub takes no `thread_local` (`b92b6e154` changes the
  stub). The fork blob of that test also carries `32e0cbfe3`'s RC-263/264 lease cases, and design pin 18
  (`test_vendor.py`: no lab change on an entry past the base) rules out a hunk-only lab change. So the GraphRAG lease
  chain moves to `317a1ee02` as plain entries, closure clean: `rag/graphrag/general/index.py` (`32e0cbfe3`),
  `rag/graphrag/utils.py` (`32e0cbfe3`, `71044b47b` RC-259 soft sites), `common/misc_utils.py` (`32e0cbfe3`, purely
  additive `gather_settled`), the test, and the fork pins `test_rc259_gather_settled.py`,
  `test_rc259_soft_sites_graphrag.py`. Lab reach none (no sidecar entrypoint builds GraphRAG; register RC-263/264).
  Not taken: `test_rc259_store_ops_settle.py`, which pins RC-259 sites in `agent_api.py`, `canvas.py`,
  `chat_model.py` and `chunk_post_processor.py` (files ahead with other commits); RC-259 stays partial in the lab.
  `tests_required` grows by 81 files (forktest r3 over the union).
- `test_vendor.py`: a `VENDOR1128_COMMIT` record, `PER_FILE_COMMITS` rows.
- Tests: forktest over `tests_required` (files importing `api.apps` one by one with `--lab-services`, RC-142
  exclusions recorded as in RC-247); the four new pins must collect > 0 and pass.
- Failure state: a refused update or a red pin → nothing committed from A; B and C continue; A is redone alone.

### B — RC-269 dataset-defaulted keys mirror the dataset at ingest
- `vision_rag.py`: apply `b92b6e154`'s hunk onto the lab bytes (`VISION_DATASET_DEFAULTED_KEYS`); re-record the lab
  change (reason names RC-247 and RC-269, the `c4ac83413` hold unchanged). Move both goldens that pin its digest:
  `plan_enrichment_golden.json` and `fork_settings_golden.json` (`header.sources`, sol F8); regenerate each and
  confirm only the digest moved.
- `task_executor.py`: apply `b92b6e154`'s two hunks onto the lab bytes; re-record the RC-49 lab change with RC-269
  added.
- `canonical_plan.effective_vision_config`: mirror the fork exactly: for a key in `VISION_DATASET_DEFAULTED_KEYS`
  with a non-empty dataset config and a dataset value of None or absent, pop the document's key, and set None iff the
  dataset has the key (stored None). A dataset with a value: unchanged (dataset wins). Empty/absent dataset config:
  the document's config (unchanged). The set is read from the vendored `vision_rag` module (sol F9), as `vision_keys`
  is, never a local copy. The equality pin `:770` then holds against the re-vendored executor.
- Pins (one per cell, both functions, via the existing equality test plus explicit cells): {dataset non-empty,
  key absent} × {doc has value, doc lacks} → absent; {dataset non-empty, key None} × {doc has value, doc lacks} → None
  (sol F7: `vision_use_toolkit` None reads False, absent reads True);
  {dataset value} → dataset value; {dataset config empty} → doc value; a key outside the set (e.g. threshold None)
  keeps the old rule (doc value). Plus the vendored `test_rc269_dataset_defaulted_keys.py` (new, by `--path`, if it
  collects without `api.apps`; otherwise recorded under RC-142).
- Mutants: the pop removed; the None mirror removed; None set only when the document has the key; the `kb_parser_config` truthiness guard dropped; the set
  widened to all vision keys. Each must fail a pin.
- No Go change (hard facts). Lab data: no vision dataset lacks the two keys (RC-247 hard facts); recheck with one
  SELECT on `fork_dataset_profile` before the deploy and record it.
- Failure state: a red pin → B is dropped from this merge (A and C unaffected); register stays open.

### C — R-10 failed symbol-map listing is a read failure, not "no map" (depends on A, r1 redesign)
- **Depends on A** (sol r1 F1): the fork's `coverage_api.py` at `fc9848db9` calls `known_symbol_domains(x, lexicon)`,
  which A's `vision_pipeline.py` provides. A red A drops C too.
- **Fork answers on a failed listing** (`coverage_api.py` at `317a1ee02`), two independent failures:
  the coverage-directory listing (`_available_symbol_maps` raises; re-listed per request) and the lexicon's
  `listing_errors` (loaded once per process).

  | Consumer | coverage listing raises | lexicon `listing_errors` only |
  |---|---|---|
  | Auto R2 (`_resolve_auto`) | 102 `READ_FAILURE` | 102 `READ_FAILURE` (`_classify_auto`) |
  | Auto R3 | 0 `{status none, auto_error READ_FAILURE, auto_ready false}` | same |
  | Explicit R2 | 100 `_read_error(exc)` | unaffected |
  | `GET /symbol_maps` | `server_error_response` | unaffected (lists coverage dirs only) |
  | Evaluation jobs | not listed | unaffected (domains of the maps that loaded) |

- Vendor `rag/utils/symbol_lexicon.py`, `api/apps/restful_apis/coverage_api.py`,
  `test/unit_test/rag/utils/test_symbol_map_listing_r10.py`, and the tracked
  `test/unit_test/api/apps/restful_apis/test_coverage_rc233_237.py` (sol F6: it stubs the one-argument
  `known_symbol_domains`; `fc9848db9` updates it). Both route tests import `api.apps` → forktest `--lab-services`
  one by one, or recorded under RC-142.
- `fork_eval_copy.py`: copy `_configured_symbol_map_dirs`, `_symbol_map_dirs`, `_available_symbol_maps` statement
  for statement at `fc9848db9` (namespace gains `list_symbol_map_files`); move the digest pins in
  `test_canonical_probe.py:222`.
- **Wire** (the `symbol_maps` answer, one golden case per shape in `testdata/probe_compute_goldens.json` /
  `probe_frames.json`, decoded on both sides): two new fields, `available_error` (`repr` of the exception
  `_available_symbol_maps` raised at the worker's start, else null; `available` is `[]` then) and `listing_errors`
  (the lexicon's list, `[]` when none). The answer stays a success: Go's `SymbolMapsCache` caches it per worker
  generation as today, so `Await` and `Cached` deliver it to R2 and R3 (sol F2: an error frame never reaches them).
  `coverage_plan` with `available_error` set answers the existing unknown-map shape (no name resolves).
  `canonical_probe.read_symbol_maps` and `harness/probe_harness.py:366` unpack `(paths, errors)`.
- **Kept divergence (recorded in the rebase prompt):** the fork re-lists the coverage directories per request; the
  lab worker lists once at start (its admitted reads are fixed for its life, `ProbeWorker` docstring), so a listing
  that fails or recovers takes effect at the probe worker's next start (new generation). Pin the recovery: a new
  generation's clean answer replaces the cached failing one.
- **Go** (`route.SymbolMaps` gains `AvailableError *string`, `ListingErrors []string`):
  - `selectAutoMap`: either field set → `symbols.ReadFailure`, transient true (R2 → 102; R3 → `auto_ready false`
    through `autoCoverageMap`).
  - `StartCoverage` explicit map: `AvailableError` set → code 100 with the fork's `_read_error` text shape (find the
    Go helper the RC-237 read errors use); `ListingErrors` alone ignored.
  - Evaluation and the job gate: unchanged (sol F4: evaluation runs with the loaded maps' domains, as the fork).
  - `GET /symbol_maps` (`handler/symbol_maps.go`, sol F5): port `fc9848db9`'s listing: configured entries listed, not
    `Stat`-probed; a missing built-in directory contributes nothing; a missing/unreadable configured directory or a
    symlink loop → the fork's `server_error_response` shape (the Go helper the other fork routes use); a configured
    map file is skipped.
- Pins (one per cell): Python `read_symbol_maps` — all ok (answer unchanged + empty fields), unreadable default dir
  (lexicon error), configured path missing, configured symlink loop, configured file (lexicon accepts, coverage
  skips), coverage-only failure. Go — Auto R2 and Auto R3 on each field alone; explicit R2 on `available_error`
  (100) and on `listing_errors` alone (proceeds); evaluation job under `listing_errors` reaches retrieval; recovery on
  a new generation; `/symbol_maps` list cells (built-in missing ok, configured missing → error, configured unreadable
  → error, configured file skipped). Mutants: error swallowed to empty lists; Go ignores `listing_errors`; explicit R2
  refused on `listing_errors`; `/symbol_maps` back to `Stat` probing.
- Failure state: red → C dropped from this merge; `symbol_lexicon.py`, `coverage_api.py` stay at their commits.

## Verification

`vendor_tool.py verify` + `provenance --source ragflow_p1`; host pytest `test_vendor.py test_canonical_plan.py
test_canonical_probe.py test_fork_settings_golden.py` (named files only); `pyright --project vision_sidecar/pyrightconfig.lab.json`; forktest over
the union of `tests_required` (RC-142 handling); `bash build.sh --test ./internal/handler/... ./internal/forkquery/route/...
./internal/forkeval/... ./internal/forksettings/... ./internal/service/dataset/... ./internal/visioncanonical/...` through `docker/go-lab-test.sh` (GO_LAB_BUILD build-u2adm, flock); the sidecar lab-runtime
suite (`run_sidecar_g.sh`, ~50 min); build `bin-vendor1128`, `--help` per mode.

## Deploy (one step)

Preflight: no RUNNING ingestion task, the enrichment `task` rows counted. Back up the binary, merge, write and rename
the new binary (C changes Go), recreate api/ingestor/admin (manifest change). Checks: manifest + binary digests in
each container, `vendor_tool.py verify` in api, retrieval smoke on the test datasets, one stub answer turn (RC-127
merge path runs), a vision smoke on `seam-mixed.pdf` (B: overlay), R2 Auto on a dataset with maps answers as before;
logs clean of `byte drift|traceback|panic`. Rollback: restore binary, revert merge, recreate.

## Records

Register lab lines for RC-127, RC-265, RC-131 (vendored half), RC-284, RC-269, R-10, RC-285 (deferred, reason);
`go_lab_rebase_prompt.md` lines for the new lab changes (B) and the C wire answer; ledger checkpoint.

## Review route

Plan: codex-code-reviewer `TIER: regular` (sol). Diffs: sol for A and B; one astra pass on C's Go + wire diff
(cross-boundary contract). Two rounds at most.
