# Gate Q1 — slice Q1-e3 plan v2.4: the TCM pair rule (2026-10-13)

Amends ruling 4 of `q1e3_plan_v2_3.md`, and nothing else.

## Why
Fix round 2 corrected the ranking's denominator, as review finding 6 asked: the whole figure population of each
document, read from the visual-graph figure entities. The per-document rule then selected two near-duplicate documents,
`9a20eeb8…` and `9af98282…`, both with 1,442 chunks. Their visually-similar edges mostly join each other: of 2,671,
only 131 leave the pair. F-Q-16 shows only when an S25 neighbour from outside the subset is dropped. A pair that mostly
links to itself therefore rarely exercises it. No full-matrix case has run on any subset yet.

## Operator ruling, 2026-10-13
**The TCM `document_ids` pair is scored as a pair, by its visually-similar edges that leave the pair.**
- **Candidates:** every unordered pair of TCM manifest documents.
- **Score:** the number of visually-similar relation edges, in either direction, between a figure of either pair
  document and a figure of a document outside the pair. Edges between the two pair documents do not count.
- **Tie-break:** the share of the pair's figure population (the figure entity rows) with at least one such edge,
  then the document ids.
- **Selection:** the top pair that passes the existing ≥ 1-chunk pre-check for both questions; otherwise the next
  pair. The pair ranking, top 10 with score and share, is recorded in `cases.json` with the rule text.
- **Unchanged:**
  - the graph-row gate must have passed first;
  - the questions;
  - music and Psychology's chunk-count rule;
  - the "unexercised" consequence of v2.3.

## Process
- The implementer adds tests and mutants:
  - an intra-pair edge counted as leaving;
  - per-document scoring in place of pair scoring;
  - a wrong tie-break.
- `cases.json` is regenerated, and the fix-2 file is kept.
- The fix-round-2 re-review covers this change too.
