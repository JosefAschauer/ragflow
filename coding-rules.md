# Coding rules and agent setup (ragflow_go)

State of 2026-10-17. This file collects the rules in one place for reading. The files in
"Sources" are what the agents actually load; when they change, update this file too.

## Sources

| File | Loaded by | Scope |
|---|---|---|
| `~/.claude/CLAUDE.md` (+ `~/.claude/RTK.md`) | Claude, every session | all repositories |
| `~/.codex/AGENTS.md`, `~/.codex-work/AGENTS.md` | Codex (both accounts) | all repositories |
| `.claude/CLAUDE.md` (gitignored) | Claude in ragflow_go | this repository |
| `AGENTS.md` | Claude and Codex in ragflow_go | this repository (upstream rules + fork exception) |
| `.claude/agents/*.md` (gitignored) | Claude's Agent tool | agent definitions |
| `~/.claude/hooks/operating_gates.sh` | every user prompt | gates |
| `~/.claude/ENVIRONMENT.md` | on demand | inventory of tools, hooks, skills, CLIs, MCP servers |
| `~/.claude/projects/-home-jo-rf-ragflow-p1/memory/` | index every session | operator rulings with reasons |

## 1. Working method (every task)

1. **Outcome and check first.** State the done criterion and how it will be observed before editing.
2. **Impact analysis is the very first step** of every plan, implementation and review:
   `codegraph impact|callers|callees` (or MCP `codegraph_explore`) for each symbol to be changed; Serena LSP
   `find_referencing_symbols` for callbacks and method values CodeGraph misses. Grep only for literals,
   configuration and prose, never for reachability. A new git worktree has no index: run
   `codegraph init <worktree>` (about 20 s) right after creating it, before briefing any agent.
3. **Audit → review → implement.** An enumeration (call sites, writers, readers) is its own deliverable, reviewed
   before any code. Never audit and implement in one brief.
4. **A guard that can fail a write ⇒ list every writer it reaches.** Each writer is in scope or the guard is narrowed;
   "out of scope" needs reach evidence.
5. **Plan in a written document**, reviewed by Codex (tier complex), decided by the operator, then implemented.
6. **Pins:** write the input-shape table (shapes × code paths) first, one pin per cell; mutate the code to prove each
   pin fails. A killed mutant proves a pin bites, not that it covers the space.
7. **Measurements:** one-page design first (states, variants, controls, the claim each number proves), reviewed before
   code. Before any "does X help" test, write the hypothesis and its control; on "no effect" re-read the hypothesis.
8. **Smallest correct change.** Report unrelated findings; do not fix them unless scope is expanded.
9. **Verification is non-negotiable.** "Done" means the direct check and a surrounding test/build were re-run and the
   output shown; otherwise say UNVERIFIED. Prefer "the tests pass" over "the code looks right".
10. **Stop rule.** Third failed fix-verify cycle on one issue: stop, hand back output and hypothesis.
11. **Re-review cap: two rounds.** Round two ends with the remaining risk and whether it is a regression or
    pre-existing; the operator decides merge-with-recorded-gaps or continue. Pre-existing defects go to the register.
12. **Never** restart, deploy, push or change shared state unless the task authorizes it. Back up before destructive
    lab steps.

## 2. Briefs for agents and reviewers

- Open with a **hard-facts block**: what is live-mounted, what the harness actually gates, what is indexed, what each
  environment can and cannot reach. A reviewer must never be the first to state a fact the main agent had.
- Link actual files, diffs, tests and contracts. State only facts verified in this session; no guessed templates.
- Name the code-lookup rules (CodeGraph first, Serena LSP, grep for literals) and the production-bug rule.
- Delegate only bounded, independent work; integration, context-heavy edits and final judgment stay with the main
  agent.

## 3. Review route

| Tier (named in the brief) | Codex model | Use for |
|---|---|---|
| `TIER: complex` | `gpt-6-astra` | plans, structural or multi-package diffs, guards and invariants, data migrations, wire contracts |
| `TIER: regular` | `gpt-6.1-sol` | docs, tests, localized fixes, small follow-up rounds |

- Through the `codex-code-reviewer` agent; read-only sandbox; never repo-blind.
- The reviewer's first step is impact analysis; every report opens with **"## Impact checked"** (symbols, tool,
  callers/writers/readers found). A review without it is incomplete.
