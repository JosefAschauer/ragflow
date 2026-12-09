# Implementer brief: WP17 U4, callers and `/retrieval` access (RV-1, RV-2) (2026-12-09, lead)

## Hard facts (lead-verified this session)

**Worktree and base:**
- Work in `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, HEAD `66e460a7e` (M3 closed, not pushed). Commit
  there.
- Do not create another worktree. Do not push. Do not edit the main checkout `/home/jo/rf/ragflow_go`. Its `AGENTS.md`
  is modified and is not ours.

**Design and line numbers:**
- The design is `docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u4/enum_u4.md`, at **r3 plus the lead's r3a
  block** in §5. Read it in the main checkout, which holds the r3a edits; the worktree copy is older.
  - Implement §2-§6.
  - The binding review items are in `review_enum_dispositions_r2.md` ("Binding on the callers diff review") and in r3a.
- The line refs in `enum_u4.md` are T5 (`4d904b8ed`) numbers. Between T5 and `66e460a7e` only three files changed:
  `internal/permission/policy.go`, `internal/permission/m3_lab_test.go` and `docs/develop/go_lab_rebase_prompt.md`.
  Every other ref holds as written.

**Starting points:**
- The probe `/home/jo/rf/ragflow-go-lab/build-wp17/u4-work/probe/{store.go,registry.go}` is a **starting point, not
  the design**. Its `DatasetReadable` (`registry.go:430-444`) is the r2 helper. The r3 deltas you must add are:
  1. Read the dataset row by the **request id** first (`Where("id = ?", kbID)`, the DB collation applies). No row →
     `false, nil`. Then run the checker on the **stored** `kb.ID`. The route's spelling refusal (`route.go:707-711`)
     then answers a collated variant as today.
  2. The blank-`kbID` guard stays first.
  3. The error table is §3, as written.
- **Probe stop-rule control.** With the callers moved onto the checker (no fixture fixes), exactly these tests went
  red in `probe/unit.test.log`:
  - `forkquery` `TestRecheckReevaluatesAccess`;
  - `route` `TestGoldens` (the case `team dataset, tenant disabled`) and `TestUpstreamInaccessibleIDGoesToTheFork`;
  - `server/api` `TestRetrievalByKind{OwnerAPIKeyIsUpstream, SessionTokenIsUpstream, MemberAPIKeyIsUpstreamAsTheMember,
    UpstreamAuthRefusalStops, ThroughTheRouter}`.

  §2 maps each one to its fix. **Any other red test means stop and report it.** Do not edit an upstream test to
  make it pass.

**What stays:**
- C3 (`DBStore.JoinedTenant`, `models.go:217`) and C4 (`ingestion/forkrun/chatmodel.go:261`) are **unchanged**. They
  keep `UserTenantDAO.IsJoinedTenant` (F1 ruling, D8 third exception).
- `TenantDAO.GetJoinedTenantsByUserID` stays. So do `IsJoinedTenant`, its test, `DBStore.JoinedTenant` with
  `TestJoinedTenantReadErrorIsAStoreError`, and the R4 chat/image2text goldens.
- The `route.Store` method `Accessible` **stays** (its body becomes `forkquery.DatasetReadable`). The test wrappers
  that delegate to it stay unchanged: `route_test.go:610` `patchStore` (folds ids, a SQLite collation stand-in),
  `golden_test.go:566`, `upstream_test.go:234,267`, `retrieve_test.go:221`, `server/api/fork_retrieval_kind_test.go:124`,
  and the `service/dataset` overrides `fork_embedding_check_test.go:397` and `fork_embedding_guard_test.go:207`.

**Closed touch list** (lead's unrestricted sweep for `AccessibleE`, `GetJoinedTenantIDsByUserID` and `APITokenTenant`
over code, tests and live docs; audits and the ledger history excluded):
- **Code:**
  - `dao/kb.go:370-404`: delete `Accessible` and `AccessibleE`.
  - `dao/user_tenant.go:96-108`: delete `GetJoinedTenantIDsByUserID`.
  - `forkquery/registry.go`: the `:375` comment and `:396` move to `DatasetReadable`.
  - `forkquery/route/store.go:89-91`: `Accessible` moves to `DatasetReadable`.
  - `forkquery/route/store.go:276`: rename to `APITokenUser` (RV-2).
  - `forkquery/route/auth.go:28-29,70-86`: RV-2.
  - `forkquery/route/route.go`: the `Shell.serve` attach, RV-1, and the empty-scope path in `retrieve`.
  - `service/dataset/fork_embedding_check.go:161`: comment only, "tenant_id" becomes "requester (user id)".
  - The new `forkquery.DatasetReadable`, in a lab-only file of `internal/forkquery`. Your choice of name, for example
    `dataset_readable.go`.
- **Tests:**
  - `dao/kb_test.go`: delete `TestKnowledgebaseDAO_Accessible` (`:103`), `TestKnowledgebaseDAO_AccessibleEReturnsDatabaseErrors`
    (`:149`) and `TestUserTenantDAO_GetJoinedTenantIDsByUserID` (`:205`). Remove only the `AccessibleE`/`Accessible`
    lines of `TestKnowledgebaseDAO_LookupsReportDatabaseErrors` (`:224-235`); the test stays.
  - `route/auth_test.go:31`: the fake is renamed.
  - The seven owner-row fixture fixes and the M4-golden class (§2).
  - New pins (§6).
- **Docs** (`docs/develop/go_lab_rebase_prompt.md`): L29 `:2038`, `:2043`, `:2076`, plus a new bullet; L42 `:3359`;
  `:4855`. The text is given below.

**Error reach of the new error rows** (`DatasetReadable` returns an error where `AccessibleE` returned false: empty
user, `ErrInvalidPermission`/M6):
- `/retrieval` answers HTTP 200 `code 100` (`route.go:84-94`).
- `Handler.Upstream` falls through to the fork route (`handler.go:127-129`).
- C5 answers `storeRaised` (`fork_embedding_check.go:121`). That is the check route's raised answer, and on
  `UpdateForkDataset` the guard's refusal (`fork_routes.go:546`).
- The forkeval jobs (`forkeval/jobs/runner.go:549,666`) get the error from `RetrieveLegs`. The row is marked failed
  through `r.call`, as for any store error.

No entrant produces an empty user today (§3). Report a path you find that does.

**`retrieve` today:**
- `retrieve` registers the delegation at `route.go:723-727` and **defers** `Release(token)`.
- `Register` (`registry.go:156-269`) validates, prunes expired entries and stores the entry. It has no other effect.
- So on the empty scope: call `Register` with `Documents: nil` and keep the existing defer. Then refuse `toc_enhance`,
  then `use_kg`. Then answer the empty 200, with no frame.

**Collation (r3a):** RV-1's `ReadableDocumentIDs`, `DocumentCounts` and the per-document checks take the **stored**
dataset ids of the `KnowledgebasesByIDs` rows (`route.go:442`), never the request spelling. `ListReadableDocumentIDs`
groups by the stored `kb_id`, so a collated request id would get an empty set and a wrong 102.

**Runner** (`/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh`; it sets
`GO_LAB_BUILD=…/build-wp17` and the Go 1.27.4 toolchain, under `flock`):
- **Unit tier:** `WT=/home/jo/rf/ragflow_go-wp17 bash <runner> test ./internal/forkquery/...`. For the full tier:
  `test ./... -v`.
- **MySQL integration tier:** `WT=/home/jo/rf/ragflow_go-wp17 bash <runner> mysql -run '<Name>' ./internal/forkquery/route/`.
  It runs `docker/go-lab-mysql-it.sh`: a throwaway DB in the lab MySQL, `RAGFLOW_GO_TAGS=integration`.
- **H-coll** goes in `internal/forkquery/route/store_mysql_integration_test.go` (`//go:build integration`). Model it on
  `TestDBStoreMySQLCollation` and `TestGoldensMySQL`, and use its `mysqlTestDB` helper. One package per run.
