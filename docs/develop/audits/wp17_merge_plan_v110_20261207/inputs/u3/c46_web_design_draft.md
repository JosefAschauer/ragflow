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
3. **Go↔web wire (OPEN, may change the design).** TODO: check that the tree's `file_commit.go` emits `version`
   (`b305b6561`, "number each edit"). The tree's file was restored from HEAD, and HEAD vs `753c8f94e^` shows large
   diffs (`file_commit_page.go` gone at HEAD). A grep of `internal/service/file/file_commit*.go` for a `version`
   JSON field found nothing. Also check that the commits handlers' envelope matches what the web path unwraps after
   `b1366ee70`. Pin the list and detail shape from a Go-side fixture (the Q-6/Q-11 method).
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
   - version present and version absent in the list;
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
