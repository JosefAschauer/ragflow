# Gate Q1 — slice Q1-e3 plan v2: fixes from review round 1 (2026-10-13)

Replaces `q1e3_plan.md` where named. Review: `review_q1e3_plan.md` (REWORK; blockers 1–3, majors 4–12, minors
13–17). The main session checked blockers 1–3 against the code:
- blocker 1: `stores_absent`, `q1e_driver.py:1303`; no label outside `prod-rerun`;
- blocker 2: P1 acceptance, and P3 `sys.exit` on a missing L store;
- blocker 3: literal `"unexercised"` rows, `q1e_driver.py:2470-2474`; the gateway drops S25 neighbours after the
  q1e-lab-proxy has recorded the answer, `gateway.go:323-378`.

## Facts added (read-only, 2026-10-13)
**Production rerank refs are provider-instance refs, not legacy row 98.**
- The single-dataset dialogs:

  | dialog | `rerank_id` | `tenant_rerank_id` | `rerank_candidates_count` | resolves to |
  |---|---|---|---|---|
  | music `9f3f…` | `jinaai/jina-reranker-m0@default@VLLM` | `2c38846c…` | 64 | tenant `18ae692a…`, VLLM instance `default`, `http://jina-reranker-m0:8000`, model `jinaai/jina-reranker-m0`, `extra.max_tokens` 3096 |
  | TCM `7e44…` | same | `2c38846c…` | 64 | same |
  | TCM `3f2b…` | same | `2c387d3c…` | 64 | another tenant's (`23371364…`) VLLM `default` instance, same base and model |
  | Psychology `eae1…` | (none) | NULL | 64 | — |

- Q1-e2b injected `"98"` (the legacy `tenant_llm` row) on the production side. That is not what any dialog sends.

**Embedding.** All three datasets resolve to the same embedding model row (`tenant_embd_id` `2c388462…`,
`jinaai/jina-embeddings-v4`, HuggingFace `default` at `http://jina-hf-runtime:8080`). music and TCM give it as the
composite `jinaai/jina-embeddings-v4@default@HuggingFace`, Psychology as the row id. The three-dataset block
therefore passes the route's embedding agreement check (review 10).

**Production's SPLADE model** is `VISION_SPARSE_MODEL=naver/splade-v3-distilbert` (mode `sentence_transformers`),
`HF_HOME=/root/.cache/huggingface` in `ragflow_test`.

## Step 0 — measurements before any code (implementer, read-only, recorded in `q1e3/step0.json`)
Each item names its stop condition. A stop comes back to the main session before any code is written.

1. **Manifest.** Locate the labdata export manifest used for the import (`manifest.json`, `labdata` exporter
   `export.go:1157`; the import ledger entries name the directory). Record its path and sha256 and the 91 document
   ids per dataset. Stop if it is not found.
2. **Universe count** per dataset, text and vision, both sides: points whose `doc_id` is absent or not among the
   manifest ids (exact count, `must_not` match-any). Record the ids.
3. **Vision structure coverage.** Read each dataset's vision retrieval settings on both sides (the settings
   `qdrant_conn.py:685-745` consumes: the stage-1 pooled/global choice, the 3-stage cascade, the global prefetch,
   rescore and oversampling, and the sparse sibling). From them, predict which gate (b) structures and which (c)
   structures each dataset produces. The report shows predicted against observed.
4. **Segment and indexed-vector counts** for the three vision collections on both sides (review 17).
5. **SPLADE files.** sha256 of the `naver/splade-v3-distilbert` snapshot files, in production's `ragflow_test`
   cache (`docker exec … sha256sum` under `timeout`) and in the lab `.runtime/vision/hf-cache`. Also sha256 of
   `rag/res` in production and of its lab copy, for the token-sparse inputs. Stop on any inequality.
6. **Heading-rule yield** per dataset: Psychology needs 8 questions, TCM 5 after de-duplication against its gold
   questions. Also the number of manifest documents per dataset (`document_ids` needs at least 3 for a strict
   subset). Fallback if the yield is short: the next headings in the rule's order, then fewer questions, recorded.
   Never invent questions.
7. **Timings** from the Q1-e2b evidence: per-phase and per-case wall time, harness start-up, P3 helper time. Then
   time one exact TCM stage-3 query through the P3 helper, read-only. Raise the P3 helper timeout and the heading
   scroll timeout to 3× the measured value.
8. **Production rerank resolution.** Confirm, read-only from the vendored route, how production resolves
   `jinaai/jina-reranker-m0@default@VLLM` for the request user, and whether usage is written on that path (and at
   which line). This updates the usage acceptance field.

## Blocker 1 — labelled stores (replaces "resumable blocks")
- Every phase command takes `--label`. Store names become `<kind>.<run>.<label>` for L, M, P, R, XL, XP, T4*, D.
  P1's label applies to L and M.
- `compare`, `acceptance` and `gate-c-vectors` take a list of `(label, cases)` blocks, and read each case from its
  own block's stores.
- A retried block gets a new label. Stores are never overwritten (`stores_absent` stays).
- Mutants: a case read from the wrong block's store; a missing block; a duplicate case across blocks.

## Blocker 2 — rerank refs and the refusal row (replaces "Settings" rerank text and the refusal row)
- **Both sides get the dialog's verbatim `rerank_id`**, `jinaai/jina-reranker-m0@default@VLLM`, on every rerank-on
  case. That is the endpoint claim.
