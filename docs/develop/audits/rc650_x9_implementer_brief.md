# RC-650 X9 implementer brief (lead, 2026-12-13, session 13r; Terra r1 folded): read routes, retrieval exclusion, P14

X9 is the `### X9` page of `rc650_fix_design_20261213.md`, **as corrected by the cell table
`rc650_x9_cell_table.md`, which is binding**: its facts, rulings K1-K5, production changes C1-C5, pins, P9.3 table and
mutants. Where this brief, the table and the design differ, the table and the brief win. Class: RC-650 is A. The work
runs under the scripted-steps workflow: run the fixed command list in order. Each gate command prints `ok` lines or one
`STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then open only the log it
names.

**Challenge the brief.** Earlier review findings came from wrong or weak facts in the lead's brief. If a hard fact
below or in the cell table does not match the code, or a prescribed assertion would still let a plausible wrong
implementation pass, say so under "Brief challenges". Fix it if the fix stays inside SCOPE; otherwise stop and report
it. An empty section is a valid answer.

## Hard facts (verified by the lead this session at `968aa94193`)

- **Worktree** `/home/jo/rf/ragflow_go-rc650x9`, branch `rc650/x9`, at spike `968aa94193` (X1a, X1b, X2, X4 and RC-717
  merged). CodeGraph index built; the lead ran `wt_setup.sh` with `rc650x9_anchors.txt`: anchors 27/27.
- **Repository rules** (`.claude/CLAUDE.md`, `AGENTS.md` digest): never raw `go test`/`go build`; the gate calls
  `wp17run.sh`, which calls `build.sh` under the shared `build-wp17/.unit.lock`. CodeGraph first for symbols and callers
  (`codegraph callers|impact|node` in the worktree). **Do not activate Serena, by CLI or MCP.** Never stage `.codegraph/`
  or `.serena/`. Never push or merge. No `t.Parallel()`: the pins swap process globals (`forkmode`, `dao.DB`,
  `engine.InstallForIntegration`, `nav.SetNavService`, the package guard vars); restore each in `t.Cleanup`.
- **Base state of the gate** (lead dry runs at base, `CHECK_NAMES=0`): unit `nv ar at` ok; integration `nl` (2 SKIP),
  `aq` (1 SKIP), `ws` ok. Integration `da` at base is **red on one test only**: `TestRC644P14ForkProfileDatasetRefusedByName`
  (stale since X1a, table fact 1); X9 deletes it. Two Elasticsearch-only tests are skipped by name (table, last
  section). `TestDatasetNavigationIsRefusedBeforeTheNavSearch` passes at base.
- **Gate** `$S/x9_gate.sh` (subcommands `go`, `unit [nl|ar|at|en|nv]`, `qdrant [da|nl|aq|ws]`, `mutants`). Every run
  is the **whole package** (lead ruling after P14: named-pin runs hid a red test). Evidence:
  `/home/jo/rf/ragflow-go-lab/build-wp17/rc650x9-evidence/`, mutant patches in `.../mutants/`.
  - `go`: every touched file must be on the allowlist at the top of the gate (the table's C1-C5 sites and the new test
    files by exact name); the rc644 file must equal its base minus the P14 block (comment, function, one blank line); then gofmt.
  - Pin names: `TestRC650<id>_<Words>` with the table's ids (`X9P91` … `X9P97a`, `X9P93w`, `X9P93c`, `X9P93n`); one
    top-level function per id. The gate reads the cell as the text between `TestRC650` and the first `_`.
  - qdrant-go only through its private address (the gate sets `U7IT_QDRANT_URL`, `U7IT_RUN`; never `localhost:6333`,
    which is production's Qdrant). A pin that skips without them counts as missing.
  - `mutants`: requires every patch named in the gate's `MUT_CELLS` (file `<id>.patch`); KILLED only when every listed
    cell fails by name (PARTIAL is a STOP).
- **Harness templates** (copy per package; helpers cannot cross packages): `rc644Setup`
  (`service/datasetartifact/rc644_structure_qdrant_integration_test.go:50`) and the X1b files
  `*/rc650_x1b_qdrant_integration_test.go` (planting compiled rows through the router **before** the profile row exists,
  then the profile row and `forkmode.Set(true)`; source rows in `ragflow_<tenant>` by raw HTTP with
  `qdrant.StorageID`). `wikisearch` and `agentic_rag` have no Qdrant harness: write one in the new file from that
  template. Unit pins with a fork dataset: sqlite with the `knowledgebase` and `fork_dataset_profile` tables, `dao.DB`
  swapped and restored, as `agent/tool/retrieval_fork_test.go` (`forkWorld`) does.
- **Production changes are C1-C6 only** (table; C6 from Terra r1 F3). C4 reads the tenant index name the same way `graphRowSearch` does
  (read it there; do not invent one).

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-rc650x9`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc650x9-evidence`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT spike/go-qdrant-rc1 $S/rc650x9_anchors.txt` | no `DONE` line |
| 2 | Impact, in `$WT`: `codegraph callers` for `NavService.Search`, `NavService.SummariesByDocIDs`, `structureSourceOrder`, `invokableRun` (navigate_structure and navigate_tree), `NavServiceRouter.Route`, `graphRowSearch` | a caller the table does not list reaches a changed function: report it in the fixed shape and stop |
| 3 | Read the anchored regions (one `Read` per region) and the two harness templates | none |
| 4 | Production changes C1-C4 and C6 | none |
| 5 | Pins: new files `service/nlp/rc650_x9_test.go`, `agentic_rag/rc650_x9_test.go`, `service/nav/rc650_x9_test.go` (package `nav_test`), `service/datasetartifact/rc650_x9_qdrant_integration_test.go`, `agentic_rag/rc650_x9_qdrant_integration_test.go`, `service/wikisearch/rc650_x9_qdrant_integration_test.go`; delete P14 from the rc644 file | none |
| 6 | `bash $S/x9_gate.sh unit en`; on the inventory pin's failure, update `compile_sites.tsv` for C4 exactly as its message says (C5), rerun | a TSV row other than `structureSourceOrder`'s would change: stop and report |
| 7 | `bash $S/x9_gate.sh go` | any STOP: fix, rerun 7 |
| 8 | `bash $S/x9_gate.sh unit` (all five keys) | STOP: fix, rerun 8. A red pre-existing test: report, stop |
| 9 | `bash $S/x9_gate.sh qdrant` (all four keys; `qdrant <key>` while iterating) | as 8 |
| 10 | Commit, staged by name: "fix(nav): RC-650 X9 navigation refusals on fork datasets, source order from the fork store, P14 replaced", body listing C1-C6 and the pins per package | none |
| 11 | Write every mutant of the gate's `MUT_CELLS` as a patch: edit, `git -C $WT diff > $EV/mutants/<id>.patch`, `git -C $WT checkout -- .` | none |
| 12 | `bash $S/x9_gate.sh mutants` | SURVIVED or PARTIAL: strengthen the named cell's pin, amend the commit, rerun 8, 9 and 12. INVALID: fix the patch |
| 13 | Report | none |

