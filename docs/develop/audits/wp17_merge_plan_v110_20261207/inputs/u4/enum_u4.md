# U4 enumeration: D8 callers, M3, fork `/retrieval` access (2026-12-09, lead; draft for review)

Tree: `wp17/merge-v110` at `4d904b8ed` (T5), worktree `/home/jo/rf/ragflow_go-wp17`. `internal/permission` is
byte-identical to `v1.1.0`. Rulings: PLAN §1 D8, §8 "RV review r1" (RV-1 (a)-(e), RV-2, RV-3), §7 U4. Every line
below is lead-read at T5 unless marked.

## 1. M3 (two hunks, step 1 done)

`step1_m3_at_tag.md`: both hunks at the tag, 0 upstream tests broken in `permission`, `service/dataset`,
`service/document`; owner-path reach control red (40+ tests); listing-arm reach control red (5 tests); merged-tree
full unit tier with M3 overlaid: rc 0, 189 `ok`, 0 FAIL.

## 2. Callers of the fork join rule (`AccessibleE`, `Accessible`, `IsJoinedTenant`)

`codegraph callers` at HEAD (U1 `u1_access.md:97`) and `grep` at T5 agree: these are all the production sites.
`GetJoinedTenantIDsByUserID` (`dao/user_tenant.go:99`) has **no** production caller at T5 (lab-only, absent at the tag).

| # | Site (T5) | What it decides | Arg in the user slot | ctx identity today | New call | Notes |
|---|---|---|---|---|---|---|
| C1 | `forkquery/route/store.go:89-91` `DBStore.Accessible(ctx, kbID, userID)` | dataset read | the caller's user id | none on `/retrieval` (fork's own `Authenticate`); request identity on adapter entrants | `datasetReadable(ctx, s.DB, kbID, userID)` (§3) | callers: `route.go:433` (`Shell.serve`), `handler.go:127` (`Handler.Upstream`), `service/dataset/fork_embedding_check.go:173` |
| C2 | `forkquery/registry.go:396` `Registry.Recheck` | dataset read, before Go releases the response | `e.UserID` (the delegation's user) | the `Shell.serve` ctx (its only caller is `route.go:785`) | `datasetReadable(ctx, r.db, ds.ID, e.UserID)` | Chat delegations (`service/chat_fork.go:185`, `Documents: nil`) are registered but never rechecked: `Recheck` has one production caller. Unchanged. |
| C3 | `forkquery/route/store.go:240-242` `DBStore.JoinedTenant(ctx, userID, tenantID)` ← `models.go:217` | may a dataset's tenant use a model of another tenant's provider | `kb.TenantID` (tenant-to-tenant, RV-1 (e)) | must not be the caller's | `CheckResource(Model{model.ID}, Use)` under `WithIdentity(ctx, tenantID, tenantID)` bound in the store method (RV-1 (e)) | see §4 for the rule mapping |
| C4 | `ingestion/forkrun/chatmodel.go:261` | the same question in the ingestor | `tenantID` of the run | none (ingestor, no request) | same as C3, through one shared helper | `ErrChatForeignProvider` stays the denial |
| C5 | `service/dataset/fork_embedding_check.go:173` `store.Accessible(ctx, datasetID, requester)` | dataset read for the fork embedding check | `requester`: both entrants pass the **authenticated user id** (`handler/dataset.go:1071` `user.ID` → `CheckForkEmbedding`; `handler/dataset.go:559` `userID` → `UpdateForkDataset` → `fork_routes.go:546` `forkEmbeddingGuard`). The `tenantID` parameter name is Python heritage. | request identity (`handler/auth.go:214`) | via C1 | function comment `:161` ("tenant_id") is corrected to "requester (user id)" |

Deleted once the callers move (lab-only, absent at the tag): `dao.KnowledgebaseDAO.Accessible`, `AccessibleE`
(`dao/kb.go:370-404`), `dao.UserTenantDAO.IsJoinedTenant` (`user_tenant.go:81-94`), `GetJoinedTenantIDsByUserID`
(`:96-108`), and their tests in `dao/kb_test.go`. `TenantDAO.GetJoinedTenantsByUserID` is the tag's and stays.
Test files that reference the deleted names or the old answers: `forkquery/route/{route,golden,upstream,retrieve}_test.go`,
`service/dataset/update_test.go`, `dao/kb_test.go`, `server/api/fork_retrieval_kind_test.go`.

## 3. The dataset helper and its error table

One function, in `forkquery` (imported by `route`; `service/dataset` reaches it through `route.Store`):

```go
// datasetReadable answers whether userID may read the dataset under the tag's checker.
func DatasetReadable(ctx context.Context, db *gorm.DB, kbID, userID string) (bool, error) {
    ctx = permission.WithIdentity(ctx, userID, permission.TenantIDFromContext(ctx))
    err := permission.NewDatabaseChecker(db).CheckResource(ctx, permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: kbID}, permission.OperationRead)
    ...
}
```

The helper binds its own `userID` argument: the caller's slot is authoritative, as it was for `AccessibleE`, and no
entrant has to attach first. `Shell.serve` still attaches the identity (RV-1 (c)) because the readable-set query reads
it from ctx.

| `CheckResource` result | Answer | Today (`AccessibleE`) |
|---|---|---|
| nil | `true, nil` | true |
| `ErrPermissionDenied`, `ErrMembershipNotFound` | `false, nil` | false |
| `ErrResourceNotFound` (missing row, or `status` not valid: `Active` false) | `false, nil` | false (`status = valid` filter) |
| `ErrUnauthenticated` (empty `userID`) | **error** | false (silent) |
| `ErrInvalidPermission` (incl. M6 "tenant has no active owner") | **error** | true or false (M6) |
| any other error (DB) | error | error |

An empty `userID` cannot reach C1 from `/retrieval` (`Authenticate` answers 401 first) or from the adapter entrants
(request identity). The error row makes a missing identity loud instead of a silent denial (the RV cross-row failure).

## 4. C3/C4: the tag's rule for a model of another tenant's provider

The tag decides model use with `tenantModelResource` (`permission/model_resources.go:134-145`): visibility tenant,
`TenantMember`, tenant operations `Read, Use`; the provider must be the tenant owner's (`modelQueryScope`,
`policy.go:235-253`). Mapping: `CheckResource(ResourceRef{Kind: ResourceKindModel, ID: model.ID}, OperationUse)` with
the identity bound to the dataset's tenant id. Same error table as §3 (`ErrResourceNotFound` → not joined).

