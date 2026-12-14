# RC-650 R713 + R714 implementer brief (lead, 2026-12-14): pins for the unbound dirty loop and the corrective event

The work writes the pins of `audits/rc650_r713_r714_cells_20261214.md`. **The cell table is the specification. This
brief adds the hard facts, the harness recipes and the commands.** These are pins only: no production file changes.
The gate refuses any file outside its allowlist.

The work runs under the scripted-steps workflow. Run the fixed command list in order. Each gate command prints `ok`
lines or one `STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then open only
the log it names.

**A red cell on HEAD is a finding, not a test to bend.** If a cell other than a control fails on HEAD for a reason in
production code (an engine error on a missing collection, a refused filter, an unacked batch), stop. Report it as
`EMPTY-BATCH-FAILS` with the failing line and the log path, and do not change production code or weaken the assertion.

**Challenge the brief.** Say so under "Brief challenges" in two cases: a hard fact below does not match the code, or a
prescribed assertion would still let a plausible wrong implementation pass. Fix it if the fix stays inside the
allowlist; otherwise stop and report it. An empty section is a valid answer.

**Code lookup rules.**
- CodeGraph first: `codegraph explore/node/callers/impact`, run in the worktree, which is indexed.
- Serena `find_referencing_symbols` for callbacks and method values. Do not activate Serena in the main checkout.
- Grep and Read for literals.

## Hard facts (verified by the lead this session at `359d621123`)

- **Worktree.** `/home/jo/rf/ragflow_go-r713`, branch `rc650/r713`, at `359d621123`, CodeGraph-indexed. It is not
  bind-mounted anywhere. The work ends at one commit on `rc650/r713`. The lead merges.
- **Base dry run.** `CHECK_NAMES=0` `unit` and `qdrant` on the base were all `ok`, with S8 PASS. The qdrant runs show
  2 SKIP (`tq`) and 13 SKIP (`kq`): the MySQL-tier tests, `rc649_p0`'s three among them. This runner has no MySQL, so
  the R714 harness takes only `rc649_p0`'s nav and engine wiring and keeps every database on sqlite. A skipped R714
  cell stops the gate.
- **Producer path** (`internal/ingestion/task/wiki_dirty_fork.go`):
  - `compileDirtyWikiDocument` (`knowledge_compiler_wiring.go:209`) sends a fork-profile dataset's document to
    `compileDirtyForkWikiDocument` (`wiki_dirty_fork.go:171`).
  - The lease pre-check comes first. `readForkDirtyInputs` (`:104`) reads the binding (`forkprofile.ReadCompileBinding`),
    the dataset and `loadForkSourceChunks` on `kcWiringDeps.SourceEngine`.
  - The exit at `:181` (moved, status "0", no wiki template, no source) calls `writeForkDirtyWindow(nil)` (`:230`).
    Under the lease, that function re-reads and compares the digest, then calls
    `replaceDirtyWikiProducts(..., fullReplace=true)` (`knowledge_compiler_wiring.go:448`).
  - The replace runs on `kcWiringDeps.Engine`, which `InitKnowledgeCompilerDeps` sets to `engine.CompileStore(eng)`
    (`:89`). It publishes `PublishCompleted ["wiki"]` (`:484`) only when the dirty row is current: same revision,
    `running`, same owner (`:466`).
- **Unbound** = the profile's `ParserConfig` has no `compilation_template_group_id(s)` and there is no
  `fork_document_config` row: `ReadCompileBindings` (`forkprofile`) returns zero template ids, not an error.
- **x6q harness** (`task/rc650_x6_qdrant_integration_test.go:60-135`, `x6qSetup`):
  - It always creates the compile collection (`env.store(kb)`, or `plantC` when rows are given).
  - It always writes a profile with group `x6q-group`.
  - It plants three source rows `x6q-s1..3` in the tenant collection, and the document `x6q-doc` with status "1".
  - It installs the fake lock and the publisher `dirtyWikiReconcilePublisher` (`pub.calls`).
  - `f.switchOff(t, id)` and `f.tenantRows()` exist.

  Add the options R713 needs (no compile collection, no group, document status "0") **without changing what
  `TestRC650X6P1q` and `TestRC650X6P2q` set up**. Both stay cited in the gate.
- **x1b env helpers** (`task/rc650_x1b_qdrant_integration_test.go`, shared by x6q): `env.compile(kb)` names the compile
  collection, `env.payload(collection, id)` returns nil when the collection or point is absent, and `env.raw(method,
  path, body)` is raw HTTP. "Collection absent" is `env.raw(GET, "/collections/"+env.compile(kb))` answering 404,
  checked before and after the action.
- **Dirty worker** (`knowledge_compile/wiki_dirty.go:241-280`, `processWikiDirty`): nil from the compiler deletes the
  claimed row (`:263-266`). An error sets `pending`, `run_after = now + wikiDirtyDebounce`, clears the claim and
  stores `error_msg` (`:267-279`). The unit fixtures in `wiki_dirty_test.go` (sqlite, `claimWikiDirty`,
  `wikiDirtyCompilerState`) are the model for R713.U1/U2.
- **Consumer** (`knowledge_compile`):
  - `WithStorage(eng, db)` (`service.go:86`) sets the reader, the writer (with `file.NewFileCommitService()`), the
    contribution store, `db` and `docEngine` on `eng`. Use it with the view and **no** `WithReader`, `WithWriter` or
    `withWikiContributionStore` override in 2.3. 2.4 overrides the reader only.
  - `WithDeduperFactory(func(context.Context, string) (Deduper, error) { return NewNoopDeduper(), nil })`.
  - `newSQLTestScheduler(t)` and `assertSQLQueueCounts(t, s, kb, 0, 0)` are in `scheduler_sql_test.go:15`/`:33`.
    `processClaim` acks or fails the claim. S8 (`rc653_u5_qdrant_integration_test.go:28-102`) is the
    publish-claim-process model.
  - Status read: `c.documentStatuses` on `db` (`consumer.go:796-813`). The document DB needs `entity.Document`,
    `entity.PipelineOperationLog` and `entity.IngestionTaskLog`, as S8 migrates them.
  - Real nav: `t.Cleanup(engine.InstallForIntegration(router))` and `nav.SetNavService(nlp.NewNavService(nil))`, as
    `rc649_p0_integration_test.go:83-86` does. The nav service reaches the store through
    `engine.CompileStore(engine.Get())` (`service/nlp/datasetnav.go:162-171`).
  - `rc644Setup` (`rc644_qdrant_integration_test.go:48`) creates the collection and has no fork profile. Write the
    R714 setup in the new file, modelled on it. The router comes from `engine.NewQdrantEngineForIntegration(endpoint,
    func() *gorm.DB { return db })`, and the fork profile row is `entity.ForkDatasetProfile{KbID, Profile:
    entity.ForkProfileV1, ParserConfig: entity.JSONMap{}}`, written in the db the router reads.
  - Decoy: plant the document's source row in the tenant collection `ragflow_<tenant>` with raw HTTP, as x1b's
    `plantS` does (`knowledge_compile/rc650_x1b_qdrant_integration_test.go:197`). Then assert it is byte-equal after.
- **Corrective event:** `PublishEnabled` / `PublishDisabled` with nil variants are enqueued (`event.go:137-152`).
  `PublishDeleted` drops nil variants (`:129`), so R714.C5 publishes `["wiki"]`. In the tests, publish with
  `sched.Publish(ctx, tenant, kb, doc, string(EventType…), variants, nil)`.
- **No insert ⇔ collection absent:** `ChunkStore.InsertChunks` (`engine/qdrant/chunkstore.go:373-383`) creates the
  collection on a vector write and fails `ErrStoreMissing` on a vectorless one.
- Integration pins read `U7IT_QDRANT_URL` and `U7IT_RUN`, which the gate sets. They skip when both are unset. Tenant
  and collection names must carry `u7it<run>`. Never use `localhost:6333`: that is production's Qdrant.

## Cells and test names

Every cell is one test `TestRC650<cell>_<Words>` (subtests allowed). R713.K and R714.K are tests that **pass when the
router shape fails**: they assert the error (R713.K) or the unacked claim (R714.K). The failure text or state must
show the bounded engine's refusal, not a setup error.

| Cell | File |
|---|---|
| R713P1-P6, R713K | `internal/ingestion/task/rc650_r713_qdrant_integration_test.go` (`//go:build integration`) |
| R713U1, R713U2 | `internal/ingestion/knowledge_compile/rc650_r713_test.go` (unit) |
| R714C1-C5, R714K, R714S1-S4 | `internal/ingestion/knowledge_compile/rc650_r714_qdrant_integration_test.go` (`//go:build integration`) |

