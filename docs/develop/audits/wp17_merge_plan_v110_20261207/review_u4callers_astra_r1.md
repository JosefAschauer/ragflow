Reviewer: codex gpt-6-astra (profile: default)

# WP17 U4 callers diff review, astra r1 (2026-12-09)

Scope: `git -C /home/jo/rf/ragflow_go-wp17 diff 66e460a7e a6ad1c9b9` (20 files), brief `inputs/u4/review_callers_brief.md`.
Codex 0.175.0, `codex exec -m gpt-6-astra -s read-only --cd /home/jo/rf/ragflow_go-wp17`, prompt inline (non-empty
confirmed in the output head), exit 0. Codex ran 37 `codegraph` CLI queries and 4 Serena `find_referencing_symbols`
calls, and no other Serena tools. The worktree status after the run is unchanged: only the pre-existing untracked
`.codegraph/` and `.serena/`. The raw output is at `/tmp/claude-1000/s/604798457492/scratchpad/codex_u4callers_astra.out`
(a scratch file, not retained).
Neither Codex nor the merging reviewer re-ran any test. The test evidence is the implementer's logs: `full_unit2.log`
(189 ok, 0 FAIL), `hcoll_mysql2.log`, and `mut/*`.

## Impact checked
- **Tools.** Both Codex and the reviewer used the `codegraph` CLI on the worktree index. Codex added Serena
  `find_referencing_symbols` for `Store.Accessible`, `ReadableDocumentIDs`, `DocumentCounts` and `DocumentReadable`.
- **`DatasetReadable`** is called by:
  - `DBStore.Accessible` (`route/store.go:104`);
  - `Registry.Recheck` (`registry.go:394`);
  - one test.
- **`Store.Accessible`** is called by:
  - `Shell.serve` (`route.go:437`);
  - `Handler.Upstream` (`handler.go:127`);
  - `forkEmbeddingCheck` (`fork_embedding_check.go:173`, C5).
- **`Shell.serve`** is called by:
  - `Serve` (`:115`);
  - `Retrieve` (`:148`, which the retrieval adapter calls);
  - `RetrieveLegs` (`:195`).
- **The scope helpers and `Recheck`:**
  - `Shell.retrieve` is called only by `serve` (`:709`).
  - `explicitScope` is called only by `serve` (`:519`), and `implicitScope` only by `serve` (`:702`).
  - `Recheck`, through the `Delegations` interface (`frame.go:65`), is called only by `retrieve` (`:914`).
- **New `DBStore` methods** (`ReadableDocumentIDs`, `DocumentCounts`, `DocumentReadable`): their only callers are the two
  scope helpers.
- **`DBStore.APITokenUser`** is reached through the `AuthStore` interface from `Authenticate`.
- **Store implementers:** `DBStore`, plus 13 test types that all embed `Store` or `DBStore`. This is the same list as
  the implementer's gopls Stage 0 table.
- **Deleted DAO methods:** a literal grep finds no live reference to `AccessibleE`, `KnowledgebaseDAO.Accessible`,
  `GetJoinedTenantIDsByUserID` or `APITokenTenant`.
- **`UserTenantDAO.IsJoinedTenant`** is still live: `route/store.go:287` (`JoinedTenant`, C3) and
  `forkrun/chatmodel.go:261` (C4).

## Answers Q1-Q7
Each answer was checked at the code by the reviewer unless it is marked "Codex-cited".

- **Q1 (satisfied).**
  - On an empty scope, `retrieve` (`route.go:838-857`) does these steps in order:
    1. `Register` with `Documents: nil`;
    2. `FailDelegation` on an error;
    3. the deferred `Release`;
    4. `toc_enhance`;
    5. `use_kg`;
    6. `emptyResult()`, with no frame.
  - The pre-worker answers (the spelling refusal at `:821`, the store failure at `:823`, `frameKB` at `:830`) still come
    before `Register`.
  - Pins: `TestU4EmptyScopeStillValidatesTheDelegation` (body read: generation -1 gives `FailDelegation` and no frame),
    and the `EmptyScopeRefuses*` pins, which also assert that the token is released once.
