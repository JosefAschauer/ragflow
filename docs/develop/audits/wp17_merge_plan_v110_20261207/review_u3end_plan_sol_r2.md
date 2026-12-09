# Review: U3-end plan rev 2 (`inputs/u3/u3_end_plan.md`, commit a9e938023), round 2 of 2 (final)

Reviewer: codex gpt-6.2-sol (profile: default), via Codex 0.175.0, `codex exec -s read-only`. TIER: regular. The reviewing
agent re-checked every finding at the code. It also changed one status: F7 is PARTLY, where Codex has RESOLVED. Where
the agent's severity differs from Codex's, both are given.

Worktree check after the run: `git --no-optional-locks -C /home/jo/rf/ragflow_go-wp17 diff --quiet` rc 0, and
`write-tree` = `a8806fc13`. The main checkout is unchanged apart from `inputs/u3/u3_end_a2.md`, which is untracked and
was created at 08:44:59. That is the lead's A2 sweep output; Codex only read the plan line that names it.

## Impact checked

- CodeGraph is initialized in the main checkout. Codex ran impact, callers and callees on `InitQueryBuilder`,
  `GetQueryBuilder`, `UpdateForkDocument` and `parseArgsFrom`. The index lacks the RV-4 test and the shell functions,
  so shell and Python were traced by literal `git grep` and `git show a8806fc13:<path>`.
- Runner chain, read at `a8806fc13`:
  - `inputs/u3/wp17run.sh:22-38`: `build` runs `bash build.sh "$@"` in the builder (`--network none`, `GOPROXY=off`).
  - `build.sh:2504-2511`: `main` passes every argument except `--strip`.
  - `build.sh:2559-2589`: the `--test-integration-go`, `--test-e2e` and `--test-manual` branches call
    `run_go_tests_tagged <tag> "${args[@]:1}"` only.
  - `build.sh:2341-2357`: `run_go_tests_tagged` runs `go test -tags "<tag> static" -count=1 "$@"`. No
    `run_native_tests` call follows; only `--test` (`:2258`) and `--test-integration` (`:2557`) add one.
- Validator chain:
  - `vision_sidecar/lab_imports.py:36-38`: `activate` calls `vendor_tool.verify(VENDOR, manifest)`.
  - `vendor_tool.py:243-264`: `verify` checks the file set, then `bytes` and `sha256` per entry, then the AST
    dependency closure.
  - `canonical_validate.py:234-251`: hashes the manifest as provenance only. `internal/forkquery/worker/process.go:46`
    carries it as `json.RawMessage`. No Go code compares it with a pinned value, and nothing checks a signature.
  - The refusal site is `vendor/api/utils/validation_utils.py:730`. `check_routes` and `EXTRACTED` pin only the
    route functions and the helpers in `api_utils.py` and `document_api.py`.
- Ingestor mounts: `docker/compose.go-app.yml:161-168` matches A4's list. The x-app anchor (`:16-22`) adds tmpfs `/tmp`;
  the document package uses no `TempDir`.
- Server help path: `cmd/ragflow_server.go:109-129` removes `-h` and `--help`, then runs `app.Parse` on the remaining
  arguments before the help return (`main`, `:359-366`).

## F1-F12 status

| Finding | Status | Evidence |
|---|---|---|
| F1 B3 native step | RESOLVED | `build.sh:2559-2589,2341-2357`: the tagged flags reach `run_go_tests_tagged` with `./... -run '^$' -exec /bin/true` and run no native step. `wp17run.sh:38` forwards the arguments unchanged. |
| F2 A5 vs ruling | PARTLY | The ruled 4a/4d criteria are restored (`u3_end_plan.md:92`). The recomputed scope does not match the baseline's definition; see N2. |
| F3 freeze binding | PARTLY | B0 checks untracked files, A5 and A3 run last, freezes are numbered and B6 re-runs oxfmt and oxlint (`:78-81,94,100`). A4's evidence has no carry: A4 runs in parallel with A1/A2/A6, before A5/A3, and an A3 NEEDS-FIX or A1 fix re-runs only "A5 and A3" (`:80,90`). No B unit re-runs the validator tests, and B4 skips them (`FORK_VALIDATE_*` unset). |
| F4 MySQL reach | PARTLY | §0 and B4 preflight are fixed (`:26-31,98`). The rc-3 failure state misses a cleanup failure on a red run; see N4. |
| F5 A4 mounts | RESOLVED | `u3_end_plan.md:91` against `compose.go-app.yml:161-168`: all six `.runtime/vision` binds, `vendor/conf` and `vendor/rag/prompts` at the `/lab-assets` targets, no eval-store or secrets, and the test binary as `--entrypoint`. |
| F6 A4 drift mutant | PARTLY | Overlaying the manifest is the right approach. "Digest updated" alone fails `verify` with `Byte drift`; see N3. |
| F7 A3 MOVED | PARTLY (agent; Codex: RESOLVED) | Tree-wide conservation is still vacuous for common lines. `if err != nil {` counts 18237 at HEAD, 17692 at the tag and 20307 at `a8806fc13` (`git grep -F … -- '*.go' \| wc -l`). The merged total exceeds HEAD for any line the tag or the lab adds elsewhere. "The files whose count rose are named" is a mechanical listing, not evidence that the drop moved. See N6. |
| F8 B6/C1/C2 carries | RESOLVED | `:100-102`: B6 runs unconditionally, C1 has a named-path carry, and C2 has a failure state. |
| F9 package inventory | PARTLY | B2 uses `./...`. B4's `git ls-files` list includes packages that do not build under its tags; see N5. |
| F10 B5 | RESOLVED (agent; Codex: PARTLY) | `--chatter`, `timeout 60`, a control-derived exit code and a negative control are all present (`:99`). The control is not vacuous at `a8806fc13`, because `app.Parse` runs before the help return (`ragflow_server.go:126`). The cell-shape point is N7 (NIT). |
| F11 R36, R-list | RESOLVED | A6 (`:93`), the C1 disposition list (`:101`) and §3 rows `:135-136`. |
| F12 NITs | RESOLVED | `:88` records the pin form that landed; `:90` names the `hunks.tsv` source in the TSV header. |

