# RC-710 churn enumeration (2026-12-13, lab session 13h)

This is the deliverable for r1 fold #3 of `rc710_fix_design.md`, written before any code. It lists every test that
D1 (status read for completion winners) or D2 (no status filter in the slug load, plus consumer rules 1-4) can change.
It also lists every implementer of the interfaces the fix touches. Code is `rc710/diag` `4922fafa18` (worktree
`/home/jo/rf/ragflow_go-rc710`).

## Method

- **The D1 reach condition** is "the consumer has a database". `c.db` is set only by `WithStorage` (`service.go:86-91`).
  Whole-repo grep: one production caller (`ingestion_service.go:572`).
- **The D2 consumer rules** reach only when the reader implements the optional `documentWikiPageReader`
  (`reader.go:77`, type-asserted at `consumer.go:1026`).
  - Its implementers are `engineReader` plus the test fakes `fenceReader`, `rc672WikiPageReader`, `rc672Reader` and
    `rc710Reader`.
  - `fakeReader` does not implement it, so consumers built on a plain `fakeReader` skip the slug load entirely.
- **Every `_test.go` that calls `NewConsumer`** was tabulated by four counts:
  - `WithStorage`;
  - `EventTypeCompleted`/`doc_completed`;
  - a slug-load reader;
  - an injected contribution store.
- **The one consumer test outside the package** (`internal/service/document/rc649_delete_fence_integration_test.go`)
  was read by hand.

## D1: tests that process `doc_completed` with a database consumer

| Test | Tier | Status at the completion batch | Effect of D1 |
| --- | --- | --- | --- |
| `TestRC653S7_CompletionAndDeletionKeepTheirEventClass/doc_completed_status_0` (`rc653_u5_test.go:247-256`) | unit | 0 | **Reverses.** It asserts "merged, not retracted" and becomes the status-0 row of P11 (disabled, retracted, nothing stored). |
| `TestRC653S7_…` other subtests (`rc653_u5_test.go:257-268`) | unit | `doc_deleted` winner | none: deletion winners stay classified by event |
| `rc653_u5_qdrant_integration_test.go` seed batch (`:93`) | integration | 1 | none: it classifies as completed, as today |
| `TestRC649P0a/P0b/P0c` (`rc649_p0_integration_test.go`) | integration | n/a | none: P0a only claims; P0b acks the completion batch without processing it; P0c processes a delete alone |
| `TestRC649O13bIncompleteAckResetsNothing` (`rc649_terminal_test.go:464`) | unit | n/a | none: status events only, rows at 0 (unchanged path) |
| `rc649_exit_test.go` (`newExitHarness`, sqlite **without** a `document` table) | unit | n/a | none, **provided** the status query runs only when the batch has a status or completion winner. It publishes only `doc_deleted`. A query issued for every batch with `c.db != nil` would fail these tests with "no such table". That is an implementation constraint, not churn. |
| `TestRC649F1cDocumentDeleteFenceOnTheRealConsumer` (`service/document/rc649_delete_fence_integration_test.go`) | integration | 1 at the late completion; row gone at the second completion | See "F1c in detail" below. The asserted end state is unchanged. |
| `TestNewConsumerWithoutConfiguredStorageFailsFast` (`deps_failfast_test.go:156`) | unit | n/a | none: no `WithStorage`, so `c.db == nil` |
| `rc710_diag_test.go` | unit | 0/1 | becomes the pins (P1-P13) |

D1 does not reach any other consumer test with a completion batch, because none of them uses `WithStorage`:
- `rc649_order`, `rc649_fence`, `rc672_u4b`, `nav_lifecycle`, `wiki_contribution`;
- in `rc649_terminal`, every test except O13b (O13b has a database, but only status events).

**Also reached by D1, with no test today:** a status-read error now fails a completion-only batch, which used to need
no read. S6 (`rc653_u5_test.go:225`) covers this only for status winners. Proposed: add a P11 row "read error with a
completion winner fails the batch", with the mutant "the read error is ignored when the batch has no status winner".

**Implementation constraint (goes into the brief as a hard fact):** D1's "every winner" means status and completion
winners only. `doc_enabled` and `doc_disabled` are both status events (`isStatusEvent`, `consumer.go:681-683`) and keep
their read (`TestRC653S2_DisabledWinnerReadsEnabled`, `rc653_u5_test.go:173-181`). Only a batch with neither a status
nor a completion winner, which in practice is a delete-only batch, issues no query. `newExitHarness`
(`rc649_exit_test.go:131-151`) has no `document` table and processes `doc_deleted` batches. (Terra r1 #2 corrected an
earlier wording that exempted `doc_disabled`.)

