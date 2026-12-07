# Lab handover 2026-12-06j → next lab session

Supersedes `handover_20261206i_lab_next.md`. Every open item of 06i carries forward. Item 1 (U0-T) is done.

## Done this session

- **U0-T:** `vendor_tool.py` gets the three decisions of DESIGN §2.1 r3.
  - Branch `u0/revendor`, worktree `/home/jo/rf/ragflow_go-u0`, commits `864b2bba7` (feature) and `24b8ab5ad` (sol r1
    fixes). Nothing is pushed or merged.
  - Record: `docs/develop/audits/u0_revendor_20261206/U0T.md` in the u0 worktree. It holds the decided cells, the
    added metadata guard, the writers reached, and the verification. The review is `review_sol_u0t_r1.md`
    (APPROVE WITH CHANGES); #1, #2 and #4-#6 are applied, the rest are notes. One review round of the two is used.
  - **CLI:**
    - `--re-port PATH=FILE` with `--re-port-records JSON` (`{PATH: {reason, register[], plan}}`, exactly one per
      re-port);
    - `--retire-unmoved-lab-change PATH`;
    - `--accept-closure 'KEY=COUNT'`;
    - each closure refusal line ends with `[key: KEY=COUNT]`.
  - **Checks:**
    - `python3 -B -m unittest discover -s vision_sidecar -p test_vendor.py`: 70 OK, 1 skip (there before the
      change).
    - `verify`: true. Pyright is clean on both files.
    - `u0t_mutants.py`: 28/28 killed.
  - **Real-tree dry run** (`u0t_dryrun.py` → `u0t_dryrun_de13.json`): `--all` at `de13f98db` with the 8 retires
    and the 2 exact §2.4 keys refuses with exactly refusal 1 (`chunk_builder.py` →
    `merge_vision_indexes_parser_config`). U0-B's `--re-port` of `task_executor.py` removes it.

## Next (lab)

1. **U0-B** (DESIGN §2.2/§2.3): `u0_recipe.py`, adapted from prc267 `u4_trial_vendor/recipe.py`.
   - It builds the merges (base = `fork_sha256` blob, ours = lab bytes, theirs = the fork blob at `de13f98db`).
   - Then one `update --all` run with:
     - `--retire-lab-change` for `vision_rag.py`, `dialog_service.py` and `test_dialog_service_final_answer.py`;
     - `--re-port` for `dataset_api_service.py`, `task_handler.py`, `cv_model.py`, `task_executor.py` and
       `test_task_executor.py`, each with a reviewed record;
     - `--retire-unmoved-lab-change` for `test_rc410_chunk_order.py`;
     - `--accept-closure` for the two keys in `U0T.md`.
   - Add those two keys to `CLOSURE_RESIDUE` with the reason "checker false positive, `ENUMERATION.md` §3 R2 / sol
     r2 F6".
   - The merge output and the record spec are reviewed before the run (§2.1 item 1). A merge result that differs from
     §2.2's expectation is recorded and re-reviewed first.
2. **PLAN re-review of the 3 CHANGED rows** (DESIGN §5.1). It can run in parallel, and must finish before step 5.
3. **U0-G design** (RC-369 Go mirror, DESIGN §4). It can run in parallel. First list every producer that feeds
   `StreamThinkTagDelta` (`think_tag.go:390`).
4. **U0-P → U0-X** per DESIGN §3/§5:
   - re-pins, including the abstain double and its strict-failure cell;
   - the gate: outcome per test id, 48 discovered modules, before = `411318905`.
5. **Rebase `prc267/go` onto U0.** Apply the binding fix to the `test_canonical_enrich` double (`:1285`), then
   U5-U10 → U12 → U11b → U11.
6. **Carried over:** RC-511, the RC-507 remainder, the optional delete-route trace, and the 06d "Unchanged" list.

## Facts and caveats

- **U0 never reaches `spike/go-qdrant-rc1` or the main checkout before U12.** `vision_sidecar/` is bind-mounted live
  (PLAN D4).
- `vendor_tool.py update` writes to `BASE/vendor`, the sidecar directory of the script it runs. Run U0-B from the
  u0 worktree's copy only.
- `dryrun_all.py` and `u0t_dryrun.py` hardcode `REPO = /home/jo/rf/ragflow_go-u0`.
- `ragflow_go-prc267` still holds its uncommitted U4 trial vendor. Never stage it. Its `recipe.py:76` calls
  `update` positionally up to `retire`, which the new keyword parameters leave unchanged.
- The foreign 4-line `AGENTS.md` change is still unstaged in the main checkout. Never stage it.
- The 06h facts still hold: T1 stub keys, T1 compare `ok:false`, T1 rerun inputs, lab tenant state.
