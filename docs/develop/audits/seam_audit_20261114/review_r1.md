Reviewer: codex gpt-6.1-sol (profile: default), plus local verification by the reviewer agent (merged-tree type-check).

# Review round 1: seam audit enumeration (commit 029f18af5)

Scope: docs/develop/audits/seam_audit_20261114/* against db1cd5929..HEAD and origin/main f9a53a377; named questions 1-4 only.

## Findings

### F1 (Q3) Missed merge defect: lab tests stop compiling after the merge (upstream ConnectorConfig type)
- UNIT: E1/E2 merge-defect list (enumeration.md "Merge defects")
- VERDICT: FAIL (Medium, VERIFIED)
- REASON: upstream #20241 (5d008556d, connector credential encryption) changed `entity.Connector.Config` from `entity.JSONMap` to `entity.ConnectorConfig`. Two lab test sites still build a Connector with `entity.JSONMap{}`; both merge clean and break the package test build (`bash build.sh --test` for internal/dao and internal/service).
- EVIDENCE: trial tree 4d97b29d0 extracted to scratch, conflict files hand-resolved, `CGO_ENABLED=0 go vet ./internal/... ./cmd/...`:
  `internal/dao/connector_lockorder_test.go:34:11 / :85:11: cannot use entity.JSONMap{} ... as entity.ConnectorConfig` (lab-added file, f0b46973d);
  `internal/service/chat_channel_test.go:397` (trial-tree line; outside the file's conflict hunks 28-34 and 80-89; lab-added connector row `Source: "s3", InputType: "poll", Config: entity.JSONMap{}`).
  No audit file mentions ConnectorConfig or connector_lockorder_test.go. Codex reported "no additional break" from static inspection; the build contradicts it.
- SCOPE: add as merge defect 7 in enumeration.md; the fix (in the merge, not now) touches only those two test files.

### F2 (Q1) Coverage gaps in the unit tables
- UNIT: E6 (build files) and design scope
- VERDICT: FAIL (Low-Medium, VERIFIED)
- REASON: (a) `scripts/restart_ingestor.sh` (+6, migrate before stop; upstream-owned, exists at base and origin/main) is in no table and not in design.md's list. (b) `.gitignore` (+6) and `AGENTS.md` (+8/-10) are named in design.md but have no row; `web/AGENTS.md` (+2/-2) is neither named nor tabled; upstream also edited AGENTS.md and web/AGENTS.md (merge cost). (c) Tests are excluded by design (Codex counts 49 modified upstream test files absent from all tables, e.g. sync_document_test.go +1244/-357, document_test.go +490/-8, user_delete_test.go +248/-5), but 15 lab-modified test files are also edited upstream (both-sides merge cost; one of them, chat_channel_test.go, is a conflict file; F1 shows the test tier also hides breaks): user_delete_test.go, handler/document_test.go, worker_dispatcher_burst_test.go, config_getallconfigs_test.go, agent_test.go, chat_channel_test.go, connector_syncer_test.go, dataset/list_test.go, dataset/update_test.go, document_dataset_update_test.go, document_parser_selection_test.go, document/document_test.go, ingestion_task_service_test.go, model_service_test.go, test_helpers_test.go. All 92 non-test Go files and all web/src non-test files are covered: checked by dir/basename against every enum_E*.md, and each of the 13 duplicated basenames (service.go, metadata.go, document.go, retrieval.go, server.go, ...) resolved to its own section heading with matching `lab +N/-M` numstat.
- EVIDENCE: `git diff --name-status db1cd5929 HEAD` (non-A, minus docs/ and vision_sidecar/) = 198 files; `git diff --name-only db1cd5929 origin/main` intersected with the lab-modified test list.
- SCOPE: add rows for restart_ingestor.sh, .gitignore, AGENTS.md, web/AGENTS.md to E6; one line in design/enumeration stating the test exclusion and listing the 15 both-sides test files (or a short E7 table).

### F3 (Q2) E1 admin bootstrap removal: class B rests on a stale premise
- UNIT: E1 (enum_E1.md:54 VERIFIED; the companion rows :25-29 and :50-52 SUSPECTED: their rationale is "the config held the password in every mode's config", and upstream origin/main still carries `DefaultSuperUser`, so they are fork policy rather than a demonstrated upstream bug, not re-checked hunk by hunk) and the summary's upstream-PR list ("default superuser password")
- VERDICT: FAIL (Medium)
- REASON: the row says upstream's `InitDefaultAdmin` has a hard-coded default password `admin`. At the merge base it does not: `superuserPasswordForNewAdmin` uses DEFAULT_SUPERUSER_PASSWORD, then ADMIN_DEFAULT_PASSWORD, else a crypto/rand secret written to a file, "It does not fall back to a public default". The lab replacement (bootstrap.go:99) reverses that precedence (ADMIN_DEFAULT_PASSWORD first) and switches to the fork's token format: fork policy, not an upstream bug fix. The upstream-PR candidacy is wrong; L33's premise is stale against v1.0.0 and should join the stale-invariant list.
- EVIDENCE: `git show db1cd5929:internal/admin/service.go` lines ~1365-1408; internal/admin/bootstrap.go:97-110; go_lab_rebase_prompt.md L33 first paragraph.
- SCOPE: reclassify these rows C (L33 operator-ruled port) or A, drop from the PR-candidate list, add L33 to the stale invariants; no code.

### F4 (Q2) E4 sessionIDsFromValue: fork semantics classified B with no owner
- UNIT: E4 §7 rows 1, 4, 5 (enum_E4.md:96, :99, :100)
- VERDICT: FAIL (Medium, VERIFIED)
- REASON: `sessionIDsFromValue` (internal/service/chat_session.go:390-441) emulates Python iteration of `req.get("ids")`: a string iterates by character, a dict by sorted keys, Python TypeError texts. That is fork-parity behaviour, not an upstream bug; the row's owner is "none", and design.md says an owner-less hunk is either given an invariant or is class A. The summary also lists "session-id parsing" as an upstream-PR candidate.
- EVIDENCE: chat_session.go:390-430; enum_E4.md:100 ("none (round-6 fork-parity fix; no L section...)").
- SCOPE: reclassify A (or C once an L section is written), remove from the PR-candidate list, recount E4 totals.

### F5 (Q2) Non-minimal D rows are not carried into the untangle work list
- UNIT: E4 (9 rows marked "D (not minimal)"), E2 §1 row 4 (enum_E2.md:19), E5a row at enum_E5a.md:110
- VERDICT: FAIL (Low-Medium, VERIFIED: code read at bot_completion.go:318-333 and the dao/ingestion_task.go Delete hunk; outcome impact is planning only)
- REASON: design.md: "D ... must be minimal (else split: hook = D, body = A)". The rows above are not split; they stay in the D totals (E4 D = 42/347) and the summary's "Non-minimal hooks" bullet names only the chunk.go/search.go duplicate and the dify classifier, so the remaining non-minimal hooks (e.g. ChatbotCompletion 16 lines, AsyncChat 16 lines, ChatCompletions 19 lines, GetDataset 11 lines "optional", IngestionTaskDAO.Delete 15 lines "Not required": the hunk narrows the delete predicate for every dataset (a task read in another status that became COMPLETED before the delete is no longer deleted) and writes `MarkVisualGraphDue` for any dataset whose COMPLETED task is deleted, so it is fork behaviour in an upstream DAO, not a hook) have no next step.
- EVIDENCE: `grep -c "| D (not minimal)" enum_E4.md` = 9; enum_E2.md:19; enum_E5a.md:110; enumeration.md "Non-minimal hooks".
- SCOPE: split body rows to A (or list all non-minimal D rows in the summary work list); recount totals.

## Q2 sampling (Codex, not re-verified by the reviewer agent except where a finding cites it)
| Class | Samples | Result |
|---|---|---|
| A | E1 Qdrant config; E3 `applyParserConfigRoute`; E6 vision badge | clean |
| B | E1 bootstrap removal; E4 session-ID handling; E5a agentic-search weights | F3, F4 |
| C | E2 parser-config builder; E3 rename byte limit; E5b metadata merge | clean |
| D | E2 §1 row 4; E4 §3 row 1; E5a §14 row 1 | F5 |
| E | E5a DSL classifier rename; E5b availability-helper extraction; E6 MySQL-session deletion | clean |

## Q4: extra DB reads on non-fork paths: CONFIRMED (4 sites)
- SearchDatasets (internal/service/dataset/search.go:145): `ForkProfileDAO.Classify` runs a `fork_dataset_profile` query (internal/dao/fork_profile.go:441) on every search before any fork test; its error returns from the search. Callers: handler `DatasetsHandler.SearchDatasets` (handler/dataset.go:1280).
- AsyncChat (internal/service/chat_pipeline.go:282-294; production callers per `codegraph callers AsyncChat`: OpenAIChatCompletions openai_chat.go:338, ChatbotCompletion bot_completion.go:446, chatPipelineRunner.AsyncChat chat_session.go:67 <- ChatCompletions chat_session.go:1364): the guard is always set in the constructor (chat_pipeline.go:76 `dao.NewForkGuard(dao.ErrForkChat)`; `SetForkGuard` has no production callers) and runs `AnyForkProfile` (fork_profile.go:491-505) on every chat turn with datasets; a DB error fails the turn ("fork guard: ...").
- Codex: GetDataset -> ProfileConfig (unconditional profile read); ListDocuments -> projectForkDocumentList -> ForkDocumentConfigs -> AnyForkProfile, error surfaces as "failed to get documents" (handler/document.go:716).

## Verified clean
- Coverage of all 92 non-test Go files and all lab-modified web/src non-test files: each is named in some enum_E*.md table.
- Merged-tree type-check (CGO-free `go vet ./internal/... ./cmd/...`, after hand-fixing conflict-resolution artifacts so internal/admin, internal/handler and internal/ingestion/service compile): known defects 1 (handler/dataset.go `time`) and 2 (server/api/server.go `retrievalAdapter`, positive control: line 285 of the merged tree) both reproduce, so the dependents (server/api, router, cmd) were reached. The only other errors are F1 and the lab tests calling `handleAndExecute(handle)` with one argument (fork_admission_test.go:58 etc.), which E2 already records (enum_E2.md:142) but the summary's merge-defect list omits. No further non-test Go break.
- `withConfiguredDefaultModels` (bootstrap.go:392) is defined only in admin/service.go (conflict file): the resolution must keep it; already implied by E1.
- Upstream removal of `entity.Evaluation*` and `dao.ApplyDefaultTenantInviteEnabled` reaches lab code only inside conflict files (user_delete.go, admin/service.go), both recorded in E1.

## Gaps (not verified)
- Web: no web/node_modules, so the merged web tree was not type-checked; the IParserConfig field-removal risk in defect 4 remains unverified.
- cgo-only Go files (deepdoc native, infnative) not type-checked in the merged tree.

## Tests touched
None (docs-only review; scratch merged-tree copy only, repository untouched: `git status --short` shows no tracked changes).

## Verdict: SHIP WITH FIXES
F1 adds a seventh merge defect; F2-F5 are table/classification corrections. None blocks using the enumeration as the basis for the untangle designs once fixed.

## Impact checked
- `codegraph node Classify` (callers: classifyForkScope dify_retrieval_handler.go:157, Search retrieval_nlp.go:247, SearchDatasets search.go:145, RetrievalTest chunk.go:214, test)
- `codegraph callers SearchDatasets`, `codegraph callers AsyncChat` (full output, production callers listed above), `codegraph callers SetForkGuard` (ChatPipelineService: no callers; RetrievalService: tests only)
- Codex: `codegraph callers ProfileConfig|AnyForkProfile|ForkDocumentConfigs|projectForkDocumentList|sessionIDsFromValue`; `codegraph impact GetDataset|ChatbotCompletion|Delete --file internal/dao/ingestion_task.go|Bootstrap|sessionIDsFromValue`
- Literal greps only for: forkGuard construction sites, withConfiguredDefaultModels / EvaluationResult / ApplyDefaultTenantInviteEnabled across db1cd5929, HEAD, origin/main.
- Merged tree: `git archive 4d97b29d0` -> scratch, conflicts resolved by hand (theirs+Qdrant for config, ours for database.go/chat_channel_test.go), `GOFLAGS=-mod=mod CGO_ENABLED=0 go vet ./internal/... ./cmd/...`.
