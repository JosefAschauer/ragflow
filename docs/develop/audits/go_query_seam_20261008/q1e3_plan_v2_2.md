# Gate Q1 — slice Q1-e3 plan v2.2: fixes from review round 3 (2026-10-13)

Amends `q1e3_plan.md`, `_v2.md` and `_v2_1.md`. Review: `review_q1e3_plan_v2_1.md` (Codex gpt-6.1-sol: REWORK;
reviewer: ACCEPT-WITH-FIXES with must-fix R1, R2, R3 and R5, and SETTLE items R4 and R6–R14).

Operator decision, 2026-10-13: the F-Q-16 section had failed three review rounds, so it is simplified. The P2
`fq16_consequence` rule is **dropped**. F-Q-16 is proven by the filtered P4 replay alone.

## F-Q-16 (replaces the P2 rule and the row table in v2.1; R1, R7)
- **Dropped set X**, per `document_ids` case: the points in `L`'s S25 answers whose `doc_id` is outside the case's
  `document_ids`.
- **The proof.** P4's production side replays `LF`. Gate (d), `a_qdrant_p4` and the P4 rerank transcript must pass
  in full (v2.1, unchanged).
- **P2 on `document_ids` cases.** Exchanges up to and including the S25 by-id fetch are gated by the existing gate
  (a) rules. Every difference after the S25 fetch is reported as `fq16_drift`: listed with X and the differing
  values, never passed, never excused, and never counted as a gate failure or pass. The same holds when the live
  vision answers already differ between sides; those rows fall to the existing gate (a) attribution.
- **Row outcomes, per case:**

  | outcome | when |
  |---|---|
  | `asserted_deviation` | X is non-empty, the lab API response holds no out-of-subset `doc_id`, and the P4 `LF` gate passed in full |
  | `unexercised` | X is empty |
  | `failed` | the lab API response holds an out-of-subset `doc_id`, or the P4 `LF` gate failed |

- **Mutants:**
  - an out-of-subset id in the lab response is asserted;
  - an `LF` failure is asserted;
  - an empty X is asserted;
  - an `fq16_drift` row counts as a pass.

## R5 — what `LF` touches (amends v2.1 "Filtered replay store")
- Only entries `POST /collections/<…>_vision/points` (the by-id fetch `{ids, with_payload: true, with_vector:
  false}`, `qdrant_conn.py:1297-1326`) with status 200.
- Non-200 entries, S17 (the text collection's by-id fetch), the scrolls and every other entry are copied byte for
  byte.
- A point with a missing or non-string `doc_id`, or a missing or foreign `kb_id`, fails the derivation for that case
  (`gateway.go:355-371`, `shapes.go:843-849`).
- `LF` is valid only when the lab case had zero gateway refusals.
- **R6.** `LF` is a full store: it is derived for every case, and non-`document_ids` cases are copied unchanged. So
  P4 production reads one store per phase. The `P.<run>/startup` fallback has its own entry in `blocks.json`, and
  `prod-rerun p4` reads `LF`.
- **R11.** The mutant checks raw bytes for the copied entries and parsed results for the filtered ones. A further
  mutant alters an S17 entry.

## R3 — store names (amends v2.1 "Store labels")
- The derived store's kind is `F`, which no other kind starts with: `F<LABEL>.<run>`.
- A preflight resolves every read and write name of a command and refuses aliases (two kinds, one name).
- Mutant: an `L`+label name equal to an `F` name.

## R2 — re-snapshot (replaces partial 9 in v2.1)
**Against the manifest's `snapshot_after`**, only the fields it holds:
- per document: `run`, `progress`, `chunk_num`, `update_time`;
- the dataset digests;
- `ActiveTasks`, `dataset_tasks` and `visual_graph_sources` (`export.go:45-67`).

**Before against after each phase, per side, with no manifest target:**
- per-document `token_num`;
- per-dataset `doc_num`, `chunk_num` and `token_num`.

**Once:** the lab's dataset counters against the import's recomputation (`importer.go:628-640`).

Production is read through `q1e_prod_ro.sh`, the lab through the lab SQL helper.

## SETTLE items (implementer, each recorded in the report)
- **R4.** A retried P2 reads `M` under its own block entry. Pin that a P2 reading P1's `M` passes, and that a wrong
  kind's label fails.
- **R8, `has_id` clause:**
  - Qdrant point ids, not the payload `id`;
  - the union of both sides' out-of-universe ids;
  - create `must_not` when a filter has none;
  - add the clause before `stage_request_key`;
  - predict a bare MaxSim body with no filter (`qdrant_conn.py:746-756`) as unclaused, and record it.
- **R9, production lookup.**
  - Prove it with `resolve_model_id` plus that model row's `instance_id`: in the guarded harness, or as read-only
    SELECTs asserting exactly one row.
  - Record whether the single-active `default` fallback fired.
  - Add `profile` to `served_rerank`/`RERANK_FIELDS` (`q1e_lab_window.py:74`, `:166-176`).
- **R10.** Record that the legacy `ragflow_<tenant>_vision` collection is absent on both sides. The lab-only `GET
  …/exists` V3 count flag is reported as a known gateway consequence.
- **R12.** The "≥ 1 chunk" check before P1 is a lab API call outside the window, never against production. The
  subset is fixed before P1.
- **R13.** The N6 timing body follows TCM's step-0 structure.
- **R14, evidence size.**
  - Committed evidence files: under 1 MB in full; larger ones as `{sha256, size, path}` with the file retained.
  - The split `compare/<gate>.json` files: under 5 MB each.

## Process
- This amendment simplifies the F-Q-16 section by removal, and its other items are the reviewer's written fixes. It
  has no separate plan review round. The slice's code review checks it.
- The implementation goes in two steps, each verified by the main session:
  1. step 0, then the code, tests and mutation checks, then a smoke run (one dataset block, a small subset);
  2. after a code review, the full matrix.
