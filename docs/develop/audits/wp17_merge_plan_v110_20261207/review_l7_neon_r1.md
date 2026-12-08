# WP17 U3 layer 7: Neon diff review r1 (agy gemini-4-neon-high, 2026-12-08)

Run: default mode + read-only allowlist (`/tmp/claude-1000/s/071187410952/scratchpad/neon/settings.json`), `--sandbox`,
`--add-dir` worktree and scratchpad, stream-json. Diff `git diff d2e4d21b2 2e9e2e0ae` (33 files, 1293 lines; checked:
33 `diff --git` headers, not RTK-condensed). Reference copies `start/`, `head/`, `tag/` = complete `web/src` +
`internal/entity` of d2e4d21b2, 72032afa8, 43ee1ef65 (hash-checked against `git rev-parse`). Brief: `scratchpad/neon/brief.md`
(questions 1a-1e production correctness, 2 pins, 3 non-pin test changes).

## Quality report (lead)
- 719 s, rc 0, 299 tool calls. 11 tool errors, all reads of nonexistent files, 0 denials. Tree 2e9e2e0ae and
  `git status --porcelain` unchanged before/after.
- `search_web` calls: 0 (the name appears only in the advertised tool list).
- Findings 3 (1 Medium, 2 Low), plus 7 PASS units:
  - F1 (golden not exhaustive over bits): VALID. `bits` is hand-listed (`model_type_names_test.go`); `types.go:31-60`
    has 11 `iota` bits; a 12th bit with a `HumanReadable` name passes unseen.
  - F2 (hook pin): VALID, both parts. The fixture is one `vision_retrieval` model, so dropping the
    `model.model_type.includes(modelType)` filter (`use-llm-request.tsx:871`) stays green; the expected value is
    computed with `buildModelValue`, the function the pin guards the import of.
  - F3 (create-dialog pins): PARTLY VALID. (1) no single-Save cell after upstream → fork: a real cell, low value
    (the footer is `kind === 'fork' &&`, stateless); (2) `toBeDisabled` does not tell `loading` from `disabled`:
    true, accepted as is; (3) header comment line 21 cites `db1cd5929`: stale only if v1.1.0's form sends other
    bodies (`git diff db1cd5929 43ee1ef65` on the dialog is +73/-52), to be checked, not assumed.
