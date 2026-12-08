# U3 layer 5, round 3d: parser D3b and the ingestion/task fixture (fresh implementer, saved by the lead)

Brief: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l5/r3d/brief.md` (advisor pass before launch). Logs, mutants
(`mut/<id>/run.log`), notes: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l5/r3d/`. The implementer's reply is
saved here condensed (facts and citations kept).

**Outcome.** Both items staged, no commit. Tree `ff6a7d605`; 9 paths, +144/−1 against `df1d2922e`. The only
production change is D3b: `deprecatedHTML4Excel` and its three call sites, plus a comment in the migration. The
fixture change is test-only. The `ingestion/task` baseline FAIL is gone, and buildguard shows the same 14 rows.

## Lead pre-launch decisions (brief facts, 2026-12-08)
- **Baseline on `df1d2922e`** (`r3d/lead_baseline.log`): `parser/parser`, `dao` and `ingestion/component` are ok.
  `ingestion/task` has one FAIL: `wiki_products_vectorless_test.go:82` (`complete active plans are required`).
  `tools/buildguard` has the same 14 rows as 3c (`r3d/lead/bg_rows.txt`; identical file:line set).
- **Q-HL: take upstream** (ruled below). The implementer made no change for it.

## Items
### D3b (ruling Q-D3b-2), staged tree `d1f9b16d0`
- **Production:**
  - `office_table_render.go:512-521`: `deprecatedHTML4Excel` with HEAD's doc comment, verbatim (diff against HEAD
    `:585-594` is empty).
  - Its call sites, each on the line before `deprecatedChunkRows`: `csv_parser.go:78`, `xls_parser.go:61`,
    `xlsx_parser.go:55`.
  - `dao/ingestion_parser_config_migration.go:215-216`: HEAD's two comment lines; the key list is unchanged.
- **Tests:**
  - Restored verbatim from HEAD: `TestCSVParserHTML4ExcelIsIgnored` (`csv_parser_test.go:80-102`, plus the
    `reflect` import) and `TestXLSXParserHTML4ExcelIsIgnored` (`office_table_render_test.go:62-92`). HEAD's shape
    assertions hold on the tag's renderer.
  - New: `TestSpreadsheetParserWarnsForDeprecatedHTML4Excel` (`xls_tcadp_test.go:272-335`). It runs 12 cells
    (CSV/XLS/XLSX × `true`/`false`/absent/string `"true"`), each with its own observer. Its messages are `:323`
    (no warning wanted), `:328` (one warning wanted) and `:331` (the `parser` field).
- **Mutants** (`mut/<id>/run.log`), each red only on its own cells:

  | Mutant | Red cells | Message |
  |---|---|---|
  | `d3b-warn` | the 3 `true` cells | `:328 … want one deprecated html4excel warning` |
  | `d3b-false` (`ok \|\| enabled`, because the briefed `ok` alone does not compile) | the 3 `false` cells | `:323` |
  | `d3b-csv`, `d3b-xls`, `d3b-xlsx` | only that parser's `true` cell | `:328` |
  | `d3b-field` (extra) | the 3 `true` cells | `:331 warning parser = spreadsheet, want "CSVParser"` |
  | `d3b-absent` (extra) | the absent cells only | `:323` |
  | `d3b-string` (extra) | the string cells only | `:323` |
- **Wire mutants skipped (G1):** no existing field changes the emitted items without an error.
  - CSV `ParseMethod = "tcadp"` fails at `csv_parser_test.go:94` with the `tcadp_common.go:58` error, not with
    `changed the wire`.
  - XLSX `textOnly` only switches the image sink (`xlsx_parser.go:109-110`), and the test workbook has no images, so
    the test stays PASS.
- **Impact:** `deprecatedChunkRows` and `ConfigureFromSetup` callers via CodeGraph, and a literal grep of
  `ConfigureFromSetup` (172 lines before, 176 after; files `grep_ConfigureFromSetup*.txt`).
  - Dynamic sites: `parser_dispatch.go:39/103` (ingestion dispatch) and `file_content.go:245-246` (passes only
    `layout_recognize`).
  - No reader of `html4excel` in `parser/parser` besides the restored function.

### Fixture (ruling r1 `:286-287`), staged tree `ff6a7d605`
- **Change:** `wiki_products_vectorless_test.go` passes one `kc.WikiMapActiveState`: `Key "wiki-map-active"`, scope
  `t1`/`kb1`/`d1`, plan `entity/alpha`. `fullReplace` stays false and every assertion is kept (`err` is now at `:86`).
- **Pin:** the test passes (`fx_narrow.log`).
- **Mutant `wv-store`:** drop the `ErrStoreMissing` return in `chunkstore.go`. Red at `:86` with `err = qdrant PUT
  /collections/chunks_ragflow_t1_kb1/points: HTTP 404: {"status":{"error":"Not found"}}; want ErrStoreMissing`. That
  is the store's 404, not the plans precondition.
