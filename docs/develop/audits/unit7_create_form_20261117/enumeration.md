# Unit 7 enumeration: dataset create form offers both types (2026-11-17)

Operator decision 1 (2026-11-16, `../handover_20261116_lab_next.md` "Operator decisions" §1; decision list
`../seam_audit_20261114/all_dataset_decisions.md` #17, #18): the web create dialog lets the user choose between the
fork form (fork datasets) and upstream's form (built-in parsers and pipelines); the settings save of an
upstream-profile dataset sends upstream's normalised parameters (#18). Both are fork-only: fork code behind the fork
predicate, in fork-owned files. Work order item 7: "web plus API wiring; run both halves of the frontend-backend wire
suite".

This is the enumeration only (no code). Branch `spike/go-qdrant-rc1` at `6e85fada2`. "By reading" marks a claim
taken from source, not from an executed test or a live request. Nothing in this document was executed against the
lab stack.

## 0. Headline: #17 is not a web-only change

On the lab engine (Qdrant) the backend dispatches by **engine**, not by dataset:

1. `internal/handler/dataset.go:254` — `CreateDataset` sends every create to `CreateForkDataset` when
   `ForkSettingsMode()` (`internal/service/dataset/fork_routes.go:37-39`: `docEngine.GetType() == "qdrant"`).
2. `internal/service/dataset/crud.go:64-68` — the upstream `DatasetService.CreateDataset` refuses outright on that
   engine (`CodeServerError`, "fork-profile datasets are created through the fork's settings route").
3. `internal/handler/dataset.go:501` — every `PUT /datasets/:id` takes `UpdateForkDataset` on that engine, which
   validates with the fork's `UpdateDatasetReq` (`extra="forbid"`) and refuses component-scoped settings
   (`fork_routes.go:422-424`, `errForkSettingsPage`).
4. `internal/handler/document.go:1144, 1705` — document upload-name and PATCH take the fork path by the same engine
   test.
4a. (r2) `internal/handler/dataset.go:1040` — `CheckEmbedding` takes the fork's embedding check for every dataset.
4b. (r2) `internal/service/document/document_dataset_update.go:600` — `validateDocumentName` applies the fork's
   255-byte rule to every document (upstream: 255 runes).
4c. (r2) `document_dataset_update.go:895` — `checkRename`: on Qdrant without the indexed-chunk probe the rename
   fails closed. This is an engine-capability check, not a dataset-kind check; it applies to an upstream dataset on
   Qdrant unchanged, and the probe's "a point exists → refuse the rename" also applies to it (the Qdrant `UpdateChunks`
   cannot rewrite title fields for any dataset).
   Checked and not a unit 7 dispatch site: `crud.go:869` (`ListDatasets` reads profiles only for the listed ids, so it
   is already per dataset); `server/api/fork_models.go:22` (startup wiring of the fork model resolver);
   `admin/user_delete.go:378` (memories refused on Qdrant, rebase invariant L17: an engine capability) and `:609`
   (`dropUserChunkStore` drops per dataset on Qdrant: an engine capability, correct for both kinds).
5. A dataset without a profile row runs upstream's pipeline (`internal/ingestion/service/ingestion_service.go:1290-1293`:
   only a profile routes to `runForkDocument`), which writes through `DocEngine.InsertChunks`
   (`internal/ingestion/task/pipeline_executor.go:134, 143`, by `codegraph callers InsertChunks`). The Qdrant
   `DocEngine` rejects `CreateChunkStore` and `InsertChunks` (`internal/engine/qdrant/docengine.go:82-87`;
   `COVERAGE.md` row "reject"), and its `Search` rejects every match/vector query (`COVERAGE.md:16`).
   So an upstream-profile dataset created in the lab could be stored but **never parsed or retrieved** (by reading;
   no live run).
