# U14-V lead record (2026-12-10, read-only, wp17 `fde54cfcd`)

Handover 10b, "Next" item 1. The diff check of the doc hunks by section is in `verify_diff_{a,b,c,d}_fde54cfcd.md`
(brief `brief_u14v_diffcheck.md`). This file holds the lead's own parts.

## 1. The six SUSPECTED engine-delete sites against L23/L24's engine-delete rule

L23/L24 rule: every path that removes a fork-profile document's engine rows does so under a `forkrun.Guard`
and propagates a failure. A fork-profile dataset's engine calls reach the bounded qdrant engine through
`forkQdrantRouter.DeleteChunks` (`internal/engine/fork_qdrant_router.go:186-195`). That engine's
`parseChunkCondition` (`internal/engine/qdrant/docengine.go:179-264`) accepts only `kb_id` (equal to the dataset),
`doc_id`, `id` and `available_int` (with `doc_id`); any other key is `ErrUnsupported` before HTTP (`:229-230`).
The refusal of unknown keys is pinned by representative keys in `TestDeleteChunksRefusesOtherShapesBeforeHTTP`
(`docengine_test.go:205-245`: `knowledge_graph_kwd`, `exists`, `must_not`). The test does not hold these exact filters.

| Site | Filter keys | On a fork-profile dataset | Error returned |
|---|---|---|---|
| `knowledge_compile/writer.go:1150` (`DeleteStructureForDocs`) | `kb_id`, `scope_kwd`, `compile_kwd`, `knowledge_graph_kwd` | not reached: qdrant engine-type gate `datasetStructureSupported` (`:1041`, `:364-376`; the router's `GetType` is the bounded engine's, `fork_qdrant_router.go:366`); refused by key anyway | `:1151` |
| `writer.go:1967` (`DeleteMergedForVariant`, structure/mindmap) | `kb_id`, `scope_kwd`, `knowledge_graph_kwd` | not reached: gate `:1949`; refused by key anyway | `:1968` |
| `writer.go:1979` (`DeleteMergedForVariant`, tree) | `kb_id`, `type_kwd` | refused by key (`type_kwd`) before HTTP | `:1980` |
| `writer.go:2006` (`dropWikiGraph`) | `kb_id`, `compile_kwd` (`wikiGraphDeleteFilter`, `:1708-1717`) | refused by key (`compile_kwd`) before HTTP | `:2007-2009` |
| `task/knowledge_compiler_wiring.go:635` (`clearWikiActiveStates`) | `kb_id`, `type_kwd`, `available_int`, `source_doc_ids` | refused by key before HTTP | `:641-643` |
| `task/pipeline_executor.go:967` (`reconcileDocumentCompiledProducts`) | `id` list + `kb_id` (an accepted shape) | not reached: the only production constructor is `NewPipelineExecutor` (`pipeline_executor.go:279`), called only at `ingestion_service.go:1557`, after `defaultRunDocumentTask` sends a fork-profile dataset to `runForkDocument` and returns a profile read error (`:1520-1526`) | `:977-979` |

**Verdict: no gap.** Five sites are refused by key shape before any delete (two of them are also behind the
engine-type gate). One site has an accepted shape, but fork-profile documents never reach it. Every site returns
its delete error. No fork-profile row is removed outside a guard. No register entry. The L108 "SUSPECTED" line is
resolved by this record (see section 6).

## 2. Cite check, re-baselined at `fde54cfcd`
- Outputs: `cite_check_{scoped,all,leftovers}_fde54cfcd.md` (`python3 -B cite_check.py /home/jo/rf/ragflow_go-wp17
  --tip fde54cfcd [--sections all | --leftovers]`).
- Compared with `*_0e2a67c02.md`, ignoring the doc-line column (U14-F moved doc lines by +1 and +25): **every row is
  identical** in scoped, all and leftovers. The only difference is "file unchanged since the line was written", 287 → 291
  (scoped) and 350 → 354 (all): the four new U14-F cites, all in files unchanged since.