- Every finding is verified against the code before acting; wrong findings are rejected with a reason.
- Haiku never gates a structural diff. The fusion panel (repo-blind) only for a consequential choice that stays
  ambiguous after evidence; verify its claims locally.

## 4. Agents (`.claude/agents/`)

| Agent | Model | Tools | Role |
|---|---|---|---|
| `codex-code-reviewer` | opus (fallback review); Codex by tier | Bash, Grep, Read | plan and diff review via `codex exec -s read-only`; account fallback to `~/.codex-work`; self-review if Codex fails |
| `implementer` | opus (override to sonnet for routine work) | Bash, Read, Edit, Write, Grep, Glob | implements one reviewed design in its own worktree: impact first, shape table, mutation checks, `build.sh`, commit, never push/deploy |
| `explorer` | haiku | Bash (read-only), Grep, Glob, Read | lookups and enumerations with file:line evidence; CodeGraph first |

Built-ins: `Explore`, `Plan`, `general-purpose`. No global subagent model is set: an agent without `model:` inherits
the main model (Opus).

## 5. Verification commands

- Go: `bash build.sh --test ./path/...` (unit), `--test-integration`, `--test-e2e`; `--test-manual` local only. Never
  raw `go test`/`go build`. After a build run the binary's help for each changed mode; check the linker is LLD 20.
  `go vet` and staticcheck are not wired here.
- Sidecar (`vision_sidecar/README.md`, "Offline boundary checks" and "Lab-runtime test suite"): host pytest,
  `pyright --project vision_sidecar/pyrightconfig.lab.json`, `python3 -B vision_sidecar/vendor_tool.py verify`, the
  full unittest suite in the lab image. Always `python3 -B` (bytecode in `vendor/` = byte drift = dead workers).
- After a lab deploy: one retrieval per test dataset, then scan API and ingestor logs for `byte drift|traceback|panic`.

## 6. Repository boundary and state

- Production (`/home/jo/rf/ragflow_p1` and containers `ragflow_test`, `rf-mysql-1`, `rf-redis-1`, `qdrant`,
  `rf-minio-1`, …): read-only probes only, each under `timeout`. Never change code or data; never import or mount it
  in the lab.
- Production bugs found while porting: fix in the lab (pin + mutant, lab_change record) and record in
  `docs/develop/production_bug_register.md`, the only register. Production fixes are another session's job.
- Lab stack is in scope (`docker/compose.go-lab.yml`, `docker/compose.go-stack.yml`, `*-go` containers).
  `vision_sidecar/` is bind-mounted live: no running ingestion task while changing its files.
- State: ledger `docs/develop/go_migration_execution.md`, seam RFC `docs/develop/rfc_go_vision_seam.md`, audits
  `docs/develop/audits/`, contract `vision_sidecar/CANONICAL.md`, rebase invariants `docs/develop/go_lab_rebase_prompt.md`.
- Prior decisions: MemPalace (`mempalace search`), Codex rollouts in `~/.codex/sessions/`; verify against Git/source.
- Repository code rules (AGENTS.md): Go-only target except the retained `vision_sidecar`; deletion over shims; one
  implementation path; test tiers by build tag; shared DB schema reconciled by column set.

## 7. Context control

- One coherent change set per session or worktree; dependency-ordered phases; parallel agents only on disjoint files.
- `/clear` between phases, after writing a handoff brief (`.claude/session_brief_<date>.md`). `/compact` with a focus
  on long sessions. Wait for running background agents before `/clear`: their reports do not reach a new session.
- Read progressively; large logs through Headroom or retained files, not into the main context.

## 8. Hooks (`~/.claude/settings.json`)

| Event | Hook | Effect |
|---|---|---|
| SessionStart | `graph_first_reminder.sh` | code-discovery protocol (CodeGraph, MemPalace) |
| UserPromptSubmit | `operating_gates.sh` | the gates: plan + review, stop rule, fusion panel, "done" = re-run check |
| UserPromptSubmit | `codegraph prompt-hook` | injects graph context for the prompt |
| PreToolUse Bash | `rtk hook claude` | token-compressed shell output |
| PostToolUse Bash | `hr_compress.py` | Headroom compression of large output |
| Stop / PreCompact / SessionEnd | MemPalace hooks | session memory |
| SessionEnd | `mempalace_mine_settled.py` | mines finished transcripts only |
| StopFailure | `claude-auto-retry` | retries on overload/server errors |

The watermarks-remover plugin flags `model:` in agent files as a provenance mark; that is a false positive, do not
strip it.
