# C46 diff review, Neon round 2 of 2 (2026-12-08), with lead verification

- Scope: the round-3 fix diff `git diff adcfc2d9d ddc7d3a6d`: 3 files (`wiki-history-detail-content.tsx`,
  `hooks/use-commit-artifact.ts` and the detail-content test). Snapshot `refs/wp17/u3-c46c` = `25d86a3b0`.
- Brief: `inputs/u3/c46_diff_r2/brief_diff_r2.md`. The allowlist is round 1's (`inputs/u3/c46_diff_r1/settings.json`).
- Questions: (1) do F2, F4 and RC-576 hold; (2) holes in the new and changed pins; (3) the status of round-1's F1-F4.
- Run: same setup as round 1.
  - 371 s, 35 tool calls, 0 denials.
  - One `search_web` call. Its query was generic React documentation ("React 18 useEffect passive effects flush
    before next discrete event microtask useLayoutEffect"), with no repository identifiers, so it complies.
  - Worktree tree `ddc7d3a6d` and `git status --short` were identical before and after.

## Verdict: SHIP (Neon)
Round-1 items: F1 (RC-576) is resolved. F2 is resolved (Q-1's editor-text lag is accepted). F3 is open and accepted by
the lead. F4 is resolved.

## Lead verification

| # | Neon claim (all Low, test-only, gaps in this round's pins) | Lead verdict | Evidence (lead read) |
|---|---|---|---|
| N1 | F2a-c each change two reset keys at once; the single-key pins R1 (slug), R2 (`page_type`) and R3/R3e (counter) assert only the settled DOM, with no `Profiler`. So a hybrid mutant that moves one key back into a `useEffect` reopens the one-commit window for that key alone and survives | **VALID by reading** (mutant not run) | `wiki-history-detail-content.test.tsx:694-735` (R1/R2 end with `waitForLivePage`/`expectLiveView`); the `Profiler` is only in the L1/F2 harness (`:334`) |
| N2 | No pin checks that a save made after a page switch closes the modal and clears dirty. V3 never switches, RS1 never saves on B, and R2 saves on B but asserts only the request. A mutant whose ref is cleared, not refreshed, on a page change survives | **VALID by reading** (mutant not run) | R2 ends at `expectOneSave` (`:731-734`) |
| N3 | The F4 fake has one document and ignores unknown ids, so a truncating, superset or default-fallback ids mutant survives | **VALID by reading** (mutants not run) | `KnownDocuments` holds `doc-1` only, and L1 uses that one id |

Neon's "sound" list covers the production code. It found no render loop, no missed reset case, and no StrictMode or
discarded-render hazard in F2; no ref lag across the `await`, and nothing stranded by the skipped `onSuccess`, in
RC-576. That matches the lead's own reading of the diff (`report_c46.md` "Round 3").

## End of the review cap: remaining risk
- **Production code:** no open finding. The F3 toast and the A→B→A residual under RC-576 are accepted and recorded.
- **Remaining risk:** N1-N3 are pin gaps added in this round, not production regressions. The code they guard is
  correct as read and as gated. The risk is that a later edit to those three spots goes undetected.
- **Binding on the next step:** a test-only unit closes N1-N3 before the U3 diff review starts, so that review's first
  round covers the new pins. U3 DONE must state "N1-N3 closed" or "N1-N3 waived by the operator". The unit covers:
  - N1: profiled single-key cases, one per key;
  - N2: R2 asserts that the dialog closes and Commit/Cancel go away after B's save;
  - N3: two documents, an exact `ids` assertion, and no `/documents` read for a page without `source_doc_ids`;
  - each with its mutant run red.
  No third review round on C46. The operator may instead choose to merge with these gaps recorded.

## Neon's review (verbatim except link prefixes: worktree paths are relative, `scratchpad:` = the run's scratchpad)

**VERDICT: SHIP**

---

### Resolution of round-1 items (F1–F4)

| # | Status | Evidence |
|---|---|---|
| **F1** | **Resolved** *(per lead-scoped RC-576 fix; A→B→A residual accepted in Round 3; non-pointer `isOpen`/`form` reset on page switch remains out of scope)* | [use-commit-artifact.ts:30-33,70-79](web/src/pages/dataset/compilation/wiki-history/hooks/use-commit-artifact.ts#L30-L79) tracks `(pageType, slug)` in `shownPage` via no-deps `useLayoutEffect` and gates `onSuccess?.()` and `setIsOpen(false)` while keeping `invalidateWikiCommits(pageType, slug)` outside the guard. Pinned by `RS1` and strengthened `V3` in [wiki-history-detail-content.test.tsx:578-607,1055-1118](web/src/pages/dataset/compilation/wiki-history/__tests__/wiki-history-detail-content.test.tsx#L578-L607); `RS1m1`–`RS1m9` red in [c46c_mut_run_all.out:9-14](scratchpad:records/c46c_mut_run_all.out#L9-L14) and [c46c_mut_run_all2.out:1-3](scratchpad:records/c46c_mut_run_all2.out#L1-L3). |
| **F2** | **Resolved** *(Q-1 editor-text lag in F2c accepted as tag behaviour)* | [wiki-history-detail-content.tsx:35-51](web/src/pages/dataset/compilation/wiki-history/wiki-history-detail-content.tsx#L35-L51) replaces the post-commit `useEffect` with a render-time `versionPage` state check that calls `setVersionPage(...)` and `clearVersion()` before commit. Pinned by `F2a`–`F2c` ([wiki-history-detail-content.test.tsx:926-1053](web/src/pages/dataset/compilation/wiki-history/__tests__/wiki-history-detail-content.test.tsx#L926-L1053)); `F2m1`, `F2m2`, `Q3m2c`, `Q3m4c`, `RL3c`, `Rm2b4`, `Rm4c` red in [c46c_mut_run_all.out:1-7](scratchpad:records/c46c_mut_run_all.out#L1-L7). |
| **F3** | **Open (accepted by lead; no C46 action)** | [use-wiki-history-request.ts:48-58,83-89](web/src/hooks/use-wiki-history-request.ts#L48-L89) unchanged, per r1 ruling in [review_c46_diff_neon_r1.md:25](scratchpad:review_c46_diff_neon_r1.md#L25). |
| **F4** | **Resolved** *(per lead ruling; other Q-5 cells remain accepted)* | [wiki-history-detail-content.test.tsx:201,213-222](web/src/pages/dataset/compilation/wiki-history/__tests__/wiki-history-detail-content.test.tsx#L201-L222) filters `KnownDocuments` by `ids` / `ids[]` query params; `F4m1b` red in `L1` ([c46c_mut_run_all.out:8](scratchpad:records/c46c_mut_run_all.out#L8)). Q-5 wording corrected in [report_c46.md:154-157](scratchpad:report_c46.md#L154-L157). |

---

### New findings (Question 2 — pin holes)

#### Finding 1 — F2a–c never isolate a single reset key under the `Profiler`, so hybrid per-key `useEffect` mutants survive all 45 tests
- **UNIT:** `F2a`, `F2b`, `F2c` in `wiki-history-detail-content.test.tsx` — **regression of this round** (pin gap in newly added tests)
- **VERDICT:** SHIP
- **SEVERITY:** Low
- **REASON:**
  - **INFERRED:** In `F2a`, both `slug` and `leftPanelSelectCount` change (`topic/harbor-lights` → `topic/next-page` via `leftPanelSelect`). In `F2b` and `F2c`, both `slug` and `page_type` change (`topic/harbor-lights` ↔ `entity/pier-nine` via `mockLinkTarget`). The single-key pins (`R1` slug-only, `R2` `page_type`-only, `R3`/`R3e` `leftPanelSelectCount`-only) assert only the settled DOM without a `Profiler`.
  - **INFERRED:** Consequently, three concrete hybrid mutants of `wiki-history-detail-content.tsx:35-51` — each keeping two keys in the render-time `if` and moving the third key into `useEffect(() => { clearVersion(); }, [thirdKey, clearVersion])` — keep all 6 C46 suites green while reintroducing the 1-commit stale-version window (and orphaned `/commits` read with the sheet open) for:
    1. same-`page_type` wiki-link/Back navigation (`slug` moved to `useEffect`),
    2. same-`slug` `page_type` change (`page_type` moved to `useEffect`), or
    3. same-page left-panel re-select (`leftPanelSelectCount` moved to `useEffect`).
  - `c46c_mut_spec.py` tested moving all three keys into `useEffect` together (`F2m2`) or deleting a key entirely (`Q3m2c`, `Rm2b4`, `Rm4c`), which does not cover single-key `useEffect` regressions.
- **EVIDENCE:**
  - [wiki-history-detail-content.tsx:35-51](web/src/pages/dataset/compilation/wiki-history/wiki-history-detail-content.tsx#L35-L51)
  - [wiki-history-detail-content.test.tsx:48,694-735,982-1053](web/src/pages/dataset/compilation/wiki-history/__tests__/wiki-history-detail-content.test.tsx#L982-L1053)
  - [llm-wiki-view-reselect.test.tsx:218-258](web/src/pages/dataset/compilation/wiki-history/__tests__/llm-wiki-view-reselect.test.tsx#L218-L258)
  - [c46c_mut_spec.py:52-61,120-132](scratchpad:records/c46c_mut_spec.py#L52-L132)
- **SCOPE:** `web/src/pages/dataset/compilation/wiki-history/__tests__/wiki-history-detail-content.test.tsx` (profile a same-`page_type` wiki-link switch, a same-`slug` `page_type` switch, and a same-page `leftPanelSelect` re-select).

#### Finding 2 — RS1 + V3 never verify modal close or dirty clear on a save performed after a page switch
- **UNIT:** `RS1` and `V3` (and `R2`) in `wiki-history-detail-content.test.tsx` — **regression of this round** (pin gap in newly added/strengthened tests)
- **VERDICT:** SHIP
- **SEVERITY:** Low
- **REASON:**
  - **INFERRED:** Strengthened `V3` (`:600-606`) verifies modal close and dirty clear only on the initial page (`Harbor`) with no prior page switch. `RS1` (`:1055-1118`) verifies only that Page A's stale save leaves Page B's modal and dirty state intact; it never completes a save on Page B. `R2` (`:724-735`) switches from `topic/harbor-lights` to `entity/harbor-lights` and saves Page B, but stops at `expectOneSave` without asserting that Page B's dialog closes or its Commit/Cancel buttons disappear.
  - **INFERRED:** A realistic mutant of `use-commit-artifact.ts:31-33` that clears `shownPage.current` in a `[pageType, slug]` cleanup without writing the new page in setup — `useLayoutEffect(() => () => { shownPage.current = { pageType: '', slug: '' }; }, [pageType, slug])` (or a one-shot `switched` latch) — keeps `V3` green (never switches), keeps both `RS1` cases green (guard is false after switching A → B), and keeps `R2` green, while breaking modal close and dirty clear on every save after the first page switch. `c46c_mut_spec.py` tested `RS1m5` (`if (false)`) and `RS1m6` (empty `useLayoutEffect`), which fail on initial-page `V3` and `RS1` respectively.
- **EVIDENCE:**
  - [use-commit-artifact.ts:30-33,73-79](web/src/pages/dataset/compilation/wiki-history/hooks/use-commit-artifact.ts#L30-L79)
  - [wiki-history-detail-content.test.tsx:578-607,724-735,1055-1118](web/src/pages/dataset/compilation/wiki-history/__tests__/wiki-history-detail-content.test.tsx#L1055-L1118)
  - [c46c_mut_spec.py:138-186](scratchpad:records/c46c_mut_spec.py#L138-L186)
- **SCOPE:** `web/src/pages/dataset/compilation/wiki-history/__tests__/wiki-history-detail-content.test.tsx` (assert dialog close and Commit/Cancel removal in `R2`, or finish saving Page B in `RS1`).

#### Finding 3 — The F4 `/documents` fake and 1-doc L1 fixture allow truncated, superset, or default-fallback document ID lists to survive
- **UNIT:** `answerLegacy` (`/documents`) and `L1` in `wiki-history-detail-content.test.tsx` — **regression of this round** (narrow pin gap in updated fake)
- **VERDICT:** SHIP
- **SEVERITY:** Low
- **REASON:**
  - **INFERRED:** `KnownDocuments` has a single entry (`doc-1`), `L1` sets `pages['topic/harbor-lights'].docs = ['doc-1']`, and `answerLegacy` filters with `KnownDocuments.filter((doc) => ids.includes(doc.id))`, silently ignoring unknown IDs.
  - **INFERRED:** Three mutants of `use-wiki-detail-content.ts:194` survive all 45 tests while breaking `source_doc_ids` forwarding:
    1. `useFetchDocumentsByIds(pageData?.source_doc_ids?.slice(0, 1) ?? [])` (drops all source documents after the first),
    2. `useFetchDocumentsByIds([...(pageData?.source_doc_ids ?? []), 'stray-id'])` (sends unrequested extra IDs),
    3. `useFetchDocumentsByIds(pageData?.source_doc_ids ?? ['doc-1'])` (fetches `doc-1` when `source_doc_ids` is absent; no test asserts a doc-less loaded page omits reference documents or sends zero `/documents` requests).
  - `c46c_mut_spec.py` only tested replacing the single ID (`F4m1b`).
- **EVIDENCE:**
  - [wiki-history-detail-content.test.tsx:201,213-222,784-824](web/src/pages/dataset/compilation/wiki-history/__tests__/wiki-history-detail-content.test.tsx#L201-L222)
  - [use-wiki-detail-content.ts:194](web/src/pages/dataset/compilation/wiki-history/hooks/use-wiki-detail-content.ts#L194)
  - [c46c_mut_spec.py:133-136](scratchpad:records/c46c_mut_spec.py#L133-L136)
- **SCOPE:** `web/src/pages/dataset/compilation/wiki-history/__tests__/wiki-history-detail-content.test.tsx` (use 2 docs in `KnownDocuments`/`L1` and assert exact requested `ids`, plus no `/documents` request when `source_doc_ids` is empty).

---

### Impact checked

- Read the round-3 diff ([c46_fix_diff.diff](scratchpad:c46_fix_diff.diff)), round-1 review ([review_c46_diff_neon_r1.md](scratchpad:review_c46_diff_neon_r1.md)), round-3 report ([report_c46.md](scratchpad:report_c46.md)), mutant spec and run logs ([c46c_mut_spec.py](scratchpad:records/c46c_mut_spec.py), [c46c_mut_run_all.out](scratchpad:records/c46c_mut_run_all.out), [c46c_mut_run_all2.out](scratchpad:records/c46c_mut_run_all2.out), [c46c_progress.md](scratchpad:records/c46c_progress.md)).
- Traced full worktree sources at `ddc7d3a6d` across the call and state paths: [wiki-history-detail-content.tsx](web/src/pages/dataset/compilation/wiki-history/wiki-history-detail-content.tsx), [use-wiki-version.ts](web/src/pages/dataset/compilation/wiki-history/hooks/use-wiki-version.ts), [use-wiki-detail-content.ts](web/src/pages/dataset/compilation/wiki-history/hooks/use-wiki-detail-content.ts), [use-commit-artifact.ts](web/src/pages/dataset/compilation/wiki-history/hooks/use-commit-artifact.ts), [use-wiki-editor.ts](web/src/pages/dataset/compilation/hooks/use-wiki-editor.ts), [use-wiki-link-navigation.ts](web/src/pages/dataset/compilation/hooks/use-wiki-link-navigation.ts), [llm-wiki-view.tsx](web/src/pages/dataset/compilation/llm-wiki-view.tsx), [use-compilation-artifact.ts](web/src/pages/dataset/compilation/hooks/use-compilation-artifact.ts), [version-history-sheet.tsx](web/src/pages/dataset/compilation/wiki-history/version-history-sheet.tsx), [wiki-detail-header.tsx](web/src/pages/dataset/compilation/wiki-history/wiki-detail-header.tsx), [wiki-detail-toolbar.tsx](web/src/pages/dataset/compilation/wiki-history/wiki-detail-toolbar.tsx), [wiki-detail-editor-panel.tsx](web/src/pages/dataset/compilation/wiki-history/wiki-detail-editor-panel.tsx), [wiki-commit-modal.tsx](web/src/pages/dataset/compilation/wiki-history/wiki-commit-modal.tsx), [modal.tsx](web/src/components/ui/modal/modal.tsx), [use-artifact-permissions.ts](web/src/ee-stub/pages/dataset/compilation/use-artifact-permissions.ts), [use-knowledge-request.ts](web/src/hooks/use-knowledge-request.ts), [use-wiki-history-request.ts](web/src/hooks/use-wiki-history-request.ts), [use-document-request.ts](web/src/hooks/use-document-request.ts), [knowledge-service.ts](web/src/services/knowledge-service.ts), [request.ts](web/src/utils/request.ts), [wiki-history-detail-content.test.tsx](web/src/pages/dataset/compilation/wiki-history/__tests__/wiki-history-detail-content.test.tsx), and [llm-wiki-view-reselect.test.tsx](web/src/pages/dataset/compilation/wiki-history/__tests__/llm-wiki-view-reselect.test.tsx).

---

### Checked and found sound

- **F2 render-time reset ([wiki-history-detail-content.tsx:35-51](web/src/pages/dataset/compilation/wiki-history/wiki-history-detail-content.tsx#L35-L51), INFERRED):**
  - *No render loop:* `versionPage` copies primitive `slug`, `pageType`, and `selectCount`; both callers ([llm-wiki-view.tsx:33-37](web/src/pages/dataset/compilation/llm-wiki-view.tsx#L33-L37) and `StatefulParent`) pass finite integers (or omitted `undefined`), never `NaN`, so the restarted render immediately satisfies equality and exits the branch.
  - *Discarded first pass safety:* During the first render pass before React 18 restarts `WikiHistoryDetailContent`, `useWikiDetailContent` executes with the prior `selectedVersion` without render-time side effects (TanStack Query v5 fetches in effects, not render) and children (`WikiDetailHeader`, `VersionHistorySheet`, `WikiDetailEditorPanel`) are not reconciled or committed until the restarted pass completes with `selectedVersion === null`.
  - *All lifecycle and navigation cases:* First mount initializes `selectedVersion` to `null` and `versionPage` to initial props (no render-phase update); a `leftPanelSelectCount` change on the same page triggers the render-time reset before commit; wiki-link click (`push` + `onSelectArtifact`) and Back (`goBack` + `onSelectArtifact`) batch cleanly with the render-time reset; unmount/remount (`selectedArtifact && ...` in [llm-wiki-view.tsx:85](web/src/pages/dataset/compilation/llm-wiki-view.tsx#L85)) starts fresh with `selectedVersion === null`; detail error state (`commitError: isVersionView ? commitError : null` at [use-wiki-detail-content.ts:220](web/src/pages/dataset/compilation/wiki-history/hooks/use-wiki-detail-content.ts#L220)) also clears synchronously before commit.
  - *Picked version not cleared & StrictMode safe:* `selectVersion(v)` leaves `(slug, page_type, leftPanelSelectCount)` unchanged so the guard does not fire; a new `selectedArtifact` object with the same `(slug, page_type)` also matches `versionPage`. Both `setVersionPage({...})` and `clearVersion()` (`setSelectedVersion(null)` in [use-wiki-version.ts:20-22](web/src/pages/dataset/compilation/wiki-history/hooks/use-wiki-version.ts#L20-L22)) are pure idempotent value updates, so React 18 `<React.StrictMode>` double-render produces the same state and a single clean commit.
- **RC-576 ref guard ([use-commit-artifact.ts:30-33,70-79](web/src/pages/dataset/compilation/wiki-history/hooks/use-commit-artifact.ts#L30-L79), INFERRED):**
  - *`useLayoutEffect` vs `await` timing:* `useLayoutEffect` runs synchronously during the commit phase right after DOM mutation and before yielding to the microtask queue or paint, so no `await` continuation can observe a stale `shownPage.current` after a commit carrying new `(pageType, slug)` props. Discarded concurrent renders do not run `useLayoutEffect`, matching the page actually on screen.
  - *1-commit `currentEntry` lag on left-panel switch is harmless:* [use-wiki-detail-content.ts:189-190](web/src/pages/dataset/compilation/wiki-history/hooks/use-wiki-detail-content.ts#L189-L190) feeds `currentEntry?.pageType ?? selectedPageType` / `currentEntry?.slug ?? selectedArtifact.slug` into `useCommitArtifact`, and `currentEntry` resets in a passive `useEffect` (`:84-106`), so on a left-panel switch `shownPage.current` stays on Page A through Commit 1 until Commit 2 commits `reset(Page B)` (wiki-link and Back have zero lag because `push`/`goBack` batch with `onSelectArtifact`). Even if Page A's save resolved between Commit 1 and Commit 2, no Page B edits or Page B modal can exist yet: in React 18, passive effects from the discrete click flush before paint/next discrete input ([report_c46.md:209](scratchpad:report_c46.md#L209)), `useWikiEditor`'s `useEffect` resets `isDirty` in the same flush, and `Modal`'s backdrop already required dismissing Page A's modal before clicking the left panel.
  - *Skipping `onSuccess` cannot strand state:* In OSS ([use-artifact-permissions.ts:7](web/src/ee-stub/pages/dataset/compilation/use-artifact-permissions.ts#L7), [wiki-detail-toolbar.tsx:38-54](web/src/pages/dataset/compilation/wiki-history/wiki-detail-toolbar.tsx#L38-L54)), `canEdit` is `!isVersionView` and `VersionHistorySheet` unmounts while `isDirty`, so a save cannot begin with `isVersionView === true`. Even if an EE override allowed saving in version view, F2's render-time reset already clears `selectedVersion` on page switch, and skipping `onSelectVersion(null)` prevents a late save from clearing a version later selected on Page B. `useWikiEditor`'s `useEffect` already clears `isDirty` on page switch, and `isUpdating` (`useMutation.isPending`) settles independently of `onSuccess`. If `WikiHistoryDetailContent` unmounts while a save is in flight (`clearSelectedArtifact`), calling `onSuccess`/`setIsOpen(false)` is a silent React 18 no-op while `invalidateWikiCommits` still refreshes cache.
- **Pin assertion integrity ([wiki-history-detail-content.test.tsx:578-607,926-1118](web/src/pages/dataset/compilation/wiki-history/__tests__/wiki-history-detail-content.test.tsx#L926-L1118), INFERRED):**
  - No assertion in `F2a`–`F2c`, `RS1`, or strengthened `V3` is vacuous: `noVersionOn` requires `rendered: onPage.length > 0` (preventing empty-array false greens); `F2a` checks `historyReads` after `flush()`; `RS1` asserts both dialog visibility and Commit button presence (`hidden: true` needed for Radix `aria-hidden` background) plus Page A's `invalidateWikiCommits` refetch via `SiblingHistoryList`; `V3` keeps Page A's fixture content unchanged on refetch so `useWikiEditor` does not mask a missing `onSuccess` (`RS1m9` genuinely fails on Commit-button removal). Every mutant in [c46c_mut_spec.py](scratchpad:records/c46c_mut_spec.py) exercises a real assertion in its target pin.

