# RC-649 U4b / RC-672 implementer brief (lead, 2026-12-12, session 12i): a delete-then-complete batch retracts the old structure contribution

U4b builds `docs/develop/audits/rc672_u4b_design_20261212.md` (revision r1). **Read the design's "Revision r1"
section and §0-§2 first. Where r1 says it overrides a section, r1 wins.** The work runs under the scripted-steps
workflow (`project_scripted_steps_trial.md`, adopted 2026-12-12). Run the fixed command list below in order. Each
gate command prints `ok` lines or one `STOP step=<name>: <reason>` with a log path. Go back to reasoning only after
a STOP, and then open only the log it names.

**Challenge the brief.** Earlier review findings came from wrong or weak facts in the lead's brief that were carried
out literally. If a hard fact below does not match the code, or a prescribed assertion would still let a plausible
wrong implementation pass, say so under "Brief challenges". Fix it if the fix stays inside the SCOPE below;
otherwise stop and report it. An empty "Brief challenges" section is a valid answer.

## Hard facts (verified by the lead this session)

- **Worktree.** `/home/jo/rf/ragflow_go-rc649`, fast-forwarded to spike `3d9366de73`. The tree's non-docs content
  equals the design's base `c0bc346a1d` (`git diff --stat c0bc346a1d 3d9366de73 -- ':!docs'` is empty), so every
  cite in the design holds at the same line. Step 1 creates branch `rc672/u4b` there.
  The lead ran `wt_setup.sh` with `rc672u4b_anchors.txt` this session: clean, codegraph synced, anchors 30/30.
- **Repository rules** (`.claude/CLAUDE.md`, `AGENTS.md` digest): never raw `go test`/`go build`; the gate calls
  `wp17run.sh`, which calls `build.sh`. CodeGraph first for symbols and callers (`codegraph callers|impact`), Serena
  `find_referencing_symbols` for method values. Never stage `.codegraph/` or `.serena/`. Never push or merge.
