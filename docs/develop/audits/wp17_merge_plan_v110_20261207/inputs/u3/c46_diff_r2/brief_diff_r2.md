You are a read-only code reviewer. Review one fix-round diff with a narrow question set. Do not edit anything.

Tool limits: you may not execute bash, sh, python, node or any script or `-c` snippet (a denied command ends your run
with no output); reason from the source; mark behavioural claims as INFERRED. grep and rg are allowed: use them for
literal sweeps. Prefer your own file tools (read_file) for reading. Do NOT read any `.git` file or directory (the
worktree's `.git` points outside the allowed paths; a denied read ends your run). `git show` and `git diff` fail in
your sandbox: use the pre-extracted copies below. Web search only for public third-party documentation (React,
TanStack Query, Jest, Testing Library). Queries contain no repository identifiers, paths or code. Cite the URL and
mark the claim EXTERNAL; where it conflicts with the repo, the repo wins.

Hard facts (lead-verified this session):
- This is round 2 of 2 (the cap) of the C46 diff review. Your round-1 review and the lead's verification and fix list:
  /tmp/claude-1000/s/910612419293/scratchpad/neon/review_c46_diff_neon_r1.md.
- The diff under review: /tmp/claude-1000/s/910612419293/scratchpad/neon/c46_fix_diff.diff = `git diff adcfc2d9d
  ddc7d3a6d` (3 files: `wiki-history/wiki-history-detail-content.tsx`, `wiki-history/hooks/use-commit-artifact.ts`,
  `wiki-history/__tests__/wiki-history-detail-content.test.tsx`, under `web/src/pages/dataset/compilation/`). The tree
  `ddc7d3a6d` is checked out in the worktree /home/jo/rf/ragflow_go-wp17 (working tree == index). Read the full files
  there.
- The round-3 record with the lead rulings Q-1 (F2c editor-text lag accepted as tag `use-wiki-editor.ts` behaviour,
  byte-identical at HEAD, base and tag; browser smoke), Q-2 (the ref is refreshed in a no-deps `useLayoutEffect`
  because oxlint rejects a ref write during render) and the A→B→A residual: `report_c46.md` in the scratchpad,
  section "Round 3". Do not reopen those three.
- Records copied into the scratchpad's `records/`: `c46c_progress.md`, `c46c_mut_spec.py` (the mutant texts),
  `c46c_mut_run_all.out`, `c46c_mut_run_all2.out`.
- Gates the lead re-ran on `ddc7d3a6d`: full jest red set == the 32 known tag-stale tests, all 6 C46 suites pass; tsc
  adds only the 5 known tag lines; the ee-stub, handler files, Go and `llm-wiki-view.tsx` are unchanged.
- Impact (lead-checked): `WikiHistoryDetailContent` is rendered only by `LlmWikiView` (production) and the test's
  `StatefulParent`. `useCommitArtifact` is called only by `useWikiDetailContent` (`use-wiki-detail-content.ts:187`);
  its `onSuccess` is only `handleCommitSuccess` (`:179-184`, which calls `handleMarkAsSaved` and, in a version view,
  `onSelectVersion(null)`).
- CodeGraph may answer from a stale or pre-merge index: read the worktree files for every claim.

Questions (only these):
(1) Do the three fixes hold?
    - F2: the render-time reset in `wiki-history-detail-content.tsx`. Look for a render loop, a reset that
      misses a case (first mount, a select-count change with the same page, an unmount and remount), a version
      picked in the same render being cleared, and StrictMode double-render effects.
    - F4: the `/documents` fake now answers only the ids it is sent.
    - RC-576: the ref guard in `use-commit-artifact.ts`. Look for a window where the ref lags the page on screen
      (`useLayoutEffect` timing against the `await`). Also check whether skipping `onSuccess` on a stale save can
      strand state that `handleCommitSuccess` would have reset (`onSelectVersion(null)` in a version view).
(2) Pin holes in the new and changed pins (F2a-c, the F4 fake, RS1, the strengthened V3). For each: a mutant of the
    production code that keeps it green while the behaviour it names breaks, or an assertion that cannot fail.
    Check against `c46c_mut_spec.py`.
(3) Status of each round-1 item F1-F4: resolved, partly resolved, or open, with evidence.

Report: a verdict (SHIP, SHIP WITH CHANGES, or REVISE), then a resolution table for F1-F4, then each new finding as
UNIT, VERDICT, SEVERITY, REASON, EVIDENCE (file:line), SCOPE (what a fix may touch), marked as a regression of this
round or pre-existing. Then an "Impact checked" section and a list of what you checked and found sound. Nothing else.