- **Q2 (satisfied).**
  - `dataset_readable.go:29-37` reads the row by the request id and runs the checker on `stored[0]`.
  - `storedIDs` (`route.go:456-459`) feeds both `explicitScope` (`:519`) and `implicitScope` (`:702`).
  - `DocumentReadable` takes document ids, not dataset ids.
  - One read uses the request spelling before the spelling refusal: the pre-existing ownership read
    `DocumentIDsOfDatasets` (`:495`). It matches under the collation and is not a readable-set call.
- **Q3 (satisfied).**
  - One slice reaches all four consumers:
    - `params.DocIDs = scope` (`:708`);
    - `Register.Documents` (`:844`), which is nil only on the empty path;
    - the frame `Documents` (`:859`);
    - `checkScope` (`:911`).
  - `explicitScope` starts from `[]string{}` and never returns nil except with an error. `implicitScope` returns
    `[]string{}` explicitly when nothing is readable. So `Register` never receives `[]string{}`.
  - Pin: `TestU4ScopeReachesEveryConsumer` (body read) asserts that the frame, `params.DocIDs` and `Register.Documents`
    are equal, and that a substituted out-of-scope `doc_id` gives `FailScope`, for both the implicit and the explicit
    cell.
- **Q4 (satisfied).**
  - `serve` attaches the identity at `:399` for every entrant.
  - `Recheck` passes `e.UserID`, and `DatasetReadable` binds it itself.
  - `APITokenUser` plucks `user_id` into `sql.NullString`; NULL or `""` answers not found.
  - `Authenticate`'s `UserByID` path is otherwise unchanged (`auth.go:70-80`).
- **Q5 (satisfied).**
  - Checked at the code:
    - On `/retrieval`, the error goes through `errorAnswer` to `FailStore`, code 100 (`route.go:85-94`).
    - `Upstream` answers false on an error (`handler.go:127-129`).
    - C5 answers `storeRaised` (`fork_embedding_check.go:121`).
    - `Recheck` wraps the error, so `recheckFailure` answers `FailStore`; a revocation answers `FailRecheck`
      (`route.go:1056-1063`).
    - Every `serve` entrant refuses an empty user first (`:103`, `:140`, `:176`).
  - Codex-cited, not re-read by the reviewer:
    - the adapter (`retrieval/adapter.go:145`);
    - the forkeval jobs (`jobs/runner.go:549,666`);
    - the update-guard refusal (`fork_embedding_check.go:426`).
  - See finding 3 for an error row the brief's error-reach list does not cover.
- **Q6 (satisfied).** No live caller of the deleted methods remains. The rewritten `LookupsReportDatabaseErrors` test
  drops `tenant` and requires an error from the live `IsJoinedTenant`.
- **Q7 (satisfied).**
  - Every mutant log named in the report has at least one `--- FAIL`, with three exceptions:
    - `hblank_noguard`, the recorded survivor;
    - `hcoll_requestid` and `r3a_requestids` on the unit tier, because SQLite does not collate. Their `.mysql.log`
      files are red, with 5 and 3 FAILs.
  - **H-blank (Codex correction, the reviewer agrees at `dataset_readable.go:25-31`).** The guard is not dead code. It
    runs before the row read, so when that read fails, a blank id stays a denial instead of becoming an error, and it
    saves a query. The mutant survives because the fixture's database is healthy, not because the guard is
    unreachable.
  - Keep the guard, and correct the wording "unreachable behind the row read" in `impl_report.md` and wherever it was
    copied.

## Findings (Codex reported none; the three below are the merging reviewer's)