6. Rebase invariant L18 (`docs/develop/go_lab_rebase_prompt.md:825-831`, routing text at 2062-2064) states "on the
   qdrant engine every dataset is fork-profile"; the fork-predicate design v1.2
   (`../seam_audit_20261114/fork_predicate_design.md` §1 F3, §3 D1-D3) builds on it: fork mode is one engine-wide
   signal and "fork mode on" means every dataset has a profile. The predicate is design-only at HEAD
   (`internal/forkmode`, `internal/forkprofile` do not exist).

Consequence: offering upstream's form in the lab needs a per-dataset choice on create, per-dataset dispatch on update
and document routes, and an index/retrieval path for profile-less datasets on the Qdrant engine. That last one is the
open question Q1 (§9); this enumeration does not design it.

## 1. Impact checked

CodeGraph CLI (`codegraph callers`) in the repo root, 2026-11-17:

| Symbol | Callers (non-test) | Tests |
| --- | --- | --- |
| `InputForm` (`web/src/pages/datasets/dataset-creating-dialog.tsx:33`) | `DatasetCreatingDialog` :110 | `datasets/__tests__/dataset-creating-dialog.test.tsx:55` |
| `DatasetCreatingDialog` | `web/src/pages/datasets/index.tsx:185` (import :21) | — |
| `useSaveKnowledge` (`web/src/pages/datasets/hooks.ts:27`) | `Datasets` `datasets/index.tsx:36` | — |
| `useCreateKnowledge` (`web/src/hooks/use-knowledge-request.ts:276`) | `useSaveKnowledge` `datasets/hooks.ts:29` | — |
| `useUpdateKnowledge` (`use-knowledge-request.ts:345`) | `useRenameDataset` `datasets/use-rename-dataset.ts:13`; `useSaveDatasetSetting` `dataset/setting/hooks.ts:84`; `SavingButton` `dataset/setting/fork-profile/saving-button.tsx:52` | `hooks/__tests__/use-update-knowledge.test.tsx:17`. E6 row 11's "10 callers" counts the import edges and the test; three call sites. |
| `settingPageOf` (`dataset/setting/index.tsx:58`) | `DatasetSetting` :68 | `dataset/setting/__tests__/index.test.tsx:25, 35, 45` |
| `ForkSettingsMode` (`DatasetService`, `fork_routes.go:37`) | `CreateDataset` `crud.go:64`; `ListDatasets` `crud.go:869`; `wireForkModels` `internal/server/api/fork_models.go:22`; through the handler interface: `CreateDataset` `handler/dataset.go:254`, `UpdateDataset` :501, `CheckEmbedding` :1040 | `handler/fork_settings_test.go`, `dataset_error_response_test.go`, `fork_embedding_check_test.go` |
| `ForkSettingsMode` (`DocumentService`, `service/document/fork_document_update.go:31`) | `UpdateDatasetDocument` `handler/document.go:1705`; `uploadNameRefusal` :1144 | `handler/document_test.go` |
| `CreateForkDataset` (`fork_routes.go:201`) | handler `CreateDataset` :259 | `fork_routes_integration_test.go:201`, `fork_settings_golden_test.go:81` |
| `DatasetService.CreateDataset` (`crud.go:55`) | handler `CreateDataset` :339 | `service/dataset/create_test.go`, `empty_version_test.go`, `sdk_contract_test.go` and others (36 caller edges, mostly tests) |
| `DocEngine.InsertChunks` (`engine/engine.go:51`) | `insertChunksForIngestion`/`insertFinalChunksForIngestion` `ingestion/task/pipeline_executor.go:134, 143`; wiki/knowledge-compile writers; `nlp/datasetnav.go:879, 933, 958` | — |

Serena `find_referencing_symbols` was not run: the changed surface here is TS hooks and Go interface methods whose
callbacks CodeGraph already resolved (the `forkDatasetRoutes` interface → `DatasetService` impl links). The design
unit should run it on `onOk`/`onCreateOk` (callback props CodeGraph may miss).

## 2. Current create flow (lab HEAD): fork form only

