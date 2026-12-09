# U4 enumeration: D8 callers, M3, fork `/retrieval` access (2026-12-09, lead; r3 = r2 plus the lead-applied sol r2 dispositions, `review_enum_dispositions_r2.md`, marked "(r3)"; review capped)

Tree: `wp17/merge-v110` at `4d904b8ed` (T5), worktree `/home/jo/rf/ragflow_go-wp17`. `internal/permission` is
byte-identical to `v1.1.0` at T5. M3 is committed separately (see §1); read `permission` line numbers at
`git show 4d904b8ed:<path>`. Rulings: PLAN §1 D8, §8 "RV review r1" (RV-1 (a)-(e), RV-2, RV-3), §7 U4, and the r1
dispositions (`review_enum_dispositions_r1.md`; F1 is a ruling). Every line below is lead-read at T5 unless marked.
**r2** applies the r1 dispositions; the changed parts are marked "(r2)".

## 1. M3 (two hunks, step 1 done; implemented alone)

`step1_m3_at_tag.md`: both hunks applied at the tag break 0 upstream tests in `permission`, `service/dataset` and
`service/document`. The owner-path reach control is red (40+ tests), and so is the listing-arm reach control
(5 tests). The merged tree's full unit tier with M3 overlaid: rc 0, 189 `ok`, 0 FAIL.

(r2) M3 is its own commit on `wp17/merge-v110` (brief `brief_m3_implementer.md`). It carries:
- the M3 pins in `internal/permission/m3_lab_test.go`;
- the L29 M3 bullet.

The pins are table-driven over four "left the tenant" shapes:
- no `user_tenant` row;
- an invalid-status row;
- an `invite` role;
- a role id that is no tenant role, invalid in `!ee`.

All four end in `ErrMembershipNotFound` (`database_source.go:38-81`, `policy.go:382-397`). The pins cover:
- by id, private and team;
- one write cell;
- the `QueryScope` SQL run directly;
- the document kind;
- by-id/listing parity;
- owner/admin/normal controls on a private dataset;
- a membership read error.

Fact (r2): `CheckResource(Document, …)` does not check the parent dataset. `documentResource`
(`database_source.go:1028-1045`) has its own owner, so the document cell can be killed inside `permission`.

## 2. Callers of the fork join rule (`AccessibleE`, `Accessible`, `IsJoinedTenant`)

`codegraph callers` at HEAD (U1 `u1_access.md:97`), `grep` at T5 and sol r1 (Impact checked) agree: these are all the
production sites. `GetJoinedTenantIDsByUserID` (`dao/user_tenant.go:99`) has **no** production caller at T5. It is
lab-only and absent at the tag.

