# C46 web design review, Neon r1 (2026-12-08)

Raw review text (agy gemini-4-neon-high, default mode + read-only allowlist). Lead verification follows at the end.

**VERDICT: APPROVE WITH CHANGES**

---

### Findings

**UNIT:** Draft item 6 — Pin table W1–W3 (Wire & request)
**VERDICT:** REVISE
**SEVERITY:** High
**REASON:**
- **W1 (list):** (1) If the Go handler fixture uses a minimal mock `WikiPageCommit` omitting `CreateTime`/`Comments` (as in existing handler tests), `VersionHistoryItem` skips `{version.comments && ...}` and `formatDate(undefined)` returns `''`, so broken `comments` or `create_time` rendering stays green (INFERRED). (2) Passing the golden JSON directly into a mocked hook/component bypasses `next-request`'s `AxiosResponse` `{ data: body }` envelope and `registerNextServer`, letting an outer-`.data` double-unwrap bug or a missing `?? []` guard for `commits: null` pass (INFERRED). (3) The sole mutant (`rename commits`) misses regressions in `total`, `comments`, `user_nickname`, or `create_time`.
- **W2 (detail):** (1) Of `WikiPageCommitDetail`'s 13 JSON fields, the base view renders only 4 (`content_after`, `diff`, `title`, `comments`), so dropping any of the other 9 — notably `id`, which L2's commit-identity guard relies on — leaves W2 green (INFERRED). (2) If the Go fixture supplies a diff without a `@@ ... @@` hunk header (like the existing handler test's `"-old\n+new"`), `parseWikiDiff` drops all lines and returns `[]`, so `WikiVersionDiffPanel` renders `noDiffAvailable` whether `diff` rendering works or is broken (INFERRED). (3) `WikiDetailEditorPanel` renders `commitDetail.comments || commitDetail.title`, so a fixture where `comments` and `title` are equal or one is empty masks dropping the other field (INFERRED).
- **W3 (request):** (1) The cell names `/datasets/<id>/commits` without the required `/api/v1` prefix; a substring match stays green if `/api/v1` is missing or wrong (INFERRED). (2) Mocking the service functions instead of `next-request`/Axios hides an omitted `useAxiosNativeConfig = true` second argument on `registerNextServer`, which moves `{ params: { slug } }` into `config.data` on a GET so Go `ListCommits` sees an empty `slug` and falls through to workspace commits (INFERRED). (3) Testing only a bare ASCII slug misses removal of the `slug.startsWith(\`${pageType}/\`)` dedupe guard (double-prefixing) and URL-encoding of spaces/nested slashes (`topic/People/Writers`), and W3 names no mutant for the detail call or HTTP method `GET` (INFERRED).
**EVIDENCE:**
- [c46_web_design_draft.md:145-152](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft.md#L145-L152)
- [file_commit.go:136-163](file:///home/jo/rf/ragflow_go-wp17/internal/entity/file_commit.go#L136-L163)
- [file_commit.go:291-317](file:///home/jo/rf/ragflow_go-wp17/internal/handler/file_commit.go#L291-L317), [file_commit.go:388-401](file:///home/jo/rf/ragflow_go-wp17/internal/handler/file_commit.go#L388-L401)
- [file_commit_test.go:434-437](file:///home/jo/rf/ragflow_go-wp17/internal/handler/file_commit_test.go#L434-L437), [file_commit_test.go:507-535](file:///home/jo/rf/ragflow_go-wp17/internal/handler/file_commit_test.go#L507-L535), [file_commit_test.go:609](file:///home/jo/rf/ragflow_go-wp17/internal/handler/file_commit_test.go#L609)
- [router.go:521-527](file:///home/jo/rf/ragflow_go-wp17/internal/router/router.go#L521-L527)
- [api.ts:18](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/api.ts#L18)
- [register-server.ts:88-92](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/register-server.ts#L88-L92)
- [next-request.ts:102-120](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/next-request.ts#L102-L120), [next-request.ts:169](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/next-request.ts#L169)
- [date.ts:19-24](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/date.ts#L19-L24)
- [knowledge-service.ts:634](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/services/knowledge-service.ts#L634)
- [c753c8f94e_web.diff:616-642](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L616-L642), [c753c8f94e_web.diff:709-717](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L709-L717), [c753c8f94e_web.diff:1319-1320](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L1319-L1320), [c753c8f94e_web.diff:1392](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L1392)
**SCOPE:** Draft item 6 (W1–W3): specify populated fixtures (`CreateTime`, `Comments`, distinct `title`/`comments`, real `@@` unified-diff hunk from `unifiedDiff`), assert W2 preserves `id` plus all 4 rendered fields, assert full `/api/v1/datasets/<id>/commits` path, `GET` method, already-prefixed and nested slugs, and intercept at the `next-request`/Axios boundary so `registerNextServer(..., true)` and `{ data: body }` unwrapping are exercised.

---

**UNIT:** Draft item 6 — Pin table E1–E2 (Envelope error handling)
**VERDICT:** REVISE
**SEVERITY:** High
**REASON:**
- **Hook-only vs UI-surface hole:** In the `753c8f94e^` base, `useFetchWikiCommits` and `useFetchWikiCommit` do not return `isError`/`error`, and neither `VersionHistorySheet` nor `WikiDetailEditorPanel` renders an error state. If E1/E2 only assert hook `isError`, the rendered UI still displays an empty history (`commits = []`) and an empty/`null` editor (`content = ''`, no diff panel) while E1/E2 pass (INFERRED).
- **`RespondError` missing-`data` hole:** `common.RespondError` always omits `data` (`data` is `omitempty` on `nil`). A broken check `if (!res.data?.data) throw` passes E1/E2 on a `RespondError` fixture, yet fails to reject a non-zero `code` carrying a `data` payload and falsely rejects if `code === 0` ever omits `data` (INFERRED).
- **Missing/falsy `code` hole:** Draft item 3 specifies "only `code === 0` is success", but a broken check `if (data?.code && data.code !== 0) throw` passes E1/E2 for any positive non-zero `code` while silently succeeding when `code` is `undefined`/`null` (INFERRED).
- **Transport-boundary hole:** `next-request`'s response interceptor returns `response` (resolves) on HTTP 200 non-zero `code`; a test that mocks a rejected promise passes even with the unfixed `data?.data` unwrap mutant (INFERRED).
**EVIDENCE:**
- [c46_web_design_draft.md:57-63](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft.md#L57-L63), [c46_web_design_draft.md:153-156](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft.md#L153-L156)
- [response.go:32-38](file:///home/jo/rf/ragflow_go-wp17/internal/common/response.go#L32-L38), [response.go:56-58](file:///home/jo/rf/ragflow_go-wp17/internal/common/response.go#L56-L58), [response.go:65-90](file:///home/jo/rf/ragflow_go-wp17/internal/common/response.go#L65-L90)
- [next-request.ts:145-169](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/next-request.ts#L145-L169)
- [c753c8f94e_web.diff:97-118](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L97-L118), [c753c8f94e_web.diff:793-810](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L793-L810), [c753c8f94e_web.diff:1289-1324](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L1289-L1324)
**SCOPE:** Draft item 3 & item 6 (E1–E2): define the UI error state rendered by `VersionHistorySheet` and the detail view when `isError` is true; require E1/E2 to mock HTTP 200 resolved responses through `next-request`, cover non-zero `code` with a present `data` field and missing `code`, and assert the rendered error state (not only hook `isError`).

---

**UNIT:** Draft item 6 — Pin table V1–V4 (View)
**VERDICT:** REVISE
**SEVERITY:** Medium
**REASON:**
- **V1 (no version number):** Go's `entity.WikiPageCommit` never emits `version`, so against any Go-shaped fixture even the unmodified `753c8f94e^` `VersionHistoryItem` (`typeof version.version === 'number'`) renders no version number. Without a synthetic runtime `version: 3` property and a named mutant (re-adding `b305b6561`'s span), V1 cannot fail (INFERRED).
- **V2 (version view read-only):** No mutant is named. Hardcoding `readOnly={true}` everywhere (breaking live editing) passes V2 unless paired with a live-view editable assertion. Also, `WikiDetailEditorPanel` passes `readOnly={isVersionView || !canEdit}`, so forgetting to pass `isVersionView` into `useArtifactPermissions` still yields `readOnly={true}` on the editor while leaving `canEdit === true` in `WikiDetailToolbar` (INFERRED).
- **V3 (save sends `comments` and invalidates commits key):** No mutant is named. Spying on a mocked `invalidateQueries` without a real `QueryClient` seeded with `useFetchWikiCommits` passes even if the invalidated key tuple mismatches `useFetchWikiCommits`'s key; invoking `handleConfirm` directly bypasses `WikiDetailToolbar` → `WikiCommitModal` wiring (missing a regression to `wiki-detail-content-basic.tsx`'s `comments: ''` save); and omitting a non-zero `code` failure case allows unconditional invalidation on failed saves (INFERRED).
- **V4 (call site renders lab component):** `WikiDetailContentBasic` and the lab component share `<section>`, `<h1>`, Export button, `MarkdownEditor`, and `ReferenceDocumentList`. Unless V4 renders with `topics.length > 0` + `selectedArtifact` set and asserts a history-only element (e.g. version-history trigger), reverting `llm-wiki-view.tsx:22` to the ee-stub still passes (INFERRED).
**EVIDENCE:**
- [c46_web_design_draft.md:157-161](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft.md#L157-L161)
- [file_commit.go:136-144](file:///home/jo/rf/ragflow_go-wp17/internal/entity/file_commit.go#L136-L144)
- [use-artifact-permissions.ts:3-8](file:///home/jo/rf/ragflow_go-wp17/web/src/ee-stub/pages/dataset/compilation/use-artifact-permissions.ts#L3-L8)
- [wiki-detail-content-basic.tsx:125](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/wiki-detail-content-basic.tsx#L125), [wiki-detail-content-basic.tsx:143](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/wiki-detail-content-basic.tsx#L143), [wiki-detail-content-basic.tsx:184-280](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/wiki-detail-content-basic.tsx#L184-L280)
- [llm-wiki-view.tsx:22](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/llm-wiki-view.tsx#L22), [llm-wiki-view.tsx:41-79](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/llm-wiki-view.tsx#L41-L79)
- [c753c8f94e_web.diff:466](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L466), [c753c8f94e_web.diff:691-699](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L691-L699), [c753c8f94e_web.diff:1299](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L1299), [c753c8f94e_web.diff:1445-1461](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L1445-L1461)
**SCOPE:** Draft item 6 (V1–V4): name a mutant for V1–V3, feed a synthetic `version` in V1, check live-editable + toolbar `canEdit` in V2, test V3 end-to-end through `WikiCommitModal` against a real `QueryClient` with a mounted commits query (and a non-zero `code` negative case), and assert a history-only UI affordance in V4.

---

**UNIT:** Draft item 6 — Pin table R1–R2 (Version reset) & L1–L2 (Loading guard)
**VERDICT:** REVISE
**SEVERITY:** High
**REASON:**
- **R1 & R2:** Neither cell names a mutant. (1) An effect depending on `[selectedArtifact]` (object reference) instead of `[selectedArtifact.slug, selectedArtifact.page_type]` passes both R1 and R2, yet wipes version view on any parent re-render that recreates the object with the same `(slug, page_type)` (no stability control) (INFERRED). (2) Without asserting version view is active before the prop change, a component that never enters version view passes trivially. (3) In `base/use-wiki-detail-content.ts`, the link-nav reset checks only `currentEntry?.slug === selectedArtifact.slug` (omitting `pageType`) and `editorKey` omits `page_type`; under a `page_type`-only change (R2), clearing `selectedVersion` keeps R2 green while `currentEntry.pageType` and `useCommitArtifact`'s `pageType` remain stuck on the old `page_type`, directing saves to the wrong page (INFERRED).
- **L1 & L2:** Neither cell names a mutant. (1) A broken guard `isPageLoading = loading` (dropping identity checks) passes both L1 and L2 while flashing skeletons on every same-page/same-commit background refetch (e.g. post-save invalidation) (INFERRED). (2) Because `useFetchArtifactPage` and `useFetchWikiCommit` do not set `placeholderData`, TanStack Query returns `data = undefined` immediately on a new uncached `queryKey`; therefore the weaker guard `loading && !pageData` (or `commitLoading && !commitDetail`) also passes L1/L2 unless the test explicitly supplies stale previous `pageData`/`commitDetail` while `loading === true` (INFERRED). (3) Neither L1 nor L2 asserts that reference documents and toolbar actions are hidden (`wiki-detail-content-basic.tsx`), nor in L2 that the previous commit's `WikiVersionDiffPanel` and version header badge are hidden while the next commit loads (INFERRED).
**EVIDENCE:**
- [c46_web_design_draft.md:27-33](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft.md#L27-L33), [c46_web_design_draft.md:162-168](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft.md#L162-L168)
- [use-knowledge-request.ts:636-654](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/use-knowledge-request.ts#L636-L654)
- [wiki-detail-content-basic.tsx:66-70](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/wiki-detail-content-basic.tsx#L66-L70), [wiki-detail-content-basic.tsx:204-213](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/wiki-detail-content-basic.tsx#L204-L213), [wiki-detail-content-basic.tsx:258-276](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/wiki-detail-content-basic.tsx#L258-L276)
- [c753c8f94e_web.diff:347-364](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L347-L364), [c753c8f94e_web.diff:387-389](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L387-L389), [c753c8f94e_web.diff:445](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L445), [c753c8f94e_web.diff:1314-1324](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L1314-L1324), [c753c8f94e_web.diff:1390-1394](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L1390-L1394)
**SCOPE:** Draft item 6 (R1–R2, L1–L2) and ported lab `useWikiDetailContent`: add mutants, add a same-`(slug, page_type)` stability control to R1/R2 and fix `pageType` comparison in `useWikiDetailContent`'s reset/`editorKey`, and in L1/L2 test both stale-data-while-loading and same-identity background-refetch (non-skeleton) controls while asserting hidden reference docs, toolbar, diff panel, and version badge.

---

**UNIT:** Draft item 6 — Uncovered behaviours of the ported feature
**VERDICT:** REVISE
**SEVERITY:** Medium
**REASON:** No pin cell covers these port-sensitive behaviours:
1. **Unified diff parsing & `WikiVersionDiffPanel` rendering:** Parsing Go's `unifiedDiff` (`--- a\n+++ b\n@@ ... @@\n-...\n+...`) into added/removed rows while omitting file headers/context lines, rendering `noDiffAvailable` when `diff` is empty, and falling back from `comments` to `title` (INFERRED).
2. **`WikiCommitModal` validation, cancel, and failed-save preservation:** Blocking submission on empty `comments` (Zod `versionContentRequired`), reverting edits on Cancel (`handleCancelEdit`), and keeping the modal open with `isDirty` intact when `updateArtifactPage` returns HTTP 200 with a non-zero `code` from `common.RespondError` (INFERRED).
3. **Lazy sheet fetch & `next-request` retry/toast amplification:** `VersionHistorySheet` must gate `useFetchWikiCommits` on `isVersionHistoryOpen` (no `/commits` fetch before opening) and close on selection; and because `useQuery` defaults to `retry: 3` while `next-request` triggers `notification.error` on every HTTP 200 non-zero `code` unless `skipGlobalErrorNotification` is set, throwing in `queryFn` without `retry: false` produces 4 duplicate error toasts on a single business-code denial (INFERRED).
4. **Wiki-link & Back navigation with version view:** Clicking an internal wiki link (`handleMarkdownLinkClick`) or Back (`handleBack`) pushes/pops the nav stack and returns from version view to live view (INFERRED).
**EVIDENCE:**
- [file_commit.go:1047-1139](file:///home/jo/rf/ragflow_go-wp17/internal/service/file/file_commit.go#L1047-L1139)
- [next-request.ts:145-169](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/next-request.ts#L145-L169)
- [response.go:56-58](file:///home/jo/rf/ragflow_go-wp17/internal/common/response.go#L56-L58)
- [c753c8f94e_web.diff:191-230](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L191-L230), [c753c8f94e_web.diff:391-422](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L391-L422), [c753c8f94e_web.diff:610-656](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L610-L656), [c753c8f94e_web.diff:763-771](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L763-L771), [c753c8f94e_web.diff:837-876](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L837-L876), [c753c8f94e_web.diff:1492-1549](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L1492-L1549)
**SCOPE:** Draft item 6 (pin table) and lab-named query hooks (`retry: false` or explicit retry policy).

---

**UNIT:** Draft item 4 — Implementability gaps (`useUpdateArtifactPage` invalidation seam, `KnowledgeApiAction`, `registerNextServer` GET config)
**VERDICT:** APPROVE WITH CHANGES
**SEVERITY:** Medium
**REASON:**
- All core tree symbols item 4 relies on exist (`registerNextServer`, `ArtifactKeys`, `useKnowledgeBaseId`, `useFetchArtifactPage`, `useUpdateArtifactPage`, `useArtifactPermissions`, `IUpdateArtifactPageRequestBody`, `restAPIv1`, Go `dataset_artifact.go:269`), but three shape constraints are unstated and will trip an implementer:
  1. **Commits invalidation seam:** `useUpdateArtifactPage` in the untouchable tag file `web/src/hooks/use-knowledge-request.ts` only invalidates `ArtifactKeys.detail(...)` and accepts no `onSuccess` hook option; `753c8f94e^`'s `useCommitArtifact` does not invalidate commits either. Satisfying V3 under the name-status gate requires the lab-named `useCommitArtifact` (or its `onSuccess`) to call `queryClient.invalidateQueries` with the lab-named commits key factory after `result?.code === 0` (INFERRED).
  2. **`KnowledgeApiAction` removal:** `ArtifactKeys` uses `KnowledgeApiAction` (`use-knowledge-request.ts`), from which `FetchWikiCommits` and `FetchWikiCommit` were deleted in `753c8f94e`. Under the name-status gate, the lab-named query-key factory must define its own action enum/prefix strings rather than importing those members from `KnowledgeApiAction`.
  3. **`registerNextServer` GET flag:** `registerNextServer` defaults `useAxiosNativeConfig` to `false`, wrapping the first argument into `{ data: config }`. Both GET services (`listWikiCommits`, `getWikiCommit`) must pass `true` as the second argument (matching `knowledge-service.ts:418-422`), or query params like `slug` are never sent (INFERRED).
**EVIDENCE:**
- [c46_web_design_draft.md:134-141](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft.md#L134-L141), [c46_web_design_draft.md:160](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft.md#L160), [c46_web_design_draft.md:171-172](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft.md#L171-L172)
- [use-knowledge-request.ts:88-111](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/use-knowledge-request.ts#L88-L111), [use-knowledge-request.ts:457-475](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/use-knowledge-request.ts#L457-L475), [use-knowledge-request.ts:656-694](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/use-knowledge-request.ts#L656-L694)
- [register-server.ts:64-98](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/register-server.ts#L64-L98)
- [knowledge-service.ts:409-422](file:///home/jo/rf/ragflow_go-wp17/web/src/services/knowledge-service.ts#L409-L422)
- [c753c8f94e_web.diff:51-52](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L51-L52), [c753c8f94e_web.diff:211-230](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c753c8f94e_web.diff#L211-L230)
**SCOPE:** Draft item 4 text (add these three implementation notes; no tag files touched).

---

**UNIT:** Cited line numbers across draft items 3, 4, and Evidence
**VERDICT:** APPROVE WITH CHANGES
**SEVERITY:** Low
**REASON:** Four cited worktree lines do not hold verbatim:
1. Draft `:49` cites `WikiPageCommitDetail` at `internal/entity/file_commit.go:149-164`; the file ends at line 163 (`:149-163`).
2. Draft `:60` cites `hooks/use-dataset-generate.ts:108-114` for the `code` check; lines `:108-114` are only the service call and comment — the actual `if (!data || data.code !== 0)` check is at `:115-117`.
3. Draft `:181` cites `ListCommits`'s slug filter as `internal/handler/file_commit.go:286-`; lines `:284-290` are the comment block and `if slug := c.Query("slug"); slug != ""` starts at `:291` (as draft `:131` correctly cites).
4. Draft `:138` cites `knowledge-service.ts:~409` for `registerNextServer`; `:409` is the comment and the actual `registerNextServer({...})` call and `useAxiosNativeConfig = true` wrapper are at `:411-422`.
**EVIDENCE:**
- [c46_web_design_draft.md:49](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft.md#L49), [c46_web_design_draft.md:60](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft.md#L60), [c46_web_design_draft.md:138](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft.md#L138), [c46_web_design_draft.md:181](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft.md#L181)
- [file_commit.go:149-163](file:///home/jo/rf/ragflow_go-wp17/internal/entity/file_commit.go#L149-L163)
- [use-dataset-generate.ts:108-117](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/use-dataset-generate.ts#L108-L117)
- [file_commit.go:284-291](file:///home/jo/rf/ragflow_go-wp17/internal/handler/file_commit.go#L284-L291)
- [knowledge-service.ts:409-422](file:///home/jo/rf/ragflow_go-wp17/web/src/services/knowledge-service.ts#L409-L422)
**SCOPE:** Draft text line references only.

---

### Design Items That Pass

- **Item 3 — Non-carry of `0976cf30e`'s `canReadWikiPage` hook (cannot be refuted in this tree):** [dataset_artifact_permission_stub.go:1](file:///home/jo/rf/ragflow_go-wp17/internal/handler/dataset_artifact_permission_stub.go#L1) is tagged `//go:build !ee` and `:21` unconditionally returns `true`; no `//go:build ee` files exist in `internal/` or `cmd/`; `wikiPageSourceReadable` has zero Go callers in the worktree; in [router.go:498-535](file:///home/jo/rf/ragflow_go-wp17/internal/router/router.go#L498-L535), `/folders/:folder_id/commits*` and `/workspaces/:workspace_id/commits*` carry no `:dataset_id` param (so `ListCommits` at [file_commit.go:291-296](file:///home/jo/rf/ragflow_go-wp17/internal/handler/file_commit.go#L291-L296) rejects `?slug=` with `CodeArgumentError` and `GetCommit` at [:388-393](file:///home/jo/rf/ragflow_go-wp17/internal/handler/file_commit.go#L388-L393) skips the page-detail branch), `registerWikiPageVersionRoutesEE(v1)` is a `!ee` no-op ([stub.go:17](file:///home/jo/rf/ragflow_go-wp17/internal/router/stub.go#L17), [:60](file:///home/jo/rf/ragflow_go-wp17/internal/router/stub.go#L60)), and only `GET /api/v1/datasets/:dataset_id/commits` ([router.go:525](file:///home/jo/rf/ragflow_go-wp17/internal/router/router.go#L525)) and `GET /api/v1/datasets/:dataset_id/commits/:commit_id` ([router.go:527](file:///home/jo/rf/ragflow_go-wp17/internal/router/router.go#L527)) reach those branches (both behind `CommitFolderResolver` and `folderAccessible`). INFERRED: no build or call path in this tree changes behaviour with `canReadWikiPage` omitted.
- **Item 1 (version state inside lab component):** Seam props `{selectedArtifact, onSelectArtifact}` match [llm-wiki-view.tsx:75-78](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/llm-wiki-view.tsx#L75-L78).
- **Item 4 (core layering & tree symbol availability):** `registerNextServer` ([register-server.ts:64](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/register-server.ts#L64)), `ArtifactKeys` ([use-knowledge-request.ts:457](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/use-knowledge-request.ts#L457)), `useArtifactPermissions` ([use-artifact-permissions.ts:3-8](file:///home/jo/rf/ragflow_go-wp17/web/src/ee-stub/pages/dataset/compilation/use-artifact-permissions.ts#L3-L8), aliased in [tsconfig.json:24](file:///home/jo/rf/ragflow_go-wp17/web/tsconfig.json#L24) and [jest.config.ts:23](file:///home/jo/rf/ragflow_go-wp17/web/jest.config.ts#L23)), `IUpdateArtifactPageRequestBody` ([knowledge.ts:65-69](file:///home/jo/rf/ragflow_go-wp17/web/src/interfaces/request/knowledge.ts#L65-L69)), Go `Comments` handling ([dataset_artifact.go:269](file:///home/jo/rf/ragflow_go-wp17/internal/handler/dataset_artifact.go#L269), [:292-309](file:///home/jo/rf/ragflow_go-wp17/internal/handler/dataset_artifact.go#L292-L309)), and `restAPIv1` ([api.ts:18-20](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/api.ts#L18-L20)) all exist with compatible shapes (subject to the three notes in the item 4 finding above).
- **Item 5 (dead files kept byte-identical)** and **Item 6 Locales (closed):** All 14 locale keys exist in [en.ts:4-15](file:///home/jo/rf/ragflow_go-wp17/web/src/locales/en.ts#L4-L15) and [en.ts:2905-3020](file:///home/jo/rf/ragflow_go-wp17/web/src/locales/en.ts#L2905-L3020).
- **Closed / decided items (not reopened):** Direct-import seating with ee-stub byte-identical, item 2 (`9076d0b87` guard), and item 3 ruling (b) (no edit numbering).


## Lead verification (2026-12-08)

Run: 451 s, 97 tool calls, 3 tool errors (reads of nonexistent files), 0 `search_web`, 0 denials. The worktree was
unchanged: `git write-tree` stayed `99d12454f` and `status --porcelain` stayed at 3607 lines, the same before and
after. The draft reviewed is commit `bc15489bd`.

Every load-bearing claim was checked against the base copies (`753c8f94e^`) and the tree:
- **Item 3 non-carry upheld.** This agrees with the lead's evidence (no CE caller of `wikiPageSourceReadable`, and
  the stub is `!ee`).
- **Pin holes W/E/V/R/L: valid.** These were checked:
  - `RespondError` omits `data` (`common/response.go:35,56-58`).
  - `registerNextServer` wraps a non-native config as `{ data: config }` (`utils/register-server.ts:87-88`).
  - The base reset compares slug only, and `editorKey` omits `page_type` (base `use-wiki-detail-content.ts:63`,
    `:101-103`). This is a real base defect, and the port now fixes it.
  - `parseWikiDiff` needs an `@@` hunk (base `utils/parse-wiki-diff.ts:13`).
  - The base does not invalidate the commits list after a save.
- **Item 4 constraints: valid.** `KnowledgeApiAction` lacks the wiki members, `useUpdateArtifactPage` invalidates
  only the detail key (`use-knowledge-request.ts:687`), and GET needs `useAxiosNativeConfig = true`.
- **Line refs: 4/4 valid.** All four are fixed in the draft.
- **One sub-claim is off.** The retry count is wrong: the app's `QueryClient` sets `retry: 2` (`app.tsx:73-79`), so
  a denial makes 3 requests and 3 toasts, not 4. The finding (set `retry: false`) stands.
- **Lead addition while applying the fixes:** the base clears the version on every select, including a re-select
  of the open page. The port cannot see a same-identity re-select, so this is recorded as an accepted deviation
  (draft item 1) and pinned by R3.

Quality: 7/7 findings valid. 1 sub-claim was wrong (the retry default). The unique finds were the `page_type` reset
defect, the transport-boundary harness rule, the `useAxiosNativeConfig` GET trap and the retry/toast amplification.
False claims: none beyond the retry count.
