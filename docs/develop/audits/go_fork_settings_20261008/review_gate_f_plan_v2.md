# Review — Gate F plan v2 (`gate_f_plan_v2.md`, commit 36208bab8), 2026-10-08

Reviewer: codex gpt-6.1-sol (profile: default). Every Codex claim was re-checked in-model against the cited code;
items marked "in-model" were found during that check and are not in the Codex output. Read-only: no file other
than this one was changed, no cloud chat model was called (Codex is the reviewing model), no container was started.
Codex ran two offline probes (the extracted `get_parser_config`; the vendored validator on a `parser_config.ext`
envelope), stdlib + pydantic only.

Scope: `gate_f_plan_v2.md` against `review_gate_f_plan_v1.md` (F1–F25) and `gate_f_plan_v1.md`. Evidence read:
`fork_settings_map.md`; vendored `validation_utils.py:349-360, 530-684, 751-1066`, `api_utils.py:443-540`,
`dataset_api_service.py:286-377, 564-800`, `dataset_api.py:145-166`, `document_api.py:275-372, 920-937`,
`document_api_service.py:115-165`, `knowledgebase_service.py:456-503`, `file_service.py:640-675`, `db_models.py`
(`Tenant`, `Dialog` carry `llm_id`; `Knowledgebase` does not); Go `internal/service/dataset/{crud.go,helpers.go}`,
`internal/entity/{dataset.go,fork_profile.go,tenant.go}`, `internal/ingestion/forkrun/{runner.go,sidecar.go,lease.go}`,
`internal/ingestion/service/fork_document.go:90-115`, `web/src/pages/dataset/setting/go/hooks.ts:50-100`;
`docs/develop/audits/fork_defects_for_production.md`; production `HEAD:` blobs for the cited fork files.

Paths: `P:` = `gate_f_plan_v2.md` line, `V/` = `vision_sidecar/vendor/`.

## F-dispositions

