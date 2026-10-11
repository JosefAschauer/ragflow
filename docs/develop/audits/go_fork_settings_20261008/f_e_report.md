# Gate F slice F-e — the fork's settings routes on fork-profile datasets (report, 2026-10-10)

Plan: `gate_f_plan_v2.md` §F1, §F4, model refs (F13), amended by `gate_f_plan_v2_1.md` (ext, parser ids, interim
settings page, F18), `gate_f_plan_v2_2.md` (top-level ext, parser ids, responses/metadata-config refusals, F-SET-1)
and `gate_f_plan_v2_3.md` (V22-2, V22-4, V22-5, V22-7). Builds on F-b (validator worker), F-c (ports) and F-d
(storage). Rebase invariant: L31 (new section in `docs/develop/go_lab_rebase_prompt.md`). Not committed; not
reviewed by gpt-6.1-sol yet. No lab write, restart or deploy.

## Deploy blockers (decisions for the main session)

1. **`fork_sidecar.validate` must be added to the lab config before this build serves the API.** Without the block
   no validator runs, and every `POST /datasets`, `PUT /datasets/<id>` and document `PATCH` on the qdrant engine
   answers `fork settings validator: fork validator: fork_sidecar.validate is not configured; …` (code 500, plan F24,
   by design). The repository's `docker/config_go/service_conf.go-lab.yaml.tmpl` carries neither `query` nor `admit`,
   so it was not edited; the live `/home/jo/rf/config_go/service_conf.go-lab.yaml` (outside the repo, lab state) needs,
   under `fork_sidecar:`:

   ```yaml
     validate:
       workers: 1
       queue: 8
       startup_budget: 30s
       timeout: 10s
       max_rss_mib: 128
   ```

   (These are also the defaults of a present, empty block: admit's sizing rule on F-b's measurement, ready after
   about 4 s and about 65 MiB RSS: start-up max(30 s, 3 × 4 s), RSS 1.5 × 65 MiB rounded up to 64 MiB.)
2. **The lab's Go UI cannot create or PATCH fork datasets through these routes until the frontend gate.** The fork's
   request models are `Base` (`extra="forbid"`, `validation_utils.py:349-352`). The Go create dialog sends `parser_id`
   and `parse_type` (`web/src/pages/datasets/dataset-creating-dialog.tsx:43-45`, snake-cased by
   `web/src/utils/request.ts:106`), and the Go chunk-method dialog sends `parser_id`, `parse_type` and `pipeline_id`
   (`web/src/components/chunk-method-dialog/index.tsx:117-119, 254`). The fork's model answers its own refusal
   (`Extra inputs are not permitted`, code 101 on create/update, 102 on the PATCH). Go does not translate `parser_id`
   into `chunk_method`: that would be an unapproved change to the fork's write path. The settings page's
   component-scoped `PUT` is refused by name (plan v2.1 interim rule). The fork UI's bodies (`chunk_method`,
   `parser_config`) are what these routes serve.
