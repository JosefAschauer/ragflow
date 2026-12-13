# Handover 2026-12-13p (lab session): RC-650 X3 fold closed, X1a built, X1a diff review

This replaces 13o. The next free register number is still **RC-717**. The 12c rules still apply: scripted steps;
`python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13p: day 1, ok); Sonnet for coding
agents.

## State

| Unit | Branch / commit | State | Where |
|---|---|---|---|
| X3 admission | `rc650/x3` `1552e2d1df` + fix r1 `9f6c2f99fc` | Terra r1 SHIP WITH FIXES (F1 admit shapes, F2 dead `PLAN_MODULES` entry, F3 line ref) folded, lead-verified: 4/4 mutants killed, lab/host gates green. **Review closed.** Merges only with or after X5 (live-mounted sidecar; RUNNING-task check at merge). Before the merge: the full lab-runtime sidecar suite (`canonical_bootstrap.py` changed, every plan and admit worker loads it); register prose that cites the removed refusal (`production_bug_register.md` 7774, 11574, 11984, 13193), lead-owned | `build-wp17/rc650x3-evidence/`, review `review_terra_r1.md` there |
| X1a view + injections + P2 | **MERGED** to spike `7b7b8f712d` (`rc650/x1` `d865945b64` + L110 fix `96ee7514a3`) | lead-verified: gate go green on six packages and the pins, 22/22 mutants killed, table byte-identical to `audits/rc650_x1_pin_table.tsv`. Terra diff r1 SHIP WITH FIXES (F1 L110 count, folded; F2 NIT, a known limit of P2's discard rule: `v := CompileStore(de); _ = v`, `defer`/`go`, tuple assignment) | `build-wp17/rc650x1-evidence/`; `audits/rc650_x1a_review_terra_r1.md` |

## Next

1. On spike, run `bash build.sh --go` via `wp17run.sh build` into a topic bin, not the shared `bin`
   (`reference_lab_go_binary_deploy.md`). Run `--help` for the api and ingestor modes and check the selected `ld.lld`.
   Not yet observed. The unit gates ran on the identical tree (the merge adds no other commit).
2. Codex created an untracked `.serena/` in `/home/jo/rf/ragflow_go-rc650x1` during the diff review: never stage it.
3. X1b brief (pins only, integration tier on qdrant-go, one package per run):
   - P1.3 planted-row cells A2, A12, A16, A25, A28, A30, A36, A37, A54, B4, D7, D11. First build the cell table from
     the site table (`audits/rc650_engine_site_table_20261213.md` rows; the grep output is large, read the rows one by
     one): entry function, package, planted rows (a compiled row in the dataset's ChunkStore collection, a source row
     in the fork tenant collection by raw HTTP), assertion, killing mutant.
   - **Binding (Terra r1 brief review F1):** cell B4 carries the mutant `e5-swap` (`SourceEngine = CompileStore(eng)`,
     `Engine = eng`); P2 cannot see it.
   - P1.6 (vector-less insert through the view is `ErrStoreMissing`; after `CreateChunkStore` it is stored).
   - Templates: X4's `fork_compile_qdrant_integration_test.go` and `x4_gate.sh qdrant`.
4. Then X5 and X6 (after X1, X2, X4), with the bindings listed in 13o "Next" item 4. X5's brief must say where its view
   is built (R6) and add its rows to `internal/engine/testdata/compile_sites.tsv`; every later unit that adds or moves a
   site edits that table in its own commit.
5. X9 must merge before or with X5: after X1a, the NavService retrieval-side readers reach the compile store (empty
   for fork datasets until X5 writes rows).
6. Carried over from 13o item 5 unchanged.

## State notes

- Worktrees: `/home/jo/rf/ragflow_go-rc650x1` (new, codegraph init), `-rc650x2`, `-rc650x3`, `-rc650x4`. The X2 and X4
  worktrees are merged and removable. Still removable: `/home/jo/rf/ragflow_go-rc710`, branches `rc710/diag` and `rc710/fix`.
- Main checkout: `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` holds the operator's
  change and stays unstaged.
- Trial numbers (scripted steps):
  - X3 fix r1: about 20 tool calls, about 35 min, 0 STOPs.
  - X1a: about 40 tool calls, 3 `go` runs (2 intended RED stops), 22 mutants, no fix cycle.
  - Lead lesson: a fix-round brief must put the commit before the mutant step. The advisor caught that the X3 r1
    brief had them reversed, before it ran.
