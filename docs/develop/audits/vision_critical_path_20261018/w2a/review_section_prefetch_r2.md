# Review r2 (final round) — section_prefetch_design.md v2 (2026-10-20)

Reviewer: codex gpt-6-astra (profile: default). Every finding below was checked against the code by the reviewer agent; the agent's own additions are marked "in-model".
Raw Codex output: /tmp/ragflow-go-codex-review-prefetch-r2.out (exit 0). Codex ran its in-memory reproductions inside the read-only sandbox, and git status shows no change to the tree.

## Impact checked

- CodeGraph CLI. Codex ran `impact/callers/callees/node`; the agent ran `callers` on `_prefetch_segment_pages`, `owning_node_index`, `section_members`, `anchor_of` and `assemble_groups_sync`. Grep was used for the `doc.pages` method calls that CodeGraph misses.
- `_prefetch_segment_pages` has one caller: `assemble_groups_sync` (section_evidence.py:287).
- `PageChunks.prefetch` is called by `get` (:100), routing (:224), the segment range (:306) and the segment prefetch (:342).
- Real page readers are duck-typed: the stored lookup (:298), `anchor_of` (sections.py:238) and `section_members` (sections.py:218).
- `owning_node_index` is called by `assemble_groups_sync` (:300) and by test_sections.py:117.
- `anchor_of` is called by `owning_node_index`, `section_members` and `resolve_references_sync` (:200).
- `section_members` is called by assembly (:307), routing (:225) and the test_sections tests.
- `PageChunks` and `OutlineCatalog` are constructed only at section_evidence.py:144 and dialog_service.py:1712. There is one catalog per turn, shared by routing and assembly, and it keeps every document's `_pages` for the whole turn.
- Serena supports only Go in this checkout. There are no writers: `PageChunks` only searches.

## Findings

| # | Sev | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | design:89-91; sections.py:248-259 | A first miss does not show that the walk is long. A short walk on a large outline triggers the full coverage fetch. Example: the nearest bookmark (p600) is unanchored and the previous one (p500) is anchored. Today that costs 1 lazy query for 1 row. v2 costs 2 searches for 500 rows each (Codex reproduction with the real PageChunks). This is a cost regression on other datasets with no change to results. r1 #3 is only partly addressed. | Bound the overfetch by the walk. On each miss, prefetch the next N not-yet-cached bookmark pages in the walk's own visiting order (nodes in reverse, page <= chunk page), with N doubling from 1 per miss and capped at the coverage set. The walk's order also covers non-monotonic outlines. This gives at most ~log2(k)+1 queries where today has k, and fetches at most 2x the pages the walk touches. Otherwise accept the regression explicitly in the design and the register. Pin: a short walk on a large outline gives 1 extra query and about 1 page. | VERIFIED |
| 2 | Low | design:93-95; sections.py:209-212 | `section_members` reads `anchor_of(start)`, then `anchor_of(end)`, then returns unresolved if either is None. Only after that does it read the range (:217-218), so a skip keeps results identical. But running `anchor_of(end)` on an uncached end page is itself a lazy query. When the end anchor exists, the range prefetch still follows. Codex reproduction on A@2,B@100,U@4,C@6: 3 searches today, 4 with the precheck, same members. This happens only when the closing page is in neither lo..hi nor the walk's coverage (non-monotonic outlines). | Skip only when the closing page is already cached and its anchor is None. If it is uncached, keep today's range fetch. Pins: one for cached-unanchored (skip) and one for uncached-anchored (unchanged count). | VERIFIED |
| 3 | Low | design:97-99 | The cost statement is wrong in two places. (a) "Peak memory: the rows of that one document" is wrong: `OutlineCatalog._docs` keeps every document's `_pages` until the turn ends. Peak memory is all cached rows plus the in-flight `rows` dict, which is 2x during the sized re-query. (b) ceil(R/256) gives 0 for R=0, but a non-empty `missing` with no matches still costs one search and one scroll. Measured bound (in-model, from step0_store.txt, scroll bodies of 400-480 B): turn 1 had 178 such scrolls returning 4.3 MB; turn 2 had 626 returning 13.3 MB, about 1,780 rows at ~7.5 KB per row. On TCM, coverage therefore reads about the same bytes as today, x2 for the re-query (~27 MB on turn 2). | Restate: per document, at most 1 + ceil(R/256) scroll calls (x2 when R > 256), and a minimum of 1 even when R=0. Retained memory is the sum over the turn's documents. Wire bytes are about 7.5 KB per row per pass. Quote the measured turn-2 bound. | VERIFIED |
| 4 | Low | design:89; section_evidence.py:66,96-101 | (in-model) Miss detection is not specified. `PageChunks` exposes no cache membership (`_pages` is private, and `get` fetches automatically). The adapter cannot tell a miss without new surface or private access. The choice decides the pin "cache filled by routing". | Add `PageChunks.__contains__(page)`, a read-only change that leaves `get` as is. The dict-based `Pages` test stub already supports `in`. Do not keep a separate seeded set, because it would count routing-cached pages as misses. | VERIFIED |
| 5 | Low | design:89-91,111; section_evidence.py:82-89,309-311 | (in-model; Codex agrees) The coverage failure contract is not specified. An exception that escapes the adapter reaches :309, and the chunk is kept alone (result change). A failed attempt that is retried on every later miss costs more than today's path. The raise at :87 happens before :88-89 mark pages cached, so a lazy fallback starts from a clean cache. | Mark the coverage attempt as used before fetching. Catch any Exception, log it once per document, and then use the plain `get`. Pins: a non-RuntimeError store failure, and a failed coverage followed by several misses and candidates (one attempt, walk completes, chunk still grouped). | VERIFIED |
| 6 | Low | design:101-102; section_evidence.py:72,110 | The fake-store pin setup is incomplete. `_as_chunk` calls `settings.retriever._build_ranked_chunk` and `prefetch` reads `settings.retriever.dataStore`. A store-only fake cannot exercise the real `PageChunks`. | Patch `settings.retriever` with `Dealer(fake_store)`, following the precedent at test_section_evidence.py:120. The fake implements `search`, `get_fields` and `get_total`, plus the `must_not exists` clause. | VERIFIED |

