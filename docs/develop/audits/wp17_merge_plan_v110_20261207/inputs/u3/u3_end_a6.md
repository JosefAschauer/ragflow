# U3-end A6: R36 web-addition check (read-only sweep, 2026-12-09)

Tree under test: `a8806fc13` (the uncommitted merge in `/home/jo/rf/ragflow_go-wp17`, read via `git show`/`git diff`
with explicit revisions and file reads only). HEAD `72032afa8`. Upstream tag `v1.1.0` = `43ee1ef65`.
Plan: `inputs/u3/u3_end_plan.md` §0 and row A6. Requirement: R36 in `inputs/u3/u14_lsection_items.md:273`.

## 0. Range and why

- `753c8f94e` is NOT an ancestor of HEAD `72032afa8`, IS an ancestor of the tag `43ee1ef65`, and `753c8f94e^`
  (`4b0d163a4`) IS an ancestor of the tag. HEAD and the tag share merge-base `db1cd5929`
  (`git merge-base 72032afa8 43ee1ef65`). So `753c8f94e` is the upstream commit that moved the commit stack to
  enterprise, and it is in the tag's history but not HEAD's.
- The range is therefore `72032afa8..753c8f94e^`: the upstream commits HEAD lacks, up to the commit before the move.
  `753c8f94e` itself is excluded (it is the move, and C46 ported its effect, not its web diff).
- Size: `git rev-list --count 72032afa8..753c8f94e^` = 533; of those, 186 touch `web/`.
- Enumeration method: the RTK hook truncates `git log` output to 50 lines, so I did not rely on `git log -- web`.
  I used `git rev-list` with pathspecs (wiki, compilation, wiki-history, ee-stub compilation, dataset interfaces,
  permission utils, dataset pages), resolved each commit with `git show -s`, and then checked the commits the draft
  names (`0976cf30e`, `b305b6561`, `bd1ea9daf`, `a4b05638c`, `3b0e4d04e`) plus `4572889e8` and `998096ce3`/`5f108feb5`
  from that list. Commits outside those paths are NOT in this table; they are not wiki/compilation/history web
  changes by path. (INFERRED from path selection, not a hunk-by-hunk sweep of all 186.)
- "CARRIED via tag" means the tree file is identical to the tag's file, or is the tag's file plus added lines with no
  removed lines (`git diff --stat 43ee1ef65 a8806fc13 -- <path>`). Upstream commits before the tag are ancestors of
  the tag, so their hunks are in the tag unless a later upstream commit reverted them (identity rules that out).

## 1. Table

Status key: CARRIED (tree path:line), CARRIED-TAG (identity with tag), NOT-CARRIED-RULED (ruling cited), GAP.

