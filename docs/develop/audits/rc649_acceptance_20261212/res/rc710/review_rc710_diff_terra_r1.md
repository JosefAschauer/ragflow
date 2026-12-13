# RC-710 diff review, Terra r1

Reviewer: codex gpt-6.1-terra (profile: default; Codex 0.177.4, reasoning medium, read-only sandbox, exit 0, tree left untouched)
Scope: /home/jo/rf/ragflow_go-rc710, `git diff 4922fafa18 45e92594f9` (branch rc710/fix)
Raw log: review_rc710_diff_terra_r1.raw.log (final answer at the last `codex` block)
Tier: the invoker set Terra explicitly (operator rule 12-11, round 1) in place of the agent's regular-tier default.

## Impact checked (CodeGraph CLI impact/callers/callees/node in the worktree; _test.go grep for method values found none extra)

- processBatch: production caller processClaim; test harness callers (lifecycle, fence, rc653, rc672, rc710 pins, integration).
- prepareWikiContributionDiff: sole caller processBatch (consumer.go:895); output feeds selection and deleteMissingScopedWikiPages (consumer.go:1120).
- selectWikiPagesForMerge: sole caller processBatch (consumer.go:1045).
- LoadDocumentWikiPagesBySlugs: interface reader.go:78; production caller processBatch (consumer.go:1041); impls engineReader plus test readers fenceReader, rc672Reader, rc672WikiPageReader, rc710Reader.
- wikiContributionStore.GetMany: production caller selectWikiPagesForMerge; impls engine, memory, unconfigured stores and the recordingStore fake.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | internal/ingestion/knowledge_compile/wiki_contribution.go:596-600; rc710_pins_test.go:413-436 (P7) | Rule 3's drop direction (outside-batch doc whose stored contribution exists but lacks the key) has no pin; a mutant that keeps every row once a contribution exists survives P1-P13. Realistic input: x is recompiled with a new key k, its doc_completed is still in the backlog, and d's batch loads slug k. | Add one pin in rc710_pins_test.go: outside-batch x stored on another key, with a row on k; d's batch loads k; assert x is not on k's page. Then run the mutant. | VERIFIED by reading the code (the mutant was not run) |
| 2 | Low | internal/ingestion/knowledge_compile/rc653_u5_test.go:246-256 | `TestRC653S7/.../doc_completed_status_0` duplicates P11 `status_0_is_disabled` (rc710_pins_test.go:509-517). P11 asserts more: nothing stored, with a Wiki page. That breaks the repo's "prefer deletion" rule, and the enumeration says this cell was "rewritten as the P11 row". The parent name "CompletionAndDeletionKeepTheirEventClass" is now wrong because a completion no longer keeps its event class. | Delete the doc_completed_status_0 subtest. Rename S7 for the deletion cell that remains, for example `TestRC653S7_DeletionKeepsItsEventClass`. | VERIFIED |

### Answers

- Q1, rules 1-4: implemented in the design's order (wiki_contribution.go:539-606). A "dropped" doc (row gone, no doc_deleted) is in neither currentByDoc nor retractedSet. It falls to rule 3 (stored contribution) or rule 4 (row gone means not kept), and this batch commits nothing for it (commitWikiContributions gets currentByDoc and retractedDocIDs only, consumer.go:990/1399). This is consistent. Clean.
- Q2, D1: status 0 means disabled. Row gone with doc_deleted means deleted. Row gone without doc_deleted means dropped. NULL or any other status means completed. A completion winner keeps completionVariants and a status winner keeps nil (consumer.go:824-848). E1: only status and completion winners are queried (isStatusRead, consumer.go:799-813). E2: a read error returns the batch error (consumer.go:810-812), pinned by P11. Clean.
- Q3, forced keys: N4 adds both the key and its non-empty slug (wiki_contribution.go:514-521), so the other contributors' rows on that slug load and go through selection. Cleanup deletes only affected keys absent from the merge output (consumer.go:1613-1630). No case found where a forced key deletes a page whose rows survive selection. Cost E3 is accepted in the design. Clean.
- Q4, GetMany: ids are deduplicated before chunking (200), Limit equals the chunk length, and the filter matches Get (id, type_kwd, available_int). Rows are keyed by the decoded DocumentID and limited to requested ids, which is safe because Put requires DocumentID (wiki_contribution.go:224-226). A decode error fails the call. Clean.
- Q5: see findings 1 and 2.

### Note, pre-existing and not a finding

- An outside-batch doc whose last completion excluded wiki (P9) has its contribution deleted. If stale wiki rows remain, rule 4 keeps them while the status is not 0. The old status-filtered load did the same, and design N2(ii) accepts it, so it is not a regression.

## Tests touched
rc710_pins_test.go (new, replaces rc710_diag_test.go), rc653_u5_test.go, rc649_fence_test.go, deps_failfast_test.go, reader_test.go. None re-run, per the brief. The lead's gate results were taken as given.

## Verdict
APPROVE WITH FIXES (two Low items, both test-only; no production defect found).
