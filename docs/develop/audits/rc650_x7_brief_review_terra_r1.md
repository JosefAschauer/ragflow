# RC-650 X7 implementer brief review, Terra r1 (2026-12-13)

- Reviewer: codex gpt-6.1-terra (profile: default), reasoning effort high, read-only sandbox; findings verified
  and extended by the codex-code-reviewer agent (Claude) against the code.
- Scope: `docs/develop/audits/rc650_x7_implementer_brief.md` (L1-L7, hard facts, mutant table),
  `rc650_x7_cell_table.md` only where L1-L7 or the facts touch it, `scripted_steps_20261212/x7_gate.sh`,
  `rc650x7_anchors.txt`. Narrow questions Q1-Q4 only.
- Base: worktree `/home/jo/rf/ragflow_go-rc650x7`, branch `rc650/x7` at `2e9478af6f` (docs at spike `1d156d5570`).
- Codex raw output: `/tmp/claude-1000/s/789203909863/scratchpad/codex_x7_r1.out` (session 01a27168-d605-7943-9e34-c4d2a2f382eb).
- Both trees unchanged after the run (`git status --short`); `.serena/project.yml` md5 unchanged in both.

## Impact checked

`codegraph callers` (CLI, in the worktree; CodeGraph initialised), run by Codex and repeated by the agent:

| Symbol | Production callers | Test callers |
|---|---|---|
| `clearParseResults` (`document_parse.go:441`) | `StartParseDocuments` `:181`, `clearDocumentParseResults` `:396` | R8b, R1, R2, N1b, `rc649_cleanup_test.go:276` `clear` |
| `deleteDocEngineData` (`document_crud.go:629`) | `deleteDocumentFull`, `RemoveDocumentKeepFile` | R7, F1d |
| `updateDocumentChunkAvailability` (`wiki_refresh.go:41`) | `BatchUpdateDocumentStatus`, `updateDocumentStatusOnly`, `revertStatusToggle` | `TestUpdateDocumentChunkAvailabilityTogglesFinalProducts` |
| `documentKnowledgeCompileTypes` (`knowledge_compile_status.go:67`) | `clearParseResults`, `deleteDocumentFull`, `RemoveDocumentKeepFile`, `publishKnowledgeCompileStatusChange` | both `TestDocumentKnowledgeCompileTypes*` |
| `engineVision` (`forkrun/purge.go:71`) | `SetVisionDocAvailability`, `visionLifecycle`, `DeleteDatasetLegacyVision`, `DropDatasetVisionCollections` | `TestEngineVisionFollowsForkMode` |
| `forkrun.SetVisionDocAvailability` (`purge.go:347`) | the three toggle callers above | 3 forkrun tests |
| `forkPatchEffects.Reset` (`fork_document_update.go:396`) | `DocumentEffects.Reset` dispatch (`forksettings/document.go:344`, `:402`) | `TestForkResetStopsWithALostLease`, `TestForkResetWithoutItsCheckChangesNothing` |
| `UpdateForkDocument` (Reset's only entry) | handler `UpdateDatasetDocument` (`handler/document.go:1825`, via an interface; handler tests use `fakeDocumentService`) | `forkPatch` helper, 3 integration tests (all `forkPatchFixture`, nil `docEngine`) |

Type-assertion sweep (literal grep for `.(interface{`, named optional interfaces, type switches) over
`service/document`, `ingestion/forkrun`, `engine`, `engine/qdrant`: on handles only `document_dataset_update.go:1036`
(`indexedChunkProbe`), `forkrun/purge.go:75` (`VisionStore`), `:200` (`ownerDetacher`, on `p.Engine`),
`forkrun/visualgraph.go:171` (`visualGraphWiper`, on `in.Engine`), `engine/compile_store.go:20`, `engine/walk.go:58`
(`types.RowWalker`), `engine/group.go:33` (`ChunkGrouper`), `engine/fork_qdrant_router.go:470` (`datasetFeatureGate`).
Router methods outside `DocEngine`: exactly the six of L1 (method-set diff of `forkQdrantRouter` against the
`DocEngine` interface).

## Findings

### F1
- UNIT: Q2
- VERDICT: MAJOR
- REASON: Mutant `si-sweep-source-only` ("S without the compile store", cells P73, P74) is equivalent on the prescribed
  fixtures. C6 makes S2 loop both stores; on a successful B2, S2 removes the compile rows S skipped, and
  `doc_deleted` is published from the callers' snapshot either way. P73/P74 assert end state only (no recording
  wrapper), so the mutant SURVIVES and step 10 burns its three cycles. The unit cell P74p does kill it: with S
  router-only, S succeeds, S2's failing compile sweep comes after the publish, and P74p asserts no `doc_deleted`.
