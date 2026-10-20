# Review r2 (FINAL) — section prefetch implementation fix round (lab/section-prefetch 5ed4857c1)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified in-model. TIER: regular.
Raw Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/49471b96-21d4-4166-8ecf-11cd1cdf88cf/scratchpad/codex-section-prefetch-impl-r2.out
Tree untouched after Codex (`git status --short`: only untracked .codegraph/ .serena/).

## Impact checked
- CodeGraph is initialized and current on /home/jo/rf/ragflow_go-section-prefetch (`codegraph callers`; Codex also ran impact/callees/node).
- ownership_walk <- owning_node_index (sections.py:252), _WalkCoverage.reading (section_evidence.py:359).
- owning_node_index <- assemble_groups_sync (section_evidence.py:274), test_sections.py:117.
- _WalkCoverage.reading / _closing_known_unanchored <- assemble_groups_sync only.
- PageChunks.prefetch: CodeGraph lists only PageChunks.get (duck-typed calls missed; Serena ignores the Python vendor
  path). Read directly: resolve_references_sync, assemble_groups_sync range fetch, _prefetch_segment_pages,
  _WalkCoverage.get, PageChunks.get. The cache is shared with routing through OutlineCatalog.
- _WalkCoverage.get <- owning_node_index -> anchor_of -> chunks_by_page.get (the walk passes the reader in).

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low (docs) | ragflow_go/docs/develop/production_bug_register.md:212 (PB-5 "Comparison") | Per the "Comparison" line, the only result difference is a chunk spanning two pages fetched in different batches. The atomic publish (#2 fix) adds a second one: after a row fails to convert, the fork leaves the half-filled pages cached, so later candidates of the same document read them silently and may form a group from them. The lab caches nothing, the next read fails again, and each such chunk is kept alone. The difference is intended (it fixes the fork's pre-existing partial write, as "Bug (results)" says), but the comparison line under-reports it. | Add the conversion-failure case to the PB-5 "Comparison" line. | VERIFIED |

Note (not a finding): `_WalkCoverage.reading` catches only TypeError/ValueError. An infinite float bookmark page would
raise OverflowError there before the walk starts. A persisted outline page is never inf in practice: not reachable.

## Verified clean
- #1: `reading()` resets `batch = 1` and `_order`. The pin test_each_walk_doubles_from_one expects [[1],[8],[6,7],[4,5]];
  a persistent batch gives [[1],[7,8],[4,5,6]]. In test_short_walks_..._at_most_twice_what_they_read, walk 2 would fetch
  [180,40]. Both pins bite (Codex: both fail with the reset removed).
- #2: rows convert into a local `fetched` dict, and `self._pages.update(fetched)` runs only after the loop. Pin trace: the
  old code caches page 2 as [] -> Beta unanchored -> Alpha owner -> closing Zeta anchored -> Alpha group. The new code
  fails again on the plain get(2) -> chunk kept alone, and page 2 is not cached. Both asserts bite.
- #4: `ownership_walk` is a generator. The eager version raised int("ii") inside reading(), so the chunk was kept
  alone; the lazy one forms the fork's Alpha group (pin bites). Codex ran 3,000 differential cases of
  owning_node_index against the fork's loop: 0 mismatches in outcome, exception or page-read trace.
- RuntimeError ordering: the exhaustive re-query and its short-result RuntimeError precede `fetched = {...}`, so a
  short re-query caches nothing, as before.
- `failed` vs per-walk reset: reading() resets only batch and _order. `failed` stays per document per turn, and get()
  checks `not self.failed` before touching batch, so a reset never re-enables coverage after a failure.
- Non-numeric page: the order builder stops at the first TypeError/ValueError. The walk itself raises at the same node
  in the same order (the same int() on the same values), so coverage never fetches a page past the point where the
  fork's walk stops. A coverage batch that fails on an ahead page the fork never reads sets `failed`, and the plain
  get(page) still succeeds, so the output is unchanged.
- `owning_node_index` uses `nodes[index]["page"]` after the generator: it yields only truthy pages, as .get did.
- Production patch r1 (sha256 849f8964..., also in w2a/pb5_production_patch.diff) is byte-identical (index lines
  included) to `git diff --relative=vision_sidecar/vendor b004497f4 5ed4857c1` for section_evidence.py, sections.py and
  test_section_evidence.py. The ragflow_p1 blobs c7e8435/273b8aa/866f3c4 are the patch preimages, the manifest
  fork_sha256 values equal the production sha256, and `git apply --check` passes (read-only).

## Tests touched
- Vendored test_section_evidence.py: test_each_walk_doubles_from_one (renamed and re-goldened),
  test_short_walks_of_several_candidates_fetch_at_most_twice_what_they_read,
  test_a_row_that_fails_to_convert_during_coverage_caches_nothing,
  test_a_bookmark_page_that_is_not_a_number_before_the_owner_is_never_read.
- Codex ran these in an isolated source harness (service imports stubbed): 27 section-evidence tests, 11 sections and
  16 evaluator tests passed. The full vendored suite needs the lab image (implementer reports 44 passed there).

## Remaining risk
- Conversion-failure divergence from the fork for later candidates of the same document: intended, fixes a pre-existing
  fork defect; recorded only in "Bug (results)" (finding #1). Pre-existing.
- A non-numeric bookmark page visited before the owner is found: fork and lab both raise -> chunk kept alone, and
  coverage stops at the same node. Equal and unpinned; reachability unproven (outline pages are ints). Pre-existing.
- `_prefetch_segment_pages` int()s every bookmark page eagerly, so one non-numeric page disables the up-front fetch for
  the whole document (logged; the walk then reads lazily, output unchanged). This is in the fork's code, outside this
  diff. Pre-existing.
- Live latency and end-to-end chat behaviour were not re-measured in this round. Pre-existing acceptance gate (W2a).
- No regression found from the three fixes.

## Verdict
SHIP. #1 is a non-blocking register line.
