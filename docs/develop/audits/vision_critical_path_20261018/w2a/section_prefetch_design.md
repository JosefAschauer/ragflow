# Section walk: one page query per document (design, 2026-10-20; operator: fix code first)

## Hard facts (verified this session)

- Step 0 run 1 (`step0_findings.md` F2): `assemble_section_groups` (`dialog_service.py:1925-1930`) took 163 s (turn 1)
  and 558 s (turn 2); the store log shows 202 / 647 serial `points/scroll` on the TCM text collection, almost all
  distinct ~434-byte single-page `PageChunks.prefetch` bodies.
- Mechanism: `assemble_groups_sync` (`section_evidence.py:259-320`) → per candidate chunk `owning_node_index(doc.nodes,
  stored, doc.pages)` (`rag/utils/sections.py:241-262`) walks the outline backwards from the chunk's page and calls
  `anchor_of` (`:232-238`) → `chunks_by_page.get(page)` for every bookmark page at or before the chunk until an
  anchored bookmark at/before it is found. `PageChunks.get` (`section_evidence.py:92-97`) fetches each missing page
  with its own `data_store.search` (a full scan: `doc_id`, `page_num_int`, `available_int` have no payload index in lab
  or production). `_prefetch_segment_pages` (`:322-345`) prefetches only `lo..hi` around each chunk (the nearest
  bookmark pages), so unanchored bookmarks before `lo` are fetched one page at a time.
- Check against the outlines (lab doc-meta = production's, all 63 docs equal): the distinct bookmark pages ≤ each
  outlined candidate document's highest candidate page sum to 192 (turn 1) and 640 (turn 2) — the observed 202 / 647
  scrolls minus the batched ones. One document (`80b4955b…`, 1,490 outline nodes) contributes 405.
- One scroll costs 0.48 s (production, warm) to 0.8 s (lab) with the same body; code (`section_evidence.py`,
  `sections.py`) and data are byte-equal to production, so production's TCM chat pays the same.
- `PageChunks.prefetch` already fetches any page set in one query, exhaustive (re-query sized by the exact count).
  `get(page)` on a prefetched page returns exactly what the lazy fetch would (same condition, same grouping by first
  page): prefetching more pages changes no result, only the number of queries.

## Change (vendored fork code; also the production fix)

In `_prefetch_segment_pages`, the wanted set per outlined document also covers the backward walk's reach: every
bookmark page `p` with `p ≤` that document's highest candidate page (the pages `owning_node_index` may call
`anchor_of` on), in the same single `prefetch` call. Nothing else changes: the walk, `section_members`, the lazy
fallback and all results stay as they are.

- Why not lazy windowing in `PageChunks.get`: it would change the fetch for every caller (routing too) and still need
  a window heuristic; the outline already names exactly the pages the walk can touch.
