# Go Qdrant migration execution ledger

## 2026-12-18 (18i): RC-798 (with RC-813) deployed to the lab; spike pushed

- **Operator OK (18i):** deploy and push.
- **Binary:** `bin-rc798`, `1d8af6ce…`, built from merge `56d58ebb9f`. Linked with LLD 20.1.8; help exits 0. The
  diff to HEAD under `cmd internal tools docker build.sh` is empty. No schema or template change, so no
  `--migrate`.
- **Window:** `audits/rc798_deploy_20261218/window.sh`, which is the RC-649 U7 window minus its queue and migrate
  steps.
  - Preflight: 0 active rows, 0 open task rows.
  - Dump: `pre-rc798-20261218T113017Z`. The old binary `546d0133…` is backed up.
  - All three containers run `1d8af6ce…`, restart 0.
- **Smoke:**
  - retrieval on music, Psychology and TCM returned 200 / code 0 / 30 chunks;
  - the chunk list, both image routes and the graph returned 200;
  - the log scan of api, ingestor and admin found 0 hits.
  - Record: `audits/rc798_deploy_20261218/README.md`.
- **Next:** handover 18h "Next" items 2 and 3; the RC-807 Go twin check (prod relay 18i).

## 2026-12-18 (18c): RC-811 + RC-809 deployed to the lab; spike pushed

- **Push (operator OK, 18c):** `spike/go-qdrant-rc1` pushed to `fork` for the first time, at `a2a8176bad`. It now
  tracks `fork/spike/go-qdrant-rc1`.
- **Build:** `wp17run.sh build --go` from the main checkout at `a2a8176bad`. Binary `546d0133…`, LLD 20.1.8, copied
  to `build-wp17/bin-rc811`. Help exits 0 for `--api`, `--ingestor` and `--admin`. Since the live `4c696639ef`, no
  templates, entities or sidecar files changed, so there was no `--migrate`.
- **Preflight (read-only, re-run just before the stop):** 0 active `ingestion_task` rows. Open `task` rows: only 4
  `visual_graph_due`, all at progress 0.
- **Swap:**
  - DB dump: `ragflow-go-lab/backups/ragflow_go.pre-rc811-20261218T085814Z.sql`.
  - The old binary `2174879f…` (17y) is backed up to `backups/ragflow_server.pre-rc811-20261218T085814Z`.
  - Install: `.new` + rename, then a recreate of api, ingestor and admin.
  - All three containers hash `546d0133…`. RestartCount is 0.
- **Smoke:** the rc787 `deploy_smoke.sh`, unedited. Output: `audits/rc811_809_deploy_20261218/deploy_smoke_out.txt`.
  - Retrieval: music, Psychology and TCM each returned code 0 with 30 chunks.
  - Throwaway dataset delete: code 0, with 0 kb, kc, backlog and inflight rows left.
  - Throwaway user: the delete while active is refused (body code 400). After deactivation the delete returns code 0,
    with 0 user, kb and kc rows left.
  - Log scan of api, ingestor and admin: 0 hits, 0 error lines, 0 restarts.
  - Live coverage is the routine paths only. The RC-811 admission race and the RC-809 panic path rest on their pins.
- **Next:** the carried list in handover 18c.

## 2026-12-17 (17y): RC-810 + RC-804 deployed to the lab

- **Build:** `wp17run.sh build --go` from the main checkout at `19d8469f25`; the code is identical to `4c696639ef`
  (only the 17x handover differs). Binary `2174879f…`, LLD 20.1.8, copied to `build-wp17/bin-rc810`. Help exits 0
  for `--api`, `--ingestor` and `--admin`.
- **Preflight (read-only, re-run just before the stop):** 0 active `ingestion_task` rows. Open `task` rows: only 4
  `visual_graph_due`, all at progress 0 (idle markers).
- **Swap:**
  - DB dump: `ragflow-go-lab/backups/ragflow_go.pre-rc810-20261217T221053Z.sql`.
  - The old binary `4e5dd488…` is backed up to `backups/ragflow_server.pre-rc810-20261217T221053Z`.
  - Install: `.new` + rename, then a recreate of api, ingestor and admin. No `--migrate`.
  - All three containers hash `2174879f…`. RestartCount is 0.
- **Smoke:** the rc787 `deploy_smoke.sh`, unedited. Output: `audits/rc810_804_deploy_20261217/deploy_smoke_out.txt`.
  - Retrieval: music, Psychology and TCM each returned code 0 with 30 chunks.
  - Throwaway dataset delete: code 0. Its kb, kc, backlog and inflight rows are all 0.
  - Throwaway user delete while active: refused with body code 400, HTTP 200 (the shared `RespondError` envelope).
    In 17w this was 500. Deactivate, then delete: code 0. The user, kb and kc rows are all 0.
  - Log scan of api, ingestor and admin: 0 hits, 0 error lines, 0 restarts.
  - Live coverage is the active-user 400 only. The 404 (unknown user), 403 (admin account) and 409 (busy run lease)
    answers rest on the 17x pins.
- **Next:** push only with the operator's OK. Optional Sol F4 handler-level pin.

## 2026-12-17 (17w): RC-787 deployed to the lab

- **Preflight (read-only):**
  - 0 active `ingestion_task` rows.
  - Open `task` rows: only 4 `visual_graph_due` at progress 0 (idle markers). No `artifact_enrichment`.
  - Design §7 orphan count:
    - 7 `knowledge_compile_docs` rows have no `knowledgebase` row. All are `completed`, with an empty
      `claim_owner`.
    - Backlog and inflight orphans: 0.
- **Swap:** the `bin-rc787m` sha matched M3 (`4e5dd488…`, LLD 20.1.8).
  - DB dump: `ragflow-go-lab/backups/ragflow_go.pre-rc787-20261217T215016Z.sql`.
  - Old binary `bc9f9f71…`, backed up to `backups/ragflow_server.pre-rc787-20261217T215016Z`.
  - Install: `.new` + rename. Then `compose.go-app.yml up -d --no-deps --pull never --force-recreate api ingestor admin`.
    No `--migrate`.
  - All three containers hash `4e5dd488…` at `/ragflow-go/bin/ragflow_server`, with RestartCount 0.
- **Smoke** (`audits/rc787_kc_delete_fence_20261217/deploy_smoke.sh`, output `deploy_smoke_out.txt`):
  - Retrieval: music, Psychology and TCM each returned code 0 with 30 chunks.
  - Throwaway dataset delete: code 0, `success_count` 1. Its kb, kc, backlog and inflight rows are all 0.
  - Throwaway user (owning one dataset):
    - The delete while active was refused (code 500, registered as RC-810).
    - Deactivate, then delete: code 0. The user, kb and kc rows are all 0.
  - Log scan of api, ingestor and admin: 0 hits for `byte drift|traceback|panic`, and 0 restarts.
  - The script's `errors=` pattern does not fit this log format (the level sits in the second tab column), so its 0
    proves nothing.
  - A re-scan by the level column, after the smoke, found 0 `error` lines. It found 3 `warn` lines, all at start: two
    "Admin server is available", and the ingestor's known "embedding tokenizers unavailable".
  - The script now scans by the level column.
  - The admin log shows the user delete's post-commit bucket removals with no error.
- **Register:** RC-810 (lab C, Low) is registered. The tally is 488 and the next free number is RC-811.
- **Cleanup:** the five rc787 branches were each an ancestor of spike, and their five worktrees were clean apart from
  ignored build stubs. They were deleted with `branch -d` and `worktree remove`.
- **Next:** push only with the operator's OK. Carried items are in handover 17w.

## 2026-12-17 (17v): RC-787 merged on spike (M1-M5); lab deploy next

- **State:** `spike/go-qdrant-rc1` was fast-forwarded to `6805668b33`, a `--no-ff` merge of `rc787/u5@ed93a068ba`.
  That branch carries U1 `fdc92b990e`, U2 `db1987420a`, U3 `fce80dcfdf`, the admin 409 `e6e7978e63` and the M0
  cells (`audits/rc787_kc_delete_fence_20261217/merge_plan.md`).
- **Trial match:** the merged tree `a21f3db895` equals the trial merge, and its non-docs content is byte-identical
  to `rc787/u5`.
- **M2:** the combined gate ran on `ragflow_go-rc787m` with `BASE=fdc92b990e`.
  - `gofmt` was clean on 22 files.
  - `U=u5 unit` and `U=u5 it` passed on all keys, with every RC787 cell PASS by name. `TestDeleteUserErrorCode` is
    the cited test.
  - Mutants: u2 17/17, u3 13/13 and u5 5/5 KILLED.
  - Evidence is under `build-wp17/rc787m-{u2,u3,u5}-evidence`.
  - Deviation from the plan: one `U=u5` unit/it run replaces the separate u2 and u3 key runs. u5's CELLS and CITED
    are a superset of theirs.
- **M3:** `ragflow_server` sha256 is `4e5dd48875c0ff5c965b7c1784d76b852780452f63c3f6917b206d2ad7f25959`, built from
  `6805668b33` with Ubuntu LLD 20.1.8. It is copied to `build-wp17/bin-rc787m/`. Help for `--api`, `--admin` and
  `--ingestor` printed usage with no panic.
- **M5:** RC-787, RC-777 (lab part), RC-792 and RC-805 are DONE for the delete routes. RC-809 is now counted. The
  tally is 487.
- **Relays:** prod's RC-806 status (fixed on branch, awaiting merge) and its Sol F1 Go twin (none) are recorded,
  plus the RC-808 falsy-id add-on (lab D stands).
- **Next:** the lab deploy (`merge_plan.md` §4).
  - Preflight: the read-only orphan kc count (design §7) and the running task rows.
  - Then check the sha against M3, swap the binary, and recreate api, ingestor and admin. No `--migrate`.
  - Smoke the deploy.
  - After the deploy, delete the u1, u2, u3, u5 and merge branches and their five worktrees.
  - There is no push without the operator's OK.

## 2026-12-17 (17n): RC-787 U1-U3 implemented and reviewed (unmerged); U4 register record

- **State:** RC-787's delete fence is implemented on three unmerged branches:
  - U1 `rc787/u1@12b7d425a4`: delete lease, keeper, kc-row KB guard, dirty revoke;
  - U2 `rc787/u2@4f0e056e2a`: dataset route, on U1;
  - U3 `rc787/u3@1597ecc188`: user route, on U1.

  Plan r3 and the reviews are in `audits/rc787_kc_delete_fence_20261217/`. The U1 diff passed after the Neon r2
  round. The U2/U3 Astra diff r1 returned SHIP with no fixes. The U2 and U3 production files are disjoint.
- **U4 register** (this checkpoint's commit): the fix status is on RC-787, RC-777 and RC-792. Residuals are
  attached to RC-751 (R10, G4u measured), RC-734 (R12), RC-697/RC-715 (R6, line fix), RC-668 (narrowed, R7/R11)
  and RC-773. New: RC-803 (lab C provisional, branch-introduced): a late completion inside RC-773's window
  (user route; unstamped task with compile variants) is nacked and redelivered up to MaxDeliver. Tally 481. Next
  free: RC-804. Terra r1 (`review_u4_register_r1.md`): SHIP WITH FIXES. F1-F4 applied; F5 (the U3 line numbers)
  is optional and was skipped. No round 2.
- **Before the merge (operator or next session decides):**
  - RC-803: a terminal completion on `errDatasetNotScheduled` for a missing knowledgebase row, or accept it with
    RC-773.
  - The admin user-delete handler maps the new busy and lost-lease refusals to 500 (RC-777 residual). The fix
    shape is `CodeConflict`, like the dataset route.
  - The merge of `rc787/u2` and `rc787/u3` onto the integration branch needs a plan. Push only with the operator's
    OK.
- **Not verified:**
  - The populated-table lock plans.
  - The U11c fork-guard release (holds by code, no pin).
  - The K3/K4/D10b timing margins (~200 ms).
  - RC-803's per-route claims are static reads (no reproduction).

## 2026-12-16 (16g): prod relays registered (RC-777..RC-784); F3 scan fix; worktree cleanup

- **Operator pick:** both candidates, F3 first, then the cleanup.
- **Register** (`3e6d6cd0e2`), done first because prod was waiting on numbers:
  - Prod status on RC-773, RC-776 and RC-768. All three are FIXED in prod and not live yet.
  - The RC-768 mechanism is corrected: flat Parser params with no `setups`. Its lab D is re-checked, and the Go
    seeder hazard is noted.
  - New, light reach:
    - RC-779: lab C;
    - RC-777, RC-778, RC-780, RC-782, RC-783 and RC-784: lab D;
    - RC-781: prod B, lab D.
  - The `7.vlm1` candidate is not a defect. Its nit is not numbered. Tally 462. Prod was told by message.
- **F3** (`9e1232803d`): `scan` in `audits/rc649_u7_deploy_20261216/v6_lib.sh` now fails on a non-zero `docker logs`
  exit. It also fails on 0 lines from api or ingestor. Admin is checked on exit status only, because of its 12 s
  heartbeat.
  - Terra r1: SHIP WITH FIXES. #1 (admin false fail) and #2 (the results wording) are folded; #3 is recorded.
  - Shim cells: 8 of 8 as designed. The old `scan` passed the failed and empty reads. No round 2.
- **Cleanup:** 13 merged, clean worktrees removed: the 14u list, `-rc68r1` and `-u7`. Each removal was guarded on
  merged state and on nothing untracked besides `.codegraph/` and `.serena/`. Their branches are kept.
  - Still present and merged, not on the approved list: `-p-parsers`, `-prc267u0`, `-r1`, `-rc507`, `-rc650x6`,
    `-rc710`, `-u0`, `-u14t`, `-u8`.
  - Not merged: `-prc267` (detached, 97 dirty), `_rc19_detector`.
- **MEMORY.md:** prod compacted it to 17.4 KB earlier today, so there was no second pass here.

## 2026-12-16 (16f): V6 harness hardening (F5, F6, F8, F10); operator decisions 1 and 3; RC-383 prod status

- **Operator:**
  - Decision 1: the deploy-plan review gap is accepted. The cap stays at two rounds, and no third round is run.
  - Decision 3: RC-767 is not measured on `music` for now (no paid compile). Its trigger stays armed.
  - The operator picked the V6 script hardening as the next unit.
- **V6 harness hardening** (`9fa0572be7`; `audits/rc649_u7_deploy_20261216/results.md`, review
  `v6_hardening_review_r1.md`):
  - What changed:
    - F5: the at-return fallback is bounded by a timestamp taken after the SELECT.
    - F6: the A-F claim is renamed `no-completion-order-violation-at-200ms`.
    - F8: a stale `snap_after.json` is removed, and a failed take fails the claim.
    - F10: `code == 0` claims on the mutating responses, and A-F's `task-completed` claim.
    - A run refuses an evidence directory whose `result.txt` already exists.
  - Checks:
    - The new predicates were replayed on a copy of the recorded evidence, and each failed on its mutant.
    - Live stub runs into `u7deploy-evidence/v6_hardening_20261216/`: A-T 15/15, A-D 11/11, A-F 10/10.
    - The guard was proven against the recorded directory (md5 unchanged).
  - Terra r1: SHIP WITH FIXES. Both findings are folded: the claim counts in results.md, and the guard against
    deleting the recorded `snap_after.json`. The fix round was not re-reviewed: the guard and a count correction were
    checked by the run shown in the handover.
  - Still open: F3's `scan` treats a failed `docker logs` as 0 markers. It was not in the operator's pick.
- **RC-383** (prod relay, no new RC, `38339c3f8f`):
  - The qwen-vl:8000 instances are removed in prod. MinerU is kept by ruling.
  - The symptom stays open in prod. The class-C trigger has not fired.
  - Prod may send a candidate: 91 documents stamped `7.vlm1` while the VLM host is dead. It would be RC-777 once
    prod's reach read is done.

## 2026-12-16 (16e): RC-775 filter list reviewed (lab C reviewed); RC-776 registered; OQ-U7-1 acknowledged

- **RC-775** (`audits/rc775_wiki_kind_filters_20261216.md`, review `…_review_terra_r1.md`, register `fcaa3457cd`).
  - A sonnet enumerator listed the filters; the lead verified the one site with an effect.
  - The effect: an `exists compile_kwd` probe (`datasetsHaveCompiledKnowledge`) counts the residue. On the lab router
    that happens only for upstream-kind datasets (fork-profile datasets refuse `exists`, pinned by X9P93c). The probe
    then injects compiled-knowledge tools after a dataset's last Wiki document is deleted. No count, return, update or
    delete is affected.
  - Terra r1: Codex REWORK. The agent finished Q2 (baseline: `StripMergedSources` removes the merged rows) and Q3
    (completeness) in-model, for SUPPORTS WITH CAVEATS. The caveats are folded into the register.
  - Lab C, reviewed. Still open: the RC-644 marker scan and the variant snapshots. No test covers the upstream-kind leg.
  - Lesson: the lead's first correction had the router surfaces reversed. Reading the existing pin (X9P93c) caught it
    before the re-class.
- **RC-776** (prod relay, session 89): a successful DataFlow debug run never finalizes its task row. Prod C, lab D:
  the Go debug route builds an in-memory context and writes no task row (`fd87c81200`). The tally is now 454 and D
  is 101.
- **Operator:** acknowledged the OQ-U7-1 premise correction (decision 2, `86c76533b8`). Decisions 1 (the deploy-plan
  review cap) and 3 (an RC-767 measurement on `music`) stay open.

## 2026-12-16 (16d): RC-383 reach re-check; operator moves it B → C

- Before the stub-oracle design, RC-383's B premise was re-checked against prod's runtime state (read-only,
  `audits/rc383_reach_20261216.md`). The premise was "prod falls back to MinerU and succeeds".
  - All four `mineru-from-env` instances point at `mineru-api:8000`. That container exited 7 months ago, and the name
    does not resolve from `ragflow_test`.
  - The fork's fallback therefore ends in "MinerU server not accessible". Prod fails the document too.
  - 0 of 4,668 task rows show the fallback. The 4 MinerU-layout documents were never parsed.
- **Operator:** RC-383 → C. Trigger: a MinerU endpoint for prod or for the go-live deployment. T-OCR is not built
  now; the register entry lists its open design points for when the trigger fires. Prod was told by message (no new
  RC: this is runtime state, not code).
- Open B is now RC-68's remainder (P-SYNC, non-census) and RC-411 (not census-used). Tally: B 9, C 167.

## 2026-12-16 (16b): RC-649 U7 built (12-15), deployed and accepted (12-16); register V8

- **Build, 2026-12-15:** on `rc649/u7`, worktree `-u7`. Each unit had a Sonnet implementer, a lead re-gate and a
  review. Details are in handovers 15a-15m.

  | Unit | Commit | What | Mutants | Review |
  |---|---|---|---|---|
  | U7a | `f7fd9ea5a7` | `EnqueueTx` seam and the `last_queue_position` counter | 21/21 | Astra ACCEPT |
  | U7e1 | `9fbe41cb2f` | kc rows last in admin user delete | 15/15 | Terra, test-only fold |
  | U7b | `3231e9398e` + `39d1fa0c27` | the completion event in the completion tx, and the stale-repair pair | 25/25 | Astra ACCEPT; F1 → RC-767 |
  | U7c | `d918ad8d5a` | the status event in the status tx, and the revert | 21/21 | Sol ACCEPT WITH FIXES, folded |
  | U7d | `b96c53e068` | `doc_deleted` in the row-delete tx | 23/23 on `480aeaf9ec` | Sol REWORK (tests and docs), folded; Neon r2 APPROVE; its NIT is folded into `b96c53e068`, whose new D3 assertion has no mutant (gap) |
  | U7e2 | `3890c2615b` | user-delete race pins | 1/1 | Terra APPROVE, Neon SHIP |

  Register entries from the build: RC-762 to RC-764, RC-767 and RC-773.
- **16a:**
  - The deploy plan (`audits/rc649_u7_deploy_20261216/plan.md`) had Terra r1 and then Neon r2, which ended DO NOT
    SHIP. The lead folded it, and the cap was reached.
  - A-F was rescoped by R2-F1: the stale-repair pair cannot be reached by an API re-parse.
  - V1 merge M `4f5afaead1`. V2: the unit, mysql and e2e-compile tiers are ok. V3 T6 PASS.
- **16b** (`audits/rc649_u7_deploy_20261216/results.md`):
  - **V4:** M2 `1fdd1c106b`, and trunk was fast-forwarded to it. Binary `bc9f9f71…`, LLD 20.1.8, help ok for 4 modes.
  - **V5 window:** 07:31:43Z-07:32:19Z, with a dump and `--migrate` (`last_queue_position`, behind=0). All 3 apps run
    `bc9f9f71…`, 0 restarts.
  - **V6:**
    - A-T 13/13, A-D 9/9 and A-F 8/8 PASS (effects at return; the single-transaction property rests on the pins).
    - The smoke and the log scan are clean. Terra r1 on the results: SUPPORTS WITH CAVEATS, folded.
    - The A-D harness `pipefail` bug was fixed.
  - **V7:** max kc hold hi 1.111 s over 15000 ticks, measured with stub fixtures. This is a lower bound, and RC-767
    stays armed.
  - **V8 register** (`5825919763`):
    - RC-649, RC-653 and RC-654 are DONE.
    - RC-652 was a stale list item: U4 fixed it on 12-12.
    - RC-762 and RC-763's user-delete half are DONE.
    - RC-775 is new: lab C provisional, prod D provisional, lead-read and unreviewed. A deleted document's MAP rows
      stay until the dataset is dropped, and dataset-scoped Wiki kind filters match them. The full filter list is
      open.
  - **Design record:** the OQ-U7-1 premise and B8 are corrected in `rc649_u7_design_20261214.md`.
- **For the operator:**
  1. The deploy plan review defaulted under the cap rule: round 2 ended DO NOT SHIP, the lead folded it, and no third
     round was run.
  2. The OQ-U7-1 premise was wrong. (b′) is still right, but it covers a rarer case.
  3. RC-767 asks whether to measure on `music`, whose compile runs real, paid models.
- **Open A:** none. **Open B:** RC-68 remainder (P-SYNC), RC-383 (stub oracle), RC-411 (not census-used).
- **Next:** RC-383's stub-oracle design.

## 2026-12-14 (14zb): RC-649 U7 design r2, reviews closed (Sol r1, Neon r2)

- Design `audits/rc649_u7_design_20261214.md` r2. r1 folded Sol r1 (F1-F10); r2 folded Neon r2 (APPROVE WITH
  CHANGES, 0 BLOCKER). The review cap is reached. The r2 text was not re-reviewed; the risk is recorded in the
  design's r2 section.
- Lab MySQL probe: RR, lock wait 50 s. A locking `MAX(queue_position)` deadlocks two datasets' first appends, so
  backlog positions come from a new counter column `knowledge_compile_docs.last_queue_position`, which needs
  `--migrate` at deploy.
- Register: RC-750 (connector rebuild, no `doc_deleted`), RC-751 (user delete vs S6), RC-752 (status event merges a
  running fork attempt's rows). RC-643: the prod ruling is recorded; whether Go adopts `task.flow_id` is open.
- **Waiting for the operator:** OQ-U7-1 ((b′) recommended; depends on RC-644's fix for lab acceptance) and OQ-U7-2
  ((a) recommended).
- **Next:** the U7 implementer brief after the operator's answers; then RC-383's stub-oracle design.

## 2026-12-14 (14z): operator decisions OQ11 (a) and OQ-R383 (stub); D6 checked

- **D6** (RC-649 design), code read: the task table and the compile scheduler share `dao.DB` in both the ingestor
  and the API. Citations are in the design's D6 row.
- **Operator:** OQ11 → (a), the enqueue in the same transaction as the cause. OQ-R383 → a scripted MinerU stub
  oracle. RC-411 is not scheduled: its 12-04 enumeration stands, and only the C-trigger census is open.
- **Unblocked, census-used:** RC-649 U7 (with RC-652, RC-654's second half and RC-653's residual) and RC-383.
- **Next:** the U7 mechanism design under (a). It is a design unit: impact analysis first on `MarkCompleted`,
  `MarkCompletedIfGeneration`, the toggle, the delete transaction and `publishEntry`. Then RC-383's stub-oracle
  design.

## 2026-12-14 (14y): RC-68 R1 + RC-745 reviewed (Neon r2), folded, merged; register FIXED in lab

- **Neon r2** on `a1b0d83c5c..5237374e07`: SHIP WITH CHANGES, 1 Medium + 3 Low. It took 379 s, with 0 denials and 0
  `search_web` calls, and left the tree unchanged. Record: `audits/rc68_sync_20261214/review_diff_neon_r2.md`; the
  lead's verification table is appended there.
  - The four named questions all came back valid: warn yes; prune ⊇ sync; the defer is silent; IT runs on MySQL.
  - Before folding, the lead read the prune reach of RC-745 (advisor): G6 and G7 pin a rate-limit 403 during prune
    with the new reasons.
- **Fold** `224607d218`: `common.Warn` on the gone-skip, carrying `task_id` and `doc_id` only (the source URL can
  carry credentials). R1 pins it with a zap observer.
  - Test changes: W5r now deletes the listed file, W6 gains a 410 case, and W8 asserts propagation. README:
    `5f76677da3`.
  - New mutants: `su-gone-warn-removed`, `cu-410-gone`, `cu-fetch-error-replaced`. The three `su-*` patches were
    regenerated with the same +/- lines; the originals are in `rc68-evidence/mutants_old/`.
  - Gate re-run: go, unit cu+su, it di all `ok`; **25/25 mutants KILLED**.
- This was round 2 (the cap). The fold was not reviewed again; it is covered by the gate and the new mutants.
- Recorded gaps:
  - F3: a `strings.Contains` substitution and the Drive prune twin of G9 are not pinned (Low).
  - F4: `DocID: ""` in the result is equivalent in `!ee`.
- **Merge:** the spike tip was merged into `rc68/r1` (`1d00dde09d`; the spike side brought docs only), then
  `spike/go-qdrant-rc1` was fast-forwarded. Nothing was deployed: there is no syncer in the lab, and the lab binary is
  unchanged.
- **Register:** RC-68 R1 and RC-745 are FIXED in lab. The prod queue is unchanged. The trial record has the RC-68 entry.
- Deferred to P-SYNC (carried into DONE):
  - a live WebDAV sync with a failing file;
  - a sync with a deleted file (expect the server-log warning `source document no longer exists; skipped`);
  - one prune run.

## 2026-12-14 (14x): RC-68 R1 + RC-745 implemented (gate green, 22/22 mutants); RC-747..749 registered

- **Brief-time amendments** to the RC-68 design (commit `7f1f5971cb`), from an advisor pass. These are the gaps the
  approved design missed:
  - `recordTaskEvent` is a no-op in `!ee`, so R1 pins the outcome and the `[WARN]` text is UNVERIFIED;
  - W5 must inject a pointer, and a new cell W5r covers it;
  - IT1-IT4 live in `internal/service/document`, on MySQL, plus a golden hash and the new cell FP;
  - for G4 the fold wins (real delay).
- Gate `scripted_steps_20261212/rc68_gate.sh`; anchors 33/33. The base dry run was green on every key.
- **Implementer** (Sonnet, scripted): commit `5237374e07` on `rc68/r1` (worktree `/home/jo/rf/ragflow_go-rc68r1`),
  11 files, +952/-42.
  - Gate: go, unit cu (22 cells plus 12 cited tests), unit su (3 plus 2), it di (4 cells), mutants 22/22 KILLED, all
    ok. The lead checked the logs, the tsv and the tree.
  - Report: `audits/rc68_sync_20261214/impl_report.md`.
  - Trial numbers: 191,940 subagent tokens, 65 tool calls, 818 s, 29 cells, 22 mutants, 2 STOPs fixed inside the
    allowlist.
- **Register** (commit `6d25dc39cd`):
  - RC-747: S-2, agent completion runs a foreign session. Prod A, lab D proposed; the Go session lookup is bound to
    the agent, and the agent-access check is not read.
  - RC-748: legacy PUT canvas sessions, lab D.
  - RC-749: legacy GET/DELETE session not bound to its canvas, lab D.
  - The RC-643 plan r1 FINAL relay is recorded. Next free number: **RC-750**.

## 2026-12-14 (14w): RC-68 R1 design approved (Terra r1); RC-746 registered; RC-637 closed in prod

- **RC-68 R1 design** (`audits/rc68_sync_20261214/DESIGN.md`): Terra r1 (gpt-6.1-terra, high) APPROVE WITH
  CHANGES, F1-F7 folded (`review_design_terra_r1.md`). Commits `b4f7d4d705` and `5237b12efb`.
  - D1: a new `ErrSourceDocumentGone`. WebDAV `Fetch` returns it for a 404, and `processDocument` maps it to
    Skipped with a `[WARN]` event.
  - D2: WebDAV is lazy, with an empty fingerprint, so the sink's content hash keeps the skip. Unchanged in-window
    files now reach `ensureSyncDocumentPostWrite`, pinned by IT1-IT4.
  - D3: the listing accepts 0 < size ≤ min(threshold, 32 MiB). Prune is unchanged and stays a superset.
    Recorded divergence: prod delivers a size-0 listing that serves a body.
  - D4: `Fetch` outcomes. D5: resume needs no code. D6 (RC-745): the reason case returns true. G1-G9 pin it, with
    value errors.
- **Lead finding:** WebDAV is the first lazy connector with an empty fingerprint. Every other `FetchRef` connector
  ships an ETag or a metadata hash.
- **Register:**
  - RC-745: prod confirmed it and proposed class A.
  - **RC-746** (new): prod's Google listing retries return an unexecuted request. Prod A, lab D.
  - RC-637: closed in prod (a stale test).
  - Commits `3efc1eb03f` and `00c6bc5548`. Next free: **RC-747**.
- Worktree `/home/jo/rf/ragflow_go-rc68r1` (branch `rc68/r1` at `00c6bc5548`) is created and indexed. Rebase it on
  main before the implementer starts.
- **Next:** brief the Sonnet implementer on DESIGN.md (scripted steps) → Neon r2 on the diff → merge. The live smoke
  is deferred to P-SYNC.

## 2026-12-14 (14v): open-B ranking; RC-68 R1 enumeration approved (Terra r1); RC-745 registered

- **Ranking** (`audits/rc68_sync_20261214/ENUMERATION.md`, "Why this unit"):
  - RC-383 is census-used and deployed, but **blocked**. The lab has no MinerU endpoint, and prod's is a production
    service. Operator question OQ-R383: a lab MinerU service, a scripted stub as the oracle, or first a Docling
    input-validation measurement over the 766 unparsed PDFs.
  - Prod reach is unchanged (read-only SELECT): 766 never parsed, 106 done, 1 failed, 0 rejection traces.
  - RC-411: the Go DeepDOC path is not census-used (the RC-418 reasoning), so last.
  - RC-68 picked, narrowed to the census connectors (prod: WebDAV ×5, Drive ×1). No syncer is deployed in the lab.
- **RC-68 R1 enumeration**, Terra r1 (gpt-6.1-terra) APPROVE WITH CHANGES, all folded
  (`review_enum_terra_r1.md`):
  - fix option (c), a lazy `FetchRef` fetch for WebDAV (the sink hashes the blob, so the content skip is kept);
  - zero-size files dropped when listing, and an empty body with size > 0 is an error;
  - oversize capped when listing, and a download 404 is skipped;
  - any other error holds the window (a visible FAIL).
- **Prune flags** (read-only SELECT): the census connectors' `sync_deleted_files` is false or NULL.
- **RC-745** (new, B, rides with R1): `isGoogleRateLimited`'s empty switch case. Rate-limit 403s are read as permission
  denied: the Drive scope is skipped or, in prune, its documents are deleted.
- Prod notes relayed to the prod session.
- Commit `09896e65f2`.
- **Next:** the R1 design cell table (pins per the enumeration) → Terra r1 → Sonnet implementer in its own worktree.
  The live smoke is deferred to P-SYNC's syncer deploy and carried into DONE.

## 2026-12-14 (14u): RC-650 R713 + R714 merged; RC-650, RC-713 and RC-714 DONE

- **Fix round** (Terra r1 SHIP WITH CHANGES):
  - `381a4ef0a6`, F1: R713 and R714 snapshot every point of the tenant collection (exact count, then one scroll with
    payload and vectors) and compare it before and after. A probe that planted one extra point mid-action failed every
    R713 P and every R714 C/S cell (reverted).
  - F2: `r713ClaimedRow` closes its shared-cache sqlite database. Without the close, `-count=2` fails with a UNIQUE
    error; with it, both runs pass.
  - F3 is left as is: the backlog and inflight rows have no error column.
- **Reviews** (records in `audits/`: `rc650_r713_diff_review_terra_r1.md`, `rc650_r713_diff_review_neon_r2{,_brief}.md`;
  probe logs in `build-wp17/rc650r713-evidence/probes/`).
- **Neon r2** (diff only, 31 tool calls, 0 denials, tree unchanged): SHIP. Not re-reviewed after the NIT fold: round 2 is the cap. The NIT (S2/S3 did not check the tenant
  collection right after the seed compile) is folded in `665a916594`. The NOTE (float64 decode, uint64 ids) needs no
  change for these fixtures. One of its web queries named repo symbols, against the scoped-search line.
- **Gate:** `go`, `unit`, `qdrant tq`, `qdrant kq` ok (2 and 13 MySQL-tier SKIPs, pre-existing). Mutants 7/7 after each
  commit.
- **Merge:** `9a4f1b1e12` (no-ff) into `spike/go-qdrant-rc1`. Outside `docs`, the tree is identical to the tested
  `665a916594`. Worktree `-r713` removed, branch deleted. No deploy: test only, binary `1110a8b4…`.
- **Live smoke** (`build-wp17/rc650r713-evidence/smoke/r713_smoke.sh`, `result.txt`, 11/11 checks PASS, 07:39-07:40Z, run before the merge on the same binary):
  - api and ingestor run `1110a8b4…`, 0 restarts;
  - music fork dataset (unbound: group NULL), chunk `70495379…` of doc `10f9814e…` switched off, then on: HTTP code 0
    both times;
  - each time the dirty row was seen and gone within about 24 s, with no error_msg;
  - `published backlog entry` (doc, `doc_completed ["wiki"]`) ×2 and `claimed dataset batch` ×2; backlog + inflight
    drained;
  - `knowledge_compile_docs` `completed`, `last_completed_at` 02:31 → 07:40;
  - 0 dirty `compile failed`, 0 batch-failed, 0 panic/traceback/drift lines; the chunk is back at 1.
- **Register** (paragraph "RC-650 close 2026-12-14 (14u)"): RC-650, RC-713, RC-714 → DONE. Open A: none. Prod
  session-71 smoke facts added to RC-633 and RC-669.
- **Next:** the open B list by census route: RC-68 (P-SYNC); RC-383 and RC-411 (P-PARSERS); RC-649 U7, RC-652 and
  RC-654's second half wait on operator OQ11. The X8 follow-up comment folds into the next `user_delete.go` unit.

## 2026-12-14 (14s): register sweep; RC-720 and RC-718 closed; next unit RC-650 R713 + R714

- **Sweep:** three explorers (`audits/register_sweep_20261214s/`, README and three TSVs) covered RC-433..RC-744 and the 14 ids still open in the 12-04
  recount. The lead checked every A, B and UNSETTLED row against the entry, the ledger or git. Two explorer rows were
  wrong and were corrected by the lead: RC-223 is DONE (`classes.tsv`), and RC-266/RC-342 are DONE (the U12
  paragraph).
- **Correction to 14i/14r:** "the 14i list has no open A/B items" was wrong. RC-650 (A, provisional) and RC-720 (A,
  provisional) were open, and so were several B items.
- **Register** (triage paragraph "Register sweep 2026-12-14 (14s)", plus status lines in RC-650, RC-713, RC-718 and
  RC-720):
  - RC-720 → DONE, as the same defect as RC-731 (X-SW, `3d88a3bb8f`);
  - RC-718 → DONE (X5a `343196d25f`);
  - RC-721 stays C (its trigger fired, the shape is still refused).
  - Open A: RC-650 only. Its unit map (`audits/rc650_fix_design_20261213.md` §1.2) lists R713 and R714 besides
    X1-X10, and no P713/P714 pin exists in `internal/`. (`TestRC650X7P714c` is an X7 cell, not R714.)
- **Next:** RC-650 R713 + R714. They are pin-only, integration tier (real MySQL scheduler, Qdrant seam, real nav
  service), as in design §"R713 and R714", pins P713.1-3 and P714.1-4. Before the brief, re-check the design's trace
  (`consumer.go`, `wiki_dirty.go:263-266`) against HEAD: X5 and X6 changed both paths since 12-13. A red pin means a
  production fix on that page (`EMPTY-BATCH-FAILS`). Landing them closes RC-650, RC-713 and RC-714.

## 2026-12-14 (14r): X10 P10.5 pinned; RC-650 X10 complete

- **P10.5** (`audits/rc650_x10_pin_map.md`): new unit pin `TestRC650X10P105_PublishFailureIsLoggedNotRetried`
  (`internal/ingestion/service/rc650_x10_test.go`), test only.
  - It drives `runTask` DONE with a publisher that refuses every event. The pin asserts:
    - the task stays `COMPLETED`;
    - one `doc_completed` attempt is made for the document;
    - the staged slot is gone;
    - one warning names the document and the error;
    - a second pass attempts nothing.
  - Four mutants are killed on the final pin: retry, re-stage, dropped warning, and `PublishDeleted`.
  - `wp17run.sh test ./internal/ingestion/service/...` is ok.
  - The Terra round-1 review returned SHIP. Finding 2 (assert event identity) is applied. Finding 1 (the logger
    cleanup does not restore `atomicLevel`/`Sugar`) is the same pattern as the X5 fixture and has no reader in the
    package, so it is not fixed.
- Every X10 cell is now pinned. **Next:** pick from the register by class (the 14i list has no open A/B items); the
  X8 follow-up comment folds into the next unit that touches `user_delete.go`.

## 2026-12-14 (14q): RC-732/734 class C settled; RC-737 first-compile regression smoke on the live binary

- **RC-732, RC-734** (`40756acba9`): code read by the lead; C stands for both, no longer provisional.
  - RC-734's open item: a leftover lock row is claimed when it still has queue rows, and `deleteDataset` does not
    delete those either. The writes after the commit route upstream, where `admitCreate` refuses them (no
    knowledgebase row). The effect stays a row leak plus at most 3 failed claims.
  - RC-734's trigger has not fired (only a test changed on its paths since registration).
  - RC-732 gets its re-check trigger.
  - Prod parity: RC-734 n/a (Python prod has no `knowledge_compile` table); RC-732 not checked.
- **RC-737 live** (`audits/rc737_live_compile_smoke_20261214.txt`): a copy of the X6 smoke's `setup` (scratchpad `O`)
  on `1110a8b4…`.
  - Throwaway fork dataset `4f19640f…` and document `494d04fa…`; the chat stub got 4/4 hits and 0 misses, which
    gave 4 source chunks, 8 compile rows and `COMPLETED`.
  - Logs show 0 panic/traceback/drift lines and 0 error-level lines.
  - This shows no regression on a first compile only. A fresh document has no stored MAP state, so old and new code
    take the same path, and the record is read only after a failure. The overwrite case and the discard were not
    reached live and stay covered by pins and mutants.
  - The dataset was deleted: its compile collection returns 404 (X8). Its `knowledge_compile_docs` row stays with
    empty queues, which is RC-734 confirmed live.
- **Next**: X10 (the one new unit pin P10.5, `audits/rc650_x10_pin_map.md`), then the X8 follow-up comment (it folds
  into the next unit that touches `user_delete.go`).

## 2026-12-14 (14p): RC-737 and RC-740 deployed (lab binary `1110a8b4…`)

- **Cleanup:** the `ragflow_go-rc737` worktree is removed (branch merged, only untracked index folders).
- **Build:** from the main checkout at `81fd5119fc` with `wp17run.sh build --go`. The binary `1110a8b4…` is new
  (not the live `da02057a…`), linked with LLD 20.1.8, and copied to `build-wp17/bin-rc737-740/`. Help prints usage
  for `--api`, `--ingestor`, `--admin` and `--migrate`.
- **Scope:** since the RC-736 deploy (`74dfc53355`), only `internal/forkprofile/compile_binding.go`,
  `internal/ingestion/task/fork_compile_run.go` and one test changed. No schema, entity or template change, so no
  `--migrate`.
- **Preflight** (right before the stop): 0 active ingestion tasks; only the 3 idle `visual_graph_due` rows.
- **Swap:** backup `backups/ragflow_server.pre-rc737-740-20261214T062842Z` (`da02057a…`), `.new` + rename, recreate.
  api, ingestor and admin all run `1110a8b4…` with 0 restarts.
- **Smoke** (`audits/rc737_rc740_deploy_smoke_20261214.txt`, a copy of `scripted_steps_20261212/rc736_smoke.sh` with
  this session's scratchpad), compared line by line with the RC-736 smoke:
  - retrieval 3/3: HTTP 200, code 0, 30 chunks. TCM returns 11 documents (10 before); music's first call took 23 s
    (cold after the recreate);
  - chunk list, both image routes (the same 85125-byte JPEG) and the graph route are unchanged;
  - log scan: 0 `byte drift|traceback|panic` hits and 0 restarts; the same warn lines as before.
  - The script exits 1 because its last `grep` finds no warn line on admin, which was also true in the RC-736 run.
- **Caveat:** the smoke covers boot and read routes only. The RC-737 X5 compile path is covered by the integration
  pins and was not exercised live.

## 2026-12-14 (14o): RC-737 FIXED; RC-744 registered

- **Cleanup:** the `ragflow_go-rc740` worktree is removed.
- **Fix:** `962f3d1272` + `bc05073061` (worktree `/home/jo/rf/ragflow_go-rc737`, branch `rc737/mapkey`), merged in
  `e4fb8a86c8`. The merged tree is byte-identical to the tested branch.
  - X5 records every MAP key before its put, so the discard deletes an overwritten state and the next compile runs
    in full.
  - The SUSPECTED missing-page outcome is confirmed in code: page ids derive from the slug.
- **Evidence** (`build-wp17/rc737-evidence/`):
  - `unit_whole.log`: whole `ingestion/task` and `ingestion/service` give 1042 PASS and 0 FAIL.
  - `integ_qdrant_x5.log`: `TestRC650X5*` with tag integration on qdrant-go (mysql runner, U7IT env) passes with 0
    SKIP. The `deepdoc/native` FAILs come from missing gitignored fixtures.
  - `r2_fixed.log`, `r2_mutant_M1_old_guard.log`, `r2_mutant_M2_after_put.log`: both mutants are killed by the
    committed fixture.
  - The first mutant pair (`mutant_M*.log`) ran before the fake branch was removed, so it is not evidence for the
    committed fixture (Terra F1).
- **Review:** Terra r1 FIX (`audits/rc737_diff_review_terra_r1.md`). F1 is the fake's MAP read, restored; F2 is the
  cell-table text, updated. Both were folded and checked by the mutant re-run, so no round 2 was run.
- **Registered:** RC-744 (C, provisional): a partial discard can keep the MAP state.
- **Deploy:** none of its own. It ships with the next lab binary.

## 2026-12-14 (14n): RC-740 FIXED (whole-package `internal/dao` is green again)

- **Cleanup:** the worktrees `ragflow_go-rc736` and `ragflow_go-rc736-gate` are removed. The branch `rc736/reads`
  is kept, and it is merged.
- **Fix:** `a784fe7fa2` (worktree `/home/jo/rf/ragflow_go-rc740`, branch `rc740/scan`), merged in `1380f203e0`.
  - `ReadCompileBindings` reads `doc_id, parser_config` into a projection struct on `Table("fork_document_config")`.
    Before, it filled a `[]entity.ForkDocumentConfig`, which the single-creator pin refuses.
  - The scan was left alone: its own table pins a Find-filled entity slice as a creator (`fork_settings_test.go:621`).
- **Evidence** (`build-wp17/rc740-evidence/`):
  - `red_base.log`: the pin is red on the base with the registered message.
  - `dryrun_probe.log`: only the SELECT list differs; the WHERE clause, its variables and `Statement.Table` are the
    same.
  - `unit_whole.log`: whole packages `dao`, `forkprofile`, `ingestion/task` and `service/datasetartifact` give
    1814 PASS and 0 FAIL.
  - `mysql_it.log`: `TestRC650X2P5_ReadOnMySQL` passes. The deepdoc/native FAILs in that run come from missing
    gitignored fixtures and are unrelated.
- **Review:** Terra r1 SHIP with no findings (`audits/rc740_diff_review_terra_r1.md`). It is a one-file read
  refactor, so no round 2 was run.
- **Deploy:** none of its own. The change has no runtime effect, so it ships with the next lab binary.

## 2026-12-14 (14m): RC-736 U1–U3 merged and deployed; RC-736 FIXED; RC-739, RC-741–743 registered

- **Implementation** (one Sonnet implementer, worktree `/home/jo/rf/ragflow_go-rc736`, branch `rc736/reads`):
  - U1 `0c2a857130`, U2 `33fb18a7c9`, U3 `643988c7af`.
  - One brief challenge was acted on by the lead: the `ListChunks` coded-error branch also caught other coded engine
    errors, e.g. Infinity's pool error, and answered them HTTP 200. It is narrowed to `*types.CodedRefusal` in
    `f50ced137c`, pinned by `TestChunkHandlerListChunksAnswersOnlyTheRefusalWithItsCode`, and a mutant restoring
    the broad branch is killed.
- **Gate** at `f50ced137c`, run in a detached copy (`/home/jo/rf/ragflow_go-rc736-gate`) so the mutants did not
  touch the reviewed tree: every unit and it key is ok, and 55/55 mutants are killed by every listed cell.
- **Reviews:**
  - Sol r1 (`audits/rc736_diff_review_sol_r1.md`): SHIP.
    - C2 (int64 above 2^53 sorted as text) is fixed in `9e0df96982`.
    - C1 (image 404 vs 200) was killed: the handler is unchanged and matches prod's DataError envelope. The
      brief's I4x wording "404" means the sentinel.
  - Neon r2 (`audits/rc736_diff_review_neon_r2.md`, 0 denials, one stdlib web search): SHIP. Its F1–F4 are folded in
    `bc7e58bca7`:
    - a bool sort value counts as 0/1, as prod does;
    - the L5 odd-integer row;
    - L4 sorts a non-match first and adds an inner-prefix id;
    - L9 adds lists that tie on the first element;
    - comment fixes.
  - The round cap is reached.
- **New mutants:** `qu-u1-lossy-int`, `qu-u1-bool-as-text`, `qu-u1-list-first-only`, `qi-u1-prefix-contains` and
  `qi-u1-window-before-prefix` were added to the gate's `MUT_CELLS`. At `bc7e58bca7`, U1 has 33/33 killed.
- **Neon's "untested on MySQL" risk:** the `DatasetVisionGenerations` SQL runs on lab MySQL (`ONLY_FULL_GROUP_BY`)
  with both indexes used. It was read-only, and TCM answers `0`.
- **Merge and deploy:**
  - Merge `74dfc53355` into the spike. The binary `da02057a…` was built from the main checkout (LLD 20.1.8), and help
    is ok for `--api`, `--ingestor`, `--admin` and `--migrate`.
  - Preflight: 0 active ingestion tasks, and only the 3 idle `visual_graph_due` rows. No schema or template change,
    so no `--migrate`.
  - Backup: `backups/ragflow_server.pre-rc736-20261214T060049Z` (`40e04a03…`).
  - api, ingestor and admin all run `da02057a…` with 0 restarts.
- **Smoke** (`audits/rc736_deploy_smoke_20261214.txt`, script `scripted_steps_20261212/rc736_smoke.sh`):
  - retrieval 3/3: HTTP 200, code 0, 30 chunks;
  - fork chunk list of TCM `69f1d25c…`: code 0, total 29712 (= `chunk_num`);
  - chunk image: HTTP 200 `image/jpeg` on the doc route and the legacy route;
  - graph: code 0;
  - logs: 0 `byte drift|traceback|panic` hits.
  - The ingestor's warning "embedding tokenizers unavailable" is the known start warning, logged since 11-19 (see
    the ledger entries that mention it below).
- **Register:**
  - RC-736 FIXED (B1 plain, B2, B3);
  - RC-739 (C, keyword interim, trigger "U4 lands");
  - RC-741 (`?id=` parity, C), RC-742 (`sortKnowledgeGraph`, C) and RC-743 (web `display_img_id`, C, provisional)
    from the design's candidates.
- **Open:**
  - The operator's click on a fork chunk page and an image. The API path is live-verified; the browser render is
    not.
  - RC-740 (A, a separate small unit).
  - RC-738, RC-737, RC-732/734, X10 and the X8 follow-up are unchanged.
  - Worktrees `ragflow_go-rc736` and `ragflow_go-rc736-gate` can be removed.

## 2026-12-14 (14l): RC-736 U2 precondition settled, gate + brief reviewed (Terra r1 folded); RC-740 registered; implementer next

- **U2 brief precondition: failed for upstream data, so the check is narrowed to fork datasets** (`62275e8b0f`).
  - Upstream's Dataflow parser writes `imagetemps-<uuid>` (`vendor/rag/flow/parser/parser.py:1479`,
    `pdf_chunk_metadata.py:328`), and two existing tests serve such ids on purpose.
  - The bucket check now sits in the bounded `FindDocumentImageOwner`, which is fork-only by construction.
  - Evidence:
    - writer table `audits/rc736_img_id_writers_20261214.md`;
    - qdrant-go count `audits/rc736_img_id_count_20261214.py` (0 mismatches in 686,596 fork points; the upstream
      `chunks_ragflow_*` collections hold no `img_id`);
    - fork reach closed at `runner.go:311` → `refuseCustomPipeline`, confirmed by Terra r1 T13 through the Go
      apply choke points.
- **Collation:** lab `fork_dataset_profile.kb_id` and `knowledgebase.id` are `utf8mb4_unicode_ci`, so the R2-6
  pin stands as written.
- **Gate** `scripted_steps_20261212/rc736_gate.sh`:
  - unit keys eu/qu/cu/du/hu/au/fu and it keys qi/ei/di/hi;
  - `UNITS` filters the cells per unit, 55 mutants, and `KNOWN_FAIL` for RC-740.
  - Base dry run (`CHECK_NAMES=0`): every key is ok, au with the tolerated RC-740 failure. The negative check stops on
    an altered message.
- **Brief** `audits/rc736_implementer_brief.md`: Terra r1 (`audits/rc736_brief_review_terra_r1.md`), SHIP WITH
  CHANGES. T1–T15 were verified and folded:
  - L10 string-zero semantics;
  - a coded-error type with a `Code()` method;
  - the handler keeps HTTP 500 for non-coded errors;
  - the R11 router method-set constraint;
  - own fakes for the `eu` cells;
  - L5 with more than 12 rows;
  - L6 partial page;
  - G1 ordering;
  - the X2i and X2g cells.
  There is no r2 on the brief (X8 precedent).
- **RC-740** registered (class A, test-only): the `fork_document_config` creator pin has been red since RC-650 X2,
  because `ReadCompileBindings` is a read that the conservative scan flags.
- Next: one Sonnet implementer in `/home/jo/rf/ragflow_go-rc736` on the brief (U1 → U2 → U3, a commit each). Then the
  diff review: Terra or Sol r1, TIER complex because of the bucket check; Neon r2.

## 2026-12-14 (14k): RC-736 Neon r2 folded (round cap); U2 step 0 says class A; implementation next

- **Neon r2** (`audits/rc736_design_review_neon_r2.md`; 450 s, 0 denials, no web search, tree unchanged): SHIP
  WITH CHANGES, R2-1 to R2-7. The lead verified all seven against the code and folded them into `rc736_design.md`:
  - the generation functions move to `dao` verbatim (`GetWithVisionGeneration` is no substitute: it answers
    `nil` without a row);
  - the dataset bucket check sits in `GetDocumentImageForDocument`, covering both routes with no new DB read;
  - every collection is probed with `CollectionExists`, never inferred from a scroll 404;
  - U1 projects `available_int`;
  - the legacy generation predicate is spelled out;
  - the pin cells are strengthened (collation on MySQL, access to both datasets, `len(Chunks)==1`);
  - two stale lines are fixed.
  The page records the remaining risk.
- **U2 step 0** (`audits/rc736_step0_20261214.md`), done by the lead ahead of the implementer:
  - Fork answer citations carry `image_id` (`canonical_answer.py:639-640` `format_answer` →
    `conversation_service.py:188-195` `structure_answer`/`chunks_format` → `generator.py:461-465`; both the chat and
    the agent branch). The citation carousel takes the doc route; inline citation images take the doc route
    or the legacy one. **RC-736 is class A.**
  - The fork retrieval test returns `img_id` only, so it shows no image.
- Worktree `/home/jo/rf/ragflow_go-rc736` (branch `rc736/reads`) was created and indexed by codegraph.

## 2026-12-14 (14j): RC-736 design written, Sol r1 folded; Neon r2 next

- **Design** (`audits/rc736_design.md`, commits `2704a99367`, `b3cf8ed8b9` and the 14j commit). Three typed
  reads on the router: `ListDocumentChunks` (B1), `FindDocumentImageOwner` (B2) and `DatasetGraph` (B3).
  - Each answers `served=false` for upstream datasets, which then keep their existing `Search`.
  - `DocEngine.Search` (the Q1 backstop) is unchanged.
  - Keyword search on a fork chunk list answers a coded refusal; this is to be registered as RC-739 with the trigger
    "U4 lands", and U4 (forkquery keyword list) starts by recording prod's request.
- **Lab facts measured** (qdrant-go):
  - prod lists navigation rows;
  - 7 of 615 text rows carry another chunk's `img_id`;
  - 71 of 122 vision `img_id`s have no text row, so U2 must read the vision collections;
  - no lab collection or writer has `knowledge_graph_kwd=graph`;
  - the upstream `chunks_*` collections hold no group or parent rows.
- **Review**: Sol r1 (`audits/rc736_design_review_r1.md`), SHIP WITH CHANGES; F1–F11 folded:
  - U2 generations are resolved by the router through `dao`, with one generation policy for both routes;
  - the legacy collection is read without `kb_id`, and the caller checks the dataset;
  - U1 answers a missing collection with an empty result and re-checks `available_int`;
  - routing uses `surfaceOfScope`;
  - the types move to `engine/types`;
  - the U3 register candidate is corrected, and more pin cells are added.

## 2026-12-14 (14i): RC-736 enumeration done and reviewed; RC-738 registered; design next

- **Enumeration** (`audits/rc736_enumeration_20261214.md`; fact tables in `audits/rc736/out_*.tsv`):
  - Four Sonnet fact units covered 83 rows. 82 are engine `Search` sites, since `retrieval.go:299` is the wrapper.
  - The lead assigned the verdicts by applying the bounded admission rule in code, and verified every broken row.
  - Commit `aa1fd3c048`.
- **Review**: Terra r1 (`audits/rc736_enumeration_review_terra_r1.md`), ACCURATE WITH CORRECTIONS. All five
  corrections are folded:
  - B3's code is 200 + `CodeServerError`, and the page is reached by direct URL only;
  - S1 is narrowed to commits without a usable snapshot, with the `"es"` `GetChunk` path added by the lead;
  - the count is 82 sites;
  - `:1584` is held off by a data condition;
  - the add-chunk guard is confirmed.
  - No round 2: these are prose corrections only.
- **Result**:
  - B1: the chunk list (RC-736). Its order or match is refused, and so is its filter.
  - B2: the document image lookup (`document_artifact.go:166`). Every fork chunk image fails. Code-verified only:
    the API token read was denied, so there was no live probe.
  - B3: the dataset graph.
  - B2 and B3 are folded into RC-736.
  - S1 and S2 (commit view, wiki_query) read wiki rows on the router instead of the compile-store view. Registered
    as **RC-738**, class C (wiki is used by 0 datasets in the prod census).
- **Design inputs** (in the enumeration doc):
  - Prod `list_chunks` excludes `compile_kwd`, `artifact_group_kind` and `mom_kwd`. The lab `List` excludes only
    `compile_kwd`, and qdrant-go holds 53,181 GROUP points.
  - Keywords use a Python `text_lexical` sparse query, and Go has no builder for it, so a keyword list needs the
    worker (`internal/forkquery`).
  - Widening `DocEngine.Search` by shape would weaken the Q1 backstop. So the fix needs a named list entry.
- Next free register number: **RC-739**.

## 2026-12-14 (14h): X6 (RC-650 X6 + RC-735) merged and deployed; RC-737 registered; RC-736 reach confirmed

- **Implementer** (Sonnet): `95c7693b7c` (ALLOW files), then `458887c618`, then fix round `fd846cdf49` (test only).
  - STOP, lead-verified: the brief's hard fact was wrong. Fork mode unset answers **on** (`forkmode.Enabled`,
    `forkmode.go:41-45`). So D1's `forkprofile.Of` ran in the existing `TestDirtyWikiStoredSourceTextReachesMAPRequest`,
    whose SQLite has no `fork_dataset_profile` table.
  - Fix: one `AutoMigrate` entry (`458887c618`). The lead added that test file to the gate's ALLOW (dated comment).
  - Co-author trailer: Sonnet 5.5, kept, as in X-SW.
- **Lead verify**:
  - gate rerun on `458887c618`: `go` 16 files, `unit` 6 keys, `qdrant`, `mutants` 34/34;
  - `ingestion/service` unit (imports `task`) ok;
  - production diff read;
  - build `40e04a03…`, LLD 20.1.8, help ok for api/ingestor/admin/migrate.
  - After the fix round: `go`, `unit tk` (28 cells), mutants 37/37.
- **Astra diff review r1** (`audits/rc650_x6_diff_review_astra_r1.md`, the binding step 3.2 question): the compare
  closes (a), including X5's partial puts. Every MAP writer a fork document reaches holds the run lease. SHIP WITH
  CHANGES.
  - F2, three compare cells: folded as X6P11f/g/h with mutants `tk-map-compare-skip-empty-base`,
    `-absent-matches` and `-first-only`. All three are killed, and each was RED alone before it was kept. No round 2:
    the change is test-only and mutant-proven.
  - F1, a failed X5 attempt leaves an overwritten MAP state: registered as **RC-737** (A provisional, X5 only,
    pre-existing).
- **Deploy** (`rc650x6-evidence/lead/window.sh`, `window.txt`):
  - preflight: 0 active ingestion, 0 running task rows, 0 dirty rows;
  - dump `ragflow_go.pre-rc650x6-20261214T033229Z.sql.gz`;
  - ff `225b9d286a..fd846cdf49`; the commits after the built one touch `_test.go` only;
  - api, ingestor and admin run `40e04a03` with RestartCount 0. No `--migrate`.
- **Smoke** (`lead/smoke/x6_smoke.sh`, `result.txt`, no paid LLM):
  - fixture: throwaway fork dataset `887ed732…`, bound to group `e0eb5af1…` (rc649acc-wiki, `llm_id` = the chat
    stub). The document `ad5027e3…` is a Kestrel text PDF (`mkpdf.py`), 4 chunks, with 8 X5 compile rows;
  - switch-off of chunk `4e71fda6…` returned HTTP 200, and the dirty row went pending → running → cleared;
  - the compile ran over 3 chunks and wrote 8 rows; 0 rows still cite the chunk;
  - `doc_completed ["wiki"]` was published, claimed and acked;
  - 0 panic/traceback/drift, 0 error lines, and the stub had 0 misses;
  - retrieval smoke: Psychology, music and TCM each HTTP 200 with 30 chunks.
- **RC-736 reach**: the dataset table's document click opens the chunk page with no fork gate, so every fork
  document's chunk page returns a 500 when it loads. B stands.
- **Next**: RC-736 (rank first: a plain user click), then RC-737 (X5), RC-732/734, X10, the X8 follow-up. Merged
  worktrees can be removed (14g list + `-rc650x6`).

## 2026-12-14 (14g): X6 brief and gate ready (Terra r1 folded); implementer not launched

- **Brief** `audits/rc650_x6_implementer_brief.md` and **gate** `scripted_steps_20261212/x6_gate.sh`, base `3fe6c9f38e`.
  Decisions D1-D9 settle what the specs left open against the code:
  - the binding reader is `forkprofile.ReadCompileBinding`; `forkCompilerParams` does not exist. It does no wiki-kind
    filtering, so the filter is extracted as `wikiTemplateIDs`. The fork choice reads `forkprofile.Of` on its own;
  - a compile seam `dirtyWikiCompile`;
  - the base-hash carrier is `WikiMapActiveState.BaseSHA256` → `base_sha256` on the wire, pinned at the wiki
    pipeline, the encode and the decode;
  - RC-735 under `!ee`: only the stats branch can be pinned. The version branch and "0 vs `historyVersion`" are named
    unpinned clauses.
- The lead's base dry run (`CHECK_NAMES=0`): `go`, `unit` (tk kw kc kd ch en) and `qdrant` exit 0. The two qdrant
  skips predate X6.
- **Terra brief r1** `audits/rc650_x6_brief_review_terra_r1.md` said SHIP WITH CHANGES. F1-F8 were lead-checked and
  folded (`86596164ce`). F4, that the gate judges log text, is accepted.
- **Worktree** `/home/jo/rf/ragflow_go-rc650x6`, branch `rc650/x6` at `3fe6c9f38e`, CodeGraph-indexed.
- **Next**: launch one Sonnet implementer on the brief. Then the lead verifies the gate, and the diff review gets the
  binding narrow question (strong reviewer, concurrency, step 3.2). The deploy smoke uses the lab chat stub.

## 2026-12-14 (14f): X-SW (RC-731 + RC-733) merged and deployed

- **Implementer** (Sonnet): commit `3d88a3bb8f` on `rc731/xsw`. It ran the fixed command list with no fix cycles:
  every cell that should be RED on base was RED, and S3-S8 plus V3b were GREEN as expected. Brief challenges: none
  blocking. The commit's co-author trailer names Sonnet 5.5, the model that wrote the code, not the brief's Opus
  line; it was kept.
- **Lead verify**:
  - the lead reran `xsw_gate.sh unit` (5 keys green), `go` (13 files) and `mutants` (35/35 killed by every listed
    cell);
  - the lead read the production diff;
  - `chunkShape` has three values, so the rewritten `selectors > 1` guard equals "delete or availability with a
    doc_id": search is not widened.
- **Diff review**: Terra r1 (`audits/rc731_xsw_diff_review_terra_r1.md`, gpt-6.1-terra high) says SHIP. F1 (no
  `document_id` fallback) and F2 (Python-falsy `compile_kwd`) are Low and unreachable today: the lead checked that
  the `document_id` hits in Go are response maps only. Both are recorded as accepted gaps in the register.
- **Merge**: fast-forward of `spike/go-qdrant-rc1` to `3d88a3bb8f`.
- **Deploy**:
  - binary `9275ecf0…` (`build-wp17/bin-rc731xsw`, LLD 20.1.8, help ok for api/ingestor/admin);
  - preflight: 0 active `ingestion_task`; open `task` rows are the 31 + 3 by-design ones;
  - backup `backups/ragflow_server.pre-rc731xsw-20261214T022631Z`;
  - no `--migrate` (no schema or template change);
  - api, ingestor and admin run the new hash with RestartCount 0.
- **Smoke**:
  - `repro_switch.sh` → HTTP 200 (`rc731-evidence/post_fix/`);
  - the vision 0→1 smoke (`vision_switch_smoke.sh`, `post_fix_vision_r2/smoke.txt`): the region points, the text
    row and `/retrieval` agree after each step. Retrieval is judged by the hits naming the chunk in
    `source_chunk_ids_kwd`, since region hits can carry another id. The first run (`post_fix_vision/`) checked the hit
    id only and could not tell the text path from the vision path; the advisor caught that, and the run was redone;
  - path isolation by direct payload flips, restored afterwards:
    - regions at 0 alone remove the vision hit;
    - the text row at 0 alone leaves a region hit (the pre-fix RC-733 effect);
  - retrieval on music, Psychology and TCM: code 0, 5 hits each (music hits are image-only vision regions);
  - log scan: no drift, traceback or panic. The one API 500 is the smoke's own chunk-list GET on a fork document.
    It is a new defect, registered as **RC-736** (B, provisional): `ChunkService.List` sends an ordered or matched
    search, which the bounded engine refuses. L30 covers only retrieval paths.
- **Next**: brief X6 (page revision 3, `249ee0caf0`). The binding narrow question of its diff review is step 3.2, the
  MAP base compare (strong reviewer, concurrency).

## 2026-12-14 (14e): X6 page revision 3 (MAP base compare replaces the X5 bump); X-SW design revision 3 and brief

- **X6 page revision 3** (`249ee0caf0`): all seven Neon r2 findings lead-verified true and folded. R2-1: revision 2's
  X5 bump is replaced by a compare on the MAP active state W's compile read. The compile reports the sha256 of the
  payload it read per key, and W re-reads that key under L. This covers X5's partial puts and needs no X5 change.
  Round cap reached: step 3.2 is new and unreviewed, so it is the **binding narrow question of X6's diff review**.
  Other folds: the lease is seamed (`holdDirtyRunLease`) and P6.7e is inverted; the loader is
  `loadForkSourceChunks`; RC-735's mark keeps `historyVersion` on the happy path and marks with 0 on the error paths;
  the embedding model is in S; pins P6.11a-c and P6.14-P6.18; residuals R8-R10.
- **X-SW**: `is` base dry run green. Neon r2 `audits/rc731_switch_fix_design_review_neon_r2.md` says DO NOT SHIP; all
  seven findings were verified and folded in design revision 3 and the gate (`674c72ec16`):
  - the gate's KEEP could never pass, since `revertChunkSwitches(…applied)` occurs twice;
  - ALLOW was missing `docengine_test.go`, `chunk_test.go`, `chunk_permissions_test.go` and the single golden;
  - `ch-mirror-reverts` was a no-op under `!ee` (`applied` is always empty there);
  - W3e did not separate a `GetChunk` error from `not found`;
  - seven mutants were added (35 in total).

  Brief `audits/rc731_xsw_implementer_brief.md`. Terra brief r1 (`audits/rc731_xsw_brief_review_terra_r1.md`) said
  SHIP WITH CHANGES; all findings were verified and folded:
  - V3b joins the cells expected GREEN on base;
  - W1 calls the revert helper directly, since `!ee` never reverts;
  - the gate refuses untracked files under `internal/` before mutants;
  - the interface inventory and the mutant setup conditions are corrected.

  **Brief ready; implementer not launched yet.**

- **Order**: RC-731 is fixed first as its own unit **X-SW**, because X6's P6.1/P6.2 need a working fork switch. The
  X6 page fold runs while X-SW is built.
- **RC-731 reproduced**: a no-op switch on the music fork dataset answers HTTP 500 `chunk update [available_int id]`
  (`/home/jo/rf/ragflow-go-lab/build-wp17/rc731-evidence/pre_fix/`). Design `audits/rc731_switch_fix_design.md`:
  - C1: the bounded engine accepts the switch and revert shapes for availability only. The `doc_id` scope is kept.
    The caller and the upstream store are unchanged.
  - C2: a per-chunk vision mirror.
  - Terra r1 design review is running.
- **RC-733** (B provisional, rides X-SW): the Go switch never mirrors availability onto vision region points (prod
  invariant 12). A disabled chunk would keep answering through vision retrieval once RC-731 is fixed.
- **RC-732 compile path: not fenced** (lead-verified). The compile lock's `knowledge_compile_docs` row is untouched by
  the dataset delete, and `WithDatasetLock` uses `FirstOrCreate`. **RC-734** (C provisional): a dataset delete leaves
  that row behind, and the lock re-creates it.
- **X-SW design r2** (`8b224b50d0`): Terra r1 `audits/rc731_switch_fix_design_review_terra_r1.md` said DO NOT SHIP
  (F1 blocker: no per-chunk write check, so the mirror could flip a foreign document's regions). All findings were
  folded:
  - C0 ports prod's invariant-228 refusal before the first write;
  - pins W3a-e, W4 (retry), S10 and V3b, and a shared maps golden.

  Gate `scripted_steps_20261212/xsw_gate.sh`: the base dry run is green for qd, en, fr and ch (`is` was added
  later and has not been dry-run yet). Worktree `/home/jo/rf/ragflow_go-rc731xsw` (`rc731/xsw`, indexed).
- **X6 page revision 2** (`f79ddc2fee`, Sol r1 folded). Neon r2 `audits/rc650_x6_fence_review_neon_r2.md` says DO NOT
  SHIP: R2-1 blocker (the step 6 bump: a failure mode and a DB-handle mismatch), R2-2 to R2-5 major, R2-6 and R2-7
  minor. Not yet lead-verified. This was the second and last review round.
- **RC-735** (B, rides X6): chunk remove skips the dirty mark when stats or version errors after the delete landed.

## 2026-12-14 (14c): RC-650 X8 verified, merged and deployed; RC-732

- **X8 merged** (`3a042e02d0`, no-ff of `rc650/x8` at `cd4c61f1fa` = `0ccb79cd7f` + spike docs). Lead gate rerun on
  `0ccb79cd7f`: `go`, `unit` (dd/sv/en), `it` (di/vi) all `ok`, every X8 cell PASS; 14/14 mutants killed; Terra r1
  `audits/rc650_x8_review_terra_r1.md`: SHIP, 0 findings.
- **Deployed** binary `097cf47c…` (LLD 20.1.8, four help modes rc 0), no migration, 0 restarts. Deploy smoke PASS: a
  throwaway fork dataset's `chunks_` collection is gone after `DELETE /datasets`. Retrieval smoke 200 × 30 on
  Psychology, music and TCM; log scan clean. Record: `audits/rc650_x8_deploy_20261214/README.md`.
- **RC-732** (C provisional): a create admitted before a delete commits can orphan a `chunks_` collection after the
  post-commit drop (Terra brief r1 F5; chunk-add/insert path by code read, compile path SUSPECTED). One pre-X8 orphan
  collection (`…_d1dedb1d…`, the X3 PDF smoke dataset) is on qdrant-go, left in place.
- Trial record: X8 entry in `scripted_steps_20261212/trial_record.md`.

## 2026-12-14 (14b): X8 briefed and implementing; X6 fence designed and reviewed; X10 mapped; RC-731

- **X8**: brief `audits/rc650_x8_implementer_brief.md` and gate `scripted_steps_20261212/x8_gate.sh` (lead dry run
  on base exit 0, every tier). Terra r1 brief review `audits/rc650_x8_brief_review_terra_r1.md`: DO NOT SHIP as
  written (F1: obsolete fork "no drop" pin; F2: an added view call breaks the user-delete drop counts), F1-F10 folded
  (X7's `sameEngine` rule, cells X8P84e and X8P88s, runner exit check in the gate). Sonnet implementer launched in
  `/home/jo/rf/ragflow_go-rc650x8` (`rc650/x8`).
- **X6 fence** (§2.14 #11, 13v item 5): `audits/rc650_x6_fence_design.md`, option C (W takes the run lease only
  around its write and re-checks a source digest under it; not A, run bump, and not B, lease through the compile).
  Sol r1 `audits/rc650_x6_fence_review_sol_r1.md`: C holds; DO NOT SHIP the page until F1 (unbound/disabled branches
  never load sources → endless re-pend), F3 (status toggle, `DELETE /chunk-store` and chunk remove change the
  selection with no L and no bump before the change), F4 (digest misses the prior MAP state and the binding), F10
  (surviving mutants) and F11 (citations) are folded.
- **RC-731** (B provisional): a fork chunk switch is refused by the bounded engine before it marks dirty, so X6 has
  no switch trigger on the lab (Sol r1 F2, lead-verified).
- **X10**: `audits/rc650_x10_pin_map.md`: every cell maps to an existing pin (RC-649 T11/T12/T14/T21, X7 P71, X5 P55
  and P59, all lead-read) except P10.5 (publish failure after DONE logged, not retried): one new unit pin.
- `.txt` on a fork dataset: a named allow-list refusal (`canonical_plan.py:398-403`, Go relays "not yet ported"),
  known since D16; parity backlog, no register entry (`audits/rc650_txt_refusal_lookup_20261214.md`).

## 2026-12-14 (13zh): RC-650 X3 merged; spike-tip binary deployed with it

- **X3 merged** (`e3b93efbee`, no-ff of `rc650/x3` at `ecadd49b06` = `9f6c2f99fc` + spike). Deployed in one window
  with the spike-tip binary `d05c623c…` (LLD 20.1.8), because the live binary was RC-710's (`08827df0`) and the design
  forbids X3 before X5 (`rc650_fix_design_20261213.md:293-294`). Every RC-650 Go unit is now live. No migration.
- Before: offline boundary checks ok; lab-runtime suite 47/48 OK (`test_q1e_window`: no docker in the container,
  documented); X7's recorded gaps closed (integration tier of all caller packages: every caller test PASS; help of the
  four modes rc 0).
- After: in-container binary and sidecar md5s match; 0 restarts; deploy-time `wikiMapVectorSizeResolver` check PASS
  (bound fork PDF admitted, COMPLETED, compile reached the stub past the size step); retrieval smoke Psychology/music/TCM
  200 with 30 chunks; log scan clean. Record: `audits/rc650_x3_deploy_20261214/README.md`.
- Observation: `.txt` on a fork dataset is refused at admission (`parser:naive/DeepDOC`), bound or not.

## 2026-12-13 (13zb): RC-650 X5 merged; RC-724

- **X5 merged** (`ffe6751380`; `rc650/x5` A `343196d25f` shared helpers + RC-718 wiki mode overlay, B `a308b0a8f8`
  compile after the fork run with attempt slot, record, fence and K11 stale delete, C `99d45108bd` F4 keep a DONE
  attempt's rows + r1 pins, D `7fa19cc347` test-only r2 pins). Implemented by a Sonnet implementer on
  `audits/rc650_x5_implementer_brief.md` and `audits/rc650_x5_cell_table.md`.
- Reviews: r1 `audits/rc650_x5_diff_review_r1.md` (gpt-6-astra, ACCEPT-WITH-EDITS; F4 MAJOR regression from B, a panic
  after DONE let the recover's discard delete the DONE document's rows, lead-verified, folded in C with F1-F3 pins).
  r2 `audits/rc650_x5_diff_review_neon_r2.md` (Neon, SHIP, 3 pin gaps; the lead showed the 3 named mutants survive C).
  Round cap reached; operator chose a test-only fix round with the gate as acceptance (`audits/rc650_x5_fix_r2_brief.md`).
  13z's "lease loss cannot be driven in a test" was wrong: D drives it with `synctest`.
- **Lead-observed at D / the merge** (merged tree `8456900b` has the same code as D; the spike had no code change since
  base `3c53e14a40`): `x5_gate.sh go` ok (10 files); `unit` tk sv kc en whole packages ok, every listed pin PASS;
  `qdrant` tq whole package ok on qdrant-go, X5P52 X5P53 PASS, 2 pre-existing SKIPs. Mutants 39/39 KILLED: the
  implementer's run at D, its `$EV/mutants.tsv` lead-read in 13za (not rerun by the lead).
- **Integration reach beyond the gate** (lead, at the merge's code): `internal/ingestion/service` whole package at the
  integration tag ok (embedded NATS enrichment and dispatcher tests PASS); `internal/engine` whole package at the
  integration tag on qdrant-go ok (`TestRC650X1BP16` PASS). The importers of `ingestion/service`
  (`ingestion/ingestor`, `server/api`) have no integration tests. Both runs also pulled in `internal/deepdoc/native`,
  red on 13 tests: each failure reads `open testdata/<name>.png: no such file or directory`, and the two concurrency
  tests' nil-pointer panic comes from an ignored `Decode` error on the same missing files (`native_integration_test.go:585-588`).
  This is environmental (golden PNGs not mounted); X5 does not touch the package. Evidence `build-wp17/rc650x5-evidence/`
  (`integ_sv.log`, `integ_en.log`).
- **Spike binary** at `ffe6751380`: `wp17run.sh build --go` exit 0, `build-wp17/bin-rc650x5/ragflow_server` (sha256
  `2210e284…0ee792`), Ubuntu LLD 20.1.8; `--api`, `--ingestor`, `--admin`, `--migrate` with `--help` rc 0. Not deployed.
- **RC-724** (register, pre-existing, found by D's R2-1 pin): a panic after a lost run lease settles the task FAILED.
- Rebase L113. Next: X7, then X3 (its DONE list carries the deploy-time `wikiMapVectorSizeResolver` check); X2b in
  parallel.

## 2026-12-13 (13v): Terra's added X5 writers lead-verified; RC-722, RC-723

- Lead verification of Terra r1's R-7, R-8, R-9, C-1, C-2 and C-3, of its could-not-settle answers 1-3 and 5, and of
  the dirty-revision bump sites: lead note 13v and rows 27-32 in `audits/rc650_x5_concurrent_writers_20261213.md`
  (stale cells of rows 3, 7, 13, 16, 17, 21 and 24 corrected). R-7, R-8, R-9 pagerank, C-2 and C-3 hold; the R-9
  converge writes collection config only. Ruling to confirm at the X5 table: none touches the staged compile event,
  so none is an X5 fix row. R-8 triggers the run's user-cancel path, which X5 already covers.
- **RC-723 (C, provisional):** C-3. The run's prior-output purge deletes the user's metadata record; prod's executor
  never deletes metadata.
- **RC-722 (C, provisional):** C-1's structure-graph delete deletes nothing. It filters on `compiled_graph_kwd`,
  which no writer sets, and ignores the web's `template_id`.
- **X6 item 5, premise re-derived:** the dirty revision is bumped by clear and delete (both leased) and by
  RemoveChunks (no lease), never by the run. X6 must fence the worker against the run itself: either the run bumps
  the revision at its source commit (lead's lean) or the worker defers while a task is active.

## 2026-12-13 (13s): X9 merged; X5 pre-reads 1, 2, 6, 7; RC-718

- **X9 merged** (`93f43a937b`; `rc650/x9` `114c90ae23`). Implementer (Sonnet) green at gate steps 7, 8, 9, 12 on its
  first mutant run. Lead rerun at `fd3d2ee7b4`: `go`, `unit` (nl ar at en nv), `qdrant` (da nl aq ws) whole packages
  ok, 18/18 mutants killed by every listed cell; P14 gone, `da` fully green. Terra diff r1 SHIP
  (`audits/rc650_x9_review_terra_r1.md`): F1 Low (pins bound only fork-last) folded by a `{fork, plain}` binding,
  proven by a last-id-only guard mutant failing X9P97a and X9P97c; Codex's Medium on X9P93w rejected (the view
  refuses `QueryPages`, so `err == nil` separates router from view). Lead reran `go` and `unit ar` after the amend.
  Rebase L112. Cell-table notes added after merge (P93w control, `TestMain`).
- **X5 pre-reads** (`audits/rc650_x5x6_preread_20261213.md`): item 1 closed, ruling (a); the mode check failed and
  is **RC-718** (B, rides X5: Go reads `plan`/`no_plan`, never the UI's and prod's `config.mode`). Item 2 closed
  (model fallback prod vs Go). Item 6: clear-site enumeration `audits/rc650_x5_clear_sites_20261213.md` (explorer,
  lead-checked), review pending. Item 7: alteration eligibility unblocked, follow-up unit X2b after X9.

## 2026-12-13 (13r): X9 planned and brief-reviewed; P14 red since X1a; X5 pre-reads

- **P14 red on spike since the X1a merge** `7b7b8f712d`: `TestRC644P14ForkProfileDatasetRefusedByName` expects the
  bounded refusal; with the structure route on the compile-store view a never-compiled fork dataset answers empty (the
  intended X9 behaviour, P9.2). A stale pin, not a defect; missed because the X1 gates ran named pins only. Lead
  whole-package run of `kc tk nl en da` at `968aa94193` (integration tag, qdrant-go): one other red,
  `TestDatasetNav_AvailableIntZero_Isolation`, which needs Elasticsearch (environmental). Evidence
  `build-wp17/rc650x9-evidence/full/`. From X9 on, gates run whole packages.
- **X9 cell table** `audits/rc650_x9_cell_table.md` (binding; corrects the design's X9 page in five places, K1-K5),
  brief `audits/rc650_x9_implementer_brief.md`, gate `scripted_steps_20261212/x9_gate.sh` (whole packages, named ES
  skips), anchors 32/32. Production changes C1-C6: `ErrForkNavigation` guard in `NavService.Search` and
  `SummariesByDocIDs`, at the `navigate_structure` and `navigate_tree` entries; `structureSourceOrder` reads a fork
  dataset's source order by `GetChunk` on the router; one TSV row. Terra brief r1 SHIP WITH FIXES, F1-F10 verified and
  folded (`audits/rc650_x9_brief_review_terra_r1.md`). Worktree `/home/jo/rf/ragflow_go-rc650x9` (`rc650/x9` at
  `968aa94193`). Implementer not yet launched.
- **X5/X6 pre-reads** `audits/rc650_x5x6_preread_20261213.md`: `writer.go:498` rows carry `doc_id: kb` (closed); prod
  runs wiki as a dataset-level task, not in the per-document compile (template-kind ruling open, lead leaning: upstream
  Go's per-document Compiler with wiki MAP state).

## 2026-12-13 (13q): spike binary observed; X1b merged; RC-717

- **X1b merged** (`cd5946406e`; `rc650/x1b` `755de43abb` RC-717 fix, `c3161c0704` pins, `73e9aa228c` Terra r1 F1).
  Lead rerun: 15 pins PASS on qdrant-go in five packages, 14/14 mutants killed by every listed cell; RC-717 line
  removed or a wrong `doc_id` makes A54c fail. Terra diff r1 SHIP WITH FIXES (F1 folded, F2 NIT recorded). Rebase L110
  (X1b pins), L111 (RC-717). Handover `audits/handover_20261213q_lab_rc650_x1b.md`.

- **Spike binary** at `c5ce6f8265` (production code = X1a merge `7b7b8f712d`): `wp17run.sh build --go` exit 0,
  copied to `build-wp17/bin-rc650x1a/ragflow_server` (sha256 `29f6c545…b241b`). Linker Ubuntu LLD 20.1.8. `--api`,
  `--ingestor`, `--admin`, `--migrate` with `--help` print the usage (rc 0). Not deployed.
- **X1b cell table** `audits/rc650_x1b_cell_table.md`: fifteen cells (A54 split in three, P1.6 added) over five package
  runs, a decoy row with the same id in the tenant collection per cell, and a kill rule by pin name. Brief and gate
  follow; one Terra r1 pass on the table, brief and gate before the implementer starts.
- **Terra r1** (`audits/rc650_x1b_brief_review_terra_r1.md`): SHIP WITH FIXES, folded and lead-verified. F1 (A54b
  plants no nav_doc row, so `:1256` is the first delete), F6/F7 (A37 version context and row type; A25 page fields),
  F4 (P16 mutant answers `ErrUnsupported`), gate F2 (any SKIP line fails), F3 (`qd_init` before any patch, the trap
  exits), F5 (scope over every non-docs file). Gate dry run re-run: five packages ok.
- **RC-717** (registered, class A): pin A54c found that `maybeSplitCluster` inserts the split clusters without
  `doc_id`, which the Qdrant and ES stores skip silently. Prod builds them with `doc_id = kb_id`. Lead fix on
  `rc650/x1b` `755de43abb` (one line); `qdrant nl` 3/3 PASS and the nlp unit tier ok on it. The next free number is
  **RC-718**.

## 2026-12-13 (13p): RC-650 X1a merged; X3 review closed

- **X1a merged** (`7b7b8f712d`, branch `rc650/x1` `d865945b64` + `96ee7514a3`).
  - What it adds: `engine.CompileStore` (`internal/engine/compile_store.go`) and the four injections (E2
    `ingestion_service.go`, E5 inside `InitKnowledgeCompilerDeps` with `kcWiringDeps.SourceEngine`, E8 `datasetnav.go`,
    E11 `compileEngine()` and `graphRowSearch(ctx, docEngine, …)` with `structureSourceOrder` on the router until X9).
  - The site inventory pin P2 reads `internal/engine/testdata/compile_sites.tsv`, 163 rows, generated by the lead
    from the reviewed inventory r2 plus the X4 row `readForkSourcePages` and the X1a delta.
  - Evidence: gate go green on six packages, 22/22 mutants killed (`build-wp17/rc650x1-evidence/`). Reviews: the brief
    `audits/rc650_x1a_brief_review_terra_r1.md` and the diff `audits/rc650_x1a_review_terra_r1.md`, both SHIP WITH
    FIXES and folded. Rebase entry L110.
  - Behaviour change: nav and wiki-graph keyword searches are refused for fork datasets too.
  - The binary build and `--help` on spike: observed in 13q.
- **Binding on X1b:** the E5 handle swap (mutant `e5-swap`, cell B4). P2's discard rule does not see `v := CompileStore(de); _ = v`, `defer` or a tuple assignment: a known limit.
- **X3 fix r1** `9f6c2f99fc` (Terra r1 F1-F3): 4/4 mutants killed, gates green. Review closed. X3 merges with or after
  X5, after the full lab-runtime sidecar suite.
- Handover: `audits/handover_20261213p_lab_rc650_x1a.md`.

## 2026-12-13 (13o): RC-650 X1 inventory, X2 and X4 built, X3 running

- **Re-anchor:** production code unchanged since the design's `6fee37f7a8` (the delta to `9190d45342` is docs only).
  Briefs, gates and anchors under `audits/rc650_x{1_inventory,2,3,4}_*brief.md` and
  `audits/scripted_steps_20261212/{x2,x3,x4}_gate.sh`, `rc650x{2,4}_anchors.txt`. Each gate was dry-run on base.
- **Lead reads that correct the design** (prod's vendored code):
  - X4: a missing sort key sorts last, not as zero. A list compares as a tuple. A row is available when `available_int`
    is missing or ≥ 1. `must_not exists` also excludes `""`.
  - X2: prod resolves a missing, foreign or invalid group to nothing. Go's `ResolveGroupTemplateIDs` errors there, so
    X2 does not use it.
  - The cross-boundary golden for the group-id predicate already exists (design P2.2/P3.2), so X2 and X3 are decoupled.
  - **For X5/X6:** prod's per-document compile (`load_active_templates`, `knowlege_compile/runner.py:140`) skips the
    `wiki` and `artifacts` kinds. The X5 and X6 briefs must decide which kinds Go compiles for a fork document.
- **Moved out of X2:** the `knowledge_compiler_wiring.go:214` read moves to X6. The `datasetartifact/service.go:1518`
  alteration eligibility (with P2.4) moves to a follow-up after X1 merges, because X1 edits the same file.
- **X4** `69c3784fe3` on `rc650/x4` (Sonnet; 21 tool calls, about 6.5 min, 76k tokens): 4 unit pins (about 37 cells)
  and 1 qdrant-go pin. 13/13 mutants killed after one fix cycle: `tk-unstable` first survived because `sort.Slice` is
  stable up to 12 rows. Terra review pending (`scratchpad x4_review_terra.md`).
- **X2** `fbdd105a27` on `rc650/x2` (Sonnet; 32 tool calls, about 5 min, 111k tokens): P1, P3 (7 writers × 5 shapes),
  P5 (MySQL) and P6. 14/14 mutants killed. Step-3 reads: no migration writes the key; the frontend sends a scalar at the
  top level. Terra review pending.
- **X1 inventory** `audits/rc650_x1_site_inventory_20261213.md` (Sonnet; 156 rows, 13 challenges). Lead rulings R1-R10
  are in its §7. An amendment pass applies them to a scratchpad r2; the review (Terra) comes after it, and the X1 code
  brief after the review.
- **Merged to spike (13o, lead):**
  - **X2:** `6ad270e0fd`, branch head `98b521761a`. Terra r1: SHIP WITH FIXES, one MINOR test cell (the per-key
    `llm_id` fallback) and 2 NITs folded; 15/15 mutants killed.
  - **X4:** `a50942c692`, branch head `88fd546b44`. Terra r1: SHIP WITH FIXES, F1-F5 folded; 17/17 mutants killed.
    The F2 restart on a Total change was lead-read.
  - Both gates were re-run green on spike after the merges.
  - **Residual for X6:** a balanced delete-and-insert of the same `doc_id` between two pages keeps the Total, so a row can
    still be skipped. This binds the X6 brief's lease decision (§2.14 #11).
- **X1 inventory r2** (`11253e4a17`): 163 rows, 0 unsure, new class `unreachable-on-fork`, and `purge.go` in scope.
  Terra r1 (Codex SHIP, plus one MINOR from the reviewing agent's own check, folded). The reviewer's go/ast scan matched all
  163 keys and lines; the scanner is kept as `audits/rc650_x1_astscan/main.go`. **The X1 code brief is next.**
- **X3** brief written. Host and lab gates are green on base; the implementer is running in `/home/jo/rf/ragflow_go-rc650x3`.
  **It merges only together with or after X5** (merging is a deploy of the live-mounted sidecar).

## 2026-12-13: RC-650 design reviewed (Terra r1, Neon r2) and folded; review closed; implementer briefs next

- **Terra r1** (`audits/rc650_design_review_terra_r1.md`, codex gpt-6.1-terra): APPROVE WITH CHANGES, 3 MAJOR in X5, all
  lead-verified. F1: `COMPILE-FAILED` failed the parse, and a FAILED fork document is a purge candidate, so its indexed
  output would be deleted. F2: discard on a cancelled context. F3: the panic settlement is a missed clear site.
  - Lead decision: X5 follows prod. A compile error does not fail the run; the attempt is discarded and the run settles
    DONE. Lead reads closed §2.14 #6 and #9: the lease is held until `handleAndExecute` returns (`:666`, `:676`), and
    there is no task-wide deadline (`:592`).
  - Fold `c36a15509b`; RC-715 and RC-716 registered (C).
- **Neon r2** on the fold (`audits/rc650_design_review_neon_r2.md`, agy gemini-4-neon-high, 13 min, tree unchanged):
  APPROVE WITH CHANGES, 4 MAJOR and 1 MINOR. The load-bearing lines were lead-read. Folded:
  - a fenced, detached discard helper that also removes `wiki_map_active` rows;
  - the `completeTask` error becomes a redelivery site;
  - the DONE-gate discard moves after its `LeaseLost` return;
  - the propagated error wraps `ctx.Err()`;
  - steps 1 and 2 delete nothing, with two lost-lease residuals named;
  - X2, X4 and X10 aligned;
  - §2.14 #11, the X6 fence open on the X6 brief.
- **Review closed** (cap 2). The remaining risk is in §2.14 #12: named residuals, none a regression.
- **Next:** implementer briefs in §1.2 order. X1-X4 go first, in parallel (Sonnet where good enough), each in its own
  worktree `/home/jo/rf/ragflow_go-<topic>` with `codegraph init`.

## 2026-12-13: RC-650 shape X design written (Fable), Part 1 lead-approved; review next

- **Census (lab, read-only):** 27 fork datasets, 116 documents. Rows with `compilation_template_group_id`:
  `fork_document_config` 0, fork profile 0, document and kb `parser_config` in fork datasets 0. Compile scheduling and
  backlog rows for fork datasets: 0. `wiki_document_dirty`: 0. No backfill unit is needed.
- **Unit 0:** `audits/rc650_engine_site_table_20261213.md` (Sonnet; `0ce6850b08`). Lead check: a grep sweep for
  method values found 2 (`consumer.go:630` covered; pipeline executor `InsertFunc`, n/a per design); C19 and A3
  spot-checked. Serena was not run.
- **Design:** `audits/rc650_fix_design_20261213.md` (`e6bf494da9`).
  - Selector: one engine view, `engine.CompileStore`, injected at E2, E5 (two handles), E8 and E11.
  - Units: X1-X10, R713, R714. N4 and F39 are reported, not folded.
  - Lead answers to Part 1 §1.4: the agent nav tools get a named fork refusal; no attempt cap for RC-713; the
    EMPTY-BATCH-FAILS cell is traced (no insert is reached); X3 keeps the sidecar from running its own compile.
  - Lead spot-checks of Part 2: X3 (index mode never reaches the fork's post-chunking compile,
    `canonical_index.py:926-975`) and the rename refusal (`document_dataset_update.go:1050`) hold.
- **Open for review:** `COMPILE-FAILED` fails the parse (upstream behaviour; prod returns silently); the
  `DiscardForkCompile` remover; §2.14 items. Next: Terra r1, then Neon r2.

## 2026-12-13: next unit RC-650 (shape X); enumeration delta reviewed (Terra r1 APPROVE WITH CHANGES, folded)

- **Choice:** the register sweep (explorer) found RC-650 to be the only open A-class lab item; RC-649 is FIXED
  except U7. Order RC-644 → RC-649 → RC-650 holds. RC-649 U7 (OQ11) does not block RC-650: review U7's prerequisite
  (stale-delete ordering) is RC-649 U1-U6, already landed (register c671e7a7af).
- **Delta:** `audits/rc650_enumeration_delta_20261213.md` (Opus auditor; 51 facts re-checked at HEAD, N1-N5) plus the
  §7 fold of `audits/rc650_delta_review_terra_r1.md` (D1 MAJOR: the fork PATCH reset has no compiled-row pass or
  retraction; D2-D6 minor/nit). This was the enumeration's second review round, the last.
- **Lead checks:** lab `wiki_document_dirty` has 0 rows; N1's path, D1 and D6's SQL-only rename were read on HEAD.
- **Register:** RC-713 (N1, dirty-wiki loop on fork documents) and RC-714 (N2, regression from `9c04d6159f`), both
  B riding RC-650. RC-649 state line; RC-410 triage A moved to DONE.
- **Remaining:** the shape X design (Fable), folding delta §5, U1-U11 and D1-D6; then its review, then the
  implementer. The enterprise `engineReader.db` check stays open (no local enterprise checkout). RC-97 and RC-331
  have no lab class (triage).

## 2026-12-13: RC-710 merged and deployed; A6 S-1 re-run PASS (RC-649 A1-A8 all pass)

- **Merge:** `rc710/fix` (`0ce94ca077` diag matrix, `4922fafa18` diag cells, `03efb6dfd8` fix) merged into the spike
  as `66f6fa23e4` (no-ff, knowledge_compile only).
- **Lab deploy:** built with `wp17run.sh`, binary `08827df0…` (LLD 20.1.8). Copy in `build-wp17/bin-rc710`.
  - Help printed for `--api`, `--ingestor`, `--admin` and `--migrate`.
  - Preflight: 0 active `ingestion_task` rows; 0 enrichment rows (3 idle `visual_graph_due`).
  - DB dump `ragflow_go.pre-rc710-20261213T115217Z.sql.gz`. Previous binary kept as
    `backups/ragflow_server.pre-rc710-20261213T115228Z` (`98d8478a…`).
  - `.new` plus rename, then the api/ingestor/admin recreate: all three containers on `08827df0`, 0 restarts.
    There is no template or migration change.
  - Smoke: Psychology, music and TCM each HTTP 200 with 30 chunks (`res/rc710/deploy/smoke_retrieval.txt`). Log
    scan: 0 drift, traceback, panic or error-level lines.
- **A6 S-1 re-run (`a6_s1.sh`, a6.sh steps 0-2 plus the scan):** PASS.
  - References were re-taken with d5 in W. S-0 matches `D_REF` and S-1 matches `E_REF` (key_diff 0, content_diff 0).
  - In S-1 a disable was published inside the first enable batch, the failing run's timing shape. This is one timing
    sample; the 13 pins are the deterministic proof.
  - Stub 12/12 hits. Scan clean.
- **A6 steps 3-5 on the same binary (`a6_ov.sh`, a6.sh without step 2):** PASS.
  - Overlap rounds 1-4 match `D_REF`, and ov_restore matches `E_REF`.
  - A6b passes both cells (4.1 `E_REF`, 4.2 `D_REF`), and the 4.3 restore matches.
  - Stub 36/36 hits. Scan clean.
- Every A6 cell has now run on `08827df0`. README row "A6 (re-run, RC-710 fix)". RC-710 is registered FIXED.
- **Void attempt:** a typo in the stub `begin` line meant the first attempt ran without a stub run. It was stopped
  after `D_REF`.
  - The fixture was healed under its own stub run: W completed, d2 re-enabled.
  - Output kept in `res/a6_rc710_aborted1/`.
- **RC-649 §4 acceptance:** every row now passes (A1-A8, A5b, A6 by the re-run). U7 stays blocked (OQ11). RC-673
  waits on prod's RC-643.

## 2026-12-13: RC-710 implemented, reviewed (Terra r1, folded), lead-verified; ready to merge and deploy

- **Fix:** `rc710/fix` at `03efb6dfd8`, based on `4922fafa18`, in the worktree `/home/jo/rf/ragflow_go-rc710`.
  - The Sonnet implementer ran the scripted brief: D1, D2 (`selectWikiPagesForMerge`), `GetMany`, and fold #5 / N4.
    `engineReader.db` was removed because nothing uses it any more.
  - 13 pins and 13 mutants. Report: `audits/rc649_acceptance_20261212/res/rc710/impl_report.md`.
- **Terra r1 on the diff:** APPROVE WITH FIXES, with no production defects. Two Low test findings were folded:
  - the rule-3 drop cell, with P7 `rule3_drop_without_the_key` and M13;
  - the S7 duplicate, deleted, with the parent renamed `TestRC653S7_DeletionKeepsItsEventClass`.
  - No second round: the folds are test-only and the new mutant shows the new cell catches its case.
  - Record: `res/rc710/review_rc710_diff_terra_r1*.md`.
- **Lead verification on `03efb6dfd8`:** gofmt ok, unit-kc ok, pins 13/13 PASS, mutants 13/13 killed.
  - Qdrant (12 PASS) and MySQL (P0 3/3, F1c 1/1) were run by the implementer on `45e92594f9`. The amend touched
    only `rc653_u5_test.go` and `rc710_pins_test.go`.
- **Open:** the enterprise repository's `*_ee.go` files may set the removed `engineReader.db`. Check this at the next
  enterprise sync.
- **Next:** merge to spike, lab deploy and smoke, then the A6 S-1 re-run to close RC-649 A6 (handover 13j).

## 2026-12-13: RC-710 enumeration reviewed (Terra r1, folded); gate and implementer brief ready

- **Terra r1 on the enumeration:** Codex said REQUEST CHANGES; after checking each finding against the code, the
  lead rates it APPROVE WITH CHANGES. Three Medium findings, all valid and folded:
  - the census missed `rc644Env.consumer` and R6 (both unaffected);
  - the query constraint wrongly exempted `doc_disabled`;
  - B4/B5 stay green but no longer guard preservation, which P13 now pins.
  - No test listed as unaffected was shown to fail.
- **Gate:** `audits/rc649_acceptance_20261212/rc710_gate.sh` (`go` / `qdrant` / `mysql` / `mutants`).
  - The dry-run on the unchanged base is green: qdrant 12 PASS (S8, B1-B11), P0 3/3, F1c 1/1.
  - The dry-run found two defects in the gate itself, both fixed: a prefix-only PASS match for S8, and a run id too
    long for F1c (its `user_tenant` id `user-1_u7it<run>` must fit 32 characters).
- **Brief:** `res/rc710/impl_brief.md`, including M12 (N4: forced keys without slugs). The branch `rc710/fix` is
  created at `4922fafa18`.
- **Next:** launch the implementer (Sonnet), then Terra r1 on the diff, then the deploy (handover 13i).

## 2026-12-13: RC-710 design closed (Neon r2 folded); churn enumeration written

- **Neon r2 on the folds:** APPROVE WITH CHANGES, 5/5 findings valid.
  - Folded as N1-N5: the pin reader serves live merged pages; the agreement assertion is scoped; the chat stub goes in
    every pin; fold #5 adds slugs as well as keys; P12 is extended.
  - The enumeration adds E1-E3: the status query only for status/completion winners; a P11 read-error row (M11); the
    re-merge cost of fold #5, accepted.
  - Design review closed at 2 of 2 rounds.
- **Enumeration:** `audits/rc649_acceptance_20261212/rc710_churn_enumeration.md`. Two reversals (rc653 S7 status-0,
  the slug half of the reader filter test); no other change by reading. Not yet reviewed.
- **Next:** a Terra review of the enumeration, then the implementation unit (handover 13h).

## 2026-12-13: RC-710 fix design reviewed (Terra r1 APPROVE WITH FIXES, folded)

- **Design:** `audits/rc649_acceptance_20261212/rc710_fix_design.md`.
  - **D1:** one status read classifies every winner (completion winners included).
  - **D2:** the slug page load has no status filter. The consumer keeps rows in this order: batch completed docs (by
    current contribution key), then batch retracted docs dropped, then non-batch docs by their stored contribution
    (new `GetMany`), then docs without a contribution by status.
  - **Round 1 additions:** replaced docs force their previous keys as affected (P13). The graph keeps its live read.
- **Two new diag cells** (`rc710/diag` `4922fafa18`, `res/rc710/diag_run2.txt`), both failing today under both rules:
  - a completion winner at status 0 (deterministic);
  - a non-batch document on a shared slug.
- **RC-712 (C) registered:** the graph stays stale after the early exits at `:897`/`:977`. The entry also records the
  enterprise restore baseline contract.

## 2026-12-13: RC-710 diagnosed (pre-existing double status read, widened by U5)

- **Record:** `audits/rc649_acceptance_20261212/rc710_diagnosis.md`.
- **Cause:** one batch reads a document's status twice.
  - Classification reads it with `documentStatuses`.
  - The Wiki page load reads it again with `enabledDocumentIDs` (`reader.go:455`).
  - The stored contribution is built from the unfiltered `LoadDocProductsByDocs`.
  - So a disable that commits between the two reads stores d's contribution with no merged page. Every later enable
    is then a no-op.
- **Deterministic matrix:** `TestRC710Diag` on branch `rc710/diag` (`0ce94ca077`, worktree
  `/home/jo/rf/ragflow_go-rc710`; fails by design).
  - The controls pass.
  - Batch 1 diverges under both rules.
  - The `[E]|[D,E]` split ends wrong under the base event rule too.
  - S-1 ends wrong only under U5, whose status read removes the healing retraction.
- **A third read:** `ProjectWikiGraph` → `loadActiveDocumentWikiPages` re-reads status on every batch. That explains
  why S-1's graph lists d2 while the pages do not.
- **Verdict:** pre-existing, widened by U5. Lab **A** (register RC-710 updated).
  - Both ingredients are ancestors of U5's parent: #20154 (`6fec6bba59`) and the contribution store
    (`a3df588951`).
  - No prod twin observed.
  - The record and the test are not reviewed yet.
- **No lab rerun.** The race is timing-dependent; the A6 log timeline (9 products, page load straddling the D at
  24.528) and the matrix carry the diagnosis.
- **Remaining:**
  - The RC-710 fix unit, design first. It needs one status decision per batch and must cover the mirror direction.
  - RC-649 A6 stays open until that fix lands.
  - The worktree `ragflow_go-rc649` can go. U5 needs no fix of its own: the fix belongs in the page load and the
    contribution commit.

## 2026-12-13: RC-649 A6 and A8 on the lab (A8 pass; A6 discriminator pass, S-1 fail → RC-710)

- **Scenario first:** `audits/rc649_acceptance_20261212/a6_a8_scenario.md`. Terra r1 approved it with fixes, and
  F1-F3 were folded (`audits/rc649_a6_a8_scenario_review_r1.md`).
  - The design rows as written do not discriminate, so each scenario got a discriminating cell: A6b, an induced
    status/event mismatch, and A8's U6 path keyed on compiled rows.
  - Scripts: `a6.sh`, `a8.sh`, `snap.py`.
  - The MySQL root statement-digest probe was refused by the permission layer and was not used.
- **Backup:** DB dump `ragflow_go.pre-rc649a6a8-20261213T103109Z.sql.gz`. All model calls went to the stub, with 0
  misses.
- **A8 PASS:** 8 U6 data points. Each settled STOPPED after the pipeline completed and wrote its compiled rows, with
  0 `doc_completed` published. Also 4 mid-pipeline cancels and 3 positive controls (exactly 1 `doc_completed` each).
- **A6: the U5 status read is proven live, but the S-1 series fails.**
  - A6b passes in both directions: the consumer follows `document.status`, not the event type.
  - S-0 passes. The overlapping rounds pass, but none produced an inversion.
  - **S-1 (E, D, E, D, E) fails.** The 3 merged wiki pages lack the enabled d2. The first enable batch loaded 9
    products, where a restoring enable loads 12, while the next disable committed. The later batches were no-ops.
    Registered as **RC-710** (lab A). Hypothesis in the entry: a load-time status filter, and U5 removing the healing
    retraction.
- **RC-711 (C):** a task settled STOPPED on the U6 path keeps `operation_status` 3 in the run log (A8 side
  observation).
- **Fixture:** ends consistent (d2 = `E_REF`). d5 `61334349…` added to W.
- Scan: 0 error-level, panic, traceback or drift lines; 0 `inflight not empty after ack`.
- **Record:** README rows A6 and A8.
- **Remaining:** RC-710 diagnosis unit. Start by reproducing S-1 on the lab, then decide whether base behaves the same
  (a U5 regression or pre-existing). RC-649 acceptance stays open on A6 until then. U7 stays blocked (OQ11). RC-673
  waits on prod's RC-643.

## 2026-12-13: RC-649 U5 and U6 deployed to the lab (binary `98d8478a…`)

- **Code:** spike `3be8eab435`, replacing `5751b44e…` (`ec2f045219`). Build: LLD 20.1.8, help ok for all four modes.
- **No `--migrate`:** the delta has no entity, migration, schema, template, web or docker path.
- **Tree:** equals the gated `d155488d10`, so the U5 and U6 gates carry over.
- **Preflight:** 0 active `ingestion_task`; `task` rows below 1 are the 31 failed (-1) `artifact_enrichment` and the
  3 idle `visual_graph_due` rows; compile backlog and inflight 0.
- **Backups:** DB dump `ragflow_go.pre-rc649u5u6-20261213T101537Z.sql.gz` and the old binary.
- **Result:** api, ingestor and admin run `98d8478a…`, RestartCount 0. The log scan is 0 on every item, error-level
  lines included, also on a re-check 4 min after start. The MySQL scan is clean. The retrieval smoke gives 3/3 code 0.
- **Installed and healthy; the U5/U6 paths have not yet run on the lab.** A6 and A8 are their first live exercise.
- **Not run:** the optional live RC-653 toggle check (a toggle publishes a status event that the consumer claims as a
  batch on the shared fixture).
- Record: `audits/rc649_u5u6_deploy_20261213/README.md`.
- **Remaining:** A6 and A8. U7 stays blocked (OQ11). RC-673 waits on prod's RC-643.

## 2026-12-13: RC-649 U5 (RC-653) merged (not deployed); deploy of U5 and U6 approved

- **U5:** `rc649/u5` merged into spike as `d155488d10`.
  - `9c04d6159f` is the publisher: a reverted toggle publishes a corrective status event.
  - `2edfe68419` is the consumer: status winners are classified by `document.status`.
  - `292e78662a` and `c2f5e2a90c` are the S8 pin fixes for review findings F1 and F2.
  - The implementer was Sonnet.
- **Gate (lead re-run):** `u5_gate.sh` `go` ok (kc 12/12, ds 6/6); `qdrant` S8 PASS; mutants 21/21 KILLED.
  - The gate's `pins_check` lacked `local id`, so the mutant step was void. The implementer found it and the lead
    fixed it in `e2bcca68a1`.
  - The U3c, U4 and U4b gates are not affected.
- **Reviews:**
  - Terra r1: F1 only, test-only (`audits/rc653_u5_diff_review_r1.md`).
  - Neon r2: F1 closed, F2 opened by the F1 fix, test-only, then fixed (`..._r2.md`, lead resolution at its end).
  - No production-code defect was found.
  - The operator approved the merge and the deploy with the F2 fix unreviewed (round cap).
- **Migration:** none; neither U5 nor the U6 merge touches entity, migration or schema files.
- **Remaining:** deploy U5 and U6 together (api and ingestor), then A6 and A8. U7 stays blocked.

## 2026-12-13: RC-649 U6 merged (not deployed); U5 design delta reviewed

- **U6 (RC-654, first half):** `rc649/u6` merged into spike as `d10292db46`.
  - `e6293b4e2b`: the gate. `4b996378f1`: review r1 F1, `MarkCompleted` returns the persisted status.
  - Pins G1-G5: 9/9 PASS. Mutants M1, M2, M4 and M5 are KILLED.
  - Unit tiers `internal/ingestion/service` and `internal/service` are ok, and the e2e file compiles.
  - Reviews: Terra r1 CHANGES (F1 fixed); Neon r2 APPROVE.
  - Not deployed: the ingestor binary goes out together with U5, so the lab takes one stop for both.
- **U5:** design delta `audits/rc649_u5_delta_20261213.md` (OQ16 (a) premise confirmed, S12 confirmed, S11 and the
  early lookup dropped, S13 and S14 new). Terra r1 APPROVE WITH FIXES; F1-F3 are folded.
- **Register:** RC-654 (first half fixed), RC-706 (kept out of U5: N2), RC-707 new (enrichment published after a
  non-DONE settle).
- **Remaining:** U5 implementation, then the deploy of U5 together with U6, then A6 and A8.

## 2026-12-12: RC-672 lab acceptance on S passes (U4b design §4 item 5)

- **Scenario:** `audits/rc649_acceptance_20261212/r672_scenario.md`, reviewed by Terra r1
  (`audits/rc672_s_scenario_review_r1.md`; F1-F3 folded). Script: `r672.sh`.
- **Run (binary `5751b44e…`): PASS.** One claim (att 2, after one fold) took `doc_enabled(s2)`, `doc_deleted(s)` and
  `doc_completed(s)`. The re-parse dropped `Tartu` and `located_in`, and their dataset rows (control: present with [s]
  before) are gone. The dataset rows equal the two-batch expectation. Scans clean: one error-level line, the
  intended hold failure.
- **Fixture:** S gains s2 `390ef43c…` (disabled); s is now enabled. DB dump `ragflow_go.pre-r672-20261212T160402Z.sql.gz`.
- **U4b design §4 is complete.**

## 2026-12-12: RC-672 U4b (with RC-705) and RC-699 merged and deployed; A2 re-run passes the corrected (ii)

- **Merge:** `rc672/u4b` (`79d64bd454`, Terra r3 APPROVE) into spike as `ec2f045219`. The Go tree equals the gated
  commit: go 4/4 pins, qdrant 25/25, mutants 22/22 KILLED.
- **Deploy:** binary `5751b44e…` (LLD 20.1.8, help ok) into api, ingestor and admin, replacing `2956b9f6…`.
  - No `--migrate`: the delta is `knowledge_compile` only.
  - DB dump `ragflow_go.pre-rc672u4b-20261212T154932Z.sql.gz`.
  - Record: `audits/rc672_u4b_deploy_20261212/README.md`.
- **A2 re-run: PASS.**
  - (ii) on the fixed binary: 0 old-literal lines and exactly one `claim folded unacked inflight entries to the
    backlog head` line, with `folded_entries` 3 and `claim_attempts` 1.
  - (i), (iii) and (iv) hold as before.
- **Scans and smoke:** the log scan is 0 on every item (error-level lines included), and the MySQL scan is clean.
  The retrieval smoke gives 3/3 code 0.
- **Remaining:** RC-672 lab acceptance on S (U4b design §4 item 5), then U6 and U5 (S12 added to §2.5), then A6 and A8.

## 2026-12-12: RC-649 §4 acceptance A7 and A2 pass on the lab; RC-699 fixed on a branch (not merged)

- **Run** on the same U4 binary, no deploy. Preflight: `ingestion_task` by status COMPLETED 213, FAILED 18,
  STOPPED 4, so none active; W `completed`/0 with empty queues. DB dump
  `ragflow-go-lab/backups/ragflow_go.pre-rc649a7a2-20261212T132246Z.sql.gz`. Scripts `a7.sh` and `a2.sh`; evidence
  in `res/a7/` and `res/a2/`. The kill and stop window was the editor-500 hold: stub replies 0-2 answer HTTP 500,
  and a gate before each stop or kill proved the hold.
- **A7 PASS:**
  - Three `docker stop -t 60` during one `doc_disabled(d4)` batch, each 0.6-0.7 s with exit 0.
  - After each stop, `claim_attempts` was 0 and the lease ended at the stop time.
  - Each re-claim came about 3 s after the start, against a lease that would have run 2 min. The row was never
    `failed`.
  - The last start ran on a clean stub run and acked.
- **A2 PASS (third ordering):**
  - Step (2) showed `pending` directly (A5b's state). In (3), d1's parse finished before the claim, so the killed
    batch was `doc_enabled(d2)`, `doc_deleted(d1)`, `doc_completed(d1)`. The kill was confirmed in MySQL: token
    set, three entries inflight.
  - After the dead lease expired, the first claim carried those three plus `doc_disabled(d3)` with
    `claim_attempts` 2, then 0 after the ack.
  - d1's source chunks equal `chunk_num` (1). One fold line under the old literal (RC-699).
  - Fixture restored: all four documents enabled, W `completed`/0.
- **Scan** of both windows: 0 error lines (ingestor, api and admin), 0 panic, traceback or drift, 0
  `inflight not empty after ack`.
- **RC-699** fixed (`49d74d464d`) and **merged to spike `543c08ae8e`, not deployed** (log-only; it ships with the next
  lab deploy). Terra r1 (`audits/rc699_diff_review_r1.md`) said FIX on docs and harness only; F1-F3 were folded,
  F3 into the scripts `a1.sh`, `a2.sh` and `a5b.sh`, which now read the new message. Test logs: `audits/rc699_evidence/`. A2 (ii)
  was scored on the old literal; the corrected criterion waits for the post-deploy `a2.sh` re-run, which is required.
  - The fold logs `claim folded unacked inflight entries to the backlog head` with `folded_entries` and
    `claim_attempts`, and design §4's scan item and A2 (ii) are corrected.
  - Tests: unit package green, and the `claim_attempts+1` mutant is killed.
  - A7 adds one fact: the fold also follows a released claim, not only expired ones.
- **Remaining:** A6 and A8 (after U5 and U6), U4b (RC-672).

## 2026-12-12: RC-649 §4 acceptance on the lab (A1, A3, A5, A4 and A5b pass; A2 and A7 not run yet)

- **Run** on binary `2956b9f6…` (U4), no deploy. Evidence and scripts: `audits/rc649_acceptance_20261212/`
  (README has the per-scenario table).
- **Preflight:** 0 active tasks and empty compile queues. DB dump
  `ragflow-go-lab/backups/ragflow_go.pre-rc649acc-20261212T124252Z.sql.gz`.
- **Fixture** (kept, throwaway): wiki dataset W `119e1c20…` (d1-d4) and structure control S `c6bad93d…`. All model
  calls went to the chat stub in script mode. The RC-644 stub script lacked the wiki "final editor" rewrite
  prompt, so W's first compile failed into the attempt cap. It recovered through the retry endpoint on stub v2
  (`rc649acc2`: 28/28 hits).
- **Pass:**
  - A1: d1's points went 9 → 0 after the cleanup → 9, source chunks = `chunk_num`. U4's fenced commit had
    already run in the 12:53:22 retry merge and in S's toggle (inferred from the code path, no log marks it).
  - A3: the tenant default chat model was set to a missing ref by SQL (the API refuses one). Three failed
    claims 2 min apart, then `failed` with `claim_attempts=3`, error and backlog kept. Control S acked
    meanwhile.
  - A5: a new document's `doc_completed` left the row `failed`, with 0 claim lines over 90 s.
  - A4: the retry gives `completed`/0 with an empty error; one batch in backlog order.
  - A5b: a re-parse re-armed without the endpoint; attempts restarted; old entry first. The `pending` state was
    not polled (it lasted about 2 ms) and is inferred from the publish → claim ordering.
  - The config was restored and read back equal.
- **Not run yet:** A2 and A7. They are runnable without a stub change. A clean merge takes about 1 s, but an
  `http500` rule on the wiki editor reply holds a claimed batch for about 62 s of retries (seen in the fixture
  incident). A6 and A8 wait for U5 and U6.
- **Scan since the deploy:** 0 `inflight not empty after ack`, 0 Qdrant verify failures, 0 drift, traceback or
  panic. Every ERROR line is accounted for (9, all W's failed batches, 3 per streak, ≤ N). FAIL op-log rows are
  3 per streak. 0 completed rows with inflight.
- **Finding:** `reclaimed expired inflight lease` appears 9 times. The U2 review fold (`000e12d8f1`, F1)
  restored the fold's log with the removed sweeper's message (`scheduler.go:432-437`). §4's "zero" item and A2 (ii) cannot hold on correct code. Registered as
  **RC-699** (lab C): fix shape is a distinct fold message plus a §4 text correction.

## 2026-12-12: RC-649 U4 merged and deployed to the lab (fence on the contribution commit, code at `82a40fd791`)

- **Change** `dc1762d38d`: both `commitWikiContributions` calls in `processBatch` run inside `withWriteLock`
  (+14/−2). Pins K1-K4 run on the fake tier; K4m, K5a, K5b and K5c run on MySQL.
- **Reviews:**
  - Astra r1 (`audits/rc649_u4_diff_review_r1.md`): SHIP, with two Low findings.
    - F1 (`:1294` exclusion unpinned) was folded as K5c (`82a40fd791`), a test-only change.
    - F2 is registered as RC-698 (lab C): the heartbeat waits on the row lock; the lab's
      `innodb_lock_wait_timeout` is 50 s.
  - Sol r1 on K5c (`audits/rc649_u4_k5c_review_r1.md`): SHIP. Its Low finding is already covered by K1. The lead
    refuted its side observation that `UpdateProgress` expires the lease.
- **Gates on `82a40fd791`:**
  - The unit tier and all 4 fake pins pass.
  - On MySQL the package is ok and 6/6 MySQL pins pass.
  - Mutants 9/9 killed, including `my-unfenced-1294` and `my-check-then-commit-1294`.
  - Evidence: `ragflow-go-lab/build-wp17/rc649u4-evidence/`.
- **Merge:** spike was merged into `rc649/build` (`d544d1887b`), then fast-forwarded. The non-docs tree equals
  `82a40fd791`.
- **Deploy** (no `--migrate`, no web change):
  - Preflight, re-checked just before the stop: 0 active `ingestion_task`, 0 active `task` rows, and
    knowledge_compile backlog and inflight both 0.
  - DB dump: `ragflow-go-lab/backups/ragflow_go.pre-rc649u4-20261212T123433Z.sql.gz`.
  - Binary `2956b9f6…`, LLD 20.1.8, help for `--api --ingestor --admin --migrate`. Backup of the U3 binary
    `247638d2…`: `ragflow-go-lab/backups/ragflow_server.pre-rc649u4-20261212T123433Z`.
  - Installed 12:34:56Z. api, ingestor and admin show the in-container hash, 0 restarts.
- **After:**
  - Retrieval smoke: Psychology, music and TCM each returned HTTP 200, code 0 and 30 chunks.
  - Log scan since the start: 0 `byte drift|traceback|panic`, 0 error lines, 0 `reclaimed expired inflight`. The
    only warnings are the known tokenizer warning and "Admin server is available".
- The fenced commit path has not run at runtime: the smoke does not touch it. It stays unexercised until the §4
  acceptance scenarios.

## 2026-12-12: RC-649 U3 deployed to the lab (U0-U3 and U8, code at `88da33ce4c`)

- **Preflight** (design §4 "Before deploy"): 0 active `ingestion_task`, 0 `task` rows other than the 3 idle
  `visual_graph_due` markers; `knowledge_compile_docs_backlog` and `_inflight` both 0, re-checked just before the stop.
  DB dump `ragflow-go-lab/backups/ragflow_go.pre-rc649u3-20261212T115526Z.sql.gz`.
- **Binary** built by `wp17run.sh build --go` from HEAD `2eacc7a1db` (non-docs tree = `88da33ce4c`): sha256
  `247638d2…`, LLD 20.1.8, help for `--api --ingestor --admin --migrate`. Backup
  `ragflow-go-lab/backups/ragflow_server.pre-rc649u3-20261212T115526Z`.
- **Migrate** with the app stopped: the log shows "Lab migrate step pending … no claim_attempts column", then "Added
  knowledge_compile_docs.claim_attempts" and "Database migrations completed". `SHOW COLUMNS` returns
  `claim_attempts int NO 0`; the 6 rows are `completed`/0. api, ingestor and admin were recreated: 0 restarts, the
  in-container hash matches, and no "migrate step pending" line at startup.
- **Web** `dist-2eacc7a1d` (vite production build of HEAD): listing and `conf.json` equal the live dist, a
  scratch-port load showed 0 page errors, `current` was switched, and the served `index.html` md5 equals the bundle's
  (`1d2c44a2…`; the old one was `092d945e…`).
- **After:** retrieval TCM, music and Psychology each returned code 0 with 5 chunks (the music hits are vision image
  chunks). Log scan since start: 0 `byte drift|traceback|panic`, 0 error lines, 0 `reclaimed expired inflight`. The
  ingestor's "embedding tokenizers unavailable" warning predates this deploy (deploy logs since 11-19).
- The §4 runtime scenarios (A1-A8) were not run. They wait until the later units are in.

## 2026-12-11: WP17 U9 DONE (deploy, web fix, §7 probe)

- **Deploy** (no `--migrate`; preflight 0 active `ingestion_task`, no enrichment):
  - Binary rebuilt from the merged tip: sha256 `b781929f…` = the U9 build evidence, LLD 20.1.8, help for all five
    modes. Installed 05:59:40Z in api, ingestor and admin, 0 restarts. Backup
    `ragflow-go-lab/backups/ragflow_server.pre-u9-20261211T055940Z` (`3f0e187c…`).
  - Web: the merged-tip bundle (`dist-bc7eec92b`) crashed at page load: `src/locales/pipeline-preview-lab.ts` fell
    under vite's `manualChunks` locale rule, and its chunk imported `LanguageAbbreviation` back from `locale-config`,
    which imports it (circular chunk import; "reading 'Ar'"). Jest does not bundle, and U9 ran no vite build or page
    load. Web rolled back to `dist-02c6047b6` meanwhile.
  - Fix `f9fbdd6782` (the file moves to `pages/agent/pipeline-preview-locale-lab.ts`, as the ee stub sits outside
    the rule) and `2a06c17b9f` (rebase guide, sol r1 F1), ff-merged. Sol r1: SHIP WITH FIXES. Gates: jest
    `locales` + `pages/agent` = U9's known-red set, tsc 69 = same set, oxfmt/oxlint 0, vite build without the lab
    chunk, scratch-port load 0 page errors. `current` → `dist-f9fbdd678`; served `index.html` = bundle; the crashing
    dist is deleted.
- **§7 probe** (`audits/wp17_merge_plan_v110_20261207/inputs/u9/res/deploy_probes.txt`), throwaway
  `dataflow_canvas` File → Parser → Chunker → Tokenizer, vision off, deleted afterwards: steps 1-7 PASS.
  - API: the preview returns 200 with chunks; the logs end in END carrying the merged result; a malformed PDF
    answers `CodeServerError` with `data.message_id` and an `[ERROR]` END; built-ins answer 403 (an unknown id
    answers 103).
  - No side effects: no op-log row and no qdrant-go point (controls 3 and 8240).
  - Browser (`inputs/u9/browser_preview.py`): Run, the run sheet, the log sheet and View result work, with 0
    console errors. The Run moved versions 2 → 3 and release 1 → 0.
  - Retrieval 30/30/30; log scan 0 hits. The only error lines come from the deliberate step-3 run.
  - A canvas opened without `?category=dataflow_canvas` renders as an agent, and its autosave unpublishes it
    (existing autosave semantics, not U9).

## 2026-12-11: WP17 U9, pipeline preview kept (code merged; deploy open)

- **U9** (PLAN D7; decision B): code `4141be2aff`..`9e08ba335c` on `lab/u9-preview` (worktree
  `/home/jo/rf/ragflow_go-u9`), merged into `spike/go-qdrant-rc1` as `bc7eec92b4`. Record:
  `audits/wp17_merge_plan_v110_20261207/inputs/u9/design_u9.md` r2. Brief: `inputs/u9/brief_u9_impl.md`. Evidence:
  `inputs/u9/res/summary.txt` and `res/report_impl.md`.
  - Go: G1-G9 are untagged lab files. They are read at the S1-S16 call sites in place of the `!ee` seams, and the
    stubs are byte-identical. Restored from `fc356f03d^`; R1-R10 as designed.
  - Web: the run and log sheets and hooks come back at their old paths. The Run button, the result view, the URL
    helper and the locales are lab files. `use-run-dataflow.ts` now differs from `fc356f03d^` and production: it
    stores the upload before the run (F4) and drops superseded runs (r2 finding 1).
  - Checks:
    - Unit tier 189 ok / 0 FAIL.
    - Integration page cap: PASS on the tracked `thirty-pages.pdf`, failing rather than skipping when it is absent.
    - Go M1-M35 and W-M1..W-M8 red. S6 now has a unit-tier pin.
    - Full web suite: the red set equals the 32 known. tsc 69 = base set. oxfmt and oxlint exit 0.
    - Build `b781929f…`, LLD 20.1.8; help rc=0 for `--api`, `--admin`, `--ingestor` and `--syncer`.
- **Reviews:**
  - Sol diff r1: APPROVE WITH CHANGES. F1-F5 fixed in `6f7c74152a`.
  - Sol r2, the capped final round: finding 1 (overlapping preview runs) fixed in `9e08ba335c` by operator decision.
    That fix had no third review; its pin and the W-M8 mutant verify it.
- **Register:**
  - RC-646 (C; the agentbot log decoder): prod reach none, because Python serves the route.
  - RC-647 (D; prod relay): a VIRTUAL re-parse cleanup that wipes no store.
- **Open:** the deploy (binary `b781929f…` from `build-wp17/bin-u9`, which equals the merged tip's Go; the web
  bundle from the merged tip; no `--migrate`), then the design §7 probe steps 1-7.

## 2026-12-10: WP17 U8 DONE (deploy, probes)

- **Deploy 23:09Z** (no `--migrate`: the U8 diff does not touch `internal/agent/templates`):
  - Binary: rebuilt from the merged tip `02c6047b6d`. sha256 `3f0e187c…` equals the U8 build evidence. LLD 20.1.8;
    help works for all five modes. Installed in api, ingestor and admin, 0 restarts. Backup:
    `ragflow-go-lab/backups/ragflow_server.pre-u8-20261210T230909Z` (`ac3469b5`).
  - Web: `current` moved from `dist-a21c3efdb` to `dist-02c6047b6` (a vite build of the tip archive on
    `deps-e0aeecf4`). The served `index.html` equals the bundle's.
  - Preflight: 0 active `ingestion_task`.
- **Probes** (`audits/wp17_merge_plan_v110_20261207/inputs/u8/res/deploy_probes.txt`):
  - `u8_probe.sh post-u8`: builtins list `timeline`; `status?kind=timeline` answers `0` idle (control `102`);
    `structure?kind=timeline` answers the qdrant-unsupported 500, the same as mindmap (control `101`; RC-644).
  - Browser (`inputs/u8/browser_timeline.py`, read-only): the Timeline tab shows with its "No timeline yet" empty
    state, and the template select lists Timeline. 0 console errors.
  - Retrieval: music, Psychology and TCM each return 30 chunks. Log scan: 0 `byte drift|traceback|panic`.
- A runtime timeline compile and the rendered X6 view stay **UNVERIFIED** (RC-644: there is no structure graph on
  qdrant).

## 2026-12-10: WP17 U8, Timeline compile kind kept (code merged; deploy open)

- **U8** (PLAN D7; decision B): code `8bd929e686` on `lab/u8-timeline` (worktree `/home/jo/rf/ragflow_go-u8`),
  merged into `spike/go-qdrant-rc1` as `337f6cf768`. Record: `audits/wp17_merge_plan_v110_20261207/inputs/u8/design_u8.md`
  r2; evidence: `inputs/u8/res/summary.txt`.
  - Go: five untagged lab files, read at 11 call sites in place of the `!ee` seam vars; the stubs are byte-identical.
    Restored from `18a0b0b4f^`.
  - Web: the X6 timeline view, adapter, renderer case, constants and locale keys, restored from `998096ce38^`. The
    PLAN row is amended to name that commit.
  - Checks:
    - Unit tier 189 ok / 0 FAIL.
    - M01-M16 and WM1-WM7 red. WM2 is red under tsc too.
    - Full web suite: the red set equals the 32 known, re-run on the committed tree.
    - tsc 69 = base set.
    - Build LLD 20.1.8; help rc=0 for `--api`, `--admin`, `--ingestor` and `--syncer`.
- **Reviews:** sol design r1, diff r1 and the verifier, one round each, with no code change.
  - Diff r1: `review_u8diff_sol_r1.md` and its dispositions.
  - Verifier: `inputs/u8/verify_u8_sol_r1.md`. L108 fixed in `6c6446f1ef`.
- **Register:** RC-645 (C): the timeline view keeps a stale graph on empty data. Inherited from upstream and prod;
  prod has queued the fix behind RC-634.
- **Open:** the deploy (rebuild from the merged tip, binary + web bundle, no `--migrate`), `res/u8_probe.sh post-u8`,
  the browser Timeline tab, retrieval smoke and log scan. A runtime timeline compile stays **UNVERIFIED** (RC-644).

## 2026-12-10: WP17 U7 DONE (verifier, deploy, probes)

- **Verifier** (sol r1, `audits/wp17_merge_plan_v110_20261207/inputs/u7/verify_u7_sol_r1.md`; design §8): one round,
  read-only, with `--syncer` counted as reach. HOLDS 20, FALSE 3, HISTORY 1, UNVERIFIABLE 2, and no U7 code defect.
  The FALSE rows are pre-existing shared-code facts and are now recorded:
  - **RC-639** (C): a sync re-parse purges and publishes before the enqueue's refusals.
  - **RC-640** (C): the fingerprint skip drops renames.
  - **RC-638** gains the `sync_logs.error_msg` sink.

  L32 and the D7 bullet were corrected in `78a676dcf9`.
- **Deploy 21:58Z** (no `--migrate`):
  - Binary: `ac3469b5…` in api, ingestor and admin, 0 restarts. Backup:
    `ragflow-go-lab/backups/ragflow_server.pre-u7-20261210T215815Z` (`68370bfe`).
  - Web: `current` moved from `dist-ffdf1d59b` to `dist-a21c3efdb`, a vite build of the `a21c3efdb0` archive on
    `deps-e0aeecf4`. The served `index.html` equals the bundle's. Preflight: 0 active `ingestion_task`.
- **Probes** (`inputs/u7/res/deploy_probes.txt`):
  - Test-connection for `dingtalk_ai_table` with an empty token answers `102` "DingTalk access_token is required"
    (the control on `68370bfe` answered `501` "not implemented").
  - Browser: the card shows under Business applications, after Airtable, with 0 console errors.
  - Retrieval: music, Psychology and TCM each return 30 chunks.
  - Log scan: 0 `byte drift|traceback|panic`.
- The sync path stays **UNVERIFIED**: the lab has no syncer process and no DingTalk account.

## 2026-12-10: WP17 U7, DingTalk AI Table kept (code merged; verifier and deploy open)

- **U7** (PLAN D7; decision B): `a21c3efdb0`, fast-forwarded onto `spike/go-qdrant-rc1` from `lab/u7-dingtalk`
  (worktree `/home/jo/rf/ragflow_go-u7`). Record `audits/wp17_merge_plan_v110_20261207/inputs/u7/design_u7.md` r2,
  evidence `inputs/u7/res/summary.txt`.
  - Go: the connector restored from `8d301ed26^` (byte-identical to prod's) minus `truncateRunes`; one registration
    line in `builtin.go` above the `!ee` seam; stubs byte-identical. Web: the data-source entries (Business
    applications category, a lab choice) and 17 locale keys.
  - Checks: unit tier 189 ok / 0 FAIL; web full suite red set = the 32 known; tsc 69 = base set; 4 Go and 4 web
    mutants killed; build LLD 20.1.8, help OK (`build-wp17/bin-u7`, sha256 `ac3469b5…`).
  - Reviews: sol design r1 and diff r1, both APPROVE WITH CHANGES, applied. Rebase prompt: D7 DingTalk bullet and
    a seam line.
- **Register:** RC-638 (C, Low; redirect token header and uncapped error body, pre-existing in prod's copy).
- **Open:** the verifier scoped to U7's diff (only a cite check so far); the deploy (binary + web bundle, no
  `--migrate`); the runtime probes (design §4). The sync path stays UNVERIFIED (no syncer in the lab).

## 2026-12-10: vision stage-1 comparison, S3 report (sol ACCEPT WITH FIXES, folded)

- **S3** (`audits/vision_measure_20261210/report_stage1.md`, `s3_analysis.py` → `res/s3_summary.json`): offline,
  no container, no qdrant-go access. The script asserts S2's raw means, U0's scope counts, M2's D128 fidelity and the
  S1/C3 known answers before any verdict.
- **Verdicts under design r2's rule:**
  - E24 **helps**: it beats R32 on TCM, music and Psychology. Its depth equivalent is beyond D2048 on TCM, D1024 on
    music and D256 on Psychology. Its region cost shows on Psychology (2 improved, 11 worse).
  - G32 **hurts**: R32 beats it on all three datasets.
  - P beats D@P on TCM and music; neither wins on Psychology.
- **D1**, normalised by query rows and read per question, is consistent with H as a score-gap association: on
  music, pages and regions at similar tokens per row show close gaps (scope residue 14-7). It shows no causation.
- `report.md`'s "sharper row-mean vector" sentence is corrected in place (dated note). The goal doc gains a
  stage-1 block.
- **Review** (`review_s3_report_sol.md`): ACCEPT WITH FIXES, F1-F7 folded, no verdict changed. F1: a band of one id
  is no tie, so no flip can occur. F2: D1 read (i) is once per question, on readable bins only. F3-F7: wording,
  rounding and disclosure.
- **Open:** the corner gold set (operator); E24's write path.

## 2026-12-10: vision measurement, M2 and M3 done (report reviewed, sol ACCEPT WITH FIXES, folded)

- **M2** (`7c72f52fa4`): 83 of 83 questions, no failed call, no re-check drop, 6 ties at rank 20 among the 166
  (a)/(c) lists, broken by id.
  Preflight PASS at 18:43Z; the run started at 18:45Z on an unchanged lab. TCM (c) takes 10.9 s median and 13.0 s
  max (the bound is 300 s).
- **Result** (`audits/vision_measure_20261210/report.md`):
  - Fidelity@20 (b) against (c): 0.33 on TCM, 0.31 on music, 0.81 on Psychology.
  - Stage-1 survival (by point): 0.23, 0.25, 0.76. With exact scans, a (c) point inside stage 1 stays in (b)
    (asserted on all rows), so the point loss is stage 1. `candidate_k` was not varied.
  - (a) is below (b) everywhere.
  - C3 on music (n=11): (c) 0.43, (b) 0.13, fused 0.13 or 0.15 depending on the projection. Fused equals (b) by
    `page_num` on all 83 questions.
  - TCM C3 has n=3. C4 is not measured.
- **Post-hoc supplement** (`supplement.py`, `f7c118480a`, offline):
  - Lead source-page hit@20: (c) against (b) is 0.90/0.65 on TCM and 0.85/0.50 on music.
  - Region-share hypothesis: the row-mean stage 1 favours region crops. This is to test, not a finding.
- **Review** (`review_m3_report_sol.md`): ACCEPT WITH FIXES. Fixes #1-#5 and NITs #6-#9 are folded: the by-point
  wording, the tie denominator, two rounding cells, no cause claimed for `candidate_k`, and the R-a substitutions.
  Numbers #2 and #3 were checked against `runs.jsonl`.
- **Next:** a one-page design for an offline stage-1 comparison on stored vectors. The operator's corner gold set is still open. Then U7-U9 per decision B.

## 2026-12-10: vision measurement, M1 done (harness, freeze, preflight PASS, reviewed)

- **Freeze** `2068594e40`, before any Q-F run:
  - 16 captured questions, 14 of them with page gold (Q-C). The design census was corrected from 17/12 to the file's
    16 questions and 15 doc ids.
  - 7 TCM eval questions and the tcm-007 anchors.
  - 3 × 20 lead questions from a seeded page sample.
  - All 83 embeddings are stored (`res/emb`; encoding is byte-identical).
- **Harness** (`audits/vision_measure_20261210/harness.py`, `run_harness.sh`):
  - It runs in a throwaway app-image container with the api mounts read-only, through a read-only Qdrant transport
    (now gated).
  - The encoder is the model object, never `LLMBundle`.
  - R-a uses the unchanged `load_query_modules()`. There is no `vision_sidecar/` edit.
- **Preflight PASS on all three datasets:**
  - R-a = (b) key for key, and R-b passes.
  - The page base holds (Bensky p.1110).
  - Relation rows and `mom_id` are 0.
  - (c) TCM takes 5.4 s.
- **Fact for M3:** fused@20 is the vision candidate set by RRF arithmetic (`search.py:1413-1444`), and `page_sparse`
  is recorded as unknown (`record.md`).
- **Review:** sol (`review_m1_harness_sol.md`) came back Codex REVISE, Claude ACCEPT WITH FIXES. Fixes #1, #2, #3
  and #6 are folded and verified; #4, #5 and #7 are NITs.
- **Next:** M2 (`run_harness.sh run`, then `summarize`), then the M3 report. The operator's corner gold set is still
  open.

## 2026-12-10: vision measurement, M0 done, design r2 (still no harness code)

- **M0** `audits/vision_measure_20261210/inputs/m0_enum.md` (`3a1c28a84`, plus an addendum) found that the shape
  differs from r1:
  - X1: the probe and query workers send fork output to /dev/null, and Go keeps only its grammar lines from stderr.
    The INFO candidate log cannot be collected.
  - X2: the eval job returns no page list, and the lab eval store is empty.
  - X3: `EvalTopK` is a template value.
  - Optional lanes: TCM has the visual-graph append enabled but inert (0 relation rows). `page_sparse` is configured
    on all three datasets, but whether it loads is unverified. `retrieval_by_children` is inert (0 `mom_id`).
- **Design r2:**
  - The F5 reference is R-a: the vendored `_vision_branch_candidates` in a sibling container, with its substitutions
    listed. It proves fixed-input equivalence only.
  - The live check R-b is set membership by (doc, page), without order.
  - The fused entry point is E-a: `/retrieval` as the owner, `page_size` 20, `top_k` at the default, threshold 0,
    weight 0.3, no rerank.
- **Review:** the sol round-2 review (`review_m0_r2_sol.md`) came back Codex REVISE, Claude ACCEPT WITH FIXES. F1-F8
  are folded, and the cap is used. The remaining risks recorded in design r2 bind M1.
- **Next:** M1 harness plus preflight, per the design. The operator's corner gold set is still open.

## 2026-12-10: first `vision_rag_goal.md` measurement, design r1 (no code yet)

- **Design** `audits/vision_measure_20261210/design.md` r1 (`e76b93a99`). Sol r1 returned REVISE with F1-F9
  (`review_design_sol_r1.md`); all nine are folded, and the lead checked F1, F2, F5 and F8 at the code.
- **Census** (qdrant-go and `fork_dataset_profile`):
  - TCM, Psychology and music run 2 stages: `vision_dense` prefetch 128 → `vision_late` top 20.
  - None has `vision_global`, quantization or token pooling. The goal's "detail loss at storage" question therefore
    does not apply to these three datasets.
  - TCM holds 16,267 page points and 254,206 region points.
- **Labels:** prod's citation-feedback journal (read-only) gives 118 `correct` page labels on 17 lab questions. All
  their doc ids exist in the lab. tcm-007's 0.5 is an answer-stage metric, which the lab cannot reproduce.
- **Next:**
  1. M0, the enumeration, gets its own review.
  2. Then the harness (M1) and the runs (M2), then the report (M3).
  3. The corner gold set is an operator item.
  4. U7-U9 follow the report.

## 2026-12-10: RC-579 agent-template seed unit done and deployed (binary `68370bfe…`)

- **Plan** `audits/rc579_agent_seed_20261210/plan.md` (r1; sol plan review: 7 findings, all folded). **Fix**
  `c69630d21` (fast-forwarded into `spike/go-qdrant-rc1`; sol diff review APPROVE, no findings).
  - `migration.migrateForkSteps` seeds `canvas_template` last on every `--migrate`. No readiness term.
  - The seeder skips non-catalogue files (RC-636, upstream defect: `compiler.json` became an `id ''` row).
  - The api binds `internal/agent/templates` read-only.
- **Tests:** unit pins and four mutants through `inputs/u3/wp17run.sh` (the merged-tree runner; `build-u2adm` cannot
  build post-v1.1.0 trees). The MySQL lock test passes. `TestSingleProcessStartupAndShutdown` skips without
  `RAGFLOW_SINGLE_PROCESS_TEST_CONFIG`: UNVERIFIED.
- **Deploy 17:36Z:**
  - Backups `ragflow_go-pre-rc579-20261210T173623Z.sql` and `ragflow_server.pre-rc579-20261210T173623Z` (= `607ad247`).
  - `--migrate` twice: `"count": 15`, `15, 0`, same id set; gallery 15.
  - F7 and F22 PASS, retrieval 30/30/30, log scan 0, 0 restarts. Evidence: `audits/rc579_agent_seed_20261210/res/`.
- **Rollback:** install `backups/ragflow_server.pre-rc579-20261210T173623Z`, revert `c69630d21` (or drop the api bind),
  recreate api, ingestor and admin with `up -d --force-recreate`. The 15 rows are harmless to the old binary.
- **Standing rule:** a lab deploy that changes `internal/agent/templates` runs `--migrate`.
- **Next:** U7-U9 per decision B (PLAN U14 row and §8), with the first `vision_rag_goal.md` measurement before them.

## 2026-12-10: WP17 U13 and U15 done; v1.1.0 is merged into `spike/go-qdrant-rc1` and deployed

- **U13 (deploy of the merged binary) DONE.** Record: `audits/wp17_merge_plan_v110_20261207/inputs/u13/checklist.md`.
  Gate row 6b fixed RC-625. It also fixed the compile half of RC-579; the agent half is a recorded gap (operator).
- **U15 merge-back DONE.**
  - Merge `fef4c4e5d`: no conflict, and the two branches touched no common file.
  - Gate row 6b carry `7e750daf8` in `docker/compose.go-app.yml` (sol r1 APPROVE).
  - Recreate on the main compose file only. F7 and F22 PASS, retrieval 30/30/30, log scan 0.
  - wp17 worktree removed; branch kept. Record: `audits/wp17_merge_plan_v110_20261207/inputs/u15/record.md`.
- **The code freeze is over.** The lab runs binary `607ad247…` and web `dist-ffdf1d59b`, both builds of the merged
  code. Rollback now needs a revert of the merge (record §"Rollback after U15").
- **Next:** the RC-579 agent-half seed unit (plan first), then U7-U9 per decision B.

## 2026-12-10: WP17 U14-V done; final SHA for U13a is wp17 `ffdf1d59b` (docs-only after `fde54cfcd`)

- **Six engine-delete sites** (L108 "SUSPECTED"): no gap.
  - `writer.go:1150` and `:1967` stop at the qdrant engine-type gate.
  - The wiring site `:635` stops at its caller's refused `Search`.
  - `writer.go:1979` and `:2006` are refused by key in the bounded `parseChunkCondition` before HTTP.
  - `pipeline_executor.go:967` is unreachable for fork-profile documents (`ingestion_service.go:1520-1526`).
  - Every site returns its error.
  - Record: `audits/wp17_merge_plan_v110_20261207/inputs/u14/u14v_lead.md`.
- **Diff check** of every U14-D/U14-F doc hunk, by section: four read-only agents (`verify_diff_{a,b,c,d}_fde54cfcd.md`),
  each non-HOLDS row adjudicated at the code.
  - Fixed in `001eaf238`: L30 (a false fork-step column sentence), L41 (two steps placed in `RunMigrations`, they run
    in `MigrateLegacy`), L108 Q-TT, and the L18 `PLAN.md:717` and L108 R09 cites.
  - The post-review U14-D hunks (`1e460aeab`, `c7ad78c3c`, `0e2a67c02`) and the `cite_check.py` patch were re-read;
    apart from L30, they hold.
- **Review:** sol r1 on `001eaf238`, APPROVE WITH CHANGES (2 Low, wording); fixed in `ffdf1d59b`.
- **Cite check** re-baselined: `cite_check_*_ffdf1d59b.md`, identical rows to `0e2a67c02`/`fde54cfcd`.
  `build --go` not re-run (no code change since `3f93dc0a1`, green there).
- **Next:** U13a waits for the operator's U10 answer (amendment §11 gaps F1, F3, F4).

## 2026-12-10: WP17 U14-F done (RC-619 fixed in wp17, tip `fde54cfcd`); next is U14-V

- **Fix:** wp17 `3f93dc0a1` and `fde54cfcd`. The bounded qdrant `Search` accepts `{doc_id}` plus a `kb_id` that
  repeats the one dataset. It drops that `kb_id` and sends the plain `{doc_id}` scroll (`searchFilter`; the
  oracle's merged condition). `parseChunkCondition` is unchanged. Rebase prompt: L17 clause and L108 "RC-619".
- **Order followed:**
  1. Red pins on the unfixed tree: router, delete, keep-file, re-parse (`inputs/u14/u14f_red_pins.md`).
  2. The enumeration of every changed request shape on the bounded surface (`u14f_enumeration.md`, sol r1 REVISE,
     text only), committed `456146363` before any code.
  3. The design (`u14f_design.md`, sol r1 REVISE on pins; the `kb_id` check moved into the `Search` gate).
  4. Code, pins, and mutants M1-M7 each killed.
  5. The sol r1 diff review: APPROVE, 3 Low. Two were applied in `fde54cfcd`; finding 1 is recorded as an accepted gap
     in L108.
- **Checks on `fde54cfcd`:**
  - `wp17run.sh test ./internal/engine/... ./internal/service/document/`: all ok; the re-run after the review fix
    was `./internal/service/document/` ok;
  - `build --go`: ok on `3f93dc0a1`. The later commit changed only a test file and the rebase prompt, so the build
    was not re-run;
  - `--api`/`--ingestor` help prints; LLD 20.1.8.
- **Register:** RC-619 settled as **A, FIXED in wp17**, not deployed; U13's smoke still has to show fork delete and
  re-parse on the lab. **RC-620** (C, pre-existing at BASE) is new: delete purges the fork output before its last
  fallible engine reads.
- **The knowledge-compile reader (`reader.go:249`) needed no pin.** It is not reached on qdrant, because the rebuild
  stops at the `datasetStructureSupported` gate. The enumeration review corrected the earlier "delete refused"
  reason to that gate.
- **Process slip:** one import line in a wp17 test file was added with a shell script instead of Edit, before the
  first commit. The content was reviewed in the diff review.
- **Re-authored** (a prod gate run had written `[user] Rebase Test` into the shared `.git/config` from about 07:30Z
  to 08:30Z; the prod session's report). The commits were rebuilt with `commit-tree` (same trees, messages and dates),
  and each branch was moved with a guarded `update-ref`. Old → new:
  - wp17: `a8eb53e02` → `3f93dc0a1`; `3dcf0785a` → `fde54cfcd`.
  - main: `785c4213a` → `d2a0e03af`; `096130faa` → `6f9917c2c`; `51b097ede` → `456146363`; `6144a63a1` →
    `2adde7abb`; `b6e858aa4` → `9bb0c8219`.
  - The review records and handover 10a keep the old IDs as written.
- **Records review** (the binding gap from handover 10a): `review_u14f_records_sol_r1.md`, sol, REVISE on the
  records only. F1-F7 were applied.
  - The U13 RC-619 smoke now names re-parse with `delete` true, a successful opposite-status toggle and the exact WARN
    string, because as first written it could pass without exercising the fix.
  - The RC-617 preflight checks in `information_schema` whether `database_version` exists.
  - RC-620 covers every fatal step after the purge, keep-file included.
  - RC-619's upstream commit is `15b2c78885`, not `a18c60ba1` as the 2026-12-10 U14-R checkpoint below says.
  - F8 (keep-file as its own smoke step) was declined with the reviewer's reasoning.
- **Next:**
  - **U14-V** (read-only) on `fde54cfcd`. The cite-check baseline moves to the new tip.
  - Then the U13a gate (the operator's U10 answer).

## 2026-12-10: WP17 U14 records done (U14-T, U14-C, U14-D, U14-R); RC-619 found; next is U14-F, then U14-V

- **RC-619 (A-candidate, merge-introduced, gates U13a):** the U14-R sol r1 review (finding 1, lead-verified at the
  code) found that upstream `a18c60ba1`'s `VisitChunkGroups` adds a `kb_id` key that the bounded engine refuses.
  Deleting or re-parsing a fork-profile document therefore fails after the fork purge. New unit **U14-F** (PLAN §7)
  comes before U14-V and U13a. The "no class changed" statement below covers only the existing rows.

- **wp17 tip `0e2a67c02`** (branch `wp17/merge-v110`). U14-T `71a56c403`, `c2aabebc2`; U14-C `b69712df5`,
  `3bc93af1a`; U14-D through `0e2a67c02`. Records: `audits/wp17_merge_plan_v110_20261207/inputs/u14/`
  (`report_docs.md`, `report_tests.md`, `report_comments.md`), sol r1 reviews and dispositions in the PLAN dir.
- **U14-R (register, main checkout):**
  - RC-617 is new, class C, from a read-only lab MySQL probe: the database has no `database_version` table, so U13's
    first `--migrate` runs the baseline. The U13 row now has the preflight that re-probes it.
  - RC-618 is new, class C (test-only).
  - RC-68 is re-scoped: the Go residual is connector-internal skips (WebDAV, sitemap, Slack and others; table
    `inputs/u14/rc68_connectors.md`). It stays B in P-SYNC.
  - RC-494 is narrowed (the fork STOPPING sweep under the lease).
  - RC-614 gains the non-DeepDOC cite.
  - The seven U6 rows have answers, `inputs/u14/u14r_facts.md`: RC-499 is no, the other six are yes. No class
    changed, so U13a gains no gate.
  - PLAN: the U14 row's DONE line and the §8 F1 nil-engine branches (W12/C4).
- **Named for the next re-vendor:** the vendored-file cites in `go_lab_rebase_prompt.md` that moved with the U0
  re-vendor (L9, L18, L19, L25, L26, L31-L34, L37, L99; `review_u14d_sol_r1_dispositions.md` "All sections") get
  their cite pass in the next re-vendor, not in WP17.
- **Process slip:** one two-cite fix in the register was made with `sed -i`, against the shared-file rule. The
  change was exactly those two cites, and every other edit went through Edit.
- **Review:** `review_u14r_sol_r1.md` (sol, REVISE). Finding 1 became RC-619. Findings 2-12 (wording and cites) were
  applied in the same commit; see `review_u14r_sol_r1_dispositions.md`.
- **Open:**
  - U14-F, the RC-619 fix;
  - U14-V, read-only on the final tip, including a re-read of the post-review hunks;
  - the operator's U10 answer (merge with F1, F3, F4 as gaps, or continue), which gates U13a;
  - then U13 and U15.

## 2026-12-08: WP17 step 2, U3 layer 7 C46 web (D1 wiki history) staged and reviewed; next is the rest of U3

- **C46** re-adds the wiki page version history in the lab. Upstream `753c8f94e` moved it to enterprise; C46 ports
  it from `753c8f94e^` into lab-named modules and seats it by a direct import in `llm-wiki-view.tsx`. The ee-stub is
  byte-identical to the tag. Go gets wire-fixture goldens.
- Rounds, all staged in the uncommitted merge:
  - Round 1 (`u3-c46` = `6d3fa0737`): the port.
  - Round 2 (`u3-c46b` = `0b0731e38`): a left-panel select counter, which restores HEAD's and prod's
    clear-on-select.
  - Round 3 (`u3-c46c` = `25d86a3b0`, tree `ddc7d3a6d`): fixes from the Neon diff review r1.
    - The version is cleared during render, not in an effect. This was a C46 regression; its pins were red first.
    - The `/documents` pin.
    - RC-576 (B): the late-save guard.
  - Every round has pins and scratch-copy mutants, and every mutant is red on a named test.
- **Lead gate on `ddc7d3a6d`:**
  - jest: the red set == the known 32 tag-stale tests, and all 6 C46 suites pass;
  - tsc: only root A's 5 lines are new;
  - the ee-stub, handler, Go and `llm-wiki-view.tsx` gates hold (raw `/usr/bin/git`, `l7/c46c_lead/gates_git_raw.log`).
- **Reviews:**
  - design: Neon r1 and r2;
  - diff: Neon r1, SHIP WITH CHANGES, 4/4 valid;
  - fix diff: Neon r2, SHIP. The cap is reached. The test-only pin gaps N1-N3 must be closed before the U3 diff
    review.
- **N1-N3 closed (unit d, test-only):** `u3-c46d` = `cbe352275`, tree `a8806fc13`.
  - Pins: F2d-f, R2 strengthened, L1 with two documents, D1/D2.
  - 25 mutants plus 2 identity controls (green). Each mutant is red on a named test, and the lead read the kill
    lines. Every c46c kill still holds.
  - Lead gate: jest red set == the known 32; tsc lines identical to c46c's.
- **Register:** RC-576 (B, lab FIXED, production carry-over written). The numbering split with the other lab session
  is in handover 08u.
- **Records:** `audits/wp17_merge_plan_v110_20261207/inputs/u3/report_c46.md`, `review_c46_*`. Briefs and logs:
  `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/`.

## 2026-12-08: WP17 step 2, U3 layer 7 (web) rounds 1, 2a and 2b staged; next is round 2c, then C46 web

- **Lock:** the reviewed `web/package-lock.json` (`e0aeecf4…`) is staged (snapshot `u3-l7a` = `a37eb0f5e`, tree
  `d2e4d21b2`).
- **Round 1** (enumeration, read-only): found five merge regressions that jest missed or masked:
  - the `buildModelValue` import was lost;
  - duplicate Save in the upstream create dialog;
  - empty VLM picker;
  - raw locale keys on the fork settings page;
  - the slider `disabled` precedence.

  It also found the tag's tenant-hook rename in fork-profile and the C46 wiki-history enumeration. The 11 web
  dropped-line rows are explained, and the three "lost fork UI" rows are not lost.
- **Round 2a** (harness changes and tag renames; `u3-l7r2a` = `2e68808b8`) unmasked the lab suites. The D1-D4 and
  enrichment cases pass. The 14 tag-red suites are STALE-TEST.
- **Round 2b** (`u3-l7r2b` = `446714245`, tree `b19816d79`) fixes the five regressions. Each fix has pins red before
  the fix and scratch-copy mutants. There is a new Go golden `internal/entity/testdata/model_type_names.json`
  (`TestModelTypeHumanReadableGolden`) that the web tests read. C28, C43 and C44 close; C29 had nothing left.
- **Lead gate on `b19816d79`:** jest 32 red, all on `inputs/u3/web_known_red_tag_v110.txt` (32 tag-stale tests;
  HEAD was 237/237 green, so this is an operator gap for the U3 DONE). tsc lines not in HEAD ∪ tag: only the tag's own
  remark TS2322 (Q-4). The Go golden passes.
- **Register this session:** RC-569 (D), RC-570 (C), RC-571 (D), RC-572 (C; to be fixed by prod R3) from prod's R3
  plan relay (`9cdaddb01`).
- **Record:** `inputs/u3/report_layer7_r1.md` (rounds 1, 2a, 2b, rulings). Briefs and logs:
  `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/`.

## 2026-12-08: WP17 step 2, U3 layer 6 (`cmd`, `server`, repo-level) staged; next is layer 7 (web)

- **Layer 6 is staged.** Every pin has a red mutant. `./cmd/...` now compiles and is green.
  - Tree `bdfb96c07`, snapshot `refs/wp17/u3-l6r4` = `4b03a468e`; 15 files, +628/−213 against `974747904`. It
    supersedes `u3-l6` = `4831542d0` (tree `f0db0968d`): round 4 added the G1-c standalone-refusal pin.
  - The items:
    - C2 (test half);
    - C4, with the `main` pins re-targeted to `runServer`;
    - P-M6c (cmd half, a source-shape pin);
    - `ServerTypeStandalone` in `checkForkMode`;
    - the dead enrichment-verdict files deleted;
    - the C5 readiness pins through `NeedsMigration`;
    - the heartbeat starter `StartAdminHeartbeat` at the four sites (HEAD's body; Warn + nil instead of Fatal on a
      failed address lookup);
    - C8 `--init-superuser` dropped from compose, with a flag sweep.
- **Gate:** on `bdfb96c07`, `cmd` unit is ok (lead) and the `cmd`/`server`/`migration` compile is ok at all four tag
  sets (implementer). Lead re-run on `f0db0968d`: no-tag compile 165 ok, no FAIL; unit `-v` of `cmd`, `server`, `migration`,
  `syncer` and `buildguard` all ok.
- **Review:**
  - agy Neon r1: SHIP WITH FIXES (pin robustness and the heartbeat doc). Fixed in round 3.
  - Neon r2: SHIP WITH FIXES. Its Low residuals are recorded as gaps binding on the U3 diff review (the cap was
    reached).
  - Records: `review_l6_neon_r1.md`, `review_l6_neon_r2.md`.
- **Ruled:**
  - Chatter needs no retrieval adapter (it forwards over REST; agent channels use the API's fork adapter).
  - The repo-level dropped-line rows are explained.
  - `--port` is G1-d (U11).
  - 3e (b): no defect. 3e (a): RC-565.
- **Register this session:** RC-565; RC-566 (C), RC-567 (C), RC-568 (D) from prod's R3 relay; prod C3-F5 Phase B
  LIVE (on RC-488); RC-484 extended (P9); RC-566 M0 counts.
- **Record:** `inputs/u3/report_layer6.md`.

## 2026-12-08: WP17 step 2, U3 layer 5 round 3e (BG-PY) staged; next is layer 6

- **3e is staged.** The 14 comments flagged by `tools/buildguard` are reworded to name the module, symbol or role
  instead of a Python-tree path (ruling Q-BG). The guard file is unchanged, and buildguard is green.
  - Tree `974747904`, snapshot `refs/wp17/u3-l5r3e` = `5083d9d7a`. This snapshot supersedes `632851f08`
    (tree `970356eb5`); the change is the Neon wording note.
  - 13 files, +20/−18 against `ff6a7d605`, comment lines only.
- **Gate:** no-tag compile 164 ok plus the known `cmd` `HelpFlag` FAIL; integration-tag compile of `forkquery/route`
  ok; buildguard rc 0.
- **Review:**
  - codex sol, regular tier: one Low finding, fixed (`file_commit.go:42`).
  - agy Neon (the default reviewer): SHIP, with one Low note, fixed (`citation_text.go:27`). Its record is
    `review_l5r3e_neon_r1.md`.
  - Two comments were stale before this round and are carried unchanged: the `auth.go` beta branch, and the
    `chat_duplicate_ids_test.go` non-str ids that the vendored `chat_api.py` now rejects.
  - Both are on the rest-of-U3 list.
- **Still red, owned elsewhere:** `cmd` `HelpFlag` (layer 6).
- **Record:** `inputs/u3/report_layer5_r3e.md`.

## 2026-12-08: WP17 step 2, U3 layer 5 round 3d (parser D3b, ingestion/task fixture) staged; next is round 3e

- **3d is staged**, each pin with a red mutant. Tree `ff6a7d605`, snapshot `refs/wp17/u3-l5r3d` = `6e39f64a6`;
  9 paths, +144/−1 against `df1d2922e`.
  - **Production:** D3b restores `deprecatedHTML4Excel` and its three spreadsheet call sites, plus the migration
    comment. Pins: a 12-cell log-capture test and HEAD's two wire tests.
  - **Tests:** the wiki-vectorless pin gets one valid active plan, and its store-refusal mutant is red with the
    store's 404.
- **Lead rulings:**
  - Q-HL is closed as take-upstream. The migration's tables never feed the fork parse's config
    (`forkrun.PlanConfigs`), so the hyperlink keys stay out.
  - G1 is accepted: the wire tests have no killing mutant without new production code.
- **Lead checks:** re-ran the unit tier of `parser/parser`, `ingestion/task` and `dao` (all ok), and one mutant (red
  on its own cell only).
- **Still red, owned elsewhere:** `cmd` `HelpFlag` (layer 6); `tools/buildguard` 14 rows (3e).
- **Record:** `inputs/u3/report_layer5_r3d.md`, with the lead rulings.

## 2026-12-08: WP17 step 2, U3 layer 5 round 3c (handler, agent, admin) staged; next is round 3d

- **3c is staged**, each item pinned and each mutant red. Tree `df1d2922e`, snapshot `refs/wp17/u3-l5r3c` =
  `ea5dcfec0`; 7 paths, +193/−58 against `8f4b32441`.
  - **Production:** C1 (`DeleteDocumentGraph` reads the dataset through `datasetOwner` again, so P-M1 passes) and
    C23 (`forkBody` is nil on a channel turn, at both completion calls; go/ast pin).
  - **Tests:** R3-2 (Dify subtests), R3-3 (`Sys["tenant_id"]`), Q-TN (U+2018 in the tag test), RV-4 (b)
    real-validator cell (integration, never run yet), R3-6 mutant (tripwire reach shown).
- **Lead ruling:** RV-4 (a) closed as covered by the existing dispatch and raw-request tests (two return mutants red).
- **Lead re-ran** the three packages' unit tier (all ok) and one C23 mutant (red on its own cell only).
- **Still red, owned elsewhere:** `cmd` `HelpFlag` (layer 6); `ingestion/task` (3d); `tools/buildguard` 14 rows (3e).
- **Record:** `inputs/u3/report_layer5_r3c.md`, with the lead rulings.

## 2026-12-08: WP17 step 2, U3 layer 5 round 3b (`ingestion/service`) staged; next is round 3c

- **All 3b items are staged**, each pinned and each brief mutant red. Tree `8f4b32441`, snapshot
  `refs/wp17/u3-l5r3b` = `47846d666`; 9 paths, +442/−23 against `f7dd760d8`.
  - **Production:** C17 only. `runForkDocument` returns `apply`'s error before the vision stamp; a go/ast pin
    guards it.
  - **Tests:**
    - Q-TT: `forkmodetest.Off` in three tag tests.
    - DR: two lab cells, for "no profile" and "unreadable profile".
    - R3-4: an owner on the test's own kb.
    - R3-5: the done-gate counter is narrowed to the gate's lock. The trace shows that the extra lock is
      `insertEventOnDB`.
    - DZ-a/b, DL-1 and C20: new pins, with C20's four cells made branch-deterministic. DL-2 is covered by a tag test.
- **Lead decisions:**
  - The DR nil-DB panic is a finding only, because CE's `OpenChunkIDs` stub leaves `dropped` empty.
  - Q-C17 is re-keyed: the error ends the task FAILED and the sweep purges it; it is not redelivered.
- **Lead re-ran** the three packages' unit tier (all ok) and one C20 mutant (red on its branch cell only).
- **Still red, owned elsewhere:**
  - `cmd` `HelpFlag` (layer 6);
  - `handler` Dify ×2 and P-M1, plus `admin` and `agent/retrievalbridge` (3c);
  - `ingestion/task` (3d);
  - `tools/buildguard` 14 rows (3e).
- **Record:** `inputs/u3/report_layer5_r3b.md`, with the lead rulings.

## 2026-12-08: WP17 step 2, U3 layer 5 round 3a (wiring) staged; next is round 3b

- **All four wiring items are staged**, each pinned and each brief mutant red. Tree `f7dd760d8`, snapshot
  `refs/wp17/u3-l5r3a` = `c5e410839`; 15 paths, +576/−16 against `fdab4acb0`.
  - **C46:** HEAD's four file-commit route groups and `server.go` wiring are back; the pin runs on the real router.
  - **F-1:** agent tools and the agentic-RAG bridge get the fork retrieval on the one adapter bootstrap registers
    (`AgentServices.RetrievalAdapter`, `wireForkRetrievalEntries`). The ingestor stays fail-closed.
  - **D1-H:** the handler's best-effort page-edit commit is back, with three cells.
  - **D1-KC:** `recordWikiPageCommits` is back beside the tag's recorder. `knowledge_compile` and `server/api`
    compile and pass, with no probe overlay.
- **Lead re-ran** the no-tag compile and the five pins.
  - The only FAIL is `cmd/fork_abstain_test.go:41`: the tag's `HelpFlag *bool`, pre-existing, now a layer-6 item.
- **Recorded gaps:**
  - `f1-c`, the `NewAgentServices` assignment, is unpinned. The U3-end API smoke covers it with one agent retrieval of
    a fork dataset.
  - A collision in an `ee` build cannot be shown in CE.
  - The binary `--help` check needs the app image, because host glibc is too old.
- **New routed items:**
  - `server/bootstrap` `TestWorkflowRetrievalUsesSharedDatasetEmbedding` goes to 3b's Q-TT.
  - The chatter mode registers no retrieval adapter: a layer-6 finding.
- **Record:** `inputs/u3/report_layer5_r3a.md`, with the lead rulings.

## 2026-12-08: WP17 step 2, U3 layer 5 unit R3-7 (read-only); next is round 3a

- **The read-only unit compared HEAD `72032afa8` with the snapshot `96aef0d42`.** It covered the production callers of
  the kept capabilities (D1, D3b, and the D7 heartbeat), 133 symbols over a fixed diff spine. Its control rediscovered
  all three known rows (D1-H, D1-KC, the D3b comment).
  - **Lost:** one comment only, no behaviour. The tag's wording stays (AGENTS: no history wording).
  - **Every other dropped reference** is covered by Q-D1H, D1-KC, Q-C46, Q-D3b/-2 or G1, or moved.
  - **All 128 pattern-only sweep lines were read**, and none is unexplained.
- **Outside the symbol set**, each removed by upstream (lead-verified with `git log -S`/`grep`):
  - `materializeDetachedMerges` (`46a8dfe41`): take upstream;
  - the `analyze_hyperlink`/`hyperlink_urls` migration keys (`64bc9f3f4`): **open (Q-HL)**. No Go reads them, but the
    vendored sidecar `naive.py` does. 3d first settles whether a canonical mode reaches that code;
  - `TestBatchUpdateDocumentStatusRetainsPartialFailure` (`60d466f44`): D8.
- **Binding on C46 (layer 6):** the lab heartbeat starter builds a local `AdminClient`, because
  `service.AdminServiceClient` no longer exists in the tree.
- **No new restore item.** Round 3a stays as ruled: F-1, C46, D1-H, D1-KC.
- **Record:** `inputs/u3/report_layer5_r3_7.md`, with the lead rulings.

## 2026-12-08: WP17 step 2, U3 layer 5 rounds 1-2 (enumeration, compile fixes); next is R3-7, then round 3

- **Round 1 (enumeration only):** 10 layer-5 packages did not build, one of them in production code
  (`handler/dataset.go`: the dropped `time` import and C16). The rest was tag test-signature drift plus C24-tail,
  C40, C41 and C6. 127 of the 129 compiling packages were green.
- **Merge losses found that no earlier record had:**
  - D1: `knowledge_compile`'s `recordWikiPageCommits`, and the handler's page-edit `RecordPageEdit`;
  - D3b: the `html4excel` warning and its pins;
  - the tag's `buildguard` Python-comment guard fails on 14 lab comments.
- **Round 2:** the compile fixes are staged (26 paths, tree `fdab4acb0`, snapshot `refs/wp17/u3-l5r2` = `96aef0d42`).
  - The lead re-ran the no-tag compile: 159 `ok`.
  - Red by design until round 3a: `knowledge_compile` (D1-KC) and `server/api` (F-1, the tag's bootstrap
    retrieval adapter).
  - Part B lists 14 test failures with their root causes: D4/D8 identity and fixture failures, the done-gate lock
    counter and two tag tests that read the fork table with fork mode unset.
- **The dropped-line sweep is blind to base lines the tag deleted.** R3-7, a read-only unit keyed on lost production
  callers, comes before the restores.
- **RC-564: lab class A (provisional) → C** (register `29b7fa336`): there is no census row, and lab Qdrant reads
  inside the lock with `wait=true` writes.
- **Records:** `inputs/u3/report_layer5_r1.md` and `report_layer5_r2.md`, each with the lead rulings.

## 2026-12-08: WP17 step 2, U3 layer 4 green (`service/*`); next is U3 layer 5

- **Layer 4 ran in six implementer rounds:**
  - an enumeration round first;
  - 4a: dataset, nlp, chunk, and the document production unblockers;
  - document and file, which needed a stop, a failure enumeration and two fix rounds.
- **The lead re-ran:**
  - `service/...` unit tier: 16 `ok`, 5500 PASS, 0 FAIL;
  - MySQL tier for `dataset`, `document` and `file`: `ok`, P-M2b and P3 included;
  - tagged compiles (`integration`, `manual`, `e2e`): clean.
- **Every new pin has a killed mutant.** One survivor is recorded (C45-init, the global query builder).
- **Merge breaks found and fixed:**
  - the DX lock order in `deleteDataset` (documents are deleted before the task lock, L18);
  - DK: both folder-row updates now leave the knowledgebase transaction;
  - C12-b's lock in the mapped branch;
  - the tag's shared SQLite test DSN, which truncates `user` on a re-migrate. The lab's `setupServiceTestDB` gets a
    per-call counter.
- **New register entry RC-564** (pre-existing in lab Go and upstream Go): a batch metadata update reads by search and
  replaces wholesale, so a stale search drops keys. HEAD's pin passed only because of its merging fake engine.
- **Snapshots:** `refs/wp17/u3-l4a`, `u3-l4b-pre`, `u3-l4b-unit` and `u3-l4` (= `1d6344cd9`, the current one). The
  merge is still uncommitted.
- **Records:** `inputs/u3/report_layer4_r1.md`, `report_layer4a.md`, and `report_layer4b_r3.md` to `report_layer4b_r6.md`.
  Each holds the rulings and the U14 behaviour changes.

## 2026-12-08: WP17 step 2, U3 layers 1-3 green; next is U3 layer 4

- **The merged tree did not build in the old environment.** It needs Go 1.27.4, office_oxide 0.1.17 and pdf_oxide
  0.3.78. The new root is `build-wp17`, and the cached toolchain sits on `PATH`. The runner is
  `inputs/u3/wp17run.sh` (`build`, `test`, `mysql`). Digests and method: plan §8 "U3 environment".
- **C10 is closed.** The h5 probe drop stands. HEAD's storage-check test became obsolete because of DX-u (post-commit
  cleanup), not because of h5.
- **The web lockfile staged in U2 lacked the peer deps** (the host's `legacy-peer-deps=true`). It was regenerated as
  `e0aeecf4`, with the install in `ragflow-go-lab/web/deps-e0aeecf4`. Layer 7 stages it.
- **Layers 1-3** (entity…storage; dao, engine, migration; top-level service) are green. The lead re-ran each, and the
  MySQL tier ran for the migration, P17 and user-delete pins. Every new pin has a killed mutant.
- **Snapshots:** `refs/wp17/u3-l1`, `u3-l2`, `u3-l3pre` and `u3-l3`. The merge is still uncommitted.
- **Records:** `inputs/u3/lead_log.md` and `report_layer{1,2,3}.md`. New behaviour changes are listed in plan §8 "U2
  done".

## 2026-12-08: WP17 step 2, U2 conflict resolution done; next is U3

- **The re-merge reproduced the trial exactly** (`git merge --no-commit --no-ff v1.1.0` on `72032afa8` in
  `ragflow_go-wp17`): 117 paths and 262 hunks, with `hunks.tsv` identical.
- **Overrides:** the lead's table (`inputs/u2/overrides.md`) applied §1's final rulings over the provisional res
  rows: D2, G1-a(b), G1-b + A8, G1-c, D6, D1, DS, DA, DX-u, DC, DM and G4.
- **Resolution:** one implementer resolved every marker in 9 layer rounds. The lead re-ran each layer check and
  accepted the decisions the rulings did not cover; each is listed in its layer report.
- **DONE check:** 0 unmerged paths, 0 marker lines, `--cached --check` clean, 117/117 checklist rows.
- **Not compiled or tested yet; that is U3.** The merge is staged and not committed. The edits outside the hunks live
  only in the index.
- **Records:** plan §8 "U2 done" and `inputs/u2/report_u2_done.md` (which consolidates the U3 order).

## 2026-12-08: WP17 step 2, U0 pre-merge pins done; next is U2

- **Trial merge aborted** in `ragflow_go-wp17`. U0 is committed as `4cb5c984b` on `wp17/merge-v110`, on top of the
  code base `5df5bd9ce`.
- **Pins:** seven lab-only test files cover P-M1, P-M5, P-M2b (MySQL), P-L6b, P-M6c (MySQL) and a new M6 purge pin.
  The M6 purge guard had none: the package stayed green without it.
  - 32 mutants are red on the final set.
  - The lead re-ran every pin (MySQL 3/3) and two mutants independently.
  - The existing-pin row is green on HEAD.
- **Review:** Neon diff r1 returned SHIP WITH CHANGES. All items were applied: surviving mutants fixed, and the doc
  contradictions corrected. Neon r2, on the fix round, returned SHIP; its Low items are recorded gaps. The advisor
  close check added mutants for the 7 M6 sibling guards: all red, no new pin needed. An L13 note is committed in
  `72032afa8`.
- **`go_lab_rebase_prompt.md`:** stale pin names mapped. Invariant text corrected for L13, L18, L28 and L33.
- **Items for later units:** the U3 compile breaks of the integration pins, and the U14 items (L5 body, F-T-2,
  coverage gaps for L21 and L28). Details: plan §8 "U0 done".

## 2026-12-08: WP17 step 2, RV rows reviewed and closed; next is U0

- **Neon r1** on RV-1 to RV-4 (`audits/wp17_merge_plan_v110_20261207/review_rv_neon_r1.md`). The lead verified each
  finding at the code; the outcomes are in plan §8 "RV review r1".
  - **RV-2 flipped:** the fork route's API-token identity becomes `api_token.user_id`. In CE, every writer gives
    `user_id = tenant_id`. On a divergent row, the old identity let the fork route escalate after upstream denied.
  - **RV-1, RV-3 and RV-4** were accepted with changes:
    - RV-3: M3 is gated to the dataset and document kinds;
    - RV-4: `naive` passes the registry alias;
    - RV-1: KG is deleted.
  - Cross-row: U4 attaches `WithIdentity` in `Upstream` and `Shell.serve`.
- **Neon r2 on RV-1 alone** (final, `review_rv1_neon_r2.md`):
  - branch order and placement of the empty 200;
  - an all-documents denominator;
  - disabled documents go through `CheckResource`, then are dropped or refused;
  - `DBStore` queries;
  - `JoinedTenant` binds its own identity.
- The plan's §1 D8, the new §1 L34 row and §7 U4 carry the rulings. The trial merge in `ragflow_go-wp17` is still in
  progress; U0 aborts it.

## 2026-12-07: WP17 step 2, U1 fact checks done; 4 rows go back to review

- **Answers:** in plan §8, "U1 answers". Reports are in `audits/wp17_merge_plan_v110_20261207/inputs/u1/`, from
  four read-only agents plus the lead's DB checks. The lead re-read both sides of every flip at the code. §8 lists
  the answers that are still agent claims.
- **Advisor close pass applied:**
  - §7 gains U13a (binary build and install) and U15 (merge-back).
  - §6.2 gains the D8/RV data counts (all 0 today).
  - RV-1 to RV-4 now carry proposed rulings and flip conditions.
  - RC-68 is narrowed to "absent at the runner".
  - The `delete_all` path is traced.
  - RC-563 is registered (C): the parser-config apply's PK-range lock footprint.
- **Open from U1:** the M3 test-cost count. Its first step is now U4's: run the tag's permission, dataset and
  document tests with both hunks applied.
- **Closed:**
  - R4 EXPLAIN uses the `dataset_id` index (§5).
  - §6.2 marker `v1.0.0.1`; `session_snapshot` is absent and tolerated; 0 rows are touched.
  - D8 on lab data: 0 resources whose creator is not the tenant owner.
  - The `818960c75` guard does not cover the fork PATCH route, so the C29 web guard is not extended.
  - Derive keys, the fork detail `user_id`, `vlm`, the heartbeat receiver (CE at the tag), `AccessScope`, the
    G2a Q3 enumeration and RC-68 (absent in Go).
  - Sweep: 35 of 35 rows, 0 uncovered.
  - Branches: nothing lands before U0, and code is frozen until the merge-back.
- **Binding on U3:** the `user_delete.go` hunk keeps HEAD's documents-then-tasks order.
- **Back to review, one row each:**
  - RV-1: the fork `/retrieval` route has no per-document read check (D8 flip condition).
  - RV-2: the fork route's identity is the token's tenant, while the checker expects the token's creator.
  - RV-3: M3 also needs the CE listing SQL.
  - RV-4: the L34 vocabulary against upstream templates on upstream-profile datasets.
- **Next:** review RV-2, RV-1, RV-3 and RV-4 with Neon, in that order, in one brief that names only those rows.
  Then U0.
- **Constraint:** the trial merge in `/home/jo/rf/ragflow_go-wp17` stays until the RV reviews and any worktree
  reads they need are done. U0 aborts it.

## 2026-12-07: WP17 step 2: merge plan against `v1.1.0` reviewed (Neon r2 APPROVE WITH CHANGES, applied); no hunk resolved

- **Plan:** `audits/wp17_merge_plan_v110_20261207/PLAN.md`; its evidence is in `inputs/` there.
  - Trial merge in worktree `/home/jo/rf/ragflow_go-wp17` (branch `wp17/merge-v110`, uncommitted): 117 paths,
    262 hunks.
  - 11 read-only analyst reports, plus a dropped-line sweep in code.
- **Reviews:**
  - Neon r1: REVISE, 19 findings, all lead-checked and applied.
  - One astra pass on §5 (locks): SHIP WITH FIXES. A3a, A4, A5, A7 and A8 were applied.
  - Neon r2: APPROVE WITH CHANGES. N1-N5 were applied. The review cap is reached.
- **The eight REPORT "operator decisions" went to the advisor**, as `feedback_ask_fable_before_operator` requires.
  The plan rules each one as an assumption that names what would flip it.
  - D1 file commits: keep, as lab code at the call sites, with upstream stubs untouched.
  - D2: Scoring = 1<<10; no lab row moves.
  - D3: WPS dropped. D3b: `html4excel` kept.
  - D4: take the checker, keep the dataset-row lock.
  - D6: adopt upstream, plus a per-site secret check.
  - D7: keep DingTalk, Timeline, heartbeat and pipeline preview; drop Feishu Wiki.
  - D8: adopt the tag's access model. M3 keeps a lab check, and the L29 deviations are recorded.
  - Still the operator's: D5 (report the CE gap upstream), an optional exclusion of pipeline preview, the U12
    reindex, and the lab `--migrate` apply.
- **Defects found that already exist at HEAD**, lead-read and registered as RC-560, RC-561 and RC-562 (all C):
  - user delete against dataset delete, a file/mapping lock inversion;
  - rename against dataset delete, a knowledgebase/folder inversion;
  - the migrate-lock watcher window.
- **Next:** U1, the open fact checks; it needs the trial-merge files. Then U0, the pre-merge pins on HEAD. Then U2,
  which re-runs the merge.

## 2026-12-07: WP17 step 1 closed: delta report against `v1.1.0` (`43ee1ef65`)

- **Report:** `audits/upstream_delta_v110_20261207/REPORT.md`. Neon r1 gave APPROVE WITH CHANGES; all 5 findings
  were valid and applied. Both precedent rulings were confirmed.
- **Verdicts:** all five go-live packages are **WAIT/ADOPT**. There are 26 `replaces` `yes` rows on 21 commits, and
  the trial merge has 117 conflict files.
- **Changed against 12-01:**
  - the P-PARSERS fork lane is no longer upstream-quiet (`ingestion/service/doc_state.go` conflicts);
  - seven capabilities leave CE;
  - one new must-keep: the document-graph delete permission check (`0976cf30e`).
- **Waiting on the operator:** eight merge-plan decisions (REPORT "Operator decisions").
- **Next:** WP17 step 2, the merge plan with an astra review.
- **Gates:** every step 1 gate exits 0, plus `d5_report_check.py`.

## 2026-12-07: upstream GA `v1.1.0` (`43ee1ef65`) tagged; WP17 step 1 (delta rerun) designed, not run

- **Next package:** WP17 prep, the upstream merge to the new GA tag (memory `feedback_merge_only_on_releases`).
  - No A item is open in effect. RC-410's entry says "FIXED and deployed 2026-12-06 (R1)", but the triage A line was
    not moved to DONE, as RC-417's was. That is left for the next session (07t Next).
  - The open B items (RC-68, RC-383, RC-411) sit in packages that the 12-01 delta report put behind a merge.
- **Facts (git):**
  - 716 non-merge upstream commits since `v1.0.0`, 161 of them after the 12-01 head `f4ffbe063`.
  - The trial merge conflicts in 117 files (12-01: 106).
  - `05c239a8c` is in the tag, so RC-555 closes at the merge.
  - `dao/sync_task.go` is identical at the tag. The rest of RC-68's path is left to U6.
- **Design:** `audits/upstream_delta_v110_20261207/DESIGN.md` (r3). Every package row is fully re-explored at the tag,
  and the 12-01 rows serve as the `rescore_diff` control.
  - Neon r1: REVISE, 6 of 7 findings valid.
  - Neon r2: APPROVE WITH CHANGES, 5 of 5 valid, all applied. The design review cap is reached.
- **Tooling:** the 12-01 scripts are copied. Only the `DELTA_TIP` swap is made; the r3 tooling list is not yet
  implemented.
- Register: RC-553 production status set to fixed (prod `4fa452081`, test-only).

## 2026-12-07: P-RC267 closed: U0-U10 deployed in U12, U11b gN e2e PASS, U11 records (U8 converge smoke PASS)

- Plan `audits/prc267_go_plan_20261205/PLAN.md`. Its §7 holds the per-unit review record, amendments and residuals.
- Commits: `u0/revendor` (U0, prod `de13f98db`) and `prc267/go` (U1-U10), merged as `dc7968e27`, which is now
  the lab main (`spike/go-qdrant-rc1`).
- Deploy (U12, `u12_deploy/README.md`): window 16:46:45Z-16:47:15Z.
  - MySQL backup `ragflow_go_20261207T164634Z_pre_u12.sql.gz`; binary `52c0f452…` (LLD 20.1.8, help for all four
    modes); `--migrate` added `vision_generation` to `knowledgebase` and `task`.
  - api, admin and ingestor were recreated, retrieval smoke 3/3 (counts only), and the logs are clean.
  - Rollback (the old binary and the `fcb435cd2` sidecar bytes) stays valid while `MAX(vision_generation)` is 0;
    it is 0 now.
- Live checks:
  - U11b (`u11b/README.md`): a 0-point V7 change bumps g0→g1, g1 takes the ingest, g0 gets no write, retrieval reads
    the g1 point (`vision_hit`), and the dataset delete drops every generation.
  - U11 (`u11/README.md`): a quantization change with points converges in place to int8 at g0, with `vision_hit`
    retrieval and no `RC-357` log line.
  - Every other cell is pinned only.
- Register (main `ca76b4a5e`, `bab860360`):
  - P-RC267 and P-RC267/U0 B entries move to DONE, as do RC-544 and RC-554;
  - RC-267 carries the corrected writer list;
  - new RC-555 (`dialog.top_k` migrate churn, upstream, D), RC-556 (batch delete, C) and RC-557 (U9 W4-class
    residuals, C).
- The 12-06 entries' open items:
  - "Not merged (PLAN D4)": merged and deployed with U12.
  - RC-489's lab pin: on the branch (`rebase_u0/record.md` §5), deployed.
  - The deferred enrichment golden digest: moved to the U0 bytes on the `prc267/go` rebase (`f08e73deb`), after the
    verdict test passed there (`rebase_u0/record.md`).
  - The RC-270 relay: listed in the U0-X record and not re-checked here.
- Open:
  - the relay to prod of RC-332/333's lab rule and of RC-545's amendment (both wait for the operator);
  - prod commits awaited for RC-535, RC-534's rename half, RC-543, RC-545 and RC-553.
- Next: the handover of this session.

## 2026-12-06: U0-X gate run on `u0/revendor`: no class (d) (sol r1 APPROVE WITH CHANGES, applied)

- Commits on `u0/revendor`: `caf0b9cb7`, `6f9e03087`, `4f8278d8d`, `6e707ad8d`. Record
  `u0_revendor_20261206/u0x_record.md`; per-id classes in `u0x/classes.tsv` (1084 rows). Not merged (PLAN D4).
- Before = `411318905` (main checkout), after = `12169f1a9`, per id:
  - sidecar suite (48 modules);
  - forktest over the 649 `tests_required` (batches, lab-services files one by one, trigger alone-runs);
  - Go: 18 sidecar-reading packages plus the 18 importers of `internal/service`;
  - `verify`, `provenance` and pyright (0 errors on both sides).
- Results:
  - The only shared forktest id that changed is RC-270's pin (pass → fail). It is a stale fork pin, test-only:
    `server.py` dropped `MODEL_KWARGS` but still passes the dtype. Relay it to prod.
  - The sidecar changes are (a) U4 slots (counts equal the U4 trial's), (b) U0-P cells passing, and (c) U7/U8
    (`test_canonical_validate`, `test_fork_settings_golden`, RC-357).
  - 33 vanished ids are fork test edits. Each names its commit and owner: `6a21c9db9` RC-267 → prc267 D1 and U7/U8;
    `5013a4380` and `73a32b6b2` inv 318.
  - The 41 new-id failures are environment: unvendored fixtures, and `api.apps`/`manager` in the harness.
- The record adds classes (r), (f) and environment to DESIGN §5; sol r1 accepted them. Gaps:
  - the route modules cannot collect under `--lab-services` on either side (the same limit as R1);
  - three missing fixtures were not predicted;
  - the RC-189/378 prediction (fail → pass) was wrong, because both ids already pass before.
- `CANONICAL.md` line-anchor sweep done: 32 anchors, numbers only (`u0x_anchor_sweep.md`). Stale anchors in
  unchanged files and in Python comments are listed there and not fixed.
- Fired triggers answered in `u0x_triggers.md`, with run outcomes in the record's §2.6. RC-296 and RC-95 are still
  open. RC-489's lab pin is missing; it is binding on `prc267/go`.
- Next: handover `audits/handover_20261206n_lab_next.md`.

## 2026-12-06: U0-G (RC-369 D-A Go mirror) landed on `u0/revendor` (design and code sol r1 APPROVE WITH CHANGES, applied)

- Commits on `u0/revendor`: `ddfc12973` (code, pins, rebase prompt L100 amended + L106), `12169f1a9` (code-review
  record). Record `u0_revendor_20261206/u0g_design.md`. Not merged (PLAN D4).
- `NextThinkDelta` treats every chunk as a delta. The cumulative-prefix check and `lastModelFull` are gone, as is
  the reasoning-tag bookkeeping that existed only for that check.
- Pins C1 (`The`,`There` → `TheThere`) and C2 (`1`,`1` → `11`) cover 12 cells: the unit, the chat sequence on both
  plain paths, and the Ask/AsyncChat/AsyncChatSolo finals. All 12 fail under the restored-prefix mutant. The
  `internal/service` unit run is green.
- Register queue additions: RC-369's lab status (Go mirror landed on `u0/revendor`, live only after U12). Also
  design F3, pre-existing: Go comments credit the deferred `</think>` and the partial-tag carry to the fork, which
  has neither (`think_tag.go:62-65,305-313`, `chat_pipeline.go:5092-5093`).
- Next: handover `audits/handover_20261206m_lab_next.md`.

## 2026-12-06: U0-P (class-(b) re-pins) landed on `u0/revendor` (sol r1 APPROVE WITH CHANGES, applied); U0-G producer list reviewed

- Commits on `u0/revendor`: `a5dd3cb07` (re-pins), `4b5196361` (sol r1 fixes), `8946b2f4c` (U0-G producer list r2).
  The record is `u0_revendor_20261206/u0p_record.md` on that branch. Not merged (PLAN D4).
- Re-pinned and passing in the lab image:
  - `test_vendor`, recorded from the manifest;
  - `test_fork_embedding_check` (only the digest moved);
  - `test_q1e_prod` (`llm_service.py:416` → `:421`, same text);
  - `test_canonical_abstain` (the double answers `index_exist_strict`, plus a strict-failure cell);
  - `test_canonical_answer` (route copy re-reviewed). The worker now refuses RC-258 `client_tools` at the
    fork's position; Go already refused it at `chat_fork.go:355`;
  - the RC-464 cell, split into `test_backend_failure_at_the_text_exists_raises_as_in_the_fork`.
- Every new cell is mutation-checked.
- **Deferred, binding on the `prc267/go` rebase:** the enrichment golden digest (`plan_enrichment_golden.json`,
  `vision_rag.py`). Run `test_canonical_plan.py:986` there first, and refresh only if it passes. Its plan half
  needs the S-PLAN slot. The fork's four verdict functions match all 16 golden cases on the U0 vendor.
- DESIGN §3 now classes the two ids that stay red, for the U0-X gate.
- U0-G: the producer list was reviewed by sol r1 (APPROVE WITH CHANGES; F1-F5 applied). No cumulative producer
  was found, so D-A is unblocked. E2 has no production path (every canvas Agent node is deferred or suppressed),
  so the `agent.go:463` side finding is not a production finding. The Google reasoning duplicate stays a register
  candidate.
- Next: handover `audits/handover_20261206l_lab_next.md`.

## 2026-12-06: U0-B (`update --all` at fork `de13f98db`) landed on `u0/revendor` (sol r1 REVISE → r2 APPROVE WITH CHANGES, applied)

- Commits `57ca88bd9` (recipe, merges, records), `ab9f14455` (r1 fixes), `9e30ccf8e` (r2 fixes), `e7dde84b8`
  (the vendor run). Record: `u0_revendor_20261206/u0_recipe.py` and `u0b/` in that branch. Not merged; U0 never
  reaches this branch before U12 (PLAN D4).
- The merges match DESIGN §2.2. Three files retire to the fork blob. Five are re-ported with new records:
  `dataset_api_service.py` (RC-119), `task_handler.py`, `task_executor.py`, `test_task_executor.py` (RC-49; the test
  also RC-267) and `cv_model.py` (RC-154). `test_rc410_chunk_order.py` is retired unmoved, and the two §2.4 keys
  are accepted.
- Checks:
  - `verify`: true, 1452 files, `source_head` `de13f98db`. The real result equals the staged scratch-copy run.
  - forktest `test_task_executor.py` on the staged copy: 94 passed.
  - `test_vendor.py`: pin 21a (closure residue) passes. The source_head, per-file-commit and lab-change pins
    fail until U0-P re-pins them.
- Next: U0-P / U0-X (handover `audits/handover_20261206k_lab_next.md`).

## 2026-12-06: U0-T (`vendor_tool.py` decisions) implemented and reviewed (sol r1 APPROVE WITH CHANGES, applied)

- Branch `u0/revendor`, commits `864b2bba7` and `24b8ab5ad`; record `u0_revendor_20261206/U0T.md` in that branch.
  It is not merged.
- New flags: `--re-port PATH=FILE` with `--re-port-records`, `--retire-unmoved-lab-change`, and
  `--accept-closure KEY=COUNT`. Each closure refusal now ends with `[key: KEY=COUNT]`.
- Checks:
  - `test_vendor.py`: 70 tests OK (1 skip, there before the change).
  - Mutation check: 28/28 mutants killed.
  - Read-only dry run at `de13f98db` (8 retires, 2 accepted §2.4 keys): it refuses with exactly refusal 1.
- Next: U0-B (handover `audits/handover_20261206j_lab_next.md`).

## 2026-12-06: U0 (R2 `--all` re-vendor at `de13f98db`) designed; sol r1 REVISE → r2 SHIP WITH FIXES, applied (r3)

- Branch `u0/revendor` (worktree `ragflow_go-u0`, `572450e8f`); record `u0_revendor_20261206/DESIGN.md` in that
  branch. Not merged; it lands with P-RC267 at U12 (PLAN D4).
- The `--all` dry run refuses (8 decisions, 3 closure refusals). U0-T adds three narrow flags to `vendor_tool.py`
  first.
- U0-S: 3 CHANGED slot rows, so PLAN goes back to review for them before the `prc267/go` rebase. U0-R: no Go item;
  RC-489, RC-488 G and RC-498 fire.
- Next: U0-T (handover `audits/handover_20261206i_lab_next.md`).

## 2026-12-06: R1 re-vendor deployed; RC-389 T1 oracle re-run PASS on the deployed lab

- R1 (prod `de13f98db`) merged and deployed at 14:46Z, smoke 12/12. Record: `audits/r1_revendor_20261206/README.md`.
- T1 re-run (`audits/r1_revendor_20261206/t1_rerun/README.md`, 15:00-15:23Z, stub only):
  - RC-389 holds on the deployed path: the beta figure is on page 2, with its own context and crop.
  - Lab = fork oracle on O1-O3. O4 fails without a hang. The bite checks bite.
  - RC-477: no fire.
- Next: U0 (the R2 `--all` pass).

## 2026-12-06: RC-507 Go half and RC-510 deployed to the lab (binary `4c606ffb`); P1 batch-budget check PASS

Record: `audits/rc507_go_fix_20261206/deploy/README.md`.
- **Window:**
  - Recreate at 03:06:52 to 03:07Z. Preflight: 0 active `ingestion_task`, and only the 3 idle `visual_graph_due`.
  - Backup `backups/ragflow_server.pre-rc507-20261206T030652Z` (`b393a362`).
  - Only `aa788abe1` ships, so no `--migrate`.
  - In-container sha256 `4c606ffb` in api, ingestor and admin, with 0 restarts.
- **Checks:**
  - Retrieval smoke: 3 × http 200 with 30 chunks.
  - Logs to 05:26Z: 0 `byte drift|traceback|panic` and 0 `error` lines.
  - A throwaway upload succeeded, so the live fail-closed placement probe took its success branch.
- **P1 check (binding from the merge entry):**
  - Setup: a byte copy of TCM `f177f224…` in a throwaway fork dataset of the T1 oracle user, with stub chat and
    image models and the local Jina.
  - The document's `chunk_token_num` was set to 128, which gave 1590 chunks. The reparse went through
    `POST /api/v1/documents/ingest` `{"run": "1", "delete": true}`.
  - MinIO trace: all 1590 `DeleteObject` calls took 1.03 s, about 0.65 ms per `Remove`, against the 30 s
    budget. The first 1000 took 0.66 s. The page boundary comes from the code, since no gap shows in the trace.
    All returned 204, and only the source was left.
  - Graphrag and raptor are on in the fork defaults, but neither ran: no task rows, no log lines, and no traffic to
    the stub or the egress.
  - The dataset delete removed 1591 objects, leaving 0 objects and 0 points. Model setup is torn down.
- **Not verified:**
  - a store slower than about 30 ms per `Remove`;
  - credentials without list permission;
  - the enterprise `*_ee.go` callers;
  - the live fail-closed error branches, which are pinned by unit tests only;
  - the single-document delete routes, since only the dataset delete was run.
- **Open:** RC-507 remainder (C, provisional); RC-511.

## 2026-12-06: RC-507 Go half and RC-510 merged (existence probes fail closed); not deployed

- **What:**
  - Merge `1c6a6d7bd` (fix `aa788abe1`, branch `rc507/go`).
  - `storage.Storage.ObjExist` is deleted, and every caller uses `ObjectExists`.
  - A probe or metadata-lookup error now fails closed. Rebase rule L104.
  - Records: `audits/rc507_go_fix_20261206/` (design r3, two sol rounds; diff review SHIP WITH FIXES).
- **Verified:**
  - The lead ran the package tests for `storage`, `service/document` and `service/chunk`: rc=0.
  - The implementer ran the rest: unit baseline 169 `ok`; all-tags compile with only RC-497 failing; storage
    integration against the lab MinIO; LLD 20 binary `build-u2adm/bin-rc507`.
- **Behaviour changes** (design D4/D5):
  - An upload or copy fails on a storage stat error. Before, it overwrote the object at the occupied key. This
    includes credentials without list permission; the lab uses root.
  - Chunk-image removal (C3) and the reparse image cleanup (P1) return `Remove` errors. This widens RC-511.
  - A metadata write fails on a lookup error. Ingestion logs it and drops that run's metadata write.
  - Accepted window: R2-1, pin P-M3e.
- **Binding deploy check (P1 batch budget):**
  - `deleteDocumentChunkImages` runs up to 1000 unconditional `Remove` calls per page under one 30 s
    `cleanupBatchTimeout`.
  - If a store averages more than about 30 ms per `Remove`, a document with more than 1000 chunks fails the
    cleanup on every retry. The old probe silently skipped the rest of the page.
  - At deploy, reparse and delete one document with more than 1000 chunks in the lab, then check the logs.
- **Open:** deploy; RC-507's remainder (C, provisional); RC-511.

## 2026-12-05: Phase 8 Q-C reversed to "yes": the 7 chat documents wait for T3b

- **Operator decision (2026-12-05):** the 7 DeepDOC chat documents stay in scope (30), but are parsed only after
  T3b serves their chat slot, so their figures are paid once and no stub TOC/extras content is indexed. The paid
  run after the RC-389 re-vendor covers the 23.
- Chat model of the 7 (`phase8_estimate/p8_chat_model_probe.py`, read-only): 5 resolve to mimo on OpenRouter
  (dataset `cf42e596`), and 2 (`2522c93e`, `4a23c242`) to production VLLM, so those 2 also wait for P-DEPLOY's
  production-VLLM decision.
- RC-458 lab class C confirmed by the operator.

## 2026-12-04: P-PARSERS Phase 8 figure cost estimate (read-only, nothing spent)

Record: `audits/p_parsers_20261202/phase8_estimate/ESTIMATE.md`.
- Production has parsed almost none of the 7,960 gated documents: 7,857 have no chunks (7,353 never started).
  Phase 8 scope is therefore an operator question: (a) only what production has parsed (23 PDFs, 977 figures,
  about $1), or (b) a first parse of about 7,300 PDFs (101 GB): central case $250–$525 for mimo, range $81 to
  about $3,000 at listed prices.
- Only 7 of the 19 chat documents are DeepDOC and pass the figure gate (correction in `t3_enum/ENUMERATION.md`
  section 2). Q-C changes the cost by under $10.
- The image key is shared with production and has no limit. `byok_usage` ($304.15) lies outside `usage`. The
  recommended ceiling is a dedicated Phase 8 key with its own limit.
- Precondition stands: the RC-389 re-vendor before any paid Phase 8 run.
- **Operator decision (same day): scope (a), "Just the 23".** Phase 8 re-describes only the 23 gated PDFs that
  production has parsed: 977 figures, about $1. Q-C is moot, since none of the 7 chat documents is among them. The
  paid run still needs its own OK, after the re-vendor.
- **Amended (operator, same day): plus the 7 DeepDOC chat documents, 30 in total**
  (`phase8_estimate/scope_30_docs.txt`). The 7 are unparsed (257 MB), so they get a first parse. Scope total about
  1,274 figures (mid), $1.0 mid, $10.8 high. Q-C is answered "no": parsed before T3b, the 7 carry stub TOC/extras
  content and pay their figures again at the T3b re-parse (mid $0.2).

## 2026-12-04: P-PARSERS T3a paid cloud smoke PASS (one parse, $0.00081053); M7 closed; L28 amended

Record: `audits/p_parsers_20261202/t3_smoke/README.md` (runbook `RUNBOOK.md`, final `b2b360850`; operator Q-B
option 1, Q-D (i)).
- The fixture `t1-figures.pdf` was parsed once with `image_model: cloud` through the per-run `chat-cloud-egress`:
  COMPLETED in 120 s, 3 chunks. One `ingestion_task` row since T0, started once.
- The fail-closed stub run saw 0 requests. Both `table` points carry real VLM descriptions. The OpenRouter usage
  delta is $0.00081053. Together these close M7 (`ImageMode` is wired to cloud).
- The probes with the forwarder up and after removal have 0 unexpected results. R restored `image_model: stub`
  (conf md5 `e94f2487` in all three containers). The forwarder and its two networks are removed, and the 7 standing
  forwarders are Up.
- Retrieval smoke: 3 × 200 with 30 chunks. Logs: 0 hits. Throwaway state is cleaned up; the oracle user stays.
- The L28 amendment (Gate T3a) is added to `go_lab_rebase_prompt.md` after the Gate T paragraph.
- Figure 2 was described as a black crop. That is RC-389, already fixed in prod. The lab re-vendor must precede
  any Phase 8 re-describe.
- Not approved: Phase 8 and the cap raise. Next: the Phase 8 estimate with Q-C goes to the operator.

## 2026-12-04: S1 done: lab config template regenerated from the live file (no runtime change)

`docker/config_go/service_conf.go-lab.yaml.tmpl` now carries the live file's structure and values. It adds the
`fork_sidecar` slots, look-ahead and child sampling, `embedding_runtime_endpoints`, `symbol_map_dirs`, and the `query`,
`admit`, `validate`, `answer`, `eval_store`, `probe`, `abstain` and `log` blocks. `max_concurrent_workers: 2` becomes
`concurrent_workers: 5`, the key that `ingestor_config.go:45` reads.
- **Check:** the five infra secrets in a copy of the live file were swapped back to their placeholders. The parsed
  YAML of that copy equals the template's. The raw diff shows only comment hunks:
  - line 2 and the `chat_model` block keep the template's T3a-reviewed text, because the live comments are stale;
  - the `answer` and `log` comments were corrected after review.
- **Tests:** `go-lab-test.sh ./tools/golabinfra/` passes, including the render test `TestGenerateFreshPrivateConfigs`.
- **Review:** sol (`codex-code-reviewer`, regular) found no rendering or YAML defect. Two comment findings were
  verified and fixed: non-final turns log "fork answer turn" at warn (`chat_fork_stream.go:66-72`), and the `answer`
  comment omitted the P-XLANG U3 hosts.
- **Recorded fresh-deployment provisioning gaps** (no value change; the template mirrors the live file):
  - `answer.db_user: golab_answer` needs the MySQL login and `secrets/answer-db-password`. Neither is generated by
    `golabinfra`. The password file is pre-existing: `compose.go-app.yml:129` requires it.
  - `eval_store.dir` needs a writable host root, or `forkeval.CheckStore` stops the API from starting. This gap is
    pre-existing: compose binds it with `create_host_path: false`.
  - A changed endpoint list needs the matching compose `extra_hosts` and networks.
- **Live file** unchanged (md5 `e94f2487`). Its stale comments stay until the next conf edit.

## 2026-12-04: P-PARSERS T3a deployed to the lab with `image_model: stub` (binary `b393a362`, merge `b7e6827b4`)

Record: `audits/p_parsers_20261202/deploy_t3a/README.md`. Probes 1-4 of `T3A_DESIGN.md` 2.5 pass:
- The ingestor reads the image key as its process user `0:1000`. The API has no chat-key mount.
- The conf md5 matches the host in api, ingestor and admin.
- Logs: 0 hits.
- Retrieval smoke: 3 × 30 chunks.
- A throwaway figure parse under stub: COMPLETED, 3 chunks, both figures `DESC-DEFAULT`; cleaned up.

Previous binary `20682f60` is backed up. The T3a worktree and branch are removed. Open: M7 (image-mode wiring pin) is
checked in the cloud window, which still waits for Q-B/Q-D/Q-E.

## 2026-12-04: P-PARSERS T3 enumeration (cloud egress for parse); T3a/T3b split, four operator approvals open

Record: `audits/p_parsers_20261202/t3_enum/ENUMERATION.md`. Reviews `review_sol_r1.md` (APPROVE WITH CHANGES,
R1-R14 applied) and `review_sol_r2.md` (SHIP WITH FIXES, R2-1 to R2-6 applied; cap reached). Docs and read-only
production probes only (`t3_enum/t3_probe/`): no compose, secret, config or runtime change, and no model call.
- **One `fork_sidecar.chat_model` switch** drives the TOC, extras and image slots (API and ingestor), plus the
  enrichment and abstain lanes.
- **Demand:**
  - Image: 7,960 documents on `openrouter.ai`, two tenants, and one key (probe: one distinct key hash).
  - Chat: 19 documents, 14 of them on production VLLM, which the lab cannot reach.
  - Enrichment lane: at most 467 documents, at most 449 on production `qwen-vl-server`. The lane is capped in the
    lab.
- **Settled:** T2 U10 closed the endpoint rule. The live conf has diverged from its `golabinfra` template (S1:
  regenerate the template).
- **Lead decisions** (section 6.1, advisor-checked):
  - L1: T3a (image) now, T3b (chat, per-model keys, image key moved to the DB) later.
  - L2: a per-lane `image_model` mode.
  - L3: no limiter.
  - L4: T3b's scope, with RC-396 following the fork.
  - L5: the D8 gap is accepted for T3a and closed in T3b. The API's unread chat-key mount is removed.
  - L6: one image key file in the ingestor.
- **Operator approvals open** (section 6.2):
  - Q-A: copy production's OpenRouter key.
  - Q-B: a paid smoke of at most 5 figures (an exception to the no-live-LLM-testing rule), or use the first Phase 8
    document instead.
  - Q-C: the 19 chat documents stay out of Phase 8 until T3b.
  - Q-D: the per-run `chat-cloud-egress` forwarder, with an L28 wording amendment.
  - Q-E: maps the later paid approvals: Phase 8 cost confirmation, and the enrichment cap raise with T3b.

## 2026-12-04: RC-408 lab port deployed (merge `a481822de`, binary `20682f60`); RC-408 DONE; RC-411..413 registered

Record: `audits/p_parsers_20261202/rc408_lab/README.md` (design, implementation, three sol reviews).
- Fork rule `e167b23bc` (invariant 297) on all three lab writers: Go `mergeTwoBoxes` via `wrapSeparator` (and the
  `str.isspace` trim), vendored `_chars_text` line join (accumulated left operand, D3) and vendored
  `_naive_vertical_merge` (fork hunks byte-for-byte). One shared cells file for both sides; G1-G9 and S1-S6 mutants
  killed.
- Reviews: design sol r1 (F1 → RC-411), diff sol r1 (F1/F2/F4 fixed) and r2 APPROVE (cap reached).
- Deployed 10:54-10:55Z: binary swap and recreate; smoke 3/3 http 200 with 30 chunks; 0 log hits. The parse path is
  NOT verified at runtime (no post-deploy parse); the Go writer is covered by unit tests only.
- Prod made RC-344 and RC-408 live in `ragflow_test` at 10:50:17Z (relayed).
- Register: RC-408 DONE. New: RC-411 (B, provisional: multi-line Go detect boxes), RC-412 (C: leftover `TrimSpace`
  in the Go merge decision), RC-413 (C: snapshot test fixtures absent). RC-302 has a lab note.

## 2026-12-04: P-PARSERS T2 oracle done (O1-O4b equal with the fork); RC-344 lab sidecar twin deployed (merge `dc630a3e3`)

- **Module loop** on the deployed checkout, before any change: 44/45 modules OK, 1,673 tests; `test_q1e_window` is
  the known docker exception.
- **T2 oracle (U8)**, record `audits/p_parsers_20261202/oracle_t2/README.md`:
  - Fixture fit after probe 5 (one unpunctuated block per page; `93a836bac`).
  - O1, O2 and O4 EQUAL; O3 and O4b EQUAL except a doc-meta list order that the fork does not reproduce either
    (fork-vs-fork control; RC-410). Every compare exits 0 with one named exclusion.
  - Five script bites bite (an O4b substitute included). Two code-edit bites were not run (O2 verdict, O4b adapter).
  - O4b departs from design 10.4: the fork refuses the `**ERROR**` answer, so neither side stores an `error` key.
  - Throwaway datasets and models cleaned up. Left: the oracle user `t1-oracle@lab.invalid`, which needs the admin
    login.
- **RC-344 lab sidecar twin**, record `audits/p_parsers_20261202/rc344_deploy/README.md`:
  - The vendored `_chars_text` gap guard is `_has_unspaced_script`; D1 pins on both sides; 13 mutants killed.
  - One sol pass, APPROVE WITH CHANGES, all three findings applied.
  - Deployed 09:42-09:43Z: merge, then api, ingestor and admin recreated (manifest change; binary unchanged). Smoke 3/3
    http 200 with 30 chunks; 0 log hits.
  - Register: RC-344 DONE.
- **Register:**
  - RC-408 has prod's facts and the fork rule (`e167b23bc`, invariant 297) and moved C → B: the lab ports that rule to
    Go `mergeTwoBoxes` and the sidecar line join.
  - New: RC-409 (C, table and figure boxes in the line join) and RC-410 (C, `docs` in upload completion order).

## 2026-12-03: P-PARSERS T2 deployed to the lab (binary `2da35f01`, merge `ae6482b4a`); oracle pending on its fixture

Record: `audits/p_parsers_20261202/deploy_t2/README.md`.
- **Reviews:** one astra code pass, APPROVE WITH CHANGES; F1 (Python `in` for every enum type) fixed in `6715c8d1f`.
  One sol pass on the fix, APPROVE WITH CHANGES; F1-F3 fixed in `614393feb`. Pin gaps S3, A3 and W9 closed in
  `ccafcd3a6`. The cap was reached.
- **Lead verification on `6e07737a9`:**
  - Go `forkrun`, `forkindex` and `visioncanonical` ok.
  - The F1 str-enum mutant is killed.
  - Lab `test_canonical_extras` 25 OK.
  - A rebuild gives the identical sha `2da35f01`, LLD 20.1.8; help works per mode.
- **Window 22:00-22:02Z:**
  - Preflight: nothing queued or running; 0 rows matching the step-1 count.
  - Binary swapped; backup `pre-p-parsers-t2-20261203T220045Z`.
  - Chat stub recreated. Web `current` → `dist-6e07737a9`, with rollback to `dist-da41bb363`.
  - After the deploy: 3/3 retrievals http 200 with 30 chunks; 0 log hits. Step 2 re-ran 0 rows, as expected.
- **Open:**
  - U8 oracle (O1-O4b): the fixture is not fit, because DeepDOC detaches lone punctuation glyphs (`T2_PINS.md`, U8).
  - Oracle user deletion after the run.
  - Cloud mode not exercised.

## 2026-12-03: P-PARSERS T2 implemented on `p-parsers/t2` (LLM extras in parse mode; `llm_extras` narrowed to `tag_kb`); not deployed

Design `audits/p_parsers_20261202/T2_DESIGN.md` (final after sol r1 and r2; cap reached). Pins and mutants:
`audits/p_parsers_20261202/T2_PINS.md`.
- **Units committed:** U10 (the endpoint rule is urlsplit's full netloc check; slot names bounded on every lane;
  `enrichmentRulesVersion` 4), U11 (joined tenant's provider resolves), U1 (verdict keys `llm_extras`,
  `chat_llm_id`; refusals `tag_kb`, `chat_llm_id`), U2 (parse-mode chat slot, guard `extras_inputs`, no LLM cache),
  U3 (ordered metadata writes on the parse result), U4 (Go replays them per writer), U5 (Go resolves the effective
  id before any purge and sends the slot), U6 (stub all-of match), U7 (these documents), U7w (web: `tag_kb`), U9
  (the TOC uses the effective id too; operator 2026-12-03), U12 (the step message counts the chunks whose extras
  model call failed; a lab addition, X8), U8 preparation (harness only; the oracle is not run).
- **Deploy (not done):** sidecar files and the Go binary change in one window (both readers are strict about the
  new keys; no schema migration, no vendor manifest change); restart the chat stub for U6. Steps U10 and U11 add,
  before the new binary starts:
  1. Count the enrichment rows U11 cannot re-arm (lane failed `unresolvable_model`, code `""`), with their documents:
     `SELECT id, doc_id FROM task WHERE task_type = 'artifact_enrichment' AND progress = -1 AND chunk_ids LIKE
     '%"lane":{"cause":"unresolvable_model"%';` (the verdict is stored in `chunk_ids`; sweep patterns,
     `forkrun/enrichment.go:578-585`). For each, decide from its lane model's provider whether it belongs to a tenant
     the document's tenant has joined; only those need a re-parse.
  2. After the start, rows that failed with a Go code re-run once (version 4); record how many.
- **Open:** see `T2_PINS.md`, "Deviations and open items".

## 2026-12-02: P-PARSERS T1 deployed (image-model slot in parse mode; `figure_description` lifted); oracle EQUAL

Design `audits/p_parsers_20261202/T1_DESIGN.md`, written by a Fable design agent. It went through two sol rounds,
both APPROVE WITH CHANGES, and both were applied; review cap reached. Implemented on `p-parsers/t1` in the
`/home/jo/rf/ragflow_go-p-parsers` worktree.
- **Code review:** one astra pass, APPROVE WITH CHANGES. F1 (endpoint grammar checked before the purge) and F2 (keep
  the recorded failure code) were fixed. Then one sol pass on the fix round: N1 (abstain lane over-refused) and N2
  (host lowercase) were fixed. Code-review cap reached.
- **Endpoint rule:** there is now one Go endpoint rule, `visioncanonical.ModelEndpoint`, a faithful `urlsplit` port.
  It is shared by the chat/TOC, image, enrich, abstain and route lanes.
- **Pins:** `T1_PINS.md`. Every pin green, and every mutant failed.
- **Deployed 21:27-21:31Z:** merge `28ea0b41b`; binary `340d86369ac71faf` in api, ingestor and admin; sidecar
  live-mounted. Record: `deploy_t1/README.md`.
  - Retrieval smoke on Psychology, music and TCM: http 200 with 30 chunks each.
  - Log scan clean.
  - Backup: `backups/ragflow_server.pre-p-parsers-t1-20261202T212942Z`.
- **U8 oracle** (`oracle_t1/`, merge `1128acf86`), stub only:
  - O1 (`OpenRouterCV` by id), O2 (`OpenAI_APICV` by composite name) and O3 (no context): EQUAL with the fork's own
    TaskHandler (points, vectors and the stub request multiset).
  - O4 (provider 500): fails in 70 s, with no hang.
  - Reply-swap bite checks fail as they should.
- **Rerun after the deploy, on the deployed tree:**
  - lab-image sidecar suite 43/44 modules OK (`test_q1e_window` needs docker);
  - `TestAdmitPoolThroughTheRealWorker` PASS against the live sidecar;
  - every tagged test in the four T1 packages compiles;
  - A1 checked (lab `tenant_llm` has 0 rows).
- **Not verified:**
  - MinIO object bytes: the lab MinIO credential read was refused by the permission classifier.
  - `OpenRouterCV` cloud behaviour: only stub mode was exercised.
  - That each description is keyed to the right figure: the oracle compares as multisets.
  - `c596fb10c` had no reviewer after it (cap reached). It moved the endpoint rule into `visioncanonical`, now used
    by route, and raised `enrichmentRulesVersion` 2→3.
  - The expected one-off re-run of the 31 failed `artifact_enrichment` rows has not been observed (last update
    2026-11-18).
  - One API 500 is unattributed: the oracle's `chunks` call at 21:41:23, "no handler error attached", on a
    throwaway dataset that is now deleted. See `deploy_t1/README.md`.
- **Known, pre-existing:**
  - `TestALargeRunsChildrenAreAdmittedPerChild` is flaky, about 1 in 20.
  - Joined-tenant image defaults are unresolvable in the lab (`T1_DESIGN.md` 194-196).
- **Operator decisions** (ENUMERATION.md): D4 fails by name; Q10 became RC-388; Phase 8 re-describes the figures
  (confirm the cost before the run); T3 is its own unit after T2.
- **Register:**
  - RC-384 rides with prod RC-369.
  - New: RC-387 (`decodeExtra`), RC-388 (admission store error becomes a refusal) and RC-389 (DeepDOC figure
    positions on later pages use page 1's index; fork defect at parity). All class C.
  - RC-139 is live in prod.
  - RC-383 is refused by name as `docling_fallback`; the fix is the named follow-on T-OCR.
- **Leftovers:**
  - Throwaway lab user `t1-oracle@lab.invalid` (tenant `108f0799…`), now without data, and its empty Qdrant
    collection. Deleting the user needs the admin login.
  - The deleted throwaway datasets' MinIO objects were not checked.

## 2026-12-02: P-PARSERS T0 enumeration approved (parse-time model transport); RC-383 registered

Record `audits/p_parsers_20261202/ENUMERATION.md`. Sol r1 REVISE (12 findings) and r2 APPROVE WITH CHANGES (10
findings), both applied; review cap reached. No code changed.

- **Census** (read-only production SELECTs): `figure_description` blocks 7,960 of 11,241 documents (7,771 active),
  because tenant `18ae692a` has an `img2txt` default (mimo on OpenRouter). The other refusals:
  - `parser:`: 2,882;
  - `parent_chunks`: 13;
  - `llm_extras`: 5;
  - `raptor`: 0.
- **Boundary:** figure descriptions and the LLM extras run in parse mode (`build_chunks`), which today has no model
  lookup, no endpoint and no cache transport. Index mode's TOC slot and enrich's VLM slot are the patterns to follow.
- **Units:**
  - T1: an image-model slot in parse mode, admit verdicts, name-based default resolution, and four figure error layers
    with no hang.
  - T2: a chat model for keywords, questions and metadata; `tag_kb` stays refused.
  - T3: ingestor cloud egress (go-live).
  - Then the parser branches in census order. `pipeline_id` and the upstream chunkers wait for WP1.
- **RC-383** (class B): the Docling-to-MinerU fallback fails with `side_effect_denied` in parse mode. The lab and
  production both run Docling 2.107.0.
- **RC-139:** the prod fix `0b46fcc67` is recorded; the restart waits for the operator's OK.

## 2026-12-02: P-XLANG U3 deployed (egress to x.ai, HF router, DashScope, LAN LiteLLM; copied model rows)

Record `audits/p_xlang_20261201/deploy/u3/`, commit `9d7213196`. The U1, U1b and U2 deploy of 2026-12-01 (Go binary
`23c090b5`, with RC-157) is recorded in `audits/p_xlang_20261201/deploy/README.md`.
- **Plan:** `ENUMERATION.md`, "U3 amendment". Sol r1 REVISE and r2 APPROVE WITH CHANGES, both applied; review cap
  reached.
- **Operator answers 2026-12-02:**
  - Q1: copy the keys.
  - Q2: make the LAN LiteLLM reachable.
  - R1: copy the LiteLLM key too.
- **Pre-deploy reviews:**
  - astra on the compose and allow-list diff: APPROVE;
  - sol on the probe script: four findings, applied.

- **U3-N:**
  - Four single-destination forwarders (`172.31.250.26`, `.34`, `.42` and `.50`), each on its own internal /29 with
    its own uplink.
  - The api's networks and `extra_hosts`, plus four `fork_sidecar.answer.endpoints` entries, changed in one api and
    admin recreate. The binary is unchanged.
  - `l14_probes.sh`: `--before` PASS, and after the change PASS:
    - api: 580 block targets;
    - ingestor: 34 block targets;
    - TLS verified per https host;
    - LiteLLM liveliness returns 200.
  - Answer worker ready. P4 and P5 stub turns pass. Retrieval smoke 3/3. Logs clean.
- **U3-D:** the six prod instances of tenant `18ae692a` and their 31 models were copied, with ids, keys and timestamps
  kept.
  - The LiteLLM rows take `http://litellm-gateway:4000/v1` (L14 exception).
  - One transaction. The checksum of all other rows is unchanged. A backup was taken first.
  - A Go `GET /api/v1/models` lists them. No paid call was made.
- **Registered:**
  - RC-381: Go sends the `___OpenAI-API` suffix.
  - RC-382: a `map[string]string` decode of `extra` loses `base_url` on non-string values.
  - Both class C.
  - RC-357's prod deploy was recorded (relayed by prod).

## 2026-11-30: Go binary `27e0bc2b` deployed (RC-356); RC-372, RC-373 registered

Record `audits/rc356_deploy_20261130/`. Merge `374c19669` (lab/rc356-stored-final); design
`audits/rc356_stored_citations_20261130/design.md` r2 (sol design r1 folded); code review sol r2 FIX-THEN-SHIP, folded
(review cap reached); rebase prompt L101.

- RC-356: a stored stream turn lacked the final's citation markers (confirmed at runtime in plain, inline-think and
  reasoning-channel cells). The retrieval stream final is now authoritative for the stored turn; solo stays on the
  deltas (fork: no solo final); an empty authoritative final no longer blanks the turn. Acceptance FAILS 0 in all three
  cells (before: 2 each). Accepted divergence: the legacy route stores the visible fork form.
- Registered RC-372 (RC-356 residuals: error final after partial deltas stores nothing; quote=false reasoning markers)
  and RC-373 (fork, relayed by prod: multi-dataset vision search uses the first dataset's rescore choice). RC-357
  widened by prod's enumeration (nine windows after prod withdrew W10).

## 2026-11-30: Go binary `518a61da` deployed (RC-352); RC-369..371 registered

Record `audits/rc352_deploy_20261130/`. Merge `0b545337d` (lab/rc352-openai-think); design
`audits/rc352_openai_think_routing_20261130/design.md` r2 (sol r1 folded); code review sol r1 + r2, both
FIX-THEN-SHIP, fixed (review cap reached); rebase prompt L100.

- RC-352 had two causes: the OpenAI stream ignored the think markers, and the plain streams never parsed inline
  `<think>` tags in the content (so the registered evidence had no markers at all). Both plain streams now run the
  fork's merged-stream parse (`plainThinkStream`); OpenAI routes in-think Answer to `reasoning_content`; native marker
  frames carry the flag only; chat channels read the flags. The chat stub gained a `reasoning_channel` run option.
- Acceptance: every RC-352 check passes in both stub modes (baseline on `b2d3bc7c`: 12 FAILs); the 2 remaining FAILs
  are RC-370 (Go Ask disables thinking, drops the reasoning channel; pre-existing). Registered RC-369 (fork + lab,
  prefix dedupe cuts a delta), RC-370, RC-371 (RC-352 residuals).

## 2026-11-30: Go binary `b2d3bc7c` deployed (RC-353, RC-360); RC-359..368 registered

Record `audits/rc353_deploy_20261130/`. Merge `faec18cc0` (lab/rc353-ask-citations); design
`audits/rc353_ask_citations_20261130/design.md` r3 (sol r1 + r2 folded, review cap reached); code review sol r1 (two
regressions fixed: access check before the Ask binding, no hydration engine skip) + r2 SHIP; rebase prompt L99.

- RC-353: the Ask final cites its answer. Port of the fork's `insert_citations` (hybrid token/vector scoring, splitter,
  `citation_text_for_chunk`, `strip_markup`); per-request embedding binding (fork resolver order, after the dataset use
  check); only prompt-kept chunks are scored and referenced; `doc_aggs` narrowed to cited docs. RC-360: Go chat passes
  its dataset ids to hydration, scores `1 - vsw` / `vsw`, and cites without chunk vectors.
- Runtime: `probe2.py` FAILS 0 (TCM Ask, upstream-kind Ask + stub chat turn, each `[ID:n]` on the quoted kept chunk;
  6 FAILs on the old binary); RC-350 smoke FAILS 0; logs clean.
- Fork finding RC-359 (prod candidate, operator decision): fork citation hydration never runs (ranked chunks carry
  `vector: []`), so prod Ask and chat cite on the token term only; the lab mirrors that for fork-profile datasets.
- Registered: RC-359..368.

## 2026-11-30: Go binary `c9522190` deployed (RC-350); RC-354..356 registered

Record `audits/rc350_deploy_20261130/`. Merge `9fb8c04a5` (lab/rc350-visible-answer); design
`audits/rc350_visible_answer_20261130/design.md` r3 (sol r1 + r2 folded, review cap reached, operator chose
"implement r3"); rebase prompt L98.

- RC-350: chat stream, solo, legacy-fallback, Ask and agentic finals carry the fork's `<think>T</think>\n\nA`
  (`ForkVisibleAnswer`); native and OpenAI non-stream answers are stripped; `**ERROR**` checks read the fork-stripped
  body (`RemoveReasoningContent`). Sol code review r1: tests only, two cells added. 30/32 mutants killed; M6b and M8f
  need an agentic end-to-end turn (not exercised by the smoke either).
- Smoke 26/26 (native, legacy, OpenAI stream `final_content`, OpenAI non-stream, Ask on a throwaway search app,
  retrieval on 3 datasets); RC-352 symptom observed at runtime (inline reasoning sent as `delta.content`).
- Registered: RC-354 (tool stream notices / round limit, latent), RC-355 (markdown normalizer), RC-356 (stored stream
  turn may lack citations).

## 2026-11-29: Go binary `32d0999d` deployed (RC-282, RC-344, RC-343); RC-351 registered

Record `audits/rc282_344_343_deploy_20261129/`. Merges `125e4ab06` (RC-344), `040580447` (RC-343); rebase prompt
L92 (field renamed), L96, L97.

- RC-344: the geometric word-space guard is the class table's `unspaced` (ID/SA/CJ) plus `pdf.IsCJK`, on both glyphs;
  sol r1 and r2 SHIP WITH FIXES (folded); S1-S4 killed. RC-351 (new, fork + lab): Hangul gap words stay joined.
- RC-343: `SameLineSpaces` (was `RestoredSpaces`) is seeded by `LineToTextBox` with same-line whitespace;
  `Dehyphenate` keeps a hyphen before it. Design v3 after two sol rounds (join-edge rule withdrawn, residual
  recorded); code sol r1 SHIP WITH FIXES, r2 SHIP; H1-H8 killed.
- Gates on the merged tree: deepdoc, service and service/document `ok` (17 packages). Build LLD 20.1.8; help for
  api, ingestor and admin.
- Deploy at 21:08Z: api, ingestor and admin run `32d0999d`, with 0 restarts. Smoke 17/17 PASS: retrieval on the 3
  datasets, an RC-282 stub legacy turn (`final:true`), and an RC-343 throwaway parse. Logs are clean. Rollback:
  `backups/ragflow_server.pre-rc282-344-343-20261129T210815Z`.
- Not done: RC-277's residual (it needs more than one api process; the lab runs one).

## 2026-11-29: RC-282 fixed (not deployed), RC-283 pins; RC-350 registered

Merges `20e75a456` (RC-282), `3d8004663` (RC-283); rebase prompt L95.

- RC-282: the Go legacy stream's closing frame says `final:true` with the final's answer, `prompt`, `created_at` and
  `chat_id`; sol r1 SHIP WITH FIXES (F1 folded), r2 SHIP; mutants M1-M6 killed.
- RC-283: the link-race rename pin checks mapping, parent folder and the only copied object (`-tags integration` on
  lab MySQL); sol r1 SHIP WITH FIXES (F1, F2 folded); production mutants killed except one equivalent.
- Gates: `go-lab-test.sh ./internal/service/ ./internal/service/document/` on the merged tree `ok`.
- RC-350 (new candidate): Go `ExtractVisibleAnswer` strips the reasoning block the fork's final keeps (5 callers).
- Deployed with the next checkpoint's binary `32d0999d`.

## 2026-11-29: RC-292 deployed (web `dist-da41bb363`)

Record `audits/rc292_player_readiness_20261129/` (design v3: sol r1 REVISE, r2 SHIP WITH FIXES; code r1 SHIP WITH
FIXES, r2 SHIP; deploy), rebase prompt L94 (L93 updated). Merge `da41bb363`.

- `useSpeech` feeds a flush once the player is ready (one concatenated drain), a remount feeds an unplayed flush only
  while streaming, an unmount destroys the player; one audio flush id sequence for both drivers.
- Gates: full Jest on the final web tree 237/237 suites, 1873 tests; 13/13 mutants killed; oxfmt/oxlint clean;
  tsc 61 = baseline.
- Deploy: `current` → `dist-da41bb363` (rollback `dist-9bb7ae214`); `ragflow-go-web-web-1` recreated 10:11Z; served
  index and entry = build, the hook chunk carries the new `destroy()` call; API proxy 200; nginx without errors.
- Not exercised: a TTS model (none configured in the lab) or a browser playback run. Go binary and sidecar unchanged.
- Registered: RC-346 (prod's D-D), RC-347 (no-`MediaSource` fallback unreachable). RC-183 parked by the operator.

## 2026-11-28: RC-329 + RC-285 deployed (Go `0d929eb4`)

Record `audits/rc329_rc285_space_20261128/` (design v3, sol design r1/r2, code r1 SHIP WITH FIXES with disposition,
reparse evidence), rebase prompt L92 (rewritten). Merge `8f4a5ef6d`.

- RC-285: invariant 286 (fork `11db0f569`, Line_Break ID/SA/CJ) in the vendored `_chars_text` and Go `LineToTextBox`
  over a generated Unicode class table; one 62-cell golden on both sides. RC-329: the horizontal merge restores one
  encoded boundary space from glyph evidence; Go `Dehyphenate` keeps a hyphen before a merge-restored space.
- Gates: Go `./internal/deepdoc/parser/pdf/...` rc=0; full sidecar suite one container per module 42/43 OK,
  `test_q1e_window` 19 failures = baseline (environmental); `vendor_tool.py verify` true; Py and Go mutants killed
  (Go M5, M13attach equivalent). UNVERIFIED: Go manual-tier goldens and `TestDehyphenateRealPDF` (fixtures absent).
- Deploy: api/ingestor/admin `0d929eb4` (LLD 20.1.8), rollback `ragflow_server.pre-rc329-20261128T210926`
  (`7ffbd6af`); smoke Psychology/music/TCM FAILS=0; logs clean.
- Reparse: the 7 music DeepDOC PDFs, backups `*_20261128_pre_rc329`, 681 → 681 chunks, 559 fused runs split; gate
  whitespace-stripped reading order unchanged (one chunk-boundary ordering artefact in 989757ea).
- Registered: RC-343..RC-345 (lab candidates); prod RC-331..RC-342; prod confirmed by source read at `355368306` that
  RC-329 and RC-344 reach the fork (not reproduced).

## 2026-11-28: RC-275 port + RC-281 deployed (web `dist-9bb7ae214`)

Record `audits/rc275_rc281_web_20261128/` (design, sol design r1 + code r1 SHIP WITH FIXES folded, mutants, deploy),
rebase prompt L93. Merge `9bb7ae214`.

- RC-275: fork `1b086eb2d` verbatim (the player is fed once per audio flush); no main-chat request strip (the lab
  sends only the question). RC-281: `useSendMessageWithSse` buffers undelivered audio segments (share page,
  multi-chat), starts each send clean; multi-chat history strips `audioSeq`.
- Gates: full Jest on the final web tree 236/236 suites, 1854 tests; mutants M1-M8 killed;
  oxfmt clean; tsc 61 = baseline.
- Deploy: `current` → `dist-9bb7ae214` (rollback `dist-5fac413c6`); served bundle = build; API proxy 200.
- Registered: RC-281 applies to the fork; RC-292 lab trigger (first audio flush lost on the id-swap remount);
  RC-281 residual (overlapping sends on one hook instance).

## 2026-11-28: vendor 1128 (fork `317a1ee02`) deployed — RC-127/265, RC-131, RC-284, RC-269, R-10; Go binary `7ffbd6af`

Record `audits/vendor_1128_20261128/deploy/README.md` (plan and reviews in `../plan.md`), rebase prompt L89-L92.

- **Merged:** `lab/vendor-1128` as `ee4d944a8`. A: `vision_pipeline`, `dialog_service`, `think_log`,
  `chunk_feedback_service`, `redis_conn` and the GraphRAG lease chain (`index.py`, `graphrag/utils.py`,
  `misc_utils.py`) with their fork pins. B: RC-269 `VISION_DATASET_DEFAULTED_KEYS` on the lab bytes of `vision_rag.py`
  and `task_executor.py`, mirrored in `canonical_plan.effective_vision_config`. C: R-10 per-request map listing
  (probe worker frames, Go `SymbolMapsCache` failed-answer refresh, handler precedence, `/symbol_maps` listing port).
- **Gates:** forktest r3 unchanged failing set; sidecar suite = baseline (`test_q1e_window` 19, environmental); Go
  47 packages ok; mutants killed; sol/astra reviews folded.
- **Deploy:** backup `ragflow_server.pre-vendor1128-20261128T153426` (`06dbb076`); api/ingestor/admin on `7ffbd6af`,
  manifest `d59c4327`, 0 restarts; retrieval 3/3, vision + stub turn smoke 0 FAILS, R-10 live answers, logs clean.
- **Deferred:** RC-285 (with RC-329, one design); RC-259's non-graphrag sites; the 40+ other fork files ahead.

## 2026-11-28: window units RC-193, RC-276, RC-277, RC-174/175, RC-131 deployed; Go binary `06dbb076`, web `dist-5fac413c6`

Record `audits/window_20261128_deploy/README.md`, rebase prompt L84-L88. Operator window 2026-11-27/28 (Fable units in
parallel worktrees, every unit reviewed; prod ran its own batches in parallel, both deployed in prod).

- **Units merged:** RC-193 commit-target ancestors (`b97c6f682`), RC-277 skill-space cleanup (`bb2d5cfbf`), RC-276 TTS
  audio on Go streams (`19aa6e99e`), RC-126 pins (`0f2c6f9c5`; the code fix was already `e75cdd144`), RC-174/175 mixed
  selections refused at save + Dify 400 (`f9017b637`), RC-131 chunk-feedback weights (`caa01359d`).
- **Gates:** merged-tree unit tier 20 packages ok; MySQL `service/file` ok (200 PASS); reviews per unit in the record.
- **Deploy:** backup `ragflow_server.pre-window1128-20261128T090211` (`c441ccdb`); api/ingestor/admin on `06dbb076`,
  0 restarts; web `dist-5fac413c6` (rollback `dist-39eb53552`); smoke 18/18 + RC-175 live check; logs clean.
- **Design/docs only:** RC-183 design v2 (`98d0210ae`, v2 not yet re-reviewed); vision goal toolkit check closed
  (`15b7bd14b`); register hygiene RC-120/121/152; prod window results and new candidates RC-284..RC-329 registered.
- **Not merged:** `lab/rc129-fix` (rule committed and reverted, net zero; RC-129 stays open, new Go candidate RC-329).
- **Observed:** NATS slow-consumer warnings on 2026-11-27 15:59-16:02 UTC during parallel test builds (host load
  11-14); the ingestor recreated its consumer by itself; no task was running.

## 2026-11-27: RC-158, RC-171, RC-172 fixed and deployed — reads under the row lock; Go binary `c441ccdb`

Record `audits/rc158_171_172_tx_20261127/README.md`, rebase prompt L83. Branch `lab/tx-group` (`2fbc62e06` U2,
`3f501f2c7` U3, `8db43e7c2` + `7c536be61` U1), merged as `6e38808aa`, deployed 09:13Z.

- **Units:** U1 commit head read on the transaction after the last lock (fork shape; strategy changed after the plan
  cap, checked by pins and the astra pass); U2 file delete removes only the links it read and refuses a late one; U3
  dataset delete locks its folder rows first and refuses a document its cleanup did not see; conflicts answer
  `CodeConflict`.
- **Gates:** unit packages green; MySQL pins (two-folder commits, late insert, upload race now refused, link races,
  RC-153 pins, admin user-delete C15) green; mutants U1 10 (+1 MySQL), U2 2, U3 4 (+1 MySQL) killed. Reviews: plan sol
  r1 REVISE, r2 (cap) binding; code astra U1 SHIP WITH FIXES (F1 applied), U2/U3 SHIP.
- **Deploy:** backup `ragflow_server.pre-txgroup-20261127T091309`; `c441ccdb` in api/ingestor/admin, 0 restarts; live
  smoke 18/18 (retrieval 3/3, commit chain, linked-file delete, dataset delete); logs clean.
- **Register:** RC-158, RC-171, RC-172 lab fixed and deployed; new RC-277 (async skill-space delete marks deleted after
  failed folder deletes).

## 2026-11-26: RC-249 ported from fork `6c30804bc` (invariant 263); web `dist-39eb53552`

Record `audits/rc249_lab_port_20261126/README.md`, rebase prompt L82. Branch `lab/rc249-port` (`2c7668aa3`,
`178b6d225`), merged as `39eb53552`.

- **Unit:** `mergePendingChunk` (fork-equal) replaces the flush buffer's object spread in `run-stream.ts`; a window's
  `audio_binary` segments are concatenated, a null/empty/absent audio never erases one. Pin file = the fork's (lab
  driver takes `question`) plus two review cells.
- **Gates:** pins 10/10; mutants M1-M7 killed; full web Jest 232/232 suites, 1819 tests; oxfmt clean; tsc 61
  pre-existing, 0 touched. Review sol r1 SHIP WITH FIXES (F1, F2 cells applied; F3 → RC-276).
- **Deploy:** `current` → `dist-39eb53552` (rollback `dist-554587c6a`), web container recreated; `/` 200, API 200,
  missing asset 404, served chunk carries the fix, log 0 errors. No live spoken answer (RC-276).
- **Register:** RC-249 fixed and deployed in prod and lab; new RC-275 (fork + lab web `useSpeech`, from prod) and
  RC-276 (lab Go stream drops delta TTS audio, upstream code).

## 2026-11-26: RC-247 ported from fork `7639b5cf2` + `121177aa2` (invariant 262); Go binary `475d3e53`

Record `audits/rc247_lab_port_20261126/README.md` (plan FINAL r2), rebase prompt L81. Branch `lab/rc247-port` (units
`lab/rc247-ks`, `lab/rc247-g`), merged as `8f4460622`, deployed 2026-11-26 13:57Z.

- **Units:** vendor up to `121177aa2` (`vision_rag.py`, `dataset_api_service.py` as lab changes with `7639b5cf2`'s
  hunks); Go `visionParserConfigKeys` holds the six ingestion keys (shared golden); `planForkVisionSteps` stage step on
  the owner's collection (`VisionCollectionState`, exact whole-collection count; the empty-dataset drop uses it too);
  gateway S23s replaces S23, vision queries counted per shape; shared golden `rc247_stages3_requests.json` recorded
  from the worker.
- **Gates:** vendor verify 1378; forktest failure set identical (+69 pins); Go packages and the integration tier
  green; sidecar suite as RC-251's; mutants U-K/U-S 15, U-G 14 + 4, review fixes 4, all killed; reviews: plan sol r1
  REVISE → r2 SHIP WITH FIXES, code sol SHIP WITH FIXES (applied), astra SHIP.
- **Live:** retrieval 3/3; RC-247 smoke 19/19 (2→3 refused on a populated stage-2 dataset; a stage-3 stub turn
  admitted `vision_query_S23s`); logs clean.
- **Register:** RC-247 lab deployed; RC-266..269 lab reach; new lab candidates RC-272, RC-273, RC-274 (kept divergence).

## 2026-11-22: RC-239 ported from fork `540a3fffb` (invariant 255); Go binary `11955eef`

Record `audits/rc239_port_20261122/README.md`. Branch `lab/rc239-port` (`f580812c4`, `e437de7f5`), merged as
`774f04996`.

- **Unit:** Go `methodIndependentForkKeys` (25 keys) carried by `DatasetChunkMethodBlock` as stored; vendored
  `dataset_api_service.py` gets only the two `540a3fffb` hunks on the RC-119 lab bytes (lab change re-recorded,
  register `RC-119`, `RC-239`); prod's pin file vendored whole; golden generator: new constant helper and 4 RC-239
  cells (9 existing cells gain carried keys only); `embedding_check_golden.json` sha updated.
- **Gates:**
  - Go forksettings/dataset tests ok; 3 mutants killed (old predicate, one key dropped, truthy-only);
  - verify 1370 files; host pytest 104 passed and 34 golden passed; pyright equal to baseline;
  - forktest 178 → 182 passed (+4 = the RC-239 pins), the same 18 environmental failures;
  - sidecar suite equal to RC-233's per module except `test_fork_settings_golden` 27 → 28 (the new test).
  - Review: plan sol r1 APPROVE WITH CHANGES (folded); diff sol r1 no findings.
- **Deploy:** binary `11955eef` (LLD 20.1.8; backup `ragflow_server.pre-rc239-20261122T221626`); verify and manifest
  sha in all three containers, 0 restarts; live switch check 11/11 (three fork keys kept in the API and the profile
  row, no due marker); retrieval 3/3; logs 0/0/0.
- **Register:** RC-239 prod fixed in code (not live), lab deployed; new candidates RC-246 (C1), RC-247 (C2), RC-248
  (C4).

## 2026-11-22: RC-233/237 vendored from fork `1a9bd5660` (invariant 254); Go binary `809bdef7`

Record `audits/rc233_vendor_20261122/README.md`. Branch `lab/rc233-vendor` (`58b1afa06`, `7fcf12aba`), merged as
`f946f8111`.

- **Unit:** 4 files at `1a9bd5660` (`coverage_api.py`, `vision_pipeline.py`, `corpus_coverage.py`, the new 67-pin
  `test_coverage_rc233_237.py`); `test_vendor.py` `RC233_COMMIT`. Go `symbols.Select`'s zero-candidate reason is
  byte-equal to U2's text (RC-237 (a)); wp9 golden regenerated (4 cells).
- **Gates:**
  - Go forkeval/handler/server tests ok; the old-text mutant fails `TestSelectIsTheForks`;
  - verify 1370 files; provenance 4 at `1a9bd5660`; host pytest 104 passed; pyright equal to baseline;
  - forktest 1685 → 1752 passed (+67 = the new pins), the same 2 pre-existing failures;
  - sidecar suite 41 modules identical to RC-230's per module (only the 19 pre-existing `test_q1e_window` failures).
  - Review: sol r1 SHIP WITH FIXES; F1 (register status text) applied.
- **Deploy:** binary `809bdef7` (LLD 20.1.8; backup `ragflow_server.pre-rc233-20261122T201232`); verify and manifest
  sha in all three containers, 0 restarts; coverage smoke 3/3 (R3 and R2 Auto on Psychology answer the new text,
  music resolves `music`); retrieval 3/3; logs 0/0/0.
- **Register:** RC-233 and RC-237 fixed and deployed in prod and lab; R-10 lab reach recorded; new RC-244
  (`thread_pool_exec` shutdown wait, candidate) and RC-245 (prod gate stale lines, prod only, fixed).

## 2026-11-21: RC-229 fixed and deployed in the lab web (`dist-7a704da19`)

Record `audits/rc229_srcset_20261121/README.md`. Branch `lab/rc229-srcset`, merged as `7a704da19`.

- **Defect:** the assistant-markdown allow-list kept hast-util-sanitize's default `srcSet` on `<source>`. No protocol
  rule or `urlTransform` reaches that attribute, so `data:` and `javascript:` candidates survived.
- **Fix:** `attributes.source: []`. `<picture>` falls back to its `<img>`.
- **Gates:**
  - pin 4/4, mutant killed;
  - the replay through the real packages goes from 5/5 attack shapes surviving to 0;
  - full Jest 231 suites, 1784 tests; tsc 61 pre-existing, 0 in touched files; RC-192 XSS replay 0 survivors.
  - Review: sol r1 SHIP; both Low findings on the replay were applied.
- **Deploy:** `current` → `dist-7a704da19` (rollback `dist-4c098ae45`), web container recreated. `/` returns 200, the
  API 200, a missing asset 404; the served chunk carries the fix; log 0 errors.

## 2026-11-21: RC-209 + RC-232a vendored from fork `606afdaa5` (invariants 250, 251), api/ingestor/admin recreated

Record `audits/rc209_232a_vendor_20261121/` (design, README). Branch `lab/rc209-232a-vendor` (`ac7ecdcdb`,
`f226a4ad8`), merged as `b20c44085`. Rebase prompt L79 (L71, L76 amended).

- **Unit:** 11 files at `606afdaa5` (8 updated, 3 new: `grounded_evidence_with_prior.md` and the RC-209/RC-232a pin
  files); `test_vendor.py` `RC232A_COMMIT`. No lab code or line pin changed.
- **Gates:**
  - verify 1368 files; provenance 11 at `606afdaa5`; host pytest 104 passed;
  - forktest 3068 → 3111 passed (+43 = the new pins), the same 24 pre-existing failures;
  - sidecar suite equal to RC-211 per module (only the 19 pre-existing `test_q1e_window` failures);
  - pyright worktree equal to baseline, main 0/0.
  - Review: sol r1 SHIP WITH FIXES; F1 (Low, `answer_tail` near the 16 MiB `MAX_EVENT` cap) recorded in L79.
- **Deploy:** verify and manifest sha in all three containers, 0 restarts; retrieval 3/3; RC-144 stub turns equal to
  RC-211's run; logs 0/0/0.
- **Observed live (stub, nothing paid):** `quote:false` makes the grounded Stage-2 prompt render `citations_off`.
- **Not observed live:** RC-209's `answer_tail`. The stub chat answers on the suppressed-stream path, which sets no tail
  by design, and Go's OpenAI route refuses fork chats.

## 2026-11-21: knowledge_compile publisher installed once in main (api/ingestor/admin `81d4eca3`)

Record `audits/w6_f2_gap_20261120/kc_publisher/record.md`. Operator decision ("Yes fix it"). Branch
`lab/kc-publisher-init` (`28d13266c`, `7b86f2cf4`), merged as `caaf454d9`.

- **Defect:** `NewDocumentService()` installed the process-wide lifecycle-event publisher, first wins, on whatever
  `dao.DB` was current (upstream `2d1575867`). The server got the right database only by call order; in tests it
  leaked one test's database into others.
- **Fix:**
  - `main` installs it once, after `InitDB` and `InitMessageQueue`, before `StartServer` and every mode;
  - the ingestor's `Provision` still replaces it;
  - the dead test workarounds were removed.
- **Gates:** two pins (the constructor installs nothing; `main`'s AST); mutants K1, K1b and K2-K7 killed; 22 packages
  pass. Review: sol r1, SHIP WITH FIXES (pin-only, applied).
- **Deploy:**
  - Backup `ragflow_server.pre-kcpub-20261121T101908`. api, ingestor and admin all run `81d4eca3`, 0 restarts.
  - Retrieval 3/3; the G9 smoke re-run passes 17/17; logs 0/0/0.
- **Not observed live:** an actual lifecycle publish.

## 2026-11-21: W6 f2 G9 deployed — artifact-grouping stamp on the document list (api `f9e6361f`, web `dist-4c098ae45`)

Record `audits/w6_f2_gap_20261120/g9_record.md`, design `g9_design.md` r2. Branch `lab/w6f2-g9` (`be964fae9`,
`cca207e4c`), merged as `4c098ae45`.

- **Go list:** on fork-profile datasets the list answers `artifact_enrichment_version` as stored (null / "" /
  version). Elsewhere, and on the MCP path, the key is absent.
- **Polling:** `has_active_tasks` also counts in-flight `artifact_enrichment` task rows. It is checked before the
  list read, and again after it when the first check said false.
- **Constant:** the task type is now `common.TaskTypeArtifactEnrichment`, the single source.
- **Web:**
  - the fork's files-view mark;
  - four en keys; the zh ratchet goes from 83 to 87 (RC-231);
  - not ported: the fork's stamp-based poll (RC-235, new, prod) and the dead `PopoverContent` details line.
- **Gates:**
  - Go: five packages pass; mutants 13/13 killed (M13, on the merged code, drops the first active check).
  - Web: Jest 231/231 suites (1783 tests); mutants 7/7 killed; tsc 61 = baseline; oxlint clean.
- **Reviews:**
  - design: sol r1 + r2, SHIP WITH FIXES (applied);
  - code: sol r1, SHIP WITH FIXES (F1 in the safe both-checks form, F3 and F4 applied; Codex's split-order fix was
    rejected because it reopens R2-1).
- **Deploy:**
  - Preflight: 0 in-flight enrichment rows, 0 active ingestion tasks.
  - Binary `f9e6361f` (root `build-u2adm`, LLD 20.1.8, every mode's help prints usage), installed by write-and-rename
    (backup `ragflow_server.pre-g9-20261121T094241`). Only api was recreated; ingestor and admin stay on `2d963c73`.
  - api: 0 restarts.
  - Retrieval smoke 3/3 (Psychology, music, TCM: code 0, 30 chunks each).
  - Log scan after the smokes: api 0, ingestor 0.
  - Web: `current` → `dist-4c098ae45` (rollback `dist-27ece5fab`); `/` 200, API 200, missing asset 404.
- **Live smoke: 17/17 PASS.**
  - The music and TCM stamps equal the column for all 74 documents.
  - The files view shows 19 marks (7 done, 12 not run).
  - An upstream throwaway carries no key; it was deleted.
  - Run 1 failed one check on a wrong expectation: a plain create makes a fork-profile dataset in the lab.
- **Found:** `NewDocumentService()` binds the package-global knowledge_compile publisher on first use, which is a
  test-isolation trap. Pre-existing, not fixed.
- **Also this session in the register:**
  - RC-232b corrected, then reproduced with quote on (now Medium; prod);
  - RC-235 filed.

## 2026-11-20: W6 f2 U3 deployed — corpus gaps page on the Go coverage answer (lab web `dist-27ece5fab`)

Record `audits/w6_f2_gap_20261120/u3_record.md`, design `u3_design.md`. Branch `lab/w6f2-u3`, merged as `27ece5fab`.

- Page `pages/dataset/corpus-gaps/`, its hook, the coverage services, the sidebar entry and the route. It renders the
  Go answer's fourth bucket (unprobed) and the failed-query counts. The dataset evaluation page stays out.
- Two Go goldens, tests only: G-a is the coverage result for every cell; G-b is the raw R3 body of a done run. Jest
  renders G-b's `.data`.
- Locale pin: a third root, the zh ratchet 58 → 83 (the page's 25 keys join RC-231), and literal keys only on the page.
- Gates: 16/16 mutants killed, plus F2 checked by hand. Jest 229/229 suites (1769 tests); tsc 61 = baseline; Go
  forkeval and handler ok.
- Reviews:
  - design: gpt-6.2-sol r1, SHIP WITH FIXES (applied; F9 became RC-233);
  - diff: one gpt-6-astra wire pass, SHIP (F1 and F2 applied, F3 noted).
- Deploy: `current` → `dist-27ece5fab` (rollback `dist-8a3b1fb93`). `/` 200, API 200, a missing asset 404, the log
  clean. The browser smoke passed 8/8 with no probe started, and the eval store is still empty.
- Live probe (operator OK): `music` with map `music` went running → done in 403 s, 7/7 PASS. All 575 concepts came
  back absent, a genuine result: the corpus is Russian and the map's terms are English. The eval store was cleaned
  afterwards.
- Also this session in the register:
  - RC-209 live smoke PASS (prod);
  - RC-232 (an ascending citation-marker run with references off; prod, not investigated);
  - RC-233 (the Auto coverage view).

## 2026-11-20: W6 f2 U2 deployed — fork form locale keys, dead code, sanitizer wiring pins (lab web `dist-8a3b1fb93`)

Record `audits/w6_f2_gap_20261120/u2_record.md`, design `u2_design.md`. Branch `lab/w6f2-u2` (`4b37234dd`), merged as
`8a3b1fb93`.

- RC-228 lab port (13 OCR keys, prod values), U1 F1 `knowledgeDetails.chunkMethod`, 10 `graphRag*` zh values from prod;
  `EnableAutoGenerateItem` deleted; visual-graph tooltip without "Build now".
- Locale pin: both fork trees, en required (no string-default skip), zh ratchet of 58 keys (RC-231, new, prod + lab).
- Sanitizer wiring pin: exact plugin list and `assistantUrlTransform` on all five assistant renderers (both
  `disableMath` branches), census of `rehype-raw` importers; mirrors prod gate block 248 as a wiring test.
- Gates: 15/15 mutants killed; Jest 226/226 suites (1752 tests); tsc 61 = baseline; oxfmt/oxlint clean. Reviews Grok
  design r1 SHIP WITH FIXES (applied), diff r1 SHIP.
- Deploy: `current` → `dist-8a3b1fb93` (rollback `dist-8c871ebcb`), web recreated; `/` 200, API 200, missing asset 404,
  log clean; served locales carry the keys; browser smoke PASS, dialog title "Chunking method"; throwaway deleted.
- Also this session: enumeration Grok r2 (`fdd177144`, G9 answered: the list lacks `artifact_enrichment_version`);
  register RC-209 deployed in prod, RC-229 (srcset), RC-230 (stream rewrite residual), RC-231 (zh labels).

## 2026-11-20: W6 f2 U1 browser pass of the fork dataset forms — PASS, one lab defect folded into U2

Record `audits/w6_f2_gap_20261120/u1_browser/README.md` (evidence only; no code, no deploy; lab web `dist-8c871ebcb`).

- Playwright (`/usr/bin/python3 -B`), throwaway fork dataset: create dialog → settings save (chunk size 513) → one
  unparsed `.txt` → document chunk-method dialog save (514). Bodies as designed (create = golden key set; PUT keys =
  update goldens minus fixture-only `avatar`/`description` and the vision fixture's `artifact_enrichment_enabled`; PATCH without `pipeline_id`), all code 0; stored profile
  513 (generation 1), document fork config 514, no reset. Throwaways deleted, 0 rows left.
- Harness deviation: the lab account has no default embedding model, so upstream's warning modal blocks the dialog;
  the script adds one only to the browser's copy of `GET /models/default`. Account unchanged.
- F1 (lab only): the document dialog title renders `knowledgeDetails.chunkMethod` (key removed by upstream #21408;
  prod has it). The RC-225 pin does not scan `pages/dataset/dataset/fork-profile/`. U2 adds the key (prod values) and
  widens the pin.
- Review: Grok r1 (codex out; operator 2026-11-20 makes Grok the reviewer until codex credits return), SHIP WITH
  FIXES, 3 wording fixes verified and applied.

## 2026-11-19: RC-227 fixed and deployed — `knowledgeConfiguration.llmModel` in en/zh (lab web `dist-8c871ebcb`)

Branch `lab/rc227-llmmodel` (`4dc19132e`, worktree `/home/jo/rf/ragflow_go-rc227`), merged as `8c871ebcb`. Rebase
prompt L77. No separate record: the evidence is below and in the register.

- `LLMModelItem`'s fallback label `t('llmModel')` had no key. en/zh now have it, with prod's values (`91cb0cd9b`).
- The RC-225 locale-key pin now also scans `fork-profile/components/` and skips `t()` calls that pass a string default.
  Without that skip, the widened scan flagged 13 OCR labels that render their English default (registered as RC-228).
- Gates: the widened pin failed only on `llmModel` before the fix and passes 33/33 after. 2 mutants killed. Jest
  `fork-profile` + `locales` 16/121, oxfmt clean, tsc 61 = baseline.
- Review: in-model fallback (Codex spend cap; work-account token refresh), SHIP, 1 Low (RC-228).
- Deploy: `vite build` (deps-dd5208c0) to `dist-8c871ebcb`, `current` re-pointed (rollback `dist-2d6ede1e7`),
  `ragflow-go-web` recreated. `/` 200, `/api/v1/system/version` 200, missing asset 404, nginx log 0 errors; the served
  en locale chunk carries `llmModel:"LLM"`. No browser check: the fallback is unreachable (both callers pass `label`).

## 2026-11-19: RC-210/212 + RC-211/218 vendored and deployed — fork `1d2360ebc` (invariants 243, 245)

Record `audits/rc211_vendor_20261119/README.md` (design, reviews, forktest, sidecar suite, deploy). Rebase prompt L76
(L71 amended). Branch `lab/rc211-vendor` (`37751217c`, worktree `/home/jo/rf/ragflow_go-rc211`), merged as `d04d36fdf`.

- 8 code files (`chat_model.py`, `llm_service.py`, `dialog_service.py`, `stats.py`, agent `llm`/`agent_with_tools`/
  `message`, `provider_api_service.py`) and 3 pin files at `1d2360ebc`; `chat_model.py` brings RC-210/212 too.
  Closure introduced 0. q1e `llm_service.py` usage-line pins +1.
- Gates: verify, provenance (11 at `1d2360ebc`), host pytest 104 passed, forktest 3150 → 3219 passed (+69 = the new
  pins) with the same 26 pre-existing failures, sidecar suite equal to the RC-144 run, pyright 0/0 in the main checkout.
- Reviews: Codex unavailable on both accounts (spend cap; token refresh), so both passes were the reviewer agent's
  in-model fallback. Diff SHIP WITH FIXES (3 wording findings, folded); lab-seam pass SHIP (no TurnTasks/drain
  outcome change).
- Deploy 16:53Z: preflight clean; api/ingestor/admin recreated at once; verify ×3, manifest digest equal, 0 restarts;
  retrieval 3/3; RC-144 stub turns 6/6 unchanged; logs 0 drift/traceback/panic/error.

## 2026-11-19: RC-226 fixed and deployed — `$$…$$` inside a paragraph renders as display math (lab web `dist-2d6ede1e7`)

Record `audits/rc226_display_math_20261119/README.md`. Rebase prompt L75. Branch `lab/rc226-display-math`
(`e2d86a9aa`, `a13649c00`), merged as `2d6ede1e7`.

- Root cause: the sanitizer keeps only `language-*` on `code`, so rehype-katex renders display mode only for
  `pre > code.language-math`; remark-math gives that only to `$$` on its own lines. One-line `$$…$$`, from
  `preprocessLaTeX`'s `\[…\]` or from the model, was inline math.
- Fix: `remarkDisplayMath` (new `web/src/constants/remark-display-math.ts`, in `MarkdownRemarkPlugins` after
  `remarkMath`) lifts a paragraph-level double-dollar `inlineMath` into a flow `math` node. The register's text-rewrite
  direction was rejected after a probe: a `$$` fence without the list indent closes the list.
- Reviews: sol design SHIP WITH FIXES (F1 BOM offset, F3 raw-HTML skip, F2 accepted, F4–F6 pins); sol diff SHIP WITH
  FIXES (R1 type without index signature, R2 13th mutant recorded). Both folded.
- Gates: pins 18/18, mutants 13/13, full web Jest 224/224 suites 1701 tests, tsc 61 = baseline, oxfmt/oxlint clean,
  render replay 13/23 → 0/23 bad, RC-201 replay 0/8, XSS replay 0 survivors.
- Deploy: `dist-2d6ede1e7` (rollback `dist-03b3c7791`); `/` 200 no-store, asset immutable, missing 404, version 200,
  nginx log clean. Browser smoke (stub chat, free): PASS, 4 display + 1 inline formula, 0 errors.
- Design sent to the ragflow_p1 session before implementation; register has the prod steps.

## 2026-11-19: RC-224 vendored and deployed — fork `3aad236e8` (invariant 246)

Record `audits/rc224_vendor_20261119/README.md`. Branch `lab/rc224-vendor` (worktree `/home/jo/rf/ragflow_go-rc224`),
merged as `916a35230`.

- `vision_pipeline.py` and its 34-case pin file at `3aad236e8` (`PER_FILE_COMMITS`); closure introduced 0; no
  companion file needed (`dialog_service.py` unchanged in the fork range).
- Gates: verify, provenance (2 files at `3aad236e8`), host pytest 104 passed, lab-image `test_vendor` 58 OK, forktest
  on `tests_required` (53 of 55 runnable) 1554 → 1588 passed with the same 2 pre-existing failures, pyright 0/0.
- Sol SHIP WITH FIXES (record wording), folded. Deploy 11:54Z: preflight clean; api/ingestor/admin recreated right after
  the merge; verify ×3 with the repo's manifest digest; smoke 3/3; logs clean.
- Browser: the stub-chat answer is stored with its paragraph breaks and the block formulas render on their own lines.
  Pre-existing, noted: `$$…$$` on one line renders as inline-size math (not centred).

## 2026-11-19: upstream web RC-203/204/207/208 and RC-225 fixed and deployed (lab web `dist-03b3c7791`)

Records `audits/web_upstream_small_20261119/` and `audits/rc225_locale_keys_20261119/`. Merges `26f6b8fcf`
(`lab/web-small-20261119`: one branch per unit) and `03b3c7791` (`lab/rc225-toc-locale`).

- RC-203: `htm` is handled like `html` (locate excluded, viewer opens it); url-less html/htm citations open the viewer
  through one shared `openCitedDocument`.
- RC-208: one `assistantUrlTransform` (upstream #15212's base64 image pattern, `img src` only) in all 5 assistant
  renderers; replay 2/2 data images kept (0 before), 4 unsafe shapes stripped.
- RC-207: `className` only `think`/`retrieving` on `details` beyond the defaults; replay: 9 legitimate shapes
  byte-identical, 4 attack shapes stripped.
- RC-204: the Switch drops only `FormControl`'s injected id, keeps caller ids, and is named by a mounted `FormLabel`.
- RC-225 (new, FORK-LOST, prod + lab): locale keys upstream removed but the fork forms render (`tocExtraction`,
  `chunkMethodTip`) restored; five `common.pleaseSelect` placeholders on a prefixed `t` fixed; scope-aware key pin.
- Reviews: sol on the four units (SHIP ×3, RC-204 SHIP WITH FIXES; F1–F3 folded) and on RC-225 (SHIP WITH FIXES,
  pin coverage; folded, which found the placeholder defect). Mutants killed: 4+4+3+5 units, 6 fold, 4 RC-225.
- Gates: full web Jest 223/223 suites, 1683 tests; tsc 61 = baseline; oxfmt/oxlint clean; RC-192 XSS replay 0
  survivors; RC-201 render replay 0/8.
- Deploy: `dist-26f6b8fcf`, then `dist-03b3c7791` (rollback target `dist-c91758fe2`); `/` 200 no-store, missing asset
  404, `/api/v1/system/version` 200, nginx log clean. Browser: stub-chat LaTeX render PASS; TCM settings page 18/18
  switches named, 0 dangling `aria-labelledby`; 0 raw locale keys.

## 2026-11-19: RC-224 root-caused — `_strip_fallback_answer_text` flattens paragraph breaks (fork defect, prod + lab)

- `vision_pipeline.py:6350` `re.sub(r"\s{2,}", " ", …)` turns every `\n\n` of a referenced answer into a space
  (`dialog_service.py:3861-3862`). Identical in ragflow_p1 and the vendor at `488e7379c`.
- Evidence chain: stub direct probe keeps newlines (stream and non-stream); window answers seq 68–70 unchanged;
  `merge_window_answers` joins with `\n\n`; faithfulness request seq 71 already flat; the regex on the stub text plus
  the fallback markers reproduces the stored message byte for byte. Ruled out on the way: Go relay, claim-anchor
  attribution, locator/citation rewriting, `enforce_citation_vocabulary` (horizontal only), runaway trim.
- P10 `_normalize_markdown_structure` (2026-05-22) restores headings and bullets afterwards, which is why prod shows
  the defect mostly before June and now only on prose and display math.
- Fix belongs in the fork (vendor files are fork-commit sourced); register RC-224 has the production steps and the
  lab follow-up (vendor the fork commit, recreate, re-run `smoke_render.py`). Sent to the ragflow_p1 session.

## 2026-11-19: RC-201 — a LaTeX formula escaped as a whole is de-escaped; lab web deployed (`dist-c91758fe2`)

Record `audits/rc201_latex_20261119/`. Rebase prompt L67 amended. Branch `lab/rc201-latex`, merged as `c91758fe2`.

- Design reviewed by sol (SHIP WITH FIXES; F1 two-letter evidence, F2 block-only row-break exception, F3–F5 text and a
  dead branch, F6 recorded gaps). Diff review sol SHIP, no findings.
- `web/src/utils/chat.ts`: the global backslash collapse is replaced by run-capturing delimiter regexes and
  `unescapeEquation`. 18 pins (P1–P17), 8/8 mutants killed. Full web Jest 218/218 suites, 1632/1632 tests
  (`deps-dd5208c0` install, link removed). oxfmt and oxlint clean; tsc has no errors in touched files.
- KaTeX render replay (`render_replay.mjs`/`.out`): before 6/8 shapes wrong, after 0/8. RC-192's XSS replay
  (`pipeline_replay.mjs`, now picking the new helpers): `XSS_SURVIVORS=0 CODE_TEXT_LOST=0`.
- Deploy: `vite build` to `/home/jo/rf/ragflow-go-lab/web/dist-c91758fe2` (bundle has the new rule, 0 files with the old
  collapse), `current` re-pointed (previous `dist-043e01aca`, the rollback target), `ragflow-go-web` recreated. `/` 200
  `no-store`, a hashed asset 200 immutable, a missing asset 404, `/api/v1/system/version` 200, nginx log clean.
- Browser check (`smoke_render.py`, headless Chrome, stub chat `966f337e…` in script mode, nothing paid): PASS, 0
  KaTeX errors, Δ rendered, aligned and matrix 2 rows each. This also closes the carried-over RC-192 unit B render
  check.
- New: RC-224 (suspected): the stored answer has its newlines collapsed to spaces on the vision answer path, so the
  block formulas render inline. Not located yet.
- Register also: RC-210/212/217 deployed in prod, RC-218 carry-over deployed; RC-211/RC-218 enumeration from prod.

## 2026-11-19: RC-216 — RC-166's unit-tree isolation and the fork tests of code at `488e7379c` are vendored

Record `audits/rc216_fork_tests_20261119/README.md`. Rebase prompt L74. Branch `lab/rc216-fork-tests` (`5bc664fe7`,
`6feacbb55`), merged as `2a551f098`.

- Design reviewed by sol (SHIP WITH FIXES; F1 dropped `test_grounding_unit_locator_inv231.py`, which imports the
  unvendored benchmark harness; the other fixes are wording and predictions).
- `EXACT` gains the isolation module and its pins. 24 files are at `488e7379c` (14 updated, 10 new; closure: nothing
  introduced). `test_vendor` gains 24 `PER_FILE_COMMITS` entries and 2 pins; 4/4 mutants killed.
- Full vendored tree (`forktest.sh`; 15 files failing collection and 1 collecting nothing, excluded in both runs):
  182 failed, 7869 passed and 5 errors before; 81 failed and 8181 passed after. Unique failing ids 186 → 81: 0 new,
  105 fixed, 0 refusals.
- Sol diff review SHIP WITH FIXES (`review_sol_diff.md`); F1–F3 (counts and wording) folded.
- Deploy 08:39Z:
  - preflight: 0 active ingestion tasks (3 idle `visual_graph_due` markers), the stub idle;
  - api, ingestor and admin recreated right after the merge;
  - in each container, `verify` passes and the manifest digest equals the repo's (`fb1e1aea…`);
  - retrieval smoke 3/3, 30 chunks each;
  - logs: 0 drift, traceback, panic or error lines; `/system/version` returns 200.
- `--lab-services` set unchanged (5 failed, 101 passed). `verify`, `provenance`, host pytest 104 passed, pyright
  0/0, lab-image `test_vendor` 58 OK and `test_vendored_inv171` OK.

## 2026-11-19: RC-134/RC-136 re-check — fixed since the RC-144 port; five stale pin files moved to `488e7379c`

Record `audits/rc134_136_pins_20261119/README.md`. Rebase prompt L73. Branch `lab/rc134-136-pins` (`0e43f57ab`,
`b9329c6a0`), merged as `4bc1af13b`.

- The fix `20f1a44f6` is already in the lab: RC-144's closure moved `vision_pipeline.py` and
  `citation_attribution.py` to `488e7379c`, which contains it. RC-136's pins came with it; RC-134's pin file had
  stayed at the base.
- Enumeration: 22 base test files differ at `488e7379c`. 5 have all their code there (or byte-identical) and are
  vendored now (`update --path`, closure: nothing introduced). Of the other 17, 3 follow code still at the base and
  14 carry only RC-166's test isolation: a separate unit, RC-216, with the 34 fork tests added up to `488e7379c`
  that the lab lacks.
- Review: sol diff review SHIP WITH FIXES (`review_sol_diff.md`); F1–F3 (wording, the per-hunk rule) folded, F1's
  14 files and F4 recorded as RC-216.
- Deploy 08:04Z: preflight 0 active ingestion tasks (3 idle `visual_graph_due` markers), the stub idle; api,
  ingestor and admin recreated right after the merge. In each container `verify` passes and the manifest digest
  equals the repo's (`cc15e869…`). Retrieval smoke 3/3 (30 chunks each), logs 0 drift/traceback/panic and 0 error
  lines, `/system/version` 200 through `:13000`.
- Checks: fork tests on the 5 files plus `test_citation_attribution.py`, 194 passed and 19 failed before, 224/224
  after. `verify` and `provenance` pass; host pytest 102 passed, 8 skipped; pyright 0/0; lab-image `test_vendor`
  56 OK and `test_vendored_inv171` OK; `PER_FILE_COMMITS` mutants 3/3 killed.
- Live, stub only: RC-134 PASS non-stream and stream (glued bold bullet and glued heading split). RC-136 is not
  verified live: no one-label record in the stub turn.

## 2026-11-19: RC-214 deployed — the vendor carries the fork's JSON test data and the scripts its tests read

Record `audits/rc214_vendor_test_data_20261119/` (design, sol plan review SHIP WITH FIXES F1–F4 folded, sol diff
review SHIP with 2 Lows fixed). Rebase prompt L72. Branch `lab/rc214-vendor-test-data` (`1f4437833`, `e56560a08`),
merged as `23470cdb8`.

- `safe_name`:
  - admits `.json` under each `TEST_ROOTS` entry and under `test/fixtures/`, after the FORBIDDEN check;
  - `EXACT` gains `scripts/audit_vision_image_refs.py`, `purge_undeclared_metadata.py`,
    `backfill_text_provenance.py` and `docker/jina_runtime/server.py`.
- 7 files are vendored by `update --path`, each at its reader's commit: 6 at the base `22bb64331`, and the inv231
  golden at `488e7379c`. The closure gained no violation. `verify` and `provenance` pass, with 1351 files.
- Checks:
  - host pytest 102 passed, 8 skipped; pyright 0/0;
  - lab-image `test_vendor` 56 OK and `test_vendored_inv171` OK;
  - mutation check 9/9 killed.
- Fork tests on the 9 reader files: 22 → 10 failures. Of the remaining 10:
  - 3 need Redis;
  - 6 need a config: with `--lab-services`, 5 pass, and 1 runs the script in a subprocess that cannot see the
    harness config;
  - 1 is the new RC-215, `rag/conftest.py` stub pollution. That file alone passes 41/41.
- Deploy 07:31Z:
  - preflight: 0 active tasks, the stub idle;
  - api, ingestor and admin recreated together;
  - in each container, `verify` passes and the manifest digest equals the repo's;
  - the api's fork workers are ready.
- Smoke:
  - retrieval 3/3 (Psychology, music, TCM: 30 chunks each, through the tcm-copy API token);
  - throwaway F-h ingest on the new manifest: COMPLETED with run (c)'s exact counts and the stub's 11/11 multiset;
  - logs: 0 drift, traceback or panic lines, 0 error lines, 0 `invalid result`.
- Note: fork `/retrieval` answers 401 to a session token; it needs the API token, as in production.

## 2026-11-19: first fork-path ingest on the RC-144 vendor — PASS (record `audits/ingest_check_20261119/README.md`)

- The F-h driver was run unchanged as ingest-check: O1 pages 1–13 with Docling, vision and TOC, the chat stub in
  strict mode, no paid call. The throwaway dataset is deleted.
- It COMPLETED in about 120 s with run (c)'s exact counts: 16 chunks, 4624 tokens, 16 text points, 1 TOC point and
  21 vision points.
- The stub saw 11 requests with 11 hits, 0 misses and run (c)'s multiset. The delete left no rows, points or objects.
- api, ingestor and admin logs: 0 drift, traceback or panic lines, and 0 error lines.
- Driver drift, not defects:
  - `run-done` stopped at its first SQL query, because `tenant.img2txt_id` no longer exists since rc3. So the ledger
    digest check did not run.
  - The deleted dataset's GET now answers 404, where the driver expects 102.
  - Only A was parsed, so the survivor check names A.

## 2026-11-19: RC-144 ported to the lab (vendor closure at fork 488e7379c) and deployed; live stub check PASS

Operator, 2026-11-18: "the fix needs to be in". Record: `audits/rc144_lab_port_20261118/port.md` (closure table,
tests, review, E-turns before and after). Rebase prompt L71; L1's base wording corrected.

- **Why a closure:** the lab vendor sits at base `22bb64331`. RC-144 (`5077773b8` plus follow-up `488e7379c`) uses
  symbols from 7 fork commits in between (call-kind labels, slices A, S-B and S-C, the inv-231 evidence units).
  - So 34 files moved by `vendor_tool update --path` at `488e7379c`, with no hand edit of vendored bytes.
  - Found beyond the name-level closure (25): test-to-test imports, tests pinning moved behaviour, the coupled
    grounding prompt, and `follow_up.py` with its prompt (a ddmin reduction).
- **Lab-owned edits:**
  - `test_vendor.py` `PER_FILE_COMMITS`;
  - the q1e harness's `llm_service` line pins, 254/260/343/362/410 → 259/265/348/367/415 (review r1 F1, the only
    regression).
- **Checks:**
  - Fork `tests_required` (243), port against baseline: only 2 new failures, a golden JSON the vendor cannot carry
    (RC-214). They pass 90/90 with it.
  - 4 baseline failures are fixed, and the RC-144 pins pass (43).
  - Sidecar suite 40/41: `test_q1e_window` needs docker and passes 75/75 on the host.
  - Host pytest/unittest, pyright 0/0 and `verify` pass.
- **Review:** sol plan review, SHIP WITH FIXES; all 8 findings folded.
- **Deploy:** the preflight was clean, then merge `3de45dbf8` and the api/ingestor/admin recreate back to back.
  `verify` passes, and the api's fork workers are ready. The ingestor's and admin's workers start on first use;
  none started.
- **Live (stub only; reranker and embedding are lab services):**
  - Loop turn: one copy plus the notice "The answer was stopped because it began repeating the same text; it may be
    incomplete." Non-stream and stream.
    - The guarded attempt is engaged: the non-stream answer call now reaches the stub as `stream: true`.
    - Whether the stop fired in the attempt or only at the site trim is not observable with the stub.
  - Plain turn: the text is unchanged, plus citation-fallback markers. The cause is production's behaviour at
    `488e7379c`: on a grounding failure, the turn now stays multimodal on stored-text fallback evidence (S-B
    B2b-2a, `6165e7991`), shown by 0 → 149 `[Evidence` blocks in the answer prompt.
  - **Not exercised:** the grounding success path (the stub's grounding reply is unusable), and ingest after the
    deploy.
  - All turns end `final` with 0 gateway refusals, and the grounding request still carries 7 page images.
  - Retrieval smoke 3/3 (30 chunks each, scores as in S33). `:13000` `/system/version` returns 200 after the api
    recreate (the handover's open check). 0 `byte drift|traceback|panic`.
- **Lab data:** throwaway chat `966f337e…`; `tenant_model` `1cf6ecad…` (`lab-chat-stub`) `model_type` 1 → 9, so the
  stub can stand in as the grounding model. Both are kept for re-runs.
- **Register:** RC-144 lab status fixed; new RC-214 (vendor allowlist for test fixtures and scripts).
- **Open:** RC-214; re-check RC-134/RC-136 (their evidence-unit prerequisite is now vendored).

## 2026-11-18: RC-206 unit 2 — esbuild-jest removed, transformer requires declared, F2–F4 fixed; full suite 218/218

Operator: "if something has no use, it goes", and every found bug gets fixed. Evidence:
`audits/rc206_jest_transformer_20261118/README.md` "Unit 2". Rebase prompt L70 is updated.

- `web/package.json` drops `esbuild-jest` and declares `@babel/core`, `@babel/plugin-transform-modules-commonjs`,
  `@babel/preset-typescript`, `babel-plugin-jest-hoist` and `esbuild` at the versions already resolved.
  - The lockfile is now `dd5208c0…`: 147 packages removed, nothing else changed.
  - New complete install `/home/jo/rf/ragflow-go-lab/web/deps-dd5208c0` (`npm ci --legacy-peer-deps=false`).
    `vite build` passes on it. Use it from now on; `deps-875ab8b8` matches the old lockfile only.
- The transformer now hoists every jest-hoist call (including generic and split calls), parses JSX in `.ts`,
  keeps bare class fields, and keeps `.js` value imports. Pins: `web/jest-esbuild-transformer.test.ts`, 9 cases;
  4 fail before the fix.
- **Review:** sol, SHIP WITH FIXES (`review_sol_u2.md`). All findings are folded:
  - F1: the lockfile `name` (scratch directory name) is restored to `web`;
  - F2: a type-only import pin;
  - F3: a pin renamed;
  - F4: the L70 heading.
- **Gate:** `npx jest --no-cache`, 218/218 suites and 1615 tests. oxfmt and oxlint are clean. Not deployed: test
  tooling only, and the served bundle is unchanged.

## 2026-11-18: RC-206 fixed — web Jest transformer ported from ragflow_p1; full suite 217/217

Evidence: `audits/rc206_jest_transformer_20261118/` (`README.md`, the run outputs). Rebase prompt L70.

- `web/jest-esbuild-transformer.cjs` is ragflow_p1's: babel with jest-hoist and preset-typescript runs only for
  files containing `jest.mock(`, then esbuild runs for every file. Upstream's `ock(` routing sent unrelated files to
  a babel path without TypeScript support.
- Unit A's `@/components/markdown-editor` mock in `parser-config-validation.test.ts` is replaced by a `mermaid`
  mock. Mutation: the old transformer fails the test with the RC-206 error.
- Stale comments: a probe with an imported type and JSX under `jest.mock` passes under the new transformer and
  fails under the old one. The esbuild-jest rationale was removed from 16 test files and reworded in `jest.config.ts`
  and `jest-setup.ts`. The workaround code is unchanged.
- **Gate:** `npx jest --no-cache` on the final tree, 217/217 suites and 1606 tests. oxfmt and oxlint pass on the
  changed files. Node modules: `deps-875ab8b8`, linked and removed afterwards.
- **Review:** sol, SHIP WITH FIXES (`review_sol.md`).
  - F1 (a stale comment in `model-tree-select.test.tsx`) is fixed, and that suite passes.
  - F2–F4 are latent known gaps, identical in ragflow_p1: `.ts` with JSX under `jest.mock`, `unmock`-only hoisting,
    and bare class fields. They are recorded in the README and in RC-206.
- **Open, for the operator:** undeclared transitive babel packages and an unused `esbuild-jest` devDependency.
  Fixing either changes the lockfile and needs a new deps install. Not deployed: the change is test-only.

## 2026-11-18: W6 f1 — the lab web is served on 127.0.0.1:13000; RC-191 and unit B deployed; RC-191 browser smoke PASS

Evidence: `audits/w6_f1_lab_web_20261118/`: `design.md`, `review_sol.md`, `smoke_rc191.py`, and `smoke/`
(screenshots, `smoke_rc191.out`, `writes.txt`, `delete.out`).

- **Premise corrected.** The handover asked for a "lab web rebuild", but there was no lab web to rebuild: nothing
  served `web/`. This is the first build of W6 f1 (plan_v2), under operator decision D4 (nginx on 127.0.0.1 only).
- **Topology:** its own project, `docker/compose.go-web.yml`, with config `docker/nginx/ragflow.go-lab.conf`.
  - nginx 1.31 from `ragflow-go-lab-app:local` (nothing pulled), running as uid 33 on a read-only root with
    `cap_drop ALL`.
  - It joins the internal lab network to reach `ragflow-api:9380/9381`, plus a new non-internal bridge,
    `ragflow-go-lab_web-ingress`, that carries only `127.0.0.1:13000`.
  - No app container was recreated.
  - Host `:9380` is production's, so the Vite dev proxy is not a lab route.
- **Bundle:** `vite build` from HEAD `043e01aca` into `/home/jo/rf/ragflow-go-lab/web/dist-043e01aca`; the symlink
  `current` points to it.
  - The install is a clean `npm ci --legacy-peer-deps=false` in `/home/jo/rf/ragflow-go-lab/web/deps-875ab8b8`. The
    borrowed u7w install lacks the peer `monaco-editor` (the host npm config sets `legacy-peer-deps=true`), so the
    first build failed.
  - The served bundle carries unit B's regex and not the old lookbehind.
- **Review:** sol, SHIP WITH FIXES.
  - F1: `proxy_request_buffering off`, because large uploads would have spooled into the tmpfs.
  - F2: the symlink-resolution wording.
  - Both are folded.
- **Checks after `up`:**
  - `/` answers 200 with `no-store`; a hashed asset answers 200 with immutable caching; a missing asset answers 404.
  - `/api/v1/system/version` is answered by the lab api, `/api/v1/admin/ping` by admin (pong), and `/v1/…` by the
    Go 404, not by the SPA.
  - The port is bound on 127.0.0.1 only.
  - Log scan: web 0×5xx; api and ingestor 0/0/0.
- **RC-191 browser smoke PASS** (Playwright, system Chrome, `tcm-copy@lab.invalid`). On the upstream throwaway
  `e8e9a2b6…` with one unparsed txt:
  - the chunk size changed from 512 to 513 and was saved; the apply dialog opened;
  - Escape closed it, and no `apply-parser-config` request was sent.
  - The throwaway was deleted (code 0, then 404).
  - Side effects: the UI login rotated `tcm-copy`'s session token (the scripts' API token is separate), and the SPA
    sent `PATCH /users/me` on load.
- **Not verified:**
  - Unit B in a rendered chat answer. Lab conversations hold no math, and a live answer is a paid model call. Unit B
    is covered by the Jest pins and the served-bundle check.
  - The nginx resolver after an api recreate.
- **Deploy and rollback:** build into a new `dist-<commit>`, re-point `current`, then
  `docker compose -f docker/compose.go-web.yml up -d --force-recreate`. A config edit also needs a recreate, because
  the single-file mounts keep the old inode.

## 2026-11-18: RC-191 and RC-192 fixed in the lab web; full web Jest green (217/217 suites); not deployed

- **RC-191:** Escape counts as No in the apply-parser-settings dialog. Merged `2abf7a4ef` (sol SHIP). 4 mutants
  killed. Not a production defect.
- **RC-192:** the 11 failing web Jest suites. Evidence: `audits/rc192_web_jest_20261118/` (`units.md`, triage, the
  reviews, `jest_before_summary.txt`, `jest_after_summary.txt`, `pipeline_replay.mjs`/`.out`).
  - **Classification.** The environment hypothesis is refuted. Of the 29 failing tests, 13 are FORK-LOST (ragflow_p1
    fixed them and the lab carries upstream's version) and 16 are TEST-DRIFT.
  - **Unit A** (`e4a03174b`): the drifted tests now follow upstream. Ported production's file-util test and
    `jest-setup.ts` Blob polyfill. The `sortSectionNames` test moves to upstream's new location.
  - **Unit B** (`284c07a14`): `preprocessLaTeX` is back to the fork behaviour. The lookbehind is gone, so formulas
    ending in a letter or a command convert again. Pinned with one pin per input shape (rebase prompt L67).
  - **Unit C** (`284c07a14`): highlight-markdown deliberately does not restore ragflow_p1's DOMPurify string pass,
    which strips HTML inside code fences (production defect RC-205). The tree sanitizer is pinned, and
    `pipeline_replay.mjs` runs the real allow-list: `XSS_SURVIVORS=0 CODE_TEXT_LOST=0` (rebase prompt L68).
    - The restore stays on `lab/rc192-c-dompurify` (`99a820c82`) as the reversible alternative.
  - **Gate:** full web Jest on the merged tree, 217/217 suites and 1606/1606 tests (before: 11 suites and 29 tests
    failing). oxfmt and oxlint are clean on the touched files.
  - **Run with a borrowed install:** Jest ran with `web/node_modules` linked to the `ragflow_go-u7w` install, which
    has the identical `package-lock.json`. The link was removed after the gate.
- **Register:**
  - RC-192 is fixed.
  - New: RC-201 (prod + lab, inner double escapes in LaTeX) and RC-202 (resolved by unit C).
  - New production defect: RC-205 (the embed snippet renders empty).
  - New lab item: RC-206 (the transformer's `ock(` heuristic, fixed in production).
  - Suspected or low, upstream: RC-203, RC-204, RC-207 and RC-208.
- **Not done:** the lab web image is not rebuilt, so nothing is deployed.

## 2026-11-18: ingestor recreated on unit 7b; P1 step 6 PASS; throwaway deleted; unit 7 P1 closed

Evidence: `audits/unit7b_upstream_usable_20261117/p1_u7b/`: `p1_u7b_step6.sh`, `step6/p1_u7b_step6.out`,
`step6/smoke.out`, `step6/delete.out`.

- **Preflight (07:24Z):**
  - The 15 `artifact_enrichment` rows had drained, so the operator's wait-or-recreate question no longer applied.
  - Active `task` rows other than the 3 idle `visual_graph_due` markers: 0. Active `ingestion_task` rows: 0.
- **Ingestor recreated:** it now runs binary `2d963c73…` with config md5 `c758612c…`, the same as api and admin.
  Restarts 0.
- **The queued txt `30f9d8d2…` had already failed on the pre-7b ingestor** at 01:41Z, with
  `Tokenizer: encode title: api key is required`. That is the gap the 7b runtime seam closes.
- **P1 step 6, FAILS=0:**
  - the txt and one 2-page text PDF (`test/benchmark/test_docs/Doc1.pdf`) were parsed with the naive pipeline;
  - both reached `COMPLETED` with chunks;
  - `/datasets/:id/search`, queried with each document's first chunk text, returns a chunk of that document.
  - Snapshot: only the throwaway's `chunks_` collection changed (2→4 points; config hash unchanged).
- **Step 8:** smoke ready 5; TCM, Psychology, music and TCM-rerank each answer HTTP 200 with 30 chunks. Log scan 0/0/0.
- **Throwaway `6c2e070e…` deleted:**
  - code 0, and the list answers 404;
  - the `chunks_…_6c2e070e…` collection answers 404;
  - 0 knowledgebase, document and active task rows remain.
- **Unit 7 P1 is closed.** Next: register items RC-191 and RC-192, then per-field lexical indexing for upstream
  datasets.

## 2026-11-17: unit 7b merged (`0975ff3dc`, `51b52bb19`) and deployed to api and admin 22:50Z; P1 steps 2-5 PASS; ingestor not yet recreated

Evidence: `audits/unit7b_upstream_usable_20261117/`:
- `design.md`: sol r1 and r2 folded;
- `review_r1_sol.md`, `review_r2_sol.md` and `code_review_astra.md`;
- `p1_u7b/run2/p1_u7b.out`.

- **Unit 7b-A (jina runtime embedding seam):**
  - A fork-owned branch in the HuggingFace driver's `Embed` (`huggingface_runtime.go`). It runs when fork mode is
    decided on (`forkmode.On()`) and the Python predicate holds. It posts `/embed {model, inputs, mode, task}`.
  - The SSRF guard is strict except for the operator list `fork_sidecar.embedding_runtime_endpoints`, given as
    exact `host:port` entries. The lab value is `["model-egress:18080"]`.
  - `profile` and `runtime_model_name` are carried with Python's rules. A cross-boundary golden passes on both sides
    (the Python module ran in the lab image before the merge).
  - 64 mutants killed. Rebase prompt: L66.
- **Unit 7b-B (`/api/v1/retrieval` kind dispatch):**
  - `retrievalByKind` sends a request to upstream `AuthMiddleware` + `SearchDatasets` only when every step holds:
    a POST, a user that upstream's identity resolution finds, a body read under the fork's 600 s deadline and
    restored, a `dataset_ids` list where every id is accessible and none has a profile, and no case-folded second
    `dataset_ids` key.
  - Everything else goes to the fork route unchanged (mixed selections keep `fork_profile`).
  - 30 mutants killed. Rebase prompt: L30.
- **Reviews:** sol design r1 and r2 (r1 had finished before the handover; folded). The astra code pass was SHIP
  WITH FIXES:
  - F1: a null coordinate or null vector in a runtime answer is now refused;
  - F2: the case-folded `dataset_ids` key now goes to the fork.
  Both are pinned, and both pins fail on the pre-fix source.
- **Found by the P1 re-run (unit 7 defect, fixed `51b52bb19`, sol SHIP):**
  - `ChunkStore` passed retrieval's `row_id()` (an Infinity function) into Qdrant's `with_payload`. Qdrant 1.19
    answers HTTP 400, so every upstream search and upstream `/retrieval` answered code 102.
  - Measured directly on lab Qdrant (`row_id()` gives the 400; `_score` and plain keys are accepted).
  - The fix leaves names ending in `()` out of `with_payload`. Pin: `TestChunkStorePayloadSelectorSkipsEngineFunctions`.
- **Verification:**
  - full unit suite on the merged 7b tree rc=0 (169 ok);
  - affected packages after each fix rc=0;
  - vendor tree verified.
- **Deploy (api and admin only):**
  - Backups: `backups/ragflow_go_20261117T223841_pre_u7b.sql.gz` (dump complete),
    `ragflow_server.pre-u7b-20261117T223841` (`f75f2c0c`) and `service_conf.go-lab.yaml.pre-u7b-20261117T223841`.
  - Binary `2d963c73…`, built from `51b52bb19` with the `build-u2adm` caches (office_oxide 0.1.16), LLD 20.1.8. Each
    mode's help prints usage.
  - Binary and config were installed by write-and-rename (new inode), so only the recreated api and admin read them.
    The ingestor still runs `f75f2c0c` with the old config by design.
  - 0 restarts. Log scan 0/0/0.
- **P1 re-run, steps 2-5 and 7: all PASS** (`run2/p1_u7b.out`, FAILS=0):
  - add-chunk on upstream dataset `6c2e070e…` embeds through the runtime into `chunks_…_6c2e070e…`;
  - `/datasets/:id/search` finds the chunk;
  - `/retrieval` with the upstream dataset is the upstream answer with the chunk;
  - with a fork dataset, the fork answer;
  - mixed, `fork_profile`;
  - unauthenticated, the fork's 401.
  - Snapshot control: only the throwaway's `chunks_` collection (1→2) and the tenant collection grew. The upstream
    dataset has 0 points there; the growth is the enrichment re-run (a stated confound).
- **Not done: P1 step 6** (naive parse of the queued txt `30f9d8d2…` plus one PDF). It needs the ingestor on the new
  binary and config, and therefore an ingestor recreate.
  - 15 zero-spend `artifact_enrichment` rows are still draining, one at a time. A recreate restarts the in-flight
    one; it holds the tenant index lock.
  - Operator choice: wait for the backlog, or recreate now and accept that the in-flight enrichment re-runs.
- **Also during this session:**
  - RC-188 web Jest suites fixed (`ea83083f8`); RC-191 and RC-192 registered.
  - Unit 7b-A's first test run on the default build root deleted `build/native/office_oxide` (0.1.9, a stale pin for
    this branch). It was restored from `office_oxide.rc1-0.1.9`. Use `build-u2adm` (0.1.16) for this branch.

## 2026-11-17: unit 7 P1 acceptance FAILED at step 3 (upstream embedding); unit 7b opened; enrichment re-run spends nothing

Evidence: `audits/unit7_create_form_20261117/p1_20261117/`.

- **P1 step 3 FAILED.** An upstream dataset created with `?dataset_kind=upstream` (no profile row, as designed)
  cannot embed in the lab:
  - Upstream Go's HuggingFace driver is the hosted router: it posts `{inputs}` to
    `<base>/hf-inference/models/<model>`, requires a key, and expects `data[].embedding`.
  - The lab's HuggingFace instances point at the jina runtime (`model-egress:18080`). It serves
    `/embed {model, inputs, mode, task}` and returns `{data: [[…]]}`. The fork's Python client
    (`HuggingFaceRetrievalRuntimeClient`) speaks that contract; no Go driver does.
  - Add-chunk and dataset search both fail with `api key is required`, and the parse would fail the same way.
  - The upstream parse (doc `30f9d8d2…`) is still queued behind the enrichment backlog.
- **Gap the design missed:** in fork mode, `POST /api/v1/retrieval` is the fork's route (Gate Q1). It refuses any
  dataset without a profile, so upstream-only retrieval through the SDK endpoint is refused. Chat already dispatches
  by kind (`chat_fork.go`); `/datasets/search` serves upstream.
- **P1 cells PASS** (`nonembed.out`):
  - fork create with `dataset_kind=fork` and with it absent (profile row written);
  - unknown `dataset_kind` refused;
  - nav and wiki-graph keyword gates refused by name on upstream, and not gated on fork;
  - delete of a never-indexed upstream dataset plus the fork throwaways.
  - The mixed retrieval is refused with the fork route's `fork_profile` wording; the design had attributed
    `fork_profile_mixed` to this site.
- **Deploy control holds** (`snapshot_after1.tsv`, `facets_after1.txt`): 14 collections, configs identical. Only
  dataset `415b04a6…` grew, and that is the enrichment re-run's own writes (a stated confound).
- **Enrichment re-run:** the operator approved the paid re-run, but the lab has no paid VLM path:
  - `fork_sidecar.chat_model: stub` routes the VLM lane to the local chat stub (`ChatEndpoint`).
  - `enrichment_vlm_call_cap` is unset; in the lab 0 means no call, while production's 0 means unbounded.
  - Every re-run ends `lane: capped` with 0 calls and $0. The cap was not raised, because stub answers would be
    stored as verdicts. The rows re-arm when the lab runs cloud mode with a cap above 0.
- **Ingestor throughput (lab, pre-existing since P5 U2):** enrichment children waiting in fork admission each hold one
  of the 5 ingestor workers. Freed workers take the next message in stream order, so a later parse of any kind
  waits behind the whole enrichment backlog.
- **Unit 7b (opened):** make upstream datasets usable end to end in fork mode:
  1. a Go embedding path for the jina runtime with the Python predicate and wire contract (query and passage mode,
     optional key, dimension check, a cross-boundary golden);
  2. kind dispatch on the fork's `/api/v1/retrieval`;
  3. the remaining upstream ingestion prerequisites found by the enumeration.
  The P1 acceptance re-runs after its deploy.

## 2026-11-17: units 7 and 4 merged (`06b36820d`, `7d336c266`) and deployed 19:37Z; ingestor paused

- **Unit 7:**
  - Both create forms. Upstream datasets on Qdrant go through `ChunkStore` behind a per-dataset router, with ten
    feature gates and `?dataset_kind`.
  - Review: astra design r1/r2, code r1 (4 regressions fixed), sol C0/v3/W1.
  - Evidence: live Qdrant gates PASS, and the C2l live mutant was killed.
  - P1 precheck (`p1_20261117/precheck.md`): 27/27 datasets profiled. The `trial-kb` leftover (6 points, no dataset)
    stays by operator decision, unreachable behind the router.
- **Unit 4:** enrichment failure handling (RC-154 lab). Review: astra design r1/r2, code r1 (F1-F6). MySQL and NATS
  pins pass.
- **Combined branch:** full suite rc=0, 169 ok; vendor tree verified.
- **Deploy:**
  - Binary `f75f2c0c521645dd`. DB backup `backups/ragflow_go_20261117T193659_pre_u7u4.sql.gz`; old binary
    `backups/ragflow_server.pre-u7u4-20261117T193659`.
  - `--migrate` created `fork_resource_hold` and converted 26 legacy `exhausted` verdicts. Unit 8's step ran as
    cell A (no-op).
  - Recreated api, admin and ingestor (the vendored `cv_model.py` changed): sha matches, 0 restarts.
  - Smoke: 4 datasets with 30 chunks each. Log scan 0/0/0.
- **Paused:** the 26 converted rows began their designed one-time re-run. That calls the paid VLM (OpenRouter), and
  the operator's OK for the spend had not been asked, so the ingestor was stopped at 19:38Z. The rows were handed back
  cleanly ("leaving for redelivery"), and all 26 are waiting at progress 0. About 1 VLM call may have run.
- **Open:**
  - Operator OK for the re-run spend, then restart the ingestor.
  - Unit 7 P1 acceptance (API path: upstream create, parse, chunk operations, retrieval, mixed refusal, delete,
    snapshot compare). It needs the ingestor.

## 2026-11-17: U0b native jina-v4 loader merged `23dc24620` (lab copy of the runtime; not deployed anywhere)

- **What:** `docker/jina_runtime_lab/` loads jina-embeddings-v4 at revision 853c867b on transformers 5.23.0 with the
  native `Qwen2_5_VLForConditionalGeneration`, without remote code. Design
  `audits/deprecated_colpali_20261116/u0b_native_loader_design.md` v1.1 + §5.1; sol design r1 and code r1 folded in.
- **Gate history (evidence directories `u0b_gate_20261117`, `b`, `c`, `d`, `d_reeval`):**
  - JinaDrift on page multivectors three times. Two loader causes were found and fixed: 5.23's windowed vision SDPA
    against the frozen masked SDPA, and the bf16 LoRA merge, now an unmerged side path.
  - The third cause was production's own runtime: RC-185 rotary buffers degraded after a CPU fallback.
  - After production fixed RC-185 and restarted (16:18Z), the gate at batch 1 gave 161/161 outputs bit-identical to
    production. Re-evaluated with runtime identity proven: PASS.
  - Padded batch-8 drift is recorded as a measurement. Production serves at batch 1, and so does this runtime.
- **Pins:** 62 CPU pins pass (re-run by the main agent), with mutants killed in every round.
- **Next:** production adoption (`jina-hf-runtime` off transformers 4.x, colpali Track A) is the operator's decision via
  the prod session. In-process adapter 1 (RC-162) can reuse the loader.

## 2026-11-17: unit 8 (`ModelTypeDecision` layout step in `--migrate`) merged `a216103db` and deployed

- **Design:** `audits/unit8_modeltype_20261117/design.md` v3. Operator option (b), plus check E3 accepted by the
  coordinator. Rebase entry L38, limits L38-a to L38-g.
- **Review:** astra design r1 and r2, code r1 SHIP WITH FIXES (F1 swallowed probe errors, F2 early return on the
  marker, F3 strict parse), all folded in.
- **Bug found on MySQL:** GORM v1.25.7 `Migrator.HasColumn(tableName, …)` panics, so the first version would have
  crashed every MySQL `--migrate`. The probes now go through an error-checked catalogue.
- **Evidence:**
  - full unit suite 168 ok;
  - unit mutants killed (`mutation/results.txt`);
  - 7 MySQL pins pass and 7 MySQL mutants (M13a, M13b, M17, M21, M27, M29, M30) are killed on lab MySQL 8.4.5, run
    by the main agent.
- **Dry run, Arm 1** (`u5_dryrun_arm1_20261117/`): the lab DB was copied into a throwaway MySQL and `--migrate` run
  twice.
  - Run 1 lands in cell D and writes the marker row only. `tenant_model` is identical across all three snapshots, and
    the schema is identical.
  - Run 2 changes nothing.
  - Arm 2 (a DB built by an upstream binary, to exercise cell E) is deferred until an upstream database is adopted.
    The cell E renumber is pinned on MySQL fixtures (P10, P13a).
- **Deploy:**
  - Binary `6fe9773dfcb885c5`. App stopped; DB backup `backups/ragflow_go_20261117T135932_pre_u8.sql.gz` (58 tables); old
    binary `backups/ragflow_server.pre-u8-20261117T135932`.
  - `--migrate` logged `model_type layout step cell D rows 0`. Marker `model_type.layout = vision128-decision512`.
    The `tenant_model` histogram is unchanged (1×2, 9×1, 130×2, 272×1).
  - Started api/admin/ingestor: sha matches, 0 restarts.
  - Smoke: ready 5, 4 datasets with 30 chunks each. Log scan 0/0/0.

## 2026-11-17: fork predicate (seam unit 6a) merged `d6d587e18` and deployed

- **Design:** `seam_audit_20261114/fork_predicate_design.md` v1.2 (sol r1 and r2), implementation record §6, rebase
  entry L57.
  - One fork-mode signal (`internal/forkmode`), set from the doc engine before `dao.InitDB`.
  - `checkForkMode` refuses an off-mode start over existing fork profiles, in all four server modes.
  - `internal/forkprofile` (Scope/Of/Config/Any/Guard) reads no fork table when fork mode is off. About 43 sites are
    gated, including the paths from unit 5 and RC-153 unit 3.
- **Review:** astra code review r1 SHIP (`fork_predicate_code_review_r1_astra.md`).
- **Evidence:**
  - full unit suite on the merged tree: rc=0, 168 ok;
  - 42 mutants killed;
  - MySQL integration admin, dao, service/document, service/file and service/dataset all ok on lab MySQL. Two older
    service/document lock tests were moved to `mysqltest` so they run under the per-database grant.
- **Deploy:**
  - Binary `2a32ebb9d1e9e4c3`; every mode's help works. Old binary `backups/ragflow_server.pre-forkpred-20261117T020210`. No
    schema change.
  - Preflight clean. Recreated: sha matches, 0 restarts.
  - Smoke: ready 5, 4 datasets with 30 chunks each, in fork mode. Log scan 0/0/0.
  - Off-mode check: a one-off `--api` with `DOC_ENGINE=elasticsearch` over the lab DB refuses before serving: "fork mode
    is off … but fork_dataset_profile holds 27 row(s)", rc=1 (`fork_predicate_offmode_refusal.txt`).

## 2026-11-17: unit 5 small fixes merged `7f2cdac23` and deployed

- **Fixes** (`audits/u5_small_20261117/`, rebase entries L52-L56):
  1. `--repair-linked-files` writes its JSON report to a required `--report <path>` file, created exclusively. A
     one-off lab run binds a host directory, e.g. `-v <hostdir>:/report --report /report/<name>.jsonl`. This closes
     the 2026-11-14 open item ("filter on lines starting with `{`").
  2. The dataset-file link copy and the LOCAL link are each one transaction, folder or File lock first. On a lock
     conflict they retry through one shared helper, `dao.RetryLockConflicts`, also used by user delete. Exhausted
     retries log at error level as `lock-conflict` and write an audit event (enterprise only).
  3. RC-169: the fork dataset create runs upstream's quota, CheckTenant, CheckFeature and GrantResourceOwner checks
     (the grant inside its transaction).
  4. RC-170: the fork update renames the dataset folder, after the knowledgebase lock. Both rename routes map
     1213/1205 to `CodeConflict`.
- **Process:** short design note; astra code review r1 SHIP WITH FIXES, with F1 (async link lost on deadlock) and F2
  folded in, F3 closed here, and F4 registered as RC-172.
- **Evidence:**
  - every unit mutant killed;
  - MySQL pins I1 (link vs dataset delete) and I2 (link vs rename, one victim; the link completes in both outcomes)
    pass 3 of 3 on lab MySQL 8.4.5;
  - integration mutants i1r and i3 killed.
- **Deploy:**
  - Binary `2979c03fa8bb7047`, offline `build-budget`. Every mode's help works; `--repair-linked-files` documents
    `--report`.
  - Old binary `backups/ragflow_server.pre-u5-20261117T013312`. No schema change.
  - Preflight 0/0/0/0. Recreated api/admin/ingestor: sha matches, 0 restarts.
  - Smoke: ready 5, 4 datasets with 30 chunks each. Log scan 0/0/0.
- **Live checks:**
  - `u5_live_e2e.{sh,out}` 5/5: a fork rename renames the dataset folder in place, and a later upload creates no
    second folder.
  - RC-146 link regression (`u5_rc146_regression.out`): 10/10. The script has 10 checks; the earlier "12/12" was a
    miscount.

## 2026-11-17: RC-153 unit 3 merged `dee088cc0` and deployed 00:33Z

- **Scope:**
  - RC-153 item 1: the bucket is the File's parent, recorded per item and tree entry.
  - RC-153 item 3, and RC-164 D1-D6, D8 and D7c: one lifetime predicate over File rows and commit items, released
    only after the rows go.
  - Folder moves keep the folder id.
  - RC-163: duplicate file ids are refused before any Put.
  - Lock protocol: parent-row locks for upload, folder create, CreateSpace and the addFileFromKB writers; the
    tenant-root lock first for folder moves and dedup.
- **Process** (`audits/rc153_items13_20261116/`):
  - enumeration r2 with sol r1;
  - design v1, astra r1 REJECT, v2, astra r2 SHIP WITH FIXES (3 fold-ins);
  - implementation in the worktree `ragflow_go-rc153u3`, 12 commits;
  - astra code review r1 SHIP WITH FIXES: F2, F3 and F7 fixed; F1 and F4 registered as RC-167 and RC-168; F6 added to
    the design.
- **Evidence:**
  - full unit suite green (166 packages);
  - unit mutants 97 + 6, all killed;
  - 14 MySQL integration pins plus C15 pass on lab MySQL 8.4.5. They ran on a throwaway database and user through
    `docker/go-lab-mysql-it.sh`; the test user's lock-wait probe reads `performance_schema.data_lock_waits`.
  - 15 of 15 integration mutants killed (`mutation_results.md`). The main agent re-ran the touched packages on the
    final branch: rc=0.
- **Deploy (operator "All yes"):**
  - Build: binary `5d49a7303498a2df` (offline `build.sh --go`, `build-budget`, lld). Every mode's help, including
    `--migrate`, runs in the image.
  - Preflight 0/0/0/0. App stopped.
  - DB backup `backups/ragflow_go_20261117T003046_pre_rc153u3.sql.gz` (58 tables). Old binary
    `backups/ragflow_server.pre-rc153u3-20261117T003046`.
  - One `--migrate`: `file_commit_item.new_bucket` and `old_bucket` added, nullable varchar(32).
  - Leftover cleanup (§3.4):
    - 2 old-layout commits with their 2 items, from the unit 1 live check, deleted in one transaction after a dry run
      with count assertions;
    - their `.objects` keys were already absent; 2 orphan upload objects removed (`u7_residue_objects.tsv`).
  - Started api, admin, ingestor: sha matches, 0 restarts.
  - Smoke: ready 5; TCM, Psychology, music and TCM-rerank each returned HTTP 200 with 30 chunks. Log scan 0/0/0.
- **Live check** (`u7_live_e2e.{sh,out}`): 17/17 PASS.
  - Subfolder commit: the live read returns the committed bytes, and the object is in the parent's bucket.
  - Two Files share one object. After a move, the sibling still reads, the moved File reads, and its history reads.
  - After a delete, history still reads.
  - A folder move keeps the folder id.
  - A duplicate file id is refused with 400.
  - Folder delete removes every row and releases every `.objects` key. Only the superseded upload originals stay
    (D7b, RC-168 item 7), and they were removed by hand.
  - The unit 1 live check, re-run: 12/12.

## 2026-11-16: RC-153 unit 1 (commit guard) merged `ed8fcf9e9` and deployed 21:12Z; P5 U2 queue stopped RED

- **RC-153 unit 1** fixes RC-153 item 2 and the RC-149 residual. The commit guard runs G0 identity, then G1 Update
  on the folder, then per target G2 tenant, G3 Update, G4 not a folder and G5 LOCAL source, then G6 rename collision.
  - Pin and review evidence (all in `audits/rc153_commit_authz_20261116/`):
    - sol code review r1 accepted with fixes, folded;
    - 45 of 45 mutants killed (`mutation_results.md`);
    - unit tests green for `service/file`, `handler` and `entity`.
  - Deploy 21:12Z (operator: "All yes").
    - Build: binary `c6add195dc69006a`, offline `build.sh --go` from `f3df3a316`, root `build-budget`, lld. Every mode's
      `--help`, run inside `ragflow-go-lab-app:local`, exits 1 with usage. The host has no GLIBC 2.38, so help must run
      in the image.
    - Install: the old `7d404394` is backed up as `backups/ragflow_server.pre-rc153u1-20261116T211240`. No schema
      change, no migrate. Preflight act=0 typed=0 children=0 abstain=0. Recreated api/ingestor/admin: the sha inside
      each matches, 0 restarts.
    - Smoke: ready 5; TCM, Psychology, music and TCM-rerank each returned HTTP 200 with 30 chunks. Log scan 0/0/0.
    - Live check (`rc153u1_live_e2e.{sh,out}`, throwaway rows): 12/12 PASS.
      - The owner's modify is accepted, and the live read returns the committed bytes.
      - Refused with 400 and the expected message: a folder target, a knowledgebase File, a rename collision.
      - A File outside the tree is refused with 404, and its location is unchanged.
      - No File or document rows are left.
      - Run 1 had 2 FAILs from the script's own expectation (the message ends in `: <id>`). Fixed and re-run
        (`rc153u1_live_e2e.run1.out`).
      - The throwaway folders' commit rows and objects stay behind. That is history, kept by design (RC-164 D7c).
- **P5 U2:**
  - c804462f GREEN (`12bce26a0`).
  - a6b6a296 RED (`18ddab02a`): non-reclaimable peak 16.606 GiB against a 16 GiB gate, with two parse children of about
    5.6 GiB each running concurrently. It completed 18 of 18 ranges with 0 OOM.
  - Queue stopped.
  - Reassessment: the RED is the design's predicted two-canonical cell (`c1 ‖ c2`, 15-16.5 GiB, reported separately,
    `p5_u2_fewer_workers_design.md`).
  - Split of `mem200` (samples with two or more children above 5 GiB RSS):

    | Document | Peak in that cell | Peak outside it |
    |---|---|---|
    | a6b6a296 | 16.606 GiB | 15.597 GiB |
    | c804462f | 15.274 GiB | 13.949 GiB |

  - Steady state stays under 16 GiB in both. The cell went 0.1 GiB over its prediction, under the 20 GiB limit, with
    0 OOM. All three large documents completed, so the queue is not re-armed (`verdicts.txt` note).
- **U0a (colpali design §8 Track A): the lab runtime moved to transformers 5.23.0, 2026-11-16 ~21:55Z** (operator Q8
  "All yes"). `.runtime/vision/site-packages` changed four packages:

  | Package | From | To |
  |---|---|---|
  | transformers | 5.8.1 | 5.23.0 |
  | huggingface_hub | 1.21.0 | 1.33.0 |
  | tokenizers | 0.22.2 | 0.23.3 |
  | hf_xet | 1.5.1 | 1.8.0 |

  - The wheels were hash-checked against PyPI and installed by RECORD into a copy of site-packages. The previous
    directory is kept as `site-packages-tf581-pre-u0a`. Before the swap, every installed package's bound allowed 5.23
    on Linux.
  - Checks on a candidate runtime (`.runtime/vision-tf5`) before the swap:
    - 13 consumer test files: the same 207 pass and the same 18 fail as the old runtime. All 18 are pre-existing lab
      gaps: a missing `scripts/vidore_ladder.py` and missing `torchvision.transforms.v2`.
    - Imports work: `smart_resize` gives the same output as before; also SparseEncoder, the docling layout and
      tableformer models, and DocumentConverter.
    - Docling parse of 4 PDFs (Doc1-3, `stux_p138-161` with 6 tables): **byte-identical markdown**.
  - Swap: preflight 0/0/0/0; recreated api/ingestor/admin (transformers 5.23.0 in each, 0 restarts).
  - Live checks:
    - Smoke: 4 datasets returned HTTP 200 with 30 chunks each. Log scan 0/0/0.
    - Live parse (`audits/deprecated_colpali_20261116/u0a_live_parse.{sh,*.out}`, throwaway datasets): Doc2.pdf
      parsed end to end (progress 1, 1 chunk).
    - `stux_p138-161.pdf`: range 0-12 parsed and indexed (plan, canonical and index children all exit 0, 14 text
      points). Range 12-24 was refused with `OCR_REVIEW_REQUIRED` (py3langid confidence 0.314 < 0.7), the fork's
      content gate and not transformers.
  - Finding (U0b implementer): hub 1.33's `snapshot_download(revision=<commit>)` ignores `HF_HUB_OFFLINE` on a
    hub-0.x cache unless `local_files_only` is passed. No lab call reaches it: `vision_retrieval_model` passes no
    revision and tries `local_files_only=True` first, and the deepdoc calls are fallbacks without a revision.
- **RC-153 unit 3:** enumeration r2 `51f8faf87` (sol r1 `59fb4885e`). Register RC-164 (D1-D9), RC-165 and RC-166.

## 2026-11-14 — RC-146/147 linked files U0-U3 merged (`e32df0429`; not deployed); P5 U2 queue r1 GREEN, r2 RED (GPU)

- RC-146/147 (register): audit → review → design → review → implement in
  `audits/rc146_147_linked_files_20261114/` (enumeration + sol r1; design v1.2 by Fable + sol r1/r2; code review r1
  SHIP, Low findings folded). Branch `lab/rc146-linked-files` (worktree `ragflow_go-rc146`), 4 unit commits, each green
  on its own. Main agent re-ran `GO_LAB_BUILD=…/build-u2adm docker/go-lab-test.sh ./internal/service/...
  ./internal/dao/... ./internal/admin/... ./internal/storage/...`: rc=0, 17 ok; spot mutation of the U2 filter fails
  its pin. Upstream-PR candidates (class B); `InsertDocument`'s signature and fork test helpers differ from upstream.
  Next: U4 repair (dry run for the operator), U5 labdata.
- Deploy 2026-11-14 21:33Z (operator go, queue still waiting on the GPU): binary `7317bb779b95a592` (offline
  `build.sh --go`, root `build-budget`, lld; `--api|--admin|--ingestor|--syncer --help` exit 1 with usage), old
  `faa0727b1b326305` backed up as `backups/ragflow_server.pre-rc146-20261114T213307`; no schema change, no migrate.
  Preflight act=0 typed=0 children=0. Recreate api/ingestor/admin: binary sha checked inside, 0 restarts. Smoke
  (`revendor_r34_step3a/datastep/smoke.sh`): ready 5, TCM/Psychology/music/TCM-rerank HTTP 200, 30 chunks each; log
  scan 0/0/0. Live e2e on throwaway datasets (`audits/rc146_147_linked_files_20261114/rc146_live_e2e.{sh,out}`): 12/12
  PASS (link into a dataset holding its own `x.txt` → copy at `x(1).txt` with the source bytes; source File keeps one
  mapping; copy survives the source dataset's delete; deleting the copy keeps the target's own object; no rows left).
  The P5 U2 attempt-2 queue will run on this binary (admission code unchanged).
- RC-146/147 U4 (repair, `--repair-linked-files`, dry run by default; `--apply` refuses while tasks are active) and U5
  (labdata linked import) merged `607a8dc18` after code review r1 (sol, SHIP WITH FIXES; F1-F4, F6, F7 folded; F5
  settled by the production check, register RC-146). Main agent re-ran the 8-package suite: rc=0, 25 ok. Binary
  `303b0175` built (help lists the mode); not installed, the running binary stays `7317bb77`. Dry run against the lab
  database (one-off `docker compose run` of the api service with the new binary, read-only): 116 pairs, all `sound`,
  nothing to repair, so no `--apply` is needed (`audits/rc146_147_linked_files_20261114/repair_dryrun_20261114.jsonl.gz`).
  Closed 2026-11-17 by unit 5 fix 1 (`--report` file). Was open (Low): the app logger also writes to stdout, so the JSON report interleaves with log lines; filter on lines
  starting with `{` until the mode writes its report to its own stream.
- 2026-11-15: RC-146/147 U6 merged `efedf14f7`, not deployed. A dataset-file link now carries the source's active
  `ocr_override`: an object whose normalised mode is not `inherit`, stored as it is, replacing the target's whole.
  - Origin: the operator's decision, relayed by the ragflow_p1 session (design §9; the same rule in the fork port).
  - Process: design §10 v1.1 (sol r1 SHIP WITH FIXES, folded); implemented in the worktree `ragflow_go-u6`;
    11 pins plus an in-memory deep-copy check; mutations m1-m7 each fail their named pins; code review r1 SHIP
    (`u6_code_review_r1.md`).
  - The main agent re-ran `go-lab-test.sh ./internal/service/document/...` (rc=0, ok) and `./internal/forksettings/...`
    (ok).
  - Deploy 2026-11-15 13:08Z (operator approved). It carries U4/U5 and U6.
    - Binary `171cd6b650f0788f`, built offline from `e63e5bff4` with `build.sh --go` (root `build-budget`, lld).
      `--api|--ingestor|--admin|--syncer|--repair-linked-files --help` each exit 1 and print usage.
    - The old `7317bb77` is backed up as `backups/ragflow_server.pre-u6-20261115T130817`. No schema change, no
      migrate.
    - Preflight act=0 typed=0 children=0, and the P5 U2 GPU gate was still waiting.
    - Recreated api/ingestor/admin: binary sha checked inside each, 0 restarts.
    - Smoke: TCM, Psychology, music and TCM-rerank HTTP 200 with 30 chunks each; log scan 0/0/0.
    - Live check on throwaway datasets (`u6_live_e2e.{sh,out}`): 4/4 PASS. The active source override is carried;
      the inherit one is not, and the target's value stands; no rows are left.
    - First run: 1 FAIL from the script's own expectation (the SQL helper prints `NULL` for an absent key), fixed
      and re-run.
    - Gap: the enrichment comparison in the live check is NULL against NULL, because neither config sets the key.
      The pin `10_non-OCR_keys_come_from_the_target` covers it.
- 2026-11-15: user delete keeps still-mapped Files (the RC-146/147 lab gap) merged `cf7697442`, deployed 20:26Z.
  - Rule: a File of the deleted user stays when a surviving document maps it, with its row, its object and the
    survivors' mappings. A File object also stays while any File outside the delete names its address. That address
    can be shared because commits store content-addressed, and a moved File keeps its creator.
  - Repair mode gains `owner-gone`: an unmapped LOCAL File whose tenant and creator rows are both gone. Apply removes
    the object (unless another File names it), then the row, then the empty folder bucket. This is the one stated
    exception to the repair's "no object removed".
  - Process:
    - design `user_delete_keep_design.md`: v1, then v3 after sol r1 and r2, then v3.1 at implementation;
    - implemented in the worktree `ragflow_go-userdel`, commits `ecc230861`, `943d3ce56`, `0dda58868`;
    - code review sol r1 and r2, both SHIP WITH FIXES, folded in;
    - the review cap was reached, so the last fix (another creator's File at the same address, a pre-existing gap) was
      checked by the main agent, not reviewed.
  - Pins K1-K26 (plus K22b) with 34 mutants, each failing its pin (`user_delete_keep_mutations.md`). The main agent
    re-ran `go-lab-test.sh ./internal/admin/... ./internal/service/document/... ./cmd/...`: rc=0, all ok.
  - Recorded and not pinned:
    - the link-versus-delete race;
    - MySQL snapshot semantics;
    - the 1000-id chunk boundary;
    - the joined-tenant kept File;
    - `owner-gone` removing the object before the transaction's re-read (the next run reports it).
  - Register: RC-152 (production's step 1, the same gap) and RC-153 (file-commit subsystem defects found in review).
  - Deploy 2026-11-15 20:26Z (operator approved).
    - Binary `7d404394b1337b2e`, built offline from `7c2c4c326` with `build.sh --go` (root `build-budget`, lld). It was
      capped at 4 CPUs and 7 GiB because the host had 10 GiB available and swap was full.
      `--api|--ingestor|--admin|--syncer|--repair-linked-files --help` each exit 1 and print usage. The repair help
      names `owner-gone`.
    - The old `171cd6b6` is backed up as `backups/ragflow_server.pre-userdel-20261115T202650`. No schema change, no
      migrate. Preflight act=0 typed=0 children=0, and the P5 U2 GPU gate was still waiting.
    - Recreated api/ingestor/admin: binary sha checked inside each, 0 restarts. Log scan since the deploy 0/0/0.
    - Smoke: Psychology, music and TCM-rerank HTTP 200 with 30 chunks each. **TCM (no rerank) failed 3 of 3** with code
      100: "Vision late-interaction branch failed: model-egress read timed out (120 s)".
      - Not this change: no code on the retrieval path changed since `e63e5bff4`.
      - The shared `jina-hf-runtime` serves one request at a time. Since the deploy it ran 14 encodes of about 2 minutes
        each, all from production `ragflow_test` (the TCM Test enrichment). Every lab request through the jina egress
        completed quickly once served.
      - Production later traced it to a CUDA out-of-memory in `jina-hf-runtime` (register RC-154, RC-155) and freed
        the VRAM. The re-run on 2026-11-16 passed: TCM HTTP 200, 30 chunks in 8 s; Psychology, music and TCM-rerank
        also 30 chunks each; log scan 0/0/0.
    - Live check on throwaway users (`userdel_live_e2e.{sh,out}`, `admin_deluser.sh`), through the real admin and
      tenant APIs: 13/13 PASS.
      - Setup: X uploads two LOCAL Files and links FX into a team dataset; Y joins the team and links FX into Y's own
        dataset.
      - Admin deactivates and deletes X. FX's row, Y's mapping and the object stay, and Y still downloads the same bytes.
        The control File FX2 loses its row and its object. The result says "Kept 1 files still linked by other users'
        documents".
      - Y deletes its dataset, and FX's `create_time` is backdated 2 h on that throwaway row. The repair dry run lists
        exactly FX as `owner-gone`, beside 116 `sound` entries.
      - `--apply` removes FX's object and row, and the folder prefix ends up empty. The final dry run shows
        `{"sound":116}`, and no throwaway users, files or datasets are left (`userdel_repair_*.jsonl.gz`).
      - Two earlier runs failed in the script itself:
        - The first failed at admin login and created nothing: the admin password is stored as base64(password).
        - The second skipped the required deactivation, so the delete was refused before doing any work. Its
          throwaway users were then deactivated and deleted with `admin_deluser.sh`; with nothing kept, everything
          went.
        - Both were fixed in the script.
- Fork-predicate design (seam audit, `audits/seam_audit_20261114/fork_predicate_design.md` v1.2, sol r1 + r2 folded):
  one fork-mode signal (effective `DocEngineType`), a startup check (fork mode off with profile rows refuses), and one
  fork-owned predicate with zero reads when fork mode is off, over 40 enumerated sites. There is no cross-request
  cache. Implementation goes with the per-cluster untangle designs.
- P5 U2 admission queue: r1 99569ec4 GREEN (11/11 gates, nonreclaim 11.775 GiB; `73528b6f9`); r2 c804462f RED by
  the GPU watchdog (non-lab GPU holders at 22.7 GB at admission; `9b73940ab`). Restart of c804462f + a6b6a296 as
  attempt 2 waits for the GPU (`start_when_gpu_low.sh`, ≤ 16,500 MiB for 10 min; `3011c47f2`).
- `lab/forktest-net` merged (`1eade2052`); seam-audit decision list `audits/seam_audit_20261114/all_dataset_decisions.md`.

## 2026-11-12 — P5 U2 adaptive child admission implemented (worktree `ragflow_go-u2adm`, branch `lab/u2-admission`; not deployed)

The design `audits/vision_critical_path_20261018/p5_u2_fewer_workers_design.md` v3.2 is implemented in units V1-V6
(V6 the host signal, operator 2026-11-12; commits on the branch; L26 text in the rebase prompt); code review round 1
(sol F1-F13, astra F1-F5) is folded in the fix round's commits. Deploy prerequisite: the lab config needs
`fork_sidecar.child_sample_interval` (the design's 200 ms) or the fork runner refuses to start; the ingestor's
cgroup must carry `memory.max` (it does, 20 GiB). Measurement M-B (V7) is after the deploy.

Lab defect row (r3 F1, lab Go code, not a production-register entry): the lost-lease settlement Nacks with a plain
`Nak` (`internal/engine/nats/nats.go` `Nak`, instant redelivery, no backoff), the consumer's `MaxDeliver` is 16, and
no reaper reschedules a task whose deliveries are exhausted while its row is non-terminal (`ScheduleCreatedTasks`
moves CREATED only), so a run that loses its lease 16 times in a row stays RUNNING for ever. The admission adds no
trigger (nothing in it Naks); a fix (a `NakWithDelay`, a non-terminal reaper) is its own unit.

## Latest checkpoint — durable applier gate in progress, October 3

The operator ruled on how this gate is built:
- follow upstream rc1 Go mechanisms with the narrowest seam to `vision_sidecar/`;
- fork rows join upstream at `chunkIndexWriter.Write`;
- the outline goes through upstream `mergeDocMetadata`, which stores it in the doc engine;
- D1: port the fork's `update_metadata_to` semantics into upstream;
- D2: the fork's lock policy on an extended Kvrocks lock;
- D3: delimiter parent/child rows fail closed;
- admit Docling now.

Invariants are recorded in [the lab rebase prompt](go_lab_rebase_prompt.md).

**Operator decisions for Gate D (2026-10-04),** taken after gpt-6.1-sol rejected plan v1 (an F1
fix that did not hold, metadata routed through an engine with no Qdrant case, and a purge and
finalizer path the gateway cannot admit):
- **Engine route C, split by operation.** Each dataset is routed to its engine. Deletes, exists,
  get, scroll, count and the metadata store run natively in Go on `internal/engine/qdrant`, in the
  fork's exact shapes. Content-bearing inserts and updates run fork code in the sidecar, through
  the validating gateway, so Go stays the only applier. Retrieval goes through the Python query seam
  in the RFC, not `DocEngine.Search`.
- **A persisted per-dataset profile** selects the fork path. Rerun and delete always route the
  same way, and custom canvas pipelines are refused in fork-profile datasets.
- **Fail closed** for fork stages not yet ported: vision points, TOC, RAPTOR and structure compile.
  A document that needs one ends FAILED and the reason names the stage. Each stage is admitted in
  its own gate.
- **D6 oracle (operator, 2026-10-04):** for the multi-range PDF, compare against a read-only
  export of an already-ingested production document's text points. The export is a scroll of
  production Qdrant with no writes, the same kind of read-only touch as the weight-cache hash
  check. The same file is then ingested in the lab.
- **Sidecar execution in the lab server (operator, 2026-10-04):** Python is bundled in the app
  image, and the Go ingestor starts the sidecar as a local child process (`visioncanonical.Call`).
  This drops the per-job container isolation of the Gate C+B trials: parsing children share the app
  container's network. The sidecar's in-process guards stay: the audited endpoint allowlist,
  deadlines and process recording. `CANONICAL.md` is amended to match in DR.
- **Data-store names carry no "lab" (operator, 2026-10-05).** Bucket and database names end up in
  stored data and cannot be renamed cheaply later: MinIO has no bucket rename, and MySQL has no
  database rename. They were therefore renamed while the stores held only test data:
  - MySQL database `ragflow_go_lab` → `ragflow_go`;
  - MinIO bucket `ragflow-go-lab` → `ragflow-go`;
  - the reserved ClickHouse database likewise.
  The old database was dumped to `/mnt/backup/ragflow-go-lab/db-backups/` before it was dropped.
  The stale grant was revoked, and the bucket held only the two test uploads. Bootstrap values
  are neutral too (user, provider instance, dataset names). Infrastructure names that never reach
  data stay unchanged: the MySQL login `golab`, container, network and compose project names, and
  host paths.
- **D0 departures from plan v3.1, recorded:**
  - Every new dataset on the qdrant engine gets the fork profile. There is no opt-in flag, because
    the engine refuses datasets without one.
  - The lab yaml `qdrant` section is added in DR with the app service.
  - Admin user delete drops per dataset; memories are refused up front. Vision points are not
    purged there yet, but vision is refused (fail closed), so no vision data exists in the lab.

**Gate D status (2026-10-05).** All commits are local and unpushed.
- D1 (6d3d69650): a new run takes its document's counts out of the knowledge base (L16).
- D0 (c1d6ce142): Qdrant `DocEngine` and the fork profile tables (L17, L18).
- D2/D3 and DR (c809eba15): fork-profile documents run the fork's parse path. Plan mode, per-range
  canonical and index through the gateway, the ledger and the inventory (L19–L23). The lab app
  stack runs the API, ingestor and admin.
- D5: per-document run lease and purge sweep (L24).
  - Three gpt-6.1-sol review rounds: DO NOT SHIP (10 findings), then SHIP WITH FIXES (N1–N7),
    then SHIP WITH FIXES (G1–G6). Purges now go through `forkrun.Guard`: every affected
    document's lease or none, before the caller changes anything, held until its rows are gone.
  - Recorded deviations (L24): RUNNING-orphan reaping, Owned() fencing (including guard lease
    loss), the partial-purge retry in UpdateDatasetDocument, per-document renewal load. The
    last fix round is not re-reviewed.
  - Every new pin is mutation-checked. The unit tier passes, and race runs pass for forkrun and
    the ingestion service.
  - Live: a delete during a run is refused; stop, then delete, leaves nothing; a cancelled run is
    purged by the sweep; counters stay consistent. See
    [the live record](audits/go_applier_20261003/d6-first-live-run.md).
- D6 (2026-10-06): real-server evidence, see
  [the D6 record](audits/go_applier_20261003/d6-real-server-evidence.md).
  - Scenarios 1, 3, 4, 5, 6, 7a, 7b and 8 PASS.
  - The production-oracle parity verdict is INCOMPLETE. No lab defect is shown, but differences
    stay UNRESOLVED: the production revision is unknown, DeepDOC varies run to run, and stages are
    refused.
  - Self-consistency: O1 and O2 Docling are SELF-CONSISTENT on full-coverage runs (44 chunks over
    38 pages; 58 chunks over three ranges). Both DeepDOC rows stay UNRESOLVED, because the
    recordings still differ. In both seeded re-ingests, every lab chunk equals one of the
    sidecar's outputs exactly.
  - Defects found and fixed: the sidecar's DeepDOC figure lookup (d0afa85fc, L19); two
    pre-existing sidecar test failures; silent Docling page loss (d1c9fd00f, L22): the sidecar's
    `RLIMIT_AS` truncated Docling, and the fork never checks `PARTIAL_SUCCESS`. The earlier
    Docling rows came from those partial conversions. The startup config log leaked passwords
    (ffdb0ca75).
  - gpt-6.1-sol review round 1 (`review_d6_followups.md`): 12 findings, fixed in bfd7d5d0e.
    Round 2 (`review_d6_followups_r2.md`): 7 findings; 3 Medium were redaction regressions or
    leaks. The redaction was rewritten for viper's lowercased keys and pinned (13 mutations
    caught); the 4 Low were fixed (05e6f6022).
  - DeepDOC variance: source shown on O1. Seeding `random` alone left 4 of 5 pairs different;
    seeding `random` and NumPy made three pairs and their cross-comparisons identical. The
    variance comes from global-RNG draws; on the vendored fork path those are the F-D6-2 sites
    (`is_english` sample, `KMeans` without `random_state`). Both seeds are a
    workaround (operator rule, 2026-10-06) and are removed, including 05e6f6022's; L22 now pins
    that `isolate()` leaves both global RNG states unchanged. The fix belongs in the fork; the DeepDOC rows stay UNRESOLVED.
  - Docling OCR language detection (2026-10-06): lab and production have the same 585 Python
    distributions (py3langid 0.3.0, langdetect 1.0.9), Tesseract 5.3.4 with the same 21 tessdata
    entries (20 languages and `osd`), and a byte-identical `ocr_language.py`. The fork's `resolve_ocr_language` on O1's first
    12 pages and on an image-only copy of them gives the same result in the isolated sidecar and in production
    (`en`/`Latin`, native text and Tesseract script probe;
    `audits/go_applier_20261003/d6_evidence/ocr-language-parity.md`). Latin script only. Production was read only
    (operator, 2026-10-06: read-only access to production is always permitted).
  - Round 3 (`review_d6_followups_r3.md`): 10 findings; the redaction keeps whole passwords
    containing '@', runs the DSN rule beside URLs, decodes query names, and redacts every scalar
    under a secret key. The variance documentation was corrected.
  - Round 4 (`review_d6_followups_r4.md`, redaction only): the query pass now runs first and URL
    schemes match only at a boundary (22 mutations caught). A password with unencoded whitespace
    is not recognised; documented, not fixed.
  - Lab server rebuilt at 33dfafecc (LLD 20.1.8; `--help` runs) and api, ingestor and admin
    recreated. The startup logs hold no lab secret value; scenario 1 re-ran COMPLETED on the new
    binary (`d6_evidence/s1-postrestart-audit.txt`).
  - Pre-existing lab wiring defect, not fixed: the ingestor posts admin reports to
    `http://0.0.0.0:9381` (`admin.host` is also the client target), which is refused outside
    the api container's network namespace that admin shares.
  - Production index revision recovered (2026-10-07,
    `audits/go_applier_20261003/d6_evidence/prod-index-revision.md`): O2 `b086aeef2`
    (refactored executor); O1 the pre-fork tree `/home/jo/rf/ragflow` between `4765ff4ee` and
    `8fc028180` (upstream `d0465ba90` parse path, Docling 2.71.0). The operator accepted the untagged 7a test (2026-10-07).
  - Open items: the fork fix for F-D6-2 (then re-record O1 and O2 DeepDOC), and drift witnesses
    against the recovered revisions.
- Next: the open D6 items, then the remaining parity gates of L11.

**Operator ruling (2026-10-08): fork code may change.** The lab target is production's features, not
byte identity with the fork's code: no working production function is retired, and the fork's part may
be edited, re-shaped or ported to Go to work with upstream (L1 amended; vendored changes are recorded).
Production is applying the F-Q-3 sparse fix. Same day: lab admission's `llm_extras` check narrowed to
the fork's exact gates (214e36c71; a metadata schema alone was refused, 12 of 25 production KBs carry
one).

**Checkpoint 2026-10-27 (3b on r35) — five 3b slices merged; Go binary built, not deployed.**
Audit dir `audits/vision_critical_path_20261018/r35_3b/` (design, review r1, amendments, diff review r1 per slice; all
codex gpt-6.1-sol, F-Q-10 gpt-6-astra). Merged into `spike/go-qdrant-rc1` with `--no-ff`: inv-198 (`49dc9f2e4`: a
refused add/update chunk restores the image object; register RC-34), A2 (`d4a0a4494`: `GetChunk` reads a missing
collection's 404 as no chunk, inv-204), F-T-1 (`7c81e0145`: the status toggle skips a non-blank `toc_kwd` row),
inv-179a/c (`ce73d16d7`: password file before the account, owner-membership repair), F-T-2 (`774230e71`, merge
`8c165dc94`: the index-mode TOC uses the fork's snapshot; live for the next ingestion task, 0 RUNNING at merge). Every
slice has a shape table and mutants, all killed. Also `e6eddfdde` (suite/README mount for `test_q1e3_prodbug` n8a, 67
OK). Gates on main: Go all-unit EXIT 0 (147 ok); `test_canonical_index_toc` 35 OK; vendor verify true; binary built
into `build-rc2/bin` (lld 20, builder image), `--api/--admin/--ingestor --help` print usage (exit 1 as designed). Not
deployed: the lab api runs `build/bin`; deploy by the r35 recipe. Observed: `internal/visioncanonical`
`TestCallKillsProcessGroup` failed once under the full parallel run ("descendant still running"), passed 2/2 alone and
in the merged run. Open: F-Q-10 (design reviewed; registry `registry.go:184-186` blocks unsorted tenants), F-SET-4
(needs an enumeration: Go's sampler cannot read Qdrant and its encoding differs from the fork's), inv-199 (port:
paid turns 309-724 s against the 900 s turn deadline, `w2a/paid/step1_findings.md:126-134`), the form slice, the
gateway's TOC stamp admission (now unreachable), then W6 f3. Handover `handover_r36_3b_rest.md`.

**Deploy 2026-10-28 07:42 UTC (3b on r35 binary).** Preflight: `ingestion_task` COMPLETED 116 / FAILED 9 / STOPPED 2,
0 RUNNING. Backup `ragflow-go-lab/backups/ragflow_go_20261028_pre_r36_deploy.sql.gz` (dump completed); previous binary
kept as `build/bin/ragflow_server.52390.bak`. `build-rc2/bin/ragflow_server` (sha256 `acac8edc…`, built after the last
Go source commit `ce73d16d7`; F-T-2 changed only a Go test) copied into `build/bin`; `--api/--admin/--ingestor --help`
print usage inside `ragflow-go-lab-app:local` (the host glibc is too old to run it). api, admin, ingestor recreated
(`--no-deps --pull never --force-recreate`). Smoke: 4 workers ready; TCM 9.9 s, Psychology 3.9 s, music 1.4 s, 30
chunks each, code 0; TCM reranked 17.8 s, top 0.8947/0.8406/0.8359 (as r34/r35); log scan 0 in all three services.

**F-Q-10 merged and deployed 2026-10-28 08:12 UTC.** `/retrieval` sends the tenants in the fork's order (first
appearance over the datasets in id order; the fork's "request order" comment is wrong, register RC-35); the registry
accepts any distinct order; the worker checks the exact rule. Record `r35_3b/fq10_record.md`, diff review r1
(gpt-6-astra, SHIP WITH FIXES: three doc fixes, applied in `06ca82770`). Merge `35b9b1c09`. Worktree all-unit EXIT 0
(147 ok; merged tree identical); `test_canonical_query` + `test_retrieval_goldens` 74 OK; mutants killed except m5
(equivalent). Deploy (binary and sidecar together, since an old worker refuses the new order): 0 RUNNING; backup
`ragflow_go_20261028_pre_fq10.sql.gz`; previous binary `build/bin/ragflow_server.acac8.bak`; new build LLD 20.1.8,
help per mode; api/admin/ingestor recreated; smoke as above (reranked top 0.8947/0.8406/0.8359), log scan 0. No lab
dataset pair has id order ≠ tenant sort, so the changed order is pinned by the goldens, not observed live.
F-SET-4: enumeration `r35_3b/fset4_enumeration.md` (lab check route answers 500 on Qdrant today; Go's HuggingFace
encoder cannot reproduce the fork's passage vectors), under review.
Slice 5 merged 2026-10-28 (`220e27883`, not yet deployed: Go-only, takes effect with the next binary): the index
gateway refuses a TOC point carrying `source_region_provenance` (since F-T-2 the fork's TOC is a pre-vision snapshot)
and drops the region bookkeeping. Design + review r1 (gpt-6-astra, six Low, applied), diff review r1 (gpt-6.1-sol,
SHIP), record in `r35_3b/tocstamp_design.md`; all-unit EXIT 0 (147 ok) on the final tree; mutants t1-t3 killed.
inv-199 enumeration `r35_3b/inv199_enumeration.md` under review. Form slice: the lab `web/` carries the fork's `go/`
settings variant, which has no vision section (the fork's `python/` variant has 24 vision fields); scope question to
the operator.

**F-SET-4a and slice 5 deployed 2026-10-28 10:05 UTC.** F-SET-4a (merge `73002f919`): fork-profile create/update
check the embedding ref with the ported `resolve_model_config` (fork texts and classes) and resolve `tenant_embd_id`
by `get_by_id` / `resolve_model_id` (instance fallback); create stores the resolved id (D24). Design r1+r2, diff r1
(SHIP WITH FIXES, five Low, applied), 7 mutants killed, all-unit EXIT 0 (147 ok). Deploy: 0 RUNNING; backup
`ragflow_go_20261028_pre_fset4a.sql.gz`; previous binary `build/bin/ragflow_server.2745d.bak`; LLD 20.1.8, help per
mode; api/admin/ingestor recreated; smoke as before (reranked top 0.8947/0.8406/0.8359), log scan 0. Acceptance
(throwaway dataset `56e6de13…`, created and deleted): `PUT {"embedding_model":"bge-m3@Builtin"}` → 102 "Tenant Model
with name bge-m3@Builtin and type embedding not found", model unchanged. Pre-existing, seen there: a dataset created
without `embedding_model` answers `embedding_model: ""` on this tenant.

**inv-199a deployed 2026-10-28 11:09 UTC** (merge `2cd50cdcd` of `lab/inv199a`). The fork's per-unit silence bound
for fork chat turns: the answer worker sends `bound` (dialog's `_sse_idle_timeout_for`, stream turns), `alive` (the
fork's liveness reports, ≤ 1/s, one `Frames` lock) and `draining` (the terminal's values before the drain); Go's
`forkRelay` cuts a stream turn silent ≥ bound on its keepalive tick (the fork's comment, no persist: inv-199b), slides
the delegation (`Registry.Extend`, every deadline read under `r.mu`), bounds the drain (`drain_timeout` 120 s, then
answers from `draining`), dispatches on named cancel causes; `answer.timeout` 3600 s is the outer cap until
`bound`/`draining`, `queue_timeout` 900 s the worker wait. Record `r35_3b/inv199a_impl.md` (shape table, Go mutants
M1-M17 and worker mutants P1-P7 all killed), diff reviews r1 (gpt-6-astra, SHIP WITH FIXES, 4 fixed) and r2
(gpt-6.1-sol, SHIP, R2-1 fixed); review cap reached. Gates: touched Go packages (forkanswer, forkquery/..., service/...,
handler/..., server/...) ok in the builder, registry pins `-race` ok, `test_canonical_answer` 102 OK in the lab image;
the full all-unit run was not repeated. Deploy (sidecar + binary together): 0 RUNNING; backup
`ragflow_go_20261028_pre_inv199a.sql.gz`; previous binary `build/bin/ragflow_server.9aa4f.bak`; new `660a637d…` built
from the worktree (help per mode in the app image); merge then api/admin/ingestor recreated at once; smoke unchanged
(reranked top 0.8947/0.8406/0.8359), log scan 0. Live pairing (stub dialog `4fd968f6…`, no paid call): non-stream
HTTP 200 in 23.0 s and stream HTTP 200 in 21.7 s (one keepalive, final frame, `data: true`), both `outcome final`,
`retire false`, `refusals []`, no answer-worker replacement. Lab config comment updated (backup
`service_conf.go-lab.yaml.20261028_pre_inv199a`). Next: the fork settings UI design (D24), handover
`handover_r39_settings_ui.md`.

**D24 slice A designed 2026-10-28** (no code). `r35_3b/ui_settings_design.md` r2: the fork's settings form for
fork-profile datasets (chosen by the detail's `fork_profile`), the fork create body, `vision_retrieval`/`vision_rerank`
in `entity.ModelType` (fixes the lab-only edit that drops bits 128/256; `typeBits`/`visionRetrievalBit` collapsed),
fork keys on the dataset list, `GET /symbol_maps`, run-refusal notes per `admission()` predicate (no settings guard:
`visual_graph_enabled` also gates query-time expansion). Slice B (document dialogs, chat vision panel) needs its own
enumeration; C deferred by name (Build now, generate buttons, corpus coverage, tag table, pipelines). Reviews r1
(gpt-6-astra, 13 findings) and r2 (gpt-6.1-sol, 3 findings), all applied; review cap reached.

**D24 slice A deployed 2026-10-28 ~21:25 UTC** (merge `3274618ec` of `lab/d24a`; record `r35_3b/ui_settings_impl.md`,
review `review_ui_settings_diff_r1.md` gpt-6-astra SHIP WITH FIXES, 3 Low applied). Fork settings form for fork-profile
datasets, fork create body, list fork keys + V badge, vision model types, `GET /api/v1/symbol_maps`
(`fork_sidecar.symbol_map_dirs`, lab yaml backup `service_conf.go-lab.yaml.20261028_pre_d24a`), shared request
goldens (Jest page render = Go routes; real validator in the integration tier). Findings: the form's save was refused
on 26/27 lab datasets by the null rule (no control for `vision_adaptive_scope`; the form now states `false`), and
RC-36 (stored null vision keys silently block the save; production 5 datasets). Gates: Go 56 packages ok,
integration golden pin PASS, web tsc/lint/Jest at baseline, build ok, every pin mutation-checked. Deploy: 0 active
ingestion; backup `ragflow_go_20261028_pre_d24a.sql.gz`; previous binary `ragflow_server.660a6.bak`; new
`02e7000b…` (help per mode in the app image); smoke unchanged (reranked 0.8947/0.8406/0.8359), log scan 0. Live (no
paid call): `/models?type=vision_retrieval|vision_rerank` answer the jina rows with the vision labels;
`/symbol_maps` the seven names; the list carries the fork keys; a throwaway created with the dialog's body, saved
twice with the form's rendered body: save 1 admitted on the vision path (settings generation 1, run keys stated),
save 2 no change; throwaway deleted. **Not run:** the TCM copy's save (its first save adds the run keys, the F13
id and `use_raptor`/`use_graphrag` true on a dataset with chunks and a vision collection; operator decision) and the
browser pass in the dev server.

**D24 slice B enumerated 2026-10-29** (no code; `86bcc7cda`, `r35_3b/slice_b_enumeration.md`, review r1
`review_slice_b_enum_r1.md` in-model fallback (codex spend cap / token refresh), SHIP WITH FIXES, 7 findings verified
and applied). The document list already answers the fork document config (`projectForkDocumentList`); `GET
/documents/:id` does not. Lab change-parser save on a fork dataset is refused for every stored document (`:`-keyed
config from `chunk_token_num`); a body with a `pipeline_id` key resets the document (fork parity). No lab enrichment
override, no reparse vision toggle (backend admits both). 53/116 documents hold a non-default `vision_batch_size`.
Chat: lab has no vision panel or gate; lab defect: the chat settings save drops stored `llm_setting` keys (zod strip,
probed; PUT replaces) — 19 keys on TCM; a panel-saved `vision_rerank_id` refuses every turn (`chat_fork.go:350`).
Next: slice B design from the enumeration's seven open items.

**D24 slice B designed 2026-10-29** (no code; `r35_3b/slice_b_design.md` r3, `26db704ed`; Grok reviews r1 BLOCK, 14
findings, and r2 SHIP WITH FIXES, 6 findings, all verified and applied; re-review cap reached). Documents: the fork
chunk-method dialog, enrichment override and reparse vision toggle for fork-profile datasets, dialog and save writer
selected by `fork_profile` (no `pipeline_id` key). Open check closed by emulation: 116/116 stored document configs
pass the vendored `UpdateDocumentReq` through the dialog's transform. Chat: vision panel gated on
`fork_parser_config.enable_vision_rag`; chat-only `llm_setting` schema; the save keeps undeclared stored keys; form
defaults filled on the web for absent keys only (no Go GET fill); Go port of the fork's vision model-pair check
(PATCH merges, then checks). New production register entry RC-38 (`3d1a5fcf2`: `rerank_blend_alpha` 0.7 filled
on create/GET; text-only chat "Tarot" affected). TCM chat save stays embargoed until the slice B chat pins and one
live stub save pass. Next: implement slice B (operator go-ahead on the remaining risk in the design).

**D24 slice B deployed 2026-10-30 08:58 UTC** (merge `b9c4011d0` of `lab/d24b`; record `r35_3b/slice_b_impl.md`;
design r4 `a0728c5c7` adds a production check: 11,229/11,229 production documents pass the dialog emulation, row V1c
for a tenant-model id stored as the grounding name). Diff reviews Grok r1 SHIP WITH FIXES (an unchanged chat save
replaced the stored `model_type` with the catalog's `"vision"` token; fixed `d72c2fd82`) and r2 SHIP. Gates: Go 16
packages ok, real-validator golden integration PASS, web tsc 205 (baseline 207), Jest failing set = baseline, lint and
build ok, every pin mutation-checked. Deploy: 0 RUNNING ingestion; backup `ragflow_go_20261030_pre_d24b.sql.gz`;
previous binary `ragflow_server.02e70.bak`; new `21c2e5f5…`; smoke 4/4 HTTP 200, log scan 0 (rerank fell back:
production `jina-reranker-m0` stopped since 08:24, not touched). Live (throwaways, deleted): document dialog save
admitted without reset and stored as D5; override ON/INHERIT; reparse toggle admitted; chat unchanged-save PUT stored
the B5 shape (tenant grounding id resolved, budget `fixed`, 24 TCM values incl. `model_type` kept); unknown grounding
name refused on PUT and PATCH. The TCM chat embargo condition is met (the r34 stub is deleted; a throwaway carried the
check). **Not run:** the TCM copy's first dataset save (body rendered; the PUT was blocked by the session's permission
check) and the browser pass in the dev server (no browser automation here).

**EPUB acceptance passed 2026-10-30 18:45 UTC** (`nonpdf_ingestion/acceptance/acceptance.md`; operator OK). Three
throwaway `ingest-check` datasets, one two-chapter, two-figure EPUB each, no LLM stage: vision off and vision on with
`vision_adaptive_scope` false both COMPLETED text-only (4 chunks, 0 vision points, no refusal); with the flag on,
COMPLETED with 3 region points = the 3 chunks carrying `img_id`, and retrieval returned them as the top 3
(`vision_scope: region`). Datasets, points, vision collections and the temporary token deleted (22 PASS, 0 FAIL).
`use_raptor`/`use_graphrag` true on create is the fork's default and not a parse gate (indexing is started by hand).

**D15: upstream v1.0.0-rc3 merged and deployed 2026-11-03 19:49 UTC** (branch `lab/d15-rc3` `83d304038`, merged
into main as `c71bb283b`; decisions in the rebase prompt L38; plan `audits/vision_critical_path_20261018/d15_rc3_plan.md`).
- **Before the deploy.** Migrate dry run on a copy of the lab DB in a throwaway MySQL (`d15_migrate_dry_run.md`):
  - result: rc 0 in about 2 s, marker `v1.0.0-rc3.dev7`; the owner `user_tenant` rows hold the old tenant
    defaults; the fork tables are byte-identical; the 4 references moved into the message rows; a second run was
    idempotent;
  - the §8.7 answer worker on the migrated copy passed, including the new `LabTenantDefaultsTests` (real fork
    readers);
  - the tagged tiers had stale fixtures, fixed: the migrate-lock MySQL pin, the forkrun manual tier (review r1
    F1/F2, F3 pre-existing), and `d6_record.sh` (r2 R2-1).
  - Branch reviews r1 (gpt-6-astra) and r2 (gpt-6.1-sol) both came back SHIP WITH FIXES, all fixed, cap reached.
- **Deploy.**
  - Preflight: no ingestion RUNNING (COMPLETED 127 / FAILED 11 / STOPPED 2). api, ingestor and admin stopped
    before the merge, because the sidecar is live-mounted.
  - Backups under `ragflow-go-lab/backups/`: `ragflow_server.20261103_pre_d15`,
    `service_conf.go-lab.yaml.20261103_pre_d15`, `ragflow_go_20261103_pre_d15_migrate.sql.gz`, plus the image tag
    `ragflow-go-lab-app:pre-d15`.
  - The binary was rebuilt from the tip (the earlier `build-rc3` binary predated the apply slice; old copy
    `build-rc3/bin/ragflow_server.0aef34f67`). LLD 20.1.8, ORT patch2; every mode's help printed usage. It was
    installed into the shared `build/bin`.
  - The app image was rebuilt (cl100k table at `deps/`).
  - Live config: `ingestor.max_concurrent_workers` renamed to `concurrent_workers` (rc3 renamed it; the old key
    silently gives 1 worker).
  - One `--migrate`: rc 0, marker `v1.0.0-rc3.dev7`, owner rows and references as in the dry run. The dry run
    used the earlier binary; this live run with the rebuilt one matching it is what closes that gap.
  - api, ingestor and admin recreated. The ingestor runs 2 workers and finds cl100k.
- **After the deploy.**
  - Smoke: TCM, Psychology and music HTTP 200, code 0, 30 chunks (10.1/3.7/1.5 s); TCM with rerank 17.3 s, top
    0.89.
  - Logs over 10 min: 0 byte drift/traceback/panic/error lines in api, ingestor and admin.
  - Step 0 (unpaid stub, `w2a/step0_d15/`): PASS 13/13, worker exit 0, rerank control 0.9845 before and after,
    egress 341 targets OK.
  - Live fork chat through Go on the migrated DB (stub dialog `4fd968f6…`, tenant defaults from its owner row, no
    paid call): non-stream `POST /api/v1/chat/completions` HTTP 200 in 23.1 s, code 0, `outcome final`, `retire
    false`, `refusals []`. The answer is the dialog's `empty_response`, as in S3D. The persisted assistant message
    (position 3) carries the reference (6 chunks) on its row.
  - The §9 "token count on a parse-free probe" was not run as a separate probe. Evidence is only the ingestor's
    start log (`cl100k_base` available).
  - Shared build root: `build/native/onnxruntime` was swapped for the rc3 (patch2) copy. The rc2 copy is kept as
    `onnxruntime.rc2-2da6c6ac`, and `build-rc2` stays as well. The main checkout got the ignored mount placeholder
    `deps/cl100k_base.tiktoken`. `go-lab-test.sh` on the default root then passed (forkanswer, dao) and linked
    `v1.29.0-d5e6a117…`.
- **Rollback.** Only by restoring the DB backup together with the old binary and image (the migrate drops
  columns).
- **Open.**
  - The end-to-end runs of `TestManualPlanThroughTheRealSidecar` and of a D6 recording need the sidecar
    container (UNVERIFIED).
  - The e2e tier breaks on rc3's own `pipeline_e2e_test.go`.
  - Lab follow-ups from the apply slice: L38.
- **Register sweep.** No new production entry: every finding this round was lab test or tooling, or upstream's own
  file.

**P2 (RC-49 EPUB images) + P2b (captionless-image crowding) merged and deployed 2026-11-04 19:01 UTC** (merge
`44fd65cf2` of `lab/p2-epub-images` `d0a7ab200`; design `artifact_enrichment/p2b_crowding_design.md` r4, reviews and
mutation log beside it; handover R60). Operator released the merge with the recorded gaps (RC-49 "Lab status
2026-11-04").
- **Operator decisions (design §6, 2026-11-04):** the TCM loss (a text hit on the donor prose no longer brings a
  captionless figure) is accepted; **follow-up:** figure/text adjacency (visual-graph neighbour or pseudo-page), gated on
  TCM eval evidence. Psychology gets `vision_adaptive_scope` and a re-parse in P5 step 6 (`tcm_grouping_plan.md`);
  History and TCM Test stay on the fallback. `image_context_size` stays 0 on every EPUB dataset.
- **Deploy.** Preflight: `ingestion_task` COMPLETED 127 / FAILED 11 / STOPPED 2, no `task` row in progress; api,
  ingestor and admin stopped before the merge (live-mounted sidecar). Backups `ragflow-go-lab/backups/
  ragflow_server.20261104_pre_p2b`, `service_conf.go-lab.yaml.20261104_pre_p2b`. `vendor_tool verify` true. `build.sh
  --go` in the lab builder (shared root, LLD 20.1.8); help printed usage for api/admin/ingestor/syncer;
  `go-lab-test.sh` `visioncanonical` and `forkrun` ok. Containers started on the new binary (sha256 `e5b865d8…`
  inside = on disk). No DB migration, no image rebuild (sidecar and binary are bind-mounted).
- **After the deploy** (`artifact_enrichment/p2b_live/results.md`): Potent Points on a throwaway with TCM chunking and
  the flag on: 895 chunks (= reach), 419/419 images stored with empty text, 419 region vision points, every `img_id`
  has its object, no image twin; retrievals code 0; 0 `byte drift|traceback|panic|images not stored|region images
  skipped` and 0 error lines in api/ingestor/admin; throwaway, collection, objects and token deleted. A first run with
  a wrong delimiter (literal `\n`) corrupted the text and was discarded (RC-106).
- **Lab gaps (recorded):** F13 (no lab channel for a completed parse's message, see RC-104), the 2,036/2,048 object
  margin, Pillow 12.2.0 vs the pinned `>=12.3.0`.
- **Tooling:** rc3 requires `api_token.user_id`; `acceptance/a1_accept.sh` predates it and needs the same binding as
  `p2b_live.sh`.
- **Register sweep.** RC-49 lab status; new RC-101..RC-106.

**P3 (A2 stub on a throwaway) passed 2026-11-04** (`artifact_enrichment/p3_a2/results.md`, runbook `p3_a2_stub.md`
reviewed by codex gpt-6.1-sol, 9 findings fixed; evidence beside it). Cap-0 run: row capped with `candidates 3`, 34
groups, 0 stub requests. Cap raised to 3 (ingestor recreated): the sweep re-queued the same row, 3 adjudication hits,
0 misses, 3 decisions, stamped `7.vlm1.f316c2c5b6`, 37 groups. Config reverted, throwaway, rows, decisions and token
deleted. `vlm_dry_run` is unreachable (no builder sets it); the cap-0 capped row's `candidates N` replaces it for P3
and P5 step 4.
- **First attempt failed on the harness:** the chat-stub container ran a stale `chat_stub.py` (single-file bind
  mount kept the pre-adjudication inode since 2026-10-07), so the adjudication rule was never live. Stub recreated
  (config hash unchanged); the script now checks the stub's file against the repo.
- **Register sweep.** No production entry: lab harness and script only.
- **Next:** P4 (cloud egress, operator OK, at most 10 paid calls).

**P4 (A2 cloud on a throwaway) passed 2026-11-04, 3 real provider calls** (`artifact_enrichment/p4_a2/results.md`,
runbook `p4_a2_cloud.md`; codex gpt-6-astra r1 DO NOT SHIP (paid calls could start before the probes; no auto-off)
→ fixed, r2 SHIP WITH FIXES → applied; operator accepted the HTTP-retry residual). Ingestor-only cloud path through
`chat-cloud-egress` (172.31.250.2 → `openrouter.ai:443`), gated with cap 0 and L14 probes (29 ports derived from
`docker ps`, 0 unexpected), then cap 10: the same row re-ran, done in ~70 s, stamped, 3 decisions (merge 2, split 1),
36 groups, stub tripwire 0. Revert checklist complete (config, ingestor hash = compose, forwarder and networks
removed, probes with the cloud host blocked); throwaway and token deleted.
- **Gaps:** tokens per call and HTTP attempts per call are not observable on this path; the operator reads the billed
  count on the OpenRouter activity page (22:18–22:20 UTC).
- **Register sweep.** No production entry: lab procedure only.
- **Next:** P5 (TCM switch and re-parse, operator go), after the re-vendor round (prod session list).

**r36 re-vendor deployed 2026-11-05 02:35 UTC — vendor at fork `22bb64331` (92 fork commits, invariants 208-230).**
Enumeration `audits/vision_critical_path_20261018/revendor_r36_enumeration.md` v2 (codex gpt-6-astra r1 folded;
operator decisions O1-O7 accepted as recommended), evidence `revendor_r36.md` (§10 review, §11 deploy, §12 post-deploy
gate 8). Taken: vendor update (116 paths, 1,331 files); `task_executor.py` merged by hand (a plain merge leaves
`report`/`progress_callback` undefined: `NameError` on every vision ingest, pinned); RC-12(c) `must_not` admitted on
the text and S16 leaves only; RC-40 indexes; RC-67 Go port; `knowledgebase.structure_published` (nullable `text`);
RC-37 Go PUT `llm_setting` merge + web (both PUT callers); RC-36 nullish keys; reduced `bounded_adjudicator` with
`take_call` (RC-46/47); validator digest bump. Diff review r1 SHIP WITH FIXES (`ef1e5447d`: the multi-model card's
PUT, `type:text`, rebase-prompt lines).
- **Gates:** verify, host pytest, pyright 0, lab-image suite 1,311 tests (pre-existing `test_q1e_window` 19), Go
  all-unit 155 ok, web jest/lint; 15 vendored pins unrunnable in the lab (ES/MySQL/Redis), classified. Gate 8
  pre-deploy: 13 TCM stub turns PASS on worktree and main (equal call counts), replay 0 refusals; the cross replay
  shows the coupling (old gateway refuses the new sidecar's 13 hybrid text searches).
- **Deploy:** backups (DB dump, binary `e5b865d8…`, config, Qdrant snapshots of the 3 text collections); app stopped
  before the fast-forward; binary `b1c433c1…`. **Plan correction:** a server-mode start does not migrate
  `knowledgebase` since rc3; one `--migrate` added the column (the first api start had masked it). Smoke 4/4 (tops as
  r34/r35), log scan 0. O6: 9 keyword indexes on the 3 text collections (REST, the fork script's request).
- **Post-deploy gate 8:** Yang pp. 29-43 vision ingest = r35's (47 chunks, 7 vision points, page 41 framed), 0
  `NameError`; enrichment cap 0 → capped 0 calls, cap 3 → 3 stub hits, 3 decisions, 37 groups (= P3). Throwaways
  deleted. Not run: an agentic compiled-expansion turn (no stub tool calls); `vision_region_skips` not observable with
  0 skips.
- **Register sweep.** Lab-status lines for the RCs taken.
- **Next:** send the prod session the list; P5 (operator go).

**P5 run 1 2026-11-05: stopped at the re-parse admission before any purge; lab restored**
(`audits/vision_critical_path_20261018/artifact_enrichment/p5/run.md`).
- A0 done: preflight clean; retrieval baseline (13 reranked TCM questions, 3 from the gold set) in `p5/baseline/pre/`;
  backups at one quiescent point in `ragflow-go-lab/backups/*20261105_pre_p5*` (MySQL, config, the text, doc-meta and
  TCM vision collection snapshots downloaded with matching sha256, the TCM MinIO prefix).
- The dataset update applied as planned (55 markers). The first re-parse batch was refused with code 102 and changed
  nothing: `stage not admitted: visual_graph` for every TCM document (D25: the lab has no visual-graph follow-up), and
  `source_name` for one WebDAV document whose name contains `/`. Update reverted (profile equal to the pre-P5 copy),
  markers deleted, ingestor up, log scan 0.
- 314,126 of the 355,876 TCM text points carry `visual_graph_kwd`. They carry no `doc_id` (only `source_id`), so the
  re-parse purge (by `doc_id`) leaves them stale, as the fork's re-parse does; the follow-up rebuilds them dataset-wide.
- **Next (operator 2026-11-05):** the D25 visual-graph follow-up slice plus the `source_name` fix first (enumeration
  `p5/vg_followup_enumeration.md` → review → design → implement), then P5 again from A0.

**VG follow-up slice implemented, reviewed, merged and deployed (flag off) 2026-11-06** (branch `feat/vg-followup`,
merged as `ccd4d316c`; design `p5/vg_followup_design.md` v7.1, unit plan `p5/vg_unit_plan.md` with its done and
"As built" notes; rebase invariants L39, L40; contract `vision_sidecar/CANONICAL.md` `fork-vg.v1`).
- Commits by unit: U1 `0204592df` (ledger rows); U2 `61f1e827c`, `4243f6b6e`, `f39689808` (Kvrocks keys, `holdSplit`;
  `hold` delegates to it), `a0e651993`; U3 `f61fd7682`, `61e9676b6` (Qdrant detach and wipe); U4 `569648b26` (purge
  token fence, detach mutex); U5 `c52349ebd` (purge-open re-run); U6 `e87ed3839`, `2125ef4d5`, `4c130e10f` (dataset
  delete); U7 `b1a10b3f3` (marker writers, admin delete); U8 `fc5c2df51`, `3bf43c1c1` (gateway `VisualGraph` kind); U9
  `1f0f026b4`, `9cc465678` (sidecar `fork-vg.v1`, shared golden); U10 `dd5e0225d`, `9ed74ef8a` (coordinator); U11
  `1138c77e6` (gate and sweep behind `ingestor.visual_graph_sweep`, default false); U12 `7410ac2ec`, `9315e22de`
  (`source_name` admits `/`); U13 `d6cd4c228` (`visual_graph_enabled` admitted); U14 `4f16d929c` (importer guard);
  U15 (this text).
- Verified per unit: pins mutation-checked; Go unit suite in the worktree green (148 internal packages); binary help
  for `--api`, `--admin`, `--ingestor`, `--syncer`; the 314,126 production-built TCM `vg1` rows match the goldens
  (read-only, lab Qdrant).
- **Diff review (sol), two rounds:**
  - r1: SHIP WITH FIXES, five fixes `e5b3136d3`..`0347fc9dc`. The High one: a build armed on the empty purge token
    was refused, so TCM could never build.
  - r2: SHIP WITH RECORDED GAPS (`vg_unit_plan.md` "Diff review").
  - Operator 2026-11-06: `visual_graph_neighbor_k` is retrieval-only and no longer marks a dataset due
    (`e2c37eddd`).
- **Deploy 2026-11-06 ~13:26 UTC, flag off:**
  - Preflight: 0 active ingestion tasks (COMPLETED 134, FAILED 11, STOPPED 2). api, ingestor and admin were stopped
    before the merge, because the sidecar is live-mounted.
  - Backups under `ragflow-go-lab/backups/`: `ragflow_server.20261106_pre_vg` (`b1c433c1`),
    `service_conf.go-lab.yaml.20261106_pre_vg`, `ragflow_go_20261106_pre_vg.sql.gz` (dump complete).
  - The binary was built from the merge tip with the `build-rc3` caches into a scratch bin: LLD 20.1.8, every mode's
    help printed usage. It was installed into `build/bin` as `600c84d0`, and all three containers run it (sha
    checked inside).
  - No `--migrate` (D-a) and no image rebuild. `visual_graph_sweep` is absent from the live config, so it is off.
  - Smoke: music, Psychology and TCM each returned HTTP 200, code 0, 30 chunks (3.5, 4.6 and 8.0 s).
  - Log scan: 0 byte drift, traceback or panic lines, and 0 error lines in api, ingestor and admin. The ingestor
    runs 2 workers and finds cl100k.
- **Not done:** the §4
  acceptance (CollectionLock hold ≤ 1 h, a timed-out Qdrant write does not land after `verify 0`, 0 image encodes,
  counts by family against 317,399), the flag-on test (throwaway dataset, then one TCM document), P5 from A0.

**VG flag-on test done 2026-11-07: TCM built with the sweep on, §4 accepted with two recorded gaps** (plan
`p5/vg_flag_on_plan.md`; evidence `p5/vg_flag_on/`: `unit4_throwaway.md`, `units5_7_tcm.md`, `unit7_build_end.md`,
`monitor.tsv`).
- Throwaway (11-06): `success`, 274 `vg1`, 0 image encodes, retrieval 200.
- TCM: armed 17:25:44 on 11-06, `success` at 10:55:55 on 11-07 (17 h 30 min), `retry_count` 0.
  - Tenant index lock held ≤ 57 min 18 s (one value, 107 contiguous samples, no tenant parse in the window).
  - 0 image encodes and 340,166 text encodes in `jina-hf-runtime` over the whole build, all from the lab egress.
  - `vg1` 338,166 (relation 267,534, entity 70,632) against the imported 314,126 and production's current 317,399.
    Explained by input: the lab still holds the 10-11 export's vision points (49,996; production has 49,354). On
    `c804462f` pages 705-727, 322 caption units that production has since dropped make 17,534 of the +20,070
    relations through same/next-page figure adjacency. On documents with equal input, `adjacent` edges match exactly,
    and only kNN similarity edges differ (they depend on the whole dataset's point set).
  - Retrieval smoke 200 with 30 chunks; log scan 0.
- **Recorded gaps:** (1) no timed-out write after `verify 0` (r1 F4, unchanged); (2) neighbour expansion
  (`visual_graph_neighbor_k` 2) is not observable from `/retrieval`, because the response does not mark appended
  neighbours and the `vision_neighbours` counter is logged only on the chat path. A chat turn would show it.
- Unit 8: throwaway dataset deleted 11:52 UTC through the API; 0 `vg1`, 0 points and no vision collection, both
  right away and after 61 s. Monitor stopped 11:53. The `vgflag01` tokens are kept for the post-deploy smoke.

**Five reviewed fix branches merged and deployed 2026-11-07 ~11:59 UTC; visual-graph sweep off** (merge tip
`ace809416`; the merges were made in the worktree `ragflow_go-deploy72` and fast-forwarded into the main checkout while
the app was stopped).
- Merged in order: `fix/u12-go-source-name` (`e17efc05d`), `fix/rc119-parent-child` (`677cd6579`),
  `test/fence-refusal-callers` (`114a83f68`), `fix/rc120-reset-retry` (`add97a5b4`), `fix/lock-order-r2-4`
  (`8b46b1dd4`). No conflicts. Git auto-merged `fork_settings_golden.json`, its generator and `golden_test.go`
  (rc119 + rc120); the golden test regenerates the file and compares it, and it passes.
- Verified on the merge tip:
  - Go unit tier `GO_LAB_BUILD=…/build-rc3 bash docker/go-lab-test.sh ./...`: 156 packages ok, 0 FAIL.
  - Sidecar `test_fork_settings_golden.py`, `test_canonical.py`, `test_vendor.py`: 93 passed, 6 skipped.
    `vendor_tool.py verify`: verified. No bytecode under `vendor/`.
  - Binary built into the scratch bin `build-r72bin` with the build-rc3 caches: LLD 20.1.8, sha256 `13059044`. Help
    in the builder image prints usage for api, admin, ingestor and syncer; the CLI exits 0. The host's libstdc++ is
    too old to run it outside a container.
- No schema change, so no `--migrate`.
- Backups under `ragflow-go-lab/backups/`: `ragflow_server.20261107_pre_r72` (`600c84d0`),
  `service_conf.go-lab.yaml.20261107_pre_r72` (sweep on), `ragflow_go_20261107_pre_r72.sql.gz` (dump complete).
- Config: `visual_graph_sweep` removed (the pre-flag file, md5 `0103b9d1…`), as the BP default for P5 run 2. The
  ingestor's logged config has no sweep key.
- api, ingestor and admin recreated with `--timeout 180`; all three run `13059044` with md5 `0103b9d1` inside.
- Smoke: music, Psychology and TCM each returned HTTP 200, code 0, 30 chunks (2.2, 1.0 and 4.2 s).
- Log scan since the recreate: 0 byte drift, traceback or panic lines, and 0 error lines in api, ingestor and admin.
- RC-119 lab data repair done right after the deploy (register RC-119): 1 row (TCM) set to the OFF triple; the
  re-run inventory returns 0, and 0 of 55 TCM document snapshots carry `cd "\n"`.
- MySQL integration pins run on the merge tip (2026-11-07). They ran against a throwaway MySQL at the lab image digest
  (8.4.5, REPEATABLE-READ, the same as the lab) on an internal network, using the R57 recipe and the integration tier
  for `./internal/admin/...` and `./internal/service/document/...` with `-run MySQL`. The lab MySQL was not used, and
  the server and network are removed.
  - All five pass: P5 `TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL`,
    `TestConcurrentUserDeletesRetryAGapDeadlockOnMySQL`, `TestLockDeletedTasksLocksOnMySQL`,
    `TestForkApplyRacingUploadAndPatchDoesNotDeadlockOnMySQL` and `TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL`.
    `-count=5` gives 25/25.
  - Mutants, overlaid read-only, each killed with a real InnoDB 1213:
    - `lockDeletedTasks` moved before the document delete (the old task-first order): P5 fails ("ensure run
      identity … Error 1213").
    - `isLockConflict` returning false (no retry): the gap-deadlock pin fails 3/3 ("mark visual graph due: Error
      1213").
  - `internal/deepdoc/native` fails offline under `--test-integration` (testdata fetch). This is known and unrelated
    (R57).
- Next (R72 order): P5 run 2 (`p5/p5_run2_plan.md`; the sweep is off and the source-name fix is deployed).

**P5 run 2 (2026-11-07): 51 of 55 TCM documents re-parsing at cap 0 since 15:38 UTC; 4 PDFs over the 128 MiB
source limit not re-parsed** (operator: "All approved"; record `p5/run2/run.md`). Backups `*_20261107_pre_p5r2`
(MySQL, config, three Qdrant snapshots with checksums equal, MinIO prefix equal). The dataset update changed exactly
the two keys, and 55 markers were written. Four batches were refused all-or-nothing on `maxSource`
(`forkrun/sidecar.go:33`, `canonical.py:21`): `f9478b05`, `69f1d25c`, `c804462f` and `99569ec4` (198-270 MB, all
parsed in production). The other 51 were admitted. The four keep their 512-token index, and their markers were
exhausted on the same limit with no row. Lab parity gap: enumerate, review and fix the limit on both sides, then
re-parse the four. The probe and the `vgflag01` tokens are deleted.

**P5 run 2, step 0 and A0 (2026-11-07)** (plan `p5/p5_run2_plan.md`; worktree `ragflow_go-deploy72`
removed together with its branch, which equalled `ace809416`).
- Step 0, the neighbour gap, is closed without a paid call (`p5/vg_flag_on/unit7_build_end.md`). A throwaway copy of
  the TCM dialog used the lab chat stub with grounding off. Its turn's `fork answer turn` line admitted `vision_query` 2
  and `vision_neighbours` 2. The dialog and its conversation are deleted.
- `vg1` P5 baseline at 12:57 UTC: 338,166 (relation 267,534, entity 70,632), unchanged since the build ended.
- A0 preflight: 0 active ingestion tasks and 0 `artifact_enrichment` task rows. Enrichment rows are `task` rows with
  that `task_type` (`forkrun/enrichment.go:28`); no table of that name exists.
- Retrieval baseline `p5/baseline/pre_r2/` (12:59-13:03 UTC): 13/13 code 0, 30 chunks each. Against run 1's `pre`
  (11-05) the top 30 overlap 22-30 of 30 per question, and none keeps the same order. Between the two runs came the
  VG rebuild, the RC-119 data repair and the r72 deploy. The P5 comparisons use `pre_r2`.
- Admission probe re-run on the deployed source-name fix: throwaway `a3f83fef…` in TCM's tenant. Its profile is
  TCM's current one with only `chunk_token_num` 0 and the VLM `2c389cc2…` changed, plus the GraphRAG/RAPTOR
  defaults that the create path fills in. Like the first probe, the create path stored `children_delimiter "\n"` from
  the stale `parent_child` it was sent, and the PUT of TCM's OFF triple replaced it. The Zhou copy `75fef792…` (4,563,432 B, renamed by
  SQL to `1d68adfb…`'s WebDAV path) was admitted at 12:58:43 (code 0) and COMPLETED at 15:27:30 (7,754 chunks).

**D16: upstream v1.0.0 merged and deployed 2026-11-08 08:46 UTC** (branch `lab/d16-v100` merged into the main
checkout as `58e753c85` on top of P5's `1ecb6a180`; plan `audits/vision_critical_path_20261018/d16_v100_plan.md`,
handover `handover_r73_d16_deploy.md`, evidence `d16_deploy/`). Operator approval relayed by the P5 session (08:43 UTC).
- Preflight: P5 parse stopped by its session. Ingestion tasks COMPLETED 95 / FAILED 12 / STOPPED 45, none active.
  api, ingestor and admin stopped (`--timeout 180`), which also stopped the api's four canonical workers. The lab has
  no syncer container.
- Backups under `ragflow-go-lab/backups/`: `ragflow_server.20261108_pre_d16` (`13059044`),
  `service_conf.go-lab.yaml.20261108_pre_d16`, `conf.20261108_pre_d16.tgz` (main checkout `conf/`),
  `ragflow_go_20261108_pre_d16.sql.gz` (dump complete).
- Merge: no conflicts. The merged tree differs from the binary's source `12650bad8` only under `docs/`. D16 changes
  nothing under `vision_sidecar/`, in the app compose or in the image. Its `service_conf` change is Vastbase-only, so
  the live config is unchanged and the image was not rebuilt.
- Binary `build-v100` (`bcd086eb…`, LLD 20) installed into `build/bin`. One `--migrate` with the app stopped: rc 0
  (`d16_deploy/migrate_live.txt`, config dump removed). Results:
  - marker `v1.0.0.1`;
  - all 15 names of `conf/system_settings.json` present (seeded 15);
  - `connector` rows with an empty `user_id`: 0.
  - The only warning, "no template directories", also appears in the dry run.
- api, ingestor and admin recreated. All three run `bcd086eb`; the ingestor keeps pids 4096.
- Smoke (`d16_deploy/smoke.txt`):
  - Retrieval: TCM, Psychology and music each HTTP 200, code 0, 30 chunks (7.3/3.7/1.4 s). TCM with rerank 14.6 s,
    top 0.84.
  - Fork chat turn on the stub dialog `4fd968f6…` (no paid call): non-stream HTTP 200 in 22.8 s, code 0. Turn log
    `outcome final`, `retire false`, `refusals []`. Answer is the dialog's `empty_response`, as in D15; the
    persisted assistant message (position 3) carries a 6-chunk reference.
  - A throwaway fork-profile dataset in TCM's tenant (deleted afterwards; 0 dataset/document rows left) covered
    the remaining checks:
    - Name limit: an upload named with 134 characters / 264 bytes is refused with code 101 "File name must be 255
      bytes or less" (the fork's byte rule, O-a). 244 bytes is accepted.
    - Stop: `cancel_all` stopped a just-started parse (task STOPPED, progress -1, `success_count` 1). A
      per-document stop of the same document gave the same end state.
    - Token count: a 1-page PDF parsed to COMPLETED with `token_num` 151 and 1 chunk.
    - Two deliberate failures on the way, neither D16-related: a .txt is refused by the fork admission (only PDF
      and EPUB are admitted, `canonical_plan.py:383-388`), and the dataset was created without an embedding model.
      The two terminal task rows stay after the dataset delete, like the 45 earlier ones of deleted datasets.
  - Logs (`d16_deploy/log_scan.txt`): 0 byte drift, traceback or panic lines in api, ingestor and admin. 0 error
    lines in api and admin; the ingestor's 2 are the deliberate failures above.
- Sidecar checks (`d16_deploy/sidecar_checks.txt`): host pytest `test_canonical.py`, `test_vendor.py` and
  `test_fork_settings_golden.py` 93 passed, 6 skipped. pyright on the lab config: 0 errors. `vendor_tool.py verify`:
  verified. No bytecode under `vendor/`.
- Sidecar on the migrated live DB: the answer tests that run as the SELECT-only `golab_answer` user, in the lab
  image on the api's network namespace. Before the fix, `LabTenantDefaultsTests` and A12a passed, and A20 failed:
  `ready["masked"]` no longer masks `chat_channel.agent_id`, because v1.0.0's migrate adds that column (absent in
  the pre-D16 dump, present now). This is the same stale-`LAB_GAPS` pattern D15's A20 found. The entry was removed
  from `test_canonical_answer.py` (test constant only; the runtime derives the mask from the live schema). After the
  fix, 3/3 pass (`d16_deploy/sidecar_db_tests.txt`).
- Full lab-image suite (35 modules, `--network none`, `d16_deploy/sidecar_lab_suite.txt`): 32 pass. The other three:
  - `test_q1e_window`: no docker inside the container, expected (README).
  - `test_canonical_vg`: the README command lacked the mount of `internal/ingestion/forkindex/testdata`. Mount added
    to the README; with it the module passes.
  - `test_fork_embedding_check`: the golden's `source_sha256` had been stale since the rc119 fix `78da919bc`, which
    changed the vendored `dataset_api_service.py`. All cases are equal and the function-digest drift test passes.
    The hash was regenerated with the module's generator; the module passes 6/6. This predates D16.
- The wiring suite named in plan §8 does not exist in this tree (no `test/unit_test/wiring`, no `web/src/wiring`);
  it belongs to the fork. Nothing to run.
- The ingestor's start warning "embedding tokenizers unavailable" (xlmr-spm, bert-wordpiece, qwen-bpe, llama-bpe) has
  been in the code since rc3 (`fa1494d70`). Only SiliconFlow models in `conf/models/` declare those tokenizers, and
  every lab dataset embeds with jina-embeddings-v4, so no lab dataset is affected.
- Rollback: DB restore, old binary and old `conf/` together; an rc3 binary does not know marker `v1.0.0.1`.
- Re-admission of the 41 STOPPED P5 documents belongs to the P5 session.

**WP9 (fork evaluation, coverage, feedback, abstain export and A/B) implemented and reviewed 2026-11-11 on branch
`lab/wp9-eval`; merged as `b2a066c67` and deployed 2026-11-11 09:13 UTC** (`audits/readiness_20261107/wp9_acceptance.md`;
U13 cells PASS except A-abstain steps 2-3, not runnable). Design
`audits/readiness_20261107/wp9_design.md` v2.1 (`5005288ff`, `48d991f05`, `e82d6fa00`; sol r1 and r2 SHIP WITH FIXES,
folded), enumeration `wp9_enumeration.md` v2 (`6fc2ec763`), abstain enumeration `wp9_u10_abstain_enumeration.md` v2
(`70ba18d51`) and abstain design `wp9_u11_design.md` v2 (`6eb2b1c5f`; sol r1 SHIP WITH FIXES, folded). Rebase
invariant L43; contracts `vision_sidecar/PROBE.md`, `vision_sidecar/ABSTAIN.md`.
- Commits per unit:
  - U1 eval store root, probe and abstain config, compose bind `9eddf83e7`; U2 `pyvalue.Equal` `0851fbdc3`;
  - U3 probe worker `fork-probe.v1` `a4cdf9854`; U4 probe legs and frame client `198dc0e86`; U5 probe pool
    `c67095e5c`;
  - phase A review r1 `dec6c7177` (sol `review_wp9a_code_r1.md`, astra `review_wp9a_wire_astra.md`: SHIP WITH FIXES);
  - U6 stores and feedback builders `8f609cc63`; U7 symbol scope `7f6a728e0`; U8 job runner `b8d04b5bf`; U9 routes
    R2-R10 `87f26315f`;
  - phase B review r1 `961dc9ac1` (astra and sol: SHIP WITH FIXES); one envelope encoder `168bc3b7a`;
  - U10 abstain enumeration `93c52f106`, `70ba18d51`; U11 design `01f6653d1`, `6eb2b1c5f` (merged in `3fbc21af4`);
  - U11a `JSONDumpsIndent` `eb33ea48e`; U11b export merge `02e29f9f2`; U11e store writes and lock `97b43e84d`;
    U11a/b/e review r1 `66cbbb5b8` (sol: SHIP WITH FIXES);
  - U11c sidecar `fork-abstain.v1` `1bd56996f`, lab mutants `8fee56a17`; U11d wire and `Abstain` gateway attempt
    `035a20bd1`; U11c/d review r1 `1aa9e623c` (astra: SHIP WITH FIXES; sol: SHIP);
  - U11f `--fork-abstain=export|ab` `3130eda12`; U11g register `8b9207efa`; U11f/g review r1 `99b4754d4` (sol: SHIP
    WITH FIXES; six findings fixed);
  - U12 L43, docs, register sweep: this entry's commit.
- Every review finding was verified against the code before it was folded.
- Mutation record `wp9_mutation.md`: 363 mutants over 21 sections; 361 killed, D-18 survived as equivalent on lab
  data, D-20 equivalent (does not compile); D-14 not run (equivalent by construction).
- Tests: the unit tier at `8b9207efa` passed (166 packages ok, 0 FAIL). After r1: `go-lab-test.sh -count=1` over
  `cmd`, `server/bootstrap`, `dao`, `forkrun`, `forkindex`, `visioncanonical`, `forkeval/...`, `common` all ok, and
  `-run '^$' ./...` compiles 166 packages.
- Help check: the worktree binary built at `8b9207efa` (`ragflow-go-lab/build-budget/bin`) prints the usage for
  `--fork-abstain=export --help` and `=ab --help` and exits 1, as the binary's other help paths. Not rebuilt after r1,
  which changes only the parse-error line.
- Open before U13 (acceptance, after deploy):
  - Deploy: merge into the main checkout and build; create the eval store root and add the `fork_sidecar`
    `eval_store`, `probe` and `abstain` blocks to the live config (values in `wp9_lab_config.yaml`); recreate api
    and ingestor for the compose bind (`docker/compose.go-app.yml`). WP9 changes no schema and no
    `vision_sidecar/manifest.json`. The merge changes live-mounted `vision_sidecar/` files: no ingestion task may be
    RUNNING at the merge.
  - Harness prerequisite (carried from WP3, `wp3_acceptance.md` A-search): WP3's A-search cell and U13's A/B cell
    both need a chat stub that streams and records request bodies. `vision_sidecar/harness/chat_stub.py` answers only
    its fixture bodies (strict mode) and never streams (one `chat.completion` JSON for `stream: true`); its
    transcripts keep no body. One harness change serves both cells.
  - Gaps binding on U13: design §9 G1-G9, abstain design §7 G-a..G-h.
- Register (G3): RC-a and RC-b carry "Lab fix: WP9" with commits and pins; S5(a) and S11 carry theirs since U11g.

**Vendor manifest format 2 (a fork commit per file) implemented 2026-11-14 on branch `lab/inv234-revendor`
(worktree `ragflow_go-inv234`); not merged into the main checkout, not deployed.** Design
`audits/vision_critical_path_20261018/vendor_per_file_commit_design.md` v1.2 (sol r1 + r2 folded; §11 binding on the
code review). Commits: `1ec4ce2d1` (format 2, migration with the RC-135 pair converted to plain entries at
`20f1a44f6`, `provenance`, harness), `d026cf940` (per-file `update`, `--retire-lab-change`, `--all`, the
static-import closure, `CLOSURE_RESIDUE`), `05f7c25de` (`audit` report, `copy` deleted), then the docs commit
(README, rebase prompt, register RC-135 lab line, RC-140 lab line, RC-141, `harness/forktest.sh`, this entry).
- Checks at the tip: `verify` (1,331 files), `provenance --source /home/jo/rf/ragflow_p1` (1,331 checked, 13 lab
  changes, 1,329 at `22bb643`, 2 at `20f1a44f6`), `lab_imports`, host `test_vendor` and `test_q1e3_prodbug`, the lab
  image `test_vendor` (4 migration pins skip there: the script lives in the docs tree), pyright (no finding in
  `vendor_tool.py`). Audit report of fork HEAD `221fc94ea`: 27 ahead, 1,291 same, 20 new, 0 removed, 13 lab changes
  unported (`vendor_per_file_commit/audit_report_fork_221fc94ea.json`).
- §4.2 record, RC-135 pair (the first per-file entries; migrated, so `tests_required` is computed by the tool's
  `tests_required` over the closure graph of the current tree with the pair as the changed set: 59 files after code
  review r1 F5, 58 before; `rc135_tests_required.txt`). `harness/forktest.sh` (pytest, named files, scratch copy
  `/tmp/v`, lab image, no network): with all 58 the run stops at collection (`test_sse_producer_liveness.py`:
  `api/apps/__init__.py:41` builds the Elasticsearch pool at import, `KeyError: 'hosts'`; `rc135_forktest_58_files.txt`).
  The other 57: every file collected N > 0 (1,242 tests; `test_symbol_lexicon.py` 68), 1,223 passed, 19 failed in 3
  files (`test_dialog_service_chat_tail_round3.py` 10, MySQL; `test_structure_rows_excluded_inv229.py` 8, doc store
  config; `test_cross_modal_rerank.py` 1, `docker/jina_runtime/server.py` not vendored) (`rc135_forktest_57_files.txt`).
  Control with the pair at `22bb643` over the same 57 (`..._control_base.txt`): the same 19 failures, 1,211 passed (the
  12 new `test_symbol_lexicon.py` tests are the difference). The control does not cover the collection error of
  `test_sse_producer_liveness.py`, which needs a doc store at import, none of the three causes above. The file added by
  r1 F5, `test_llm_setting_penalties_round3.py`: 11 collected, 11 passed, the same in its control
  (`rc135_forktest_r1_added_file*.txt`). So the §4.2 bar "all passed per file" is not met for 4 of 59 files, for
  environment reasons; for 3 of them the control shows the pair does not change the result. Checkers: the RC
  acceptance author (this entry) and the reviewer of the merge checkpoint.
- Re-run with lab services, 2026-11-14 (`harness/forktest.sh --lab-services`: throwaway MySQL database and user,
  throwaway Qdrant on a per-run network; branch `lab/forktest-net`, sol r2 SHIP with gap R2-1 recorded, merged
  `1eade2052`; `rc135_forktest_lab_services_*.txt`): 3 files 82 passed, 2 failed (round3 12/12,
  `test_structure_rows_excluded_inv229.py` 27/28 per RC-142, `test_cross_modal_rerank.py` 43/44, Jina runtime script
  not vendored); `test_sse_producer_liveness.py` passes the doc-store import and fails collection with
  `NameError: manager` (RC-142). The control at `22bb643` is identical for all 4 files: the pair changes none of them.
- Deploy (when merged into the main checkout): the manifest bytes change, so recreate api, ingestor and admin with no
  ingestion task RUNNING; one retrieval per test dataset and the log scan for `byte drift|traceback|panic`.
- Open: RC-134/RC-136 (the closure names the inv-231 slice; operator decision, design §9 Q3); vendored-file removal
  (Q4); the four environment-bound files above need a lab service to run.

**Artifact enrichment acceptance A1 run 2026-11-02, all checks passed but one** (`audits/vision_critical_path_20261018/artifact_enrichment/
acceptance/acceptance.md`, script and evidence beside it; throwaway datasets and token deleted). Docling, chunk size 0,
explicit OCR language, 24-page TCM PDF excerpt + one TCM EPUB: rows, stamps, 34 groups with 108 members exactly as
listed, 34/34 panels, retrieval excludes group points and hydrates 11/11 members; the S6 marker path ran on MySQL
(dataset toggle → one marker per document → cleared by the pass, no row, no stamp change); PDF delete removes points,
rows, inventory and panels; EPUB re-parse gives a new generation with one row; vision-on variant 2 vision + 32 ordinary
groups, no text twin, no image encode — but 65 unleased text encodes on the shared jina runtime, so the "no encode"
criterion is not met as written (Q4 lease decision). Log scan 0. The TCM VLM id is in no lab model table. Findings: RC-57 (enrichment is a silent no-op outside element-
grouping mode — production TCM/Psychology/music ran 263 such tasks; the lab TCM copy is the same, so A2/A3 on TCM need
an operator decision first); lab gap: a fork `progress(-1, msg)` reaches the user as a bare `parser_failure` (the
OCR-language refusal's message is lost). Next: `handover_r53_enrichment_a2_decision.md`.

**P1 (a range failure carries the fork's message) merged and deployed 2026-11-02 17:19 UTC** (merge `86179fe2b` of
`lab/p1-failure-message`; enumeration, design, reviews and mutation log `p1_*.md`/`review_p1_*.md` in
`audits/vision_critical_path_20261018/artifact_enrichment/`). The sidecar keeps the code as the last stderr line and,
on failure before any result byte, writes the fork's last `progress(-1, msg)` (≤ 2000 code points) to stdout as a
strict `fork-failure.v1` document; Go reads it only when a stderr code matched and `forkrun` wraps it into the range
error, so the terminal ingestion event and the ingestor log carry it (upstream never writes `document.progress_msg`
for Go runs). Lone surrogates: message dropped, code kept; lease loss drops it by design. Reviews: enumeration r1,
design r1, diff r1 (codex gpt-6-astra), all SHIP WITH FIXES, applied; every pin mutation-checked. Main agent re-ran
the Go visioncanonical/forkrun packages and the lab-image suite (34 modules; `test_q1e_window` docker-in-container
cells only). Deploy: 0 active ingestion; no schema change (no backup, no `--migrate`); previous binary
`build/bin/ragflow_server.9f894.bak`, new `6c68d1a81e08…` (LLD 20.1.8, help in the app image); api/ingestor/admin
recreated; smoke TCM 9.7 s, Psychology 3.9 s, music 1.3 s, TCM+rerank 25.2 s, HTTP 200, 30 chunks each; log scan 0.
Live: the A1 OCR-refusal case re-run on a throwaway Docling/0 dataset ends with the terminal event `Task failed: fork
profile: range 12-24: Internal server error while chunking: OCR_REVIEW_REQUIRED: automatic language confidence 0.314
is below 0.700; select a per-document OCR language.: canonical: canonical transport: processor failed: parser_failure`
(`artifact_enrichment/acceptance/run_p1_live/`); throwaway dataset and token deleted. Next: P2 (RC-49 EPUB images,
register review first), `artifact_enrichment/tcm_grouping_plan.md`.

**Artifact enrichment S1–S6 merged and deployed 2026-11-02 00:26 UTC** (merge `7a03d8884` of `feat/lab-enrichment`;
designs, reviews and logs in `audits/vision_critical_path_20261018/artifact_enrichment/`). The plan refusal
`artifact_enrichment` is gone; the parse's follow-up runs as an `artifact_enrichment` ledger row through
`fork-enrich.v1`. S6 (operator 2026-11-01: F6 marker before the merge, both writers): a durable per-document
"enrichment due" marker (`task_type artifact_enrichment_backfill`) written in the config transaction by the document
PATCH and by a dataset update that changes an enrichment key (the lab had no dataset-level backfill at all; the fork
covers it with its settle re-sweep); an ingestor marker pass in its own goroutine plans pending markers under the run
lease; the synchronous PATCH backfill and `startForkEnrichmentBackfill` are deleted (F9 gone); the VLM call cap counts
real model calls only (peer report from the prod-fixes session, fork `4bc50dfe7`). Reviews: S6 design codex r1+r2,
diff r1 SHIP WITH FIXES (Medium: attempts counted from a pre-lease snapshot, fixed `85b3ff2d7`, pin M13a mutant
killed) and r2 SHIP (Lows fixed `5b4f519b9`). Main agent re-ran the Go set (ingestion/service/forksettings/server) 43
ok, 0 FAIL. Deploy: 0 active ingestion (COMPLETED 120 / FAILED 9 / STOPPED 2) checked before the merge; backup
`ragflow-go-lab/backups/ragflow_go_20261102_pre_enrichment.sql.gz`; previous binary `build/bin/ragflow_server.3dd3e.bak`;
new `9f894dacc39d…` (LLD 20.1.8, help per mode in the app image); one `--migrate` (adds only
`fork_enrichment_decision` and `document.artifact_enrichment_version`); api/ingestor/admin recreated; smoke TCM 10.2 s,
Psychology 3.5 s, music 1.6 s, HTTP 200, 30 chunks each; log scan 0. Not verified: the S4–S6 SQL on MySQL (A1 runs it),
any real `fork-enrich.v1` run. `rebase-invariant-verifier` exists only in ragflow_p1's agents and was not run; the
diff review checked the rebase prompt's S6 pins exist. Next: `handover_r52_enrichment_acceptance.md`.

**EPUB ingestion deployed 2026-10-30 16:11 UTC** (merge `80c81b6a5` of `lab/epub`; enumeration, design and reviews in
`audits/vision_critical_path_20261018/nonpdf_ingestion/`: enumeration r1 READY WITH FIXES, design r1 SHIP WITH FIXES,
diff r1 SHIP with no findings; record `impl.md`, every pin mutation-checked incl. three vendored-fork mutants). A naive
EPUB (type `doc`) is admitted in plan, parse and index mode on the fork's one task `(0, 100000000]`; vision follows the
fork's gate (`is_vision_enabled` and `_supports_vision_sidecar_indexing`: an EPUB runs text-only unless
`vision_adaptive_scope`, then region-only units on the chunk pseudo-pages); `vision:non_pdf` is gone; vision attempts
without page units (`PageUnits` false) allocate no page ids and skip the span bound. Lab gap: an EPUB whose images
exceed 2,048 objects / 32 MiB fails the range (the fork drops images). Main agent re-ran: Go 30 packages ok; lab-image
plan 41, admit 13, canonical 38, index-vision 50, index 29, vendor 22 OK; vendor verify true. Deploy: 0 active ingestion
checked **before** the merge; backup `ragflow_go_20261030_pre_epub.sql.gz`; previous binary `ragflow_server.c809f.bak`;
new `3dd3ee43…` (help per mode); api/admin/ingestor recreated, workers started, log scan 0. Not yet run: the EPUB
acceptance on a throwaway dataset (operator OK: lab data and GPU encodes). Pre-existing, unrelated: the manual-tier
`forkrun/vision_replay_manual_test.go:255` references an undefined `servicepkg.NewModelSolver` (build break, not fixed).

**F-SET-4 v2, adaptive scope Leg A and the chat vocabulary fix deployed 2026-10-30 12:42 UTC.** Merges `b5c617d19`
(`lab/fset4`: the fork's embedding check on the fork profile; design `r35_3b/fset4_design_v2.md` Grok r1 DO NOT SHIP
→ r2 SHIP WITH FIXES; record `r35_3b/fset4_impl.md`, 50 mutants killed; diff review `review_fset4_diff_r1.md` SHIP,
Low 1 fixed `2e26d7c3e`) and `e596b05a0` (`lab/adaptive-a`: `vision_adaptive_scope` admitted for PDFs, a no-op there;
`audits/vision_critical_path_20261018/adaptive_scope/`; the non-PDF leg is the new open item "lab ingestion of
non-PDF documents"), plus `2395e43bb` (chat `llm_setting.model_type` read in both vocabularies). Main agent re-ran:
Go suites (service, forkquery, engine/qdrant, handler, server, forksettings) all ok; lab-image modules
test_fork_embedding_check 6, test_canonical_query 68, test_fork_settings_golden 27, test_canonical_plan 35,
test_canonical_admit 13 OK. Deploy: 0 active ingestion; backup `ragflow_go_20261030_pre_fset4.sql.gz`; previous binary
`build/bin/ragflow_server.21c2e.bak`; new `c809f13f…` (LLD 20.1.8; help per mode in the app image, usage, exit 1);
api/admin/ingestor recreated; query, re-parse, validator and answer workers served; log scan 0 on all three. The
sidecar merge reached the live mount before the 0-active check (checked right after: 0 active). Operator ran
at 14:21 UTC (the tenant token read is blocked for the agent): TCM retrieval smoke code 0, 30 chunks (total 128);
**the TCM copy's first dataset save (slice A) admitted** on the vision path (code 0; row backup taken first), changing
exactly `tenant_vision_retrieval_id` null → `2c388462…` (F13) and `vision_patch_snap` absent → `false` (form
default); `vision_adaptive_scope` stays `true`, stored-only keys survive. The first attempt at 11:30 on the previous
binary was refused `vision:adaptive_scope` (row unchanged), which led to Leg A. F-SET-4 acceptance on lab data
(operator go, run 14:44 UTC): check route pass 0.989 / TCM 0.960 (2.0 s), unreachable model refused by name on the
route and the PUT, PUT to a second runtime instance written and restored exactly; throwaway rows deleted (record
`r35_3b/fset4_impl.md` § Acceptance; dimension mismatch not live-testable in the lab).

**Checkpoint 2026-10-27 (r35) — fork inv-207 + inv-208 re-vendored and deployed; vendor at fork `9b5b74784`.**
D23: r35 before the 3b slices (production deployed both at 13:31 UTC). Enumeration `audits/vision_critical_path_20261018/
revendor_r35_enumeration.md` (codex r1 ready after fixes, applied), evidence `revendor_r35.md`, diff review r1 SHIP WITH
FIXES (gpt-6-astra; F2 fixed, F1 = these records). `vendor_tool update` of 25 paths, 0 lab changes; no Go source
change (binary unchanged); goldens regenerated (settings: 0 cases changed, one piece hash; retrieval: 53 chunks gain
empty defaults); new pins C1/C2/C3 with mutants killed. Gates: verify, host pytest 243/228, pyright 0, vendored pins
14/14, lab suite worktree ≥ main, Go all-unit EXIT 0 (147 ok; first green run, F5 build tag `53180f79f`). Gate 8: 13
TCM stub turns PASS on worktree and control; replay 0 refusals; one turn's +45 calls traced to a one-off live
embedding variance (4 alternating reruns equal). Deploy 15:33 UTC (DB dump `ragflow_go_20261027_pre_r35.sql.gz`,
fast-forward to `13f1e3e83`, api/admin/ingestor recreated): smoke 4/4, log scan 0; a throwaway ingest wrote a
`vision_frame` and a `vision_crop_v` crop, then was deleted through Go. Observed, pre-existing: the ingestor dials the
admin at `0.0.0.0:9381` from its own network namespace and is refused (admin lives in api's). Next: the 3b slices
(`r34_3b_reconciliation.md`; the form slice takes `vision_patch_percentile` + `vision_patch_snap`), then W6 f3.

**Checkpoint 2026-10-26 (r34 step 3a) — fork rounds 3-4 re-vendored and deployed; vendor at fork `88c02dfb0`.**
Evidence `audits/vision_critical_path_20261018/revendor_r34_step3a.md` (§10 gate 8, §11 deploy). Diff review r1 SHIP
WITH FIXES (gpt-6-astra), fixed or recorded (§9). Gate 8: (a) backfill and stub harness PASS, (b) replay through the
Go gateway checks 305 classified, 0 refusals; the 13 TCM turns PASS under the paid cap raised to 300 calls / 450
attempts (operator, 2026-10-26; `869b8b736`). The raised call count is inv-201 section groups feeding RC-25 text-only
grounding (40-56 → up to 265 calls per turn), the fork target's behaviour and live in production: RC-33 candidate
(`eea6c9a97`). Deploy 20:49-21:10 UTC: backups `*.20261026_pre_r34` and Qdrant snapshots of all 14 lab collections
(about 21 GB in qdrant-go, kept until the lab-data steps are done); Go binary `52390f31…` (LLD 20.1.8), then the
sidecar merge `b1ca2e4a2`; smoke 4/4 both times, log scan 0, `l14_probes.sh` 0 unexpected. The deploy's throwaway
vision ingest found the vendored target `e2261192e` lacks the RC-28 writer fix (page points sized 1072×1395, stored
images 930×1355 / 943×1356): fork `88c02dfb0` vendored (`467f20be0`, review SHIP gpt-6.1-sol) and deployed 21:42 UTC;
a second throwaway stores the true sizes. Pages without images and with native text now get no vision points (native
prose is text-index only, F-D6-2 deterministic page sample). Lab test defect recorded: `docs/.../s3b/
zz_s3b_classify_test.go` (since `66c4076a9`) breaks every all-unit `build.sh --test`; it needs a build tag. 2026-10-27, lab data (evidence §12):
inv-200 indexes on all 12 collections, RC-28 backfill of 19,101 page points, and PB-3's last 5 lab rows were applied (advisor
GO, operator OK; D22). The inv-172 reconcile has nothing to do. Smoke 4/4, TCM retrieval 15.2 s → 6.1 s, and the 13 TCM stub turns PASS; the
pre-r34 snapshots were deleted. D21: D1 is revised. A new `rf-chat-go` instance is the acceptance renderer, production's rf-chat stays,
and f3b is deferred. Next: the 3b slices, then W6 f3 (rf-chat-go).

**Checkpoint 2026-10-26 (r34 step 1) — inv-205 (RC-29) and inv-195 re-vendored early and deployed.**
Plan `audits/vision_critical_path_20261018/revendor_r34_plan.md` v3 (reviews r1 not ready, r2 ready after fixes, all
applied; operator OK 2026-10-25 for the by-hand copy and `--allow-lab-change`). Evidence `revendor_r34_step1.md`.
Vendored `vision_pipeline.py` = fork `45395f75a` blob, recorded with `record_lab_changes` (`b3f5cf17f`, merged
fast-forward from branch `revendor/r34`). Gates: verify, host pytest 52/3 skipped, pyright 0, lab-image suite 943 with
the same 19 environment failures as the main tree, pin 13 passed / 13 failed on the pre-change tree. S3b harness vs a
same-day control: skips 20 → 16, the 4 RC-29 keys gone. Deploy 10:26 UTC (no RUNNING ingestion; api then admin
recreated, ingestor untouched): 4 workers ready, manifest `60ca7ab5…`, retrieval smoke 4/4 unchanged from S3d (TCM
reranked 0.8948/0.8406/0.836), 0 `byte drift|traceback|panic`. Next: step 2 enumeration against fork `e2261192e`
(RC-28 / inv-206 committed in the fork), review, then the one-batch step 3.

**Checkpoint 2026-10-25 (S3e) — slice 4 closed without a data step (operator, 2026-10-25: option 1).**
Evidence: `audits/vision_critical_path_20261018/s3e_enumeration.md`, review `review_s3e_enum_r1.md` (F1-F4
applied). The handover's derivation (`ImageRefs` adds derived page-image refs) is a no-op: every page point's
`img_id` already is the derived key (TCM 16,359, Psychology 1,470, music 1,225 page points; 0 differ), and the lab
holds exactly production's current images. Of the 12 S3b 404 keys, 8 exist in production MinIO but belong to a
July parse of TCM documents `0870d1fe…` and `16c0ee6c…` that current data no longer reaches; only the
`low_back_followup` case's replayed `prior_reference` names them, so the replay differs from production on those 8
images (recorded, not imported). The other 4 are RC-29, fixed in production (inv-205, deployed 2026-10-25 12:56
UTC) and pending the lab re-vendor. Lab and production data are clean; production keeps orphan images that old
conversations still cite (register candidate). No lab write. Next: the rounds 3-4 re-vendor, inv-205 first —
`audits/vision_critical_path_20261018/revendor_r34_plan.md` (plan, not reviewed).

**Checkpoint 2026-10-24 (S3d) — S3c deployed; S33 re-run PASS on the gateway criteria; F5 recorded; RC-30.**
Evidence: `audits/vision_critical_path_20261018/s3d_evidence.md`. Deploy at 19:59 UTC with the W2d procedure (no
RUNNING ingestion task; backups `*.20261024_pre_s3c`; `build.sh --go` on `build-rc2`, LLD 20.1.8, help exits as
documented; binary `be8a7340…` by rename; api then admin recreated, ingestor untouched): workers ready, retrieval smoke
4/4 unchanged from W2d (TCM reranked 0.8947/0.8406/0.8359), 0 `byte drift|traceback|panic`, `w1/l14_probes.sh` PASS
(3 reachable, 344 blocked, 0 unexpected). F5 stays a lab defect: production's music dialog runs paid chat and grounding
models, and the stub cannot reproduce its multimodal path. S33 on the stub dialog `4fd968f6…`: non-stream and stream
turns `outcome final`, `refusals []`, `text_scroll` 10 admitted (W2d: refused on the third), both answer
`empty_response`; each turn's one chat call is a strict-stub MISS (HTTP 500, 4 attempts). RC-30 registered: the fork's
non-stream empty-response reply is the non-final placeholder without references (same code in production). No TCM
turn. Next: slice 4 (lab data) — `audits/vision_critical_path_20261018/handover_s3e_slice4.md`.

**Checkpoint 2026-10-24 (S3c) — gateway grammar for the answer path merged (`295390834`), not deployed.**
Evidence: `audits/vision_critical_path_20261018/s3c_impl.md` (mutation tables, classifier re-run, race run), design
`s3c_design.md` r1, reviews `review_s3c_slice1_r1.md`, `review_s3c_slice2_r1.md`, `review_s3c_sliceL_r1.md` (each
slice SHIP after at most two rounds). Slice 1: match-value clauses in the leaf grammar, S29 (section page window,
`PageChunks.prefetch`) and S30 (continuation pull-in) on text collections, scoped like the retrieval reads, one
grammar for query and answer mode; the S3b classifier admits every recorded A1/A1c/A2 row (TCM 2246, music 112,
S33 control `S21, S21, S29`, zero refusals). Slice 2: the vision by-id read (S25/A6) needs only Vision; an object key
the dataset's inventory does not list answers 404 without a marker or storage read (`object_missing`), another
document's inventoried object under a restriction stays `object_scope`; A4 stays refused (operator, 2026-10-24,
admitted with the RC-28 re-vendor). Slice L: the turn log reads `retire` before the refusal return (nil guarded) and
is Warn whenever the turn is not final. Pins P1-P36 mutation-tested (P16, and the design's P18 mutant, survive by
construction: recorded). Next: deploy, F5, S33 re-run plus one stream turn, then slice 4 (lab data) —
`audits/vision_critical_path_20261018/handover_s3d_deploy.md`.

**Checkpoint 2026-10-24 (W2d deploy and S33) — deployed; S33 FAIL on an unenumerated answer-mode chunk read.**
Evidence: `audits/vision_critical_path_20261018/w2d/s33_evidence.md`. Deploy (none RUNNING; backups
`ragflow_server`/`service_conf`/DB dump `*.20261024_pre_w2d`): `build.sh --go` on the `build-rc2` root (LLD 20.1.8,
help OK), binary by rename; lab conf `fork_sidecar.answer` (workers 1, endpoints `model-egress:18080`,
`jina-reranker-m0:8000`, `openrouter.ai:443`, `chat-stub:18090`, `db_user golab_answer`) and `log.level: info`
(upstream's `warn` default dropped every `fork worker ready` and the per-turn `fork answer turn` line); api and admin
recreated, ingestor untouched (still `warn` until its next restart). Answer worker ready (25.4 s, 1,527 MiB, `masked`
logged); retrieval smoke 4/4 unchanged from R1; logs clean; `w1/l14_probes.sh` PASS (3/337/0) and
`chat-stub:18090` reachable. Lab data: the stub instance and model were copied under tenant `18ae692a…` (its
default `llm_id` named a model registered only under ingest-check), dummy key `lab-chat-stub`; throwaway chat
`4fd968f6…` kept. S33: HTTP 200 code 102 `lab failure gateway_refusal` after 26 s. The S27 pair was admitted
(`doc_meta_exists` 1, `doc_meta_scroll` 1, plus S26), then the gateway refused (`filter`) the section step's page
window from `section_evidence.PageChunks.prefetch` (`doc_id` `match.value`, `page_num_int` `match.any`;
body captured read-only on the api's loopback). The continuation pull-in (`vision_pipeline.py:4281`) is a second
unadmitted shape behind it. W2c enumerated only doc-meta readers, and W2a recorded hashes, not bodies. Every fork
chat turn that reaches the section step fails until the gateway admits these shapes. Also Low: the turn log
shows `retire` false on gateway refusal (`chat_fork_stream.go:100` returns before :117). Next: an enumeration
audit of every answer-path Qdrant reader against the gateway grammar (recorded bodies), review, then design and
implement; re-run S33 on chat `4fd968f6…`, then a stream turn.

**Checkpoint 2026-10-24 (W2d, with W4's stream loop and W3's stream-path save) — the Go seam for fork chats on
`lab/w2d` (`d1f43c69e`..`0321f94a3`); not deployed.** `POST /api/v1/chat/completions` serves chats over
fork-profile datasets in answer workers (`go_lab_rebase_prompt.md` L37; L30, L14 and the RFC :29 amendment
updated; W0 write-back §16). Slice A: additive `worker.Pool.Stream` (seq/id/kind checks, 16/64 MiB bounds, retire
kills before the lease returns, lease returned on an `onEvent` panic), `internal/forkanswer`, config
`fork_sidecar.answer.*`, startup in `internal/server/api/fork_answer.go`, compose (api joins `chat-stub`, mounts
`answer-db-password`). Slice B: raw body from the handler, predicate and every W0 §6 refusal before any write
(plus `stream_flag`, `dataset_id_spelling`; `reference_metadata` and the manual meta filter served), turn order
`Register` → session → question → stream, refusals moved to `ChatbotCompletion` and `HandleIncomingMessage`.
Slice C: the fork-only relay (byte-concatenated envelope, 15 s keepalive goroutine joined before every terminal,
sends bounded by the turn's deadlines), one save per turn from the worker's `persist`, refusal before deadline.
W2c inputs decided: `Delegation.Documents` nil (dataset scope); the S27 chain race is unreachable (one request per
worker, sequential callers); doc-meta reads go under the turn's token; S33 is a lab e2e cell after deploy.
Route: design `w2d_design.md` (Fable planner) → `review_w2d_design_r1.md` (astra REVISE, 13 taken) →
`review_w2d_design_r2.md` (sol SHIP WITH FIXES, 5 taken; cap reached, operator: fix then implement) → slice A
(Opus implementer; `review_w2d_sliceA_r1.md` astra SHIP WITH FIXES, 2 fixed) → slice B (Fable;
`review_w2d_sliceB_r1.md` astra SHIP WITH FIXES, 6 fixed, #7 merge gate met by C) → slice C (Fable;
`review_w2d_sliceC_r1.md` astra SHIP WITH FIXES incl. a High stalled-reader hang, fixed; `review_w2d_sliceC_r2.md`
astra SHIP WITH FIXES, refusal/deadline order fixed and checked by the main session). Mutant runs: A 28, B 56, C 46,
all killed (`w2d_slice{A,B,C}_impl.md`). Checks: `go-lab-test.sh -race` over service, handler, forkanswer,
forkquery, server, visioncanonical, forksettings and dao, 21 packages OK on `0321f94a3`; build with LLD 20.1.8,
`--help` and `--api --help` OK. Pre-existing lab test defect, not fixed: `-race` fails `internal/service/document`
(`TestSyncUpsertInterleavedAttemptsCommitOnePair`, `TestSyncUpsertSupersedingClearFollowsTheCommit`; races at
`document_test.go:114`, `sync_document.go:86/336`, `document.go:331`), confirmed on `7a7d5cf5b` before W2d; plain
runs pass (L36's sync-lock note). Deploy prerequisites: the `answer` block in `service_conf.go-lab.yaml` (endpoints
`chat-stub:18090`, `openrouter.ai:443`; `db_user`), the `answer-db-password` secret file present, api and admin recreated with
the compose change (no ingestion RUNNING), egress probes repeated, then S33. Open risks: memory headroom (R-2),
`maxChains` 64 per delegation over a chat turn's scrolls (R-8), one worker's ~24 s respawn after a retiring turn
(R-9), terminal frames to a stalled client blocking up to the 30 s write margin, a slow save delaying `Release`, the
real pool's deadline path covered by reading only. Next: deploy W2d and run S33, then end S3 with
`handover_s4_citations.md`.

**Checkpoint 2026-10-23 (W2c) — gateway shapes S26/S27/S28 merged (`1aaa63116`, branch `lab/w2c` `51a664698`); not
deployed.** The forkquery gateway now serves the fork answer path's document-metadata reads on
`ragflow_doc_meta_<tenant>` for every delegation tenant: S26 by-id read, S27 per-dataset scroll
(`get_flatted_meta_by_kbs`) and S28, a third shape the W0 design did not name (`get_metadata_for_documents`,
reached by reference-metadata enrichment, which a chat request alone can switch on). All three are scoped by
dataset only; the document restriction is not applied (audit §4: S27 returns every document of the datasets, and
the fork's own chat scope is wider than the request's `doc_ids`). `/exists` is relayed. Everything else on a
doc-meta collection, including R4's create on a missing collection, gets `RefusalRoute` (D3; register RC-27).
Delegations whose derived collection names coincide are refused.
Route: audit `audits/vision_critical_path_20261018/w2c_audit.md` (real-client bodies recorded in the lab image,
`w2c/recorded_doc_meta.json`; W2a's live S26 bodies match byte for byte) → `review_w2c_audit_r1.md` (gpt-6-astra,
ACCEPT WITH CHANGES, 9 findings verified and taken) → Fable implementer → `review_w2c_impl_r1.md` (gpt-6-astra,
SHIP, no defects). Pins: every audit §6 cell; 18 mutants, all killed (two re-specified after an unfaithful first
version). `go-lab-test.sh ./internal/forkquery/...` (build-rc2 root) OK on the worktree and on merged main.
Not deployed: query mode reaches no doc-meta reader (the route refuses meta filters and enrichment), so the running
binary's behaviour would not change. The binary goes out with W2d. Open for W2d: S33 end to end (a music turn);
the `Delegation.Documents` semantics for answer mode (audit §5); the chain race on two concurrent identical S27
scrolls under one token (impl review N2). Next: end S2 with `handover_s3_go_chat_stream.md`.

**Checkpoint 2026-10-23 (later) — R1 merged (`21c7df945`) and deployed: query-mode RC-21.** The query worker
carries `rerank_fallback` on every result frame (recorder moved from `canonical_answer.py`); Go decodes it strictly,
logs a non-empty list at WARNING on every outcome and marks a success answer `"rerank_fallback": true` next to
`code`/`data` (`w2b_design.md` §2, §5, §12; reviews `review_r1_impl_r1.md` astra ACCEPT WITH CHANGES,
`review_r1_impl_r2.md` sol SHIP WITH FIXES, all fixed; one recorded pin gap, §12 item 3). Shared golden
`vision_sidecar/testdata/q1_rerank_fallback_result.json`. Checks: host sidecar 153 OK; lab runtime
`test_canonical_query test_canonical_answer` 153 OK (full suite: only the 19 `test_q1e_window` failures that fail
identically on main in the sandbox); `go-lab-test.sh ./internal/forkquery/...` OK; 13 mutants killed, one
equivalent (`reset()` alone). Deploy (no ingestion RUNNING): binary by rename (old copy
`backups/ragflow_server.20261023_pre_r1`), api restarted, smoke 4/4; main fast-forwarded; api restarted again
(the pool keeps workers, so the merged sidecar loads only then), smoke 4/4, no marker. Admin shares the api's
network namespace (`network_mode: container:`): restarting the api alone leaves admin unreachable ("Admin server
is unavailable" every 3 s) — restart admin after the api. Live cell (W0 §7): `answer-rerank-egress` stopped →
reranked TCM retrieval HTTP 200, code 0, 30 chunks, top 0.0107/0.0105/0.0103, `"rerank_fallback": true`, api
WARNING `fork query rerank fell back to the fused order` kinds `["multimodal"]` with the connection error;
egress started → 0.8947/0.8406/0.8359, no marker. Logs 15 min: 0 byte drift/traceback/panic in api, ingestor,
admin. Next: W2c (gateway shapes S26/S27).

**Checkpoint 2026-10-23 — D14: upstream v1.0.0-rc2 merged and deployed in the lab.** Merge `58fc184ee` (lab tip
`c38ed47c8` + `ac29b4b29`; v0.27.3 is the 0.27 maintenance line, not a v1.0 successor), follow-ups through
`21595693b`; per-hunk log, verification, reviews and deploy evidence in
`audits/vision_critical_path_20261018/d14_rc2_merge_log.md`; decisions in the rebase prompt L36 (L29 partly
superseded: the operator chose upstream's `internal/permission`). 51 conflicted files; three silent auto-merge
regressions found and fixed (rc2's agentic chat branch before the fork guard, an outer sync lock in the lab's
L32 `Upsert`, L7 test bodies) plus a fourth from review (empty-document duplicate rename). Full CGO unit tier 146
packages OK; L1-L36 verified by a read-only agent (four rc1-era gaps recorded); reviews r1/r2 SHIP WITH FIXES, all
fixed. A `--migrate` dry run on a DB copy caught rc2's `DropTable` failing inside the L18 migrate lock (fixed: the
migrate runs on the pool, the lock session is watched). Deployed with no ingestion RUNNING: backup, one
`--migrate`, api/ingestor/admin recreated; retrieval smoke on the three datasets HTTP 200, 30 chunks each; logs
clean. Step 0 first failed (answer boundary `schema_unclassified`: rc2 dropped two fork-model tables) — fixed in
the sidecar (`DROPPED_TABLES`). Next: R1 — `audits/vision_critical_path_20261018/handover_s2f_r1.md`.

**Checkpoint 2026-10-22 (later) — W2b merged (`79a67ca62`).** Two implementation review rounds (gpt-6-astra
fix-then-merge, gpt-6.1-sol merge-with-recorded-gaps) and two fix rounds (operator asked for the second): the
drain judges every task the turn created (`TurnTasks`); a turn retires on any non-`Exception` `BaseException` in
one of its tasks, or on any exception in a task drained after the turn returned; a child failure the route handled
does not retire. Remaining risk in `w2b_design.md` §11. Merged with no ingestion RUNNING; vendor verify true;
retrieval smoke on the three datasets HTTP 200, 30 chunks each; api/ingestor logs clean; answer mode still not
started by Go (W2d). Next: D14 rc2 merge — `audits/vision_critical_path_20261018/handover_s2e_d14_merge.md`.

**Checkpoint 2026-10-22 — W2b implemented in `/home/jo/rf/ragflow_go-w2b` (branch `lab/w2b-answer-frames`, not
merged).** Answer-mode transport per `audits/vision_critical_path_20261018/w2b_design.md`: `main()`, the
`fork-answer.v1` frames, drain and retirement, the reviewed copies of the route's error helpers (digests in
`RouteCopyDriftTests`), `SetupAnswer`, RC-21's answer-mode `rerank_fallback` (`caf052cec`); contract
`vision_sidecar/ANSWER.md`. Pins A1-A21 green on the host and in the lab runtime (A12a/A20 on the lab database
network, read-only), each mutation-checked; A12a's row-name half is unexercised (the lab has no `conversation`
row; its unmatched-id query still pins the 1054 mask). No Go change; nothing starts answer mode yet. Next: implementation
review, merge (no ingestion RUNNING), D14 rc2 merge, R1, W2c.

**Checkpoint 2026-10-20 — W2a step 0 PASS; PB-5; paid gate.** All commits local and unpushed. Step-0 harness and
answer-mode first slice merged (`bc5c54112`, `a61d7b3ee`); run 1 FAIL (evaluator `final` default; section walk
202/647 serial full-scan scrolls, 163/558 s); PB-5 fix merged (`14703a72f`, production patch in the register); run 2
PASS 13/13, **349 chat calls** for the paid run, section searches 36-82 per turn. Post-deploy smoke on the three
datasets HTTP 200, logs clean. D14: rc2 merge after W2b, before W2c/S3. Next: operator approval of the paid spend,
then the paid variant spec — `audits/vision_critical_path_20261018/handover_s2c_w2a_paid.md`.

**Checkpoint 2026-10-19 (later) — S2 W2a prerequisites; D13 operator symbol maps.** All commits local and unpushed.
W2a design final after two reviews (`w2a_design.md`, d1a7eb4af); case list built from production read-only
(`w2a/cases.json`, sha256 `3f2866f0…`; sources corrected: `a8baebc8…` is a reasoning turn, Bai Tou Weng Tang replaced
by the Herpes table question). Lab DB backup `ragflow-go-lab/backups/ragflow_go_20261019_pre_w2a.sql.gz` (no
ingestion RUNNING); MySQL `golab_answer` (SELECT on `ragflow_go.*`, INSERT denied) with secret
`config_go/secrets/answer-db-password`. D13: production's seven `/config/symbol_maps/*.json` (not three: production
loads all seven over the vendored defaults; homeopathy/math overlays differ) copied to `config_go/symbol_maps`
(0444, sha256 in `config_go/symbol_maps.sha256`) and mounted read-only at `/config/symbol_maps` in the api (api +
admin recreated). Inert until the answer mode lands: the sidecar's `isolate()` clears the environment and denies the
read, and query mode never reads the lexicon (`review_d13_r1.md` #1), so Q1-e evidence is unaffected. Ledger items:
the ingestor has no maps mount (lab-ingested chunks so far were built with vendored defaults only); a regenerated
production follow-up appears to take its own earlier attempt as `prior_reference` (`w2a_design.md` inputs, not
verified against the regenerate route). Next: step-0 implementation (`w2a/brief_step0_impl.md`), Codex review, free
step 0, then the paid-call count to the operator.
Step-0 implementation on `lab/w2a-step0` (worktree `/home/jo/rf/ragflow_go-w2a-step0`): 1ff82cbb3 + fix round
241b143f5; reviews `w2a/review_step0_r1.md` (SHIP WITH FIXES, 6 fixed) and `review_step0_r2.md` (cap reached; open:
redirect hops not counted or deadline-checked, a regression of the r1 #5 fix with no step-0 exposure, to fix before the
paid variant). Not merged. Pre-existing test defect: `test_q1e_prod.py:518` starts a child Python without `-B` and
leaves `harness/__pycache__/q1e_prod_retrieval.*.pyc` (byte drift on the live-mounted checkout).

**Checkpoint 2026-10-19 — vision critical path S1: plan v2, W0 design v2 (review cap), W1 live models deployed.**
All commits local and unpushed. Plan `audits/vision_critical_path_20261018/plan_v2.md` (two codex reviews, cap
reached; 179-316 h). Operator decisions D1-D6 in `decisions.md`; D6 (2026-10-19): lookups allowed, lab-only safeguards
removable, no paid public-LLM graph building without explicit permission. W0 design v2 (`w0_design_v2.md`) ended its
second review REWORK (`review_w0_r2.md`); v3 follows D6 (S2). W1 deployed: standing `answer-chat-egress`
(openrouter.ai:443) and `answer-rerank-egress` (jina-reranker-m0:8000) with `extra_hosts` on the api, production's
keys as api secrets, production's chat/rerank model rows and the TCM dialog copied with ids kept, `query.endpoints`
+ `jina-reranker-m0:8000`; L14 Q2/Q3 amendment. Checks (`w1/w1_evidence.md`): L14 probes PASS (3 reachable, 205
blocked), OpenRouter auth 200, reranker 200, retrieval smoke on all three datasets, reranked TCM retrieval scored by
the production reranker through the forwarder, A2 dialog byte-equal, log scan clean. A1 fault injection: a failed
rerank answers code 0 unreranked (fork behaviour, register RC-21). OpenRouter key has no spend limit (recommendation
recorded).
Unrelated finding (not changed): `jina-egress` has no restart policy while the two new forwarders have
`unless-stopped`; after a host reboot the chat and rerank routes return but query encodes do not until `jina-egress`
is started. `vision_sidecar/QUERY.md:92` cites `search.py:2100-2115` for the rerank 401 swallow; the vendored handlers
are now at :2130-2150 and :2178-2187 (stale reference, not changed). W1 review (`review_w1_r1.md`, SHIP WITH FIXES)
folded in: probe coverage of host listeners (sshd declared per the 2026-10-08 ruling), RC-21 lines, L14 wording.

**Checkpoint 2026-10-11 — TCM imported (all three datasets); Gate F-f committed and deployed.** All commits local
and unpushed.
- Export prod4 (production read-only, production TCM idle since 04:00 UTC, no unfinished task): pinned tree of
  b18cd988f, all three datasets, PASSED in 1 h 28 min, 25 GB, 69,928 objects, manifest sha256 `f725a3d5…0f71f`.
  TCM: 41,750 text, 49,996 vision, 314,126 visual-graph points. The production credential copy was deleted after.
- Rollback of prod3d (targets refreshed: only container hostnames and the MySQL IP changed; backup
  `db-backups/ragflow_go-pre-labdata-20261011T0834.sql`): 215 journaled writes undone; marker row kept.
- Import prod4 (pinned tree b18cd): PASSED in 85 min. Vision digests equal the export's; text collection 375,306
  points; 69,928 objects match; 70,062 SQL rows. Lab `qdrant-go` stayed at 0.3 GiB anon memory, the rest mapped
  files; the 4 GiB cap was hit 60k+ times (page reclaim, no OOM): TCM vision queries may be slow under that cap.
- Identity redone (admin password reset, login, API token; `identity.py` needs the vision site-packages for
  `cryptography`). Retrieval smoke on all three: music 5.3 s, Psychology 4.0 s, TCM 10.6 s (13.0 s cold).
- Gate F-f (84f5ffd36; reviews `review_f_f.md`, `_fix.md`, `_fix2.md`, `_fix3.md`, the last fixed). The null-key
  handling did not converge in three rounds; operator chose one coarse fail-closed rule (any vision-key change is
  refused while a run-deciding key is null or unset, except F13's rewrite alone with vision on). Unit tier 136
  packages ok; the Qdrant integration test passes on the lab.
- F-f deploy: build from the 84f5f tree (LLD 20.1.8, `--help` per mode); backup
  `db-backups/ragflow_go-pre-ff-20261011T1003.sql`; `--migrate` added only `fork_dataset_profile.
  settings_generation` (bigint, default 0, 27 rows at 0), lock free afterwards, counts/profiles/document
  configs/settings unchanged; api, ingestor, admin recreated together. Smoke: retrieval on all three; PATCH refusal
  102 with points unchanged (682/929); the F-e throwaway smoke unchanged; F-f throwaway: a vision key with
  default-absent quantization/adaptive scope refused 102 by name, the same change with every run key set stored
  (generation 1), all rows gone after delete, snapshots identical.
- Lab infra: golabinfra follows the SSD move (6daf38f3e); the `/dev/sda` IO limits are removed on purpose
  (operator: no IO cap; 673b65b5c). `qdrant-go` memory cap 4 → 12 GiB (operator; c037621bf).
- Low round (3051d3254, review SHIP): MySQL test pools closed; one 1060 classifier; RebuildConnector decrements
  only the documents it deletes.
- Gate F-g (7f10d84e6; reviews `review_f_g.md`, `_fix.md`, `_fix2.md`, all fixed; accepted limits in L31) deployed:
  build from the 7f10d tree (LLD 20.1.8, `--help` per mode), backup `db-backups/ragflow_go-pre-fg-20261011T1144.sql`,
  `--migrate` with no schema change (tables, counts, profiles, configs, settings identical), api/ingestor/admin
  recreated. Smoke: retrieval warm music 3.5 s, Psychology 3.3 s, TCM 9.0 s (28.4 s cold for music after the
  restart); PATCH refusal 102 with points unchanged; the F-e throwaway smoke unchanged; snapshots identical after.
  The reset's admitted path runs live in F-h.
- Gate F-h acceptance through the API (`f_h_report.md`, evidence `f_h_evidence/`, driver
  `vision_sidecar/harness/f_h_acceptance.py`; plan review and two diff reviews by gpt-6.1-sol, all findings fixed): operator
  approved ingest-time encodes in the lab ("it will become the future prod"). Throwaway fork dataset as the
  ingest-check tenant, O1 pages 1–13 twice (A, B), Docling + vision + TOC (strict chat stub `o1-toc-vision`, 11/11
  hits, 0 misses, multiset equal to Gate T run (c), both parses). During A's run: `ocr_override` PATCH 102 lease-busy,
  quantization PUT 102 `fork_vision_settings_running`, nothing changed. Plan request = stored config by a composite
  (ledger digest recomputed from the stored row, recorded `vision_settings`, generation, `update_time`); no full
  observable exists. Quantization int8 → binary with A indexed: same point count, vectors binary, generation 0 → 1,
  B's unparsed config propagated. B parsed and retrieved (21 chunks, all B, no chat call). A's `ocr_override` PATCH
  after the run: reset observables all hold, B untouched. Dataset delete: no rows, points, collection or objects
  left except B's `ingestion_task` and run-log rows (upstream Go tables; not a fork parity gap). Two runs (backups
  `pre-fh-20261011T1324`, `pre-fh2-20261011T1355`); run 2 asserted by the driver (19 steps PASS); the driver was
  tightened after run 2 (unexercised). Parity note: the fork list's `run` key is not restored on the fork document
  list (Go returns `ingestion_status`). No defect.
- Gate SV-a (b5f37a200, review SHIP, 3 Lows fixed): index mode sets the tokenizer language to the task's before
  embedding (production's refactored-executor state after chunking); queries stay English; German pins
  mutation-checked; F-Q-15 extended. Live through the read-only `vision_sidecar/` mount, no build needed.
- Gate SV-c + SV-d (2b805864a; reviews `review_sv_cd.md` SHIP WITH FIXES, fix round SHIP): text sparse at ingest
  (one Go source `fork_sidecar.qdrant_text_sparse` = production's token/4294967296/multilingual, other values refused
  at load; sent in the index request and the query start frame); TOC sparse admitted by shape; plan v2.1 item 4's
  "differs from the source row" withdrawn. Deployed: build from the 2b805 tree (LLD 20.1.8, `--help` per mode in the
  app image), backup `db-backups/ragflow_go-pre-svcd-20261011T1715.sql`, `--migrate` no change (snapshots identical),
  api/ingestor/admin recreated; retrieval smoke all three (cold: Psychology 5.8 s, TCM 13.5 s). Between the sidecar
  edit and the deploy, fork parses would have been refused (`envelope_fields`); none ran. Lab datasets ingested
  before keep empty text sparse vectors until re-parsed (SV-e). Acceptance below.
- Gate SV acceptance + SV-e (`go_sparse_revendor_20261008/sv_acceptance_report.md`, review SHIP WITH FIXES, fixed;
  backup `db-backups/ragflow_go-pre-svacc-20261011T1748.sql`): Gate T acceptance 2 under the triple EQUAL x3 (every
  text point's `sparse` non-empty and exact, TOC included; strict stub 0 misses); vector oracle EQUAL for `sparse`
  and `text_lexical` on O1 English+TOC 45/45, Riemann German 20/20 (under English 20/20 differ), O2 Docling 58/58;
  production comparison (Feinberg, music, parsed 2026-10-11) 7/7 and 7/7; query acceptance 4 PASS (sparse leg 40
  candidates vs 0 pre-SV; API top-1 = sparse rank 1). SV-e: imported data carries production's vectors; the 24
  lab-ingested pre-SV datasets (615 points, empty `sparse`) feed no later gate: re-parse none, keep or delete on the
  operator's go. Fork-defect candidate F-Q-18 (`--verify` refuses unstamped new points). Harness
  `vision_sidecar/harness/sv_vector_oracle.py`, `sv_lab_api.py`. Gate SV closed.

**Checkpoint 2026-10-10 — lab test data (music, Psychology) imported; lab redeployed; acceptance.** All commits
local and unpushed.
- Export: two full runs (prod3b, prod3c) refused at the after-snapshot, correctly: production re-parsed a selected
  TCM document minutes before each run ended. The export now runs while production parses other documents
  (97e017657: selected-document task scope, dataset column digests, dataset-level task rows, visual-graph
  `source_id` digest, batched ledger syncs, 2 object workers: 4 h 42 min → 1 h 23 min). Operator decision
  2026-10-10: copy music and Psychology now, TCM when production's TCM parsing is idle. prod3d (Psychology 17,
  music 19 documents, 7,633 objects) PASSED in 8 min 41 s, manifest sha256 `9743ea11…a3050`; import (pinned tree
  of 34d8d0158, lab backup `db-backups/ragflow_go-pre-labdata-20261010T0750.sql`) PASSED in 51 min. Plan for TCM:
  export all three, roll this import back (journal), import all three.
- Admin bootstrap: Go hard-coded admin/admin; the fork's hardened bootstrap is ported (23e7b724b, L33; review
  `review_admin_bootstrap.md` SHIP WITH FIXES, fix round running). The lab admin runs `--init-superuser` with
  `ADMIN_DEFAULT_PASSWORD` from `config_go/secrets/admin-bootstrap.env` (6853a9a0c); superuser created.
- Identity (labdata report §4.5): `tcm-copy@lab.invalid` password set through the admin API, login, API token;
  secrets under `config_go/secrets/identity/` (0600).
- Lab redeployed at 23e7b724b (LLD 20.1.8, `--help` per mode), lab conf `fork_sidecar.admit` added (backup
  `.bak-20261010`); api, ingestor, admin recreated (also loads the SV-b manifest); query and admit workers up
  (~1.5 GB each).
- Retrieval smoke through the fork route: warm music 12.8 s and Psychology 2.8 s, 5 chunks each (similarity ≈0.01,
  the known vision-KB rank artifact). The first (cold) music query failed: lab Qdrant's own search timed out after
  60 s (`qdrant-go` log 09:37-09:39), the route answered code 100 ReadTimeout. Lab finding (cold Qdrant storage on
  the backup HDD), not route code. Fixed: the lab stack's data and build state moved to the SSD under
  `/home/jo/rf/ragflow-go-lab/` (94a67d658), and `qdrant-go` followed later the same day. `qdrant_go_data` was a
  symlink to `/mnt/backup/ragflow-go-lab/qdrant` behind the 20 MB/s `/dev/sda` read limit. It was copied with
  `cp -a`, diff identical, 1,677 entries; the old directory is kept as `qdrant.moved-20261010` and the symlink is
  removed. After the restart: 18,338 points and 55,014 indexed vectors, as before. The first queries took
  2.8 s (music) and 2.5 s (Psychology), with Qdrant's text query at 0.9 s and 1.2 s, against 8-15 s warm before.
  Some data may still have been in the page cache from the copy. Telemetry is now off:
  `telemetry_disabled: true` in `config_go/qdrant-go.yaml` (backup `.bak-20261010`), and the log reports
  "Telemetry reporting disabled".
- Gate F-e deployed (2026-10-11, 00:25 UTC):
  - Commits: F-e a98fe32e9; fixes a11e3, d6fd7fa50; fix rounds 10–12 42e8e8195, 88db7, a693af09e. Each was tested
    alone in a clean tree (131 packages ok). Reviews `review_f_e.md`, `review_f_e_fix.md`, `review_f_e_fix2.md`,
    `review_round10.md`, `review_round11.md`; all SHIP WITH FIXES, the last with no blocker.
  - Lab config: `fork_sidecar.validate` added (1 worker, queue 8, 30 s, 10 s, 128 MiB) in `config_go/`, outside the
    repo; backup `.bak-20261011`.
  - Build: from the d6fd7fa50 tree (LLD 20.1.8, `--help` per mode). Lab MySQL is 8.4.5.
  - Database: backup `db-backups/ragflow_go-pre-fe-20261011T0018.sql`. `--migrate` ran under the new lock; the lock
    is free afterwards and the before/after diff is empty, as expected (F-e adds no schema).
  - Startup: the API serves the validator (`canonical_validate.py`, 64 MB).
  - Smoke on retrieval and the parser-change refusal: retrieval OK (music 4.3 s, Psychology 4.0 s). The PATCH
    refusal still answers 102 "stage not admitted" through the fork PATCH; points unchanged.
  - F-e smoke on a throwaway dataset:
    - create 0;
    - `ext` unknown key 101, refused by name;
    - `parser_config` update stored (chunk_token_num 256; GET `fork_profile` and 28 keys);
    - upload snapshot 256;
    - document PATCH 300;
    - delete 0, and every row of the dataset (kb, profile, document, config, inventory) is gone;
    - all table counts back to the post-migrate snapshot.
    Renaming the indexed music document is refused with 102 before any write; its name and file row are unchanged.
  - Live limitation, by design until the frontend gate: the lab's Go UI cannot create fork datasets or change their
    chunk method (the fork models reject its `parser_id`/`parse_type`).
- Gate F-d deployed (evening). Commits: F-d 3f890a105; fix rounds 7–9 3efed5570, d7c126e12, cef5e1, f0b469 (each
  tested alone in a clean tree, 130 packages ok; reviews `review_round6_fixes.md`, `review_round7.md`,
  `review_round8.md`, `review_f_d.md`, `review_f_d_fix.md`, `review_round9.md`, all SHIP WITH FIXES). Fix round 10
  (record corrections, scan gaps, launchers) is open.
  - The binary was built from the f0b469 tree (LLD 20.1.8, `--help` per mode). Backup:
    `db-backups/ragflow_go-pre-fd-migrate-20261010T2147.sql`.
  - One `--migrate` run. The compose stack never migrates; server modes now refuse a database without the marker
    (L18). Before/after diff: `fork_document_config` 58 → 61 (3 new rows, all in the test dataset
    `fork-profile-efcba80b`, no existing row changed), `system_settings` gains `fork_settings.backfill`, no other
    table's count changed. Profiles: music gains only `raptor.clustering_ratio`, Psychology is unchanged, and the 24
    test datasets only gain keys (none removed or changed). This matches the F-d dry run.
  - After the restart: retrieval smoke OK (music 5.3 s, Psychology 4.7 s); the PATCH refusal still answers 102 and
    the points are unchanged (446/690).
  - The TCM re-import after this will not backfill the imported production profiles (by design, L18).
  - Pre-existing lab topology issue: the ingestor cannot reach the admin at 0.0.0.0:9381 (separate network
    namespace) and has logged a warning every 3 s since 12:29.
- Plan-before-purge acceptance, refusal path (L32/E5): PATCH chunk_method=book on a copied music document →
  code 102 "stage not admitted: parser:book/Docling, artifact_enrichment"; text/vision points 446/690, row
  signature and task count unchanged. The admitted path is not run live (ingest-time Jina encodes are not
  approved).

**Checkpoint 2026-10-09 (night) — plan-before-purge slice implemented and reviewed; fix round uncommitted.** All
commits local and unpushed. A re-parse with delete of a fork-profile document purged its output before the sidecar
plan could refuse it (labdata report §7.1, `review_labdata.md`), and the connector sync removed a staged source the
row still named after any failed parse start (upstream defect). Plans `audits/go_query_seam_20261008/
plan_before_purge_plan_v2.md`, `_v2_1.md`, `_v2_2.md` (reviews `review_plan_before_purge.md`, `_v2.md`, `_v2_1.md`);
report `pbp_implementation_report.md`; invariant L32 (new) with amendments to L19, L20, L23, L24 and L30's `build.sh`
list rule; `vision_sidecar/CANONICAL.md` (admit worker line, A10 digest deviation).
- `b804096c6` step 2: `storage.ObjectSizer` on the five backends; `fork_sidecar.admit` config.
- `369625fe7` steps 0-1: measurements M4/M5 (admit worker cold start 27 s, RSS 1.47 GiB; sizing 81 s / 10 s /
  2,240 MiB); the `fork-admit.v1` worker (`canonical_admit.py`, `ADMIT.md`), `visioncanonical/admit.go`.
- `5575cda07` steps 3-3a: the batch guard, then the admission (worker + Go pipeline, model and source checks), before
  the purge on every re-parse path (E1 `Ingest`, E2 `ChunkService.Parse`, the clear for callers without a token) and
  before a parser-changing document PATCH writes anything (operator decision); the runner purges a prior run only after
  its plan admitted; the ingestor leases a fork document before moving its task to RUNNING.
- `f966790c0` steps 3b-4: the sync publishes inside the parse start and commits its hash last; the admit pool in API
  mode (`cmd/fork_admission.go`, on `build.sh`'s list).
- Review `review_pbp_impl.md` (gpt-6.1-sol, SHIP WITH FIXES, one Medium): two interleaved `Upsert`s of one document
  could pair one attempt's location with the other's hash and orphan a staged object. Fix round (uncommitted in the
  working tree; `sync_document.go`, `sync_document_test.go`, `forkrun/purge.go`, `document_reparse_test.go` and the
  records): the commit is fenced on the attempt's own staged key (a missed fence is `skipped`, not an error); every
  location write of a synced document runs under the parse lock and the publish retires what it re-read there; the
  skip path writes the file row from the re-read row; `GuardDocumentsByID` orders by document id (the review's
  SQLite-order caveat). Pinned by interleaving tests and mutation-checked; the fix round is not re-reviewed.
- Open: lab acceptance with a `fork_sidecar.admit` block (worker start-up inside the api next to the query pool,
  `canonical-admit: ready`, a refused and an admitted re-parse) not run: the lab config has no such block and no
  container was restarted. The running lab API (started 2026-10-08 02:21 UTC) predates the slice; the bind-mounted
  binary was rebuilt 2026-10-09 21:22 UTC from steps 3b-4 without the fix round, so rebuild before any restart. Until
  the API runs the slice, the labdata rule stands: do not re-parse copied TCM documents. Not exercised: MySQL, NATS
  `MaxDeliver`, the real pool in a running API, `startServer`'s call of `startForkAdmission`. Recorded deviations: L32.
- Deferred list gained the connector sync of a changed source into a fork-profile dataset (below).

**Checkpoint 2026-10-09 — Gate Q1 slices d1 (fixed) and d2 part 1.** All commits local and unpushed.
- Q1-d1 route shell `3a8b7d361` reviewed (`review_q1d1.md`, SHIP WITH FIXES: 1 High — vision configs the lab cannot
  serve were swallowed into text-only answers — and 10 Low); fixed in `fe228c526`; the fix review
  (`review_q1d1_fix.md`, SHIP WITH FIXES, 5 Low + record fixes) fixed in `f90486e58`: request form decoding is now a
  port of werkzeug's `MultipartDecoder`/`parse_options_header` and urllib's `unquote`, pinned by goldens from the
  production venv's Quart 0.20.0 / werkzeug 3.1.8 on CPython 3.13.11 (`vision_sidecar/harness/gen_form_goldens.py`,
  sidecar test `test_form_goldens`). `DBStore` is pinned on MySQL by an `integration` test replaying all 237 goldens
  on a throwaway server under the lab's and production's collations.
- Lab environment finding for the operator: production's `rag_flow` uses `utf8mb4_0900_ai_ci` (NO PAD), the lab's
  `ragflow_go` `utf8mb4_unicode_ci` (PAD SPACE): ids with trailing spaces match in the lab only. The shell refuses
  any id the database matched under its collation (`dataset_id_spelling`); aligning the lab collation is open.
- Q1-d2 part 1 `2a7f12873`: `internal/forkquery/worker` (the query worker pool: start frame, start-up budget,
  per-request deadline killing the process group, crash/protocol/RSS replacement, bounded queue, stop), gateway
  scroll-chain run generations and deadline-bounded object/existence reads (review_q1c_fix carry items), route
  `PoolWorker`, `model_endpoint` refusal, `worker_busy`. Review `review_q1d2.md` (SHIP WITH FIXES: 1 High — the
  stderr reader could spin after a worker exit — 3 Medium, 6 Low) fixed in `24f7e70af` (reaper with `waitid`
  WNOWAIT, answer/watchdog settled by one CAS, frame checks, `urlsplit`-exact endpoints); fix review pending.
- Q1-d3 plan `q1d3_plan.md` reviewed (`review_q1d3_plan.md`, SHIP WITH FIXES, 14 findings: upstream's JWT check
  expires tokens after 24 h where the fork's does not; the API server's 180 s write timeout; authenticate before
  reading the body; ...). Plan v2 `q1d3_plan_v2.md` under review. Finding for the record: on the lab's Qdrant engine
  every upstream ranked retrieval is already refused (L17) and all 24 lab datasets carry the fork profile, so d3 makes
  that refusal loud and named wherever a caller would swallow it.
- Operator decisions 2026-10-09: (1) query-time encodes on production's shared Jina runtime are approved (plan v2
  A11: outside the vision lease, the egress forwarder runs while the fork route is served). (2) "For testing, the
  psychology and the 56 parsed tcm documents plus music can be copied over to lab, not more for now": plan
  `audits/go_query_seam_20261008/lab_test_data_import_plan.md` (parsed documents only, no knowledge-graph points,
  production ids kept, production read-only), review pending.
- Deferred list gained https model endpoints at query time.

**Checkpoint 2026-10-09 (later) — Gate Q1 slice Q1-d3 implemented (uncommitted, review pending).** Plans
`q1d3_plan.md` → `_v4.md`; report `audits/go_query_seam_20261008/q1d3_implementation_report.md`; invariant L30 and
the L14 amendment in the rebase prompt. The API mode serves the fork's `POST /api/v1/retrieval` when
`fork_sidecar.query.workers > 0` (`cmd/fork_retrieval.go`: registry, loopback gateway, worker pool, route shell, the
fork's `login_required` with itsdangerous-exact JWT decoding pinned by lab-runtime goldens); every upstream retrieval
entry refuses fork-profile datasets by name before any model call; fork-profile chats are refused by name per route.
The Q1-vg slice is in the route goldens (VG1/VG0 through the worker; VG2 a `lab_fix` deviation: the lab drops the
cross-document neighbour, F-Q-16) and the delegation carries `VisualGraph`, which gates S24/S25.
- **Gate amendment (plan v2 scope, "agent tool" under "refused by name").** Measured in code and tests: the canvas
  Retrieval component returns the refusal as its error, so the run ends with a terminal `error` event that carries
  the text (`TestCanvasRunCarriesTheForkRefusal`); an Agent component whose `Retrieval`/`hybrid_search`/
  `vector_search`/`bm25_search` tool is refused fails with a ReAct node error, which the component does not turn into
  `_ERROR`, so its run ends the same way (`TestAgentHybridSearchCarriesTheForkRefusal`); `dataset_navigation_by_tree`
  answers the refusal as its error instead of "not found" (lab change). The review round 3 premise that the run
  continues after an `_ERROR` holds only for tool-backed components (`tool_component.go`), none of which retrieve
  from datasets. So no agent path continues after the refusal: the gate's "every refusal surfacing as an error"
  holds for agents; the amendment is that the surfacing is the run's terminal error event (agentbots: code 500 with
  the text), not a code-102 envelope.

**Checkpoint 2026-10-09 (late) — Gate SV slice SV-b committed (`0c32b2550`, review `review_sv_b.md`: SHIP WITH
FIXES, both findings in this entry).** P1 `d0cfeec38`
(inv-171) re-vendored under the L1 exception: 11 files (9 code, 2 tests) from committed blobs by the vendor tool's
update action; manifest `source_head` `d0cfeec38`; both goldens' headers regenerated (bodies byte-equal); the vendored
inv-171 tests run in the lab runtime (`vision_sidecar/test_vendored_inv171.py`). Runtime no-op until SV-c sets the
text sparse config. Provenance pins under `internal/ingestion/` left for their owner. Report:
`audits/go_sparse_revendor_20261008/sv_b_report.md`. Open action: recreate the lab ingestor before the next
fork-profile parse. It caches the manifest provenance once per process (`fork_document.go:43-50,62-74,114`) and
`ValidateResult` refuses any other (`visioncanonical/validate.go:178`); the running container predates `0c32b2550`.

**Operator decisions 2026-10-08 (evening).** "yes to all … but ssh you do not need to block":
- Gate F: write v2.2 with the round-3 fixes and review once more.
- Q3: lab egress to production's `jina-reranker-m0` (shared GPU) approved; the grounding VLM and the chat model may be
  used for query-time tests (still never to build ingestion products for tests).
- Q2: add rf-chat's `/api/v1/chats/<id>/completions` route.
- Query worker memory (~1.5–1.8 GiB per worker) accepted.
- F-SET-1: fixed in the lab (keep the stored keys on a chunk-method-only document PATCH), reported to production.
- Re-vendor production commit `d0cfeec38` (inv-171: every refactored-executor writer attaches the text sparse
  vector; production's fix of F-Q-3) under L1's per-commit rule.
- Host sshd reachable from the lab bridges (T-c-3): leave as is.

**Checkpoint 2026-10-08 (late) — query seam, access fixes, fork settings.** All commits local and unpushed.
- Dataset and tenant access (L29): `KnowledgebaseDAO.Accessible`, the dataset lookups, the dataset update lock,
  connector access and sync-log list, chat-channel access, agent list/filters/tags and the model reach checks now use
  the fork's joined-tenant rule (`UserTenantDAO.IsJoinedTenant` / `GetJoinedTenantIDsByUserID`: role `normal`, valid
  membership, valid tenant). Upstream let invited-but-not-accepted users and members of disabled tenants through, and
  the lookups exposed private datasets (eb8371ff0, d8e438884, ec16e9571; reviews `audits/go_query_seam_20261008/
  review_access_fix.md`, `review_access_followup.md`).
- Admission: `llm_extras` uses the fork's exact gates (214e36c71, 7beb8ed95); the UI's default empty metadata schema
  is admitted.
- Gate Q1 (retrieval through a sidecar query worker): plan v2 + v2.1 + v2.2 reviewed (SHIP WITH FIXES); research
  `query_seam_map.md`, measurements, `q1a/inventory.md` (29 branches, 32 fault injections). Slice Q1-a2 committed
  (fde1b9267: 143 fork-route goldens, scroll continuation shape; review `review_q1a2.md`, fixes in progress). Slice
  Q1-b (sidecar `query` worker) in progress.
- Gate F (fork settings through the Go API): plans v1, v2, v2.1 each DO NOT SHIP (25 → 14 → 2 blocking findings);
  paused for an operator decision (v2.2 with the listed fixes, or defer). Research `audits/go_fork_settings_20261008/`.
- Docling multi-language: research `audits/go_ocr_multilang_20261008/ocr_multilang_map.md` (OCR runs as fork code;
  settings path, override reset and the OCR_REVIEW_REQUIRED signal missing in Go) — depends on Gate F.
- Fork defects recorded today: F-R-1..3, F-Q-3 (refactored executor drops text sparse vectors; production fix under
  way), F-Q-4, F-Q-8..12, F-OCR-1, F-SET-8 (security: unvalidated top-level `ext` writes dataset columns), F-SET-9, -10.

**Deferred refusals (operator, 2026-10-08: the goal stays 100% of the fork's features; every refusal is
temporary and is dealt with later).** Each entry is refused by name today and needs its own gate:
- RAPTOR (Gate R paused; `audits/go_raptor_20261008/gate_r_decision.md`).
- Structure compile (`audits/go_structure_compile_20261008/gate_s_decision.md`).
- Artifact enrichment (group points), visual graph, figure description, LLM extras, parent chunks
  (plan-mode refusals, `vision_sidecar/canonical_plan.py`).
- Parser/layout pairs other than `naive`/`general` with DeepDOC/Docling on a PDF or `naive`/`general` on an EPUB
  (`parser:*`): the other naive branches (docx, markdown, csv/xlsx, text, html, json, `.doc`) and VISUAL (`picture`)
  documents, each its own slice (EPUB admitted 2026-10-30, text and region-only vision under
  `vision_adaptive_scope`: `audits/vision_critical_path_20261018/nonpdf_ingestion/`).
- EPUB image budget (lab gap): the fork's EPUB parser drops images past its per-item, stacking and size limits and
  continues; the lab fails the EPUB's only range when its surviving images exceed `MAX_OBJECTS` 2,048 or
  `MAX_OBJECT_BYTES` 32 MiB (`object_limit`), or the result `MAX_OUTPUT` 64 MiB (`output_limit`).
- Vision: legacy or reference-only models, other sparse modes
  and models (refused at run time and, since Gate F-f, on the settings update too:
  `fork_vision_settings_unsupported`); vision settings changes on an existing collection that cannot follow
  them (Gate F-f serves the rest): a collection without recorded settings
  (`fork_vision_settings_unrecorded`) or one holding another model's vectors while the dataset has chunks
  (`fork_vision_settings_model`); chunk edits on vision documents.
- Dataset-scope structures and the fork's dataset-level task types (`run_index` graph/raptor/mindmap).
- Upstream agents (canvases) over fork-profile datasets: a canvas run whose Retrieval component or Agent retrieval
  tool reads a fork-profile dataset ends with the named refusal (Gate Q1, L30) instead of running; the fork's agents
  are their own gate (production 2026-10-09: 6 canvases, 3 with retrieval; lab: none). Search apps (Ask, search
  completions, mindmaps) over fork datasets answer the refusal by name likewise (production: none).
- Model endpoints over https at query time: the Q1 shell refuses a non-`http` `api_base` (`model_config` for embedding
  and rerank, `vision_model` for the vision model) because the query worker reaches only `http` endpoints of its allow
  list. Production's cloud endpoints are https, so this blocks every dataset with a cloud embedding model. Restoration
  gate: TLS endpoints in the worker's allow list (or the L14 egress forwarder) and the QUERY.md `api_base` rule
  (review `audits/go_query_seam_20261008/review_q1d1.md`, question 4).
- Connector sync of a changed source into a fork-profile dataset: refused in syncer mode (`ErrAdmissionNotConfigured`)
  until a syncer service with the sidecar mounts and an admit pool exists (L32); the lab has no connectors.

**Structure compile (2026-10-08): refused for now by operator decision.** Record:
`audits/go_structure_compile_20261008/` (`structure_compile_map.md`, `gate_s_decision.md`). Production never
ran it (0 compiled points, 0 compile tasks; one KB with an empty group list). A port needs search, KNN,
update and filter deletes through the gateway; upstream Go's compiler does not produce the fork's rows.
Temporary, on the deferred list. Next: the retrieval/query seam (research running).

**Gate R — RAPTOR (2026-10-08): refused by operator decision.** All commits local and unpushed.
Record: `audits/go_raptor_20261008/` (`gate_r_decision.md`).
- Research: production never ran RAPTOR (0 tasks, 0 points); the fork's clustering is not
  reproducible (measured, F-R-1: unseeded UMAP; F-R-2: completion-order layers; seeding UMAP makes it
  identical); F-R-3 (1024-leaf cap incl. TOC and disabled rows). Clustering runs under the sidecar
  isolation with no new allowance (preflight).
- Plans v1–v3 each DO NOT SHIP (25, 19, 16 findings); the gaps sat in the task, lease, fencing and
  recovery machinery needed to fit the fork's dataset-level task into the gateway model. Operator chose
  to keep RAPTOR refused (`do_raptor` refused by name in plan mode, no `/index` route) and continue.
- Temporary (deferred list above); routes back: production fixes F-R-1/F-R-2 and a re-vendor, or a
  mirror-the-fork variant; start from v3 plus round 3's findings.

**Gate T — TOC (2026-10-07 to 10-08).** All commits local and unpushed. Record:
`audits/go_toc_20261007/`.
- Plan: v1, v2 DO NOT SHIP; v3 → v3.3 after four review rounds (`gate_t_plan_v3.md`,
  `review_gate_t_plan_v1.md`). Operator: close both parity gaps now (LLM cache, invariant 170); the
  cloud chat model is wired but never used to build test products (later allowed for grounding and
  chat tests).
- Operator exception to L1 and the project CLAUDE.md "never re-copy": P1 commit `2d3c63ea4`
  (invariant 170, the only commit after the vendored head) re-vendored from committed blobs, 14
  files, by the vendor tool's verified update action (dd947e1c7); later fork commits need a new
  decision. Regression: text self-consistency unchanged, Gate V smoke EQUAL.
- Code: chat model config + scoped LLM cache route (7f1e596a0, 5b6eca5e1): Go resolves the tenant
  chat model like the fork, stub by default, cloud only with a mounted key; Kvrocks cache with the
  fork's key, written only after the attempt's own miss. TOC step in index mode + gateway admission
  (d8bcaba19, f4381439b, 2699a4d7d): the fork's `_build_toc` on the mutated chunks; one TOC point
  per range, equal to one of the attempt's own canonical rows (digest set); +1 chunk / 0 tokens.
  Defect fixes from acceptance (9b6911c63, 2ccbc2761): name-addressed hosts through the audit
  hook (bytes host), the fork receives its own parser id (`general` → `naive`), datagram and legacy
  lookup events ruled. Invariant L28; fork defects F-T-1 (toggle re-enables TOC), F-T-2 (vision
  provenance race), F-T-3 (error answers cached 24 h).
- Acceptance (local chat stub, scripted answers, strict misses; 7accb5695, a51b43ab5): oracle
  replays EQUAL — O1 whole document (45 text points incl. TOC), two ranges (two TOC points),
  TOC+vision; re-run by name with a Go-API `general` document EQUAL; equal request-hash multisets,
  zero misses, cache errors 0. Live failure matrix as the fork (partial TOC on one failed batch; no
  TOC on all-failed batches or a levels error); rerun within the TTL makes zero stub calls; toggle
  0 → 0 → 1; delete clean; the 7 MySQL purge tests pass.
- Lab state: chat model `lab-chat-stub@chat-stub@OpenAI-API-Compatible` (tenant `llm_id`), stub
  container `ragflow-go-chat-stub-chat-stub-1`, `fork_sidecar.chat_model: stub`,
  `chat_stub_url: http://chat-stub:18090/v1`; datasets gv-toc-* hold the acceptance runs; the cloud
  forwarder (profile `cloud-chat`) is defined and not started.
- Open for the operator: the host sshd is reachable from the lab bridge gateways (pre-existing,
  host firewall).

**Gate V — vision points (2026-10-07).** All commits local and unpushed. Record:
`audits/go_vision_points_20261007/`.
- Plan: v1 and v2 DO NOT SHIP, v3 SHIP WITH FIXES, v3.1 folds the round-3 fixes
  (`gate_v_plan_v3.md`, `review_gate_v_plan_v1.md`). Operator: the lab shares production's Jina
  runtime, one vision range at a time (lab-wide `fork_vision_runtime` lease).
- Code: slice 1 unit-id port (8022dd3b7), slice 2 gateway vision routes (07b0606da), slice 3
  sidecar index mode runs the fork's vision step (4aad78081), spawn inventory fix (a1c224286),
  slice 4 run path, lease, purge, toggle (9c9aa99f5); diff review fixes (0632cb6eb, 8c803ef79);
  source contract fix with a Go/Python golden request (b261b0749); D-1 named refusals and early
  settings check (e8d32aa73 + review fixes). Invariants L25–L27; fork defects F-V-1, F-V-2.
- SPLADE weights copied read-only from production (refs/main `2db06b86`, sha256-identical).
  Calibration: identical page images give bitwise-identical Jina vectors (also inside a batch);
  SPLADE on CPU is bitwise reproducible across processes.
- Acceptance 2: s1, O1 and O2 Docling text self-consistency holds on the Gate V binary.
- Acceptance 3 (lab replay vs the unadapted fork on throwaway stores, exact): EQUAL on Conquest
  pp. 97–108 Docling (22 text, 36 vision, 43 objects, 174 vectors) and DeepDOC (15, 27, 28, 126),
  pp. 97–100 with `vision_global` (6, 10, 13, 58) and Jung pp. 154–158 with formula and caption
  structural units (9, 18, 21, 81). The gateway refused nothing.
- Acceptance 4 (drift witness vs production O2, `b086aeef2`): page JPEGs byte-equal, page vectors
  bit-exact; SPLADE CUDA vs CPU ruled out as a cause; region/text differences attributed to layout
  variance (F-D6-2), production's figure descriptions, and later fork fields; three items
  UNRESOLVED.
- Acceptance 5 (lifecycle, live): ingest, rerun, single/batch toggle, delete, cancel mid-vision,
  dataset delete PASS; forced failures and the settings refusal reach the right end state. D-1
  (refusals reported generically) fixed afterwards.
- Lab state: model row `jinaai/jina-embeddings-v4@jina-runtime` type 130; datasets gv-o2-docling,
  gv-o2-deepdoc, gv-o2-stages3, gv-jung-formula hold the acceptance-3 replays.
- Out of scope, still refused: artifact enrichment (group points), visual graph, TOC, figure
  description, LLM extras, parent chunks, RAPTOR, structure compile, non-PDF vision, adaptive
  scope, vision settings changes on existing collections, chunk edits on vision documents,
  retrieval of vision points (query-seam gate).

**Step A0+A1 is verified.** The Oct 2 sidecar ran the original `task_executor.build_chunks`,
whereas the live fork worker (default `TE_RUN_MODE` "0") runs the refactored
`ChunkService.build_chunks`, which applies the grouping config. That was a milestone defect, and it
is now corrected. On the corrected path, the retained fixture reproduces Oct 2 canonical fields and
image bytes exactly. Contract v2 adds `document_metadata`. The L9 entry-path pin passes and was
mutation-checked. DeepDOC never produces outlines in the fork, which is why Docling admission is
needed. See [the Oct 3 audit](audits/go_applier_2026-10-03.md).

**Step A1b is verified.** Docling is admitted with weights byte-identical to production's cached
revisions. A real Docling parse returns the fork's outline as the `document_metadata` delta,
through the Go caller. Process creation is allowed and recorded under container isolation
(operator decision).

**Operator goal (2026-10-03):** keep upstream Go code wherever it works and implement every fork
feature at 100%, with upstream text RAG enhanced by the fork's features. Examples are Docling
multi-language, chat streams pinned to their chat, gold-set evaluation, dataset-gap finding and
symbol maps. Placement is the sidecar side of the seam when necessary, or upstream Go when cheaper
with a documented invariant (rebase prompt L11). A complete feature inventory from the fork's
invariant ledger and code is a planned item.

**Gate A is complete at unit and isolated-runtime level.**
- D1: upstream metadata merge and split follow the fork exactly (rebase invariant L7).
- D2: the fork's lock and lease policy covers every metadata writer, proven against the real lab
  Kvrocks (L6).
- A2: fork rows join upstream at `chunkIndexWriter` (L4).
- The outline flows through upstream's finalizer (L5).

The real Docling result passes the whole chain. See
[the Oct 3 audit](audits/go_applier_2026-10-03.md).

**Fork index path through the Go gateway, verified in the isolated lab (2026-10-03).**
- The fork's own embedding and Qdrant index path runs in the sidecar.
- Go validates and executes every mutation (rebase invariants L13–L15).
- Embeddings come from production's Jina runtime, reached through a single-destination raw TCP
  forwarder.
- Points are persisted in `qdrant-go` and read back exact to float32, with fork-equivalent
  text-lexical state and compensation.
- It is not yet a registered Qdrant `DocEngine`, and the object store is not wired.

Next:
- Gate D: dispatch and lifecycle, accounting, generation fencing and reruns.
- `DocEngine` registration and object-store wiring.
- Vision points and TOC.
- Retrieval and the query/stream seam.
- The fork feature parity inventory rows (L11; draft in `fork_parity_inventory.md`).

Structural metadata keys are already hidden from retrieved chunks (L12).

All earlier product gates remain. Production was untouched.

## Latest checkpoint — approved Python canonical boundary, October 2

The user approved copied Python canonical computation with Go coordination and sole durable writes. Sol6.1 implemented the bounded parser adapter and stdlib Go transport; the main agent and independent Astra reviews closed its initial offline and real-fixture checks. The actual Go caller → Python entrypoint → unchanged fork parser passed in41.61s with no test bootstrap or diagnostic observer. Original canonical fields/IDs/geometry/source blocks and actual JPEG object bytes match the recorded fork fixture; natural creation timestamps are preserved. Final checks:35 Python/vendor tests, Go race tests, vet and Pyright. See [the current audit, failures and retained artifacts](audits/go_canonical_transport_2026-10-02.md) and [canonical contract](../../vision_sidecar/CANONICAL.md).

This supersedes older pending-decision wording below, not the unclosed product gates. Production and `qdrant-go` were untouched; no API/UI or upload service was started. The next gate is a durable Go applier with persistence/readback and generation/lifecycle tests, including explicit metadata/outline intents. Full vision/model/fusion/citation, settings/frontend/rf-chat and authorization parity remain required. The rc1 root/frontend/dependency locks and the copied fork algorithms remain unchanged. Earlier dated sections are historical evidence.

Status at 2026-10-01, following independent advisor verification. The production Python fork at `/home/jo/rf/ragflow_p1` remains authoritative. The main agent recreated only the verified-empty `qdrant-go` lab container on September 30; October 1 work was offline connector corrections and read-only runtime checks. No corpus was written, no Go application or NATS/MySQL runtime was started, and no cold-backup, Phase 1 baseline, or product-parity gate passed.

## Completed groundwork

- [x] Read the complete source plan at `/home/jo/rf/ragflow_p1/docs/develop/go_qdrant_vision_implementation_plan.md`. The source plan was not edited.
- [x] Captured a read-only source filesystem baseline in `tools/gomigration/source_baseline.json` with `GOCACHE=/tmp/gomigration-go-cache GOPROXY=off go run ./tools/gomigration baseline --source /home/jo/rf/ragflow_p1 --output tools/gomigration/source_baseline.json`. Observed HEAD `4f83817cc83191873496d149ab743ba813b588b2`, tree `d2967c6774d4e85f84824716868e45e6c36233e9`, 9 modified tracked paths, and 159 untracked paths. The manifest includes SHA-256 values for dependency locks and the `web/dist` tree; it includes no file contents. Docker metadata was omitted. The main agent compared its `head`, `head_tree`, `tracked_dirty`, `untracked`, and `artifacts` fields with `/tmp/ragflow-go-source-post.json`; all were exactly equal after lab recreation.
- [x] Prepared `docker/compose.go-lab.yml` with project `ragflow-go-lab`, container `qdrant-go`, internal network `ragflow-go-lab_qdrant-go-private`, the original pinned digest, 4 GiB memory/swap, 2 CPUs, 256 processes, and bounded logs. Storage is now an explicit bind from `/home/jo/rf/qdrant_go_data` to `/qdrant/storage`, with `create_host_path: false`. The config bind from `/home/jo/rf/config_go/qdrant-go.yaml` remains read-only. The old named volume `ragflow-go-lab_qdrant-go-data` is omitted from the new Compose file and must be retained for rollback; no volume deletion is authorized. No ES or production service is present.
- [x] Added `/dev/sda` block I/O limits of `20mb` read and `10mb` write. `docker compose -f docker/compose.go-lab.yml config --format json` normalized these to 20,971,520 and 10,485,760 bytes/s. Inside the recreated lab, `/sys/fs/cgroup/io.max` reported `8:0 rbps=20971520 wbps=10485760 riops=max wiops=max`, confirming the kernel limits were installed. This SATA disk is slower than the root SSD; latency or throughput parity is not established.
- [x] `GOCACHE=/tmp/gomigration-go-cache GOPROXY=off go test ./tools/gomigration` passed. The effective Compose JSON validator rejects unknown fields at every supported level, including injected `driver_opts`, `configs`, `security_opt`, and `deploy`; negative tests also cover paths, ports, networks, target identity, limits, root/data reserves, symlink target, and stale runtime mounts.
- [x] `GOCACHE=/tmp/gomigration-go-cache GOPROXY=off go run ./tools/gomigration preflight --stage config --compose-json /tmp/compose-go-lab-effective.json` returned `CONFIG PASS`. This checks only the planned Compose model. The tool has separate `planned` and `runtime` stages, and only the latter checks the recreated container's actual mounts, network, ports, and limits.
- [x] CodeGraph initialization (`codegraph init -y`) completed for `ragflow_go`. The main agent compared fork `QdrantConnection`, `retrieve_vision_vectors`, and `delete_payload_fields` with Go `DocEngine` and `InitDocEngine`. Fork enrichment touches text and vision; untyped method-value literal search is needed in addition to graph edges. Go has 31 interface methods and no Qdrant engine registration/config branch. The source ownership map is `spikes/visioncontract/OWNERSHIP.md`; the spike acceptance decision remains open.
- [x] The main agent created `/mnt/backup/ragflow-go-lab/qdrant` (`jo:jo`, mode 750) and `/home/jo/rf/qdrant_go_data` pointing exactly there after checking both were absent. Existing backups were untouched. On the host, `preflight --stage planned --compose-json /tmp/compose-go-lab-effective.json` passed and reported the old container pending reconfiguration, as expected.
- [x] After review, the main agent ran `docker compose -f /home/jo/rf/ragflow_go/docker/compose.go-lab.yml -p ragflow-go-lab up -d --no-deps --pull never qdrant-go`, recreating only the verified-empty lab container. Host `preflight --stage runtime` against the same effective JSON passed. Inside `qdrant-go`, HTTP `GET /collections` returned 200 with `collections: []`. The old named volume remains at `/var/lib/docker/volumes/ragflow-go-lab_qdrant-go-data/_data`; it was neither deleted nor migrated.
- [x] The lab network was `internal=true` with only `qdrant-go` attached (new container ID begins `1aa8ccf6b553`). Bounded TCP probes from the lab to production Qdrant at `172.18.0.11:6333` and bridge gateways `172.18.0.1:6333` and `172.20.0.1:6333` were blocked. These selected probes are not exhaustive isolation proof; repeat negative reachability checks after every topology change. The main agent compared container IDs, image IDs, and `StartedAt` before/after for `qdrant`, `ragflow_test`, `rf-mysql-1`, `rf-minio-1`, `rf-redis-1`, and `rf-chat-gui`; all were unchanged. Production `http://127.0.0.1:6333/healthz` passed.

## Open gates and next commands

- [x] **Empty-lab storage and runtime checks.** The user-approved child directory is on separate `/dev/sda2` XFS storage, mounted read/write with no quota and roughly 1.2 TiB free; root had roughly 65 GiB free. The host planned and runtime preflights passed with the exact symlink, separate devices, at least 100 GiB data reserve and 30 GiB root reserve, no-write access check, actual bind source, private network, no published ports, pinned digest, and resource/log/I/O limits. The earlier sandbox-only access failure did not describe host writability. The empty Qdrant collection check passed. These checks authorize no corpus write by themselves.
- [ ] **Safety under load — PENDING.** Shared backup-disk capacity is not a quota. Before ingest, import, snapshot, or benchmark, define a bounded trial and monitor root/data free space, CPU, memory, swap, disk I/O, and production latency. The selected network probes must be repeated after any Go, Python, or model-service network attachment. Keep the old named volume for rollback.
- [ ] **Phase 1 behavior contract and backups — PENDING.** Independently capture running Python image, mounted configuration hashes, actual Qdrant and MySQL schema, rf-chat version, cold restorable backups, representative text/vision/UI/chat fixtures, two-user authorization, and restart behavior. The filesystem manifest above is only a starting inventory. Do not treat it as a backup or clean-room parity run.
- [ ] **Phase 2 feasibility spikes — OFFLINE REVIEW COMPLETE; ACCEPTANCE PENDING.** The vision spike's 11 offline tests passed (9 prototype, 2 schema). Pyright reported zero errors and one JSON-schema source-resolution warning. The standalone connector's 28 top-level tests (plus table subtests) passed with `go test -race -count=1 ./...`; `go vet ./...` passed. The advisor independently reran these checks. Use `internal/engine/qdrant/COVERAGE.md` for implemented versus missing operations. Require live isolated conformance, a recorded canonical-chunk and query/stream trial, and an explicit proceed/stop decision before Phase 3 engine work. No spike is accepted for product use yet.
- [ ] **Phases 3–5 — PENDING.** The user now requires connector vision operations in the initial Go Qdrant milestone, overriding the source plan's text-only first-milestone boundary. The first engine gate must therefore cover the connector's vision collection creation, multivectors, quantization, payload and mutation semantics, and required read/query operations alongside text. No current result establishes Go text, vision, identity, citation, or UI parity.
- [ ] **Phase 6 full fork parity — PENDING.** Complete the route, setting, permission, worker, artifact, citation, and rf-chat ledger with executable fixtures and observed results.
- [x] **Phase 7 identity/history conversion — DROPPED (operator, 2026-11-07: "We do not need to migrate the data from prod").** The Go stack replaces production without converting production's identities, conversations or application state. Phase 8 therefore covers a fresh deployment, not a data migration.
- [ ] **Phase 8 rehearsal/cutover — PENDING.** Newer-tag rehearsal, isolated canary, restore drill, rollback decision, and explicit production approval remain open.

## Verification limitation

`bash build.sh --test ./tools/gomigration` stopped before Go tests because the offline BPE table and `office_oxide` native library are absent in this worktree. An independent `go test -count=1` for `tools/gomigration` passed. This does not clear the repository-wide native build gate. The Qdrant-only container was recreated; no Go application, NATS, or MySQL runtime was started. Cold backup, recorded pipeline fixtures, real Go/Python seam, and product parity remain pending.

## Advisor review checkpoint

On October 1, GPT-6 Sol implemented the advisor's corrections for independent query prefetch budgets, the Python global default of 512, separate dense prefetch similarity, empty sparse-array serialization, and blank query scopes. An independent fake-transport regression then reproduced a partial-write defect: a malformed second vector update failed with `json: unsupported value: NaN` after one write. Sol added whole-batch shape/finiteness checks and request serialization before any HTTP call; the independent regression now passes. `vector_batch_test.go` covers 16 invalid second-patch cases and valid text/vision batches. These checks do not make multi-request writes transactional: configured dimensions still require server validation, and transport/server failures can leave earlier writes applied. A durable coordinator/fence and post-write reconciliation remain required.

The advisor also reran `tools/gomigration` tests and vet, all 11 vision tests, and the host runtime preflight; all passed. A fresh `/tmp/ragflow-go-source-final.json` exactly matched the original baseline's `head`, `head_tree`, `tracked_dirty`, `untracked`, and `artifacts`. Production container IDs/start times remained unchanged. CodeGraph reported an up-to-date `ragflow_go` index. The Go naming skill guided names; no upstream runtime file was modified.

This is an offline contract scaffold plus an empty Qdrant lab, with zero upstream runtime files modified at this checkpoint. Do not start the full native Go application or vision extraction until connector conformance and the canonical-chunk ownership contract pass their explicit gates. Phase 2 has no proceed decision yet.

## October 1 continuation — live connector gate

- [x] Committed reviewed groundwork locally as `c1dba7ff4`; no push.
- [x] Activated the user-initialized Serena Go LSP and traced the actual ingestion insertion boundary.
- [x] Live isolated VisionStore conformance passed after a verified floating-token wire correction. The first two failed runs and the passing third run are retained in [the audit](audits/go_migration_2026-10-01.md). Production container identities/start times remained unchanged, production Qdrant health passed, and the lab collection list returned to empty.
- [x] Drafted [the seam RFC](rfc_go_vision_seam.md), retaining Python evidence/fusion/citation authority and an explicit fail-closed ownership decision.
- [x] Native C++ and Go server/CLI builds passed separately in the pinned offline builder. Server mode and CLI help paths executed without starting services. This is binary viability, not application startup.
- [x] The real Go text/PDF pre-backend recorder and two surrounding ingestion regressions passed in run e. PDF used actual native OCR/DLA. One proposed text row with geometry was captured; optional image/provenance/source-block fields were absent. These are not persisted/readback rows or a parity result.
- [ ] Paired Python parser/sidecar evidence, representative canonical-artifact comparison, persisted readback and query/stream trials remain pending. The original universal image/provenance assertion was invalid; Python computes PDF provenance and image inputs are conditional. The RFC records this correction without moving canonical-parser ownership.
- [x] Actual fork sidecar computation on the captured Go row completed in isolated trials d/e/f, with a real rendered page and image/point intents, deterministic 8-dimensional embedding stubs and no backend writes. Paired fork parsing remains partial: after two harness-interface corrections it reaches a tenant-model SQL lookup that the isolation guard correctly rejects. This needs an explicit isolated lookup fixture, not production DB access or weaker guards.
- [ ] Full DocEngine registration, Go application dependencies, real Go/Python ownership/query trial and product parity remain pending. No full working stack is claimed.

The user selected `gpt-6.1-sol` for implementation from this point forward. Availability was verified in the local model catalog and by successful worker invocations; the main agent remains advisor/reviewer. Local checkpoint `9a120a4` records the pinned builder and audited resource setup. No production restart or push was performed.

## Selected TCM model staging

- [x] The user selected the Qwen3-VL TCM profile. Sol 6.1 staged its exact local Jina encoder/reranker and Qwen chat/grounding selections, with credential references only, in `docker/config_go/tcm-models.staged.json`; the advisor exposed it through `config_go/tcm-models.staged.json`.
- [x] Preserved the captured model bindings, full `llm_setting` and selected retrieval controls. Independent JSON assertions passed, including empty vision-reranker override, blend 0.7, exact fusion weights, scoped provenance and no credential values.
- [x] On subsequent explicit user authorization, Sol 6.1 prepared a fixed-scope credential-copy helper; advisor review, execution and independent source comparison copied all three stored credential strings into private `config_go/secrets/tcm-model-credentials.json` (owner `jo:jo`, file `0600`, directory `0700`). No credential values enter Git or tool output. See the [audit checkpoint](audits/go_models_2026-10-01.md#authorized-private-credential-copy).
- [ ] Live enrollment and credential injection remain pending. The private JSON copy is not application activation. rc1's HF driver does not implement the dedicated local Jina runtime protocol. Existing Jina services are reused, not duplicated. The Go app, isolated SQL/NATS/Kvrocks and upload path are not live.

See [activation notes](tcm_model_staging.md) and [model audit](audits/go_models_2026-10-01.md). Staged model configuration is not a working-stack milestone.

## October 2 — copied vision on SSD and isolated infrastructure preparation

- [x] Explicit user requirement recorded in AGENTS/RFC: keep a versioned Python vision subtree in this worktree, with no runtime source/venv/resource mounts from production.
- [x] Sol 6.1 copied 1,231 source/support/test files with byte-verifiable provenance from current fork `3ce39fb67`. Source and separately provisioned dependencies/resources are on SSD under `vision_sidecar/` and ignored `.runtime/vision/`.
- [x] Actual copied-sidecar and fork-parser trials both completed under network/SQL guards, with in-memory mutations and stub embeddings. Identical page pixels do not establish canonical parity: whitespace, geometry, chunk ID and incoming image differ. Matched effective settings and structural ownership remain open.
- [x] Four-service isolated infrastructure Compose, native config templates, exact image pins, fresh private credentials and strict tested preflight prepared. No app service is exposed or enabled.
- [ ] Host preflight stopped on root-owned world-writable `/mnt/backup` (0777). Await the user's choice of sticky-bit protection or alternate new-infrastructure placement; do not weaken the check or change the shared mount silently.
- [ ] Next product gate: matched-settings parser/chunk/row source attribution, structural-child/GROUP evidence, persistence/readback and query/reference stream. No broad engine integration or parser ownership change while unresolved.

See [dated evidence and failures](audits/go_lab_2026-10-02.md), [vendoring scope](vision_vendor_2026-10-02.md) and [infrastructure runbook](go_lab_infrastructure_2026-10-02.md). The full stack and uploads remain unavailable.
# October 2 follow-up: infrastructure startup and canonical attribution

The user accepted the existing shared-backup-mount risk. An explicit narrow preflight flag was reviewed/tested; permissions remain unchanged. The four fresh isolated dependencies started, authenticated/service roundtrip probes passed, and the inherited Kvrocks port6666 healthcheck was replaced by an authenticated6379 check. Production services and qdrant-go were not recreated. The Go app remains absent and uploads unavailable.

The actual fork parser diagnostic trial completed, proving source-owned identity/newline/source-block differences. It does not establish canonical parity. A fresh Go stage capture and the newly requested lockfile/pin audit continue; changing canonical computation ownership remains an explicit decision. All vision features and settings/UI/rf-chat wiring remain mandatory. See [startup and attribution audit](audits/go_lab_2026-10-02_startup.md).
