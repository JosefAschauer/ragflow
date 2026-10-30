# D24 slice B: implementation record (2026-10-30)

Design `slice_b_design.md` r4 (`a0728c5c7`; r4 adds the production check and row V1c after the review cap,
operator go-ahead 2026-10-30). Branch `lab/d24b` (`/home/jo/rf/ragflow_go-d24b`): `b4ae5983e` (pre-review),
`d72c2fd82` (review r1 fix), reviews `review_slice_b_diff_r1.md` (Grok, SHIP WITH FIXES, 1 medium) and
`review_slice_b_diff_r2.md` (Grok, SHIP); merged `b9c4011d0`; deployed 2026-10-30 08:58 UTC.

## What landed

- B1/B2 (web): ported fork chunk-method dialog (`pages/dataset/dataset/fork-profile/chunk-method-dialog/`),
  `useSetForkDocumentParser` (body `{chunk_method, parser_config}` via slice A `extractParserConfigExt`, never
  `pipeline_id`/`parser_id`/`parse_type`), enrichment override dialog + hook, reparse `enable_vision_rag` checkbox;
  option types widened at every site the design lists plus `hooks/document-ingest-in-flight.ts:23` (a sixth inline
  site). Dead `forceDelete` prop removed from `parsing-status-cell.tsx`.
- B3: nothing to build (confirmed).
- B4-B6 (web): `useSelectedDatasetsHaveVision` on `fork_parser_config`; `chat-llm-setting-schema.ts`
  (`ChatLlmSettingFieldSchema`, form defaults with `null` tenant ids, fill-if-absent, merge of undeclared stored
  keys, `savedChatModelType`); `vision-chat-retrieval-settings.tsx`; the alpha slider, faithfulness switch and memory
  size slider mounted outside the vision block (fork placement; S3 needs the alpha control).
