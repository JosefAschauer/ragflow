# Review — Gate F plan v2.1 (`gate_f_plan_v2_1.md`, commit 1c6dd6040), 2026-10-08

Reviewer: codex gpt-6.1-sol (profile: default). Every Codex claim was re-checked in-model against the cited code;
items marked "in-model" were found during that check and are not in the Codex output. Read-only: no file other than
this one was changed by the reviewer, no cloud chat model was called (Codex is the reviewing model), no container was
started or written. Read-only probes: lab MySQL `SELECT`s on `ragflow_go.fork_dataset_profile` /
`fork_document_config`, and the lab Qdrant collection list. Codex ran offline probes of the vendored validator and
merge statements (installed pydantic 2.11.2, not the 2.12.5 pin; behaviour of untyped dicts only).

Scope: `gate_f_plan_v2_1.md` (amending `gate_f_plan_v2.md`) against `review_gate_f_plan_v2.md`. Paths: `P:` =
`gate_f_plan_v2_1.md` line, `P2:` = `gate_f_plan_v2.md` line, `V/` = `vision_sidecar/vendor/`.

## Dispositions

| Item | Status | Evidence | Reason |
|---|---|---|---|
| F1 | Partial | P:11-14; `V/api/utils/validation_utils.py:349-352, 768, 1053`; `V/api/apps/services/dataset_api_service.py:326, 348, 585, 607` | Moving top-level `ext` keys into the body puts named columns under their field validators, but "closed by the model's field set" admits the model's own `ext` field and the server-owned `dataset_id`: N1. |
| F2 | Partial | P:46-47; `internal/service/dataset/crud.go:212-214`; `V/api/utils/api_utils.py:534-546` | "Rows that exist are left alone" keeps round 2's gap: only `{}` profiles get defaults. Lab (read-only `SELECT`): 24 fork profiles, all `general`; 10 are `{}`, 14 are partial (8 with 6 keys, 6 with 29 keys, none with `llm_id`). Round 1's rule `get_parser_config(fork id, stored)` for every profile is itself idempotent (stored values win the deep merge), so it needs no "leave alone" exemption. |
| F3 | Resolved (with N2) | P:28-35; `internal/ingestion/service/fork_document.go:98-101`; `internal/ingestion/forkrun/sidecar.go:163-185, 316-341` | Correct lock, bounded try-acquire, named tenant-wide refusal, generation fence. Dropping the RUNNING check opens the tail window in N2. |
| F5 | Partial | P:48-49; `internal/engine/qdrant/vision.go:163-174`; `internal/engine/qdrant/storage.go:389-397`; `internal/engine/qdrant/connector.go:64-69, 107-108`; `V/api/apps/services/dataset_api_service.py:666-680, 705-715` | (Codex) Idempotence allows a retry but does not close or record the window round 2 named: quantization applied, then a later store step or the config transaction fails, and the collection differs from config and record until a retry that may never come; the sparse wipe can stop after earlier batches. (in-model, **High**, carried from P2:82-83, missed by round 2) A store step on an absent collection is an error: `SetVisionQuantization` returns `ErrScope` when the per-dataset collection does not exist (`vision.go:172-174`); `DeleteSparseVectorsByDataset` scrolls the collection, and a missing one answers HTTP 404, which `send` returns as an error. The lab Qdrant has no legacy `ragflow_<tenant>_vision` collection (observed list: only per-dataset `_vision` collections), so with "a failing store step ... returns a named error" every sparse-model change on a vision dataset is refused at the legacy wipe, and a quantization change before the first vision ingest is refused. The fork catches and logs both and saves the config. Fix: absent collection = step done (no-op), pinned; record the window and its recovery. |
| F14 | Partial | P:50; `V/api/apps/restful_apis/document_api.py:934-935` | The list response's `turn2jsonschema(parser_config.metadata)` conversion is still not named. |
| F15 | Resolved | P:40-43; `web/src/pages/dataset/setting/go/hooks.ts:85-124`; `web/src/utils/pipeline-operator.ts:42-44`; Go template operator ids (`Parser:HipSignsRhyme`, ...) | The Go page always resends component-scoped `parser_config` (operator ids contain `:`), so every save from it is refused by name, recorded with its end condition. (in-model, Low) Same class not covered: `PUT /datasets/:dataset_id/metadata/config` (`internal/router/router.go:386`; `internal/service/dataset/metadata.go:130-164`, saved by `kbDAO.UpdateByID(..., {"parser_config": ...})`) writes `metadata` into the unread `knowledgebase.parser_config` of a fork dataset and reports success. Refuse it for fork datasets too, or record it. |
| F18 | Partial | P:51-52; `V/api/apps/restful_apis/document_api.py:1639-1646`; `fork_settings_map.md:109` | The three keys are right (note the fork overwrites with `None`/`False`/`{}` when the dataset lacks them, and only when `run` is RUNNING). The map still says `apply_kb` "merges KB llm/metadata"; commit 1c6dd6040 did not touch it. |
| G-N1 | Resolved | P:7-10; `V/api/utils/validation_utils.py:557, 638`; `V/api/apps/services/dataset_api_service.py:286-307` | `parser_config.ext` mirrored, no whole-config re-validation; `overlapped_percent: 0.05` keeps working. |
| G-N2 | Partial | P:17-22; `internal/entity/dataset.go:64-90`; `internal/service/dataset/helpers.go:69-82`; `internal/ingestion/pipeline/template/` (no `tag`, `resume`); `V/api/utils/validation_utils.py:1015-1031`; `V/api/utils/api_utils.py:465-534` | The alias table is one-to-one but only `naive`↔`general`, so the rule fixes the ordinary backfill and the echo case. Not covered: (a) the fork accepts `tag` and `resume` (and the fork UI enumerates them, production `web/src/constants/knowledge.ts:130,141`), but "Go stores upstream's ids" goes through `canonicalDatasetParserID`, which refuses ids without a builtin template, so a fork-valid create/update with those methods is refused (state: store the fork id unchanged for fork datasets, or refuse by name and record); (b) the fork validator accepts `audio` but `get_parser_config` has no `audio` key (`KeyError`, production `HEAD:api/utils/api_utils.py` likewise) — a fork defect to record; the mirrored port and the startup backfill must define what happens for an `audio` fork dataset (lab today: none). (c) Wording: see N5. |
| G-N3 | Partial (Low) | P:24-25; `V/api/db/services/knowledgebase_service.py:499-502`; `internal/entity/tenant.go:24-25` | The source (owner tenant's `llm_id`) is right. Round 2's fix also asked for the fork's condition (fill only when neither `llm_id` nor `tenant_llm_id` is set) and a record that the backfill reads today's tenant default; neither is stated. |
| G-N4 | Partial | P:11-14 | Field validators now apply; see N1 (field set not closed) and N3 (precedence changed). |
| G-N5 | Resolved | P:28-30; `fork_document.go:98-101`; `runner.go:493-497` | Lock key `forkindex_ragflow_<tenant_id>` and tenant-wide refusal scope stated. |
| G-N6 | Resolved | P:31-35; `internal/ingestion/forkrun/runner.go:192, 223-233`; `sidecar.go:163-185` | Runs that start (read the profile) before the change and index after it fail by name. Vision settings come from the KB config (`V/rag/svr/task_executor.py:414-428`: KB vision keys override the document's), read with the profile at `runner.go:192`, so a re-run after the failure uses the new settings. Placement: the comparison goes right after the tenant lock (`sidecar.go:163`), before the gateway, so text-only calls are covered too (Codex). |
| G-N7 | Resolved | `docs/develop/audits/fork_defects_for_production.md` (F-SET-9, F-SET-10 added in 1c6dd6040) | Both entries exist; their line citations (`dataset_api_service.py:652-731, 735-794`; `document_api.py:349`; `document_api_service.py:124-131`) match the vendored code. |

Summary: resolved F3, F15, G-N1, G-N5, G-N6, G-N7; partial F1, F2, F5, F14, F18, G-N2, G-N3 (Low), G-N4.

## Findings (new in v2.1)

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| N1 | High | P:11-14; `V/api/utils/validation_utils.py:768` (`ext: dict`, untyped), `:1053` (`dataset_id`); `V/api/apps/services/dataset_api_service.py:326, 348, 585, 607`; `V/api/db/services/knowledgebase_service.py:493-496` | (Codex; `dataset_id` in-model) "A key the model does not define is refused" admits every field the model defines, including the `ext` envelope itself and the server-owned path id. `{"ext": {"ext": {"chunk_num": 0}}}` becomes body `ext: {"chunk_num": 0}`, passes validation (untyped dict), and the fork's post-validation `req.update(ext_fields)` merges it — on create into `create_with_name(**kwargs)`, where it overrides `tenant_id`/`created_by`/counters (F-SET-8 reopened). `ext.dataset_id` collides with the injected path id (F8). | Admitted keys = model fields minus `ext` and server-owned fields (`dataset_id`); after the move the post-validation `ext` merge is removed (the dump's `ext` must be empty). Pin `ext.ext` and `ext.dataset_id` refusals. | VERIFIED (code; Codex offline probe) |
| N2 | Medium | P:34-35 ("the v2 RUNNING/SCHEDULED check is dropped"); `internal/ingestion/forkrun/runner.go:289-323` (Run returns after the last index call); `internal/ingestion/service/fork_document.go:211-219` (counts applied after Run, outside the tenant lock); `V/api/apps/services/dataset_api_service.py:636-649` (refusals keyed on `kb.chunk_num`) | (in-model) The generation is compared only by index calls. A run past its last index call but before `docState.apply` lands its chunk count leaves `kb.chunk_num == 0` while its vision points exist. A model change or enable flip in that window passes the `chunks > 0` refusals; v2's empty-collection drop (P2:81-82) then either drops the collection holding that document's points (if "empty" is judged by `chunk_num`; the document ends DONE without vision) or keeps old-model points under a record reconciled to the new model (mixed collection, later runs pass the gate). v2's RUNNING check covered this tail; v2.1 removed it. | Keep the RUNNING/SCHEDULED refusal under the tenant lock (covers admitted runs, including their tails) and the generation (covers runs admitted after the check); or base the vision refusals and the "empty" test on the dataset's actual point count in the vision collection under the lock. Pin the interleaving. | SUSPECTED (interleaving reasoned from code, not executed; the code facts are VERIFIED) |
| N3 | Medium | P:11-12; `V/api/apps/services/dataset_api_service.py:329-348, 588-607` | (Codex; collision in-model) The fork applies top-level `ext` after validation and after the `auto_metadata_config` mapping, overriding body keys. Moving `ext` keys into the body before validation (a) lets the `auto_metadata_config` mapping rewrite an `ext.parser_config` (Codex probe: `enable_metadata`/`metadata` differ on create and update), and (b) leaves undefined what happens when the body and `ext` carry the same key. | Validate the moved keys, but apply them at the fork's precedence: `ext` value wins over the body, after the `auto_metadata_config` mapping; refuse a key present in both if mirroring is not wanted, and record it. | VERIFIED |
| N4 | Low | P:11-12; `gate_f_plan_v2.md:23-25` (F9 raw bytes) | (in-model) The plan does not say where the move happens. Done in Go, it re-serialises the decoded body (`8.0` → `8`, large ints through float64), undoing F9's guarantee that strict typing sees the raw values — for every field, not only `ext`. | Do the move in the validator worker after decoding the raw bytes. | SUSPECTED (implementation not yet written) |
| N5 | Low | P:19-20 | (Codex) "`LegacyParserID` on the way in and `BuiltinParserAliases` on the way out" is right for ports (Go → fork → Go) but reversed if read at the HTTP edge: a request `chunk_method: naive` needs `BuiltinParserAliases` to be stored, a response needs `LegacyParserID`. | Name the boundaries: fork-facing inputs and responses use `LegacyParserID`; fork ids entering Go storage use `BuiltinParserAliases`. | VERIFIED |
| N6 | Low | P:31-33; `internal/ingestion/forkrun/runner.go:192` | (in-model) Which keys count as a "vision-setting change" (the 4 recorded keys, the 19 `VISION_PARSER_CONFIG_KEYS`, `enable_vision_rag`?) is not stated, and the run's generation must come from the same profile read that supplies `kb_parser_config` (`runner.go:192`), or a run can pair new settings with an old generation (fails needlessly) — or the reverse if read separately later. | State the key set (at least `VISION_PARSER_CONFIG_KEYS`, which includes `enable_vision_rag`) and read the generation in the `Profile` call. | VERIFIED (gap in text) |

## Verified clean
- Invariant numbering (P:4) matches `go_lab_rebase_prompt.md`: L29 is the dataset-access fix (`:1091`), the last
  entry; Gate Q1 takes L30 (`go_query_seam_20261008/gate_q1_plan_v2_2.md:8`), so Gate F's L31 does not collide. L18
  (`:450-457`) names `fork_dataset_profile` a Go-only table, so P:36's shared-schema note (Go-only column, migration
  in `internal/dao/migration.go`) holds; L18 also says "No API changes a profile", which v2's "L18 amended" covers.
