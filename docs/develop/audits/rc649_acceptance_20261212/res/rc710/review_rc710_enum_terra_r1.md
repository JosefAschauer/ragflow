# RC-710 churn enumeration: Terra r1 review

Reviewer: codex gpt-6.1-terra, reasoning effort high (profile: default). Codex app binary 0.177.4, `-s read-only`, cwd `/home/jo/rf/ragflow_go-rc710` at `4922fafa18`.
Runtime: 2026-12-13T11:19:03Z to 11:20:19Z (wall clock as logged), exit 0, 91,919 tokens.
Records: `review_rc710_enum_terra_r1_last.md` (Codex's last message), `review_rc710_enum_terra_r1_raw.log` (full stdout and stderr; `*.log` is gitignored, so check it with `git check-ignore` before committing).
Under review: `rc710_churn_enumeration.md` (128 lines), against `rc710_fix_design.md`.

Codex verdict: **REQUEST CHANGES**. After verification: **APPROVE WITH CHANGES**. All three findings hold against the code, and each is a correction to the document. None says a test listed as unaffected actually fails.

## Impact checked (Codex, re-checked by the agent)

- `NewConsumer`: Codex used CodeGraph callers (limit 100) and a literal search. The agent grep finds 15 `_test.go` files. The enumeration misses `rc644_qdrant_integration_test.go` and `rc649_retraction_test.go`. Tests that build `&Consumer{...}` by struct literal (`dataset_log_test`, `rebuild_variants_test`, `pr7_window_fix_test`, `structure_merge_test`, `wiki_merge_test`, `scheduler_test`) do not call `processBatch`, so they are out of reach.
- `processBatch`: Codex ran CodeGraph impact. The reached tests are the RC-653 status cells, RC-649 exit and F1c, and the RC-672 replaced cells.
- `documentWikiPageReader`: Codex found 5 implementers (`engineReader`, `fenceReader`, `rc672WikiPageReader`, `rc672Reader`, `rc710Reader`). That matches the enumeration, and the agent grep agrees.
- `wikiContributionStore`: Codex found 4 implementers (`unconfigured`, `engine`, `memory`, `recordingStore`). That matches the enumeration, and the agent grep found no other fake in any package.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
| --- | --- | --- | --- | --- | --- |
| 1 | Medium | rc710_churn_enumeration.md:17-23 | The NewConsumer census misses `rc644_qdrant_integration_test.go:115` (the `rc644Env.consumer` helper) and `rc649_retraction_test.go:31` (R6). | Add both rows with "none". Neither has a database. Both use plain `fakeReader`. Both process `doc_deleted` or `doc_disabled` batches only (rc644:205,214,290; R6:39). | VERIFIED (omission); unaffected outcome INFERRED |
| 2 | Medium (Codex: High) | rc710_churn_enumeration.md:47-49 | The constraint says "a batch whose winners are all `doc_deleted`/`doc_disabled`-by-event issues no query". On a database consumer, `doc_disabled` is a status event (`isStatusEvent`, consumer.go:681-683), so it is read today (consumer.go:797-811). An implementer who follows the line literally would break `TestRC653S2_DisabledWinnerReadsEnabled` (rc653_u5_test.go:173-181). | Restate it as design E1 does (rc710_fix_design.md:257): "a batch with neither status nor completion winners (i.e. only `doc_deleted` winners) issues no query". The `newExitHarness` part is correct. | VERIFIED |
| 3 | Medium | rc710_churn_enumeration.md:94-101, 120-127 | B4/B5 stay green under fold #5 only because `rc672Reader` hides the stored merged page (`LoadMergedWikiPages` and the slug load both return nil, rc672_u4b_qdrant_integration_test.go:31-39). B4 claims "an unchanged wiki contribution keeps its merged page" (:271). Once the key is forced affected, a forced re-merge that would delete or rewrite the page in production cannot be seen here. The guard silently stops exercising its claim. Separately, the integration verification list (:124-127) leaves out `rc672_u4b_qdrant_integration_test.go`, although :101 says to run B4/B5. | Record B4/B5 as "green, but no longer guards preservation under fold #5". Add a pin with a reader that serves the seeded merged page and the live page, or name the P-cell that covers it. Add `rc672_u4b_qdrant_integration_test.go` (B4, B5) to the integration list. | VERIFIED (fixture); production consequence INFERRED |

## Verified clean

- F1c analysis: the second completion is dropped before the empty product-load path. The enumeration records that loss, and the end-state assertions do not change. Confirmed by Codex.
- The `newExitHarness` constraint for delete-only batches is correct.
- Question (5): the only test that asserts the exact slug-load filter is the listed reversal at `reader_test.go:54-59`. `recordingStore` records `Put`/`Delete` only, so `GetMany` adds no recorded call.
- Interface implementer lists are complete.

## Tests touched

None run. This is a read-only review of a document, and every behavioural claim is INFERRED from source.

## Verdict

APPROVE WITH CHANGES. Fold #1 and #2 are wording or census fixes. #3 needs one coverage note, either a new pin or a named P-cell, and one line added to the verification list.
