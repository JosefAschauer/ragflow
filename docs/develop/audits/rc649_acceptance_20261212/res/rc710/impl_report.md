# RC-710 implementation report

## Impact checked (step 0, worktree /home/jo/rf/ragflow_go-rc710, base 4922fafa18)

CodeGraph, run in the worktree:
- `processBatch`: callers are `processClaim` plus 18 test functions (nav_lifecycle, deps_failfast, rc649_fence, rc644 integration, rc672, rc653 ...). No production caller outside `processClaim`. Matches the enumeration.
- `prepareWikiContributionDiff`: one caller, `processBatch` (`consumer.go:884`); no test caller. Matches the enumeration.
- `documentStatuses`: one caller, `processBatch` (`consumer.go:808`).
- `LoadDocumentWikiPagesBySlugs`: implementers `engineReader` (`reader.go:447`), `fenceReader`, `rc672Reader`, `rc672WikiPageReader`, `rc710Reader`; production caller `consumer.go:1030`; test callers `reader_test.go:54`, `deps_failfast_test.go:69-75`. Matches.
- `wikiContributionStore`: references are `Consumer.contributions`, `withWikiContributionStore`, `newWikiContributionStore`, `newFenceWorker`. Implementers (grep `) ClearDataset(`): unconfigured (`:93`), engine (`:195`), memory (`:235`), test `recordingStore` (`rc649_fence_test.go:216`). Four, matches the enumeration. No implementer or user outside the package (grep over `internal`).
- grep `_test.go` for each name: no method value or callback site beyond the above.

No unlisted caller or implementer: no STOP at step 0.

## Result

Commit: `45e92594f9` on `rc710/fix` (worktree /home/jo/rf/ragflow_go-rc710), based on `4922fafa18`. An earlier commit `55576ee500` was amended once (P3 assertion, trailer); every step below was rerun on `45e92594f9`.

Steps (EV = /home/jo/rf/ragflow-go-lab/build-wp17/rc710-evidence):
- `ok   step=gofmt 9 files`, `ok   step=unit-kc`, `ok   step=pins 13/13 PASS`
- `ok   step=mutants 12/12 killed`
- `ok   step=qdrant 12 PASS`
- `ok   step=mysql-p0 3/3 PASS`, `ok   step=mysql-f1c 1/1 PASS`
- `git -C $WT status --short`: `?? .codegraph/` and `?? .serena/` (`.serena/` was already untracked in the first status; not staged, `project.yml` untouched).

## Files changed (all in internal/ingestion/knowledge_compile/)

