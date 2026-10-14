# Gate Q1 slice Q1-e: report (full matrix, run `r20261013t200939`, 2026-10-13) — DRAFT

This is the result of the Q1-e oracle: lab against production, for `POST /api/v1/retrieval` on the imported data.
- Plans: `q1e_plan_v2*.md`, `q1e2_plan_v2*.md`, `q1e3_plan.md` → `_v2` → `_v2_1` → `_v2_2` → `_v2_3` → `_v2_4`.
- Code: commit `c9ba8311d` (spike/go-qdrant-rc1), unchanged during the run.
- Implementation and fix rounds: `q1e3_implementation_report.md`.
- Evidence of record:
  - `q1e3/r20261013t200939/` (phases, compare, acceptance, proof);
  - `q1e3/window/r20261013t200939/` (the window);
  - the stores under `.runtime/q1e/stores/*MTX.r20261013t200939`, indexed in `q1e3/r20261013t200939/stores_index.json`
    (908 files, 7.8 GB).

This is a draft for the main session. The L30 amendment and the ledger checkpoint are not written; that is left to the
main session.

## Verdict
**`full_matrix_verdict`: false.** `compare/summary.json` `coverage`:

| field | value |
|---|---|
| cases | 82 |
| compared | 82 |
| missing | `[]` |
| partial | false |
| data_gates_pass | true |
| phases_pass | false |

`phases_pass` is false because of one deterministic production-code behaviour (F-Q-19 below). It makes P1, P2 and P4
fail their non-2xx rule on a single case, `psy-q7-r1`. Separately from the verdict:
- gate (a): 21 rows failed;
- gate (b): 6 rows failed (F-Q-21 below);
- gate (d): 1 row failed (F-Q-20 below).

Production stayed read-only throughout, and the proof after equals the proof before. No hard stop was hit.

## Run

| step | result | evidence |
|---|---|---|
| idle, data gates | Stop `[]`. G0: Psychology first on both sides, so no three-dataset case selects TCM's config. TCM graph-row gate: 38,796 rows on both sides, digest `ada7b69e…` equal; the lab's `visual_graph_sources` equals the manifest. Files (SPLADE, rag/res) equal; lab selection and recount equal | `data_gates.json`, `data_gates.log` |
| block | `matrix`: all 82 cases, label `MTX`, bound to `q1e3/cases.json` (sha256 `a9fb6285…`), in a **separate index `q1e3/blocks_matrix.json`** (deviation 1) | `../blocks_matrix.json` |
| estimate | 1.75 h, one window | `estimate.json` |
| proof before, probes | Written; probes `ok` (8 socket and 15 process refusals by the guard) | `proof_MTX_before.json`, `probes/sockets.json` |
| enter | All ten steps done. Pre-P1 check: diffs `{}`, `needs_key` lab false / production true (the recorded deviation) | `window_enter.log`, `window/…/pre_p1_check.json` |
| P1 | 82/82 code 0; 701 s of requests (max 20.5 s). **Failed: one non-2xx store entry, `psy-q7-r1` rerank `POST /score` 400** (F-Q-19). Data gates before and after clean | `p1_mtx/result.p1.json`, `p1.log` |
| P2 | 82/82 code 0. No harness refusal; `ro` forwarded 1,248, canned 82, refused 0. **Failed: the same `/score` 400 on `psy-q7-r1`**, from production's reranker. Data gates clean | `p2_mtx/result.p2.json` |
| P3 | ok: 482 stage bodies per side, all 2xx; data gates clean | `p3_mtx/result.p3.json` |
| derive-lf | ok. X: TCM q1 8, 8; q2 14, 14; music and Psychology 0 | `lf_mtx/result.lf.json` |
| P4 | 82/82 code 0 on both sides; production `ro` replayed 1,252, canned 82, forwarded 0; no replay miss. **Failed: the replayed `/score` 400 on `psy-q7-r1` (both sides)**. Data gates clean | `p4_mtx/result.p4.json` |
| probe-rerank | ok: 4 picks (one per group). **Not clean:** max \|Δ\| 6.0e-4 to 7.7e-4 between two sends of the same request | `probe_mtx/result.probe_rerank.json` |
| leave | L1–L10 done; L6 `D_after == D_before` | `window_leave.log`, `window/…/d_after.json` |
| proof after | `equal_to_before: true` | `proof_MTX_after.json`, `proof_after.log` |
| gate-c-vectors | 2,593 ids, all equal | `gate_c_vectors.json` |
| compare | Non-partial; criteria chain `criteria.json` (`ff18845a…`) → `criteria_2.json` (`ddf2aa7e…`, tie order `set`) | `compare/`, `compare.log` (invocation on line 1) |
| acceptance | `zero_forwarded_writes` pass (3,146 entries, 0 writes); `ro_refused_zero` pass; the 5 harness fields `vacuous` (see "Acceptance") | `acceptance.json`, `harness_counters_direct.json` |
| stores-index | 908 files | `stores_index.json` |

