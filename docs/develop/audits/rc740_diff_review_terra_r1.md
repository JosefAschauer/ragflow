# RC-740 review round 1 (a784fe7fa2) - in progress
Own checks so far:
- JSONMap.Scan (internal/entity/base.go:193) is type-level; same decode for NULL/empty/malformed in old and new (field type unchanged).
- No AfterFind/BeforeFind hooks on ForkDocumentConfig or BaseModel (grep internal/entity): old path ran no hook the new path skips.
- Old SELECT * also scanned kb_id + 4 BaseModel time columns; new path does not. Only change: a malformed create/update date can no longer fail the read (strictly narrower error set). Informational.
- Creator scan walks all of internal/ (fork_settings_test.go:566 root ".."); base red log lists only compile_binding.go; unit_whole.log:842 PASS after fix.
- DryRun: WHERE, vars, Statement.Table identical.
Waiting for Codex Terra output.

## Codex gpt-6.1-terra (default profile) result: no defect, verdict SHIP. Raw: /tmp/claude-1000/s/229503118281/scratchpad/rc740_codex_terra.out
Codex could not run build.sh (read-only sandbox); test evidence rests on the implementer logs I checked (unit_whole.log:842, :2643, red_base.log).
Side effect: untracked /home/jo/rf/ragflow_go-rc740/.serena/ appeared during the run (not staged; do not stage).
FINAL: no surviving findings. SHIP.
