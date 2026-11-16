# RC-153 unit 1 code review, round 1 (sol)

Reviewer: codex gpt-6.1-sol (profile: default). Findings verified by the invoking reviewer agent against the code.
Scope: `git diff 03ab08059..HEAD` on `lab/rc153-commit-authz` (8 commits, 8 files). Static reading only: nothing
compiled, tested or mutated (GPU/memory queue running).

## Impact checked

CodeGraph CLI (`impact`, `callers`, `callees`) in the worktree resolved all six symbols; source reads confirmed.

| Symbol | Callers / readers | Writers reached |
|---|---|---|
| `authorizeCommitFiles` | `FileCommitService.CreateCommit`; guard-test helper `authorize` (P18b) | gates every write of `CreateCommit` |
| `authorizeCommitTargets` | `authorizeCommitFiles` | G2-G5 over all row-writing targets |
| `checkCommitRenames` | `authorizeCommitFiles` | G6 before the commit insert and every Put |
| `commitPermissionError` | G1 in `authorizeCommitFiles` | error normalisation only |
| `entity.IsLocalFileSource` | G5 in `authorizeCommitTargets` | predicate only |
| `CreateCommit` | `FileCommitHandler.CreateCommit` (routes folders, workspaces, datasets); service tests | commit row insert, `storageImpl.Put`, File location/size update, File rename, commit item insert, tree-state update; delete writes only a tombstone |

## Answers to the brief

1. Guard order matches design §3: G0 (file_commit.go:374-380) -> folder lock -> existence / delete-only history /
   ancestry (`lockedCommitFiles`, `ensureFilesInFolder`) -> `NewDatabaseChecker(tx)` built after the last locking read
   (:444) -> G1 Update on folder (:445-450, runs also for delete-only commits) -> G2 (:517-521) -> G3 batched
   FilterResources (:523-552) -> G4 (:554-558) -> G5 (:559-563) -> G6 (:476-494). All run inside the transaction before
   `tx.Create(commit)` and the per-change loop, so every writer `CreateCommit` reaches (Put, File update, rename, item
   insert, tree state) is gated. The `id == folderID` ancestry shortcut does not bypass G2-G5 (targets come from `scoped`).
2. No guard refusal happens after a Put or a DB write. Pre-existing, out of this diff: a valid add followed by a delete of
   a still-live historical File can Put the add's object before `ErrDeleteLiveFile` (file_commit.go:~290); DB rolls
   back, the object stays (content-addressed `.objects/<sha>`). Not a regression.
3. Mapping matches design §3.6: G0 mismatch, G1, G2, G3, existence, ancestry -> `ErrPermissionDenied` -> hidden
   `CodeNotFound`; `ErrUnauthenticated` -> unauthorized; `ErrCommitTargetNotFile` / `ErrCommitTargetNotLocal` /
   `ErrInvalidRenameTarget` / `ErrDeleteLiveFile` -> `CodeBadRequest`; checker/DB faults -> 500. G4/G5 only after G3,
   so a 400 reaches only a caller holding Update on that row. Note: these are application codes; `common.RespondError`
   answers HTTP 200 (internal/common/response.go:40), unchanged behaviour.
4. Pins cover every guard cell listed in the design; gaps in findings 1-2. Mutation-plan defects in findings 3-4.
5. No compile error visible in the unmutated diff (checked: imports, `fileDAO.NameExists` signature, `Checker`
   methods, `ResourceRef` comparable as map key, `storage.Factory.SetStorage`, test helpers and entity field types).

## Findings

### F1 — G3 batching has no boundary pin
- UNIT: G3 pins (P4/P22) and mutation plan
- SEVERITY: Medium. VERDICT: missing coverage. VERIFIED (static; mutant not run)
- REASON: a mutant that checks only the first batch of `commitPermissionBatchSize` (500) targets passes every pin, so a
  forbidden LOCAL File at position 501 would reach the write loop undetected by the suite.