The commit comes before the mutant step (step 12 refuses a dirty tree). **Stop rule.** At most three fix-and-rerun
cycles on one step. After the third failure, stop and report that step in the fixed shape: UNIT, VERDICT, REASON,
EVIDENCE (log lines), SCOPE. Never edit the gate scripts or the cell table. If a gate step itself is wrong, as opposed
to your change, report it and stop.

## Scope

The allowlist in `x9_gate.sh` (C1 `service/nlp/datasetnav.go`, C3 `agentic_rag/tool_navigate_structure.go`, C6 `agentic_rag/tool_navigate_tree.go`, C4
`service/datasetartifact/structure_graph.go`, C5 `engine/testdata/compile_sites.tsv`, P14's removal from
`rc644_structure_qdrant_integration_test.go`, the six new test files). A needed change anywhere else is a design
change: stop and report it.

## Report

Fixed shape per failure (UNIT, VERDICT, REASON, EVIDENCE, SCOPE). Otherwise: commit id; the gate's `ok` lines of steps
7, 8, 9 and 12 verbatim; the mutant table (`$EV/mutants.tsv`); the TSV change (old and new rows); per new pin, one line
on how its entry was driven (function, handle, tables, plants); "Brief challenges"; and the trial numbers you can see
(tool calls, wall time, pins, mutants, STOPs).
