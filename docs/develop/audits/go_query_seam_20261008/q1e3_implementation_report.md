# Gate Q1 slice Q1-e3, step 1: implementation report (2026-10-13)

Branch `spike/go-qdrant-rc1`, HEAD `107637749`. Working tree only; nothing committed or pushed. Plans:
`q1e3_plan.md`, amended by `q1e3_plan_v2.md`, `_v2_1.md` and `_v2_2.md` (v2.2 is final for what it names). Reviews:
`review_q1e3_plan*.md`. Evidence: `q1e3/`. Step 1 only: step 0, the code, the tests and mutants, one smoke run. The full
matrix was not run.

## Outcome

- **Step 0 is complete and hit no stop condition.** The manifest was found, the SPLADE snapshot is equal on both
  sides, and every rag/res file the code reads is equal (`q1e3/step0.json`).
- **Built.** The changes cover:
  - labelled stores (`<kind><LABEL>.<run>`, derived kind `F`) with an alias preflight and the block index `q1e3/blocks.json`;
  - the 82-case matrix generator with a per-case field table;
  - one rerank ref, `jinaai/jina-reranker-m0@default@VLLM`, on both sides, with mirrored lab rows;
  - the F derivation, and P4 reading F;
  - the F-Q-16 row and `fq16_drift`;
  - evaluated deviation rows;
  - the data gates (`q1e_data_gates.py`);
  - `criteria.json`, the probe picks, the split compare output with the evidence size rule, the time estimate, and
    window evidence under `q1e3/window/<run>/`.

  Superseded paths were removed: row 98/`"98"`, `ROW98_SQL`, `fork_rerank_from_row98`, `LAB_RERANK_REF`/`PROD_RERANK_REF`,
  `stores_absent`, `dry_run_layout`/`rerun_layout`, `usage_sites_only_313_332` and the single-file `compare.json`.
- **Verification:**
  - host suites: 268 tests OK (`q1e3/verify/tests_host.log`);
  - lab runtime 3.13.11: `test_q1e_prod` + `test_q1e3`, 147 tests OK (`tests_lab_runtime.log`);
  - mutation checks, all killed: `q1e2_mutation_check` 65/65, `q1e2b_mutation_check` 148/148 and the new
    `q1e3_mutation_check` 71/71 (`verify/mutation_*.log`, live tree unchanged in each).
- **Smoke run** `r20261013t101454`. Block `smoke`: Psychology q1–q2 × rerank off/on, plus `tcm-q1-doc-r0`. Every phase,
  every data gate and the acceptance passed. Gate outcomes:

  | gate | result |
  |---|---|
  | (a) encode | 5/5 |
  | (a) Qdrant | 4 downstream, 1 passed |
  | (a) Qdrant, P4 | 5/5 |
  | (c) | 5/5 `recorded_drift`; vectors equal for all 122 ids |
  | (d) | 5/5 |
  | rerank transcripts | 2/2 |
  | **(b)** | **13/15; 2 failed.** Each failure is one exact score tie in swapped order (open question 2) |

  The proof after equals the proof before. **F-Q-16 for the TCM case: `unexercised`** (X empty; see the smoke
  section). Two findings:
  - the rerank probe is **not clean** (open question 3);
  - one bug in my own P4 code was found and fixed (deviation 6).
- **Production:** read-only throughout. 0 refused statements, 0 forwarded writes, `ro` refused 0, storage GET only,
  0 harness socket or process refusals, 0 usage calls. The proof is equal and production read idle at every check.
- **Lab:** `leave` ran L1–L10, and L6 found `D_after == D_before`. Final state:
  - conf sha256 `fb1828b7…094c`, 0640 jo:jo, inode 44046078;
  - no `state.json`, no q1e container, network, listening port or host process;
  - api, admin, ingestor and jina-egress running.
- **Time estimate for the full matrix:**
  - 82 cases ≈ **1.75 h**;
  - the plan's rule of thumb gives 1.82 h;
  - smoke calibration: 2,035 s estimated against 1,903 s measured.

  Decision: **one window**.

## Step 0 (read-only; `q1e3/step0.json`, probe script `q1e3/step0_probe.py`)

