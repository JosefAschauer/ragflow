# Lab handover 2026-12-07f → next lab session

Supersedes `handover_20261207e_lab_next.md`. Its item 3 carries forward unchanged. The binding facts it lists, and
those of 07d, 07c, 07b, 07, 06o, 06n and 06m, stay binding in full.

## Done this session

- **U7 commit 1** (`7291cb22c`, `prc267/go`, worktree `/home/jo/rf/ragflow_go-prc267u0`, not pushed): the C1 re-pin
  `ROUTE_FUNCTIONS["update_document"]` → `ae97ba30…`. Gate: `test_canonical_validate` 31 OK on a `git archive` copy;
  the control at `1b6a53308` shows 1 failure and 24 errors, as design C1 says; `vendor_tool.py verify` ok.
- **U7 commit 2** (`a7a2ba412`, plus record follow-up `5064ffbe0`): R1-R9 except the golden.
  - Record: `prc267_go_plan_20261205/u7_implementation.md`. It holds the B1-B23 shape table and the mutant table
    M01-M30: 29 killed, and M29 survives as design §4 declares.
  - Gate:
    - `./internal/...` 162 `ok`, no FAIL; `-race` on the vision tests ok.
    - B18/B20 PASS on qdrant-go; collection count unchanged (16).
    - §5 grep clean; U2 pin ok.
    - The all-tags compile fails only on RC-497.
    - `bin-prc267` built: LLD 20.1.8, `ragflow_server` sha256 `d8ce67d8…b311e1`; `--help` for all four modes.
  - Ruling at the B22 stop:
    - Design §0 is wrong about the `--migrate` backfill: it completes an absent sparse pair with ProductionEnv's
      SPLADE pair, and the runtime reads an absent pair as off.
    - B22 is narrowed to the other four V7 inputs, plus one assertion of the current sparse behaviour. The defect
      is registered as RC-537. `dao/migration.go` is unchanged.
  - B18 settles R1's open point: a filtered exact count works on a legacy collection without a `kb_id` index.
  - The S2 text gap is **reachable**. On a vision-off dataset that holds points, a map-valued `vision_sparse_mode`
    via `parser_config.ext` is printed in Go map syntax instead of the Python repr. The decision equals prod's; only
    the message differs. Probe in the record; the real-validator admission rests on reading the code. Not
    registered yet (item 2).
- **Register batch** (`5b5cd62bd` on `spike/go-qdrant-rc1`, not pushed; records `audits/register_u7_20261207/`; sol r1
  REVISE, r2 SHIP WITH FIXES, both applied, closed at two rounds):
  - New entries:
    - RC-534 (C): the reset PATCH's partial-failure order. A rename that fails after the name write does not
      converge on either side.
    - RC-535 (prod open, lab D): prod's user delete leaves vision collections behind.
    - RC-536 (C): the lab's late-document residual of that delete, on both lab branches.
    - RC-537 (C): the backfill's sparse completion. Unreached: every lab database is past the one-time marker, and
      27/27 rows have both keys.
  - RC-417 A → DONE; RC-489's lab-cell note; the F14 preconditions for RC-524, RC-526, RC-482 E9 and RC-514.
  - The `DropDatasetVision` wording (register and rebase prompt) is deliberately left until U12. It is true on the
    spike today.
  - A follow-up commit points RC-537's evidence at `a7a2ba412`.
  - Not relayed to the prod session: RC-535 and RC-534's rename half are prod gaps. The operator decides whether
    to relay them.

## Next (lab)

1. **U7 commit 3, U7-G** (design §1 R9 golden bullet, §3 U7-G rows, §4 G1-G10, §5 item 3).
   - Brief a fresh `implementer` in the same worktree; the prior implementer's context is spent. Same hard-facts
     block as commit 1/2, plus `gen.sh` only on `git archive` copies, the control first (G1).
   - Two stops:
     - (a) after G1, G2 and the G5 full per-case listing, before any deviation is declared. The lead then
       allocates register ids for the declared `lab_output` cases. Candidates: the F1 `get_parser_config` case,
       the 2 helper port-boundary residues, G8's no-op write, and the empty carry if Go differs. The next free id
       is **RC-538**; the stage-rule deviation's id is presumably RC-333 (check).
     - (b) after the full commit-3 gate.
   - Also remove the stale store-step comments on the kept C2 symbols (`forksettings/dataset.go:310,347-358`) with
     those symbols.
2. **Register:**
   - the ids from item 1(a);
   - the S2 map-repr text gap (lab Go, Low);
   - 07c item 4's remaining stale-prose item (it waits for U12, see above).
3. **After U7-G:**
   - the sol diff review `u7_diff_sol_r1.md`, over commits 2 and 3;
   - the astra pass (design §6: the count-to-commit window under the tenant lock, §3 row W4, R5's fence relation);
   - on close, C3-C7 as a PLAN §7 amendment.
4. **07c items 3-5** unchanged (U8, U9, U10, then U12 → U11b → U11; open Go questions).

## Facts learned this session

- **Register deviations are keyed by register id.** The generator's `DEVIATIONS` dict uses ids like `"RC-120"`
  (`harness/gen_fork_settings_golden.py:87`). An implementer must not invent ids; the lab lead allocates them.
- **The fork-settings backfill runs once per database.** It is gated by `system_settings` `fork_settings.backfill`
  = `gate-f-d` (`migration.go:1501-1506`), and server modes refuse to start without the marker (`:1438-1445`).
- **Lab MySQL read-only:**
  `docker exec ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -ugolab ragflow_go …'`.
- **`internal/admin/user_delete.go`** is the user delete. It is not under `internal/service/user/`.
- **The all-tags compile in U6's form** (`RAGFLOW_GO_TAGS=integration,e2e,manual`, `-run '^$'`) is what the
  implementers use. The literal `-tags` list in the brief template is not.
- **qdrant-go leftover check:** compare the collection count (16 after U6/U7). The test collections use hex names,
  so a name search finds nothing.
