# Review of the F-e fix round (a11e3647d) and fix round 12 (a693af09e)

Reviewer: codex gpt-6.1-sol (profile: default)

Codex ran read-only (`codex exec -s read-only`), exited 0 and left the tree unchanged (`git status --short` shows
only the untracked `.codegraph/` and `.serena/`). Raw output:
`/tmp/claude-1000/-home-jo-rf-ragflow-go/7640e619-4c36-492c-8672-7660fe70647e/scratchpad/codex-fefix/codex.out`.
Every finding below was checked against the tree and against the fork (`/home/jo/rf/ragflow_p1`, read only). No
production container was touched and no test or build was run.

Scope:
- (A) `a11e3647d`: F-e review fixes, the "Fix round" in `review_f_e.md`, deviations 14 and 15 in `f_e_report.md`,
  L31 in `go_lab_rebase_prompt.md`, F-SET-15 in `fork_defects_for_production.md`.
- (B) `a693af09e`: fix round 12 (`isDuplicateColumnErr`, `migrateLockName`, "Fix round 12" in `review_round11.md`).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | `internal/service/document/fork_document_update.go:161`, `:177`; `internal/service/document/document_dataset_update.go:868` | The fork PATCH probes for indexed chunks before `meta_fields` (`:161`), writes `meta_fields` (`replaceDocumentMetadata`, `:165-175`), then calls `updateDocumentNameOnly`, which probes **again** (`:868`) and can still refuse. Scenario: a PATCH with `name` and `meta_fields` on a document whose first run is indexing. The first probe finds no point, the metadata replacement commits, the run writes its first points (or Qdrant returns a transient error), the second probe refuses with 102. The metadata is changed and the name is not, which breaks the "refused before any write" rule stated in L31 and in deviation 14. A name-only PATCH takes no run lease, so nothing holds off the indexer between the two probes. | Carry the preflight decision into the rename: for example, split `updateDocumentNameOnly` into a probe step and an apply step that takes `sqlOnly`, or add a parameter. The fork PATCH then never probes after a write. Keep the in-function probe for `document_crud.go:149` and the upstream PATCH. `TestForkPatchRenameOnQdrant` currently **pins** the double probe ("no collection" expects `exists, exists`; "no points" expects two `exists`+`scroll` pairs), so update it to one probe and add a case where the second probe would fail (for example a stub that answers the first probe and fails afterwards, with `metadataSvc` set). | VERIFIED |
| 2 | Low | `docs/develop/audits/fork_defects_for_production.md` (F-SET-15, "Effect") | "the client sent any `parser_config` key (the UI's create dialog does)" contradicts the fork's UI. `web/src/pages/datasets/dataset-creating-dialog.tsx:104-109` submits `name`, `parseType`, `embedding_model` and `chunk_method` (or `pipeline_id`). `pages/datasets/hooks.ts:34` and `hooks/use-knowledge-request.ts:355` pass those params unchanged to `kbService.createKb`, a plain POST with no `parser_config`. UI-created datasets therefore get the environment defaults. Only API clients that send a `parser_config` hit the defect. The sentence affects production triage, because it suggests every UI-created dataset is affected. (f_e_report item 4 had stated this only as a condition: "If the fork UI's create sends…".) The mechanism itself is correct. `dataset_api.py:148` → `validation_utils.py:115` `model_dump(by_alias=True, exclude_unset=False)` dumps the `ParserConfig` defaults `vision_sparse_mode="off"` and `vision_sparse_model_id=None` (`validation_utils.py:595-596`). `get_parser_config` deep-merges them over the environment defaults (`api_utils.py:454-455`; `deep_merge` lets `None` override, `api_utils.py:735-743`). `create_with_name` stores the result (`knowledgebase_service.py:499`). | Replace the parenthetical with what the source shows: the fork UI's create dialog sends no `parser_config`, so the affected creates come from API clients (or another caller not identified). Keep "which route created the three `off` datasets was not established". | VERIFIED (fork source); the production counts were not re-checked (no production probe in this review) |
| 3 | Low | `docs/develop/audits/go_fork_settings_20261008/f_e_report.md` item 4 ("Candidate fork defect F-SET-14 … `fork_defects_for_production.md` is not edited here") | Stale after this commit. F-SET-14 is the `auto_metadata_config` defect, and the sparse-default defect was recorded as F-SET-15 in this same commit. A reader following the report's number lands on the wrong entry. | Rename to F-SET-15 and point to the entry (as the fix round does for the other rows). | VERIFIED |
| 4 | Low | `f_e_report.md` deviation 14; `go_lab_rebase_prompt.md` L31 ("Without points (or without the collection) the rename is the fork's SQL-only rename"); `internal/engine/qdrant/COVERAGE.md` `DocumentChunksIndexed` row | The fork's no-point case is not purely a SQL rename. `update()` (`rag/utils/qdrant_conn.py:1586-1600`) always calls `_assert_text_lexical_writable`, which raises while the text-lexical maintenance fence is active, even without a collection. When the collection exists it also calls `_ensure_sparse_schema` and `_ensure_text_indexes` (collection writes), raises if the collection has no `text_lexical` vector, and calls `_assert_text_lexical_ready`. All of these run outside the `try`, after `update_document_name_only` has already renamed the SQL rows (`document_api_service.py:46-70`). On a fenced or unmigrated tenant collection the fork's PATCH therefore fails after renaming. The lab renames and answers success. The lab's outcome is the safer one, but the record calls it parity. | Record the difference (fenced or unmigrated collections; schema ensures not run) in deviation 14 and L31. No code change needed unless parity is wanted. | VERIFIED |
| 5 | Low | `internal/dao/migrate_lock_name_test.go:32` (B); `review_round11.md` "Fix round 12" row 1 | `TestAddColumnAcceptsAConcurrentlyAddedColumn` pins `isDuplicateColumnErr` only. Removing `&& !isDuplicateColumnErr(err)` at the call site in `addColumnIfNotExists` (`migration.go:590`) still passes. The recorded mutation (1060 → 1062) changes the classifier, not the call site, so the record overstates what the pin covers. | Either describe the pin as the classifier's, or add a pin on the call site: integration tier (`builder-test-mysql.sh`) with the column added between `columnExists` and the `ALTER`, or a seam that skips the pre-check. | VERIFIED |