- The index call holds `forkindex_ragflow_<tenant_id>` (`sidecar.go:163`, key built at `fork_document.go:101`,
  collection `"ragflow_" + tenant` at `runner.go:493`) through the sidecar call, gateway drain and compensation; the
  gateway's vision create/upsert path calls `visionSettingsGate` under it (`sidecar.go:316-341`). A settings change
  that takes the tenant lock first and then the profile row `FOR UPDATE` uses the same order as an index call (lock,
  then `RecordVisionSettings`), so no lock-order inversion.
- A run reads the profile once at start (`runner.go:192`) and the document config separately (`:223`); the plan's
  vision settings come from the KB config (KB vision keys override the document's), so the generation fence plus a
  re-run converges on the new settings.
- `parser_config.ext` in the fork is an untyped dict flattened after validation (`validation_utils.py:638`,
  `dataset_api_service.py:286-298`): mirroring it without re-validation matches the fork.
- The production SDK and fork UI send no top-level `ext` on dataset create/update (`git grep` on production `HEAD`:
  `sdk/python/ragflow_sdk`, `web/src/services`, `web/src/hooks`), so refusing unknown `ext` keys retires no in-repo
  caller.
- `fork_defects_for_production.md` F-SET-9/F-SET-10 line citations match the vendored code.
- Codex ran with `-s read-only`; its transcript contains no patch, and its own `git status` near the end showed only
  untracked `.codegraph/`, `.serena/`, `review_access_fix.md`. The working tree now also shows modified
  `internal/dao/{kb.go,kb_test.go,user_tenant.go}`, `internal/service/{chat_channel.go,connector.go}` (+tests),
  `internal/service/dataset/{update.go,update_test.go}` (mtime 10:41:44-10:41:58, during the Codex run) — another
  session's work (access fix), not made by this review; not reviewed here.

## Tests touched
None (plan review). Only this file was written.

## Verdict
**DO NOT SHIP** (Codex: DO NOT SHIP).

v2.1 settles the fence design (G-N5, G-N6), `parser_config.ext` (G-N1), F15 and G-N7. Blocking: N1 reopens the
F-SET-8 column injection through a nested `ext` (High), and F5's store steps fail on an absent collection, which with
v2.1's "named error" rule refuses every sparse-model change in the lab (High, carried from v2). N2 (keep the RUNNING
check beside the generation), N3 (ext precedence), F2 (defaults for partial profiles: 14 of 24 lab profiles), F14,
F18 and G-N2's `tag`/`resume`/`audio` cases are edit-level. A v2.2 with those text fixes should be SHIP WITH FIXES or
better.
