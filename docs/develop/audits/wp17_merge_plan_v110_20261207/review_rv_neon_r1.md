# Neon review of plan rows RV-1..RV-4, round 1 (2026-12-08)

agy gemini-4-neon-high, default mode + read-only allowlist, 631 s, 0 denials, both trees unchanged (git status hashes before = after). Brief: one block per row, order RV-2, RV-1, RV-3, RV-4. Raw output below; the lead's verification of each claim is in PLAN.md §8 ("RV review r1").

### ROW: RV-2

- **CLAIM CHECK**:
  - **CONFIRMED**: The fork route resolves an API token to the user whose ID equals `api_token.tenant_id` ([auth.go](HEAD:internal/forkquery/route/auth.go#L70-L86)).
  - **CONFIRMED**: Upstream resolves an API token via `*apiToken.UserID` ([v1.1.0:internal/service/user.go](v1.1.0-copy:internal_service_user.go#L818-L835)).
  - **CONFIRMED**: `route.Handler.ServeHTTP` sets only `req.UserID` and passes raw `r.Context()` to `h.Shell.Serve`, carrying no `permission.WithIdentity` ([handler.go](HEAD:internal/forkquery/route/handler.go#L48-L66)).

- **VERDICT**: **FLIP** (switch `route.Authenticate`'s API-token branch to `api_token.user_id`, and attach `permission.WithIdentity(ctx, userID, "")` on the fork route).

- **REASON**:
  1. **Every writer of `api_token` in the merged tree (HEAD + tag)**:
     - `SystemService.CreateAPIKey` ([api_token.go](wt:internal/service/api_token.go#L96-L136) → `APITokenDAO.Create` at [api_token.go](wt:internal/dao/api_token.go#L58), reached via `POST /api/v1/system/tokens` and `POST /api/v1/system/keys` in [handler/api_token.go](wt:internal/handler/api_token.go#L52)): writes `TenantID` from `requireCurrentTenantID(ctx)` and `UserID` from `permission.UserIDFromContext(ctx)`.
     - `admin.Service.GenerateUserAPIToken` ([admin/service.go](wt:internal/admin/service.go#L641-L682), handler at [admin/handler.go](wt:internal/admin/handler.go#L500-L522)): writes `TenantID = userTenants[0].TenantID` (queried with `role = "owner"`) and `UserID = &user.ID`. Unrouted in CE ([admin/router.go](wt:internal/admin/router.go#L38-L134); `RegisterEERouter` in [admin/stub.go](wt:internal/admin/stub.go#L42) is empty).
     - `migrateAPITokenUserID` ([permission_migration.go](wt:internal/dao/permission_migration.go#L222-L234)): backfills `user_id = tenant_id` where `user_id` is NULL or empty.
     - *(Non-identity writer: `ListAPIKeys` at [api_token.go](wt:internal/service/api_token.go#L62-L66) backfills `beta` only. Vendored Python `system_api.py:new_token` is not executed by the Go server and its `APIToken` model has no `user_id` column.)*
  2. **Can `user_id ≠ tenant_id` exist after the merge? (INFERRED: No via any live CE runtime writer.)**
     - In CE (`!ee`), `issueUserAccessToken` ([handler/stub.go](wt:internal/handler/stub.go#L74)) and `resolveUserAuthTenant` ([service/stub.go](wt:internal/service/stub.go#L330)) emit `tenantID = ""`, so `AuthMiddleware` ([handler/auth.go](wt:internal/handler/auth.go#L214)) sets `TenantID = ""` in ctx. `requireCurrentTenantID` ([tenant_context.go](wt:internal/service/tenant_context.go#L26-L45), calling `resolveDefaultTenantIDEE` at [service/stub.go](wt:internal/service/stub.go#L325)) and `requireAPIKeyMember` ([handler/api_token.go](wt:internal/handler/api_token.go#L125-L128)) both fall back to `userID`, so `CreateAPIKey` always writes `tenant_id == user_id` in CE. `GenerateUserAPIToken` uses the user's owner tenant (where `tenant_id == user.ID` in CE) and is unrouted in CE. `migrateAPITokenUserID` sets `user_id = tenant_id`.
     - Consequently, **the proposed pin cannot be constructed through any CE HTTP/admin endpoint** — a `user_id ≠ tenant_id` row can exist only via direct DB seeding, calling `CreateAPIKey` with a synthetic `WithIdentity(ctx, memberID, ownerID)`, or an EE-originated/hand-edited DB.
  3. **Why FLIP is required (INFERRED)**:
     - If a `user_id ≠ tenant_id` row exists (e.g., seeded/EE/migrated DB), keeping `tenant_id` in `route.Authenticate` creates a **cross-user privilege escalation** on `POST /api/v1/retrieval`: `retrievalByKind` ([fork_retrieval.go](HEAD:internal/server/api/fork_retrieval.go#L255-L288)) first invokes `fork.Upstream(w, r, upstreamRetrievalIdentity)`, which resolves the token via `UserService.ResolveAPIToken` → **`api_token.user_id`** (member). When the member requests an owner's private (`me`) dataset (even an **upstream-profile** dataset), `fork.Upstream` sees `Store.Accessible(ds, member) == false` ([handler.go](HEAD:internal/forkquery/route/handler.go#L127-L130)) and returns `false`, **falling through to `forkRoute`**. Under RV-2's proposed ruling, `route.Authenticate` then resolves the same token to **`api_token.tenant_id`** (owner), granting owner access to a private dataset the upstream path denied.
     - Meanwhile, on every real CE token and every lab DB row, `user_id == tenant_id`, so switching to `api_token.user_id` is **behaviour-identical on CE/lab and Python-fork semantics** while eliminating the split-brain escalation and dropping an unnecessary L29 deviation.

- **EVIDENCE**:
  - [auth.go](HEAD:internal/forkquery/route/auth.go#L70-L86), [handler.go](HEAD:internal/forkquery/route/handler.go#L48-L66), [handler.go](HEAD:internal/forkquery/route/handler.go#L76-L142), [fork_retrieval.go](HEAD:internal/server/api/fork_retrieval.go#L255-L288)
  - [v1.1.0:internal/service/user.go](v1.1.0-copy:internal_service_user.go#L818-L835)
  - [api_token.go](wt:internal/service/api_token.go#L62-L66), [api_token.go](wt:internal/service/api_token.go#L96-L136), [dao/api_token.go](wt:internal/dao/api_token.go#L58), [handler/api_token.go](wt:internal/handler/api_token.go#L52-L128)
  - [admin/service.go](wt:internal/admin/service.go#L641-L682), [admin/router.go](wt:internal/admin/router.go#L38-L134), [admin/stub.go](wt:internal/admin/stub.go#L42), [permission_migration.go](wt:internal/dao/permission_migration.go#L222-L234)
  - [handler/stub.go](wt:internal/handler/stub.go#L74), [service/stub.go](wt:internal/service/stub.go#L325-L330), [handler/auth.go](wt:internal/handler/auth.go#L214), [tenant_context.go](wt:internal/service/tenant_context.go#L26-L45)

- **SCOPE (U4)**:
  - `internal/forkquery/route/auth.go` and `internal/forkquery/route/store.go` (change `APITokenTenant` to read `api_token.user_id`, rejecting NULL/empty like `resolveAPITokenIdentity`).
  - `internal/forkquery/route/handler.go` (attach `permission.WithIdentity(ctx, req.UserID, "")` before `h.Shell.Serve`, and attach `permission.WithIdentity(ctx, userID, "")` before `h.Shell.Store.Accessible` in `Upstream`, or inside `DBStore.Accessible`).
  - Lab-only pin test in `internal/forkquery/route/` seeding a direct DB `APIToken{TenantID: ownerID, UserID: &memberID}` row to verify both routes resolve to `memberID` (and no L29 deviation entry for token identity).

---

### ROW: RV-1

- **CLAIM CHECK**:
  - **CONFIRMED**: `route.go:484-498` checks only `DocumentIDsOfDatasets` membership ([route.go](HEAD:internal/forkquery/route/route.go#L484-L498)).
  - **CONFIRMED**: At the tag, `documentResource` sets `OwnerUserID` to the document's `UserID`/`CreatedBy` and inherits the dataset's `Visibility` ([v1.1.0:internal/permission/database_source.go](v1.1.0-copy:internal_permission_database_source.go#L1028-L1045)), and `resolveResourceForUser` denies every caller other than `OwnerUserID` on `VisibilityPrivate`, including the dataset owner ([v1.1.0:internal/permission/policy.go](v1.1.0-copy:internal_permission_policy.go#L537-L543)).
  - **WRONG** (KG claim): *"The dify KG `canReadWholeDataset` gap is the same cell"* and *"KG retrieval on the fork route follows `canReadWholeDataset`."* On the fork route, `use_kg=true` is **unconditionally refused** at [route.go](HEAD:internal/forkquery/route/route.go#L773-L775) (`refused(RefuseUseKG)`), the sidecar hard-disables KG at [canonical_query.py](HEAD:vision_sidecar/canonical_query.py#L622) (`settings.kg_retriever = None`), and `DifyRetrievalHandler.retrievalFork` ([dify_retrieval_handler.go](wt:internal/handler/dify_retrieval_handler.go#L440-L461)) forwards `UseKG` directly to that refusal. No KG retrieval runs on either fork path.

- **VERDICT**: **ACCEPT WITH CHANGES** (under RV-2 FLIP, and still **ACCEPT WITH CHANGES** under the alternative RV-2 outcome — though under RV-2 ruling, a synthetic member token would resolve to the tenant owner on `/retrieval` and thus be denied its own documents in a private dataset while `/datasets/search` allows them).

- **REASON**:
  Enforcing per-document read ACLs on the fork route is necessary to avoid a cross-user read bypass under D8, **but blindly replacing empty `document_ids` with an explicit readable-ID list sent to the shell/worker breaks three invariants (INFERRED from source)**:
  1. **Zero-hit search silently turns into an unranked filter-only scroll (S16)**: In [search.py](HEAD:vision_sidecar/vendor/rag/nlp/search.py#L1809-L1826), when the primary search returns `total == 0`, `if filters.get("doc_id"):` runs `self.dataStore.search(src, [], filters, [], orderBy, offset, limit, ...)` (zero match expressions — arbitrary unranked chunks), whereas `else:` retries ranked text+dense+sparse search with `min_match=0.1` and `similarity=0.17`. Turning an omitted `document_ids` into an explicit readable-ID list flips every 0-hit fork query into that unranked scroll, even when the caller can read the entire dataset.
  2. **Worker `MAX_DOCUMENTS = 10000` boundary failure and `Recheck`/`gateway` blowup**: [canonical_query.py](HEAD:vision_sidecar/canonical_query.py#L33) and [canonical_query.py](HEAD:vision_sidecar/canonical_query.py#L251-L253) reject `len(documents) > 10000` with `BoundaryError("documents")`; [registry.go](HEAD:internal/forkquery/registry.go#L413) (`Recheck`) and [gateway.go](HEAD:internal/forkquery/gateway.go#L741) (`serveObject`) also issue `WHERE id/doc_id IN ?` over the full delegation list.
  3. **Empty readable set crashes delegation/worker instead of matching tag routes**: [registry.go](HEAD:internal/forkquery/registry.go#L217-L220) rejects `d.Documents != nil && len(d.Documents) == 0` (`FailDelegation`), and [canonical_query.py](HEAD:vision_sidecar/canonical_query.py#L252) rejects `len(documents) == 0` (`BoundaryError`). By contrast, every tag route returns **200 empty success** when the readable set is empty: [dataset/search.go](wt:internal/service/dataset/search.go#L345-L348), [chunk/chunk.go](wt:internal/service/chunk/chunk.go#L338-L341), [nlp/retrieval.go](wt:internal/service/nlp/retrieval.go#L206-L208), and [dify_retrieval_handler.go](wt:internal/handler/dify_retrieval_handler.go#L334-L336). Also note [v1.1.0:internal/permission/query_scope.go](v1.1.0-copy:internal_permission_query_scope.go#L74-L75): `ListReadableDocumentIDs` requires `candidateIDs = nil` (not `[]string{}`) to mean "all readable documents".
  4. **Other fork paths checked (INFERRED)**:
     - **Legacy tenant-wide vision collection fallback** ([search.py](HEAD:vision_sidecar/vendor/rag/nlp/search.py#L283-L306), [search.py](HEAD:vision_sidecar/vendor/rag/nlp/search.py#L599-L601), [qdrant_conn.py](HEAD:vision_sidecar/vendor/rag/utils/qdrant_conn.py#L569-L618)): `_build_filter` always adds `kb_id: dataset_ids` and symmetrically adds `doc_id` when present; visual-graph neighbor expansion ([search.py](HEAD:vision_sidecar/vendor/rag/nlp/search.py#L803-L837)) also filters edges and fetched neighbors by `doc_ids`. No legacy-vision-only divergence beyond items 1–3.
     - **Dify / RetrievalTest / Agent fork callers** ([dify_retrieval_handler.go](wt:internal/handler/dify_retrieval_handler.go#L442-L487), [chunk/chunk.go](wt:internal/service/chunk/chunk.go#L616-L649)): all enter `Shell.Retrieve` ([route.go](HEAD:internal/forkquery/route/route.go#L138-L159)), which maps `resp.Code == codeSuccess && ranked == nil` cleanly to empty `Answer{Chunks: [], DocAggs: []}`.
  5. **Required changes to RV-1**:
     - **Whole-dataset fast path**: when caller-supplied `document_ids` is empty, call `ListReadableDocumentIDs(ctx, kbIDs, nil)` and compare `len(readable)` against the count of valid (`status = '1'`) documents in `kbIDs` (since `documentResource` marks `status != '1'` inactive at [v1.1.0:internal/permission/database_source.go](v1.1.0-copy:internal_permission_database_source.go#L1032)). If `len(readable) == totalValidDocs` (including 0 when the dataset has 0 valid docs, or short-circuiting 0 readable docs directly), **leave `docIDs = nil`** so the shell/worker receives no `documents` restriction — preserving ranked 0-hit retry and avoiding `MAX_DOCUMENTS` for every normal/lab request. Pass `docIDs = readable` only on genuine partial readability (`0 < len(readable) < totalValidDocs`), and document/pin the remaining partial-readability edge cases (S16 0-hit scroll and `> 10000` readable docs failing with `FailBoundary`).
     - **Empty readable set**: when `len(readable) == 0` on empty `document_ids`, short-circuit to empty 200 success (`getResult(codeSuccess, "", map[string]any{"total": 0, "chunks": []any{}, "doc_aggs": pyvalue.NewDict()})`, matching [route.go](HEAD:internal/forkquery/route/route.go#L474)), never sending `[]string{}` to `Delegations`/worker.
     - **Explicit `document_ids`**: check each caller-supplied ID against `ListReadableDocumentIDs(ctx, kbIDs, docIDs)` and reject unreadable IDs via the existing error path ([route.go](HEAD:internal/forkquery/route/route.go#L494-L496)) rather than silently dropping them.
     - **Remove the dead KG / `canReadWholeDataset` requirement** from RV-1 (already refused at [route.go](HEAD:internal/forkquery/route/route.go#L773-L775)).

- **EVIDENCE**:
  - [route.go](HEAD:internal/forkquery/route/route.go#L151-L157), [route.go](HEAD:internal/forkquery/route/route.go#L473-L503), [route.go](HEAD:internal/forkquery/route/route.go#L773-L775), [registry.go](HEAD:internal/forkquery/registry.go#L217-L220), [registry.go](HEAD:internal/forkquery/registry.go#L413), [gateway.go](HEAD:internal/forkquery/gateway.go#L741)
  - [search.py](HEAD:vision_sidecar/vendor/rag/nlp/search.py#L283-L306), [search.py](HEAD:vision_sidecar/vendor/rag/nlp/search.py#L599-L601), [search.py](HEAD:vision_sidecar/vendor/rag/nlp/search.py#L803-L837), [search.py](HEAD:vision_sidecar/vendor/rag/nlp/search.py#L1809-L1826)
  - [canonical_query.py](HEAD:vision_sidecar/canonical_query.py#L33), [canonical_query.py](HEAD:vision_sidecar/canonical_query.py#L251-L253), [canonical_query.py](HEAD:vision_sidecar/canonical_query.py#L622)
  - [qdrant_conn.py](HEAD:vision_sidecar/vendor/rag/utils/qdrant_conn.py#L569-L618)
  - [dify_retrieval_handler.go](wt:internal/handler/dify_retrieval_handler.go#L328-L336), [dify_retrieval_handler.go](wt:internal/handler/dify_retrieval_handler.go#L442-L487), [dataset/search.go](wt:internal/service/dataset/search.go#L345-L348), [chunk/chunk.go](wt:internal/service/chunk/chunk.go#L338-L341), [nlp/retrieval.go](wt:internal/service/nlp/retrieval.go#L206-L208)
  - [v1.1.0:internal/permission/query_scope.go](v1.1.0-copy:internal_permission_query_scope.go#L73-L176)

- **SCOPE (U4)**:
  - `internal/forkquery/route/route.go` and `internal/forkquery/route/store.go` (readable-document check + valid-doc count fast path + empty-readable short-circuit + explicit unreadable-ID denial).
  - Lab-only pins in `internal/forkquery/route/`: (a) private dataset with foreign-created doc denied on explicit `document_ids` and excluded on empty `document_ids`; (b) empty readable set returns 200 empty success without invoking worker/delegation; (c) full-readability dataset keeps `Delegation.Documents == nil`; (d) team member retains read access.
  - No sidecar or KG changes.

---

### ROW: RV-3

- **CLAIM CHECK**:
  - **CONFIRMED**: Dataset read `QueryScope` compiles `owner OR (permission = 'team' AND EXISTS member)` into SQL with no membership check on `owner` ([v1.1.0:internal/permission/policy.go](v1.1.0-copy:internal_permission_policy.go#L202-L212); RV-3 cites `:201-209`), used by `ListDatasets` and `ListDatasetFilters` ([v1.1.0:internal/service/dataset/crud.go](v1.1.0-copy:internal_service_dataset_crud.go#L818-L819), [:910-911](v1.1.0-copy:internal_service_dataset_crud.go#L910-L911)).
  - **WRONG LINE (claim confirmed)**: `isTenantRoleID` `!ee` stub is at [v1.1.0:internal/permission/stub.go](v1.1.0-copy:internal_permission_stub.go#L37-L39), not `:23`. M2 indeed does not exist in CE.
  - **CONFIRMED**: The declined port in [go_lab_rebase_prompt.md](HEAD:docs/develop/go_lab_rebase_prompt.md#L1972-L1975) was M4 (`tenant.status`), not M3.

- **VERDICT**: **ACCEPT WITH CHANGES** ("two sites" is **complete ONLY if `resolveResourceForUser`'s M3 check is explicitly gated to dataset/document**, not applied globally across all resource kinds).

- **REASON**:
  1. **Critical missing scope decision — "two sites" is INCOMPLETE if M3 is unguarded in `resolveResourceForUser` (INFERRED)**:
     - At the tag, `communityPolicy.QueryScope` ([v1.1.0:internal/permission/policy.go](v1.1.0-copy:internal_permission_policy.go#L178-L326)) has **three** SQL fast paths (note `fileReadQueryScope` was removed in `v1.1.0`):
       - **Dataset read** (`:202-212`): `owner OR (permission = 'team' AND EXISTS member)` — covered by RV-3.
       - **MCP server read** (`:303-326`): already requires `EXISTS(activeOwner)` in `user_tenant` — unaffected.
       - **Model provider / instance / model** (`modelQueryScope`, `:215-301`): **NOT covered by RV-3**. Lines `:248` (`ModelInstance` Read), `:254` (`providerAccess` for `ModelInstance` Use `:282` and `Model` Read/Use `:289`), and `:274` (`ModelProvider` Read) all compile `tenant_model_provider.user_id = ?` or `(tenant_model_provider.user_id = ? OR EXISTS (membership))` with a `COALESCE((activeOwner), tenant_model_provider.tenant_id)` fallback (`:246,:273`) and **no membership check on the owner arm**.
     - Furthermore, `resolveResourceForUser` ([v1.1.0:internal/permission/policy.go](v1.1.0-copy:internal_permission_policy.go#L537-L539)) evaluates **every** resource kind (`dataset`, `document`, `chat`, `search_app`, `canvas`, `memory`, `connector`, `sync_task`, `file`, `folder`, `chat_channel`, `mcp_server`, `skill_space`, `model_*`), and `ListResourceRefs` ([v1.1.0:internal/permission/database_source.go](v1.1.0-copy:internal_permission_database_source.go#L509-L630)) does not filter by `user_tenant` for `canvas`, `memory`, `search_app`, `chat`, or `connector`. Putting an unguarded M3 check in `resolveResourceForUser` would: (a) diverge from `modelQueryScope`, (b) miss `fileResource`'s `VisibilityShared` path where `datasetAccess.OwnerUserID` is placed in `SharedWithUserIDs` ([database_source.go](v1.1.0-copy:internal_permission_database_source.go#L1215) → [policy.go](v1.1.0-copy:internal_permission_policy.go#L564-L566) with no membership check), and (c) fail non-dataset tests outside the three packages U4 plans to run (`permission`, `dataset`, `document`).
  2. **Dataset + Document consistency (INFERRED)**:
     - Gating the M3 owner membership check in `resolveResourceForUser` to **`resource.Ref.Kind == ResourceKindDataset || resource.Ref.Kind == ResourceKindDocument`** makes "two sites" complete for datasets and documents:
       - `ListDatasets` ([v1.1.0:internal/service/dataset/crud.go](v1.1.0-copy:internal_service_dataset_crud.go#L851-L865)) calls `ResolveAccesses` + `ResolveAccess` on every row returned by `QueryScope` and errors on any denied row, so the SQL `owner` clause (`policy.go:207-211`) and `resolveResourceForUser` (`policy.go:537-539`) must use the exact same active-membership predicate (`role IN (owner, admin, normal) AND status = '1'`, i.e., `TenantMember`).
       - `ListResourceRefs` for `ResourceKindDataset` ([v1.1.0:internal/permission/database_source.go](v1.1.0-copy:internal_permission_database_source.go#L476-L488)) already restricts to active `user_tenant` rows.
       - Including `ResourceKindDocument` prevents a departed creator from passing direct `CheckResource(Document)` while being denied `CheckResource(Dataset)` / `CheckDocumentManage` / `QueryScope(Document)` (`policy.go:185-189`).
     - *(Note: if U4 instead intends M3 across ALL resource kinds, "two sites" is incomplete and U4 must also patch `modelQueryScope` at `:248,:254,:274`, check `VisibilityShared` at `:564`, and expand the throwaway test sweep to all of `internal/service/...`.)*

- **EVIDENCE**:
  - [v1.1.0:internal/permission/policy.go](v1.1.0-copy:internal_permission_policy.go#L178-L326), [v1.1.0:internal/permission/policy.go](v1.1.0-copy:internal_permission_policy.go#L519-L580)
  - [v1.1.0:internal/permission/database_source.go](v1.1.0-copy:internal_permission_database_source.go#L476-L630), [v1.1.0:internal/permission/database_source.go](v1.1.0-copy:internal_permission_database_source.go#L1206-L1259)
  - [v1.1.0:internal/service/dataset/crud.go](v1.1.0-copy:internal_service_dataset_crud.go#L818-L865), [v1.1.0:internal/service/dataset/crud.go](v1.1.0-copy:internal_service_dataset_crud.go#L910-L911)
  - [v1.1.0:internal/permission/stub.go](v1.1.0-copy:internal_permission_stub.go#L37-L39)

- **SCOPE (U4)**:
  - `internal/permission/policy.go` only (unless the lead explicitly widens M3 beyond dataset/document):
    1. `resolveResourceForUser`: gate the active-`TenantMember` check on `userID == resource.OwnerUserID` to `ResourceKindDataset` and `ResourceKindDocument` (or record in L29 that non-dataset resource kinds follow upstream's owner-without-membership rule).
    2. `QueryScope` dataset read clause (`:202-212`): require `EXISTS(member)` on the `owner` arm (equivalent to `(owner OR knowledgebase.permission = 'team') AND EXISTS(member)`).
  - Throwaway test run on `internal/permission`, `internal/service/dataset`, `internal/service/document` as planned, plus lab-only M3 pins covering both direct access (`ResolveAccess`/`CheckResource`) and SQL listing (`ListDatasets`/`ListDatasetFilters`).

---

### ROW: RV-4

- **CLAIM CHECK**:
  - **CONFIRMED**: HEAD's `validDocumentChunkMethods` ([document_dataset_update.go](HEAD:internal/service/document/document_dataset_update.go#L803), [:1062](HEAD:internal/service/document/document_dataset_update.go#L1062)) rejects `general`/`outline`/`summary`/`enriched` tested in `v1.1.0:document_dataset_update_test.go:294-295` (wt `:304`).
  - **CONFIRMED**: Fork datasets return early at [handler/document.go](HEAD:internal/handler/document.go#L1751-L1764) before `UpdateDatasetDocument`.
  - **CONFIRMED**: "`validDocumentChunkMethods` is reached only by the upstream-profile route" — `validDocumentChunkMethods` has 1 caller (`fieldErrors` at `:803`) → 1 caller (`validateDatasetDocumentUpdate` at `:528`) → 1 caller (`DocumentService.UpdateDatasetDocument` at `:226`) → 1 non-test caller (`DocumentHandler.UpdateDatasetDocument` at [handler/document.go](HEAD:internal/handler/document.go#L1731)), after the fork early-return.
  - **WRONG** (registry `naive` claim): *"The tag's registry (`v1.1.0:internal/ingestion/pipeline/builtin_registry.go:22-36`) also lacks `naive`, `knowledge_graph` and `tag`."*
    - Lines `:21-37` (`builtinParserOrder`) are only the UI display sort order for `List()`, not the validation set.
    - At the tag, `builtinAliases()` ([v1.1.0:internal/ingestion/pipeline/builtin_registry.go](v1.1.0-copy:internal_ingestion_pipeline_builtin_registry.go#L148-L152)) maps `"naive": "general"`, `canonicalRef` (`:157-165`) resolves aliases, and `Registry.IsValid(ref)` (`:215-225`) checks `r.templates[r.canonicalRef(ref)]`. Thus **`registry.IsValid("naive")` returns `true`** (and `Get("naive")` / `LoadBuiltinDSL("naive")` resolve `"naive"` → `"general"`). Only `knowledge_graph` and `tag` are absent from the tag's registry.

- **VERDICT**: **ACCEPT WITH CHANGES** (adopt `registry.IsValid` and delete `validDocumentChunkMethods`, with the factual correction about `naive` and the `knowledge_graph` dataset-vs-document asymmetry noted for U3's check).

- **REASON**:
  1. **Where the tag handles `naive` and other legacy names**:
     - On document update ([v1.1.0:internal/service/document/document_dataset_update.go](v1.1.0-copy:internal_service_document_document_dataset_update.go#L546-L557)): nothing normalizes `naive` *before* `registry.IsValid(*req.ChunkMethod)` — `IsValid` itself trims whitespace and resolves `builtinAliases()` (`"naive"` → `"general"`). There are no other aliases in `builtinAliases()`. Later in `UpdateDatasetDocument` (`:217-224`, `:294`), `registry.Get` and `LoadPipelineDSL` likewise resolve `"naive"` → `"general"`.
     - On dataset create/update ([service/dataset/helpers.go](wt:internal/service/dataset/helpers.go#L69-L82)): `canonicalDatasetParserID` explicitly special-cases `if parserID == "knowledge_graph" { return parserID, nil }` *before* `registry.Get(parserID)` (which resolves `"naive"` → `"general"`). So at `v1.1.0`, `"knowledge_graph"` is accepted on dataset create/update but rejected on document `chunk_method` update (`registry.IsValid` returns `false`), and `"tag"` is rejected on both.
  2. **Dead map cleanup**: Even at `v1.1.0`, [v1.1.0:internal/service/document/document_dataset_update.go](v1.1.0-copy:internal_service_document_document_dataset_update.go#L840-L844) left an unreferenced dead `var validDocumentChunkMethods` behind. Deleting it cleanly removes both HEAD's active map and the tag's dead leftover.
  3. **Flip condition narrows**: Because `naive` already passes `registry.IsValid`, U3 only needs to check whether any upstream-profile lab path requires `knowledge_graph` or `tag` through `UpdateDatasetDocument` (INFERRED: none unless an upstream-profile dataset created with `parser_id="knowledge_graph"` via `canonicalDatasetParserID` updates a document's `chunk_method` to `"knowledge_graph"`).

- **EVIDENCE**:
  - [v1.1.0:internal/ingestion/pipeline/builtin_registry.go](v1.1.0-copy:internal_ingestion_pipeline_builtin_registry.go#L21-L37), [:148-165](v1.1.0-copy:internal_ingestion_pipeline_builtin_registry.go#L148-L165), [:199-225](v1.1.0-copy:internal_ingestion_pipeline_builtin_registry.go#L199-L225)
  - [v1.1.0:internal/service/document/document_dataset_update.go](v1.1.0-copy:internal_service_document_document_dataset_update.go#L217-L224), [:546-557](v1.1.0-copy:internal_service_document_document_dataset_update.go#L546-L557), [:840-844](v1.1.0-copy:internal_service_document_document_dataset_update.go#L840-L844)
  - [service/dataset/helpers.go](wt:internal/service/dataset/helpers.go#L69-L82)
  - [handler/document.go](HEAD:internal/handler/document.go#L1731-L1764), [document_dataset_update.go](HEAD:internal/service/document/document_dataset_update.go#L226-L255), [:803](HEAD:internal/service/document/document_dataset_update.go#L803), [:1062](HEAD:internal/service/document/document_dataset_update.go#L1062)

- **SCOPE (U3)**:
  - `internal/service/document/document_dataset_update.go` (take the tag's `registry.IsValid` block at `:546-557`; delete the dead `validDocumentChunkMethods` map).
  - Keep `internal/service/document/document_dataset_update_test.go` unmodified; add the lab-only fork PATCH pin confirming the fork worker still enforces the fork chunk-method set; amend L34 in `docs/develop/go_lab_rebase_prompt.md` (noting `naive` remains accepted via `builtinAliases()` while `knowledge_graph` and `tag` are not).

---

### CROSS-ROW FINDING: RV-2 × D8/U4 (`route.Handler.Upstream` lacks `permission.WithIdentity`)

- **CLAIM CHECK**: **CONFIRMED GAP** in RV-2 / U4 scope ([handler.go](HEAD:internal/forkquery/route/handler.go#L76-L131), [store.go](HEAD:internal/forkquery/route/store.go#L89-L91)).
- **VERDICT**: **ACCEPT WITH CHANGES** (add to U4's RV-2/D8 checklist).
- **REASON**:
  - RV-2 addresses attaching `permission.WithIdentity` in `route.Handler.ServeHTTP` (`:48-66`), but `retrievalByKind` ([fork_retrieval.go](HEAD:internal/server/api/fork_retrieval.go#L259)) calls `fork.Upstream(c.Writer, c.Request, identify)` **before** `AuthMiddleware` runs. Inside `Upstream` ([handler.go](HEAD:internal/forkquery/route/handler.go#L80-L131)), `ctx := r.Context()` has **no `permission.WithIdentity`**, and line `:127` calls `h.Shell.Store.Accessible(ctx, id, userID)`.
  - **INFERRED**: When U4 migrates `DBStore.Accessible` ([store.go](HEAD:internal/forkquery/route/store.go#L89-L91)) from `AccessibleE(ctx, s.DB, kbID, userID)` to `permission.NewDatabaseChecker(s.DB).CheckResource(ctx, ...)`, `CheckResource` reads `permission.UserIDFromContext(ctx)` — NOT the `userID` argument. Without attaching `permission.WithIdentity(ctx, userID, "")` in `Upstream` (or inside `DBStore.Accessible`), `CheckResource` will return `ErrUnauthenticated`, causing `fork.Upstream` to return `false` for **every** upstream-profile `/api/v1/retrieval` request and silently misrouting all upstream-profile traffic to the fork route.
- **EVIDENCE**:
  - [fork_retrieval.go](HEAD:internal/server/api/fork_retrieval.go#L255-L269), [handler.go](HEAD:internal/forkquery/route/handler.go#L76-L131), [store.go](HEAD:internal/forkquery/route/store.go#L89-L91), [v1.1.0:internal/permission/policy.go](v1.1.0-copy:internal_permission_policy.go#L68-L73).
- **SCOPE (U4)**:
  - Attach `permission.WithIdentity(ctx, userID, "")` in `route.Handler.Upstream` (and/or inside `DBStore.Accessible` / `DBStore.JoinedTenant` when using `userID`) and pin an upstream-profile `POST /api/v1/retrieval` request through `retrievalByKind` on the real `DatabaseChecker`.

