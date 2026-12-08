# C46 web (D1 wiki history): seating design, DRAFT (lead, 2026-12-08)

Status: **design review closed** (cap of two rounds). Neon r1 APPROVE WITH CHANGES (`../../review_c46_design_neon_r1.md`),
fixes applied. Neon r2 APPROVE WITH CHANGES (`../../review_c46_design_neon_r2.md`); its test-mechanics holes are binding
implementer constraints in item 7. No open design rulings. Next: brief an implementer from items 1-7. The implementer hold is lifted (round 2d gated, snapshot `u3-l7r2d`, Neon r2
SHIP). Line refs hold on tree `99d12454f`: `git diff --stat 2e9e2e0ae 99d12454f` over every path cited here is empty
(2d touched three test files only).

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
   - **Base defect the port fixes (Neon r1, lead-verified).** At `753c8f94e^`, `use-wiki-detail-content.ts:63` resets
     the nav stack only when `currentEntry?.slug !== selectedArtifact.slug`, and `editorKey` (`:101-103`) omits
     `page_type`. A change of `page_type` alone (same slug) therefore keeps `currentEntry.pageType`, and with it the
     save target (`:95`, `:159`), on the old page. The port compares and keys on `(slug, page_type)` everywhere it
     compares identity: the reset effect, `editorKey`, the version reset, and the two title-sync checks (`:52`, `:116`;
     Neon r2). The link-click guard (`:107`) already
     compares both.
   - **Recorded deviation (lead, 2026-12-08).** The base clears the version on every select
     (`use-compilation-artifact.ts:11-17`, `handleSelectArtifact`), including a re-select of the page already open.
     The seam passes only the `selectedArtifact` prop into the lab component, and the tag's `llm-wiki-view.tsx` owns
     the select handler. So the lab component sees identity changes, not select calls, and a re-select of the open
     page keeps the version view. Wiki-link clicks and Back go through `onSelectArtifact` with a different identity
     (`use-wiki-detail-content.ts:122-123`, `:128-136`) and still clear it. Accepted: changing this would need a
     second tag-file edit in `llm-wiki-view.tsx`. Pin R3 holds the accepted behaviour.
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
   - **`WikiPageCommitDetail` matches (lead read, 2026-12-08).** The tree's struct (`:149-163`) has the same 13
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
       exception is code 401, which redirects to login. Its consumers check `code` themselves (`hooks/use-dataset-generate.ts:108-117`, after `registerNextServer` → `getDatasetCompilationStatus`,
       `services/knowledge-service.ts:411-422`).
     - The port does the same, written as a success condition: only `code === 0` is success. Any other answer
       raises a query error and never renders an empty list or a `null` detail. Pin cells below.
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
     - **Lead ruling (2026-12-08, advisor consulted): not carried.** The earlier lean (carry) rested on reading the
       caller-less stub as a missing call site. It is not:
       - `753c8f94e` moved the whole commit stack to enterprise: `internal/handler/file_commit.go` (−722),
         `internal/service/file/file_commit{,_page}.go`, and the routes in `router.go`. At the tag
         (`git ls-tree 43ee1ef65 internal/handler/`) there is no commit handler, so upstream's CE also has
         `wikiPageSourceReadable` with no caller. Its caller is enterprise code.
       - The tree's handler is HEAD's fork code, kept by U2 (`git diff --quiet 72032afa8 -- internal/handler/file_commit.go
         internal/handler/file_commit_test.go` holds). Upstream's CE has no copy of the file, so "keep upstream's seam"
         buys nothing at a later merge.
       - This tree builds only `!ee`, where the stub returns `true`. The check could never deny in any build of this
         tree. That is the same rule as ruling (b): do not port a half that nothing in the tree exercises.
       - HEAD already served these routes without the check, so C46 adds no new exposure.
       - U14 L-section: "`0976cf30e` source-read hook not carried; `wikiPageSourceReadable` stub left tag-identical and
         unreferenced". Also note for U14, as U2's concern rather than C46's: the kept CE handler may collide with the
         enterprise repository's own commit handler in an `ee` build (unverified here; the `ee` build is not this
         tree's).
   - **The other HEAD↔base handler deltas (lead read, 2026-12-08).** `git log 72032afa8..753c8f94e^` over
     `internal/handler/file_commit.go` and `internal/service/file/file_commit{,_page}.go` lists nine commits. Besides
     `b305b6561` and `0976cf30e`, here is what the base web relies on from each:
     - `085dc5e88`: "Commit not found" errors append `: <err>`. Message text only; the base web shows the message and
       relies on nothing else.
     - `577036536`: `desc` is read case-insensitively. The slug list path does not read `desc`, and the base web does
       not send it. Nothing.
     - `5cc37f896`, `871411831`: operation-log hooks on `CreateCommit`. Not a wiki read path. Nothing.
     - `a4b05638c`: the folder-access check uses an owner/tenant comparison instead of HEAD's `CheckResource`. Both
       authorize the dataset folder before either route body runs (tree: `folderAccessible` at `:266` in
       `ListCommits` and `:374` in `GetCommit`), and the base web relies only on the result.
       Nothing.
     - `bd1ea9daf`: `CreateCommit` takes a caller db handle. Internal. Nothing.
     - `4572889e8` (dataset versioning): no wire change on the two read routes that the base web reads. Nothing.
     - The reverse direction (`753c8f94e^..72032afa8`) holds the fork's RC-153/158/193 commit-guard fixes, all on the
       write path (`CreateCommit`). The read routes are unchanged by them.
   - **Request side (tree):** `GET /api/v1/datasets/:dataset_id/commits` (`router.go:525`) and
     `GET /api/v1/datasets/:dataset_id/commits/:commit_id` (`:527`), behind `CommitFolderResolver`. The base service
     sends `slug=<page_type>/<slug>` (prefixed unless it already is), and no `page_type`, `page`, `page_size` or
     `desc`. The handler splits the prefix at the first `/` when `page_type` is absent
     (`handler/file_commit.go:291-304`), and `ParsePagination` supplies the defaults. The port keeps this request
     shape.
   - Pin the list and detail shape from a Go-side fixture (the Q-6/Q-11 method).
