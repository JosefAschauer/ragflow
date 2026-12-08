# C46 web design review, Neon r2 (2026-12-08, last round of the cap)

Raw review text (agy gemini-4-neon-high, same setup as r1; draft at 2bb7f84e2, fix diff bc15489bd..2bb7f84e2). Lead verification at the end.

**VERDICT: APPROVE WITH CHANGES**

### R1 Findings Resolution

| R1 Finding | Status | Reason |
|---|---|---|
| **W1–W3** (Wire & request) | **PARTLY** | Populated distinct W1 fixture, W2 `title ≠ comments` + real `@@` hunk, full `/api/v1/datasets/<id>/commits` paths, `GET`, `startsWith` dedupe, nested `/`, and `registerNextServer(..., true)` are added ([c46_web_design_draft_r2.md:174-192](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L174-L192)). However, W1 asserts `total` even though `VersionHistorySheet` does not render `total`, W2's new `drop id from the identity check` mutant cannot turn W2 red on a settled single commit, and the transport-boundary rule is ambiguous on `next-request` interceptors (see new findings). (Go `ListPageCommits` always returns a non-nil slice at [file_commit.go:988](file:///home/jo/rf/ragflow_go-wp17/internal/service/file/file_commit.go#L988), [:1018](file:///home/jo/rf/ragflow_go-wp17/internal/service/file/file_commit.go#L1018), so omitting `commits: null` is benign.) |
| **E1–E2** (Envelope error handling) | **CLOSED** | Item 4 ([c46_web_design_draft_r2.md:165-169](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L165-L169)) defines the UI error states and `isError`/`error` hook returns; E1/E2 ([:194-201](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L194-L201)) cover HTTP 200 non-zero `code` with and without `data`, missing `code`, rendered error UI, and all three unwrap mutants. (New holes in E3 and empty-`message` handling are filed below.) |
| **V1–V4** (View) | **PARTLY** | V1 (`version: 3` + mutant) and V4 (`topics.length > 0` + history-only trigger + revert mutant) are **CLOSED** ([c46_web_design_draft_r2.md:203-204](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L203-L204), [:212-214](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L212-L214)). V2's new mutant `stop passing isVersionView to useArtifactPermissions` cannot turn V2 red under the base `readOnly={isVersionView \|\| !canEdit}` + `isDirty && canEdit` code, and V3's mounted-query refetch fails to kill wrong-key invalidation unless an external observer is mounted (see new findings). |
| **R1–R2 / L1–L2** (Version reset & Loading guard) | **PARTLY** | Active-version pre-assertion, R3 stability control, item-1 `page_type` fix, L3 background-refetch control, hidden reference docs/toolbar/diff/badge assertions, and mutants are added ([c46_web_design_draft_r2.md:21-26](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L21-L26), [:215-228](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L215-L228)). However, R1–R3's `drop page_type from editorKey` mutant cannot turn R1–R3 red, L1–L2's stale-data setup contradicts the common harness rule (leaving `loading && !pageData` and `commitLoading && !commitDetail` unkillable), and L3's "(after a save)" cannot trigger a commit-detail refetch (see new findings). |
| **Uncovered behaviours** (D1, M1, S1, N1, E3) | **PARTLY** | All four r1 gaps now have cells (D1, M1, S1, N1, E3; [c46_web_design_draft_r2.md:199-201](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L199-L201), [:229-239](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L229-L239)). S1 is closed; E3, D1, M1, and N1 have new holes/ambiguities filed below. |
| **Item-4 constraints** | **CLOSED** | All three constraints (`useAxiosNativeConfig = true`, own key-factory prefixes, lab `useCommitArtifact` commits-key invalidation on `code === 0` only) are stated accurately at [c46_web_design_draft_r2.md:155-164](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L155-L164). |
| **Line refs** (4 cited lines) | **CLOSED** | All four fixed and verified: `file_commit.go:149-163` ([c46_web_design_draft_r2.md:62](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L62)), `use-dataset-generate.ts:108-117` ([:73](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L73)), `knowledge-service.ts:411-422` ([:151](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L151)), and `file_commit.go:291-304` ([:252](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L252)). |