- The window's lab reranker rows change:
  - provider `VLLM`, instance `default`, model `jinaai/jina-reranker-m0`, `extra.max_tokens` 3096, base
    `http://q1e-model:18102`;
  - for tenant `18ae692a…`, journaled and undone as today.
  - The q1e2_plan_v2_2 M7 pre-P1 check compares the lab's served config with production's `tenant_model`
    `2c38846c…` plus instance `29103927…`, instead of row 98.
- Psychology's rerank-on cases use the same ref and are labelled as an override (its dialog has none).
- Dialog `3f2b…` resolves to another tenant's reranker, so TCM settings come from `7e44…` (the request user's
  tenant).
- Base cases use each dialog's `top_n` as `page_size`: music 8, Psychology 20, TCM 50. The former "TCM `top_n` 50"
  block becomes a "TCM `page_size` 8" block on 2 questions, the value of `3f2b…`, labelled as an override.
- **The refusal row is dropped.** No dialog sends a legacy ref, so a legacy-ref refusal is not an endpoint behaviour
  of these dialogs. The deviation table records "legacy `rerank_id` refusal: not exercised (no dialog uses one)",
  with the reason.
- Q1-e2b's `"98"` mapping is removed from the driver (one path, per AGENTS.md).

## Blocker 3 — evaluated deviation rows and F-Q-16 (replaces the deviation-table text)
- Every deviation row is computed from evidence: `asserted_deviation`, `passed`, `failed`, `unexercised` (with the
  missing condition named) or `vacuous`. There are no literal outcome strings.
- **F-Q-16 assertion.** On a `document_ids` case, it is `asserted_deviation` when all of these hold:
  1. the recorded L answer (raw, before the gateway) contains at least one S25 neighbour whose `doc_id` is outside
     the subset;
  2. the lab API response contains no out-of-subset `doc_id`;
  3. the production response contains exactly those out-of-subset neighbours in addition;
  4. the remaining ranked ids, scores and aggregates are equal under gate (d)'s rules.

  If no out-of-subset neighbour was recorded, the row is `unexercised` (S25 yielded none, `search.py:677-685`). Any
  other difference fails gate (d) as usual.
- Gate (d) and `a_qdrant_p4` on `document_ids` cases use that assertion instead of reporting a mismatch.
- Mutants: a neighbour inside the subset counted as a deviation; an extra difference hidden by the assertion.

## Majors 4–12
- **4, case generator.** `cmd_cases` takes the dataset blocks. `build_cases` takes a per-case field table. Every
  field records its source (dialog id and column, or `override`) in `cases.json`. Mutants pin the table.
- **5, settings.** `rerank_candidates_count` 64 from the dialog. The route requires it to be at least `page ×
  page_size` (`route.go:469-485`); page 2 with page_size 50 needs 100. Such cases use `max(64, page × page_size)`,
  labelled as an override. The three-dataset block uses music's dialog values plus `dataset_ids` = all three,
  labelled as an override.
- **6, universe exclusion.** When step 0 item 2 finds out-of-manifest points, the P3 bodies on **both** sides get the
  same added `must_not` match-any over those ids. The added clause is recorded, and the (b)/(c) comparison stays
  exact. The text (b) leg on TCM is expected to need it: `q1e_plan.md:16` records 4 TCM text rows without `doc_id`.
  Mutants cover it.
- **7, coverage.** The predicted against observed structures come from step 0 item 3. A structure no dataset
  produces stays unexercised and is listed as such.
- **8, SPLADE.** Step 0 item 5 replaces the self-comparison.
- **9, re-snapshot.**
  - A SELECT-based snapshot of the manifest's documents (id, `update_time`, `chunk_num`, `token_num`, `progress`)
    plus the universe counts, before and after each phase, on both sides.
  - Labelled proof files: `proof_<label>_before|after.json`.
  - Mutants: a snapshot difference aborts; an overwrite is refused.
- **10, three-dataset block.** The embedding is resolved (Facts). F-Q-4 is exercised only if the three datasets'
  vision models differ (step 0 item 3). Otherwise the row is `unexercised`, with the reason.
- **11, time.** The estimate is built from step 0 item 7's components, before P1. Over 4 h → two windows (blocker
  1's labels make that possible), each with its own production proof before and after.
- **12, pre-registered criteria**, written into `q1e3/criteria.json` before P1:
  - (a): every body passes, or is downstream under the tighter rule. A downstream body without a P4 `a_qdrant_p4`
    pass is a failure.
  - (b) and (c): exact pass, or (c) `recorded_drift` with equal vectors.
  - (d): pass, or F-Q-16 `asserted_deviation`.
  - Acceptance `all_pass` per production phase; the proof equal.
  - Anything else fails, and gets an F-Q-n entry or a production bug register entry.

## Minors 13–17
- **13, probe-rerank picks.** One rerank-on case per dataset, plus one from the three-dataset block.
- **14, evidence of record.** The stores under `.runtime/q1e/stores` are the evidence of record. They are retained
  (git-ignored) and indexed by sha256 in `q1e3/stores_index.json`. Committed evidence keeps every file under 1 MB in
  full. A larger file is committed as `{sha256, size, store path}`, and the gates read the stores.
- **15, two windows.** `compare` and `acceptance` aggregate across labels (blocker 1). Window evidence is written
  under `q1e3/window/<run>/`, not `q1e2a/`.
- **16, questions.** Step 0 item 6.
- **17, gate (c) expectation.** It rests on step 0 item 4 (vision segment and indexed counts), not the text
  collection.

## Unchanged from `q1e3_plan.md`
- The data gates' purpose and order.
- The matrix blocks, except the refusal row (dropped). The total becomes 82 cases.
- Runs order, idle checks and concurrency 1.
- Report, L30, ledger, the production bug register rule, and the hard stops.
- Acceptance, plus the new mutants named above.
