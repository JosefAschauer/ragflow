# WP17 U4 M3 diff review r1 (a8a27c49d, worktree /home/jo/rf/ragflow_go-wp17)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.175.0, read-only; every Codex finding re-verified below.
Codex raw verdict: DO NOT SHIP (driven by two pre-existing paths, F1 and F3). Reviewer verdict after verification: see end.

## Impact checked (codegraph CLI from /home/jo/rf/ragflow_go-wp17, plus reads)

- `evaluation.resolveResourceForUser` (policy.go:519): callers `resolveResource` (516) and `checkDependencyLoaded` (483).
  - `resolveResource` <- `resolveAccess` (508) <- `CheckResource`/`checkResource` (72, 403), `CheckResourcePermission` (82),
    `ResolveAccess` (93), `ResolveAccesses` (356, hence `FilterResources`), `Scope` (136, id-list path) ;
    and `checkDependencyLoaded` (465 entry, 476 dependency) for the caller.
  - `checkDependencyLoaded` (483) evaluates `entry.OwnerUserID` against the dependency. Entry/dependency pairs found
    (`codegraph callers CheckDependencies` + Scope `Entry:` sites): canvas->{dataset,...} (agent/tool/canvas_ctx.go:75),
    canvas->memory (service/memory_saver_adapter.go:82), dataset->canvas (dataset/update.go:226,
    document/document_apply_parser_config.go:83), document->canvas (document/document_dataset_update.go:368),
    connector->sync_task (service/connector.go:1256,1412; dataset/ingestion.go:264), agent MCP (agent_mcp.go:85).
    Only canvas->dataset puts a dataset/document in the *dependency* slot, so it is the only new owner-side reach.
- Kinds that carry `Ref.Kind` dataset/document: only `datasetResource` (database_source.go:1002) and `documentResource`
  (1028). `fileResource` (1206) reuses `datasetResource` but emits kind file/folder, so M3 does not gate it (see F1).
- `communityPolicy.QueryScope` (policy.go:178): reached via `Checker.QueryScope` (types.go:397); dataset read
  consumers `service/dataset/crud.go:1066,1178`. Unsupported (falls back to `Scope` -> by-id) when
  `tenantRoleMembershipEnabled` (stub.go:33, false in !ee).
- Membership read: `checkTenantForUser` (382) -> `getMembership` (642, per-evaluation cache) -> `databaseSource.GetMembership`
  (database_source.go:38, `First` on (user_id, tenant_id, status=valid); unique index idx_user_tenant_user_tenant on
  (user_id, tenant_id), user_tenant.go:35-36, so no multi-row ambiguity).

## Findings

| # | Unit | Verdict | Status |
|---|------|---------|--------|
| F1 | file grant to a (former) dataset owner: already RC-160 item 1, open operator decision | CHANGE (cross-reference, sharpen RC-160) | VERIFIED |
| F5 | pins: no shape distinguishes resource tenant from identity tenant / "any tenant" membership | CHANGE | VERIFIED |
| F4 | L29 bullet omits the canvas-dependency reach and the RC-160 file grant | CHANGE | VERIFIED |
| F6 | pins: no pin for the canvas->dataset dependency reach | NIT | VERIFIED |
| F2 | role trim: by-id vs SQL scope | NIT | code-read (SQLite repro by Codex only) |
| F3 | chat list dataset-name enrichment (pre-existing) | NIT (register) | VERIFIED |

### F1
- UNIT: M3 reach vs file kind.
- VERDICT: CHANGE (cross-reference only; not a defect of the reviewed hunks; not a new D8 flip trigger).
- REASON: `fileResource` puts each linked dataset's owner into `SharedWithUserIDs`, and the shared arm grants the full
  `OwnerOperations` (read, create, update, delete, share, run, use) on a bare `slices.Contains`, with no membership
  check. M3 gates only dataset/document, so a creator who left the tenant loses the dataset but keeps that grant on
  files (by other members) linked into it. One consumer verified: file version history authorizes with
  `CheckResource(file, read)` and returns other users' commit messages. Other `ResourceKindFile` check sites were not
  enumerated by this reviewer.
