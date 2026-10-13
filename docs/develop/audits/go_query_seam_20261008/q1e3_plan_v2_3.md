# Gate Q1 — slice Q1-e3 plan v2.3: operator rulings and the step-1 review fixes (2026-10-13)

Amends `q1e3_plan.md`, `_v2.md`, `_v2_1.md` and `_v2_2.md`. Inputs:
- the step-1 implementation report `q1e3_implementation_report.md` (smoke `r20261013t101454`);
- the step-1 code review `review_q1e3_step1.md` (Codex gpt-6.1-sol: REWORK, 14 findings);
- the main session verified every finding against the code before writing this.

## Operator rulings, 2026-10-13
1. **Out-of-universe rows: check that the graph rows are equal.**
   - No literal has_id list is added to request bodies.
   - P3's has_id clause stays over the points the chunk-retrieval filters can return. That set is empty today. The
     clause is unchanged, because P3 promotes only `/points/query` bodies, and all of them carry
     `must_not available_int < 1`.
   - The rows those filters cannot return are gated by the graph-row gate (below).
2. **Gate (b) exact ties: the order inside a group of bit-identical scores is free.**
   - The ids and the score sequence stay exact, and so do `only_lab`/`only_prod`.
   - A tie group crossing the result limit still fails, because its members differ.
   - This is a dated criteria amendment (below), not a code-only change.
3. **Live rerank scores stay drift.** The probe is not clean (max |Δ| 6.5e-4). The P4 rerank transcripts still gate
   exactly through replay.
4. **TCM `document_ids` subset: picked by cross-document visually-similar edges** (below). The questions are unchanged.

## Facts (main session, read-only, 2026-10-13)
- **The S24 relation scrolls carry no `available_int` clause** (`search.py:663-674`). Their filter is
  `knowledge_graph_kwd` relation, `visual_graph_kwd` vg1, `important_kwd` visually_similar, `from_entity_kwd` or
  `to_entity_kwd`, plus `kb_id`. They read exactly the graph rows (`available_int 0`) that the step-1 "reachable" rule
  called unreachable. That rule's premise (report line 84) was false; the review's finding 1 covers it.
- **Out-of-universe rows per dataset** (`step0.json` universe):

  | dataset | production | lab | split |
  |---|---|---|---|
  | TCM | 314,130 | 314,126 | graph 314,126 on both sides; plain 4, production only |
  | music | 38,753 | 0 | graph 24,014 and plain 14,739, all production only |
  | Psychology | 0 | 0 | — |

- **The lab import has no music visual-graph rows.** music's `visual_graph_enabled` is off on both sides. Its own
  cases never issue S24.
- **The three-dataset cases** take `parser_configs[0]` (`search.py:443`) from `KnowledgebaseService.get_by_ids`, a
  `WHERE id IN` lookup without ORDER BY. The Go lab's choice is not yet established. If either side picks TCM's
  config (`neighbor_k` 2), S24 runs over `kb_ids` that include music, where the two sides differ by 24,014 rows.
- This import gap is recorded as an F-e leftover in the ledger checkpoint of this slice. It is not investigated
  further here.

## Graph-row gate (ruling 1; review finding 1)
Per side, for every dataset whose graph rows S24 can reach in a case of the matrix. That is TCM, plus music if step
G0 finds that any three-dataset case can select a visual-graph-enabled config.
- **G0, before P1.** Establish the config each side selects for the three-dataset cases:
  - production by the fork's code path, read-only (the `get_by_ids` order observed by a read-only SELECT of that
    statement);
  - the lab by the Go route's code path (CodeGraph).

  Record both. If either side can select TCM's config, music joins the gate. The gate then stops the run on the
  24,014-row difference, and the main session takes it back to the operator.
- **Count.** The relation rows `knowledge_graph_kwd=relation AND visual_graph_kwd=vg1 AND
  important_kwd=visually_similar AND kb_id=<kb>` must be equal on both sides.
- **Digest.** A digest over `(id, from_entity_kwd, to_entity_kwd, important_kwd, weight_int, source_id)` of those rows
  must be equal on both sides.
- **Manifest anchor.** The lab's `visual_graph_sources` digest must equal the manifest's; the port already exists in
  step 0.
- **Literal counts.** The literal out-of-universe counts, split into graph and plain, go into every before/after
  comparison on both sides. The always-zero reachable count alone is not enough.
- **Wording.** The `q1e_data_gates.py` docstring and `universe_rule` say: "reachable by the chunk-retrieval filters
  (available_int clause); S24 reads graph rows and is covered by the graph-row gate". The implementation report
  corrects line 84.

## Snapshot anchoring (amends v2.2 R2; review finding 3)
- `phase_snapshot` takes a fixed reference, made of:
  - the data-gates record (the universe counts on both sides, the graph-row gate values, the lab documents and
    counters as recounted);
  - the previous phase's `after`.
