# RC-650 X4 implementer brief (lead, 2026-12-13, session 13o): prod's source selection on the fork store

X4 builds the X4 page of `rc650_fix_design_20261213.md` (`### X4. Source selection`) **as corrected below**. Where this
brief and the page differ, the brief wins (the lead re-read prod's loader and store this session). Class: RC-650 is A.
The work runs under the scripted-steps workflow: run the fixed command list in order. Each gate command prints `ok`
lines or one `STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then open only
the log it names.

**Challenge the brief.** Earlier review findings came from wrong or weak facts in the lead's brief. If a hard fact
below does not match the code, or a prescribed assertion would still let a plausible wrong implementation pass, say so
under "Brief challenges". Fix it if the fix stays inside SCOPE; otherwise stop and report it. An empty section is a
valid answer.

## Hard facts (verified by the lead this session at `9190d45342`)

- **Worktree** `/home/jo/rf/ragflow_go-rc650x4`, branch `rc650/x4`, at spike `9190d45342`, CodeGraph index built. The
  lead ran `wt_setup.sh` with `rc650x4_anchors.txt`: clean, codegraph synced, anchors 20/20. Every line number below holds
  at that commit. Production code is identical to `6fee37f7a8`, the commit the design was read at.
- **Repository rules** (`.claude/CLAUDE.md`, `AGENTS.md` digest): never raw `go test`/`go build`; the gate calls
  `wp17run.sh`, which calls `build.sh` under the shared `build-wp17/.unit.lock`. CodeGraph first for symbols and callers
  (`codegraph callers|impact` in the worktree). Do not activate Serena. Never stage `.codegraph/` or `.serena/`. Never
  push or merge. No `t.Parallel()` in a pin that swaps a package global.
- **Gate** `$S/x4_gate.sh` (subcommands `go`, `qdrant`, `mutants`). Evidence:
  `/home/jo/rf/ragflow-go-lab/build-wp17/rc650x4-evidence/`, mutant patches in `.../mutants/`.
  - Pin names are anchored by the gate: every pin is a test function `TestRC650X4<id>_<Words>`; cells may be `t.Run`
    subtests. Unit ids: P2, P3, P4, P5. Qdrant id: P1.
  - `qdrant`: the `internal/ingestion/task` package with tag `integration` on the lab's `qdrant-go` through its private
    address (never `localhost:6333`: that is production's Qdrant). It sets `U7IT_QDRANT_URL` and a fresh `U7IT_RUN`; P1
    skips without them, and the gate counts a SKIP as missing. The EXIT trap deletes collections of this run that start
    with `ragflow_u7it<run>` or `chunks_ragflow_u7it<run>`.
  - Lead dry run on base: `CHECK_NAMES=0 x4_gate.sh go`: `ok step=unit-task`; `CHECK_NAMES=0 x4_gate.sh qdrant`: `ok`
    (the package builds and runs under the integration tag on qdrant-go).
- **The upstream loader** `loadActiveSourceChunks` (`knowledge_compiler_wiring.go:361-400`) reads
  `kcWiringDeps.Engine` with `{doc_id: [id], available_int: 1}`, pages by 1000, drops a non-empty `compile_kwd`, sets
  `row["text"] = row["content_with_weight"]` (`:392`). It stays unchanged and serves upstream-kind documents.
  `anyString` is at `:1308`.
- **The bounded engine's read** (`internal/engine/qdrant/docengine.go`): `Search` (`:385`) refuses MatchExprs,
  RankFeature, OrderBy, more than one index or dataset, and any filter `searchFilter` (`:353`) rejects: it accepts
  exactly `{doc_id}` or `{doc_id, kb_id}`. So `available_int` in the filter is refused. It scrolls every point of the
  selection, then windows `Offset`/`Limit` over the scroll order and returns an exact `Total`. A missing collection
  returns an empty result. Payload numbers come back as `float64` (`normalizeNumbers` `:529`); `id` is the payload's
  `id`. Fields not in `SelectFields` are deleted from the row; a field the payload lacks is absent.
- **The router** sends a fork-profile dataset's `Search` to the bounded engine (`fork_qdrant_router.go:257`, surface by
  `forkprofile.Of`, `:100-120`). X4's read goes through the handle the caller passes; X5 and X6 pass the router.
- **Real lab rows** (lead scroll of `qdrant-go`, tenant collections of two lab tenants): `page_num_int` and `top_int`
  are **lists** (`[1]`, `[1,1,1,1,1,1,2,2]`, `[3,3,3,4,4,...]`), `chunk_order_int` is a scalar (`7`, `0`, `35`),
  `position_int` is a list of 5-lists. This settles design §2.14 #3.
- **Prod's rule** (`vision_sidecar/vendor/rag/svr/task_executor_refactor/task_handler.py:1225-1295`,
  `vendor/rag/utils/qdrant_conn.py`), lead-read:
  - Filter `{doc_id: [id], available_int: 1, must_not: {exists: [compile_kwd, artifact_group_kind]}}`.
  - Availability (`qdrant_conn.py:475-486` and the store filter at `:602-606`): a row is kept when `available_int` is
    **missing or null, or a number ≥ 1**. A value `float()` cannot read is excluded.
  - `must_not exists` (`:514`): a row is excluded when the field is present with any value **other than null or an
    empty list**. So `""`, `"tree"` and `["x"]` all exclude it.
  - Order `chunk_order_int`, `page_num_int`, `top_int` ascending (`task_handler.py:1273-1275`), applied by
    `_sort_hits` (`qdrant_conn.py:534-545`): a stable sort per key, last key first, with `_sortable_value` (`:526`):
    **a missing or null value sorts after every present value**, a list compares as a tuple (element by element, and
    a shorter prefix first), a scalar as itself. The sort runs over the whole filtered set before the offset window.
  - Python cannot compare a scalar with a tuple (TypeError). Prod's wiki caller would log that and end the stream
    empty. **Lab decision:** a scalar compares as a one-element list. This differs from prod only where prod fails.
- **Integration templates.** The router on qdrant-go with a sqlite database: `rc644Setup`
  (`knowledge_compile/rc644_qdrant_integration_test.go:50`). For a fork dataset, also migrate and insert
  `entity.ForkDatasetProfile{KbID: kb, Profile: "fork", ParserConfig: entity.JSONMap{}}` (shape at
  `agent/canvas/fork_refusal_test.go:116`). To plant fork-store rows, create the tenant collection `ragflow_<tenant>`
  and PUT points with raw HTTP (the bounded engine refuses every write), storage ids from `qdrant.StorageID`, as
  `TestRC649R2CleanupOnTheBoundedEngine` does (`service/document/rc649_cleanup_qdrant_integration_test.go:163-225`,
  `:212`). In P1 the tenant is `u7it<run>` (the gate's sweep matches `ragflow_u7it<run>*`).

## Corrections to the X4 page

1. Step 2 "keeps rows with `available_int == 1`" becomes prod's rule: missing, null or a number ≥ 1.
2. Step 2 "empty `compile_kwd`, empty `artifact_group_kind`" becomes prod's rule: absent, null or an empty list. A row
   with `compile_kwd: ""` is excluded (the upstream loader keeps it; prod does not).
3. P4.2 "missing keys sort as zero" becomes "a missing key sorts after every present value".
4. P4.2 "`page_num_int` stored as a list (INFERRED)" is now a fact (above).
5. Paging: the page size is a package variable (`forkSourcePageSize = 1000`) so the pins can cross a page boundary with a
   few rows.

## Prescribed code shape

New lab-owned file `internal/ingestion/task/fork_compile.go` (X5 adds to it later), with a short file comment: the fork
document's compile sources, prod's `_load_chunks_for_doc` rule on the fork store.

```go
var forkSourcePageSize = 1000

// loadForkSourceChunks ... (doc comment: prod's rule in one sentence each for filter and order; the handle is the
// source store, the router for a fork dataset)
func loadForkSourceChunks(ctx context.Context, source engine.DocEngine, tenantID, datasetID, docID string) ([]map[string]any, error)
```

1. `source == nil` → an error naming the document. Page with `Offset`/`Limit = forkSourcePageSize`:
   `IndexNames: ["ragflow_" + tenantID]`, `KbIDs: [datasetID]`, `Filter: {"doc_id": docID}` and nothing else,
   `SelectFields`: `id`, `doc_id`, `docnm_kwd`, `content_with_weight`, `available_int`, `compile_kwd`,
   `artifact_group_kind`, `chunk_order_int`, `page_num_int`, `top_int`. No OrderBy, no MatchExprs. Stop on an empty page
   or when `offset + len(chunks) >= Total` (as `:394`). A read error is returned wrapped with the document id, and no
   rows.
2. Keep a row only when the availability and the two exclusion rules above hold (small helpers, one per rule).
3. `sort.SliceStable` over the kept rows by the three keys with one comparator that implements `_sortable_value`:
   absent/null after present; a list (`[]any` of numbers) compares element-wise, then by length; a scalar is a
   one-element list. Numbers are `float64` (also accept the integer kinds and `json.Number`, for fakes).
4. Then `row["text"] = row["content_with_weight"]`. Return the rows; zero rows is `[]` with a nil error
   (`SOURCES-EMPTY` is the caller's cell, X5/X6).

No caller in X4. `loadActiveSourceChunks` and the wiring stay unchanged. The X1 site inventory gets the row
`ingestion/task/fork_compile.go|loadForkSourceChunks|Search|1` → `source` at integration (lead).

## Pins

- **P1 [integration, `fork_compile_qdrant_integration_test.go`, tag `integration`]** The router from
  `engine.NewQdrantEngineForIntegration` over sqlite with the knowledgebase row and a `ForkDatasetProfile`. Plant
  points in `ragflow_u7it<run>` for document D and the same dataset:
  - ordinary rows whose point-id order differs from their chunk order;
  - two rows with equal `chunk_order_int` that differ only in a list `page_num_int` (`[1,2]` vs `[1,1,3]`);
  - a row without `chunk_order_int`;
  - `available_int: 0`; no `available_int` (kept);
  - `compile_kwd: "tree"`; `compile_kwd: ""`; `artifact_group_kind: "x"`;
  - a TOC row in the fork's shape (`toc_kwd: "toc"`, `available_int: 0`);
  - a row of another document.
  With `forkSourcePageSize = 2` (restored in `t.Cleanup`), assert the exact ordered id list and that every kept row
  has `text`. One cell with the profile row removed shows the read reaches the upstream store (empty, no error), so the
  pin proves the router sent the fork read to the bounded engine. Create and drop the collection yourself; refuse to
  start when it exists.
- **P2 [unit] sort cells**: equal `chunk_order_int` falls to `page_num_int`, then `top_int`; a missing key sorts after
  a present one (each key); lists compare element-wise and a shorter prefix first; a scalar against a list; equal keys
  keep store order (stable); the real-row shapes above.
- **P3 [unit] request and paging** with a recording `DocEngine` fake (embed `engine.DocEngine` in a struct and implement
  `Search` only): the request is exactly the shape in step 1 on every page; three pages with `forkSourcePageSize = 2`
  are read in order and merged before the sort; a read error on page 2 returns the error and no rows; a nil handle
  errors; an empty store returns `[]`, nil.
- **P4 [unit]** a row with `compile_kwd: "wiki_doc_page_source"` is excluded (prod's recovery is not ported, design
  X4).
- **P5 [unit] filter cells**: availability missing, null, `1`, `2`, `0`, `"1"`, a list: kept, kept, kept, kept,
  excluded, kept, excluded; `compile_kwd` and `artifact_group_kind` each absent, null, `[]`: kept; `""`, `"tree"`,
  `["x"]`: excluded.

Every pin is RED on base because the function does not exist: confirm RED by a build failure of the test file (step 4),
not by a FAIL line.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-rc650x4`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT spike/go-qdrant-rc1 $S/rc650x4_anchors.txt` | no `DONE` line |
| 2 | Impact, in `$WT`: `codegraph callers loadActiveSourceChunks`, `codegraph node anyString` | a fact above is wrong: report it in the fixed shape and stop |
| 3 | Read the anchored sites (one `Read` per region): `knowledge_compiler_wiring.go:361-400`, `docengine.go:353-452`, `rc644_qdrant_integration_test.go:40-110`, `rc649_cleanup_qdrant_integration_test.go:163-230` | none |
| 4 | Write the pin files (unit and integration). Run `bash $S/x4_gate.sh go`: expect `STOP step=unit-task` with a build error naming `loadForkSourceChunks` / `forkSourcePageSize` (RED). Copy the error line to the report | the STOP is something else: fix the fixture (at most three cycles), then stop |
| 5 | Write `fork_compile.go` (shape above) | none |
| 6 | `bash $S/x4_gate.sh go` | any STOP: fix, rerun 6 |
| 7 | `bash $S/x4_gate.sh qdrant` | STOP: fix, rerun 7 |
| 8 | Commit, staged by name (`fork_compile.go` and the pin files): "fix(ingestion): RC-650 X4 load a fork document's compile sources by prod's rule", body stating the filter, the order and the scalar-vs-list decision, trailers `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3` | `git status --porcelain --untracked-files=no` not empty |
| 9 | Write the mutants below as patches: edit, `git -C $WT diff > $EV/mutants/<id>.patch`, `git -C $WT checkout -- .` (`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc650x4-evidence`) | none |
| 10 | `bash $S/x4_gate.sh mutants` | SURVIVED, or KILLED without its pin failing: strengthen the pin, amend the commit, rerun 6-10. INVALID: fix the patch |
| 11 | Report | none |

**Stop rule.** At most three fix-and-rerun cycles on one step. After the third failure, stop and report that step in
the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (log lines), SCOPE. Never edit the gate scripts. If a gate step itself
is wrong, as opposed to your change, report it and stop.

**Mutants** (id = file name; prefix picks the tier: `tk-` unit pins, `qd-` P1).

| id | Mutation | Must fail |
|---|---|---|
| `tk-avail-eq-one` | keep only `available_int == 1` | P5 (missing, `2`, `"1"`) |
| `tk-empty-string-kept` | a `""` `compile_kwd` is kept (the upstream loader's `TrimSpace` rule) | P5 |
| `tk-no-artifact-rule` | the `artifact_group_kind` exclusion removed | P5 |
| `tk-missing-first` | a missing key sorts as zero | P2 |
| `tk-first-element-only` | a list compares by its first element only | P2 |
| `tk-two-keys` | `top_int` dropped from the comparator | P2 |
| `tk-unstable` | `sort.Slice` instead of `sort.SliceStable` | P2 (stable cell) |
| `tk-filter-adds-available` | the request filter also carries `available_int: 1` | P3 |
| `tk-one-page` | no paging loop (one request) | P3 |
| `tk-error-swallowed` | a page error ends the loop and returns the rows read so far, nil | P3 |
| `tk-recovery-port` | a `wiki_doc_page_source` row is kept | P4 |
| `qd-no-sort` | the sort removed | P1 |
| `qd-upstream-rule` | the filter steps replaced by the upstream loader's (`compile_kwd` non-empty after trim only) | P1 |

## Scope

`internal/ingestion/task/fork_compile.go` (new) and the new pin files in `internal/ingestion/task/`. Nothing else: no
wiring, no caller, no engine change. A needed change anywhere else is a design change: stop and report it.

## Report

Fixed shape per failure (UNIT, VERDICT, REASON, EVIDENCE, SCOPE). Otherwise: commit id; the gate's `ok` lines of steps 6,
7 and 10 verbatim; the RED line of step 4; the mutant table; "Brief challenges"; and the trial numbers you can see
(tool calls, wall time, pins and cells, mutants, STOPs).
