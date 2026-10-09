# Review: labdata fix round 2 (6115c757e) — release gate

Scope: `internal/forkquery/labdata/` at 6115c757e (`git diff b6a5cb904 6115c757e -- internal/forkquery/labdata/`;
the package changed only in this commit). Context: `review_labdata.md`, `review_labdata_fix.md`,
`labdata_implementation_report.md` "Fix round 2".

Reviewer: codex gpt-6.1-sol (profile: default), output `/tmp/ragflow-go-codex-review-labfix2-7640e619.out`
(exit 0, verdict SHIP, no findings; run 14:47-14:51 UTC, `-s read-only`, no `apply_patch` or write command in
its log). `review_round2_fixes.md`, which appeared in the same directory at 14:50:13 UTC, is another concurrent
session's review of `ee202f60e`/`00b6e4ea0`, not written by this Codex run. Every claim re-verified in-model against source, the cached
go-sql-driver v1.7.0 and Go 1.27.1 `database/sql` source, and read-only production SELECT probes.
Nothing was exported or imported; no `manual` test ran; no lab service was contacted.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | `guard_test.go:83-136` (`TestSelectTemplatesAreTheOnlyStatements`) | The pin is syntactic and narrower than the report's claim "no selectTemplate is built any other way": it does not require the `newSelectTemplate` argument to be a constant (a package-level `newSelectTemplate(os.Getenv(..))` or `fmt.Sprintf(..)` passes), and `new(selectTemplate)`, `var t selectTemplate`, a struct copy, `selectTemplates = append(..)` or a later write to `t.literal`/`t.pattern` are not detected. None of these occurs at 6115c757e (grep: no use of `.literal/.slots/.pattern/selectTemplates` outside `statements.go` and tests), so it is not a reachable bypass today. | Optional hardening: require the argument to be a string `BasicLit` or a `+` chain of them, and flag any reference to `selectTemplates`/`selectTemplate` fields outside `statements.go`. Not a release blocker. | VERIFIED (limitation of the pin; also noted by Codex) |

No Critical, High or Medium finding.

## Gate answers

**Can any statement other than the 15 rendered templates (plus `readOnlySession`) reach the production connection?** No.
- Call paths: `ProdMySQL` has only `Select` and `Close`; the only direct uses are `conn.ExecContext(readOnlySession)`
  (`prodmysql.go:52`, ledgered first at `:48`) and `conn.QueryContext(stmt)` (`prodmysql.go:110`) after
  render → `SelectGuard` → ledger+fsync. `p.db` is used only for `Close`. The other SQL in the package
  (`importer.go:325`, `:498`) is the lab gorm connection from `labDSN`, a separate pool. `OpenProdMySQL` is called
  only from `export.go:145`.
- Driver (v1.7.0, `connector.go:22-140`, `connection.go:49-90`, `:638-650`): `MaxAllowedPacket` from `NewConfig` skips
  `getSystemVar`; empty `Params` → `handleParams` sends nothing; `ResetSession` sets a flag only, liveness check is a
  socket read; zero args → direct `COM_QUERY` (no interpolation, no prepare); `COM_QUIT`/auth are protocol packets.
- `database/sql` (Go 1.27.1 `sql.go:2037-2043`, `:2125-2130`): `Conn.QueryContext` has no retry; `ErrBadConn` closes
  the held `Conn`, subsequent calls fail with `ErrConnDone`. Nothing calls `db.Query*`/`db.Exec*`, so no second
  session without the read-only SET can be opened.
- Allow-list (`statements.go`): patterns are `\A` + `QuoteMeta(literal)` + class + `\z`; RE2 without `(?m)/(?s)`,
  no class admits newline, quote, backslash, `(`, `)`, `,` (except as the list separator the pattern fixes), `:`, `@`,
  `;` or non-ASCII. `matchTemplate` refuses a double match. Render and pattern use the same classes.