- Cost bound: one query per outlined candidate document; rows = chunks on the union of its bookmark pages ≤ max page
  plus the segment pages (turn 2's largest: 405 bookmark pages of `80b4955b…`). The exhaustive re-query path already
  handles a window larger than `_PAGE_BATCH`.
- `resolve_references_sync` (routing, `:169-240`) has the same pattern only for confirmed candidates (`anchor_of` per
  candidate heading) and prefetches the routed section's bounds already; out of scope unless the reach evidence shows
  it on the TCM path (it runs only for numbered section references, none of the 11 cases).

## Writers / reach

`PageChunks` is read-only (search only). `_prefetch_segment_pages` has one caller (`assemble_groups_sync`,
`section_evidence.py:287`, only when `group_selected`). No write, no new guard.

## Pins (one per cell; vendored tests under `vendor/test/unit_test/...` beside the existing section_evidence tests, and
the sidecar's lab-change record)

| Cell | Pin |
|---|---|
| chunk whose owning bookmark is the nearest one (today's case) | same package as before; 1 search per doc |
| chunk preceded by k unanchored bookmarks | same package as before; 1 search per doc (was 1 + k) |
| several candidates in one doc at different pages | 1 search per doc; wanted = union |
| doc without outline / not outlined | no search (unchanged) |
| result equivalence | for a fixture outline + chunks, `assemble_groups_sync` output equals the old code's (golden), with prefetch on |
| total > `_PAGE_BATCH` | exhaustive re-query still returns all rows |

Mutation: drop the new reach term → the k-unanchored pin sees 1 + k searches.

## Observable

Re-run step 0: per turn, `points/scroll` count on the text collection ≈ number of outlined candidate documents (+
the few batched retrieval scrolls), the section step's time (pull-in → `Evidence trace [selected]`) in seconds, and
the package (`Evidence trace [selected]` ids) unchanged versus run 1 for turn 1 (same inputs).

## Records

- Vendored lab change in the manifest (`vendor_tool.py` lab-change record) with this design as reason.
- Register entry in `docs/develop/production_bug_register.md` with the production fix steps (same patch) — the
  register is shared with another session: append only, after checking its working-tree state.

## v2 (review r1 → this version; `review_section_prefetch_r1.md`, Codex gpt-6-astra REWORK, findings verified by the main agent)

Supersedes "Change", "Pins" and "Observable" above where they differ.

**Why batching, not payload indexes (#8):** indexes would change production's collections (schema, build time, disk)
and are an operator decision; batching is a code-only change with the same production patch.

**Facts added.** #1 verified (`section_evidence.py:88-94`): `prefetch` appends each returned row to
`_pages[first_page]` whenever that page is cached, also when it was cached by an *earlier* batch; a chunk spanning
pages [p, q] fetched via p and later via q is stored twice, which can unanchor a heading (`sections.py:154-155`) and
inflate a manifest. Batch boundaries therefore change results today (production too). #4 verified: run 1 logged no
`Evidence trace [groups]` (`dialog_service.py:2087-2089` logs whenever a manifest exists): the 163 s / 558 s formed no
group on TCM. #2: one `search` on the filter-only Qdrant path reads all matches in 256-row scrolls before cutting
(`qdrant_conn.py:1502, 1530`), and the sized re-query reads them again.

**Change v2 (two parts, both vendored, same production patch):**
1. *Duplicate fix:* `prefetch` appends a row only when its first page is in this call's `missing`. Intentional result
   difference from the fork (it removes batch-dependent duplicates); production register entry.
2. *Miss-driven batch for the ownership walk* (#3): `assemble_groups_sync` keeps today's `_prefetch_segment_pages`
   (lo..hi). The ownership walk gets a per-document adapter around `doc.pages` whose first *miss* fetches, in one
   `prefetch`, every not-yet-cached bookmark page ≤ that document's highest candidate page (the walk's coverage);
   later misses go to the lazy path as today. A turn whose nearest bookmarks are anchored makes no extra query.
   `PageChunks.get` and routing are untouched. (#5) The segment range prefetch at `:306` is skipped when the closing
   bookmark has no anchor (the section is then unresolved anyway; `section_members` returns before reading members
   only if `anchor_of(end)` is None — the implementer confirms the order and keeps results identical).

**Cost statement (#2):** per document at most one coverage `prefetch`: ceil(R/256) scroll calls for R matching rows,
×2 when R > `_PAGE_BATCH` (sized re-query), ~7.5 KB per row on the wire (run-1 store log). Worst case on run 1:
`80b4955b…`'s 405 bookmark pages. Peak memory: the rows of that one document.

**Pins v2 (#6), on a fake data store that behaves like Qdrant's filter-only path (any-element match on list fields,
exact total, cut-after-full-read, records each search and its scroll count):**

| Cell | Pin |
|---|---|
| chunk spanning [p,q], fetched via p then q (incl. a cache filled by routing) | one copy (part 1) |
| nearest bookmark anchored | no coverage fetch; searches as today |
| k unanchored bookmarks before the chunk | one coverage fetch instead of k |
| several candidates in one doc | at most one coverage fetch per doc |
| non-monotonic outline (A@2, B@100, U@4, C@6) | result equal to the old code (no duplicates involved) |
| closing bookmark unanchored | `:306` range not fetched; section unresolved as before |
| R = 256 and R > 256 | all rows; search and scroll counts as stated |
| short re-query `RuntimeError` | logged; walk completes on the lazy path |
| empty results; `group_selected=False`; doc without outline | unchanged |
| equivalence | ordered package + manifests equal the old code on fresh caches with deep-copied candidates, except the part-1 cells (golden states the difference) |

Mutations: drop the `missing` check (duplicate pin fails); drop the coverage adapter (k-unanchored pin fails); make
coverage unconditional (nearest-anchored pin fails); drop the `:306` skip (closing-unanchored pin fails).

**Observable v2:** a log line per turn with coverage-prefetch calls, searches and pages (the fix's own counter), the
section step's seconds (pull-in → `Evidence trace [selected]`), and the store log's scroll count; turn 1's
`Evidence trace [selected]` ids equal run 1's unless a part-1 duplicate was involved (then listed).

**Records:** vendored lab change (manifest), production register entry covering both parts with the patch; a
separate register/ledger item for F2b: "TCM outlines form no section group" (cause unknown; #4), and the routing
`anchor_of` pre-confirmation cost (#7) noted there.

## v2.1 (review r2 → final; `review_section_prefetch_r2.md`, APPROVE-WITH-FIXES, cap reached; operator 2026-10-20: fold and implement)

Supersedes v2 where they differ.
- **Coverage is walk-ordered doubling (r2 #1).** On a miss during the ownership walk of one document, the adapter
  fetches, in one `prefetch`, the next N uncached bookmark pages in the walk's own order (nodes reversed, page ≤ the
  chunk's page), N = 1, 2, 4, … per successive miss of that document: about log2(k)+1 queries for a walk of k
  bookmark pages, at most 2× the pages the walk touches. A turn whose nearest bookmark is anchored makes the same
  query as today. Pin: short walk on a large outline (p600 unanchored, p500 anchored) → no more searches than today.
- **`:306` skip only when the closing page is cached and unanchored (r2 #2);** otherwise today's range fetch. Pins:
  cached-unanchored (skip) and uncached-anchored (fetch as today).
- **Cost statement (r2 #3):** peak memory = every document's cached rows for the turn (one `OutlineCatalog` per turn)
  plus the in-flight rows, ×2 during a sized re-query; R = 0 still costs one search. On TCM run 1 the walk read 178
  scrolls / 4.3 MB (turn 1) and 626 / 13.3 MB (turn 2); coverage with the sized re-query reads about 2× those bytes in
  far fewer serial queries (accepted, recorded).
- **Miss detection (r2 #4):** a read-only `PageChunks.__contains__(page)`; `get` unchanged; no seeded set (pages
  routing cached count as cached).
- **Failure contract (r2 #5):** a coverage attempt is marked used before it runs; any `Exception` is caught, logged
  once per document, and that document falls back to plain `get` (the raise at `:87` precedes the cache writes, so the
  cache stays clean). Pins: a non-`RuntimeError` failure; a failed coverage followed by several misses (one attempt).
- **Test harness (r2 #6):** the fake store goes behind `settings.retriever = Dealer(fake_store)` as
  `test_section_evidence.py:120` does, so `_as_chunk` builds real ranked chunks.