3. **Every settings save on a vision dataset re-verifies its reference against the owner tenant's models (F13).**
   Read-only check of the F-d lab dump (`scratchpad/fd/labdump.tsv`): the eight vision profiles (including the
   imported production rows music `fb3d6b9e…` and Psychology `119fa2d4…`) store canonical `model@instance@provider`
   references (`jinaai/jina-embeddings-v4@default@HuggingFace`, `…@jina-runtime@HuggingFace`) and no
   `tenant_vision_retrieval_id`. A save that sends `parser_config` resolves the reference with the lab resolver and
   stores its `tenant_model` id (the fork's rewrite; inert for runs, which read the reference). If the owner tenant
   cannot resolve the reference in the lab, the save is refused by name.

4. **Fork defect F-SET-15 (recorded in `fork_defects_for_production.md`, F-SET-15).**
   The integration tier against the real validator shows that the fork's create stores two different sparse
   defaults: a body **with** any `parser_config` gets the model's full `ParserConfig` dump (`exclude_unset=False`,
   `dataset_api.py:148`), whose `vision_sparse_mode: "off"` and `vision_sparse_model_id: null` win over
   `get_parser_config`'s environment defaults in `create_with_name` (`knowledgebase_service.py:499`); a body
   **without** `parser_config` gets `sentence_transformers` / `naver/splade-v3-distilbert` (production's env, plan
   F12). The lab reproduces both exactly (it runs the fork's model). The fork UI's create dialog sends no
   `parser_config` (review_f_e_fix finding 2), so only API clients that send one are affected.
5. The dataset fork branch is live in production wiring: `cmd/ragflow_server.go:1086` builds the handler with
   `NewDatasetsHandler`, which sets `forkDatasetRoutes`.

## What was wired, per contract item

| Contract item | Wired | Where |
|---|---|---|
| Validator pool in the API | `fork_sidecar.validate` (strict, admit's keys), `startForkValidate` in `cmd/fork_admission.go` (no new cmd file: `build.sh` lists the cmd files), `validate.Validators` hook (default refuses by name; stop restores it), `validate.Bounded` (call timeout) | `internal/server/config/fork_sidecar_config.go`, `cmd/fork_admission.go`, `cmd/ragflow_server.go`, `internal/forksettings/validate/route.go` |
| Route choice | `ForkSettingsMode` = qdrant engine (every dataset fork-profile, L18): no store read before the fork's validation; the upstream create refuses on that engine | `fork_routes.go`, `fork_document_update.go`, handlers |
| Raw bytes, path id, body bound | handlers read at most `MaxBody + 1` bytes and the raw `Content-Type`; a larger body is refused by name (`fork_settings_body`); update passes `c.Param("dataset_id")` untrimmed (the model validates it, F8); the PATCH takes its branch before Go's id trimming and passes both raw path ids (fix round) | `internal/handler/fork_settings.go` |
| Per-route codes (F7) | create/update: fork message 101, ext rule 101; PATCH: null-name 102 before the ownership checks, model message 102 after; uncaught exceptions through the port of `server_error_response` (401 by code or repr, the index-not-found and `not_found` texts, else 100 with the repr) | `validate.DatasetRouteError`, `DocumentEarlyError`, `DocumentModelError`, `ServerErrorResponse` |
| Fork messages | ownership texts as the fork's (`User '…' lacks permission for dataset '…'`, `you don't own the dataset`, `the dataset doesn't own the document`, `no properties were modified`, `Dataset name '…' already exists`, `Vision RAG requires a vision model.`, the vision guard, `The prior parse is still active or being cleaned; stop it and wait before reparsing.`) | services |
| Create | dump decoded with `json.Number` (F-d deviation 2 closed: a `2.0` stays `2.0`); `forksettings.CreateDatasetBlock` (create's order: language null dropped, `auto_metadata_config` mapping, `parser_config.ext` flattened, then ext); pipeline refusal; `create_with_name` (name length in bytes, tenant, `naive` default, `DatasetParserConfig`, `llm_id`); embedding (Go's resolver); F13; knowledgebase row and profile in one transaction; the knowledgebase's upstream `parser_config` column keeps upstream's default shape (`upstreamParserConfig`, shared with the upstream create) | `CreateForkDataset` |
| Feed the create dump into the profile | the profile stores `DatasetParserConfig(<fork id>, dump.parser_config, tenant.llm_id)`; `forkProfileParserConfig` (F-d's hand-off) is removed | `fork_routes.go`, `crud.go` |
| Update | interim settings-page refusal (before the worker); validator (path id); empty request; one transaction: knowledgebase row `FOR UPDATE` (L29 access, fork message), `ApplyDatasetExt`, `parse_type`/`connectors` popped, pipeline refusal, then inside `UpdateConfig` (profile `FOR UPDATE`): `DatasetParserConfigBlock`, `PlanVisionGuard` (fork messages), `DatasetChunkMethodBlock` (fork ids), the lab's vision refusal, F13; then name uniqueness, columns, pipeline clearing, embedding, pagerank, connectors; pagerank chunks and syncer tasks after the commit | `UpdateForkDataset`, `planForkDatasetConfig` |
| Top-level `ext` (v2.2/v2.3) | the worker closes and validates it (F-b); Go applies the validated values in the fork's order on both paths; an ext-only body proceeds (pinned) | `CreateDatasetBlock`, `ApplyDatasetExt` |
| `parser_config.ext` | flattened (dataset, create and merge) or merged as a key with the validated ext over it (document), without re-validation | ports; integration pins |
| L18 lock order | update: knowledgebase row, then profile (pinned by a statement recorder); PATCH and `apply_kb`: profile read (no lock), then the document config row `FOR UPDATE` | services, `UpdateDocumentConfig` |
| Document PATCH | validator; ownership; model message; the stored fork row (missing: refused, never created); `PlanDocumentPatch` (body after the normaliser, `DocumentRow` in the fork's ids, `docsNamed`); plan refusal; pipeline refusal; `Precheck`; `meta_fields`; rename; `Execute` (`WriteParserConfig` → `UpdateDocumentConfig` + `ApplyConfigWrite`; enrichment decision; reset); `enabled`; re-read; the handler projects the fork row | `UpdateForkDocument`, `forkPatchEffects` |
| F-c ports used | `MergeDocumentParserConfig`, `PlanDocumentPatch`, `ValidateDocumentUpdateFields` (inside the plan), `EnrichmentBackfill`, `ApplyConfigWrite`, `ApplyKB`, `ApplyDatasetExt`, `DatasetParserConfigBlock`, `PlanVisionGuard`, `DatasetChunkMethodBlock`, `DatasetParserConfig` | — |
| F-SET-1 | the plan's `DefaultsFor` write keeps the stored keys, adds only missing defaults (pinned on the route) | — |
| F-SET-10 order | `Precheck` before any write: the run lease (`GuardForkDocuments`), the fork's prior-parse refusal when the latest ingestion task is CREATED/SCHEDULED/RUNNING/STOPPING (V22-8), the would-be document's admission (L32); a refusal writes nothing | `forkPatchEffects.CheckReset` |
| Reset | wired to the existing plan-before-purge path: `Guard.Purge` and `resetDocumentForReparse` under the lease held since `CheckReset`, the row re-read before each reset, the method stored with Go's id. F-g refines the reset itself | `forkPatchEffects.Reset` |
| G-N2 | `DocumentRow.ParserID` and the dataset block's stored id are `LegacyParserID`; storage `BuiltinParserAliases`; responses carry `chunk_method` in the fork's id (GET, create, update); the "echo naive against stored general is no change" pin on both paths | — |
| F20 | a truthy `pipeline_id` on any of the three routes (also through `ext`) is refused with the run's admission text before any write | — |
| V22-4 audio | create, dataset switch and document switch without `parser_config` answer the named F-SET-11 error; a switch with `parser_config` is stored like `tag`/`resume` (the run refuses it, `parser:*`) | — |
| F13 | `verifyForkVisionSelection`: `enable_vision_rag` without a model → the fork's message; a tenant model id alone, a UUID or a legacy name → refused by name; a `model@instance@provider` reference → `VisionModelResolver.VisionModelID` (new; the run's resolution) for the owner tenant, stored with its id; a resolver error is named | `fork_routes.go`, `visionmodel.go` |
| Interim settings page | component-scoped `parser_config` keys on the fork `PUT` refused by name before the worker | `componentScopedSettings` |
| Metadata config PUTs | dataset and document `metadata/config` refused by name on fork datasets, after the access check, before any write | `metadata.go` |
| apply_kb (F18) | `applyForkKB` in `StartParseDocuments`, after the clear and before the enqueue: one transaction, profile read, row `FOR UPDATE`, `ApplyKB` on a copy of the row then `ApplyConfigWrite` (a dict `metadata` merges into the row's, as `update_parser_config` does); a missing row refuses, checked before the clear (`checkForkKB`, fix round); a dataset without a profile is left as upstream Go leaves it | `fork_document_update.go`, `document_parse.go` |
| L31 | new section before L32; L32's "reserved" sentence removed | `go_lab_rebase_prompt.md` |

## Deviations and choices

1. **Vision-setting changes on update are refused until F-f** (`fork_vision_settings`): any change of a
   `VISION_PARSER_CONFIG_KEYS` key (stored versus the merged request, before the F13 rewrite) after the fork's own
   vision guard. Writing one without F-f's store steps, settings fence and propagation would leave the collection,
   the run fence and the unparsed documents behind the config. A method switch carries the stored vision keys, so it
   passes on full (backfilled) configs.
2. **F13's rewrite is applied** (`tenant_vision_retrieval_id` = the resolved `tenant_model` id). No lab run path reads
   it while a reference exists (`canonical_plan.py:343-347`, `canonical_index.py:443-447` use it only to classify a
   missing reference); recorded as inert. The verification uses the owner tenant (the run's), not the requester.
3. **`ensure_tenant_model_id_for_params` is not ported.** It resolves legacy `tenant_llm` ids recursively and writes
   `tenant_<key>_id` (or `0`) into the request and its `parser_config`. No lab run path reads `parser_config`'s
   tenant ids; the embedding id goes through Go's resolver (as upstream Go's update does). Recorded.
4. **Permission stays owner-only** (upstream Go's rule; the fork lets any member with access change it). Security
   direction; recorded.
5. **The enrichment backfill** is decided (`EnrichmentBackfill` on the re-read row) and logged by name
   (`fork_enrichment_backfill`): the lab has no artifact-enrichment queue. The fork's trigger never fails the PATCH
   either.
6. **Go's field-agnostic "no edit while parsing" refusal is not applied on the fork PATCH**: the fork refuses only the
   reset (V22-8 check in `CheckReset`); a config-only or name-only PATCH during a run is admitted, as in the fork.
7. **Admission judges the stored config.** `CheckReset` admits the would-be document (parser, pipeline, name) before
   the config write, so the admission reads the pre-write configuration (as the upstream PATCH path does). Open for
   F-g (judge the would-be configuration).
8. **The fork's `"parser_id" in req` check** (`document_api.py:321`) is unreachable: `UpdateDocumentReq` forbids
   extra keys. No port.
9. **The upstream knowledgebase `parser_config` column of a fork dataset** keeps upstream's default shape at create
   and is not touched by the fork update (a method switch leaves it at the old method's shape). Only the lab's Go
   settings page reads it (F15); recorded for the frontend gate.
10. **Lab boundaries copied from VALIDATE.md "Lab deviations"**: bodies over 12 570 624 bytes are refused before the
    worker (the fork admits up to its `MAX_CONTENT_LENGTH`); a non-finite number (`NaN`, `Infinity`) or a lone
    surrogate that reaches the worker's answer (anywhere in a PATCH body, including keys the fork ignores; anywhere
    in a dataset dump or `ext`; an echoed message) is a named boundary failure instead of the fork's answer.
11. **F-d tests retired deliberately**: `TestCreateDatasetStoresTheForksFullConfig`,
    `TestForkProfileParserConfigLeavesUpstreamKeysOut` and `TestCreateDatasetRefusesAudioBeforeWriting`
    (`service/dataset/fork_settings_test.go`) drove the qdrant create through the upstream request type and
    `forkProfileParserConfig`, both replaced by the fork route; their behaviours are pinned by
    `TestCreateForkDatasetStoresTheValidatedDump` and `TestCreateForkDatasetRefusesBeforeWriting` ("audio").
12. **Name over 128 UTF-8 bytes at create** (within the model's 128 characters): the lab answers
    `Dataset name length is N which is large than 128` (102). The fork's `create_with_name` returns a Response object
    as its message (`knowledgebase_service.py:467-473`), which its route then passes to `get_error_data_result`;
    what the client finally sees was not probed (SUSPECTED: a serialization failure answered as `Internal server
    error`). Recorded.
13. **Edit method** (disclosed): besides Edit/Write, these edits were applied by Python exact-string replacement from
    Bash, each asserted to match exactly once: `cmd/fork_admission.go` (import + `startForkValidate`),
    `cmd/ragflow_server.go` (one call site), `cmd/fork_admission_test.go` (import), `visionmodel.go` (the
    `resolve`/`resolveModel` split; 12 `return none, …` rewrites counted inside that one function),
    `fork_routes.go` (seven corrections), `crud.go` (the `upstreamParserConfig` refactor, two unused imports),
    `metadata.go` (two refusals), `handler/document.go` (interface, branch, projection helper),
    `handler/document_test.go` (fake), `handler/dataset.go` (interface field), the dataset/document test files
    (fixes), `fork_document_update.go` (copy before `ApplyKB`). One gofmt alignment diff from the builder was applied
    with `patch` (`route_test.go`). gofmt, vet and the tests ran on the result.

14. **Rename of an indexed document is refused (fix round, review_f_e finding 1).** The fork's rename
    (`update_document_name_only`, `document_api_service.py:54-70`) updates `docnm_kwd`, `title_tks` and `title_sm_tks`
    of the document's points in `ragflow_<tenant>` when the collection exists; the title fields are text-lexical
    sources (`text_lexical.py:27-36`), so its `update` (`qdrant_conn.py:1586-1704`) re-upserts each point with a
    rebuilt `text_lexical` vector. Go has neither the fork's `rag_tokenizer` tokens nor its lexical encoder, and fork
    rows reach Qdrant only through the index sidecar (L4, L17), so the lab probes the collection
    (`DocumentChunksIndexed`: existence, then one `{kb_id, doc_id}` point) before any write: points present → named
    refusal `fork_rename_indexed` (102 on the PATCH); no collection or no point → the fork's SQL-only rename (document
    and file row). A failed probe refuses (the fork's `index_exist` answers false). The probe runs in
    `updateDocumentNameOnly` (so the upstream callers `document_crud.go` and the upstream PATCH refuse before their SQL
    write on qdrant too) and, on the fork PATCH, before `meta_fields`. The fork's rename touches no vision or legacy
    tenant-wide vision collection, so neither does the lab. Window: points written by a run that finishes between the
    probe and the SQL rename keep the old name (the run read it at start, as in the fork). Serving the rename needs a
    sidecar/gateway mutation (later gate). The fork PATCH probes once and the rename applies that answer
    (`applyDocumentRename`), so no second probe can refuse after `meta_fields` is written (review_f_e_fix finding 1).
    Not parity when the collection exists but holds no point of the document: the fork still calls `update`
    (`document_api_service.py:65-71`), which, after the SQL rename and outside its `try`, raises while the
    text-lexical maintenance fence is active (`_assert_text_lexical_writable`), runs `_ensure_sparse_schema` and
    `_ensure_text_indexes` (collection writes), raises when the collection has no `text_lexical` vector, and checks
    readiness (`_assert_text_lexical_ready`) (`qdrant_conn.py:1586-1600`). On a fenced or unmigrated collection the
    fork's PATCH therefore fails after renaming; the lab renames and answers success and runs no schema ensure. With
    no collection the fork skips `update` (`index_exist`), as the lab does.
15. **The PATCH's config write re-plans under the row lock (fix round, finding 4).** `ConfigWrite` carries the
    submitted delta; `ApplyConfigWrite`, called by `UpdateDocumentConfig` with the locked row, re-derives the fork's
    merge (merge, enrichment-override reset, template-group normalisation) from that row. The reset and enrichment
    decisions stay on the unlocked read, as the fork's.

## Test results

```
scratchpad/fe/builder-fmtvet-fe.sh (gofmt -l + go vet: forksettings/..., dao, service/document, service/dataset,
  handler, server/config, ingestion/forkrun, cmd)  → gofmt lists nothing (after two builder gofmt diffs applied with
  patch), vet-exit=0 (fe/vet-final.log)
scratchpad/builder-test.sh ./internal/dao/... ./internal/forksettings/... ./internal/handler/... ./internal/service/...
  ./internal/entity/... ./internal/server/... ./cmd/... ./internal/ingestion/... ./internal/forkquery/...
  ./internal/router/... ./internal/syncer/... ./internal/admin/... -count=1
  → 52 packages ok, no FAIL (fe/final.log)
Integration tier (builder-test.sh -tags cgo,static,integration -c, run in ragflow-go-lab-app:local with
  --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 --network none --cap-drop ALL,
  FORK_VALIDATE_PYTHON=/lab-python/bin/python FORK_VALIDATE_SIDECAR=/sidecar; SQLite in memory, no lab DB):
  --- PASS: TestIntegrationForkDatasetRoutesWithTheRealValidator (5.53s)
  --- PASS: TestIntegrationForkPatchWithTheRealValidator (5.44s)
```

Finding from the integration tier (the reason it exists): a create that sends `parser_config` gets the fork model's
full `ParserConfig` dump (every field default, e.g. `vision_sparse_mode: "off"`, nested `raptor`/`graphrag` defaults,
`raptor.ext: {}`), which `get_parser_config` keeps over its own defaults; a create without `parser_config` gets
`get_parser_config`'s `ProductionEnv` sparse defaults. That is the fork's behaviour (its route stores the same dump).

New pins: `internal/service/dataset/fork_routes_test.go` (`TestCreateForkDatasetStoresTheValidatedDump`,
`TestCreateForkDatasetRefusesBeforeWriting` (11 cases), `TestCreateForkDatasetResolvesTheVisionReference`,
`TestUpdateForkDatasetMergesUnderTheDatasetLock`, `TestUpdateForkDatasetChunkMethodSwitch`,
`TestUpdateForkDatasetRefusesBeforeWriting` (8 cases), `TestUpdateForkDatasetTopLevelExt`,
`TestUpdateForkDatasetEchoedForkIDIsNoChange`, `TestUpdateForkDatasetReverifiesTheVisionReference`,
`TestForkMetadataConfigRoutesAreRefused`); `internal/service/document/fork_document_update_test.go`
(`TestForkPatchMergesIntoTheDocumentRow`, `TestForkPatchEchoedForkIDIsNoChange`, `TestForkPatchChunkMethodSwitch`,
`TestForkPatchConfigTriggeredReset`, `TestForkPatchRefusesBeforeWriting` (5 cases), `TestForkPatchAnswersInTheForksOrder`,
`TestApplyKBCopiesTheDatasetKeys`, `TestIngestWithApplyKBWritesTheForkRow`, `TestForkPatchRenamesAndToggles`,
`TestForkPatchSwitchToNaiveStoresGeneral`); `internal/dao/fork_document_config_test.go`
(`TestUpdateDocumentConfigMergesIntoTheExistingRow`); `internal/forksettings/create_test.go` (`TestCreateDatasetBlockOrder`,
`TestVisionKeysChanged`); `internal/forksettings/validate/route_test.go` (`TestServerErrorResponse`, `TestRouteErrors`);
`internal/handler/fork_settings_test.go` (`TestForkDatasetRoutesTakeTheRawRequest`, `TestForkSettingsBodyBound`,
`TestForkDocumentPatchTakesTheRawRequest`); `internal/server/config` (`TestParseForkValidateConfig`); `cmd`
(`TestForkValidateWiring`); `internal/ingestion/forkrun` (`TestVisionModelIDIsTheResolvedTenantModel`); the two
integration tests. Changed: F-d's three create tests in `service/dataset/fork_settings_test.go` are removed (they drove
the qdrant create through the upstream request type, which now refuses; their behaviour is pinned by the new create
tests); `TestCreateDataset_QdrantEngineWritesForkProfile` drives the fork route; `TestGetDatasetAddsTheForkConfig` also
pins `chunk_method`.

## Mutation table

Each mutant was a scratch copy of one file mounted read-only over `/src/<file>` in the builder
(`scratchpad/fd/builder-test-mut.sh`); the live tree was never changed. Runner `scratchpad/fe/fe_mutate.py`, logs
`scratchpad/fe/mut/E*.log`, results `scratchpad/fe/mut/results.jsonl`.

| # | File | Mutation | Result |
|---|---|---|---|
| E01 | dao/fork_profile.go | document row read without FOR UPDATE | KILLED (TestUpdateDocumentConfigMergesIntoTheExistingRow) |
| E02 | dao/fork_profile.go | a missing document row is created (partial row) | KILLED (TestUpdateDocumentConfigMergesIntoTheExistingRow) |
| E03 | dao/fork_profile.go | an equal document config is rewritten | KILLED (TestUpdateDocumentConfigMergesIntoTheExistingRow) |
| E04 | forksettings/dataset.go | create ext set before the flattening | KILLED (TestCreateDatasetBlockOrder) |
| E05 | service/dataset/fork_routes.go | vision diff taken after the F13 rewrite | KILLED (TestUpdateForkDatasetReverifiesTheVisionReference) |
| E06 | service/dataset/fork_routes.go | settings-page refusal after the validator | KILLED (TestUpdateForkDatasetRefusesBeforeWriting) |
| E07 | service/dataset/fork_routes.go | dataset chunk-method block compares Go's stored id | KILLED (TestUpdateForkDatasetEchoedForkIDIsNoChange) |
| E08 | service/document/fork_document_update.go | PATCH row parser id untranslated | KILLED (TestForkPatchEchoedForkIDIsNoChange) |
| E09 | service/document/fork_document_update.go | reset stores the fork's id | KILLED (TestForkPatchSwitchToNaiveStoresGeneral) |
| E10 | service/document/fork_document_update.go | precheck not run before meta_fields and the rename | KILLED (TestForkPatchRefusesBeforeWriting) |
| E11 | service/document/fork_document_update.go | apply_kb sets the keys on the stored config itself | KILLED (TestApplyKBCopiesTheDatasetKeys) |
| E12 | handler/fork_settings.go | body read bounded at MaxBody | KILLED (TestForkSettingsBodyBound) |
| E13 | service/document/fork_document_update.go | model message answered before the ownership checks | KILLED (TestForkPatchAnswersInTheForksOrder) |
| E14 | service/dataset/fork_routes.go | create pipeline refusal removed | KILLED (TestCreateForkDatasetRefusesBeforeWriting) |
| E15 | service/dataset/fork_routes.go | update pipeline refusal removed | KILLED (TestUpdateForkDatasetRefusesBeforeWriting) |
| E16 | service/document/fork_document_update.go | PATCH pipeline refusal removed | KILLED (TestForkPatchRefusesBeforeWriting) |
| E17 | service/dataset/fork_routes.go | vision-setting refusal removed | KILLED (TestUpdateForkDatasetRefusesBeforeWriting) |
| E18 | service/dataset/fork_routes.go | chunk-method block error swallowed | KILLED (TestUpdateForkDatasetChunkMethodSwitch) |
| E19 | service/dataset/update.go | knowledgebase row read without FOR UPDATE | KILLED (TestUpdateForkDatasetMergesUnderTheDatasetLock) |
| E20 | service/document/document_parse.go | apply_kb not called by the parse start | KILLED (TestIngestWithApplyKBWritesTheForkRow) |
| E21 | service/dataset/fork_routes.go | permission message in Go's lowercase | KILLED (TestUpdateForkDatasetRefusesBeforeWriting) |
| E22 | service/dataset/fork_routes.go | update re-verification of the vision reference removed | KILLED (TestUpdateForkDatasetReverifiesTheVisionReference) |
| E23 | service/dataset/fork_routes.go | create default method general instead of naive | KILLED (TestCreateDataset_QdrantEngineWritesForkProfile, TestCreateForkDatasetRefusesBeforeWriting, TestCreateForkDatasetResolvesTheVisionReference) |
| E24 | service/dataset/metadata.go | document metadata config refusal removed | KILLED (TestForkMetadataConfigRoutesAreRefused) |
| E25 | service/dataset/metadata.go | dataset metadata config refusal removed | KILLED (TestForkMetadataConfigRoutesAreRefused) |
| E26 | handler/document.go | PATCH fork branch removed | KILLED (TestForkDocumentPatchTakesTheRawRequest) |
| E27 | handler/dataset.go | create fork branch removed | KILLED (TestForkDatasetRoutesTakeTheRawRequest, TestForkSettingsBodyBound) |
| E28 | handler/dataset.go | update fork branch removed | KILLED (TestForkDatasetRoutesTakeTheRawRequest) |
| E29 | server/config/fork_sidecar_config.go | validate block not stored | KILLED (TestParseForkValidateConfig) |
| E30 | ingestion/forkrun/visionmodel.go | VisionModelID answers the model name | KILLED (TestVisionModelIDIsTheResolvedTenantModel) |
| E31 | forksettings/validate/route.go | ext refusal answered with 102 | KILLED (TestRouteErrors) |
| E32 | forksettings/validate/route.go | exception code 401 not recognised | KILLED (TestServerErrorResponse) |
| E33 | service/document/fork_document_update.go | active prior parse not refused | KILLED (TestForkPatchRefusesBeforeWriting) |
| E34 | service/dataset/fork_routes.go | empty request not refused | KILLED (TestUpdateForkDatasetRefusesBeforeWriting) |
| E35 | service/document/fork_document_update.go | PATCH writes a document without a fork row (refusal removed) | KILLED (TestForkPatchRefusesBeforeWriting) |
| E36 | service/dataset/fork_routes.go | create stores the dump without create_with_name's defaults | KILLED (TestCreateForkDatasetRefusesBeforeWriting, TestCreateForkDatasetStoresTheValidatedDump) |

36 mutants, 36 killed. First run: E03 and E19 did not compile (an unused variable, an unused import) and were
rewritten; E16 (the PATCH's explicit pipeline refusal) survived because the admission refuses the same pipeline with
the same text, so the pin now also asserts that the refusal comes before any lease (F20 at write time); all three were
killed on the re-run. Not mutated (no distinguishing input or not reachable at unit tier): `forkRunStatus` (read only
by the enrichment decision, whose result is a log line), the enrichment log itself, `validate.Bounded`'s timeout, the
enabled path of `startForkValidate` (needs a real pool; the integration tests install the pool the same way),
`forkStoredParserID` inside `CheckReset` (the admission worker sees the fork's id either way: forkrun translates at
that boundary), the owner-only permission rule, the fork PATCH's `meta_fields` write (a no-op without an engine).

## Open items

- **F-f**: vision store steps (sparse wipe, quantization), the settings fence and generation, `vision_settings`
  reconciliation, propagation to unparsed documents; then lift the interim vision refusal. Also `enable_vision_rag`
  on the ingest request (plan v1 F4, `_run_sync`), not wired here.
- **F-g**: the reset internals (counters released unconditionally, task row reset, progress message); admission
  against the would-be configuration; the `CheckReset`-passes-then-reset-refuses race.
- **F-h**: acceptance e2e through the API (create with Docling + vision + TOC, upload, parse with no SQL; the
  `ocr_override` PATCH during and after a run).
- GET's `graphrag_effective_limits` (plan v1 F4): the port exists (`GraphragEffectiveLimits`) but needs the model
  lookups; not wired.
- `ensure_tenant_model_id_for_params` (deviation 3).
- F-a follow-up: add `create_dataset`'s request block to the golden (now pinned by `TestCreateDatasetBlockOrder` only).
- Frontend gate: the Go dialogs' shapes (blocker 2), the upstream column (deviation 9).
- `meta_fields` on the fork PATCH reaches `replaceDocumentMetadata`, which is a no-op without a document engine and
  metadata service; it has no unit pin of its own on the fork path.
