# C46 web (D1 wiki history): seating design, DRAFT (lead, 2026-12-08)

Status: evidence gathered and advisor consulted. Not yet reviewed (Neon). Do not brief an implementer from this draft.
Hold the implementer until round 2c is gated and snapshotted and the layer-7 Neon review has run. Re-check the line
refs below after 2c, because 2c stages changes.

## Decided seating (PLAN §1, confirmed by the advisor)
- **Direct import, ee-stub byte-identical.** `llm-wiki-view.tsx:22` imports a lab-named component in place of
  `@/ee/pages/dataset/compilation/wiki-detail-content`. This is a one-line divergence. Record it in §7 U14's
  L-section against `web/AGENTS.md` "Enterprise Overlays" ("shared code always imports `@/ee`").
- **The overlay option is rejected.** It would need a body in `src/ee-stub/` or a per-file alias, and AGENTS.md
  forbids both. PLAN §1 also requires the stubs to stay byte-identical.
- **Gate line:** `git diff --quiet 43ee1ef65 -- web/src/ee-stub`.

## Design points (advisor items; settle each before review)
1. **Version state lives inside the lab component.** The seam's props are `{selectedArtifact, onSelectArtifact}`,
   and the tag stripped version state from `use-compilation-artifact.ts` and `llm-wiki-view.tsx` in `753c8f94e`.
   The lab wrapper owns `useWikiVersion` and resets on artifact identity (slug + page_type). Pin: switching artifact
   clears the version.
2. **The port base `753c8f94e^` is stale against the tag's basic page.** `wiki-detail-content-basic.tsx` changed
   after `753c8f94e` (`WikiPageSkeleton`, `isPageLoading`, `aria-busy`; commits `9076d0b87`, `b1366ee70`,
   `2caf41445` in the range touch the basic page, hooks or `use-knowledge-request.ts`).
   - **Delta list (lead read, 2026-12-08, `git log 753c8f94e..43ee1ef65` over `pages/dataset/compilation`,
     `use-knowledge-request.ts`, `knowledge-service.ts`, `ee-stub`, `interfaces/database/dataset.ts`):** 10 commits.
     `753c8f94e` itself created the basic page, which does not exist at `753c8f94e^`.
     - **Carry: `9076d0b87`**, the only later change to the basic page (+86/−38 there). It is a behaviour fix:
       `isPageLoading = loading && (!pageData || pageData.slug/page_type ≠ selectedArtifact)` (tree basic `:66`). Under
       that guard, the title, the action buttons and the editor render skeletons, `aria-busy` is set on the section,
       and the reference documents are hidden. The base's ported editor panel shows content only while
       `loading && !displayedContent` (`753c8f94e^` `wiki-detail-editor-panel.tsx:47`, `loading` from
       `use-wiki-detail-content.ts:179`), so during an artifact switch it keeps showing the previous page's content
       and title. The lab component takes the guard for both the page view and the version view (`commitLoading`
       with the commit id). Its other files (`view-mode-nav`, `wiki-graph-panel`, `wiki-list-item`) are tag-kept and
       already in the tree.
     - **Out of scope, by name:** `b1366ee70`'s web hunk (`total_datasets`→`total` in the dataset-list hooks and
       `IDatasetListResult`). `2caf41445` (removes `canvasID` from `useFetchKnowledgeList`, `useFetchDatasetsByIds`,
       `listDatasetByIds`). `d6b645987` (layout, structure view, skills view, nav tree). `89d28db59`, `7bf01048b`,
       `df4b35159`, `f6d525133`, `5b01f831f` (ee-stub seams of other features, and tests). `4c9fed92d` (a rename in
       admin). None of these touches a ported file or a wiki-commit symbol. All are tag changes to files the tree
       already carries.