- **Gate** `$S/u4b_gate.sh` (`S` below). Subcommands `go`, `qdrant`, `mutants`. Evidence goes to
  `/home/jo/rf/ragflow-go-lab/build-wp17/rc672u4b-evidence/`, mutant patches to `.../mutants/`.
  - The verdict reads only the knowledge_compile block of each log (`<log>.kc`). The runner then runs the deepdoc
    native suites, which fail under the integration tag in this runner: do not chase them.
  - `qdrant` runs the package with tag `integration` on the lab's `qdrant-go`, through its private address on the
    internal network `ragflow-go-lab_qdrant-go-private` (never `localhost:6333`: that is production's Qdrant). It sets
    `U7IT_QDRANT_URL` and a fresh `U7IT_RUN` per call; `rc644Setup` (`rc644_qdrant_integration_test.go:50`) skips
    without them, and the gate counts a SKIP as missing. It sweeps leftover `chunks_ragflow_u7it<run>_*` collections
    of its own runs at exit.
  - The lead dry-ran `qdrant` on the base (result in "Lead dry run" at the end of this brief).
- **Code facts** (lead-read at `3d9366de73`):
  - Coalescing: `consumer.go:720-763`. `st.winEvent`/`st.variants` are overwritten per entry (`:733-734`).
    `EventTypeCompleted` and `EventTypeEnabled` both land in `completed` (`:751-761`).
  - Dead state to remove (§2.4): `Consumer.tombs` (`:77`) and its init (`:125`); `tomb`, `pendingTombClear` and the
    clear loops (`:700-756`, `:810-814`, `:883-887`, `:1303-1309`); `deletedSet` (`:787-790`) and its skip
    (`:913-916`) with the comment at `:907-910`.
  - `prepareWikiContributionDiff(ctx, tenant, kb, completed, retractedDocIDs)` at `:796`; `wikiOnly` at `:802-808`;
    early return at `:809`; retraction block at `:834-872`; delete-only exit at `:873`; product selection
    `productsForVariants(docProducts, e.Variants)` at `:924`; `completedDocsWithoutNavInput(completed, navIn)` at
    `:951`; structure merge at `:970-978`.
  - **The variant union (r1 R1) must reach every consumer of `completed[i].Variants`**: the diff at `:796`,
    `wikiOnly`, `:924`. The simplest correct shape: the coalescing loop computes, per document, the union over its
    trailing run and stores it as that document's `Variants` in `completed`. The trailing run restarts at each
    `doc_deleted` or `doc_disabled`; an entry with empty `Variants` makes the union empty (= all), and it stays
    empty. Check `codegraph callers` for other readers of these `Variants` before you choose.
  - `Writer` interface: `writer.go:43`. Implementers: `engineWriter` (`writer.go`), `fakeWriter`
    (`structure_merge_test.go:13`), `exitWriter` (`rc649_exit_test.go:96`). `fenceWriter` (`rc649_fence_test.go`)
    embeds `*fakeWriter` and inherits the method.
  - `engineWriter.StripMergedSources`: `writer.go:1338-1450`. Paging by `id` ascending, page 2000, update jobs run
    after the scan (`runCompilerJobs` `:1434`), then history removals and `DeleteChunks`. Its `SelectFields` (`:1369`)
    has `type_kwd` but **not** `knowledge_graph_kwd`. `structureRowType` (`:983`) falls back to
    `knowledge_graph_kwd`; Qdrant returns only selected fields (r1 R4).
  - `DeleteStructureForDocs` (`:1026`) guards with `w.datasetStructureSupported()` / `w.errDatasetStructureUnsupported()`
    (`:1030-1031`) and filters `{kb_id, scope_kwd:"dataset", knowledge_graph_kwd:["entity","relation"]}` (`:1056-1059`).
  - `fakeWriter` records nothing for `StripMergedSources` and `DeleteStructureForDocs` today. U1 needs it to record
    the arguments of both and of `StripStructureSources`.
  - `fakeEngine.Search` (`fake_engine_test.go:61`) ignores the filter, so a unit pin can prove only the client
    predicate (U2); the server filter is proven on Qdrant (B6).
  - The rc644 harness: `env.consumer(env.writer())` builds a `Consumer` on a `FakeScheduler` with `fakeReader{}`
    and a memory contribution store, and calls `processBatch(ctx, tenant, kb, "", entries, taskTypes)` (token `""`,
    `:204`, `:289`). Read `:140-300` for the existing seeding helpers before adding your own. The completion path
    needs a deduper factory (`NewNoopDeduper()`, as the rc649 fence tests do).
  - **Wiki fixtures (from the U4 brief, lead probe 12d).** `fakeReader` (`rebuild_variants_test.go:15`) implements
    neither `documentWikiPageReader` (`LoadDocumentWikiPagesBySlugs`, `reader.go:77`) nor `mergedWikiPageReader`
    (`LoadMergedWikiPages`, `:73`), and `engineWriter` must also serve `DeleteMergedWikiPages`
    (`mergedWikiPageDeleter`, `consumer.go:1492`). A batch whose wiki diff has affected keys fails on plain doubles
    with "reader does not support Wiki contribution loading" or "scoped Wiki cleanup is unsupported". B4 and B5 are
    built so the stored contribution equals the current one (no affected keys); seed the store with the contribution
    the diff computes from the same wiki products. If a pin still reaches those paths, wrap `fakeReader` in a test
    reader that implements the two methods. `rc644WikiDataset` (`:187`) shows how a merged page is seeded.
- **Pins compile on base.** Every pin file must compile on the base so step 4 can record base results. Reach the
  new method from tests only through a test helper that type-asserts
  `interface{ StripStructureSources(context.Context, string, string, []string) error }` on the writer value and fails
  the test when the assertion fails. `fakeWriter` and `exitWriter` may define the method directly (an extra method
  compiles on base).

## Pins

Unit pins go in `internal/ingestion/knowledge_compile/rc672_u4b_test.go`; Qdrant pins in
`rc672_u4b_qdrant_integration_test.go` (`//go:build integration`, reusing `rc644Setup`). The names below are anchored
by the gate. "Base" is the expected result on the unchanged production code at step 4.

**Oracle E (r1 R7)** applies to B1, B2, B3, B4, B5, B9, B10 and B11 (not B6, a writer call; not B7, which injects a failure; not B8, whose split leaves an empty second batch): the same seeds in a second store (its own kb),
processed as two batches (the entries up to and including the last `doc_deleted` of d, then the rest), must give the
same logical identities as the one-batch store: per structure row, `structureRowIdentity` plus its sorted
`source_doc_ids`; per `kg_build_meta` marker, its kind. Ids differ across stores (they hash the kb), so never compare
ids. Each pin also asserts its own explicit expectation.

| Pin | Seed / input | Batch | Expected | Base |
|---|---|---|---|---|
| `TestRC672U1ReplacedClassification` | one subtest per §1.1 sequence #1-#9 plus #10 `D, C[structure,tree,wiki], C[wiki]`, #11 `C[full], C[wiki]` (no D), #12 `C[] (legacy), C[wiki]` (no D); fakeReader serves d's structure and tree products; `recordingNavService` | per subtest | `StripStructureSources` called once with exactly {d} for #3, #4, #5, #9, #10, never otherwise; `StripMergedSources` and `DeleteStructureForDocs` args as today plus `replaced` in the latter; for #10, #11, #12 the structure merge input (`fakeWriter.buckets`) holds d's structure product and nav does not remove d | RED (#3, #4, #5, #9, #10, #11, #12) |
| `TestRC672U2StripStructureSkipsWikiRows` | `engineWriter` on `fakeEngine` returning a `wiki_page` row, an entity row with `type_kwd`, and an entity row with only `knowledge_graph_kwd`, all listing d (plus e on one) | `StripStructureSources([d])` | the wiki row is neither updated nor deleted; both entity rows are stripped or deleted | NEW (helper fails) |
| `TestRC672U3StripStructureUnsupportedEngine` | an engine for which `datasetStructureSupported()` is false | `StripStructureSources([d])` | `errors.Is(err, errDatasetStructureUnsupported)` or the same error `DeleteStructureForDocs` returns; no write recorded | NEW |
| `TestRC672B1ReparseStripsDroppedSources` | A{d}, B{d,e}; the new parse makes A only | `[D(d), C(d)]` | A{d}, B{e}; E | RED |
| `TestRC672B2ReparseDropsKindMarker` | C{d} of kind `timeline` plus its marker; the new parse makes `graph` only | `[D(d), C(d)]` | C gone, `timeline` marker gone, `graph` rows and marker present; E | RED |
| `TestRC672B3StaleCompletionRetracts` | A{d}, B{d,e}; no products for d | `[D(d), C(d)]` | A gone, B{e}; E | RED |
| `TestRC672B4UnchangedWikiPageKept` | merged wiki page P{d} written by `WriteMerged`; contribution store holds d's contribution equal to the current one; structure A{d} | `[D(d), C(d)]` | P present with `source_doc_ids` [d]; contribution kept; A as B1 | GUARD |
| `TestRC672B5WikiOnlyTemplateRetractsStructure` | A{d}; new products wiki-only, contribution unchanged (reaches `:809`) | `[D(d), C[wiki](d)]` | A gone; P unchanged | RED |
| `TestRC672B6StripStructureTouchesOnlyStructure` | a `wiki_entity` row; a dataset structure entity row; a dataset structure row carrying only `knowledge_graph_kwd` (no `type_kwd`); and a `scope_kwd=doc` row that is otherwise a structure entity row (`available_int=1`, `type_kwd` and `knowledge_graph_kwd` both `entity`, so only the scope term excludes it); all listing d | `StripStructureSources([d])` on the engineWriter | wiki row and doc-scope row unchanged; both dataset structure rows stripped or deleted | NEW |
| `TestRC672B7RetryAfterFailedMergeConverges` | as B1; an engine wrapper fails the merge's first insert once | `processBatch` twice | first: error, A and B lack d, **B{e} survives**; second: as B1 | RED |
| `TestRC672B8CompletionThenDeleteIsPlainRetraction` | A{d}; the writer is wrapped to record `StripStructureSources` calls | `[C(d), D(d)]` | A gone; no `StripStructureSources` call | GUARD |
| `TestRC672B9WikiOnlyTrailingCompletionKeepsStructure` | A{d}; d's products: structure (A) and tree only, **no wiki products** (so the wiki diff has no affected keys) | `[D(d), C[structure,tree,wiki](d), C[wiki](d)]` (§1.1 #10) | A{d}; d's nav present (`recordingNavService` shows no removal of d after its upsert) | RED |
| `TestRC672B10ReplacedAndDeletedShareRow` | A{d,f}, B{f,g}; the new parse of d still makes A | `[D(d), C(d), D(f)]` | A{d}, B{g}; E | GUARD |
| `TestRC672B11StripPagesPastOneBatch` | 2001 structure rows listing d (and e on each, so they survive); new parse makes none of them | `[D(d), C(d)]` | all 2001 rows list only e | RED |

**Run each RED pin on the base first (step 4), before any production edit.** Record its failure line. A RED pin that
passes on base is wrong: fix the fixture, not the expectation. A GUARD that fails on base is wrong too.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`. Run from any directory.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh /home/jo/rf/ragflow_go-rc649 spike/go-qdrant-rc1 $S/rc672u4b_anchors.txt`, then `git -C /home/jo/rf/ragflow_go-rc649 switch -c rc672/u4b` | no `DONE` line |
| 2 | Impact, in the worktree: `codegraph impact StripMergedSources`, `codegraph callers processBatch`, `codegraph callers productsForVariants`, and a search for every reader of `BacklogEntry.Variants` in the package | a `Writer` implementer outside the three named, or a `Variants` reader after coalescing that the union does not reach: report it in the fixed shape and stop |
| 3 | Read the anchored sites (`$S/rc672u4b_anchors.txt`), one `Read` per file and region, and the rc644 harness `:140-300` | none |
| 4 | Write both test files with all pins, the `fakeWriter` recording, and `exitWriter`'s method. Run `bash $S/u4b_gate.sh go` and `bash $S/u4b_gate.sh qdrant` on the unchanged production code. Expect STOPs whose FAIL lines are exactly the RED and NEW pins, with every GUARD and every `TestRC644*` passing. Copy each RED pin's failure line to the report | a RED pin passes on base, or a GUARD or `TestRC644*` fails: fix the fixture (at most three cycles), then stop |
| 5 | Production edit, `consumer.go` and `writer.go` only: classification with `replaced` and the variant union; the early return; the widened retraction block with `StripStructureSources(replaced)` before `DeleteStructureForDocs(retracted ∪ replaced)`, each in its own `withWriteLock` with the Info log on `errClaimSuperseded` in the neighbouring shape; the interface method with its doc comment; the private strip helper shared by both methods (`knowledge_graph_kwd` selected); the §2.4 removals; the coalescing comment rewritten to state the `replaced` rule | none |
| 6 | `grep -n -e tombs -e pendingTombClear -e deletedSet internal/ingestion/knowledge_compile/*.go` in the worktree | any hit outside comments that describe artifact tombstones (`artifact_version.go`, `scheduler.go:98`, `wiki_page_version_batch.go`) |
| 7 | `bash $S/u4b_gate.sh go` | STOP: fix, rerun 7 |
| 8 | `bash $S/u4b_gate.sh qdrant` | STOP: fix, rerun 8 |
| 9 | Commit: one commit, message below. Stage by name only: `consumer.go`, `writer.go`, `structure_merge_test.go`, `rc649_exit_test.go`, the two new test files, and any other test file you had to touch (list it in the report) | `git status --porcelain --untracked-files=no` not empty after the commit |
| 10 | Write the mutants below as patches: edit, `git -C /home/jo/rf/ragflow_go-rc649 diff > /home/jo/rf/ragflow-go-lab/build-wp17/rc672u4b-evidence/mutants/<id>.patch`, `git -C /home/jo/rf/ragflow_go-rc649 checkout -- .` | none |
| 11 | `bash $S/u4b_gate.sh mutants` | SURVIVED, or KILLED without a pin from its "Must fail" column failing: strengthen the pin, amend, rerun 7-11. INVALID: fix the patch |
| 12 | Report | none |

**Stop rule.** At most three fix-and-rerun cycles on one step. After the third failure, stop and report that step in
the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (log lines), SCOPE. Never edit the gate scripts. If a gate step
itself is wrong, as opposed to your change, report it and stop.

**Mutants.** The id is the file name. Its prefix picks the tier: `go-` unit pins, `qd-` Qdrant pins, `gq-` both.

| id | Mutation | Must fail |
|---|---|---|
| `go-replaced-all-completed` | `replaced` = every completed document | U1 |
| `go-replaced-ignores-enabled` | only an `EventTypeCompleted` winner enters `replaced` | U1 (#5) |
| `go-winner-variants-only` | `completed` keeps the winner's `Variants` (no union) | U1 (#10, #11) |
| `go-union-drops-legacy-empty` | an entry with empty `Variants` is skipped in the union instead of widening it to all | U1 (#12) |
| `go-strip-predicate-removed` | the client predicate of `StripStructureSources` returns true for every row | U2 |
| `go-unsupported-guard-removed` | the `datasetStructureSupported` guard of `StripStructureSources` removed | U3 |
| `qd-strip-noop` | `StripStructureSources` returns nil at once | B1, B3, B11 |
| `qd-ghost-without-replaced` | `DeleteStructureForDocs` gets `retractedDocIDs` only | B2 |
| `qd-replaced-into-stripmerged` | `StripMergedSources` gets `retracted ∪ replaced` | B4 |
| `qd-early-return-ignores-replaced` | the `:809` return without the `len(replaced) == 0` term | B5 |
| `qd-strip-filter-and-predicate-dropped` | the strip helper called with the `StripMergedSources` filter and an always-true predicate | B6 |
| `qd-strip-select-no-kg` | `knowledge_graph_kwd` left out of the strip's `SelectFields` (r1 R4) | B6 (kg-only row) |
| `qd-strip-filter-no-scope` | only the `scope_kwd` term dropped from the strip's server filter, predicate kept | B6 (doc-scope row) |
| `qd-strip-deletes-shared-rows` | `StripStructureSources` deletes every matching row instead of stripping it | B7 (first-run B{e}), B1 |
| `qd-replaced-includes-deleted-winner` | `replaced` also takes a document whose winner is `doc_deleted` | B8 |
| `qd-winner-variants-only` | as `go-winner-variants-only` | B9 |
| `qd-retraction-skipped-when-replaced` | the retraction block's `StripMergedSources` is skipped when `replaced` is non-empty | B10 (B{f,g}: A alone does not bite, `DeleteStructureForDocs` would remove A{f} and the merge recreate A{d}) |
| `qd-strip-single-page` | the strip helper stops after its first page | B11 |

**Commit message:**

```
fix(knowledge_compile): RC-672 retract the old structure contribution of a re-parsed document

A batch that holds a doc_deleted and ends in doc_completed or doc_enabled for
the same document (the "replaced" set) now strips that document from the
dataset structure rows (new Writer.StripStructureSources: scope_kwd=dataset
entity/relation rows only, never wiki rows) and runs the ghost and marker
cleanup for it before the structure merge re-adds its current products. The
early return for an unchanged wiki-only batch no longer skips that cleanup.

A completed document now dispatches the union of the Variants of its
trailing completion run, so a wiki-only dirty replace that follows a full
completion in the same batch no longer drops the structure merge and the
navigation of the full one (RC-700).

The never-read tombstone map and the dead deleted-and-completed skip are
removed.

Pins U1-U3 and B1-B11 (rc672_u4b_design_20261212.md r1).

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
```

## Scope

`internal/ingestion/knowledge_compile/consumer.go`, `writer.go`, and test files of the same package
(`structure_merge_test.go`, `rc649_exit_test.go`, the two new files; a shared test double elsewhere in the package
only if a pin needs it, named in the report). A needed change anywhere else is a design change: stop and report it.

## Report shape

- the commit id;
- the base result of each pin from step 4 (failure line for RED and NEW, PASS for GUARD);
- the `ok` lines from steps 7, 8 and 11, verbatim;
- the mutant table (`rc672u4b-evidence/mutants.tsv`), with first-run result per mutant and any rerun;
- "Impact checked" from step 2;
- STOPs per step and what fixed each;
- "Brief challenges": what you found wrong or weak in this brief, or "none".

Never push or merge.

## Lead dry run

`CHECK_NAMES=0 EV=.../rc672u4b-evidence/lead_dry bash $S/u4b_gate.sh qdrant` on the base (`3d9366de73`): exit 0,
all 14 `TestRC644*` pins `--- PASS` on qdrant-go, 0 SKIP, `ok ragflow/internal/ingestion/knowledge_compile 5.369s`
(log `rc672u4b-evidence/lead_dry/qdrant.log.kc`). The U4b pin names did not exist yet; the name check was off.