- ALREADY RECORDED: production_bug_register.md:4120-4130, RC-160 item 1 ("a dataset-linked share grants the dataset's
  owner ... every owner operation ... on the uploader's LOCAL File"), operator 2026-11-16: own unit, enumeration first,
  Mythos plan. RC-160 does not name the leaver combination (M3 removes the dataset but not this grant).
- EVIDENCE: internal/permission/database_source.go:1213-1215, 1254-1255; internal/permission/policy.go:575;
  internal/handler/file_commit.go:682-685 -> internal/service/file/file_commit.go:1721-1726. Present at parent 4d904b8ed.
- SCOPE: add the leaver case to RC-160 (lab is the register writer) and cite RC-160 in the L29 M3 bullet. No code change
  in this unit unless the operator rules otherwise.

### F5
- UNIT: pins (m3_lab_test.go).
- VERDICT: CHANGE.
- REASON: the fixture has one tenant, and every pin passes it as both the identity tenant and the resource tenant. No
  left shape holds a valid canonical membership in ANY other tenant. So these mutants survive all eight pins: (a) the
  by-id hunk checks the identity tenant (`TenantIDFromContext`) instead of `resource.TenantID`; (b) the by-id check
  accepts any valid membership of the user in any tenant; (c) the SQL `member` subquery drops the correlation
  `user_tenant.tenant_id = knowledgebase.tenant_id`. The realistic leaver (valid owner row in their own tenant U, no
  valid row in T) is exactly the uncovered shape.
- EVIDENCE: m3_lab_test.go:36 (single `m3Tenant`), :78-84 (memberships only in m3Tenant), :140/:161/:173/:269/:305 (identity
  tenant = m3Tenant); policy.go:540 (`resource.TenantID`), policy.go:203-205 (correlation).
- SCOPE: test file only: add shape s5 (user with a valid owner row in a second tenant, owning datasets in m3Tenant) to
  M3-a/-a-team/-b/-parity, and run one by-id case with the identity tenant set to that second tenant.

### F4
- UNIT: L29 bullet (docs/develop/go_lab_rebase_prompt.md:2058-2070).
- VERDICT: CHANGE.
- REASON: accurate for the by-id and listing behaviour (owner = user_id else created_by, database_source.go:1003-1006,
  1030-1033; TenantMember = valid row with role owner/admin/normal in !ee, policy.go:720-724, stub.go:37-39; read
  error returned, policy.go:540-544; non-owner arms after). Two omissions: (a) `checkDependencyLoaded` (policy.go:483)
  evaluates the canvas owner's access to a dataset dependency, so a team agent whose creator left can no longer use
  that creator's datasets even when the running member can read them (agent/tool/canvas_ctx.go:75); "every operation"
  covers it only implicitly; (b) the retained file grant (F1, RC-160) is not mentioned, while "loses the dataset ...
  for every operation" invites the opposite reading.
- SCOPE: bullet text only.

### F6
- UNIT: pins.
- VERDICT: NIT.
- REASON: no pin exercises the canvas->dataset dependency path (owner-side M3). It shares `resolveResourceForUser`
  with the by-id pins, so any by-id mutant is caught; only a dependency-path-specific regression would slip.
- SCOPE: optional `CheckDependencies(canvas of a left creator, own dataset)` pin.

### F2
- UNIT: one predicate at two sites.
- VERDICT: NIT.
- REASON: by-id trims the stored role (`resolveMembershipRole`), the SQL scope compares `role IN ('owner','admin',
  'normal')` as stored; a padded role is a member by id but not in the listing. On MySQL with a PAD SPACE collation
  trailing spaces compare equal, so only leading padding diverges there. Same divergence already existed for the team
  arm at the parent. Code-read by this reviewer; the SQLite repro is Codex's. No writer of padded roles was searched for.
- EVIDENCE: internal/permission/database_source.go:66-69; internal/permission/policy.go:203-205.
- SCOPE: none required.

### F3
- UNIT: other kinds (chat), pre-existing.
- VERDICT: NIT (register candidate; outside this diff).
- REASON: chat listing enrichment loads dataset names by `chat.KBIDs` through `kbDAO.GetByIDs` without a dataset
  permission check, so a chat owner (chat keeps upstream's owner rule) still sees the names and ids of datasets they can
  no longer access, including after leaving the tenant. Metadata only.
- EVIDENCE: internal/service/chat.go:163, 840-850.
- SCOPE: register entry; not this unit.

## Verified clean
- Q1: the by-id hunk gates exactly `ResourceKindDataset`/`ResourceKindDocument` (policy.go:539); only `datasetResource`
  and `documentResource` emit those kinds (`fileResource` reuses `datasetResource` but emits file/folder).
  `ErrMembershipNotFound` (no row, status invalid, role invite, role id unknown in !ee) falls through; private ->
  `ErrPermissionDenied`, tenant -> `checkTenantForUser(TenantMember)` (same cached result) -> `ErrPermissionDenied`.
  Non-denial errors on this path: real DB errors (and, in ee, `isTenantRoleID` errors), as the rule demands.
  `ErrUnauthenticated` cannot arise (OwnerUserID is trimmed and non-empty). `ErrInvalidPermission` would arise only for
  a whitespace-only `tenant_id` (guard at policy.go:520 does not trim, `checkTenantForUser` does); `loadDatasets`
  requires an active tenant owner for that tenant id, so practically unreachable, not proven impossible.
  Fall-through vs direct deny is behaviourally identical for these kinds (never `VisibilityShared`, requirement always
  `TenantMember`).
- Listing SQL: `status AND ((owner) OR permission='team') AND EXISTS(member)` matches D8; GORM parenthesises the OR
  expression; the visibility mapping (only 'team' is tenant) agrees with `datasetResource`.
- Unique index (user_id, tenant_id) (entity/user_tenant.go:35-36): no multi-row `First` ambiguity.
- Q2 reach: only canvas->dataset puts a dataset in the dependency slot; dataset/document->canvas entries apply M3 to
  the caller's entry access (already by-id); memory, MCP and connector->sync_task are unaffected.
- Q3 pins: M3-a/-a-team/-w/-c require `ErrPermissionDenied`; M3-b uses the real CE `QueryScope` with `supported`
  asserted, so the id-list fallback cannot satisfy it; parity covers every fixture dataset including the controls;
  M3-ctl blocks an always-deny mutant; M3-err's callback matches only a `*entity.UserTenant` dest (GetMembership's
  `First`), the tenant-owner load reads `[]entity.UserTenant` (model_resources.go:81), and `fired` is asserted.
  Implementer mutant logs (build-wp17/u4-work/m3impl/mut.*.log) each show the expected red pins; full_unit.log has
  0 FAIL lines. Gap: F5.

## Tests touched
- internal/permission/m3_lab_test.go (new, `//go:build !ee`, unit tier). Not re-run by this reviewer.

## Verdict
ACCEPT-WITH-FIXES. The hunks implement the D8 M3 rule exactly. Fix F5 (pin shape for the resource tenant) and F4
(bullet); cross-reference F1 to RC-160 and add the leaver case there. F2, F3, F6 NIT. Codex's raw DO NOT SHIP rested on
F1 and F3, both pre-existing at the v1.1.0 parent and outside the hunks; F1 is an open operator decision (RC-160).
