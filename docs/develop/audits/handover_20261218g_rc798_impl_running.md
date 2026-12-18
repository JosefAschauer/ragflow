# Handover 2026-12-18g (lab session): RC-798 implementer launched

This replaces 18f. **The next free register number is RC-814.** The 12c rules still apply. Run
`python3 ~/.claude/tools/daily_budget.py` before every launch (18g: weekly 93 %, exit 0).

## Done this session

- The worktree is `/home/jo/rf/ragflow_go-rc798`, branch `rc798/fix` from `a249e8734f`, indexed by CodeGraph.
- The brief and the scripted gate are committed on spike (`ddc554ff90`):
  - brief: `audits/rc798_deactivation_revocation_20261218/brief.md`;
  - gate: `audits/scripted_steps_20261212/rc798_gate.sh`.
- The base dry run (`CHECK_NAMES=0`) is green on every key (su fu au hu dau apu), `wide`, `compile` and `it fi`.
  Evidence: `build-wp17/rc798-base/`.
- Advisor fixes applied to the gate:
  - P4 on MySQL needs twins `P4m`/`C4m`, because only `mysqlTestDB(t)` swaps `openTestDB`.
  - New key `apu` (`internal/server/api`, `upstreamRetrievalIdentity`).
  - New step `wide` (recursive scope).
  - New step `compile` (all tags, `-run XXX_none` over `cmd`, `internal` and `tools`):
    - `./test/...` is excluded because its TestMain dials a live server, and `test/` imports nothing from `internal`;
    - `go test -c` over `./...` is refused because several packages share a base name.
- The implementer (Sonnet) was launched in the background around 18:xx. Its report goes to
  `audits/rc798_deactivation_revocation_20261218/impl_report.md`.

## Next

1. If the implementer is gone (session cut), read `impl_report.md` and `git -C /home/jo/rf/ragflow_go-rc798 log`.
   Re-run `bash rc798_gate.sh go|unit|wide|compile|it|mutants` as needed.
2. Verify its claims: re-run the gate's `mutants` or check `rc798-evidence/mutants.tsv`, and read the diff.
3. Sol code-diff review: `codex-code-reviewer`, TIER regular. Use one narrow Astra pass only if the F3/F4 race code
   warrants it.
4. Merge to spike, run the `--api`/`--admin` help after a build, and run the pre-deploy read-only count
   `SELECT COUNT(*) FROM user WHERE is_active <> '1' AND access_token NOT LIKE 'INVALID_%'` on the lab MySQL.
   Deploy and push need the operator's OK.
5. Then follow 18f's "Next" items 2 and 3: the prod relay, then the timing margins and the rest.
6. Log the scripted-steps trial numbers (`tx_stats.py`) in `trial_record.md`.

## Standing

- The operator's `AGENTS.md` change stays unstaged.