- Never run raw `go test` or `go build`.

**Mutants:** run them as read-only overlays of a mutated copy, the way M3 did. Example:
`BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/internal/forkquery/dataset_readable.go,readonly"`.
- Put the copies and logs under `/home/jo/rf/ragflow-go-lab/build-wp17/u4-work/callers/`.
- Every mutant edits shipped code (§6 "Mutant") or is a checker-fact overlay (M1, M4, M4-golden, C5).
- Nothing in the tree is reverted by hand.

**Tools and rules:**
- The worktree has its own CodeGraph index: run the `codegraph` CLI from the worktree.
- Serena `find_referencing_symbols` finds callbacks and method values.
- Use Grep only for literals.
- `/home/jo/rf/ragflow_go/.claude/CLAUDE.md` applies: the AGENTS.md digest, GORM bound ids, verification commands.
- Never `Take(&x, id)` with a string id.

## Task (gated stages; one commit at the end)

0. **Impact first.** Run `codegraph impact`/`callers` on these symbols:
   - `KnowledgebaseDAO.AccessibleE`, `KnowledgebaseDAO.Accessible`, `UserTenantDAO.GetJoinedTenantIDsByUserID`;
   - `DBStore.Accessible`, `DBStore.APITokenTenant`;
   - `Registry.Recheck`, `Shell.serve`, `Shell.retrieve`;
   - the `route.Store` interface.

   Add Serena `find_referencing_symbols` for the interface methods. Report every caller and implementer. Any site
   outside the touch list means stop and report.

