# Review r1 — section prefetch implementation (lab/section-prefetch 33383e32e, 7e598e8e7)

Reviewer: codex gpt-6-astra (profile: default), findings verified in-model. TIER: complex.
Raw Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/49471b96-21d4-4166-8ecf-11cd1cdf88cf/scratchpad/codex-section-prefetch-impl-r1.out
Tree untouched after Codex (`git status --short`: only untracked .codegraph/ .serena/).

## Impact checked
- CodeGraph index of /home/jo/rf/ragflow_go-section-prefetch is STALE (pre-change line numbers; `codegraph callers
  ownership_walk` -> not found). Run `codegraph init`/sync on the worktree. New symbols were traced by literal grep (gap).
- owning_node_index <- assemble_groups_sync (section_evidence.py:318), test_sections.py.
- section_members <- assemble_groups_sync :325, resolve_references_sync :240, test_sections.py.
- closing_index <- section_members, section_pages, _closing_known_unanchored :384.
- anchor_of <- resolve_references_sync :215, owning_node_index, section_members, _closing_known_unanchored :387.
- assemble_groups_sync <- assemble_section_groups :415 <- dialog_service.py:1927; catalog = OutlineCatalog (dialog_service.py:1712),
  shared with routing (pages cached by routing count as cached).
- PageChunks.prefetch <- PageChunks.get, resolve_references_sync :239, assemble_groups_sync :324, _prefetch_segment_pages :410,
  _WalkCoverage.get :373. PageChunks.__contains__ <- _WalkCoverage.get :366-367, _closing_known_unanchored :387.
- searches / page_searches <- assemble_groups_sync :302, :340 only (log line). Test fake Catalog.page_searches (test file :65).
- final_payload <- w2a_step0.py:773 (evaluate_turn), :995 (report). Fork keyless yields (dialog_service.py:496, :3699) are final ones.

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | vendor/api/db/services/section_evidence.py:353,369 | `batch` persists per document across candidates, so later short walks fetch large batches they never read; the docstring/design bound "at most twice the pages the walk reads" holds only for the first walk. Codex scenario: 5 candidates (p100..p500), each nearest bookmark unanchored and predecessor anchored: 31 coverage pages in batches 1,2,4,8,16 vs the fork's 5 single-page queries (same 5 queries, ~6x rows). Results identical. | Reset `batch = 1` in `reading()` (per-walk doubling; pages already cached are skipped anyway), add a pin for this shape; or correct the bound in docstring/design. | VERIFIED (code) |
| 2 | Low (Codex: Medium) | section_evidence.py:93-101 with :372-378 | `prefetch` marks every page cached (`[]`) before converting rows; a raise in `_as_chunk` mid-loop leaves partial buckets. The fork propagates such an error (chunk kept alone); the coverage `except` now swallows it and `pages.get(page)` returns the partial bucket, which can change ownership (Codex fault injection: outline Alpha@1, Zeta@10, Beta@2, Upsilon@3, chunk p4 -> Alpha group instead of chunk alone). The design's "the raise at :87 precedes the cache writes" covers only store errors. Trigger needs a row-conversion failure (unlikely). | Build buckets in a local dict, publish to `self._pages` after the loop (also fixes the fork's pre-existing partial write). Pin: conversion failure during coverage. | VERIFIED behaviour, trigger SUSPECTED |
| 3 | Medium | pb5_production_patch.diff; test file :65 | The production patch carries only the two runtime files. Production's test_section_evidence.py is byte-equal to the pre-change vendored one (sha e7eadcb0...), whose `Catalog` fake has no `page_searches`; the new unconditional `catalog.page_searches()` (:302) makes the six existing assemble tests raise AttributeError in production. Patch equals the runtime diff byte-for-byte, not the full vendored diff. | Include the test-file diff (fake + new pins) in the production patch. | VERIFIED |
| 4 | Low | vendor/rag/utils/sections.py:241-244, :254 | `ownership_walk` int()s the page of every bookmark eagerly; the fork's loop only for bookmarks visited before the owner was found. A non-numeric page earlier in reading order than the owner now raises (chunk kept alone) where the fork grouped. Outline pages are ints in practice. | Make it a generator, or accept and note. | VERIFIED code, reachability SUSPECTED |

## Verified clean
- ownership_walk filter equals the old loop (`not node_page or int(node_page) > page` -> skip), incl. falsy pages; `node_page` value unchanged.
- `reading(page)` uses the ranked chunk's first page; `stored` comes from bucket `page`, whose rows all have first page == page, so the order equals the walk owning_node_index performs. `_order` reset per chunk is correct; `batch` persistence is a cost issue only (#1).
- Page buckets are batch-independent after part 1: a row with first page p always matches a fetch of p (any-element filter), so extra coverage pages cannot change any bucket; output equals the fork except the part-1 duplicate cells.
- `_closing_known_unanchored`: section_members checks closing_index, section_pages, start anchor, end anchor before reading the range; start is anchored (owner), end page cached and unanchored -> UNRESOLVED_UNANCHORED either way; uses read-only `__contains__`, never fetches. Fork's range-prefetch failure also yields "chunk alone", so the skip is outcome-neutral.
- Store-error and short re-query failures raise before cache writes; attempt counted before it runs; one log per doc; fallback is plain `get`.
- Normal turns: nearest bookmark page is cached by `_prefetch_segment_pages`, so no coverage query (pinned).
- F1 evaluator: `event.get("final", True)` matches conversation_service.py:193; pins cover absent/true/false.
- manifest.json bytes/sha256/fork_sha256 match files and pre-change blobs; test_vendor LAB_CHANGES matches; `vendor_tool.py verify` true. Production runtime files equal the fork digests.

## Tests touched
- vendor test_section_evidence.py (+280: Qdrant-like fake store behind Dealer, goldens from fork b004497f4), test_w2a_step0.py (+13).
- Pin gaps: cross-candidate overfetch shape (#1); conversion failure during coverage (#2); bookmarks without a page inside the walk (ownership_walk equivalence pinned only indirectly).

## Verdict
SHIP WITH FIXES — #3 must be fixed before the production patch is applied; #1 should be fixed (or the bound corrected) before relying on the cost claim; #2 and #4 are low.