| Hop | Where | What |
| --- | --- | --- |
| UI | `web/src/pages/datasets/index.tsx:185-189` | renders `<DatasetCreatingDialog onOk={onCreateOk} …>` |
| Form | `web/src/pages/datasets/dataset-creating-dialog.tsx:33-108` | zod `{name (min 1, trim), embedding_model (min 1, trim), chunk_method (min 1, trim)}` (:37-54); `EmbeddingModelItem` :103; `ChunkMethodItem name="chunk_method"` :104; submit passes the form values unchanged (:65-67) |
| Options | `dataset/setting/fork-profile/configuration/common-item.tsx:84-114` → `useSelectChunkMethodList` (`dataset/setting/fork-profile/hooks.ts:61-65`) → `useForkChunkMethodOptions`, minus `HiddenFields` | fork chunk methods |
| Hook | `datasets/hooks.ts:32-41` `onCreateOk` → `useCreateKnowledge` (`use-knowledge-request.ts:276-305`) → `kbService.createKb(params)` | body = form values; on `code === 0` navigate to `ret.data.id` |
| Route | `internal/router/router.go:407` `POST /api/v1/datasets` | `DatasetsHandler.CreateDataset` |
| Handler | `internal/handler/dataset.go:229-266` | fork branch (`ForkSettingsMode`) at :254: raw body + Content-Type → `CreateForkDataset`; answers `SuccessNoMessage`; returns **before** the upstream allow-list (:274-289), the billing quota check (:319-337) and the audit code fields |
| Validation | `fork_routes.go:202` `validateForkRequest(Kind DatasetCreate)` → `fork-validate.v1` worker → fork `CreateDatasetReq` (`vision_sidecar/vendor/api/utils/validation_utils.py:763-800`, `extra="forbid", strict=True`) | fields: `name`, `avatar`, `description`, `language`, `embedding_model`→`embd_id`, `permission` (me/team), `parse_type` (int 0-64), `pipeline_id`, `chunk_method`→`parser_id`, `parser_config`, `auto_metadata_config`, `ext` |
| Service | `fork_routes.go:206-331` | `forksettings.CreateDatasetBlock` (ext, auto-metadata, parser_config flatten); refuse truthy `pipeline_id` (`ErrForkPipeline`, :211); name trim/limit; tenant; tenant defaults; `parser_id` default `naive`; `forksettings.DatasetParserConfig(forkParserID, requested, llm_id, ProductionEnv)` (:237); embedding: requested `embd_id` checked (`forkEmbeddingAvailability`) and resolved to a tenant-model id (:243-262); `verifyForkVisionSelection` (:264); `GoParserID` mapping; dedupe name |
| Stored | `fork_routes.go:279-318`, one transaction | `knowledgebase`: id, name, tenant/created_by/user = tenant, `parser_id` (Go id), `parser_config` = `UpstreamParserConfig(parserID, …)` (component-scoped default), permission (default `me`), `embd_id`, `tenant_embd_id`, status valid, language/avatar/description when strings; ext columns `similarity_threshold`, `vector_similarity_weight` (:301, :347+); `fork_dataset_profile` {kb_id, profile `fork-python-v1`, parser_config = fork config} |
| Answer | `forkDatasetResponse` (`fork_routes.go`, `data["fork_profile"]` at :187) | the detail carries `fork_profile`; `settingPageOf` keys on it |

The create golden the form sends: `internal/service/dataset/testdata/fork_settings_create.json`
`{"chunk_method":"book","embedding_model":"…","name":"New manuals"}`.

## 3. Upstream's create flow (to restore): built-in parser or pipeline

Upstream's form at the upstream v1.0.0 merge parent `db1cd5929` (`eb7b95f5f^2`),
`web/src/pages/datasets/dataset-creating-dialog.tsx` (lines from that revision):

