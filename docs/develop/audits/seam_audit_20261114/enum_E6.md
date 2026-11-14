# Seam audit enumeration, unit E6 (2026-11-14, last batch)

Scope: batch_E6.txt = 38 `web/src` files (group 1), 5 upstream files the lab deleted (group 2), build.sh, docker/entrypoint.sh,
docker/launch_backend_service.sh, go.mod (group 3). Method: `git diff -U1 db1cd5929 HEAD -- <file>` for lab hunks, `git diff db1cd5929 origin/main -- <file>`
for upstream's change. Lines = added + removed (numstat). HEAD line numbers. Merge risk = what upstream changed that the hunk relies on (n = nothing).
Trial merge (`git merge-tree`) auto-merges all 38 web files, build.sh and go.mod without conflict; the clean merge itself breaks the fork's web build (finding F1).

Owner key (no web invariant exists in go_lab_rebase_prompt.md except L37 RC-37 and L38; every other web row rests on ledger records):
- **D24A** = ledger "D24 slice A deployed 2026-10-28" (go_migration_execution.md:228; design `r35_3b/ui_settings_design.md`): fork settings form, fork create body, V badge, vision model types, `/symbol_maps`.
- **D24B** = ledger "D24 slice B deployed 2026-10-30" (go_migration_execution.md:266; design `r35_3b/slice_b_design.md`): document dialogs (chunk method, enrichment override, reparse vision toggle), chat vision panel, RC-38.
- **S5** = commit bdc92e8f8 (web: enrichment dialog follows the fork's flag precedence), ledger enrichment slice, 2026-11-01.
- **L37-RC37** = go_lab_rebase_prompt.md:2680 (web PUT callers send removed keys as null through `withRemovedLlmSettingKeys`).
- **L38** = go_lab_rebase_prompt.md:2688-2760 (apply-parser-config on fork datasets; commit 57e98c0aa).
- **L18-migrate-first** = go_lab_rebase_prompt.md:945-951 (inside L18, Gate F-d).
- **WP10** = readiness_plan.md:56 (fork citation UI, deferred D21). None of the 38 files is citation UI; no row needs WP10.

## 1. web/src files (38)

### 1.1 components/

| # | File | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|---|
| 1 | components/__tests__/knowledge-base-item.test.tsx (+124/-2 = 126) | 22-24, 216-334 | A | tests for the V badge and the vision gate (G2/G3), import edits | D24A / D24B | n (upstream did not touch) | follows rows 4a/4b: tests move with the fork module (`components/fork/` tests) |
| 2 | components/children-delimiter-form.tsx (+4/-2 = 6) | 68-70, 78 | D | optional `disabled` prop on the fieldset (element-grouping lock) | D24A (caller `fork-profile/configuration/naive.tsx:62`) | n | - |
| 3 | components/delimiter-form-field.tsx (+5/-2 = 7) | 67, 92-96 | D | optional `disabled` prop on the input (same lock) | D24A (naive.tsx:61) | n | - |
| 4a | components/knowledge-base-item.tsx (+13 of 34 -1 = 12 net-lines in this row) | 97, 107-118 | A | "V" Vision-RAG badge in the dataset multiselect, reads `fork_parser_config.enable_vision_rag` | D24A ("list fork keys + V badge", ledger :230) | n | fork-owned `components/fork/dataset-vision-badge.tsx`, upstream suffix renders `<ForkDatasetBadges item={item}/>` (one line); `item.fork_parser_config` type stays in E2's `dataset.ts` |
| 4b | components/knowledge-base-item.tsx | 154-175 | A | new exported hook `useSelectedDatasetsHaveVision` (22 lines, sole caller `chat-prompt-engine.tsx:67`) | D24B (chat vision panel gated on `fork_parser_config.enable_vision_rag`) | n | move whole hook to fork-owned `pages/next-chats/chat/app-settings/use-selected-datasets-have-vision.ts`; upstream file loses the hunk and the `useWatch/useFetchDatasetsByIds` import dependency |
| 5 | components/max-token-number-from-field.tsx (+3 = 3) | 26, 34, 48 | D | `disabled` prop passthrough | D24A | n | - |
| 6 | components/model-tree-select.tsx (+2 = 2) | 40, 44 | D | `vision_retrieval_id` / `vision_rerank_id` in `ModelTypeMap` | D24A ("vision model types") | upstream rewrote `buildModelTree` (new 3rd param `tenantId`, +37/-5) at lines 28, 63+, 95+, 156+, 308; the lab lines sit in `ModelTypeMap` (40-44), not touched: clean | - |
| 7 | components/slider-input-form-field.tsx (+4 = 4) | 49, 72, 125, 140 | D | `disabled` prop passthrough | D24A | n | - |

### 1.2 constants/, hooks/, interfaces/, services/, utils/

| # | File | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|---|
| 8 | constants/knowledge.ts (+2 = 2) | 108-109 | D | `LlmModelType.VisionRetrieval/VisionRerank` enum members | D24A | n | - |
| 9 | hooks/document-ingest-in-flight.ts (+3/-1 = 4) | 17-18, 25 | D | option type becomes `DocumentIngestOption` (carries `enable_vision_rag`) | D24B (reparse vision toggle) | n (upstream already defines `DocumentIngestOption` in `services/document-ingest-adapter.ts:1`) | - |
| 10 | hooks/use-document-request.ts (+6/-3 = 9) | 40-44, 479, 591 | D | same type swap at two `option` sites | D24B | n | - |
| 11 | hooks/use-knowledge-request.ts (+3/-42 = 45) | 85, 355-358 | A | `useUpdateKnowledge.mutationFn` stops building the upstream request body (named fields, `isPipelineParserConfig/normalizeParserConfig`); the caller builds the whole body, only `kb_id` is stripped. Affects every dataset save and rename (callers: `useRenameDataset`, `useSaveDatasetSetting` `setting/hooks.ts:84`, fork `saving-button.tsx:51`, 10 callers by CodeGraph). `normalizeParserConfig` now has no non-test caller (dead upstream code). | D24A ("the fork create body", save writer; pin `setting/hooks.test.tsx`, row 27) | n (upstream did not touch the file) | restore upstream `mutationFn`; fork-owned `useUpdateForkKnowledge` (new fork file in `pages/dataset/setting/fork-profile/`) sends the fork body through `knowledge-service.updateKb`; `saving-button.tsx` and rename use it; upstream `hooks.ts` path untouched |
| 12 | hooks/use-llm-request.tsx (+88/-1 = 89) | 46, 51, 755-840 | A | appended hook `useSelectLlmOptionsByModelType` (86 lines, provider-grouped options per model type incl. `vision_retrieval/vision_rerank`); sole caller `fork-profile/configuration/common-item.tsx:292` (`VisionRagSettings`) | D24A | n (upstream did not touch; end-of-file append is conflict-prone if upstream appends) | move to fork-owned `pages/dataset/setting/fork-profile/use-llm-options-by-type.ts`; import `getRealModelName/buildModelValue/useFetchAllAddedModels` from upstream; upstream file returns to byte-identical |
| 13a | interfaces/database/document.ts (+3 = 3) | 9-11 | C | `IApplyDatasetParserConfigResult.reparse_required_documents` | L38 (result field; pin `TestApplyDatasetParserConfigHandlerReportsReparseRequired`) | upstream edits the same file at 55-61, 82-94 (removes `html4excel`, `task_page_size`, `raptor`, `graphrag`, `Raptor`, `GraphRag`); lab hunk at 9 is clear: clean merge, but see F1 | - |
| 13b | interfaces/database/document.ts (+7 = 7) | 83-89 | A | fork document-config keys on `IParserConfig` (`enable_vision_rag`, `vision_batch_size`, `vision_page_dpi`, `artifact_enrichment_enabled`, `artifact_heading_prefix_enabled`) | D24B (document list answers fork config as `parser_config`) | adjacent to upstream's deletion at 82-94 (the `interface Raptor/GraphRag` block right after `IParserConfig`): textual neighbours, git merged clean | fork-owned `interfaces/database/fork-document.ts`: `export interface IForkParserConfig extends IParserConfig {...}`; fork components use it; upstream file untouched |
| 14 | services/document-ingest-adapter.ts (+3 = 3) | 4-5, 13 | D | `enable_vision_rag?` on `DocumentIngestOption` and the payload type | D24B | n | - |
| 15 | services/document-ingest-adapter.test.ts (+16 = 16) | 25-40 | D | test P4: vision toggle carried in the parse request | D24B | n | - |
| 16 | services/knowledge-service.ts (+10/-1 = 11) | 362-363, 461-470 | D | `listSymbolMaps` (GET `/symbol_maps`) and `ForkDocumentParserBody` type, widened `changeDocumentParser` data | D24A / D24B | upstream edits at 160, 261-268, 318 (chunk image mode, comment): clean | - |
| 17 | utils/api.ts (+1 = 1) | 163 | D | endpoint `symbolMaps` | D24A | upstream edits at 47, 516, 551 only: clean | - |

### 1.3 locales/en.ts

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 18a | en.ts 495 (1) | A | `applyVisionRagSettings` (reparse vision checkbox label) | D24B | n | see 18b |
| 18b | en.ts 701-800 (100) | A | 68 fork keys inserted right after `knowledgeConfiguration: {`: artifact enrichment/grouping, element grouping, `graphRag*` (21 settings), enrichment override, heading prefix, `forkRunRefusal*`, `forkUnavailable*` | D24A / D24B / S5 | upstream edits en.ts at 659/689 (deletes `taskPageSize*`, `html4excel*`), many other hunks; lab insertion point is a hot spot (top of a section upstream edits); clean now. No key collisions with upstream's 43 new keys (checked by key name). Only `en.ts` is touched; zh/ja/de untouched (web/AGENTS.md:83 allows that) | fork-owned `locales/fork-en.ts` merged where `locales/config.ts` already merges the enterprise overlay (`merge(base, private)`, web/AGENTS.md:52-53): one hook line in config.ts, upstream en.ts byte-identical |
| 18c | en.ts 897-900 (4) | C | `forkParserSettingsChangeWarning`, `forkParserSettingsAppliedSkipped` | L38 | n | - |

### 1.4 pages/dataset/dataset/

| # | File | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|---|
| 19 | change-parser-dialog.tsx (+24/-1 = 25) | 3-7, 12, 22, 27-43 | D | on `fork_profile` renders fork `ChunkMethodDialog` (17-line dispatch + props passthrough) | D24B | n | - |
| 20 | change-parser-dialog.test.tsx (+44/-2 = 46) | 8-21, 134-139, 176-193, 246, 320-336 | D | mocks and pins for the dispatch | D24B | n | - |
| 21a | dataset-action-cell.tsx (+10/-1 = 11) | 24-25, 41, 47, 51, 88-91 | D | imports, optional `showEnrichmentOverrideModal` prop, callback | D24B / S5 | n | - |
| 21b | dataset-action-cell.tsx | 145-158 | A | inline per-row Sparkles button (enrichment override), 14 lines of JSX | D24B / S5 | n | slot prop `extraActions?: ReactNode` rendered once; button lives in fork-owned `fork-profile/enrichment-override-button.tsx`, columns hook passes it |
| 22 | dataset-table.tsx (+21 = 21) | 39-40, 92-100, 106, 219-227 | D | `useEnrichmentOverride()` call, dialog render, prop pass | D24B / S5 | n | could collapse to one `<ForkDocumentDialogs/>` (optional) |
| 23 | parsing-status-cell.tsx (+3/-4 = 7) | 16, 170, 314 | D | `DocumentIngestOption` type, passes `enable_vision_rag` to `ReparseDialog` | D24B | n | - |
| 24 | parsing-status-cell.test.tsx (+32/-2 = 34) | 8-12, 218-241 | D | test: vision flag to the reparse dialog and back | D24B | n | - |
| 25 | reparse-dialog.tsx (+63/-18 = 81) | 2-8, 18-24, 30-67, 87-97, 114 | A | vision checkbox form field inside the upstream dialog (state, `visionOption` payload rule, form fields, replaces `console.log` submit) | D24B ("reparse vision toggle") | n | `ReparseDialog` accepts `extraFields?: FormFieldConfig[]` + `extraDefaults`/`pickOption` from the caller; fork-owned `fork-profile/reparse-vision-field.ts` builds them; upstream dialog keeps one generic prop |
| 26 | use-change-document-parser.ts (+31/-14 = 45) | 3-20, 39-56, 73-74, 108 | D | `isForkProfile` branch to `useSetForkDocumentParser`, skip the reparse modal on a fork dataset. The ternary re-indents the upstream call (about 14 of the 45 lines are formatting) | D24B | n | early `if (isForkProfile) return forkSave(...)` shrinks the diff to about 12 lines |
| 27 | use-change-document-parser.test.tsx (+13 = 13) | 25-37 | D | mock of the fork hook | D24B | n | - |
| 28 | use-dataset-table-columns.tsx (+11 = 11) | 14, 26, 33, 42, 55-59, 271, 286 | D | passes the enrichment-override callback on fork-profile datasets only | D24B / S5 | n | - |
| 29 | use-run-document.ts (+2/-1 = 3) | 6, 29 | D | `DocumentIngestOption` type | D24B | n | - |

### 1.5 pages/dataset/setting/, pages/datasets/

| # | File | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|---|
| 30 | setting/apply-parser-config-dialog.tsx (+19/-3 = 22) | 10-12, 19, 24, 39-47, 59-63 | C | `variant: 'upstream' \| 'fork'`, skipped-count message, fork warning title | L38 | n | - |
| 31 | setting/hooks.test.tsx (+20 = 20) | 71-90 | A | test "saves operator-keyed configs as they are" pins row 11's behavior | D24A | n | follows row 11 |
| 32 | setting/index.tsx (+22 = 22) | 22, 40, 54-74 | D | `DatasetSetting` becomes a dispatcher (`settingPageOf`: fork page vs `UpstreamDatasetSetting`); upstream component renamed at its `export default function` line | D24A ("settings form chosen by the detail's fork_profile") | upstream moved the `<LinkDataSource/>` block inside the renamed function body (340-394): same function, different lines than the rename, clean. The rename line is a hot line for any upstream edit of the signature | - |
| 33 | datasets/dataset-creating-dialog.tsx (+25/-89 = 114) | 1-32, 37-66, 104 | A | replaces the upstream create form (zod schema with `parse_type/parser_id/pipeline_id`, `ParserTreeSelect`, `useParserSelectHandler`) by the fork's `chunk_method` form; every dataset created in the lab web goes through it | D24A ("fork create body"; lab API creates every dataset with the fork profile, comment at the top of the file) | n (upstream did not touch) | keep the upstream dialog; fork-owned `fork-profile/creating-form.tsx`; one switch where the dialog form is rendered (`datasets/index.tsx` import site) chosen by one lab constant; the upstream file returns to byte-identical (also restores the upstream pipeline create path, dead in the lab) |

### 1.6 pages/next-chats/

| # | File | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|---|
| 34a | chat-prompt-engine.tsx (+4 = 4) | 5, 14, 34, 67 | D | imports and `hasVision` | D24B | n | - |
| 34b | chat-prompt-engine.tsx | 152-179 | A | inline block: `rerank_blend_alpha` slider, `answer_faithfulness_check` switch, `conversation_memory_context_size` slider with long hard-coded English tooltips (outside i18n, contrary to web/AGENTS.md:13/81), then `{hasVision && <VisionChatRetrievalSettings/>}` | D24B (chat vision panel, RC-38) | upstream did not touch | one `<ForkChatRetrievalSettings/>` hook (fork-owned `app-settings/fork-chat-retrieval-settings.tsx`) containing the three controls and the vision panel; tooltips move to `fork-en.ts` |
| 35a | chat-settings.tsx (+4/-1 = 5) | 33-39 | D | imports of fork helpers | D24B / L37-RC37 | upstream rewrote this file's JSX and removed the `hasSingleChatBox` prop and `useTranslation` (+34/-92); lab hunks are in the submit logic above the return: clean | - |
| 35b | chat-settings.tsx (+23 = 23) | 120-142 | A | in submit: `withRemovedLlmSettingKeys(...)` (RC-37) and the `rerank_blend_alpha` dirty/stored rule (RC-38) | L37-RC37 for the null removal; D24B / RC-38 for the alpha rule | medium: same function upstream edits nearby | one fork-owned `prepareChatLlmSettingForSave(form, data, values)` in `app-settings/llm-setting-put-body.ts` (already fork-owned), one call line in chat-settings.tsx |
| 35c | chat-settings.tsx (+7/-1 = 8) | 146-150, 213 | D | `savedChatModelType(...)`, `buildChatLlmSettingFormValues(...)` | D24B (B5 shape) | n | - |
| 36 | use-chat-setting-schema.tsx (+3/-5 = 8) | 1-3, 15, 95 | D | `ChatLlmSettingFieldSchema` (fork schema) in place of `LlmSettingFieldSchema` | D24B ("chat-only llm_setting schema") | n | - |
| 37 | chat-box/next-multiple-chat-box.tsx (+4/-4 = 8) | 62, 173, 179-183 | C | multi-model card Apply sends removed keys as null via `withRemovedLlmSettingKeys` | L37-RC37 (names "the multi-model card's Apply") | upstream edited 202-221 and 359-361 (layout classes): clean | - |
| 38 | chat-box/next-multiple-chat-box.test.tsx (+6/-3 = 9) | 164, 179-181, 190, 203 | C | pins the null-removal body | L37-RC37 | n | - |

## 2. Upstream files the lab deleted (5)

| # | File (lines at MB) | Deleted by | Why | Upstream changed since MB? (merge outcome) | Replacement recorded? |
|---|---|---|---|---|---|
| D1 | internal/dao/mysql_session.go (38) | 73473a870 "fix(lab): D14 rc2 review r1 ... dead sync lock removed" | only user was `acquireSyncDocumentLock`; helper opens a one-connection `*sql.DB` for a MySQL named lock | no (`git diff MB origin/main` empty): clean delete | recorded as a removal in L36 (go_lab_rebase_prompt.md:2572-2575), with the open check "upstream's sync scenarios against the L32 design" |
| D2 | internal/dao/mysql_session_test.go (42) | 73473a870 | follows D1 | no | same |
| D3 | internal/service/document/sync_document_lock.go (68) | 73473a870 | upstream's per-document named lock "blended into the lab's L32 rewrite and deadlocked `TestSyncUpsertInterleavedAttemptsCommitOnePair`" | no (origin/main still carries the file and its call at `sync_document.go:82`; unchanged since MB) | L36 line 2572; replacement = L32 plan-before-purge / per-document run lease (L24). The lab's `sync_document.go` (modified 289/137) no longer calls it; if upstream edits `sync_document.go`, that file (another batch) is the conflict site, not these |
| D4 | internal/service/document/sync_document_lock_test.go (85) | 73473a870 | follows D3 | no | same |
| D5 | internal/admin/default_admin_password_test.go (185) | 0aef34f67 (D15 rc3 merge, 2026-11-03; `git log MB..HEAD -- path` shows nothing because MB is upstream's v1.0.0 commit and the deletion is in a lab merge: use `git log -m`/no range) | the lab runs the fork's admin bootstrap (`internal/admin/bootstrap.go`, L33); upstream's test (7763d0b2e, #20562, 7 tests of `configuredSuperuser*` and the bootstrap password file) pins upstream's `service.go` functions | file unchanged since MB (clean delete); but upstream changed `admin/service.go`, `stub.go`, `user_delete.go` (E1 conflict files) | L33 (rebase_prompt.md:2354-) is the replacement and `internal/admin/bootstrap_test.go` carries the pins; **the deletion itself is not named in L33**; no note says "do not restore default_admin_password_test.go" |

Total class E: 5 files, 418 lines at MB (class E = deletion; D1-D4 remove an upstream concurrency protection, see F3).

## 3. Build and deploy files

| # | File | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|---|
| 39 | build.sh (+5 = 5) | 1159-1163 in `run()` | C | `--migrate` before `--run` starts any mode | L18-migrate-first (go_lab_rebase_prompt.md:949-951) | upstream rewrote build.sh (+240/-120): `run()` moved to line 1271 and its body is unchanged around the anchor (`cd "$PROJECT_ROOT"` then "admin_server must be running..."); git auto-merges. Upstream now derives `PDF_OXIDE_VERSION`, `OFFICE_OXIDE_VERSION`, `PDFIUM_STATIC_VERSION` from go.mod (`go_module_version`, `pdfium_static_version`) instead of fixed literals: see F2 | - |
| 40 | docker/entrypoint.sh (+4/-3 = 7) | 120-126 | C | `go_backend_enabled` also true for `ENABLE_TASKEXECUTOR` (ingestor) so migrate runs first | L18-migrate-first ("any enabled mode, the ingestor included") | upstream did not touch docker/*.sh | - |
| 41 | docker/launch_backend_service.sh (+4 = 4) | 289-295 | C | migrate also when the API is not started but a Go mode is (`API_PROXY_SCHEME=go`) | L18-migrate-first ("any Go mode") | n | - |
| 42 | go.mod (+1/-1 = 2) | 87, 252 | D | `golang.org/x/sys` promoted from indirect to direct (imported by `internal/forkquery/worker/process_linux.go:7`) | none needed (go tooling; `go mod tidy` outcome) | upstream edits the neighbouring `require` lines (`x/net` 0.62.0, purego, efp, office_oxide 0.1.17, pdf_oxide 0.3.78, excelize, opensearch, mscfb); auto-merged clean, but the lab's `x/sys` line placement is within 3 lines of upstream's `x/net` change at 85 | - |

## 4. Totals

| Class | Rows | Lines | Notes |
|---|---|---|---|
| A | 14 (1, 4a, 4b, 11, 12, 13b, 18a, 18b, 21b, 25, 31, 33, 34b, 35b) | 682 | 126 of these are tests that follow their subject; 100 are fork locale strings |
| B | 0 | 0 | no lab hunk fixes an upstream bug in these files |
| C | 8 (13a, 18c, 30, 37, 38, 39, 40, 41) | 62 | web 46 (L37, L38), build/deploy 16 (L18) |
| D | 29 (2, 3, 5-10, 14-17, 19, 20, 21a, 22-24, 26-29, 32, 34a, 35a, 35c, 36, 42) | 333 | minimal hooks, type swaps, `disabled` props, dispatches; row 26 is inflated by about 14 formatting lines |
| E | 5 files | 418 (at MB) | group 2, deletions |
| UNRESOLVED | 0 | 0 | |

Web only: A 682, C 46, D 331 = 1,059 lines (numstat total of the 38 files; the design's 1,149 counted one more file).
Rows counted per numbered row above (22 web A+C+D rows are in section 1 tables; each lettered sub-row counted once).

### NONE-invariant list (no L-section; ledger record only)

Rows with no invariant in go_lab_rebase_prompt.md and only a ledger/commit owner: 1, 2, 3, 4a, 4b, 5-12, 13b, 14-29, 31-36 (owners D24A/D24B/S5 are
ledger entries, not rebase-prompt invariants). Rows with **no owner at all (NONE)**: row 42 (go.mod x/sys promotion; mechanical). Strictly
NONE count: 1 row (42). Invariant-less but ledger-owned: 38 web rows. Group 2: D1-D4 have a short L36 note; D5 has no note that names the deletion (F4).

## 5. Findings

F1 (merge break, clean merge does not build): upstream **deleted** `web/src/components/excel-to-html-form-field.tsx` (and removed `html4excel`, `task_page_size`, `raptor`, `graphrag` from `IParserConfig`, and the `taskPageSize*`/`html4excel*` locale keys). Two fork-owned files import it: `pages/dataset/dataset/fork-profile/chunk-method-dialog/index.tsx:32` (renders at :119) and `pages/dataset/setting/fork-profile/configuration/naive.tsx:7` (renders at :70). Neither is touched by upstream, so the merge is clean and `tsc`/vite then fail. Fix: the fork owns its copy of the component and the two locale keys (`html4excel`, `html4excelTip`) in `fork-en.ts`; also check `IParserConfig` consumers in `chunk-method-dialog/index.tsx` (reads `parserConfig.enable_children/children_delimiter`, zod fields `task_page_size/html4excel/raptor`) and the `html4excel` field in `interfaces/database/dataset.ts` (E2 file). Checked all 27 upstream-deleted web files against every lab-owned/lab-modified importer: this is the only hit. No `tsc` run (read-only unit): the `IParserConfig` field removals are the remaining unverified compile risk.
F2 (changes that affect every build): upstream `build.sh` now takes native pins from `go.mod` (pdf_oxide 0.3.73 to 0.3.78, office_oxide 0.1.16 to 0.1.17, pdfium via `pdfium_static_version`). The merge moves the lab's native static libs to new pins (re-download; lab rule: a separate `GO_LAB_BUILD` root per pin set, `rc2 build.sh wipes native cache`). Not a conflict, a deploy cost to plan in the merge plan.
F3 (stale/open invariant item): D1-D4 remove upstream's per-document sync lock; L36 records the removal with "Open: check upstream's sync scenarios (concurrent revision acks, metadata across revisions) against the L32 design", still open. The next merge will not warn (upstream unchanged), so the removal stays silent unless the open check is closed.
F4 (undocumented deletion): `default_admin_password_test.go` (D5) is deleted but L33 does not say so; upstream's `admin/service.go` changed (E1) and will bring new bootstrap tests next to it. Add one line to L33: the test file stays deleted, its pins live in `bootstrap_test.go`.
F5 (changes affecting every dataset): row 33 (create form is fork-only for every dataset created in the lab web), row 11 (`useUpdateKnowledge` no longer builds or normalizes any request body, so the upstream-profile save and rename now pass raw params; only safe because no upstream-profile dataset exists in the lab), row 32 (settings page dispatch). All ruled by D24A, none has a rebase-prompt invariant, so a future upstream edit of these three files has no stated tie-break.
F6 (frontend outside recorded decisions): none of the 38 files is outside D24A/D24B/S5/L37/L38 (the web slices are all ledger-recorded and deployed). Convention gaps, not decision gaps: row 34b hard-codes long English tooltips and "Vision RAG enabled"/"Hybrid Rerank Blend Alpha" labels in TSX (web/AGENTS.md:13, 81 require react-i18next); row 4a hard-codes the "Vision RAG enabled" title.
F7 (no web invariant): go_lab_rebase_prompt.md has no section for the web seams (D24A/D24B); only L37 and L38 mention web files. Rebase-time verification of rows 11, 21b, 25, 32, 33 depends on ledger prose and the Jest pins. Suggest one invariant (L44) "Fork web seams" listing the dispatch points: `setting/index.tsx` `settingPageOf`, `change-parser-dialog.tsx`, `dataset-creating-dialog.tsx`, `use-knowledge-request.ts`.
F8 (dead upstream code): `normalizeParserConfig`/`isPipelineParserConfig` in `hooks/parser-config-utils.ts` have only test callers after row 11; AGENTS.md "prefer deletion" applies if the untangle does not restore the upstream mutationFn.

## 6. Impact checked

- CodeGraph callers: `useUpdateKnowledge` (10 callers, incl. `useRenameDataset`, `useSaveDatasetSetting`, fork `saving-button.tsx`), `useSelectLlmOptionsByModelType` (sole caller `fork-profile/configuration/common-item.tsx:292`), `useSelectedDatasetsHaveVision` (sole production caller `chat-prompt-engine.tsx:67`), `normalizeParserConfig` (test files only), `ExcelToHtmlFormField` (callers: fork `ChunkMethodDialog`, `NaiveConfiguration`), `InputForm` (name collides with a Go method; the web dialog's caller was not resolved by CodeGraph, so row 33's switch site `datasets/index.tsx` is by reading, not by graph).
- Serena `find_referencing_symbols` not used: no callback/method-value sites involved (React props followed by CodeGraph JSX edges).
- Upstream-deleted web files (27) cross-checked against every lab-modified or lab-added importer by exact alias path; upstream's `buildModelTree` signature change checked against HEAD callers (`model-tree-select.test.tsx:50` passes `undefined` as the old 3rd argument, an upstream test upstream will update; `layout-recognize-form-field.test.tsx:29` stubs it).
- Upstream locale additions (43 keys) compared to the lab's 68 added keys by name: no collision.
- Not done (read-only unit): no `tsc`, Jest or lint; compile claims in F1 are from imports and diffs, not a build.