- **Impact:** `replaceDirtyWikiProducts` ← `compileDirtyWikiDocument` (`knowledge_compiler_wiring.go:212,223,235,273`),
  14 reconcile tests and this pin. `dirtyWikiPlannedSlugs` ← `replaceLockedDirtyWikiProducts:459` only. No
  production symbol changed.

## Gate (implementer)
- **No-tag compile** (`g1_notag.log`): 161 ok. Only `cmd` FAILs, with the same single `fork_abstain_test.go:41:87`
  error; the package set equals 3c's.
- **`integration`, `manual`, `e2e` compile** of the three packages (`g2_*.log`): all ok. `deepdoc/native` FAILs under
  `integration`/`manual` only on gitignored fixtures (known).
- **Unit `-v`** (`g3_unit.log`): `parser/parser`, `ingestion/task`, `dao` and `ingestion/component` are ok.
  `tools/buildguard` has the same 14 rows; the file:line+text sets are identical. The FAIL/SKIP set equals the
  baseline minus the fixture test.

## Open risks (implementer)
- **G1:** the two restored wire tests have no killing mutant (see above).
- `mutate.sh` prints at most 12 verdict lines, and its filter misses `_test.go:NN:` messages. All quotes come from
  the run logs.

## Lead check (2026-12-08)
- **Tree and diff:** `git write-tree` = `ff6a7d605`; `git diff --quiet` rc 0; only `?? .codegraph/`. `git diff
  --cached --stat df1d2922e` shows 9 files, +144/−1. The lead read the production and fixture hunks: only the briefed
  lines.
- **Unit re-run** (`r3d/lead_unit.log`) of `parser/parser`, `ingestion/task` and `dao`: rc 0, all ok, and 12 subcell
  PASS lines for the log test.
- **Lead mutant `lead-d3b-xlsx`** (`r3d/lead/mut/`), which drops the XLSX call: only `xlsx/true` is red, with
  `xls_tcadp_test.go:328: XLSXParser html4excel map[html4excel:true]: warnings = [], want one deprecated html4excel
  warning`.
- **Snapshot:** `refs/wp17/u3-l5r3d` = `6e39f64a6` (tree `ff6a7d605`, parents `72032afa8`, `43ee1ef65` = `v1.1.0`).

## Lead rulings (2026-12-08)
- **Q-HL: take upstream.** `analyze_hyperlink` and `hyperlink_urls` stay out of `ingestionRetiredFlatKeys`.
  - **Answer to r3_7's question:** vendored `naive.chunk` is reachable from a canonical mode, but only with a
    fork-table config, which the migration never touches. HEAD and the tree therefore send identical configs to
    `naive.py`, and restoring the keys would change nothing on that path.
  - **The migration's tables:** it rewrites only `knowledgebase` and `document` rows
    (`ingestion_parser_config_migration.go:258`). `git diff 72032afa8` of the file changes only the keys, the comments
    and upstream's converters, not the target tables.
  - **The only chunker call path:** `canonical.py:574` `compute` → `canonical_bootstrap.py:580`
    `load_chunk_service` → `:687` `build_chunks` → `chunk_builder.run_chunking:107-117`. Its `parser_config` comes
    from `request["task"]`.
  - **Every Go sender of a config** builds it with `forkrun.PlanConfigs` (`runner.go:1090`: `fork_document_config`,
    else `fork_dataset_profile`): `runner.go:511,555,582`, `admit.go:317-319`, `visualgraph.go:114`,
    `forkeval/abstain/command.go:268`.
  - **No fork-table writer copies the lab `knowledgebase`/`document` row's `parser_config`:**
    - fork create (`fork_routes.go:357`);
    - `SnapshotDocumentConfig` (`document_crud.go:563`);
    - the five `UpdateDocumentConfig` callers and `UpdateConfig` (`fork_routes.go:601`);
    - the settings backfill (`dao/migration.go:1623`: stored fork config plus `ParserID`);
    - the labdata importer (production rows into the fork tables).
  - **Fork behaviour is unchanged:** a fork config with `analyze_hyperlink: true` still fetches linked pages in the
    sidecar (`naive.py:1321,1385,1670`). That is the fork's retained behaviour, the same in production, and outside
    this merge's scope.
- **D3b: accepted** as staged, including the `d3b-false` substitution (`ok || enabled` behaves like the briefed
  `ok`).
- **G1: accepted, no wire mutant.** The two wire tests are HEAD's pins of a negative (the flag selects nothing), and
  no production path reads the key, so a killing mutant would need new production code (ruled out). The log cells
  pin the restore. The wire tests stay as regression guards: a future reader of `html4excel` that changes the items
  turns them red.
- **Fixture: accepted** (r1 ruling; the subject, the store refusal, is unchanged, and `wv-store` is red with the
  store's 404).
- **Finding, not fixed:** `mutate.sh`'s summary filter misses `_test.go:NN:` lines. Read `mut/<id>/run.log` for
  verdicts (as 3c did). This is a tool note, not a product defect.