**Stage A: the helper and the callers.**
1. Add `forkquery.DatasetReadable` with the r3 deltas, then move C1/C2/C5:
   - `DBStore.Accessible` calls the helper.
   - `Recheck` uses `DatasetReadable(ctx, r.db, ds.ID, e.UserID)`, and its comment changes with it.
   - The `:161` comment is fixed.
2. Make the deletions and the `kb_test.go` edits.
3. Fixtures:
   - Seed the owner `user_tenant` row in the seven fixtures (§2). M6 keeps a pin of its own.
   - Rewrite `MemberAPIKeyIsUpstreamAsTheMember` for RV-2 in stage B.
   - Move M4-golden into a new deviation class for checker answers, keyed by case name and citing L29. It is not
     `runDeviation`, and it leaves `answeredByShell`. The oracle file is unchanged.
4. **Gate A:** run `./internal/dao/... ./internal/forkquery/... ./internal/server/api/... ./internal/service/dataset/...`
   green (MySQL-free).

**Stage B: RV-2.** Rename `APITokenTenant` to `APITokenUser`: `Pluck("user_id")`, and a NULL or empty value means no
user, the same as an unknown token. Rename `auth.go` and the fake to match. **Gate B:** the same packages, green.

**Stage C: RV-1** (§5, with r3a).
1. Add the `Shell.serve` identity attach.
2. Add the `Store` methods (`ReadableDocumentIDs`, `DocumentCounts`, `DocumentReadable`) to `DBStore` and to the
   SQLite test stores. They run on the real checker; no mocks.
3. Explicit ids (b)/(d): drop a readable disabled id; refuse a foreign id; if every id drops, the scope is `[]string{}`.
4. The implicit scope (a)1-3, computed once before `s.retrieve` and after every refusal at `:504-677`.
5. The one scope reaches all four consumers: `params.DocIDs`, `Register.Documents`, the frame `Documents` and
   `checkScope`.
6. The empty-scope path inside `retrieve`, in the order given above.

**Gate C:** run `./internal/forkquery/... ./internal/server/api/...` green.

5. **Pins:** follow the §6 table exactly, one test per cell, plus the H-coll cells: the request id with case or
   trailing space, with no `document_ids`, and with explicit `document_ids`. All of them must answer
   `RefuseDatasetIDSpelling`.
   - Write the input-shape × code-path table before the pins.
   - Name the pins `TestU4…`.
6. **Mutation:** run every §6 mutant, plus one for r3a: give `ReadableDocumentIDs` the request-spelled ids, and the
   explicit-ids H-coll cell must go red. Report a mutant × pin matrix. Every pin needs at least one red mutant, except
   the cells §6 marks "fact".
7. **Verification:**
   - The full unit tier, `./... -v`. Report the rc, the `ok` count and the FAIL/panic count, with the greps from
     `build-wp17/u4-work/step1/runs.sh`. The baseline is 189 `ok`, 0 FAIL at `66e460a7e`.
   - The H-coll pins on the MySQL tier, plus `TestDBStoreMySQLCollation` and `TestGoldensMySQL` as the control.
   - `bash build.sh --go` through the runner (`build --go`). Then run `--help` on the built server binary for the
     `--api` and `--ingestor` modes, and confirm which `ld.lld` was selected.
