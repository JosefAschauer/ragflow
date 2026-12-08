# C46 web (D1 wiki history): implementer round 1 and lead gate (2026-12-08)

Brief: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/brief_c46.md`. Design: `c46_web_design_draft.md` items 1-7.
Implementer logs, the full per-unit record and the final pin table: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/c46/`
(`progress.md`, `mut/table.txt`, `mut/run_all.out`, `mut/run_round{2,3}.out`). Lead gate logs: `l7/c46_lead/`.

## Result of round 1
- Start tree `99d12454f` (checked before any edit). Staged tree **`60f338632`**, snapshot **`refs/wp17/u3-c46` =
  `6d3fa0737`** (parents `72032afa8`, `43ee1ef65`).
- Units:
  - Go wire fixture: `internal/handler/file_commit_wire_test.go`, `internal/service/file/file_commit_wire_diff_test.go`
    and `internal/handler/testdata/wiki_commit_wire/` (5 files). Regenerating the goldens is opt-in through
    `WIKI_COMMIT_WIRE_REGEN_DIR`.
  - Port: 18 new web modules under the brief's file map, plus one line in `llm-wiki-view.tsx`.
  - Pins: 5 suites, 38 tests.
  - Mutants: 61 web and 4 Go runs, all killed except Tm1/Tm2 (Q-1 below). Identity controls are green.
- Pins strengthened during the mutant unit, each re-run under a new id: S1 (sheet close; S1m2 survived on
  `0d91b73e`) and R2 (save-URL discrimination). Rm4 was added for R1. Between the two mutant trees only the test file
  changed (`git diff --stat 0d91b73e 60f33863`: 1 file, `wiki-history-detail-content.test.tsx`), so the round-1
  mutants ran against the staged production code.
- Lead spot-check of three mutant logs (`Rm2a2`, `E3m1`, `V2m2`): each red line is the pin's own assertion, not a
  load error.

## Lead gate (re-run on `60f338632`, logs `l7/c46_lead/`)
- `git diff --quiet 43ee1ef65 -- web/src/ee-stub` rc 0. `git diff --quiet 72032afa8 -- internal/handler/file_commit.go
  internal/handler/file_commit_test.go` rc 0. `git diff --quiet` rc 0. The status line shows only `.codegraph/` and
  `.serena/`.
- Name-status against `99d12454f`: 29 `A` rows (lab paths, their `__tests__`, the two Go tests, the testdata) and one
  `M`, `llm-wiki-view.tsx`, which changes one import line.
- Full jest: 15 failed suites, 32 failed tests, 2540 passed. The red set equals `web_known_red_tag_v110.txt` at
  suite›test level (`red_extra.txt` and `known_now_green.txt` are both empty, LC_ALL=C). The 5 C46 suites PASS.
- tsc: the lines not in HEAD ∪ tag are root A's 5, identical to `r2d_lead/tsc_new.txt`.
- Go: `TestWikiCommitWire_ListGolden`, `TestWikiCommitWire_DetailGolden` and
  `TestWikiCommitWireDiff_FixtureIsWriterOutput` PASS through `wp17run.sh`. The implementer's buildguard (20 PASS)
  and its four-tag compile logs are in `l7/c46/`. The lead did not re-run those two.

## Deviations from `753c8f94e^` the implementer reported (beyond the design's named changes)
1. **Legacy transport.** `@/utils/request` is umi-request over the global `fetch`, not axios, so the view pins stub
   `fetch` for the tag's page fetch and save. **Correction to design item 7:** "the axios adapter" for legacy
   `@/utils/request` reads "the global `fetch`". The `next-request` half stays as written
   (`request.defaults.adapter`).
2. **List type.** `IWikiCommitListResponse` is the Go wire shape `{total, page, page_size, commits}`. The base used
   `{total, items}` with an `items ?? commits` fallback, but Go never sends `items`. The service drops the unused
   `params` argument.