| F | Status | Evidence | Reason |
|---|---|---|---|
| F1 | Partial | P:63-66; `V/api/apps/services/dataset_api_service.py:326,348,585,607`; `V/api/db/services/knowledgebase_service.py:490-500` | A closed allow-list stops owner/counter injection, but the list is open ("final list from the golden corpus") and the re-validation rule both misses the column values and over-reaches into the stored config: G-N1, G-N4. |
| F2 | Partial | P:52-55; `internal/ingestion/forkrun/runner.go:225-233`; `internal/service/dataset/crud.go:209-211` | Full snapshot rows and "no partial row" rule adopted. The backfill as specified fails or uses a non-existent input (G-N2, G-N3), and it only treats profiles that are `{}`: profiles acceptance filled partially by SQL (round 1 F2) keep a partial config with no `get_parser_config` defaults — round 1's fix was `get_parser_config(kb.parser_id, stored)` for every profile. |
| F3 | Partial | P:77-80; `internal/ingestion/service/fork_document.go:98-102`; `internal/ingestion/forkrun/runner.go:493, 528`; `sidecar.go:160-167, 323-341` | Bounded try-acquire and a RUNNING/SCHEDULED refusal are specified, but the lock is misnamed for its actual scope and the status check is not fenced against a run starting: G-N5, G-N6. |
| F4 | Resolved | P:81-85; `sidecar.go:323-357`; `vision_sidecar/canonical_plan.py:36` | All four recorded keys reconciled from the merged config; empty-collection drop on model/schema change. |
| F5 | Partial | P:76-87; `internal/engine/qdrant/storage.go:389-409`; `internal/engine/qdrant/vision.go:163-176` | Refusals now precede effects. Store steps are several (wipe per-dataset + legacy, quantization, drop) and the config transaction can still fail after them; "idempotent on retry" leaves the collection and the record/config disagreeing until a retry that may never come (e.g. quantization changed, record says old). State the window and the recovery (retry the same PUT) as a recorded deviation, or order the steps so the only partially applied state is one the next run tolerates. |
| F6 | Resolved | P:89-93; `internal/service/document/document_parse.go:443-475`; `document_dataset_update.go:579-589`; `V/api/apps/services/document_api_service.py:124-165` | Run lease, purge, `run`/`progress`/`progress_msg`, unconditional counter release, task row reset, each pinned. |
| F7 | Resolved | P:28-30; `V/api/apps/restful_apis/dataset_api.py:148-166`; `document_api.py:277-297` | Go assigns per-route codes and order; validation 101 on create/update, PATCH validation 102 after ownership. Note for the golden: create's service-level refusals (`success == False`) are 102 (`get_error_data_result`), `LookupError`/`ValueError` 101, other exceptions 102 "Internal server error". |
| F8 | Resolved | P:25; `V/api/utils/validation_utils.py:1053-1066` | Path id injected and stripped. |
| F9 | Resolved | P:24-28 | Raw bytes to Python; per-kind response; PATCH returns the model attributes the route reads. |
| F10 | Resolved | P:35-41; `V/rag/utils/vision_rag.py:283-313` | Legacy RAPTOR normaliser, template-group normaliser/comparator, reparse decision, `validate_document_update_fields`, enrichment backfill decision, 19 keys. |
| F11 | Resolved | P:41-45 | `ast` extraction from hash-pinned files, drift test. |
| F12 | Resolved | P:35-36; `V/api/utils/api_utils.py:454-455` | Lab setting pinned to production's sparse defaults. |
| F13 | Resolved | P:95-97; `internal/ingestion/forkrun/visionmodel.go:53-57` | Non-runnable refs refused at write time, recorded. |
| F14 | Partial | P:56; `V/api/apps/restful_apis/document_api.py:934-936` | Fork-row projection specified; the fork's `turn2jsonschema` conversion of `parser_config.metadata` in the list response (round 1's fix named it) is not. |
| F15 | Partial | P:57-59; `web/src/pages/dataset/setting/go/hooks.ts:51-75, 85-100`; `V/api/utils/validation_utils.py:349-352` | Hydration is preserved by the separate `fork_parser_config` key, but the Go page still saves component-scoped `parser_config` (operator-id keys) and F4 routes a fork dataset's PUT through the fork validator (`Base`: `extra="forbid"`, `strict=True`), so every save from that page — including a rename — still fails. P:58's "keeps saving upstream keys" has no route that accepts them. Decide: accept and drop/ignore upstream-shaped `parser_config` on fork datasets until the frontend gate (recorded), or record the interim breakage and its end condition. (Exact UI body not exercised: SUSPECTED, as in round 1.) |
| F16 | Resolved | P:50-51; `internal/service/document/document_crud.go:385-406` | Snapshot inside `InsertDocument` for all five callers, allow-listed override. |
| F17 | Resolved | P:48-49, 60 | `FOR UPDATE` merge; snapshot read inside the insert transaction; L18 amended. |
| F18 | Partial | P:68; `fork_settings_map.md:109` | Implementation planned; "the map is corrected" is not done — the map still says `apply_kb` "merges KB llm/metadata into the document row". |
| F19 | Resolved | P:72-73; `V/api/apps/services/document_api_service.py:124-131` | Precondition before the write, F-SET-10 recorded. Implementation note: the precondition is the fork's (`RUNNING`/`SCHEDULE`, or `FAIL`/`CANCEL` with tasks left); take the run lease before the config write, not after the check, or a parse started in between makes the reset refuse after the write (the state F-SET-10 describes). |
| F20 | Resolved | P:69 | `pipeline_id` on a fork dataset refused at write time with the run-time message. |
| F21 | Resolved | P:70-71, 120-122 | Wording is "merges method defaults". |
| F22 | Resolved | P:41 | `graphrag_effective_limits` ported. |
| F23 | Resolved | P:103-111 | Tiers named; TOC step uses the chat stub. |
| F24 | Resolved | P:31-32 | Qdrant-engine criterion and named refusal while the worker is down. |
| F25 | Resolved | P:30-31 | Version pin test. |

Summary: 18 resolved, 7 partial (F1, F2, F3, F5, F14, F15, F18); F7 and F19 resolved with implementation notes.