**Consumers without a database that the first census missed** (Terra r1 #1). Both use a plain `fakeReader` and process
only `doc_deleted`/`doc_disabled` batches, so neither D1 nor D2 reaches them. Effect: none.
- `rc644Env.consumer` (`rc644_qdrant_integration_test.go:120`, batches at `:205`, `:214`, `:290`; integration).
- `rc649_retraction_test.go:31` (R6, unit).
- Tests that build `Consumer` as a struct literal (`dataset_log_test`, `rebuild_variants_test`, `pr7_window_fix_test`,
  `structure_merge_test`, `wiki_merge_test`, `scheduler_test`) never call `processBatch`. The fix cannot reach them.

**Integration tests that start the production consumer** (`Ingestor.start` → `startDatasetKnowledgeCompile` →
`newKnowledgeCompileConsumer`, `ingestion_service.go:348/547/569`):
- `ingestor_lifecycle_test.go` and `fork_enrichment_nats_integration_test.go` start an ingestor but contain no
  compile, `doc_completed` or Wiki reference.
- `knowledge_compile_wiring_test.go:55` only builds the consumer.
- No `e2e`-tagged test references `knowledge_compile`, `compile_kwd` or `wiki_page`.
- So no test at any tier drives the production-assembled consumer through a completion.

### F1c in detail

- **First drain** (the hook before the final sweep):
  - `doc_deleted` is published only after the final sweep (`document_crud.go:629-660`), and the row is deleted after
    `deleteDocEngineData` (`:405-409`).
  - So the batch is the late `doc_completed` alone, with the row at status 1 (`insertTestDoc`,
    `document_test.go:832`).
  - It classifies as completed and is not replaced. D1 and fold #5 change nothing; the fixture check at `:209` holds.
- **Second `doc_completed`** (row gone, no `doc_deleted` in that batch):
  - Today it reaches the product load and merges nothing, because the rows are gone.
  - Under D1 it is **dropped** before that path, so this cell no longer exercises the empty-load path.
- **Mutants** (`rc649_fix_design_20261211.md:136`):
  - The mutants are M3 (no final sweep) and M4 (delete before the final sweep).
  - Both are still killed by `assertGone`'s `doc_id` row scan "after the delete", which does not depend on the
    consumer.
  - The row-gone drop itself is P11's cell.

## D2: tests that see the slug load or the rules 1-4

| Test / fake | Effect |
| --- | --- |
| `TestWikiReadersFilterDisabledDocuments` (`reader_test.go:30-69`) | Its slug-load half (`:54-59`, which asserts the `doc_id` filter equals the active ids) **reverses**: it asserts the absence of a `doc_id` status filter. The graph half (`:61-68`) stays. |
| `deps_failfast_test.go:69-75` (slug load with no engine) | none: fail-fast on a missing engine is unchanged |
| `rc710Reader` (diag) | It drops its status filter (fold #1) and keeps the `beforeLoad` hook. |
| `rc672WikiPageReader` (`rc672_u4b_test.go:244`, used by `rc672_u4b_test.go` with no database and by `rc653_u5_test.go` with a database) | The interface is unchanged. It serves the same `products` for `LoadDocProductsByDocs` and the slug load, so rule 1 keeps every page of a batch document whose Variants include `wiki`. Every seeded store entry was built from the same products (`rc672_u4b_test.go:285-287`: the U4 seeds use `ePage`/`d` pages from the products or an "old content" twin on the same slug, a document that is in the batch; `rc653_u5_test.go:358`, `rc653WikiDoc`, from the same `page`), so rule 3 has no stored-vs-page mismatch to drop. Under rule 4, the `rc653` harness reads the status of non-batch documents without a contribution; its tests have no such document. **No change by reading.** |
| `fenceReader` (`rc649_fence_test.go:120,280`, no database) | It is built with `pages: products`, the same products its `fakeReader` serves, so rule 1 agrees with `currentByDoc`. **No change by reading.** |
| `recordingStore` (`rc649_fence_test.go:180-245`) | It records `Put` and `Delete` only (`ops`), and the fence tests assert on `ops` (`:484`). A delegating `GetMany` is a read and records nothing. **No change.** |
| `rc672Reader` (`rc672_u4b_qdrant_integration_test.go:37`) | It returns no pages: none. |
| `rc653_u5_qdrant_integration_test.go` (real `engineReader` with a database) | It goes through the unfiltered slug load. Run it on the integration tier. |

## Fold #5 (forced keys for replaced documents)

Fold #5 makes every key of a `replaced` document's previous contribution affected. `replaced` is a completion winner
whose batch also holds a `doc_deleted` (`consumer.go:826,848`). This reaches consumers with and without a database.

**The two tests that reach it: `TestRC672B4UnchangedWikiPageKept` and `TestRC672B5WikiOnlyTemplateRetractsStructure`**
(`rc672_u4b_qdrant_integration_test.go:272,301`, integration). They are the only B cells with `withContribution: true`.
- Each processes `[D, C]` on a document with a stored, unchanged contribution and asserts "merged pages unchanged".
- Under fold #5 the key is affected and the slug load (`rc672Reader`, `:37`) returns no row.
- `rc672Reader.LoadMergedWikiPages` also returns nil (`:33`). So `deleteMissingScopedWikiPages` has no ids to delete
  (`consumer.go:1614-1624`). It only calls `removeMergedWikiLinksToPages` for the key.
- **Expected to stay green.** A first draft of this file said they reverse; Neon r2 (a) corrected that and the lead
  re-read confirms it. Run them on the integration tier to confirm.
- **They no longer guard preservation (Terra r1 #3).** They stay green only because `rc672Reader` returns nil from
  both the slug load and `LoadMergedWikiPages`. Once fold #5 makes the key affected, the test cannot see the seeded
  merged page. So "an unchanged contribution keeps its merged page" goes unchecked there.
  - The preservation property under fold #5 is pinned by **P13**, whose reader serves live merged pages (N1).
  - P13 asserts that x ends on k after an identical-signature replace.
  - B4/B5 stay as they are. Their structure assertions are still valid.

**Production cost, accepted and recorded as design E3:** an identical-signature re-parse re-merges every key of the
document. On a shared slug that is an LLM rewrite. The narrower alternative is recorded in E3 and not taken.

**The other replaced batches have no stored contribution with pages:**
- `rc672_u4b_test.go` U1/U4: d has no stored contribution.
- `rc653_u5_test.go` S12: no Wiki pages.
- `rc672_u4b_qdrant_integration_test.go` B1-B3 and B6-B11: no seeded contribution.

## Interface implementers (the fix's compile surface)

- **`wikiContributionStore`** (`wiki_contribution.go:48`), gaining `GetMany`. It has 4 implementers, matching fold #4:
  - `unconfiguredWikiContributionStore` (`:81`);
  - `engineWikiContributionStore` (`:97`);
  - `memoryWikiContributionStore` (`:214`);
  - the test `recordingStore` (`rc649_fence_test.go:192`).
- **`documentWikiPageReader`**: the signature is unchanged. Only `engineReader`'s body and `rc710Reader` change.

## Verification the implementer runs (not a guess)

- **Unit tier:** `--test ./internal/ingestion/knowledge_compile/` in full. It should come out green, except for the
  two reversals above, rewritten as pins.
- **Integration tier:**
  - `rc653_u5_qdrant_integration_test.go` (S8);
  - `rc672_u4b_qdrant_integration_test.go` (B1-B11, B4/B5 named; Terra r1 #3);
  - `rc649_p0_integration_test.go`;
  - `service/document` `TestRC649F1c` (qdrant-go plus the mysql runner, as their headers state; run id at most 21
    characters, because its `user_tenant` id is `user-1_u7it<run>` in a 32-character column).
- All of the above are steps of `rc710_gate.sh` (`go`, `qdrant`, `mysql`).

## Review

Terra r1 (Codex gpt-6.1-terra, high, 2026-12-13): Codex returned REQUEST CHANGES; the lead rates it APPROVE WITH
CHANGES. Three Medium findings, all verified against the code and folded above (#1 census, #2 query constraint, #3
B4/B5 guard). No test listed as unaffected was shown to fail. Record: `res/rc710/review_rc710_enum_terra_r1*.md`.
This is one round; no second round is planned, because the folds are additive corrections.
- Any further failure is unlisted churn. Report it against this file before changing the test.