### 1. Scale cost of the readable-set call
- **UNIT:** RV-1 readable-set call (implicit and explicit).
- **VERDICT:** PLAUSIBLE. **Severity:** Low.
- **Class:** pre-existing in the tag's checker (upstream parity), newly reached by the fork `/retrieval`.
- **REASON:**
  - Every fork `/retrieval` request now calls `ListReadableDocumentIDs`. No policy implements `documentReadScope`, so
    the call takes the per-dataset fallback.
  - That fallback lists and loads every document of the dataset (`Checker.QueryScope` → `Scope`). It then builds
    `document.id IN (<every accessible id>)`.
  - A partially readable dataset also sends its whole readable list as `Delegation.Documents`, and `Recheck` runs
    `id IN ?` over that list.
  - The cost is O(documents) per request. Above MySQL's 65,535 prepared-statement placeholders, every request would
    fail with `FailStore`.
  - Upstream's own retrieval makes the same call (`service/nlp/retrieval.go:195-200`).
- **EVIDENCE:**
  - `permission/query_scope.go:150-164`, `:178-196`;
  - `permission/types.go:411-415`;
  - `route.go:761-786`;
  - `registry.go:411`.
  - Not reproduced, and lab dataset sizes not checked.
- **SCOPE:** no U4 code change. Record it as an L29 edge next to the 10000 cap. Before deploy, run a read-only query for
  the maximum document count per dataset on the lab DB.

### 2. Race in the implicit-scope count comparison
- **UNIT:** RV-1 `implicitScope` count comparison.
- **VERDICT:** PLAUSIBLE. **Severity:** Low.
- **Class:** regression (new code), a narrow race.
- **REASON:**
  - `len(readable)` is compared with a valid count that is read separately.
  - Suppose, between the two reads, a readable valid document goes away and a valid document the user cannot read
    appears (another user's upload into a private dataset). The counts then match and the scope becomes nil
    (unrestricted).
  - `Recheck` does not recheck per-document readability (recorded as pre-existing), so nothing catches this later.
- **EVIDENCE:** `route.go:766-774`; `registry.go:402-424`.
- **SCOPE:** `implicitScope` only. Either take "every valid document is readable" from a single read, or accept the race
  and record it. Not blocking.

### 3. A blank-owner document fails the whole dataset
- **UNIT:** RV-1 / error reach.
- **VERDICT:** PLAUSIBLE. **Severity:** Medium if such rows exist, otherwise none.
- **Class:** pre-existing checker behaviour (upstream parity), newly reached by the fork `/retrieval`.
- **REASON:**
  - Take a document whose `user_id` and `created_by` are both blank.
  - `documentResource` gives it an empty `OwnerUserID` (`database_source.go:1028-1033`).
  - `resolveResourceForUser` then returns `ErrInvalidPermission` ("incomplete resource authorization facts",
    `policy.go:518-520`).
  - `communityPolicy.Scope` returns any non-denial error for the whole scope (`policy.go:144-147`). So
    `ListReadableDocumentIDs` fails, and every fork `/retrieval` on that dataset answers `FailStore`, code 100. This
    holds on both the implicit and the explicit path, because `Scope` checks every document of the dataset.
  - `DocumentReadable` on such a non-valid document also fails.
  - Before this diff, the fork route did not depend on document owners. The schema allows these rows: `created_by` is
    NOT NULL but may be `''`, and `user_id` defaults to `''`.
  - The reviewer did not enumerate the writers that could store a blank `created_by`. This is the same blind spot as the
    implementer's risk #10, which covers only the fallback to `created_by`.
- **EVIDENCE:** the code lines above; `entity/document.go:30,37`.
- **SCOPE:** no code change in this diff (checker parity). Before deploy, run a binding read-only lab count:
  `SELECT kb_id, COUNT(*) FROM document WHERE TRIM(user_id)='' AND TRIM(created_by)='' GROUP BY kb_id`. If it returns
  rows, the lead decides between a data fix and a register entry.

## Verdict
**ACCEPT.**
- Codex (gpt-6-astra) answered ACCEPT with no findings.
- The merging reviewer adds three non-blocking PLAUSIBLE items:
  - two are inherited from the checker and need deploy prechecks (findings 1 and 3);
  - one is optional hardening (finding 2).
- Also correct the H-blank survivor wording. No regression defect was confirmed.
- Two deploy prechecks are binding: the blank-owner document count and the maximum document count per dataset. If the
  blank-owner count is non-zero, the lead should treat finding 3 as ACCEPT-WITH-FIXES (a data fix) before deploy.
