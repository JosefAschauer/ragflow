# Review: WP17 U4 enumeration (`inputs/u4/enum_u4.md`), round 1

Reviewer: codex gpt-6.2-sol (profile: default; Codex app 0.175.0, `-s read-only`, cwd worktree `/home/jo/rf/ragflow_go-wp17` at `4d904b8ed`), merged with the Claude reviewer's own pass. Every finding below was re-read at the cited lines by the Claude reviewer unless marked SUSPECTED; findings marked (C) are Codex's, (R) the reviewer's own, (C+R) both.
Run: 227 s wall, 135,439 tokens, exit 0; model line in the Codex header: `gpt-6.2-sol`. Both trees unchanged by the review except this findings file (`git status --short` before and after).

## Impact checked

| Command / tool | Result |
|---|---|
| `codegraph` (worktree index, initialised) `explore` on the nine symbols | DBStore -> Store, Registry -> Delegations, Store.Accessible -> AccessibleE -> IsJoinedTenant paths found |
| `codegraph callers Accessible` | 11 definitions; production: `Store.Accessible` <- `Shell.serve` (route.go:433), `forkEmbeddingCheck` (fork_embedding_check.go:173), `Handler.Upstream` (handler.go:127); `KnowledgebaseDAO.Accessible` only in `dao/kb_test.go` |
| `codegraph callers JoinedTenant` | `Store.JoinedTenant` <- `resolver.byID` (models.go:217) only; `DBStore.JoinedTenant` -> `IsJoinedTenant` |
| `codegraph callers GetJoinedTenantIDsByUserID` | one DAO test caller, no production caller |
| `codegraph callers Recheck` | `Shell.retrieve` (route.go:785) only; chat delegations never rechecked |
| grep (method values / interface impls): `\.Accessible\(`, `JoinedTenant`, `DBStore\{`, `route\.Store` | production `route.Store` = `DBStore` everywhere (fork_retrieval.go:211,233,240; fork_models.go:33; fork_eval.go:81; chat_fork.go:48 via a 1-method interface without Accessible). Test fakes embed `Store`/`route.DBStore` (route_test, golden_test, upstream_test, retrieve_test, fork_retrieval_kind_test, fork_embedding_check_test, fork_embedding_guard_test) |
| grep resolver entrants: `resolveModelConfig(`, `kbEmbedding(`, `EmbeddingAvailability(`, `EmbeddingCheckModel(` | C3 reach: route.go:613 (kbEmbedding, kb.TenantID), route.go:623 (rerank, kb.TenantID), fork_embedding_check.go:190 (`requester`), :193 (kb.TenantID), fork_routes.go:282 `CreateForkDataset` (user.ID, handler/dataset.go:302), fork_routes.go:723 `updateForkDatasetPass` (user id, handler/dataset.go:559) |

§2's list of direct production call sites is complete. No method-value caller is missing.

## Findings

Shape per finding: UNIT, VERDICT, REASON, EVIDENCE, SCOPE. Source: (C) Codex, (R) reviewer, (C+R) both.

### F1 (C+R). UNIT §4 + §2 C3/C4. VERDICT BLOCKER (open ruling)
- REASON: §4 says `Model/Use` is "what the tag's own model lookups ask". In CE the tag's model resolver refuses a provider of another tenant before any resource check. Its only exception is `allowSystemModelProviderForRoleDefault`, which the CE stub hard-codes to false. The provider-owner condition that §4 cites (`modelQueryScope`) belongs to the SQL listing scope. `CheckResource` does not apply it. So neither option matches the tag. Keeping the fork's joined-tenant admission is a deviation from D8 "adopt whole", whose only exceptions are M3 and A1. RV-1 (e) rules the identity binding but does not say whether cross-tenant admission survives. That needs a ruling before code.
  - `CheckTenant(provider.TenantID, …)` under `WithIdentity(ctx, tenantID, tenantID)` fits the existing `DBStore.JoinedTenant(ctx, userID, tenantID)` signature. `TenantNormalMember` would be closer to the fork's `role = 'normal'` than `TenantMember`, and it changes which M1 deviation is recorded.
  - `Model/Use` cannot run behind that signature: it has no model id (store.go:240; Codex F4).
  - `Model/Use` grants owner access when `provider.UserID` equals the identity.
  - It returns `ErrResourceNotFound` for a missing or mismatched instance (`database_source.go:419-427`). §4's table maps that to "not joined", where the fork answers "Instance id=... not found".
  - It returns `ErrInvalidPermission` for a provider with no `user_id` (`database_source.go:431-433`). On the settings routes that becomes "Database operation failed".