| Hop | Where | What |
| --- | --- | --- |
| Form | `db1cd5929:…/dataset-creating-dialog.tsx:35-162` | zod `{name, parse_type (ParseType, optional), embedding_model, parser_id?, pipeline_id?, pipeline_version_id?}` with `superRefine`: BuiltIn needs `parser_id`, Pipeline needs `pipeline_id` (:39-74); defaults `parse_type BuiltIn, parser_id 'general'` (:78-86); `ParserTreeSelect` with `buildParserSelectValue` + `useParserSelectHandler` (:148-162) |
| Submit | :107-113 | BuiltIn: omit `pipeline_id`, `pipeline_version_id`; Pipeline: omit `parser_id` |
| Hook, route | same `useSaveKnowledge` → `useCreateKnowledge` → `POST /api/v1/datasets` | |
| Handler | `handler/dataset.go:268-347` (only when `!ForkSettingsMode()`) | `parseJSONRequestObject`; `ext` refused; allow-list `createDatasetAllowedFields` (:453-457: name, embedding_model, parser_config, language, permission, parser_id, pipeline_id, pipeline_version_id, parse_type); unmarshal `service.CreateDatasetRequest` (`internal/service/dataset_types.go:161-176`); `parser_config` defaults `{}` when no pipeline; name required; billing apps quota |
| Service | `crud.go:55-290` | tenant membership + feature checks; `FromRequest(parse_type, parser_id, pipeline_id)` + `Resolve` (:99-104, parse_type required); `canonicalDatasetParserID`; `normalizeDatasetPipelineID` + `canvasAccessibleForUser`; `ValidateParserConfig` (drops flat keys, component-scoped only) + `NormalizeParserConfigPages`; pipeline mode requires `pipeline_version_id` (:186, `ErrPipelineVersionEmpty`); `resolvePipelineVersionID`; embedding default via `ResolveDefaultInfo`, else `verifyEmbeddingAvailability` + `ResolveInfo` |
| Stored | `crud.go:243-265` | `knowledgebase` {id, pipeline_version_id, name, user, tenant, created_by, parser_id, pipeline_id, parser_config, permission, language, embd_id, tenant_embd_id, status}; `GrantResourceOwner` in the same transaction; **no** profile row |

All web pieces it needs still exist at HEAD: `web/src/components/parser-tree-select/index.tsx`,
`web/src/hooks/use-parser-options.ts:68` (`buildParserSelectValue`), `web/src/hooks/use-parser-select-handler.ts`
(used by the upstream settings page, `dataset/setting/index.tsx:104, 143`). Note: E6 row 33 and the D24A diff
(`cf43e46ec`) show the older `ParserSelect` form; `ParserTreeSelect` and `pipeline_version_id` arrived with upstream
`2c8ca0857` after D24A. Restore from `db1cd5929`, not from `cf43e46ec~1`.

What the fork route answers to upstream's body (by reading the model): `parser_id` and `pipeline_version_id` are not
`CreateDatasetReq` fields, so `extra="forbid"` refuses with code 101 before any store read; `parse_type` alone is
accepted; a truthy `pipeline_id` would reach `ErrForkPipeline`. So today upstream's body cannot pass in the lab, and
the handler's engine switch means it never reaches `crud.go` either.

## 4. Where the UI chooses or hides a form today