Assertions per cell are in the cell table, §2.1-2.4. In addition:
- P1-P6 assert `pub.calls == 1`.
- R713K and R714K assert the refusal suffix `fork datasets are retrieved through POST /api/v1/retrieval`
  (`engine/qdrant/docengine.go:352`) in the returned error; any other error fails them. R714K calls `processBatch`
  directly for the error and has a second subtest through `Claim`/`processClaim` that asserts no acknowledgement.
- R713P6's group holds one template of a non-wiki kind (e.g. `Kind: "graph"`), so the binding resolves but
  `wikiTemplateIDs` filters it out.
- P4/P5 also assert the three compiled rows are gone, by id, through `env.payload`.
- C1-C5 and S1/S2 assert the queue counts `(0, 0)` after `processClaim`.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-r713`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc650r713-evidence`, `G="bash $S/r713_gate.sh"`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT 359d621123` | no `DONE` line |
| 2 | Write the three test files. Then `$G go`, `$G unit`, `$G qdrant tq`, `$G qdrant kq` | a STOP in a cell other than a control, for a production reason: report `EMPTY-BATCH-FAILS` and stop. A STOP from the test code: fix it (three cycles at most), then stop |
| 3 | Commit, staged by name: "test(rc650): R713 + R714 pins: the unbound dirty loop ends and the corrective event is acked on a fork dataset". Trailers below | the worktree is not clean after the commit |
| 4 | Write the mutants (table below; `git -C $WT diff > $EV/mutants/<id>.patch; git -C $WT checkout -- .`). `$G mutants` | SURVIVED or PARTIAL: strengthen the pin, amend, rerun 2-4 |
| 5 | Report | none |

Never edit the gate script. Never `git add -A`. Do not stage `.codegraph/` or `.serena/`.

## Mutants (ids are the gate's `MUT_CELLS`; each must make every listed cell fail)

| Id | Change | Cells |
|---|---|---|
| `kd-no-delete` | `processWikiDirty`: drop the row delete on nil | R713U1 |
| `kd-error-deletes` | `processWikiDirty`: on error, delete the row instead of re-pending it | R713U2 |
| `tq-view-is-router` | `InitKnowledgeCompilerDeps`: `kcWiringDeps.Engine = eng` (no view) | R713P1-P6 |
| `tq-onstore-false` | `engine/compile_store.go` `onStore` returns false | R713P1-P6 |
| `tq-no-publish` | `replaceDirtyWikiProducts`: return nil instead of the `PublishCompleted` call | R713P1 R713P4 |
| `kq-onstore-false` | the same `onStore` change, run in the `kq` tier | R714C1-C5 R714S1-S4 |
| `kq-status-ignored` | `processBatch`: the status-read branch never taken (`if statuses != nil && isStatusRead(...)` → `if false && ...`), so the event type decides | R714S3 R714S4 |

## Report

- The gate's `ok` lines of steps 2 and 4, verbatim, and the mutants table.
- Per control (R713K, R714K): the error text or the queue state that it asserts.
- Brief challenges.
- Trailers on the commit:
  `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` and the session line the lead gives.
