# Review — eb8371ff0 fix(dao): dataset access follows the fork's membership rule

Reviewer: codex gpt-6.1-sol (profile: default), findings verified by the orchestrating reviewer against the code.
Scope: `git show eb8371ff0` (`internal/dao/kb.go` Accessible / GetKBByIDAndUserID / GetKBByNameAndUserID,
fixture changes in 5 test files, rebase note L29). The sibling-helper sweep requested by the invoker is reported
separately below; those findings are pre-existing and outside the diff.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High (pre-existing, outside diff) | `internal/service/dataset/update.go:411-440` (query at `:430-432`), called from `:177` | `lockAccessibleDatasetForUpdate` admits a non-owner to a `team` dataset with any `status=1` membership, without the role or tenant-status conditions. `UpdateDataset` (`:31`) and its handler (`internal/handler/dataset.go:394-460`) run no other access check, so the commit's fix does not reach the dataset update path. Scenario: AddMember writes `role=invite,status=1` (`internal/service/tenant.go:931-937`); before accepting, the invitee sends `PUT /api/v1/datasets/{id}` and renames or reconfigures the owner's team dataset. A `normal` member of a disabled tenant gets through the same way. The fork rejects both through `get_kb_by_id` -> `accessible` (`vision_sidecar/vendor/api/apps/services/dataset_api_service.py:576-578`). | Add the same predicate to the locked membership query (join `tenant`, `user_tenant.role = 'normal'`, `tenant.status = '1'`), or share one membership predicate with `Accessible`. Pin it with an invited-user and a disabled-tenant update test. | VERIFIED |
| 2 | Medium (pre-existing, outside diff) | `internal/service/connector.go:275-287` | `canAccessConnector` grants connector access through `FilterByUserIDAndTenantID` (`internal/dao/user_tenant.go:86-93`: status only). The fork's `ConnectorService.accessible` (`vision_sidecar/vendor/api/db/services/connector_service.py:139-160`) uses `get_joined_tenants_by_user_id` (role `normal`, valid tenant). It guards GetConnector, accessible, DeleteConnector, UpdateConnector, RebuildConnector, ResumeFailedSync and ListLog (`connector.go:349,386,951,991,1082,1159,1292`). Scenario: an invited-but-not-accepted user, or a member of a disabled tenant, reads, updates or deletes the tenant's connectors. | Use `TenantDAO.GetJoinedTenantsByUserID` (or the shared predicate). | VERIFIED |
| 3 | Medium (pre-existing, outside diff) | `internal/service/chat_channel.go:139-162` (list at `:152`) | `ChatChannelService.accessible` uses `GetTenantIDsByUserID` (`internal/dao/user_tenant.go:76-83`: status only). The fork's `ChatChannelService.accessible` (`vision_sidecar/vendor/api/db/services/chat_channel_service.py:69-90`) uses `get_joined_tenants_by_user_id`. Same scenario as #2 for chat channels. | Same as #2. | VERIFIED |
| 4 | Low | `internal/dao/kb.go:540-564` with `:345-373` | `Accessible` returns `false` on any DB error, so the new `GetKBByIDAndUserID` / `GetKBByNameAndUserID` return an empty list with a nil error when the membership query fails. Before this commit the join's error was returned and `ListDatasets` (`internal/service/dataset/crud.go:497-514`) answered "database operation failed"; now it answers "lacks permission". Fail-closed, so not a security issue, but a transient DB fault is reported as an authorization denial. The fork's `accessible` raises on DB errors. | Optional: have the lookups distinguish a query error from a denial (e.g. an internal `accessible` that returns `(bool, error)`). | VERIFIED |
| 5 | Low (test gap) | `internal/dao/kb_test.go` (new `TestKnowledgebaseDAO_GetKBByUserFollowsAccessible`) | No case pins the `GetKBByNameAndUserID` loop: two valid datasets with the same name where the first is inaccessible and the second accessible (the fork returns the accessible one). A mutation that checks only the first row (e.g. `Limit(1)` before the loop) would pass every current case. There is also no case of a user who is a `normal` member of several tenants. | Add the duplicate-name case. | VERIFIED |

## Divergences that are not defects (sibling sweep, informational)

The fork itself uses broader membership rules for these, so Go is equal to or stricter than the fork:

- `internal/dao/memory.go:395-423` (`MemoryDAO.Accessible`, status `1` only). Fork `_memory_accessible`
  (`vision_sidecar/vendor/api/apps/services/memory_api_service.py:51-60`) uses `get_user_tenant_relation_by_user_id`
  (`user_service.py:340-342`, no status or role filter). Go is stricter.
- `internal/dao/user_canvas.go:166-189` with tenant IDs from `GetTenantIDsByUserID` (`internal/service/dataset/helpers.go:451`,
  `internal/service/document/document_artifact.go:245`, `internal/service/agent*.go`). Fork `UserCanvasService.accessible`
  (`canvas_service.py:321-335`) uses unfiltered `UserTenantService.query(user_id=...)`. Go is stricter.
- Search, dialog and session listings (`internal/service/search.go:137,257`, `chat.go:153,1288`,
  `chat_session.go:183,250,716,1177`) use status-only memberships; the fork's equivalents use
  `UserTenantService.query(user_id=...)` (`search_api.py:111`, `dataset_api_service.py:1680,2078`). Not a dataset-access defect.