## Verified clean

- **Probe scope.** `DocumentChunksIndexed` (`docengine.go:128-147`) scrolls `ragflow_<tenant>` with `{kb_id, doc_id}` and
  limit 1. This matches the fork's `full_condition` (`{"doc_id"}` plus `kb_id`, `qdrant_conn.py:1590-1592`) on
  `search.index_name(tenant_id)`. The tenant comes from `kb.TenantID`, as in the fork's `DocumentService.get_tenant_id`
  (the knowledgebase's tenant). The scroll projection always includes `kb_id`/`doc_id` (`storage.go:97`), so the
  scope check on the answer works against real Qdrant, not only against the test stub. Vision and legacy tenant-wide
  collections are untouched, as in the fork.
- **Collection missing.** One `exists` request, then false (SQL-only rename), matching the fork's `index_exist` skip
  of the payload update. See finding 4 for the fence.
- **Fail closed.** A transport error refuses with a named error (deviation recorded: the fork's `index_exist` would
  answer false). A `qdrant`-typed engine without the probe refuses before SQL (`TestRenameFailsClosedWithoutTheProbe`).
  Production's engine is the bare `*qdrant.DocEngine` (`engine.Get()`, `document.go:67`).
- **Non-qdrant engines.** `checkRename` returns `(false, nil)`, so `sqlOnly` is false and the previous `UpdateChunks`
  path runs unchanged.
- **Upstream callers.** The upstream PATCH (`UpdateDatasetDocument`) cannot be reached on qdrant: the handler sends
  every request to the fork route when `ForkSettingsMode()` is true. Its `meta_fields` write before the probe is
  therefore inert there. `PUT /documents/:id` (`document_crud.go:149`, `router.go:322`) now refuses an indexed rename
  before the SQL write instead of failing after it, so nothing is broken. It still answers HTTP 500/`CodeServerError`,
  as before. The file-manager rename (`file_folder.go:529`) renames documents in SQL only, as the fork's
  `_rename_linked_documents` does (`file_api_service.py:586-590`).
- **Refusals before writes on the fork PATCH.** Validator, ownership, model error, missing fork row, plan refusal,
  pipeline refusal, `Precheck` (lease and admission) and the rename probe all run before `meta_fields`. Finding 1 is
  the exception.
- **Null clears.** `UpdateDatasetReq` declares `avatar`/`description` as `str | None` (inherited,
  `validation_utils.py:755-756`) and `language` as `str | None` without `exclude_if` (`:1056`). The avatar validator
  passes `None` (`:813`), and the route dumps with `exclude_unset=True` (`dataset_api.py:302`). The columns are
  nullable on both sides (`db_models.py:1267-1271`, `entity/dataset.go:140-144`). Ext values come typed from the
  validator (`canonical_validate.py:293`), so the `default:` failure branch cannot be reached. The fork's
  `update_dataset` passes the dict to `update_by_id` without filtering out `None` values.
- **Raw ids.** The fork branch takes `c.Param` before the trim. The fork's ownership queries use the raw path ids as
  well (`document_api.py:285-293`).
- **Locked re-plan.** `configDelta.merge` reruns `mergeDocumentParserConfig` → `applyEnrichmentOverrideReset` →
  `normalizeTemplateGroupIDs` on the row `UpdateDocumentConfig` holds `FOR UPDATE` (`fork_profile.go:220-262`). That
  is the fork's `merge_document_parser_config` → `apply_enrichment_override_reset` → template-group normalisation
  order (`document_api.py:338-349`). Without a concurrent write, the result is identical to the earlier plan.
  `deepMerge` copies its base, so the delta is not mutated. RAPTOR: `ApplyConfigWrite` still never deletes `raptor`
  (F-SET-13 unchanged). The reset and enrichment decisions stay on the unlocked read, as deviation 15 records.
- **apply_kb.** `checkForkKB` runs after the parse lock and before `clearParseResults`. `applyForkKB` keeps its
  refusal for a row lost in between. The multi-document partial-clear caveat is recorded (L32).
- **`entity.GoParserID`.** It is the only alias mapping in the dataset, document and reset paths. The labdata copy is
  already listed as open.
- **(B) `migrateLockName`.** Deterministic. Its result is at most 64 characters (prefix + 48 hex characters when the
  plain name is too long) and it is the same string for `GET_LOCK` and `RELEASE_LOCK`. `isDuplicateColumnErr` uses
  `errors.As` on `*mysql.MySQLError` 1060 (GORM does not translate 1060). Accepting an existing column regardless of
  its definition matches the existing `columnExists` pre-check.

## Tests touched

- (A) `internal/engine/qdrant/docengine_test.go` (`TestDocumentChunksIndexedFollowsTheForksRenameScope`),
  `internal/entity/dataset_parser_alias_test.go` (`TestGoParserIDStoresTheAlias`), `internal/forksettings/ports_test.go`
  (`TestConfigWriteReplansFromTheLockedRow`, which calls `ApplyConfigWrite` directly; the locked-row wiring was
  checked by reading `WriteParserConfig`), `internal/handler/fork_settings_test.go` (raw ids),
  `internal/service/dataset/fork_routes_test.go` (`profile change then name taken`,
  `TestUpdateForkDatasetNullClearsTheColumn`), `internal/service/document/fork_document_update_test.go`
  (`TestIngestWithApplyKBRefusesBeforeTheClear`, `TestForkPatchRenameOnQdrant`, `TestRenameFailsClosedWithoutTheProbe`).
  `TestForkPatchRenameOnQdrant` pins the double probe of finding 1 and has no case where the two probes disagree.
- (B) `internal/dao/migrate_lock_name_test.go` (finding 5).
- Not run in this review (read only).

## Verdict

**SHIP WITH FIXES.** Finding 1 must be fixed before the rename path counts as "refused before any write". Findings 2-5
are corrections to the record, the production-defect entry and the scope of a test pin. Codex's verdict was also
SHIP WITH FIXES (finding 1 at Medium; it did not raise 2-4 and raised 5 as a test limitation).

## Fix round 2 (2026-10-11)

Each finding was re-checked against the tree and the fork (read only) before acting.

| # | Outcome | Pin | Mutation |
|---|---|---|---|
| 1 | Fixed. `updateDocumentNameOnly` is split: it still runs `checkRename` and then `applyDocumentRename(…, sqlOnly)`, so `document_crud.go:149` and the upstream PATCH keep the in-function check. The fork PATCH runs `checkRename` once, before `meta_fields`, keeps its answer, and calls `applyDocumentRename` with it, so no probe runs after a write. | `TestForkPatchRenameOnQdrant`: "no collection" expects one `exists`, "no points" one `exists`+`scroll`; new case "indexed after the probe" (the stub answers points on every scroll after the first, `metadataSvc` set, body with `meta_fields`): the PATCH succeeds, renames document and file, writes the config and the metadata record, with exactly one probe in the full request list. | M1 second probe after `meta_fields` (`updateDocumentNameOnly` at the rename): KILLED (no collection, no points, indexed after the probe, the last refusing 102 after the metadata write, the reviewed scenario). M2 probe answer dropped (`sqlOnly` false): KILLED (3 cases). M3 no preflight: KILLED (all 5 cases). M4 wrapper without the check: KILLED (`TestRenameFailsClosedWithoutTheProbe`). |
| 2 | Fixed. F-SET-15 "Effect" now says the fork UI's create dialog sends no `parser_config` (`dataset-creating-dialog.tsx:104-109` → `hooks.ts:34` → `use-knowledge-request.ts:355` → `kbService.createKb`), so UI-created datasets get the environment defaults and only API clients sending a `parser_config` (or a caller not identified) are affected. A "Mechanism" bullet keeps `validation_utils.py:115`, `:595-596`, `api_utils.py:454-455`, `:735-743` and `knowledgebase_service.py:499` (all re-read). The "route not established" sentence stays. Production counts not re-probed. | record | n/a |
| 3 | Fixed. f_e_report item 4 is "Fork defect F-SET-15 (recorded in `fork_defects_for_production.md`)"; its conditional UI sentence now cites finding 2. | record | n/a |
| 4 | Recorded in deviation 14, L31 and the COVERAGE.md `DocumentChunksIndexed` row, narrowed after re-reading the fork: `update_document_name_only` calls `update` only when `index_exist` is true (`document_api_service.py:65-71`), so with no collection the fork's rename is SQL-only and matches the lab; the fence, schema ensures, `text_lexical` vector check and readiness check (`qdrant_conn.py:1586-1600`) run after the SQL rename when the collection exists but holds no point of the document, so on a fenced or unmigrated collection the fork fails after renaming while the lab succeeds. The finding's "even without a collection" does not hold at this call site. No code change. | record | n/a |
| 5 | Record narrowed (review_round11 "Fix round 12" row 1: the unit pin covers the `isDuplicateColumnErr` predicate only) and a call-site pin added, since the `builder-test-mysql.sh` pattern made it cheap: `TestAddColumnAcceptsAColumnAddedAfterItsCheckOnMySQL` (integration tier, `migrate_lock_mysql_integration_test.go`, own throwaway database on the throwaway MySQL) registers a test-only GORM raw callback that runs the same `ALTER` on another connection just before `addColumnIfNotExists`' own, so the real server answers 1060 between the check and the `ALTER`. No production seam. | `TestAddColumnAcceptsAColumnAddedAfterItsCheckOnMySQL` | M5 `&& !isDuplicateColumnErr(err)` removed: KILLED (`Error 1060 (42S21)`). |

Tests: `builder-test.sh ./internal/service/document/... ./internal/dao/... ./internal/engine/qdrant/... -count=1` ok;
`builder-test-mysql.sh ./internal/dao/... -count=1` ok; vet (`builder-vet.sh`, document and dao; `-tags integration`
dao) 0; gofmt clean. Mutation logs and backups: `scratchpad/fefix2/`.

Open: the probe-to-rename window on the fork PATCH is unchanged (a run that writes its first points after the single
probe keeps the old title in those points; deviation 14 "Window"); a name-only PATCH still takes no run lease.