3. **Returns.** `use-wiki-detail-content` drops the unread `displayedPageType`/`displayedSlug` and adds `commitError`.
4. **Editor panel.**
   - The `displayedContent` prop is gone; it only fed the base spinner.
   - `Spin` becomes a local copy of `WikiPageSkeleton`, which the tag does not export.
   - It gains an error branch, and the diff panel is hidden while loading.
5. **Header.** It gains a `loading` prop with skeletons and overflow classes (the `web/AGENTS.md` Text Overflow rule).
6. **Extra files.**
   - `wiki-history-error-state.tsx` is shared by the sheet and the version view.
   - `useInvalidateWikiCommits` sits beside the key factory.
   - Two Go input fixtures.
7. **Test handles.**
   - `aria-label` on the history trigger and the export button, using existing keys.
   - `data-testid` values: `wiki-page-skeleton`, `wiki-version-badge`, `wiki-version-diff-panel`, `wiki-history-error`
     (with `role="alert"`).
   - `data-diff-type` on the diff rows.
8. **Kept verbatim from the base, although they break `web/AGENTS.md`:** the raw `<button>` in `version-history-item`,
   the hex diff colours, and the inline `onOk` and `handleClick`. Recorded for U14.
9. **Process.** The verbatim ports and some test patches went through the shell, not Write or Edit. The content was
   verified identical to the base where copied.

The pins also stub tag UI that is not under test: the Lexical `markdown-editor` (a textarea), ESM-only `resizable`,
`reference-document-list`, a `ResizeObserver` no-op, and for V4 `WikiLeftPanel`, `ViewModeNav` and
`use-dataset-generate`. The browser smoke covers the real editor (below).

## Lead rulings (2026-12-08, advisor consulted)
- **Q-1 (Tm1/Tm2, the title-sync checks compared on slug only: two mutants survived): reopened, not accepted.** The
  implementer's equivalence argument says `displayedArtifact.title` has no reader. It has one, the header fallback
  `{title ?? displayedArtifact?.title}` (`wiki-history/wiki-detail-header.tsx:60`). Round 2 re-examines the argument
  with that reader: pin it if any rendered state differs, or record the proof.
- **Q-2 (F-1: a version load swaps the toolbar for a skeleton, which unmounts the history sheet): (a) keep.** This is
  design item 2's guard applied to version loads, and the visible result (picking a commit closes the sheet)
  matches pin S1.
- **Q-3 (F-2: no same-page exit from the version view): the design's re-select deviation is withdrawn. Option A.**
  - The deviation (design item 1, pin R3) was accepted for one stated cost: a second edit to `llm-wiki-view.tsx`. F-2
    shows a cost that ruling never weighed. HEAD (`72032afa8`) and prod (`ragflow_p1`
    `use-compilation-artifact.ts:11-16`) clear the version on every select, and a re-click of the open page is the
    only same-page way back to the live view. The base toolbar and sheet offer no other exit. The new detail error
    state has none either.
  - The tag's left panel passes the list item object (`wiki-left-panel/wiki-list-item.tsx:41`), and that may be the
    reference already in state, in which case React drops the update. So no detection inside the lab component can
    see a re-select.
  - **Ruling:** `llm-wiki-view.tsx` wraps the left panel's `onSelectArtifact` so that every left-panel select also
    sends a select signal (a counter prop) to the lab component. The component clears the version on that signal, in
    addition to the `(slug, page_type)` identity change. The lab component's own calls (link click, Back) keep their
    identity path.
  - R3 flips: a left-panel re-select of the open page returns to the live view. That covers the detail error state
    too. This restores HEAD's and prod's behaviour, so the U14 "re-select deviation" entry is void.
  - The name-status gate's `M` row allows a few lines in `llm-wiki-view.tsx`, all for this signal.
  - Round 2 runs it with pins and mutants.