- EVIDENCE: `document_crud.go:637-646` (S, B2, S2), `:651-658` (publish after S2 on every path where S succeeded);
  table C6 ("S and S2 each loop the stores"), P7.3/P7.4 asserted outcomes, P7.4p; brief mutant row
  `si-sweep-source-only | S without the compile store | P73, P74`; gate `MUT_CELLS[si-sweep-source-only]`.
- SCOPE: brief mutant table and gate `MUT_CELLS` (re-list it as `su-sweep-source-only` with P74p, or define it as
  the store set `[docEngine]` for both S and S2); optionally a B2-fault leg in P73.
- VERIFIED (agent; Codex reported Q2 clean).

### F2
- UNIT: Q3 (a test whose contract X7 breaks while it stays green)
- VERDICT: MAJOR (regression, introduced by K5/L6; table design, round cap reached: operator decision)
- REASON: `Purge` in `Reset` can refuse: a held visual-graph fence makes `EnginePurger` fail with
  `ErrLeaseUnavailable`, and the PATCH answers 102 with "nothing written".
  `TestForkPatchConfigResetRefusedOnceThenRetryEndsReset` pins this. K5 puts helper A (variant read, `doc_deleted`,
  compiled and generated deletes) **before** `Purge`. So on any real compile store, a refused PATCH has already
  retracted the document and deleted its compiled products, while its sources, config and counters stay. If the
  user does not retry, nothing restores them. The test stays green only because its `docEngine` is nil (the gate is
  skipped). `clearParseResults` (C7) runs its compiled passes after `Purge`, so it has no such gap. Also the brief's
  basis ("recheckWritten ... its refusal promises nothing was purged") does not cover `Purge`'s own refusal, and
  `RESET-COMPILED-PASS-FAILED` covers it only generically ("steps that ran before the failure stand"), not as a
  user-facing refusal of a still-parsed document.
- EVIDENCE: `fork_rc120_test.go:24-45` (refused PATCH: 102 with `ErrLeaseUnavailable`, row/document/task untouched);
  `document_test.go:5987-6022` (`useHeldVGFence`: "a purge fails with ErrLeaseUnavailable before it changes
  anything"); `fork_document_update.go:405-407`; table K5 order; brief L6; `document_parse.go:491` vs `:521-535`.
- SCOPE: table K5 / brief L6 and P75o's sequence (for example `recheckWritten`, bump 1, `Purge`, helper A, bump 2,
  final, `resetForkDocument`, which matches C7), or record it as an accepted gap with a pin of the refused-PATCH
  state on a real compile store.
- VERIFIED (agent).

### F3
- UNIT: Q1
- VERDICT: MINOR
- REASON: The real view is not "no optional interface". `compileStoreView` implements `RefuseDatasetFeature`
  (`datasetFeatureGate`), so L1/P715k's "`recView` satisfies none" is not parity with the view, and the table fact
  (and the code comment at `compile_store.go:29`) is wrong. No caller of `engine.RefuseDatasetFeature` is on the four
  entries (none in `service/document`), so X7 behaviour is unaffected. `types.RowWalker` (`walk.go:58`) is likewise
  absent from the hard-facts list but unreached: the `VisitChunkGroups` fallback calls `Search` directly
  (`group.go:56`), and the router has no `Walk`. Apart from this, the list is closed (see Verified clean).