8. **Docs** go in the same commit (see "Doc text"). Fill in the pin names.
9. **Commit** once on `wp17/merge-v110`, using the repository's configured git user. Message:
   `fix(wp17 u4): fork access callers on the tag's checker (C1/C2/C5), RV-2 token user, RV-1 readable set; pins; L29/L42`.
   End the message with:
   ```
   Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
   Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3
   ```
   If a gate fails and you cannot fix it inside the touch list, do not commit. Report it.

## Doc text (`docs/develop/go_lab_rebase_prompt.md`)

**L29 `:2038`:** replace "`KnowledgebaseDAO.AccessibleE` keeps the fork rule for `internal/forkquery` only." with
"`KnowledgebaseDAO.AccessibleE` kept the fork rule for `internal/forkquery` only, until WP17 U4 (below) deleted it."

**L29 `:2042-2043`:** replace "its recorded deviations, M3 and the five `AccessibleE`/`IsJoinedTenant` callers are U4's."
with "its recorded deviations, M3 and the fork-rule callers are U4's (the M3 and callers bullets below)."

**L29: new bullet** after the M3 bullet, before "Pins:":
```
- Callers (WP17 U4; PLAN §1 D8, §8 RV-1, RV-2): three of the five fork-rule sites move to the tag's checker through
  one helper, `forkquery.DatasetReadable(ctx, db, kbID, userID)` (`internal/forkquery/<file>`): the route's dataset
  check (`route.DBStore.Accessible`, used by `Shell.serve`, `Handler.Upstream` and the fork embedding check
  `service/dataset/fork_embedding_check.go`) and the delegation recheck (`Registry.Recheck`). The helper binds its
  own user argument, reads the row by the request id (the database collation applies) and checks the stored id, so a
  differently spelled id still answers the route's spelling refusal. A blank dataset id is a denial; an empty user,
  a tenant with no active owner (M6) or a read failure is an error, not a denial. `KnowledgebaseDAO.Accessible`/
  `AccessibleE` and `UserTenantDAO.GetJoinedTenantIDsByUserID` are deleted. The two tenant-to-tenant model-provider
  checks (`route.DBStore.JoinedTenant`, `ingestion/forkrun/chatmodel.go`) keep `IsJoinedTenant`: CE upstream refuses
  this case; the lab keeps the fork's join rule (`IsJoinedTenant`). Deviations from the fork rule on these routes:
  the dataset owner is its creator; a tenant admin counts as a member; a document needs both the dataset and the
  document check; M1 (an admin reads team datasets), M4 (a member of a disabled tenant keeps team datasets; the
  golden `team dataset, tenant disabled` is answered by the checker), M5 (a tenant owner does not read a member's
  private dataset) and M6 (no active owner: an error). In the `!ee` build a feature-role id is no membership, so such
  a member is denied, as in the fork. `/retrieval` takes the API token's `user_id` (RV-2; a blank one is no user)
  and narrows every request to the caller's readable documents (RV-1): explicit foreign ids are refused, readable
  disabled ids dropped, and an empty readable set answers an empty result without a worker call (the delegation is
  still registered and released, and `toc_enhance`/`use_kg` are refused first, as before). Pins: `<names>`.
```

**L29 Pins bullet (`:2076-2079`):**
- Remove `TestKnowledgebaseDAO_Accessible` and `TestKnowledgebaseDAO_AccessibleEReturnsDatabaseErrors`.
- Keep `TestKnowledgebaseDAO_LookupsReportDatabaseErrors` and `TestUserTenantDAO_IsJoinedTenant`. Change their
  parenthesis to "(the model-provider join rule)".
- Grep each remaining pin name. Report any that no longer exists; do not drop it silently.

**L42 `:3358-3359`:** replace "the route's `AccessibleE` runs as a second check" with "the route's dataset check
(`forkquery.DatasetReadable`, the tag's checker bound to that user) and its readable-document narrowing (L29) run as
a second check".

**`:4855`:** replace "M3 and the five `AccessibleE`/`IsJoinedTenant` callers: owner U4." with "M3 and the fork-rule
callers (three on the tag's checker, two keep `IsJoinedTenant`): U4, L29."

## Report
Return:
- the commit id;
- the impact result;
- the shape table;
- every command with its rc and counts;
- the mutant × pin matrix;
- for each binding item (#1-#4, #6-#9 and r3a), its pin and its red mutant;
- open risks.

Report each failure as UNIT, VERDICT, REASON, EVIDENCE (file:line or command output), SCOPE.
