# Handover 2026-12-09t (lab session): U14 in progress (verifier and U14-T done); next is U14-C, then U14-D

Supersedes 09s.

## Items still open from earlier handovers
- **Web jest:** the `node_modules` symlink is still missing in the wp17 worktree (see 09l). U14-D's L77 jest pin
  needs it, or is recorded UNVERIFIED.
- **`AGENTS.md`** in the main checkout is modified and is not ours. Leave it unstaged.
- **09o "Carried (binding)":**
  - still binding: the U13 preflight queries and the F2 option;
  - done: the RV-2 MySQL cell, in U14-T;
  - the L29 items are in U14-D (worklist items 5-7).
- **Operator item still unanswered:** U10. The choice is to merge with the amendment §11 gaps (F1, F3, F4), or to
  continue.
  - F4 is binding on the next unit that touches `connectionClass`.
  - A "continue" answer changes code, so U14-V must be re-run before U13a.

## Status
- **Next free register number: RC-617.**
- **Reviewers:** Codex sol works (v0.175.0). Neon is out until about 2026-12-12 23:00Z.
- **Lab md5 at session end:**
  - main `.serena/project.yml` 26876eb1f0c84ef9a0595b7e492d5eee;
  - wp17 d6814b433ff906ebda80e2aa1a5791a7.
  - The worktree `ragflow_go-u14t` (branch `wp17/u14-tests`, merged) has an untracked `.serena/` from a review. It
    may be removed with `git worktree remove` once nothing needs it.

## Done this session (records `3ca3989c6` in the main checkout; everything under `PLAN dir/inputs/u14/`)
- **Verifier (the lab's form of `rebase-invariant-verifier`, which exists only in ragflow_p1):** four read-only
  agents checked L1-L108 at wp17 `b3435a7e5`, base `72032afa8`.
  - **No behaviour regression.**
  - The rule text the merge made false: L7 and L41.
  - Many sections cite moved or renamed code (ANCHOR-STALE).
  - The lead checked L60 by content. The reports are `verify_{a,b,c,d}_*.md`.
- **Worklist:** `worklist_u14.md`, with sol r1 REVISE; all its findings are accepted, and
  `review_worklist_dispositions_r1.md` wins where the two differ. The sources are `sweep_u14.md` (78 rows) and
  `status_u14.md`.
- **U14-T DONE:** `71a56c403` and `c2aabebc2`, fast-forwarded into `wp17/merge-v110`, now at tip `c2aabebc2`.
  - Pin gaps P1-P5 and P7, plus the RV-2 `APITokenUser` NULL/''/real/unknown cells on SQLite and MySQL.
  - Every mutant is red.
  - Sol r1 APPROVE WITH CHANGES; F1 and F2 were fixed in the second commit.
  - The lead's unit gate is green (`build-wp17/u14-work/tests/lead_gate_unit_r1.log`).
  - Record: `report_tests.md`.
- **Register:**
  - RC-603 settled D: the enrichment publish abandons stopped or failed parses, and the compile tail is the tag's.
  - RC-614 (C): the L96 cross-page join separator. It was pre-existing; upstream `df95cdb6b` moved its reach.
  - RC-615 (C): the native test drops `Decode` errors.
  - RC-616: a prod relay (RC-578 U2+U3), lab D. The prod session was acknowledged.

## Next, in order (worklist "Order" plus the dispositions)
1. **U14-C:** a commit on `wp17/merge-v110` that changes `*.go` comments only, proven mechanically.
   - the remove comment at `chunk.go:2709-2710` only;
   - `ingestor_config.go:230-231` and `:263-264`;
   - the duplicated paragraph at `ingestion_service.go:720-733`;
   - the `DeleteTx` sentence at `user_delete.go:149-150` (name its CE caller `admin/service.go:328`).
   - Then the unit tier on the touched packages, and `build --go`.
2. **Cite-check script:** every `path:line` in L108 and the amended sections, for files changed after `4d904b8ed`.
   It is an input to U14-D.
3. **U14-D:** one commit on `wp17/merge-v110`, items 1-21 as revised.
   - The editor confirms every cite at the code.
   - Then a sol review, regular tier.
4. **U14-R** (main checkout):
   - PLAN: the U14 row DONE line, and the §8 F1 wording (W12).
   - Register: RC-68, RC-494 narrowed, and the seven U6 rows (PLAN.md:369-376: RC-129, RC-397, RC-418, RC-458,
     RC-499, RC-501, RC-503), each answered "defect at the merged tree: yes/no".
   - A ledger checkpoint.
5. **U14-V:**
   - the read-only check of the nine new engine-delete sinks against L23/L24 (W6);
   - the final verifier diff check on the sections U14-C and U14-D changed;
   - record the final SHA for U13a.
6. **Gate:** U13a waits for the operator's U10 answer. Then U13 (deploy; its DONE now also names the Save-path runtime
   proof, L68 `pipeline_replay.mjs` and the R32 red-set gate), then U15.
