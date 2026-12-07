# Lab handover 2026-12-07b → next lab session

Supersedes `handover_20261207_lab_next.md`. Its item 1 (the rebase) is done. Items 2-4 carry forward unchanged. The
binding facts it lists (07, 06o, 06n, 06m) stay binding in full.

## Done this session: `prc267/go` rebased onto U0 (not pushed)

- **New worktree:** `/home/jo/rf/ragflow_go-prc267u0`, branch `prc267/go`, codegraph-indexed. Tip `d4198698d`.
- **Rebase:**
  - The old tip `bee07f00c` is tagged `prc267-go-pre-u0-rebase`.
  - 19/19 commits are patch-identical (range-diff). The tree equals the trial merge `36132afff`, with no conflicts.
  - Old → new ids: `docs/develop/audits/prc267_go_plan_20261205/rebase_u0/idmap.txt`. Earlier records cite the old
    ids.
- **Binding fixes** (record `rebase_u0/record.md`):
  - `52d8687da`, `cd3cc3bad`: the enrich double has `index_exist_strict`. The Q4 probe cell is in place with its
    mutant. The **RC-489 lab cell** models a transient text-probe failure; the non-strict mutant GCs the stale GROUP
    point and fails the cell. RC-489's lab-cell precondition for DONE at U12 is now met. The register note goes with
    item 2's follow-ups.
  - `f08e73deb`: `plan_enrichment_golden.json` `vision_rag.py` digest. The precondition (DESIGN `:986`) is
    `test_canonical_plan.py:1109` at the tip.
  - `cd3cc3bad`: `q1_retrieval_goldens.json` `vendored_source_head` → `de13f98db`. Regenerated: cases equal, one key.
- **Gate:**
  - **Sidecar:** 48/48 modules. 84/84 class-(a) ids and the (b)-blocked id are ok, there is no pass → fail, and 18
    new ids pass. Still red as classed: (c) U7/U8 (`test_canonical_validate`, `test_fork_settings_golden`, the
    RC-357 `test_canonical_plan` cell) and `test_q1e_window` (environment).
  - **Per-id baseline for U5-U10:** `rebase_u0/suite_tip.json`.
  - **Go:** unit tier green. The all-tags compile fails only on RC-497 (pre-existing).
  - **Other checks:** verify ok, pyright 0. Forktest was skipped because the vendor is byte-identical to U0.
- **Review:** sol r1 APPROVE WITH CHANGES (F1, F2 applied); sol r2 SHIP.

## Next (lab)

1. **U5-U10 on `ragflow_go-prc267u0`** (PLAN §3 order: U5 query; U6 lifecycle; U7 route bump → U8 RC-357; U9 DONE
   gate; U10 lab-data), then U12 → U11b → U11. The U7/U8 class-(c) ids in `u0x/classes.tsv` (`u0/revendor`) are
   binding on U7/U8.
2. **Small register follow-ups:** 07 item 2, plus RC-489's note that the lab cell exists (`cd3cc3bad`; it stays B
   until U12).
3. **Open Go questions** (07 item 3) and **U7/U8 binding / the optional docs unit** (07 item 4).

## Facts learned this session

- `LabEnrichTests` is at the child argv limit. One more spec raises `OSError: [Errno 7] Argument list too long`
  (`run_lab` passes the whole config as one argv). Put the next lab spec in its own class.
- The old worktree `/home/jo/rf/ragflow_go-prc267` is detached at `bee07f00c` and still holds the U4 trial vendor
  (uncommitted, superseded). The operator decides whether to remove it. Never stage it.
- Mutant helper: `rebase_u0/mutant.py` copies the sidecar to scratch, applies one replacement in a vendored file,
  updates that file's manifest `sha256`/`bytes` (the manifest round-trips byte-exact), and symlinks `internal`.
- The forktest harness copies only `/sidecar/vendor`. When the vendor, the manifest and `forktest.sh` equal a
  gated commit, its forktest result carries over.
