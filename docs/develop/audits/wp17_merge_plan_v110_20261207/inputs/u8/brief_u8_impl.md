# U8 implementer brief (2026-12-10, lab session)

You implement U8 (the Timeline compile kind is kept, PLAN §1 D7) in the worktree `/home/jo/rf/ragflow_go-u8`, on
branch `lab/u8-timeline`. The reviewed design is
`docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u8/design_u8.md` r2. Read all of it first; it is the spec.
The repository rules are `.claude/CLAUDE.md` and `AGENTS.md` (Go-test, GORM, enterprise-stub and test-tier rules).

## Hard facts (lead-verified this session, 2026-12-10)

- **Worktree:**
  - Base `ae93721420`. `git diff a21c3efdb0 HEAD -- internal web cmd` is empty, so design §1's line numbers hold.
  - CodeGraph is indexed (`codegraph query KindToVariant` → `common/types.go:319`). Serena is the LSP for callbacks.
- **Seam reads** (`git grep`, non-test): exactly the 11 call sites in design §2, plus the kept
  `compilation_template_service.go:306` `additionalBuiltinTemplates()` call. The seven stub files
  (`common/stub.go`, `structure/stub.go`, `dataset_log_kinds_stub.go`, `service/dataset/compilation_kinds_stub.go`,
  `service/datasetartifact/stub.go`, `service/stub.go`) must show **no diff** at the end.
- **Restore sources exist:** `18a0b0b4f^` (Go) and `998096ce38^` (web). For a whole file, use
  `git show <rev>:<path>`. Never copy from `/home/jo/rf/ragflow_p1`; it is read-only, and the design picks the
  upstream parent as the source.
- **Go tests run only through the runner:**
  `WT=/home/jo/rf/ragflow_go-u8 bash /home/jo/rf/ragflow_go-u8/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh test <go-lab-test args>`.
  - Build: `… wp17run.sh build --go`.
  - Never use raw `go test` or `go build`. The runner passes `--test` to `build.sh`, and takes a lock, so runs are
    serialised.
  - The source is mounted **read-only**, and the runner has **no network**.
  - The mount points `.cache`, `internal/binding/cpp/cmake-build-release` and `deps/cl100k_base.tiktoken` already
    exist. They are gitignored.
- **Mutants:**
  - Either edit the file, run, and `git checkout --` it, or overlay a mutated copy from your scratch directory with
    `BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/<path>,readonly"`.
  - **A `-run` filter that matches nothing still prints `ok`.** Use `-v` with anchored real test names, and quote the
    `=== RUN` and `--- FAIL`/`--- PASS` lines.
  - Pin ids (P1…) are not test names.
- **Web:**
  - `web/node_modules` is a symlink to `/home/jo/rf/ragflow-go-lab/web/deps-e0aeecf4/node_modules`, whose lockfile
    md5 `e0aeecf4…` matches. It is gitignored; never stage it.
  - Jest writes to stderr, so capture with `npx jest … > f.txt 2>&1`. The full suite takes about 3 min.
  - The formatter is **oxfmt** (`npx oxfmt --check <files>`), not prettier, and the linter is `npx oxlint <files>`.
    Judge both by exit code.
  - Known-red list for the full suite: `inputs/u3/web_known_red_tag_v110.txt` (32 lines). U7 compared its red set as
    `file › test` lines.
  - tsc: U7 measured 69 errors on base. Measure the base yourself at `ae93721420` by running
    `npx tsc --noEmit > res/tsc_base.txt 2>&1` before your first web edit. Never use `git stash`; the stash stack is
    shared. Compare **sorted error sets**, not only the count.
- **Evidence:**
  - Write it under `docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u8/res/` as `.txt` files; `*.log` is
    gitignored.
  - Use `inputs/u7/res/summary.txt` as the model for a `summary.txt`.
- **Lab runtime:** the qdrant engine cannot compile or read structure kinds (RC-644, pre-existing). A timeline
  compile and the X6 view are UNVERIFIED in the lab by design. Do not try to prove them at runtime.

