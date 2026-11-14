# Seam audit enumeration: summary (2026-11-14)

Design: `design.md` (same folder). Per-hunk tables: `enum_E1.md` … `enum_E6.md` (E1/E2 = the 12 trial-merge conflict
files; E3 `service/document`; E4 other `internal/service`; E5a/E5b the remaining Go files; E6 web, deleted upstream
files, build files). Baseline: merge base db1cd5929 (v1.0.0), upstream origin/main f9a53a377, trial-merge tree
4d97b29d0. Read-only units; no code changed. Line counts in E5a/E5b are estimates (±5 per split row).

## Totals (rows / changed lines; summed by script from the unit files)

| Unit | A fork logic | B upstream fix | C ruled port | D hook | E deletion | NONE |
|---|---|---|---|---|---|---|
| E1 | 12 / 604 | 6 / 39 | 7 / 345 | 15 / 105 | 0 | 1 |
| E2 | 15 / 344 | 6 / 80 | 4 / 159 | 18 / 67 | 0 | 0 |
| E3 | 16 / 1,091 | 2 / 68 | 11 / 281 | 33 / 315 | 0 | 4 |
| E4 | 12 / 493 | 15 / 445 | 0 | 42 / 347 | 3 / 53 | 12 |
| E5a | 20 / 880 | 4 / 160 | 8 / 330 | 21 / 190 | 3 / 50 | 9 |
| E5b | 11 / 253 | 5 / 248 | 17 / 587 | 25 / 172 | 2 / 30 | 4 |
| E6 | 14 / 682 | 0 | 8 / 62 | 29 / 333 | 5 files / 418 | 1 |
| **Total** | **100 / 4,347** | **38 / 1,040** | **55 / 1,764** | **183 / 1,529** | **13 / 551** | **31** |

UNRESOLVED rows: 0. Totals as corrected by review r1 (F3: `enum_E1.md` row 54 B → C, about 230 lines; F4:
`enum_E4.md` rows 1, 4, 5 B → A, about 93 lines). Not yet folded into the totals (F5): the "D (not minimal)" rows
(`enum_E4.md`, 9 rows listed at its line 303; `enum_E2.md` row 4 `GetDataset`; `enum_E5a.md` `IngestionTaskDAO.Delete`)
each split into a minimal hook (D) and a body (A) in their untangle designs; `IngestionTaskDAO.Delete` narrows the
delete for every dataset and writes `MarkVisualGraphDue`, so its body is fork behaviour.

Coverage notes (review r1 F2): tests are excluded by design, but 15 lab-modified test files are also edited upstream,
and merge defect 7 sits in that set; the next merge plan type-checks the merged tree including tests. Rows missing
from the tables: `scripts/restart_ingestor.sh` (+6, migrate before stop: class D, same purpose as the `build.sh`
row), `.gitignore`, `AGENTS.md`, `web/AGENTS.md` (repository guidance, upstream edited both AGENTS files: class E,
merged by hand at each merge).

## Merge defects found ahead of the next upstream merge (each verified by the main agent)

Clean in git, broken after the merge (the trial-merge conflict list does not show them):
1. `internal/handler/dataset.go`: upstream dropped the `time` import; the lab's `forkDatasetRoutes` uses `time.Duration`
   (line 62). Build break.
2. `internal/server/api/server.go:343`: `wireForkRetrieval(…, retrievalAdapter, …)`; upstream moved the adapter into
   `bootstrap.InitializeRetrievalServices`, which returns nothing. Build break; needs a design choice (return the
   adapter, or a fork accessor).