- Create: no choice. `dataset-creating-dialog.tsx:31-32` comment states the assumption ("the lab API creates every
  dataset with the fork profile"); the upstream form was replaced in place (E6 row 33, D24A `cf43e46ec`).
- Settings: `dataset/setting/index.tsx:54-71` `settingPageOf(detail)`: `fork_profile` present → `ForkProfileDatasetSetting`,
  else `UpstreamDatasetSetting`. This dispatcher already handles both kinds; it is keyed on the dataset, not the engine.
- Document dialogs: `pages/dataset/dataset/use-change-document-parser.ts`, `change-parser-dialog.tsx`,
  `use-dataset-table-columns.tsx` read `fork_profile` (literal sweep) and route to fork hooks
  (`fork-profile/use-set-fork-document-parser.ts:41`).
- `web/AGENTS.md` "Backend Conventions": no runtime backend detection or per-backend branching. A form choice keyed
  on the dataset kind the user picks is not backend detection; a switch keyed on "is the lab engine Qdrant" in the
  web would be (relevant to Q3).

## 5. #18: what the update path changes

- HEAD `useUpdateKnowledge.mutationFn` (`use-knowledge-request.ts:355-358`): body = `omit(params, ['kb_id'])`. Every
  caller builds the whole body.
- Upstream (`db1cd5929`): named fields (`name`, `embedding_model`, `chunk_method`, `pipeline_id`, `avatar`,
  `description`, `permission`, `pagerank`) plus `parser_config` passed through `isPipelineParserConfig` /
  `normalizeParserConfig` (`web/src/hooks/parser-config-utils.ts:62`), plus the remaining fields. Removed by D24A
  (diff `db1cd5929..HEAD` on that file: +3/-42).
- Callers and what they send:
  - `useSaveDatasetSetting` (`dataset/setting/hooks.ts:83-120`, upstream page): applies `transformFormConfigToApi`
    per component-scoped operator, drops flat keys, clears `pipeline_id`/`pipeline_version_id` (BuiltIn) or
    `parser_id` (Pipeline), then the raw hook. Upstream relied on the hook's normalisation as well.
  - `SavingButton` (`fork-profile/saving-button.tsx:52`): the fork body (goldens `fork_settings_update_book.json`,
    `fork_settings_update_vision.json`).
  - `useRenameDataset` (`datasets/use-rename-dataset.ts:13-27`): `{kb_id, name}` for both kinds, from the list page.
- E6 row 11's fix direction: restore upstream's `mutationFn` byte-identical; a fork-owned `useUpdateForkKnowledge`
  (new file under `dataset/setting/fork-profile/`) sends the fork body; `SavingButton` uses it; rename must pick the
  hook by the dataset's `fork_profile` (the list items carry fork keys since D24A; to be confirmed for
  `fork_profile` in the list response).
- Backend: on Qdrant, `PUT` goes to `UpdateForkDataset` for **every** dataset (`handler/dataset.go:501`); a
  profile-less dataset reaches the fork's `UpdateDatasetReq` and then `updateForkDatasetPass`, which assumes a profile
  row (by reading; what it answers for a missing profile is not traced here, see D3). Upstream's normalised body
  (component-scoped `parser_config`) is refused at `fork_routes.go:422` (`componentScopedSettings`). So #18 also
  needs per-dataset dispatch on the update route, not only the web hook.

## 6. Wire suite: the lab's two halves

The suite named in the memory note (`web/src/wiring/wire-contracts.test.ts`, `test/unit_test/wiring`,
`docs/develop/wiring_contracts.yaml`) belongs to the production fork; **none of it exists in this repository**. The
lab's frontend-backend wire contract for dataset settings is the shared-golden pair from D24A
(`../vision_critical_path_20261018/r35_3b/ui_settings_impl.md`):

- Goldens: `internal/service/dataset/testdata/fork_settings_create.json`, `fork_settings_update_book.json`,
  `fork_settings_update_vision.json`.
- Frontend half (Jest asserts the web sends exactly those bytes):
  `cd web && npx jest src/pages/datasets/__tests__/dataset-creating-dialog.test.tsx src/pages/dataset/setting/fork-profile/__tests__/save-body.test.tsx --no-coverage`
  (`web/package.json` `test` = `jest --no-cache --coverage`).
- Backend half, unit tier (bodies pass the Go route's own refusals and reach the validator untouched;
  `TestForkSettingsGoldensAreTheForksRequestShape` pins the fork vocabulary):
  `bash build.sh --test ./internal/service/dataset/...` (`fork_settings_golden_test.go`).
- Backend half, integration tier (real `fork-validate.v1` validator; `//go:build integration`):
  `bash build.sh --test-integration ./internal/service/dataset/...` (`fork_routes_integration_test.go:198-201`).
- Gap: there is **no golden for upstream's create or update body**. Unit 7 needs one per upstream shape
  (§7 rows U1-U3, update rows) run by Jest and by the upstream Go route (`crud.go` tests such as
  `create_test.go`).

Commands above were not executed in this unit.

## 7. Input-shape table

Columns: form × method selection × embedding × settings. "Today" = lab HEAD on Qdrant; "Needed" = target after unit 7.

