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
   `2caf41445` in the range touch the basic page, hooks or `use-knowledge-request.ts`). TODO: list each delta and
   either carry it into the lab files or rule it out by name.
3. **Go↔web wire: GAP CONFIRMED (lead read, 2026-12-08).** The tree's `entity.WikiPageCommit`
   (`internal/entity/file_commit.go:136-144`, identical to HEAD's) has **no `Version` field**. At `753c8f94e^` the
   same struct carries `Version *int json:"version,omitempty"` (`:139`), added by `b305b6561` ("restore wiki pages
   from a dataset version and number each edit"). HEAD predates `b305b6561`, so the tree's Go never numbers an edit.
   A web port from `753c8f94e^` would show no version numbers, silently (the TS field is optional).
   - The list envelope matches: base and tree both return `{total, page, page_size, commits}` through
     `RespondSuccess` (tree `handler/file_commit.go:305-315`).
   - TODO: check that the tree's `WikiPageCommitDetail` (`:149-164`) matches the base's.
   - TODO: check what the web path unwraps after `b1366ee70`.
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
   - plus the ee-stub gate line above.

## Evidence
- The deleted web files are listed by `git show --stat 753c8f94e -- web` (21 files, −1117/+259). The old
  `wiki-detail-content.tsx` composes `useWikiDetailContent`, `WikiDetailHeader`/`Toolbar`/`EditorPanel` and
  `WikiCommitModal`.
- Go routes in the tree: `ListCommits` `internal/handler/file_commit.go:253` (slug filter `:286-`), `GetCommit`
  `:360`.
