# U3 layer 7 (web), round 1: enumeration (implementer, 2026-12-08; condensed by the lead, with the lead rulings)

Read-only round on tree `d2e4d21b2` (layer-6 tree `bdfb96c07` plus the reviewed lock `e0aeecf4…`). Brief, lead
baselines and controls: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/` (`brief_r1.md`, `lead/notes.md`); the
implementer's logs and scripts: `l7/r1/`. Worktree confirmed unchanged (`git write-tree` `d2e4d21b2`, diff empty).

## Baselines (lead)
- Controls are `git archive` of `web` + `internal` (a web-only archive gave false ENOENT failures; discarded).
  HEAD: jest 237/237 suites green, tsc 61. Tag (tree transformer and lock): 25 suites / 51 tests red, tsc 69.
- Tree: jest 73 tests + 3 load failures red (stable in two runs), tsc 97, oxlint rc 0, oxfmt 1 file.
- Keyed by suite and test: 44 tree-only failures, 32 shared with the tag, 22 tag-only (the lab already fixed them).
- The 32 shared ones reproduce under the tag's **own** `jest.config.ts` and transformer (`r1/tagown`, `esbuild-jest`
  borrowed from `deps-875ab8b8`; the lock is still the reviewed one, not the tag's `ba13d6ad`): identical set and
  identical first errors. The v1.1.0 CI runs only oxlint and oxfmt for web, no jest or tsc.

## User-visible regressions found (merge-caused, fixed in this layer; not register entries, never shipped)
1. `buildModelValue` import dropped: `hooks/use-llm-request.tsx:875` (HEAD `:49`). `useSelectLlmOptionsByModelType`
   throws once a model is loaded; its caller is the fork `VisionRagSettings` (`fork-profile/configuration/common-item.tsx:291`).
2. Duplicate Save in the upstream-kind create dialog: tag `25ed9cb35` moved Save into `InputForm` (plus `loading`);
   the lab `dataset-kind-creating-dialog.tsx` still renders its own footer.
3. Empty VLM picker: tag `f7c269c31` answers `vlm` from the Go catalog (`internal/entity/types.go:78-79`, lead
   checked); `vision-chat-retrieval-settings.tsx:169` still filters `['vision']`.
4. Three raw locale keys on the fork settings page (`fork-profile/index.tsx:131,134,157`), removed by tag
   `292ab0a1f`/`8252d819a`.
5. Slider `disabled`: `slider-input-form-field.tsx:124-126,139-142` has both sides' `disabled`; the last wins, so the
   tag's form-level read-only does not reach the sliders.

## Root causes (implementer lists 1-3, lead-condensed)
- Tree-only failures R1-R8: `chat-settings-save` (tag `ChatSettings` has no `hasSingleChatBox`/toggle; C28
  `total_datasets`→`total`, `'vision'`→`'vlm'`), `dataset-creating-dialog` (regression 2; hash pin), `document-dialogs`
  (tag `8e0664ee0`: parser button opens the modal; enrichment item inside the action dropdown, U2 H-c; vacuous E3
  `:516-522`), `locale-keys` (regression 4), `save-body` and 17 tsc lines (tag `60d466f44`: `useOwnerTenantId` →
  `useResourceTenantId`, prop `ownerTenantId` → `resourceTenantId`; lead checked `knowledge-base-context.tsx:37`),
  `sidebar` (`SideBar` → `DatasetSidebar`), `dataset-table` (lab import chain to `locales/config`; test mock lacks
  `initReactI18next`, then a QueryClient), `document-viewer` (`EmlPreviewer` pulls ESM `@js-preview/excel`; C28 test rewrite).
- tsc merge-new 31 lines: A remark list union (5; the tag has the same TS2322 at the same 5 renderers, only the
  member list differs), B slider (1), C `buildModelValue` (1), D implicit any (5; tag `ff6888af9` untyped
  `useFetchTenantData`), E tenant hook and prop (17), F `SideBar` (1), G `hasSingleChatBox` (1).
- Shared 32 (UPSTREAM-RED): 15 suites, static causes listed in the implementer report (`r1/`); `use-preferences` is
  host-TZ (passes with `TZ=Asia/Shanghai`). Exception: `dataset/setting/index.test.tsx` is lab-edited (C43) and is
  fixed in the lab (probe: passes with `initReactI18next` plus the C43 mock).

## Verified, nothing to do
- Lab-surface sweep (115 HEAD-added files, all in the tree; 178 import pairs into tag-changed modules): no mismatch
  beyond the above. API paths and query keys of the lab files match the tree's `router.go` and the tag's factories.
- U2 claims hold: 18-locale D3b keys (90 compared, 0 mismatches), `ForkParserConfig`, `use-change-document-parser`
  branches, the `change-parser-dialog` context wrap.
- C29: nothing left; the two dataset-detail keys are character-identical to HEAD and every writer's invalidation is
  listed in the implementer report.
- The 11 web dropped-line rows are all explained (taken by the tag, moved, or the lock). None is an unexplained loss.
- The three "lost fork UI" rows are not lost (lead check confirmed).
- oxfmt: `instance-name-section.tsx` is the tag's file byte for byte; the tag's content fails `oxfmt --check`.

## C46 web (D1 wiki history): enumeration
- 12 HEAD files under `pages/dataset/compilation/` (all base files, lab-unchanged), deleted by `753c8f94e`; plus the
  hooks and keys in `use-knowledge-request.ts`, `IWikiCommit*` types, `compilation/interface.ts` types,
  `knowledge-service.ts` `listWikiCommits`/`getWikiCommit` (HEAD used legacy `request`), `api.ts` entries,
  `use-compilation-artifact.ts` version state, `llm-wiki-view.tsx` version props. No tests at HEAD. Locale keys all
  still resolve.
- Upstream changed them before the deletion: `0976cf30e` (`canEdit`), `b305b6561` (version number).
- Tree replacement: `wiki-detail-content-basic.tsx` behind the `@/ee/.../wiki-detail-content` seam (props
  `{selectedArtifact, onSelectArtifact}`; ee-stub `useArtifactPermissions` returns `canEdit: !isVersionView`).
- Go routes served: `GET /datasets/:id/commits?slug=` (`router.go:525`, `file_commit.go:284-291`), `GET
  /datasets/:id/commits/:commit_id` (`:527`); writes go through `PUT /datasets/:id/artifacts/:page_type/*slug` with
  `comments` (`RecordPageEdit`, `dataset_artifact.go:299-311`).

## Lead rulings (2026-12-08)
- **Q-1 (locale keys):** follow the tag. Use the key the tag's own settings page uses for the same label where one
  exists; restore a lab key in `en` and `zh` only where the tag has no equivalent. The report names each choice.
- **Q-2 (32 upstream-red):** not fixed in the lab. **Gate: the tree's red set (suite›test) ⊆
  `web_known_red_tag_v110.txt`** (this directory; the 32 shared tests, all also red under the tag's own transformer).
  HEAD was 237/237 green, so the merge takes the suite from green to these 32 known-red: an operator gap in the U3
  DONE. Why these 32 and not the 22 tag-red tests the tree passes: lead hypothesis, INFERRED, verified in round 2a:
  the 22 sit in suites whose lab-side test or mock survived the merge; the 32 sit in tag-only or tag-taken suites. Round 2 adds a read-only line per suite: STALE-TEST (the tag's source is right, the test is old) or
  SUT-DEFECT (the tag's code misbehaves). A SUT-DEFECT goes to the lead for a register entry. The list goes to U14.
- **Q-3 (hash pin):** re-anchor to v1.1.0 (`d3ec4bc3…`) and rename the test; it keeps guarding "the upstream
  dialog is untouched".
- **Q-4 (remark TS2322):** the tag's own error. Not fixed; the tsc gate normalises the plugin-member list of these 5
  lines. The L75 replays must run on the tuple entry.
- **Q-5 (C44 types):** leave out. HEAD's `parser-config-utils.ts:71,76` destructured both keys out of
  `normalizeParserConfig`'s rest, but HEAD and the tree both return only component-scoped (`:`) keys, so the flat
  keys were dropped either way (lead read, 2026-12-08): no behaviour change. C44 closes once the fork chunk-method
  D1-D4 pins pass unmasked (round 2a).
- **Q-6 (`image2text` group):** not at the merge base (`use-llm-request.tsx`), lab-added at HEAD `:832`, unread
  (only `VisionRetrieval` is read): drop it. The fix is `vision-chat-retrieval-settings.tsx` (`'vlm'`), with the
  value taken from a Go-side fixture, not hand-typed. Lead literal sweep of non-test web code for `'vision'`,
  `image2text`, `total_datasets`: the remaining hits are the tag's model-settings pages and locale labels; only
  `:169` and the `chat-llm-setting-schema.ts:89-90` comment are lab.
- **Round order (advisor):** 2a = harness changes and mechanical tag renames only, expected values and goldens
  byte-identical, then list what fails next; an assertion that fails once unmasked is a finding for the lead, never a
  retarget. Regressions 1, 3, 5 each need a pin red on `d2e4d21b2` and a revert mutant. Snapshot before editing:
  `refs/wp17/u3-l7a` = `a37eb0f5e` (tree `d2e4d21b2`). Layer end adds one `vite build`.
- **C46 port base:** `753c8f94e^` (HEAD's 12 files predate `0976cf30e` and `b305b6561`).
- **Q-7 (sidebar):** retarget the lab's `__tests__/sidebar.test.tsx` to `DatasetSidebar`.
- **Q-8 (oxfmt):** leave the tag's file.
- **Q-9 (use-preferences):** host-TZ; part of the tag set, not pinned.
- **C46 seating:** separate design sub-round after the fix rounds (advisor and review first).

## Round 2a (fresh implementer; tree `2abd5a6f4`, snapshot `refs/wp17/u3-l7r2a` = `2e68808b8`)
- Harness changes and mechanical tag renames only (18 files): the tenant hook and prop renames in fork-profile,
  `useForkChunkMethodOptions` typed, harnesses for chat-settings-save, document-dialogs (the parser button, the action
  menu opened before the enrichment item, E3 with a positive control), dataset-table, sidebar (`DatasetSidebar`),
  `dataset/setting/index` (C43), document-viewer (load mocks); the create-dialog hash pin re-anchored to v1.1.0.
- Lead gate re-run (`l7/lead/jest_r2a.log`, `tsc_r2a.log`): jest 19 suites / 52 tests red, identical to the
  implementer's; tsc lines not in HEAD ∪ tag are exactly roots A (5), B and C.
- Unmasked: the D1-D4 fork chunk-method and E-series enrichment cases pass (21/21). The extras are regressions 2 and 4
  (their round-2b pins), document-viewer's three obsolete `previewHtmlFile` cases, chat-settings-save (still masked
  by two harness gaps), and the tag's dataset-table date assertion.
- Q-2: all 14 tag-red suites are STALE-TEST (`multi-select` INFERRED), no SUT-DEFECT; `setting/index` is green
  after C43. The lead's 22-test hypothesis holds for every suite that passes.
- Process breach: the implementer ran mutant M1 by editing the worktree file and restoring it from a backup. The lead
  checked that the file is byte-identical to `d2e4d21b2` (`git diff d2e4d21b2 2abd5a6f4 -- dataset-action-cell.tsx`
  empty). Round 2b's brief makes the scratch-copy method explicit.
- Rulings 2a-1..3 are in `l7/brief_r2b.md`. The dataset-table date line has joined `web_known_red_tag_v110.txt` (33 lines).

## Round 2b (fresh implementer; tree `b19816d79`)
- Fixes, each with pins and scratch-copy mutants (logs `l7/r2b/`, mutants `r2b/mut/`):
  - 1 `buildModelValue`: import restored. New pin `hooks/__tests__/use-select-llm-options-by-model-type.test.tsx`
    (red before: ReferenceError).
  - 3 `'vlm'`: `vision-chat-retrieval-settings.tsx:169`. New Go golden `internal/entity/testdata/model_type_names.json`
    (`HumanReadable` per bit), asserted by `TestModelTypeHumanReadableGolden` and read by the web tests. The unread
    `image2text` group is dropped (Q-6).
  - 2 duplicate Save: the fork kind keeps its own footer; the upstream kind passes `loading`. The pins are
    fork/upstream × loading.
  - 4 locale keys: `common.configuration` (tag `8252d819a`), `knowledgeConfiguration.parsingMode` (the tag's heading
    slot), and `titleDescription` restored as a lab key in en/zh with HEAD's text.
  - 5 slider: `disabled || field.disabled` on both elements. Pins: form/prop × slider/input. A second prop source,
    `common-item.tsx:1668` (`{...field}`), is covered.
  - C28: the `HtmlPreviewer` pins (html/htm/HTM/pdf; only HTM bites the `.toLowerCase()` mutant) and the
    `dataset-action-cell` enrichment pins.
- C44 closes: D1-D4 pass unmasked. `multi-select` is STALE-TEST (tag `38c0eb34b` hides the remove icon for locked
  values; lucide does emit `lucide-circle-x`).
- Some pins were green on the start tree (the behaviour was already right: slider prop cells, fork loading cells,
  C28); each has a mutant that bites.
- Implementer gate: full jest 32 red, a subset of the known-red list; tsc new = root A only; oxfmt and oxlint clean
  on the edited files.
- Lead rulings: Q-10 (a) `parsingMode`; Q-11 (a) mocked-select pin, with the type from the Go golden; Q-12 (a) drop
  the unread lab `speech2text` group (HEAD-only; lead checked base and tag), in round 2c.
- Next: round 2c (`l7/brief_r2c.md`): Q-12, the G9 W1-W6 and L75 M1-M13 mutants, the rc226 real-pipeline replays on
  the tuple entry, `vite build`, oxfmt over every changed web file. Then the C46 web design sub-round.

## Round 2c (fresh implementer; tree `2e9e2e0ae`, snapshot `refs/wp17/u3-l7r2c` = `dd3611c03`)
- Run by lab session ragflow-go-87. The first 2c implementer (session -88) was stopped by the weekly usage limit
  before staging or logging anything. Logs: `l7/r2c/` (`progress.md` is the running log).
- **Q-12:** `speech2text: groupOptionsByModelType('speech2text'),` is dropped from `use-llm-request.tsx`, the only
  staged change (`b19816d79` → `2e9e2e0ae`).
  - Reader check: the one production caller, `VisionRagSettings` (`common-item.tsx:291`), reads only
    `VisionRetrieval`.
  - The hook test plus `setting/fork-profile`: 17/17 suites, 163/163 tests.
- **G9 W1-W6** (scratch copies, exactly-once runner):
  - W1-W5 are red on `parsing-status-cell.test.tsx:146` or `locale-keys.test.ts`.
  - W3 is re-anchored into `ParseCell`'s `showParse` block; the old and new texts are in the implementer report.
  - W1 now kills one `ParsingStatusCell` test, because the mark moved into `ParseCell`.
  - **W6's target no longer exists:** the `ZH_UNTRANSLATED` ratchet was removed at HEAD by `c73dcf88e`, and its test
    became "every key resolves in zh" with an empty expected list.
  - **Lead ruling: the substitute W6x is accepted.** It drops the `artifactGroupingVersion` key from `zh.ts`, and
    "every key resolves in zh (RC-231)" goes red.
- **L75 M1-M13:**
  - The texts were recovered verbatim from the rc226 implementer's transcript, because `mutants.py` is gone; they are
    now kept in `r2c/mut/l75_texts.cjs`.
  - Result: 13/13 red, with failure counts identical to `mutants.out`. The pins themselves: 7/7 suites, 51/51 tests.
  - **Finding: M13 duplicates M2.** M13's old text is M2's plus trailing whitespace, so it is the same code change.
    rc226 therefore has 12 distinct mutants, not 13. Recorded; no new mutant (D5 covers both).
- **Replays** (unmodified scripts; the tuple entry loads with no loader change): rc226 `BAD=0/23`, rc201 `BAD=0/8`,
  pipeline `XSS_SURVIVORS=0 CODE_TEXT_LOST=0`.
- **Bundle:** `vite build` rc 0, `✓ built in 1m`. No warning names a lab file.
  - The first run failed in the copy only: the one `@parent/` import (`docs/references/http_api_reference.md?raw`,
    the same at HEAD) was missing from the `git archive` of web + internal.
  - The U3-end bundle copy must therefore include `docs/references/`.
- **oxfmt:** across 960 changed files, the only failure is the tag's `instance-name-section.tsx` (Q-8).
- **Go gates:**
  - buildguard: 20 PASS, 0 rows.
  - `./internal/entity/...` compile-only: ok with no tag, `integration`, `manual` and `e2e`. Only
    `deepdoc/native` fails, under `integration`/`manual`, on missing gitignored fixtures.
  - The golden test passes.
- **Lead gate (re-derived from the logs, 2026-12-08):**
  - jest: `Tests: 32 failed, 2502 passed, 2534 total`, 15 failed suites. `red_full.txt` (suite›test) is identical to
    `web_known_red_tag_v110.txt` (sorted diff empty), and every known-red suite is a `FAIL` suite in `jest_full.log`.
  - tsc: new lines = the 5 root-A TS2322 remark lines.
  - oxlint: rc 0.
  - The golden test passes (`go_golden.log`).
  - The lead did not re-run the full suite: the one-line delta from the lead-verified `b19816d79` has no reader.
- **Outside scope:** in `deepdoc/native/native_integration_test.go:585-588` the `Decode` errors are discarded, so a
  missing fixture panics (`TestInferenceConcurrencyMixedStress`, nil image at `dla.go:110`) instead of failing with a
  message. This is a lab test-harness defect, pre-existing; it is not a production bug, so it gets no register entry.
  It goes on the U14 list.
- **Disk:** the 19 mutant copies of about 87 MB each, plus `bundle/` and `replay/`, remain under `l7/r2c/`. Delete
  them at U3 end.
- **Next:** the layer-7 Neon review of `d2e4d21b2..2e9e2e0ae`, then C46.

## Layer-7 Neon review r1 (lead, 2026-12-08; record `review_l7_neon_r1.md`)
- `d2e4d21b2..2e9e2e0ae`, 719 s, 0 denials, 0 `search_web`, tree unchanged. SHIP WITH FIXES: every production
  change passes (1a-1e; 1b, 1c, 1e re-checked by the lead). 3 test findings: F1 (Go golden not exhaustive over
  bits) and F2 (hook pin: single-type fixture, computed expected value) valid; F3 (create-dialog cells) partly valid.
- Round 2d (test-only) is briefed: `l7/brief_r2d.md` (F1, F2 fix; F3(1) and F3(2) accepted, the guard-drop mutant run once; F3(3) check-then-word).
  Then Neon r2 on the 2d diff, the last round of the cap.
- Still open from 08n item 4: 1c covered the web only. The Go and vendored-sidecar sweep for readers of a saved
  chat `model_type` compared against `'vision'` stays a U3-end check.

## Round 2d (fresh implementer + one lead comment edit; tree `99d12454f`, snapshot `refs/wp17/u3-l7r2d` = `f7d0f316c`)
- Start check passed (`2e9e2e0ae` = `refs/wp17/u3-l7r2c^{tree}`). Logs: `l7/r2d/` (implementer), `l7/r2d_lead/` (lead).
- **F1** `model_type_names_test.go`: every `bits` entry must be one bit; sweep `1<<k`, k 0..62, a named bit must be
  listed. Mutants (`r2d/mut/f1_mut.sh`, two anchors in a copy of `types.go`): `ModelTypeProbe` named -> red "bit 1<<11
  is named [probe] by HumanReadable but not listed in bits"; multi-bit entry -> red "want a single bit"; identity green.
- **F2** hook pin: a second model (`['chat']`); `vision_retrieval` and `chat` compared strictly; literal values
  (`buildModelValue`, `llm-util.ts:57-64`: `name@instance@provider`). Mutants: drop filter -> red (length 2); drop the
  import -> red ReferenceError; reorder the format -> red; `chat` on another type -> red; identity green.
- **F3(1)** guard-drop mutant run once: 5 upstream cells red ("multiple elements ... Save"), 6 fork/hash cells green,
  as ruled.
- **F3(3)** stopped on the "differs" branch: v1.1.0's `onSubmit` adds `parser_config` from the `@/ee` hook and returns
  while it loads (`43ee1ef65:dataset-creating-dialog.tsx:1,108-127`); the CE stub
  (`web/src/ee-stub/pages/datasets/use-dataset-creating-parser-config.ts`) returns `{ loading: false }`, so the bodies
  are identical in this build. Not a golden drift (both upstream golden cells pass). **Lead ruling Q-13 (a):** reword
  with the CE caveat; the lead made the 3-line comment edit at `dataset-creating-dialog.test.tsx:21-23` (oxfmt/oxlint
  clean), tree `397e25206` -> `99d12454f`.
- **Lead gate on `99d12454f`** (re-run, `l7/r2d_lead/`): jest `Tests: 32 failed, 2502 passed, 2534 total`, suite›test
  red set == known-red (0 extra, 0 now green, C-locale compare); tsc 69, new lines = the 5 root-A lines (same as r2c);
  Go golden PASS. Implementer: buildguard ok; entity compile at four tag sets as in 2c.
- **08n item 4 sweep** (explorer, lead-verified the two key lines; `lead/notes.md`): Go readers alias-tolerant
  (`types.go:162`). Sidecar `chat_api.py:543-547` maps a saved `vlm` to `chat`; reach unproven. U3-end check.

## Layer-7 Neon review r2 (lead, 2026-12-08; record `review_l7_neon_r2.md`)
- `2e9e2e0ae..99d12454f`, 146 s, 0 denials, 0 `search_web`, tree unchanged. **SHIP**: F1, F2, F3(3) closed, no new
  holes. Layer-7 review cap closed with no recorded gaps.
- Layer 7 now remains: C46 web (design review, then an implementer), the layer-end symlink removal, and the U3-end
  checks (browser smoke; the sidecar `chat_api.py:543` reach check; delete the `l7/r2c/` scratch copies).
