# Review: RC-787 U2/U3 briefs and shared gate (3e926269b0, code base 6bcf7caf16)

Reviewer: codex gpt-6.1-terra (profile: default), used at the invoker's request (agent tier table says gpt-6.2-sol for
regular). Codex self-reported INCOMPLETE: it covered only gate parsing (one finding, F6 below). Questions 1-3 (§A facts,
§B vs plan, §C mutant killability, plan §3 coverage) are an in-model review only; the invoker decides on a Codex rerun.

## Impact checked
- `deleteDataset` (`codegraph impact`, full list): DatasetService.DeleteDatasets (crud.go:458) -> handler/dataset.go:832
  DeleteDatasets. Tests outside internal/service/dataset/ reached: internal/service/document/
  lock_order_mysql_integration_test.go:124, dataset_delete_late_insert_mysql_integration_test.go:126,
  link_race_mysql_integration_test.go:264 (all `di`), see F1.
- `deleteDatasetErrorCode`, `datasetDeleteRowsSeam` (codex, codegraph): only via deleteDataset/DeleteDatasets.
- `UserDeletionService.DeleteTx` (`codegraph impact`/`callers --file internal/service/user_delete.go`): production caller
  admin Service.DeleteUser (internal/admin/service.go:328, error passed through). Tests: user_delete_test.go
  (165,236,341,366,395,426), user_delete_postcommit_test.go (60,127,154); outside internal/service/*.go and internal/admin:
  only document/rc649_u7e2_user_delete_race_mysql_integration_test.go:198, which migrates the kc tables and
  wiki_document_dirty (:63) and sets dao.DB via pushServiceDB (:111).
- `preStage`, `preStageExternal`, `deleteDatabaseRows`: only via DeleteTx (+ direct test callers).
- `RecordPageEdit` (`codegraph node`, service/file/file_commit.go:867): every edit inserts under a NEW commit id (:871).

## Findings (UNIT / VERDICT / REASON / EVIDENCE / SCOPE / status)

F1 u2+gate -- High -- WILL STOP U2 at `it di`. VERIFIED (migrations, fresh DB); runtime not run.
 REASON: three document-package MySQL tests call DeleteDatasets on a fresh database (mysqltest.Open drops and creates it,
 mysqltest.go:64-67) whose AutoMigrate lists lack knowledge_compile_dataset/backlog/inflight and wiki_document_dirty
 (two also lack file_commit*). After U2, BeginDeleteLease/RevokeWikiDirtyClaims/the new row-tx deletes hit missing tables.
 U2's brief runs `bash $G it ... di` (step 7) but its ALLOW (gate :49) admits only internal/service/dataset files, and
 §A says the fixture fix goes to serviceTestModels() in the dataset package only.
 EVIDENCE: document/lock_order_mysql_integration_test.go:48-50, dataset_delete_late_insert_mysql_integration_test.go:47-49,
 link_race_mysql_integration_test.go:126-131; rc787u23_gate.sh:49.
 SCOPE: gate ALLOW for u2 (add those three files, fixture-only) and brief_u2 §A (name them as fixture changes).

F2 u2 G4d -- High -- mutant likely cannot turn the cell red as written. SUSPECTED (InnoDB semantics, not run).
 REASON: G4d puts the uncommitted file_commit_item insert under "another commit". `dsi-u2-commit-items-by-range`
 deletes `WHERE commit_id IN (<the dataset's commits from the plain read>)`. A row whose commit_id is not in that list is
 at most the first non-matching record of the scan, locked gap-only, and gap-only requests do not wait -> no lock wait ->
 SURVIVED. The cell bites only if the uncommitted item's commit_id is in the delete's plain-read list (an existing commit
 of the dataset); the brief does not say which. (RecordPageEdit always uses a fresh commit id.)
 EVIDENCE: brief_u2.md G4d row; service/file/file_commit.go:871; entity/file_commit.go:50.
 SCOPE: brief_u2 G4d text: the uncommitted item goes under one of the dataset's EXISTING commits (as G4u does);
 optionally DSN lock-wait timeout 1 s so the mutant fails fast.

F3 u2+u3 -- Medium -- GAP: plan S10's keeper-cancel path is pinned on neither route. VERIFIED.
 REASON: RestoreLeaseTTL is 30 min (restore_lease.go:76), ticks every TTL/3, and U1's keeper seams are unexported in
 knowledge_compile, so no route test can make the keeper cancel leaseCtx mid-cleanup. D10/U10 pin Finish (mutant
 no-finish). Untested: cleanupCtx derived from leaseCtx, R3-2 (every step after the take on cleanupCtx/leaseCtx), and the
 route calling the cause helper (D10x/U10x test the helper alone). Mutants "cleanupCtx from ctx", "engine data on ctx",
 "step error returned raw" survive every cell.
 EVIDENCE: plan.md S10 row; plan §2.5 R3-2; brief_u1.md §B "Test seams ... unexported"; brief_u2/u3 §A corrections.
 SCOPE: briefs §A/§C + gate: a route cell via a route-local package var for the keeper constructor (test wraps the real
 keeper and controls a cancel-cause ctx) with mutants for the wirings, or record S10-cancel as UNPINNED for U4.

F4 u2 §B 2 -- Medium -- AMBIGUOUS vs plan: take position relative to forkGuard.Purge. VERIFIED.
 REASON: plan §2.2 orders guard (1) -> take/revoke (2) -> forkGuard.Purge (3). Brief says "After the guard"; in code the
 guard (:617), its deferred Release (:621) and Purge (:622) are adjacent, so the take may land after :622 and a busy
 delete (D8/D9/D5b) would purge fork documents before refusing. D8 checks "objects, rows", not the fork purge.
 EVIDENCE: crud.go:617-622 @6bcf7caf16; plan.md:236-249.
 SCOPE: brief_u2 §B 2 wording ("between GuardForkDocuments :617 and forkGuard.Purge :622"); optionally D8 asserts no purge.

F5 u3 -- Medium -- GAP: DeleteTx's lease release after preStage is unpinned. VERIFIED.
 REASON: U3 has two release sites: preStage's (U11a-c, mutant su-u3-no-release) and DeleteTx's deferred
 data.leases.Release (§B 6) for a Finish error or failed row transaction. No cell fails the delete after preStage with a
 valid lease and checks the owners are empty; removing that defer survives every cell.
 EVIDENCE: brief_u3.md §B 6, §C U11a-U11c, UR; plan S11a.
 SCOPE: brief_u3 §C + gate CELLS[su]/ALL_MUT: one cell (attempt seam returns a non-lock error -> both leases released,
 TryClaim acquires), mutant `su-u3-no-deletetx-release`.

F6 gate -- Medium -- DEFECT (Codex finding, confirmed): mutants can delete an uncommitted pin file. VERIFIED.
 REASON: the clean check ignores untracked files (:218); after each mutant `git clean -fq -- internal` (:242) deletes every
 untracked, non-ignored file under internal/. A pin file not `git add`ed passes unit/it, is deleted after the first
 mutant, later mutants report SURVIVED/INVALID. rc787u1_gate.sh has no git clean. (.cache, cmake-build-release,
 cl100k_base.tiktoken are gitignored: safe.)
 EVIDENCE: rc787u23_gate.sh:218,242.
 SCOPE: gate `mutants`: refuse to start when `git status --porcelain -- internal` (untracked included) is non-empty.

F7 gate -- Low -- U3 allowlist globs cross package directories. VERIFIED.
 REASON: bash `case` `*` matches `/`: 'internal/service/*_test.go' admits internal/service/dataset/*_test.go (U2's files)
 and internal/service/document/*_test.go; disjointness is not enforced.
 EVIDENCE: rc787u23_gate.sh:51,171; `case internal/service/dataset/x_test.go in internal/service/*_test.go)` matched.
 SCOPE: gate `allowed()`.

F8 u2 K1e -- Low -- flaky kill. SUSPECTED.
 REASON: `dsi-u2-touch-rowsaffected` bites only when take and Finish share a wall-clock second (lab DSN has no
 clientFoundRows, dataset/fork_pagerank_mysql_integration_test.go:23); an end-to-end delete cannot force it.
 SCOPE: brief_u2 K1e: several empty-dataset deletes, assert at least one pair shared a second.

F9 u3 W8 -- Low -- wording. VERIFIED (brief text).
 REASON: W8 names no point for the `running` live dirty row; seeded before the delete, preStage's RevokeWikiDirtyClaims
 resets it and the unmutated code does not refuse. DC (U2) says "inserted in the seam"; W8 should too (attempt seam).
 SCOPE: brief_u3 W8 row.

F10 u2+u3 -- Low -- weak mutant (informational). VERIFIED.
 REASON: `*-no-lease-take` is killed for D1-D7/U1-U7 by the commit-time kc check (missing row or token "" -> lost),
 whatever the in-hook assertions say.
 SCOPE: briefs §E: quote the failing assertion of each no-lease-take kill.

F11 u2 W5 -- Low -- SUSPECTED survivor already anticipated by the brief (AdmitCreate may refuse first); decide before launch.

F12 u3 §A -- Low -- lock_conflict.go:48 is the doc comment; RetryLockConflicts is :49, bound :41. Fact (3 attempts,
 1205/1213 retried) TRUE. VERIFIED.

## Verified clean
- §A facts true at 6bcf7caf16: crud.go :35-37, :47-52, :583, :608, :611, :617, :622, :631, :666, :673, :679, :691, :699,
  :705, :722-838, :762, :795-797, :802, :842-854; serviceTestModels (setup_test.go:41) migrates no kc, dirty or
  file_commit table and datasetTestExtraModels returns nil (stub_test.go:24); dao.DeleteDatasetRows deletes visual-graph
  task rows only (visual_graph_ledger.go:417-423); user_delete.go :167-170, :171-203, :185, :189-199, :227-244, :235,
  :239-240, :247-283, :358-360, :961, :1014, :1186, :1189, :1231, :1234, :1398-1418; file_commit.go:24,50;
  crud_delete_test.go:54,99; crud_delete_late_document_test.go:60; user_delete_mysql_integration_test.go:51.
- Lead corrections: S10c (lapse after Finish; U1 K2 refuses a pre-Finish lapse, K5 no touch after Finish) correct; S10d
  correct; cause rule (Cause = context.Canceled on parent cancel, nil on cleanupCtx timeout) correct; R10 = up to 3
  timeouts correct (RetryLockConflicts retries 1205; the kc check is after :1186, so the surfaced error is the 1205).
- §B of both briefs matches plan §2.2/§2.3 as amended by §2.5 (R3-1, R3-2, R3-4 U2 only, R3-9a, R3-9b, no retry on the
  dataset tx), except F4.
- D10, D10a, D10cF/P/R, DC, D11a-c, W3, D12, D8/D9, D5/D5b, U10, U10a, U10c*, W8 (once F9 is fixed), W8b, U11a-c, UR,
  U5/U5b: each listed mutant can turn its cell red with no other layer refusing first.
- Plan §3 coverage: S1-S9, S10a, S10c, S10e (D8/D9/D5b), S11a-c, P-K1, P-G4 both, P-W3, P-W5, P-W8, P-D12 mapped; S10b/S10d
  to U1 by reason. Missing: S10 keeper-cancel (F3), U3 post-preStage release (F5).
- Gate: CELLS and ALL_MUT match the §C tables exactly (u2 20+5 cells, 17 mutants; u3 20+3 cells, 11 mutants); U filter
  `*-$U-*`, key `${id%%-*}`, BASE ancestor check correct; regex `TestRC787<id>_` separates D10/D10a/D10x and U1/U10.

## Tests touched
None (review only; no test or gate run).

## Verdict
SHIP WITH FIXES: F1-F6 before launch (F1 stops U2 at `it di`; F2 likely stops it at mutants); F7-F12 optional.
