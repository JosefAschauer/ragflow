# Review r1: ft1 implementation diff (F-T-1 status toggle leaves the TOC row alone)

Reviewer: codex gpt-6.1-sol (profile: default). Codex found no defect (verdict SHIP); findings 1-3 are in-model additions, each verified against the code.
Scope: `git -C /home/jo/rf/ragflow_go-ft1 diff` (base 4ec0a6fbd): wiki_refresh.go, document_toc_status_test.go. Read-only.

## Impact checked (in-model, codegraph CLI in the worktree)
- isTOCRow (wiki_refresh.go:112): only caller loadAvailabilityToggleChunkIDs.
- loadAvailabilityToggleChunkIDs (:69): only updateDocumentChunkAvailability.
- updateDocumentChunkAvailability (:39): BatchUpdateDocumentStatus (document_dataset_update.go:29), revertStatusToggle (:157), updateDocumentStatusOnly (document_parse.go:729), TestUpdateDocumentChunkAvailabilityTogglesFinalProducts (document_test.go:2787). All status writers; none may raise the TOC row.
- Other tests: grep toc_kwd in internal/service/document finds no test outside document_toc_status_test.go; TestUpdateDocumentChunkAvailabilityTogglesFinalProducts' fake rows carry no toc_kwd, so its expected id list is unchanged.

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | internal/service/document/document_toc_status_test.go:54 | Doc comment reads "defaults to ”)" (U+201D): gofmt's doc-comment formatter rewrote a typed `''` into a typographic quote, so the comment no longer says "empty string". | Write "defaults to an empty string" (or `""`). | VERIFIED (od -c shows 342 200 235) |
| 2 | Low | wiki_refresh.go:119-124 / test | The `[]string` branch and the whitespace-only string case are unpinned: a mutant dropping the `[]string` case or `TrimSpace` survives. No engine on the toggle path is known to return `[]string` (Qdrant/ES JSON → `[]any`, Infinity splitKeywordList → `[]interface{}`). | Either add a `[]string{"toc"}` row (and optionally `"  "`) to the pin, or drop the `[]string` case as unreachable. | VERIFIED (pin rows read) |
| 3 | Low | wiki_refresh.go:34-38 | updateDocumentChunkAvailability's doc comment lists the skipped rows (wiki staging, unknown-kwd) and omits the TOC row now skipped below. | Add "the TOC row" to the skipped list. | VERIFIED |

## Codex impact (confirms in-model)
CodeGraph impact/callers/callees plus Serena find_referencing_symbols: same three production writers; single-document paths UpdateDatasetDocument and UpdateForkDocument reach updateDocumentStatusOnly; revertStatusToggle re-runs the loader, so rollback skips the TOC row too. Wiki refresh does not call the loader (cleanup uses loadSourceChunkIDs).

## Verified clean
- Predicate matches amendment 1: TrimSpace non-blank string, []string / []any with a non-blank string element; nil, "", [] follow status.
- Projection: toc_kwd added to SelectFields. Qdrant keeps strings and []any; ES _source projection; Infinity column exists (conf/infinity_mapping.json:42, default "", "###" values come back as []interface{} through splitKeywordList, handled by the []any case); Vastbase schema.go:111. OceanBase/SeekDB rejecting undeclared projections already applies to compile_kwd (not introduced here). Lab engine is Qdrant.
- Pagination: the break uses len(result.Chunks) and Total, not len(ids), so skipping rows cannot end the loop early.
- Pin: rows cover T1 source-1/2, T2 toc-1, T3 blank-toc, T4 empty-list and null-toc, T5 tree-1, T6 wiki-1, T7 toc-list. The fake Search copies only SelectFields, so dropping toc_kwd from the projection fails toc-1/toc-list. Mutants N1-N3 recorded killed by the main agent.
- No other test in the package depends on the old re-enable-raises-TOC behaviour (grep toc_kwd; TestUpdateDocumentChunkAvailabilityTogglesFinalProducts rows have no toc_kwd).
- Fork rule (document_api_service.py:240-249 at 9b5b74784) excludes compile_kwd and toc_kwd; the Go compile_kwd divergence is the recorded out-of-scope upstream rule.
- Codex left source untouched (git status: only the two diff files; untracked .serena/ appeared in the worktree from Codex's Serena use).

## Tests touched
document_toc_status_test.go only (pin renamed and rewritten). Package run reported ok by the main agent; Codex could not run Docker.

## Verdict
SHIP WITH FIXES (three Low comment/pin items; none changes behaviour).
