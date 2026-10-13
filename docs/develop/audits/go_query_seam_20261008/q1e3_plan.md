# Gate Q1 — slice Q1-e3 plan: data gates, full matrix, report (2026-10-13)

Builds on `q1e_plan_v2.md` (sections "Gates", "Data gates", "Request matrix", "Slices"), `q1e_plan_v2_1.md`,
`q1e_plan_v2_2.md`, the Q1-e2 plans, and the committed harness (`e6ed585b4` Q1-e2a, `8d5cdf1d3` Q1-e2b).

Operator decisions that apply:
- 2026-10-11: run the TCM `document_ids` block, with F-Q-16 as the asserted deviation.
- 2026-10-12, gate (c): the exact vision SPLADE leg is recorded drift when the stored vectors are proven equal.
- 2026-10-12, gate (a): the tighter downstream rule; P4 is gated fully.
- 2026-10-12: production bugs found while porting are fixed in the lab and entered in
  `docs/develop/production_bug_register.md`.
- 2026-10-13: Q1-e2c network isolation deferred; the in-process guards and the per-run proof stay.

## Facts (read-only, 2026-10-13)
- **Gold questions** (`cmd_cases` rule: captured feedback, then the managed file):
  - music 13;
  - Psychology 0;
  - TCM 3.

  No dataset has a managed gold file.
- **Production dialogs with one dataset and `status = '1'`:**

  | dataset | dialog | similarity_threshold | vector_similarity_weight | top_n | top_k | rerank_id |
  |---|---|---|---|---|---|---|
  | music | `9f3f7f84…` | 0.2 | 0.3 | 8 | 1024 | `jinaai/jina-reranker-m0@default@VLLM` |
  | Psychology | `eae1f4a2…` | 0.2 | 0.3 | 20 | 1024 | (none) |
  | TCM | `3f2b4d62…` | 0.2 | 0.3 | 8 | 1024 | `jinaai/jina-reranker-m0@default@VLLM` |
  | TCM | `7e44d1a3…` | 0.2 | 0.3 | 50 | 1024 | `jinaai/jina-reranker-m0@default@VLLM` |

  The `~p~` dialogs are personal clones with a second dataset that was not imported, so they are out of scope.
- **Usage at `llm_service.py:313`** was hit twice in the Q1-e2b P2 runs. That is one rerank call per rerank-on
  case, two cases. It is per-call accounting, not a production bug.
- **Collection sizes:**
  - vision music 4,202, Psychology 3,165, TCM 49,996, equal on both sides;
  - text: tenant-wide in production (541,890) and the three datasets in the lab (375,306).

  So the text legs are drift (R4), and gate (c) on music and TCM is expected to be recorded drift, like Psychology,
  pending the vector check.

## Data gates (before P1, recorded in the run)
1. **Universe.** Per dataset filter, on both sides, count the text and vision points whose `doc_id` is absent or not
   among the manifest's 91 ids (`must_not` match-any, exact count).
   - Gate (b)/(c) only where the sets are equal.
   - Otherwise list the production-only ids as expected-only-in-production and exclude them from per-leg equality.
2. **SPLADE model files.** sha256 of the SPLADE model files used by the lab worker and by the harness (the lab
   runtime hf cache on both). They must be equal, or the run stops.
3. **Re-snapshot.** Re-snapshot from the manifest (G2 pattern) before and after each phase. Any change aborts.

## Matrix
**Questions per dataset: 8.**
- music: the first 8 gold questions.
- TCM: its 3 gold questions, then 5 from the heading rule (`heading_questions`).
- Psychology: 8 from the heading rule.
- The rule and the source of every question are recorded in `cases.json`. Questions are fixed before P1 and never
  changed during the run.

**Settings.** From the dataset's first `status = '1'` single-dataset dialog by id (music `9f3f…`, Psychology
`eae1…`, TCM `3f2b…`), mapped per the endpoint table in `q1e_plan_v2.md`. TCM's second dialog (`7e44…`, `top_n` 50)
adds a page-size axis on 2 questions.