- Value classes vs MySQL 8.4.5 lexing: values are ASCII inside single quotes (or a bare decimal); with no quote or
  backslash, `ANSI_QUOTES`/`NO_BACKSLASH_ESCAPES` cannot change the literal boundary; `--`, `/*`, `#` inside a literal
  are not comments (and the secondary deny check refuses them anyway). Production `@@GLOBAL.sql_mode` =
  `ONLY_FULL_GROUP_BY,STRICT_TRANS_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION`.
  `character_set_client/connection/results` are verified utf8mb4 before any data query, and every value is ASCII, so
  no multibyte-escape trick is possible. Literal coercibility vs the `utf8mb4_0900_ai_ci` tables raises no collation
  error.

**Can an admitted statement write or change server state as root?** No. The templates call no function except
`COUNT(*)`, read `@@session.*` variables only (side-effect free), assign nothing, have no `INTO`, no locking clause,
and `user` resolves to `rag_flow.user` (DBName `rag_flow`), not `mysql.user`. The session is additionally
`TRANSACTION READ ONLY`, checked as `ro = 1`.

**Do the 15 templates return what the export needs?** Yes. Every replaced statement in `export.go` was compared with
b6a5cb904: same columns, filters, joins, ORDER BY, the folder chain reuses `selectFiles`, the system-settings literal
equals `"qdrant.text_lexical_migration." + textCollection(tenant)` (`selection.go:25`). Empty-list behaviour is
unchanged (old `sqlIDList` refused empty; `modelIDs` now refused explicitly with the same effect). Argument types at
every call site match `renderSlot` (`recent` is `int64` from `UnixMilli`, lists are `[]string`, ids `string`); these
call sites have no unit test (no `ProdMySQL` fake), so this was checked by reading.

**Do real production values fit the classes?** Yes (read-only probes, 2026-10-09): tenant `18ae692a25c011f0b40b0242ac140007`;
datasets music `fb3d6b9e…`, Psychology `119fa2d4…`, TCM `415b04a6…` (all 32 lowercase hex); run='3' documents 19/17/56 at ~14:48 UTC (55 for TCM at 14:56, see below),
all 92 ids hex; 92 file2document rows, all `file_id` hex, none NULL; 3 parent folders and the 2-level chain to the
self-parented root `18ae69f2…`, all hex, all `folder` of the tenant; provider `290df49c…`, instance `290fe40f…`,
`tenant_embd_id` `2c388462…` (all three datasets) present on that instance; `vision_retrieval_id` =
`jinaai/jina-embeddings-v4@default@HuggingFace` → name `jinaai/jina-embeddings-v4` (in `nameClass`, no refused
fragment); tenant/user/user_tenant(owner)/system_settings rows each exist once. The IN lists are far below the
4 MiB client packet limit.

## Codex claims

| Claim | Status |
|---|---|
| One held `*sql.Conn`; read-only SET then session check; every query render → guard → ledger → `QueryContext` | VERIFIED (`prodmysql.go:31-73`, `:97-115`) |
| Driver sends no SQL of its own (empty Params, MaxAllowedPacket set, ResetSession flag only, COM_QUIT) | VERIFIED (v1.7.0 `connector.go:118-134`, `connection.go:49-90`, `:638-644`) |
| Zero args bypass interpolation and prepare | VERIFIED (`connection.go:297-316` `Exec`, `:358-374` `query`: `len(args) != 0` branch skipped, direct `mc.exec`/COM_QUERY) |
| Cancellation closes the socket, no KILL | VERIFIED (`connection.go:434-437` `cancel` → `cleanup` → `netConn.Close()`; no `KILL` in driver source) |
| `Conn.QueryContext` has no retry; ErrBadConn closes the held Conn | VERIFIED (Go 1.27.1 `database/sql/sql.go:2037-2043`, `:2125-2130`) |
| Templates: only `COUNT(*)`, `@@session.*` reads, no assignment/INTO/locking | VERIFIED (`statements.go:24-47`) |
| Literal boundaries hold under ANSI_QUOTES / NO_BACKSLASH_ESCAPES; utf8mb4 checked | VERIFIED (classes `statements.go:63-75`; production sql_mode probed) |
| `\A`/`\z` anchoring, QuoteMeta, double-match refused | VERIFIED (`statements.go:79-101`, `:160-175`) |
| Export semantics preserved; empty lists already refused | VERIFIED (`git diff b6a5cb904 6115c757e -- export.go`) |
| `assertNoLabWork` (a)-(d) correct, first in rollback, also after resume | VERIFIED (`importer.go:1186-1189`, `:1238-1282`, `:407-412`) |
| Lock survives rename, released on every error path; ledger fsync before send | VERIFIED (see below) |
| AST test does not prove immutability; no bypass in this commit | VERIFIED (finding 1) |