Production read idle (`active 0`, 11 known-stale tasks) at every check. The re-snapshot data gate ran before and after
P1, P2, P3, P4 and the probe, and none had a problem.

## Result per gate and dataset (compare/gate_*.json)

| gate | Psychology | music | TCM | all three | total |
|---|---|---|---|---|---|
| (a) Qdrant, P2 | 6 passed, 16 downstream | 7 downstream, **15 failed** | 4 passed, 22 downstream | 6 downstream, **6 failed** | 10 / 51 / **21** |
| (a) Qdrant, P4 | 22 passed | 22 passed | 26 passed | 12 passed | 82 passed |
| (a) encode | 22 | 22 | 26 | 12 | 82 passed |
| (b) | 62 passed, 4 vacuous | 64 passed, **2 failed** | 74 passed, **4 failed** | 84 passed | 284 / **6** / 4 vacuous |
| (c) | 20 recorded drift, 2 vacuous | 22 recorded drift | 26 recorded drift | 36 recorded drift | 104 recorded drift, 2 vacuous |
| (d) | 22 | 22 | 25, **1 failed** | 12 | 81 / **1** |
| rerank transcripts (P4) | 8 | 8 | 12 | 6 | 34 passed |
| S24 scope | unexercised | unexercised | 26 passed | unexercised | 26 passed |

Notes on the table:
- (b) and (c) structures: the predicted ones occurred. Never produced: the pooled, 3-stage, bare-MaxSim and
  sparse-sibling structures, as step 0 predicted.
- (b) and (c) vacuous: the Psychology `document_ids` cases. The subset's two documents have no vision points, so both
  sides answer empty.
- (c): every stored vector of every answer id is equal (2,593 ids). The largest per-id score difference is 50.86, on a
  recorded-drift row (IDF statistics; production 8 segments, lab 3/3/19).

## Deviation table (compare/deviations.json; every row computed)

| row | outcome | evidence |
|---|---|---|
| index exchange (production PUT …/index canned; the lab gateway sends a collection-info GET) | asserted_deviation | per case |
| no query-body rewrite by the gateway | passed | every `points/query` body equal (bodies up to S25 on document_ids cases) |
| usage writes (provider-instance path) | **vacuous** | P2/P4 rows fail on the 400, so the harness evidence counts as incomplete. Raw counters (`harness_counters_direct.json`): **0 usage calls** in P2 and P4; lab L6 equal |
| **F-Q-16** (S25 answers under document_ids) | **asserted_deviation** | per case below |
| legacy rerank_id refusal | unexercised | no case carries a legacy ref |
| by-name refusals (Q1-d goldens) | unexercised | no case carries a by-name ref |
| F-Q-4 (mirrored) | unexercised | one vision model on every dataset |
| reranker needs_key (instance `29103927…`) | asserted_deviation | lab false, production true |
| Qdrant client timeout / V3 | asserted_deviation | 216 count flags `body_difference` (the text scroll key), 4 `fq16_consequence` (the legacy vision `exists` GET); no slow call, timeout candidate or retry |
| `RAGFLOW_SYMBOL_MAP_PATHS` not mirrored | asserted_deviation | env mirror |

**F-Q-16 per TCM `document_ids` case.** Subset `69f1d25c…` + `9a20eeb8…`, chosen by the v2.4 pair rule (6,325 edges
leaving the pair).

| case | X (S25 points dropped) | lab response out of subset | P4 F gate | outcome |
|---|---|---|---|---|
| tcm-q1-doc-r0 | 8 | none | d, a_qdrant_p4 passed | asserted_deviation |
| tcm-q1-doc-r1 | 8 | none | d, a_qdrant_p4, rerank transcript passed | asserted_deviation |
| tcm-q2-doc-r0 | 14 | none | d, a_qdrant_p4 passed | asserted_deviation |
| tcm-q2-doc-r1 | 14 | none | d, a_qdrant_p4, rerank transcript passed | asserted_deviation |