- Every `before` is compared against that reference, and every `after` against its `before`. A change between phases
  (including between windows, and between `derive-lf` and P4) then stops the run.
- **Review finding 4.** The lab recount first requires the lab's kb ids and document ids per kb to equal the manifest
  selection, including `kb_id` ownership. It then compares the lab's `chunk_num`/`progress` against
  `snapshot_after.documents`.
- **Review finding 5.** `snapshotted` wraps the phase body in try/finally. The `after` snapshot always runs, and the
  original error is recorded. `phase_snapshot` turns `subprocess.SubprocessError` (and any other exception) into a
  problem instead of escaping.

## Criteria amendment route (ruling 2; review finding 9)
- **Command.** `criteria --amends <path> --ruling "<date>: <text>"` writes `criteria_<n>.json`:
  `{amends: sha256(previous), ruling, registered, changed: {key: [old, new]}}`. The original `criteria.json` is never
  rewritten.
- **Compare** takes the chain and verifies each `amends` hash. A file registered after a block's first phase began
  must carry a ruling. Compare records every hash.
- **Rules live in the criteria.** The gate (b) tie rule is read from the criteria document, as a key such as
  `gate_b.exact_tie_order: "set"`, not from a code constant.
- **Tie rule.**
  - Partition each side's answer into maximal runs of equal score (equality of the parsed float).
  - The runs' score sequences must be equal, and so must each run's position range.
  - Within a run, the id sets must be equal.
  - The row records `tie_groups_reordered`.
- **The smoke** keeps its original summary, where the two (b) rows are failed under `criteria.json`. A re-evaluation
  under `criteria_2.json` is written next to it and labelled as such.

## F-Q-16 subset rule (ruling 4; amends v2.1 partial 16 for the TCM `document_ids` block only)
- **Scroll.** Before the window, a read-only scroll of the lab's TCM text collection reads the relation rows (the
  graph-row gate's filter).
- **Per TCM manifest document d**, with figure entities `fig:<d>:…`:
  - the number of its figure entities with at least one visually-similar edge to a figure of another document, in
    either direction;
  - that number's share of d's figure entities;
  - the number of such edges.
- **Ranking.** Documents are ranked by the share, then the count. The subset is the top 2, with the existing ≥ 1-chunk
  pre-check and fallback to the next documents. The ranking is recorded in `cases.json` with the field source.
- The graph-row gate must have passed first, so the ranking holds on both sides.
- **music and Psychology** `document_ids` subsets keep the chunk-count rule.
- **If F-Q-16 still comes out `unexercised` in the full matrix,** the report states that Q1-e3 does not prove F-Q-16,
  and that the gateway unit tests remain its proof.

## Remaining review findings
- **2, coverage.**
  - `compare` emits an `unexercised` row (reason "no block") for every `cases.json` case without a block.
  - `summary.json` records `coverage: {cases, compared, missing}`.
  - The full-matrix verdict requires `missing == []`. A compare given an explicit `--blocks` subset is labelled
    partial.
- **6.** `fq16_row` checks the P4 F gate before the empty-X branch: a failed F gate fails the row even when X is
  empty. Test and mutant.
- **7.** The block index stores `rundir` relative to the repository, and `block_of` resolves it and checks it is
  contained. The committed `q1e3/blocks.json` is rewritten.
- **8.** New mutants:
  - `runtime_model_name` dropped from the mirrored keys;
  - `existing = []` in the `default` guard;
  - the landing check disabled;
  - a fallback taken with two active instances.

  S1/S2 are replaced by a test that asserts `STORE_KINDS` is prefix-free, with a mutant adding a prefix kind.
- **10.** `cmd_p4` and `compare` require `F.derived_from` to equal the block's current L store.
- **11.** Boundary mutants for `split_at_s25`: the S25 fetch itself left ungated, and the first S25 taken instead of
  the last. Each comes with a distinguishing test.
- **12.** The superseded fixtures are removed or updated:
  - the row-98 shape in `test_q1e_prod.py` becomes the provider-instance shape;
  - the Psychology-only dialog statement in `test_q1e_window.py` is dropped.
- **13.** `s_db_change` re-reads the lab's VLLM instances immediately before it inserts, and refuses a `default`
  instance.
- **14.** `index_add_block` refuses a differing proof label for an existing run.

## Process
- **No separate plan review round** for this amendment: it carries the operator's rulings and the reviewer's own
  fixes. One fix round implements it.
- **Main-session verification:**
  - host suites and lab runtime;
  - all mutation checks;
  - G0 and the graph-row gate values;
  - the new TCM subset;
  - the smoke re-evaluation under `criteria_2.json`.
- **Then** a short Codex re-review of the fix diff, then a local commit, then the full matrix in one window.
- **The full matrix stops:**
  - on the hard stops of `q1e3_plan.md`;
  - on a graph-row gate failure;
  - on missing coverage.
