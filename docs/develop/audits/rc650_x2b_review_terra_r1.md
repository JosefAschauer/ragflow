# RC-650 X2b diff review, round 1 (Terra)

Reviewer: codex gpt-6.1-terra (profile: default), codex-cli 0.177.4 (app-server-daemon release), exit 0, 60,610 tokens. Reviewer agent verified every claim against the worktree and added findings F1-F3 from its own read.
Scope: `git -C /home/jo/rf/ragflow_go-rc650x2b diff 1ad9c045ed e3abf0fa64` (5 files). Inputs: `rc650_x2b_cell_table.md`, `rc650_x2b_implementer_brief.md`.

## Impact checked

Tool: `codegraph callers` run inside `/home/jo/rf/ragflow_go-rc650x2b` (the reviewer agent and Codex both ran it; Codex also ran `impact` and `node`).

- `ReadCompileBindings` (compile_binding.go:56): `ReadCompileBinding`, `forkWikiEligible` (service.go:1585), and the three X2b P10 tests.
- `ReadCompileBinding` (compile_binding.go:42): production caller `CompileForkDocument` (ingestion/task/fork_compile_run.go:86); tests `TestRC650X2P5_ReadOnMySQL`, `TestRC650X2P6_DBErrors`, `TestRC650X2P1_ReadCells`, `TestRC650X2bP10_BatchEqualsSingle`.
- `resolveTemplateIDs` (compile_binding.go:110): `ReadCompileBindings` and `TestRC650X2P6_ResolveCells`.
- `GetWikiAlteration` (service.go:1454): production caller is the handler `GetArtifactAlteration` (handler/dataset_artifact.go:390, tenant from `datasetOwner`, which is the dataset owner and the same tenant the compile uses); the remaining callers are the 12 `service_wiki_alteration_test.go` tests and `x2bAlteration`.
- `forkWikiEligible` (service.go:1578) and `upstreamWikiEligible` (service.go:1550): each has one caller, `GetWikiAlteration`.
- `dao.ForkProfileDAO.GetDocumentConfig` (no longer called by forkprofile): it still has production callers (forkrun/store.go:40, document/file2document.go:413, forkeval/abstain/wire.go:84), so it is not dead code.

No writer is reached. The change adds no guard to a write path.

## Findings

### F1
- UNIT: X2b C2 (`GetWikiAlteration` fork path)
- VERDICT: NIT
- REASON: The dataset's fork profile is read twice per request. `GetWikiAlteration` calls `forkprofile.Of` (service.go:1519), and `ReadCompileBindings` calls `Of` again (compile_binding.go:57). If the profile is deleted between the two reads, the second read returns an empty map. Every document is then ineligible, and every involved document is reported as Removed for that one response. The read route writes nothing, so the wrong numbers last for one response only. The cell table's "`Of` once" (C2) is true per function but not per request.
- EVIDENCE: service.go:1519 `profile, err := forkprofile.Of(ctx, dao.DB, datasetID)`; compile_binding.go:57 `profile, err := Of(ctx, db, kbID)`.
- SCOPE: Optional. A fix could pass the profile into a non-exported variant of the batch reader, but that would add a second entry point. Recording it is enough.

### F2
- UNIT: X2b C2 vs X5 compile (observation, pre-existing binding rule)
- VERDICT: NIT (no fix in X2b)
- REASON: `resolveTemplateIDs` has no tenant filter on the template (cell table facts). `CompileForkDocument` calls `fail(...)` for the whole document as soon as one bound template fails to load through `GetTemplate` (fork_compile_run.go:120-126, `NewKnowledgeCompilerComponent` / Invoke). Take a document whose valid local group holds a local wiki template and a template of another tenant. The alteration counts it eligible, because one of its ids loads with Kind wiki. The compile then fails on the foreign template, so the document stays in NewlyUploaded. This matches the cell-table rule ("eligible iff one of its ids loads"). It is the same class of mismatch as any document whose compile fails, so it is not an X2b defect. The root is X2's missing tenant filter on templates.
- EVIDENCE: compile_binding.go resolveTemplateIDs (templatesQuery, no tenant filter); fork_compile_run.go:120-126; dao/compilation_template.go:107-116 (`GetTemplate` filters id, status, tenant).
- SCOPE: None for X2b. If wanted, register it against the X2 binding rule.

