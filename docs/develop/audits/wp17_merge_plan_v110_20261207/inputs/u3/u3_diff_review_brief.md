# U3 diff review: shared brief (lead, 2026-12-09)

Gate row 14 of `u3_end_gate_status.md` (rev 3). Units S1-S4 are codex sol (TIER regular), one per path group. Unit A
is one codex astra pass (TIER complex) on lock and transaction scope. Each unit writes only its own findings file.

## Hard facts (lead-verified 2026-12-09)

- **The tree under review:** `refs/wp17/u3-end` = `e18f828b2`, the final U3 tree T3 = `3e38ece76`, with parents
  HEAD `72032afa8` (lab) and tag `43ee1ef65` (upstream v1.1.0). It is a snapshot commit; the real merge commit is not
  made yet. Merge base `db1cd5929`.
- **The worktree** `/home/jo/rf/ragflow_go-wp17` (branch `wp17/merge-v110`) has index == worktree == T3
  (`git diff --quiet` rc 0). Its files are the merged code. **Read-only:** `git show`, `git diff`, `git log`,
  `git grep <rev>`, `cat`, `sed -n`. Never run `checkout`, `reset`, `restore`, `stash`, `add`, `merge`, `commit`,
  `read-tree`, `update-ref`, or anything else that writes the index or refs. The merge state lives only in the index.
- **CodeGraph and Serena index the main checkout `/home/jo/rf/ragflow_go`** (branch `spike/go-qdrant-rc1`, pre-merge
  code). Run impact queries there (`codegraph callers|callees|impact <symbol>`, `codegraph explore …`), then re-read
  every symbol at the worktree or with `git show refs/wp17/u3-end:<path>`. A symbol that upstream added exists only
  in the worktree.
- **The review surface** is `git show --remerge-diff refs/wp17/u3-end`, in
  `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/review/remerge.diff`: 378 paths, about 23.7k changed lines. It shows how
  each resolution differs from git's own automatic re-merge (conflict markers included), plus every non-conflicted
  file the resolution edited. Control: 116 `remerge CONFLICT` paths, plus `web/src/components/settings-form-container.tsx`
  (no-markers, resolved to the tag blob) = the 117 conflicted paths of `inputs/hunks.tsv`.
- **Per-unit slices** (made in code by `split.awk`; disjoint, their union is all 378 paths):
  `s1_service.diff` (101 paths), `s2_platform.diff` (119), `s3_ingest_agent_engine.diff` (63), `s4_web.diff` (93),
  with `.paths` lists, in the same directory. Excluded: the two C1 doc paths (`docs/develop/go_lab_rebase_prompt.md`,
  `internal/migration/README.md`), already reviewed by sol twice (cap reached).
- **Gates already green on T2** (T3 = T2 + those two doc paths; `u3_end_b.md`): Go build (LLD 20.1.8), the full unit
  tier (189 ok, 0 FAIL), the three tagged tiers compile, the repository-wide MySQL tier (40 environmental reds under
  ruling RC-583: absent MinIO/Infinity/ES/localhost MySQL, gitignored fixtures, a missing font), help and compose
  cells, web jest (red set == the 32 known tag-stale tests), the tsc set gate, vite build, oxfmt, oxlint, the
  sidecar-backed validator tests. **Do not report compile or lint issues; look for semantic defects.**
- **Every dropped line is classified:** `inputs/u3/dropped_final_explained.tsv` (3,898 rows, 0 unexplained;
  record `inputs/u3/u3_end_a3.md`). Look a drop up there before calling it a loss; a defect must say why the
  recorded class is wrong.
- **Recorded decisions:** the worktree's `docs/develop/go_lab_rebase_prompt.md` section **L108** (from line 4767) and
  PLAN §8 (`../../PLAN.md`) hold the merge rulings (drops, refusals, the gate row 11 pin removal, D3b html4excel). A
  resolution that follows a recorded ruling is not a finding, unless the code does not do what the ruling says.
- **Lab rules** (`AGENTS.md`, project `CLAUDE.md`): legacy is liability (no shims, dual paths or dead branches);
  `vision_sidecar/` is the retained Python vision implementation and is **unchanged** against HEAD (lead-checked);
  Go is the single mutation applier for Go-owned documents; GORM never `Take/First(&x, id)` with a string id;
  shared indexes are reconciled by column set; enterprise code only as `//go:build !ee` stubs.
- **Seam (lead-checked, not to re-review):** `internal/forkquery`, `internal/forksettings` change 6 files +10/−9,
  comment-only, each forced by upstream's `tools/buildguard` `TestNoStalePythonTreeReferencesInGoComments`.