## Order of work

1. **Impact analysis first:** `codegraph impact`/`callers` for every symbol you change or add a sibling of
   (`KindToVariant`, `KindToTaskType`, `validateAndCorrectChain`, `structure.Run`, `normalizeTaskType`,
   `normalizeCompilationKind`, `compilationStatusEntryMatches`, `resolveDatasetStructureKind`,
   `loadBuiltinTemplates`), and Serena `find_referencing_symbols` where values are passed as callbacks. Your report
   needs an **"Impact checked"** section.
2. **Go:** G1-G5 and the 11 swaps (design §2), the §3 test ruling (exactly the four listed test edits; no other
   upstream test or fixture edit), and the restored tests plus P1-P8 (§4).
   - Run the seven packages in design §6 one by one.
3. **Go mutants:** run every mutant in §4 against the **final** pin set and record a pin × mutant table.
   - **P7:** if the G1a `:331` revert leaves it green, find a converter mutant that turns it red (for example the
     kind → `compile_kwd` mapping it exercises) and record it. A pin with no red mutant does not count.
4. **Go surround:**
   - `wp17run.sh test ./...`: exit 0, with the ok-package and FAIL-line counts.
   - `wp17run.sh build --go`, the `ld.lld` version of the binary (LLD 20), and `--help` for `--api`, `--admin`,
     `--ingestor` and `--syncer` (help via `--entrypoint` in the app image, or run the binary directly as U7 did).
   - Record the binary sha256.
5. **Web:** W1-W8 and the W pin with the W3 trace-kind hook test (§5), then the seven §5 mutants, each red, then
   reverted.
   - Run jest on `components/structure-graph`, `pages/dataset/compilation` and `locales`, then the full suite against
     the known-red list (no new reds, none missing).
   - Then the tsc set compare, and oxfmt and oxlint on the changed files.
6. **Rebase prompt** (design §7): the D7 Timeline line after the DingTalk bullet (`docs/develop/go_lab_rebase_prompt.md`
   ~5022) and one seams bullet per seam (~5180-5203 list).
   - Name the lab symbol read at each call site. Say that the stubs stay byte-identical, six are now unread, and
     `additionalBuiltinTemplates` is still called and returns none.
   - Also list, by grep, every L-section that names a file U8 changes; put the list in your report for the
     verifier.

## Commit

- One code commit on `lab/u8-timeline`: code, tests, the rebase-prompt amendment, this brief and `res/` evidence.
  - Stage paths explicitly; never `git add -A` or `.`.
  - Do not stage `.codegraph/`, `.serena/` or `web/node_modules`.
  - The message is `feat(wp17): U8 timeline compile kind kept (D7)` with a short body, ending with:
    ```
    Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
    Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3
    ```
- The lead does the PLAN-row amendment and the records commit. Do not touch `PLAN.md`, the ledger or the register.

## Out of scope

- Deploy, merge, push, the main checkout `/home/jo/rf/ragflow_go`, `vision_sidecar/`, lab containers and the
  production fork.
- Any stub file, and any fix to RC-644's gate.

## Stop conditions (design §8)

- Compile drift restoring `dropIsolatedTimelineEntities`: fix it in the lab file only. If it needs a shared-helper
  change, stop and report.
- A non-U8 upstream test goes red: stop and report. No fixture edits beyond §3.
- The web full suite has a red outside the 32-line list: stop and report.
- Three failed fix-verify cycles on one issue: stop and report.

Report each stop or failure as **UNIT / VERDICT / REASON / EVIDENCE (file:line or command output) / SCOPE**.

## Report

Write it to `res/report_impl.md` and return a short version. Include:
- the commit id;
- per-package test results;
- the pin × mutant table, with quoted RUN/FAIL lines in `res/`;
- `./...` counts;
- the binary sha256, the LLD version and the help results;
- the web jest counts and red-set compare, the tsc compare and the lint exit codes;
- Impact checked;
- the L-section list;
- deviations from the design, each with its reason.
