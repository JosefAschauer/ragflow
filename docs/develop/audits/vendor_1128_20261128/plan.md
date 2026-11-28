# Sidecar re-vendor 2026-11-28: unit plan (RC-127, RC-265, RC-131, RC-284, RC-269, R-10)

Handover `handover_20261128a_lab_next.md` item 1. Worktree `/home/jo/rf/ragflow_go-vendor1128`, branch
`lab/vendor-1128` from `628736c01`. Fork source: `/home/jo/rf/ragflow_p1` at `317a1ee02` (read-only, `git show` only).
Status: r1 after sol r1 REVISE (file `scratchpad/vendor1128_plan_sol_r1.md` of session 54838137): F1 (C depends on
A), F2-F6 (unit C redesigned per consumer), F7-F9 (unit B) applied; all nine verified against code/fork first.
Units A, B, C remain; C now depends on A. r2: sol r2 on unit C SHIP WITH FIXES (`scratchpad/vendor1128_plan_sol_r2.md`),
R2-1..R2-4, R2-6, R2-7 applied; R2-5 decided by the operator (re-list per request); review cap reached. A and B
implemented on `lab/vendor-1128` (`d91850b50`); C on `lab/vendor-1128-c` (worktree `ragflow_go-vendor1128c`).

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
- **Operator decision (2026-11-28, sol r2 R2-5):** re-list per request, as the fork. The lexicon (map files,
  `known_domains`, `listing_errors`) stays loaded once per worker (the fork's `lru_cache`); the coverage-directory
  listing (`available`) is re-read per frame. This is a named exception to the worker's fixed-reads contract
  (`ProbeWorker` docstring updated).
- **Worker** (`canonical_probe.py`; sol R2-3): the start loads the lexicon once and takes `maps`, `known_domains` and
  `listing_errors` from that one lexicon object (`_iter_symbol_map_paths()` unpacked; `get_symbol_lexicon()` is the
  same cached object); it never calls `_available_symbol_maps` at start, so a failing directory cannot stop the
  worker. Each `symbol_maps` frame calls `_available_symbol_maps()` once: `available` = sorted names, or `[]` with
  `available_error` = `repr(exc)` when it raised. Each `coverage_plan` frame lists once: a raise answers a new
  `{"read_error": repr}` plan shape (sol R2-6: a job admitted on a healthy listing never persists "Unknown
  symbol_map" for a failed read); else the existing answers.
- **Wire** (one golden case per shape in `testdata/probe_compute_goldens.json` / `probe_frames.json`, decoded on both
  sides; `decodeProbe` keeps `DisallowUnknownFields`): `symbol_maps` gains `available_error` (string|null) and
  `listing_errors` (list of str); `coverage_plan` gains the `read_error` shape. The mounted-worker golden's
  `symbol_maps` entry (`test_canonical_probe.py` test_c) moves with it (sol R2-2).
- **Go cache** (`route.SymbolMapsCache`, state machine; the astra pass): an answer with `available_error` set is
  stored as the generation's answer but marked failed. `Cached()` still returns it (R3 reads READ_FAILURE, not "not
  ready"), and every read of a failed answer starts `RefreshAsync` (single flight), so a later request sees recovery
  without a restart. `Await` with a failed cached answer joins a refresh and answers the fresh result (failed or
  not); `Get` (job gate) likewise asks once. A clean answer is cached as today (RC-233: R3 never calls the probe),
  so a directory that fails after a clean answer surfaces at the next `coverage_plan` (its `read_error`) or the next
  generation: recorded as the remaining divergence. An older generation's answer never replaces a newer one's (as
  today).
- **Go handlers** (`route.SymbolMaps` gains `AvailableError *string`, `ListingErrors []string`):
  - `selectAutoMap` precedence as the fork (sol R2-1): `AvailableError` → `ReadFailure` transient before `Detect`;
    then `Detect` (`ConfigUnreadable` wins over `ListingErrors`); then `ListingErrors` non-empty → `ReadFailure`
    transient; then `Select`. R2 → 102; R3 → `auto_ready false` through `autoCoverageMap`.
  - `StartCoverage` explicit map: `AvailableError` set → `{code 100, message <repr>, data null}` (the fork's
    `_read_error`; reuse the Go helper the RC-237 read errors use); `ListingErrors` alone ignored.
  - Job runner: a `coverage_plan` `read_error` fails the job with that text, not "Unknown symbol_map".
  - Evaluation and the job gate: unchanged (sol F4: evaluation runs with the loaded maps' domains, as the fork).
  - `GET /symbol_maps` (`handler/symbol_maps.go`, sol F5): port `fc9848db9`'s listing: configured entries listed, not
    `Stat`-probed; a missing built-in directory contributes nothing; a missing/unreadable configured directory or a
    symlink loop → the fork's `server_error_response` shape (the Go helper the other fork routes use); a configured
    map file is skipped.
- Also in C (sol R2-2): `harness/probe_harness.py:329` copy list gains `_configured_symbol_map_dirs` and the
  `list_symbol_map_files` import; `test_canonical_probe.py`'s import assertion and `REVIEWED` names move.
- Pins (one per cell, each with its expected `(available_error, listing_errors)` pair, sol R2-4): Python — all ok
  (null, []); unreadable default dir (set, set); configured path missing (set, set); configured symlink loop (set,
  set); configured path with a file component (set, set); configured map file (null, []); unreadable
  `/config/symbol_maps` (set, []); a worker started with a failing directory reaches ready and answers the success
  frame; a directory that recovers is seen on the next frame; `coverage_plan` under a failing listing answers
  `read_error`. Go — Auto R2 and Auto R3 on each field alone and both; each field × unreadable config (precedence);
  explicit R2 full envelope `{100, repr, null}` on `available_error`, proceeds on `listing_errors` alone; evaluation
  job under `listing_errors` sends the surviving domain to retrieval; cache: failed answer served by `Cached`, its read
  starts one refresh, a clean refresh replaces it, `Await` on a failed answer returns the fresh one, an older
  generation never wins; job on a `read_error` plan fails with its text; `/symbol_maps` list: built-in missing ok,
  built-in unreadable → error, configured missing / unreadable / symlink loop / file component → error, configured
  file skipped. Mutants: error swallowed to empty lists; Go ignores `listing_errors`; Go ignores `available_error`;
  explicit R2 refused on `listing_errors`; precedence swapped (`ListingErrors` before `Detect`); failed answer cached
  as clean (no refresh); `/symbol_maps` back to `Stat` probing; `coverage_plan` `read_error` read as unknown map.
- Deploy (sol R2-7): the sidecar files and the binary switch together (decoder rejects unknown fields): stop, merge,
  binary, start, as the one-step deploy.
- Failure state: red → C dropped from this merge; `symbol_lexicon.py`, `coverage_api.py` stay at their commits.
- **Implemented** (`c3c2327ea`, `8923539c2`, review fixes `8f15f8d0c`). Diff reviews: astra (cache + wire) SHIP WITH
  FIXES: F1 a late same-generation failed answer replaced a clean one, F2 a busy pool made Get/Await back off behind a
  failed answer; both fixed and pinned (K6, K7, K7b). Sol (listing port) SHIP WITH FIXES: F1 `filepath.Clean` folded
  `..` (pathlib keeps it), F2 `Path.exists` stat errors other than ENOENT/ENOTDIR/EBADF/ELOOP are raised in the
  dedupe pass; both fixed and pinned. Four review mutants killed (`unit_c/review_mutants/`).
- Accepted, not fixed (astra N1): a dataset row deleted between the access check and `Detect` while
  `listing_errors` is set answers ReadFailure (transient) where the fork answers the permanent no-domain refusal (its
  row-None check precedes the listing check). Needs that race; the next request fails the access check.
- Remaining divergence (recorded in the rebase prompt): a clean cached answer is not re-listed until the next
  `coverage_plan` (its `read_error`) or worker generation.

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