## Findings
- F-3: the regen output in `build-wp17/tmp/c46wire/` is to be removed in round 2.
- `WikiDetailContentBasic` and the ee-stub re-export are unreferenced in the lab bundle and byte-identical (design
  item 5).

## For the browser smoke (U3 end), added
- The version view is not editable in the real Lexical editor.
- A wiki-link click from a version view.
- Save, then the modal, then a new history entry.
- A left-panel re-select of the open page from the version view and from the detail error state.
- The smoke bundle is built from the final tree (2c's `vite build` predates C46).

# Round 2 (brief `l7/brief_c46b.md` plus the relocation addendum; logs `l7/c46b/`, lead gate `l7/c46b_lead/`)

## Result
- Start tree `60f338632`, checked before any edit. Staged tree **`adcfc2d9d`**, snapshot **`refs/wp17/u3-c46b` =
  `0b0731e38`**.
- **Q-3 select signal.**
  - `llm-wiki-view.tsx` adds a counter `leftPanelSelectCount`. A `useCallback` wrapper `handleLeftPanelSelect` goes to
    `WikiLeftPanel` only; the lab component's `onSelectArtifact` stays the bare handler. The counter is passed as a
    new prop. The full diff against `99d12454f` was lead-read: the import line, `IArtifact`/`useCallback` imports,
    the counter and wrapper, and the two prop lines.
  - The lab component adds the counter to the deps of its version-reset effect.
- **Pins.** The new suite `llm-wiki-view-reselect.test.tsx` holds:
  - **R3:** a left-panel re-select of the open page, with the same object, returns to the live view.
  - **R3e:** the same re-select from the detail error state.

  Both run through the real `LlmWikiView` and the real `WikiLeftPanel`. Only the canvas `artifact-force-graph` is
  stubbed, because it is ESM only. The round-1 R3 is renamed R3c, the control. The fakes now record every request
  argument, and V3 (both cases) and R2 assert the whole save with `toStrictEqual`: method, URL with page_type and
  slug, params, and the body `{content_md, comments}`.
- **Mutants.** 26 in all: 22 red, the identity controls green, and Tm1b/Tm2b green, which is the Q-1 proof below.
  - The table covers Q3m1-5, RL1-RL6, Rm2a3/Rm2b3/Rm3b/Rm4b, N1m1b/N1m2b and S1m1c/S1m2c.
  - Relocation mutant RL6a (the loading guard compares against `currentEntry`) first survived. L1 was strengthened to
    record every commit after the switch (a React `Profiler`), and RL6a2 then went red.
  - RL1 (wrapper moved to the lab prop) is killed by R3/R3e, so it is not equivalent.
  - Lead spot-check: the RL1, RL6a2 and Q3m4 logs each show the expected tree and a named test failure, with no
    "suite failed to run" and no timeout.

## Lead gate (re-run on `adcfc2d9d`)
- ee-stub gate rc 0; handler-file gate rc 0; `git diff --cached --stat 60f338632 -- internal` is empty (Go is
  unchanged). Name-status against `99d12454f`: 30 `A` and 1 `M` (`llm-wiki-view.tsx`).
- Full jest: 15 failed suites (344 passed). The red set equals the known-red list at suite›test level (both
  differences empty, LC_ALL=C). All 6 C46 suites PASS.
- tsc: the lines not in HEAD ∪ tag are root A's 5.
- Go wire tests: unchanged since round 1, so the round-1 lead run stands.

## Lead rulings, round 2
- **Q-1: accepted as a proof, no pin.**
  - The header fallback `?? displayedArtifact?.title` is dead because `title` always ends in `|| ''`
    (`use-wiki-detail-content.ts:112`).
  - A same-slug `page_type` mismatch between `pageData` and `currentEntry` needs a left-panel select. Its reset effect
    runs in the same flush after the title-sync effect and overrides it. `GetWikiPage` keys on `page_type/slug`, so a
    cached `pageData` cannot carry a foreign `page_type`.
  - The per-commit traces are byte-identical across the code and both mutants (`c46b/q1/*.trace`).
  - Residual: input landing between the lag commit and the reset commit was not observed, and the browser was not
    shown never to paint between them. Recorded as unpinned by equivalence.
- **Q-4: (a) keep the `Profiler` L1 pin.** It is test-only and kills RL6a.
- **Q-5: (a) accept for C46.** Full-argument assertions cover the save and the lab's commit-history requests: V3, R2,
  S1, W2, TH and TS. *Correction (Neon diff r1 F4, 2026-12-08):* not every request that carries a body or query. The
  `/documents` read (`use-wiki-detail-content.ts:194`) was answered by a fake that ignores its ids, so a wrong-ids
  mutant could survive the whole suite. Round 3 pins it (`review_c46_diff_neon_r1.md`). E1-E3, L1-L3, N1, R3/R3e and V4 assert counts, URLs or rendered results. Recorded as a known gap for
  the U3 diff review.
- **F-a:** for one commit, a left-panel switch to a cached page shows the previous title over the new body. This is
  base behaviour, unchanged here. Whether it paints is for the browser smoke.

## Cleanup
- `build-wp17/tmp/c46wire/` and the round-1 and round-2 mutant scratch trees are removed. Every log is kept, and the
  Go mutant logs were moved to `c46/mut/go_logs/`. The shared `deps-e0aeecf4/node_modules` is intact (1088 entries).
- U14: the "re-select deviation" entry is void (Q-3 restores HEAD's and prod's behaviour).

# Round 3 (fix round from `../../review_c46_diff_neon_r1.md`; brief `l7/brief_c46c.md`; logs `l7/c46c/`, lead gate `l7/c46c_lead/`)

## Result
- Start tree `adcfc2d9d`, checked before any edit. Staged tree **`ddc7d3a6d`**, snapshot **`refs/wp17/u3-c46c` =
  `25d86a3b0`**. Diff against `0b0731e38`: 3 lab files (+275/-26): the detail-content test, `use-commit-artifact.ts`
  and `wiki-history-detail-content.tsx`. `llm-wiki-view.tsx` is unchanged since round 2.
- **F2 (version reset at render time).**
  - The effect is gone. The component keeps the last seen `{slug, pageType, selectCount}` in state, compares it
    during render, and on a change sets it and calls `clearVersion()`.
  - Pins F2a (left-panel select of an uncached page with the sheet open; includes "no `/commits` read for it"), F2b
    (a wiki-link click from the version view) and F2c (Back from the version view). They use L1's `Profiler`, which
    records every commit.
  - All three were red on `adcfc2d9d` (`f2_red.log`: the version badge and diff panel in the first commits, and F2a's
    `/commits` read for the new page). This turns Neon's INFERRED consequences into observed ones.
  - F2c pins the badge and diff only, see Q-1.
- **F4.** F4m1 (wrong document ids) survived all 6 suites on `adcfc2d9d` (40/40). The `/documents` fake now answers
  only the ids it is sent. F4m1b is red in L1.
- **RC-576.**
  - `use-commit-artifact.ts` keeps the page on screen in a ref, refreshed by a no-deps `useLayoutEffect`.
  - After a successful save, `invalidateWikiCommits(pageType, slug)` always runs. `onSuccess` and `setIsOpen(false)`
    run only when the ref still equals the saved `(pageType, slug)`.
  - Pin RS1 has two cases: another slug, and the same slug with another `page_type`. V3 is strengthened to be the
    control: on the same page the dialog closes and Commit/Cancel disappear.
- **Mutants**: 17 non-identity, all red on a named test (`c46c/mut/run_all*.out`); identity control Wid5 green.
  - Re-expressed round-2 mutants: Q3m2c, Q3m4c, RL3c, Rm2b4, Rm4c.
  - New: F2m1/F2m2 and RS1m1-9.
  - The lead spot-checked RS1m4, F2m2 and RS1m2: each log names the pin's tests, with no load error and no timeout.

## Lead gate (re-run on `ddc7d3a6d`, logs `l7/c46c_lead/`)
- Full jest: 15 failed suites, 32 failed / 2547 passed tests. The red set equals the known-red list at suite›test level
  (both `comm` differences empty, LC_ALL=C). All 6 C46 suites PASS.
- tsc: the lines not in HEAD ∪ tag are root A's 5, identical to round 2's.
- ee-stub gate rc 0, handler-file gate rc 0, `git diff --cached --stat adcfc2d9d -- internal` empty, name-status
  against `99d12454f` 30 `A` + 1 `M`, and `llm-wiki-view.tsx` is unchanged against `0b0731e38`.
- The implementer's oxfmt and oxlint runs on the 3 files are clean (`c46c/oxfmt_final.log`, `oxlint_final.log`). The
  lead did not re-run them.

## Lead rulings, round 3
- **Q-1 (F2c editor text): (a) accept as tag behaviour.**
  - The tag's `hooks/use-wiki-editor.ts` copies `content` into state in an effect. So after Back to a cached page,
    the first two commits show the previous page's text in the live editor, with no version state.
  - The file is byte-identical at `72032afa8`, `753c8f94e^` and `43ee1ef65` (md5, implementer), and outside C46's
    files.
  - Effects from a discrete event flush before paint, so whether it ever paints goes to the browser smoke beside F-a.
  - If it paints, it is a register entry.
- **Q-2 (ref refresh): (a) keep the no-deps `useLayoutEffect`.** oxlint rejects a ref write during render, and a
  discarded render never moves the ref. This deviation from the brief is accepted.
- **Residual (A→B→A):** a late save that resolves after the user is back on the saved page, with newer edits, still
  clears that page's dirty flag and closes its modal. The guard compares the page only. Low; the next keystroke
  restores `isDirty`. Recorded under RC-576.

## For the browser smoke, added
- F2c's editor text after Back to a cached page (Q-1).
- The F2 paths in the real browser: no frame with the new page and the old version badge.

# Unit d: N1-N3 pin gaps from `../../review_c46_diff_neon_r2.md` (test-only; brief `l7/brief_c46d.md`; logs `l7/c46d/`, lead gate `l7/c46d_lead/`)

## Result
- **N1-N3 closed.** Start tree `ddc7d3a6d` (checked). Staged tree **`a8806fc13`**, snapshot **`refs/wp17/u3-c46d` =
  `cbe352275`**. The only change is `M .../wiki-history/__tests__/wiki-history-detail-content.test.tsx` (+189/-5).
  There is no production edit, and no new pin was red on the unmutated tree.
- **Test ids.** The new tests are not named N1-N3, because `describe('N1: navigation…')` already exists:
  - Neon N1 → **F2d** (same-`page_type` slug switch by wiki link), **F2e** (same-slug `page_type` switch by wiki
    link) and **F2f** (same-page left-panel re-select). They run under the `Profiler`; each changes exactly one key.
    Commits are recorded from the action on, and the set of `page#selectCount` keys must be exactly the new key.
    The at-least-one-commit guard is kept.
  - Neon N2 → **R2 strengthened**. After B's save, B's dialog closes and Commit/Cancel disappear, and the editor
    keeps the saved text. B's refetch, which serves unchanged content, is awaited first, so the clear can only come
    from the save.
  - Neon N3 → **L1** (two documents; the exact id set `[['doc-1','doc-2']]`, read from the URL), plus new **D1**
    (`source_doc_ids` absent; the page fake gained an `omitDocs` option, and existing pages keep their served shape)
    and **D2** (`[]`). Both assert zero `/documents` reads and no reference document.
- **Mutants** (`c46d/mut/`, 27 rows: 25 mutants and 2 identity controls; every log on tree `a8806fc1`; no load
  error or timeout). The lead read each new log's `tree`, `mutate: replaced once`, `jest rc=` and `●` title lines.
  Each new mutant fails its own named pin:
  - N1m1, N1m2 and N1m3 (one key moved into an effect each) fail F2d, F2e and F2f respectively, each alone.
  - N2m1 (the cleared-ref cleanup) and N2m2 (a one-shot latch) fail R2 on the dialog.
  - RS1m9 now fails R2 too, on the Commit button, so that half is not masked.
  - N3m1 (`slice(0,1)`) and N3m2 (a stray id) fail L1; N3m3 (`?? ['doc-1']`) fails D1; F4m1b still fails L1.
  - Every c46c mutant re-ran and is still a named failure.
  - Identity controls Wid5 and Wid6: 6 suites, 50/50 green.
- **Lead gate on `a8806fc13`** (`l7/c46d_lead/`):
  - full jest: 32 failed / 2584, and the suite›test red set equals the known 32 (no extra, none now green);
  - all 6 C46 suites pass (the detail-content suite went from 30 to 35 tests);
  - tsc: the error lines are identical to the c46c lead log's (69), so the new lines are still root A's 5.
- **Implementer gates:** oxfmt `--check` and oxlint clean; ee-stub unchanged; `internal` unchanged.
- **Implementer note, not investigated:** jest code frames in the mutant logs point at the wrong `it.each` body. The
  test names and messages are correct.

# Browser smoke (U3 end, 2026-12-08; scripts and outputs `build-wp17/u3-work/l7/smoke_browser/`)

## Setup
- **Bundle and server:** the bundle is `l7/smoke/src/web/dist`, built from tree `a8806fc13` (write-tree re-checked
  equal; it carries `wiki-version-badge`). It was served by a throwaway nginx on `127.0.0.1:13001`, the `:13000`
  compose settings with the dist mounted directly. That container is now removed, and `:13000` was untouched.
- **API:** the running lab API is the pre-merge binary.
- **Driver and fixture:** headless Chrome 145 through Playwright, with real clicks. The fixture is the 08x scripted
  wiki: dataset `74bc304c…`, with 2 kestrel-labs commits whose text differs (the API Save added a paragraph).

## C46 checklist (`s1_functional.py`, 10 checks; every API response 2xx, no console error)
- PASS: live view; the sheet lists both commits; the version view shows the badge, the diff panel and the old text.
- PASS: **the version view is not editable**. It has `contenteditable="false"`. Typing into the paragraph text
  leaves it unchanged, and no Commit button appears.
- PASS: **a wiki-link click from the version view** opens the new page live, with no badge and no diff panel.
- PASS: **Back** returns to the cached page live, with the live text.
- PASS: **a left-panel re-select of the open page from the version view** returns to the live view.
- PASS: **the same from the detail error state.** The commit detail was answered with `{code:102,"Commit not
  found"}` by `page.route`, as in pin R3e, and the error alert showed. The route was removed before the re-select.
- PASS: **Save → modal → new history entry** (`s6_save.py`, the one write).
  - Typing shows Commit and Cancel. Commit opens the modal; the comment "browser smoke save 2" was filled in and
    Confirm sent `PUT` 200.
  - The modal closed, Commit and Cancel went, and the editor kept the saved text.
  - The sheet lists the new entry first; the API `/commits?slug=entity/org/kestrel-labs` total went from 2 to 3.
  - The stub count stayed at 4 (about 20 s after the save).

## Paint questions
- **Instruments.**
  - `s2_paint.py`: MutationObserver plus a rAF sampler with a post-frame MessageChannel check.
  - `s3_trace.py`: a Chrome trace, counting a Paint between the bad state's SET and CLEAR marks.
  - Both ran 10 reps at CPU throttle 1, 4 and 6. Both validated their controls at every rate: a two-frame change
    reads as painted, and a microtask-only change reads as seen but not painted.
- **Correction to my own instrument:** s2's "painted" rule (still bad at the post-frame check, no mutation in
  between) under-counts. A task that runs after the paint can clear the state first. The trace is the authority
  for "painted"; s2's `moBad = 0` still proves "never in the DOM".
