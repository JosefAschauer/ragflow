# RC-650 X2b implementer brief (lead, 2026-12-13, session 13zd): alteration eligibility of a fork dataset

X2b builds `rc650_x2b_cell_table.md` (Terra r1 folded). **The table is binding**: its Facts, C1/C2, failure state and
pins. This brief adds the hard facts, the fixed command list, pin names and mutants. Class: RC-650 is A. The work runs
under the scripted-steps workflow: run the fixed command list in order. Each gate command prints `ok` lines or one
`STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then open only the log it
names.

**Challenge the brief.** Earlier review findings came from wrong or weak facts in the lead's brief. If a hard fact
below or in the table does not match the code, or a prescribed assertion would still let a plausible wrong
implementation pass, say so under "Brief challenges". Fix it if the fix stays inside SCOPE; otherwise stop and report
it. An empty section is a valid answer.

## Hard facts (verified by the lead this session at `0a4a70f30c`)

- **Worktree** `/home/jo/rf/ragflow_go-rc650x2b`, branch `rc650/x2b`, at spike `0a4a70f30c` (its production code is
  identical to `f879595af8`, the commit the table was read at). CodeGraph index built (`codegraph init`). The lead ran
  `wt_setup.sh` with `rc650x2b_anchors.txt`: clean, codegraph synced, anchors 19/19.
- **Repository rules** (`.claude/CLAUDE.md`, `AGENTS.md` digest): never raw `go test`/`go build`; the gate calls
  `wp17run.sh`, which calls `build.sh` under the shared `build-wp17/.unit.lock`. CodeGraph first for symbols and
  callers (`codegraph callers|impact|node` run in the worktree; the main checkout's index is not this tree). Do not
  activate Serena. GORM: bind every value, never `Take/First(&x, id)`; record a `Session(&gorm.Session{DryRun: true})`
  probe of every new query form in the report. Never stage `.codegraph/` or `.serena/`. Never push or merge. No
  `t.Parallel()` in a pin that swaps a package global (`forkmode.Set`, `dao.DB`).
- **Gate** `$S/x2b_gate.sh` (subcommands `go`, `mysql`, `mutants`). Evidence
  `/home/jo/rf/ragflow-go-lab/build-wp17/rc650x2b-evidence/`, mutant patches in `.../mutants/`.
  - Pin names are anchored by the gate: every pin is a **top-level test function** `TestRC650X2b<id>_<Words>`; cells
    may be `t.Run` subtests. `internal/service/datasetartifact` ids: `P1 P1i P1r P2 P2m P2k P3 P4 P5a P5b P6t P6s P7
    P8p P8b P8u P9 P9f` (table pin `P2b.1` is id `P1`, `P2b.8p` is `P8p`, and so on). `internal/forkprofile` id:
    `P10`.
  - `go` runs the whole unit tier of both packages, then the X2b pins, and in `forkprofile` also X2's `P1`/`P6`
    (`TestRC650X2P1_*`, `TestRC650X2P6_*`, including `TestRC650X2P6_QueryShapes`), which must stay green unchanged.
  - `mysql` re-runs X2's MySQL pin `TestRC650X2P5_ReadOnMySQL` (`internal/forkprofile`, tag `integration`, a
    throwaway lab MySQL database via `docker/go-lab-mysql-it.sh`; a SKIP fails). It is the regression check of
    `ReadCompileBinding`'s new query forms on real MySQL. X2b adds no MySQL pin.
  - Lead dry run on base (`CHECK_NAMES=0`): `ok step=unit-datasetartifact`, `ok step=unit-forkprofile`, the pin steps
    ran X2's P1/P6 green, `ok step=mysql` with `--- PASS: TestRC650X2P5_ReadOnMySQL`.
- **Fixtures.** `newWikiAlterationTest` (`service_wiki_alteration_test.go:99`) builds the service on SQLite
  (`setupServiceTestDB` + `CompilationTemplate`), `pushServiceDB` sets `dao.DB`, and `setWikiSearchInvolved` makes the
  fake engine report `source_doc_ids` (the involved set). The fork tables (`ForkDatasetProfile`,
  `ForkDocumentConfig`, `CompilationTemplateGroup`) are not migrated there: migrate them in the X2b fixture. Fork mode
  in the unit tier is unset, which counts as enabled (`forkmode.go:43-45`); `P9f` sets it off with `forkmode.Set` and
  restores it. The existing error-injection technique is a GORM callback on one table
  (`service_wiki_alteration_test.go:344`, `Callback().Query().Before("gorm:query")`); use it for `P8p` (table
  `fork_dataset_profile`), `P8b` (`fork_document_config`, or the group table) and `P8u` (`compilation_template`), each
  failing only that read.
- **The compile's template rule** (lead-read): X5 compiles each bound id through `GetTemplate`
  (`dao/compilation_template.go:107-115`: `id = ? AND status = ? AND tenant_id = ?`) and picks the variant from the
  template's `Kind` column. C2's union load uses the same three predicates and the `Kind` column, so eligibility and
  compile agree. `CompilationTemplate.TenantID` and `Status` are `*string` columns.
- **`ReadCompileBinding`** (`forkprofile/compile_binding.go:38-74`) has one production caller, `CompileForkDocument`
  (`ingestion/task/fork_compile_run.go:86`), plus X2's pins. Its signature and results do not change.
- **`GetWikiAlteration`** (`service.go:1450`) has one production caller, the handler `GetArtifactAlteration`
  (`handler/dataset_artifact.go:390`), and 12 tests in `service_wiki_alteration_test.go` (they must stay green; none
  has a fork profile, so they take the unchanged path). `datasetartifact` already imports `forkprofile`
  (`structure_graph.go:28`), so there is no import cycle.

## Prescribed code shape

1. `internal/forkprofile/compile_binding.go`: `ReadCompileBindings(ctx, db, tenantID, kbID string, docIDs []string)
   (map[string]CompileBinding, error)`. `Of` once (nil profile → empty map, nil error). The documents' fork rows in
   queries of at most 1000 ids each (`doc_id IN ?`), same row rule as `GetDocumentConfig`. Effective config per
   document by the existing rule (row wins even when empty). Resolve each **distinct** group-id list once (cache keyed
   by the joined list) through the existing `resolveTemplateIDs`; `LLMID` as today. Every requested document gets an
   entry (zero binding when unbound). A DB error returns nil and the wrapped error. `ReadCompileBinding` becomes
   `ReadCompileBindings(…, []string{docID})[docID]` with its error: one implementation. Keep `groupQuery` and
   `templatesQuery` as they are (X2's `QueryShapes` pin reads them).
2. `GetWikiAlteration`: after the document list, `forkprofile.Of(ctx, dao.DB, datasetID)` once (error → return,
   wrapped). With a profile: collect the documents whose status is not `"0"`, call `ReadCompileBindings` once (error →
   return), load the union of their template ids in one query on `entity.CompilationTemplate`
   (`id IN ? AND tenant_id = ? AND status = ?`, valid; skip the query when the union is empty), and mark a document
   eligible iff one of its ids loaded with `strings.ToLower(strings.TrimSpace(Kind)) == "wiki"`. Never call
   `wikiTemplateEligible` or `templateKind` on this path. Without a profile: today's loop, unchanged. The pipeline
   canvas load may stay where it is (a fork dataset just does not use it).
3. Doc comments state the fork rule in two sentences: a fork document's eligibility is its binding, judged as the
   compile judges it (`Kind` column, tenant, status).

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-rc650x2b`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc650x2b-evidence`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT spike/go-qdrant-rc1 $S/rc650x2b_anchors.txt` | no `DONE` line |
| 2 | Impact, in `$WT`: `codegraph callers GetWikiAlteration`, `codegraph callers ReadCompileBinding`, `codegraph callers resolveTemplateIDs` | a fact above is wrong: report it in the fixed shape and stop |
| 3 | Write the pin files (datasetartifact: a new `rc650_x2b_test.go`; forkprofile: a new `rc650_x2b_test.go`). Run `bash $S/x2b_gate.sh go`: expect `STOP` with a build error naming `ReadCompileBindings` (RED). Copy the error line to the report | the STOP is something else |
| 4 | Temporarily stub `ReadCompileBindings` (returns `nil, nil`) so the package builds, run `bash $S/x2b_gate.sh go`, and record which datasetartifact pins are RED on base behaviour (`GetWikiAlteration` is still today's code, so expected red: `P1`, `P1i`, `P2m`, `P2k`, `P5a`, `P7` (today's path takes the upstream key), `P8p`/`P8b`/`P8u` (nothing reads there yet), and forkprofile `P10`). Remove the stub | a control pin (`P9`, `P9f`, `P6s`) is red on base: the fixture is wrong, fix it |
| 5 | Implement (1)-(3) | none |
| 6 | `bash $S/x2b_gate.sh go` | any STOP: fix, rerun 6 |
| 7 | `bash $S/x2b_gate.sh mysql` | STOP: fix, rerun 7 |
| 8 | Commit, staged by name: "fix(datasetartifact): RC-650 X2b judge a fork document's wiki eligibility by its compile binding", body: the defect (every compiled fork document counted as Removed), the rule (binding, `Kind` column, tenant, status, as the compile), the batched read; trailers `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3` | `git status --porcelain --untracked-files=no` not empty |
| 9 | Write the mutants below as patches: edit, `git -C $WT diff > $EV/mutants/<id>.patch`, `git -C $WT checkout -- .` | none |
| 10 | `bash $S/x2b_gate.sh mutants` | SURVIVED, or KILLED without its pin failing: strengthen the pin, amend the commit, rerun 6-10. INVALID: fix the patch |
| 11 | Report | none |

