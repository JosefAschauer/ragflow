# Handover 2026-12-09u (lab session): U14-C done; next is the cite-check script, then U14-D

Supersedes 09t. Everything in 09t "Items still open" still applies (web jest symlink, `AGENTS.md` unstaged, 09o
carried items, the operator's U10 answer, next register number **RC-617**, Neon out until about 12-12 23:00Z).

## Done this session
- **U14-C:** `b69712df5` on `wp17/merge-v110`, which is now the wp17 tip. The record is
  `PLAN dir/inputs/u14/report_comments.md`.
  - The diff is comment-only, proven mechanically.
  - The unit tier on the 5 packages and `build --go` are green; the linker is LLD 20.1.8.
  - **W8 correction:** `internal/common/environments.go` (not `server/config`) carried the removed-flag clauses. They
    were changed together with `ingestor_config.go`. The record explains why.
- **Tooling fact:** run wp17 tests and builds only through `PLAN dir/inputs/u3/wp17run.sh test|build`.
  - Plain `docker/go-lab-test.sh` fails with "go.mod requires go >= 1.27.4".
  - The wrapper adds the cached 1.27.4 toolchain and the `build-wp17` root.

## Next, in order (unchanged from 09t, with the U14-C consequences)
1. **Cite-check script:** every `path:line` in L108 and the amended sections, for files changed after `4d904b8ed`.
   - U14-C shifted the lines below:
     - `environments.go` after `:370`: -4;
     - `ingestion_service.go` after `:731`: -4;
     - `chunk.go` and `user_delete.go`: no shift (same line count);
     - `ingestor_config.go`: no shift.
2. **U14-D:** as in 09t. R09 (`go_lab_rebase_prompt.md:4972-4981`) must now say that the `:2710-2711` remove comment
   was corrected in U14-C. Drop `:2605-2606` from the claim (C6/W14). Then a sol review, regular tier.
3. **U14-R, U14-V, gate:** as in 09t.
   - U14-V's final SHA is after U14-D.
   - U14-R also records U14-C in the PLAN U14 row.
