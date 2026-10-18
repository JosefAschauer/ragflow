# Gate Q1-e3 production-bug fixes (F-Q-19, F-Q-20, F-Q-21): implementation report

- **Plan:** `q1e3_prodbug_fix_plan.md`, v3, with its "Implementation notes".
- **Reviews:** `review_q1e3_prodbug_fix_plan.md` (R-1..R-12.6) and `review_q1e3_prodbug_fix_plan_v2.md` (V2-1..V2-8).
- **Branch:** `spike/go-qdrant-rc1` at HEAD `ba036d966`. Every change is uncommitted. No push, no `git stash`.
- **Logs:** `q1e3/verify/prodbug/`.
- **Scope kept:**
  - no lab window was opened, and the re-run block was not run;
  - production was only read, under `timeout` (§6 lists the one exception);
  - nothing was copied from `ragflow_p1`;
  - `vision_sidecar/` is live-mounted in the lab ingestor and query worker. Running workers were not restarted, so they
    pick the new code up at their next start (the manifest verifies).

## 1. Outcome

- **The three fixes are in:**
  - in the vendored fork, five files, recorded as lab changes in `manifest.json`;
  - in the Go query gateway, the Go index gateway and the Go synonym lookup;
  - in the comparison harness (normaliser, S16 attribution, replay transform, P2 exemption, seed pin, recomputation,
    oracle tree, data gates, deviation rows, criteria texts).
- **Register:** `docs/develop/production_bug_register.md` has PB-1..PB-3 and four register candidates (RC-1..RC-4).
- **Rebase prompt:** `go_lab_rebase_prompt.md` L1 records the vendored changes.
- **Mutation:** every planned mutant, plus the ones the code needed, is killed (§4).
- **Existing mutation checks:** all green after six anchors were re-pointed to lines this change rewrote.
- **Live tree:** unchanged after every mutation run.
- **Unit tiers:** Go green. Python green except for failures that occur identically at HEAD (§5).

## 2. Change → test → mutant

### F-Q-19 (PB-1): processor-refused rerank images