- **Deploy fact:** the merged `docker/entrypoint.sh` no longer runs `--migrate`; the deploy runs it once (PLAN §6 step 6).

## Contract for every unit

1. **Impact checked** first: CodeGraph on the main tree for each changed symbol with a remerge hunk, re-read at T3.
2. For each remerge hunk in your slice, check that the resolution keeps the lab behaviour HEAD had and the upstream
   v1.1.0 change, unless a recorded ruling drops one side. Typical defects: a silently lost side, a wrong variable or
   missed rename that still compiles, logic duplicated on both sides (a dual path), a lab guard bypassed by an
   upstream route, an upstream fix undone by the lab side, a test that the resolution weakened.
3. Tag each finding **MERGE-INTRODUCED** (the resolution caused it), **PRE-EXISTING** (at HEAD already) or
   **UPSTREAM-OWN** (in the tag as shipped).
4. Report each finding in this shape: `UNIT | VERDICT (Critical/High/Medium/Low) | TAG | REASON (one sentence) |
   EVIDENCE (path:line at T3, and the HEAD/tag lines) | SCOPE (what a fix may touch) | VERIFIED or SUSPECTED`.
5. Write the findings file incrementally, so a timeout keeps what was found. End it with a verdict:
   ACCEPT, ACCEPT-WITH-FIXES or REVISE.

## Units

- **S1, `internal/service/**`** → `review_u3diff_s1_sol_r1.md`. Named question: the 08e Q3 ruling keeps
  `internal/service/document/document_dataset_update_test.go:156` in the lab form. Confirm that the merged
  production code still matches that form.
- **S2, platform** (`cmd/`, `internal/{dao,migration,entity,admin,handler,router,server,syncer,common,storage}`,
  `docker/`, `build.sh`, `go.mod`, `AGENTS.md`) → `review_u3diff_s2_sol_r1.md`. Named questions: the layer 6 Neon r2
  gaps (`inputs/u3/report_layer6.md:115-121`, five pin-robustness items on `cmd/fork_mode_wiring_test.go` against the
  merged `cmd/ragflow_server.go`), and the G1-c pin `TestRunServerRefusesStandaloneUnderForkMode`
  (`report_layer6.md:44-54`), which no reviewer has seen yet. For each item: does the pin check the merged code's
  real shape, and which mutant of the merged code would it miss?
- **S3, `internal/{ingestion,agent,agentic_rag,engine,parser,utility,deepdoc,harness,forkquery,forksettings}`** →
  `review_u3diff_s3_sol_r1.md`. Note: the enrichment rules digest pin
  (`internal/ingestion/forkrun/enrichment_recovery_test.go:96-104`) was re-recorded at version 5 for a comment-only
  input change (L108 E-d).
- **S4, `web/**`** → `review_u3diff_s4_sol_r1.md`. Named question: C46 Neon r2 N1-N3
  (`../../review_c46_diff_neon_r2.md:21-23`; closed test-only by C46 unit d). Confirm on T3 that the pins exist and
  bite, at `web/src/pages/dataset/compilation/wiki-history/__tests__/`.
- **A, astra, lock and transaction scope** → `review_u3diff_astra_r1.md`. Files: the 23 production files in
  `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/review/astra_prod.tsv`. That list holds every Go file whose
  HEAD..T3 diff touches a lock/transaction literal (`Lock(`, `Transaction(`, `Begin(`, `Commit(`, `Rollback`,
  `FOR UPDATE/SHARE`, `clause.Locking`, `GET_LOCK`, `sync.Mutex`, `tx.`) and that the lab also changed or that has a
  remerge hunk. The 18 test files of the same filter are in `astra_candidates.tsv`. **Narrow question:** in each
  file, does the merged code keep each side's lock order, lock scope and transaction boundaries? Look for a
  deadlock (a new lock order), a write that left its transaction, a lock released before its last guarded write, or
  a lab lock that an upstream route skips. Named: `internal/ingestion/service/fork_document.go` around `:298` (C17);
  whether the fork done-gate's event lock sits inside the gate's transaction. **Fact:** the three moved lab MySQL
  lock pins (`TestAddColumnAcceptsAColumnAddedAfterItsCheckOnMySQL` in `internal/dao/add_column_mysql_integration_test.go`;
  `TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL` and `TestConcurrentUserDeletesRetryAGapDeadlockOnMySQL` in
  `internal/service/user_delete_mysql_integration_test.go`) skip in the MySQL tier (needs CREATE DATABASE), as at
  HEAD. Their only runtime evidence predates the merge, so the reading must carry them.
- **Not in any unit:** row 12 (lead lookup: upstream `fae8c42b0` #23073 moved bot history to `ChatSession`), and the
  seam check above.