## Verified clean

- r1 #1 is fixed correctly. With "append only if first page is in this call's `missing`", each `_pages[p]` is the same whatever the batch boundaries. A [p,q] chunk returned through q alone is dropped, and it arrives exactly once when p is fetched (its `page_num_int[0]`, sections.py:72-78, is always in the `page_num_int` the query matches). Duplicates were the only difference, because lookup, alignment and member order all sort or take the first match. Given part 1, any prefetch pattern gives identical results, which supports the claim "identical except the part-1 cells".
- The adapter can be built without touching `PageChunks.get` or routing. After a coverage fetch the walk has no further misses, because `owning_node_index` reads only bookmark pages <= the chunk page <= the document's maximum candidate page (sections.py:250).
- r1 #2, #3 and #5: partly addressed (see 1-3 above). r1 #4, #7 and #8: addressed. r1 #6: the approach can be implemented (see 4-6).
- `group_completeness` returns one entry per manifest (:395-405). Zero `Evidence trace [groups]` lines therefore means zero manifests (supports r1 #4).
- Normal turns: catalog turns (`group_selected=False`) and documents without an outline make no coverage call. When the nearest bookmark is anchored, there is no extra query in a monotonic outline.

## Tests touched

None (design review). The existing tests use the dict `Pages` stub (test_section_evidence.py:32-37), which none of the new pins can use.

## Remaining risk (final round)

- Regression (cost, no result change): first-miss coverage overfetches on short walks over large outlines (#1). It goes away with walk-ordered doubling, or stays as an accepted, recorded cost.
- Regression (cost, Low): the :306 precheck adds a query on an uncached closing page (#2). It goes away with the cached-only condition.
- Regression (cost, TCM): the coverage re-query reads R rows twice (~27 MB on turn 2, against ~13 MB today in bytes), but makes far fewer serial scrolls. This is accepted in v2.
- Intentional result change: the part-1 duplicate fix (recorded as a production register entry).
- Pre-existing: the batch-dependent duplicate append (fixed by part 1); TCM outlines form no section groups (F2b, cause unknown); routing's per-candidate-heading lazy `anchor_of` (r1 #7, deferred); no payload index on `doc_id`/`page_num_int` (operator decision).

## Verdict

APPROVE-WITH-FIXES. Codex said REWORK, citing #1 and #2 as regressions. Both are cost-only, and each has a precise fix stated above. Folding #1-#6 into the design text should not need a third design round. The code review checks them through the pins. #1 needs the operator to choose between walk-ordered doubling (recommended) and accepting the overfetch.
