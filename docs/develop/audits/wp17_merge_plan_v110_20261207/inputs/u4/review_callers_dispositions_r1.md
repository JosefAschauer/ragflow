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

**F2 against D8's flip condition** ("review finds another cell that grants read access across users"): **not hit as
a new cell.**
- RV-1 (a)2 is the ruled design: a nil scope means "the caller reads every document at check time". The worker query
  then runs over the whole dataset as it is at query time.
- So a foreign document added after the check is already inside the accepted window. F2 only widens that window to
  the gap between two reads in the same request, and the result is the same kind of exposure.
- **Optional hardening:** compare id sets instead of counts in `implicitScope`. Pluck the valid ids and require each
  one to be in the readable set. That shrinks F2 to the inherent window and adds no read. It was reported to the
  operator; it is not scheduled unless asked.

**Implementer risks without a disposition until now:**
- **Risk 3:** narrowed ids must match `idPattern`. Lab precheck: `document.id NOT REGEXP '^[A-Za-z0-9-]{1,64}$'` gives
  0 of 116. This is the fifth U13 precheck query.
- **Risk 11:** the RV-2 NULL scan fix is pinned on SQLite only, and the original bug was driver-level.
  **Named gap:** no MySQL integration cell covers `APITokenUser` NULL. The lab has 0 such tokens (precheck). Add the
  cell when `store_mysql_integration_test.go` is next touched, or at U14.

**Check carried to U13, from the lead's advisor pass:** upstream `RetrievalService.Retrieval` narrows to readable
documents **plus dataset-product ids** (`SplitRetrievalDocIDs`, `nlp/retrieval.go:115-156`: chunks whose `doc_id` is
the dataset id). RV-1 narrows to readable documents only.
- If fork-profile datasets hold chunks with `doc_id == kb_id`, a narrowed scope (a list, not nil) drops them
  silently.
- Before U13: check whether any fork writer stores such chunks, or count them in the lab's fork collections. If any
  exist, record an L29 edge or fix it before deploy.

**Round 2:** not needed. There are no code findings to fix.

**Carried to U13 (deploy preflight):** re-run the four precheck queries on the lab DB just before the deploy.

**Carried to U14:** the L29 edges for F1 and F2, and RV-3's status line in `go_lab_rebase_prompt.md:4856`.

**U4 closes with `a6ad1c9b9`.**
