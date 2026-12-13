# RC-650 X1b implementer brief (lead, 2026-12-13, session 13q): planted-row pins P1.3 and P1.6 on qdrant-go

X1b adds the Qdrant pins of the X1 page of `rc650_fix_design_20261213.md` (`### X1. Selector view`, P1.3 and P1.6)
that X1a left out (`rc650_x1a_implementer_brief.md:89-92`). **The cell table `rc650_x1b_cell_table.md` is binding**:
its cells, plants, assertions, mutants and kill rule. Where this brief and the design differ, the table and the brief
win. Class: RC-650 is A. **Pins only: no production code changes.** The work runs under the scripted-steps workflow:
run the fixed command list in order. Each gate command prints `ok` lines or one `STOP step=<name>: <reason>` with a
log path. Go back to reasoning only after a STOP, and then open only the log it names.

**Challenge the brief.** Earlier review findings came from wrong or weak facts in the lead's brief. If a hard fact
below or in the cell table does not match the code, or a prescribed assertion would still let a plausible wrong
implementation pass, say so under "Brief challenges". Fix it if the fix stays inside SCOPE; otherwise stop and report
it. An empty section is a valid answer.

## Hard facts (verified by the lead this session at `c5ce6f8265`)

- **Worktree** `/home/jo/rf/ragflow_go-rc650x1b`, branch `rc650/x1b`, at spike `c5ce6f8265` (X1a merged at
  `7b7b8f712d`), CodeGraph index built. The lead ran `wt_setup.sh` with `rc650x1b_anchors.txt`: clean, codegraph synced,
  anchors 45/45. Every line number in the cell table holds at that commit.
- **Repository rules** (`.claude/CLAUDE.md`, `AGENTS.md` digest): never raw `go test`/`go build`; the gate calls
  `wp17run.sh`, which calls `build.sh` under the shared `build-wp17/.unit.lock`. CodeGraph first for symbols and callers
  (`codegraph callers|impact` in the worktree). Do not activate Serena. Never stage `.codegraph/` or `.serena/`. Never
  push or merge. No `t.Parallel()`: the pins swap process globals (`forkmode`, `engine.InstallForIntegration`,
  `kcWiringDeps`); restore each in `t.Cleanup`.