4. **Re-added code goes in lab-named modules**, not tag files: hooks (old `use-knowledge-request.ts` −67), the
   `IWikiCommit`/`IWikiCommitDetail`/`IWikiCommitListResponse` types (old `dataset.ts` −25), services
   `listWikiCommits`/`getWikiCommit` (old `knowledge-service.ts` −16, legacy `request`), and the two endpoints (old
   `api.ts` −4). Use the tag's hook → service → `next-request` layering (`registerNextServer`, see
   `knowledge-service.ts:411-422`) and a query-key factory modelled on `ArtifactKeys` (`use-knowledge-request.ts:457`).
   The lab component may keep importing `useArtifactPermissions` via `@/ee`: the stub's `canEdit: !isVersionView`
   is the wanted behaviour. Save already carries `comments` (`IUpdateArtifactPageRequestBody`,
   `interfaces/request/knowledge.ts:65`; Go `dataset_artifact.go:269`).
   Implementation constraints (Neon r1, lead-verified):
   - **GET services pass `useAxiosNativeConfig = true`.** `registerNextServer` (`utils/register-server.ts:87-88`)
     otherwise wraps the argument as `{ data: config }`, so a GET would send no `slug` query param and the handler
     would fall through to the workspace list. The tag does the same at `knowledge-service.ts:418-422`.
   - **The key factory defines its own prefixes.** `753c8f94e` deleted `KnowledgeApiAction.FetchWikiCommits` and
     `FetchWikiCommit`, and the tag file is not touched (name-status gate).
   - **The lab save path invalidates the lab commits key.** The tag's `useUpdateArtifactPage`
     (`use-knowledge-request.ts:656-694`) invalidates only the artifact detail key and takes no `onSuccess`, and the
     base `useCommitArtifact` does not invalidate commits either. So the lab `useCommitArtifact` invalidates the
     commits list key after a save answered with `code === 0`, and only then.
   - **Error state and retry.** Both queries set `retry: false`. The app's `QueryClient` defaults to `retry: 2`
     (`app.tsx:73-79`), and `next-request` toasts every non-zero-`code` answer, so one denial would toast three
     times. When a query errors, the history sheet and the version view each render an error state that shows the
     answer's `message` in place of the list or the editor content. No new locale key (name-status gate). The base
     hooks return neither `isError` nor `error`; the lab hooks return both.
5. **Files that go dead:** `wiki-detail-content-basic.tsx` and the ee-stub re-export become unreferenced in the lab
   bundle. Lean: keep both byte-identical (upstream-owned); record the ruling.