Production:
- `consumer.go`: D1 (one `documentStatuses` read for status and completion winners; E1: a batch with neither reads nothing; completion winner at 0 is disabled, gone row deleted/dropped, else completed with event Variants via `completionVariants`); `prepareWikiContributionDiff(..., replaced)` call; slug-load filter replaced by `selectWikiPagesForMerge`.
- `wiki_contribution.go`: `GetMany` on the interface and on the unconfigured, engine (chunks of 200 deduplicated state ids, `Limit` = chunk length) and memory stores; `replaced` forced keys and slugs (N4); `selectWikiPagesForMerge` (rules 1-4), `contributionHoldsKey`.
- `reader.go`: `engineReader.LoadDocumentWikiPagesBySlugs` has no status filter; the now unused `engineReader.db` field is deleted. `enabledDocumentIDs` stays for the graph.
- `service.go`: `WithStorage` builds `engineReader{eng: eng}` (the only edit outside the brief's list: the dead field). A full-repo grep for `engineReader{` shows no other `db:` initialiser (`restore_state.go:115` uses `eng` only).

Tests:
- `rc710_diag_test.go` renamed to `rc710_pins_test.go` (P1-P13; diag cells gone).
- `rc649_fence_test.go`: `recordingStore.GetMany` (delegates, records nothing).
- `deps_failfast_test.go`: `GetMany` row in `TestNewWikiContributionStoreWithoutEngineFailsFast`.
- `rc653_u5_test.go`: `TestRC653S7_CompletionAndDeletionKeepTheirEventClass/doc_completed_status_0` rewritten in place to assert "retracted, not merged". The enumeration says it "becomes" P11's status-0 row; I kept the reversed S7 subtest under its original parent name AND added the P11 status-0 row. For the lead to choose: delete the S7 subtest (P11 duplicates it) or keep it and rename the parent. I did not rename the function.
- `reader_test.go`: `TestWikiReadersFilterDisabledDocuments` slug half asserts no `doc_id` filter; graph half unchanged.

No other test failed or was edited. Unit tier: only the two listed reversals were touched; my own first-run pin bugs are in "STOPs".

## Pins: shape grid

Pin harness: `rc710Reader` (no status filter, `hide`, `beforeLoad`, serves the writer's live merged pages with `ID`, slug, page_type, source_doc_ids), `rc710Writer` (pages per key with sources; `DeleteMergedWikiPages` and `StripMergedSources` clear), chat stub in every env (N3). N2 agreement after every batch via `assertAgreement`, except P13 batch 2 (asserts the disagreement exists, then agreement after batch 3).

Grid. Rows: class of the loaded page row. Columns: consumer with database / without.

| Loaded row class | with database | without database |
| --- | --- | --- |
| batch document completed, key in committed contribution (rule 1 keep) | P1, P2, P4, P5 batch 2, P7, P13 | P1, P3 batch 1/3, P4, P6, P7 |
| batch document completed, key not in committed contribution (rule 1 drop; wiki-excluded Variants) | P9 | not pinned (no-database consumer, same code path, no separate cell) |
| batch document completed then disabled by D1 (completion winner at 0) | P5 batch 1, P11 status_0 | n/a (no status read) |
| batch document retracted (rule 2) | P8 | P3 batch 2 |
| outside batch, stored contribution holds the key (rule 3 keep) | P7 batch 2 | P7 batch 2 |
| outside batch, stored contribution lacks the key (rule 3 drop) | NOT PINNED | NOT PINNED |
| outside batch, no contribution: status 0 / 1 / NULL / row gone (rule 4) | P10 (4 rows) | P10 no_database |
| row absent at the slug load, then replaced (fold #5) | P13 | not pinned (P13 is database-only) |
| winner classification: status 0 / gone+doc_deleted / gone / NULL / 1 / read error | P11 (all six rows) | event rule unchanged: P6 |
| GetMany shapes | P12 | P12 (memory parity, unconfigured) |

The delete-only batch (E1, no status query) is covered by the existing `newExitHarness` tests, which stay green.

| Pin | Asserts | Killers observed |
| --- | --- | --- |
| P1 | control, both rules: d merges, on page, stored, agreement | none (control) |
| P2 | S-1 status rule: [E] with disable before load, [D,E,D], [E]: agree each batch; d on page and stored at the end | M3 |
| P3 | same cell without a database; after batch 2 d is not on the page and has no stored contribution (added in the amend, no-database only) | M1 |
| P4 | split, both rules | M3 |
| P5 | completion at 0, status rule: d stripped, nothing stored, not on page; then [E]@1 merges | M4 |
| P6 | completion at 0, no database: merges | none (contract) |
| P7 | shared slug, both rules: x and d on the page after batch 2; x [D,E]: ends on page and stored | M5, M6 |
| P8 | mirror: d [D]@0 with enable before the load; rows loaded and dropped; nothing stored | M1 |
| P9 | completion without wiki variant: merged page removed, empty contribution | M2, M8 |
| P10 | no-contribution fallback: status 0 drop, 1 keep, NULL keep, row gone drop, no database keep | M6, M7 |
| P11 | D1 table and E2 read error | M4, M7, M8, M11 |
| P12 | GetMany: 201 ids (2 searches, Limit 200 and 1, filter shape), absent and unrequested rows, duplicates, exactly 200, empty, memory parity, unconfigured | M9 |
| P13 | replaced document returns to its page, disagreement at batch 2 asserted | M10, M12 |

## Mutants (`mutants.tsv`, verbatim, run on 45e92594f9, annotations after `#`)

```
kc-M10	KILLED (1 failing: TestRC710P13_ReplacedDocumentReturnsToItsPage )
kc-M11	KILLED (2 failing: TestRC710P11_CompletionWinnerClassification TestRC710P11_CompletionWinnerClassification/read_error_with_only_a_completion_fails_the_batch )
kc-M12	KILLED (1 failing: TestRC710P13_ReplacedDocumentReturnsToItsPage )
kc-M1	KILLED (2 failing: TestRC710P3_EventRuleRetractedDocumentIsNotMerged TestRC710P8_RetractedDocumentRowsAreNotMerged )
kc-M2	KILLED (1 failing: TestRC710P9_CompletionWithoutWikiVariantDoesNotMergeItsRows )
kc-M3	KILLED (3 failing: TestRC710P2_StatusRuleDisableBeforeLoadAgrees TestRC710P4_SplitBatchesEndWithTheDocument TestRC710P4_SplitBatchesEndWithTheDocument/status_rule )
kc-M4	KILLED (6 failing: )
kc-M5	KILLED (2 failing: TestRC710P7_NonBatchDocumentKeepsItsContributionKey TestRC710P7_NonBatchDocumentKeepsItsContributionKey/status_rule )
kc-M6	KILLED (5 failing: TestRC710P10_NoContributionFallbackFollowsStatus TestRC710P10_NoContributionFallbackFollowsStatus/row_gone TestRC710P10_NoContributionFallbackFollowsStatus/status_0 TestRC710P7_NonBatchDocumentKeepsItsContributionKey TestRC710P7_NonBatchDocumentKeepsItsContributionKey/status_rule )
kc-M7	KILLED (4 failing: TestRC710P10_NoContributionFallbackFollowsStatus TestRC710P10_NoContributionFallbackFollowsStatus/status_null TestRC710P11_CompletionWinnerClassification TestRC710P11_CompletionWinnerClassification/status_null_is_completed_with_its_event_variants )
kc-M8	KILLED (4 failing: TestRC710P11_CompletionWinnerClassification TestRC710P11_CompletionWinnerClassification/status_1_is_completed_with_its_event_variants TestRC710P11_CompletionWinnerClassification/status_null_is_completed_with_its_event_variants TestRC710P9_CompletionWithoutWikiVariantDoesNotMergeItsRows )
kc-M9	KILLED (4 failing: TestRC710P12_GetManyReadsInBoundedSearches TestRC710P12_GetManyReadsInBoundedSearches/engine_201_ids_make_two_searches TestRC710P12_GetManyReadsInBoundedSearches/engine_duplicates_are_asked_once TestRC710P12_GetManyReadsInBoundedSearches/engine_exactly_200_ids_make_one_search )
```
Annotations: M1 killed by P3 and P8. M4 "6 failing:" has blank names because the gate's `grep -o` meets NUL bytes in the log ("binary file matches"); `grep -a` shows P5 and P11 (status_0, row_gone x2, read_error). M6 also kills P7/status_rule. Patches: `$MUT/kc-M<n>.patch`; M1 removes both retract checks in `selectWikiPagesForMerge`.

## STOPs and defects (UNIT / VERDICT / REASON / EVIDENCE / SCOPE)

1. UNIT: pins P5, P12 (first `go` run). VERDICT: my bug, fixed. REASON: P5 asked the harness `fakeWriter` for the strip call while the consumer wrote to the pin writer; P12 built the contribution JSON with `%q`, which emits `\x00` (invalid JSON). EVIDENCE: `unit_kc.log.blk` "d was not retracted"; "invalid escape sequence `\x`". SCOPE: `rc710_pins_test.go` only. No existing test other than the two listed reversals failed.
2. UNIT: mutant kc-M6 (first `mutants` run). VERDICT: INVALID, fixed. REASON: the mutation left `statuses` assigned and unused (compile error). EVIDENCE: INVALID line in the first table. SCOPE: patch file only (`_ = statuses`); production code untouched.
3. UNIT: gate script `mutants` table, mutant M4. VERDICT: defect, not edited. REASON: `grep -o` on a log with NUL bytes prints "binary file matches", so the failing-test names are blank. EVIDENCE: `grep: ...mutant_kc-M4.log.blk: binary file matches`, `kc-M4 KILLED (6 failing: )`. SCOPE: `rc710_gate.sh` (cosmetic; the KILLED verdict is correct because rc != 0 and the FAIL count is 6).
4. UNIT: P3 (found by advisor review of my first commit). VERDICT: pin gap, closed. REASON: under the no-database rule the N2 clause (ii) accepts a re-merged retracted document without a contribution, so the agreement check alone cannot see M1 there. EVIDENCE: first run, M1 killed only by P8. SCOPE: `rc710S1` gained an event-rule-only assertion after batch 2; M1 now killed by P3 and P8.

## Brief facts found wrong or loose

- Step 6 says status must show only `?? .codegraph/`; `.serena/` is also untracked (it was already in the first status). Neither staged.
- The brief's commit trailer names `Claude Opus 5.5`; the session's attribution rule names `Claude Sonnet 5.5` (this agent), which I used. The lead may amend if it wants the brief's line.
- The brief said the `go` and `mutants` gate paths were not dry-run; both ran without a script defect other than item 3.
- `go vet ./` was run once by mistake as a raw command in the worktree (failed at the cgo header; no effect). Not repeated.

## Open risks

- Unpinned cell: an outside-batch document whose stored contribution lacks the key (rule 3, drop direction). Not in the design's pin table and no mutant targets it; M5 and M6 only reach it indirectly.
- The `ee` files of this package (`*_ee.go`) are not in this tree; one that sets `engineReader.db` would stop compiling. The community tree and the gate do not see them.
- E3 (accepted): an identical-signature re-parse re-merges every key of the document, an LLM rewrite on a shared slug.
- `selectWikiPagesForMerge` treats a document dropped by D1 (row gone, no `doc_deleted`) as outside the batch, so rules 3 and 4 decide its rows; the design words the rules for "outside the batch" only.
- B4/B5 (qdrant) stay green but no longer guard preservation under fold #5; P13 does.

## Fix round 1 (Terra r1, two Low test findings)

Commit: `03efb6dfd8` (amend of `45e92594f9`; trailers kept). Only test files and a patch file changed; production code untouched, so qdrant and mysql were not rerun.
- F1: subtest `TestRC710P7_NonBatchDocumentKeepsItsContributionKey/rule3_drop_without_the_key`: x is outside d's batch, has a live row on the loaded slug and a stored contribution on another key only; asserts d on the page and x not. New mutant `kc-M13` (rule 3 keeps every row of a document with a stored contribution): KILLED by the new cell; it also now kills M5.
- F2: `rc653_u5_test.go`: the `doc_completed_status_0` subtest is deleted; parent renamed `TestRC653S7_DeletionKeepsItsEventClass`, comment updated. P11 `status_0_is_disabled` covers the deleted case. This closes the open S7 choice and the unpinned rule-3-drop risk above.

Steps: `ok   step=gofmt 9 files`, `ok   step=unit-kc`, `ok   step=pins 13/13 PASS`, `ok   step=mutants 13/13 killed`.

Mutant table (mutants.tsv, run on 03efb6dfd8):
```
kc-M10	KILLED (1 failing: TestRC710P13_ReplacedDocumentReturnsToItsPage )
kc-M11	KILLED (2 failing: TestRC710P11_CompletionWinnerClassification TestRC710P11_CompletionWinnerClassification/read_error_with_only_a_completion_fails_the_batch )
kc-M12	KILLED (1 failing: TestRC710P13_ReplacedDocumentReturnsToItsPage )
kc-M13	KILLED (2 failing: TestRC710P7_NonBatchDocumentKeepsItsContributionKey TestRC710P7_NonBatchDocumentKeepsItsContributionKey/rule3_drop_without_the_key )
kc-M1	KILLED (2 failing: TestRC710P3_EventRuleRetractedDocumentIsNotMerged TestRC710P8_RetractedDocumentRowsAreNotMerged )
kc-M2	KILLED (1 failing: TestRC710P9_CompletionWithoutWikiVariantDoesNotMergeItsRows )
kc-M3	KILLED (3 failing: TestRC710P2_StatusRuleDisableBeforeLoadAgrees TestRC710P4_SplitBatchesEndWithTheDocument TestRC710P4_SplitBatchesEndWithTheDocument/status_rule )
kc-M4	KILLED (6 failing: )
kc-M5	KILLED (3 failing: TestRC710P7_NonBatchDocumentKeepsItsContributionKey TestRC710P7_NonBatchDocumentKeepsItsContributionKey/rule3_drop_without_the_key TestRC710P7_NonBatchDocumentKeepsItsContributionKey/status_rule )
kc-M6	KILLED (5 failing: TestRC710P10_NoContributionFallbackFollowsStatus TestRC710P10_NoContributionFallbackFollowsStatus/row_gone TestRC710P10_NoContributionFallbackFollowsStatus/status_0 TestRC710P7_NonBatchDocumentKeepsItsContributionKey TestRC710P7_NonBatchDocumentKeepsItsContributionKey/status_rule )
kc-M7	KILLED (4 failing: TestRC710P10_NoContributionFallbackFollowsStatus TestRC710P10_NoContributionFallbackFollowsStatus/status_null TestRC710P11_CompletionWinnerClassification TestRC710P11_CompletionWinnerClassification/status_null_is_completed_with_its_event_variants )
kc-M8	KILLED (4 failing: TestRC710P11_CompletionWinnerClassification TestRC710P11_CompletionWinnerClassification/status_1_is_completed_with_its_event_variants TestRC710P11_CompletionWinnerClassification/status_null_is_completed_with_its_event_variants TestRC710P9_CompletionWithoutWikiVariantDoesNotMergeItsRows )
kc-M9	KILLED (4 failing: TestRC710P12_GetManyReadsInBoundedSearches TestRC710P12_GetManyReadsInBoundedSearches/engine_201_ids_make_two_searches TestRC710P12_GetManyReadsInBoundedSearches/engine_duplicates_are_asked_once TestRC710P12_GetManyReadsInBoundedSearches/engine_exactly_200_ids_make_one_search )
```