- **Gate** `$S/x1b_gate.sh` (subcommands `go`, `qdrant [kc|tk|da|nl|en]`, `mutants`). Evidence:
  `/home/jo/rf/ragflow-go-lab/build-wp17/rc650x1b-evidence/`, mutant patches in `.../mutants/`.
  - `go`: every touched Go file must be a **new** `*_integration_test.go` whose first line is `//go:build integration`,
    in one of the five package dirs; then gofmt.
  - `qdrant`: one package per run with tag `integration` on `qdrant-go` through its private address (never
    `localhost:6333`: that is production's Qdrant). It sets `U7IT_QDRANT_URL` and a fresh `U7IT_RUN` per package; a pin
    skips without them and the gate counts a SKIP as missing. The EXIT trap deletes collections of the run that start
    with `ragflow_u7it<run>` or `chunks_ragflow_u7it<run>`.
  - Pin names are anchored: `TestRC650X1B<id>_<Words>`, ids `A2 A12 A16 A25 A28 A30 A36 A37` (kc), `B4` (tk),
    `D7 D11` (da), `A54a A54b A54c` (nl), `P16` (en). One top-level test function per id; the kill rule reads those
    names.
  - `mutants`: requires the fourteen patches named in the cell table's mutant list (file `<id>.patch`); KILLED only when
    every cell the mutant lists fails by name (PARTIAL is a STOP).
  - Lead dry run on base: `CHECK_NAMES=0 x1b_gate.sh go`: `ok step=touched none (dry run)`; `CHECK_NAMES=0 x1b_gate.sh
    qdrant`: all five packages `ok … [no tests to run]` under the integration tag on qdrant-go.
- **The production behaviour under test is already merged** (X1a). Every pin is expected GREEN on first run; the
  proof that a pin bites is its mutants (step 9). A pin that is RED against the unmutated tree is either a test bug or a
  defect in X1a: report it in the fixed shape and stop; do not change production code.
- **Harness templates.** The router on qdrant-go over sqlite: `rc644Setup`
  (`knowledge_compile/rc644_qdrant_integration_test.go:50`), and X4's P1 (`ingestion/task/
  fork_compile_qdrant_integration_test.go:35`): knowledgebase row, `ForkDatasetProfile{KbID, Profile: "fork",
  ParserConfig: entity.JSONMap{}}`, `t.Cleanup(forkmode.Set(true))`, run-id check, refuse to start when a collection
  exists, raw-HTTP tenant collection and points with `qdrant.StorageID`. `service/nlp` and `internal/engine` have no
  Qdrant harness yet: write one in the new file, from the same template. Helpers are per package (a test helper cannot
  cross packages); keep each file self-contained.
- **Planting** (cell table "Facts"): plant the compiled rows **through the router before the profile row exists**
  (upstream surface: `CreateChunkStore(base, kb, 2, …)` then `InsertChunks` with a 2-dim dense vector under the store's
  `q_<n>_vec` key, `engine/qdrant/chunkstore.go:53`), then insert the profile row and set fork mode. Plant the decoy
  source rows in `ragflow_<tenant>` with raw HTTP. A16 and P16 plant no compile collection.
- **Databases.** Each pin migrates in sqlite only the tables its path reads. If a path needs SQL sqlite cannot run,
  stop and report it (the MySQL runner is a separate decision).

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-rc650x1b`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc650x1b-evidence`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT spike/go-qdrant-rc1 $S/rc650x1b_anchors.txt` | no `DONE` line |
| 2 | Impact, in `$WT`: `codegraph callers` for each cell's entry function (table column "Entry") and `codegraph node InitKnowledgeCompilerDeps` | a fact in the table is wrong: report it in the fixed shape and stop |
| 3 | Read the anchored regions (one `Read` per region): the cell sites, `rc644_qdrant_integration_test.go:40-140`, `fork_compile_qdrant_integration_test.go:35-164`, `engine/qdrant_integration.go`, `compile_store.go:1-100` | none |
| 4 | Write one new file per package: `internal/ingestion/knowledge_compile/rc650_x1b_qdrant_integration_test.go`, and the same name in `ingestion/task`, `service/datasetartifact`, `service/nlp`, `engine` | none |
| 5 | `bash $S/x1b_gate.sh go` | any STOP: fix, rerun 5 |
| 6 | `bash $S/x1b_gate.sh qdrant` (or `qdrant <key>` while iterating on one package; the final run is all five) | STOP: fix the test, rerun 6. A pin RED for a reason in production code: report, stop |
| 7 | Commit, staged by name (the five files): "test(engine): RC-650 X1b planted-row pins on qdrant-go (P1.3, P1.6)", body listing the cells per package and the kill rule | none |
| 8 | Write the fourteen mutants of the cell table as patches: edit, `git -C $WT diff > $EV/mutants/<id>.patch`, `git -C $WT checkout -- .` | none |
| 9 | `bash $S/x1b_gate.sh mutants` | SURVIVED or PARTIAL: strengthen the named cell's pin, amend the commit, rerun 6 and 9. INVALID: fix the patch |
| 10 | Report | none |

The commit comes before the mutant step (step 9 refuses a dirty tree). **Stop rule.** At most three fix-and-rerun
cycles on one step. After the third failure, stop and report that step in the fixed shape: UNIT, VERDICT, REASON,
EVIDENCE (log lines), SCOPE. Never edit the gate scripts or the cell table. If a gate step itself is wrong, as opposed
to your change, report it and stop.

## Scope

Five new `*_integration_test.go` files, one in each of `internal/ingestion/knowledge_compile`,
`internal/ingestion/task`, `internal/service/datasetartifact`, `internal/service/nlp`, `internal/engine`. Nothing else:
no production code, no existing test file, no testdata. A needed change anywhere else is a design change: stop and
report it.

## Report

Fixed shape per failure (UNIT, VERDICT, REASON, EVIDENCE, SCOPE). Otherwise: commit id; the gate's `ok` lines of steps
5, 6 and 9 verbatim; the mutant table (`$EV/mutants.tsv`); per cell, one line on how the entry was driven (function
called, handle used, tables migrated); "Brief challenges"; and the trial numbers you can see (tool calls, wall time,
pins and cells, mutants, STOPs).
