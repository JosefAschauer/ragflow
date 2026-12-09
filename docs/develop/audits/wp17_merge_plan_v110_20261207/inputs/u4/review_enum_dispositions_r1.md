# U4 enumeration, sol r1 dispositions (2026-12-09, lead + advisor)

Review: `../../review_u4enum_sol_r1.md` (gpt-6.2-sol, 227 s, REVISE; 13 findings). The lead re-checked each finding
marked "verified" at the cited code. Round 2 is the cap.

## Ruling F1: C3/C4 stay on the fork's join rule as lab code (third named D8 exception)
- **Verified:** in CE the tag refuses every model provider of another tenant. `v1.1.0:service/model_factory.go:916-918`
  admits only when `allowSystemModelProviderForRoleDefault` returns true; `v1.1.0:service/stub.go:150-152` returns false.
  `modelQueryScope` (`policy.go:215-253`), which §4 cited, is the listing scope, not the runtime resolver.
- **Production has the admission:** `ragflow_p1:api/db/joint_services/tenant_model_service.py:646-651` admits a provider
  of a tenant joined via `get_joined_tenants_by_user_id(tenant_id)` (lead-read). This is the advisor's flip check, and it
  is not hit.
- **Options rejected:** `CheckTenant(…, TenantMember)` and `TenantNormalMember` would each be wider than both the fork and
  the tag: owner/admin roles or a disabled tenant would get another tenant's model credentials, with no source for that
  rule. `Model/Use` is rejected because no model id exists at the call site, and F3 shows three entrants put the
  authenticated user in that slot.
- **Ruling:** `UserTenantDAO.IsJoinedTenant`, `DBStore.JoinedTenant` (`route/store.go:240-242`) and
  `forkrun/chatmodel.go:261` stay unchanged, as lab code. This follows the D1/D7 pattern: production has it, so it is
  kept.
  - The R4 chat/image2text goldens and `TestJoinedTenantReadErrorIsAStoreError` do not move.
  - RV-1 (e)'s `JoinedTenant` bullet is moot.
  - L29 gets one line: CE upstream refuses this case; the lab keeps the fork's join rule.
  - **Flips if** production drops the admission.
- **Deletion list:** only `KnowledgebaseDAO.Accessible`, `AccessibleE` and `GetJoinedTenantIDsByUserID` go.
  `IsJoinedTenant` stays.
- **Operator:** not needed (no prod change, no push, nothing paid, no backfill).

## Red list with the callers on the checker (advisor item 1; answers F2)
Probe: M3 `policy.go` plus checker-backed C1/C2 (`build-wp17/u4-work/probe/{store,registry}.go`: `DBStore.Accessible`
and `Recheck` call `forkquery.DatasetReadable`, which binds its own `userID`, maps a blank id to false, maps
denied/no-membership/not-found to false, and returns any other error). These were overlaid read-only on
`ragflow_go-wp17` at `4d904b8ed`. C3/C4 were unchanged.

Run: `./... -v` gave rc 1 and 184 `ok` (`probe/unit.test.log`). Every red test maps to an M-row or a fixture gap:

| Red | Cause | Maps to |
|---|---|---|
| `TestGoldens/team_dataset,_tenant_disabled` | A normal member of a disabled tenant now passes the dataset check. The answer moves from 102 "don't own" to the model lookup (100 LookupError). | **M4**. The oracle file stays unchanged; this needs a Go-side deviation keyed by case name. |
| `TestRecheckReevaluatesAccess` (`forkquery`) | The fixture tenant has no owner `user_tenant` row, so the checker returns `ErrInvalidPermission` ("tenant has no active owner"). | **Fixture gap / M6.** Seed the owner row; a separate M6 pin keeps the error. |
| `TestUpstreamInaccessibleIDGoesToTheFork` (`route`) | Same cause: the fork route answers 100 "database read failed". | Fixture gap / M6 |
| `TestRetrievalByKind{OwnerAPIKeyIsUpstream, SessionTokenIsUpstream, MemberAPIKeyIsUpstreamAsTheMember, UpstreamAuthRefusalStops, ThroughTheRouter}` (`server/api`) | Same cause: the fixture tenants lack owner rows. | Fixture gap / M6. `MemberAPIKeyIsUpstreamAsTheMember` is also an RV-2 pin to rewrite under `api_token.user_id`. |

No red test is left unmapped, so D8's flip condition ("another cell that grants read access across users") is not hit.
Only one golden case moves. The R4 cases F2 listed belong to C3/C4, which stay unchanged under F1.

## Other findings
| F | Disposition |
|---|---|
| F2 | Answered by the probe above (exhaustive red list). `chatmodel_test.go` and `auth_test.go`: chatmodel does not move (F1); `auth_test.go` moves with RV-2. |
| F3 | **Accept.** §2 columns: C3's user slot also holds the authenticated user (`fork_embedding_check.go:190`, `fork_routes.go:282,723`). C1 entrants add `Upstream` and the forkeval jobs (`runner.go:549,666`). C4 also serves `abstain/command.go:399`. Columns only. |
| F4 | **Accept, verified** (`policy.go:654-656` `validResourceRef`). A blank or whitespace id maps to false in the helper (as in the probe). Pin it: the 102 answer stays. |
| F5 | **Accept, verified** (`route.go:664`). Fix one `docIDs` value before `params` is built, and pass that same slice to the registry, the frame, the params and `checkScope`. |
| F6 | **Accept, verified** (`route.go:770-775`). The empty 200 goes after the last pre-worker refusal. Every return between the worker call and `Recheck` that does not depend on worker output (`toc_enhance`, `use_kg`) is answered before the empty 200. The implementer reads that span and lists the returns. |
| F7 | **Accept.** When all explicit ids are dropped, the result is an empty non-nil list and the (a)1 empty 200, never nil. Pin plus mutant (`nil` instead of `[]string{}`). |
| F8 | **Accept, verified** (`permission/stub.go:37-39`: `isTenantRoleID` returns false in `!ee`). M2 is not a deviation in this build. Pin "feature-role member denied", and fix D8's deviation list in PLAN and L29. |
| F9 | **Accept.** With the helper binding its own argument, the `Upstream` attach has no observable effect. `retrievalByKind` authenticates separately (`fork_retrieval.go:263-275`, reviewer-cited). For r2: drop the `Upstream` attach from U4 as a PLAN-text deviation, and record that. The `Shell.serve` attach stays, because the readable set reads ctx. |
| F10 | **Accept.** Pin `Recheck` by calling it directly with a ctx whose user differs from `e.UserID`. Mutant: the helper reads the ctx identity. |
| F11 | **Accept.** M1/M4 come from `datasetResource` (`database_source.go:1021`, `TenantMember`) and `GetMembership` (no tenant join). Mutants target those facts, through a test-only fixture, or are dropped as "pinned as fact". |
| F12 | **Accept.** M3-b goes in `permission` against `QueryScope`; the listing-mutant run shows that the SQL arm is visible there. |
| F13 | **Accept.** Add a C5 pin on the real checker through `CheckForkEmbedding`. "One disabled doc" splits into a readable cell and an unreadable cell. |

## Next
- Revise `enum_u4.md` to r2 with the rows above, then run sol r2 (the cap).
- M3 is not blocked: brief the implementer now. Pins go in lab-only test files, and L29 lands in the same commit.