- The music and Psychology `document_ids` cases: unexercised (X empty; neither dataset has visual-graph expansion).
- `fq16_drift`: one post-S25 scroll difference per TCM case, the X-derived chunk ids, listed and never gated
  (`compare/fq16_drift.json`).
- **Q1-e3 does exercise F-Q-16:** the lab dropped out-of-subset neighbours, and production replaying them filtered
  matched in full.

## Drift (reported, not gated)
- **Text live:** the text collection is tenant-wide in production and three datasets in the lab (R4). See
  `compare/drift.json` `text_live` for overlap@10/100 per case.
- **Rerank live:** the probe is not clean, so live rerank scores are drift (ruling 3). P4 transcripts are gated, 34/34
  equal.
- **(c):** recorded drift with equal stored vectors (operator ruling of 2026-10-12).
- **Approximate against exact recall:** `drift.json` `recall_live_vs_exact`.

## Data gates
All passed: `data_gates.json`, and `resnapshot_before/after.json` in every phase directory.

**Universe:**

| dataset | side | literal | graph | plain | reachable |
|---|---|---|---|---|---|
| TCM text | production | 314,130 | 314,126 | 4 | 0 |
| TCM text | lab | 314,126 | 314,126 | 0 | 0 |
| music text | production | 38,753 | 24,014 | 14,739 | 0 |
| music text | lab | 0 | 0 | 0 | 0 |
| Psychology text, and every vision collection | both | 0 | — | — | 0 |

The has_id clause is empty. The graph-row gate is equal for TCM. The S24 scope row passed on all 26 TCM cases; no
other case issued S24.

## V3 flags
- 216 count flags are labelled `body_difference`: the text scroll key, a consequence of the gate (a) scroll
  differences.
- 4 are labelled `fq16_consequence`: the legacy `ragflow_<tenant>_vision/exists` GET the lab issues after dropping S25
  ids.
- No slow call, no timeout candidate, no `client_gone`, no retry. The 10 s production client timeout was never
  approached.

## Acceptance, phases, proof
- **`phases_ok`: false.**

  | phase | pass |
  |---|---|
  | P1 | false (the 400) |
  | P2 | false (the 400) |
  | P3 | true |
  | derive-lf | true |
  | P4 | false (the 400) |
  | probe | true |

  Every data gate list is `[]`.
- **Acceptance** (`acceptance.json`, production phases P2, P3, P4): `all_pass` false.
  - `zero_forwarded_writes` and `ro_refused_zero` pass.
  - `usage_calls_zero`, `storage_get_head_only`, `sql_refused_zero`, `socket_refusals_only_from_probes` and
    `process_refusals_zero` are `vacuous`. Their reason is "phase ok is False" on P2/P4: the acceptance refuses to
    judge a failed phase.
  - The raw counters read directly (`harness_counters_direct.json`) are clean for P2 and P4:
    - 0 refused statements and 0 read-only check failures;
    - storage `get`/HTTP GET only (1,807/1,808 and 1,809/1,810);
    - no socket or process refusal, the process guard active;
    - no model refusal;
    - 0 usage calls;
    - start-up counters clean.
- **Proof:** after equals before (6 table digests including the ordered forms, 4 Qdrant counts, the Redis key).

## Failures, with proposed F-Q entries

### F-Q-19 (proposed): one degenerate image disables multimodal rerank for the whole query (production code)
- **Case:** `psy-q7-r1` (Psychology, heading question "Sämtliche Werke", rerank on).
- **The request:** 100 candidates in the vLLM `/score` request. Three images are degenerate, all from Psychology
  document `a6b6a296…`:

  | candidate | size (px) | image id | page |
  |---|---|---|---|
  | 12 | 1×213 | `119fa2d4…-cbfa399136cfe175` | 12 |
  | 13 | 1×266 | `119fa2d4…-a2f4e0fbb3a077db` | 3 |
  | 17 | 23×411 | `119fa2d4…-ee303b9e88882107` | 106 |

