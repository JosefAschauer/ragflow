# rc579 diff review r1 (c69630d21e) - in progress
## Impact checked (codegraph callers, worktree)
- migrateForkSteps <- Migrate (runner.go:88) only
- SeedCanvasTemplates <- migrateForkSteps (fork_steps.go:37), MigrateLegacy (database.go:846, baseline)
- seedCanvasTemplates <- SeedCanvasTemplates + 3 dao tests
- parseCanvasTemplateFile <- seedCanvasTemplates only
- Migrate callers (7) match plan 4.5 table
## Own checks
- Q2: DSL set only by data["dsl"].(map[string]any) (seed.go:149-151); null/[]/string/missing -> nil -> skip; {} -> non-nil empty map -> kept. Equals Python isinstance(dsl, dict). All 15 catalogue files have dict dsl; compiler.json only one skipped.
- Q3: title comparison: json.Marshal sorts map keys; titles are string-only dicts, so UseNumber vs float64 difference cannot arise. ids sort -> deleted "1", edited "11". cwd internal/migration: ConfDir() has no canvas_templates; ../agent/templates resolves; sqlite in t.TempDir (not /src).
- Q4: docker compose config renders the bind under api only (anchor x-app not touched).
## Codex gpt-6.2-sol (default profile, codex-cli 0.175.0): EXIT 0, verdict SHIP, no defects; agrees on Q1-Q4.
## Side effect: untracked .serena/ appeared in the worktree during the codex run (not in git status before). Not staged; do not `git add -A`.
## Verdict: APPROVE (no findings)
