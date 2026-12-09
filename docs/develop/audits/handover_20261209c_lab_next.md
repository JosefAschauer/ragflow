# Handover 2026-12-09c (lab session): lead rulings recorded; next is the U3-end plan in units

This handover supersedes the "Next" section of 09b. Everything else in 09a and 09b still holds:
- the operator decisions: the U3 reviewer is sol plus one astra pass; this line is the only lab writer;
- the next free register number is RC-583;
- the hard facts.

## Done this session
- **09b step 1, the lead rulings: done.** They are recorded in PLAN §8 "U3 lead rulings (2026-12-09)". Every ruling was
  checked against code at `a8806fc13` (in `ragflow_go-wp17`), and the advisor reviewed the set. There was no separate
  review round: the rulings become the hard facts of the step-2 plan brief.
- **The decision B dependency rows in PLAN §7 are fixed:**
  - U7-U9 now depend on U15 and the measurement.
  - U13, U13a and U14 no longer depend on U7-U9.
  - The U14 list gains L34 and L58 (U3). L5, L13, L21 and L28 are U14, doc-only.
- **Rulings that changed the enumeration:**
  - **The chunk_method vocabulary maps to rebase L34** (rb:2574-2581) **and to L38** (rb:2891, which is now false).
    The enumeration called it unrelated, which was wrong.
  - **L42 is split between U3 and U4.**
  - **Gate row 11:** the removed pin is upstream's (`e4ab718ca`). The ruling is to record the removal; no lab pin.
  - **Gate rows 6a and 6b go to U13.** A merged binary refuses to start until `--migrate` has run.
  - **Gate re-runs** (rows 1, 2b, 3a, 3b, 4a, 4d) run on the tree that holds U3's last code or test change, with the
    pass criteria stated in the ruling.
- **Pointer:** a note at the top of `inputs/u3/u14_lsection_items.md` points to the rulings.

## Next, in order (unchanged from 09b items 2-5)
1. **A U3-end plan in units.** Each unit gets a failure state, and the plan is reviewed by codex sol (regular). The
   units:
   - **Gate runs:** build; the full unit tier; the tagged-tier compile; the MySQL tier; help, `ld.lld` and compose in
     the app image; the sidecar RV-4 (b) run with a mutant.
   - **The C45-init pin.**
   - **The `dropped_lines` rerun:** put the `splitlines` fix into the record copy, run it, and explain the 149 clean
     rows and the 21 FILE-GONE rows.
   - **The rebase-doc text:** the u14 items plus the units in the rulings, the README (R18), the deferred-refusal rows
     (R31) and the pin-removal record (row 11).
   - **Repo-wide oxfmt and lint.**
2. **Execute, then snapshot.** The recipe is in 08n. Stage only named paths.
3. **The U3 diff review:** sol on `--remerge-diff`, plus one astra pass on the lock and transaction files.
4. **Remove the `web/node_modules` symlink last.** Then make the merge commit.

## Not committed here
- `AGENTS.md` in the main checkout was already modified before this session; it is not ours.
