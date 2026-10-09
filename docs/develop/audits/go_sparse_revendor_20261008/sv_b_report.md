# Gate SV slice SV-b — re-vendor P1 `d0cfeec38` (invariant 171), 2026-10-09

Plan: `gate_sv_plan_v2.md` (SV-b) + `gate_sv_plan_v2_1.md`; reviews `review_gate_sv_plan_v1.md` (findings 1, 8),
`review_gate_sv_plan_v2.md` (items 1, 8). Repo HEAD `f966790c0` (branch `spike/go-qdrant-rc1`); uncommitted. P1
(`/home/jo/rf/ragflow_p1`) read only through `git --no-optional-locks show/rev-parse/log/diff`.

## Outcome

The 11 vendorable files of `d0cfeec38` are in `vision_sidecar/vendor/`, byte-equal to the committed blobs; the
manifest records `source_head` `d0cfeec3800d8eb0a584a7ab3424deb4bb0b8ccb` and exactly these 11 entries changed. Both
goldens were regenerated: only header fields moved, bodies are byte-equal. The vendored inv-171 tests pass in the lab
runtime (29 passed) through a new sidecar test. Runtime no-op holds for the vendored code (below), with one
operational consequence for the running lab containers (see "Live lab").

## Preconditions

- Lab ingestion, checked before the write and again immediately before it:
  `COMPLETED 15 / FAILED 8 / STOPPED 2` — no RUNNING task.
