# Handover 2026-12-18h (lab session): RC-798 merged on spike, deploy awaits the operator

This replaces 18g. **The next free register number is RC-816.** The 12c rules still apply. Run
`python3 ~/.claude/tools/daily_budget.py` before every launch (18h: weekly 94 %, exit 0).

## Done this session

- **Sol code review r1** (`audits/rc798_deactivation_revocation_20261218/review_code_r1.md`): ACCEPT-WITH-FIXES, 0
  blocking. No Astra pass: F3/F4 are single-statement conditional UPDATEs (no transaction, no lock).
  - Finding 3 (L114 wording) fixed on `rc798/fix` in `010b427055`. The same commit refreshed the `AuthStore` doc
    (`forkquery/route/auth.go`) and the `handler/bot_test.go:1076` comment. gofmt clean; gate keys `fu` and `hu`
    green.
  - Finding 2: registered **RC-814**, code unchanged. A `RowsAffected == 0` guard misfires on MySQL (no
    `clientFoundRows`, ms `update_time`).
  - Finding 1: registered **RC-815**. Reach: a manual DB edit or a pre-F3 login race only. The settings password
    change writes `INVALID_` (`service/user.go:708-711`).
  - Recorded a follow-up in the register: `common.ErrNotAdmin` is dead in-tree. Delete it after the enterprise repo is
    checked.
- **Merged** `rc798/fix` into spike: `56d58ebb9f`. `git diff 010b427055 HEAD -- cmd internal tools` is empty, so the
  gate evidence (`build-wp17/rc798-evidence/`) carries over.
- **Build:** `wp17run.sh build --go` from the main checkout. Binary staged at
  `ragflow-go-lab/build-wp17/bin-rc798/ragflow_server` (sha256 `1d8af6cecf45…`). Linker: Ubuntu LLD 20.1.8. `--api`
  and `--admin` help both exit 0.
- **Pre-deploy read-only count** on the lab MySQL:
  `SELECT COUNT(*) FROM user WHERE is_active <> '1' AND access_token NOT LIKE 'INVALID_%'` gives **0**. There are 4
  users, all active.
- **Trial log:** appended to `trial_record.md` (`4ce4ac83ac`).
- **Prod relay:** RC-798 shape F1–F5, RC-813, RC-814 and RC-815, plus the pre-deploy check, sent to the session "Ragflow
  Prod fixes". It was delivered, not yet read. No reply was requested.

## Next

1. **Operator OK needed: lab deploy of `bin-rc798`**, using the `reference_lab_go_binary_deploy` recipe. No template
   change, so no `--migrate`. After the deploy:
   - smoke one retrieval per test dataset;
   - smoke one active API key returning 200;
   - scan the api and ingestor logs for `byte drift|traceback|panic`.
   - Push also needs the OK.
2. 18f "Next" item 3 / 18e item 2 onward:
   - the K3/K4/D10b timing margins (delay overlay);
   - the phase-2 first-take deadlock pin;
   - the RC-804 handler twin (needs an `engine.Get()` test seam);
   - the 17j list re-check;
   - the carried nits and the `forkrun` flake.
3. Optional small units: RC-815 (rotate the token on reactivation, plus a pin) and RC-814 (existence re-check on 0
   rows, plus a MySQL-tier pin).

## Standing

- The operator's `AGENTS.md` change stays unstaged.
- The worktree `/home/jo/rf/ragflow_go-rc798` (branch `rc798/fix`, merged) can be removed once the deploy is done. It
  has untracked `.codegraph/` and `.serena/`.
