# Lab handover 2026-12-06i → next lab session

Supersedes `handover_20261206h_lab_next.md`. Every open item of 06h carries forward; item 1 (U0) has progressed from
"start" to "design reviewed, U0-T next".

## Done this session

- **U0 design** (the R2 `--all` re-vendor at fork `de13f98db`). Branch `u0/revendor`, worktree
  `/home/jo/rf/ragflow_go-u0` (CodeGraph indexed), off `spike/go-qdrant-rc1` `411318905`. Commits `d7fc56662`,
  `1011c3913`, `41c462800`, `668fae582`, `572450e8f`; nothing pushed or merged.
  - Record: `docs/develop/audits/u0_revendor_20261206/DESIGN.md` (r3) **in the u0 worktree**, with `slot_recheck.md`,
    `reach_trace.md`, `dryrun_all.py`, `dryrun_all_de13.json`, `audit_de13.json`, `commits_55f_de13.tsv`, and the
    reviews `review_sol_design_r1.md` (REVISE, 12 findings) and `review_sol_design_r2.md` (SHIP WITH FIXES, N1-N7).
    All are applied. **The review cap is reached**, and r3's own wording is unreviewed.
  - **Prod target:** `de13f98db`. Prod HEAD `744f50cda` differs only in `docs/`.
  - **The `--all` dry run refuses:** 8 lab-change decisions (as in the U4 trial), then 3 closure refusals. One is
    real but transient: retiring `task_executor.py` drops the lab-only `merge_vision_indexes_parser_config`, which
    `chunk_builder.py` imports. The other two are checker false positives in prod pins.
  - **The tool cannot land `--all` today.** U0-T (DESIGN §2.1) adds three things to `vendor_tool.py`, each with
    mutation-checked pins:
    - `--re-port PATH=FILE`: closure is checked over the landed bytes, and a reviewed record is required;
    - `--retire-unmoved-lab-change`, needed for R1's `test_rc410_chunk_order.py`;
    - `--accept-closure KEY=COUNT`: exact keys only, never a `module` key.
  - **10 fork commits are new since the enumeration:** C3 (inv 317), C3-F5 (inv 318) and RC-417.
    - The reach trace finds no Go item.
    - Three triggers fire: RC-489 (fix route = this re-vendor), RC-488 G, and RC-498 (probe half fixed, search/delete
      half stays C). RC-493 does not fire.
  - **Exit-check half (U0-S): 3 CHANGED slot rows.**
    - The dataset delete's strict legacy probe now reports its error (PLAN §1/D7).
    - The `present=` GC probe (`u4_design.md` §2 row; Q4 pin wording).
    - **Binding (PLAN §3 U0):** PLAN goes back to review for these rows before `prc267/go` is rebased onto U0. The
      lead's reading: no decision changes.

## Next (lab)

1. **U0-T:** the `vendor_tool.py` change per DESIGN §2.1 r3, in the u0 worktree. Pins come first, each mutation-checked.
   - The sol diff review checks §2.1 against the code. Sol r2's N1/N2 bind on it.
   - Use an `implementer` agent with a hard-facts block, or do it directly; the unit is small.
2. **PLAN re-review of the 3 CHANGED rows** (DESIGN §5.1). It can run in parallel with U0-T and must finish before
   step 5.
3. **U0-G design** (RC-369 Go mirror, DESIGN §4). It can run in parallel. First list every producer that feeds
   `StreamThinkTagDelta` (`think_tag.go:390`).
4. **U0-B → U0-P → U0-X** per DESIGN §2.2-§5:
   - `u0_recipe.py` merges, with reviewed lab-change records;
   - re-pins, including the abstain double and its strict-failure cell;
   - the gate: outcome per test id, 48 discovered modules, before = `411318905`.
5. **Rebase `prc267/go` onto U0.** Apply the binding fix to the `test_canonical_enrich` double (`:1285`), then
   U5-U10 → U12 → U11b → U11.
6. **Carried over:** RC-511, the RC-507 remainder, the optional delete-route trace, and the 06d "Unchanged" list.

## Facts and caveats

- **U0 never reaches `spike/go-qdrant-rc1` or the main checkout before U12.** `vision_sidecar/` is bind-mounted live,
  and step-4 Python against the deployed binary fails vision closed (PLAN D4).
- `dryrun_all.py` hardcodes `REPO = /home/jo/rf/ragflow_go-u0`.
- `ragflow_go-prc267` still holds its uncommitted U4 trial vendor. Never stage it.
- The foreign 4-line `AGENTS.md` change is still unstaged in the main checkout. Never stage it.
- The 06h facts (T1 stub keys, T1 compare `ok:false`, T1 rerun inputs, lab tenant state) still hold.
- The first sol r1 reviewer run died on ECONNREFUSED; the retry completed. If a reviewer dies, relaunch it pointed
  at its partial file.