- Step 1 (`git diff --stat 0e2a67c02..fde54cfcd -- . ':!docs'`) is **not empty**: U14-F's five files. The else-branch:
  - The doc cites `docengine.go` and `docengine_test.go` only without lines (L17 `:911`, `:914`, L108 `:5106`).
  - `COVERAGE.md`'s changed `Search` row agrees with L17 `:858-859` and L108's RC-619 entry.
  - L17's "20 mutations caught" counts an earlier pin set; the added tests do not make it false.
  - No other cite names a changed file.
- Every non-SAME row of the baseline has a disposition in `review_u14d_sol_r1_dispositions.md`. The lead checked
  one of them: L108 `existence_probe_test.go:450` is history (doc `:5201-5203`, "HEAD ... is gone").

## 3. The post-review hunks (`1e460aeab`, `c7ad78c3c`, `0e2a67c02`), read at the code

| Hunk | Claim | Verdict | Evidence |
|---|---|---|---|
| L13 (`1e460aeab`) | the sidecar never runs `handle`, builds `TaskHandler` for single steps (`canonical_index.py:926`); vg calls the adapter (`canonical_vg.py:464`); enrich `:1007`; `index()` call `:917` | HOLDS | each line read |
| L24 (`1e460aeab`) | `finalizeStoppingTask` `:1797-1811` | HOLDS | `ingestion_service.go:1797` func, `:1811` closing brace, file 1811 lines |
| L30 (`1e460aeab`) | `--migrate` runs the baseline only on an unversioned database (`runner.go:104-116`; `database.go:759-763`) | HOLDS | read |
| L30 (`1e460aeab`/`0e2a67c02`) | "the lab's fork steps add no `knowledgebase` column (`internal/dao/fork_steps.go:19-31`)" | **FALSE** | `MigrateForkSteps` (`fork_steps.go:19-31`) runs `migrateVisionGeneration`, which adds `knowledgebase.vision_generation` when it is missing (`vision_generation_migration.go:25-31` table list, `:126-128` `ADD COLUMN` for a nil shape). The conclusion holds: no step adds `structure_published`, so on a versioned database it needs a hook step. Fix: the sentence names `structure_published` |
| L30 (`0e2a67c02`) | the hook is `dao.MigrateForkSteps` with `ForkStepsReady` (`internal/dao/fork_steps.go:38`); README documents it; never a numbered ID | HOLDS | `dao/fork_steps.go:19,38`; `internal/migration/fork_steps.go:21,38` wraps it as `migrateForkSteps`/`forkStepsReady`, which `internal/migration/README.md:37-44` names |
| L34 (`1e460aeab`) | the earlier returns: null name `:615-617`, field errors `:618-620`, immutable and name `:624-637`, `not supported yet` `:647-648`, registry `:655-657` | HOLDS (the list leaves out the modifiable check `:609-613` and the empty-string refusal `:642-645`; nothing claims the list is complete) | `document_dataset_update.go:604-658` |
| L38-h (`1e460aeab`) | every server mode but standalone refuses; standalone runs `migration.Migrate` | HOLDS | `cmd/ragflow_server.go:551-567` |
| L6 (`c7ad78c3c`) | `document_metadata.go:878-884`, `:899-905` count a failed read/patch | HOLDS | read |
| L21 (`c7ad78c3c`) | `forkrun/runner.go:535` appends in range order; `runner_test.go:432` the pin | HOLDS | read |
| L29 D4 (`c7ad78c3c`) | `lockAccessibleDatasetForUpdate` `update.go:741-764` | HOLDS | func `:741`, closing brace `:764` |

## 4. The `cite_check.py` patch (`c3ea67f4a`, main checkout)
Read in full against the current script (`:158-250`). Sound:
- the bounds check runs after the error rows, so `size(None)` cannot occur;
- the AMBIG demotion applies only to a by-context pick;
- the blame-base filter (`if not hs`) runs after the NOFILE probe.