Deviations recorded in L29 (they are D8's M-rows applied to providers): M1 (an admin or owner membership counts),
M2 (a feature-role id counts), M4 (no `tenant.status` join). Lab data: every tenant id equals its owner's user id, so the
identity is a real user row.

**Open for review:** whether `Model/Use` (resolves the provider owner) or a plain `CheckTenant(provider.TenantID,
TenantMember)` under the same identity is the closer match. `Model/Use` is proposed because it is what the tag's own
model lookups ask.

## 5. `/retrieval` access (RV-1, RV-2)

| Item | Site (T5) | Change |
|---|---|---|
| RV-2 token identity | `auth.go:70-86`, `store.go:276-284` `APITokenTenant` | becomes `APITokenUser`: `Pluck("user_id")`; NULL or empty → no user (same answer as an unknown token), as `service/user.go:820-823`. `UserByID` + `AccessToken` check unchanged. |
| Identity attach, upstream branch | `handler.go:96-140` `Handler.Upstream` | `ctx = permission.WithIdentity(ctx, userID, permission.TenantIDFromContext(ctx))` before the first `Accessible` (`:127`). With §3's helper this is belt-and-braces for `Accessible`; it is what the upstream retrieval it hands to needs. |
| Identity attach, fork branch | `route.go:395` `Shell.serve` | the same attach at the top (RV-1 (c)). Entrants per §8 RV-1 (c) table. |
| RV-1 (b) explicit ids | `route.go:479-495` | after the owned-set check: `route.Store.ReadableDocumentIDs(ctx, kbIDs, docIDs)` (→ `permission.ListReadableDocumentIDs(ctx, s.DB, …)`, RV-1 (e)); a valid id not in it → the existing message `"The datasets don't own the document " + id`. A non-valid owned id → `CheckResource(Document, Read)`: denied → same refusal; allowed → dropped (RV-1 (d)). |
| RV-1 (a) implicit | just before `s.retrieve` (`route.go:678`) | `ReadableDocumentIDs(ctx, kbIDs, nil)`. (1) empty → empty 200 (the `:474` shape), no delegation. (2) caller reads every document (readable count == valid count, and `CheckResource(Document, Read)` passes for each non-valid document) → `Documents` stays nil. (3) else the explicit list. |
| RV-1 (a)/(d) empty after drops | same | explicit ids all dropped → (a)1 empty 200. |
| Store additions | `store.go` `Store` interface | `ReadableDocumentIDs`, `DocumentCounts` (valid / non-valid ids per dataset), `DocumentReadable(ctx, docID)`; the SQLite fakes in route tests implement them on the real checker (SQLite DB, not mocks). |

## 6. Pins (one per cell; each with a mutant)

| Pin | Cell | Mutant |
|---|---|---|
| M3-a | creator of a private dataset who left the tenant: by-id read denied | drop hunk 1 |
| M3-b | same, team dataset: listing excludes it | drop hunk 2 |
| M3-c | document kind: document creator who left, by id: denied | hunk 1 without the document kind |
| M3-ctl | creator still a member: owner access (control) | — |
| M1 | admin of the tenant, team dataset: readable on the fork route | `TenantNormalMember` in the helper |
| M2 | feature-role member, team dataset: readable | — (tag's role map; pinned as a fact) |
| M4 | normal member of a disabled tenant, team dataset: readable | re-add the tenant join |
| M5 | tenant owner, member's private dataset: denied on the fork route | `kb.TenantID == userID` shortcut |
| M6 | dataset of a tenant with no owner row: error, not a denial | map `ErrInvalidPermission` to false |
| H-err | empty `userID` into the helper: error | map `ErrUnauthenticated` to false |
| C2 | Recheck after the membership is revoked: `ErrAccessRevoked` | Recheck without identity binding |
| C3/C4 | dataset tenant not a member of the provider tenant: lookup error / `ErrChatForeignProvider`; member: admitted | identity from ctx instead of `tenantID` |
| RV-2 | seeded `{tenant_id: owner, user_id: member}`: member on both routes; owner's private dataset denied on both; NULL/empty `user_id` → 401 | `Pluck("tenant_id")` |
| RV-x | upstream-profile `POST /api/v1/retrieval` through `retrievalByKind` on the real checker: served by upstream | drop the `Upstream` attach (with a helper that reads ctx) |
| RV-1 (a) | foreign-created doc in a private dataset excluded when implicit; empty readable set → 200, no delegation; full readability → `Documents == nil`; team member keeps access; one disabled doc → explicit list; zero-hit scroll edge and the 10000 cap edge | one mutant per branch |
| RV-1 (b)/(d) | foreign doc refused explicitly; foreign disabled id refused; readable disabled id dropped | — |
| L29 edges | owner = creator; tenant admin counts; document needs both checks; A1 `GetSession` | as listed |

## 7. Not in U4

- L29 doc and the L42 Identity bullet land in the same commit as the code (PLAN §7 preamble).
- `retrieval_nlp.go`, `dify_retrieval_handler.go`, `chunk.go` entrants: unchanged; they reach `Shell` with the request
  user (RV-1 (c) table).

## 8. Runs backing this record

- `build-wp17/u4-work/step1/`: `m3.log`, `deny.log`, `listmut.log`, `wp17_m3_unit.test.log`, `runs.out`.