- EVIDENCE: internal/service/file/file_commit.go:523-552; P22 uses two targets (file_commit_guard_test.go:590-616);
  M11 (mutation_plan.md) removes the whole loop, never truncates later batches.
- SCOPE: guard test file + mutation_plan.md only: one pin with >500 permitted targets and a forbidden one in batch 2
  (zero Puts, unchanged rows), plus a mutant `start < commitPermissionBatchSize` / single-batch.

### F2 — permission-before-kind across different targets is not pinned
- UNIT: P11 / P22 and mutation plan M19
- SEVERITY: Low (downgraded from Codex Medium: the 400 then concerns a row the caller holds Update on, so no existence
  leak follows; it breaks only the design's "all permission checks over all targets first" contract). VERIFIED (static)
- REASON: a per-target G3->G4->G5 loop in request order passes P11 (single target) and P22 (valid target first), but
  answers NotFile/NotLocal for an Update-holding first target before denying a forbidden later target.
- EVIDENCE: file_commit_guard_test.go:518-529 (P11 single id), :590-616 (P22 valid add first); mutation_plan.md M19
  (wholesale reorder only).
- SCOPE: guard test file + mutation_plan.md: e.g. owner on FO with `[modify fo-sub, modify fo-by-m]` and
  `[modify fo-skill, modify fo-by-m]` expecting `ErrPermissionDenied`; add the per-target-loop mutant.

### F3 — mutant M27 as written does not compile
- UNIT: mutation_plan.md M27
- SEVERITY: Low. VERDICT: invalid mutation instruction. VERIFIED (by reading; Go unused-variable rule)
- REASON: deleting svc:483-487 removes every use of `claimed` but keeps its declaration at :476, so the mutant fails to
  compile and the row's "every listed pin fails and the code compiles" criterion cannot be met.
- EVIDENCE: internal/service/file/file_commit.go:476, :483-487; mutation_plan.md M27 row.
- SCOPE: mutation_plan.md only: delete :476 as part of M27 (or replace :484-486 with nothing and keep `claimed[key]=id`).

### F4 — mutant M03 line range contradicts its own note
- UNIT: mutation_plan.md M03
- SEVERITY: Low. VERDICT: invalid mutation instruction. VERIFIED (by reading)
- REASON: svc:444 is `checker := permission.NewDatabaseChecker(tx)`; deleting "svc:444-450" removes the checker that
  :451 still uses (undefined `checker`), contradicting "(keep `checker :=`)".
- EVIDENCE: internal/service/file/file_commit.go:444-451; mutation_plan.md M03 row.
- SCOPE: mutation_plan.md only: range svc:445-450 (as M06/M08 already use).

## Verified clean
- Guard order, checker placement after last locking read, G1 on delete-only commits (P2/P2c), root-folder Update denied
  to members (P1, policy fileResource root branch TenantOperations [Read, Create]).
- G2 compares `folder.TenantID`, not the context tenant (P0 tenant-other).
- Ref kind from row type (folder -> ResourceKindFolder) per design; G4 catches the commit folder itself (P10).
- G5 allow-list `""` / `"local"` (P7, P8); G6 final-name semantics, case-insensitive, self-excluded (P17, P18, P18b,
  P20). P18b (i)/(ii) via the guard alone is the accepted RC-163 deviation.
- Handler: two sentinels added to the 400 list; permission errors stay hidden 404 (`respondPermissionErrorIf(..., true)`).
- No `Take(&x, id)` with a bare string id in the diff. Test files carry no build tag and use SQLite + memory storage
  (unit tier, correct).

## Tests touched
None run (static review by instruction). Pins read: P0-P22, P18b, H1-H4 and the reworked existing commit tests.

## Side effect
Codex ran read-only; tracked tree unchanged. An untracked `.serena/` directory appeared in the worktree at 15:03 UTC
during the run (Serena project activation), harmless; delete if unwanted.

## Verdict
ACCEPT WITH FIXES — no production-code defect; F1-F4 are test/mutation-plan fixes.
