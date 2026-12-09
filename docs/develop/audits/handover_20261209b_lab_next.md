# Handover 2026-12-09b (lab session): enumeration review done; next is the lead rulings

Supersedes the "Next" section of 09a. Everything else in 09a still holds: the operator decisions (U3 reviewer = sol plus one
astra pass; this line is the only lab writer; the next register number is RC-583) and the hard facts.

## Done this session
- **09a step 1, the enumeration review: done.**
  - The review: codex `gpt-6.2-sol`, round 1, verdict ACCEPT-WITH-FIXES. Record:
    `wp17_merge_plan_v110_20261207/review_u3end_enum_sol_r1.md`, with a lead-disposition table at the end.
  - The lead checked all 13 hand-back findings against code, logs or reports. One Codex row was killed (the
    browser-smoke one).
  - Round 2 was not run: every fix was named by the reviewer and checked by the lead.
  - The fixes are in `inputs/u3/u3_end_gate_status.md` (revision 2) and `inputs/u3/u14_lsection_items.md` (revision 3).
  - Commits: `58bb381d8`, `b4070aa84`.
- **Key status changes:**
  - Gate rows 3a (tagged-tier compile of `./...`) and 3b (MySQL tier) are now **OPEN**. Neither was ever run
    repository-wide; there are only per-package runs.
  - New rows: 15 (Go wire, DONE, carried by a diff proof), 16 (bundle, DONE), 17 (the merge commit, OPEN).
  - u14:
    - the heartbeat starter is `StartAdminHeartbeat`, with 4 call sites (§7);
    - D4 and the L6 twin are now U3;
    - DX, DY, DB, DR and DV rows were added to §6;
    - R31 now has a (d) row;
    - R02's wording was corrected.

## Next, in order
1. **Lead rulings.** Record them in PLAN §8 (U3), and fix the PLAN:342 and PLAN:345 dependency rows for decision B.
   The full list:
   - **Decision B vs PLAN:342/345:** U13 and U14 no longer depend on U7 and U8. The order after U3 is U4, U10, U11, U12,
     U13, U14, U15, then the measurement, then U7-U9 (08w).
   - **R31 deferred-refusal rows (a)-(d):** unit U3 or U14.
   - **C11:** the units for R18 (`migration/README`) and R32 (the known-red record text). Their sources say U14.
   - **L42 and L101:** unit unknown.
   - **The chunk_method vocabulary (§1 "L34"):** no rebase L-section; map one or record why none is needed.
   - **The PLAN:345 16-list omits L5, L13, L21, L28 and L58.**
   - **Gate rows 6a (`f1-c` agent-tool smoke) and 6b (real admin heartbeat listing):** U3 end or U13. The source says
     "U3 end checks … through the deployed API binary".
   - **Gate row 11:** the `BatchUpdateDocumentStatus` partial-failure pin. HEAD's test was removed by the merge.
     Restore a pin, or record the removal.
   - **Which earlier-tree gates to re-run on the final tree:** rows 1, 2a, 3a and 3b. Rows 3a and 3b are plainly OPEN.
   - **The DY, DR and DV units:** lead inference (U3); confirm them.
2. **A U3-end plan in units:**
   - gate runs: build, full unit tier, tagged-tier compile of `./...`, the MySQL tier, help/`ld.lld`/compose in the app
     image, the sidecar RV-4 (b) run with a mutant;
   - pins: C45-init, and the batch pin if it is ruled in;
   - the `dropped_lines` rerun: apply the fix to the record copy, run it on a8806fc13, and explain every row;
   - the rebase-doc text from u14;
   - repo-wide oxfmt and lint.

   Each unit gets a failure state. Review the plan with codex sol (regular tier).
3. **Execute, then snapshot.** The recipe is in 08n. Stage only named paths.
4. **The U3 diff review:** sol on `--remerge-diff`, plus one astra pass on the lock and transaction files (09a item 5).
5. **Remove the `web/node_modules` symlink last.** Then make the merge commit.

## Not committed here
- `AGENTS.md` in the main checkout was already modified before this session; it is not ours.
- Process slip: two doc edits this session went through a shell script or heredoc instead of Edit/Write. The content was
  re-read through `git show`. No further action.
