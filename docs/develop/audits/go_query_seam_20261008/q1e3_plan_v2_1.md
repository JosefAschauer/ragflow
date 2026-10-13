# Gate Q1 — slice Q1-e3 plan v2.1: fixes from review round 2 (2026-10-13)

Amends `q1e3_plan.md` + `q1e3_plan_v2.md`. Review: `review_q1e3_plan_v2.md` (REWORK scoped to F-Q-16, N1/N2;
the rest ACCEPT-WITH-FIXES). That review was an in-model fallback, because Codex was unavailable on both accounts.

The main session checked N1 against the code:
- `search.py:680-706` appends the S25 neighbours to the vision candidates (`return candidates + appended`) before
  fusion and rerank;
- `gateway.go:355-371` filters the by-id neighbour answer to `document_ids` (`e.docs`), refusing a non-string
  `doc_id`.

## F-Q-16 (replaces blocker 3's assertion in v2; N1, N2)
**Filtered replay store `LF`.** For each `document_ids` case, the driver derives the store `LF` from `L` (store name
under N3's scheme):
- every S25 by-id answer (`points` POST by id, the call `get_points_payloads` makes) is filtered exactly as the
  gateway filters it: keep the points whose `payload.doc_id` is in the case's `document_ids`;
- a point without a string `doc_id` makes the derivation fail for that case (the gateway refuses it);
- every other entry is copied byte for byte. The derivation is recorded per case: entries changed, ids dropped.

**P4 on `document_ids` cases.** Production's side replays `LF`, which is what the lab worker received. Gate (d),
`a_qdrant_p4` and the P4 rerank transcript must then pass in full, with no assertion and no subtraction.

**Deviation row F-Q-16, per `document_ids` case:**

| outcome | when |
|---|---|
| `asserted_deviation` | `L`'s raw S25 answer holds at least one out-of-subset `doc_id`, the lab API response holds none, and the live P2 production response holds at least one |
| `unexercised` | `L` holds no out-of-subset neighbour (S25 yielded none, or visual graph is off for the dataset) |
| `vacuous` | `L` holds one but P2's response holds none (every recorded neighbour skipped or fused off the page) |

The row is aggregated over cases. The dataset's `visual_graph_enabled`/`visual_graph_neighbor_k` (step 0 item 3)
explain an `unexercised` row.

**P2 on `document_ids` cases.** Differences in the post-S25 rerank transcript and the downstream bodies are
classified as `fq16_consequence`, but only when that case's P4 `LF` gate passed in full and its F-Q-16 row is
`asserted_deviation`. Otherwise they fail.

**Mutants:**
- `LF` drops an in-subset neighbour;
- `LF` keeps an out-of-subset one;
- `LF` alters a non-S25 entry;
- the asserted row is satisfied by an in-subset id;
- `fq16_consequence` is applied without the `LF` pass.

## Store labels (N3, N4; replaces blocker 1 naming in v2)
- **One scheme**, the committed `prod-rerun` one: `<kind><LABEL>.<run>`, label `^[A-Z][A-Z0-9]{0,7}$`. Unlabelled
  names stay valid as the empty label. Every phase command takes `--label`.
- **The block index** `q1e3/blocks.json` maps each case to, per store kind, the `(run, label)` it is read from:
  - L and M from P1;
  - P and R from P2;
  - XL and XP from P3;
  - LF derived;
  - T4* and D.

  A retried P2 under a new label still reads the original P1 `M`. Every phase takes its read targets from the
  index.
- **Blocks are keyed `(run, label, cases)`**, so `compare`, `acceptance` and `gate-c-vectors` aggregate across runs
  and windows. Union rule:
  - one authoritative block per case, and a duplicate is refused;
  - "unexercised" means unexercised in every run;
  - each run has its own production proof pair.
- **Window precondition.** The store-existence check (`q1e_lab_window.py:613-615`) uses the labelled names.
- **Mutants:**
  - a phase reading the wrong kind's label;
  - a retried P2 reading the original M;
  - a duplicate case across blocks;
  - a block from another run.

## Universe exclusion (N5; replaces major 6 in v2)
- Step 0 item 2 records **point ids** (not doc ids) of the points that are out of the universe: a `doc_id` absent,
  empty or not among the manifest ids.
- P3 adds the same clause on both sides: `must_not: [{has_id: [<those point ids>]}]`. It is appended to the existing
  `must_not` of every filter-bearing node in the promoted body (in 3-stage bodies the innermost global prefetch,
  `qdrant_conn.py:708-720`), and never replaces existing clauses (the fork's navigation and group exclusions,
  `search.py:2476`). A node without a filter gets none.
- The added clause and the nodes it went into are recorded per stage.
- Mutants: clause replaces existing `must_not`; clause missing on one side; a doc_id-less point not excluded.

## Lab reranker rows (N11, N8; amends blocker 2 in v2)
**Code paths that change:**
- `RERANK_INSTANCE`, `RERANK_MODEL`, `LAB_RERANK_REF` and `PROD_RERANK_REF` (driver `:89-92`, `:653`, `:727`): one
  ref, `jinaai/jina-reranker-m0@default@VLLM`, sent to both sides;
- `model_extra()` (`q1e_lab_window.py:578-580`);
- `planned_rerank` and the row-98 precondition (`:574-612`);
- the pre-P1 record (`:721-735`);
- `ROW98_SQL` and `fork_rerank_from_row98`, both removed.

**Mirroring.** The lab rows copy every model-extra and instance-extra key that the lab's `buildConfig` reads from
production's `tenant_model` `2c38846c…` and `tenant_model_instance` `29103927…` (`max_tokens`,
`runtime_model_name`, `profile`, whichever are present). The instance base URL is replaced with
`http://q1e-model:18102`.