- EVIDENCE: `v1.1.0:internal/service/model_factory.go:916-918` (`"tenant %s can use only its owner's model configuration"`). `v1.1.0:internal/service/stub.go:150-152` (`allowSystemModelProviderForRoleDefault` returns false). `:936-988` checks resource access only for a provider of the tenant's own. `v1.1.0:permission/policy.go:215-253` is QueryScope only. `CheckResource` (`policy.go:68-73`, `:519-562`) has no owner-provider filter.
- SCOPE: the lead/operator rules whether C3/C4 keep cross-tenant admission (an L29 deviation) or follow the tag's refusal. Then fix the §4 text and the mapping. If `Model/Use` is chosen, also enumerate the model-aware store method, the resolver call, the fakes and the extra error rows.

### F2 (R). UNIT §2/§6 test list (goldens). VERDICT CHANGE
- REASON: Go pins compare the resolver and the route against oracle files that the vendored fork code generates. Sidecar tests keep those files current, so they cannot be edited to the tag's answer. Under the checker, owner and admin roles count as members (M1, with `TenantMember`), and the checker reads no `tenant.status` (M4). Some oracle cases change sign. `TestJoinedTenantReadErrorIsAStoreError` triggers its error by removing the `tenant` table. The checker never reads that table, so the trigger stops working. §2's test list omits `internal/ingestion/forkrun/chatmodel_test.go` and `internal/forkquery/route/auth_test.go` (the RV-2 `APITokenTenant` fake, auth_test.go:31).
- EVIDENCE: in `vision_sidecar/testdata/q1_retrieval_goldens.json`, case "team dataset, tenant disabled" has the fork answer `code 102 "You don't own the dataset <KBD>."` and sits in `answeredByShell` (`internal/forkquery/route/golden_test.go:150-151`). M4 admits it. In `chat_resolution_cases.json` and `image2text_resolution_cases.json`, cases "R4 membership role owner" and "R4 joined tenant disabled" have `fork_error: LookupError` and are admitted under M1/M4. `image_default_resolution_cases.json` has the R8b-U11 twins. Freshness checks: `vision_sidecar/test_canonical_index_chat.py:764-769` and `test_retrieval_goldens.py:1`. Go readers: `chatmodel_test.go:23,28,635-663`. Checker: `permission/policy.go:711-713`, `database_source.go:38-63` (no tenant join). These cases are examples, not an exhaustive list. The q1 world seeds 6 `owner` rows. M5/M6 movement across all golden cases was not checked.
- SUSPECTED: `service/dataset/fork_embedding_check_test.go:397` and `fork_embedding_guard_test.go:207` override `Store.Accessible`, which stays. Nothing read shows them breaking.
- SCOPE: §2 test list and §6. Enumerate the flipping golden cases per M-row (with the F1 outcome). Give the Go tests an explicit deviation set keyed by case name that cites L29, and leave the oracle files unchanged. Replace the tenant-table trigger with a failed `user_tenant` read.

### F3 (C+R). UNIT §2 C1/C3/C4 identity and entrants. VERDICT CHANGE
- REASON: C3's user slot is `resolveModelConfig`'s `tenantID`.
  - It is `kb.TenantID` at route.go:613 and :623 and at fork_embedding_check.go:193.
  - It is the authenticated user id at fork_embedding_check.go:190 (`requester`), at `CreateForkDataset` (fork_routes.go:282, from handler/dataset.go:302 `user.ID`) and at `updateForkDatasetPass` (fork_routes.go:723, from handler/dataset.go:559).
  - For those last three the row's label "tenant-to-tenant, must not be the caller's" is wrong. The proposed binding still gives the fork-faithful answer.
  - C1 also runs in `Handler.Upstream` and in the fork-eval background jobs (`forkeval/jobs/runner.go:549,666`), neither with a permission identity today.
  - C4 also serves `forkeval/abstain/command.go:399`.
