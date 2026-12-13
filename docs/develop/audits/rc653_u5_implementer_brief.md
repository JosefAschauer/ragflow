# RC-649 U5 / RC-653 implementer brief (lead, 2026-12-13, session 13b): status events reconcile to `document.status`

U5 builds `rc649_fix_design_20261211.md` §2.5 (r3) **as amended by** `rc649_u5_delta_20261213.md` (reviewed, F1-F3
folded). Read the delta first, then §2.5. Where they differ, the delta wins: its §2 replaces §2.5's mechanism items
1-4, its §3 replaces the pins it names, S11 and the `VARIANTS-UNRESOLVED` guard are dropped. Where this brief
prescribes a code shape, the brief wins over both. The work runs under the scripted-steps workflow
(`project_scripted_steps_trial.md`, adopted 2026-12-12): run the fixed command list below in order. Each gate command
prints `ok` lines or one `STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then
open only the log it names.

**Challenge the brief.** Earlier review findings came from wrong or weak facts in the lead's brief that were carried
out literally. If a hard fact below does not match the code, or a prescribed assertion would still let a plausible
wrong implementation pass, say so under "Brief challenges". Fix it if the fix stays inside SCOPE; otherwise stop and
report it. An empty "Brief challenges" section is a valid answer.

## Hard facts (verified by the lead this session at `75a9a9654e`)

- **Worktree** `/home/jo/rf/ragflow_go-rc649`, branch `rc649/u5`, at spike `75a9a9654e`. The lead ran `wt_setup.sh`
  with `rc649u5_anchors.txt`: clean, codegraph synced, anchors 29/29. Every line number below holds at that commit.
- **Repository rules** (`.claude/CLAUDE.md`, `AGENTS.md` digest): never raw `go test`/`go build`; the gate calls
  `wp17run.sh`, which calls `build.sh`. CodeGraph first for symbols and callers (`codegraph callers|impact`), Serena
  `find_referencing_symbols` for method values. GORM: bind every value (`Where("id IN ?", ids)`), never
  `Take/First(&x, id)`; check a new query form with a `Session(&gorm.Session{DryRun: true})` probe. Never stage
  `.codegraph/` or `.serena/`. Never push or merge. No `t.Parallel()` in any pin that swaps a package global.
- **Gate** `$S/u5_gate.sh` (`S` below). Subcommands `go`, `qdrant`, `mutants`. Evidence:
  `/home/jo/rf/ragflow-go-lab/build-wp17/rc649u5-evidence/`, mutant patches in `.../mutants/`.
  - `go`: gofmt on touched files, the unit tier of **both** `internal/ingestion/knowledge_compile` and
    `internal/service/document`, then the kc pins and the ds pins with `-v`. The verdict reads only the named
    package's block of each log (`<log>.blk`).
  - **Pin names are anchored by the gate:** every pin is a test function `TestRC653S<id>_<Words>` (e.g.
    `TestRC653S1_EnabledWinnerReadsDisabled`, `TestRC653S10c_EngineFailsAfterCommit`); cells may be `t.Run`
    subtests. kc ids: S1-S7, S9, S10b, S12, S13, S14. ds ids: S10, S10c, S10d, S10e, S10f, S10g. Qdrant id: S8.
  - `qdrant`: the knowledge_compile package with tag `integration` on the lab's `qdrant-go` through its private
    address on `ragflow-go-lab_qdrant-go-private` (never `localhost:6333`: that is production's Qdrant). It sets
    `U7IT_QDRANT_URL` and a fresh `U7IT_RUN`; `rc644Setup` (`rc644_qdrant_integration_test.go:50`) skips without
    them, and the gate counts a SKIP as missing. It sweeps its own leftover collections at exit.
  - Lead dry run on base, `CHECK_NAMES=0 u5_gate.sh go`: `ok step=unit-knowledge_compile`, `ok step=unit-document`.
- **Consumer facts.**
  - Classification: `consumer.go:723-778` (`docState`, the per-entry loop, then `for docID, st := range byDoc` at
    `:758`). `doc_disabled` → `disabled` (`:762`); `doc_completed`/`doc_enabled` → `completed` with the trailing-run
    union of variants, plus `replaced` when `sawDeleted` (`:772`) and `navRetracted` when `sawDeleted||sawDisabled`.
  - `c.db *gorm.DB` (`:86`) is set only by `WithStorage(eng, db)` (`service.go:86-95`). A test that needs `c.db` and
    its own reader/writer passes `WithStorage(&fakeEngine{engineType: "infinity"}, db)` **first**, then
    `WithReader`/`WithWriter`/`withWikiContributionStore` (the pattern of `rc649_exit_test.go:145-148`).
  - The package already imports `gorm.io/gorm` (`consumer.go:39`), not `ragflow/internal/entity`.
  - `document.status` is `*string`, `size:1`, `default:'1'`, nullable (`internal/entity/document.go:49`).
  - Readers of `completed[].Variants` (delta §1 row 2): `prepareWikiContributionDiff` (`wiki_contribution.go:374`:
    a non-empty list without `wiki` drops the wiki contribution), `wikiOnly` (`consumer.go:815-825`, exact
    `["wiki"]` only), `productsForVariants` (`:1681`, empty = all), `completedDocsWithoutNavInput` (exact `["wiki"]`
    only). Nil variants = all products at every site.
  - Unit-tier wiki doubles: `rc672WikiPageReader` / `rc672WikiPageWriter` (`rc672_u4b_test.go:228-253`) wrap
    `fakeReader` / `fakeWriter` so a batch with affected Wiki keys runs to completion; `memoryWikiContributionStore`
    and `buildWikiDocumentContribution` seed the stored contribution (`rc672_u4b_test.go:280-286` shows the seed).
    Plain `fakeReader` fails such a batch with "reader does not support Wiki contribution loading".
- **Publisher facts.**
  - `revertStatusToggle`: `document_dataset_update.go:215-255`; call sites `:134` (nil engine, ChunkNum > 0),
    `:144`, `:165`, `document_parse.go:1138`, `:1145`. `statusRevertTimeout` is a `const` at `:202`.
  - `publishKnowledgeCompileStatusChange`: `knowledge_compile_status.go:37-58`: lookup, `len(variants) == 0 →
    return`, then `PublishDisabled`/`PublishEnabled`. Success paths: `document_dataset_update.go:177`,
    `document_parse.go:1152`. `PublishEnabled`/`PublishDisabled` accept nil variants (`event.go:137-155`); only
    `PublishDeleted` drops them.
  - `updateDocumentStatusOnly` (`document_parse.go:1121-1155`) has no nil-engine revert: with `s.docEngine == nil` it
    publishes on success through the combined helper, which returns early on a nil engine (no variants).
  - The production scheduler constructor `newScheduler` is unexported (`scheduler.go:214`), so a
    `service/document` test cannot build the SQL scheduler. The ds pins use a **publisher double** installed with
    `knowledge_compile.SetScheduler` (restore the previous `knowledge_compile.DefaultPublisher()` in `t.Cleanup`):
    it embeds `*knowledge_compile.FakeScheduler` (exported, `scheduler.go:960`), counts every `Publish` call,
    records `(docID, eventType, variants, taskTypes)` per attempt, returns `ctx.Err()` when the context is done (as a
    real append would), and can be told to fail. It keeps **attempts** and **successful appends** apart: S10, S10c,
    S10d, S10e and S10f assert successful appends (a publish on an expired context is an attempt, not an append);
    S10g asserts attempts. This replaces §2.5's "sqlite scheduler as publisher" for S10*.
  - Existing revert harness: `document_vision_status_test.go` (`seedVisionStatusDoc` `:75`, `visionRecorder`,
    `newVisionStatusEngine`, `failingTextEngine` `:431-445`, the `DROP TABLE document` trick for a failed SQL restore
    `:386-404`, the concurrent-status trick `:408-429`). Build on it; `pushServiceDB` swaps `dao.DB` and restores it.

## Prescribed code shape

**Publisher (commit 1).**

1. `knowledge_compile_status.go`: split `publishKnowledgeCompileStatusChange` into the lookup (stays, with its
   `len(variants) == 0` early return) and `publishKnowledgeCompileStatusEvent(ctx, tenantID, datasetID, documentID
   string, status int, variants, taskTypes []string)`, which only calls `PublishDisabled`/`PublishEnabled` and logs
   the existing Warn (document id, status, error) on a publish error. The `len(variants) == 0` return must **not**
   move into the event half: the corrective event has nil variants.
2. `statusRevertTimeout` becomes a package `var`. Add `statusRevertPublishTimeout = 15 * time.Second` beside it.
3. `revertStatusToggle`, exactly this exit shape (names may differ):

   ```go
   restoreCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), statusRevertTimeout)
   defer cancel()
   res := dao.DB.WithContext(restoreCtx)...                       // unchanged query
   if res.Error != nil {
       warn (unchanged)
       s.publishRevertedStatus(ctx, tenantID, datasetID, documentID, statusInt(newStatus))   // row still holds new
       return fmt.Errorf(... unchanged ...)
   }
   if res.RowsAffected == 0 { return nil }                         // the other request publishes its own event
   if s.docEngine == nil { return nil }                            // unchanged; nothing compiled in that build
   previous := statusInt(previousStatus)                           // nil or unparsable → 1, as today
   ... text and vision restores on restoreCtx, unchanged, collecting failures ...
   s.publishRevertedStatus(ctx, tenantID, datasetID, documentID, previous)  // whether or not a restore failed
   return errors.Join(failures...)
   ```

   `publishRevertedStatus` returns at once when `s.docEngine == nil` (so the `:134` site and a nil-engine `res.Error`
   exit publish nothing), else builds `context.WithTimeout(context.WithoutCancel(ctx), statusRevertPublishTimeout)`
   from the **caller's original `ctx`** (never from `restoreCtx`) and calls `publishKnowledgeCompileStatusEvent` with
   **nil variants and nil task types**. No engine call anywhere in the publish.
4. Comments: the revert doc comment states the corrective event and why (an event queued before the failed toggle
   may have been processed at the transient status); no history, no review ids.

**Consumer (commit 2), `consumer.go` only.**

1. After the per-entry loop, collect the doc ids whose `winEvent` is `doc_enabled` or `doc_disabled`. When `c.db !=
   nil` and the list is non-empty, read their status in **one** query:
   `c.db.WithContext(ctx).Table("document").Select("id", "status").Where("id IN ?", ids).Scan(&rows)` into a local
   struct `{ ID string; Status sql.NullString }` (or the `entity.Document` model; either way the scan must keep NULL
   distinct from `""`). A read error returns from `processBatch` (wrapped with the dataset id) before anything is
   written. Record the DryRun SQL of the form in the report.
2. Classification of a status winner when `c.db != nil` (statuses read):
   - row present, status `"0"` → `disabled` (doc id only, nil variants);
   - row present, status `"1"` or NULL (or any value other than `"0"`) → `completed` with **`Variants: nil`** and
     `EventType: string(EventTypeEnabled)` (nothing after classification reads it: `dataset_log.go` reads the raw
     claim entries; `consumer.go:816/935/1343` read only `Variants`), plus
     `replaced` when `sawDeleted`, plus `navRetracted` when `sawDeleted || sawDisabled` (today's rule);
   - row missing and `sawDeleted` → `deleted` (S12);
   - row missing, no `sawDeleted` → dropped: in no list (S5). The entry is still acknowledged with the batch.
3. With `c.db == nil`, status winners are classified exactly as today. `doc_completed` and `doc_deleted` winners are
   classified exactly as today in both cases (S7; N2 is not decided).
4. Rewrite the classification comment to state the status rule in present tense.

## Pins

kc unit pins in `internal/ingestion/knowledge_compile/rc653_u5_test.go`; S8 in
`rc653_u5_qdrant_integration_test.go` (`//go:build integration`, reusing `rc644Setup`); ds pins in
`internal/service/document/rc653_u5_status_test.go`, except S10e in `rc653_u5_timeout_test.go` (it assigns
`statusRevertTimeout`, so it cannot compile on base; write it after the publisher edit). "Base" is the expected
result on the unchanged production code.