| # | COMMIT | paths (web/ unless noted) | Status | Evidence / ruling |
|---|---|---|---|---|
| 1 | 0976cf30e | `pages/dataset/compilation/{wiki-detail-content,wiki-detail-toolbar,wiki-detail-editor-panel}.tsx`, `hooks/use-wiki-detail-content.ts` (canEdit, readOnly, `isDirty && canEdit`) | CARRIED (C46 port, moved to `wiki-history/`) | `wiki-history/hooks/use-wiki-detail-content.ts:210,228`; `wiki-history/wiki-detail-toolbar.tsx:17,28,38`; `wiki-history/wiki-detail-editor-panel.tsx:24,56,75`; `wiki-history/wiki-history-detail-content.tsx:66,88,119`. Flat base files are gone at the tree (753c8f94e moved them). |
| 2 | 0976cf30e | `ee-stub/pages/dataset/compilation/use-artifact-permissions.ts` (new, `canEdit: !isVersionView`) | CARRIED-TAG | `web/src/ee-stub/pages/dataset/compilation/use-artifact-permissions.ts:7`; file identical at tree and tag (no diff, exists at both). |
| 3 | 0976cf30e | `components/document-pipeline-dialog/index.tsx`, `components/pipeline-operator-tabs/index.tsx`, `pages/agent/explore/index.tsx` (not wiki-history; same commit, "compilation resources") | CARRIED-TAG | Identical at tree and tag (absent from `git diff --name-status 43ee1ef65 a8806fc13`). |
| 4 | 0976cf30e | `pages/dataset/setting/index.tsx`, `utils/api.ts` (not wiki-history) | CARRIED-TAG (INFERRED for the hunk) | Tree differs from tag only by added lines (`+34 -0`, `+3 -0`; fork settings and endpoints). No removed lines, so the tag's 0976cf30e lines are present. I did not grep the hunk text itself. |
| 5 | 0976cf30e (Go half) | `internal/handler/file_commit.go`: `canReadWikiPage` before `ListPageCommits` and after `GetCommit`; `wikiPageSourceReadable` | NOT-CARRIED-RULED | Lead ruling 2026-12-08: `inputs/u3/c46_web_design_draft.md:106-125` ("0976cf30e source-read hook not carried"); R36 text `u14_lsection_items.md:273`. Tree check: `git diff --quiet 72032afa8 a8806fc13 -- internal/handler/file_commit.go internal/handler/file_commit_test.go` rc 0 (handler is HEAD's). |
| 6 | b305b6561 | `interfaces/database/dataset.ts`: `IWikiCommit.version?: number` | NOT-CARRIED-RULED | Ruling: `c46_web_design_draft.md:85-94` (numbering not carried, ee at the tag). Tree: `web/src/interfaces/database/wiki-history.ts:2-11` has `IWikiCommit` with no `version` (`awk /version/` empty); no `version?: number` on wiki types in `web/src/interfaces` (only `dataset.ts:61` IDataset.version and `:272` IChunk.content_version, from 4572889e8). `IWikiCommit` is absent at the tag (`git grep IWikiCommit 43ee1ef65 -- web/src/interfaces` empty). |
| 7 | b305b6561 | `pages/dataset/compilation/version-history-item.tsx` (flat; numbered `<span>` above the title) | NOT-CARRIED-RULED | Same ruling as row 6. Tree: `web/src/pages/dataset/compilation/wiki-history/version-history-item.tsx:29` renders `{version.title}` with no number span; `git grep 'version.version' a8806fc13 -- web/src/pages/dataset/compilation` empty. |
| 8 | 4572889e8 | `interfaces/database/dataset.ts` (IDataset.version, IChunk.content_version) | CARRIED-TAG | Tree `dataset.ts:61`, `:272`; tree dataset.ts = tag + 115 added lines, no removed lines. |
| 9 | 4572889e8 | `pages/dataset/sidebar/index.tsx` (dataset sidebar) | CARRIED-TAG (INFERRED for the hunk) | Tree = tag + fork lines (`+6 -0`, CorpusGaps). Dataset-sidebar, not wiki. |
| 10 | 4572889e8 | chunk files: `hooks/use-chunk-request.ts`, `pages/chunk/components/chunk-card/index.tsx`, `components/ui/table.tsx`, `ee-stub/hooks/use-chunk-history-cache.ts`, `ee-stub/pages/chunk/.../chunk-version-entry.tsx`, `pages/dataset/components/metedata/*` | CARRIED-TAG (chunk, not wiki) | Identical at tree and tag. Exception: `ee-stub/pages/chunk/components/chunk-card/chunk-version-badge.tsx` is absent at both tree and tag (INFERRED: removed upstream before the tag; last `git log` touch `4651debf1`). Not a wiki file; no ruling needed. |
| 11 | 998096ce3 | `pages/dataset/compilation/constants.ts`, `empty-state.tsx`, `constants/compilation.ts`, `constants/knowledge.ts`, `components/structure-graph/*`, `hooks/use-dataset-generate.ts`, `interfaces/database/document-structure.ts`, `ee-stub/constants/compilation.ts`, `ee-stub/locales/compilation.ts` | CARRIED-TAG | Identical at tree and tag, except `constants/knowledge.ts` (tree = tag + 2 added `VisionRetrieval`/`VisionRerank` lines, fork). |
| 12 | 5f108feb5 | `pages/dataset/compilation/{hooks/use-compilation-nav.ts,utils/nav-tree.ts,utils/nav-tree.test.ts}`, `interfaces/database/dataset-nav.ts`, `components/ui/tree-view.tsx`, `hooks/use-document-request.ts` | CARRIED-TAG | Identical at tree and tag. Exception: `use-document-request.ts` differs by fork-only lines (`DocumentIngestOption`, `+6 -3`); nav-search lines are unchanged from the tag. Consistent with the draft's "tag-kept" nav tree (`c46_web_design_draft.md:100-102`). |
| 13 | 3b0e4d04e | `hooks/use-compilation-template-group-request.ts`, `hooks/use-pipeline-version-request.ts` | CARRIED-TAG | Identical at tree and tag. Other files in `3b0e4d04e` (agent, change-parser-dialog, general-form, model-tree-select, tenant defaults) are not wiki/compilation/history; NOT hunk-checked here. |
| 14 | a4b05638c (named in draft) | `pages/agent/version-history/index.tsx` (agent version history), `ee-stub/pages/agent/use-agent-version-permissions.ts` | CARRIED-TAG (not wiki) | Identical at tree and tag. Agent feature, outside the wiki scope. |
| 15 | bd1ea9daf (named in draft) | none under `web/` | N/A | `git show --name-status bd1ea9daf -- web` empty (Go-only commit). |
| 16 | 753c8f94e (the move, excluded from the range) | flat `pages/dataset/compilation/{version-history-item,version-history-sheet,wiki-commit-modal,wiki-detail-*,wiki-version-diff-panel}.tsx`, `hooks/use-wiki-detail-content.ts` | CARRIED (relocated by C46) | Flat set present at `753c8f94e^` (`git ls-tree --name-only 753c8f94e^ -- web/src/pages/dataset/compilation/`), absent at the tag and at the tree's flat dir. Tree has 18 files under `wiki-history/` (`git ls-tree -r --name-only a8806fc13 -- .../wiki-history` count 18) plus `wiki-detail-content-basic.tsx` (flat, design item 5). |
| 17 | C46 (design touched) | `pages/dataset/compilation/llm-wiki-view.tsx` | CARRIED | `llm-wiki-view.tsx:23` (import of `WikiHistoryDetailContent as WikiDetailContent`, the R35 direct import), `:33-34` (`leftPanelSelectCount`, `handleLeftPanelSelect`), `:80` (`onSelectArtifact={handleLeftPanelSelect}`), `:89` (`leftPanelSelectCount` prop). Vs tag: `+15 -3`. |
| 18 | C46 (new types) | `interfaces/database/wiki-history.ts` (new) | CARRIED (C46) | `wiki-history.ts:2-11` `IWikiCommit` (no version), `:13-16` `IWikiCommitDetail`. Absent at the tag. Row 6's ruling applies. |

## 2. R36 claim check

- R36 (`u14_lsection_items.md:273-277`) says `wikiPageSourceReadable` is tag-identical and unreferenced at `a8806fc13`.
  - Its CITATIONS line says "UNVERIFIED"; this sweep verifies it:
  - Definition: `internal/handler/dataset_artifact_permission_stub.go:21`
    `func wikiPageSourceReadable(*gin.Context, string, string, string) bool { return true }`. The path is
    `internal/handler/`, not `internal/service/` (that path does not exist at `a8806fc13`).
  - Tag-identical: blob `8e9e8eef029ed5c641e221dfb71700d7314056cc` at both `a8806fc13` and `43ee1ef65`
    (`git rev-parse <rev>:internal/handler/dataset_artifact_permission_stub.go`); `git diff --stat 43ee1ef65 a8806fc13` on the file is empty.
  - Unreferenced: `git grep -n wikiPageSourceReadable a8806fc13 -- .` returns the definition line and only doc/audit
    mentions (`docs/develop/audits/upstream_delta_v110_20261207/DESIGN.md:772`,
    `.../d3_rdel_hunks.md:272,286`, `.../out_U4_DEPLOY_1.jsonl:46`). No Go call site. The same holds at the tag.
    `file_commit.go` (HEAD's) contains no reference, so the 0976cf30e hook is not in the tree (row 5).
  - Caveat: `d3_rdel_hunks.md:286` describes U5_INGEST as "falls back to wikiPageSourceReadable"; that is a planning
    doc, not code, and the handler does not call it.

## 3. GAP count

- **GAP rows: 0.** Every wiki/compilation/history web addition in the range is CARRIED (rows 1-4, 8-14, 16-18), or
  NOT-CARRIED-RULED (rows 5-7) with a ruling in the draft.
- Limits (not GAPs, but the caller should weigh them):
  - Row 13 and row 14 leave some files of `3b0e4d04e` and `a4b05638c` unchecked; they are not wiki/compilation/history.
  - Rows 3-4 and 9-12 use file-level identity with the tag. They do not prove each hunk by hand, although no removed lines appear in the tree-vs-tag diffs.
  - The enumeration selects commits by path. A wiki-related web commit that touches none of the selected paths would be missed. I checked the commits the draft names and the ones touching compilation/wiki/version/permission paths; I did not sweep all 186 web-touching commits.

## Lead disposition (2026-12-09)
- Re-checked at the worktree: `git diff --quiet 72032afa8 a8806fc13 -- internal/service/file/file_commit.go` rc 0;
  `wikiPageSourceReadable` has its only definition at `internal/handler/dataset_artifact_permission_stub.go:21` and no
  Go caller; that file's blob is `8e9e8eef0` at both the tree and the tag; `web/src/interfaces/database/wiki-history.ts`
  has no `version` field.
- 0 GAP accepted. Residual (recorded for C1's R36 text): the sweep is path-selected, not all 186 web commits; the
  other web commits of the range reach the tree through the tag's side of the merge and its web gates (jest, tsc).
  R36's citation is corrected to `internal/handler/dataset_artifact_permission_stub.go:21`.