6. **Pin table before the brief** (no tests at HEAD). One cell each; each cell names its mutant. Revised after Neon
   r1 (every hole it named was lead-checked against the base files and the tree).
   - **Common harness rule.** Web pins mock at the transport boundary: the `request` instance used by
     `next-request`, answering HTTP 200 with a resolved body. They never mock the lab services or hooks, so
     `registerNextServer`, the `useAxiosNativeConfig` flag and the `{ data: body }` unwrapping run in every pin. Every
     view pin renders the lab component with a real `QueryClient`.
   - **Wire (Go-side fixture, the Q-6/Q-11 method):**
     - W1, list: a Go handler test answers the slug list route from a fixture in which every field is populated and
       distinct (`id`, `title`, `comments`, `user_nickname`, `create_time`). It writes the golden body
       (`{code, message, data: {total, page, page_size, commits}}`). The web pin serves that golden body and asserts
       each rendered field and the total. Mutants: rename `commits` in the unwrap; drop `comments` from the item; drop
       the date formatting input.
     - W2, detail: the same for `GetCommit`'s page-detail branch, with `title` ≠ `comments` and a real unified diff
       with an `@@` hunk produced by the service's diff writer. The pin asserts the 4 rendered fields
       (`content_after`, the diff rows, `title`, `comments`) and that the view keys on the detail `id` (L2 relies on
       it). Mutants: drop each rendered field in turn; drop `id` from the identity check.
     - W3, request: the list call is `GET /api/v1/datasets/<id>/commits` with exactly one query param,
       `slug=<page_type>/<slug>`. The detail call is `GET /api/v1/datasets/<id>/commits/<commit_id>`. Cases: a bare
       slug, an already-prefixed slug (no double prefix), and a slug with a nested `/`. Mutants: drop the prefix;
       drop the `startsWith` dedupe; omit `useAxiosNativeConfig = true` (the param moves into the body); a wrong
       detail path.
   - **Envelope (item 3; success is `code === 0` only):**
     - E1, list: three answers, each HTTP 200. A non-zero `code` with no `data` (`RespondError`'s shape,
       `common/response.go:56-58`). A non-zero `code` that carries a `data` list. A body with no `code`. Each one
       renders the sheet's error state with the `message`, never an empty history.
     - E2, detail: the same three answers on the detail call. Each renders the version view's error state, never an
       empty editor.
     - E3: one non-zero answer leads to exactly one request (no retry), so `next-request` shows one toast.
     - Mutants: unwrap with `data?.data` and no code check; `if (!data?.data) throw`; `if (data?.code && data.code !==
       0) throw`; drop `retry: false`.
   - **View:**
     - V1: a fixture commit that carries a synthetic `version: 3` renders no version number. Mutant: re-add
       `b305b6561`'s version span to the item.
     - V2: in the version view the editor is read-only and the toolbar hides edit and save; in the live view both
       are editable (control). Mutants: hard-code `readOnly`; stop passing `isVersionView` to
       `useArtifactPermissions`.
     - V3: save goes through the toolbar and `WikiCommitModal`, sends the typed `comments`, and refetches a mounted
       commits list query. A save answered with a non-zero `code` does not invalidate the list and keeps the modal
       open with the edits. Mutants: invalidate a different key tuple; invalidate unconditionally; send
       `comments: ''`.
     - V4: the call site renders the lab component. With `topics.length > 0` and a selected artifact, the
       version-history trigger (a history-only element) is present. Mutant: revert `llm-wiki-view.tsx:22` to the
       ee-stub import.
   - **Version reset (item 1).** Each cell first asserts that the version view is active.
     - R1: a change of slug alone returns to the live view.
     - R2: a change of `page_type` alone returns to the live view, and the next save targets the new `page_type`.
     - R3, control: a new `selectedArtifact` object with the same `(slug, page_type)` keeps the version view.
     - Mutants: depend on the object reference; compare slug only (the base defect in item 1); drop `page_type` from
       `editorKey`.
   - **Loading guard (item 2, `9076d0b87`).** Each pin supplies the previous page's data or commit detail while
     `loading` is true, because TanStack Query returns `undefined` on a new uncached key and that would hide the
     difference.
     - L1: an artifact switch shows the skeleton and `aria-busy`. The previous title, content, reference documents
       and toolbar actions are not shown.
     - L2: a version switch does the same for the previous commit's content, diff panel and version header badge.
     - L3, control: a background refetch of the same page or commit (after a save) shows no skeleton.
     - Mutants: `isPageLoading = loading`; `loading && !pageData`; the same two for the commit.
   - **Behaviour the base carries (no cell existed):**
     - D1, diff parse: a unified diff with `---`/`+++` headers, an `@@` hunk and context lines renders the added and
       removed rows, and no header rows. An empty diff renders `noDiffAvailable`. The editor falls back from
       `comments` to `title`. Mutants: render the header lines; drop the empty-diff branch.
     - M1, commit modal: empty `comments` blocks submit (`versionContentRequired`), and Cancel reverts the edits.
       Mutants: drop the required rule; drop the revert.
     - S1, lazy sheet: no `/commits` request before the sheet opens, and selecting a commit closes the sheet.
       Mutant: drop the `isVersionHistoryOpen` gate.
     - N1, navigation: a wiki-link click and Back from the version view return to the live view of the target page,
       through the real handlers. Mutants: the link handler pushes without calling `onSelectArtifact`; Back calls
       `goBack` without `onSelectArtifact`.
   - **Gates (mechanical, not pins):**
     - the ee-stub gate line above;
     - name-status: `git diff --name-status 99d12454f <C46 tree>` shows only new lab-named files (web modules,
       tests), `web/src/pages/dataset/compilation/llm-wiki-view.tsx`, and the Go wire-fixture test file.
   - **Locales (closed, no cell):** `753c8f94e` touched no locale file. The 14 keys the deleted files use (`common.back`,
     `common.cancel`, `common.confirm`, and 11 `knowledgeCompilation.*` keys) are present in the tree's `en.ts`
     (`knowledgeCompilation` block at `:2905`).