- EVIDENCE: the lines above; `forkquery/route/models.go:460-476`, `embedding.go:24-27`.
- SCOPE: the §2 identity and entrant columns only.

### F4 (C). UNIT §3 error table, blank dataset id. VERDICT CHANGE
- REASON: `Shell.serve` passes any string id to `Accessible` (route.go:428-433). Today `""` or whitespace gets not-found -> false -> `code 102 "You don't own the dataset ."`. Under the checker, `loadResources` rejects the invalid ref with `ErrInvalidPermission` (policy.go:594-595; `validResourceRef` :654-656), and §3 maps that to an error. On the wire that is HTTP 200 with `code 100` and the lab message for `FailStore` ("a database read failed"), not a 500. M6 covers only the missing owner, so the PLAN does not rule this change.
- EVIDENCE: route.go:84-94 (`errorAnswer` -> `failed(FailStore).answer()`), answers.go:64 (`codeException = 100`), :197-202, :301; policy.go:582-596, 654-656.
- SCOPE: the helper or route boundary. Map an empty or whitespace `kbID` to `false, nil` before the checker runs, and pin it apart from M6.

### F5 (C). UNIT §5 RV-1 scope consumers. VERDICT CHANGE
- REASON: `params.DocIDs = docIDs` is set at route.go:664, before the placement at :678. The registry (:723-724), the frame (:730) and `checkScope` (:782) take `docIDs` from `retrieve`'s argument. The worker raises `BoundaryError("doc_ids")` when `params.doc_ids != documents` (canonical_query.py:282-283). A narrowed list, or an explicit list with a readable disabled id dropped, therefore fails unless all four get the same slice. The failure is loud, so this is a CHANGE (Codex graded it BLOCKER).
- EVIDENCE: route.go:664, 678, 723-730, 782; vision_sidecar/canonical_query.py:250-253, 282-283.
- SCOPE: §5 site table. Name one final scope and its four consumers. Add a pin for `documents == params.doc_ids` in both narrowing cases and for `nil` under full readability.

### F6 (R). UNIT §5 placement vs post-worker refusals. VERDICT CHANGE
- REASON: `toc_enhance` and `use_kg` are refused unconditionally after the worker call (route.go:770-775). Metadata enrichment is refused at :779-781. The (a)1 empty 200 placed before `s.retrieve` answers 200 to an empty readable set that carries `toc_enhance` or `use_kg`. Today the same request gets the lab refusal. The PLAN rules the placement relative to :504-677 only, so this answer change is unruled.
- EVIDENCE: route.go:477-478, 678, 770-781; PLAN.md RV-1 (a) "Placement".
- SCOPE: §5/§6. Either evaluate those two flags before the (a)1 return, or record it as an L29 edge with a pin.

### F7 (R). UNIT §6 RV-1 (d), all explicit ids dropped. VERDICT CHANGE
- REASON: after the (d) drops, an empty `docIDs` looks the same as "no `document_ids`". If the (a) branch then runs `ReadableDocumentIDs(ctx, kbIDs, nil)`, a request for one disabled document searches the whole dataset. The PLAN rules on the outcome ((a)1 empty 200), and §5 restates it, but §6 has no cell or mutant.
- EVIDENCE: enum §5 row "(a)/(d) empty after drops"; §6 row RV-1 (b)/(d) (mutant "—"); route.go:487-503.
- SCOPE: §6. Add a cell: all explicit ids readable-disabled -> empty 200, no `Register`. Mutant: send that case to the implicit branch.

### F8 (C+R). UNIT §4/§6 M2. VERDICT CHANGE
- REASON: in this `!ee` build a feature-role id resolves to an invalid membership: `isTenantRoleID` is the OSS stub returning false. The member is denied, so the pin "readable" is wrong, and so is the M2 entry in §4's deviation list.
- EVIDENCE: permission/database_source.go:66-81; permission/stub.go:37-39; PLAN.md:499; inputs/u1/u1_access.md:67 item (4).
- SCOPE: §4, §6. Pin the CE denial.