### F3
- UNIT: X2b P10 chunk pin
- VERDICT: NIT
- REASON: `TestRC650X2bP10_ForkRowReadsAreChunked` asserts 2 queries for 1001 ids. A batch size anywhere from 501 to 1000 also gives 2 queries, so the pin proves only that the ids are chunked and that the batch is not larger than 1000. It does not prove the batch size is exactly 1000. The behaviour is correct (the size is the `forkRowBatch` const, 1000).
- EVIDENCE: rc650_x2b_test.go (forkprofile) `n != 2` for 1001 documents; compile_binding.go:36 `const forkRowBatch = 1000`.
- SCOPE: Test only. Optional: also assert the first query's bind count is 1000.

## Verified clean

- Q1: `ReadCompileBindings` is equivalent per document to the old `ReadCompileBinding`:
  - `fork_document_config.doc_id` is the primary key (entity/fork_profile.go:45), so `doc_id IN ?` returns exactly what the old `GetDocumentConfig` `First` returned (that query also had no kb filter).
  - A present row wins even when its config is empty.
  - A NULL row config becomes `{}`, as before.
  - Groups and LLMID (`pyvalue.Strip`) come from the effective config, as before.
  - Resolution errors are returned unwrapped, as before.
  - The ids are sorted and compacted, every requested id gets an entry, and an empty id list runs no query.
  - `ReadCompileBinding` is now a pure wrapper; with no profile, `bindings[docID]` is the zero binding, as before.
  - The `%q` cache key quotes each element (strconv quoting with escapes, list brackets), so two distinct lists cannot share a key. Nil and empty lists share `[]`, and both resolve to nothing.
  - `slices.Clone` keeps the cached slice from being shared.
- Q2: The fork path loads templates exactly as `GetTemplate` does (`id`, `status = "1"` string, `tenant_id`). Its kind test is `ToLower(TrimSpace(Kind)) == "wiki"`, the same as `KindToVariant` (common/types.go:319-326). It skips status `"0"` and keeps documents with a nil status, as the upstream loop does. It calls neither `wikiTemplateEligible` nor `templateKind`. Errors from `Of`, from the bindings read and from the union load are all returned. The non-profile path keeps the old loop unchanged (`upstreamWikiEligible`). It has one extra `Of` read, and that read's error is propagated as C2 prescribes. With fork mode off, `Of` returns nil and the upstream path runs (P9f).
- Q3: Each cell pin fails under its mutant:
  - P1, P1i, P1r: the binding-ignoring mutant and the "any profile is bound" mutant both fail.
  - P2, P2m, P2k: dropping the kind check, checking only the first template, and using `templateKind` with config first all fail.
  - P4: skipping the status check fails.
  - P5a, P5b: the row-only and profile-fallback mutants fail.
  - P6t: dropping the tenant filter fails, because the binding has no tenant filter, so the union filter is the only one.
  - P7: falling back to `wikiTemplateEligible` fails.
  - P8p, P8b, P8u: each hook fires (the fired counter is checked), and P8u's `group_id` discriminator separates the union load from the binding's template query.
  - P9: routing a non-fork dataset through the fork path fails.
  - P10: the query counter is read before the wrapper comparisons. Per-document resolution would make 7 group reads (not 4), and the fixed expected values make sure a wrong rule shared by both functions still fails.
  - `x2bIDs` is not tautological. Only empty-vs-empty passes without comparing.
- Q4: Every value is bound. The `IN` lists are never empty: the union load is guarded by `len(union) > 0`, and an empty chunk loop runs no query. A NULL `tenant_id`/`status` (`*string`) never matches the equality predicates, the same as in `GetTemplate`. `string(entity.StatusValid)` matches the status form of `GetTemplate`. The queries use no `Take`/`First` with a string id.
- `forkWikiEligible` and `GetTemplate` use the same tenant: `GetArtifactAlteration` passes the dataset owner's tenant (`datasetOwner`), and the compile uses that tenant too.
- Known risks stay as recorded: the union query runs only on SQLite in the unit tier, and `fp-row-empty-falls-back` is pinned only in the fp- tier. This review found no concrete defect in either.

## Tests touched

- New: internal/forkprofile/rc650_x2b_test.go, internal/service/datasetartifact/rc650_x2b_test.go.
- Modified: service_wiki_alteration_test.go `newWikiAlterationTest` (accepted test-only migration; it hides no defect).
- Nothing was run here. The gate and mutant results are the lead's and the implementer's.

## Process note

An untracked `.serena/` (cache, memories, project.yml, project.local.yml, timestamps 21:39) appeared in `/home/jo/rf/ragflow_go-rc650x2b` during the Codex run, probably from Codex's MCP tooling. The reviewer agent did not activate Serena. `.codegraph/` was there before the run. Codex left the tracked tree unchanged (`git status --short` shows only these two untracked dirs).

## Verdict

SHIP. Codex found no defect. F1-F3 are NITs and none blocks the unit.
