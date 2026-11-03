# Handover R55: execute D15 (upstream v1.0.0-rc3 merge) from the reviewed plan (written 2026-11-03)

Read first: repository `CLAUDE.md`/`AGENTS.md`, MEMORY index ("Rebase plan first, Astra review", "Rebase history",
"Rebase verifier subagent", "Revert discipline", "Post-rebase deps", "rc2 build.sh wipes native cache"). Then the plan
`d15_rc3_plan.md` (r2 + §12 operator decisions) in this directory; it is binding. Part 2 of
`handover_r54_rc3_then_p2b.md` (P2b, P2 merge) follows after the D15 deploy.

## State

- Main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`: plan, reviews (r1 NO-SHIP, r2 SHIP WITH
  FIXES, cap reached), facts (`d15_facts/`) and this handover committed. Nothing of rc3 merged or deployed.
- Worktree `/home/jo/rf/ragflow_go-rc3`, branch `lab/d15-rc3` at 7030143dd with `git merge --no-ff --no-commit
  v1.0.0-rc3` IN PROGRESS (uncommitted; CodeGraph index synced after the merge started; re-run `codegraph sync`
  after resolving). Resolved there as plan §4 proposals (review-accepted): document_parse.go, document_ingest.go,
  document_crud.go, document_upload.go, file2document.go, sync_document.go, ingestion_task_service(.go,_test.go),
  dao/ingestion_task.go, kvrocks/redis.go, entity/document.go, .gitignore, AGENTS.md; checkForkKB/
  checkForkDocumentRow signature changes in fork_document_update.go and two test call sites. Still to apply from the
  review: F8 (resetDocumentTasks on `DeleteIfTerminal`, re-queue flip pin, settle-failure pin).
  The worktree's `d15_rc3_merge_log.md` is the per-hunk log in progress (copy committed in main).
- Remaining conflicts: 28 Go files / 56 hunks (`d15_facts/facts_go_conflicts.md`), document_dataset_update.go (8
  hunks, plan §5), 10 web files / 27 hunks (`d15_facts/facts_web.md`). rerere has preimages recorded.

## Order (plan §2, §5-§9)

1. Resolve the Go conflicts per §4/§5/§5a/§5a-2/§5a-4/§5b; non-hunk breakage per facts_go_conflicts.md; log every hunk.
   Temporary by-name refusal of apply-parser-config on fork datasets (§12.2).
2. Option A (§5a): `dao.TenantDefaultModels` (status-1 owner row) for every lab reader; every lab writer per R2-2;
   `tenant_defaults` frame key + 14-column adapter in `canonical_answer.py` (wire change both sides, one shared
   golden; `vision_sidecar` is bind-mounted live from the MAIN checkout, so sidecar changes land there only with the
   merge, with no ingestion RUNNING).
3. Compile on a private build root `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc3` with the patch2 ORT archive
   (digest checked), private bin; unit tier; pins + mutation kills (§8.3); silent-blend hunt (§6, CodeGraph pre index
   = main checkout); web (§5c); `rebase-invariant-verifier`.
4. apply-parser-config support slice (§12.2): enumeration -> design -> codex complex review -> implement -> review.
5. Migrate dry run on a lab DB copy with the §8.6 pre/post checks; answer-worker start on the migrated copy (§8.7).
6. Codex complex diff review of the whole resolution (cap 2). Then ASK the operator for the deploy window (§9, §12.3).
7. Records: ledger checkpoint, L38 in the rebase prompt (rc3 decisions incl. ModelTypeDecision 1<<9, DeleteMetadata
   `id`, PATCH refusal, owner-row defaults), `project_rebase_history` memory, register sweep.

## Rules that bit before

Plan/review before acting on new decisions; CodeGraph/Serena impact first, in every brief too; never
`isolation: worktree`; never pytest the whole `vision_sidecar/` on the host; `python3 -B`; production read-only;
localhost:6333 is production Qdrant; `git diff` the register before staging (another session edits it).