### F9 (C+R). UNIT §5/§6 RV-x. VERDICT CHANGE
- REASON: the §3 helper binds its own `userID`. `Upstream`'s ctx is local (handler.go:76-82). `retrievalByKind` runs `auth(c)` and then `upstream(c)` on the gin request (fork_retrieval.go:263-275). So §5's stated reason for the attach ("what the upstream retrieval it hands to needs") is false. The attach is not observable on the shipped helper, and the enum's two-edit mutant ("with a helper that reads ctx") tests code that does not ship.
- EVIDENCE: handler.go:76-82, 126-130; server/api/fork_retrieval.go:263-275; enum §3 lines 38-47, §5 row 81.
- SCOPE: the §5 rationale text, and §6. Observe the identity at the `Upstream` store boundary, for example with a store fake that records `permission.UserIDFromContext`.

### F10 (C+R). UNIT §6 C2 mutant. VERDICT CHANGE
- REASON: `Recheck`'s ctx carries the `Shell.serve` attach for the same user that registered the delegation (route.go:723). "Recheck without identity binding" therefore stays green.
- EVIDENCE: route.go:723, 785; registry.go:394-402.
- SCOPE: §6. Mutant "Recheck skips the dataset check" or "back on `AccessibleE`". Alternatively drive `Registry.Recheck` with a ctx user that differs from `e.UserID`, plus a success control before revocation.

### F11 (R). UNIT §6 M1/M4 mutants. VERDICT NIT
- REASON: the helper sets no tenant requirement and has no join. The requirement comes from `datasetResource`. "`TenantNormalMember` in the helper" and "re-add the tenant join" name no code in the helper.
- EVIDENCE: permission/database_source.go:1021; enum §3 lines 38-41.
- SCOPE: §6. Use "call site back on `AccessibleE`", or a temporary edit of `TenantRequirement`.

### F12 (C). UNIT §6 M3-b. VERDICT CHANGE
- REASON: `ListDatasets` re-resolves every SQL row after the scope. An assertion that only checks absence survives removal of the SQL hunk, because hunk 1 still excludes the row.
- EVIDENCE: `v1.1.0:internal/service/dataset/crud.go:851-865` (lead-read in PLAN §8, not re-read here); inputs/u4/step1_m3_at_tag.md:19-24.
- SCOPE: §6. Pin the SQL scope directly, or assert the count with hunk 1 neutralised.

### F13 (C). UNIT §6 missing cells. VERDICT NIT
- REASON:
  - C5 has no real-checker pin through either entrant: `CheckForkEmbedding` (handler/fork_embedding_check.go:107) and `UpdateForkDataset` -> `forkEmbeddingGuard` (fork_routes.go:546).
  - "One disabled doc -> explicit list" is ambiguous. A readable disabled doc keeps `nil` ((a)2). An unreadable one forces the explicit list ((a)3).
- EVIDENCE: enum §6 lines 106-107; PLAN RV-1 (a)2/(a)3.
- SCOPE: §6.

## Verified clean
- Q1: §2's direct production call sites are complete. `GetJoinedTenantIDsByUserID` and `KnowledgebaseDAO.Accessible` have test callers only.
- Q2:
  - C2's user is `e.UserID` (registry.go:396), registered as `userID` (route.go:723).
  - C5's entrants pass the authenticated user id: handler/dataset.go:1071 -> handler/fork_embedding_check.go:107, and handler/dataset.go:530 -> :559.
- Q3: the rows nil, denied/membership and not-found match the checker (policy.go:519-562; the `loadDatasets` status filter at database_source.go:973). The missing owner (database_source.go:993-995) is M6, which the PLAN rules on.
- Q5:
  - The order (a)1 -> (a)2 -> (a)3, the placement just before `s.retrieve` (route.go:678, after :504-677), (b) at the owned-set check (route.go:487-497) and (d) match PLAN §8 RV-1.
  - CE `ListReadableDocumentIDs` falls back to `Scope` with a per-document `CheckResource` (query_scope.go:150-165; types.go:397-416; policy.go:96-176). The readable set therefore excludes a foreign-created document in a private dataset.
- RV-2: auth.go:70-86 and store.go:276-284 are as cited. `resolveAPITokenIdentity` (service/user.go:820-822) rejects a NULL or empty `user_id`.

## Verdict: REVISE
F1 is an open ruling: does C3/C4 keep the fork's cross-tenant provider admission, which the tag refuses in CE? It has to be settled before code. Fix the remaining CHANGE findings in the enumeration in the same revision. Codex's verdict was also REVISE.