| # | Form | Selection | Embedding | Settings | Today | Needed |
| --- | --- | --- | --- | --- | --- | --- |
| F1 | fork | `chunk_method` = built-in fork method (naive, book, …) | default (form backfill) | none (create golden) | fork route, profile row | unchanged |
| F2 | fork | fork method | explicit other model | none | fork route, `forkEmbeddingAvailability` | unchanged |
| F3 | fork | fork method without fork defaults (`audio`) | any | none | refusal before any row (L18 amendment) | unchanged; options list should hide it (check `HiddenFields`) |
| F4 | fork | fork method | any | vision on in parser_config | not sendable from the create form (no field) | unchanged (settings page only) |
| F5 | fork | — | — | `pipeline_id` sent | `ErrForkPipeline` | unchanged |
| U1 | upstream | `parse_type 1` + `parser_id` (upstream built-in, default `general`) | default | none (`parser_config {}` server default) | 101 extra-field refusal (fork model) | upstream route, no profile row; Q1 decides whether it may exist on Qdrant |
| U2 | upstream | `parse_type 2` + `pipeline_id` + `pipeline_version_id` | default or explicit | none | refused | upstream route; canvas access + version checks |
| U3 | upstream | `parse_type 2`, empty `pipeline_version_id` | any | none | refused | `ErrPipelineVersionEmpty` (form should prevent: superRefine checks only `pipeline_id`) |
| U4 | upstream | BuiltIn with a parser id that is also a fork method name (e.g. `book`) | any | none | refused | must create an upstream dataset, not a fork one: the selection, not the parser id, decides the kind |
| U5 | upstream | any | embedding not available to tenant | none | — | upstream `verifyEmbeddingAvailability` message |
| R1 | rename (list page) | fork dataset | — | `{name}` | fork route | fork route |
| R2 | rename (list page) | upstream dataset | — | `{name}` | fork route (engine switch) | upstream route |
| S1 | settings save | fork dataset | — | fork body (goldens) | fork route | fork hook, fork route |
| S2 | settings save | upstream dataset, BuiltIn | — | component-scoped parser_config | refused (`componentScopedSettings`) | upstream normalised body, upstream route |
| S3 | settings save | upstream dataset, Pipeline | — | pipeline parser_config | refused | upstream route |

Each "Needed" cell is a pin in the implementation unit (one pin per cell, mutation-checked).

## 8. Defects found by reading

| ID | Origin | Finding | Evidence |
| --- | --- | --- | --- |
| D1 | lab (D24A) | An upstream-profile dataset is unreachable from the web and from the API on the lab engine: create refuses (`crud.go:64-68`) and the handler never calls it on Qdrant. This is #17 itself, recorded for completeness. | `handler/dataset.go:254`, `crud.go:64` |
| D2 | lab | Profile-less datasets on Qdrant cannot be indexed: upstream pipeline → `InsertChunks` → `unsupported`. Today unreachable (no such dataset, 27/27 profiled per predicate design F3); becomes live the moment #17 ships without Q1. | `ingestion_service.go:1290-1293`, `pipeline_executor.go:134,143`, `qdrant/docengine.go:85-87` |
| D3 | lab | The update, embedding-check, document PATCH, upload-name and document-rename name check dispatch by engine; a profile-less dataset on Qdrant would get the fork's validation and fork writers. What `updateForkDatasetPass` does without a profile row is not traced here. | `handler/dataset.go:501, 1040`, `handler/document.go:1144,1705`, `document_dataset_update.go:600` |
| D4 | lab | The fork create branch returns before the handler's billing apps quota check, and `CreateForkDataset` runs no `CheckTenant`/`CheckFeature("dataset", write)` and no `GrantResourceOwner`, which upstream's create does. In the open-source build the billing and grant paths are likely no-ops (`permission.Checker.GrantResourceOwner` returns nil for a policy without grants); in an `ee` build they would not be. Register candidate, not a unit 7 fix. | `handler/dataset.go:254-266` vs :319-337; `crud.go:85-92, 264`; `fork_routes.go:201-318` |
| D5 | upstream | Upstream's `useUpdateKnowledge` builds `requestBody` with `name` that is never destructured, so it reads the global `window.name`; it is overridden only because `params.name` stays in `additionalFields` and is spread after. A caller that sends no `name` would send `window.name` (usually `""`). Restoring upstream byte-identical restores this; upstream PR candidate. | `db1cd5929:web/src/hooks/use-knowledge-request.ts` `useUpdateKnowledge` (`name,` in `requestBody`) |
| D6 | upstream | `UpdateDataset` audits its operation as `"create_dataset"`. Present in upstream `db1cd5929:internal/handler/dataset.go:440` as well. | `handler/dataset.go:472` |
| D7 | upstream | Upstream create form's `superRefine` checks `pipeline_id` but not `pipeline_version_id`, while the backend refuses an empty version in Pipeline mode (`crud.go:186`). Whether `ParserTreeSelect` always sets a version is not checked here. | `db1cd5929` form :67-73; `crud.go:186` |
| D8 | lab (D24A) | `normalizeParserConfig` has no non-test caller since D24A (E6 row 11); it comes back to life with the #18 restore. | `web/src/hooks/parser-config-utils.ts:62` |