- **F2 (no frame with the new page and the old version badge): PASS.** F2a (left-panel select), F2b (link) and F2c
  (Back) never held the badge together with the new title or body in the DOM: 0 in 90 runs.
  - Not covered in the browser: F2a ran with the sheet closed, and only its first rep was uncached. The pin's
    variant (an uncached page with the sheet open) was not reproduced.
- **F-a (the previous title over the new body): PASS.** Never in the DOM (0 of 30).
- **Q-1 (F2c's editor text after Back to a cached page): it PAINTS → RC-581 (C).**
  - After Back, from the version view or from the live view, the frame shows the new title over the previous page's
    text.
  - The primary evidence is solo: the trace dry run (6 of 6 painted, controls passing) and the screencast frames in
    `out/s4_*`.
  - The 10-rep trace run (`out/s3/summary.json`): 21 of 21 and 24 of 24 completed reps painted, with intervals of
    13.5-235 ms. That run was not solo (see the run notes), so it corroborates only.
  - A left-panel switch to a cached page holds the same state in the DOM only (24 of 27 reps, 0.7-7.6 ms) and
    never paints.
  - Cause: the tag's `use-wiki-editor.ts` effect, md5-identical in prod.
- **Run notes.**
  - The first full runs overlapped (a run I thought I had stopped kept going). Both logged in as tcm-copy, so each
    login sent the other to `/login`.
  - Those runs' errored reps are setup failures, excluded and listed in the logs. The final s2 run is clean (0
    errors).
  - The s3 runs also wrote same-named trace files into one directory, so a rep may have analysed the other run's
    trace. Both summary blocks agree.