| item | result | stop? |
|---|---|---|
| 1 manifest | `/mnt/backup/ragflow-go-lab/exports/2026-10-11-prod4/manifest.json`, sha256 `f725a3d5…0f71f`; 91 documents: music 19, Psychology 17, TCM 55 | no |
| 2 universe | See the universe paragraph below this table. Reachable out-of-universe points: 0/0 everywhere | no (no stop named; decision recorded) |
| 3 structures | All three datasets have identical vision settings on both sides (production `knowledgebase.parser_config`, lab `fork_dataset_profile.parser_config`): `vision_search_stages` 2, quantization none, sparse `sentence_transformers`/`naver/splade-v3-distilbert`, one vision model `jinaai/jina-embeddings-v4@default@HuggingFace`; visual graph only on TCM (`visual_graph_neighbor_k` 2). Predicted for every dataset: (b) `text_dense`, `vision_dense_expr_stage1`, `vision_dense_expr_maxsim`; (c) `vision_sparse`. Never produced: the pooled, 3-stage, bare-MaxSim and sparse-sibling structures. The toolkit is present on both sides (0.2.0), which does not matter at 2 stages. The legacy `ragflow_<tenant>_vision` collection is absent on both sides (R10). Model bases: production `jina-hf-runtime:8080` and `jina-reranker-m0:8000` (both in the harness rewrite map); lab `model-egress:18080` | no |
| 4 segments | The point counts are equal; segments and indexed vectors differ on all three (production 8 segments each; lab music 3, Psychology 3, TCM 19). The sparse leg uses the `idf` modifier on both sides, so (c) is expected to be recorded drift | no |
| 5 SPLADE, rag/res | SPLADE `refs/main` → `2db06b86…`: 10 files, all sha256 equal. rag/res: 16 lab files against production's effective tree `/ragflow-src/rag/res` (production's project base; `PYTHONPATH=/ragflow-src:/ragflow`). 15 are equal. `deepdoc/README.md` (the model card, which no vendored code reads) is absent there and equal in the image tree `/ragflow/rag/res`. Libraries are equal (torch 2.12.1, transformers 5.8.1, sentence-transformers 5.6.0, tokenizers 0.22.2) | no (deviation 2) |
| 6 heading yield | music has 13 gold questions (8 needed); Psychology 0 gold + 8 headings (8 needed); TCM 3 gold + 16 headings after dedup (5 needed). The documents per dataset allow strict subsets | no |
| 7 timings | Q1-e2b Psychology per case: P1 3.5–4.4 s, P2 1.4–2.4 s, P3 1.2–2.7 s, P4 0.3–1.4 s. The exact TCM MaxSim body (R13: TCM's structure is the same 2-stage shape) took 1.6–1.8 s on lab `qdrant-go`, the exact sparse leg 0.8 s. The existing timeouts (300 s per stage request, 300 s per heading page / 1,800 s in total) are far above 3×, so they are unchanged | no |
| 8 rerank resolution | `resolve_model_id` mirrored as SELECTs: provider VLLM → instance `default` (named, **fallback not fired**) → model with the rerank bit; it lands on `2c38846c…`/`29103927…`. The instance stores a key (`keyed` 1). Model extra `{"max_tokens": 3096}`; instance extra `{"base_url": …}` only. The provider-instance config has no `id`, so `llm_service.py:313` writes no usage (expected 0) | no |
| re-snapshot cost | The production DocState of all 91 documents equals `snapshot_after`. The `DatasetState` digests are reproduced exactly by server-side `SHA2` (42 columns × 3, all equal). A port of labdata's `Digester` reproduced TCM's `visual_graph_sources` (`9562e210…`, 314,126 points, 307 pages, 65 s) | no; R2 feasible per phase |

**Universe (item 2).** The literal count of points whose `doc_id` is absent or foreign:

| dataset/leg | production | lab |
|---|---|---|
| music text | 38,753 | 0 |
| TCM text | 314,130 | 314,126 |
| every vision collection | 0 | 0 |

- Every one of those points is a GraphRAG or visual-graph row (`knowledge_graph_kwd` relation/entity/subgraph, no
  `doc_id`, `available_int 0`).
- ~~Every retrieval filter the fork emits carries `must_not available_int < 1`, so none of them is reachable.~~
  **Corrected in fix round 1:** this premise was false. Every `/points/query` body (the chunk-retrieval filters) carries
  that clause, but the S24 visual-graph relation scrolls (`search.py:663-674`) do not, and they read exactly these
  graph rows. See "Fix round 1": the graph-row gate covers them (review finding 1, operator ruling 1).

## Code map (item → change → test / mutant)

Files:
- `vision_sidecar/harness/q1e_driver.py` (most items);
- `q1e_data_gates.py` (new);
- `q1e_lab_window.py`;
- `q1e3_mutation_check.py` (new);
- `test_q1e3.py` (new);
- `test_q1e_driver.py`, `test_q1e_window.py`, `test_q1e_prod.py` (adapted);
- `q1e2_mutation_check.py` and `q1e2b_mutation_check.py` (re-anchored);
- `README.md`;
- `go_lab_rebase_prompt.md` (L14 window bullet).

Mutant ids are from `q1e3_mutation_check` unless marked otherwise.

| item | change | tests (`test_q1e3` unless named) | mutants |
|---|---|---|---|
| Store names (v2.1, R3) | `store_name`/`parse_store_name` (longest kind first). `STORE_KINDS` is prefix-free, and the derived kind `F` starts with a letter no other kind uses. `preflight` resolves every read and write and refuses a name that does not parse back to its own pair (an alias), an existing write and a missing read | `StoreNameTests` (3) | S1, S2, S3 |
| Block index (v2.1 N3/N4, R4, R6) | `blocks.json` holds `runs{rundir, proof}` and `blocks{run, cases, labels{kind}}`; labels are **per kind**, plus `Pstartup`. Commands `blocks add` and `blocks relabel --phase p1\|p2\|p3\|lf\|p4\|p4-prod\|probe`. `open_phase` refuses a block of another run and a non-empty phase directory. `authoritative_blocks` refuses a duplicate case or a missing block. Every phase takes its reads and writes from the index (`p1_modes`, `p2_modes`, `p4_modes`, P3, probe-rerank, `prod-rerun`, compare, `gate-c-vectors`, acceptance) | `BlockIndexTests` (4); `test_q1e_prod.ProdPhaseTests.test_labelled_modes…` | S4–S10 |
| Window precondition (v2.1) | `Window.run_stores()`: SMOKEL/SMOKEM plus every block of the run's L and M under their labels | `test_q1e_window…test_the_run_stores_of_every_block_of_the_run_refuse_enter` | — |
| Case generator (major 4/5/10, partial 16, R12) | `build_matrix`/`matrix_case` give 82 cases with ids `<grp>-q<n>-r0/r1/hl/pg2/ps8`, `all-<grp>q<n>-r*`, `<grp>-q<n>-doc-r*`. Each field records `{value, source: {dialog, column} \| "override", note}`. TCM settings come from `7e44`, `ps8` from `3f2b`, and the three-dataset block from music's dialog. `rerank_candidates_count` is `max(64, page×page_size)` as an override. Psychology's rerank ref is an override. `parse_dialog` admits a `meta_data_filter` of `{}` or `disabled` only. `doc_subsets`/`choose_subset` (top 2 by manifest `chunk_counts`, then the next 2) with the lab API pre-check before the window, and refused while a window is open. `pick_questions` takes gold first, then new headings, and never invents. `heading_questions` skips points without a `doc_id`, and `HEADS_CLIENT` reads retrievable points only. Generated: `q1e3/cases.json`, pre-check `q1e3/precheck/` | `MatrixTests` (7), `test_q1e_driver.CasesTests…same_payload…` | C1–C12; q1e2 D18 (re-anchored) |
| Rerank ref (blocker 2, N11, R9) | One `RERANK_REF` on both sides. Window: `resolve_prod_rerank` (exactly-one-row SELECTs, landing assertion, fallback recorded), `fork_rerank`, `mirrored_extras` (model `max_tokens`/`runtime_model_name`/`profile`; instance `runtime_model_name`/`profile`; base `q1e-model:18102`), the `default` guard, and `profile` in `served_rerank` and `RERANK_FIELDS`. The pre-P1 record covers the served config, production's config, the ids and the `needs_key` deviation. Removed: `ROW98_SQL`, `fork_rerank_from_row98`, `prod_row98`, `planned_rerank`'s row 98 and `model_extra()` | `test_q1e_window`: …`differs_from_production…` (runtime and factory), …`every_buildconfig_extra_key…`, …`existing_default_vllm_instance…`, …`does_not_land…` (3 sub-cases), …`single_active_default_fallback…`, …`served_config_equals_the_fork_config…`; the `q1e_prod_ro.sh` statement test runs the new SELECTs through the guard | q1e2 W12 (re-anchored) |
| F derivation (v2.1, R5, R6, R11) | `derive_filtered` touches only 200 `POST …_vision/points` entries of document_ids cases. It keeps the in-subset points and fails on a missing or non-string `doc_id` or a missing or foreign `kb_id`. Every other entry is copied unchanged, and key, seq, occurrence, status, content type and order are kept. It returns X. `cmd_derive_lf` derives every case of the block (non-document_ids cases as identity) and requires a refusal-free P1 case (`lab_case_refusal_free`: the route turns a gateway refusal into a failed request, `route.go:645-649`). It writes nothing unless every case derives | `FilteredReplayTests` (4) | F1–F9 |
| P4 reads F (R6) | `p4_modes`: production `ro` replays F, the fallback reads `Pstartup`, and `prod-rerun p4` reads the same | `BlockIndexTests…p4_production_reads_f…` | S5, S6 |
| F-Q-16 row and `fq16_drift` (v2.2) | `split_at_s25` gates P2 bodies only up to and including the last S25 fetch. `fq16_drift_rows` lists every later difference with X and the differing values. It is never a gate row. `fq16_row`: `failed` (a lab response names an out-of-subset document, chunks or `doc_aggs`; or the P4 F gate (d, `a_qdrant_p4`, rerank transcript) failed), `unexercised` (X empty), `asserted_deviation` otherwise. X is recomputed from L | `CompareBlockTests` (8) | Q1–Q7, Q9 |
| Downstream needs P4 (major 12) | A P2 `downstream` body fails unless its P4 `a_qdrant_p4` row passed | `CompareBlockTests…downstream_body_needs_a_p4_pass` | Q8 |
| Evaluated deviation rows (blocker 3, N10) | `deviation_rows` computes every row from evidence: index exchange; no query rewrite; usage (0 on the instance path, plus lab D); F-Q-16; legacy ref (from `cases.json`); by-name; F-Q-4 (from step 0's models); `needs_key` (from `pre_p1_check.json`); V3 (`v3_explained` labels each count flag `fq16_consequence`, `body_difference` or `unexplained`); `RAGFLOW_SYMBOL_MAP_PATHS` | `DeviationRowTests` (3), `CompareBlockTests…v3…` | R1–R4 |
| Universe and has_id (N5, R8) | `q1e_data_gates.universe_filter`/`universe_counts`/`universe_ids` (literal and reachable, both sides). `add_has_id` appends to every filter-bearing node at any depth, creates `must_not`, leaves filterless nodes and a bare body unclaused, and works on a copy. `case_stages` adds the clause before keying. P3 records the data-gates record path and sha256, and compare and `gate-c-vectors` rebuild the stages from it | `UniverseTests` (4) | U1–U6 |
| Data gates (data gates 1–3, majors 8/9, R2) | `data-gates`: universe, SPLADE and rag/res per file (`model_files`), and the lab counters against the import's recount; exit 3 on a stop. Re-snapshot (`phase_snapshot`) before and after every block phase, never overwritten: production against `snapshot_after` (DocState, `DatasetState` via `SHA2`, active tasks, dataset tasks, visual-graph source digests); both sides before against after (token_num, counters, reachable universe, lab active tasks). `snapshotted` does not start a phase whose before snapshot failed, and fails a phase whose after snapshot differs | `DataGateTests` (6) | G1–G13 |
| Evidence size rule (minor 14, R14) | `write_json` under `q1e3/`: a file over 1 MB (`compare/<gate>.json` over 5 MB) is retained under `.runtime/q1e/q1e3/evidence/` and committed as a stub `{sha256, size, path}`; `read_json` resolves the stub and checks the sha256. `stores-index` writes `q1e3/stores_index.json` | `EvidenceTests` (2) | E1–E3 |
| Split compare (partial 14) | `compare` aggregates over blocks and runs (each run's proof pair, each block's acceptance, `phases_ok`). Output goes to `compare/<gate>.json` plus `summary.json`; an existing `summary.json` is refused | `test_q1e_prod.CompareTests` (adapted), `OutputFileTests` | q1e2b B43, B65, B70, B77 (re-anchored); S11 |
| Criteria (major 12) | `criteria --out q1e3/criteria.json`, written once (sha256 `ff18845a…`); compare records its sha256 | `EvidenceTests…criteria…` | E4 |
| Probe picks (minor 13) | One rerank-on case per dataset group plus the three-dataset block; at least 1 pick (was 2) | `PicksAndEstimateTests` | P1 |
| Acceptance | `usage_calls_zero` replaces `usage_sites_only_313_332`: 0 calls passes. `block_layout(block, phases)`; a windowed P4 result or a prod-rerun P4 result is chosen by the T4P/T4L labels | `test_q1e_prod.ProbeAndAcceptanceTests` (adapted) | q1e2b B44, B62 (re-anchored) |
| Time estimate (major 11) | `estimate`: the measured components (see the time section), the one-or-two-window decision over 4 h | `PicksAndEstimateTests` | T1 |
| Window evidence (minor 15) | `EVIDENCE = q1e3/window` | full window suite | — |
| P4 phase directories (smoke fix) | `log_line` creates its directory, and `cmd_p4` creates both side directories first | `PhaseDirTests` | L1 |

## SETTLE decisions

- **R4 (retried P2).** Labels are per kind. A retried P2 (`relabel --phase p2`) writes P/R/Pstartup under the new
  label and reads M under P1's label. Pinned by `BlockIndexTests.test_a_retried_p2_reads_p1s_m_under_its_own_entry`.
  S4 (M read under P's label) fails it.
- **R6 (full F).** F is derived for every case, non-document_ids cases as identity. P4 production and
  `prod-rerun p4` read F. The startup fallback is the index's `Pstartup` label, which follows the P2 label.
- **R8 (has_id).**
  - The clause takes Qdrant point ids, not the payload `id`: the union of both sides' ids for each collection.
  - It creates `must_not` when a filter has none, and is added before `stage_request_key`.
  - The bare MaxSim body is predicted absent (step 0 item 3) and would stay unclaused.
  - Clause size per dataset: 0. See deviation 1.
- **R9.** The production lookup is done by SELECTs (fallback **not fired**). `profile` is added to the served config
  and `RERANK_FIELDS`.
- **R10.** The legacy vision collection is absent on both sides. The lab-only `GET …_vision/exists` count flag is
  labelled `fq16_consequence` when X is non-empty.
- **R11.** Copied entries are compared on raw fields, filtered ones on the parsed result
  (`test_every_other_entry_is_copied_byte_for_byte`; F3 re-serialises a non-canonical answer and is killed).
- **R12.** The ≥1-chunk check is a lab API call before the window, with production idle checked first (it encodes on
  production's shared runtime). `cases` refuses while a window is open. All three subsets passed on the first
  candidate.
- **R13.** The N6 body follows TCM's structure (the same 2-stage dense prefetch plus MaxSim).
- **R14.** Committed files are kept under 1 MB in full, `compare/<gate>.json` under 5 MB; larger files become stubs.
  The 1.2 MB literal id list from step 0 is retained under `.runtime/q1e/q1e3/` (sha256 in `step0.json`).

## Deviations from the plan, with reasons

1. **Universe rule (the one change to a specified mechanism; open question 1).** The data gate counts the literal
   out-of-universe points (as specified) and the **reachable** ones (doc_id absent, empty or foreign, and not
   `available_int < 1`). The has_id clause takes the reachable union, which is empty, so P3 bodies are unchanged.
   - Reason: all literal out-of-universe points are GraphRAG or visual-graph rows with `available_int 0`, which every
     retrieval filter already excludes.
   - A literal clause would add 38,757 ids (about 1.5 MB) to every music and TCM text stage body, to exclude points
     the body's own filter already excludes.
   - The mechanism is implemented and tested with non-empty clauses, and the gate fails if the reachable counts change.
2. **rag/res.** `deepdoc/README.md` is treated as not read by code (vendored grep), so it is not a stop. It is
   recorded per tree.
3. **Heading scroll.** It is restricted to retrievable points (`must_not available_int < 1`). TCM's text collection
   holds 314k visual-graph rows without a `doc_id`, which the old unfiltered scroll would have returned (and
   `heading_questions` could not sort). Psychology's q1 and q2 are unchanged from Q1-e2b.
4. **Usage acceptance.** `usage_calls_zero` replaces `usage_sites_only_313_332`. 0 calls is the expected value on the
   provider-instance path (v2.1 N10); the old field read 0 calls as `vacuous`.
5. **Probe picks.** At least 1 pick, one per group (the old code required 2).
6. **Smoke P4 retried under label `SMK2`.** The first P4 aborted before any case: my rewrite of `cmd_p4` no longer
   created `p4_smk/lab`, so logging the first control call raised `FileNotFoundError`.
   - The q1e-lab-proxy mode PUT had been sent. No window was open and no data request reached a server; the next
     phase's mode PUT replaced it.
   - Fixed (`log_line` makedirs, both side directories created up front), pinned (`PhaseDirTests`) and mutated (L1).
   - `p4_smk/` (the idle record and the before snapshot) is kept and never reused.
   - This was the first fix-verify cycle on that issue, and it passed.
7. **Re-snapshot cost.** About 96 s per phase boundary in the smoke (11 boundaries), about 3.2 min per phase. It is
   recomputed at every boundary as R2 specifies.
8. **Absolute `rundir` in `blocks.json`.** The run's directory is stored as an absolute path in the repository.
   Recorded only.
9. **Labels live in the index, not on every command line.** v2.1 says "every phase command takes `--label`". Here the
   labels live in `blocks.json`: phases take `--block`, and a retry uses `blocks relabel --phase …`. The semantics are
   the same (per-kind `(run, label)` read targets, never overwritten); only the interface differs.
10. **`derive-lf` has no re-snapshot.** It is host-only (it reads L and writes F, with no production or lab access),
    so it is not wrapped in the data gate. Every phase that touches production or the lab is (P1, P2, P3, P4,
    probe-rerank, `prod-rerun`).
11. **Library versions** (torch, transformers, sentence-transformers, tokenizers) are recorded in step 0 only; the
    `data-gates` command does not re-record them. They are recorded, not a stop (v2.1 N9).
12. **Compare evidence at full-matrix scale.** `compare/drift.json` is 0.56 MB for 5 cases. At 82 cases it, and
    probably `gate_b.json`, will exceed the 5 MB compare limit and be committed as stubs. The stub path is unit-tested
    (`EvidenceTests`) but has not been exercised on real data yet.

## Smoke run `r20261013t101454` (evidence `q1e3/r20261013t101454/`, window `q1e3/window/r20261013t101454/`)

Sequence:
1. `cases`, `criteria`, `blocks add` (block `smoke`, label `SMK`), `estimate` (full and smoke).
2. `proof before --label SMK`, `probe-sockets` (`ok`: 8 socket and 15 process refusals, all by the guard).
3. `data-gates`: stop `[]`; files equal; lab recount equal; reachable universe 0/0.
4. `enter` (all ten steps; the pre-P1 check passed: served equals production in factory, name, runtime 3096 and
   profile; `needs_key` lab false, production true).
5. P1, P2, P3, `derive-lf`, P4 (retried as SMK2, deviation 6), probe-rerank.
6. `leave` (L1–L10).
7. `proof after`.
8. `gate-c-vectors`, `compare`, `acceptance`, `stores-index`.

Production read idle (`active 0`) at every check. Data gates before and after every phase: no problem.

| phase | result |
|---|---|
| P1 | ok: 5/5 code 0. Psychology 20 chunks, TCM 50. Psychology rerank off 3.3–3.5 s, on 7.7–9.1 s; TCM 11.0 s |
| P2 | ok: refusals none, usage calls 0, `sql.admitted` 81, storage get 77 / HTTP GET 78. `ro` forwarded 66, canned 5, refused 0. Rerank was forwarded twice (production's window differs from M) |
| P3 | ok: 25 stage bodies per side; has_id clause empty (universe record sha256 `9753ebdc…`) |
| derive-lf | ok: X = 0 on `tcm-q1-doc-r0` (identity for the Psychology cases) |
| P4 (SMK2) | ok on both sides. Production `ro` replayed 66 exchanges from F, canned 5, forwarded 0; no replay miss |
| probe-rerank | 1 pick (`psy-q1-r1`). **Not clean:** the two sends' scores differ (max \|Δ\| 6.5e-4) and differ from M |
| compare | See the gate table in Outcome. V3: only count flags on the text scroll key, labelled `body_difference`; no slow or timeout candidate |
| acceptance | `all_pass`: all 7 fields pass. `usage_calls_zero` (0); `zero_forwarded_writes` (167 entries); `ro_refused_zero`; `storage_get_head_only`; `sql_refused_zero` (81 per harness phase); `socket_refusals_only_from_probes`; `process_refusals_zero` |
| proof | after equals before; lab L6 `D_after == D_before` |

Gate (a), Qdrant: the 4 Psychology cases are downstream. Their P4 rows passed, as major 12 requires:
- q1: the scroll reordered;
- q2: lab 2 values, production 1 value, each from its own side's unique answers.

Deviation rows:

| row | outcome |
|---|---|
| index exchange | asserted_deviation |
| no query rewrite | passed |
| usage | passed |
| F-Q-16 | unexercised |
| legacy ref | unexercised |
| by-name | unexercised |
| F-Q-4 | unexercised (one vision model) |
| `needs_key` | asserted_deviation |
| V3 | asserted_deviation (body-difference count flags) |
| `RAGFLOW_SYMBOL_MAP_PATHS` | asserted_deviation |

**The F-Q-16 row for `tcm-q1-doc-r0`: `unexercised`.** The subset is the two TCM documents with the most chunks
(`98f51b90…`, `69f1d25c…`).
- On both sides, both S24 relation scrolls (20 figure names, filtered to `important_kwd visually_similar`) returned 0
  relations. So the expansion fetched nothing by id: there is no S25 entry and X is empty.
- The two subset documents do carry visual-graph relations: 26,066 and 25,453 rows. 54 of the 55 TCM documents have
  some (`q1e3/tcm_visual_graph_relations.txt`).
- The stored entity names have the same `fig:<doc>:<page>:<id>` format as the queried ones. So this question's top
  vision hits simply have no visually-similar edges.
- The P4 F gate passed in full: `d` and `a_qdrant_p4` passed.

Gate (b) failures (open question 2):
- `text_dense` of `psy-q1-r0` and of `tcm-q1-doc-r0`: 1,024 identical ids and identical per-id scores, with two
  adjacent positions swapped.
- Both swapped points carry bit-identical scores (0.6830484 and 0.66829276). This is Qdrant's order among exact ties,
  which follows the segment layout (production 8 segments, lab 3 and 19). It is not a data or code difference.
- The same Psychology stage passed in Q1-e2b, so the tie order is not even stable across runs.
- `criteria.json` registered (b) as exact, so they stay `failed`. I did not change the rule.

## Time estimate (`q1e3/estimate.json` before the smoke, `q1e3/estimate_after_smoke.json` after)

- Basis (smoke and step 0):
  - per request, rerank off: Psychology 3.5 s, music 4.2 s, TCM 11.0 s, three datasets 13.0 s (not measured: TCM's
    cold ledger value);
  - rerank on adds 5.0 s; P2 ≈ 0.95 × P1; P3 8.5–10 s per case; P4 3 s per case;
  - 6 s of control calls per case and phase;
  - re-snapshot 96 s per boundary × 2 × 5 phases;
  - enter 170 s, leave 110 s;
  - 3 harness start-ups; proofs, probes and gates 300 s.
- **Full matrix (82 cases):** 6,304 s ≈ **1.75 h**. The plan's rule (10 s × 2 sides × 4 phases) gives 6,560 s.
- **Decision: one window** (under 4 h).
- Calibration: the same model gives 2,035 s for the 5 smoke cases. Measured proof-before → proof-after: 1,903 s,
  including the aborted P4's extra snapshot.

## Verification

- **Host:** `cd vision_sidecar && python3 -B -m unittest test_q1e_servers test_q1e_driver test_q1e_window test_q1e_prod
  test_q1e3` → Ran 268, OK (`q1e3/verify/tests_host.log`).
  - One earlier full run had a single failure in
    `test_q1e_servers.WindowTests.test_a_second_end_while_the_first_drains_is_refused_and_the_next_window_is_intact`.
  - None of the server files changed (`git diff` empty), the test passed 5/5 when run alone, and the full run
    afterwards was green. I record it as a timing-dependent flake, not as fixed.
- **Lab runtime** (3.13.11, `--network none`): `test_q1e_prod test_q1e3` → Ran 147, OK.
- **Mutation:**
  - `q1e2_mutation_check` 65/65. Re-anchored: D18, now one ref on both sides; W12, now a factory mismatch.
  - `q1e2b_mutation_check` 148/148. Re-anchored: B43, B44, B62, B63, B65, B70, B77, B78.
    - B65 first survived: `vector_evidence`'s run check had become dead, because compare keys the evidence by run.
    - The dead check is removed, and the mutant now targets compare's run filter.
  - `q1e3_mutation_check` 71/71.
    - Four survived on the first run: S2 and F3 were equivalent on the fixtures of the time; S11 and G1 lacked a
      distinguishing case.
    - Distinguishing cases were added, and all four are killed.
  - The live tree is unchanged after each check.
- **Secret scan** (`q1e3/verify/secret_scan.json`, file names and counts only): 16 values (MySQL root, the MinIO pair,
  every secret-keyed conf value) over 356 files (the `q1e3/` evidence, `.runtime/q1e/q1e3/`, every `*.r20261013t101454`
  store).
  - 0 hits for the passwords and the other conf secrets.
  - Hits only for the 1-character `api_key` placeholder and the MinIO user, a common word that appears in document
    text in F stores. Neither `harness_conf.yaml` has a MinIO user line.
- **Evidence size:** no file under `q1e3/` is over 1 MB (largest: `compare/drift.json`, 0.56 MB); the directory is
  7.9 MB.

`vision_sidecar/` is live-mounted into the lab ingestor. Only `harness/`, the test files and `README.md` changed, and
the ingestor imports none of them.

Left for the review (cosmetic, no behaviour):
- the model-rewrite fixture in `test_q1e_prod.py:240` still names the old `jinaai/jina-reranker-m0___VLLM` with
  `"id": 98`; it tests the rewrite adapter, not the rerank row;
- the `q1e_prod_ro.sh` statement test in `test_q1e_window.py` still also runs the old Psychology-only dialog query.

## Production bug register

No new production-code bug was found in this step. The one defect found during the smoke was in my own harness code
(deviation 6). F-Q-16 is the pre-registered fork defect, already fixed in the lab gateway, and was not exercised here.
`docs/develop/production_bug_register.md` is unchanged.

## Open questions for the main session

1. **Universe rule (deviation 1).** Should the has_id clause cover only reachable out-of-universe points (current:
   empty), or the literal set the plan names (38,757 ids, about 1.5 MB per music/TCM text stage body)?
2. **Gate (b) ties.** Two exact-score ties swapped in the smoke. Should (b) compare the members of an exact tie group
   as a set? (The ids and the score sequence are identical.) This needs an operator ruling and a criteria amendment
   before the full matrix; otherwise text_dense (b) rows can fail on tie order alone.
3. **Rerank determinism.** The probe was clean in Q1-e2b and is not clean now (max \|Δ\| 6.5e-4). Possible causes are
   production reranker load or batching. Under the criteria, live rerank scores are drift. Should the full matrix keep
   that rule?
4. **F-Q-16 coverage.** With the top-2-by-chunks subset and TCM gold q1, S24 found no visually-similar edges, so
   F-Q-16 was unexercised. The full matrix's TCM document_ids cases (q1–q2, rerank off/on) may all come out
   `unexercised`. Should the subset rule prefer documents whose top hits have visually-similar edges to documents
   outside the subset? That would be a plan change.

## Not done

- The full matrix (not in this step).
- The `codex-code-reviewer` diff review, which is the next step before the full matrix.
- `q1e_report.md`, the L30 amendment and the ledger checkpoint (all after the full matrix).

## Fix round 1 (2026-10-13): plan v2.3 and the step-1 review

Contract: `q1e3_plan_v2_3.md`, which carries the operator rulings of 2026-10-13 and the fixes for `review_q1e3_step1.md`
(Codex: REWORK, 14 findings, verified by the main session).

This round opened no lab window and ran no new production phase. All production access was read-only, each step
under `timeout` and after an idle check:
- G0 and the data gates: SELECTs through `q1e_prod_ro.sh`, scrolls and counts on 127.0.0.1:6333, `docker exec` reads;
- the regenerated matrix: production's gold set and dialogs.

The matrix pre-check is a lab API call outside any window. It encodes 2 questions per dataset through `model-egress`
on production's shared runtime, as in step 1. Logs: `q1e3/verify/fix1/`. Nothing committed.

### Outcome
- **Every v2.3 item is implemented, with tests and mutants.**
  - Host: 286 tests OK.
  - Lab runtime (3.13.11): `test_q1e_prod` + `test_q1e3`, 164 OK.
  - Mutation checks, all killed: `q1e2_mutation_check` 65/65, `q1e2b_mutation_check` 148/148, `q1e3_mutation_check`
    102/102 (up from 71).
- **G0: neither side can select TCM's config for the three-dataset cases.** Music therefore does not join the
  graph-row gate, and the matrix stays as it is (`q1e3/fix1/data_gates/data_gates.json` `g0`).
  - Production's `SELECT * FROM knowledgebase WHERE id IN (…)` (the fork's `get_by_ids`, no ORDER BY) returns
    Psychology, TCM, music. Its plan (`DESCRIBE`) is a range scan on PRIMARY, so primary-key order.
  - The lab worker's adapter sorts by id (`canonical_query.py` `kb_get_by_ids`), over the Go route's rows
    (`route/store.go` `ORDER BY k.id`).
  - So `parser_configs[0]` is Psychology's on both sides (`visual_graph_enabled` false), and no S24 runs for the
    three-dataset cases.
  - Recorded caveat: production's order rests on that plan, not on an ORDER BY.
- **Graph-row gate (TCM): passed.** 38,796 visually-similar relation rows on both sides. The digest over (id,
  from_entity_kwd, to_entity_kwd, important_kwd, weight_int, source_id) is `ada7b69e…` on both sides. The lab's
  `visual_graph_sources` equals the manifest's.
  - For the record, outside the gate: music holds 3,484 such rows in production and 0 in the lab (part of the 24,014
    production-only graph rows; the F-e import gap named in v2.3).
- **Universe, split, both sides:**

  | dataset | side | literal | graph | plain | reachable |
  |---|---|---|---|---|---|
  | TCM | production | 314,130 | 314,126 | 4 | 0 |
  | TCM | lab | 314,126 | 314,126 | 0 | 0 |
  | music | production | 38,753 | 24,014 | 14,739 | 0 |
  | music | lab | 0 | 0 | 0 | 0 |
  | Psychology, every vision collection | both | 0 | — | — | 0 |

  Every count now enters each snapshot comparison. The data gates passed with stop `[]`, files equal, the lab selection
  equal, and the recount equal.
- **New TCM subset** (ruling 4, `q1e3/cases.json`): `9af98282…` and `f9478b05…`, replacing `98f51b90…` and `69f1d25c…`.
  - Shares of each document's figures with an edge to another document's figure: 1,432/1,433 = 0.9993 (2,606 edges)
    and 2,029/2,032 = 0.9985 (3,657 edges).
  - 35 of 55 TCM documents have such a figure.
  - The ranking is recorded in `cases.json` (`tcm_cross_document_ranking`), and each case's `document_ids` field note
    names the rule.
  - The pre-check passed on the first candidate (50 chunks for q1 and q2).
  - Only the four TCM `document_ids` cases changed. The questions are unchanged.
  - The step-1 file is kept as `cases_step1.json`, the one the smoke ran; its pre-check is in `precheck_step1/`.
  - Observation: `9af98282…` has a near-duplicate sibling `9a20eeb8…` (same chunk count, third in the ranking). Its
    cross-document neighbours are likely there, outside the subset, which favours a non-empty X.
- **`criteria_2.json`** (sha256 `ddf2aa7e…`) amends `criteria.json` (`ff18845a…`).
  - Ruling: "2026-10-13 operator: exact-score tie groups in gate (b) compare as sets; order free within a run of
    bit-identical scores".
  - Changed key: `gate_b.exact_tie_order`, from null to `set`. Null because `criteria.json` predates the key; its
    absence means `exact`.
- **Smoke re-evaluation under `criteria_2.json`:** `r20261013t101454/compare_criteria_2/`, labelled as such and as
  partial (5 of 82 cases compared). The original `compare/summary.json` is byte-unchanged (sha256 checked).
  - (b) is 15/15: the two `text_dense` rows (`psy-q1-r0`, `tcm-q1-doc-r0`) pass with `tie_groups_reordered` 1.
  - Every other gate, the acceptance and the proof are unchanged.

### Findings → change → test / mutant

| # | change | tests (`test_q1e3` unless named) | mutants (`q1e3_mutation_check`) |
|---|---|---|---|
| 1, ruling 1 | Graph-row gate: `graph_filter`, `graph_digest`, `graph_values`, `graph_problems`, `lab_visual_graph_sources` (the manifest anchor), `gated_datasets`. The data gates stop on a difference. Universe counts are split into literal, graph, plain and reachable, and all of them enter every snapshot comparison. The docstring and `universe_rule` say "reachable by the chunk-retrieval filters (available_int clause); S24 reads graph rows and is covered by the graph-row gate". G0 (`g0`, `first_vision_config`). The report line 84 is corrected | `DataGateTests`: graph gate and manifest anchor, graph digest fields, G0 (unsorted input, TCM-first case) | G14, G15, G18, G22, G23 |
| 2 | Coverage: an `unexercised` row (reason "no block") for every case without a block. `coverage {cases, compared, missing, partial, full_matrix_verdict}` goes into summary.json. An explicit `--blocks` subset is partial | `CoverageAndRowOrderTests` | V1, V2 |
| 3 | Snapshot anchoring: `run_reference` (the run's latest `after`, else the data-gates snapshot) is passed into `phase_snapshot`. Every `before` is compared against it, every `after` against its `before`. The data-gates record carries the reference snapshot | `DataGateTests…phase_snapshot…` | G19 |
| 4 | `lab_snapshot` reads every document the selected datasets own. `lab_selection_problems` checks the dataset set, the documents per dataset (ownership), and chunk_num/progress against `snapshot_after` before the recount | `…lab_selection_and_snapshot_after…` | G16, G17, G10 |
| 5 | `snapshotted`: the body runs in try/finally, the `after` snapshot always runs, and the body's error is recorded. `phase_snapshot` turns any exception into a problem | `…phase_snapshot…` (TimeoutExpired; a raising body still gets `after`) | G20, G21 |
| 6 | `fq16_row` checks the F gate before the empty-X branch | `CoverageAndRowOrderTests…failed_f_gate…` | V3 |
| 7 | The index stores `rundir` relative to the repository. `resolve_rundir` refuses an absolute path (even inside the repository) and a path that leaves it. `q1e3/blocks.json` is rewritten | `RundirAndProvenanceTests` | R7, R8 |
| 8 | New mutants on the window tests: W-a (`runtime_model_name` not mirrored), W-b (the guard reads nothing), W-c (the landing check off), W-d (fallback with two active instances). S1/S2 are replaced by S0 (a prefix kind added to `STORE_KINDS`) | `test_q1e_window`: the fallback test adds a two-active case; the guard test asserts the failing step | W-a–W-d, S0 |
| 9, ruling 2 | `criteria --amends --ruling --set` writes `criteria_<n>.json` `{amends: sha256, amends_path, n, ruling, changed, registered}`. `criteria_chain` verifies each hash, refuses an amendment registered after a block's first phase began (its P1 idle check) that carries no ruling, and records every hash. `compare --criteria` takes the chain in order. The gate (b) tie rule is read from the key `gate_b.exact_tie_order` (`tie_runs`/`tie_order_equal`: run scores, positions and member sets equal, order free inside a run; `tie_groups_reordered` recorded) | `CriteriaChainTests`, `TieRuleTests`, `TieRuleThroughCompareTests` | K1–K6 |
| 10 | `f_provenance`: P4 refuses an F not derived from the block's current L; compare fails gate (d) with `F.derived_from` | `RundirAndProvenanceTests…f_must_be…`, `CompareBlockTests…derived_from_another_l…` | R10 |
| 11 | `split_at_s25` boundary | `SplitBoundaryTests` (the S25 body itself gated; the last S25 splits) | B1, B2 |
| 12 | The row-98 rewrite fixture is now the provider-instance shape (`test_q1e_prod.ModelRewriteTests`). The stale Psychology-only dialog statement is dropped; the guard test runs the G0 statements instead | `test_q1e_prod`, `test_q1e_window` | (q1e2b H16 unchanged) |
| 13 | `s_db_change` re-reads the lab's VLLM instances right before its first write and refuses a `default` one | `test_q1e_window…db_change_rereads…` | W-e |
| 14 | `index_add_block` refuses a differing proof label for an existing run | `RundirAndProvenanceTests` | R9 |
| ruling 4 | `cross_document_ranking`, `ranked_subsets`, `TCM_SUBSET_RULE`. `cases --data-gates` requires the TCM graph gate to have passed, and records the ranking and the rule | `RankingTests`, `FixtureAndMatrixTests` | N1, N2 |

Other changes:
- `q1e2_mutation_check` now copies `q1e_data_gates.py`, because the window test imports it. Its first fix-round
  baseline was inconclusive on that import; re-run after the fix, 65/65.
- `test_q1e3`'s rundir test skips the "leaves the repository" sub-case when `REPO` is `/`. The lab image mounts the
  sidecar at `/sidecar`, where no path can leave `/`. The host run covers that sub-case, and R8 is killed there.
- Tests that need a run directory create it under the git-ignored `.runtime/q1e-tests/` and remove it.

### Not done in this round
- No lab window, no new production phase, no full matrix.
- The Codex re-review of the fix diff and the local commit are the next steps (v2.3 "Process").
- The ledger F-e entry for the music graph-row import gap belongs to the slice's ledger checkpoint, after the full
  matrix.
- If F-Q-16 comes out `unexercised` in the full matrix, the final report must state that Q1-e3 does not prove it and
  that the gateway unit tests remain its proof (v2.3).


## Fix round 2 (2026-10-13): `review_q1e3_fix1.md`

Review: Codex plus an in-model pass, verdict REWORK, 10 findings; the main session verified #1, #2 and #4. Every fix
stays inside v2.3's mechanisms. This round opened no lab window and ran no new production phase.

The only production-touching step was the `cases.json` regeneration finding 6 required:
- production's gold set and dialogs, read-only and idle-checked;
- the lab API pre-check outside any window, which encodes 2 questions per dataset on production's shared runtime.

Every other read was lab-side and read-only (the figure entity scroll on `qdrant-go`). Logs: `q1e3/verify/fix2/`.
Nothing committed.

### Outcome
- **All 10 findings are fixed, each with a test and a mutant.**
  - Host: 294 tests OK.
  - Lab runtime, with the exact read-only invocation (logged as the first line of
    `verify/fix2/tests_lab_runtime_readonly.log`: `--read-only --tmpfs /tmp`, the sidecar, `/lab-python` and the
    site-packages mounted `:ro`): `test_q1e_prod` + `test_q1e3`, 172 tests OK.
  - Mutation checks, all killed: `q1e2_mutation_check` 65/65, `q1e2b_mutation_check` 148/148, `q1e3_mutation_check`
    118/118 (16 new: F2-1 to F2-16).
- **Snapshot anchoring (the second fix-verify cycle on it).** I judge the design sound now:
  - Every `before` is compared against the data-gates snapshot, always, and against the latest clean `after`.
  - An `after` with problems is never a reference. A drift seen once therefore fails every later `before` of the run,
    retries and relabelled phases included, until it reverts.
  - Bounded by design: drift that appears and reverts between two boundaries is not seen.
  - Each window's run has its own data gates. They re-anchor production to the manifest and re-check the lab against
    the selection and the recount, but a second run's snapshot is not compared with the first run's.
- **The TCM pair changed (finding 6), so `cases.json` was regenerated** (sha256 `9158e52f…`; the fix-1 file is kept as
  `cases_fix1.json`, `6c46a454…`, with `precheck_fix1/`).
  - The share's denominator is now each document's whole figure population, from the visual-graph figure entity rows
    (35,088 TCM figures).
  - The kNN premise does not hold: 5,690 TCM figures have no visually-similar edge. Every edge's figure is in the
    population (`outside_population` 0).
  - The new top pair is `9a20eeb8…` (1,433/1,444 = 0.9924) and `9af98282…` (1,432/1,445 = 0.9910). The pre-check
    passed (50 chunks for q1 and q2).
  - **Operator question:** these two are near-duplicate documents (same chunk count 1,442). Of their 2,671
    cross-document edges, 2,540 run between the two and only 131 leave the subset. The fix-1 pair (`9af98282…` +
    `f9478b05…`) had 6,261 edges leaving it. The ruling's rule, applied as specified, therefore makes a non-empty X
    less likely. I applied it unchanged.
- **The smoke block is bound** to `cases_step1.json` (sha256 `977823cb…`) in `blocks.json`, with a note: its P1 ran that
  file.
- **The re-evaluation under the binding** is `r20261013t101454/compare_criteria_2b/`. `summary.json` records
  `cases_file`.
  - (b) is 15/15 under `criteria_2.json`.
  - The new `s24_scope` row fails `tcm-q1-doc-r0`: the step-1 run's data gates predate the graph-row gate.
  - The per-run `data_gates` row fails (no graph-row gate, no reference snapshot), so `data_gates_pass` is false. The
    compare is partial (5 of 82).
  - F-Q-16 is unexercised; the proof is equal.
  - The earlier `compare_criteria_2/` stays in place, unchanged: compare outputs are never overwritten, and it is the
    record fix round 1 reported. It predates the binding and the fix-round-2 rows, and `compare_criteria_2b/`
    supersedes it, as its label says.

### Findings → change → test / mutant

| # | change | tests (`test_q1e3` unless named) | mutants (`q1e3_mutation_check`) |
|---|---|---|---|
| 1 | `run_references` returns the data-gates snapshot (always) plus the latest clean `after`. `phase_snapshot(references=[…])` compares a `before` against each reference. `block_phases_ok` reports P1, `derive-lf` and the probe as well as P2/P3/P4 | `ReferenceTests…drifted_after…` (the drifted `after` is excluded; a retry's `before` fails against the data gates; a clean `after` joins), `ScopeAndPhasesTests.test_phases_ok_covers_p1` | F2-1, F2-2, F2-14, G19 |
| 2 | `gates_record`: `open_phase` (every phase, `derive-lf` and `prod-rerun` included) refuses a missing record or a non-empty `stop`. P3 checks it again before the has_id read (already covered by `open_phase`, so no separate mutant). Compare adds a per-run `data_gates` row (present, stop empty, graph-row gate, snapshot), and `coverage.full_matrix_verdict` requires it | `BlockIndexTests…failed_data_gate…`, `CoverageAndRowOrderTests` (verdict needs the row) | F2-3, F2-4, F2-10 |
| 3 | `blocks add` records `cases_file {path, sha256}`; a block without one is refused. `check_cases_binding` runs in `open_phase` (every phase and `derive-lf`), compare (every block), acceptance and `gate-c-vectors`. `summary.json` records `cases_file`. The smoke block is backfilled | `BlockIndexTests…another_cases_file…`, `CriteriaBaseAndCompareInputTests…binds_the_cases_file…`, `RundirAndProvenanceTests` | F2-5, F2-6, F2-9, F2-16 |
| 4 | `criteria_chain`: the base's `registered` must be earlier than every block's first phase, and the base carries no `amends`. `compare` exits without `--criteria` unless the compare is partial (`--blocks`) | `CriteriaBaseAndCompareInputTests` | F2-7, F2-8 |
| 5 | Test isolation: `test_q1e3.Isolated` (every class) and `test_q1e_prod.IsolatedRepo` (the compare and output tests) patch `drv.REPO`, `STORE_ROOT`, `EVIDENCE_ROOT`, `INDEX_FILE`, `RETAIN_ROOT` and `WINDOW_EVIDENCE` to a mkdtemp. The `../outside` skip is dropped. The suites pass with the sidecar mounted read-only | the whole of `test_q1e3`; `test_q1e_prod` compare tests | (all of `q1e3_mutation_check` runs on isolated tests) |
| 6 | `figure_population` (entity rows, `entity_type_kwd` figure) and `figure_entity_filter`. `cross_document_ranking(relations, doc_ids, population)` divides by the population and records `figures_with_edges` and `outside_population`. `cases` scrolls both row sets and records `figure_entities_read`. The rule text names the population | `RankingTests` (including an isolated-figure test: 1 of 100 against 1 of 10) | F2-15 |
| 7 | `s24_scope_row`, from `relation_scroll_kbs`: every L/P relation scroll (text collection, `knowledge_graph_kwd` relation) must keep its `kb_id`s inside the run's `graph_gate.datasets`. Without a graph-row gate record the row fails; a case without S24 is unexercised. A new gate list `s24_scope`, with coverage rows | `ScopeAndPhasesTests…relation_scroll…` | F2-11, F2-12 |
| 8 | The data-gates record's `graph_gate.datasets` reaches `phase_snapshot(gated=…)`, and from there `take_snapshot` | `ReferenceTests…gated_datasets…` | F2-13 |
| 9 | The amendment chain walk reads through `read_json` (`with open`) | `CriteriaChainTests` | — |
| 10 | The `"id": 98` fixture in `test_q1e_prod.InstallTests` uses the provider-instance shape (no id, `jinaai/jina-reranker-m0`) | `test_q1e_prod` | — |

Re-anchored: q1e2b B43 (`block_phases_ok`), q1e3 S11, G19, G21.

### Not done in this round
- No lab window, no production phase, no full matrix.
- Next: a Codex re-review of the fix-round-2 diff, then the commit, then the full matrix in one window.
- **Operator decision before the full matrix:** keep the population-based TCM pair (two near-duplicates, 131
  cross-document edges leaving the subset), or amend ruling 4 to exclude near-duplicate documents or to rank by edges
  leaving the candidate subset.

### v2.4: the TCM pair rule (`q1e3_plan_v2_4.md`)

**Code.** `pair_ranking` replaces the per-document ranking and `ranked_subsets` (one path).
- **Candidates and score:** every unordered pair of TCM manifest documents (1,485). The score is the count of
  visually-similar edges, either direction, between a figure of either pair document and a figure of a document outside
  the pair: `deg(a) + deg(b) - 2·w(a,b)` over the cross-document figure edges. Edges between the pair and within one
  document do not count.
- **Tie-break:** the share of the pair's figure population (the entity rows) with at least one such edge, then the doc
  ids.
- **Selection:** `cases` tries the pairs in ranking order through the existing ≥ 1-chunk pre-check.
- **Record:** the top 10, with score, share, leaving figures and intra-pair edges, and the rule text, in `cases.json`
  under `tcm_pair_ranking`.

**Tests.** `RankingTests` (2 tests) uses a fixture where the mutually linked pair has the highest raw degree, and two
pairs tie on score and split on share.

**Mutants.** All killed:
- V24-1: an intra-pair edge counted as leaving;
- V24-2: per-document scoring (`max(deg)`);
- V24-3: the ids before the share.

N1 and F2-15 targeted the removed per-document code and are dropped.

**Regenerated `cases.json`** (sha256 `a9fb6285…`; the fix-2 file is kept as `cases_fix2.json`, with `precheck_fix2/`).
The chosen pair is `69f1d25c…` + `9a20eeb8…`: score 6,325, share 0.853, 0 intra-pair edges. The pre-check passed on
the first pair. Only the four TCM `document_ids` cases changed.

| subset | from | edges leaving the pair (v2.4 score) |
|---|---|---|
| `98f51b90…` + `69f1d25c…` | step 1 (chunk count); the smoke ran it | 4,428 |
| `9af98282…` + `f9478b05…` | fix round 1 | 6,261 |
| `9a20eeb8…` + `9af98282…` | fix round 2 (per-document share) | 131 |
| **`69f1d25c…` + `9a20eeb8…`** | **v2.4** | **6,325** |

**Verification** (`q1e3/verify/fix2b/`):
- host: 294 tests OK;
- the read-only lab-runtime invocation: 172 OK;
- `q1e3_mutation_check`: 119/119 killed.

The source change touches only `pair_ranking`, `TCM_SUBSET_RULE` and `cmd_cases`. The other two checks were not
re-run; their anchors are untouched.

Read-only lab scrolls were the only Qdrant access. The pre-check is a lab API call outside any window, with
production's idle state checked first. No window was opened, and nothing was committed.

## Fix round 3 (2026-10-13): `review_q1e3_fix2.md`

Review: Codex plus an in-model pass, verdict REWORK, 8 findings; the main session verified findings 1-3 in code.
Host-only round: no lab window, no production phase, no production or lab container access. Nothing committed.

### Outcome
- **The route "a phase failed its data gate (or failed) → the final verdict fails" is now one piece.** It was split
  across `block_phases_ok` (informational, blocks.json only), `full_matrix_verdict` (coverage and gate rows only) and
  `phase_evidence` (`aborted` only). Now:
  - `phase_result_row(path, side=None, gated=True)` reads one result file into `{result, ok, aborted,
    data_gate_before, data_gate_after, pass}`; `pass` needs `ok` true, no `aborted`, and both gate lists empty (`[]`;
    a missing data gate on a snapshotted phase never passes; derive-lf, which runs under no snapshot, is `gated=False`).
  - `block_phase_results(block)` reads every result the block's compared stores depend on: P1, P2, P3, derive-lf, the
    probe, and P4. When T4P's label equals T4L's, the windowed `p4_<T4L>/result.p4.json` is `p4`. When they differ
    (`blocks relabel --phase p4-prod` + `prod-rerun p4`), the windowed result is read as `p4_lab` (its `lab` side's
    ok/aborted, with the windowed result's own `data_gate`) and the rerun's `p4_<T4P>/prod/result.p4.json` as
    `p4_prod`. A windowed result that aborted before its sides ran has no `lab` key and never passes.
  - `compare` records `phases` (the rows) and `phases_ok` (every row passes) per block; `coverage.phases_pass` is the
    conjunction over blocks, and `coverage.full_matrix_verdict` requires it. `split_compare` copies `phases` and
    `phases_ok` into `summary.json`.
  - One vacuous case, found at the pre-handback check: `probe-rerank` refuses a block without a rerank-on case (no
    pick, `DriverAbort` before any result), and the planned `highlight` and `page2` blocks (6 cases each) have none.
    With the block's cases known (compare passes them), a *missing* probe result passes vacuously for such a block
    only, marked `unexercised`; with a rerank-on case, or when the cases are unknown, it fails. derive-lf needs no
    such rule: it writes a result for every block (non-document_ids cases are copied unchanged).
  - `phase_evidence` reads the same row for every acceptance phase (`ok`, `aborted`, both gate lists) and, for a
    prod-rerun P4, also the windowed P4's lab-side row (`block_layout` records it as `phases.p4.windowed`). A ro-only
    phase (P3) whose row fails breaks the acceptance evidence too. The former `aborted` check was folded into the row
    (one path); the acceptance fixtures in `test_q1e_prod` carry `ok` and `data_gate` as the phases write them.
- `first_phase_start` takes the earliest idle-check time over every `p1`/`p1_<label>` directory of the run
  (`p1_directories`), so a relabelled, retried P1 keeps the original start for the criteria base and amendment checks.
- `pair_ranking` sorts on the exact share (`fractions.Fraction`) and rounds only the recorded value.
- `q1e_data_gates`: the module docstring and `run_references` say what runs (the data-gates snapshot always, the
  latest clean `after` as a redundant, informational second reference); `run_references` also walks
  `<phase>/prod/resnapshot_after.json` (a prod-rerun's `after`).
- The pre-check record's `rule` is per dataset (`precheck_record`: `SUBSET_RULES[ds]` + the pre-check loop text);
  `cases.json`'s `document_subset_rules` uses the same texts. The existing `precheck/document_ids_precheck.json` is
  not regenerated (it would need a lab API call); its one-text `rule` is superseded by this code for the next run.
- The cases-binding checks in `acceptance` and `gate-c-vectors` have tests (a differing cases file with the same ids,
  `prod_idle` and `gate_c_vector_rows` stubbed so no production call can happen under a mutant) and mutants.

### Findings → change → test / mutant

| # | change | tests (`test_q1e3` unless named) | mutants (`q1e3_mutation_check`) |
|---|---|---|---|
| 1 | `block_phase_results`: both P4 results when the labels split (`p4_lab` from the windowed result's lab side with its data gate, `p4_prod` from the rerun); `block_layout` records the windowed result for the acceptance; `phase_evidence` reads it | `PhaseRouteTests.test_a_split_label_p4_reads_the_windowed_result_too` (a drifted windowed `after` with a clean rerun: `p4_lab` false, verdict false, acceptance names the windowed P4; a windowed P4 whose production side alone failed keeps its lab side and the verdict is true; a before-aborted windowed P4 never passes) | F3-2, F3-3b, F3-3c |
| 2 | `phase_result_row`/`phases_pass`; `compare` → `phases`, `phases_ok`, `coverage.phases_pass`; `full_matrix_verdict` requires it; `summary.json` carries `phases` and `phases_ok`; `phase_evidence` and the ro-only P3 read `ok` and the data gate; the probe's vacuous pass for a block without a rerank-on case | `PhaseRouteTests.test_a_failed_after_fails_the_verdict_and_the_acceptance` (end to end: a clean run directory passes; a failed P2 `after`, a P1 with `ok` false, a missing probe result on a rerank-on block each fail the verdict; a missing probe result on a block without a rerank-on case passes `unexercised`, and fails when the cases are unknown; the acceptance names the failed P2 and P3), `…test_summary_json_carries_every_phase_result` (through `cmd_compare`), `CoverageAndRowOrderTests` (the verdict needs the phases and the gates row, each observed alone), `ScopeAndPhasesTests.test_phases_ok_covers_p1`, `test_q1e_prod.CompareTests.test_every_phase_ok_is_surfaced` | F3-1, F3-3, F3-3d, F3-3e, F3-9, F3-9b, F3-10, F3-11; re-anchored F2-10, F2-14, q1e2b B43, B54 |
| 3 | `p1_directories` + `first_phase_start` over every P1 directory of the run | `PhaseRouteTests.test_a_relabelled_p1_keeps_the_original_first_start` (P1 at 10:00 relabelled and retried at 12:00: the base registered at 11:00 refuses, an unruled amendment registered at 11:00 refuses) | F3-4 |
| 4 | `pair_ranking` orders on the exact `Fraction`, records `round(float(share), 6)` | `RankingTests.test_shares_closer_than_the_recorded_rounding_still_order_the_pairs` (1000/2001 vs 1001/2003, equal score 1,001, both recorded 0.49975) | F3-5; V24-3 re-anchored |
| 5 | `q1e_data_gates` docstring: both references, the second informational | — (prose) | — |
| 6 | `precheck_record`, `CHUNK_SUBSET_RULE`, `SUBSET_RULES`, `PRECHECK_RULE` | `PrecheckRecordTests` | F3-6 |
| 7 | — (the checks existed) | `CasesBindingCommandTests` (`cmd_acceptance`, `cmd_gate_c_vectors`) | F3-7a, F3-7b |
| 8 | `run_references` walks `<dir>/prod/resnapshot_after.json`; docstring states the reference is informational | `ReferenceTests.test_a_prod_reruns_clean_after_is_a_reference` | F3-8 |

### Verification (`q1e3/verify/fix3/`)
- host (`tests_host.log`): 303 tests OK (294 + 9 new).
- the read-only lab-runtime invocation (`tests_lab_runtime_readonly.log`, the command on its first line):
  `test_q1e_prod` + `test_q1e3`, 181 OK (172 + 9).
- mutation checks, all killed, live tree unchanged: `q1e2_mutation_check` 65/65 (`mutation_q1e2a.log`),
  `q1e2b_mutation_check` 148/148 (`mutation_q1e2b.log`), `q1e3_mutation_check` 136/136 (`mutation_q1e3.log`; 17 new:
  F3-1 … F3-11).
- Two mutants that had been pinned by fixture accident were made honest: B54 (an aborted phase) and B55 (missing
  harness stats) survived once the fixtures carried `ok`; the fixtures now keep `ok` true on the aborted and no-stats
  shapes, so each check stands on its own, and B54 is anchored on the row's aborted branch.

### Smoke re-evaluation `r20261013t101454/compare_criteria_2c/` (log `compare_criteria_2c.log`, invocation on its first line)
2b's invocation was not logged; 2c's inputs are reconstructed from 2b's `summary.json` (`--blocks smoke`,
`cases_step1.json`, the chain `criteria.json` + `criteria_2.json`, `gate_c_vectors.json`) plus `--step0 step0.json`
(the F-Q-4 deviation row reads it). The evidence that the reconstruction matches: every gate file is byte-identical
to 2b's (`deviations`, `drift`, `fq16`, `gate_*`, `v3_flags`); `blocks.json` and `summary.json` differ only by the
new fields. (`2c` was produced twice this round, the second time under the final code with the probe rule; the first
was this round's own output, not a prior compare, and 2b was never touched.)
- `summary.json.phases.smoke`: `p1`, `p2`, `p3`, `probe` ok with `data_gate_before`/`after` `[]`; `lf` ok (no gate);
  `p4` ok from `p4_smk2/result.p4.json` (T4L = T4P = SMK2, so one windowed result, gate `[]`). Every row `pass`.
- `phases_ok.smoke` true; `coverage.phases_pass` true; `data_gates_pass` false (no graph-row gate, no snapshot) and
  `full_matrix_verdict` false, as before; partial, 5 of 82; (b) 15/15 under `set`; `s24_scope` 1 failed;
  `acceptance_all_pass.smoke` true.
- `compare_criteria_2b/` stays in place (compare outputs are never overwritten); `2c` supersedes it, as its label says.

### Not sound / not done / consequences for the matrix run
- Nothing in the route is left open that I know of. Bounded as before: drift that appears and reverts between two
  snapshot boundaries is not seen by any phase result.
- Strictness consequence to know before the matrix: when a windowed P4's lab side completes but its production side
  *raises* (not merely fails), `snapshotted` records `{"ok": false, "aborted": "phase body raised: …"}` with no `lab`
  key, so after a `relabel --phase p4-prod` + `prod-rerun` the `p4_lab` row can never pass. The recovery is a whole-P4
  relabel and retry. That is the conservative direction (the lab side's own ok is unknown in that shape).
- The design-stage advisor call did not land (overloaded); the pre-handback check did, and it found the probe
  vacuous case above.
- `acceptance_conditions`'s docstring named `dry_run_layout`/`rerun_layout`: reworded in the pins round below.
- No lab window, no production phase, no full matrix; nothing committed.

### Fix round 3, pins (`review_q1e3_fix3.md`, ACCEPT-WITH-FIXES)

No behaviour change. Acceptance is production-scoped (q1e3_plan.md:120, "all_pass for every production phase"): it
covers P2, the ro-only P3 and P4 (both results when the labels split). P1, derive-lf and the probe are lab-side and are
judged by `block_phase_results`/`phases_ok`; a block passes only when both `phases_ok` and `acceptance.all_pass` are
true, and the full-matrix verdict is `coverage.full_matrix_verdict`. The `acceptance_conditions` and `cmd_acceptance`
docstrings say so (finding 1) and name `block_layout` (finding 6).

| finding | pin (test_q1e3.PhaseRouteTests) | mutant |
|---|---|---|
| 2 (M5) | `test_a_failed_after…`: same-label windowed P4, lab ok, production side failed, clean gate → `p4.pass` false, verdict false | F3-12 (the verdict reads only the lab side) |
| 3 (M2) | `test_a_split_label…`: windowed result `{"ok": false, "aborted": "phase body raised: X", gate clean}` with T4P≠T4L → `p4_lab` ok false, aborted read from the result, `pass` false | F3-13 (no side key reads as ok/not aborted) |
| 4 (M1) | `test_a_failed_after…`: a P2 result `{"ok": true, "aborted": null}` without `data_gate` → row and verdict fail | F3-14 (`not before and not after` for gated phases) |
| 5 (M4) | `test_a_split_label…`: production side alone failed + clean prod-rerun → the acceptance does not name "windowed P4 (lab side)" | F3-15 (the acceptance reads the windowed P4 whole) |

Verification (`q1e3/verify/fix3b/`): host `tests_host.log`, the read-only lab-runtime invocation
`tests_lab_runtime_readonly.log`, `mutation_q1e2a.log` 65/65, `mutation_q1e2b.log` 148/148, `mutation_q1e3.log`
140/140 (4 new). Host-only; nothing committed.