3. `internal/service/chunk/chunk.go` merged lines 1317 and 1594: upstream's new `"Failed to store chunk image: " +
   err.Error()` lands where the lab named the error `storeErr`; a failed store dereferences the wrong error. Runtime
   defect, no build error.
4. `web/src/components/excel-to-html-form-field.tsx` deleted upstream; imported by
   `fork-profile/configuration/naive.tsx:7` and `fork-profile/chunk-method-dialog/index.tsx:32`. Web build break.
   Upstream also removed `html4excel`, `task_page_size`, `raptor`, `graphrag` from `IParserConfig` (compile risk, not
   verified).
5. `isDuplicateColumnError` renamed by the lab to `isDuplicateColumnErr` (E5a): compiles today; any new upstream use
   breaks it.
6. `build.sh` (upstream rewrite) reads the native pins from `go.mod`: pdf_oxide 0.3.73 → 0.3.78, office_oxide 0.1.16 →
   0.1.17 on merge; a separate `GO_LAB_BUILD` root per pin set.
7. (review r1 F1, verified by `go vet` on the merged tree) upstream #20241 (`5d008556d`) changed `Connector.Config` to
   `entity.ConnectorConfig`; `internal/dao/connector_lockorder_test.go:34,85` and `internal/service/chat_channel_test.go`
   (merged line 397) still build it as `entity.JSONMap{}`: the `dao` and `service` test builds fail.
8. Lab tests call `handleAndExecute(handle)` with one argument; upstream added the `w *worker` parameter
   (`enum_E2.md:142`). Test build break.

Review r1 type-checked the merged Go tree (`go vet`, CGO off; tree extracted to the scratchpad, conflicts resolved by
hand): only 1, 2, 7 and 8 fail to build. Not type-checked: the merged web tree (no `node_modules`; the `IParserConfig`
risk under 4 is open) and cgo-only files.

## Cross-cutting findings

- **Extra database reads on non-fork paths** (≈20 sites across E2-E5b): the fork-profile predicate reads the dataset
  profile on every chat turn, dataset search, retrieval test, document list/PATCH, delete, re-parse, agent and dify
  retrieval; a chat turn can read it twice. A failed read can fail a non-fork request ("failed to get documents"). One
  shared design (a cheap fork predicate, e.g. cached per dataset or carried on the loaded entity), not per-site fixes.
- **Behaviour changes for every dataset with no rebase-prompt invariant**: task reset and running-state refusal,
  sync flow, duplicate-name refusal (E3); session-delete id handling, bulk chat delete trimming, connector rebuild
  abort, synonym order (E4); REST connector id and metadata coercion, searchbot final SSE message (E5b); the lab web's
  create form makes every new dataset fork-profile (E6). Each needs a decision: general fix (keep, upstream PR
  candidate, invariant) or reshape to fork-only.
- **Stale or incomplete invariants**: L28 (status toggle now skips the TOC row, `7c81e0145`), L36 (says the pydantic
  checks are gone; 196 lines remain), L37 (RC-37 bullet misses the pair normalizer), L16 (enrichment stamp), L34
  (`sessionIDsFromValue`), L33 (deleted `default_admin_password_test.go`; also describes upstream as falling back to a
  public password, which it did not at the merge base: review r1 F3). Ledger-only owners with no L-section: D24
  slices A/B (web), `GET /symbol_maps`, the config redactor, document projections.
- **Upstream-PR candidates (class B, about 1,040 lines)**: agentic-search weights, `RebuildConnector` counter, metadata
  encoding, config redaction (≈225 lines, should leave `config.go` for its own file), `SetupTestDB` isolation and
  others (review r1: the default superuser password and the session-id parsing are fork policy, not upstream fixes); several have no register entry (the register is
  production-fork scoped, so these are PR candidates, not register rows).
- **Open decision**: `ModelTypeDecision` moved from 1<<7 to 1<<9 (L38) with no remap of stored values (E5a).
- **Non-minimal hooks**: the fork classify/mixed/no-workers block is duplicated in `chunk.go` and `search.go`, and
  `classifyForkScope` exists in the dify handler (E4); one helper.
- **Cosmetic churn to revert** (no invariant, zero risk): `autoMigrateModels` reshaping (E1), `stampDocumentAvailability`
  extraction (E5b), stray blank-line edits, lost doc comments (`DuplicateName`, `deleteDatasetEngineData` duplicate).

## Largest class-A clusters (the untangle work list, for separate designs)

| Cluster | Files | ≈Lines | Note |
|---|---|---|---|
| Document sync rewrite | `service/document/sync_document.go` | 413 | Lab replaced upstream bodies; no small hook |
| Fork migrations | `dao/migration.go`, `dao/database.go` | 400+ | Restructured migrate sequence is the main merge-cost driver |
| User delete helpers | `admin/user_delete.go` | 300 | Lock-order permutation needs its own design |
| Document PATCH validation, rename guard | `service/document/document_dataset_update.go` | 300 | |
| Chat model-pair normalizer, PUT merge | `service/chat.go` | 207 | |
| Help text, Kvrocks lock extensions | `cmd/ragflow_server.go`, `engine/kvrocks/redis.go` | ~250 | |
| Dataset delete orchestration, VG wipe | `service/dataset/crud.go` | 106 | |
| Web fork types, create form, settings dispatch, locale | `web/src/...` | 682 | Fork-owned module + slot props |
| Storage object sizer | 5 `internal/storage` files | 94 | One fork-owned file |
| Qdrant config, engine construction | `server/config/doc_engine_config.go`, `engine/global.go` | ~80 | Fork-owned factory |

## Next

Review r1 (sol, 2026-11-14): SHIP WITH FIXES, F1-F5 verified and folded above (report kept as
`review_r1.md`). Then: fix the eight merge defects as part of the next
WP17 merge plan; one design for the fork predicate; operator decisions on the all-dataset behaviour changes and the
`ModelTypeDecision` bit; untangle designs per cluster, each reviewed before code.
