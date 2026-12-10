# Handover 2026-12-10s (lab session): S2 done, every gate passes; next is S3

This handover supersedes 10r. Every item in 10l's "Carried (binding)" section still holds:
- the RC-579 rollback;
- the `--migrate` rule for templates;
- `wp17run.sh` for builds;
- the UNVERIFIED single-process test;
- the smoke helpers;
- the unrelated findings.

The next free register number is still **RC-638**.

- **Main checkout:** `spike/go-qdrant-rc1`. The tip is this file's commit. `.serena/project.yml` md5 is
  `26876eb1f0c84ef9a0595b7e492d5eee`.
- **`AGENTS.md`** is modified and belongs to the operator. Leave it unstaged.
- **The lab app is unchanged** (binary `68370bfe…`). Nothing was deployed or written. qdrant-go was only read,
  through the read-only transport, which refused nothing.
- **Push size:** `c7bf0d2dfc` adds about 47 MB of JSON (checkpoints; TCM's is 31.8 MB). The operator should know
  before any push.

## Done this session

- **S2 is complete.** See `audits/vision_measure_20261210/record_stage2.md`.
  - **Code:** `stage1cmp.py` gained `scan2` and `server` (`30a48c5ed2`).
  - **Review:** sol, `review_s2_stage1cmp_sol.md`, ACCEPT WITH FIXES. F1-F5 were folded in `1bc0c1ab6d`. There was no
    second round; the record states the unexercised F3 fail branches.
  - **Runs:** all three datasets at batch 70.
    - TCM: the scan took 34 min, with a 2.71 GB peak; the server phase took 5 min.
    - Every scan and server gate passes, including G3 on Psychology and TCM.
    - D128 = M2's (b) on 83/83 questions, with 0 failed calls.
  - **Known-answer checks:**
    - D128 survival equals M2's survival per question (U0);
    - D128 fidelity equals M2's `fidelity20_b_vs_c`;
    - server-set survival equals client-rank survival at every rung.
- **Register:** the prod session 37 relay is recorded (`5d996218da`): RC-575, RC-577 and RC-578 are FIXED and LIVE
  in prod, and RC-633 is live as an accepted gap. A memory notice from prod (`project_typed_task_executors.md`,
  executor-set check around restarts) needs no lab action.

## Next, in order

1. **S3: `report_stage1.md`**, using design r2's decision rule (`design_stage1.md` "Decision rule"). It needs no
   container. Read `res/s1cmp_<dataset>.jsonl` with `res/runs.jsonl`.
   - **"X beats Y"** means both of these hold, per primary measure (total survival, Fidelity@20): a higher mean,
     and improved > worse in the paired counts. E24 or G32 "helps" only if it beats R32 (`D128`) on TCM **and**
     on music.
   - **Depth equivalent** per dataset: the smallest D rung (256/512/1024/2048) that the candidate does not beat.
   - **P** is read only against `D@P`, never against `D128`.
   - **Per-scope survival** (`survival.page`, `survival.region`) is reported as E24's cost to regions. Questions
     with no (c) point in a scope are left out of that scope's split and counted.
   - **Psychology** is the control; it does not enter "helps".
   - **D1:** normalise the gap by query rows, or read it per question (S1 caveat), before any H/H0 claim.
   - **Raw means** (not a verdict) are in `record_stage2.md`. On those, E24 and P look strong on TCM and music, and
     G32 slightly below R32. S3 must apply the paired rule.
   - **Secondary measures** are in each candidate's row: `region_share_cascade20`, `region_share_stage1_20`, set
     sizes, `stage1_top20_pages` for P.
   - **Unavailable:** tokens per row of P's stage-1 points; record it so.
   - **Also do:**
     - correct M3's "sharper row-mean vector" sentence in `report.md`;
     - update the goal doc (`docs/develop/vision_rag_goal.md`, "where the lab stands");
     - add a ledger checkpoint (`docs/develop/go_migration_execution.md`);
     - send the report through a sol review (TIER regular; it is prose, so not astra).
2. **Operator item, still open:** the corner gold set (C4), and the cost of E24's region survival.
3. U7-U9 per decision B.

## Open caveats (carried)

- `page_sparse` is unknown.
- The fused `positions` two-page span is unchecked.
- TCM C3 has n=3.
- Do not re-run `server` without reason: since F2 it deletes the committed `s1cmp_<dataset>.jsonl` and
  `_server.json` at start.