- **vLLM jina-reranker-m0's answer:** 400 `Failed to apply Qwen2VLProcessor on data={'text': '<|image_pad|>', 'images':
  [<PIL.Image.Image image mode=RGB size=1x213 …>]}`.
- **What the code does with it:** `_score_multimodal_vllm` (`vendor/rag/llm/rerank_model.py:342-395`) raises.
  `search.py:2096-2115` catches it, logs a WARNING and returns the RRF order for every candidate. The whole query loses
  rerank.
- **Both sides:** identical. Lab P1 (`MMTX/psy-q7-r1`, seq 2, 400) and production P2 (`RMTX/psy-q7-r1`, forwarded to
  production's reranker, 400). P4 replayed the 400 to both, and the answers were equal (gate (d) passed).
- **Scope:** the only `/score` non-2xx in the matrix: M and R hold one each, on this case.
- **Evidence:** `rerank_400_degenerate_images.json`, `p1_mtx/result.p1.json` (acceptance), the M/R stores.
- **Correction (fix plan, main session verified):** only candidates 12 (1×213) and 13 (1×266) break the processor
  contract. transformers 5.13.1 `smart_resize` (in `jina-reranker-m0`, read-only) refuses only
  `max(h, w) / min(h, w) > 200`; the 23×411 image is accepted, and no minimum side length applies. Across the matrix
  (34 `/score` requests, 1,809 images) only these two exceed the bound.
- **Fix:** see `q1e3_prodbug_fix_plan.md`. Send an image only when it is within the processor's aspect-ratio bound,
  and keep the OCR text and the slot, so one bad crop never fails the batch. Refusals are logged and counted. A
  production bug register entry is added.

### F-Q-20 (proposed): synonym expansion is nondeterministic per process (production code) → gate (d) `tcm-q1-hl`
- **The row:** gate (d) failed on `tcm-q1-hl` (question "give a TCM HERBAL treatment for sinusitis", highlight on),
  `chunks[48].highlight` (chunk `e1fa3af322a4426b`, document `0870d1fe…`). Content is equal. Production's highlight
  marks `<em>establish</em>`; the lab's does not (2,413 against 2,404 characters).
- **Cause:** `Dealer.lookup` (`vendor/rag/nlp/synonym.py:79-101`) builds the WordNet synonyms as a **set** and returns
  `list(set)[:topn=8]`. String hashes are randomised per process, so which 8 survive differs between the lab worker
  and the production harness. "give" has 13 WordNet synonyms. The lab image (`--network none`, the lab NLTK data)
  shows different top-8 lists for PYTHONHASHSEED 1, 2 and 3.
- **Impact:** highlights, and any query terms built from synonyms, are not reproducible across processes or restarts.
  The other five highlight cases passed by chance.
- **Evidence:** `compare/gate_d.json`; `p4_mtx/{lab,prod}/tcm-q1-hl/response.json`.
- **Correction (fix plan):** a second source of the same defect. The highlight keyword list is built from a `set`
  (`search.py:1470`, `:1598`), and `get_highlight`'s output depends on keyword order. On the Qdrant path, synonyms
  affect highlights only.
- **Fix:** see `q1e3_prodbug_fix_plan.md`. Synonyms in WordNet sense order (first occurrence, then the top 8), and
  highlight keywords in insertion order. Register entry.

### F-Q-21 (proposed): empty-content chunks are indexed with one shared dense vector → gate (b) 6 failures
- **Rows:** gate (b) `text_dense` failed on `tcm-q7-r0`, `tcm-q7-r1`, `tcm-q8-r0`, `tcm-q8-r1`, `mus-q1-doc-r0` and
  `mus-q2-doc-r0`.
- **The shape:**
  - each row has the same 1,024-point score sequence on both sides;
  - but an exact-score tie group of 160–328 points crosses the 1,024 limit, and each side keeps different members (ids
    one side only: 76–114 per row);
  - ruling 2 keeps a tie group that crosses the limit failing.
- **The tie members are chunks with empty `content_with_weight`:** all 160 sampled on `mus-q1-doc-r0` (document
  `f24c97a3…`), and the 33 visible on `tcm-q7-r0` (document `40a0dbb2…`). They share the empty string's embedding and
  so one score, and they are retrievable.
- **Not a lab-against-production difference:** Qdrant orders bit-identical scores by segment layout.
- **But it is a production data and ingestion defect:** empty chunks take up to 328 of the 1,024 text candidates of a
  query.
- **Evidence:** `compare/gate_b.json`, the XL/XP stores, the live L answer payloads.
- **Correction (fix plan):** the shared vector is per document. It is `0.1·emb(document name) + 0.9·emb("None")`,
  because `chunk_embedding_text` returns the literal "None" for blank text.
  - The chunks are Docling pictures without a caption. They take `tokenize_table`'s list branch and get
    `content_with_weight ""`.
  - A third document is involved: the tcm-q8 ties come from `406660ae…`.
  - Counts: 722 / 4,083 / 203 such points per imported dataset (music / TCM / Psychology), equal on both sides; all
    are image chunks with an `img_id`.
  - Vision region units reference them by id, so they must stay indexed. The fix excludes them from text similarity
    queries only (`q1e3_prodbug_fix_plan.md`).
- **Proposed:** an F-Q entry for the ingestion path (empty chunks should not be indexed, or should be excluded at
  query time), plus an operator decision on whether the gate keeps these rows failing.
- **Operator ruling, 2026-10-14:** the 6 rows stay failed under the registered criteria, explained as above. F-Q-21
  is fixed in the lab in this slice (`q1e3_prodbug_fix_plan.md`), together with F-Q-19 and F-Q-20.

### Gate (a), 21 rows: the attribution rule, not the fork (operator question; proposed record, not an F-Q)
- **Rows:**
  - music: 15 (`mus-q2…q5`, `q7`, `q8` r0/r1; `mus-q2-hl`, `mus-q2-pg2`, `mus-q2-doc-r0`);
  - the three-dataset block: 6 (`all-psyq1`, `all-psyq2`, `all-musq2`, r0/r1).
- **The rule that fires:** "a value present on one side only occurs in the other side's preceding answers", on the text
  scroll body (`_fetch_text_chunks_by_ids`, built from the vision and sparse candidates).
- **Example `mus-q2-r0`:** production-only chunk id `cc802290…` appears among the lab's preceding answers only inside
  the lab's **text-collection** query answer. That leg is drift by design (R4: the tenant-wide text collection), and it
  naturally shares chunk ids with the vision-derived set.
- **Status:** the differences stem from the vision sparse IDF drift (gate (c), recorded). All 21 cases pass P4
  `a_qdrant_p4` (equal inputs, bodies equal).
- **Under the registered rule these are failures.** The operator accepted that trade-off in fix round 3 ("a shared id
  dropped because of a score difference fails").
- **Proposed:** a ruling on whether check (3) should ignore preceding answers from legs that are already drift by
  design (the text-collection query). Not a fork defect.
- **Operator ruling, 2026-10-14:** the 21 rows stay **failed** under the registered rule, each explained as above.
  The rule is not changed for this run; any change applies to future runs only, as a dated criteria amendment.

## Stated limits
- **Q1-e2b process guard:** Python-level and best-effort. Native code and the children of the two admitted probes are
  not seen (L14).
- **Q1-e2c network isolation is deferred:** the in-process guards and the per-run proof are the controls.
- **Snapshot drift that appears and reverts between two phase boundaries is not seen.** Each run is re-anchored to the
  manifest, but not to another run.
- **The music graph-row import gap:** 24,014 visual-graph and 14,739 GraphRAG rows exist only in production
  (`available_int 0`). They are unreachable in this matrix: music's own cases never issue S24, and G0 shows no
  three-dataset case selects TCM's config. The gap is recorded in the universe counts every snapshot compares.
- **Production's G0 order rests on the query plan:** a range scan on PRIMARY, with no ORDER BY in the fork's
  statement.
- **Live rerank scores are drift** (the probe is not clean).

## Deviations in this run
1. **A separate block index, `q1e3/blocks_matrix.json`.** The committed `blocks.json` holds the smoke block, and an
   index admits each case in one block only (five smoke cases overlap). Every command took `--index
   q1e3/blocks_matrix.json`.
   - Consequence: the window's precondition reads only the default index, so it did not list the matrix block's L/M
     stores.
   - P1's preflight checked them, and refuses any existing write store.
2. **The P1/P2/P4 failures were not retried.** They are deterministic (F-Q-19), not transient, as the main session
   directed.
3. **Evidence size:** the run directory was 99 MB; every file is under its size rule (largest: `compare/gate_b.json`,
   4.5 MB).
   - Operator ruling, 2026-10-14: commit summaries only. The 173 per-case phase directories (2,658 files, 85 MB) were
     moved to `.runtime/q1e/q1e3/retained/r20261013t200939/` under the same relative paths, hash-verified.
   - `retained_index.json` (committed) lists every moved file with its sha256 and size. Copy the files back into the
     run directory before re-running `compare` or `acceptance`.
   - The committed run directory is 8.6 MB.
