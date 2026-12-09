# U4 enumeration review, round 2 (the cap)

Reviewer: codex gpt-6.2-sol (profile: default)

Scope: `git diff 84c0ab38c ea84fc41f -- docs/develop/audits/wp17_merge_plan_v110_20261207/` (enum_u4.md r1->r2, four PLAN amendments), code read at `4d904b8ed`. Brief: `inputs/u4/review_enum_brief_r2.md`. Codex exit 0, read-only sandbox; both trees unchanged by Codex (the wp17 worktree diff is the M3 implementer's).

## Codex report (verbatim)

## Impact checked

| Symbol | Tool | Callers confirmed at `4d904b8ed` |
|---|---|---|
| `DatasetReadable` | CodeGraph `callers` and `impact` | The proposed helper is absent at the review commit. Its planned direct callers are `DBStore.Accessible` and `Registry.Recheck`. |
| `DBStore.Accessible` | CodeGraph `callers` and `impact`, including `Store.Accessible` | The production interface calls are `Shell.serve` at `internal/forkquery/route/route.go:433`, `Handler.Upstream` at `internal/forkquery/route/handler.go:127`, and `forkEmbeddingCheck` at `internal/service/dataset/fork_embedding_check.go:173`. The member API-key test also calls the concrete method at `internal/server/api/fork_retrieval_kind_test.go:337`. |
| `Registry.Recheck` | CodeGraph `callers` and `impact`, including `Delegations.Recheck` | `Shell.retrieve` is the production caller through the interface at `internal/forkquery/route/route.go:785`. Direct test calls include `internal/forkquery/gateway_test.go:1905`, `:1958`, and `:2144`. |
| `Shell.retrieve` | CodeGraph `callers` and `impact` | `Shell.serve` is the sole direct caller at `internal/forkquery/route/route.go:678`. Its callers are `Serve`, `Retrieve`, and `RetrieveLegs` at `:114`, `:147`, and `:194`. |

CodeGraph was initialized in the review worktree. Serena was attached to the main checkout, so its reference results could not establish callers at the pinned revision. I confirmed the interface edges and line numbers from `git show 4d904b8ed`. Mutation conclusions below are source traces. The existing overlay probe supplied observed test failures for C1/C2 plus M3.

## 1. Dispositions

| ID | Status | Round-two result |
|---|---|---|
| F1 | APPLIED | C3/C4 keep the fork join rule, associated tests and goldens. The deletion list preserves `IsJoinedTenant`. |
| F2 | APPLIED | §2 matches the overlay probe’s red list, keeps the oracle intact, retains the C3/C4 tests, and names the auth fake rename. The DAO deletion list has a separate omission below. |
| F3 | APPLIED | The C1, C3 and C4 columns now include the specified entrants and user-slot distinctions. |
| F4 | APPLIED | The helper rejects blank and whitespace-only dataset IDs before the checker, with a separate pin from missing identity. |
| F5 | APPLIED | §5 assigns one final scope to the four consumers. The proposed frame assertion exercises only part of that wiring. |
| F6 | WRONG | The branch moved after the dataset loop and preserves the flag order on a successful worker path. It still bypasses pre-worker validation in `Register`. |
| F7 | APPLIED | All explicit IDs dropped produces a non-nil empty scope and skips delegation. |
| F8 | APPLIED | §4 and D8 remove the CE deviation, and §6 pins denial. The enumeration calls for the corresponding L29 change. |
| F9 | APPLIED | The PLAN amendments, `Upstream` placement and revised cross-row pin agree. |
| F10 | APPLIED | A direct `Recheck` pin now distinguishes the context user from the delegation user and includes a success control. |
| F11 | WRONG | The old DAO rule would reverse the selected answers, but the specified `AccessibleE` call cannot compile after §2 deletes that method. |
| F12 | APPLIED | The M3 listing pin executes the SQL scope directly. |
| F13 | WRONG | Both disabled-document cells and the C5 pin are listed. The readable-disabled mutant leaves its pin green, and the proposed private-dataset denial misses the C5 guard on the update path. |

## 2. Mutants in §6

“Red” means the specified observation changes under the mutation and the stated fixture conditions.

| Pin | Result and trace |
|---|---|
| M3-a, M3-a-team, M3-w | **Red.** Removing the M3 owner guard lets the departed creator take the owner branch for private or team visibility and for update. Keep a separate active tenant owner in the departed-creator fixtures so resource loading reaches the branch. `internal/permission/policy.go:519–550`, `internal/permission/database_source.go:988–1024`. |
| M3-b | **Red.** Removing the SQL hunk restores the unconditional creator arm. A direct SQL assertion exposes it. `internal/permission/policy.go:194–212`. |
| M3-c | **Red.** Limiting the guard to datasets restores the document creator’s owner path. The private parent supplies visibility and active state while the document supplies its owner. `internal/permission/database_source.go:1028–1045`, `internal/permission/policy.go:519–550`. |
| M3-parity | **Red with either hunk removed individually.** One path admits the departed creator while the other excludes them. `internal/permission/policy.go:202–212`, `:519–550`. |
| M3-ctl | **Red.** `TenantNormalMember` excludes the owner and admin controls on a private dataset. `internal/permission/policy.go:537–550`, `:707–719`. |
| M3-err | **Stays green with the suggested wholesale DB fault.** A closed DB or a dropped membership table fails resource loading before the mutated owner guard. A fault confined to the caller’s membership query, with a private dataset, reaches the branch and turns the pin red. See Finding 5. |
| M1, M4, M4-golden | **No runnable mutant as written.** With the old rule restored, the admin and disabled-tenant member fail the join, and the golden returns to code 102 before model resolution. `internal/dao/kb.go:383–403`, `internal/dao/user_tenant.go:86–93`, `internal/forkquery/route/route.go:433–439`, `:606–615`. See Finding 4. |
| M2 | **Red.** Returning true from `isTenantRoleID` makes the feature role resolve to `RoleNormal`, which satisfies `TenantMember` for a team dataset. `internal/permission/stub.go:35–39`, `internal/permission/database_source.go:66–81`, `:1012–1023`, `internal/permission/policy.go:707–715`. |
| M5 | **Red.** Restoring the tenant-ID owner shortcut admits the tenant owner to the member-created private dataset. The checker derives ownership from `user_id` or `created_by`. `internal/dao/kb.go:393–400`, `internal/permission/database_source.go:1002–1024`, `internal/permission/policy.go:537–544`. |
| M6 | **Red.** Mapping `ErrInvalidPermission` to denial changes the missing-owner answer from code 100 to code 102. `internal/permission/database_source.go:988–995`, `internal/forkquery/route/route.go:84–94`, `:433–439`. |
| H-blank | **Red for both inputs.** Removing the guard sends the blank ref to validation, which returns `ErrInvalidPermission`, surfaced as code 100. `internal/permission/policy.go:594–595`, `:654–656`, `internal/forkquery/route/route.go:84–94`. |
| H-err | **Red.** The checker rejects an empty identity before loading the resource. Mapping that error to `(false, nil)` defeats the error assertion. `internal/permission/policy.go:68–73`. |
| C2 | **Red for both mutations.** With a live token and `Documents == nil`, reading the still-authorized context identity makes the dataset check pass after revocation. Skipping the loop also reaches `nil`. `internal/forkquery/registry.go:379–405`. |
| C5 | **No runnable mutant as written.** With the old rule restored, the positive case can go red using a team-dataset admin who is distinct from the tenant ID. The private-dataset denial cannot witness the update guard. See Findings 4 and 6. |
| C1-bg | **Red.** Removing the `Shell.serve` attach leaves the document query without a user, even though the helper’s local binding still lets the initial dataset check pass. `internal/forkquery/route/route.go:189–200`, `internal/permission/query_scope.go:150–165`, `internal/permission/policy.go:68–73`, `:173–191`. |
| RV-2 | **Red on the fork leg.** The upstream classifier still resolves `user_id`. When it declines the owner’s private dataset for the member, the fork leg with the mutated selector authenticates the owner and passes that dataset’s access check. A fallback for NULL or empty `user_id` likewise defeats the HTTP 401 assertion if it reaches the owner lookup. `internal/service/user.go:820–831`, `internal/server/api/fork_retrieval.go:263–275`, `internal/forkquery/route/auth.go:70–86`, `internal/forkquery/route/store.go:276–283`, `internal/forkquery/route/route.go:97–104`, `:433–439`. |
| RV-x | **Red.** Without the helper’s bind, `Upstream` supplies a context without a permission user. The checker returns `ErrUnauthenticated`, `Upstream` returns false, and dispatch takes the fork branch. `internal/forkquery/route/handler.go:76–83`, `:125–130`, `internal/permission/policy.go:68–73`, `internal/server/api/fork_retrieval.go:263–275`. |
| RV-1 (a)1, (a)1-flags | **Red.** Removing the empty branch sends a non-nil empty restriction to `Register`, which rejects it. Removing only the flag checks changes the expected refusals to empty success. `internal/forkquery/registry.go:217–219`, `internal/forkquery/route/route.go:723–726`, `:770–775`. |
| RV-1 (a)2 | **Stays green.** Counting valid documents only and dropping the non-valid readability leg still selects nil for the readable-disabled fixture. See Finding 3. |
| RV-1 (a)3 | **Red.** Substituting nil for a nonempty readable list removes the restriction. Use at least one readable valid document in each fixture so the request reaches (a)3. `internal/permission/query_scope.go:150–165`, `internal/forkquery/registry.go:217–228`, `internal/forkquery/route/route.go:1007–1029`. |
| RV-1 scope | **Red for the named mutation.** The captured frame exposes stale `params.DocIDs` in both narrowing cases. The assertion alone cannot detect an independently wrong `Register` or `checkScope` argument. `internal/forkquery/route/route.go:664`, `:723–730`, `:782`, `vision_sidecar/canonical_query.py:282–283`. See Finding 7. |
| RV-1 (a)3 edges | **Fact pins.** The filter-only scroll is at `vision_sidecar/vendor/rag/nlp/search.py:1809–1815`. The 10,000-document boundary is at `vision_sidecar/canonical_query.py:33`, `:250–253`. The row proposes no mutant. |
| RV-1 (b), (d), (d)-all | **Red.** Skipping the explicit readability gate lets an owned foreign valid ID through. Ignoring the status-blind check and always dropping non-valid IDs loses the foreign-disabled refusal. Substituting nil after all drops bypasses the empty branch and permits a whole-dataset delegation. `internal/forkquery/route/route.go:484–503`, `:723–730`, `internal/permission/database_source.go:1028–1045`, `internal/forkquery/registry.go:217–228`. |
| L29 edges | **Recorded facts or U3 pins.** The row proposes no U4 mutant. |

## 3. §5 placement

The proposed assignment after the model-endpoint refusal feeds one scope into `params.DocIDs` and the `retrieve` argument. The latter feeds `Register`, frame `Documents`, and `checkScope`. The registry copies the slice when it stores the delegation. The frame and registry therefore need equal scope values, and the worker independently enforces equality between the two frame fields. `internal/forkquery/route/route.go:658–679`, `:723–730`, `:782`, `internal/forkquery/registry.go:262–267`, `vision_sidecar/canonical_query.py:282–283`.

The empty branch preserves the dataset-loop refusals for requests that reach the loop. It evaluates `toc_enhance` before `use_kg`, and metadata enrichment has no reads on an empty chunk list. The branch also skips `Register` validation, which can fail before any worker invocation. Separately, the raw-ID checker call can preempt the spelling refusal before the loop is reached. See Findings 1 and 2. `internal/forkquery/route/route.go:337–350`, `:698–745`, `:766–786`.

## 4. §3 blank inputs

The helper placement preserves all three answers for blank IDs with no stored match. `Shell.serve` still returns the code 102 dataset denial. `Handler.Upstream` still returns false and leaves the request to the fork route. A direct C5 check still follows `checkReturned("no authorization")`. The HTTP embedding-check handler rejects the blank path before C5, and the update path performs its dataset lock and authorization check before it can request the embedding guard. `internal/dao/kb.go:383–390`, `internal/forkquery/route/route.go:428–439`, `internal/forkquery/route/handler.go:117–130`, `internal/service/dataset/fork_embedding_check.go:143–157`, `:172–179`, `internal/handler/dataset.go:1058–1072`, `internal/service/dataset/fork_routes.go:532–546`, `:581–587`, `internal/service/dataset/update.go:741–762`.

## 5. New round-two claims

- **Context tenant.** Verified for CE authorization policy. MCP read scope falls back to the context tenant. `WithTenantID` also reads it to preserve an existing tenant identity. Dataset and document checks and the CE readable-document query use the user and obtain tenant facts from resources. `internal/permission/policy.go:68–73`, `:173–191`, `:303–313`, `:511–550`, `internal/permission/types.go:44–50`, `internal/permission/query_scope.go:150–165`.
- **`update_test.go`.** Verified. Its accessibility match is the connector error assertion at `internal/service/dataset/update_test.go:786`.
- **§2 test lists.** The existing overlay log shows the named M4 golden and exactly the seven listed fixture test failures. This verifies the C1/C2-plus-M3 probe scope. The auth fake and the retained embedding overrides exist at `internal/forkquery/route/auth_test.go:31`, `internal/service/dataset/fork_embedding_check_test.go:397`, and `internal/service/dataset/fork_embedding_guard_test.go:207`. The DAO deletion list misses a test. For M4, the keyed expectation must support a code 100 response, and the case must be moved out of `answeredByShell` if registered in the deviation classification. The current deviation runner only accepts named refusals, and the classifier rejects duplicate cases. `internal/forkquery/route/golden_test.go:150–151`, `:883–905`, `:972–1006`. The probe failures are recorded in `build-wp17/u4-work/probe/unit.test.log:26762`, `:27659`, `:29056`, and `:57194–57215`.

## Findings

1. **UNIT** §3 and §5, dataset-ID spelling. **VERDICT** CHANGE. **VERIFIED.** **REASON** On the configured case-insensitive MySQL collation, `AccessibleE` accepts an authorized dataset under a case variant. The route later compares the request spelling with the canonical row and returns `RefuseDatasetIDSpelling`. The proposed helper passes the variant directly to `CheckResource`. Its SQL query can find the row, but `GetResources` indexes rows by stored ID and looks up the raw `ref.ID`. The helper consequently returns false and the route answers “You don’t own the dataset …” before the spelling refusal. The existing spelling test folds the ID before calling `DBStore.Accessible`, masking this difference. **EVIDENCE** `docker/docker-compose-base.yml:362–363`, `internal/dao/kb.go:383–395`, `internal/permission/database_source.go:326–331`, `:973–997`, `internal/permission/policy.go:602–628`, `internal/forkquery/route/route.go:433–439`, `:698–712`, `internal/forkquery/route/route_test.go:599–615`, `:843–858`. **SCOPE** Preserve the canonical-row access check and the original request spelling on the fork path. Exercise the real checker under collation-equivalent spelling.

2. **UNIT** §5 F6, empty-response placement. **VERDICT** CHANGE. **VERIFIED.** **REASON** The new return bypasses deterministic pre-worker registration failures. For example, `frameKB` carries a negative vision generation through, while `Register` rejects it for a vision delegation. Today that produces code 100 `FailDelegation`. The proposed branch returns empty success, or a flag refusal if present. An expired delegation deadline has the same precedence change. **EVIDENCE** `internal/forkquery/route/datasets.go:56–65`, `internal/forkquery/route/route.go:716–726`, `internal/forkquery/registry.go:156–160`, `:178–184`, `:249–258`, `internal/forkquery/vision_generation_test.go:107–118`, `internal/forkquery/route/answers.go:197–202`, `:300–302`. **SCOPE** Preserve delegation validation without issuing a token on the empty path. Pin its failure precedence.

3. **UNIT** §6 RV-1 (a)2. **VERDICT** CHANGE. **VERIFIED.** **REASON** With one readable valid document and one readable disabled document, the readable count equals the valid count. Removing the disabled-document leg and counting only valid rows still leaves nil scope. A fixture containing only disabled documents takes (a)1 and cannot prove (a)2. **EVIDENCE** `internal/permission/query_scope.go:150–165`, `internal/permission/database_source.go:1028–1045`, `internal/forkquery/route/route.go:678–679`, `:723–730`. **SCOPE** Use a readable valid row and a readable disabled row. Mutate the full-readability condition to compare the readable count with the total document count or to force a list whenever a non-valid row exists.

4. **UNIT** §2 DAO deletion and §6 old-rule mutants. **VERDICT** CHANGE. **VERIFIED.** **REASON** Following the deletion list leaves `TestKnowledgebaseDAO_LookupsReportDatabaseErrors` calling both removed methods. The M1, M4, M4-golden and C5 mutations also name a deleted method. An undefined method fails compilation before any pin runs. **EVIDENCE** `internal/dao/kb_test.go:224–237`, `internal/dao/kb.go:377–403`, `internal/forkquery/route/store.go:89–91`. **SCOPE** Include the remaining DAO test in the deletion or rewrite. Specify a compiling mutation for each pin, with the old rule supplied only in the mutation overlay or the relevant policy predicate mutated directly.

5. **UNIT** §6 M3-err. **VERDICT** CHANGE. **VERIFIED.** **REASON** Closing the database fails the dataset lookup. Dropping `user_tenant` fails the tenant-owner lookup. Both errors occur before the owner guard, so changing that guard leaves the error assertion green under either trigger. **EVIDENCE** `internal/permission/policy.go:499–516`, `internal/permission/database_source.go:38–48`, `:973–995`, `internal/permission/model_resources.go:73–84`. **SCOPE** Make the resource and owner lookups succeed, fail the subsequent caller-membership query, and assert that specific error on a private owner fixture.

6. **UNIT** §6 C5/F13. **VERDICT** CHANGE. **VERIFIED.** **REASON** A non-member requesting another user’s private dataset is rejected by `UpdateForkDataset`’s `OperationShare` check before `forkEmbeddingGuard` can call C5. This negative update assertion survives a regression in the C5 gate. The CheckForkEmbedding service entry reaches C5 directly. **EVIDENCE** `internal/service/dataset/fork_routes.go:532–546`, `:581–587`, `:735–740`, `internal/service/dataset/update.go:741–762`, `internal/service/dataset/fork_embedding_check.go:143–157`, `:172–179`, `:421–434`. **SCOPE** Use the private-denial case through `CheckForkEmbedding`. Through `UpdateForkDataset`, use a team-dataset admin distinct from the tenant ID and an embedding change with existing chunks. Assert the guard outcome.

7. **UNIT** §6 RV-1 scope pin. **VERDICT** CHANGE. **VERIFIED.** **REASON** Frame equality can pass while either the delegation or the release check receives the original scope. In particular, substituting nil only at `checkScope` still allows a returned document if it belongs to a delegated dataset. **EVIDENCE** `internal/forkquery/route/route.go:723–730`, `:782–785`, `:1007–1029`. **SCOPE** Capture `Register.Documents` as well as both frame fields. Exercise the release check with an otherwise valid worker response naming an in-dataset document outside the narrowed scope.

## REVISE

- **Regression in the proposed change.** The checker migration drops an existing collated-ID refusal, and the empty-response branch can replace a pre-worker delegation failure.
- **Regression in the proposed verification.** The DAO deletion leaves a compile failure, and the named mutants and assertions leave gaps in the disabled-document, owner-path error, C5 update and scope wiring checks.
- **Pre-existing.** Release-time document recheck verifies existence and dataset membership. It does not re-evaluate per-document readability. The full-readability nil scope also retains the fork’s status-blind visual-neighbor fetch. The zero-hit scroll and 10,000-document boundary are existing worker behaviors whose trigger expands under U4 narrowing. `internal/forkquery/registry.go:404–425`, `vision_sidecar/vendor/rag/nlp/search.py:822–841`, `:1809–1815`, `vision_sidecar/canonical_query.py:250–253`.


## Verification (claude, the invoking reviewer agent; each cite reopened at `4d904b8ed` via `git show`)

Read-rule check: every Codex command against `/home/jo/rf/ragflow_go-wp17` was `git show 4d904b8ed:`, `codegraph` or git metadata. None read the working tree (log `/tmp/ragflow-go-codex-review-u4r2.out`, commands filtered by the worktree path).

### Findings after verification

| # | Severity | File:Line (4d904b8ed) | Issue | Fix | Status |
|---|---|---|---|---|---|
| 5 | CHANGE (**time-sensitive**: the M3 implementer is building this pin now from `brief_m3_implementer.md:58`) | `permission/policy.go:500-516`, `database_source.go:973-995`, `model_resources.go:73-84` | M3-err's "closed or broken DB" fails `loadResources` (the dataset `Find`) or `loadTenantOwnerIDs` (`user_tenant` owner query) before the owner branch. The mutant at the M3 guard cannot turn the pin red. | Inject a fault that fires only on the caller-membership query (`GetMembership`, `database_source.go:38-48`) after both resource loads succeed, on a private owner fixture. Otherwise record the M3-err pin as a "fact" with no mutant. | VERIFIED |
| 1 | CHANGE, regression. Outside the strict r1->r2 delta, but it answers task 3/4 on the same helper. | `dao/kb.go:385` (collated `id = ?`), `permission/database_source.go:973` (`id IN ?`), `:326-331` (map lookup by raw `ref.ID`), `policy.go:602-628`, `route.go:433-439, 702-712`, `docker/docker-compose-base.yml:363` (`utf8mb4_unicode_ci`) | On MySQL, a case or trailing-space variant of an authorized dataset id passes `AccessibleE` today, and the route then answers `RefuseDatasetIDSpelling`. Through `DatasetReadable`, the SQL finds the row, but `datasetsByID[ref.ID]` misses, so the result is `ErrResourceNotFound` → false → 102 "You don't own the dataset X.". `TestDatasetIDSpelling` (`route_test.go:845-858`) stays green because `patchStore.Accessible` folds the id before the store (`:599-612`). | In the helper, read the dataset row by the request id under the DB collation (as `AccessibleE` did) and pass the stored `kb.ID` to `CheckResource`. Pin on a collating DB: a MySQL integration-tier case, or a SQLite fixture whose `knowledgebase.id` is `COLLATE NOCASE`. It must not go through `patchStore`. | VERIFIED |
| 2 | CHANGE, regression. This is the "yes" answer to task 3b. | `route.go:723-727` (`FailDelegation`), `registry.go:178-184` (deadline), `:193-196` (id pattern), `:249-252` (`qdrant.VisionName`), `vision_generation_test.go:107-118` (generation -1 → `ErrVisionName`) | The empty 200 placed before `Register` skips `Register`'s deterministic validation. Example: a vision dataset with generation -1 and an empty readable set answers 200 (or the flag refusal), where today it answers code 100 `FailDelegation`. F6's disposition says "after the last pre-worker refusal", and the `Register` failure is one. | On an empty scope, run the same validation without issuing a frame: `Register` with `Documents: nil` and an immediate `Release`, or a validate-only registry method. Then answer the flags, then the empty 200. Pin: generation -1 plus an empty readable set → `FailDelegation`. Alternative: record the precedence as an L29 deviation, which is a lead ruling. | VERIFIED |
| 3 | CHANGE | `permission/query_scope.go:98-114` (valid-only readable set) | The RV-1 (a)2 mutant ("drop the non-valid leg, count valid only") leaves the (a)2 pin green, because a readable disabled document still gives readable == valid → nil. That mutant does turn the **(a)3 unreadable-disabled** cell red. | Re-pair: keep that mutant on (a)3's unreadable-disabled cell. Give (a)2 a new mutant: "compare the readable count with the total document count" or "force a list when any non-valid row exists". The fixture needs one readable valid document and one readable disabled document. | VERIFIED |
| 4 | CHANGE | `dao/kb_test.go:229-241` `TestKnowledgebaseDAO_LookupsReportDatabaseErrors` | The test calls `AccessibleE` and `Accessible`, and §2's deletion list omits it: compile break. The probe never applied the deletions, so it did not surface this. The M1/M4/M4-golden/C5 mutants ("C1 back on `AccessibleE`") also name a deleted method. | Add the test to the deletion list. Express the old-rule mutants as an overlay of the restored DAO function, or mutate the checker facts the F11 disposition named. | VERIFIED |
| 6 | CHANGE | `service/dataset/fork_routes.go:581-587`, `update.go:741-762` (`OperationShare` under the update lock) | Through `UpdateForkDataset`, a non-member is refused by `lockAccessibleDatasetForUpdate` before `forkEmbeddingGuard` reaches C5, so that negative assertion does not witness C5. | Put the negative C5 cell on `CheckForkEmbedding` only. On the update path, pin the positive leg (embedding change, `chunk_num > 0`, guard reached). | VERIFIED |
| 7 | CHANGE | `route.go:723-730, 782`, `checkScope` `:1010-1020` | The RV-1 scope pin asserts only the captured frame. A wrong `Register.Documents` or `checkScope` argument passes it. For example, nil at `checkScope` falls to the dataset-membership check at `:1021-1029` and admits an in-dataset doc outside the scope. | Also capture `Register`'s `Documents`. Add a worker answer naming an in-dataset document outside the narrowed scope → `FailScope`. | VERIFIED |
| 8 | NIT (Codex §5 note) | `route/golden_test.go:143-151` (`answeredByShell` lists the case), `:972-1006` (`runDeviation` accepts only a named refusal), `:883-905` (classification rejects duplicates) | M4-golden's "Go-side deviation set" cannot use the existing deviation runner, because the expected answer is code 100 LookupError, not a refusal. The case must also leave `answeredByShell`. | Name the mechanism in §2: a new class in `TestGoldenClassification` with its own runner, and the case removed from `answeredByShell`. | VERIFIED |
| 9 | NIT (claude) | `permission/query_scope.go:111-116` | `ListReadableDocumentIDs` returns **nil**, not `[]string{}`, for an empty result when the candidates are nil. nil is also the function's own "all readable" input convention. | §5 should say (a)1 tests `len(...) == 0` and builds `[]string{}` explicitly. The (a)1 and (d)-all pins already catch the error. | VERIFIED |

### Dispositions table, corrected
- **F11: NOT APPLIED** (Codex: WRONG). The disposition says the mutants target `datasetResource` (`database_source.go:1021`, `TenantMember`) and `GetMembership`, through a test-only fixture, or are dropped as facts. r2 §6 still says "C1 back on `AccessibleE`" for M1, M4 and M4-golden. The compile problem is finding 4.
- **F13: APPLIED** (Codex: WRONG). r2 has the C5 pin through `CheckForkEmbedding`/`UpdateForkDataset` and both disabled-doc cells. The mutant gaps are findings 3 and 6 (task 2).
- **F6: WRONG**, as Codex said (finding 2).
- The others are APPLIED, as Codex said. Spot-checked: F4 (`policy.go:594-595, 654-656`); F8 (`stub.go:37-39`, `database_source.go:66-81`); F9 (`handler.go:125-130`); F10 (`registry.go:395-403`).

### Task answers (verified)
- **§5 one scope:** yes, once the scope is assigned after `:675-677` and passed as `retrieve`'s `docIDs`. Pin coverage gap: finding 7.
- **Empty 200 placement:** yes, it changes one other answer, the `Register` pre-worker failures (finding 2). The dataset-loop refusals (`:702-719`) and the `toc_enhance`/`use_kg` order (`:770-775`) are kept. Metadata enrichment never refuses on zero chunks (`:779`).
- **§3 blank inputs:** all three keep their former answers (Codex §4 confirmed): `Shell.serve` 102, `Upstream` false, C5 "no authorization".
- **New claims:**
  - Ctx tenant: true for checks. `types.go:47` `WithTenantID` also reads it, but as a setter.
  - `update_test.go:786` is `IsConnectorNotAccessibleErr`: true.
  - §2 test lists: complete for the probe's red list. Incomplete for the deletions (finding 4).

### Verdict
- Codex: **REVISE**.
- Claude: **ACCEPT-WITH-CHANGES**, on the condition that the lead adopts the stated edits for findings 1-7. Each is a local text edit to §2/§3/§5/§6 with a named pin and mutant.
- Only finding 2's alternative (record the precedence in L29 instead of validating) would be a new ruling. If the lead takes that route, the verdict is REVISE for that item alone.

### Remaining risk (cap round)
- **Regression in the proposed change:**
  - finding 1 (collated-id answer changes from `RefuseDatasetIDSpelling` to 102 "don't own");
  - finding 2 (a corrupt-row or expired-delegation precedence changes on an empty scope).
- **Regression in the proposed verification:** findings 3-7 (one compile break; pins or mutants that cannot go red or do not witness their cell).
- **Pre-existing:**
  - `Recheck` does not recheck per-document readability (`registry.go:404-425`);
  - the status-blind visual-neighbour fetch (`search.py:822-841`);
  - zero-hit scroll and the 10000 cap. These are worker behaviour, and U4 narrowing widens their trigger; recorded L29 edges.
