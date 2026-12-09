# U4 enumeration, sol r2 dispositions (2026-12-09, lead) — the cap round

Review: `../../review_u4enum_sol_r2.md` (gpt-6.2-sol REVISE; the merging Claude reviewer ACCEPT-WITH-CHANGES).
r2 is the cap. The lead applied the changes below to `enum_u4.md` (r3 text) without another review round. The diff
review of the callers unit is bound to check each one (listed under "Binding on the callers diff review").

| # | Finding | Disposition |
|---|---|---|
| 1 | Collated dataset ids: a case or trailing-space variant answers `RefuseDatasetIDSpelling` today. Through the checker it would answer 102, because `datasetsByID[ref.ID]` misses (`database_source.go:326-331`, lead-verified) | **Accept (regression).** `DatasetReadable` reads the row by the request id first (the DB collation applies). No row → `false, nil`. Then it checks the **stored** `kb.ID`. The later spelling refusal (`route.go:707-711`) then answers as today. Pin on the MySQL integration tier (`wp17run.sh mysql`; SQLite does not collate); mutant: pass the request id to the checker. |
| 2 | Empty 200 before `Register` skips `Register`'s validation (for example vision generation −1 → today 100 `FailDelegation`) | **Accept (regression); no new ruling.** On an empty scope: `Register` with `Documents: nil` (`FailDelegation` on error, as today), then `Release(token)` (`registry.go:368`), then the `toc_enhance`/`use_kg` refusals, then the empty 200. No frame is sent. Every pre-worker answer keeps today's order. Pin: generation −1 plus an empty readable set → `FailDelegation`; mutant: skip the Register/Release pair. |
| 3 | The RV-1 (a)2 mutant ("count valid only") stays green | **Accept.** That mutant moves to the (a)3 unreadable-disabled cell. New (a)2 mutant: compare the readable count with the **total** (valid + non-valid) count → a readable disabled document forces a list → red. |
| 4 | `TestKnowledgebaseDAO_LookupsReportDatabaseErrors` calls `AccessibleE`/`Accessible` (`kb_test.go:224-235`). The mutants "back on `AccessibleE`" name a deleted method | **Accept.** The test loses its `AccessibleE`/`Accessible` lines; the other lookups it covers stay. The mutants become checker-fact overlays (F11): M1 → `datasetResource` `TenantRequirement: TenantNormalMember`; M4/M4-golden → `GetMembership` joins `tenant.status = valid`; C5 → the store method ignores the helper and returns true. |
| 5 | M3-err with a closed DB cannot go red | **Already resolved** in the M3 commit `a8a27c49d` (a gorm callback scoped to `GetMembership`; `m3_impl.md`). |
| 6 | C5 negative cell: on the update path, the `OperationShare` lock check refuses first (`update.go:741-762`) | **Accept.** The negative C5 cell goes through `CheckForkEmbedding` only. The update path keeps a positive (member admitted) cell. |
| 7 | The RV-1 scope pin checks only the frame | **Accept.** Also capture `Register.Documents`, and assert `FailScope` when the worker names an in-dataset document outside the narrowed scope. |
| 8 | M4-golden cannot use `runDeviation` (named refusals only) | **Accept (NIT).** A separate deviation class for checker answers; the case leaves `answeredByShell`. |
| 9 | `ListReadableDocumentIDs` returns nil on an empty result | **Accept (NIT).** §5 tests `len(...) == 0` and builds `[]string{}` explicitly. |

Disposition status: F1-F10 and F12 applied; F6 superseded by #2; F11 now applied through #4; F13 applied, with its
mutant gaps fixed by #3 and #6.

## Remaining risk (round-2 close)
- Regressions in the change (#1, #2): fixed in the design above, with pins. Verified only when the callers diff lands.
- Pre-existing, unchanged:
  - `Recheck` does not recheck per-document readability;
  - the status-blind visual-neighbour fetch;
  - the zero-hit scroll and the 10000 cap. These are recorded L29 edges, and U4 widens their trigger.

## Binding on the callers diff review
Each of #1-#4 and #6-#9 has its pin and a red mutant in the diff evidence. The reviewer checks the Register/Release
order (#2) and the collated-id path (#1) at the code.