---

### Findings

**UNIT:** Draft item 6 — Common harness rule & L1–L3 (Loading guard)
**VERDICT:** REVISE
**SEVERITY:** High
**REASON:**
1. **Common harness rule contradicts L1–L2 (unkillable mutants):** The common harness rule forbids mocking hooks and requires a real `QueryClient`, while L1–L2 require supplying previous `pageData` / `commitDetail` while `loading` is `true`. Neither `useFetchArtifactPage` nor `useFetchWikiCommit` sets `placeholderData`, so under a real `QueryClient` with unmocked hooks, switching `selectedArtifact` or `selectedVersion` to an uncached key immediately yields `data = undefined` with `isFetching = true` (INFERRED). Without an explicit carve-out (hook mock or seeding the destination key via `queryClient.setQueryData(nextKey, prevData)` while the fetch stays pending), the named mutants `loading && !pageData` and `commitLoading && !commitDetail` cannot turn L1 or L2 red (INFERRED).
2. **Two transports & interceptor bypass in the common harness rule:** (a) "mock ... the `request` instance used by `next-request`" is ambiguous: mocking `@/utils/next-request`'s default export with `jest.fn()` (as in `knowledge-parser-config.test.ts`) bypasses `next-request`'s Axios interceptors completely, preventing E3 from observing `next-request`'s toast; tests must stub `request.defaults.adapter` (as in `fork-dataset-service.test.ts`) so the real Axios instance and response interceptor run (INFERRED). (b) Tag-owned `getArtifactPage` and `updateArtifactPage` (`knowledge-service.ts:608-612, 634-639`) use legacy `@/utils/request` (`umi-request`), not `@/utils/next-request`, so view pins that load or save live pages (V2, V3, R1–R3, L1, L3, M1, N1) must stub `@/utils/request` as well.
3. **L3 commit-refetch trigger:** L3 states "a background refetch of the same page or commit (after a save) shows no skeleton." Version view is read-only (V2) and saving a live page never invalidates a commit-detail key, so a save cannot trigger a commit-detail background refetch (INFERRED). L3 must explicitly trigger the commit-detail refetch via `queryClient.invalidateQueries`/`refetchQueries` while keeping the response pending, or the `isCommitLoading = commitLoading` mutant is never exercised.
**EVIDENCE:**
- [c46_web_design_draft_r2.md:174-177](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L174-L177), [c46_web_design_draft_r2.md:221-228](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L221-L228)
- [use-knowledge-request.ts:636-654](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/use-knowledge-request.ts#L636-L654), [use-knowledge-request.ts:687](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/use-knowledge-request.ts#L687)
- [base/use-knowledge-request.ts:536-550](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/hooks/use-knowledge-request.ts#L536-L550)
- [knowledge-service.ts:31](file:///home/jo/rf/ragflow_go-wp17/web/src/services/knowledge-service.ts#L31), [knowledge-service.ts:608-612](file:///home/jo/rf/ragflow_go-wp17/web/src/services/knowledge-service.ts#L608-L612), [knowledge-service.ts:634-639](file:///home/jo/rf/ragflow_go-wp17/web/src/services/knowledge-service.ts#L634-L639)
- [next-request.ts:96-170](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/next-request.ts#L96-L170)
- [fork-dataset-service.test.ts:17-26](file:///home/jo/rf/ragflow_go-wp17/web/src/services/__tests__/fork-dataset-service.test.ts#L17-L26), [knowledge-parser-config.test.ts:4-7](file:///home/jo/rf/ragflow_go-wp17/web/src/services/knowledge-parser-config.test.ts#L4-L7)
**SCOPE:** Draft item 6 — Common harness rule (specify `request.defaults.adapter` for `next-request` + `@/utils/request` stub for tag page fetch/save) and L1–L3 (specify cache-seeding or hook-mock carve-out for L1–L2 stale data, and explicit `queryClient` refetch for L3 commit branch).

---

**UNIT:** Draft item 6 — E3 (Retry & toast amplification)
**VERDICT:** REVISE
**SEVERITY:** High
**REASON:**
1. **`QueryClient` `retry: false` test-helper trap:** Existing repo hook tests configure `new QueryClient({ defaultOptions: { queries: { retry: false } } })`. If E3 uses that shared helper, the named mutant `drop retry: false` still issues 1 request and 1 toast and stays green (INFERRED). Conversely, a bare `new QueryClient()` defaults to `retry: 3` with exponential backoff (7s total), exceeding Jest's 5s timeout (INFERRED). E3 must construct a `QueryClient` with `retry: 2, retryDelay: 0` (matching `app.tsx:73-79` without timer delay).
2. **Single-query coverage & 401 trap:** Item 4 mandates `retry: false` on both `useFetchWikiCommits` and `useFetchWikiCommit`, but E3 tests "one non-zero answer" (singular); dropping `retry: false` on the untested query stays green (INFERRED). Also, E3 must use a non-401 business error code (e.g., `404` or `101` for `notification.error`; `100` calls `message.error`), because `next-request.ts:149-159` guards `code === 401` with module-level `isRedirecting = true`, emitting only one toast even when retried (INFERRED).
**EVIDENCE:**
- [c46_web_design_draft_r2.md:165-166](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L165-L166), [c46_web_design_draft_r2.md:199-201](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L199-L201)
- [app.tsx:73-79](file:///home/jo/rf/ragflow_go-wp17/web/src/app.tsx#L73-L79)
- [next-request.ts:94](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/next-request.ts#L94), [next-request.ts:147-168](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/next-request.ts#L147-L168)
- [use-dataset-generate-status.test.tsx:33-37](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/__tests__/use-dataset-generate-status.test.tsx#L33-L37)
**SCOPE:** Draft item 6 — E3: require `QueryClient` with `retry: 2, retryDelay: 0`, cover both list and detail queries, stub via `request.defaults.adapter`, and use a non-401 error code.

---

**UNIT:** Draft item 6 — V2 & V3 (View permissions & save invalidation)
**VERDICT:** REVISE
**SEVERITY:** High
**REASON:**
1. **V2 unkillable mutant (`stop passing isVersionView to useArtifactPermissions`):** In the base editor panel (`wiki-detail-editor-panel.tsx:56`), `MarkdownEditor` receives `readOnly={isVersionView || !canEdit}`, so even if `isVersionView` is dropped from `useArtifactPermissions` (making `canEdit === true`), the editor remains `readOnly={true}`, `useWikiEditor` resets `isDirty = false` on version entry (`use-wiki-editor.ts:12-15`), and `WikiDetailToolbar` (`if (isDirty && canEdit)`) still hides Cancel/Commit (INFERRED). The mutant cannot turn V2 red unless `WikiDetailEditorPanel` drops the redundant `isVersionView ||` (passing `readOnly={!canEdit}`, matching `wiki-detail-content-basic.tsx:265`) or V2 asserts `canEdit` directly. Also, `WikiDetailToolbar` has no "edit" button — Cancel/Commit only appear after editing makes `isDirty === true`, so the live-view control must perform an edit to observe the save controls.
2. **V3 unmounted-sheet + `gcTime: 0` hole:** While `isDirty && canEdit` is `true`, `WikiDetailToolbar` unmounts `VersionHistorySheet` (`wiki-detail-toolbar.tsx:37-76`), and after save resets `isDirty`, the remounted sheet starts with `isVersionHistoryOpen = false` (`enabled: false`). Moreover, `base/use-knowledge-request.ts:512` sets `gcTime: 0` on `useFetchWikiCommits`. Thus: (a) during save there is no active observer inside `WikiDetailContent` for `invalidateQueries` to refetch, and (b) if V3 instead checks refetch by re-opening the sheet after save, `gcTime: 0` already evicted the cache on unmount, so re-opening refetches even under the mutant `invalidate a different key tuple` (INFERRED). V3 must explicitly mount a sibling `useFetchWikiCommits(artifact, true)` observer sharing the `QueryClient` to observe refetch on `code === 0` and no refetch on non-zero `code`.
**EVIDENCE:**
- [c46_web_design_draft_r2.md:205-211](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L205-L211)
- [base/wiki-detail-editor-panel.tsx:52-57](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/wiki-detail-editor-panel.tsx#L52-L57)
- [base/wiki-detail-toolbar.tsx:37-76](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/wiki-detail-toolbar.tsx#L37-L76)
- [base/version-history-sheet.tsx:34-38](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/version-history-sheet.tsx#L34-L38)
- [base/use-wiki-editor.ts:12-15](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/hooks/use-wiki-editor.ts#L12-L15)
- [base/use-knowledge-request.ts:507-513](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/hooks/use-knowledge-request.ts#L507-L513)
- [wiki-detail-content-basic.tsx:265](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/wiki-detail-content-basic.tsx#L265)
**SCOPE:** Draft item 6 — V2 (either port `readOnly={!canEdit}` so the mutant is observable, or state how `canEdit` is verified; clarify live-view edit to reveal Cancel/Commit) and V3 (specify a sibling active `useFetchWikiCommits(..., true)` observer in the same `QueryClient`).

---

**UNIT:** Draft item 6 — R1–R3 (`drop page_type from editorKey` mutant)
**VERDICT:** REVISE
**SEVERITY:** High
**REASON:** Every cell R1–R3 starts in version view (`isVersionView === true`, where `editorKey` is `${slug}@${versionId}`). On the `page_type`-only switch in R2, clearing version view changes `isVersionView` from `true` to `false`, so `editorKey` changes from `${slug}@${versionId}` to `${slug}` even when `page_type` is dropped from `editorKey` (and `useCommitArtifact`'s `pageType` comes from `currentEntry?.pageType`, not `editorKey`) (INFERRED). Therefore, the named mutant `drop page_type from editorKey` cannot turn R1, R2, or R3 red (INFERRED). Killing it requires a live-view dirty-edit case: edit `(slug, pageType1)`, switch `page_type` alone to `(slug, pageType2)` whose `content_md_rendered` equals page 1's, and assert `isDirty` resets and the unsaved edit is discarded.
**EVIDENCE:**
- [c46_web_design_draft_r2.md:215-220](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L215-L220)
- [base/use-wiki-detail-content.ts:101-103](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/hooks/use-wiki-detail-content.ts#L101-L103), [base/use-wiki-detail-content.ts:138-162](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/hooks/use-wiki-detail-content.ts#L138-L162)
- [use-wiki-editor.ts:12-15](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/hooks/use-wiki-editor.ts#L12-L15)
**SCOPE:** Draft item 6 — R2 (or an explicit live-view `page_type`-switch subcase with identical page content and dirty edits) so `drop page_type from editorKey` turns red.

---

**UNIT:** Draft item 6 — W1, W2, and D1 (Unrendered `total`, unkillable `id` and header-line mutants)
**VERDICT:** REVISE
**SEVERITY:** Medium
**REASON:**
1. **W1 (`total` not rendered in view):** W1 says "asserts each rendered field and the total", but `VersionHistorySheet` destructures only `{ commits, loading }` and never renders `total` (nor does item 4 add a count display) (INFERRED). Either W1 asserts `total` via the hook return alongside the rendered sheet (with a `drop total` mutant) or drops the DOM expectation for `total`.
2. **W2 (`drop id from the identity check` unkillable on a settled commit):** Once `commitLoading` becomes `false`, `commitLoading && (!commitDetail || commitDetail.id !== selectedVersion.id)` evaluates to `false` whether `id` is present or omitted from the identity check (INFERRED). W2 on a single settled commit therefore stays green under `drop id from the identity check`; W2 should assert the parsed detail preserves `id === fixture.id` (e.g., via hook return or a mutant renaming `id` in the unwrap) and leave the loading-identity mutant to L2.
3. **D1 (`render the header lines` mutant & missing context/fallback checks):** In Go's `unifiedDiff` (`file_commit.go:1127`), `--- a\n+++ b\n` always precedes the first `@@` hunk. In `parse-wiki-diff.ts:10, 21-24, 37-39`, `currentHunk` is `null` before `@@`, so deleting the `---`/`+++` skip at `:21-24` still drops file headers and keeps D1 green (INFERRED). Meanwhile, D1 feeds context lines in the input but omits asserting "no context rows" (so dropping `.filter(added || removed)` at `parse-wiki-diff.ts:52` stays green) (INFERRED). Finally, "The editor falls back from `comments` to `title`" is actually `WikiVersionDiffPanel`'s heading (`wiki-detail-editor-panel.tsx:77`), needs an explicit `comments: ''` case, and has no named mutant.
**EVIDENCE:**
- [c46_web_design_draft_r2.md:179-187](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L179-L187), [c46_web_design_draft_r2.md:230-232](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L230-L232)
- [base/version-history-sheet.tsx:35-82](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/version-history-sheet.tsx#L35-L82)
- [wiki-detail-content-basic.tsx:66-70](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/wiki-detail-content-basic.tsx#L66-L70)
- [file_commit.go:1126-1138](file:///home/jo/rf/ragflow_go-wp17/internal/service/file/file_commit.go#L1126-L1138)
- [base/parse-wiki-diff.ts:10-40](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/utils/parse-wiki-diff.ts#L10-L40), [base/parse-wiki-diff.ts:49-53](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/utils/parse-wiki-diff.ts#L49-L53)
- [base/wiki-detail-editor-panel.tsx:75-78](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/wiki-detail-editor-panel.tsx#L75-L78)
**SCOPE:** Draft item 6 — W1, W2, and D1 text & mutants.

---

**UNIT:** Draft item 6 — M1 & N1 (Harness & button-target precision)
**VERDICT:** APPROVE WITH CHANGES
**SEVERITY:** Low
**REASON:**
1. **M1 Cancel ambiguity:** There are two Cancel buttons: `WikiCommitModal`'s Cancel (`wiki-commit-modal.tsx:29, 34`) only closes the modal without reverting edits, whereas `WikiDetailToolbar`'s Cancel (`wiki-detail-toolbar.tsx:44-46` → `handleCancelEdit`) reverts the edits (INFERRED). Naming the toolbar Cancel explicitly avoids implementer confusion.
2. **N1 stateful parent harness:** Because the lab component resets version view when the `selectedArtifact` prop changes (not inside `handleMarkdownLinkClick`/`handleBack`), rendering the lab component in N1 with a stateless `onSelectArtifact = jest.fn()` will never update `selectedArtifact` and never exit version view (INFERRED). N1 should specify a stateful parent harness (or `LlmWikiView`) wiring `onSelectArtifact` back into `selectedArtifact`.
**EVIDENCE:**
- [c46_web_design_draft_r2.md:233-234](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L233-L234), [c46_web_design_draft_r2.md:237-239](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L237-L239)
- [base/wiki-commit-modal.tsx:27-35](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/wiki-commit-modal.tsx#L27-L35)
- [base/wiki-detail-toolbar.tsx:40-47](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/wiki-detail-toolbar.tsx#L40-L47)
- [base/use-wiki-detail-content.ts:122-136](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/hooks/use-wiki-detail-content.ts#L122-L136)
**SCOPE:** Draft item 6 — M1 and N1 wording only.

---

**UNIT:** Draft item 1 — "Recorded deviation" & "Base defect" verification (Questions 3 & 4a)
**VERDICT:** APPROVE WITH CHANGES
**SEVERITY:** Low
**REASON:**
1. **Recorded deviation (Q3) — TRUE:** Base `useCompilationArtifact` unconditionally calls `clearVersion()` inside `handleSelectArtifact` (`base/use-compilation-artifact.ts:11-17`). In the tree, `LlmWikiView` owns `selectedArtifact` and `handleSelectArtifact` via `useCompilationArtifact()` (`llm-wiki-view.tsx:28-29, 75-79`, `use-compilation-artifact.ts:5-11`). On re-selecting the open page:
   - **Contents list** (`wiki-artifact-list.tsx:27-33`, `wiki-list-item.tsx:40-42`) passes the **same** `item` object reference into `setSelectedArtifact`, so React bails out before `WikiDetailContent` even re-renders — confirming the lab component cannot observe it without editing tag files (INFERRED).
   - **Graph tab** (`wiki-graph-panel.tsx:15-19, 71, 108-109`, `artifact-force-graph/index.tsx:116`) passes a **new** object literal via `mapNodeToValue`, which R3's `(slug, page_type)` identity reset also keeps in version view (INFERRED).
   - Minor line-ref precision: draft `:32` cites `use-wiki-detail-content.ts:119-123` (`:119` is `updateCurrentTitle`; `push` + `onSelectArtifact` are `:122-123`) and `:28` cites `use-compilation-artifact.ts:11-16` (closes at `:17`).
2. **Base defect (Q4a) — TRUE:** Verified at `base/use-wiki-detail-content.ts:63` (slug-only nav reset, deps `:76`), `:101-103` (`editorKey` omits `page_type`), `:95` (`displayedArtifact.page_type`), `:159` (`useCommitArtifact` `pageType`), and `:107` (link-click guard compares both). Two additional slug-only identity checks exist in the same file for title sync (`:52` and `:116`), which the port should also widen to `(slug, page_type)` so a same-slug different-`page_type` `pageData` cannot overwrite `currentEntry.title` (INFERRED).
**EVIDENCE:**
- [c46_web_design_draft_r2.md:21-33](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L21-L33)
- [base/use-compilation-artifact.ts:11-17](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/hooks/use-compilation-artifact.ts#L11-L17)
- [base/use-wiki-detail-content.ts:50-55](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/hooks/use-wiki-detail-content.ts#L50-L55), [base/use-wiki-detail-content.ts:61-78](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/hooks/use-wiki-detail-content.ts#L61-L78), [base/use-wiki-detail-content.ts:91-136](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/hooks/use-wiki-detail-content.ts#L91-L136), [base/use-wiki-detail-content.ts:156-162](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/base/web/src/pages/dataset/compilation/hooks/use-wiki-detail-content.ts#L156-L162)
- [llm-wiki-view.tsx:28-29](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/llm-wiki-view.tsx#L28-L29), [llm-wiki-view.tsx:65-79](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/llm-wiki-view.tsx#L65-L79)
- [use-compilation-artifact.ts:4-11](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/hooks/use-compilation-artifact.ts#L4-L11)
- [wiki-artifact-list.tsx:27-33](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/wiki-left-panel/wiki-artifact-list.tsx#L27-L33), [wiki-list-item.tsx:40-42](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/wiki-left-panel/wiki-list-item.tsx#L40-L42)
- [wiki-graph-panel.tsx:15-19](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/wiki-left-panel/wiki-graph-panel.tsx#L15-L19), [wiki-graph-panel.tsx:71](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/wiki-left-panel/wiki-graph-panel.tsx#L71), [wiki-graph-panel.tsx:108-109](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/compilation/wiki-left-panel/wiki-graph-panel.tsx#L108-L109), [artifact-force-graph/index.tsx:114-119](file:///home/jo/rf/ragflow_go-wp17/web/src/components/artifact-force-graph/index.tsx#L114-L119)
**SCOPE:** Draft item 1 — include `:52` and `:116` title-sync checks in the `(slug, page_type)` list and tighten the two minor line refs (`:122-123`, `:11-17`).

---

**UNIT:** Draft item 4 — "Error state and retry" vs `web/src/utils/next-request.ts` (Question 4b)
**VERDICT:** APPROVE WITH CHANGES
**SEVERITY:** Low
**REASON:** No blocking conflict with `next-request.ts` (`retry: false` plus inline error rendering works cleanly), but three details differ from item 4's unqualified phrasing:
1. **`401` and `100` branches:** `next-request.ts:149-159` guards `code === 401` (returned by `GetUser` at `internal/handler/common.go:100`) with module-level `isRedirecting`, so 401 toasts **once** and redirects to login rather than toasting three times; `code === 100` (`:147-148`) uses `message.error` rather than `notification.error` (`:160-167`).
2. **Dual toast + inline error:** Because item 4 does not set `skipGlobalErrorNotification: true` (`next-request.ts:145-146, 160`), non-zero answers produce both one global toast (expected by E3) and the inline error state (INFERRED).
3. **Empty-`message` fallback:** On E1/E2 case 3 (body with no `code` and possibly no `message`) or HTTP errors rejected by `next-request.ts:194`, displaying only `data.message` with "no new locale key" can render an empty inline error unless the hook falls back to `error.message` or an existing locale key (e.g. `message.requestError`) (INFERRED).
**EVIDENCE:**
- [c46_web_design_draft_r2.md:165-169](file:///tmp/claude-1000/s/680791620345/scratchpad/neon/c46_web_design_draft_r2.md#L165-L169)
- [next-request.ts:94](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/next-request.ts#L94), [next-request.ts:145-170](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/next-request.ts#L145-L170), [next-request.ts:191-195](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/next-request.ts#L191-L195)
- [response-private.ts:14-17](file:///home/jo/rf/ragflow_go-wp17/web/src/ee-stub/utils/response-private.ts#L14-L17)
- [common.go:97-108](file:///home/jo/rf/ragflow_go-wp17/internal/handler/common.go#L97-L108)
**SCOPE:** Draft item 4 — note the 401 single-toast/redirect exception and specify a non-empty fallback (existing locale key or `error.message`) when `data?.message` is absent.


## Lead verification (2026-12-08)

The run: 458 s, 69 tool calls, 1 tool error, 0 `search_web` and 0 denials. The worktree was unchanged
(`99d12454f`, 3607 status lines).

Spot-checked, and every one holds:
- the base panel passes `readOnly={isVersionView || !canEdit}` (`:56`);
- the toolbar's `isDirty && canEdit` branch drops the sheet (`:37`);
- the base list query uses `gcTime: 0`;
- the tag's `getArtifactPage` and `updateArtifactPage` go through legacy `@/utils/request`;
- the `request.defaults.adapter` precedent exists;
- the title-sync checks are slug-only (`:55`, `:116`);
- the header-skip mutant is equivalent: Go writes `--- a\n+++ b\n` before the first `@@`, and `parse-wiki-diff`
  pushes lines only inside a hunk.

Resolution: E1-E2, the item-4 constraints and the line refs are CLOSED. W, V, R/L and the uncovered behaviours are
PARTLY closed, and every remaining hole is test mechanics, not design. Since the cap is closed, all of them were
folded into draft item 7 as binding implementer constraints. No design ruling changed. The recorded deviation and
the base defect were both confirmed TRUE. The deviation's evidence was extended: list re-select passes the same
object, and graph re-select passes a new object with the same identity.

Quality: 7/7 finding blocks valid, with no false claims found in the spot-checks. Its unique finds are test-harness
traps that would have produced pins unable to fail: stale data under a real `QueryClient`, the `retry: false`
helper, the gcTime/unmount combination, and the `readOnly` redundancy.