## Findings (new in v2)

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| G-N1 | High | P:65; `V/api/utils/validation_utils.py:557` (`overlapped_percent: int`, `strict=True`), `:638` (`ext: dict`, untyped); `V/api/apps/services/dataset_api_service.py:286-298, 347` (flatten after validation); `fork_settings_map.md:78, 237` | "After the merge the resulting config is re-validated by the worker" applies the strict `ParserConfig` to values the fork deliberately lets through `parser_config.ext` (the fork UI puts ~20 keys there on every save, map:78) and to what is already stored. The two largest production KBs store `overlapped_percent: 0.05` via `ext` (map:237); Codex's probe: the fork accepts the envelope, re-validation of the flattened value fails `int_type`. Failure: a fork-UI save that production accepts is refused, and any later edit of a dataset that already holds such a value fails — a working production function retired (amended L1). | Limit the F-SET-8 correction to top-level `ext` (the column-injection path). Keep `parser_config.ext` semantics as the fork has them, or define a compatible check for those keys explicitly (and record it); never re-validate the stored config wholesale. | VERIFIED |
| G-N2 | High | P:52-53; `internal/service/dataset/crud.go:56, 68-73`; `internal/service/dataset/helpers.go:69-82`; `internal/entity/dataset.go:64-90`; `V/api/utils/api_utils.py:443-534` (`key_mapping[chunk_method]`); `internal/ingestion/forkrun/runner.go:552` | Go stores the canonical parser id: create defaults to `general` and maps `naive` → `general` through the builtin registry. The fork's `get_parser_config` indexes a table that has `naive` and no `general`; Codex's probe of the extracted function: `KeyError 'general'`. The backfill `get_parser_config(kb.parser_id)` therefore fails on every ordinary lab dataset (in a startup migration, possibly blocking start). (in-model) The same alias crosses every port the plan lists: create defaults, the update `chunk_method != kb.parser_id` rule (`dataset_api_service.py:735-746`; the fork UI echoes `chunk_method` on every save, map:78 — compared against a stored `general` it would look like a change and replace the config with method defaults; SUSPECTED, depends on where Go canonicalises the request), PATCH `chunk_method` defaults, and the `chunk_method` the GET returns. Only the runner translates today (`runner.go:552`, `entity.LegacyParserID`). | One rule: every fork port receives and returns the fork's id (`entity.LegacyParserID` in, the registry alias out); pin `general`/`naive` cases for backfill, create, update (echoed unchanged method → no reset) and PATCH. | VERIFIED (backfill, storage); SUSPECTED (update echo path) |
| G-N3 | Medium | P:53; `internal/entity/dataset.go:128` (no `llm_id` on `Knowledgebase`); `internal/entity/tenant.go:24`; `V/api/db/services/knowledgebase_service.py:484, 499-502` | The backfill says "with the KB's `llm_id`"; the KB has no such column. The fork fills `parser_config.llm_id` from the owner tenant's `llm_id` at create time, only when the config has neither `llm_id` nor `tenant_llm_id`. | Use the owner tenant's `llm_id` under the same condition; record that the backfill reads today's tenant default, not the one at the dataset's creation. | VERIFIED |
| G-N4 | Medium | P:63-66; `fork_defects_for_production.md:246-249`; `V/api/apps/services/dataset_api_service.py:348, 500, 607, 779-792`; `V/api/utils/validation_utils.py` (`UpdateDatasetReq.pagerank` 0..100, `permission` me/team) | (in-model) The allow-list is not closed: its basis "the fork-UI and SDK keys" is empty for the UI (the fork UI never sends top-level `ext`, F-SET-8 record), and "final list from the golden corpus" cannot derive a security allow-list from functions that accept any key. The named columns (`pagerank`, `permission`, `language`, ...) are merged after validation, so `ext: {"pagerank": 1000}` or `{"permission": "public"}` skips the field validators, and `pagerank` triggers a doc-store update (`:779-792`). "Keys that map to `parser_config`" is undefined at top level (an `ext.parser_config` replaces the request's config before `get_parser_config`, `knowledgebase_service.py:500`). | Fix the list in the plan now (the `CreateDatasetReq`/`UpdateDatasetReq` field names minus server-owned ones; `parser_config` excluded or routed through the same path as the body's), and validate each admitted key with that model's own field validator at the fork's precedence (after `auto_metadata_config`, before `ensure_tenant_model_id_for_params`). | VERIFIED |
| G-N5 | Medium | P:79-80; `internal/ingestion/service/fork_document.go:98-102`; `internal/ingestion/forkrun/runner.go:493, 528`; `sidecar.go:70, 163` | (in-model) "the lease is `forkindex_<collection>`": the index calls lock `forkindex_ragflow_<tenant_id>` (the tenant's text collection, held for a whole index call up to `IndexBudget` ≈ 3 h), not the vision collection `ragflow_<tenant>_<kb>_vision`. Taken literally on the vision collection the try-acquire fences nothing; taken correctly it refuses every vision-setting change while any document of any dataset of the tenant is indexing. | Name the lock exactly (`forkindex_ragflow_<tenant_id>`), and record the tenant-wide refusal scope (or narrow the index lock first, the D5 note in `fork_document.go:99-100`). | VERIFIED |
| G-N6 | Medium | P:77-85; `internal/ingestion/forkrun/runner.go:225-262`; `sidecar.go:148-167, 323-341` | (Codex F3 partial; failure path in-model) The RUNNING/SCHEDULED check is not fenced against a run starting before the config commits. Such a run plans with the old config; its vision range waits for the vision runtime lease and the tenant lock; after a settings write dropped the empty collection and cleared the record, the gateway finds no collection and records the run's old snapshot (`visionSettingsGate`, `sidecar.go:330-332`) — record = old settings, profile = new, and every later run fails `VisionSettingsMismatch` until another settings change. | Fence run admission: take the per-document run leases (L26 order) or refuse while any run lease of the dataset is held, inside the same critical section as the config commit; or have the runner re-read the config under the tenant lock. Test the interleaving. | SUSPECTED (interleaving reasoned from code, not executed) |
| G-N7 | Low | P:12, 73, 87; `docs/develop/audits/fork_defects_for_production.md` (F-SET-8 only) | (in-model) F-SET-9 (fork applies vision side effects before later refusals) and F-SET-10 (PATCH writes config before the reset can refuse) are "recorded" in the plan but absent from the production defect list. | Add both when the plan lands. | VERIFIED |

## Verified clean
- `ParserConfig` declares every key the fork UI moves into `parser_config.ext` that was checked (`ocr`, `symbol_domain`,
  `toc_extraction`, `vision_quantization`, `vision_token_pool`, `metadata`, `llm_id`, `table_column_mode`,
  `visual_graph_enabled`, `mineru_parse_method`, `image_table_context_window`): G-N1 is a type-strictness problem, not
  unknown keys.
- The fork's upload snapshot is a deep copy of the dataset config plus the override (`file_service.py:658-669`), which
  P:50-51 reproduces.
- The fork's reparse precondition and reset fields (`document_api_service.py:124-165`) match P:89-93.
- `validate_and_parse_json_request` + `get_error_argument_result` on create (`dataset_api.py:148-150`) gives 101 for
  validation, as P:29 says.
- Codex ran with `-s read-only` and its transcript contains no edit. The working tree also carries the invoking
  session's uncommitted `kb.go` fix and its test-fixture updates (not reviewed here).

## Tests touched
None (plan review). Codex ran two offline probes (extracted `get_parser_config`; validator on an `ext` envelope);
nothing was written besides this file.

## Verdict
**DO NOT SHIP** (Codex: DO NOT SHIP).

v2 resolves the six design-level findings of round 1 only in part. G-N1 would retire a working production function
(fork-UI saves via `parser_config.ext`) and G-N2 breaks the backfill and every fork port on ordinary lab datasets; both
are short text fixes, but F15 (no route accepts the interim Go page's saves) and F3/G-N5/G-N6 (which lock, and how
run admission is fenced) still need a design decision in the plan. A v2.1 that settles F15, the fence (G-N5, G-N6), the
`ext` list and its validation (G-N1, G-N4) and the parser-id rule (G-N2) would be edit-level for the rest (G-N3, F2's
partial profiles, F5's window, F14, F18, G-N7).