7. **Binding implementer constraints from Neon r2** (`../../review_c46_design_neon_r2.md`, lead-verified; the
   review cap is closed, so these bind the brief instead of a third round). Where one conflicts with a cell in item
   6, this item wins.
   - **Harness.** Stub the real axios instance with `request.defaults.adapter`, so the `next-request` interceptors
     run (precedent: `services/__tests__/fork-dataset-service.test.ts:17-26`). Never `jest.mock` the `next-request`
     module. The tag's page fetch and save (`getArtifactPage`, `updateArtifactPage`, `knowledge-service.ts:608-612`,
     `:634-639`) use legacy `@/utils/request`, so view pins stub that transport too.
   - **L1/L2 stale data under a real `QueryClient`.** Seed the destination key with the previous data
     (`queryClient.setQueryData(nextKey, prev)`) and hold the fetch pending, so `loading` is true while stale data is
     present. Without that, the mutants `loading && !pageData` and `commitLoading && !commitDetail` cannot fail.
   - **L3.** Trigger the commit-detail refetch with `queryClient.refetchQueries` on the same key while the answer is
     pending. A save never refetches a commit detail.
   - **E3.** Build the `QueryClient` as the app does (`retry: 2`) with `retryDelay: 0`. A test helper with
     `retry: false` makes the mutant invisible. Cover both the list and the detail query. Use a non-401 business code
     (401 redirects once through `isRedirecting`, `next-request.ts:149-159`).
   - **Error text.** Show `message` when present. Otherwise fall back to the error's `message`, or to an existing
     locale key. Never render an empty error state. A 401 is excepted: it redirects.
   - **V2.** The base panel passes `readOnly={isVersionView || !canEdit}` (`wiki-detail-editor-panel.tsx:56`), so the
     mutant "stop passing `isVersionView`" is invisible there. Port `readOnly={!canEdit}` (the tag's basic page does
     the same, `wiki-detail-content-basic.tsx:265`), or assert `canEdit` directly. The live-view control makes an
     edit first: the toolbar shows Cancel and Commit only when `isDirty && canEdit` (`wiki-detail-toolbar.tsx:37`).
   - **V3.** Mount a sibling commits-list observer on the same `QueryClient`. The toolbar unmounts the sheet while
     the page is dirty, and the base list query uses `gcTime: 0`, so re-opening the sheet refetches whatever key was
     invalidated.
   - **R2, live subcase.** Make an edit on `(slug, A)`, then switch to `(slug, B)` with identical content. The edit is
     discarded and `isDirty` resets. This kills "drop `page_type` from `editorKey`"; a cell that starts in the
     version view cannot.
   - **W1.** Assert `total` through the hook's return value; the sheet does not render it. Mutant: drop `total`.
   - **W2.** Assert that the unwrapped detail keeps `id`. Mutant: rename `id` in the unwrap. The loading-identity
     mutant belongs to L2 alone.
   - **D1.** Assert no context rows (mutant: drop the added/removed filter, `parse-wiki-diff.ts:52`). The header-skip
     mutant is equivalent for Go diffs (headers precede the first `@@`), so it is dropped. The `comments`→`title`
     fallback is the diff-panel heading (`wiki-detail-editor-panel.tsx:77`): add a `comments: ''` case, with the
     mutant "drop the fallback".
   - **M1.** Cancel means the toolbar's Cancel (`handleCancelEdit`). The modal's Cancel only closes the modal.
   - **N1.** Use a stateful parent, or the real `LlmWikiView`, that feeds `onSelectArtifact` back into
     `selectedArtifact`.

## Evidence
- The deleted web files are listed by `git show --stat 753c8f94e -- web` (21 files, −1117/+259). The old
  `wiki-detail-content.tsx` composes `useWikiDetailContent`, `WikiDetailHeader`/`Toolbar`/`EditorPanel` and
  `WikiCommitModal`.
- Go routes in the tree: `ListCommits` `internal/handler/file_commit.go:253` (slug filter `:291-304`), `GetCommit`
  `:360`.
