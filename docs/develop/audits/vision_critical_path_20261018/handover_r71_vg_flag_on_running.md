# Handover R71: the TCM VG build is running with the flag on; P5 run 2 and two fixes are ready behind it (written 2026-11-06)

Supersedes R70. R67's "Hard facts" and "Recorded gaps" still apply.

## Lab state (2026-11-06, about 18:00 UTC)
- **Flag:** `ingestor.visual_graph_sweep: true` has been live since 17:01 UTC.
  - Config `/home/jo/rf/config_go/service_conf.go-lab.yaml`.
  - Backup `ragflow-go-lab/backups/service_conf.go-lab.yaml.20261106_pre_vgflag`.
- **TCM build:**
  - Armed at 17:25:44 UTC (snapshot 1793985944115), owner `4fcf4672…:vg:1793985944108441277`, lease `forkvg_415b…`.
  - Expected to end around 09:30 UTC on 2026-11-07.
  - TCM's old graph (314,126 `vg1`: relation 241,866, entity 72,260) stays readable until the build's delete.
- **Monitor:**
  - Read-only, pid in `$S/monitor.pid`, where
    `S=/tmp/claude-1000/-home-jo-rf-ragflow-go/a65a56b5-e316-4d81-b4ca-23edb48eaddb/scratchpad/vgflag`.
  - It writes `artifact_enrichment/p5/vg_flag_on/monitor.tsv` every 30 s and `ingestor_capture.txt` every 30 min.
  - It stops at its bound, about 13:00 UTC on 2026-11-07.
- **Throwaway:**
  - Dataset `bf91081b99754762bc13ce6e060803f0` (tenant ingest-check) is still present: built, `success`, 274 `vg1`.
  - API tokens with `source='vgflag01'` (one for TCM's tenant, one for ingest-check; `user_id` set) are still present.
  - Both are deleted in unit 8.
- **TCM profile:** byte-identical to the pre-test profile. RC-119's side effect was reverted by SQL;
  see `vg_flag_on/units5_7_tcm.md`.

## When the build ends (flag-on plan `artifact_enrichment/p5/vg_flag_on_plan.md`, unit 7 onwards)
1. `select retry_count, progress, chunk_ids from task where doc_id='415b04a62bad11f1b4cf95d41b044d0b' and
   task_type='visual_graph'`, plus the ingestor line "fork visual-graph build ended". Not `success`: follow the plan's
   failure states.
2. §4:
   - **Hold time:** the span of `forkindex_ragflow_18ae692a25c011f0b40b0242ac140007` in `monitor.tsv`, bounded by the
     absent samples on both sides, with one lock value throughout.
   - **0 image encodes:** `docker logs -t` of `jina-hf-runtime` over the build window. The source IP is the lab egress
     172.18.0.16, and nothing else may use the Jina runtime during the window.
   - **`vg1` by family:** the Qdrant facet on `knowledge_graph_kwd`, compared with 314,126 and production's 317,399.
   - **No late write after `verify 0`:** a recorded gap.
   - **Smoke:** a TCM smoke and the log scan.
3. Unit 8:
   - Delete the throwaway dataset and verify 0 `vg1`. Delete the `vgflag01` tokens.
   - Ledger checkpoint in `go_migration_execution.md`. Commit the evidence (`.gitignore` drops `*.log`; the capture
     file is `.txt`).

## Ready behind the build
- **Go source-name fix:** branch `fix/u12-go-source-name` (`/home/jo/rf/ragflow_go-u12go`), `dbe750665` and
  `e17efc05d`.
  - What it fixes: Go's `ValidateRequest` refused `/` in `source.name`. Without the fix, the WebDAV TCM document
    `1d68adfb…` is admitted and then fails every range.
  - Review: astra SHIP (`review_u12_go_source_name.md` in that worktree), with a 200k-string differential against
    Python.
  - Tests: Go `visioncanonical` and the Python test pass; the mutation was killed.
  - Next: merge into `spike/go-qdrant-rc1` after the build (the sidecar is live-mounted), build, deploy. That is
    P5 run 2's first A0 step.
- **P5 run 2 plan:** `artifact_enrichment/p5/p5_run2_plan.md`, sol r1 folded in.
  - Admission probe evidence: `p5/probe_r2/probe.md`.
  - Operator questions: (1) sweep off during P5 with one build at the end (recommended); (2) RC-119 before P5 (not
    needed with the plan's update body).
- **RC-119 fix:** done on branch `fix/rc119-parent-child` (`/home/jo/rf/ragflow_go-rc119`, HEAD `677cd6579`).
  - History: the broad v2 hit the review cap (r2 REWORK). The operator chose the narrow v3: an echo guard plus the
    off-branch object.
  - Reviews: design sol OK WITH FIXES, diff sol SHIP WITH FIXES, both folded.
  - Tests: Go `forksettings` and `service/dataset` pass, `vendor verify` passes, the lab-image golden and
    test_vendor pass, and the mutations were killed. 3 vendored prodbug tests fail identically on HEAD
    (`KeyError 'hosts'`, from the container config).
  - Next: merge after the build together with the Go source-name fix, then build and deploy. Then the §4 data repair
    on the lab `fork_dataset_profile`: the inventory SELECT first, expecting TCM (whose `parent_child` is still
    `{true,"\n"}`). The prod repair needs the operator's OK; steps are in register RC-119. The prod session
    (`Ragflow Prod fixes`) has the root cause and the complete prod list.

## Overnight mandate (operator, 2026-11-06 ~23:00 UTC)
"Then proceed without asking anymore. I go to sleep now." Then: "Where you or the prod agent can decide instead me, go
the BP way". Both were relayed to the prod session. Where a decision would wait for the operator, take the
best-practice option and record it with its reason in this file and in the ledger. Destructive lab steps keep a
backup first.
No new sessions overnight (operator): continue in this session through context compaction. This file is the state of record.
Operator relay 2026-11-07 (via the prod session): the weekly limit has reset; Fable usage is back to 1/7 of the weekly budget per day until told otherwise.
- **Designs reviewed to the cap, with binding gaps:**
  - Lock-order + R2-4 (`p5/lock_order_r2_4_design.md`): the operator chose "bind and implement". The implementer is
    working in `/home/jo/rf/ragflow_go-lockorder` (`fix/lock-order-r2-4`).
  - Late-write (`p5/vg_late_write_design.md`): R2-1 is recorded as a residual (operator). Implementation comes after
    the lock-order merge (both touch `crud.go`), and its WAL-size gate needs the lab after the build.
- **RC-120 design v2** (`/home/jo/rf/ragflow_go-rc120`, `833ad5caf`): in its final sol review, then the lab
  implementation. The prod half is the prod session's.
- **Fence-refusal pins:** `test/fence-refusal-callers` (`114a83f68`), reviewed SHIP WITH FIXES (folded).
- **Register this session:** RC-119..RC-122.
- **Order once the TCM build ends:**
  1. §4 acceptance and unit 8.
  2. Merge `fix/u12-go-source-name`, `fix/rc119-parent-child`, `test/fence-refusal-callers` and, once reviewed,
     `fix/lock-order-r2-4` into `spike/go-qdrant-rc1`, with the ingestor stopped first (the sidecar is
     live-mounted).
  3. Build into a scratch bin with build-rc3, then the LLD and help checks; install; recreate api, ingestor and admin.
  4. Smoke and log scan.
  5. The RC-119 lab data repair on `fork_dataset_profile`.
  6. P5 run 2 (plan `p5/p5_run2_plan.md`; sweep off during P5, the recommended default).

## Then
P5 run 2 after the build, the §4 numbers and the deploy of the Go fix.
