# Review — Gate F plan v2.2 (`gate_f_plan_v2_2.md`, commit 70dec064d), 2026-10-08

Reviewer: codex gpt-6.1-sol (profile: default). Every Codex claim was re-checked in-model against the cited code;
items marked "in-model" were found during that check and are not in the Codex output. Read-only: no file other than
this one was changed by the reviewer; no cloud chat model was called (Codex is the reviewing model); no container was
started, probed or written. Codex ran one offline probe (the extracted vendored `update_dataset` with stubbed services,
for `audio`). Note: `/tmp/ragflow-go-codex-review.out` was also written by a concurrent Codex review of another commit
(Q1-b `1ae5c45f3`, from line ~7069); only this review's session (header `model: gpt-6.1-sol`, session
`01a11b8b-…`, final answer at lines ~4088-4135) is used here. `git status --short` after the run: only the untracked
`.codegraph/`, `.serena/`.

Scope: `gate_f_plan_v2_2.md` (amending `gate_f_plan_v2.md` + `gate_f_plan_v2_1.md`) against
`review_gate_f_plan_v2_1.md`, plus the F-SET-1 / F-SET-11 entries the commit adds to `../fork_defects_for_production.md`.
Paths: `P:` = `gate_f_plan_v2_2.md` line, `P2:` = `gate_f_plan_v2.md` line, `V/` = `vision_sidecar/vendor/`,
`FD:` = `docs/develop/audits/fork_defects_for_production.md`.

## Dispositions

| Item | Status | Evidence | Reason |
|---|---|---|---|
| N1 (blocker) | Resolved | P:8-15; `V/api/utils/validation_utils.py:768` (`ext: dict`), `:1053` (`dataset_id`); `V/api/apps/services/dataset_api_service.py:348, 607` (raw `req.update(ext_fields)`) | Admitted set = model fields minus `ext` and `dataset_id`; a nested `ext` and server columns are refused by name; the raw post-validation merge is not done. Pins named. See V22-5 for the second-build wording. |
| F5 (blocker) | Resolved (one record missing, V22-6) | P:18-23; `internal/engine/qdrant/vision.go:168-174` (absent → `ErrScope`); `storage.go:389-397` (scroll of an absent collection → HTTP 404 error via `connector.go:107-108`); `V/…/dataset_api_service.py:666-683, 705-716` | Absent collection = step done, as the fork's `try/except` effectively does; window recorded; idempotent retry. Implementable only with an explicit `CollectionExists` check (`vision.go` already uses it in `DropVisionCollection`): mapping `ErrScope` to "done" would be wrong because `DeleteSparseVectorsByDataset` also returns `ErrScope` for a bad scope (`storage.go:390-392`). The remaining refusal on an existing collection is a deviation from the fork (V22-6). |
| F1 | Resolved | P:8-16; `V/…/dataset_api_service.py:286-307` | Top-level `ext` closed and validated; `parser_config.ext` mirrored without re-validation (unchanged from v2.1). |
| F2 | Resolved | P:26-30; `V/api/utils/api_utils.py:530-544` (stored config deep-merged over base+method defaults); `V/api/db/services/knowledgebase_service.py:499-502` | Every profile, not only `{}`; `get_parser_config(id, stored)` is idempotent; run-twice test. `audio` cannot reach it on today's data (G-N2). |
| F14 | Resolved (citation, V22-3) | P:47-48; `V/api/apps/restful_apis/document_api.py:936-937` | `turn2jsonschema` on the list response named and pinned in the golden corpus. |
| F18 | Partial | P:51; `fork_settings_map.md:109` (unchanged since 7820b99dd); `internal/service/document/document_ingest.go:113`, `document.go:226-233` (`ApplyKB` carried), `document_parse.go:76-107` (never read) | The fact is right (Go accepts `apply_kb` and ignores it), but the map correction the plan reports as done is not in the tree (V22-1). |
| G-N2 | Partial | P:40-44; `internal/entity/dataset.go:64-90`; `internal/service/dataset/helpers.go:69-82` (`knowledge_graph` special-cased; registry has no `tag`/`resume`); `vision_sidecar/canonical_plan.py:360-367` and `go_lab_rebase_prompt.md:466-477` (L19: any parser other than `naive`/`general` refused at plan time) | Boundaries named (N5); `tag`/`resume` stored as the fork id and refused at run time fits L19. The `audio` part rests on an over-broad fork claim and refuses a write the fork accepts (V22-4). |
| G-N3 | Resolved | P:27-29; `V/…/knowledgebase_service.py:499-502` | Fork's two-key condition and "today's tenant default, recorded" both stated. |
| G-N4 | Resolved | P:8-15 | Field set closed (N1), validators run (N4), precedence stated (N3). |
| N2 | Resolved (predicate, V22-8) | P:33-37; `internal/ingestion/service/fork_document.go:211-219` (`docState.apply` after `Run`); `ingestion_service.go:900-904` (`completeTask` after the run returns); `ingestion_service.go:1158-1176` (`docRunFromTasks`: CREATED/RUNNING/STOPPING → RUNNING) | RUNNING check kept beside the generation. The task is still RUNNING while counts land, so the tail pin holds. |
| N3 | Resolved (alias caveat, V22-7) | P:12-15; `V/…/dataset_api_service.py:326-348, 585-607` | `ext` applied after validation and after the `auto_metadata_config` mapping, `ext` wins. |
| N4 | Resolved | P:8; P2:23-25 | The move happens in the validator worker after it decodes the raw bytes. |
| N5 | Resolved | P:40-41; `internal/entity/dataset.go:67-90` | Fork-facing → `LegacyParserID`; into Go storage → `BuiltinParserAliases`. |
| N6 | Resolved | P:34-36; `V/rag/utils/vision_rag.py:285-313` (19 keys, incl. `enable_vision_rag`); `internal/ingestion/forkrun/runner.go:192`; `sidecar.go:163-169` | Key set named; generation read in the `Profile` call; compared right after the tenant lock (`CollectionLock("ragflow_<tenant>")`), before the gateway. |