## New findings (introduced by rev 2)

### N1 — A0 / B0 porcelain allowlist
- UNIT: A0, B0 (and every B unit's start/end re-check, C1 carry, C2)
- VERDICT: BLOCKER. The failure is fail-closed: A0 stops on a clean tree.
- REASON: `git status --porcelain --untracked-files=all` also lists index-vs-HEAD changes. The uncommitted merge has
  3,623 staged entries, so the condition "lists only `.codegraph/` and `.serena/`" can never hold.
- EVIDENCE: `u3_end_plan.md:87,94`. Running the command in the worktree gives 2164 `M `, 1206 `A `, 131 `R `,
  122 `D ` and 3 `??` entries: `.codegraph` 1 and `.serena` 2. VERIFIED.
- SCOPE: §2 A0/B0 text only. Apply the allowlist to the `??` lines, for example
  `git ls-files -o --exclude-standard` ⊆ `.codegraph/**`, `.serena/**`. Keep `git diff --quiet` and the tree-id checks.

### N2 — A5 oxfmt scope is not the baseline's
- UNIT: A5, and B6 (which repeats A5's commands)
- VERDICT: CHANGE
- REASON: The baseline's 936 files are the `.ts`/`.tsx` subset: 300 `.ts` and 636 `.tsx` from the AMR diff
  `72032afa8..d2e4d21b2 -- web/src`. Rev 2's selector has no extension filter. It gives 967 paths on the baseline tree
  (2 css, 3 less, 1 png, 25 svg added) and 1014 at `a8806fc13`, against 983 with the filter. The diff output is also
  repo-relative (`web/src/…`), while the command runs in `web/`, which expects `src/…`. A widened scope can report
  unformatted files outside the ruled subset, or fail on non-source files.
- EVIDENCE: `u3_end_plan.md:92`; `build-wp17/u3-work/l7/lead/oxfmt_base.log` (scope list starts `src/…`, ends "936
  files"); `git diff --name-only --diff-filter=AMR 72032afa8 d2e4d21b2 -- web/src`, counted by extension. VERIFIED.
- SCOPE: A5 row. Use `git diff --name-only --relative=web/ --diff-filter=AMR 72032afa8 -- 'web/src/*.ts' 'web/src/*.tsx'`,
  or an equivalent filter. As a control, the same selector against `d2e4d21b2` must reproduce the 936 files.

### N3 — A4 mutant manifest needs `bytes` too
- UNIT: A4 step (4)
- VERDICT: CHANGE. The failure is fail-closed: the kill criterion would catch it as a drift kill. It still costs a
  failed cycle.
- REASON: `verify` rejects an entry whose `len(blob) != entry["bytes"]` as well as a mismatched `sha256`. A mutant
  that changes the length fails with "digest updated" alone. Codex probed this in memory: the mutation took the file
  from 65,992 to 66,022 bytes, gave `Byte drift` with only the digest updated, and passed once `bytes` was updated too.
  The manifest itself is not pinned anywhere, so overlaying it is valid. The mutant must also leave the file's imports
  unchanged, or the dependency closure check fails.
- EVIDENCE: `vendor_tool.py:257-263`; `lab_imports.py:37-38`; `canonical_validate.py:248-251` (provenance only).
  VERIFIED.
- SCOPE: A4 step (4) text: "`sha256` and `bytes` updated; imports unchanged".

### N4 — B4 rc-3 branch misses a cleanup failure on a red run
- UNIT: B4
- VERDICT: CHANGE. The failure is fail-open: an orphaned database or user goes unreported.
- REASON: `cleanup` sets rc 3 only when the test rc is 0 (`[ "$rc" = 0 ] && rc=3`). B4 always runs with a non-zero
  rc, because the MySQL runner goes through `build.sh --test`, whose `run_native_tests` under `integration` produces
  the ruled `TestDLA*` fixture red. So rc 3 can never appear in B4. The only signal is the stderr line
  `lab mysql: cleanup FAILED, NOT removed:`.
- EVIDENCE: `a8806fc13:docker/go-lab-mysql-it.sh:43-49,70-73`; `build.sh:2254-2258`; `u3_end_plan.md:98`. VERIFIED.
- SCOPE: B4 failure state. Grep the log for `cleanup FAILED` and require the `removed what the run created` line,
  whatever the rc.

### N5 — B4 package list includes packages that do not build under `integration`
- UNIT: B4
- VERDICT: BLOCKER (Codex: BLOCKER). The failure is fail-closed: it produces a red outside the ruled set on a clean
  tree.
- REASON: The list is every directory with a tracked `_test.go`, 193 at `a8806fc13`. Three of those directories have
  no Go file that builds under `cgo,static,integration`:
  - `docs/develop/audits/vision_critical_path_20261018/s3b` (`//go:build s3b_classify`)
  - `internal/deepdoc/parser/pdf/table/parity` (`manual` only)
  - `test/e2e/opengauss` (`e2e` only)

  `./...` drops such packages silently. Naming them explicitly makes `go test` report a "build constraints exclude
  all Go files" setup failure. Comparing the list's length with B2's package lines cannot prove which packages ran:
  B2's `./...` set is built under different tags and includes packages without tests.
- EVIDENCE: `u3_end_plan.md:98`; `git ls-tree -r a8806fc13` together with the first `//go:build` line of each file in
  the three directories. VERIFIED. The exact `go test` message is SUSPECTED; no run was allowed.
- SCOPE: B4's package-list method. Drop every directory with no Go file buildable under `integration` by a scripted
  build-tag check, with each dropped directory and its tag logged, or use `./...` minus `test/api`. Replace the length
  comparison with a per-package check: every listed package has exactly one `ok`/`FAIL`/`no test files` line.

### N6 — A3 MOVED: tie the gain to a parent-independent increase
- UNIT: A3 step (3)
- VERDICT: CHANGE. The failure is fail-open: a dropped common line, such as an error check, is classed MOVED.
- REASON: See F7 above. The tag's and the lab's additions dominate the tree-wide count for any common line, so the
  conservation clause always passes.
- EVIDENCE: the counts in F7; `u3_end_plan.md:90`. VERIFIED.
- SCOPE: the join script's MOVED rule. A gaining file counts only by
  `gain_f = merged_f − max(HEAD_f, tag_f) > 0`. MOVED holds only if Σ gain_f ≥ the row's drop, with those files
  named; otherwise the row is RESIDUAL.

### N7 — B5 negative control shape
- UNIT: B5
- VERDICT: NIT
- REASON: The control runs without `--help`, while every cell uses `--help`. It proves that parsing works on a
  different invocation shape, and it is the one call that can start a server (bounded by `timeout 60` and `--network
  none`). With `<compose line> --help --bogus-flag`, the control would match the cells and never start the server.
  Today the two shapes behave the same, because `app.Parse` runs before the help return (`ragflow_server.go:126`).
- EVIDENCE: `u3_end_plan.md:99`; `cmd/ragflow_server.go:109-129,359-366`. VERIFIED.
- SCOPE: B5 negative-control text.

## Verdict

ACCEPT-WITH-FIXES. Round 2 was the last authorized round.
- **Fixes N1-N6:** all are local text edits to rows A0/B0, A3, A4, A5 and B4, and none reopens a PLAN §8 ruling.
  The lead can verify each at the cited lines without a third review round.
- **The two blockers:** N1 and N5 fail closed. A0 or B4 would stop on a clean tree; neither would pass a bad one.
- **Fail-open defects:** N4 (an unreported orphaned DB or user), N6 (a vacuous MOVED class) and the F3 remainder (the
  A4 evidence carry). These are the ones to apply before running the units.
- **Remaining risk:**
  - Regression (introduced by rev 2): N1, N2, N3, N4, N5, N7.
  - Carried from rev 1, not closed: F3 (A4 carry) and F7 (MOVED).
  - Pre-existing and outside this plan:
    - The runners mount worktree files rather than the index.
    - The MySQL tier always runs the native fixture red, which makes rc useless as a signal.
    - The un-swept integration directories for default-host dials (r1 F4 SUSPECTED gap).
- **Not verified:** none of the runtime gates were run.
