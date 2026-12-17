# Handover 2026-12-17v (lab session): RC-787 merged on spike; next the lab deploy

This replaces 17u. **The next free register number is RC-810.** The 12c rules still apply. Run
`python3 ~/.claude/tools/daily_budget.py` before every launch (17v: weekly 90 %, exit 0).

## Done this session

- **M1-M4** (`rc787_kc_delete_fence_20261217/merge_plan.md`): spike is at `6805668b33`. It merges
  `rc787/u5@ed93a068ba` and is not pushed.
  - The tree matches the trial merge (`a21f3db895`). Its non-docs content is byte-identical to `rc787/u5`.
  - The M2 gate on the `ragflow_go-rc787m` worktree, `BASE=fdc92b990e`, passed every step.
    - The driver is serial; its log was in the scratchpad and is not kept.
    - The evidence is in `build-wp17/rc787m-{u2,u3,u5}-evidence`.
    - `U=u5` unit and it ran on all keys, with every cell PASS by name. The mutants were 17/17, 13/13 and 5/5.
  - Deviation: `U=u5` replaces the separate u2 and u3 key runs, because its cell set is a superset of theirs.
  - M3: the binary is `build-wp17/bin-rc787m/ragflow_server`, sha256 `4e5dd48875c0ff5c965b7c1784d76b852780452f63c3f6917b206d2ad7f25959`.
    It was built from `6805668b33` and linked with LLD 20.1.8. Help for `--api`, `--admin` and `--ingestor` is OK.
- **M5:** RC-787, RC-777 (lab part), RC-792 and RC-805 are DONE for the delete routes, with the lab deploy still
  pending. RC-809 is now counted, and the tally is 487.
- **Prod relays recorded:**
  - RC-806: the prod status is "fixed on branch `rc806/bucket-exists`, awaiting merge". The Sol F1 Go twin was
    checked (`minio.go:323-345`): it has no lost-prefix shape.
  - RC-808 add-on: a falsy id in single-bucket mode empties the shared bucket on prod. The sidecar copy has the same
    shape but is unreached, so lab D stands.
  - Both were acknowledged to prod.

## Next

1. **Lab deploy** (`merge_plan.md` §4 and the memory `reference_lab_go_binary_deploy`):
   - Preflight:
     - the read-only orphan count of kc rows with no knowledgebase row (design §7);
     - no running `ingestion_task` rows;
     - the expected `artifact_enrichment` task rows only.
   - Check the sha of `bin-rc787m` against the value above. If it differs, rebuild from spike.
   - Stop api, ingestor and admin. Back up the binary, then install it with `.new` + rename. Recreate with
     `compose.go-app.yml`. No `--migrate`.
   - Check the sha inside each container.
   - Smoke:
     - one retrieval per test dataset;
     - one dataset delete and one inactive-user delete, both on throwaway data;
     - a log scan for `byte drift|traceback|panic`.
2. After the deploy, delete the branches `rc787/u1`, `u2`, `u3`, `u5` and `rc787/merge`, and the worktrees
   `ragflow_go-rc787`, `-rc787u2`, `-rc787u3`, `-rc787u5` and `-rc787m`.
3. Push only with the operator's OK.

## Carried (unchanged from 17u)

- The two u2 and u3 test nits from Terra r1 are not fixed. They are optional.
- The K3, K4 and D10b timing margins are not stress-tested. The populated-table lock plans are not measured. The
  U11c fork-guard release has no pin.
- A deadlock between two first takes in phase 2 is not pinned.
- `BeginRestoreLease` and `TouchRestoreLease` may be dead API.
- RC-809's prod twin is not checked.
- The 17j carried list: RC-334 (e), RC-68, RC-748/749, RC-771, the U7d D3 mutant, RC-775 and RC-767.
- `Mythos_session` has not been checked, and the RC-798 plan request is still unsent.
- The operator's `AGENTS.md` change stays unstaged.
- Refresh the main-tree CodeGraph index (`codegraph sync`).