Limit, recorded and not a defect: a bare `:N` inherits a path resolved without `top`, so a short context pick there
is caught as OUTOFRANGE, not AMBIG. This is the L24 `stub.go` rows.

## 5. The diff check by section (`verify_diff_{a,b,c,d}_fde54cfcd.md`), adjudicated at the code by the lead

| Range | Rows | Non-HOLDS | Lead disposition |
|---|---|---|---|
| a (L5-L21) | 41 | STALE-CITE L18 `PLAN.md:717` (PLAN edited by `d2a0e03af` after U14-D; the item is `:718`); HISTORY L21 "former fold-order pin is gone" | cite fixed; HISTORY kept |
| b (L24-L30) | 45 | HISTORY L29 `Accessible`; UNVERIFIABLE L29 "55 documents per dataset" (lab DB state) and "same kind as RV-1 (a)2" (judgment) | kept as records. The agent's side note on the L30 preamble (code 102 on the channel path) does not hold: the doc gives the channel path no code, only the apology (`:2266-2267`) |
| c (L34-L57) | 28 | FALSE (partial) L41: `migrateConversationReferences` and `migrateResourceUserIDs` run in `MigrateLegacy` (`database.go:808`, `:811`), not `RunMigrations` (only `migrateColumnWidths`, `migration.go:87`); two HISTORY | fixed |
| d (L58-L108) | 47 | FALSE L108 Q-TT "the tag tests under `Off` are the three of R21": four tag-file tests already ran under it through lab helpers from `20f3a335b` (`Off` count 0 at the tag `43ee1ef65`, 1 at BASE, 1 at tip, each file); STALE-CITE L108 R09 store comment `:2605-2606` → `:2604-2605`; four HISTORY | both fixed; Q-TT now says "the merge put under" and names the four |

Unrelated findings (reported, not fixed):
- the `removeChunkImage` comment (`internal/service/chunk/chunk.go:2711-2712`) ends "The version cleanup uses it to
  drop the objects of the history it is deleting". Its non-test callers are only `UpdateChunk` (`:1752`) and
  `restoreChunkImage` (`:2700`; range d). U14-C territory: a comment-only commit later.
- `vision_sidecar/canonical_index.py:928` comment cites `task_handler.py:1008-1011`; the code is now at `:1090-1093`
  (range b; re-vendor drift, the next re-vendor's cite pass).

## 6. Outcome and the final SHA
- Fix commit (docs-only): wp17 **`001eaf238`**, parent `fde54cfcd`. It holds the L18, L30, L41, L108 R09 and Q-TT
  fixes and replaces L108's "SUSPECTED" line with section 1's verdict.
- Step 1 on it: `git diff --stat fde54cfcd..001eaf238 -- . ':!docs'` is empty.
- Cite check at `001eaf238` (`cite_check_{scoped,all,leftovers}_001eaf238.md`) against `*_fde54cfcd.md`, doc-line
  column ignored: every row is identical. "Unchanged since written" is 291 → 300 (scoped) and 354 → 363 (all); the
  leftover `PLAN.md:717` is now `:718`.
- The lead read the new cites at the code: `database.go:808,811`; `chunk.go:2604-2605`; the four `Off` lines; and
  `docengine.go:230-231`. That last cite was first written as `:229-230`, and a bare `:1967` first inherited
  `docengine.go`. The first re-run caught the second; both were fixed by amending the unpushed commit before the
  final run.
- Review: sol r1 on `001eaf238` (`review_u14v_diff_sol_r1.md`), APPROVE WITH CHANGES, two Low findings. Both were
  verified at the code and fixed in **`ffdf1d59b`** (docs-only):
  - F1: the six-site sentence now gives each site's real stop. `writer.go:1150` and `:1967` stop at the gate (`:1041`,
    `:1949`). The wiring site's caller stops at the refused three-key `Search` (`knowledge_compiler_wiring.go:469-485`).
    Only `writer.go:1979` and `:2006` reach `parseChunkCondition`.
  - F2: Q-TT also names `TestCreateDataset_EnrichmentBuiltins` (`create_test.go:79`). It is merge-added, absent at
    `72032afa8`, at `:74` in the tag, and runs under `Off` through the lab helper.
