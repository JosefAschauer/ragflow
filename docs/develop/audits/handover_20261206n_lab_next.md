# Lab handover 2026-12-06n → next lab session

Supersedes `handover_20261206m_lab_next.md`. Every open item of 06m carries forward except item 1 (U0-X), which is
done. 06m's "Facts and caveats" stay binding in full.

## Done this session

- **U0-X gate** on `u0/revendor` (worktree `/home/jo/rf/ragflow_go-u0`). Nothing is pushed or merged.
  - Commits `caf0b9cb7`, `6f9e03087`, `4f8278d8d`, `6e707ad8d`. Record `u0_revendor_20261206/u0x_record.md`
    (§0 written before the run; §2 results; §3 verdict). Per-id classes: `u0x/classes.tsv`. Scripts, lists, parsers
    and per-id outcomes are in `u0x/`. Raw logs stayed in the session scratchpad and are not kept.
  - Verdict: **no class (d)**. It holds with three classes the record adds: (r) predicted by a fired trigger,
    (f) the fork's own test edit with its commit and owner, and environment. Review `review_sol_u0x_r1.md`:
    APPROVE WITH CHANGES, F1-F3 applied.
  - The fired triggers are answered in `u0x_triggers.md` (a read-only agent's reading), with run outcomes in record
    §2.6. The RC-189/378 rows are marked wrong.
  - The `CANONICAL.md` anchor sweep is done (`u0x_anchor_sweep.md`).

## Next (lab)

1. **PLAN re-review of the 3 CHANGED rows** (DESIGN §5.1), before the rebase.
2. **Register edit** (lab is the only writer; cross-session protocol). The 06m queue (item 3: RC-472/inv 319 LIVE,
   RC-512..520, RC-486/487, R3 (1)-(5), RC-119, RC-369 lab status and design F3, the Google reasoning duplicate,
   C3-F5b E1-E9, F5b-1/F5b-2) plus, from U0-X:
   - each `u0x_triggers.md` proposed sentence, re-checked against code first (the agent wrote them before the run;
     two were wrong);
   - RC-489 A → B on `u0/revendor` only, DONE at U12. It needs the lab cell (trigger record F4) before DONE;
   - RC-270: relay to prod as a stale pin, test-only (`server.py:103` still passes the dtype; record §3);
   - RC-296 and RC-95: unchanged, still open (record §2.5);
   - RC-141: the C-list still lists it while the entry says class D (trigger record);
   - RC-417: "reach traced" (DESIGN §5.2).
3. **Rebase `prc267/go` onto U0** (06j item 5). Binding:
   - `test_canonical_plan.py:986` first, then the digest refresh;
   - the `test_canonical_enrich` double gets `index_exist_strict`;
   - RC-489's lab cell;
   - the class-(a) ids in `u0x/classes.tsv` must pass after U1-U4.
4. **U7/U8 binding from U0-X:**
   - the class-(c) ids in `u0x/classes.tsv`;
   - the fork removed its store-step tests in `6a21c9db9`. Go `PlanVisionStoreSteps` and the sparse wipe
     (`fork_vision_settings.go:497`) still mirror the removed behaviour (prc267 PLAN D1).
5. **Carried over:** RC-511, the RC-507 remainder, the optional delete-route trace, and the 06d "Unchanged" list.
6. **Optional docs unit:** the stale anchors listed in `u0x_anchor_sweep.md`. These are in unchanged vendored files
   and in Python comments in `canonical_index.py`, `test_canonical_index.py` and `canonical_plan.py`.

## Facts learned this session

- **forktest harness:**
  - One collection error aborts a whole batch (exit 4), and so does a file that collects nothing
    (`test_checkpoint_resume.py`).
  - An earlier file's stub of `api.apps` can let a later file collect. After removing the non-collectors, run
    the batch again.
  - Route modules do not collect under `--lab-services` (`NameError: name 'manager'`), on either side.
  - `-q -rfE` hides per-id outcomes; use `-v`. The parser must check its counts against pytest's summary line
    (skip reasons can end in `)`).
- **Sidecar suite:**
  - About 95 min per side; two sides in parallel are fine.
  - `test_fork_settings_golden` ends its process on the U7/U8 signature and prints no `Ran` line.
- **pyright on a worktree** needs the main checkout's `.runtime`, because `extraPaths` includes
  `../.runtime/vision/site-packages`. Symlink it for the run, then remove it.
- **Missing fixtures** not in the `.pdf` list:
  - `docs/develop/wiring_contracts.yaml`;
  - `test/testcases/configs.py`;
  - `scripts/rc267_add_vision_generation_columns.py`;
  - `scripts/backfill_navigation_kind.py`.
