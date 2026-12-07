# Lab handover 2026-12-07c → next lab session

Supersedes `handover_20261207b_lab_next.md`. Its items 2 and 3 carry forward unchanged. The binding facts it lists
(07b, 07, 06o, 06n, 06m) stay binding in full.

## Done this session: U5 and U6 on `prc267/go` (worktree `/home/jo/rf/ragflow_go-prc267u0`, not pushed)

All records are in `docs/develop/audits/prc267_go_plan_20261205/` on that branch. Tip `072467749`.

- **U5 query carriers: CLOSED.**
  - Design `u5_design.md` r2b: sol r1 REVISE, then sol r2 SHIP WITH FIXES; the fixes are in its §8.
  - Code `d282c21d2`; record `u5_implementation.md`, with 13 mutants killed.
  - Diff review `u5_diff_sol_r1.md`: SHIP WITH FIXES. The lead fixed U5-01 and U5-02 in `f5a203a88`, re-ran the
    cells green, and recorded it in record §9.
  - Rulings:
    - D1: the route MySQL helper now uses `mysqltest.Open`.
    - D2: the answer cells script the model, dialog and document lookups and the turn body; gap G1 (the real
      `async_chat` is not exercised).
- **U6 lifecycle at an explicit generation: CLOSED except one test-only item.**
  - Enumeration `u6_enum.md`. Design `u6_design.md` r2b: sol r1 APPROVE WITH CHANGES, then sol r2 SHIP WITH FIXES
    (§7).
  - Code `63e07fb09`; record `u6_implementation.md`, with 35 mutants killed. Diff review `u6_diff_sol_r1.md`: SHIP
    WITH FIXES.
  - Rulings:
    - U6-01 (user delete, late document): record only; it needs a register entry.
    - U6-02: Go keeps its first-failure batch semantics.
    - D1-D7 accepted.
- **U7 route bump: design r1 written, NOT yet reviewed.**
  - Enumeration `u7_enum.md`; design `u7_design.md`, a Fable planner's design condensed by the lead.
  - Its "Lead status" section holds C1/C2 open. The advisor's ruling: settle C1 and C2 on evidence before the sol pass.

## Next (lab)

1. **U6-DIFF-01 (test-only, small):** cancel the request context at the commit boundary in
   `crud_vision_delete_test.go:312` and `user_delete_vision_test.go:276`, and add the "return early on `ctx.Err()`
   before `WithoutCancel`" mutant. Record it in `u6_implementation.md` §9.
2. **U7 C1/C2 (`u7_design.md` "Lead status"):**
   - C1: recompute the three route digests with `canonical_validate`'s rule, and diff `update_document` between the
     pinned bytes and the tip. Evidence so far: RC-120 is old and fixed in Go (`9942d66ea`). U0 `reach_trace.md`
     row 6 (`840ffaca9`, on `u0/revendor`) says NO GO CHANGE. The register twin pass covered the C3 reset work.
   - C2: re-anchor the generator's three non-vision stops in a **scratch copy** of `vision_sidecar` (lab image),
     regenerate, and diff the non-vision cases against the committed golden.
     - No output change: add a small harness-only predecessor unit (generator, C1 re-pin, regenerated golden), and
       land it before U7.
     - Any document case change: enumeration, register entry, PLAN §7 amendment, and flag it to the operator (it is
       on U12's path).
   - Then the U7 sol pass (design §6), the implementer, the sol diff review, and the astra pass (PLAN §6).
   - When U7 closes, record C3-C7 as a PLAN §7 amendment.
3. **U8, U9, U10** per PLAN §3; then U12 → U11b → U11.
   - U8 owns `vision_quantization` as a dataset-defaulted key (u7 R8) and the RC-357 class-(c) row.
   - U9's design decides how the stamped purge reaches `purgeDocumentAt` through `Purger` (u6 L2 note).
4. **Register follow-ups** (lab is the only writer; one sol pass):
   - 07b item 2 (07 item 2; RC-489's lab cell `cd3cc3bad`);
   - a new entry for U6-01: user delete has no `kb_id` locking document recheck (`user_delete.go:779-800` against
     `crud.go:679-692`), so a late document can recreate a vision collection after the post-commit drop;
   - stale `DropDatasetVision` prose in `go_lab_rebase_prompt.md:1771` and the register (`:7318`, `:7327`, `:8172`).
5. **07b item 3 / 07 items 3-4:** the open Go questions, and the optional docs unit.

## Facts learned this session

- **Deploy order (U6 G6):** every vision-store purge now fails closed without `knowledgebase.vision_generation`.
  The prc267 binary must not reach the lab before U1's `--migrate`, which is U12's order. The lab DB is not migrated.
- **CodeGraph misses callers here:** some `VisionName` sites, `registry.go:253`, and 5 of the 14 `deleteDataset`
  test sites. Confirm every caller list with `git grep` (Serena is not reachable from subagents; gopls on the host
  works).
- **`go-lab-mysql-it.sh` always appends `internal/deepdoc/native`.** Its fixtures are gitignored, so it exits 1 in a
  worktree even when the target package is `ok`. This is environmental.
- **Answer-mode sidecar cells need the lab DB network and the answer secret** (`u5_implementation.md` §8). Under
  `--network none` they skip. `LabDatabaseTests.test_a20` fails there until U1's migration (`masked` lists the
  two new columns).
- **Explorer agents cannot write inside the worktree.** Have them write to the scratchpad, then copy the report in.
- Parallel commits in a worktree that has an implementer working in it: use `git commit --only -- <paths>`.