Summary: resolved N1, F5 (modulo V22-6), F1, F2, F14, G-N3, G-N4, N2, N3, N4, N5, N6; partial F18, G-N2.

## Findings (new in v2.2)

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| V22-1 | Medium | P:51; `fork_settings_map.md:109`; `internal/service/document/document_parse.go:76-107` | (Codex) P:51 reports `fork_settings_map.md` §3.2 as corrected, but commit 70dec064d touches only the plan and `FD`; §3.2 still says `apply_kb` "merges KB llm/metadata into the document row". `ApplyKB` is carried (`document_ingest.go:113`, `document.go:226-233`) and never read. An implementer trusting the map treats F18 as already done. | Correct `fork_settings_map.md:109` (accepted and ignored today; Gate F implements the fork's three keys, `document_api.py:1638-1646`), or say "to be corrected". | VERIFIED |
| V22-2 | Low | P:49-50; `internal/router/router.go:410`; `internal/service/dataset/metadata.go:16-67`; `internal/ingestion/forkrun/runner.go:225-231` (run reads `fork_document_config`, falls back to the profile); fork `V/api/apps/restful_apis/document_api.py:1306`; production `HEAD:web/src/utils/api.ts:257` | (in-model) P:49 refuses only `PUT /datasets/<id>/metadata/config`. Its sibling `PUT /datasets/<id>/documents/<doc>/metadata/config` (listed in `fork_settings_map.md:28`, called by the fork UI) on a fork dataset writes `metadata` into `document.parser_config`, which the fork run never reads, and reports success — the same class P:49 fixes for the dataset route. | Refuse it by name on fork datasets until the metadata gate, as P:49, and pin it; or record it. | VERIFIED |
| V22-3 | Low | P:47 | (Codex) `document_api.py:934-935` is the `source_type` normalisation; the `turn2jsonschema` call is at `:936-937` (vendored and production `HEAD`). The off-by-two came from `review_gate_f_plan_v2_1.md:21` and the review brief; the plan copied it. | Cite `:936-937`. | VERIFIED |
| V22-4 | Medium | P:43-44; `FD:347-353` (F-SET-11) | (Codex; L19 check in-model) The fork fails `audio` only where `get_parser_config` runs: create always (`knowledgebase_service.py:499`) and an update that changes the method without `parser_config` (`dataset_api_service.py:735-746`). An update to `audio` **with** a non-empty `parser_config` skips it and persists (`:735`, `:794`; Codex offline probe of the extracted function). So F-SET-11's "creating or switching … fails" is over-broad, and P:44's write-time refusal refuses a write the fork accepts while being justified as mirroring a fork failure (L1 operator ruling 2026-10-08, `go_lab_rebase_prompt.md:37-38`: "No working production function may be retired"; production has no `audio` dataset today, `fork_settings_map.md` §4.1). L19 (`go_lab_rebase_prompt.md:466-477`, `canonical_plan.py:367`) already refuses `audio` at run time, as for `tag`/`resume`. | Narrow F-SET-11 to create and the default-only switch. Either store `audio` and refuse at run time like `tag`/`resume`, or keep the write refusal only as a recorded, temporary deviation with its end condition (the fork accepts that update). | VERIFIED |
| V22-5 | Low | P:11-12; `V/api/utils/validation_utils.py:754` (`name` `Field(...)`), `:1053` (`dataset_id` `Field(...)`), `:963-1009` (`validate_parser_dependency`, model-level) | (in-model) "Building the request model a second time with them as fields" read literally builds `CreateDatasetReq`/`UpdateDatasetReq` from the `ext` keys alone: every create carrying top-level `ext` without `ext.name` fails `name: Field required`, an update needs the path id again, and the model validator judges `ext.pipeline_id` without the body's `parse_type` (dependency error) or defaults `chunk_method` to `naive`. | State the second build: body with the `ext` keys overlaid (`ext` wins) plus the injected path id; take only the `ext` keys from its dump (by alias). Pin a create with `{name, ext:{description}}`. | SUSPECTED (wording; implementation not written; field facts VERIFIED) |
| V22-6 | Low | P:19-22; `V/…/dataset_api_service.py:670-683, 705-716`; `FD:296-303` (F-SET-9) | (Codex) P:21 says absent collections count as done "as the fork's `try/except` does", but the fork catches **every** failure, on existing collections too, logs it and saves the config. "Only a failure on an existing collection refuses the change" is therefore a lab deviation; F-SET-9 records ordering, not this. | Add one sentence to the record (lab refuses on a failing store step of an existing collection; the fork logs and saves). | VERIFIED |
| V22-7 | Low | P:12-15; `V/api/utils/validation_utils.py:115` (`model_dump(by_alias=True)`), `:761, :765` (`embedding_model`→`embd_id`, `chunk_method`→`parser_id`); `V/…/dataset_api_service.py:348-351, 607, 794` | (in-model) "An `ext` key wins over the same body key exactly as in the fork" does not hold for aliased fields. The fork's body keys are aliases, and raw `ext` keys land as-is: `ext.parser_id`/`ext.embd_id` collide with and override the body; `ext.chunk_method`/`ext.embedding_model` never collide (ignored on create, an unknown column on update). The plan admits field names and refuses aliases, so its collision pin encodes the opposite of the fork for these two fields while claiming parity. `ext.auto_metadata_config` is admitted but its fate after the mapping is unstated (the fork leaves it unmapped). No in-repo caller sends top-level `ext` (`review_gate_f_plan_v2_1.md:60-62`). | Record it as part of the F-SET-8 deviation (aliased fields: the lab honours field names, not column aliases) and state what happens to `ext.auto_metadata_config`. | VERIFIED (fork code); peewee unknown-column behaviour on update SUSPECTED |
| V22-8 | Low | P:33, P:37; `internal/ingestion/service/ingestion_service.go:1158-1176`; `internal/entity/dataset.go:102` | (in-model) "RUNNING or SCHEDULED" has no Go predicate as written: the document run label is derived from the latest ingestion task (`docRunFromTasks`; CREATED/RUNNING/STOPPING → RUNNING), and `TaskStatusSchedule` is never produced. The tail pin holds only if the check reads that task status (`completeTask` runs after `docState.apply`, `ingestion_service.go:900-904`, `fork_document.go:217-219`). | Name the predicate: latest ingestion task of any document of the dataset in CREATED/RUNNING/STOPPING. | VERIFIED |
| V22-9 | Low | P:5; `FD:345` | (Codex Medium, downgraded in-model) "F-SET-1 is fixed in the lab" reads as done; no Go writer of `fork_document_config` exists on the document PATCH path (`internal/service/document/document_dataset_update.go:243-273` writes `document.parser_config` only when `parser_config` is supplied). It is the operator's choice of P2:119-122, to be built in Gate F. F-SET-9/10 name the gate ("refusals first (Gate F)"); F-SET-1 does not. | `FD:345`: "fixed in the lab in Gate F (operator decision 2026-10-08)"; P:5 likewise. | VERIFIED |

## Verified clean
- F-SET-1 diagnosis (`FD:335-345`): the document path merges `get_parser_config(method, None)` over the stored config
  with `dfs_update` (`V/api/apps/services/document_api_service.py:102-104`, `V/api/db/services/document_service.py:1409-1429`),
  so stored keys present in the defaults are overwritten (`enable_vision_rag` → `false`, `layout_recognize` → `DeepDOC`
  for `naive`, chunk size, RAPTOR/GraphRAG flags); it runs whenever `parser_config` is absent, method changed or not;
  the doc-level `enable_vision_rag: false` is honoured as an opt-out (`V/rag/svr/task_executor.py:414-428`). The
  dataset path keeps `VISION_PARSER_CONFIG_KEYS` (`dataset_api_service.py:735-746`). P:54-56's lab rule is a
  consistent extension.
- `VISION_PARSER_CONFIG_KEYS` has 19 entries incl. `enable_vision_rag` (`V/rag/utils/vision_rag.py:285-313`).
- Fork `try/except` locations: sparse wipe `dataset_api_service.py:666-683`, quantization `:705-716` (vendored =
  production `HEAD` line numbers).
- `ext` order in the fork: `ext` popped (`:326`, `:585`), `auto_metadata_config` mapped (`:329-345`, `:588-604`),
  `req.update(ext_fields)` (`:348`, `:607`): P:12-14 matches.
- Fence anchors: `runner.go:192` is the only `Profile` read; `sidecar.go:163` takes `forkindex_ragflow_<tenant>`
  (`fork_document.go:101`) before `newGateway` (`:169`).
- `tag`/`resume` have `None` method defaults in `get_parser_config` (`api_utils.py:510-511`), so the F2 backfill does
  not fail for them; only `audio` raises (`:530`). Go's registry has no `tag`/`resume` templates and special-cases
  `knowledge_graph` (`helpers.go:69-82`), so P:41 names the complete set.
- L19 (`go_lab_rebase_prompt.md:466-477`) permits a stored fork parser id that is refused by name at plan time.

## Tests touched
None (plan review). Only this file was written.

## Verdict
**SHIP WITH FIXES** (Codex: SHIP WITH FIXES).

v2.2 closes both v2.1 blockers: N1 (closed `ext` field set, no raw merge) and F5 (absent collection = done; implement
with `CollectionExists`, not by mapping `ErrScope`/404). N2–N6, F1, F2, F14, G-N3 and G-N4 are resolved. Before
slicing: correct the map or the claim (V22-1) and fix the `audio` justification and F-SET-11 scope (V22-4). V22-2 (the
document-level metadata route, same class as the v2.1 Low) and V22-3, V22-5–V22-9 are text edits. None blocks the design.
