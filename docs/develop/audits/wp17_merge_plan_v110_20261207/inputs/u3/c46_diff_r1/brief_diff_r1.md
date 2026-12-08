You are a read-only code reviewer. Review one diff with a narrow question set. Do not edit anything.

Tool limits: you may not execute bash, sh, python, node or any script or `-c` snippet (a denied command ends your run
with no output); reason from the source; mark behavioural claims as INFERRED. grep and rg are allowed: use them for
literal sweeps. Prefer your own file tools (read_file) for reading. Do NOT read any `.git` file or directory (the
worktree's `.git` points outside the allowed paths; a denied read ends your run). `git show` and `git diff` fail in
your sandbox: use the pre-extracted copies below. Web search only for public third-party documentation (React,
TanStack Query, Jest, Testing Library, umi-request, axios). Queries contain no repository identifiers, paths or code.
Cite the URL and mark the claim EXTERNAL; where it conflicts with the repo, the repo wins.

Hard facts (lead-verified this session or recorded in the round reports):
- The diff under review: /tmp/claude-1000/s/910612419293/scratchpad/neon/c46_diff.diff = `git diff 99d12454f
  adcfc2d9d` (31 files, +3243/-3). The tree `adcfc2d9d` is checked out in the worktree /home/jo/rf/ragflow_go-wp17
  (working tree == index == `adcfc2d9d`). Read the full files there for context.
- Context: an uncommitted merge of upstream tag v1.1.0 (`43ee1ef65`) into the lab fork (HEAD `72032afa8`). Upstream
  commit `753c8f94e` moved wiki page version history to enterprise and deleted its community web (21 files). C46
  re-adds that web feature in lab-named modules (`web/src/pages/dataset/compilation/wiki-history/`,
  `web/src/hooks/use-wiki-history-request.ts`, `web/src/services/wiki-history-service.ts`,
  `web/src/interfaces/database/wiki-history.ts`), ported from `753c8f94e^`, and seats it by a direct import in
  `llm-wiki-view.tsx` (the ee-stub `web/src/ee-stub/` is byte-identical to the tag). This tree builds only the
  community edition.
- CodeGraph may answer from the main checkout /home/jo/rf/ragflow_go (pre-merge) or from a stale index: use it only
  for orientation and read the worktree files for every claim.
- Impact (lead-checked on the worktree; copies in `records/impact_callers.log`, `records/impact_grep.log`):
  - `LlmWikiView` has one production renderer, `Compilation` (`web/src/pages/dataset/compilation/index.tsx:10`).
  - `WikiHistoryDetailContent` has one production renderer, `LlmWikiView` (`llm-wiki-view.tsx:86-89`), which passes
    the bare `handleSelectArtifact` as `onSelectArtifact` and the counter as `leftPanelSelectCount`.
  - `handleLeftPanelSelect` (the counter wrapper, `llm-wiki-view.tsx:33-40`) goes only to `WikiLeftPanel`
    (`:80`). Inside it, `wiki-left-panel/index.tsx:51,57` passes it to both `WikiNavBar`/`WikiArtifactList` (the list)
    and `WikiGraphPanel` (the graph tab: `wiki-graph-panel.tsx:71` on entity select, `:109` on node click). So a
    graph-tab node click increments the counter by design.
  - Inside the lab component, `onSelectArtifact` (bare) is called by the wiki-link click and Back
    (`use-wiki-detail-content.ts:153,161`).
  - `handleSelectArtifact` comes from `hooks/use-compilation-artifact.ts:9` (tag file, unchanged).
- Pre-extracted references in /tmp/claude-1000/s/910612419293/scratchpad/neon/:
  - `base/` = `753c8f94e^` copies of `web/src/pages/dataset/compilation/` (whole dir), `web/src/hooks/use-knowledge-request.ts`,
    `web/src/services/knowledge-service.ts`, `web/src/interfaces/database/dataset.ts`, `web/src/utils/api.ts`,
    `internal/handler/file_commit.go`, `internal/entity/file_commit.go`;
  - `c46_web_design_draft.md`: the reviewed design. Items 1-7 are binding; item 7 wins over item 6.
  - `report_c46.md`: the implementation record (both rounds), the nine port deviations, every lead ruling (Q-1..Q-5,
    F-1..F-3, F-a) and the correction to item 7: legacy `@/utils/request` is umi-request over the global `fetch`, so
    view pins stub `fetch` for the tag's page fetch and save; `next-request` pins stub `request.defaults.adapter`.
- Mutant records, copied into `records/`: `c46_r1_mut_table.txt` (round 1), `c46b_progress.md`,
  `c46b_mut_plan.tsv` and `c46b_mut_run_all.out` (round 2). Read only these copies; paths under
  `/home/jo/rf/ragflow-go-lab/` cited in the reports are not needed.
- Gates already observed by the lead on `adcfc2d9d`: full jest red set == the 32 known tag-stale tests at
  suite›test level, all 6 C46 suites pass; tsc adds only 5 known tag lines; the ee-stub and
  `internal/handler/file_commit.go` are unchanged; the three Go wire tests pass (Go unchanged since round 1).
- Closed, do not reopen: the seating (direct import, ee-stub byte-identical); design items 2 and 3 rulings; Q-1
  (accepted as a proof), Q-2 (keep), Q-3 (the select counter, which restores HEAD's and prod's clear-on-select), Q-4;
  deviation 8 (verbatim AGENTS.md breaks, recorded for later). F-a is base behaviour, left to a browser smoke.

Questions (only these):
(a) Stale answers. What happens when a save answer or a commit-detail answer lands after the user has switched page
    (left panel or wiki link) or switched version? Look for: a stale query invalidation that targets the new page; a
    stale `setQueryData` or state write into the new page's view; a save that goes to the old target or the new one;
    the commit modal or sheet acting on the wrong page. Trace through `use-wiki-detail-content.ts`,
    `use-commit-artifact.ts`, `use-wiki-version.ts`, `use-wiki-history-request.ts`, the tag's page fetch/save hooks
    they call, and `wiki-history-detail-content.tsx`. For each hazard say whether a pin covers it.
(b) The select counter (`leftPanelSelectCount` in `llm-wiki-view.tsx`, consumed by the version-reset effect in the lab
    component). Is there a path that clears a version the user just picked? Consider: a graph-tab node click or any
    other caller of `handleSelectArtifact`/`onSelectArtifact`; a remount of the lab component or of
    `CompilationViewLayout` that resets or replays the counter; a background refetch that changes
    `selectedArtifact`'s identity; effect ordering on the commit where a version is picked; React StrictMode double
    effects. Conversely: a left-panel select that does NOT clear the version.
(c) Q-5's unasserted arguments. The record says full-argument assertions cover V3, R2, S1, W2, TH, TS, while E1-E3,
    L1-L3, N1, R3/R3e, V4 assert counts, URLs or rendered results only. For each of those cells, name a concrete
    mutant of the production code (wrong page_type, wrong slug, wrong commit id, wrong dataset id, dropped query
    param) that its assertions would let survive, or say why none exists.

Report: a verdict (SHIP, SHIP WITH CHANGES, or REVISE), then each finding as UNIT, VERDICT, SEVERITY, REASON,
EVIDENCE (file:line), SCOPE (what a fix may touch). Mark each finding as a C46 regression, base behaviour carried from
`753c8f94e^`, or pre-existing in the tag. Then an "Impact checked" section (the callers and call sites you traced
for each question) and a list of what you checked and found sound. Nothing else.