- EVIDENCE: `engine/compile_store.go:104-114`, `:29`; `engine/fork_qdrant_router.go:462-474`; caller grep of
  `RefuseDatasetFeature` (`service/nlp`, `service/chat_pipeline.go`, `wikisearch`, `datasetartifact`, `agent`,
  `handler`; none in `service/document`).
- SCOPE: brief (L1/P715k: `recView` satisfies an interface iff the view does, or state the one exception).
- VERIFIED (agent; Codex noted it under "clean").

### F4
- UNIT: Q2
- VERDICT: MINOR
- REASON: P72u's prescribed outcome ("the router fake records the images `Search`") needs a storage backend.
  `deleteDocumentChunkImages` returns before its `Search` when `storage.GetStorageFactory().GetStorage()` is nil, and
  the unit fixtures do not set one (only a few tests call `factory.SetStorage`). Without that precondition the
  correct code fails P72u, and `su-images-on-compile` cannot be told apart. The step-4 RED and green runs would show
  it, at the cost of a cycle.
- EVIDENCE: `document_parse.go:1049-1052`; `storage/storage_factory.go:40-45` (zero `Factory`);
  `document_parser_selection_test.go:445-448` (the swap pattern).
- SCOPE: brief (P72u harness precondition: swap the storage factory, a package global, so no `t.Parallel()`).
- VERIFIED (agent).

### F5
- UNIT: Q2
- VERDICT: MINOR
- REASON: `si-compiled-delete-on-source` is killable only if the mutation sits in `deleteDocumentCompiledChunks`
  (shared by helper A and the final step). If it is placed only at helper A's call, the final compiled delete
  (`compileExists` true) removes P71's visible `tree` row and the generated delete removes the hidden rows, so it
  survives.
- EVIDENCE: `wiki_refresh.go:248-250`, `:254-266`; table C7 (final compiled delete on the view).
- SCOPE: brief mutant table (name the site: `deleteDocumentCompiledChunks` passes `s.docEngine`).
- VERIFIED (agent).

### F6
- UNIT: Q4
- VERDICT: MINOR
- REASON: The `mutants` step has no control. A cell failing for an unrelated reason counts as a kill. For example,
  if qdrant-go or the MySQL runner fails mid-run after step 7, every later `si` mutant whose pins `t.Fatal` on the
  connection error is reported KILLED. The step never re-runs the unmutated cells and never checks the failure line.
