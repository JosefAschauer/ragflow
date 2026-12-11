# U9 implementer brief (2026-12-11, lab session)

You implement U9 (pipeline preview kept, PLAN §1 D7) in the worktree `/home/jo/rf/ragflow_go-u9` on branch
`lab/u9-preview`. The spec is the reviewed design
`docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u9/design_u9.md` r2; read all of it first.
- Rulings R1-R10 are in §0, hard facts in §1, Go sites G1-G9 and S1-S16 in §2, tests in §3, pins and mutants in §4,
  web W1-W8 in §5, units and failure states in §6, verification in §7, records in §8.
- Supporting inputs: `inputs/u9/enum_facts.md` (§0a-§0c supersede the rows they name), `inputs/u9/c6_reach.md`,
  `review_u9design_sol_r1.md`.
- Repository rules: `.claude/CLAUDE.md` and `AGENTS.md`, covering Go tests, GORM, enterprise stubs and test tiers.

## Hard facts

Verified by the lead this session (2026-12-11):
- **Worktree base:** `1f9da99bb4`.
  - `git diff 3943bb65f5 HEAD -- internal web cmd` is empty, so the line numbers in design §1 and §2 hold.
  - The seam lines at HEAD are those in §2: `task/pipeline_executor.go:68,129,365,375,588,1591,1629`,
    `handler/agent.go:1167,1172,1548`, `handler/agent_component.go:166` and `service/bot.go:197`.
- **CodeGraph is indexed** in this worktree. For example, `codegraph callers IngestionPipelinePreviewEnabled` returns
  three callers. You have no Serena. Callback and value readers that CodeGraph misses need `git grep`, for example
  the readers of `GlobalMetadataKeys` and anything passed as a func value.
- **Stub files that must show no diff at the end:** `internal/handler/stub.go`, `internal/service/stub.go`,
  `internal/ingestion/task/stub.go`, `internal/ingestion/component/stub.go`,
  `internal/ingestion/component/chunker/stub.go`, `internal/ingestion/component/knowledge_compiler/wiki/stub.go`,
  and all of `web/src/ee-stub/`. The same holds for both `empty_scope_stub_test.go` files (R6). Prove it with
  `git diff --stat <base> -- <those paths>` in the summary.
- **Restore source:** `fc356f03d^` only, read with `git show fc356f03d^:<path>`. `551ef9272a` exists (U9-0). Never
  copy from `/home/jo/rf/ragflow_p1`.
- **Page-cap fixture (lead ruling).** `03_multipage.pdf` exists nowhere on this host: a full-disk `find` returned
  nothing, and it has no git history.
  - The test `TestExecute_DebugViaEntry_HonorsPagesCap_Integration` (`fc356f03d^:internal/ingestion/task/debug_pages_integration_test.go:127`)
    reads `internal/deepdoc/parser/pdf/testdata/pdfs/03_multipage.pdf`. That path is gitignored (`.gitignore:272`).
  - The cap is `debugPageCapPages = 2` (`fc356f03d^:…/task/pipeline_executor.go:1671`), so the fixture needs at least
    3 pages with a text layer.
  - Source: copy the tracked `internal/ingestion/forkrun/testdata/thirty-pages.pdf` to that path. It has 30 pages,
    md5 `473fcf510ac239fb888149736d7b9609`, and 31 `/Font` objects. Never stage the copy.
  - Record the source and md5 in `summary.txt`. If the test still SKIPs, or the capped and uncapped text lengths do
    not differ because the text layer is too thin, stop and report. Do not swap in another file without a ruling.
- **Evidence path:** `docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u9/res/`, wherever the design says
  `res/u9/`. `.txt` files there are not ignored (checked with `git check-ignore`); `*.log` is ignored.

Carried from the U8 brief (`inputs/u8/brief_u8_impl.md`), not re-verified this session beyond the mounts:
- **Go runner:**
  - Tests: `WT=/home/jo/rf/ragflow_go-u9 bash /home/jo/rf/ragflow_go-u9/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh test <go-lab-test args>`.
  - Build: `… wp17run.sh build --go`.
  - Never run raw `go test` or `go build`.
  - The source is mounted read-only, the runner has no network, and runs are serialised by a lock.
  - The mount points `.cache`, `internal/binding/cpp/cmake-build-release` and `deps/cl100k_base.tiktoken` exist and
    are gitignored (created this session).
  - Integration tier: `BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration"`; `build.sh` appends the tag to `cgo,static`. A
    bare `-tags integration` would replace `cgo,static`. Gate on the test's own `=== RUN` and `--- PASS` lines,
    because native tests in the same run may fail on unrelated absent testdata.
- **Mutants:**
  - Edit, run, then `git checkout --`; or overlay a mutated scratch copy read-only with
    `BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/<path>,readonly"`.
  - A `-run` filter that matches nothing still prints `ok`. Use `-v` with anchored real test names and quote the
    `=== RUN` and `--- FAIL`/`--- PASS` lines. Pin ids (P-H1, …) are not test names.
  - Run every mutant against the **final** pin set.