- Cite check at `ffdf1d59b` against `*_001eaf238.md`: every row is identical, and the leftovers are identical.
  "Unchanged" is 300 → 304 and 363 → 367. Step 1 (`fde54cfcd..ffdf1d59b`, non-docs) is empty.
- Round 2 was not opened: both fixes are wording only, and each was read at the code.
- **Final SHA for U13a: wp17 `ffdf1d59b`.**
- Post-review checks on `ffdf1d59b` (lead, advisor check):
  - The Q-TT "inserted into the three tag tests of R21" holds: `forkmodetest.Off` counts 0 at BASE and at the tag,
    and 1 at the tip, in `doc_state_test.go`, `retrieval_batch_test.go` and `bootstrap/retrieval_test.go`.
  - In F1, the wiring Search (`:469`) and `clearWikiActiveStates` (`:623`) are both in
    `replaceLockedDirtyWikiProducts` (`:455`). The Search runs after only the plan and nil-engine checks.
  - wp17 `.serena/project.yml` md5 is unchanged.
- The two reviewer notes below were **resolved by the lead** (no register entry; neither is a defect against the
  engine-delete rule):
  - **Admin user delete.** The post-commit `{doc_id}` delete for the user's documents in surviving datasets
    (`user_delete.go:567-590`) is pre-existing (BASE `internal/admin/user_delete.go:520`). It runs after the row
    transaction, so the documents' rows and tasks are gone and the guard already purged their fork output in the
    pre-stage (`:163-167`). It is a redundant cleanup on removed documents, and no live run can write there.
  - **Five pre-merge compile sites:**
    - `writer.go:856` is behind the gate (`:704`).
    - `writer.go:1412` is behind the refused `StripMergedSources` Search (`:1327`, enumeration raw row 15).
    - `wiki_contribution.go:188` deletes only its own synthetic state id (BASE `:140`, `:148`).
    - `pipeline_executor.go:292` is behind the single production constructor.
    - `writer.go:1294` (`DeleteDocLevelForDocs`, `{doc_id: list}`, ungated, called from `consumer.go:753`) would be
      served on a fork dataset, but only for `deletedDocIDs`, documents whose rows are already deleted and whose
      output was purged under guard.
    - Whether `processBatch` reaches `:753` for a fork dataset was not traced: UNVERIFIED, and harmless either way.
- Reviewer notes as reported (kept for the record):
  - Five knowledge-compile delete sites from before the merge send accepted shapes: `writer.go:856`, `:1294`,
    `:1412`, `wiki_contribution.go:188` and `pipeline_executor.go:292`. Their reach for fork-profile datasets is
    SUSPECTED unreachable, because a fork dataset has no compile queue entry; this was not traced end to end. The
    `pipeline_executor.go` one sits behind the same fork branch as `:967`.
  - Codex: admin user delete (`admin/service.go:328` → `user_delete.go:587`) may send a second engine delete for a
    document in a surviving fork-profile dataset, after the guard is released. It predates the merge, and it needs a
    register check.
- `build --go` was not re-run: no code changed since `3f93dc0a1`, where it was green (handover 10b).
- Checked, not a finding: the comment at `cmd/ragflow_server.go:554-557` names "the enrichment verdicts" as a lab
  step. That step lives in the migration package's wrapper (`internal/migration/fork_steps.go:21-33`,
  `forkrun.MigrateLegacyEnrichmentVerdicts`), not in `dao.MigrateForkSteps`.