- B7 (Go): `normalizeVisionModelPairs` / `normalizeModelPair` / `tenantModelIDRef` in `internal/service/chat.go`;
  Create and PUT normalize the submitted map, PATCH merges then normalizes. Create refuses a non-object
  `llm_setting`; the id-only branch requires `info.ID == id` (the lab `ResolveInfo` also resolves composite names,
  the fork's id lookup does not; pin V4c).
- Shared goldens `internal/service/document/testdata/fork_document_patch_{same_method,book,enrichment_override}.json`
  (Jest render of `DatasetTable` = Go D5 unit pin = real-validator integration D6). The goldens carry the fork wire
  shape: `ocr_override`, `mineru_*`, metadata and the context sizes under `parser_config.ext`, `raptor.ext: {}`.
- `lock_order_mysql_integration_test.go`: `DeleteDatasets` takes a `permission.Subject` (the integration package did
  not compile; pre-existing).

## Review r1 finding (fixed)

An unchanged chat save replaced the stored `llm_setting.model_type` with the catalog's: `GET /api/v1/models` answers
`ModelType.HumanReadable` (image2text = `"vision"`), so the TCM row's `["chat","image2text"]` became
`["chat","vision"]`; S1's catalog fixture used the stored array and could not see it. Fix: an unchanged `llm_id`
keeps the stored `model_type`; a new model (or none stored) takes the catalog type, else `'chat'`. S1 fixture now
`['chat','vision']`; mutant "keep branch removed" fails S1 and S1x.

## Gates (observed)

- Go: `docker/go-lab-test.sh` on service/forksettings/handler/router: 16 packages ok; `gofmt -l internal/` empty.
  Integration (lab app image, ingestor mounts, no network): `TestIntegrationForkDocumentPatchGoldensWithTheRealValidator`
  PASS (3 subtests), `TestIntegrationForkPatchWithTheRealValidator` PASS.
- Web: tsc 205 errors vs 207 on the slice A tree, no file with a new error; Jest full run 12 failing suites / 19 tests =
  the slice A tree's exact set (1031 pass vs 980); lint exit 0; `npm run build` exit 0; oxfmt clean on changed files.
- Every pin mutation-checked by the implementers (Go 17 + 6 document mutants, web-doc 15, web-chat 21 + 4 re-run on
  the real S1 row). Survivors: Go DM4 (plan-time `ext` removal at `forksettings/document.go:464-466`, redundant with
  `configDelta.merge`, pre-existing); M5 (merge removed) survives the real-row S1 and is killed by S1x and S6.

## Deploy

0 RUNNING ingestion tasks (one document stale at 0.5 since 10-23, STOPPED); backup
`ragflow-go-lab/backups/ragflow_go_20261030_pre_d24b.sql.gz`; previous binary `ragflow_server.02e70.bak`; new
`21c2e5f5…` (built on `build-rc2`, carries the B7 refusal text; help per mode in the app image exit 1 with usage);
api/admin/ingestor recreated. Smoke: 4 workers ready, 4 retrievals HTTP 200 with 30 chunks; log scan 0 on all three.
TCM-rerank fell back to the fused order: production `jina-reranker-m0` (compose project `rf`) was stopped at
08:24 UTC, before the deploy (exit 137, not OOM, not restarted); not touched.

## Live checks (no LLM turn; throwaways created as tcm-copy and deleted)

Bodies are the real web components' output, rendered in Jest from the live stored rows (scratch tests, not kept).
- Document (throwaway dataset, 1-page PDF): reparse with `enable_vision_rag:false` admitted, parsed (1 chunk), row
  `false` (the row was already false: proves admission of the toggle, not the flip; a flip to true would start a GPU
  vision encode on the GPU production shares). Unchanged dialog save: admitted, no reset (progress, chunk count and
  document `update_time` unchanged); config changed exactly as D5 (absent dialog defaults written, `ext` folded and not
  stored, `pages` `[[1,100000]]`, `task_page_size` 12, `raptor` gains `clustering_method`/`tree_builder`/`ext: {}`).
  Override ON stored `true`; INHERIT removed all three artifact keys; no reset. Stage admission is PDF-only
  (`canonical_plan.admission`): a text file is refused `parser:naive/DeepDOC`.
- Chat: the r34 stub chat is deleted (status 0), and through the API the TCM shape (no tenant ids) cannot be
  recreated (create and PUT normalize). A PUT replaces `llm_setting`, so the check ran on a throwaway chat created
  from TCM's settings: create filled `tenant_vision_grounding_id` `2c389cc2…`; the unchanged-save PUT with S1's exact
  body stored the 24 TCM values unchanged (incl. `model_type ["chat","image2text"]`, alpha 0.7) plus
  `vision_grounding_budget_mode: "fixed"`, `tenant_vision_grounding_id` `2c389cc2…`, `tenant_vision_rerank_id: null`
  — the B5 shape. Unknown grounding name: PUT and PATCH refused (code 102, fork text), row unchanged. The TCM chat
  embargo condition is met.

## Not done

- TCM copy's first dataset save (slice A): the body was rendered from the live detail (adds `use_raptor: true` and
  the form's defaults; the dataset update merges, so stored-only `parent_child`, `tenant_llm_id`, `toc_extraction`
  survive), but the PUT was blocked by the session's permission check; needs the operator.
- Browser pass in the dev server: no browser automation available in this session (no Playwright).

## Remaining risk (Grok r2; all pre-existing)

- A chat with no stored `model_type` (first save after create) stores the catalog token `["chat","vision"]`, which
  `resolveRESTLLMID`/`resolveCreateLLMID` do not read as image2text (they look for `"image2text"`). Lab-only
  vocabulary split (catalog `HumanReadable` vs `String()`). **Fixed 2026-10-30:** both resolvers read either
  name through `llmSettingModelType` (the fork's `_validate_llm_id` rule); review `review_vocab_split_r1.md` SHIP.
  Still open (pre-existing): the fork retries a provider-instance id as image2text, then chat; Go resolves one type.
- `useFindLlmByUuid` resolves only composite ids, while the model tree writes `model_id`: a changed model can save
  `'chat'`.
- From the design: PATCH re-resolves a stored vision name (fork order); chat switch keeps `thinking`/`parameter`.
- `resolveRESTLLMID` reads the submitted, unmerged `llm_setting` on PATCH (the fork reads the merged one).
