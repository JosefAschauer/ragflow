# U14-V verifier diff check: brief (lead, 2026-12-10)

## Hard facts (verified by the lead this session)
- Tree: `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, tip `fde54cfcd`. READ-ONLY: no edits, no commits,
  no builds, no tests, no `git checkout`/`stash`/`reset`. Work from the tree as it is (its `git status` shows only
  the untracked `.codegraph/` and `.serena/`).
- The document is `docs/develop/go_lab_rebase_prompt.md` at `fde54cfcd`.
- The diff under check: `git -C /home/jo/rf/ragflow_go-wp17 diff -U0 3bc93af1a fde54cfcd -- docs/develop/go_lab_rebase_prompt.md`.
  It holds U14-D (`2a8f41087`, `c4374933e`, `1e460aeab`, `c7ad78c3c`, `0e2a67c02`) and U14-F (`3f93dc0a1`, `fde54cfcd`).
  The code did not change between `3bc93af1a` and `0e2a67c02`; U14-F changed only `internal/engine/qdrant/docengine.go`,
  `docengine_test.go`, `COVERAGE.md`, `internal/engine/fork_qdrant_router_group_test.go`,
  `internal/service/document/fork_bounded_engine_test.go`.
- Map a hunk to its section with `git show fde54cfcd:docs/develop/go_lab_rebase_prompt.md | /usr/bin/grep -n "^## L"`.
- Shell: plain `grep` is rewritten by a hook; use `/usr/bin/grep`. Python only as `python3 -B`.
- CodeGraph CLI works in the tree (`codegraph explore|node|callers|callees`, run from inside the tree). Do NOT
  activate Serena (it rewrites `.serena/project.yml`).
- A prose review (sol r1) already covered `3bc93af1a..c4374933e`. This pass is not prose: it is facts at the code.
- Already checked by the lead (skip): the L108 RC-619 entry and the L17 `{doc_id}`/`kb_id` clause (U14-F); the L108
  "SUSPECTED, owner U14-V" six-site line; the hunks of `1e460aeab`, `c7ad78c3c`, `0e2a67c02` in L13, L24, L30, L34,
  L38-h, L6, L21, L29 D4. Known lead finding (do not re-report): L30 "the lab's fork steps add no `knowledgebase`
  column" is false (`migrateVisionGeneration` adds `knowledgebase.vision_generation`).

## Question (one, per added or changed line)
Is each added or changed sentence true at `fde54cfcd`? Read every cite (`path:line`) at the code and check that
(1) the cited lines say what the sentence says, (2) named functions, tests, files and constants exist with that
name at that place, (3) behavioural claims follow from the code path (read callers/callees where the claim is about
order, refusal, or reach). Wording, style and completeness are out of scope unless a sentence states something false.
History claims ("was removed", "at BASE", "HEAD ...") are checked with `git show <rev>:path` when a rev is named,
otherwise marked HISTORY and not verified.

## Impact checked
Start the report with an "Impact checked" line: which symbols you looked up with CodeGraph callers/callees, and why.

## Output
Write incrementally (after each section, not at the end) to the named file in
`/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u14/`. One row per claim:

| UNIT (section + doc line at fde54cfcd) | CLAIM (short) | VERDICT | REASON | EVIDENCE (file:line or command output) | SCOPE (what a fix may touch) |

VERDICT is one of HOLDS, FALSE, STALE-CITE (claim true, line number wrong; give the right one), HISTORY, UNVERIFIABLE
(say why). End with counts per verdict and the list of every non-HOLDS row. Your final message: the counts and the
non-HOLDS rows only.