## Verified clean

- Rule parity: fork `KnowledgebaseService.accessible` (`knowledgebase_service.py:571-592`) is exists -> VALID -> owner
  (`kb.tenant_id == user_id`) -> `team` -> `get_joined_tenants_by_user_id` (`user_service.py:228-241`: user_tenant VALID,
  role NORMAL, `Tenant.status == VALID`). Go `Accessible` (`kb.go:345-373`) matches step for step. The owner path needs
  no `tenant` or `user_tenant` row, so an owner-only user keeps access.
- Lookups: `get_kb_by_id` (`knowledgebase_service.py:596-606`) = `get_by_id` + `accessible` (VALID required, also for
  the owner); `get_kb_by_name` (`:610-621`) = `query(name, status=VALID)` then the first accessible one. Go `kb.go:540-564`
  matches both, including "owner of a deleted dataset gets nothing".
- Roles: the fork writes only `owner` (signup), `invite` (`tenant_api.py:92`) and `normal` on accept (`tenant_api.py:173`);
  it never writes `admin`. Go AddMember writes `invite` (`internal/service/tenant.go:935`), AcceptInvite writes
  `normal` (`:986`), and `TenantRoleAdmin` is only read (`:919`). No legitimate member loses access. A user with
  accepted memberships in several tenants is still admitted to each, because the query is per `kb.TenantID`.
- Callers: the grep of all ~55 production call sites of `Accessible` / `GetKBByIDAndUserID` / `GetKBByNameAndUserID` shows
  that every one goes through `kbDAO.Accessible` (directly or via `dataset/permission.go:14`) with the request user's ID.
  The bodies were read only for the lookups and for the sites that pass a non-`userID` variable or resolve by name
  (dataset, document, chunk, chat, search, connector, tags, metadata, ingestion, embedding, handler `dataset`,
  `document`, `tenant`, `dify_retrieval_handler`, `mcp_retrieval`, `file_commit`, `dataset_artifact`, agent
  `universe_a_wrappers.go:436`). None relies on the looser rule. Each matches a fork call of `accessible` / `get_kb_by_*`
  (for example `dataset_api_service.py:847-852`, `dify_retrieval_api.py:254-257`). Callers that pass a `tenantID`
  variable (`chat.go:394`, `dataset/metadata.go:73,102`) pass the caller's own ID, as the fork's SDK paths do
  (`@add_tenant_id_to_kwargs`). API-token requests: the owner shortcut is unchanged by the diff, so token access to owned
  datasets behaves as before.
- Fixtures: `setupHandlerAccessDB` (`internal/handler/document_test.go:1161-1194`, `ds-1` permission `team`),
  `insertTestKB` (permission `team`), `setupDocumentPermissionDB` and `insertAggregateTagsMembership` still exercise
  the non-owner team path with an accepted (`normal`) member and a valid tenant row; `Tenant.Status` and
  `UserTenant.Status` default to `'1'` (`internal/entity/tenant.go:40`, `user_tenant.go:26`). The two retrieval fixtures in
  `production_chain_fixes_test.go` passed before only because of the bug fixed here (owner row for a foreign tenant,
  permission `me`). Their subject is query normalisation, and the owner shape keeps it. No assertion was weakened.
- SQL: `Table("user_tenant").Joins("INNER JOIN tenant ON tenant.id = user_tenant.tenant_id")` with fully qualified
  predicates and `Count` is portable across MySQL, PostgreSQL and SQLite (`tenant` and `user_tenant` are not reserved;
  only `user` is reserved on PostgreSQL, and this query does not use it). It was not run against MySQL or PostgreSQL in this review.
- L29 (`docs/develop/go_lab_rebase_prompt.md:1091-1107`): its description of the changed helpers, the caller list
  (connectors do call `kbDAO.Accessible`, `internal/service/connector.go:1092`), the pins and the "never creates admin"
  claim are accurate. It covers the two lookups and `Accessible` only. Finding #1 shows that not every dataset
  authorization path goes through them; if #1 is fixed, L29 should name the update path too.
- Lab contracts: the diff adds no runtime dependency on `/home/jo/rf/ragflow_p1`, no sidecar mutation path and no
  untagged external-service test. The new tests use in-memory SQLite (unit tier).

## Tests touched

`internal/dao/kb_test.go` (2 pins), `internal/handler/document_test.go`, `internal/service/document/document_test.go`,
`internal/service/dataset/tags_aggregate_test.go`, `internal/agent/component/production_chain_fixes_test.go`.
This review ran no Go tests. The invoker reported 26 packages green under `build.sh --test`, and that mutations
removing the role check, the tenant-status check or the lookups' `Accessible` call each fail.

## Verdict

SHIP WITH FIXES. eb8371ff0 is correct against the fork, and its pins catch the regressions that matter. The fixes
are follow-ups outside the diff. #1 (dataset update bypass, same rule, write path) should land before dataset
authorization is called fork-equivalent. #2 and #3 are the same class of gap for connectors and chat channels.
#4 and #5 are optional.
