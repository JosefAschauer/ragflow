# U4 callers diff, astra r1 dispositions (2026-12-09, lead)

**Review:** `../../review_u4callers_astra_r1.md`, of the diff `66e460a7e..a6ad1c9b9` (wp17).
- **Verdict:** ACCEPT. Codex found no defects. Q1-Q7 are satisfied; the merging reviewer checked Q1-Q4 at the code.
- **The binding items (#1-#4, #6-#9, r3a):** each has its pin and a red mutant.
- **Serena guardrail:** the md5 of `.serena/project.yml` is unchanged in both checkouts after the run.

## Lab precheck (lead, read-only, lab MySQL `ragflow_go`, 2026-12-09)

| Query | Result |
|---|---|
| Documents with blank `user_id` and blank `created_by`, by dataset (F3) | 0 rows |
| Maximum documents per dataset (F1) | 55 |
| `api_token` rows with NULL or blank `user_id` (implementer risk 1) | 0 of 2 |
| Documents in a private dataset whose owner differs from the dataset owner (implementer risk 10) | 0 |

## Findings

| F | Disposition |
|---|---|
| 1 | **Record; no code change.** The per-dataset fallback of `ListReadableDocumentIDs` builds `IN` over every readable id, and a partly readable dataset sends that list into `Delegation.Documents` and the `Recheck` `IN`. This is the tag's checker; upstream does the same at `nlp/retrieval.go:195-200`. The lab maximum is 55 documents, far below the 65,535 placeholder limit. It becomes an L29 edge at U14, with this trigger: a lab dataset above about 10,000 documents, or an upstream `documentReadScope` implementer. |
| 2 | **Record as a known gap (Low, a narrow race in new code).** `implicitScope` reads the readable list and the counts separately, so a swap between the two reads can widen the scope to nil. `Recheck` does not recheck per-document readability; that is recorded and pre-existing. It becomes an L29 edge at U14, next to the `Recheck` document-branch note. Hardening (one read deciding "every valid document is readable") is optional and not scheduled. |
| 3 | **No action.** The lab has 0 documents with a blank owner. The deploy preflight (U13) repeats this query. If it returns rows, the lead decides between a data fix and a register entry before cutover. |
| H-blank | **Accept the correction.** The guard is not dead code: it runs before the row read, so a blank id stays a denial when the read fails. The guard stays. The implementer report (`build-wp17/u4-work/callers/impl_report.md`) was corrected. No repository text carried the wrong wording. |

**Round 2:** not needed. There are no code findings to fix.

**Carried to U13 (deploy preflight):** re-run the four precheck queries on the lab DB just before the deploy.

**Carried to U14:** the L29 edges for F1 and F2, and RV-3's status line in `go_lab_rebase_prompt.md:4856`.

**U4 closes with `a6ad1c9b9`.**
