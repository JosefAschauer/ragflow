# Lab handover 2026-12-07z → next lab session

Supersedes `handover_20261207y_lab_next.md`. Its item 1 (items 2-4 of `handover_20261207w_lab_next.md`, unchanged,
with the D5 additions listed there), 07w's binding line and the process notes of 07w, 07x and 07y stay binding in
full. This file replaces 07y "Done" and item 0.

## Done this session (WP17 step 1, 07y item 0; `audits/upstream_delta_v110_20261207/`)

- **Route-around result 3** (DESIGN, the entry after "Route-around result 2"). **No new `yes`.**
  - Tool: `d3_routearound3.py l30|l87` writes `d3_routearound3_l30.tsv` and `d3_routearound3_l87.tsv`. They give the
    regex hits per enclosing function at the tag and at HEAD, marked `NEW`, `CHANGED` or `same`. Their limits are
    in DESIGN.
  - **Premise (also for results 1 and 2).** After the merge, every engine read still goes through
    `forkQdrantRouter`:
    - the `DocEngine` interface is unchanged;
    - `f456ecc83`'s `newDocEngine` is a `re-seat` that carries the lab qdrant case;
    - no backend is constructed outside `backends_*`;
    - HEAD's router implements none of the tag's five optional fast paths, so each falls back to `Search` or
      `RunSQL`.
  - **L30.** 15 functions are `NEW`. Every one is refused for fork datasets by the bounded engine's served shape:
    one index, one dataset, filter exactly `{doc_id}`, no match, rank or order. That leaves `LoadDocProducts`, a read
    already at HEAD, on the compile path that fork documents never reach.
    - `locate_search.go` goes through the NLP adapter (mixed refusal plus `guardFork`).
    - `claimSearchRows` is not new; the DESIGN wording is corrected.
  - **L87.** The three `RefuseMixed` hosts and their callers are unchanged. The lead read the chat and search savers.
    - The only stored key is `kb_ids`, with no alias bypass. The `UpdateSearch` guard re-seats before the merge loop.
    - Canvas DSL and Dify have no save-time host; retrieval-time hosts cover them. Memory stores no dataset set.
- **D5 additions:**
  - **Trap.** A later router `ChunkGrouper` or `RowWalker` must route the way `Search` does.
  - **Capability limits.** The new compile, wiki, artifact and embedding-switch reads are refused for fork datasets.
- **Checks** (all exit 0):
  - the `out_*.jsonl` assert;
  - `merge.py`: 738/738, 145 overrides;
  - `rescore_diff.py … d3_causes.tsv`: 13 flips, all caused;
  - `d3_sweep_check.py`;
  - `d3_adjacency_check.py`: 22 rows, 0 failing.
- **Counts.** `merged.tsv` is byte-identical. 35 `yes`: P-DEPLOY 16, P-PARSERS 7, P-RFCHAT 16, P-SYNC 4, P-XLANG 2.
  All five packages are still **WAIT/ADOPT**.

## Next (lab)

1. **Items 2, 3 and 4 of `handover_20261207w_lab_next.md`, unchanged** (item 2 verifies the 35 `yes` rows), with the
   07y D5 additions and the two above.

## Process notes

- **Advisor: 2 calls (start, close).** The start call asked for:
  - the router premise, cited to the `f456ecc83` row;
  - a shape table instead of a per-caller verdict;
  - per-function hit counts;
  - the `locate_search` service trace;
  - the search key-alias check.
- **Gate invocations,** for the next session (they take positional arguments):
  - `merge.py .`;
  - `rescore_diff.py ../upstream_delta_20261201/merged.tsv merged.tsv rescore_diff.tsv d3_causes.tsv`;
  - `d3_sweep_check.py .`;
  - from the repository root, `d3_adjacency_check.py docs/develop/audits/upstream_delta_v110_20261207`.
- `AGENTS.md` in the working tree is not ours. Register sweep: audit-only work; no fork-side defect found.
