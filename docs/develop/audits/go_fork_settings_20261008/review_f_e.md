Reviewer: codex gpt-6.1-sol (profile: default)

# Review of Gate F slice F-e (commit a98fe32e9), 2026-10-10

Every Codex finding was re-verified against `git show a98fe:<path>` and the fork (read-only) by the Claude reviewer;
three of the seven findings below are the Claude reviewer's own (5, 6, 7). Severities were adjusted where
verification disagreed (see Verdict). Scope: `git show a98fe` only. Contract: gate_f_plan_v2.md (+ v2_1, v2_2,
v2_3), f_e_report.md (recorded deviations 1-13 not re-reported), L18/L31 in go_lab_rebase_prompt.md. No tests or
builds were run. Codex raw output:
/tmp/claude-1000/-home-jo-rf-ragflow-go/7640e619-4c36-492c-8672-7660fe70647e/scratchpad/codex-fe/codex.out

## Findings

| # | Severity | File:Line (at a98fe) | Issue | Failure scenario | Fix | Status |
|---|---|---|---|---|---|---|
| 1 | High | internal/service/document/fork_document_update.go:169-172 (via document_dataset_update.go:828-858) | The fork PATCH's rename reuses `updateDocumentNameOnly`, which commits `document.name` and the file name in SQL, then calls `docEngine.UpdateChunks` with `docnm_kwd`/`title_tks`/`title_sm_tks`; the qdrant engine's `UpdateChunks` accepts only `available_int`, `pagerank` and pagerank removal and answers `unsupported("chunk update …")` (an `ErrUnsupported` error, connector.go:734) for anything else (internal/engine/qdrant/docengine.go ~505-545), before even checking the collection exists. The helper was already used by the upstream PATCH and `document_crud.go:149` on qdrant before this commit (pre-existing lab defect); F-e makes it the fork route's only rename path. | On the lab (qdrant), every PATCH `{"name":"x.pdf"}` on any fork document, parsed or not, returns code 102 with the engine's unsupported error after the SQL rename has committed; the rest of the PATCH (config write, reset, `enabled`) is skipped. The fork renames the points (`qdrant_conn.update`, any payload key) and only when the index exists (`document_api_service.py:65-70`). `TestForkPatchRenamesAndToggles` passes only because its fixture has no doc engine. | Give the qdrant engine the fork's payload update for `doc_id` conditions (docnm_kwd, title_tks, title_sm_tks), skipped when the collection does not exist, or refuse a rename before any write until it does; pin with the real qdrant adapter (httptest) rather than a nil engine. | VERIFIED |
| 2 | Medium | internal/service/dataset/fork_routes.go:405-409 | Dataset update drops explicit `null` for `avatar`, `description`, `language`: only string values reach `updates`. | `UpdateDatasetReq` declares all three `str | None` (validation_utils.py:755-756, 1056) and the update dump is `exclude_unset=True`, so `PUT {"description":null}` (or the same via an admitted top-level `ext`) reaches `KnowledgebaseService.update_by_id` and clears the column in the fork; the lab answers success and keeps the old value. | Build the column updates by key presence and write `nil` as NULL for these three; pin clearing through the body and through `ext`. | VERIFIED |
| 3 | Low | internal/handler/document.go:1832-1851 | The fork PATCH branch is taken after the upstream handler trims `dataset_id`/`document_id` and refuses blank ids, so the fork route receives normalised ids, unlike the dataset update branch, which passes `c.Param("dataset_id")` untrimmed (report: "update passes … untrimmed (F8)"). | A path id with encoded leading/trailing spaces matches the real dataset/document in the lab while the fork's `KnowledgebaseService.query(id=…)` refuses ownership; a whitespace-only id with `{"name":null}` answers Go's `dataset_id is required` (101) before the fork's null-name refusal (102). Edge inputs only. | Take the fork branch before the trimming and pass the raw params, as the dataset update does; pin a padded id. | VERIFIED |
| 4 | Low | internal/service/document/fork_document_update.go:104, 318-323; internal/dao/fork_profile.go UpdateDocumentConfig | The PATCH plans its full merged config from an unlocked read (line 104) and the locked writer merges that full snapshot (`ApplyConfigWrite` dfs_update of `w.Config`), so the row lock does not prevent lost updates between concurrent config PATCHes on one document. | PATCH A `{"parser_config":{"chunk_token_num":256}}` and PATCH B `{"parser_config":{"layout_recognize":"Docling"}}` both plan from the old row; the later write restores the other's old value; both answer success. This is the fork's own behaviour (it merges `doc.parser_config` read before `update_parser_config`), and `DocumentService.update_parser_config` (document_service.py:1409-1429) re-reads the row and dfs-updates the full merged config without a lock, so it is parity, not a regression; Codex rated it High, downgraded because the fork has the identical race and no contract item requires serialisation. | Either record it as a fork-parity race in f_e_report.md, or re-plan inside `UpdateDocumentConfig` from the locked row with the submitted delta. | VERIFIED (fork parity) |
| 5 | Low | internal/service/document/document_parse.go:98-108; fork_document_update.go:369-399 | `applyForkKB` refuses a fork document without a `fork_document_config` row only after `clearParseResults` (RerunWithDelete) has purged the prior output. | A fork document missing its row (should not exist after F-d's backfill, but the refusal exists for that case) re-parsed with `delete=true, apply_kb=true` loses its chunks and is not enqueued; the fork has no such refusal. Contradicts the slice's "every refusal before any write" rule for this lab refusal. | Check the row's presence (or the whole apply_kb plan) before the clear, and apply it after. | VERIFIED |
| 6 | Low | internal/service/dataset/fork_routes_test.go:357-416 | No update refusal case has a profile change followed by a later refusal: every case either changes no profile (`name taken` sends only `name`) or refuses inside the `UpdateConfig` callback. | A mutation passing `dao.DB` instead of `tx` to `UpdateConfig` (profile committed before a name/embedding/pagerank refusal) survives the suite; the rollback the review checklist asks about is correct today (fork_routes.go:357-489 runs everything in one transaction) but unpinned. | Add a case `{"name":"other","parser_config":{"chunk_token_num":256}}` asserting the profile is unchanged. | VERIFIED |
| 7 | Low | internal/service/dataset/fork_routes.go:108-113 and internal/service/document/fork_document_update.go:352-359 | `goParserID` and `forkStoredParserID` are the same function in two packages (AGENTS.md: collapse duplicate implementations). | Drift risk only: a change of the G-N2 storage mapping in one copy leaves the other route storing the other id. | One exported helper next to `entity.BuiltinParserAliases` / `LegacyParserID` (e.g. `entity.GoParserID`). | VERIFIED |

## Verified clean

- Update: every refusal sits inside one `dao.DB.Transaction`; `UpdateConfig` runs on `tx` (a savepoint) and callback
  refusals propagate through `routeErr`, so a later refusal rolls back the profile write. Lock order knowledgebase row
  (`lockAccessibleDatasetForUpdate`, FOR UPDATE) then profile (`readProfileConfig(..., true)`) matches L18.
- `UpdateDocumentConfig` never creates a row (`ErrNoDocumentConfig`), locks the row FOR UPDATE, writes nothing on an
  equal config; `applyForkKB` reads the profile unlocked then locks the document row, no inverse lock order.
- Fork parity: update message/order (no properties, lacks permission, vision guard, chunk-method block, pipeline
  clearing on any truthy `parser_id`, vision selection before name/embedding/pagerank) matches
  dataset_api_service.py:573-795; PATCH null-name (102) before ownership, model message (102) after
  (document_api.py:277-295); `server_error_response` port (401, index_not_found, not_found, repr).
- `apply_kb` copies `llm_id`, `enable_metadata`, `metadata` after the clear and before the enqueue (document_api.py
  1639-1646 order).
- Validator wiring: absent block → `ErrNotConfigured` named refusal (`CodeServerError` via `Failure`); `Bounded` bounds queue
  wait plus call; worker errors become a named `Failure`; started only in `startServer`, restored on stop.
- The upstream `CreateDataset` refusal on qdrant has one caller (the handler), which takes the fork branch first;
  non-qdrant engines take the unchanged upstream path (`upstreamParserConfig` is a pure extraction).
- Document PATCH answers cannot fall through `DocumentEarlyError`/`DocumentModelError`: `CheckAnswer`
  (validate.go:376-410) admits only stages `name`/`model` for `document_update` messages, ext refusals only for
  dataset kinds, and exceptions as `Error`; boundary answers are client errors (`Failure`).
- Body bound: `MaxBody + 1` read, over-bound refused by name; raw Content-Type passed.
- Qdrant `SupportsPageRank` is true, so pagerank behaves as in the fork.
- The three retired F-d tests are replaced by `TestCreateForkDatasetStoresTheValidatedDump` and
  `TestCreateForkDatasetRefusesBeforeWriting` ("audio").

## Tests touched

Read, not run: fork_routes_test.go, fork_document_update_test.go, fork_document_config_test.go, create_test.go,
route_test.go, fork_settings_test.go (handler), fork_sidecar_config_test.go, fork_admission_test.go. Gaps: findings 1
(nil engine hides the qdrant rename failure), 6 (rollback after a profile write), 2 (null clears).

## Verdict

SHIP WITH FIXES: fix 1 (High: every rename on the lab fails after committing the SQL rename) and 2 before the lab
serves these routes (they cannot serve before `fork_sidecar.validate` is configured anyway, report blocker 1); 3-7
are Low.

Codex's verdict was DO NOT SHIP on four findings (rename High, concurrent PATCH High, null columns Medium, path ids
Medium). Moved: the concurrent-PATCH lost update is the fork's own race (update_parser_config re-reads and merges the
full snapshot unlocked), so Low/parity; the path-id normalisation only differs on padded or whitespace-only ids, so
Low. The rename defect is a fix before serving, not a reason to block the slice.

