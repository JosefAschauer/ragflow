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