- EVIDENCE: `x7_gate.sh:197-213` (verdict from `--- FAIL: TestRC650...` lines only).
- SCOPE: gate (for example re-run each tier's listed cells on the clean HEAD after the loop and require PASS).
- VERIFIED (agent).

### F7
- UNIT: Q4
- VERDICT: MINOR
- REASON: The KEEP check counts the literal anywhere in `document_parse.go`, comments included, and that is the only
  guard on the `:1143` `SetVisionDocAvailability` site (L3). The cited `TestDocumentStatusToggleMirrorsToVisionPoints`
  cannot kill a swap to `s.compileStore()`, because unit handles are identical. A swapped call plus a commented copy
  passes, and on the router the vision toggle then fails open (the view has no `VisionStore`).
- EVIDENCE: `x7_gate.sh:49-52`, `:169-172`; `forkrun/purge.go:71-78`; brief L3, K6 ("existing unit tests never get
  differing handles"). Both literals count exactly 1 on base (agent grep); the dry run exited at "touched none"
  before the KEEP check, so it never ran there.
- SCOPE: gate (match outside comments, for example `grep -v '^\s*//'`) or brief (a unit cell with a swapped compile
  fake lacking `VisionStore`).
- VERIFIED (Codex; extended by agent).

### F8
- UNIT: Q4
- VERDICT: MINOR
- REASON: The TSV check enforces location only (rows outside `service/document/`). L7's "unchanged" list and its
  "any other row change: stop" are not gated, and the inventory pin checks presence and the `view-injection` rule,
  not the class labels. So a re-classed `service/document/` row (for example `imageDocumentID::Search` `source` →
  `both`) passes `go` and X1P2.
- EVIDENCE: `x7_gate.sh:167-168`; `engine/compile_sites_test.go:41`, `:321-330`.
- SCOPE: gate (diff the final rows against L7's literal list).
- VERIFIED (agent).

### F9
- UNIT: Q4
- VERDICT: MINOR (Codex graded MAJOR; regraded: it changes no gate verdict)
- REASON: The EXIT-trap sweep ignores failures. `qcurl` has no `--fail`, DELETE responses are discarded, and the
  trap exits with the saved status, so a failed list or delete leaves this run's lab collections behind and nothing
  is reported. This is hygiene only: no prescribed condition passes because of it.
- EVIDENCE: `x7_gate.sh:107`, `:109-120`.
- SCOPE: gate.
- VERIFIED (Codex and agent).

## Verified clean

- Q1: on the four entries, the assertions on `s.docEngine` or values derived from it are exactly those the brief
  lists: `checkRename`'s probe, `engineVision` via the three `SetVisionDocAvailability` calls,
  `VisitChunkGroups`' `ChunkGrouper` (fallback is `Search`, not `WalkRows`), and `CompileStore`'s switch. The purge
  asserts only on its own engine. The router has exactly six optional methods. `GetType`/`engine.Type` are
  `DocEngine` methods, not assertions. Only `engineVision` fails open, and L1 forwards `VisionStore`.
- Q2: `su-no-compile-gate`, `su-source-delete-on-compile` and `su-images-on-compile` (given F4) fail P72u through
  the erroring compile fake. `si-create-compile-store` is observable, because compile collections are separate
  (`chunks_<base>_<kb>`, `qdrant/chunkstore.go:18-40`). `si-variants-on-source` (fork store emptied by `Purge`, no
  event), `si-reset-no-helper` (no event), `si-generated-on-router` (router call recorded, `nav_doc` leaf not a
  compiled row) and `su-s2-source-only` are killable. `su-sameengine-plain-eq` panics on an interface `==` of a
  non-comparable dynamic type, and Go prints the FAIL line. `en-purger-on-view` is caught: X1P2 scans
  `ingestion/forkrun` (TSV rows 25-28) and a new `Purgers::engine.CompileStore` key is unclassified.
- Q3: no existing test breaks. The reset tests run on a nil `docEngine` or on `metadataDocEngine`/`startingMetaEngine`
  (`ChunkStoreExists` false via `fakeChatDocEngine`, `document_test.go:212`, `:409`). `wiki_document_dirty` is
  migrated (`document_test.go:617`). The 3 skipped fork-PATCH integration tests also use `forkPatchFixture`.
  `TestForkPatchRenameOnQdrant`'s PATCH plans no reset (a `chunk_token_num` change is not a config reset,
  `forksettings/document.go:556`, `:585-587`). `TestForkResetStopsWithALostLease` holds under L5:
  `BumpWikiDocumentDirtyRevision` returns the GORM error of a cancelled context unwrapped (`wiki_dirty.go:177`), and
  `%w` keeps `errors.Is`.
- Q4: cited pins need a top-level `--- PASS: <name> (` (their skips are top-level, `rc649_cleanup_qdrant_integration_test.go:86`, `:166`,
  `rc649_delete_fence_integration_test.go:47`). The X7 SKIP grep is unanchored, so it catches subtests. KILLED needs
  every listed cell's top-level FAIL; a build error is INVALID; a partial is PARTIAL. The sweep patterns cover
  `ragflow_u7it<run>*`, `chunks_ragflow_u7it<run>*`, vision `ragflow_u7it<run>_<kb>_vision`, doc-meta via
  `*_u7it<run>*`, and `ragflow_conformance_<id>*`. `-run` regexes pass through `"$@"` to `build.sh` intact
  (`go-lab-test.sh:39`). Unverified: the dry run never exercised `mutants` or `it_run -run <regex>`.

## Verdict

**ACCEPT-WITH-EDITS.** F1 (re-list the mutant on P74p) and F4/F5 (precondition and mutant site) are brief edits.
F2 is a K5 ordering regression in the closed table and needs an operator decision: re-order `Reset` to put helper A
after `Purge`, or accept and pin it. F6-F9 are gate hardening.