- **Web:**
  - `web/node_modules` is a symlink to `/home/jo/rf/ragflow-go-lab/web/deps-e0aeecf4/node_modules`. Its lockfile md5
    `e0aeecf4…` equals the worktree's (checked this session). It is gitignored; never stage it.
  - Run `npx jest … > f.txt 2>&1`; the full suite takes about 3 min.
  - The formatter is oxfmt (`npx oxfmt --check`) and the linter is `npx oxlint`, both judged by exit code.
  - Known-red list for the full suite: `inputs/u3/web_known_red_tag_v110.txt`; compare `file › test` lines.
  - tsc: before your first web edit, record the base with `npx tsc --noEmit > res/tsc_base.txt 2>&1`. Compare sorted
    error sets, not only the count.
  - Never `git stash`; the stash stack is shared.

## Order of work

1. **Impact analysis first.** Run `codegraph impact`/`callers` for every symbol you swap, add a sibling of, or
   restore next to: every §2 S-row symbol, `NewPipelineExecutor`, `loadDSLFromCanvas`, `GlobalMetadataKeys`,
   `readParserBinary`, `extractChatDebugFile`'s callees, and `AgentbotLogs`. Use `git grep` for func-value and
   callback sites. Your report needs an **"Impact checked"** section.
2. **Cite check.** The lead did not read the cites behind sol r1 F3, F5 and F7. Check them before relying on them:
   - `task/pipeline_executor.go:1441-1443` (P-T2's fixture premise);
   - the `fc356f03d^` log-sheet lines `:13` and `:64-84` and the deleted `constant.ts`/`interface.ts` fields (W1, W8);
   - `component/parser.go:161` (§7's no-VLM premise).

   Record each as holds or differs. If one differs, stop and report before building on it.
3. **Units, in this order** (design §6): U9-C, then U9-T with U9-0 right after G3 lands, then U9-H, U9-W and U9-V.
   - Each unit's failure state in §6 is a stop condition.
   - Add-on: no change to `detectFormat` without a lead ruling (U9-0).
   - Add-on: any edit to a shared upstream file beyond the §2 S-rows, the S10 `GlobalMetadataKeys` entry and W3/W5/W7
     is a stop-and-report (R10).
4. **Mutants:** every row of §4 and the §5 web mutants. Keep a pin × mutant table in `res/`.
   - A pin with no red mutant does not count.
   - P-T6 is the declared exception: it has no U9 mutant; say so.
5. **U9-V (§7), your share:**
   - The eight package runs, the integration page-cap PASS, and `test ./...`, with ok-package and FAIL-line counts.
   - `build --go`, the binary's sha256, LLD 20, and help for `--api`, `--admin`, `--ingestor` and `--syncer`.
   - The web jest scopes, the full suite against the known-red list, the tsc set compare, and oxfmt/oxlint on the
     changed files.
6. **Rebase prompt (§8, your share):** in `docs/develop/go_lab_rebase_prompt.md`:
   - the "D7 Pipeline preview (U9)" line after the D7 Timeline block (~5044);
   - one bullet per seam in the Seams list (~5227-5260), naming the lab symbol or "kept stub call";
   - deferred refusals (e) built-in pipeline preview and (f) preview and orchestrator runs of a mixed canvas (~5219);
   - the F4 facts (version cap, `release=false`, the latest version at execution) and the R1 Run-button divergence;
   - the ee-build note.

   Also list, by grep, every L-section that names a path U9 changes. That list goes in your report for the verifier.

## Ownership

- **You:** the code, tests, mutants, Go and web verification, and the rebase-prompt amendment.
- **The lead:** the deploy, the §7 runtime probe (steps 1-7), the PLAN U9 row, the ledger and the register. Do not
  touch `PLAN.md`, the ledger or `production_bug_register.md`.

## Commits

- A commit series on `lab/u9-preview`, one commit per unit (U9-C, U9-T, U9-H, U9-W). The last commit carries U9-V's
  evidence, the rebase-prompt amendment and this brief. Message form: `feat(wp17): U9-<x> <what> (D7 preview)`.
- Stage paths explicitly; never `git add -A` or `.`. Never stage `.codegraph/`, `.serena/`, `web/node_modules`, the
  fixture copy or the mount points.
- End every message with:
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3
  ```

## Out of scope

- Deploy, merge and push; the main checkout `/home/jo/rf/ragflow_go`; `vision_sidecar/`; lab containers; and the
  production fork.
- Any stub file. RC-646's decoder: P-S1 pins only the gate.

## Stop conditions

- The §6 failure states, the two add-ons in step 3, and the fixture rule above.
- A non-U9 upstream test goes red. No fixture edit in an upstream test file.
- The web full suite has a red outside the known-red list.
- Three failed fix-verify cycles on one issue.

Report each stop or failure as **UNIT / VERDICT / REASON / EVIDENCE (file:line or command output) / SCOPE**.

## Report

Write `res/report_impl.md`, plus `res/summary.txt` modelled on `inputs/u7/res/summary.txt`, and return a short
version. Include:
- the commit ids;
- the cite-check results;
- per-package results and the integration PASS line;
- the pin × mutant table with the quoted lines;
- the `./...` counts;
- the sha256, the LLD version and the help results;
- the jest counts, the red-set compare, the tsc compare and the lint exit codes;
- the stub no-diff proof;
- the fixture source and md5;
- U9-0's `detect_format.md` verdict;
- Impact checked;
- the L-section list;
- each deviation from the design, with its reason.
