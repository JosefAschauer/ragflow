# Gate SV slices SV-c + SV-d — text sparse at ingest and the TOC sparse rule (one change), 2026-10-11

Plan: `gate_sv_plan_v2.md` (SV-c, SV-d) + `gate_sv_plan_v2_1.md` (N1, item 4, item 12); review
`review_gate_sv_plan_v2.md`. Repo HEAD `b5f37a200` (branch `spike/go-qdrant-rc1`; SV-b `0c32b2550`, SV-a
`b5f37a200`); uncommitted. Production read only (`ragflow_test` service conf through `docker exec … grep`,
`ragflow_p1` files through grep).

## Outcome

Index mode runs with production's engine settings for the whole index call: `DOC_ENGINE_QDRANT = True` and
`settings.QDRANT` = the text sparse triple the request carries. The fork's own attach (invariant 171) now writes
the text sparse vector at ingest, in the task's language (SV-a adapter), and the TOC row's re-encoded vector.
The Go gateway admits the TOC point by everything but `sparse`, plus a shape rule for `sparse` (not compared
with the source row's; see "Review round 1"). One source for the triple: Go's `fork_sidecar.qdrant_text_sparse`
(defaults = production's values, the only values it loads) goes into every index request and into the query workers' start frame. One Python
constant and one validator check both frames. The `vision_engine` flip and the `qdrant_sparse_config` refusal
are gone.

## The triple (production, read-only)

`docker exec ragflow_test grep … /ragflow/conf/service_conf.yaml` → lines 51-53: `sparse_model: 'token'`,
`sparse_vocab_size: 4294967296`, `text_index_tokenizer: 'multilingual'`. The host file
`ragflow_p1/conf/service_conf.yaml` does not carry these keys. The container's file is rendered from
`docker/service_conf.yaml.template:51` (`${QDRANT_SPARSE_MODEL:-}`). The pins cite the container file.

## Behaviour

**SV-c (sidecar).**
- `canonical_bootstrap.QDRANT_TEXT_SPARSE` + `read_settings(settings)`. The value must be exactly
  `{"qdrant": triple}`, with each value of its exact type. A wrong envelope is `envelope_fields`; any other
  value is `qdrant_settings`.
- `canonical_query.read_start` uses `read_settings`; its `QDRANT_SETTINGS` constant is gone.
- `canonical_index`: `settings` is a new required request field, checked in `read_index_request` by the same
  validator. `index()` calls `set_engine_settings(settings, request["settings"]["qdrant"])` once, right after
  `install_adapters`, before any fork work. It sets the flag and a copy of the triple and never restores them,
  because each index call is its own process.
- Readers of these settings on the index path:
  - `sparse_vector._sparse_config`: the text sparse attach in `embed_chunks` and on the TOC row.
  - `qdrant_conn._text_index_tokenizer`: create_idx's text index. It gives `multilingual`, which is also its
    default when unset, so the schema is unchanged and the gateway already admits it.
  - `resolve_vision_runtime`: the vision step saw the flag before too.
  - `QdrantConnection.__init__` (`qdrant_conn.py:67`) never runs, because `qdrant_connection` uses `__new__`.
  - Every other `DOC_ENGINE_QDRANT` reader in the vendor is in code index mode does not reach (vision-only
    `document_service` helpers, search, the API).
- `harness/oracle_common.py` / `oracle_run.py` (the Gate D oracle recording): the throwaway conf now carries
  the triple. The assertion that text sparse stays off became "the oracle's triple equals
  `canonical_bootstrap.QDRANT_TEXT_SPARSE` and the fork's `settings.QDRANT` equals the conf". **Not executed
  here** (needs the oracle stack).

**SV-c (Go).**
- `config.ForkSidecarConfig.QdrantTextSparse` (`ForkQdrantTextSparse`) is parsed strictly from
  `fork_sidecar.qdrant_text_sparse`: unknown key, wrong type or a non-mapping fails start-up. Absent keys
  (and an absent section) take `token` / `1<<32` / `multilingual`. Any other value fails start-up too (review
  round 1, item 3): the sidecar's validator admits only these, so a wrong value is refused at load, not per
  index call.
- `worker.Settings{Qdrant QdrantSettings}` is the shared wire shape. `Start.Frame` uses it, and
  `worker.ProductionQdrant` is deleted.
- `cmd/fork_retrieval.go` sends `worker.QdrantSettings(sidecar.QdrantTextSparse)`.
- `visioncanonical.IndexRequest.Settings` (`json:"settings"`) is filled by `forkrun.Runner.QdrantTextSparse`,
  which `fork_document.go` sets from config.
- Lab config: **no key needed**. Neither `docker/config_go/service_conf.go-lab.yaml.tmpl` nor
  `/home/jo/rf/config_go/service_conf.go-lab.yaml` has one, and the defaults are production's values.

**SV-d (Go gateway, `forkindex/toc.go`).**
- `tocDigest` leaves out `vector.sparse`.
- `tocState.canonical` stays a digest set (now without `sparse`).
- `checkTOCSparse`: `{indices, values}` only; two lists of one length; non-empty; each index a decimal
  integer in [0, 2**32), strictly ascending; each value a finite number ≥ `tocSparseMinWeight` =
  1.6931471805599454 (`1.0 + math.log1p(1)`, the encoder's one-token weight; collisions only add).
- The TOC's `sparse` is not compared with its source row's (withdrawn in review round 1).
- No encoder port (L13).

## Files

- **Go:**
  - `internal/server/config/fork_sidecar_config.go` (+ `_test.go`)
  - `internal/forkquery/worker/pool.go` (+ `pool_test.go`)
  - `cmd/fork_retrieval.go`
  - `internal/visioncanonical/index.go`
  - `internal/ingestion/forkrun/runner.go`
  - `internal/ingestion/service/fork_document.go` (import alias `forkworker`: the package already has a
    `worker` identifier)
  - `internal/ingestion/forkindex/toc.go` (+ `toc_test.go`)
  - forkrun tests: `runner_test.go` (`productionTextSparse`), `sidecar_test.go` (the TOC helper process now
    writes a realistic source sparse vector and a re-encoded TOC sparse vector), `record_manual_test.go`,
    `vision_replay_manual_test.go`
- **Sidecar:** `canonical_bootstrap.py`, `canonical_index.py`, `canonical_query.py`, `harness/oracle_common.py`,
  `harness/oracle_run.py`. Tests: `test_canonical_index.py`, `test_canonical_index_vision.py`,
  `test_canonical_index_toc.py`, `test_canonical_index_language.py`, `test_canonical_query.py`.
  Docs: `CANONICAL.md`, `QUERY.md`.
- **Records:** `docs/develop/go_lab_rebase_prompt.md` (L13 SV-c amendment and pins; L25 adapters bullet and
  anchors; L28 gateway admission, admission list and pins), `docs/develop/audits/fork_defects_for_production.md`
  (F-Q-3 status: fixed in the fork and in the lab), this report.

## Regenerated fixtures (each by its generator, none hand-edited)

| file | generator | why | change |
|---|---|---|---|
| `testdata/go_toc_index_request.json` | `scratchpad/builder-golden.sh ./internal/ingestion/forkrun/ -run 'TestTOCIndexRequestIsWhatTheSidecarReads\|TestVisionIndexRequestIsWhatTheSidecarReads'` (`FORKRUN_UPDATE_GOLDEN=1`) | new `settings` field | +7 lines (`settings.qdrant` = the triple), nothing else |
| `testdata/go_vision_index_request.json` | same | same | same |
| `testdata/fork_toc_upserts.json` | `test_canonical_index_toc.LabTocTests.test_the_wire_bodies_are_what_go_replays` in the lab runtime: it printed `FIXTURE:` + the produced JSON; that printed text was written verbatim (checked equal to `json.dumps(produced, indent=1, sort_keys=True)`) | text rows and the TOC now carry the encoder's sparse vectors | verified: only `vector.sparse` changed (21 points, every one now non-empty; payloads, ids, dense and `text_lexical` identical) |
| `testdata/go_toc_index_result.json` | `test_the_result_is_what_go_validates` (re-run under the triple) | — | **unchanged**: the result carries no vector |
| `testdata/toc_cases.json` | `harness/gen_toc_cases.py` via `TocOracleFixtureTests` (re-run) | — | **unchanged**: ids/content only |

To make the capture real, the TOC lab harness's stand-in `embed_chunks` now ends with the fork's own
`EmbeddingUtils.attach_sparse_vectors(chunks)`, as the real `embed_chunks` does. Without it, the source rows
would stay empty and the source rows' vectors untested. `assert_toc_of` and the tie test leave out
`q_sparse_vec`. `assert_sparse_reencoded` requires every stored row's `q_sparse_vec` to be non-empty and to
equal `TokenSparseEmbeddingModel(2**32).encode([sparse_source_text(row)])` computed in the same process (the TOC
row included). This is the sidecar's exact-encoder pin.

## Tests (logs in session scratchpad `svcd/`)

- Go, `builder-test.sh ./internal/ingestion/forkindex/... ./internal/ingestion/forkrun/... ./internal/visioncanonical/... ./internal/server/config/... ./internal/forkquery/... ./internal/ingestion/service/... -count=1`.
  - First run (`go-test1.log`) had two failures, both fixed:
    - forkrun `TestIndexChecksTheResultsTOCAgainstTheAdmittedPoint`: the helper's TOC had no sparse vector.
    - `ingestion/service` build: `worker` name clash.
  - Then `go-test2.log` for forkrun/service/forkindex: `ok ragflow/internal/ingestion/forkrun 1.201s`,
    `ok ragflow/internal/ingestion/service 4.485s`, `ok ragflow/internal/ingestion/forkindex 0.634s`.
  - From run 1, unaffected by the fixes: `ok visioncanonical 0.124s`, `ok server/config 0.006s`,
    `ok forkquery 2.659s`, `ok forkquery/labdata 1.307s`, `ok forkquery/route 10.024s`,
    `ok forkquery/worker 8.506s`.
- `builder-vet.sh ./cmd/... <the packages above>`: rc 0. `builder-vet.sh -tags manual ./internal/ingestion/forkrun/...`: rc 0.
- `gofmt -l` on every changed Go file: empty.
- Sidecar, host (unit tier): `test_canonical_index test_canonical_index_vision test_canonical_index_chat
  test_canonical_index_toc.TocFlowTests` gave `Ran 140`, 1 failure. That failure is the known host-only
  `test_endpoint_allowlist_admits_a_name_httpx_resolves_as_bytes` (host httpx; it passes in the lab runtime,
  sv_a_report).
- Sidecar, lab runtime (`scratchpad/sidecar-test.sh`):
  - `test_canonical_index_toc` after the re-capture: `Ran 35 tests in 140.439s` / `OK`.
  - Full suite: `Ran 413` / `OK (skipped=2)` (see "Suite").

## Mutations

Go (`svcd/gomut.py`): one mutated file is bind-mounted over the read-only tree (`builder-test-mut.sh`).
Every mutant was killed:

| mutant | failing tests |
|---|---|
| G1 empty sparse admitted | `TestTOCPointRefusals/sparse_empty`, `TestGatewayRefusesEditedForkTOCUpserts/the_sparse_vector_emptied` |
| G2 ascending check removed | `sparse_indices_unsorted`, `sparse_index_repeated` |
| G4 weight check removed | `sparse_weight_below_the_minimum`, `sparse_weight_1`, `sparse_weight_negative` |
| G4b minimum one ulp low (…452) | `TestGatewayAdmitsTheForksOwnTOCUpserts` (fixture minimum), `sparse_weight_below_the_minimum`, `TestTOCSparseIsReencoded…` (`1+Log1p(1)`) |
| G5 digest keeps `sparse` | 27 failures (every TOC admission, fixture replay included) |
| G6 index range unbounded | `sparse_index_2**32` |
| G8 shape check skipped | 19 failures (every `sparse *` case, the emptied edit) |
| C1 default vocab `1<<31` | `TestForkQdrantTextSparseConfig` |
| C2 default model `builtin` | `TestForkQdrantTextSparseConfig` |
| C3 runner sends empty settings | `TestTOCIndexRequestIsWhatTheSidecarReads`, `TestVisionIndexRequestIsWhatTheSidecarReads` |
| C4 config block ignored | killed before round 1; **equivalent since item 3** (every block that loads equals the defaults) |
| V1 (round 1) config values unchecked | `TestForkQdrantTextSparseConfig` |
| G9 (round 1) the withdrawn "differs" rule restored | `TestTOCSparseIsAdmittedByShapeEvenWhenEqualToItsSourceRows`, `TestTOCPointRefusals/another_row's_payload` |

Python (`svcd/pymutrun.sh` + `pymutate.py`): a fresh copy of `vision_sidecar/` is mounted at `/sidecar` (the
live mount is never touched). Modules run: `test_canonical_index.TextSparseSettingsTests
test_canonical_index_vision test_canonical_index_toc.LabTocTests test_canonical_index_language
test_canonical_query.StartFrameTests`. Logs: `svcd/pymut/*.log`. The unmutated copy (M0) passes:
`Ran 81 tests in 366.190s` / `OK`. Every mutant was killed:

| mutant | result | failing tests that matter |
|---|---|---|
| P1 validator ignores `sparse_model` | `FAILED (failures=11)` | `test_index_mode_admits_only_the_triple`, `test_query_mode_admits_only_the_triple`, `StartFrameTests.test_refusals` |
| P2 index mode skips the validator | `FAILED (failures=27)` | `test_index_mode_admits_only_the_triple`, `test_both_modes_call_the_one_validator` |
| P3 query mode checks inline (no validator) | `FAILED (failures=27, errors=5)` | `test_query_mode_admits_only_the_triple`, `test_both_modes_call_the_one_validator`, `test_refusals` |
| P4 `set_engine_settings` not called | `FAILED (failures=5, errors=4)` | `test_engine_settings_hold_for_the_whole_call`, LabToc `test_the_wire_bodies_are_what_go_replays` and the `assert_toc_of` tests, language `test_sparse_follows_the_task_language` |
| P5 flag set, triple not | `FAILED (failures=7, errors=4)` | as P4, plus `test_engine_settings_set_the_flag_and_a_copy_of_the_triple`, `test_adapters_on_the_real_fork` |
| P6 constant vocab `2**31` | `FAILED (failures=4, errors=5)` | `test_the_constant_is_productions_triple`, `test_index_mode_admits_only_the_triple` (Go golden refused), `test_adapters_on_the_real_fork` |
| P7 settings set after `embed_chunks` | `FAILED (failures=3, errors=1)` | `test_engine_settings_hold_for_the_whole_call`, `test_the_wire_bodies_are_what_go_replays`, `test_toc_is_built_by_the_forks_step…` |

## Suite

All 17 sidecar modules run in the lab runtime on the final tree (sv_a_report's list, with
`test_canonical_index_language` and `test_vendored_inv171` included): `Ran 413 tests in 1167.575s` / `OK
(skipped=2)` (`svcd/suite.log`). `test_retrieval_goldens` regenerates the committed Q1 goldens unchanged.

## Deviations

1. `go_toc_index_result.json` and `toc_cases.json` were re-run under the triple. Their generators produce the
   committed bytes, so neither file changed (the brief listed them for re-capture).
2. `cmd/fork_retrieval.go` has no unit test that observes the start frame's triple coming from config. The
   config default is pinned (C1/C2/V1), and so is the frame encoding (`pool_test.go` frame bytes). A
   mutation that passed a zero value at the cmd call site would go unseen until the worker refused it at
   start (`qdrant_settings`). The worker refuses fail-closed, so the API's fork retrieval route would not start.
3. The Gate D oracle harness (`oracle_common.py`/`oracle_run.py`) was changed so a future recording matches the
   lab's index settings. It was not executed.
4. `harness/gen_retrieval_goldens.py` keeps its own literal triple (lines 575, 659). It emulates the
   production process's configuration for the Q1 goldens, independent of the lab constant, so it was not
   converged.
5. No ledger checkpoint was written (the brief's Record list does not name it).

## Deploy (main session)

- **The live lab is inconsistent until the deploy.** `vision_sidecar/` is the ingestor's live read-only mount,
  so the new `settings` requirement is already active. The running ingestor binary sends no `settings`, so
  every fork-profile parse is refused (`envelope_fields`) until the new binary runs. The running API's query
  workers are unaffected: their start-frame shape is unchanged and `read_start` still accepts it.
- Build: the Go server (`builder-build*.sh` pattern, LLD 20). Then recreate **both**
  `ragflow-go-app-ingestor-1` (index requests) and `ragflow-go-app-api-1` (the start frame now comes from
  config; the behaviour is identical with defaults). After the build, run `--help` on each changed mode.
- No config key, no schema change, no migration. Lab datasets ingested before the deploy keep empty sparse
  vectors until re-parsed (SV-e).
- If the change is rejected, restoring `vision_sidecar/` reverts the lab (no container action).

## Acceptance commands (not run here)

- Gate T acceptance 2 with the re-captured fixtures: the stub oracle replay of the TOC range (`harness/make_spec.py
  --parser-id naive`, `oracle_run.py`, then the lab parse of the same document). The TOC point must be EQUAL
  including `sparse`. The oracle recording must be redone with the new `oracle_common` triple.
- Vector oracle: read the lab points back with their vectors (Qdrant scroll `with_vector`). In the lab runtime,
  `set_language(task language)`, re-encode `sparse_source_text(payload)` with `TokenSparseEmbeddingModel(2**32)`
  and `build_text_lexical_vector`, then compare. Documents: English with TOC (N7), German (ASCII stems, N6) and
  Docling multi-page. Every point must be equal. Run the unmodified `migrate_text_sparse_space.py --verify` on
  the English document only.
- Query worker (acceptance 4): `test_canonical_query.py`'s harness against a re-ingested lab dataset; hybrid
  queries return sparse-leg candidates.
- Production comparison (N5, item 6): a production document parsed after the 08:32 restart, with the same file
  name and no `question_kwd`. Pair points by content, positions and ordinal, and compare `sparse`.

## Open

- Deviation 2 (no cmd-level pin for the start frame's source).
- The oracle harness change is unexecuted (deviation 3).
- The SV-e re-runs, the vector oracle, Gate T acceptance 2 and the production comparison belong to the main
  session.

## Review round 1 (gpt-6.1-sol, `scratchpad/sv/review_sv_cd.md`: SHIP WITH FIXES), fixes 2026-10-11

- **Item 1 (Medium): the TOC "sparse differs from its source row's" clause is withdrawn** (plan v2.1 item 4's
  "not equal" part). A correct re-encoding can equal the source row's vector: the same token multiset (the
  reviewer reproduced a correct TOC refused that way), and latently every TOC of an `auto_questions` row
  (`deepcopy(docs[-1])` keeps `question_kwd`, and `chunk_embedding_text` prefers the questions, so the TOC's
  sparse text equals the source's). Equality cannot prove the encoder ran; exactness stays with the sidecar
  pin (`assert_sparse_reencoded`) and the vector oracle.
  - Go: the per-digest sparse fingerprints, `sparseFingerprint` and the float64 hashing case existed only
    for that clause and are removed. `tocState.canonical` is the digest set it was, now without `sparse`; the
    shape rule stays. The new regression test `TestTOCSparseIsAdmittedByShapeEvenWhenEqualToItsSourceRows`
    admits a well-shaped TOC sparse that equals its source row's, equals another row's, or differs. The
    "inherited" refusal case and fixture edit are removed. The fixture replay keeps the non-empty and
    minimum-weight pins.
  - Sidecar: `assert_sparse_reencoded` keeps only "equals the encoder's output for its own source text".
  - L28 and CANONICAL.md are amended.
- **Item 3 (Low): Go refuses any value other than production's triple at config load.**
  `TestForkQdrantTextSparseConfig` gained these refusal cases: `builtin`, empty, `Token`, 1024, 2**32+1,
  `word`, `Multilingual`. Spelling the values out is admitted.
- **Re-run:**
  - `builder-test.sh ./internal/ingestion/forkindex/... ./internal/server/config/... ./internal/ingestion/forkrun/... -count=1`:
    `ok forkindex 0.597s`, `ok server/config 0.005s`, `ok forkrun 1.154s`.
  - `builder-vet.sh` on those packages and `./cmd/...`: rc 0. `gofmt -l`: clean.
  - Lab runtime `test_canonical_index_toc test_canonical_index`: `Ran 58 tests in 142.489s` / `OK`.
  - The full suite was not re-run: only TOC and settings code and tests changed.
- **Go mutations re-run** (`svcd/gomut-summary2.log`): G1, G2, G4, G4b, G5, G6, G8, C1, C2, C3, V1 and G9 are
  killed. G3 and G7 no longer apply (their code is gone). C4 survives as an equivalent mutant (see the table).