| # | Site (T5) | Decides | Arg in the user slot | ctx identity today | U4 change |
|---|---|---|---|---|---|
| C1 | `forkquery/route/store.go:89-91` `DBStore.Accessible(ctx, kbID, userID)` | dataset read | the caller's user id | (r2) **none** on `/retrieval` (fork `Authenticate`), in `Handler.Upstream` (`handler.go:127`, local ctx) and in the forkeval jobs (`forkeval/jobs/runner.go:549,666`, `RetrieveLegs`, background ctx). Request identity on the adapter entrants and C5 | `forkquery.DatasetReadable(ctx, s.DB, kbID, userID)` (§3). Callers: `route.go:433` (`Shell.serve`), `handler.go:127` (`Handler.Upstream`), `service/dataset/fork_embedding_check.go:173` (C5) |
| C2 | `forkquery/registry.go:396` `Registry.Recheck` | dataset read, before Go releases the response | `e.UserID` (the delegation's user) | the `Shell.serve` ctx (its only caller is `route.go:785`) | `DatasetReadable(ctx, r.db, ds.ID, e.UserID)`. Chat delegations (`service/chat_fork.go:185`, `Documents: nil`) are registered but never rechecked. Unchanged |
| C3 | `forkquery/route/store.go:240-242` `DBStore.JoinedTenant` ← `models.go:217` | may the tenant use a model of another tenant's provider | (r2) `resolveModelConfig`'s `tenantID`. It is `kb.TenantID` at `route.go:613,623` and `fork_embedding_check.go:193`. It is the **authenticated user id** at `fork_embedding_check.go:190` (`requester`), at `fork_routes.go:282` (`CreateForkDataset`, from `handler/dataset.go:302`) and at `fork_routes.go:723` (`updateForkDatasetPass`, from `handler/dataset.go:559`) | n/a | (r2) **none: stays on `IsJoinedTenant` as lab code (F1 ruling, D8 third exception)** |
| C4 | `ingestion/forkrun/chatmodel.go:261` | the same question in the ingestor | `tenantID` of the run | none | (r2) **none (F1)**. Also serves `forkeval/abstain/command.go:399` |
| C5 | `service/dataset/fork_embedding_check.go:173` `store.Accessible(ctx, datasetID, requester)` | dataset read for the fork embedding check | `requester`: both entrants pass the **authenticated user id**: `handler/dataset.go:1071` `user.ID` → `CheckForkEmbedding`, and `handler/dataset.go:559` `userID` → `UpdateForkDataset` → `fork_routes.go:546` `forkEmbeddingGuard`. The `tenantID` parameter name is Python heritage | request identity (`handler/auth.go:214`) | via C1. The function comment at `:161` ("tenant_id") becomes "requester (user id)" |

(r2) **Deleted** once C1/C2 move (lab-only, absent at the tag):
- `dao.KnowledgebaseDAO.Accessible` and `AccessibleE` (`dao/kb.go:370-404`), with their tests
  `TestKnowledgebaseDAO_Accessible` and `TestKnowledgebaseDAO_AccessibleEReturnsDatabaseErrors` (`dao/kb_test.go:103,149`),
  and the `AccessibleE`/`Accessible` lines of `TestKnowledgebaseDAO_LookupsReportDatabaseErrors` (`:224-235`; the test
  stays for its other lookups) (r3, sol r2 #4);
- `UserTenantDAO.GetJoinedTenantIDsByUserID` (`user_tenant.go:96-108`) with `TestUserTenantDAO_GetJoinedTenantIDsByUserID`
  (`kb_test.go:205`).

**Kept (F1):**
- `UserTenantDAO.IsJoinedTenant` and `TestUserTenantDAO_IsJoinedTenant`;
- `DBStore.JoinedTenant` and `TestJoinedTenantReadErrorIsAStoreError`;
- the R4 chat/image2text goldens.

`TenantDAO.GetJoinedTenantsByUserID` is the tag's and stays.

(r2) **Test files that move** (the probe red list, dispositions §"Red list"):
- `route/golden_test.go`: one case, `team dataset, tenant disabled` (M4). The oracle file stays unchanged. A Go-side
  deviation set keyed by case name cites L29 and expects the checker's answer: the request passes the dataset check
  and is answered by the model lookup (100 LookupError in the probe).
- Seven tests whose fixture tenant lacks its owner `user_tenant` row. Seed the owner row in each fixture; M6 keeps a
  pin of its own.
  - `forkquery` `TestRecheckReevaluatesAccess`;
  - `route` `TestUpstreamInaccessibleIDGoesToTheFork`;
  - `server/api` `TestRetrievalByKind{OwnerAPIKeyIsUpstream, SessionTokenIsUpstream, MemberAPIKeyIsUpstreamAsTheMember,
    UpstreamAuthRefusalStops, ThroughTheRouter}`. `MemberAPIKeyIsUpstreamAsTheMember` is also rewritten for RV-2
    (`api_token.user_id`).
- RV-2: `route/auth_test.go:31` (the `APITokenTenant` fake) is renamed with the store method.

The `Store.Accessible` overrides in `fork_embedding_check_test.go:397` and `fork_embedding_guard_test.go:207` stay
(the method stays). `service/dataset/update_test.go` is not affected: r1 listed it, but its match is
`IsConnectorNotAccessibleErr`.

## 3. The dataset helper and its error table

One exported function in `forkquery` (imported by `route`; `service/dataset` reaches it through `route.Store`). The
probe's version is `build-wp17/u4-work/probe/registry.go:430-444`:

```go
// DatasetReadable answers whether userID may read the dataset under the tag's checker.
func DatasetReadable(ctx context.Context, db *gorm.DB, kbID, userID string) (bool, error) {
    if strings.TrimSpace(kbID) == "" {
        return false, nil // (r2, F4) the 102 answer stays
    }
    // (r3, sol r2 #1) read the row by the request id (DB collation applies); no row → false, nil;
    // then check the stored kb.ID, so a collated variant reaches the route's spelling refusal as today.
    ctx = permission.WithIdentity(ctx, userID, permission.TenantIDFromContext(ctx))
    err := permission.NewDatabaseChecker(db).CheckResource(ctx, permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: kbID}, permission.OperationRead)
    ...
}
```

The helper binds its own `userID` argument. The caller's slot is authoritative, as it was for `AccessibleE`, so no
entrant has to attach an identity first.

(r2) The ctx tenant can be empty (Upstream, forkeval). In `permission`, only the MCP read scope reads the ctx tenant
(`policy.go:310`). The dataset and document checks and `ListReadableDocumentIDs` read only the user.

| Input / `CheckResource` result | Answer | Today (`AccessibleE`) |
|---|---|---|
| (r2) blank or whitespace **`kbID`** (checked before the checker; it would answer `ErrInvalidPermission`, `policy.go:594-595, 654-656`) | `false, nil` | false (not found) |
| nil | `true, nil` | true |
| `ErrPermissionDenied`, `ErrMembershipNotFound` | `false, nil` | false |
| `ErrResourceNotFound` (missing row, or `status` not valid) | `false, nil` | false (`status = valid` filter) |
| empty **`userID`** → `ErrUnauthenticated` | **error** | false (silent) |
| `ErrInvalidPermission` (incl. M6 "tenant has no active owner", `database_source.go:993-995`) | **error** | true or false (M6) |
| any other error (DB) | error | error |

The two blank inputs are kept apart. A blank dataset id keeps the old denial (102 "You don't own the dataset ."). An
empty user id is an error. No entrant can produce an empty user id: `/retrieval` answers 401 first, and the adapter
entrants carry the request identity. The error row makes a missing identity loud instead of a silent denial (the RV
cross-row failure). On `/retrieval` an error becomes HTTP 200 `code 100` "a database read failed" (`route.go:84-94`).
In `Handler.Upstream` an error makes the request fall through to the fork route (`handler.go:127-129`).

## 4. C3/C4: unchanged (r2, F1 ruling)

Under CE, the tag refuses every model provider of another tenant (`v1.1.0:service/model_factory.go:916-918`;
`stub.go:150-152` returns false). Production admits a joined tenant's (`tenant_model_service.py:646-651`). The lab
keeps the fork's join rule at C3/C4 as lab code: the third D8 exception, PLAN §1 D8. L29 gets one line:
"CE upstream refuses this case; the lab keeps the fork's join rule (`IsJoinedTenant`)". This flips if production
drops the admission. RV-1 (e)'s `JoinedTenant` bullet is moot.

(r2) The D8 deviation list loses M2. In `!ee` a feature-role id is no membership (`permission/stub.go:37-39`), so a
feature-role member is **denied**, as in the fork. PLAN §1 D8 and L29 drop M2 as a deviation, and §6 pins the
denial.

## 5. `/retrieval` access (RV-1, RV-2)

| Item | Site (T5) | Change |
|---|---|---|
| RV-2 token identity | `auth.go:70-86`, `store.go:276-284` `APITokenTenant` | Becomes `APITokenUser`: `Pluck("user_id")`. NULL or empty → no user, the same answer as an unknown token (as `service/user.go:820-823`). `UserByID` and the `AccessToken` check are unchanged. |
| (r2, F9) Identity attach, upstream branch | `handler.go:96-140` `Handler.Upstream` | **None.** The helper binds its own `userID`, and `retrievalByKind` authenticates separately (`server/api/fork_retrieval.go:263-275`), so an attach here has no observable effect. This is a PLAN-text deviation: §1 D8, the §7 U4 row and §8 "Cross-row" named this attach. The r2 commit of this record amends those PLAN lines. |
| Identity attach, fork branch | `route.go:395` `Shell.serve` | `ctx = permission.WithIdentity(ctx, userID, permission.TenantIDFromContext(ctx))` at the top (RV-1 (c)). `ReadableDocumentIDs` reads the user from ctx. Entrants as in §8 RV-1 (c). |
| RV-1 (b)/(d) explicit ids | `route.go:479-495` | After the owned-set check: `route.Store.ReadableDocumentIDs(ctx, kbIDs, docIDs)` (→ `permission.ListReadableDocumentIDs(ctx, s.DB, …)`, RV-1 (e)). A valid id not in the result → the existing message `"The datasets don't own the document " + id`. A non-valid owned id → `Store.DocumentReadable(ctx, id)` (`CheckResource(Document, Read)`): denied → the same refusal; allowed → dropped (RV-1 (d)). (r2, F7) If every id is dropped, the scope is `[]string{}` (non-nil, empty). It never falls back to nil or to the implicit branch. |
| RV-1 (a) implicit (`document_ids` empty or absent) | computed just before `s.retrieve` (`route.go:678`), after every refusal at `:504-677` | `ReadableDocumentIDs(ctx, kbIDs, nil)`: (1) `len == 0` → scope built as `[]string{}` explicitly (the call returns nil when empty; r3, sol r2 #9); (2) the caller reads every document (readable count == valid count, and `DocumentReadable` passes for each non-valid document) → scope `nil`; (3) else the readable ids. |
| (r2, F5) One scope, four consumers | `route.go:664, 678, 723-730, 782` | The final scope (`nil`, `[]string{}` or a list) is computed once before `s.retrieve`. It is set as `params.DocIDs`, and the same slice is passed as `retrieve`'s `docIDs`. That value goes to `Register` (`Documents`, `:723-724`), the frame (`Documents`, `:730`) and `checkScope` (`:782`). The worker requires `params.doc_ids == documents` (`canonical_query.py:282-283`). The `params` literal at `:658-669` keeps `docIDs`. The scope is assigned to `params.DocIDs` after the `:675-677` model-endpoint refusal, so no refusal changes order. |
| (r2, F6) Where the empty 200 is answered | `retrieve`, after the dataset loop (`:698-721`: refusals at `:710` spelling, `:712` store, `:719` frameKB) and **before** `Register` (`:723`) | On a scope of `[]string{}`: (r3, sol r2 #2) first `Register` with `Documents: nil` (its validation; on error `failed(FailDelegation)` as today), then `Release(token)` (`registry.go:368`); then `tocEnhance` → `refused(RefuseTocEnhance)`, then `useKG` → `refused(RefuseUseKG)`. Today both are refused unconditionally after the worker (`:770-775`), so these requests keep their answers. Otherwise the route's empty 200 (the `:474` shape `{"total": 0, "chunks": [], "doc_aggs": {}}`), with no delegation. Metadata enrichment (`:779`) refuses only when chunks read it, so an empty answer refuses nothing. Worker exceptions need a worker call and do not apply. |
| Store additions | `store.go` `Store` interface | `ReadableDocumentIDs`, `DocumentCounts` (valid and non-valid ids per dataset), `DocumentReadable(ctx, docID)`. The SQLite fakes in the route tests implement them on the real checker (a SQLite DB, not mocks). |

(r3a, lead, 2026-12-09, while briefing the callers unit; binding on its diff review):
- **Stored dataset ids for the readable set.** (Mechanism corrected after the callers diff: the implementer and astra
  r1 found that no policy implements `documentReadScope`. So `ListReadableDocumentIDs` takes its per-dataset
  fallback (`permission/query_scope.go:118` ff.), which runs the checker on the request id. That id misses the
  checker's by-id lookup, the same lookup sol r2 #1 names. The batch grouping branch at `:76-118` that was first
  cited here is not reached in this build. The conclusion stands either way.) So a case or trailing-space dataset id
  gets a wrong readable-set answer: empty, or an error. With explicit
  `document_ids`, RV-1 (b) would then answer 102 "don't own the document" before the spelling refusal at
  `route.go:707-711` (the same class as sol r2 #1). `ReadableDocumentIDs`, `DocumentCounts` and the per-document
  checks therefore take the stored ids of the `KnowledgebasesByIDs` rows (`route.go:442`), never the request
  spelling. H-coll gets a second cell with explicit `document_ids` (and a third with none): both answer
  `RefuseDatasetIDSpelling`, as today.
- **Release is already deferred.** `retrieve` defers `Release(token)` right after `Register` (`route.go:723-727`).
  On the empty scope the route registers with `Documents: nil` (validation, plus the entry kept until the deferred
  `Release`), then refuses `toc_enhance`/`use_kg`, then answers the empty 200. It sends no frame. `Register`
  (`registry.go:156-269`) only validates and stores the entry; `Release` (`:368-372`) deletes it.
- **§6 RV-1 (d)-all** is corrected to the empty-scope path (no frame, delegation released).

Not ruled, unchanged (r2): `Recheck`'s document branch (`registry.go:404-425`) checks only that each delegated
document still exists. It does not recheck document readability, as at T5. The dataset recheck (C2) covers a revoked
membership.

## 6. Pins (one per cell; each with a mutant that edits shipped code)

(r2) Each mutant names the code it edits and why the pin goes red. "Fact" means no single shipped-code edit flips
the cell; the pin stays as a regression guard.

| Pin | Cell | Mutant → why red |
|---|---|---|
| M3-* | see §1 and `brief_m3_implementer.md` (shapes × by id / write / `QueryScope` / document / parity / controls / read error) | per the brief's table |
| M1 | admin of the tenant, team dataset: readable on the fork route | (r3) overlay `datasetResource` with `TenantRequirement: TenantNormalMember` → the admin is denied |
| M2 | (r2, F8) feature-role member, team dataset: **denied** (CE) | `permission/stub.go` `isTenantRoleID` returns true → the role resolves to normal and the read is admitted |
| M4 | normal member of a disabled tenant, team dataset: readable | (r3) overlay `GetMembership` with a `tenant.status = valid` join → denied |
| M4-golden | `TestGoldens/team_dataset,_tenant_disabled` answered per the Go deviation set (L29), in its own class for checker answers (not `runDeviation`), and removed from `answeredByShell` (r3, sol r2 #8) | (r3) the same `GetMembership` overlay → 102 "don't own" again, and the deviation expectation fails |
| H-coll | (r3, sol r2 #1) MySQL integration tier: a case or trailing-space variant of a readable dataset id → `RefuseDatasetIDSpelling`, as today | `DatasetReadable` passes the request id to the checker → 102 |
| M5 | tenant owner, a member's private dataset: denied on the fork route | add `kb.TenantID == userID → true` in `DatasetReadable` → admitted |
| M6 | dataset of a tenant with no owner row: error (code 100), not a denial | map `ErrInvalidPermission` to `false, nil` in `DatasetReadable` → 102 |
| H-blank | (r2, F4) `dataset_ids: [""]` and `["  "]`: 102 "You don't own the dataset …" | remove the blank-`kbID` guard → `ErrInvalidPermission` → 100 |
| H-err | empty `userID` into `DatasetReadable`: error | map `ErrUnauthenticated` to `false, nil` → no error |
| C2 | (r2, F10) `Registry.Recheck` called directly. The ctx user is a still-readable member, `e.UserID` is the revoked user. Before revocation: nil (control); after: `ErrAccessRevoked` | `DatasetReadable` without its own bind (reads the ctx identity) → the ctx member passes → nil. Second mutant: `Recheck` skips the dataset loop → nil |
| C5 | (r2, F13; r3, sol r2 #6) on the real checker: through `CheckForkEmbedding`, a non-member's request for another user's private dataset is refused (on the update path the `OperationShare` lock refuses first, `update.go:741-762`). Through `CheckForkEmbedding` and `UpdateForkDataset`, a team member is admitted | store method ignores the helper and returns true → the non-member is admitted |
| C1-bg | (r2) forkeval `RetrieveLegs` with a background ctx (no identity, no tenant) on the real checker: the run's user reads the dataset, and the readable set is computed | remove the `Shell.serve` attach → `ReadableDocumentIDs` answers `ErrUnauthenticated` → error |
| RV-2 | seeded `{tenant_id: owner, user_id: member}`: the member on both routes; the owner's private dataset denied on both. NULL or empty `user_id` → 401 | `Pluck("tenant_id")` → the owner → admitted. For the NULL cell: fall back to `tenant_id` when `user_id` is blank → 200 |
| RV-x | (r2, F9) an upstream-profile `POST /api/v1/retrieval` through `retrievalByKind` on the real checker is served by upstream (the PLAN cross-row pin) | `DatasetReadable` without its own bind → `Upstream`'s ctx has no identity → `ErrUnauthenticated` → false → the fork route serves it |
| RV-1 (a)1 | an empty readable set → empty 200, no frame sent, the delegation released | drop the empty branch → `Register` rejects `[]string{}` (`registry.go:217-219`) → failure answer |
| RV-1 (a)1-reg | (r3, sol r2 #2) an empty readable set with vision generation −1 → `FailDelegation`, as today | skip the `Register`/`Release` pair → 200 |
| RV-1 (a)1-flags | (r2, F6) an empty readable set with `toc_enhance` (and, separately, `use_kg`) → the lab refusal, as today | drop the flag checks before the empty 200 → 200 |
| RV-1 (a)2 | full readability → `Documents == nil` and `params.DocIDs == nil`; a readable disabled doc keeps nil (r2, F13 readable cell) | (r3, sol r2 #3) compare the readable count with the total (valid + non-valid) count → the readable disabled doc forces a list |
| RV-1 (a)3 | a foreign-created doc in a private dataset is excluded from the explicit list; an **unreadable** disabled doc forces the explicit list (r2, F13 unreadable cell) | scope `nil` instead of the readable list → the foreign doc is in scope. (r3) Unreadable-disabled cell: drop the non-valid `DocumentReadable` leg (count valid only) → nil |
| RV-1 scope | (r2, F5; r3, sol r2 #7) in both narrowing cases (a)3 and (d)-drop: the captured `Register.Documents`, the frame `Documents`, `params.DocIDs` and the `checkScope` input are the same slice; a worker answer naming an in-dataset document outside the narrowed scope → `FailScope` | set `params.DocIDs` from the request list → mismatch in the captured frame; `checkScope` given the unnarrowed list → no `FailScope` |
| RV-1 (a)3 edges | the zero-hit scroll and the 10000 cap (L29 edges) | fact (worker behaviour, pinned as recorded edges) |
| RV-1 (b) | a foreign valid doc id → refused explicitly | skip the readable-set check for explicit ids → admitted |
| RV-1 (d) | a foreign disabled id → refused; a readable disabled id → dropped | `DocumentReadable` result ignored → the foreign id is dropped instead of refused |
| RV-1 (d)-all | (r2, F7; r3a) every explicit id is readable-disabled → empty 200, no frame sent, the delegation registered with `Documents: nil` and released (the empty-scope path of §5) | the scope after drops becomes `nil` instead of `[]string{}` → whole-dataset search |
| L29 edges | owner = creator; a tenant admin counts; a document needs both checks; A1 `GetSession` | as recorded in L29 (pinned in U3 or as facts) |

## 7. Not in U4

- L29 text and the L42 Identity bullet land in the same commit as their code (PLAN §7 preamble). The M3 bullet is in
  the M3 commit. The callers' L29 text (three sites move, not five; C3/C4 kept per F1) is in the callers commit.
- The `retrieval_nlp.go`, `dify_retrieval_handler.go` and `chunk.go` entrants are unchanged. They reach `Shell` with the
  request user (RV-1 (c) table).

## 8. Runs backing this record

- `build-wp17/u4-work/step1/`: `m3.log`, `deny.log`, `listmut.log`, `wp17_m3_unit.test.log`, `runs.out`.
- `build-wp17/u4-work/probe/`: `store.go`, `registry.go` (the `DatasetReadable` helper), `unit.test.log` (callers on the
  checker plus M3, overlaid: rc 1, 184 `ok`, every red test mapped in §2).