## 9. Open questions for the design (one-line directions)

- **Q1 (blocking).** Where do upstream-profile datasets index and retrieve in the lab: implement the Qdrant connector's
  upstream write/search surface (the planned upstream PR), a second doc engine for them, or create-only with runs
  refused by name until then? Operator ruling needed if the answer is "create-only".
- **Q2.** What marks the kind on create: the form choice sent as an explicit field, or the body vocabulary
  (`chunk_method` vs `parse_type`)? Direction: an explicit, validated discriminator; never infer from the parser id
  (U4).
- **Q3.** Who switches the dialog: one fork-owned wrapper rendering a choice and then the upstream file
  (byte-identical to `db1cd5929`) or the fork form (E6 row 33's direction), with no engine probe in the web
  (`web/AGENTS.md`).
- **Q4.** Backend dispatch: every `ForkSettingsMode` reader that decides a dataset's kind takes the fork predicate's
  per-dataset answer instead of the engine test (create: by the discriminator; the others: by the profile row):
  `handler/dataset.go:254` (create), `:501` (update), `:1040` (CheckEmbedding); `handler/document.go:1144` (upload
  name), `:1705` (PATCH); `crud.go:64` (create refusal); `document_dataset_update.go:600` (validateDocumentName).
  Readers that stay engine-wide: `crud.go:869` (already per dataset), `fork_models.go:22` (wiring), and the engine
  capability literals `document_dataset_update.go:895`, `admin/user_delete.go:378, 609`. This changes L18 and the
  predicate design's D1/D2/D3 premise ("fork mode on ⇒ every dataset profiled"); both documents need an amendment
  reviewed before code.
- **Q5.** Does unit 7 wait for the fork-predicate implementation (work item 6), or carry its own minimal per-dataset
  check? Direction: sequence after the predicate, since #17/#18 are "behind the fork predicate".
- **Q6.** #18 split: restore upstream `useUpdateKnowledge` byte-identical plus a fork-owned `useUpdateForkKnowledge`;
  rename picks by the list row's `fork_profile` (confirm the list projection carries it).
- **Q7.** Wire suite: add upstream create/update goldens (U1, U2, S2, S3, R2) to `internal/service/dataset/testdata`,
  read by Jest and by the upstream route tests, so both kinds have both halves.
- **Q8.** D4 (missing tenant/feature/quota/grant checks on the fork create) goes to the register, not into unit 7.
- **Q9.** Mixed-kind selection: a chat or search that selects a fork dataset and an upstream dataset together. The
  retrieval seam must decide whether such a selection is allowed and which path answers it (today the fork route
  serves only an all-fork-profile selection, L42). Direction: decide with Q1, before any upstream dataset can exist.

## Register candidates

- D4 (fork create skips quota, tenant/feature checks and the owner grant). The coordinator registers it.