kc fixture: an in-memory sqlite db (`file:<t.Name()>?mode=memory&cache=shared`) with `AutoMigrate(&entity.Document{})`
and a row per document whose status the cell names (insert NULL with an explicit `UPDATE ... SET status = NULL`);
consumer built as in the hard facts with a `fakeWriter` that records strips and merges.

| Pin | Cells / input | Expected | Base | Killed by |
|---|---|---|---|---|
| S1 | `doc_enabled(d1)` winner, status `"0"` | retraction: `StripMergedSources` with d1; no merge of d1 | RED | kc-classify-by-event |
| S2 | `doc_disabled(d1)` winner, status `"1"` | enable path: d1's products merged, no strip of d1 | RED | kc-classify-by-event |
| S3 | `doc_enabled`, `"1"` | enable path | GUARD | kc-inverted-mapping |
| S4 | `doc_disabled`, `"0"` | retraction | GUARD | kc-inverted-mapping |
| S5 | each of `doc_enabled`, `doc_disabled`; no row | no strip, no merge, no write for d1; batch returns nil | RED (disabled), GUARD (enabled) | kc-missing-as-enabled |
| S6 | each; `DROP TABLE document` before `processBatch` | error returned; the writer recorded nothing | RED | kc-read-error-fallback |
| S7 | `doc_completed` winner with status `"0"`; `doc_deleted` winner with status `"1"` | exactly today: completed merges, deleted retracts | GUARD | kc-reconcile-all-events |
| S9 | each; row present, status NULL | enable path, no error | RED (disabled), GUARD (enabled) | kc-null-as-disabled |
| S10b | §2.5 four-step interleaving, simulated in the kc package: status 1, `doc_enabled(d)` processed after a direct status write to `"0"` (retracts), then the status written back to `"1"` and a corrective `doc_enabled(d)` with **nil variants** processed; subtest `without_corrective`: same, no corrective batch | with: d's products merged at the end. without: d retracted at the end (records the regression the corrective event closes) | the `with` subtest is GUARD; the `without` subtest is RED on base (base merges at step 3), so `TestRC653S10b_*` **does appear in step 4's FAIL list**: expected, not a fixture bug; it passes after U5 | kc-classify-by-event (the `without` subtest) |
| S12 | batch `[doc_deleted(d), W(d)]`, W ∈ {`doc_enabled`, `doc_disabled`} × row {missing, `"0"`, `"1"`, NULL} | missing → `deleted` (cleanup and retraction: `StripMergedSources` with d); `"0"` → retraction, no merge of d; `"1"`/NULL → `replaced` (structure strip for d, the U4b `StripStructureSources` call) plus merge | NEW | kc-s5-drop-when-sawdeleted, kc-s12-no-replaced |
| S13 | `doc_enabled(d, ["tree"])`, status `"1"`; d holds tree and wiki products; seed d's stored contribution (`buildWikiDocumentContribution` of its wiki products) and one merged Wiki page with d in `source_doc_ids`; wiki doubles from the hard facts | d's stored contribution stays non-empty after the batch; d's tree products merged; if the page is observable through the doubles, it keeps d | RED by the contribution assertion (base routes `["tree"]`, `wiki_contribution.go:374` empties it). A RED caused by a "does not support" error is a fixture bug | kc-c2-removed |
| S14 | as S13 with `doc_disabled(d, ["tree"])`, status `"1"` | enable path with all products: same expectations as S13 | RED (base retracts) | kc-c2-enabled-only |
| S8 | integration: real Qdrant (`rc644Setup`), sqlite for document and scheduler tables (`newScheduler` on sqlite; the scheduler table migrations as `scheduler_sql_test.go` does). Two cells: (a) status ends `"1"`, events published `doc_enabled` then `doc_disabled` (commit order opposite to publish order); (b) mirror, status ends `"0"`, published `doc_disabled` then `doc_enabled`. Claim and process through the consumer | (a) d's products present in the merged rows; (b) d absent | RED | qd-classify-by-event |
| S10 | ds: the toggle commits, the text availability write fails (`failingTextEngine`), the revert restores. Cells: `BatchUpdateDocumentStatus` at `:144`, at `:165` (vision failure), `updateDocumentStatusOnly` at `:1138`, `:1145`; plus `RowsAffected == 0` (concurrent status, `:408` trick) | exactly one `Publish` from the revert, event type for the restored status, **nil variants, nil task types**; none for the concurrent cell | RED | ds-no-corrective-publish, ds-publish-on-rows-zero, ds-variants-guard-in-event-half |
| S10c | engine double fails **every** call after the status commit (writes, restores, chunk-group scans); both toggles | one corrective event, nil variants | RED | ds-revert-lookup |
| S10d | text write fails and the text restore fails too; both toggles | one corrective event with the previous status; the revert error is returned | RED | ds-publish-only-clean-restore |
| S10e | `statusRevertTimeout` set to a few ms (restored in `t.Cleanup`); an engine whose restore call blocks until its context is done; both toggles | one corrective event, enqueued after the restore context expired | NEW | ds-publish-on-restore-ctx |
| S10f | the SQL restore fails (`DROP TABLE document` in the failing engine call); publisher works; both toggles | one event with the **new** status | RED | ds-no-publish-on-res-error |
| S10g | S10f with the publisher failing too | publish attempted exactly once; a Warn names the document (observe with the zap test logger if the package has one; otherwise assert the count only and say so); the toggle error is returned | GUARD (record of residual C5) | none |