**Pre-P1 check.**
- Production's side is computed through the fork's own lookup for `kb.tenant_id` (the vendored code, read-only),
  and must land on `2c38846c…`/`29103927…`.
- The lab's served config must equal it in factory, model name, runtime model name and max_tokens.

**Guard.** `enter` refuses when tenant `18ae692a…`'s VLLM provider already has an instance named `default`.

**Rationale (N8).** The reranker resolves against `kb.tenant_id` (`chunk_api.py:541`, `route.go:530`), not the
dialog's `tenant_rerank_id`. Choosing TCM dialog `7e44…` over `3f2b…` is therefore a free choice (its `top_n` 50),
recorded as such.

**Mutants:** a mismatched `runtime_model_name`; a pre-existing `default` instance.

## Remaining findings
- **N6, the pre-window timing.**
  - A helper in the api's network namespace (`--network container:ragflow-go-app-api-1`) against
    `qdrant-go:6333`, with `params.exact=true` set in the body, under `timeout 900`.
  - The body is a recorded Psychology stage-3 vision body (Q1-e2b `L.r20261012t142057`), retargeted to TCM's vision
    collection and `kb_id` filter. MaxSim cost depends on the candidate set.
  - Read-only. This runs outside any window.
- **N7, visual-graph knobs.** Step 0 item 3 adds `visual_graph_enabled` and `visual_graph_neighbor_k` per dataset,
  both sides, plus `vision_retrieval_id`, the sparse mode and model, and each vision model's `api_base` against the
  harness's model host rewrite (`q1e_prod_retrieval.py:73`).
- **N9, SPLADE and token-sparse files.**
  - Per file over the lab copy's file list (`.runtime/vision/rag-res`): each file must be present in production's
    `rag/res` with the same sha256.
  - SPLADE: the snapshot that `refs/main` resolves to in each cache.
  - Record `torch`, `transformers`, `sentence-transformers` and `tokenizers` versions on both sides; recorded, not a
    stop.
- **N10, literal rows.** Every deviation row is computed:
  - legacy `rerank_id`: `unexercised`, derived from `cases.json` (no case carries a legacy ref);
  - usage writes: production expected **0** on the provider-instance path (the config has no `id`,
    `tenant_llm_service.py:709-718`), checked from the harness usage records; the lab writes none, from D;
  - `needs_key`: re-targeted to instance `29103927…` (its key presence against the lab's empty key), recorded.
- **N12, manifest count.** The manifest holds **91 documents in total** across the three datasets
  (`q1e_plan_v2.md` Facts). Step 0 item 1 records the per-dataset split. Step 0 item 6's "at least 3 per dataset"
  uses that split.
- **Partial 9, re-snapshot.**
  - Tools: `q1e_prod_ro.sh` for production, the lab SQL helper for the lab.
  - The comparison target is the manifest's `snapshot_after`.
  - Fields: per document id, `update_time`, `chunk_num`, `token_num`, `progress`; per dataset, `doc_num`,
    `chunk_num`, `token_num`; plus the active-task count.
- **Partial 12, criteria.** `criteria.json` adds:
  - the rerank-transcript gate (P4 equal);
  - the probe-rerank determinism gate (a clean probe before live rerank scores are compared);
  - the F-Q-16 rules above.
- **Partial 14, evidence.** `compare.json` is derived, about 15–30 MB at 82 cases. It is committed split per gate
  (`compare/<gate>.json`), each file under 5 MB, else as `{sha256, size, .runtime path}` with the file retained.
- **Partial 15, aggregation.** As N4 above.
- **Partial 16, `document_ids` page 1.** Each `document_ids` page-1 case must return at least 1 chunk at threshold
  0.2 (`api_answer_check`, driver `:328-329`). The subset rule falls back to the next documents by chunk count until
  a case does, recorded.

## Unchanged
Everything else in `q1e3_plan_v2.md`, including step 0 items 1, 2, 4, 6 and 8 (item 8 is answered: 0 production
usage writes on this path) and the 82-case matrix.
