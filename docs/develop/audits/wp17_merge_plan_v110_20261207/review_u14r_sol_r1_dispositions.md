# U14-R sol r1 dispositions (2026-12-10, lead)

**Review:** `review_u14r_sol_r1.md` (Codex gpt-6.2-sol, verdict REVISE). This covered the uncommitted U14-R records
diff: register, PLAN, ledger, `inputs/u14/u14r_facts.md` and `inputs/u14/rc68_connectors.md`. The lead read finding 1
at wp17 `0e2a67c02` before acting. After the commit `785c4213a`, the lead also read the new cites taken from findings
3-8, and they hold:
- `vision_generation_migration.go:25-31`, `:127-128`;
- `task_worker.go:197`, `sync_runner.go:151-163`;
- `sitemap.go:267-274`, `gmail.go:367-372`, `mayday.go:693-694`, v1.1.0 `webdav.go:213`;
- `ingestion_service.go:1261`;
- `internal/handler/dataset_artifact.go:658-670`, `:715-727`.

That read also corrected one RC-619 claim: `RemoveDocumentKeepFile` fails at `:454`, before its purge at `:466`. The
findings 9-12 cites were taken from the reviewer's report and not re-read.

| # | Disposition |
|---|---|
| 1 | **Accepted; this is a new defect, RC-619 (A-candidate, merge-introduced), and it gates U13a.** The lead read each step: `knowledge_compile_status.go:59-98` (`VisitChunkGroups` with a `{doc_id}` filter); `group.go:44` (adds `kb_id`); Qdrant has no `GroupChunks` (only ES and Infinity implement it); router `fork_qdrant_router.go:257-270`; bounded `docengine.go:367-369` (accepts exactly `{doc_id}` only). Before the merge the loop sent `{doc_id}` (`72032afa8` `knowledge_compile_status.go:73`). Callers: `document_crud.go:402` (after `Purge` `:385`), `:454`, `document_parse.go:510`. Also checked: the pre-merge dataset-artifact and structure-graph loops already merged `kb_id` (`72032afa8` `dataset_artifact_service.go:85-98`), so they are not new. The pre-merge reader sent `{doc_id}` (`reader.go:170`), so `reader.go:249` has the same shape, but its reach is not traced. New PLAN unit U14-F, before U14-V and U13a. Not probed at runtime. |
| 2 | Fixed. The U14 row is one line again. |
| 3 | Fixed. RC-617: the `vision_generation` column is named; the B condition is a version row plus a missing column; the U13 row has the preflight step. Class C stands. |
| 4 | Fixed. The U14-C commit for `user_delete.go` is `b69712df5`. |
| 5 | Fixed. RC-503 names the `SkillSourceDocGroups` collect-then-act check and the ordered branch of `list`. |
| 6 | Fixed. RC-68: `HandleTransientFailure`, `ErrSyncResumeInvalid`, the superseded 12-01 sentence, Mayday `localeHasContent`, sitemap `:267-274`. |
| 7 | Fixed in the register's RC-68 text: the Gmail listing skip, WebDAV with no modified time, and the MySQL/PostgreSQL mode note. The explorer table is kept as raw input. Its Discord shape column is superseded by the register (all three are listing skips). |
| 8 | Fixed. RC-494: per-pass retry, failure left to a later pass, fork mode only, `settleToTerminal`. |
| 9 | Fixed. RC-501: the failure condition and `SearchByRegexp`. |
| 10 | Fixed. RC-397: the full list of merge hunks. |
| 11 | Fixed. RC-418 cites the PLAN line by its text. |
| 12 | Fixed in `u14r_facts.md`. |

**Round 2:** not opened. Findings 2-12 are wording and cite fixes, each named above. RC-619 gets its own design and
review in U14-F.