**Cases** (ids `<ds>-q<n>-<variant>`):

| block | per dataset | variants | count |
|---|---|---|---|
| base | 8 questions | rerank off, rerank on (mapped instance ref) | 3 × 16 = 48 |
| highlight on | questions 1–2 | rerank off | 3 × 2 = 6 |
| page 2 | questions 1–2 | rerank off | 3 × 2 = 6 |
| TCM `top_n` 50 | TCM questions 1–2 | rerank on | 2 |
| all three datasets | questions 1 and 2 of each dataset | rerank off, rerank on | 6 × 2 = 12 |
| `document_ids`, music and Psychology | questions 1–2 | rerank off; subset = the dataset's 2 manifest documents with the most chunks | 2 × 2 = 4 |
| `document_ids`, TCM (F-Q-16 asserted) | questions 1–2 | rerank off and on; same subset rule | 4 |
| refusal: production's verbatim `rerank_id` | music q1 | lab must refuse; production answers | 1 |

Total: 83 cases. Psychology's own dialog has no reranker; its rerank-on cases still use the mapped instance and are
labelled as an override.

**By-name refusals and F-Q-4** are crossed only where the Q1-d goldens already cover them. The report lists them as
unexercised otherwise, never as passed.

## Runs
- **Order.** One lab window (`enter` … `leave`) for the whole matrix: P1 → P2 → P3 → P4 → probe-rerank, with the
  production proof before and after, and the idle check before every phase.
  - Datasets run in the order Psychology, music, TCM, then all three. Each dataset block is resumable: a block that
    fails or is interrupted is re-run under a new store label. Stores are never overwritten.
- **Time.** Before P1, the driver prints the case count and the estimated wall time:
  - TCM about 10 s per request warm;
  - × 2 sides × 4 phases.

  The estimate is recorded. If the estimate is over 4 h, the matrix is split into two windows (Psychology + music,
  then TCM + all three), each with its own proof before and after.
- **Concurrency.** Shared GPU runtimes at concurrency 1: the driver sends one request at a time, as in Q1-e2b.
- **Gate (c) vector check.** `gate-c-vectors` runs for every exercised (c) row, all datasets, read-only.
  `recorded_drift` needs it.

## Report and documentation
- **`q1e_report.md`:**
  - the result per gate and dataset (exercised, passed, failed, downstream, recorded drift, vacuous, unexercised);
  - the deviation table (asserted rows exercised or not);
  - drift, the data gates, the V3 flags, acceptance per production phase, proof before and after, and the stated
    limits (Q1-e2b process guard, deferred Q1-e2c).
- **Evidence in `q1e3/`:** the same layout as `q1e2b/`. Large rerank request bodies are stored as sha256 plus size
  only, not committed in full (the Q1-e2b commit carried two 2 MB+ bodies).
- **New F-Q-n entries** for every unexplained failed row. **Production bug register entries** for every
  production-code bug, with the lab fix (operator rule).
- **L30 amendment** in `go_lab_rebase_prompt.md`: the result and the deviation table.
- **Ledger checkpoint** in `docs/develop/go_migration_execution.md`.

## Hard stops
- Any production write or refused-statement counter above 0.
- A proof after that differs from the proof before.
- Production not idle.
- A data gate failing (universe changed, SPLADE sha differs).
- A leave failure.
- The third failed fix-verify cycle on one issue.

## Acceptance
- Host suites green; both mutation checks all killed, plus mutants for any new driver code (case generator, dataset
  blocks, split windows, rerank-body evidence rule).
- The full matrix run completes, or each failed block is re-run and reported.
- Proof equal and acceptance `all_pass` for every production phase.
- Lab state restored (conf sha256 `fb1828b7…`, no q1e containers or networks, api/admin/ingestor/jina-egress
  running).
- Report, L30, ledger and register written. A codex review of the diff and of the report, findings verified.