**Run each pin on base before any production edit** (step 4) and record its first failure line. A RED pin that
passes on base is wrong: fix the fixture, not the expectation. A GUARD that fails on base is wrong too.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-rc649`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT rc649/u5 $S/rc649u5_anchors.txt` | no `DONE` line |
| 2 | Impact, in `$WT`: `codegraph callers revertStatusToggle`, `codegraph callers publishKnowledgeCompileStatusChange`, `codegraph impact processBatch`, and Serena `find_referencing_symbols` on `revertStatusToggle` | a caller not in the hard facts: report it in the fixed shape and stop |
| 3 | Read the anchored sites (one `Read` per file and region), `rc672_u4b_test.go:228-300`, `rc649_exit_test.go:130-160`, `document_vision_status_test.go:26-92` and `:341-470` | none |
| 4 | Write all pin files except S10e's. Run `bash $S/u5_gate.sh ds`: expect `STOP step=unit-document` whose FAIL list is exactly the RED ds pins. Run `bash $S/u5_gate.sh go`: expect `STOP step=unit-knowledge_compile` whose FAIL list is exactly the RED kc pins (subtests included). Run `bash $S/u5_gate.sh qdrant`: expect a STOP with S8 failing. Copy every RED failure line (from the named logs) to the report | a RED pin passes on base, a GUARD fails, or a FAIL list holds a test that is not a U5 pin (an existing test broken by your fixtures): fix the fixture (at most three cycles), then stop |
| 5 | Publisher edit (shape above) and S10e's file | none |
| 6 | `bash $S/u5_gate.sh ds` | any STOP: fix, rerun 6 (the kc pins stay RED until step 8; do not run `go` here) |
| 7 | Commit 1, staged by name (the three publisher files, the two ds test files, any shared ds test helper you touched): message "fix(document): RC-653 a reverted status toggle publishes a corrective status event" with a body stating the shape, and the trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` | `git status --porcelain --untracked-files=no` not empty |
| 8 | Consumer edit (shape above) | none |
| 9 | `bash $S/u5_gate.sh go` | STOP: fix, rerun 9 |
| 10 | `bash $S/u5_gate.sh qdrant` | STOP: fix, rerun 10 |
| 11 | Commit 2 by name (`consumer.go`, the two kc test files, any kc test double you touched): "fix(knowledge_compile): RC-653 status events reconcile to the document's current status", body stating C1-C4, same trailer | as 7 |
| 12 | Write the mutants below as patches: edit, `git -C $WT diff > $EV/mutants/<id>.patch`, `git -C $WT checkout -- .` | none |
| 13 | `bash $S/u5_gate.sh mutants` | SURVIVED, or KILLED without its pin failing: strengthen the pin, amend the right commit, rerun 9-13. INVALID: fix the patch |
| 14 | Report | none |

**Stop rule.** At most three fix-and-rerun cycles on one step. After the third failure, stop and report that step in
the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (log lines), SCOPE. Never edit the gate scripts. If a gate step itself
is wrong, as opposed to your change, report it and stop.

**Mutants** (id = file name; prefix picks the tier: `kc-` kc unit pins, `ds-` ds unit pins, `qd-` S8).

| id | Mutation | Must fail |
|---|---|---|
| `kc-classify-by-event` | the status read result is ignored; the event type decides | S1, S2, S10b, S14 |
| `kc-inverted-mapping` | `"0"` → enable, other → retraction | S3, S4 |
| `kc-missing-as-enabled` | a missing row goes to the enable path | S5 |
| `kc-read-error-fallback` | a read error falls back to the event type | S6 |
| `kc-null-as-disabled` | NULL classified as `"0"` | S9 |
| `kc-reconcile-all-events` | the status read also classifies `doc_completed` and `doc_deleted` winners | S7 |
| `kc-c2-removed` | an enable-path status winner keeps its events' variant union | S13 |
| `kc-c2-enabled-only` | nil variants only for a `doc_enabled` winner; a `doc_disabled` winner sent to the enable path keeps `["tree"]` | S14 |
| `kc-s5-drop-when-sawdeleted` | the missing-row drop applied even with `sawDeleted` | S12 (missing cells) |
| `kc-s12-no-replaced` | an enable-path status winner never enters `replaced` | S12 (`"1"`/NULL cells) |
| `ds-no-corrective-publish` | both `publishRevertedStatus` calls removed | S10 |
| `ds-publish-on-rows-zero` | the `RowsAffected == 0` exit publishes the previous status | S10 (concurrent cell) |
| `ds-variants-guard-in-event-half` | `if len(variants) == 0 { return }` added at the top of `publishKnowledgeCompileStatusEvent` | S10 |
| `ds-revert-lookup` | `publishRevertedStatus` calls `publishKnowledgeCompileStatusChange` (lookup on the engine) instead | S10c |
| `ds-publish-only-clean-restore` | publish only when no restore failed | S10d |
| `ds-publish-on-restore-ctx` | the publish uses `restoreCtx` | S10e |
| `ds-no-publish-on-res-error` | the `res.Error` exit returns without publishing | S10f |
| `qd-classify-by-event` | as `kc-classify-by-event` | S8 |

## Scope

`internal/service/document/document_dataset_update.go`, `document_parse.go` (only if a call site must change),
`knowledge_compile_status.go`; `internal/ingestion/knowledge_compile/consumer.go`; the new test files;
`rc649_terminal_test.go` (the fixture fix above, staged in commit 2); test doubles in
the same two packages, named in the report. Existing tests that newly fail because their consumer has a `c.db`
without a `document` table or row are in scope (see "Existing tests in reach"): seed the row with the status their
event means, never weaken an assertion. A needed change anywhere else is a design change: stop and report it.

## Existing tests in reach

Lead enumeration (explorer, 2026-12-13; delta §5 A3). Exactly one existing test feeds a status event to a consumer
that has a db: `TestRC649O13bIncompleteAckResetsNothing` (`rc649_terminal_test.go:464-528`). Its sqlite migrates only
`PipelineOperationLog` and `IngestionTaskLog` (`:477`) and it publishes `doc_disabled` for d1 and d2 (`:488`). After
the consumer edit its status read fails (no `document` table) and the control subtest's "every log DONE" fails. Fix:
add `&entity.Document{}` to its `AutoMigrate` and insert d1 and d2 with status `"0"` (the retraction path it
exercises today). It is green at step 4 and first fails at step 9; any other existing test in a FAIL list is not
expected: report it. Tests with status events but a nil db (`nav_lifecycle_test.go`, `wiki_contribution_test.go`,
`rc672_u4b_test.go:273`, `rc644_qdrant_integration_test.go:211`) keep the event-type rule and are unaffected.

## Report shape

- both commit ids;
- base result of each pin (failure line for RED and NEW, PASS for GUARD);
- the `ok` lines of steps 6, 9, 10 and 13, verbatim;
- the mutant table (`mutants.tsv`) with first-run result per mutant and any rerun;
- the DryRun SQL of the status read;
- "Impact checked" from step 2;
- STOPs per step and what fixed each;
- "Brief challenges": what you found wrong or weak in this brief, or "none".

Never push or merge.