## Fix round (2026-10-10, not committed)

Each finding was re-verified against the tree and the fork (read-only) before acting.

| # | Outcome | Change | Pin (mutation) |
|---|---|---|---|
| 1 | Fixed by a refusal, not by a Go payload update. Verified: the fork's rename (`document_api_service.py:54-70`) calls `update({"doc_id"}, {docnm_kwd, title_tks, title_sm_tks}, index_name(tenant), kb_id)` only when `index_exist`; in `qdrant_conn.py:1586-1704` the title fields are `TEXT_LEXICAL_SOURCE_FIELD_NAMES` (`text_lexical.py:27-36`), so every matched point is re-upserted with a rebuilt `text_lexical` vector (`build_text_lexical_vector`) and the generation marker. Go has no port of that encoder or of `rag_tokenizer`, and L4/L17 keep content writes with the sidecar (L17 already lists rename as refused), so a Go payload update cannot be made safe this round. The lab now probes before any write (`qdrant.DocEngine.DocumentChunksIndexed`: collection existence, then one `{kb_id, doc_id}` point): points → named refusal `fork_rename_indexed`; no collection or no point → the fork's SQL-only rename (document and file rows); probe failure → refusal. The probe runs in `updateDocumentNameOnly` (so `document_crud.go:149` and the upstream PATCH also refuse before SQL on qdrant) and on the fork PATCH before `meta_fields`. Vision and legacy tenant-wide collections: the fork's rename writes neither (only `search.index_name(tenant_id)`), so the lab does not either. | `internal/engine/qdrant/docengine.go`, `document_dataset_update.go`, `fork_document_update.go`, `COVERAGE.md` | `TestDocumentChunksIndexedFollowsTheForksRenameScope` (real adapter, wire fake), `TestForkPatchRenameOnQdrant` (real adapter on an httptest server: no collection, no points, indexed, failing engine; document/file names, config row, meta writes and request list) — X01-X08 killed |
| 2 | Fixed | `avatar`/`description`/`language` by key presence; `null` writes NULL; another type is a named failure | `TestUpdateForkDatasetNullClearsTheColumn` (body and ext) — X09 killed |
| 3 | Fixed | fork branch before the trimming, raw `c.Param` ids | `TestForkDocumentPatchTakesTheRawRequest` (padded and whitespace-only ids) — X10 killed |
| 4 | Fixed | `ConfigWrite` carries the submitted delta (unexported); `ApplyConfigWrite` re-derives the fork's merge (merge, enrichment reset, template-group normalisation) from the locked row inside `UpdateDocumentConfig`'s transaction. Reset/enrichment decisions stay on the unlocked read (the fork's). | `TestConfigWriteReplansFromTheLockedRow` (two PATCHes planned from one stale read, both keys kept) — X11, X12 killed; X13 (re-plan without the reset) killed by the golden |
| 5 | Fixed | `checkForkKB` before the clear; `applyForkKB` keeps its own refusal for a row lost in between | `TestIngestWithApplyKBRefusesBeforeTheClear` — X14 killed |
| 6 | Pinned | case `profile change then name taken` | X15 (`UpdateConfig` on `dao.DB`) killed by the profile-unchanged assertion (KB rows equal in the log; not a lock error) |
| 7 | Fixed | `entity.GoParserID`; `goParserID`, `forkStoredParserID` deleted; `storedParserID` uses it | `TestGoParserIDStoresTheAlias` — X16 killed |

Mutation runner `scratchpad/fefix/fefix_mutate.py` (scratch copies mounted read-only over `/src/<file>`), logs
`scratchpad/fefix/mut/X*.log`: 17 mutants, 17 killed (X12 first did not compile and was rewritten). X17: the probe
fails closed (a `qdrant`-typed engine without `DocumentChunksIndexed` refuses before the SQL write;
`TestRenameFailsClosedWithoutTheProbe`); production's engine is the bare `*qdrant.DocEngine` from `engine.Get()`
(`internal/engine/global.go`), so this is a guard, not a live path.

Notes: finding 5's check is per document in `StartParseDocuments`; a multi-document ingest still clears and enqueues
earlier documents before a later one refuses (the whole-batch deviation L32 already records). L17's method list does
not name `DocumentChunksIndexed`; `COVERAGE.md`, which L17 anchors, does. Edit method (disclosed): besides Edit, the
two call-site renames used `sed -i`, and Python exact-string replacement (each asserted to match once) was used for
one `docengine_test.go` case, the rename pin's body and assertions, the three `go_lab_rebase_prompt.md` L31 hunks and
the `f_e_report.md` hunks.

Verification: builder gofmt/vet on entity, engine/qdrant, forksettings, service/document, service/dataset, handler →
clean; `builder-test.sh` on dao, forksettings, handler, service, entity, server, cmd, ingestion, forkquery, router,
syncer, admin, engine → no FAIL (`fefix/final.log`); integration tier against the real validator (f_e_report recipe):
`TestIntegrationForkPatchWithTheRealValidator`, `TestIntegrationForkDatasetRoutesWithTheRealValidator` PASS.

Commit a693af09e (fix round 12) read: `migrateLockName` is deterministic (SHA-256 of the database name, hex cut to
48 characters after the 16-character prefix, ≤ 64 characters, the same string for `GET_LOCK` and `RELEASE_LOCK`);
`isDuplicateColumnErr` matches only `MySQLError` 1060 (GORM's `TranslateError` leaves 1060 untranslated), which
accepts an existing column whatever its definition, as the `columnExists` pre-check already does. No defect found.

Open: renaming an indexed document needs a sidecar/gateway mutation (later gate); the labdata importer keeps its own
`canonicalParserID` copy of the alias mapping (`internal/forkquery/labdata/columns.go:196`, not in this slice).