| change | file | test | mutants |
|---|---|---|---|
| `QWEN2_VL_SMART_RESIZE_MAX_ASPECT_RATIO = 200` (cited source and versions); `JinaRerank.image_refusal` (vLLM `/score` path only; PIL `.size`; strict `>`) | `vendor/rag/llm/rerank_model.py` | T2, T8 | R1, R2, R3, R9 |
| `LLMBundle.image_refusal` pass-through, placed after the line-anchored usage sites (the production harness's `VENDORED_ASSERTIONS` keep holding) | `vendor/api/db/services/llm_service.py` | T8; `test_q1e_prod.VendoredAssertionTests` | — |
| `_rerank_candidates_post_fusion` asks the model before building the payload; a refused image is closed, logged (WARNING with the image id and ratio) and counted. With OCR text the candidate is sent text-only; without it, it takes the existing no-payload branch and sorts to the end of the reranked block in RRF order (V2-1). The comment at the old line 2087 is corrected. `images_refused`/`refused_unscored` are in the summary INFO line, and in a WARNING when nothing is left to score | `vendor/rag/nlp/search.py` | T1, T3, T4, T6, T7 | R4, R5, R6, R7, R10 |
| `/score` failures still raise (no retry) | `rerank_model.py` (unchanged path) | T5 | R8 |
| P4 replay transform: images over the bound removed from production's `/score` request, keyed on the **transformed** body; a document left with empty text is dropped and mapped (`dropped_by_lab`, `index_map`). The audit (`fq19`) sits in the served T4H store entry, the per-case JSON in the store that `fq19_row` reads. `fq19` is only valid for the rerank class in replay mode. JPEG and PNG sizes are read from the header (standard library) | `harness/q1e_common.py`; `p4_modes` in `q1e_driver.py` | `Fq19TransformTests`, `Fq19ReplayTests` | FT1-FT5 |
| P2 exemption, one rule, judged on R alone | `q1e_prodbug.fq19_exempt`, `q1e_driver.apply_fq19_exemption` (via `prod_harness_phase(exempt=…)`) | `Fq19RowTests` | EX1, EX2 |
| `fq19_row`: asserted_deviation / failed / **incomparable** (V2-2: a refused no-OCR candidate) / unexercised. The deviation row orders failed > incomparable > asserted. `coverage.fq19_incomparable` makes `full_matrix_verdict` false | `q1e_prodbug.py`, `q1e_driver.py` | `Fq19RowTests` | R19-1..R19-4, VERD |

The 25 planned cases do not hit `incomparable`: `psy-q7-r1`'s two offenders both have OCR text.

### F-Q-20 (PB-2): ordered synonyms and highlight keywords

| change | file | test | mutants |
|---|---|---|---|
| WordNet sense order, first occurrence, token dropped | `vendor/rag/nlp/synonym.py` | S1, S2, S3 | Z1-Z4 |
| `kwds = {}` + `setdefault` (insertion order) | `vendor/rag/nlp/search.py` | S4, S5 | Z5 |
| Shared golden generated from `wordnet.synsets` order directly (R-12.3) | `vision_sidecar/testdata/synonym_order_golden.json` | S2; Go `TestSynonymLookupMatchesSharedGolden` | — |
| Go lookup in the same order, lower-cased as NLTK names synsets (the Go traversal matches NLTK but keeps `Inner_Light`/`Set`); `WORDNET_DIR` lets the WordNet tests run outside the repo | `internal/service/nlp/synonym.go`, `wordnet_test.go`, `synonym_test.go` | the golden test (it ran: `--- PASS`, no skip) | Z6, Z6b |
| Highlight goldens made exact; `HIGHLIGHT_NOTE` removed; regenerated with the generator (only the two highlight cases changed); the stubs got `image_refusal` → `None` | `harness/gen_retrieval_goldens.py`, `harness/q1_fake_gateway.py`, `test_retrieval_goldens.py`, `testdata/q1_retrieval_goldens.json` | `test_retrieval_goldens` (forward, reverse, two other seeds) | — |
| Seed pin: `docker run -e PYTHONHASHSEED` per production phase, recorded as `hash_seed`; the ready frame's `seed_probe = hash("q1e-seed-probe")` is recorded per phase (V2-8) | `q1e_driver.py` (`Harness.command`, `prod_harness_phase`, `run_startup`), `q1e_prod_retrieval.py` | `SeedTests`, `OracleTests…with_the_seed` | SEED1, SEED2 |
| Recomputation tool (lab image): the lab from the live tree, production from the oracle tree under the P4 seed; the probe is checked; non-English highlights are reported as not recomputable | `harness/q1e_fq20_recompute.py`; `fq20-recompute` command | S6 (lab runtime) | FR1 |
| `fq20_row`: content equality first; passes only on an exact recomputation of both sides; reclassifies the gate (d) row as `asserted_deviation` (`deviation: F-Q-20`); the v1 rules are diagnostics only | `q1e_prodbug.py`, `compare_block` | F20-1..F20-6 | Z7-Z10 |

### F-Q-21 (PB-3): rows embedded as "None"

| change | file | test | mutants |
|---|---|---|---|
| `UNEMBEDDED_TEXT_CONDITION`, `unembedded_text_filter()` (nested `must_not`: empty content, `question_kwd` empty, `artifact_label` empty or `""`), `is_unembedded_text` (in-memory mirror). Added on text-collection similarity legs only (hybrid, S14, sparse-only) | `vendor/rag/utils/qdrant_conn.py` | E0 (wire bytes = fixture), E1-E6, E8 | E-M1-E-M5 |
| `_log_blank_text_rows` in `insert()`/`update()`: counts predicate, whitespace-only and markup-only rows; never rewrites | `qdrant_conn.py` | E7 | E-M15 |
| Clause fixture (the exact qdrant-client wire bytes, captured live) | `testdata/fq21_unembedded_clause.json` | E0; Go `TestUnembeddedClauseMatchesTheSharedFixture`; `ClauseFixtureTests` | — |
| Go gateway admits exactly that clause on `textSearchLeaf`; refused elsewhere | `internal/forkquery/shapes.go`, `gateway_test.go` (10 new refusal cases) | `TestRecordedRequestsAreAdmitted`, `TestRefusals` | E-M6-E-M8 |
| Recorded request fixture re-recorded from the worker: every body equal except the clause on 50 leaves; VGdoc kept to its first 20 requests | `internal/forkquery/testdata/recorded_requests.json` | the forkquery tests | — |
| Go index gateway: counts and logs empty and whitespace-only canonical points, never refuses | `internal/ingestion/forkindex/gateway.go`, `gateway_test.go` | `TestGatewayCountsBlankTextPointsWithoutRefusing` | E-M9 |
| Worker shape table knows the clause keys on S2/S10/S13/S14/S15 | `test_canonical_query.py` | `test_canonical_query` (lab) | — |
| `fq21_normalise` (one clause per leaf, textual removal plus a structural check; missing/unexpected recorded), used before both gate (a) calls (P2, P4) and in `derive-lf` (`fq21_rekey`); `fq21_key_map` re-keys V3 counts | `q1e_prodbug.py`, `q1e_driver.py` | N1-N6, N9, `test_v3_counts…` | E-M10-E-M12, E-M14, V3-2 |
| `downstream_fq21_s16`: bound to its query by an equal normalised filter, one per trigger, removed before positional pairing; counted as downstream (major-12 applies); V3 label `fq21_s16` (V2-3, V2-6, V2-7) | `q1e_prodbug.fq21_s16`, `input_attribution`, `gate_a_qdrant`, `v3_explained` | N7 (+5 variants, pairing variant), N8, aggregation | E-M13, S16-1..S16-4, AGG, V3-1 |
| Per-case `fq21_row` and the deviation row | `q1e_prodbug.py`, `deviation_rows` | N10 | ROW21 |
| Data gates: per-phase predicate counts (in each snapshot, compared before and after); once per run: rows embedded as "None" that the clause misses, whitespace-only, empty with questions or a label | `q1e_data_gates.py` | `DataGateTests` (4) | DG1-DG4 |

### Cross-cutting

| change | file | test | mutants |
|---|---|---|---|
| `record_lab_changes` (bytes, digest, `lab_change` {fork_sha256, plan, reason, register}; the dependency closure recomputed and verified); `update` refuses while a lab change exists unless `--allow-lab-change` is given | `vendor_tool.py`, `manifest.json` | `test_vendor`: the exact five files and their fork digests; record/refusal; re-vendor refusal | — |
| Oracle tree (V2-4): the current tracked sources, the five files restored to their fork blobs from git history, manifest entries restored, dependencies recomputed; verified; no ignored files. `Harness.command` mounts it for `/sidecar`, prompts and conf | `q1e_prodbug.materialise_oracle`, `q1e_driver.py` | `OracleTests` (3) | O1-O4 |
| Criteria texts `fq19`/`fq20`/`fq21`; the three deviation rows; `asserted_deviation` counted as exercised | `q1e_driver.py` | `Fq19RowTests.test_an_incomparable_case…`, the existing compare tests | VERD |

**Real oracle check, read-only:** I materialised the oracle tree into the scratchpad.
- Its `manifest.json` is byte-equal to HEAD's (pre-fix) manifest.
- In the lab image it loads the fork: `lookup("give")` differs between seeds 1 and 2, and it has no clause and no
  `image_refusal` (`verify/prodbug/oracle_tree_probe.txt`).

## 3. Re-measured data (read-only, Qdrant 1.19.0)

`verify/prodbug/fq21_scan_{lab,prod}.txt`:

| measure | lab | production |
|---|---|---|
| rows the clause matches | 5,008 | 5,423 |
| rows embedded as "None" | 5,009 | 5,424 |
| rows embedded as "None" the clause misses (markup-only; the same point, `330c12bd…`) | 1 | 1 |
| whitespace-only rows | 0 | 0 |

## 4. Mutation runs (all `live tree unchanged: True`)

| check | result | log |
|---|---|---|
| `q1e3_prodbug_mutation_check.py host` (harness) | 39/39 killed | `mutation_host.log` |
| `q1e3_prodbug_mutation_check.py lab` (vendored + recompute tool, lab image, temporary copy, manifest entry re-recorded per mutant) | 22/22 killed | `mutation_lab.log` |
| `q1e3_prodbug_mutation_check.py go` (offline builder, read-only overlay of the mutated file; killed only on `--- FAIL`) | 6/6 killed | `mutation_go.log` |
| `q1e_mutation_check.py` | 53/53 | `mutation_q1e.log` |
| `q1e2_mutation_check.py` | 65/65 | `mutation_q1e2.log` |
| `q1e2b_mutation_check.py` | 148/148 | `mutation_q1e2b.log` |
| `q1e3_mutation_check.py` | 140/140 | `mutation_q1e3.log` |

- **Re-anchored** (their lines were rewritten by this change; same mutation): B17, B66, B71 (q1e2b); G5, F2-10, F3-1
  (q1e3).
- **Copies:** q1e2, q1e2b and q1e3 now also copy `q1e_prodbug.py` and the clause fixture into their temporary trees.

## 5. Tests and builds

- **Go** (offline builder, `WORDNET_DIR` = the lab NLTK WordNet; `go_unit.log`): `bash build.sh --test
  ./internal/ingestion/forkindex/... ./internal/forkquery/... ./internal/service/nlp/...` passes forkindex, forkquery,
  forkquery/labdata, route, worker and service/nlp. gofmt is clean.
- **Binary** (`go_build.log`, `go_binary_linker.txt`, `go_binary_help.log`):
  - `build.sh --go` built into a scratch `bin/`, so the shared build output was not overwritten;
  - `Linker: Ubuntu LLD 20.1.8`;
  - `--api`, `--ingestor`, `--admin` and `--syncer --help` each print their usage.
- **Python, host** (`tests_host.log`): every `vision_sidecar/test_*.py` gives Ran 780: 2 failures, 158 skipped (lab
  only).
  - The 2 failures, `test_canonical.BoundaryTests.test_actual_config_loader…` (`StrEnum`, Python 3.10) and
    `test_canonical_index.IndexBoundaryTests.test_endpoint_allowlist…` (host httpx), fail identically on a `git
    archive HEAD` copy. They are lab-runtime suites, not touched by this change.
- **Python, lab runtime** (`tests_lab.log`, image `ragflow-go-lab-app:local`, `--network none`, read-only, the
  production-harness mount set): every `test_*.py` gives Ran 781: 19 failures, 2 errors, 4 skipped.
  - All 21 are `test_q1e_window.ProbesScriptTests`/`ProdRoGuardTests` (host shell-tool tests, green on the host) and
    two `test_canonical_plan.ForkPlanTests` errors (`crawl4ai` writes `/root/.crawl4ai` on a read-only root).
  - The same three classes give the same 19 + 2 on the HEAD tree in the same invocation.
  - Every changed-area suite passes there: `test_prodbug_*` (23), `test_retrieval_goldens`, `test_canonical_query`,
    `test_vendored_inv171`, `test_q1e_prod`, `test_q1e3`, `test_canonical_index*`.
- **The coordinator's suggested lab invocation** (without `/lab-assets`) leaves `LAB_RUNTIME` false, so the
  lab-runtime suites would skip. I used the mount set of `q1e_driver.Harness.command` instead.

## 6. Incidents and deviations

1. **Stray bytecode in the vendor tree.** At 09:30 my read-only F-Q-21 scan loaded `vendor/common/string_utils.py`
   with host python (without `-B`) and wrote `vendor/common/__pycache__/string_utils.cpython-310.pyc`.
   - `vendor_tool.verify` refuses unexpected files, so a sidecar worker starting between 09:30 and its removal at about
     10:35 would have refused to start.
   - The lab api and ingestor logs since 09:00 show no integrity refusal or worker end.
   - The file was removed. The data-gate helper now executes that source without writing bytecode.
2. **One host test run touched production read-only.** Before `fq21={}` was added to `test_q1e3`'s `gates_args`, the
   first host run of `DataGateTests` called the real `fq21_scan`.
   - That is a production Qdrant scroll filtered on the fixture's fake `kb_id "kb"` (0 points), and a lab helper
     container scroll.
   - Read-only, but not wrapped in `timeout` beyond urllib's 900 s, and not intended. Fixed in the test.
3. **The F-Q-19 audit lives in the T4H store entry.** No separate `fq19_transform.json` (plan "Implementation
   notes").
4. **The synonym golden lives in `vision_sidecar/testdata/`** (the lab runtime mounts only the sidecar).
5. **Recorded fixture re-recorded:** `recorded_requests.json` came from the worker, not derived. The only body
   difference is the clause.
6. **Report draft:** the main session edited `q1e_report.md` in the working tree. I did not edit it.

## 7. Not done

- The re-run block (25 cases), `fq20-recompute` and `compare` on real P4 data: they need a lab window and production
  access (plan §6).
- The criteria amendment file (`criteria --amends … --ruling <id>`): it needs the operator's ruling id and is written
  before the next run. The code that evaluates the new rows is in place.
- The live vLLM contract probe (1×201 → 400; 1×200 + 23×411 → 2xx): it needs the window's model egress.
- The `codex-code-reviewer` review of this diff.
- Updating `q1e_report.md` with the corrected F-Q-19/20/21 findings.
- Commits.
- Restarting the lab workers.

## Fix round 1 (review `review_q1e3_prodbug_fix_impl.md`, R1-R10)

Every finding is fixed; none is deferred. Logs in `q1e3/verify/prodbug/` were overwritten by this round.

| finding | change | test | mutant |
|---|---|---|---|
| **R1** stale oracle tree | `materialise_oracle` keys the directory on `tree_sha256`, a digest over every copied (relpath, sha256 of the bytes) plus the restored manifest's file entries. A reused directory is checked file by file (exact file set and bytes) and rebuilt on any mismatch. The tree is checked again before it is returned. The record carries `tree_sha256` and `files` next to `manifest_sha256` | `OracleTests.test_a_later_edit_of_any_copied_file_is_never_served_stale`: a harness edit yields a new directory with the new bytes; a tampered tree under the same key is rebuilt | R1-a (key on the vendor manifest only), R1-b (reuse unchecked); O4 re-anchored |
| **R2** no review trigger for a new missed row | `fq21_problems(counts, scan, baseline)` stops on any `none_unmatched` id outside the recorded per-dataset baseline, on either side, even when both sides agree ("for review"). The baseline is data: `vision_sidecar/testdata/fq21_none_unmatched_baseline.json` (TCM `330c12bd-3870-5bf2-bd61-415bb38584fb`; music and Psychology empty; provenance inside). It sits in the sidecar so the lab runtime can read it | `DataGateTests.test_a_new_missed_row_stops_the_run_even_when_both_sides_agree` (also loads the recorded file); `test_unequal_sides_stop_the_run` made independent of the baseline | R2-M; DG3 now killed again (its pin had been masked by the baseline check) |
| **R3** punctuation in the recomputed highlight | The recompute child applies its own tree's `common.string_utils.remove_redundant_spaces` to each mark, as search.py:2731 does | `test_s6…` (lab) with a punctuated chunk: the exact API form `' Yin-<em>herb</em> <em>tea</em>:more (<em>tea</em>) "<em>herb</em>"[ <em>tea</em>] '` on both sides | FR2 |
| **R4** P4 production result after a label split | `p4_prod_result(block)` chooses as `block_phase_results` does: the windowed `p4_<T4L>/result.p4.json` `prod` section when the labels match, otherwise the top level of `p4_<T4P>/prod/result.p4.json`. `fq20_job` takes seed, seed_probe and oracle from it and records `p4_result` | `P4ResultTests` (split label → the rerun; one label → the windowed prod side) | R4-M |
| **R5** `embeds_as_none` ≠ `chunk_embedding_text` | The data gate executes the vendored `common/string_utils.py` (no bytecode) and compares `chunk_embedding_text(questions, content, label)` with `"None"` | `DataGateTests.test_the_none_test_is_the_vendored_chunk_embedding_text`: `question_kwd=[""]` falls back to content; a markup-only label with empty content embeds as None | R5-M |
| **R6** `fq21_s16` label too wide | V3 count flags carry their request `key`. S16 rows carry `lab_key`. The label applies only when the flag's key is an attributed scroll and `0 < p1 - p2 <= ` the number of attributed scrolls with that key. Other calls fall to the existing rules (`body_difference` or unexplained) | `S16Tests.test_aggregation_counts_the_s16_as_downstream` (another key, or one extra call too many → never `fq21_s16`) | R6-a. A key-only mutant would be equivalent: the count lookup subsumes it |
| **R7** Go index gateway classes | `countBlankText` counts the sidecar's classes: `unembedded` (content `""`, questions missing/null/`[]`, label missing/null/`""`) and `whitespace` (whitespace-only content, no questions, no label). Markup-only is not counted in Go (it needs strip_markup); the comment says so. Kind names and comments corrected | `TestGatewayCountsBlankTextPointsWithoutRefusing`: rows with questions or a label are not counted; an empty label/`[]` counts as none | R7-a, R7-b (Go) |
| **R8** in-memory question blankness | Vendored `is_unembedded_text` and `blank_text_class`: questions blank = None or `[]` only (IsEmptyCondition); label blank = None or `""`. The harness mirror `is_unembedded_payload` matches. The manifest's lab_change was re-recorded (fork digest unchanged) | `test_e6…` (lab): `question_kwd: ""` with empty content is kept | R8-M; E-M5 re-anchored |
| **R9** Go golden skips without WordNet | Kept the `requireWordNetData` convention. The Go half of the shared synonym golden (`TestSynonymLookupMatchesSharedGolden`) runs only with `WORDNET_DIR` set; without it, it skips (see the invocation below) | — | — |
| **R10** update logging | `update()` no longer classifies the partial payload. `_log_cleared_content` logs blank new content by its content alone (`content_cleared`, `whitespace`, `markup_only`), never as unembedded, because the stored questions and label are unknown. Merging with the stored payload would need a scroll by the update's condition, which is not a single cheap read | `test_e7…` (lab): `""` → content_cleared, `" "` → whitespace, `"<br>"` → markup_only, text → nothing; vision index → nothing; the log never says unembedded | R10-M |

### R9: the exact Go invocation (for the ledger)

The pinned offline builder, as in `docker/README.go-lab-build.md`, plus a read-only mount of the lab's NLTK WordNet
(`.runtime/vision/nltk-data/corpora/wordnet.zip`, extracted) and `WORDNET_DIR`:

```
docker run --rm --network none --read-only --user 1000:1000 --cap-drop ALL --security-opt no-new-privileges \
  --cpus 8 --cpuset-cpus 0-7 --memory 12g --memory-swap 12g --pids-limit 256 \
  --mount type=bind,src=/home/jo/rf/ragflow_go,dst=/src,readonly \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/go-mod,dst=/build/go-mod \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/go-cache,dst=/build/go-cache \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/script-cache,dst=/src/.cache \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/cpp,dst=/src/internal/binding/cpp/cmake-build-release \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/bin,dst=/src/bin \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/deps/cl100k_base.tiktoken,dst=/src/ragflow_deps/cl100k_base.tiktoken,readonly \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/native,dst=/home/alice/ragflow-native-libs \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/tmp,dst=/build/tmp \
  --mount type=bind,src=<extracted wordnet.zip>/wordnet,dst=/build/wordnet,readonly -e WORDNET_DIR=/build/wordnet \
  -e GOMODCACHE=/build/go-mod -e GOCACHE=/build/go-cache -e TMPDIR=/build/tmp \
  -e 'GOFLAGS=-p=8 -buildvcs=false' -e GOMAXPROCS=8 -e GOPROXY=off -e GOTOOLCHAIN=local \
  -e MODEL_DIR=/opt/ragflow-deepdoc-models -e DEEPDOC_MODEL_DIR=/opt/ragflow-deepdoc-models \
  -w /src ragflow-go-lab-builder:local /bin/bash -c \
  'bash build.sh --test ./internal/ingestion/forkindex/... ./internal/forkquery/... ./internal/service/nlp/... -count=1'
```

`WORDNET_DIR` is read by `internal/service/nlp/wordnet_test.go` and `synonym_test.go`. The mutation tool's Go group
requires the golden test to report `--- PASS` without `--- SKIP` before mutating.

### Fix round 1 verification

- **Host, every `vision_sidecar/test_*.py`** (`tests_host.log`): Ran 785: 2 failures, 158 skipped.
  - The 2 failures are the same two lab-runtime suites that also fail on the HEAD copy on the host:
    `test_canonical…config_loader` (`StrEnum`) and `test_canonical_index…httpx`.
- **Lab runtime, every `test_*.py`** (`tests_lab.log`; production-harness mount set, `--network none`, read-only):
  Ran 786: 19 failures, 2 errors, 4 skipped.
  - The failures and errors are exactly the classes that fail identically on the HEAD tree in this invocation:
    `test_q1e_window.ProbesScriptTests`/`ProdRoGuardTests` (host shell-tool tests, green on the host) and
    `test_canonical_plan.ForkPlanTests` (crawl4ai, read-only `/root`).
  - Every fix-round test passes, including `test_s6` with the punctuated chunk, `test_e6` and `test_e7`.
- **Go** (`go_unit.log`; the invocation above): forkindex, forkquery (labdata, route, worker) and service/nlp ok.
  - The server was rebuilt (`go_build.log`): LLD 20.1.8 (`go_binary_linker.txt`).
  - `--api`, `--ingestor`, `--admin` and `--syncer --help` each print their usage (`go_binary_help.log`).
- **Mutation** (live tree unchanged after each):

  | check | killed |
  |---|---|
  | `q1e3_prodbug … host` | 45/45 |
  | `q1e3_prodbug … lab` | 25/25 |
  | `q1e3_prodbug … go` | 8/8 |
  | q1e | 53/53 |
  | q1e2 | 65/65 |
  | q1e2b | 148/148 |
  | q1e3 | 140/140 |

  - The first Go run reported R7-a/R7-b INCONCLUSIVE: those mutants did not compile (unused variables). They were
    rewritten to compile, and the full Go group was re-run (8/8).
  - The first host run had DG3 surviving: the new baseline check masked its pin. The pin was made baseline-independent,
    and the host group was re-run (45/45).
- **Vendor:** no `.pyc` in `vision_sidecar/vendor`; `vendor_tool.verify` passes. The manifest's `qdrant_conn.py`
  lab_change carries the new digest and the unchanged fork digest.
- **Production:** not touched in this round. Every data-gate test injects or mocks its callables.
- **Not done in this round:** nothing from R1-R10. The items of §7 above still stand: the re-run block, the criteria
  amendment, the live vLLM probe, the codex review of this diff, commits, worker restarts.

## Fix round 2 (main session, 2026-10-14)

Input: the re-review of fix round 1 in `review_q1e3_prodbug_fix_impl.md` (ACCEPT-WITH-FIXES, F1-F3, all Low). The main
session verified each finding against the code and fixed it.

| finding | change | test | mutant |
|---|---|---|---|
| F1: the oracle key and the reuse check ignored the manifest's other fields (`source_head`, ...) | `materialise_oracle` keys the tree on the whole restored manifest apart from its dependency closure (which the file bytes determine); `_tree_matches` compares the on-disk manifest with it | `OracleTests.test_a_manifest_metadata_change_is_never_served_stale` | F1-a, F1-b |
| F2: the attributed S16 rows still fed the path-level `body_difference` set | `v3_explained` builds `differing` from pairs not attributed `downstream_fq21_s16` | `S16Tests…`: another key and one call too many are `unexplained` against the real gate (a) row | F2-M |
| F3 (and R9): the Go mutants and the WordNet golden needed a session-local builder script | `docker/go-lab-test.sh` (committed): `build.sh --test` in the offline builder with `WORDNET_DIR` from the lab NLTK data; documented in `docker/README.go-lab-build.md`; the Go mutant group defaults to it and refuses a missing builder | `TestSynonymLookupMatchesSharedGolden` PASS (not SKIP) through the wrapper | the Go group, 8/8 |

R1-b was re-anchored to the new `_tree_matches` signature (same mutation).

**Verification (main session).** Summary and mutation logs: `q1e3/verify/prodbug/main_session/`.
- **After fix round 1 (full):**
  - host: Ran 785, 2 failures;
  - lab runtime: every `test_*.py`, Ran 786, 19 failures + 2 errors;
  - the same failures on a `git archive HEAD` copy (host 2/2; lab `test_q1e_window` + `test_canonical_plan` Ran 82, 19 + 2);
  - Go: the three package trees ok through the wrapper;
  - mutation: 45/45, 25/25, 8/8, 53/53, 65/65, 148/148, 140/140.
- **After fix round 2 (targeted):**
  - host: Ran 786, the same 2 failures;
  - lab runtime: `test_q1e3_prodbug test_q1e3`, Ran 124, OK;
  - mutation: host 48/48, go 8/8 through the wrapper with no override, q1e 53, q1e2 65/65, q1e2b 148/148, q1e3 140/140;
  - no `.pyc` in the vendor tree.
- The vendored files and the lab mutation group's inputs are unchanged by this round.

## Lab deploy at c1c88e247 (main session, 2026-10-14; plan §6.2 step 4)

- Build: pinned `git archive c1c88e247` tree in the offline builder (`build.sh --go`), linker Ubuntu LLD 20.1.8
  (`readelf -p .comment`). `ragflow_server` sha256 `9e24ea939b7fd526cb28d7af18c5b5a4e4cb218c20ef56bdc4289af6a1a6b90f`
  (the `2b805` binary, `e7d74608…59054`, is kept as `build/bin/ragflow_server.2b805.bak`). `--api`, `--ingestor` and
  `--admin --help` print their usage inside the app image, the same as the `2b805` binary.
- App image unchanged: no Dockerfile, entity or DAO change since `2b805`; `ragflow-go-lab-app:local` is
  `sha256:ebdc7a26ff2c89b9e4b03f93cb5725973deda55756e89cf133fe937d065ca855` (local build, no registry digest).
- Backup `db-backups/ragflow_go-pre-c1c88-20261014T192511.sql`; no active ingestion task; `--migrate` changed nothing
  (tables, row counts, fork profiles, document configs and settings identical before and after).
- `up -d --force-recreate api ingestor admin` at 19:25 UTC. The API's sidecar workers (`canonical_query`,
  `canonical_admit`, `canonical_validate`) started fresh, so the gateway and the F-Q-21 sidecar now run together.
- Smoke through `POST /api/v1/retrieval`: music 7.1 s, Psychology 5.8 s, TCM 14.1 s, http 200 code 0, 5 chunks each.
  No refusal, error or traceback in the API or ingestor log. The ingestor logs "Admin server is unavailable" every
  3 s: it reports to `0.0.0.0:9381`, and the admin shares only the API's network namespace. The compose file and lab
  config are unchanged since `2b805`, so the warning most likely predates this deploy; the old container's log is gone, so
  this is not confirmed.

## Re-run block `r20261014t201529` (main session, 2026-10-14; plan §6)

Evidence: `q1e3/r20261014t201529/` (each command's invocation is on line 1 of its `<step>.log`, which `.gitignore`
keeps local, as in the matrix run; exit codes in `<step>.rc` are committed; per-case directories
retained under `.runtime/q1e/q1e3/retained/r20261014t201529/`, listed in `retained_index.json`, hash-verified).
Block `fix`, label `FIX`, 25 cases of plan §6.1, bound to `q1e3/cases.json` (`a9fb6285…`), in a separate index
`q1e3/blocks_fix.json` (same reason as the matrix run's deviation 1: three cases overlap the smoke block).
Criteria chain `criteria.json` → `criteria_2.json` → `criteria_3.json` (`993c52eb…`, operator ruling 2026-10-14,
registers `fq19`/`fq20`/`fq21`).

| step | result |
|---|---|
| oracle | `.runtime/q1e/oracle/203de1159d1f9b37/`: differs from the live tree in exactly the five `lab_change` files and `manifest.json`; each restored sha256 equals its `fork_sha256`; dependency closure equal. Mounted by P2 and P4 production |
| data gates | stop `[]`; files equal; graph-row gate 38,796 rows, digest equal; F-Q-21 predicate counts equal on both sides (Psychology 203, TCM 4,083, music 722); one unmatched TCM `None` point, the same id on both sides |
| proof before, probes | written; probes ok (8 socket, 15 process refusals by the guard) |
| enter | all ten steps |
| P1 | ok, 25/25 code 0, no non-2xx (`psy-q7-r1` included: F-Q-19 fixed in the lab); data gates clean |
| P2 | ok, 25/25; seed 3244619130; refusals none; `psy-q7-r1` production `/score` 400 exempt on R alone (candidates 12 1×213, 13 1×266) |
| P3 | ok, 137 stage bodies per side |
| derive-lf | ok; X: `tcm-q1-doc-r0` 8, music 0 |
| P4 | ok on both sides; production seed 374547977; data gates clean |
| probe-rerank | ok, 4 picks; not clean (bytes differ), so live rerank scores stay drift (ruling) |
| live vLLM probe | through `q1e-rerank-egress` in the window (`live_vllm_probe.py`/`.json`): 1×201 → 400 "Failed to apply Qwen2VLProcessor"; 1×200 + 23×411 → 200 with two scores. PASS |
| leave | L1–L10; lab back on binary `9e24ea93…` (api, ingestor), conf `fb1828b7…`, no q1e container or network |
| proof after | equal to before |
| fq20-recompute | one case (`tcm-q1-hl`); the child's seed probe equals P4 production's |
| gate-c-vectors | every id equal |
| acceptance | all 7 fields pass (none vacuous) |
| stores-index | 281 files |

**Compare (partial by design, 25 of 82; `phases_pass` true, `data_gates_pass` true, proofs equal):**

| gate | result |
|---|---|
| (a) Qdrant P2 | 1 passed, 19 downstream, 5 failed. Every outcome equals the matrix run's for the same case; the 5 failures (`mus-q2-r0`, `mus-q5-r1`, `mus-q2-hl`, `all-psyq1-r0`, `mus-q2-doc-r0`) are among the 21 kept-and-explained rows (ruling). No S16 attribution was needed |
| (a) Qdrant P4, encode | 25/25 passed |
| (b) | 83/83 passed (the matrix's 6 F-Q-21 failures are gone) |
| (c) | 29 recorded drift, vectors equal |
| (d) | 24 passed, 1 asserted deviation (`tcm-q1-hl`, F-Q-20, 5 highlight diffs, each reproduced by the seed-pinned recomputation) |
| rerank transcript (d) | 9/9 passed |

Deviation rows: F-Q-19 `asserted_deviation` (`psy-q7-r1`: removed {12, 13}, gate (d) and rerank transcript passed;
`removed` empty on every other case); F-Q-20 `asserted_deviation` (5 passed, `tcm-q1-hl` reproduced); F-Q-21
`asserted_deviation` on all 25 (missing = unexpected = 0 in P2 and P4); F-Q-16 `asserted_deviation` on
`tcm-q1-doc-r0` (X = 8, `lf_gate` passed). Hydration kept: `tcm-q4-r1` 15 of 50 and `mus-q5-r1` 5 of 8 chunks are
empty-content with an image, as in the matrix run.

**Not met: "P1 times show no regression" (§6.3).** P1 request time is 242.9 s against 211.8 s for the same 25 cases
in `r20261013t200939` (+14.7 %; max 23.1 s, `tcm-q4-r1`, against the matrix's 20.5 s). `psy-q7-r1` (+5.2 s) is the
fix working: the rerank now runs instead of failing fast. The rest sits in the text-collection `points/query`, the
leg that carries the F-Q-21 clause. A same-moment A/B on lab Qdrant (`fq21_clause_latency_ab.json`: the recorded body
with and without the clause, alternating, 5 sends each, 1,024 points either way) measures the clause alone:
`tcm-q1-r0` 3.65 → 4.5 s, `tcm-q7-r0` 1.69 → 3.96 s, `tcm-q8-r0` 2.5 → 3.46 s. The largest lab Qdrant request is
7.4 s (6.5 s in the matrix), under production's 10 s client timeout; V3 has no slow or timeout flag. The lab text
collection has payload indexes only on `content_with_weight` (text) and `text_lexical_generation_kwd`; the clause's
`is_empty` conditions on `question_kwd` and `artifact_label` have none. Remedy not chosen (operator decision).

### F-Q-21 latency: attempted remedies (main session, 2026-10-15; operator: "try, but not much effort")

Timed on lab Qdrant with the recorded `tcm-q7-r0` text body (`r20261014t201529/fq21_clause_latency_variants.json`):
no clause ≈1.7 s, full clause ≈3.95 s. Each sub-condition alone costs 1.5–2.7 s, including `is_empty(question_kwd)`,
which matches no point (≈3.2 s, 0 results). Putting the cheap conditions first, the De Morgan form (`should` of
`must_not`), and keyword payload indexes on `question_kwd` and `artifact_label` (created, timed, dropped again; the
schema is back to its two indexes) all leave it at ≈3.9–4.1 s. The cost is the extra filter condition on these
prefetch legs, not one field or a missing index. Two observations: semantically equal filters return different id
lists at limit 1,024 (filtered HNSW is approximate), so gate (b) exactness depends on byte-equal bodies, as it
already does. No query-side remedy found. The structural remedy is to keep the clause's rows out of the similarity
legs at index time (no `dense`/`sparse` text vectors on those points; they stay reachable for scroll and
hydration), which needs an ingest change and a re-index on both sides. Not done; open for the operator.

## Full 82-case matrix `r20261015t082728` (main session, 2026-10-15; plan §6.1 recommendation)

Evidence: `q1e3/r20261015t082728/` (per-case directories retained under `.runtime/q1e/q1e3/retained/r20261015t082728/`,
2,640 files, listed in `retained_index.json`), block `matrix2` (label `MX2`) in `q1e3/blocks_matrix2.json`, bound to
`q1e3/cases.json` (`a9fb6285…`), criteria chain `criteria.json` → `criteria_2.json` → `criteria_3.json`. Lab binary
`9e24ea93…` (c1c88e247) before and after the window. Every phase rc 0; production idle; proof after = before; lab
window digest equal; data gates pass (stop `[]`).

**Verdict: `full_matrix_verdict` true** (82/82 compared, non-partial, `phases_pass` true, acceptance all pass).

| gate | `r20261013t200939` (before the fixes) | `r20261015t082728` |
|---|---|---|
| (a) Qdrant P2 | 10 passed, 51 downstream, 21 failed | 10 passed, 51 downstream, 21 failed — the same 21 cases (kept and explained, ruling) |
| (a) Qdrant P4 / encode | 82 / 82 | 82 / 82 |
| (b) | 284 passed, 6 failed, 4 vacuous | 290 passed, 4 vacuous |
| (c) | 104 recorded drift, 2 vacuous | 104 recorded drift, 2 vacuous |
| (d) | 81 passed, 1 failed | 82 passed |
| rerank transcript (d) | 34 | 34 |
| P1 non-2xx | `psy-q7-r1` `/score` 400 | none |

Deviation rows: F-Q-19 and F-Q-21 `asserted_deviation`; F-Q-20 `passed` (no highlight difference in this run's P4);
F-Q-16 `asserted_deviation`; the rest as in the matrix run.

P1 request time 757 s against 701 s (+7.9 %; max 21.8 s against 20.5 s). Mean per-case ratio: TCM 1.05–1.11 (the
F-Q-21 clause, see the latency section), music 0.95–1.04, Psychology r0 1.03, Psychology r1 and `-hl` 1.31
(`psy-q7-r1` now reranks instead of failing fast). The latency criterion stays not met for TCM; remedy open.

## Run R (main session, 2026-10-18; criteria base `criteria_4.json`)

### Stop `r20261018t082302` and the manifest amendment

Run R `r20261018t082302` (block `runr`, label `RR`, `q1e3/blocks_runr.json`) stopped at the data gates (exit 3): 31
documents of the selection have `update_time` != the manifest's `snapshot_after`. Cause: the operator's F-SET-6
parser_config repair in production (2026-10-16 09:13:32 UTC). Read-only probe (`q1e3/fset6_probe.py`, output
`q1e3/r20261018t082302/fset6_evidence.json`): run/progress/chunk_num equal for 31/31; production's repaired
parser_config equals the lab's with `ext` folded for 31/31. Every other gate passed. The stopped run is kept as
evidence.

Operator ruling (2026-10-18, option 1): a recorded amendment, `q1e3/manifest_amendments.json` (amendment
`F-SET-6-restamp`, 31 documents, `update_time` from → to). Design `q1e3_manifest_amendment_design.md` (review
gpt-6-astra, SHIP WITH FIXES, folded in); implementation merged in `13995792d` (`1d5649da0` + review round 1
`c478f67e3`): `manifest()` applies the file to `snapshot_after` after checking the manifest sha, ids, field, `from`
and `to`; `against_manifest` is unchanged, so an amended document passes only at exactly its recorded `to`; the
data-gates record carries the file's record and `run_references` refuses a phase when the file changed since.
Pins A1-A12, B1-B4, C1, C2a-e, C3, C4, D1 (`test_q1e3.py`); mutants G24-G35. Verification: `test_q1e3` 106 OK;
full mutation check 154/154 killed, live tree unchanged; host discover 922 run, failures=2 (the known baseline);
`vendor_tool.py verify` verified; D1 against the mounted manifest OK.

### Aborted attempt `r20261018t111952` (window enter, lab proxy mount)

Block `runr2` (`q1e3/blocks_runr2.json`). Data gates pass (stop `[]`; `manifest.amendments` = the file's record, 31
documents, sha256 `4f17cd95…`) — the runtime proof of the amendment; proof before idle; probe-sockets ok. Window enter
stopped at profile_start: the q1e lab proxy exited with `ModuleNotFoundError: No module named 'q1e_prodbug'` (step H
`e348d2d33` added the module-level import; the q1e-lab-proxy service did not mount the file; no window had run since).
`leave` restored the lab; its first L9 smoke failed on music because a host-wide OOM at 11:30:53 UTC (a 18 GB
`mempalace` process) killed the lab sidecar workers (oom_score_adj 1000); the retried leave passed L9 on all three
datasets. Fix merged in `eef256269` (`1ec68400a`: the mount, pin `ComposeMountTests` failing on the old compose;
review gpt-6.1-sol SHIP). Evidence: `q1e3/r20261018t111952/`, `q1e3/window/r20261018t111952/`. Run R continues in a
fresh run id and block index.

### Run R `r20261018t114009` (block `runr3`, label `RR`, criteria chain → `criteria_4.json`)

Evidence: `q1e3/r20261018t114009/` (per-case directories retained under `.runtime/q1e/q1e3/retained/r20261018t114009/`, 816 files,
listed with sha256 in `retained_index.json`), window `q1e3/window/r20261018t114009/`, index `q1e3/blocks_runr3.json` (the 25
cases of `blocks_fix.json`), cases `a9fb6285…`. Main checkout HEAD `523359071` during the window (docs-only after the fix merge `eef256269`; `vision_sidecar/` and `docker/` unchanged since it); lab window digest equal (compare `runs.lab_window_digest`).

| step | result |
|---|---|
| data gates | stop `[]`; `manifest.amendments` = `F-SET-6-restamp`, 31 documents, file sha256 `4f17cd95…` |
| proof before / after | production idle both times (active 0); proof equal |
| enter / leave | done (profile, api recreate, probes, smoke); leave L1–L9, lab smoke 3/3 |
| P1–P4, derive-lf | every phase ok, data gate before/after `[]`; P1 all 200/code 0; derive-lf x 0/0/8 (as 10-14) |
| probe-rerank | ok, 4 picks; not clean (bytes differ), live rerank scores stay drift (ruling) |
| live vLLM probe | on `ragflow-go-lab_q1e-egress` (the brief's `container:api` namespace cannot resolve the egress; first try kept as `live_vllm_probe_try1_wrong_network.*`): 1×201 → 400 "Failed to apply Qwen2VLProcessor"; 1×200 + 23×411 → 200. PASS |
| fq20-recompute / gate-c-vectors | ok / 722 ids, all equal |
| acceptance | all 7 pass |
| stores-index | 281 files |

| gate | `r20261014t201529` | `r20261018t114009` |
|---|---|---|
| (a) Qdrant P2 | 1 passed, 19 downstream, 5 failed | identical; the same 5 cases (`all-psyq1-r0`, `mus-q2-doc-r0`, `mus-q2-hl`, `mus-q2-r0`, `mus-q5-r1`; kept and explained, ruling) |
| (a) encode / Qdrant P4 | 25 / 25 | 25 / 25 |
| (b) | 83 passed | 83 passed (remedy-B exclusion: 25 excluded, 0 P3 problems) |
| (c) | 29 recorded drift | 29 recorded drift |
| (d) | 24 passed, 1 asserted | 24 passed, 1 asserted |
| rerank transcript (d) / S24 scope | 9 / 10 passed | 9 / 10 passed |

§6.3: F-Q-19 `psy-q7-r1` removed {12, 13}, every other case unexercised; F-Q-20 5 passed, 1 asserted; F-Q-21 (remedy B,
criteria_4) 25 asserted_deviation, no lab row without evidence text, no P3 problem; `tcm-q4-r1` / `mus-q5-r1` answers still carry hydrated empty-content chunks (15/50 and 5/8 in P1 and P2, as 10-14); P1 request time 230.1 s against
242.9 s (max 21.8 s against 23.1 s), no regression; no failure outside the registered rows; proof after = before.
**Run R passes** (partial block by design: 25/82, `full_matrix_verdict` false as for 10-14).