## Verified clean (secondary)

- `assertNoLabWork` (`importer.go:1238-1282`): checks (a)–(d) query the right tables/columns and the deterministic
  `runID`s; it is the first statement of `rollback` (`:1187`), and `rollback` is reached only through `ModeRollback`
  (`:407-412`), so a rollback after a resume takes the same path; a refusal journals nothing (the only prior effect
  is the intended torn-tail truncation in `openJournal`). The imported task is `COMPLETED` (`columns.go:528`), so a
  lab re-parse cannot reuse its id (`CreateAndEnqueue` reuses only FAILED/STOPPED rows,
  `ingestion_task_service.go:613`); it deletes it (`document_parse.go:178`) and creates a new id that (a) catches.
  Scope note, not a defect: dialogs, API tokens or File-manager uploads of the tenant are not checked; rollback
  orphans them and a re-import re-attaches them (same ids).
- Lock (`importer.go:107-120`, `:127-136`, `:251-265`): sibling `import.lock` (xfs at `/mnt/backup`), `LOCK_EX|LOCK_NB`,
  O_CLOEXEC via `os.OpenFile`; every error return of `openJournal` sets the named `err` and the defer closes the
  lock (inner `err` shadows only inside the `case` block, and their `return nil, err` still assigns the result);
  `close` releases it; it survives the rename of a rolled-back journal.
- Ledger (`ledger.go:46-66`): flush then `Sync` inside `Record`, before `conn.QueryContext` and before
  `inner.RoundTrip`; refused entries are synced too.

## Tests touched

- Rewritten/added in this commit: `TestSelectGuardAdmitsEveryRenderedTemplate`, `TestSelectTemplatesAreTheOnlyStatements`,
  `TestSelectGuardAdmitsOnlyExportTemplates`, `TestSelectTemplateRenderRefusesValuesOutsideTheirClass`,
  `TestCheckLedgerFileAdmitsOnlyProductionReads`, `TestProdMySQLRefusesBeforeSending` (`guard_test.go`);
  `TestImportRollbackRefusesOverANewerRun`, `TestImportRollbackRefusesOverLabWork`, `TestJournalLockExcludesASecondImporter`
  (`importer_test.go`); fixture ledger in `fakes_test.go`. None touches a real service; manual runners keep
  `//go:build manual`.
- Run by this review: `bash builder-test.sh ./internal/forkquery/labdata/ -count=1` at 6115c757e →
  `ok ragflow/internal/forkquery/labdata 0.664s`.
- Not covered by any unit test: the `Exporter` call sites into `ProdMySQL.Select` (no fake); checked by reading.

## Operational state of production (read-only probes, 2026-10-09 14:56 UTC)

- Production is parsing TCM right now: one TCM document at `run = '1'`, and 49 `task` rows of TCM with
  `0 <= progress < 1` updated within the last minute. The export would refuse at the before snapshot
  (`export.go:175-177`, "task rows of the selected datasets are in flight") — fail-closed, nothing harmful, but it
  cannot complete until that parse finishes (progress reaches 1).
- The selection moved during this review: TCM `run = '3'` documents went from 56 (probe at ~14:48) to 55; current
  totals music 19, Psychology 17, TCM 55 = 91 documents, 91 file2document rows, 91 file rows, all
  `source_type = 'knowledgebase'` and `location` equal to the document's, so the post-select checks in
  `exportTables` (`export.go:376-381`) would pass.

## Verdict

SHIP. Finding 1 is optional test hardening. The code gate is passed: no statement other than the 15 templates and
`readOnlySession` can reach production, no admitted statement can write, and every current production value fits its
class, so there is no guard-side refusal. The production export may run from commit 6115c757e as documented in
`labdata_implementation_report.md` §4.2 once the in-flight TCM parse has finished (re-check: zero rows of the
`selectActiveTasks` query); started now, it would refuse at the before snapshot. The import keeps its own gate steps.