- PASS claims checked by the lead: 1b (`useResourceTenantId` body == HEAD `useOwnerTenantId`, both
  `knowledgeBase?.tenant_id`, `knowledge-base-context.tsx:37-39`); 1e (no production caller passes `disabled` to
  `SliderInputFormField`); 1c by a literal sweep the run did not do (it made 0 `run_command` calls and wrote
  "rather than raw text grep due to tool limits", although `command(grep)` was allowed; the brief's "prefer file
  tools" likely read as a ban): every remaining non-test `'vision'`/`'image2text'` literal is in a file
  identical to the tag (`setting-model/*`, `template-retrieval-binding.ts`; `constants/knowledge.ts` differs from
  the tag only by the lab's two `Vision*` enum members).
- False claims: none about the code. One self-imposed limit, mis-stated as a tool limit (above).
- Unique finds: F1 and F2(1) (surviving-mutant shapes on new pins). Nothing found by the lead that it missed in the
  asked scope.

## Lead rulings (2026-12-08)
- **F1: fix.** Sweep every bit position of `ModelType` (`1<<k` for k in 0..62): a bit with a non-empty
  `HumanReadable()` must be in `bits`, and every `bits` entry must be single-bit. Mutant: add a 12th constant in a
  scratch copy with a name → red.
- **F2: fix.** Add a model of another type (e.g. `['chat']`) to the fixture and assert it is absent from
  `vision_retrieval` (mutant: drop the filter line → red); assert the composite value as a literal string. The
  literal must be what `buildModelValue` produces today (read it, do not guess).
- **F3: (1) accepted, no change** (revised after the advisor's walk-through): the footer depends only on the
  current `kind`, so the guard-drop mutant gives two Saves only in upstream kind, which the existing upstream cells
  catch; a round-trip cell has no mutant of its own. Round 2d runs that mutant once to show which cells go red;
  **(2) accepted, no change**; **(3) check, then word:** if v1.1.0's form sends the same bodies the goldens hold, say "as upstream's form
  sends them (goldens taken at db1cd5929, unchanged at v1.1.0)"; if it does not, stop and report to the lead (that
  would be a golden drift, not a comment fix).
- Round 2d is test-only (three test files), scratch-copy mutants, then Neon r2 on the 2d diff (the last round of
  the cap).

---

VERDICT: SHIP WITH FIXES

---

UNIT: [model_type_names_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/entity/model_type_names_test.go) (Q2)
VERDICT: FIX
SEVERITY: MEDIUM
REASON: Covers all 11 current `ModelType` bits (`ModelTypeChat` `1<<0` through `ModelTypeScoring` `1<<10`), and pins each single-bit `HumanReadable()` output against [model_type_names.json](file:///home/jo/rf/ragflow_go-wp17/internal/entity/testdata/model_type_names.json). However, `bits` is a hand-maintained map with no exhaustiveness sweep over bit positions: INFERRED that adding a 12th `ModelType` bit (`1<<11`) in [types.go](file:///home/jo/rf/ragflow_go-wp17/internal/entity/types.go) and handling it in `HumanReadable()` leaves this test green without updating `bits` or the golden JSON.
EVIDENCE: [model_type_names_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/entity/model_type_names_test.go#L45-L68), [types.go](file:///home/jo/rf/ragflow_go-wp17/internal/entity/types.go#L31-L60), [types.go](file:///home/jo/rf/ragflow_go-wp17/internal/entity/types.go#L112-L151), [model_type_names.json](file:///home/jo/rf/ragflow_go-wp17/internal/entity/testdata/model_type_names.json#L1-L13)
SCOPE: [model_type_names_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/entity/model_type_names_test.go) — add a bit-sweep check (e.g., assert `len(ModelType(^0).HumanReadable()) == len(bits)` or iterate single bits `1 << k` and fail on any unlisted bit that `HumanReadable()` names).

UNIT: [use-select-llm-options-by-model-type.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/__tests__/use-select-llm-options-by-model-type.test.tsx) (Q2)
VERDICT: FIX
SEVERITY: LOW
REASON: Pins the restored `buildModelValue` import (INFERRED: removing the import throws `ReferenceError` during `groupOptionsByModelType`). Two ways it stays green while behaviour breaks: (1) the fixture has only one model (`vision_retrieval`), so INFERRED that breaking or removing `if (!model.model_type.includes(modelType)) return acc;` keeps the test green; (2) expected `value` is computed via `buildModelValue(...)` instead of a literal string, so INFERRED that a format regression inside `buildModelValue` changes both sides in lockstep.
EVIDENCE: [use-select-llm-options-by-model-type.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/__tests__/use-select-llm-options-by-model-type.test.tsx#L25-L75), [use-llm-request.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/use-llm-request.tsx#L871-L888)
SCOPE: [use-select-llm-options-by-model-type.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/__tests__/use-select-llm-options-by-model-type.test.tsx) — include a non-`vision_retrieval` model in the mocked list and assert the literal composite value string `'jinaai/jina-embeddings-v4@jina-runtime@HuggingFace'`.

UNIT: [dataset-creating-dialog.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/datasets/__tests__/dataset-creating-dialog.test.tsx) (Q2, Q3)
VERDICT: FIX
SEVERITY: LOW
REASON: The two new `loading` tests pin single-Save-button rendering (`getByRole` fails on >1 match) and `loading` propagation for initial `fork` and `fork -> upstream` (in OSS, `useDatasetCreatingParserConfig` stub returns `{ loading: false }`, so INFERRED `loading` is the sole driver of `ButtonLoading`'s `disabled` state). Gaps: (1) neither Save/loading pin switches back `upstream -> fork`, so INFERRED a round-trip footer bug would stay green; (2) `toBeDisabled()` does not distinguish `loading={loading}` from `disabled={loading}` (no spinner assertion on fork's button); (3) header comment at line 21 still cites `db1cd5929` instead of `v1.1.0`. Non-pin change (Q3): `UpstreamDialogSha256` and test title updated to v1.1.0 (`f9b955b4...` -> `d3ec4bc3...`) — mechanical re-anchor per settled ruling, not a weakening.
EVIDENCE: [dataset-creating-dialog.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/datasets/__tests__/dataset-creating-dialog.test.tsx#L21), [dataset-creating-dialog.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/datasets/__tests__/dataset-creating-dialog.test.tsx#L81-L84), [dataset-creating-dialog.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/datasets/__tests__/dataset-creating-dialog.test.tsx#L220-L250), [use-dataset-creating-parser-config.ts](file:///home/jo/rf/ragflow_go-wp17/web/src/ee-stub/pages/datasets/use-dataset-creating-parser-config.ts#L10-L15), [button.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/components/ui/button.tsx#L174-L182)
SCOPE: [dataset-creating-dialog.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/datasets/__tests__/dataset-creating-dialog.test.tsx) — assert single Save (and `loading`) after an `upstream -> fork` switch and update line 21's revision comment.

UNIT: [dataset-kind-creating-dialog.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/dataset-kind-creating-dialog.tsx) (Q1a)
VERDICT: PASS
SEVERITY: NONE
REASON: Against tag's `InputForm` (`{ onOk, loading }` rendering `<form id="dataset-creating-form">` plus its own `<DialogFooter><ButtonLoading type="submit" form="dataset-creating-form" loading={loading || parserConfigLoading}>`), `DatasetKindCreatingDialog` now passes `onOk={submit}` and `loading={loading}` to `UpstreamDatasetCreatingForm` and renders its own `<DialogFooter>` only when `kind === 'fork'`. INFERRED: for `fork`, `upstream`, and every switch (`key="fork"`/`key="upstream"` unmount/remount atomically with `{kind === 'fork' && ...}`), exactly one Save renders, submits the shown form through `submit`/`onOk(data ?? {}, kind)`, and receives `loading`.
EVIDENCE: [dataset-kind-creating-dialog.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/dataset-kind-creating-dialog.tsx#L79-L143), [tag/dataset-creating-dialog.tsx](file:///tmp/claude-1000/s/071187410952/scratchpad/neon/tag/web/src/pages/datasets/dataset-creating-dialog.tsx#L34-L36), [tag/dataset-creating-dialog.tsx](file:///tmp/claude-1000/s/071187410952/scratchpad/neon/tag/web/src/pages/datasets/dataset-creating-dialog.tsx#L139-L197)
SCOPE: None.

UNIT: `useResourceTenantId` & `resourceTenantId` in fork-profile files (Q1b)
VERDICT: PASS
SEVERITY: NONE
REASON: `useResourceTenantId` in worktree's [knowledge-base-context.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/contexts/knowledge-base-context.tsx#L37-L39) is byte-identical in body (`useKnowledgeBaseContext().knowledgeBase?.tenant_id`) to `useOwnerTenantId` in `head/`. `DatasetWrapper` populates `KnowledgeBaseProvider` from `useFetchKnowledgeBaseConfiguration()` identically to `head/`, and both `DatasetWrapper` and `DatasetSetting` wrap `ForkProfileDatasetSetting` in `ModelResourceTenantIdContext` (`tenant_id`) and `ModelResourceAccessUserIdContext` (`user_id || null`). INFERRED: every caller receives the exact same dataset `tenant_id` as `head/`, including for a dataset shared to a non-owner. All receiving components accept the passed prop: all 7 configuration files pass `resourceTenantId` to `ForkLayoutRecognizeFormField` -> `LayoutRecognizeFormField` (`resourceTenantId?: string` -> `useModelTree({ resourceTenantId })`); `general-form.tsx`, `graph-rag-form-fields.tsx`, and `common-item.tsx` pass `ownerTenantId` to `EmbeddingModelItem`/`LLMModelItem`/`ModelTreeSelect`, which accepts both `resourceTenantId` and `ownerTenantId` (`resourceTenantId ?? ownerTenantId`). No `useOwnerTenantId` callers remain.
EVIDENCE: [knowledge-base-context.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/contexts/knowledge-base-context.tsx#L37-L39), [head/knowledge-base-context.tsx](file:///tmp/claude-1000/s/071187410952/scratchpad/neon/head/web/src/pages/dataset/contexts/knowledge-base-context.tsx#L37-L39), [dataset/index.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/index.tsx#L47-L50), [dataset/setting/index.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/index.tsx#L75-L83), [fork-layout-recognize-form-field.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/components/fork-layout-recognize-form-field.tsx#L12-L22), [layout-recognize-form-field.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/components/layout-recognize-form-field.tsx#L70-L93), [model-tree-select.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/components/model-tree-select.tsx#L244-L248), [model-tree-select.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/components/model-tree-select.tsx#L304-L306)
SCOPE: None.

UNIT: [vision-chat-retrieval-settings.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/next-chats/chat/app-settings/vision-chat-retrieval-settings.tsx) & [chat-llm-setting-schema.ts](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/next-chats/chat/app-settings/chat-llm-setting-schema.ts) (Q1c)
VERDICT: PASS
SEVERITY: NONE
REASON: `ModelTreeSelect` -> `filterAddedModels` compares `m.model_type?.some((t) => modelTypes.includes(t))` against Go catalog `HumanReadable()` names (`ModelTypeImage2Text` -> `"vlm"` in golden), so `modelTypes={['vlm']}` matches the golden. The `savedChatModelType` comment accurately reflects `types.go:126-127` (`image2text` is `"vlm"` in the catalog) and lines 97-101 (keeps stored `llm_setting.model_type` when `llmId === stored?.llm_id`, else takes `catalogModelType || 'chat'`). Across all symbol/caller chains of `useFetchAllAddedModels`, `ModelTreeSelect`, `ModelTypeMap`, `ModelTypeToField`, `FieldToModelType`, `LlmModelType`, and model-settings consumers (`model-tree-select.tsx`, `constants/llm.ts`, `layout-recognize-form-field.tsx`, `llm-select/next.tsx` which maps `LlmModelType.Image2text` to `['vlm']`, `agent-form/index.tsx`, `use-canvas-checklist.ts`, `vision-form-fields.tsx`, `common-item.tsx`, `use-custom-model-fields.tsx`, `available-models.tsx` which maps all three `image2text`/`vision`/`vlm` -> `'VLM'`, `system-setting.tsx`), no remaining production web reader was found that compares a catalog model type to `'vision'` or `'image2text'` and would miss `'vlm'` (caveat: verified by symbol/caller traversal rather than raw text grep due to tool limits).
EVIDENCE: [vision-chat-retrieval-settings.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/next-chats/chat/app-settings/vision-chat-retrieval-settings.tsx#L166-L170), [model-tree-select.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/components/model-tree-select.tsx#L45-L70), [chat-llm-setting-schema.ts](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/next-chats/chat/app-settings/chat-llm-setting-schema.ts#L87-L102), [types.go](file:///home/jo/rf/ragflow_go-wp17/internal/entity/types.go#L112-L128), [llm-select/next.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/components/llm-select/next.tsx#L59-L67), [agent-form/index.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/agent/form/agent-form/index.tsx#L176), [use-custom-model-fields.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/user-setting/setting-model/instance-card/use-custom-model-fields.tsx#L44-L54)
SCOPE: None.

UNIT: [use-llm-request.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/use-llm-request.tsx) (Q1d)
VERDICT: PASS
SEVERITY: NONE
REASON: Restoring `buildModelValue` fixes the runtime `ReferenceError` at line 876. `useSelectLlmOptionsByModelType` has only one production caller in the worktree (`VisionRagSettings`), which reads only `allOptions[LlmModelType.VisionRetrieval]`; no production reader accesses the dropped `image2text` or `speech2text` keys.
EVIDENCE: [use-llm-request.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/use-llm-request.tsx#L50), [use-llm-request.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/use-llm-request.tsx#L876-L880), [use-llm-request.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/use-llm-request.tsx#L920-L930), [common-item.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/configuration/common-item.tsx#L291-L292)
SCOPE: None.

UNIT: [slider-input-form-field.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/components/slider-input-form-field.tsx) (Q1e)
VERDICT: PASS
SEVERITY: NONE
REASON: `disabled={disabled || field.disabled}` (placed after `{...field}` on `SingleFormSlider`, and directly on `NumberInput`) with default `disabled = false` preserves both tag's form-level read-only (`useForm({ disabled: true })` -> `field.disabled === true`) and head's prop-level disable (`disabled={true}`), matching upstream's `SliderInputSwitchFormField` pattern. Tag had no `disabled` prop and head introduced it only for `MaxTokenNumberFormField` (`disabled={grouping}` in `naive.tsx`, where `ForkProfileDatasetSetting` never disables the form); INFERRED no caller relies on `disabled={false}` overriding a disabled form field.
EVIDENCE: [slider-input-form-field.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/components/slider-input-form-field.tsx#L72), [slider-input-form-field.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/components/slider-input-form-field.tsx#L113-L139), [tag/slider-input-form-field.tsx](file:///tmp/claude-1000/s/071187410952/scratchpad/neon/tag/web/src/components/slider-input-form-field.tsx#L111-L137), [head/slider-input-form-field.tsx](file:///tmp/claude-1000/s/071187410952/scratchpad/neon/head/web/src/components/slider-input-form-field.tsx#L113-L141), [naive.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/configuration/naive.tsx#L52-L57), [llm-setting-items/slider.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/components/llm-setting-items/slider.tsx#L116-L121)
SCOPE: None.

UNIT: Remaining pins — [vision-chat-retrieval-settings.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/next-chats/chat/app-settings/__tests__/vision-chat-retrieval-settings.test.tsx), [slider-input-form-field.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/components/__tests__/slider-input-form-field.test.tsx), [dataset-action-cell.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/dataset/dataset-action-cell.test.tsx) (Q2)
VERDICT: PASS
SEVERITY: NONE
REASON: Each asserts what its name and comments state, with these bounded blind spots: (1) `vision-chat-retrieval-settings.test.tsx` mocks `ModelTreeSelect` (per settled ruling), so INFERRED a break inside `ModelTreeSelect`/`filterAddedModels` or dropping `allowClear` would stay green here (swapping the two selects' `modelTypes` or passing `['vision']` does fail); (2) `slider-input-form-field.test.tsx` covers `(false,false)`, `(true,false)`, `(false,true)` on both controls via `data-disabled` and `toBeDisabled()` (does not test `(true,true)` — only an artificial XOR mutant would survive — and checks the attribute rather than slider input events); (3) `dataset-action-cell.test.tsx` gates the negative assertion on `findByText('knowledgeDetails.info')` (non-vacuous), and pins the prop gate only (not `actionDisabled` on the override item nor columns-hook wiring, which `document-dialogs.test.tsx` covers).
EVIDENCE: [vision-chat-retrieval-settings.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/next-chats/chat/app-settings/__tests__/vision-chat-retrieval-settings.test.tsx#L35-L100), [slider-input-form-field.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/components/__tests__/slider-input-form-field.test.tsx#L48-L82), [dataset-action-cell.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/dataset/dataset-action-cell.test.tsx#L240-L269)
SCOPE: None.

UNIT: Non-pin test changes across `start/` -> worktree (Q3)
VERDICT: PASS
SEVERITY: NONE
REASON: Every changed expected value or removed/replaced assertion between `start/` and the worktree is a mechanical rename, re-anchor, or upstream-refactor adaptation — zero weakenings:
1. [document-viewer/index.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/document-viewer/index.test.tsx#L51-L67): removed `expect(mockPreviewHtmlFile).toHaveBeenCalledWith('doc-1', 'document')` and `expect(mockPreviewHtmlFile).not.toHaveBeenCalled()`, replaced with `expect(screen.getByTestId('html-previewer')).toHaveAttribute('data-url', '/api/v1/documents/doc-1/preview')`, `expect(screen.getByTestId('pdf-previewer')).toBeInTheDocument()`, and `expect(screen.queryByTestId('html-previewer')).not.toBeInTheDocument()` — mechanical adaptation to upstream replacing `previewHtmlFile` with `<HtmlPreviewer>` (strengthens the `pdf` test).
2. [chat-llm-setting-schema.test.ts](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/next-chats/chat/app-settings/__tests__/chat-llm-setting-schema.test.ts#L113-L127): changed `['chat', 'vision']` -> `['chat', CatalogVlm]` (`'vlm'` from golden) in input (line 113) and input+expected (lines 125-126) — mechanical rename.
3. [chat-settings-save.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/next-chats/chat/app-settings/__tests__/chat-settings-save.test.tsx#L93), [chat-settings-save.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/next-chats/chat/app-settings/__tests__/chat-settings-save.test.tsx#L347): changed `GroundingModel.model_type` and S2 expected `llm_setting.model_type` from `['chat', 'vision']` -> `['chat', CatalogVlm]` — mechanical rename (remaining edits in this file are harness-only: `total_datasets` -> `total`, `user_id: 'u1'`, `<ChatSettings />`, `closest('form')`).
4. [vision-chat-retrieval-settings.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/next-chats/chat/app-settings/__tests__/vision-chat-retrieval-settings.test.tsx#L78-L89): changed table entries `'vision_rerank'`/`'vision'` -> `ModelTypeNames.ModelTypeVisionRerank`/`ModelTypeNames.ModelTypeImage2Text` — mechanical rename + golden pin.
5. [dataset-creating-dialog.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/datasets/__tests__/dataset-creating-dialog.test.tsx#L83-L84): changed `UpstreamDialogSha256` from `db1cd5929` hash to `v1.1.0` hash — mechanical re-anchor per ruling.
6. [dataset-table.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/dataset/dataset-table.test.tsx#L20-L111), [document-dialogs.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/dataset/fork-profile/__tests__/document-dialogs.test.tsx#L173-L539), [dataset/setting/index.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/index.test.tsx#L38-L48), [sidebar.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/sidebar/__tests__/sidebar.test.tsx#L1-L30): harness/rename-only (`SideBar` -> `DatasetSidebar`, providers, mocks, click/menu triggers), with no removed assertions or relaxed expected values (`document-dialogs.test.tsx` E3 adds an `Info` menuitem check before `queryByTestId(...).toBeNull()`, strengthening it).
EVIDENCE: [document-viewer/index.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/document-viewer/index.tsx#L48-L65), [head/document-viewer/index.tsx](file:///tmp/claude-1000/s/071187410952/scratchpad/neon/head/web/src/pages/document-viewer/index.tsx#L37-L40), [l7.diff](file:///tmp/claude-1000/s/071187410952/scratchpad/neon/l7.diff#L400-L1293)
SCOPE: None.

---

PASSING FILES:
- [internal/entity/testdata/model_type_names.json](file:///home/jo/rf/ragflow_go-wp17/internal/entity/testdata/model_type_names.json)
- [web/src/components/__tests__/slider-input-form-field.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/components/__tests__/slider-input-form-field.test.tsx)
- [web/src/components/slider-input-form-field.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/components/slider-input-form-field.tsx)
- [web/src/hooks/use-llm-request.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/use-llm-request.tsx)
- [web/src/locales/en.ts](file:///home/jo/rf/ragflow_go-wp17/web/src/locales/en.ts)
- [web/src/locales/zh.ts](file:///home/jo/rf/ragflow_go-wp17/web/src/locales/zh.ts)
- [web/src/pages/dataset/dataset/dataset-action-cell.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/dataset/dataset-action-cell.test.tsx)
- [web/src/pages/dataset/dataset/dataset-table.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/dataset/dataset-table.test.tsx)
- [web/src/pages/dataset/dataset/fork-profile/__tests__/document-dialogs.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/dataset/fork-profile/__tests__/document-dialogs.test.tsx)
- [web/src/pages/dataset/setting/fork-profile/chunk-methods.ts](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/chunk-methods.ts)
- [web/src/pages/dataset/setting/fork-profile/components/graph-rag-form-fields.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/components/graph-rag-form-fields.tsx)
- [web/src/pages/dataset/setting/fork-profile/configuration/book.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/configuration/book.tsx)
- [web/src/pages/dataset/setting/fork-profile/configuration/common-item.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/configuration/common-item.tsx)
- [web/src/pages/dataset/setting/fork-profile/configuration/laws.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/configuration/laws.tsx)
- [web/src/pages/dataset/setting/fork-profile/configuration/manual.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/configuration/manual.tsx)
- [web/src/pages/dataset/setting/fork-profile/configuration/naive.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/configuration/naive.tsx)
- [web/src/pages/dataset/setting/fork-profile/configuration/one.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/configuration/one.tsx)
- [web/src/pages/dataset/setting/fork-profile/configuration/paper.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/configuration/paper.tsx)
- [web/src/pages/dataset/setting/fork-profile/configuration/presentation.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/configuration/presentation.tsx)
- [web/src/pages/dataset/setting/fork-profile/dataset-kind-creating-dialog.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/dataset-kind-creating-dialog.tsx)
- [web/src/pages/dataset/setting/fork-profile/general-form.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/general-form.tsx)
- [web/src/pages/dataset/setting/fork-profile/index.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/index.tsx)
- [web/src/pages/dataset/setting/index.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/index.test.tsx)
- [web/src/pages/dataset/sidebar/__tests__/sidebar.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/sidebar/__tests__/sidebar.test.tsx)
- [web/src/pages/document-viewer/index.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/document-viewer/index.test.tsx)
- [web/src/pages/next-chats/chat/app-settings/__tests__/chat-llm-setting-schema.test.ts](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/next-chats/chat/app-settings/__tests__/chat-llm-setting-schema.test.ts)
- [web/src/pages/next-chats/chat/app-settings/__tests__/chat-settings-save.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/next-chats/chat/app-settings/__tests__/chat-settings-save.test.tsx)
- [web/src/pages/next-chats/chat/app-settings/__tests__/vision-chat-retrieval-settings.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/next-chats/chat/app-settings/__tests__/vision-chat-retrieval-settings.test.tsx)
- [web/src/pages/next-chats/chat/app-settings/chat-llm-setting-schema.ts](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/next-chats/chat/app-settings/chat-llm-setting-schema.ts)
- [web/src/pages/next-chats/chat/app-settings/vision-chat-retrieval-settings.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/next-chats/chat/app-settings/vision-chat-retrieval-settings.tsx)