- No `__pycache__`/`*.pyc` under `vision_sidecar/vendor` (the tool's `verify` would refuse them).
- P1: `d0cfeec38^` = `2d3c63ea42b5…` (the vendored head); the old manifest has no dirty entry. The 10 modified files
  were byte-equal to their `2d3c63ea4` blobs before the update, so the vendor diff is exactly the commit's diff.

## Method

`python3 -B vision_sidecar/vendor_tool.py update --source /home/jo/rf/ragflow_p1 --commit d0cfeec38 --path …` (11
paths). Tool output (`sv-b-vendor.log`):
`{"files": 1234, "bytes": 18390610, "verified": true, "static_dependency_complete": false, "missing_local_imports": [3
pre-existing], "source_head": "d0cfeec3800d8eb0a584a7ab3424deb4bb0b8ccb", "updated": [11 paths]}`.

Independent re-derivation (`sv-b-hashes.log`): every sha256 recomputed from `git show d0cfeec38:<path>`, compared to
the manifest entry, the byte count and the on-disk bytes: ALL OK. Changed manifest entries = the 11 paths exactly;
`dependencies`, `excluded`, `format`, `runtime_resources` unchanged; no `dirty` flag.
Manifest sha256: `e7050632f5620965066563704023567804ed6ee5788dc5b3bf21d33b3bf8ca12` →
`2b505a549674094e20db97bb4ec00ffaba81f13536f845b49f5be3ea7946a8a6`.

## Files

| path (under `vendor/`) | P1 blob (`d0cfeec38`) | old sha256 | new sha256 | bytes |
|---|---|---|---|---|
| `rag/svr/task_executor_refactor/chunk_post_processor.py` | `a75d83baeaf7` | `3c32d625928f18b3…` | `ad4331f7ed03bb6ef5fd56a798ab5b84ea1f560517b08cf8fccfb05f60d420ba` | 51081 |
| `rag/svr/task_executor_refactor/dataflow_service.py` | `85ce1dfa6332` | `88e510feb63c0576…` | `00402854bc7aa8cf3588b0847b877d48751c9d33e768f3ef634a4f92019e3f45` | 17616 |
| `rag/svr/task_executor_refactor/dataset_structure_merger.py` | `745f78fcd694` | `6b335f7db50923b4…` | `4011cb9c9897f8f67ed1ded865ecfeaca3087891cd9dc55509be2127e90dc0d1` | 40264 |
| `rag/svr/task_executor_refactor/embedding_service.py` | `15d3cb84501f` | `dfd8c6a16d3b1295…` | `4b28bee7609281984967f60c34ddbecf1712cae72ef4d3267037c34ff506bdb6` | 8225 |
| `rag/svr/task_executor_refactor/embedding_utils.py` | `322bdc838264` | `00be31cf277bb614…` | `b4821d10ebcfb18a648371d904f1aa4554aef9534dc7303bc984e9b5161597cd` | 9006 |
| `rag/svr/task_executor_refactor/raptor_service.py` | `32c48a30877a` | `decacfb692d31c72…` | `895dfd555a5c165c3b9f2363fbb3f857e80a881280322837785cc920ac9797a3` | 35439 |
| `rag/svr/task_executor_refactor/task_handler.py` | `6ea9ef5738a6` | `efe117b844c7b6b9…` | `226dab5ecf1cbbfda893504f87c2058843d8e4dbd7163db5a9432d0d1c2cab9b` | 68824 |
| `rag/utils/sparse_vector.py` | `0106b6c6b03d` | `c6840ec796fa64a0…` | `fa04b35472a4b20baedcb83a5237896b5d7d0ccfc7671cddcd1ee61c45c548c5` | 5925 |
| `rag/utils/text_sparse_migration.py` | `a39c95a36064` | `8bae0efe4dfecf26…` | `f2cc1b265976dbb300dfb23e7c5f9fe0271297addf170d770ddc309a9a41313c` | 9241 |
| `test/unit_test/rag/svr/task_executor_refactor/test_embedding_service.py` | `0a314f4ef230` | `413375dfed5e3be9…` | `d3352cf40e115b33955d7347722d0db1b31d4dc4740f90f7b403125b7d48bb32` | 11974 |
| `test/unit_test/rag/svr/task_executor_refactor/test_text_sparse_inv171.py` (new) | `12cf2746c5e0` | — | `95f248f3b93f17bf3698d0097f5a75c44e66fde13203ce33339d9350f91a5fcd` | 15332 |

Not vendored (not allowlisted): `docs/develop/{text_sparse_space_migration,vision_rag_phase1_audit,vision_rag_rebase_prompt}.md`,
`scripts/verify_vision_rebase.sh` (its grep pins are covered by the manifest byte pin; its pytest run by
`test_vendored_inv171.py`).

## Other changes

- `vision_sidecar/testdata/fork_settings_golden.json` regenerated (`harness/gen_fork_settings_golden.py`, seed 0, lab
  runtime; the host run is byte-equal). `helpers` (the body) byte-equal. Header changes, all three expected:
  `manifest_source_head` → `d0cfeec38…`; `sources["rag/svr/task_executor_refactor/chunk_post_processor.py"]` →
  `ad4331f7…`; `extracted._parser_config_compilation_template_group_ids.lines` `[449, 474]` → `[450, 475]` (the added
  import shifts it one line; its piece `sha256` `58b4eedf…` is unchanged, so no Go port needs a re-check).
- `vision_sidecar/testdata/q1_retrieval_goldens.json` regenerated (`harness/gen_retrieval_goldens.py`,
  `PYTHONHASHSEED=0`, lab runtime, rc 0, 47 s). Only `vendored_source_head` changed; the 240 cases and every other key
  are equal.
- `vision_sidecar/test_vendored_inv171.py` (new): in the lab runtime, copies the vendor to a temporary directory
  (sha256-checked equal: the vendored conftest creates `ragflow_deps/nltk_data` under its repository root, and the
  vendor must stay equal to the manifest), writes an inert `service_conf.yaml` (`RAGFLOW_CONFIG`), points `NLTK_DATA` at
  the lab assets and runs the two vendored tests with pytest; asserts rc 0 and `29 passed` with no
  failed/skipped/xfail/deselected/error.
- `docs/develop/go_lab_rebase_prompt.md` L1: head commit → `d0cfeec38`; a second operator-exception bullet (scope:
  this commit only; later P1 commits such as inv-172 `26c8d8013` need a new decision).

## Runtime no-op proof

Behaviour-relevant diff (`git show d0cfeec38`, 9 code files):
- `embedding_utils.py` adds `EmbeddingUtils.attach_sparse_vectors`, whose first lines are
  `model = get_sparse_embedding_model()` / `if model is None: return`.
- New call sites: `EmbeddingService.embed_chunks` (end), `TaskHandler._build_toc`'s TOC row, `DataflowService`,
  `RaptorService` (3), `rechunk_doc_by_tree`, `dataset_structure_merger` (2), plus the imports they need.
- `sparse_vector.py` adds `sparse_source_text` (moved verbatim from `text_sparse_migration.py`, which now re-exports
  it) and imports `common.string_utils.chunk_embedding_text`. `TokenSparseEmbeddingModel`, `_sparse_config` and
  `get_sparse_embedding_model` are unchanged, so query-side sparse encoding is unchanged.

Why the attach is a no-op in the lab today: `_sparse_config` (vendored `sparse_vector.py:84-93`) enables the model only
when `settings.DOC_ENGINE_QDRANT` is true **and** `settings.QDRANT["sparse_model"]` is `token`/`builtin`;
`DEFAULT_SPARSE_MODEL = ""`. Index mode never sets `settings.QDRANT`, and its only `DOC_ENGINE_QDRANT` flip
(`canonical_index.py:512-523` `vision_engine`) refuses any `sparse_model` (`qdrant_sparse_config`). So
`get_sparse_embedding_model()` is `None` on both writers index mode reaches (`embed_chunks` at
`canonical_index.py:761`, `_build_toc` at `:767`). Query mode sets the triple but reaches no writer. The other writers
(dataflow, RAPTOR, tree rechunk, structure merger) stay refused by the lab (L25 list). No sidecar module imports
`text_sparse_migration`.

Observed: goldens' bodies unchanged (above); the sidecar suite's index-mode tests, which compare index results with the
committed fixtures (`fork_toc_upserts.json`, `go_toc_index_result.json`, all with empty sparse vectors), pass
unchanged (Tests below).

## Live lab (operational consequence, not changed by me)

`vision_sidecar/` is mounted live. Each sidecar child reads `manifest.json` per call and reports
`provenance = {fork_commit, manifest_sha256}`; the ingestor builds its runner once (`forkOnce`,
`internal/ingestion/service/fork_document.go:43-118`) with the manifest it read then, and `ValidateResult`
(`internal/visioncanonical/validate.go:178`) refuses a canonical result whose provenance differs. The runner is built
by the first parse (`runForkDocument`, `:204`) or by the purge sweep (`sweepForkPurges`, `:330`; at start-up and every
30 s, only when a FAILED/STOPPED fork-profile document still has ledger rows). Evidence (read-only): the ingestor
started `2026-10-08T02:21:35Z`; the newest `ingestion_task.update_time` and the newest fork-profile `document.update_time`
are both `2026-10-08 01:36:56 UTC` (before the start); the sweep's candidate query answers 0 now. That points to no
runner having been built, but it is not proven: the container log keeps only 8 lines, and a start-up purge that
removed its candidates' ledger rows would leave the same state if it did not move `update_time`. If the runner was
built, every fork-profile parse ends with `ErrResult` until the ingestor restarts. **Safe action: restart
`ragflow-go-app-ingestor-1` before the next fork-profile parse** (not done: task constraint). The API (same start time)
logs the old `fork_commit` at query-route start-up only; its query workers compare no provenance.

## Tests

Logs in the session scratchpad (`sv-b-*.log`).

- Vendored inv-171 tests, lab runtime (`/lab-python`, Python 3.13.11, pytest 9.0.2), byte-checked copy of the vendor
  (`copy byte-equal: 1234 files`): `29 passed in 24.22s` (16 `test_text_sparse_inv171`, 13 `test_embedding_service`).
- `test_vendored_inv171` (lab runtime): `Ran 1 test in 33.474s` / `OK`. Mutations on a scratch copy of the vendor:
  `embed_chunks` attach line deleted → `3 failed, 26 passed` → `FAILED (failures=1)`; the TOC row's attach deleted →
  `1 failed, 28 passed` → `FAILED (failures=1)`.
- Full sidecar suite in the lab runtime (the brief's 14 modules + `test_vendored_inv171`):
  `Ran 391 tests in 1267.368s` / `FAILED (errors=1, skipped=2)`. The one error is
  `ERROR: setUpClass (test_fork_settings_golden.ForkValidatorTests)` —
  `RuntimeError: Foreign project base: RAG_PROJECT_BASE` from `lab_imports.activate`: test-order pollution between
  existing modules (`test_canonical_plan` leaves `RAG_PROJECT_BASE=/lab-assets` in the process environment;
  `ForkValidatorTests` calls `activate()` without `resource_base`). Not caused by SV-b: `test_fork_settings_golden`
  alone `Ran 25 tests in 8.952s` / `OK`; the pair `test_canonical_plan test_fork_settings_golden` reproduces it
  (`Ran 58 tests in 75.270s` / `FAILED (errors=1)`); the same pollution was recorded before in
  `audits/go_fork_settings_20261008/f_b_report.md:95-99` (there in the other direction). Not fixed (out of scope).
  Every other module passed, including `test_vendor` (manifest bytes), `test_retrieval_goldens` (regenerates the Q1
  goldens forward, reversed and under seeds 4 and 8, compares with the committed file), `test_fork_settings_golden`
  `GeneratorTests`/`CommittedGoldenTests` (source digests equal the manifest), `test_canonical_index_toc` and
  `test_canonical_index_vision` (index results equal the committed fixtures).
- Go (`builder-test.sh ./internal/forkquery/route/... ./internal/ingestion/forkrun/... ./internal/ingestion/service/...
  -count=1`, rc 0): `ok ragflow/internal/forkquery/route 11.849s`, `ok ragflow/internal/ingestion/forkrun 22.852s`,
  `ok ragflow/internal/ingestion/service 5.036s`. `forkquery/route` reads `q1_retrieval_goldens.json` and the manifest;
  the two ingestion packages hold the untouched provenance pins. `fork_settings_golden.json`'s Go consumer
  `internal/forksettings/golden_test.go` (untracked, another agent's work in progress) pins
  `header.extracted[*].sha256` only; `_parser_config_compilation_template_group_ids` keeps `58b4eedf…`, so the `lines`
  shift does not reach it. That package was not run (mid-edit by its owner).
- The brief's sidecar suite command does not list `test_vendored_inv171`; it was added to this run and needs adding
  to the brief's command, or the pin never runs.

## Deviations

1. Provenance pins in `internal/ingestion/` not updated (task constraint: do not touch `internal/ingestion/`):
   `internal/ingestion/forkrun/runner_test.go:32,257-258`, `internal/ingestion/service/fork_redelivery_test.go:121-122,
   188-189` and `internal/ingestion/forkrun/testdata/fork_canonical_docling_outline.json` (provenance only). They are
   self-consistent fixture values (a recorded result vs. the fake runner's provenance), not reads of the live manifest,
   so they pass unchanged (Tests). Follow-up for the owner, as in the inv-170 precedent (`slice_a1_notes.md` decision
   5, substitution of the two strings only): `2d3c63ea42b5af9d77ff2f73c1a30854a5b4ffae` →
   `d0cfeec3800d8eb0a584a7ab3424deb4bb0b8ccb`, `e7050632f5620965066563704023567804ed6ee5788dc5b3bf21d33b3bf8ca12` →
   `2b505a549674094e20db97bb4ec00ffaba81f13536f845b49f5be3ea7946a8a6` (valid while `manifest.json` is not touched
   again).
2. No separate `revendor_inv171_map.md`: this report is the record (the plan's map would repeat the plan reviews'
   research; `review_gate_sv_plan_v1.md` "No hidden dependency" and v2 item 1 hold the file-set analysis).
3. The ledger (`go_migration_execution.md`) gets a checkpoint line; the operator decision is already at its
   "Operator decisions 2026-10-08 (evening)" entry.

## Not in scope / open

- SV-a, SV-c, SV-d, SV-e not started.
- P1 HEAD is now `84dca6173`; after `d0cfeec38` it has 9 commits, of which inv-172 `26c8d8013` changes vendorable
  files (`sparse_vector.py`, `dataset_structure_merger.py`, `artifact_enrichment.py`, `task_executor.py`,
  `document_service.py`, `chunk_api.py`, new `heading_prefix_sparse_reconcile.py` and tests). Not vendored; needs an
  operator decision.
