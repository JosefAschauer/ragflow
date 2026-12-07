# Lab handover 2026-12-07r → next lab session

Supersedes `handover_20261207q_lab_next.md`. These stay binding in full:
- 07q's "Next" item 3 and its "Waiting on the operator", except the prod4 question, which is settled below;
- 07p's "Next" items 2 and 3;
- 07n's "Open risks carried";
- the facts of 07q, 07p, 07o, 07n, 07m, 07l, 07k, 07j and 07i;
- the binding facts of 07h, 07g, 07f, 07e, 07d, 07c, 07b, 07, 06o, 06n and 06m.

## Done this session

**Operator decision (2026-12-07):** nobody needs a tool rollback of the `2026-10-11-prod4` import, so U12 went
ahead. After U12 the import tool refuses a rollback or resume of that import (U10). The way back is a fresh export
and import, or a lab reset.

**U12 deployed and DONE** (`prc267_go_plan_20261205/u12_deploy/README.md`).
- Lab main `spike/go-qdrant-rc1` was merged into `prc267/go` (`dc7968e27`, docs only).
- Offline build `build-u2adm/bin-prc267u12/ragflow_server`, sha256 `52c0f452…` (LLD 20.1.8, help for all 4 modes).
- Window: stop at 16:46:45Z, start at 16:47:15Z.
  - MySQL backup `ragflow-go-lab/backups/ragflow_go_20261207T164634Z_pre_u12.sql.gz`.
  - Binary backup `ragflow_server.pre-u12-20261207T164634Z` (the RC-507 binary).
  - Main checkout ff `fcb435cd2` → `dc7968e27`. These are the sidecar bytes; vendor verify passed and there is no
    `__pycache__`.
  - `--migrate` ran on the new binary, then api → admin → ingestor were recreated.
- Checks:
  - both `vision_generation` columns are `int NOT NULL DEFAULT 0`;
  - sha and manifest md5 match in all 3 containers, RestartCount 0;
  - retrieval smoke 3/3 (counts only, see the README);
  - logs clean.
- **Rollback is still valid.** `MAX(vision_generation)` is 0 on every row. The PLAN U12 rollback is old binary +
  `fcb435cd2` sidecar bytes; the columns stay.

**U11b PASS** (`prc267_go_plan_20261205/u11b/README.md`, script `u11b_gn_e2e.py`).
- Run 1: a script crash (strip ate a tab). No product finding; the throwaway was cleaned up.
- Run 2 observed, on a live throwaway:
  - g0 ingest, document delete to 0 points;
  - `vision_quantization` none→int8 bumps to g1 (`settings_generation` +1 in the same write);
  - g1 ingest with int8, g0 untouched, task stamp 1;
  - retrieval served by the g1 vision point. Proof: `vision_hit` / `vision+text` set only by the vision-payload
    merge (`search.py:489-492`). The advisor caught that the chunk id alone did not prove it.
  - The dataset delete dropped g0 and g1, and the others were unchanged.
- Run 2's step 6 FAIL is a check-design error: the shared tenant text collection held the throwaway's chunk (+1),
  and it is back to equal after the delete.

Commits on main: `3e4a3280e`, `88e489c31`, plus this session's final records commit. `prc267/go` is now behind
main and holds nothing main lacks.

## Next (lab)

1. **U11 records** (PLAN U11 row):
   - ledger checkpoint;
   - register statuses RC-267/332/333/357/376/377/479 and the corrected writer list;
   - **RC-554's lab status changes to "landed on main and deployed with U12 (`dc7968e27`)"**;
   - the rebase prompt;
   - the plan's review record.

   It also carries:
   - 07p's residuals;
   - U10's run-level-equivalent E4 lax-parse note;
   - the U12 smoke gap: a g0 vision read on the existing datasets after U12 is not separately shown; U11b covers
     the gN path.
2. **Pre-existing defect to register (binding, the lab is the register writer).** `ragflow_server --migrate` logs
   "Modifying column type dialog.top_k from bigint to int" on every run, but the column stays `bigint`
   (`u12_deploy/README.md` "Observation"). Register it with a class after a read of the migration code. It was not
   investigated this session.
3. Pending from prod (unchanged): RC-535, RC-534's rename half, RC-543, RC-545, RC-553.

## Waiting on the operator

- The relay of the RC-545 amendment to prod (unchanged since 07l).
- `AGENTS.md` in the main checkout still has the uncommitted 4-line change this session did not make. It is left
  unstaged, and the U12 ff-merge left it intact.