## Layer-7 items (`s5_layer7.py`, read-only)
- PASS: **fork settings headings** (music dataset): h1 "Configuration" and the "Parsing mode" heading render, with
  no raw locale key on the page.
- PASS: **a single Save in the create dialog** for both kinds: exactly one Save button inside "Create dataset".
  - The tenant has no default embedding model, so a "Warn" modal overlays the dialog; its Confirm navigates to the
    model settings.
  - The check counts buttons by CSS under the warning and switches the kind by a DOM click. Nothing was submitted.
- **UNVERIFIED, waits for U13: the VLM picker.**
  - The "Vision Grounding Model" field renders (chat `966f337e…`, Advanced settings › Naive) with its saved value.
    Its list shows "No data available".
  - Cause: chat settings feed `ModelResourceAccessUserIdContext` from the chat detail's `user_id`. The pre-merge
    binary sends no `user_id` (merge-new: wp17 `internal/handler/chat.go:346`; absent at HEAD). So
    `useFetchAllAddedModels` waits and never sends its request.
  - Same class, also waits for U13: the datasets list shows "Total 0", because the binary answers `total_datasets`
    and the merged web reads `total`.
  - **Deferred to the U13 post-deploy smoke (part of U3's DONE):** the VLM picker lists the `vlm` models, and the
    datasets total is correct.

## Cleanup
- Stub run `c46wiki3` ended: 4 requests, 4 hits, 0 misses (the compile's only), so no Save triggered a model call.
- The fixture is deleted: dataset `74bc304c…`, canvas `52f1f38c…` and group `e20c84fd…` (all `code 0`).
- Leftover rows, checked:
  - empty: `wiki_document_dirty`, `knowledge_compile_docs_backlog`, `knowledge_compile_docs_inflight`;
  - left behind: 5 `file_commit` rows (folder_id = the dataset), 5 `file_commit_item` rows and 1
    `knowledge_compile_docs` row → **RC-582 (C)**. Observed at HEAD; v1.1.0 by code search only. Left in place as
    evidence.
  - `/artifacts` answers 404.