3. **Go↔web wire: GAP CONFIRMED (lead read, 2026-12-08).** The tree's `entity.WikiPageCommit`
   (`internal/entity/file_commit.go:136-144`, identical to HEAD's) has **no `Version` field**. At `753c8f94e^` the
   same struct carries `Version *int json:"version,omitempty"` (`:139`), added by `b305b6561` ("restore wiki pages
   from a dataset version and number each edit"). HEAD predates `b305b6561`, so the tree's Go never numbers an edit.
   A web port from `753c8f94e^` would show no version numbers, silently (the TS field is optional).
   - The list envelope matches: base and tree both return `{total, page, page_size, commits}` through
     `RespondSuccess` (tree `handler/file_commit.go:305-315`).
   - **`WikiPageCommitDetail` matches (lead read, 2026-12-08).** The tree's struct (`:149-164`) has the same 13
     fields, JSON tags and `omitempty` as `753c8f94e^`'s. Only the doc comment differs.
   - **Web unwrap (lead read, 2026-12-08).** `b1366ee70`'s web hunk does not touch the wiki path; see item 2.
     - The tree's `ListCommits` (`handler/file_commit.go:253`, success `:310`) and `GetCommit` (`:360`, success
       `:399`) answer through `common.RespondSuccess` and `RespondError` (`internal/common/response.go:32-58`). The
       body is `{code, message, data}`, and errors come as **HTTP 200 with a non-zero `code`** (`:57`).
     - The base hooks (`753c8f94e^` `use-knowledge-request.ts:499-550`) unwrap `data?.data` and do not check `code`.
       A denied or failed read therefore shows as an empty history, or as `null` detail.
     - The tag's `next-request` layer does not reject on a business code either. Its response interceptor
       (`utils/next-request.ts:126-169`, lead read) shows a notification for `code !== 0`, unless
       `skipGlobalErrorNotification` is set or the enterprise handler takes it, and then `return response`. The
       exception is code 401, which redirects to login. Its consumers check `code` themselves (`hooks/use-dataset-generate.ts:108-114`, after `registerNextServer` → `getDatasetCompilationStatus`,
       `services/knowledge-service.ts:411-422`).
     - The port does the same: a non-zero `code` raises a query error and does not render an empty list. Pin cell
       below.
   - **Line refs re-checked against tree `2e9e2e0ae`:** layer-7 rounds 2b and 2c touched none of
     `internal/entity/file_commit.go`, `internal/handler/file_commit.go`, `web/src/pages/dataset/compilation/`,
     `use-knowledge-request.ts` or `knowledge-service.ts` (`git diff --stat d2e4d21b2 2e9e2e0ae` over those paths
     is empty). The refs in this draft hold.
   - **Lead ruling (2026-12-08, advisor consulted): (b), no numbering.** The port excludes `b305b6561`'s web hunk
     (`dataset.ts` `version?: number` +5 lines and `version-history-item.tsx` +9 lines). It does not port an optional
     field that Go never emits. Evidence:
     - PLAN D1 restores what the merge deleted from HEAD because production has it. Neither has numbering.
       `IWikiCommit` has no `version` in ragflow_p1 (`web/src/interfaces/database/dataset.ts:371-379`) or at HEAD
       `72032afa8` (`:347-355`). The tree's Go is HEAD's (U2 overrides: "Keep the HEAD versions").
     - Upstream added the numbering in `b305b6561` and moved it to enterprise in `753c8f94e`, both before the tag.
       So the tag's CE has no numbering, and the scope rule (upstream features plus fork) does not reach it.
     - Carrying it would be a re-port with its own design, pins and Neon round, not part of C46. `b305b6561` touches
       `writer.go`, `dataset_artifact_service.go`, `file_commit{,_page}.go` and the DAO, about 1.8k lines, and adds
       a restore-from-dataset-version half.
     - Record the non-carry in U14's L-section: "wiki edit numbering (`b305b6561`, ee at the tag) not carried".
   - **New TODO from the ruling:** every other web addition between HEAD and `753c8f94e^` needs its Go half in the
     tree, or it is the same silent gap. Check `git diff 72032afa8 753c8f94e^` over the 12 wiki-history web files and
     the commits in `git log 72032afa8..753c8f94e^` over those paths. Named so far: `0976cf30e` (`canEdit`;
     enforce permissions for compilation resources), `bd1ea9daf`, `a4b05638c`, `3b0e4d04e`. For each web hunk, name
     the Go reader or writer in the tree, or exclude the hunk the same way.
   - **Result (lead read, 2026-12-08):** of the 12 deleted wiki-history files, only `0976cf30e` and `b305b6561`
     changed them between HEAD and `753c8f94e^`. The other commits in that range touch tag-kept files (nav tree,
     constants, view-mode nav) and are not part of the port.
     - The `0976cf30e` web half (`canEdit` in `use-wiki-detail-content.ts`, `wiki-detail-content.tsx`, the editor
       panel and the toolbar) reads `useArtifactPermissions` from the ee-stub. The tree has the stub, so the web
       needs nothing from Go.
     - Its Go half also adds a source-read check to `handler/file_commit.go`: `canReadWikiPage` before
       `ListPageCommits` (`ListCommits`) and after `GetCommit` loads the detail, plus a test injection. The tree
       keeps HEAD's `file_commit.go`, which has neither. In CE the check is `wikiPageSourceReadable`, a stub that
       returns `true` (`dataset_artifact_permission_stub.go:21`), so leaving it out changes no CE behaviour today.
       Lead lean: carry the two call sites and the checker field (+17/-3, test +4) as C46 Go, so the lab handler
       keeps upstream's seam. A pin is possible only with the injected checker (deny → no list/detail body). To
       settle in the design review.
   - Pin the list and detail shape from a Go-side fixture (the Q-6/Q-11 method).
4. **Re-added code goes in lab-named modules**, not tag files: hooks (old `use-knowledge-request.ts` −67), the
   `IWikiCommit`/`IWikiCommitDetail`/`IWikiCommitListResponse` types (old `dataset.ts` −25), services
   `listWikiCommits`/`getWikiCommit` (old `knowledge-service.ts` −16, legacy `request`), and the two endpoints (old
   `api.ts` −4). Use the tag's hook → service → `next-request` layering (`registerNextServer`, see
   `knowledge-service.ts:~409`) and a query-key factory modelled on `ArtifactKeys` (`use-knowledge-request.ts:457`).
   The lab component may keep importing `useArtifactPermissions` via `@/ee`: the stub's `canEdit: !isVersionView`
   is the wanted behaviour. Save already carries `comments` (`IUpdateArtifactPageRequestBody`,
   `interfaces/request/knowledge.ts:65`; Go `dataset_artifact.go:269`).
5. **Files that go dead:** `wiki-detail-content-basic.tsx` and the ee-stub re-export become unreferenced in the lab
   bundle. Lean: keep both byte-identical (upstream-owned); record the ruling.
6. **Pin table before the brief** (no tests at HEAD). One cell each:
   - the list renders without a version number (the "version present" cell is dropped by item 3's ruling);
   - version view is read-only;
   - save sends `comments` and invalidates the commits key;
   - the call site renders the lab component (mutant: revert the import);
   - artifact switch clears the version;
   - artifact switch while the next page loads shows the skeleton and `aria-busy`, never the previous page's title or
     content (item 2, `9076d0b87`); the same for a version switch;
   - a list or detail answer with a non-zero `code` (HTTP 200) surfaces as an error, not an empty history (item 3);
   - plus the ee-stub gate line above.

## Evidence
- The deleted web files are listed by `git show --stat 753c8f94e -- web` (21 files, −1117/+259). The old
  `wiki-detail-content.tsx` composes `useWikiDetailContent`, `WikiDetailHeader`/`Toolbar`/`EditorPanel` and
  `WikiCommitModal`.
- Go routes in the tree: `ListCommits` `internal/handler/file_commit.go:253` (slug filter `:286-`), `GetCommit`
  `:360`.