**Stop rule.** At most three fix-and-rerun cycles on one step. After the third failure, stop and report that step in
the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (log lines), SCOPE. Never edit the gate scripts. If a gate step itself
is wrong, as opposed to your change, report it and stop.

**Mutants** (prefix picks the tier: `da-` datasetartifact X2b pins, `fp-` forkprofile X2b `P10` plus X2's `P1`/`P6`).

| id | Mutation | Must fail |
|---|---|---|
| `da-ignore-binding` | the fork path is removed (every dataset takes `wikiTemplateEligible`) | P1, P1i |
| `da-any-profile-bound` | a document with a profile is eligible whether or not it binds | P1r, P3 |
| `da-no-kind-check` | any loaded template makes the document eligible | P2 |
| `da-first-template-only` | only the first bound id is checked | P2m |
| `da-config-kind` | the kind comes from `templateKind` (config first) | P2k |
| `da-fork-no-status` | the status `"0"` skip is dropped on the fork path | P4 |
| `da-union-no-tenant` | the union load drops `tenant_id` | P6t |
| `da-fork-upstream-fallback` | an unbound fork document falls back to `wikiTemplateEligible` | P7 |
| `da-swallow-profile-err` | the `Of` error is ignored (treated as no profile) | P8p |
| `da-swallow-bindings-err` | the `ReadCompileBindings` error is ignored | P8b |
| `da-swallow-union-err` | the union load error is ignored | P8u |
| `da-nonfork-via-fork` | a dataset without a profile also takes the fork path | P9 |
| `da-ignore-forkmode` | the profile read bypasses `forkprofile.Of` (reads the profile table directly, ignoring fork mode) | P9f |
| `fp-row-empty-falls-back` | a fork row with no groups falls back to the profile | P10 (and P5b) |
| `fp-profile-only` | the fork rows are ignored; the profile's config is always used | P10 |
| `fp-per-doc-resolve` | the group cache is removed (resolution per document) | P10 (query counter) |

`P2b.5a`/`P2b.5b` in `datasetartifact` pin the same rule end to end; `da-` copies of the `fp-` row mutants are not
required. `P6s` is a control with no mutant (table).

## Scope

`internal/forkprofile/compile_binding.go`, `internal/service/datasetartifact/service.go` (`GetWikiAlteration` and new
private helpers next to it), and the two new pin files. Nothing else: no handler, DAO, entity, compile or sidecar
change. A needed change anywhere else is a design change: stop and report it.

## Report

Fixed shape per failure (UNIT, VERDICT, REASON, EVIDENCE, SCOPE). Otherwise: commit id; the step-2 impact lines; the
DryRun SQL of each new query form (fork rows `IN`, union template load); the gate's `ok` lines of steps 6, 7 and 10
verbatim; the RED line of step 3 and the pins red on base behaviour in step 4; the mutant table; "Brief challenges";
and the trial numbers you can see (tool calls, wall time, pins and cells, mutants, STOPs).
