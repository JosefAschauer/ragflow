# U3-end A2: non-markdown U3 edits at a8806fc13 (read-only sweep, 2026-12-09)

Method: `git show a8806fc13:<path>` (blobs dumped to the scratchpad and read), `git grep -n <pat> a8806fc13`, and
`git ls-tree`-equivalent absence checks. Nothing was written, staged or built in `/home/jo/rf/ragflow_go-wp17`.
CodeGraph was not used for any line citation: it indexes the pre-merge main checkout. Line numbers below are
a8806fc13 lines. "Comment-only" means the edit changes no executable token. Nothing was compiled or run (no build, no test).

Answer: 5 NEEDED comment or message edits (router.go:534; metadata_encode_test.go:27-28, new; bootstrap.go:201-202;
bootstrap_test.go:187, 410, 413), plus 2 optional (dao/stub.go:107-108; the bootstrap_test.go:404 name), and 0 behaviour changes. No item needs a behaviour fix, so none goes to Phase A as a pin-and-mutant unit.

## Table

| # | ITEM | path:line at a8806fc13 | STATE | NEEDED fix kind |
|---|---|---|---|---|
| 1 | Stale comment `infinity/metadata.go:217-219` (U1 sweep, PLAN:478) | `internal/engine/infinity/metadata.go:207-218` | DONE-in-merge. The doc comment (:207-212) and the in-body comment (:217-218) now say "The written record is metaFields itself" and "Replace semantics: ... The stored map is not merged" (:254-256). `git grep "merged record"` finds no hit in this file. The U1 quote (wt "The merged record below holds every incoming value") is absent. | none |
| 2 | Stale comment in the test that pins the same path (NEW, not in U1 or PLAN:478-480) | `internal/engine/infinity/metadata_encode_test.go:27-28` | NEEDED. Text: `// UpdateMetadata refuses before it checks out the database (review_round8 / R8-3): the merged record it writes holds every incoming value.` Wrong under replace semantics: the written record is metaFields alone (metadata.go:217-218). The test body (:29-33) is correct. | comment-only: e.g. "the record it writes is the metaFields it is given" |
| 3 | 5-argument `markWikiDirty` at `chunk.go:1720,1734` (U1 sweep, PLAN:479) | `internal/service/chunk/chunk.go:1720` (comment), `:1734` (`editVersion := int64(editVersionInt)`) | DONE-in-merge. At a8806fc13 neither line is a call; the wt numbers were from the conflicted file. Every call has ctx plus 5 arguments: `:1427` (`historyVersion`), `:1740` (`editVersion`), `:1872` (`historyVersion`), `:2272` (`historyVersion`). The definition `:2295` takes ctx plus 5 (`sourceVersion int64`). The func field `:122` and test doubles (`chunk_permissions_test.go:106,117`, `chunk_test.go:1194,1926`) take 5. `git grep markWikiDirty` finds no other caller. | none. Compile not run; the arity match is by grep (INFERRED that it builds). |
| 4 | "The deleted stale-search test's property" (U1 sweep, PLAN:480; U14 R22) | test file `stale_search_metadata_test.go` and helper `staleSearchMetadataDocEngine`: absent. `git grep -e staleSearch -e stale_search a8806fc13` returns no hit in the tree. | DONE (deletion). No code comment cites the property: no "stale"/"author" text in `internal/service/document/document_metadata.go`. Replace semantics are now the write rule (see row 1). Whether a pin now covers "author survives a stale search" is not checked; INFERRED: none exists, which is the R22 decision. | none for the non-md edit. A new pin would be a new test and its own unit, not a comment. |
| 5 | R27/R43 `router.go:534` comment "Wiki page history routes are enterprise-only." | `internal/router/router.go:534` | NEEDED. Current text: `// Wiki page history routes are enterprise-only.` The commit routes above it (`:495-532`: folders, workspaces, datasets `/commits`) are the lab's own CE handler, with no EE note. The call at `:535` (`registerWikiPageVersionRoutesEE(v1)`) is the empty stub (`internal/router/stub.go:58-60`), so the wiki-history statement is true. The lab note needed: the commit routes above are served in this build; no wiki-history route is registered. The lab Save path runs beside the no-op seam (`internal/handler/dataset_artifact.go:299-310` RecordPageEdit, then `:313` the no-op `recordWikiPageEditVersionEE`), per the lead ruling in u14. | comment-only. Proposed: `// Wiki page history routes are enterprise-only: this build registers none (router/stub.go). The file commit routes above are the lab's own and are served here.` |
| 6 | R43 stub comments on the wiki seams | `internal/handler/stub.go:143-145`, `internal/ingestion/knowledge_compile/stub.go:26-28`, `internal/router/stub.go:58-59` | NOT-APPLICABLE. Each says the community edition does nothing for wiki page history; that is accurate for the stub. The lab body is not behind these names (u14 R43, single-definition greps). | none |
| 7 | R43 `dao/stub.go:107-108` comment on the file-commit seam | `internal/dao/stub.go:107-108` | NEEDED (optional, NEW). Text: "fileCommitDataModelsEE returns no models in the community edition: the workspace commit tables back wiki page history, which is enterprise-only." The seam has no call site (`git grep fileCommitDataModelsEE` finds only the definition). The commit tables are registered inline at `internal/dao/database.go:635` (`models = append(models, &entity.FileCommit{}, &entity.FileCommitItem{})`), so the comment reads as if the lab's commit tables were absent. | comment-only, or delete the unused seam (a deletion, not in this unit's scope). |
| 8 | `service/stub.go:463` `deleteFileCommitsEE` (u14 §7) | `internal/service/stub.go:463` | NOT-APPLICABLE to a comment fix. It has no call site (`git grep deleteFileCommitsEE` finds only the definition), so the unused seam is a dead-code note, not U3 record text. | none for U3 |
| 9 | R19 stale comment on the removed flag | `internal/admin/bootstrap.go:201-202` | NEEDED. Text: "createDefaultAdmin is set (--init-superuser)." No flag is registered (`git grep init-superuser` in `*.go` finds only comments and test text). The value is set by mode: `cmd/ragflow_server.go:172` (`args.InitSuperUser = args.InitSuperUser || (mode == "admin")`) and `:709`. The caller is `internal/admin/server.go:100`. | comment-only. Proposed: "createDefaultAdmin is set by admin mode (cmd/ragflow_server.go)." |
| 10 | R19 test comment on the removed flag | `internal/admin/bootstrap_test.go:187` | NEEDED. Text: "Validated on every start, with or without --init-superuser." | comment-only |
| 11 | R19 test failure messages on the removed flag | `internal/admin/bootstrap_test.go:410` ("users = %d without --init-superuser"), `:413` ("logs directory touched without --init-superuser: %v") | NEEDED. Messages name a flag that does not exist. | message-only (assert text only; no logic change) |
| 12 | R19 test name | `internal/admin/bootstrap_test.go:404` `TestBootstrapNeedsInitSuperuserToCreate` | NEEDED (optional). The name carries the removed flag. | rename only; not behaviour |
| 13 | R20 `TestCreateUserNickname` U+2018 | `internal/admin/user_create_test.go:21` (func), `:87` (`tt.want+"‘s Kingdom"`) | DONE. The test asserts the lab form at a8806fc13 (U+2018), so the tree is self-consistent. The record itself is markdown (R20). | none |
| 14 | R23 `validDocumentChunkMethods` deleted; vocabulary check moved | `git grep validDocumentChunkMethods a8806fc13` returns no hit; the tag-site message is `internal/service/document/document_dataset_update.go:656` (`unknown builtin parser_id: %s`), with `internal/ingestion/pipeline/builtin_registry.go:274` | DONE. The `:156` test line (R23 text) was not checked. | none |
| 15 | R15 `checkForkMode` includes standalone | `cmd/fork_mode.go:26-31` (case list includes `common.ServerTypeStandalone`) | DONE | none |
| 16 | R31(d) standalone refused under fork mode | `cmd/ragflow_server.go:527-531` (comment `:527-528`; check `:529-531`) | DONE (matches the R31(d) citation) | none |
| 17 | R02 comment on the readiness steps | `cmd/ragflow_server.go:543-544` ("the enrichment verdicts") | NOT-APPLICABLE. The step exists: `internal/migration/fork_steps.go:26,42` (MigrateLegacyEnrichmentVerdicts, RequireEnrichmentVerdictsMigrated). The comment is accurate. | none |
| 18 | R17 heartbeat starter | `internal/server/bootstrap/admin_heartbeat.go:41` (StartAdminHeartbeat); call sites `internal/server/api/server.go:381`, `internal/ingestion/ingestor/server.go:209`, `internal/syncer/server.go:133`, `internal/server/chatter/server.go:54`. `bootstrap/stub.go:29` StartHeartbeat has no non-test caller (`git grep`). | DONE. The `ee` call sites are not in this tree (u14 C7). | none |
| 19 | R01 user-delete post-commit warning | comment `internal/service/user_delete.go:440-441`; warning path `:271-272` (Warn + "external data cleanup failed") | DONE for the comment (its wording matches the code). The call path from `:440` was not traced (INFERRED). | none |
| 20 | R36 `wikiPageSourceReadable` | defined `internal/handler/dataset_artifact_permission_stub.go:21` (returns true); `git grep wikiPageSourceReadable a8806fc13` finds no code caller, only docs | NOT-APPLICABLE (record-only, consistent with R36) | none |
| 21 | R33 `Decode` errors discarded | `internal/deepdoc/native/native_integration_test.go:585-588` (`dlaImg, _ := Decode(...)`) | NOT-APPLICABLE to U3. Pre-existing; the U14 list (outside this unit) | none for U3 |
| 22 | R34/R35 C46 web deviations and direct import (`version-history-item.tsx:16,21`, `wiki-version-diff-panel.tsx:20-21`, `wiki-commit-modal.tsx:31`, `llm-wiki-view.tsx:23`) | cited from u14 §1; not re-read in this pass | NOT-APPLICABLE as a U3 edit: these are kept deviations and record-only. INFERRED: the citations are current. | none |
| 23 | R16 removed CLI flags (eight unverified) | `cmd/`; not swept | NOT-APPLICABLE. Record-only (markdown). | none |

PLAN.md:474-481 (the same U3 list) names rows 1, 3 and 4 only; the other rows come from u14.

## Summary of NEEDED non-markdown edits (all comment or message only, none a behaviour change)

- `internal/engine/infinity/metadata_encode_test.go:27-28` (row 2, NEW)
- `internal/router/router.go:534` (row 5, R27/R43)
- `internal/admin/bootstrap.go:201-202` (row 9)
- `internal/admin/bootstrap_test.go:187` (row 10), `:410`, `:413` (row 11, messages); `:404` name (row 12, optional)
- `internal/dao/stub.go:107-108` (row 7, optional, NEW)

Not an edit: the infinity/metadata.go comment (row 1) and markWikiDirty (row 3) are already DONE at a8806fc13. Not
verified: `go build`, `go vet`, and the `:156` R23 line; the marker INFERRED applies to the compile claim in row 3.

## Lead disposition (2026-12-09)
- All NEEDED rows re-read at the worktree; applied as comment/message edits and staged by name: `router.go:534-536`
  (the tag's comment at `43ee1ef65:internal/router/router.go:438` covered the commit routes too; the lab serves them,
  D1), `admin/bootstrap.go:200-202`, `admin/bootstrap_test.go:187,410,413`, `infinity/metadata_encode_test.go:28`.
  `--init-superuser` is gone as a flag: admin mode sets `InitSuperUser` (`cmd/ragflow_server.go:172,709`).
- Not edited: `dao/stub.go:107-108` is a `!ee` CE stub, kept byte-identical to the tag's (capability rule); C1 records
  that the seam has no caller and the inline append at `dao/database.go:635` replaces it. `:404` test name kept: it
  names the `InitSuperUser` field, which still exists.
- gofmt clean; index == worktree. Snapshot `refs/wp17/u3-end-a2` = `70594e407` (tree `e122e1569`). Compile and tests
  of these packages run in B2.
