# Handover 2026-12-10v (lab session): U7 DONE; U8 next

This handover supersedes 10u. Every item in 10l's "Carried (binding)" section still holds, and so do 10t's open
caveats. The next free register number is **RC-641**.

- **Main checkout:** `spike/go-qdrant-rc1`; the tip is this file's commit.
  - Verifier records: `78a676dcf9`. Code: `a21c3efdb0` (U7).
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`.
- **`AGENTS.md`** is modified and belongs to the operator. Leave it unstaged.
- **Lab app:**
  - Binary: `ac3469b5…` (U7), in api, ingestor and admin since 21:58Z, 0 restarts.
  - Web: `current` → `dist-a21c3efdb`.
  - Rollback: `ragflow-go-lab/backups/ragflow_server.pre-u7-20261210T215815Z` (`68370bfe`), and re-point `current` to
    `dist-ffdf1d59b`.
- **Cleanup:** the worktree `/home/jo/rf/ragflow_go-u7` and its `node_modules` symlink are removed. The branch
  `lab/u7-dingtalk` is merged and kept.

## Done this session

- **U7 verifier** (sol r1, `audits/wp17_merge_plan_v110_20261207/inputs/u7/verify_u7_sol_r1.md`; `design_u7.md` §8):
  - One round, read-only. The brief counted `--syncer` as reach.
  - Result: HOLDS 20, FALSE 3, HISTORY 1, UNVERIFIABLE 2. No U7 code defect.
  - The lead re-read every FALSE row at the code. All three are pre-existing shared-code facts that the L-text
    overstated:
    - **RC-639** (C): `StartParseDocuments` clears and publishes before `IngestDocuments`' feature and `run`
      refusals.
    - **RC-640** (C): the runner's fingerprint skip precedes `Upsert`, so a rename alone is never carried.
    - **RC-638** gains the `sync_logs.error_msg` sink.
  - Doc fixes:
    - L32 now names both facts.
    - The D7 bullet says the connector was "removed from the community tree".
    - The mutation wording is per pin file: two restored tests have no targeting mutant.
- **U7 deploy and probes** (`inputs/u7/res/deploy_probes.txt`, `browser_card.py`):
  - Test-connection with an empty token answers `102` "DingTalk access_token is required" (control: `501` "not
    implemented").
  - The card shows under Business applications, after Airtable, with 0 console errors.
  - Retrieval returns 30/30/30 chunks.
  - The log scan is clean.
  - The sync path stays UNVERIFIED.
- **Ledger and PLAN:** the ledger has a top checkpoint; the PLAN U7 row reads DONE.
- **Web build note:** the vite build needs `web internal docs` in the archive. With `web` alone, it fails on
  `docs/references/http_api_reference.md?raw`.

## Next, in order

1. **U8** (Timeline compile kind, `18a0b0b4f`, 29 files), per decision B. Use the same shape as U7:
   - an enumeration and design, then a sol review;
   - a worktree, then the pins and mutants;
   - a sol diff review;
   - the verifier scoped to U8's diff, then the deploy.

   U7's verifier brief is the template. Hand over the L-text enumeration, and count `--syncer` (or any mode) as
   reach.
2. **U9** (pipeline preview) after U8.
3. **Operator items still open:** the corner gold set (C4) and the E24 write-path design.
4. **Register:** RC-639 and RC-640 are C. They have no fix unit yet; both need `--syncer`, which the lab does not run.
