# Review: U3-end plan rev 1 (`inputs/u3/u3_end_plan.md`, commit 0e71493eb), round 1 of 2

Reviewer: codex gpt-6.2-sol (profile: default), via Codex 0.175.0, `codex exec -s read-only`. Every finding below was
re-checked against the code by the reviewing agent; findings the agent found are merged in and marked. Severity is the
agent's after verification (where it differs from Codex, both are given). TIER: regular.

Worktree check after the run: `git --no-optional-locks -C /home/jo/rf/ragflow_go-wp17 diff --quiet` rc 0 and
`diff --cached --quiet a8806fc13` rc 0 (index == a8806fc13). Main checkout status is unchanged (` M AGENTS.md`, `.codegraph/`, `.serena/`).

## Impact checked

- CodeGraph is initialized in the main checkout (`/home/jo/rf/ragflow_go`). Every claim was re-read at `a8806fc13` with
  `git show`/`git grep`.
- `codegraph callers InitQueryBuilder` returns `InitQueryBuilderFromTokenizer` (query_builder.go:99) and
  `newSearchIntegrationFixture` (dataset/search_integration_test.go:146). This matches plan §4, apart from the
  opengauss integration test, which the main index does not list but `git grep` finds at the worktree.
- `codegraph callers GetQueryBuilder` lists 15 callers, among them `service/memory.go:1524`, `service/citation.go:65` and the
  nlp retrieval tests. They read the global only, so A1's child-process design does not reach them (the parent
  never touches the global). VERIFIED at `a8806fc13:internal/service/nlp/query_builder.go:75-106`.
- Codex also ran impact/callers on the chunk writer, the document PATCH, the validator, the retrieval owners, the CLI parser and the named gate
  tests. The main index lacks the RV-4 refusal test, the three C46 wire tests and `setAssistantDisplay`; all three
  are present at `a8806fc13`.
- Runner chain, read at `a8806fc13`: `wp17run.sh test` → `docker/go-lab-test.sh:39` (`build.sh --test "$@"`) →
  `build.sh:2240-2259` `run_go_tests` (`go test -tags cgo,static$EXTRA -count=1 "$@"`, then `run_native_tests` with
  no forwarded args, `build.sh:2268-2275`). `wp17run.sh mysql` → `docker/go-lab-mysql-it.sh` → go-lab-test.sh with
  `RAGFLOW_GO_TAGS=integration`, network `ragflow-go-lab_qdrant-go-private`. `wp17run.sh build` → `build.sh "$@"`
  (any `--test-*` entry point).
- Validator chain: `fork_document_update_integration_test.go:20-33` starts `<python> -B <sidecar>/canonical_validate.py`
  with `Env PATH=/usr/bin:/bin` and `Dir sidecar`. `canonical_validate.py:228-243` calls `lab_imports.activate(resource_base="/lab-assets")`,
  which runs `vendor_tool.verify(VENDOR, manifest)` at `lab_imports.py:36-38`.
- `vision_sidecar` has the same tree id at HEAD, the main checkout and `a8806fc13` (`60d00eb62…`).

## Findings

### F1 — B3 · BLOCKER (Codex: BLOCKER)
- UNIT: B3
- VERDICT: BLOCKER
- REASON: The pass criterion "no FAIL" cannot hold, and the fallback contradicts the ruling. `-exec /bin/true` does
  pass through to the first `go test`. After it, `run_go_tests` always runs `run_native_tests`, which uses the extra tag
  but neither `-run` nor `-exec`. So the `deepdoc/native` tests really execute, and under `integration` and `manual`
  they produce the known fixture FAILs. A clean tree therefore reads as a "compile error" and is sent to Phase A. The
  fallback also accepts `test/api` login reds, but PLAN §8 3a allows the `deepdoc/native` fixture as the only red.
- EVIDENCE: `a8806fc13:build.sh:2254-2259,2268-2275` and `docker/go-lab-test.sh:39`. The fixture FAIL signature is in
  `build-wp17/u3-work/l4/lead_final_tag_integration.log:39-58` (`--- FAIL: TestDLARealEnPaperMatchesGolden`,
  `TestDLAIntegration/...`). `test/api/main_test.go:27-38` makes TestMain exit 1 on a login failure. See also `PLAN.md` §8 "3a and 3b".
- SCOPE: B3's invocation and pass check only. Use `wp17run.sh build --test-integration-go|--test-manual|--test-e2e
  ./... -run '^$' -exec /bin/true`: `build.sh:2559-2589` dispatches these to `run_go_tests_tagged` alone, which
  forwards the args, so no native run follows and no TestMain runs. The pass check is then rc 0 and no `FAIL`/`[build failed]` line per
  tag. Drop the `test/api` allowance. If the `--test` form is kept, the criterion must be the ruled red set (the native
  fixture only).

### F2 — A5 · BLOCKER (Codex: BLOCKER)
- UNIT: A5
- VERDICT: BLOCKER (contradicts a binding ruling)
- REASON: A5 replaces both ruled web criteria with "⊆ HEAD ∪ tag". PLAN §8 rules 4a as a subset of the d2e4d21b2 baseline
  (`instance-name-section.tsx`) and 4d as rc 0. For 4d the change only weakens the gate: oxlint over `src` already
  ended rc 0 on an earlier U3 tree. For 4a a `src`-wide baseline may be needed, but that is a change to the ruling and
  belongs in PLAN §8 (lead/advisor), not in a unit row.
- EVIDENCE: `u3_end_plan.md:70,95,98` against `PLAN.md` §8 "Pass criteria" 4a/4d.
  `build-wp17/u3-work/l7/r2c/oxlint_src.log` (last line `oxlint rc=0`, scope `src`).
- SCOPE: A5's criterion and §3 rows 4a/4d. Keep 4d at rc 0. Either keep 4a as ruled or record an amended 4a in PLAN §8
  first; the HEAD/tag runs stay as diagnostics.

### F3 — B0 / A1-A5 ordering · BLOCKER (Codex: CHANGE)
- UNIT: B0, with A1, A3, A4, A5
- VERDICT: BLOCKER
- REASON: Nothing ties the gate results to T, for three reasons.
  (a) The runners mount the worktree filesystem, not T (`go-lab-test.sh:25`, `wp17run.sh:26`). B0 checks only
  `git diff --quiet`, which ignores untracked files. A1 adds a new test file, and no unit says to stage it. B2 can
  therefore pass with the C45-init pin while T and the merge commit lack it. The reverse also holds for any untracked
  non-doc file.
  (b) A1-A5 are declared parallel and independent. Yet A3 runs "on the A-final tree" and A2/A3 can stage code fixes.
  A5 can reformat web files, and lab-added lines in those files feed A3's counts (A3 reads the worktree files,
  `dropped_lines.py:42-43`). A4's and A5's evidence can predate a later A-phase change. B6 re-runs only jest, tsc and
  vite, never oxfmt or oxlint.
  (c) A re-freeze after a Phase B failure cannot reuse `refs/wp17/u3-end-code`: the §0 recipe uses a create-only `update-ref <ref> <sha> ""`.
- EVIDENCE: `u3_end_plan.md:15,57-59,66-71`; `a8806fc13:docker/go-lab-test.sh:25`;
  `inputs/u3/wp17run.sh:26`; `inputs/dropped_lines.py:42-43`.
- SCOPE: B0 and the Phase A completion rule. B0 also requires `git ls-files -o --exclude-standard` to be only `.codegraph/`
  and `.serena/`, and every A-unit file to appear in `git ls-tree -r T`. A3's final run and A4/A5's gate runs either
  happen after every other A change has settled, or happen again at B0 with `git diff --quiet <their run tree> T`
  as their carry. Each freeze gets its own ref name, or a checked `update-ref <ref> <new> <old>`.

### F4 — B4 · CHANGE (Codex: BLOCKER)
- UNIT: B4 (and plan §0)
- VERDICT: CHANGE. The agent downgraded it: the lab stack is in scope for writes (project CLAUDE.md "Boundary"), and
  this runner is the established MySQL-tier route from layer 4. The plan's description of it is what is wrong.
- REASON: §0 says the test runner is `--network none` at every tag and "nothing here talks to the live lab DB". B4's
  runner does neither. It runs root `docker exec` DDL in the live `ragflow-go-stack-mysql-go-1` (CREATE/DROP of a
  throwaway database and user, plus grants) and joins `ragflow-go-lab_qdrant-go-private`, the network of the live
  `qdrant-go`. The integration tests that dial `http://qdrant-go:6333` are env-gated and skip when
  `QDRANT_CONFORMANCE_*` is unset (VERIFIED for 4 files). Running it repository-wide (40 integration dirs) is new reach
  compared with the earlier per-package runs. B4 also has no failure state for the runner's rc 3 ("cleanup FAILED,
  NOT removed").
- EVIDENCE: `a8806fc13:docker/go-lab-mysql-it.sh:20-30,33-73`; `u3_end_plan.md:16-17,22-23,75`;
  `a8806fc13:internal/engine/qdrant/conformance_integration_test.go:54-56`, `textvectors_integration_test.go:23-25`,
  `ingestion/forkrun/vision_lifecycle_integration_test.go:33-35`, `service/dataset/fork_vision_settings_integration_test.go:56-58`,
  `ingestion/mediacache/store_integration_test.go:58-60`.
- SCOPE: plan §0 and B4. State B4's exact reach. Add a preflight: no RUNNING ingestion task, and `BUILDER_EXTRA`
  carries no `QDRANT_CONFORMANCE_*`, `RAGFLOW_TEST_KVROCKS_ADDR` or `FORK_VALIDATE_*`. Add an rc-3 failure state
  (orphaned DB/user: remove by name, report). Not checked here: a sweep of the remaining integration dirs for
  default-host dials that are not env-gated (SUSPECTED gap, not a found defect).

### F5 — A4 container recipe · CHANGE (Codex: BLOCKER)
- UNIT: A4
- VERDICT: CHANGE
- REASON: Three gaps.
  (a) `--volumes-from ragflow-go-app-ingestor-1` brings in the whole ingestor mount set, not "/lab-python only". That
  includes the read-write live eval store (`/ragflow-go/eval-store`) and secrets (`/run/secrets/image-model-api-key`).
  (b) The validator also needs `/lab-assets`: `activate(resource_base="/lab-assets")` refuses any other base, and
  `/lab-assets/conf` and `/lab-assets/rag/prompts` are main-checkout paths. Today that is harmless, because the sidecar
  tree is identical, but the recipe's "only /lab-python" is wrong.
  (c) The compiled `/build/tmp/doc_it.test` lives in the builder's `build-wp17/tmp` bind, which the app-container
  recipe never mounts, and the app image's ENTRYPOINT is `ragflow_server`. The recipe does not say how the test binary
  becomes the entrypoint.
- EVIDENCE: `docker/compose.go-app.yml:154-175` (ingestor volumes incl. eval-store `read_only: false`);
  `a8806fc13:vision_sidecar/canonical_validate.py:232-233`; `vision_sidecar/lab_imports.py:45-47`;
  `a8806fc13:docker/Dockerfile.go-lab-app:18`; `docker/go-lab-test.sh:33`.
- SCOPE: A4 step (3) only. Use explicit read-only binds of `.runtime/vision/{python,site-packages,assets,rag-res,nltk-data,hf-cache}`
  and of the sidecar `vendor/conf` and `vendor/rag/prompts` at their /lab-* targets (or `--volumes-from …:ro` at the
  least). Mount `build-wp17/tmp/doc_it.test` read-only and use `--entrypoint` on it. Keep `--network none --read-only`.

### F6 — A4 mutant control · CHANGE (Codex: CHANGE)
- UNIT: A4
- VERDICT: CHANGE (vacuous-pass risk)
- REASON: The refusal lives in vendored, manifest-verified code (`api.utils.validation_utils`). A file-only overlay of
  that file fails `vendor_tool.verify` in `activate()` at worker startup, so all three tests go red from drift, not from
  the refusal. Step (4)'s "RV-4 (b) red" would then pass vacuously.
- EVIDENCE: `a8806fc13:vision_sidecar/lab_imports.py:36-38`; `canonical_validate.py:228-243`;
  `vendor_tool.py:243`; `fork_document_update_integration_test.go:89-99` (the assertion message `chunk_method refusal =`).
- SCOPE: A4 steps (1) and (4). The mutant must survive startup: overlay a matching scratch `manifest.json` too, or
  mutate at a point that verification does not cover. The kill criterion is that the two sibling tests stay PASS and
  RV-4 (b) fails with `chunk_method refusal =`, after the worker is up.

### F7 — A3 MOVED class · CHANGE (Codex: CHANGE)
- UNIT: A3
- VERDICT: CHANGE (vacuous classification)
- REASON: "The line occurs at least HEAD-count times elsewhere in the merged tree" explains any generic line. The trivial
  filter only drops a fixed set and lines of 3 characters or fewer (`dropped_lines.py:13,33`). Codex's example:
  `chunk.go` drops `if err != nil {` from 42 to 35 copies, while the untouched `internal/forkquery/labdata/export.go`
  has 50 copies, so the drop is classed MOVED. The "0 unclassified" target can be met while a real drop, such as a
  dropped error check, stays unexplained.
- EVIDENCE: `u3_end_plan.md:68`; `inputs/dropped_lines.py:13,33`; Codex counts at `72032afa8`/`a8806fc13`, and
  `git diff --quiet 72032afa8 a8806fc13 -- internal/forkquery/labdata/export.go` rc 0.
- SCOPE: the A3 join script. MOVED requires evidence of relocation: for example, the repository-wide merged count is at
  least the repository-wide HEAD count, and the destination file gained the line between HEAD and the merge.
  Otherwise the row is RESIDUAL.

### F8 — B6 / C1 / C2 carries · CHANGE (Codex: CHANGE)
- UNIT: B6, C1, C2
- VERDICT: CHANGE
- REASON:
  - B6: the carry `git diff --quiet a8806fc13 T -- web` misses the jest inputs outside `web/`. Web tests read tracked Go
    goldens and templates under `internal/handler/testdata/wiki_commit_wire`,
    `internal/entity/testdata/model_type_names.json`, `internal/service/{document,dataset}/testdata`,
    `internal/handler/testdata/coverage_get_done.json` and `internal/ingestion/pipeline/template/ingestion_pipeline_*.json`.
    An A-phase change to any of them leaves 4b/4c "carried" without a re-run. (The tests only read them; no
    `writeFileSync` was found.)
  - C1: `':!*.md'` also hides tracked `.md` test fixtures (Codex cites `retrieval_md_20_ret.md`, read through
    `internal/ingestion/component/chunker/parser_table_test.go:15-23`).
  - C2: C2 has no failure state.
- EVIDENCE: `git grep` at `a8806fc13` over `web/src` for `../internal/` (12 path refs, e.g.
  `web/src/pages/dataset/dataset/fork-profile/__tests__/document-dialogs.test.tsx`); `u3_end_plan.md:77-79`.
- SCOPE: B6's pathspec becomes `web` plus the listed external inputs. C1 keeps the ruled carry and adds an exact
  changed-path list: `git diff --name-only T <final>` ⊆ {`docs/develop/go_lab_rebase_prompt.md`,
  `internal/migration/README.md`}. C2's failure state: on a failed carry or snapshot, no `u3-end` ref is written and the
  status stays open.

### F9 — B2 / B4 package inventory · CHANGE (Codex: CHANGE)
- UNIT: B2, B4
- VERDICT: CHANGE
- REASON: `go list ./...` / `go list -tags integration ./...` has no runner mode, and nothing says where it runs. Run
  without CGO, it silently drops the cgo-only packages (e.g. `internal/deepdoc/native/croptest`, whose only file is
  cgo-tagged). Nothing requires the listing to succeed, or B2/B4 to exit rc 0, before "no FAIL" is read; a killed run
  shows no FAIL lines. For B2, `./...` is the same list without the inventory step. B4's exclusion of `test/api` needs
  to be recorded as outside the 3b evidence; its compile is B3's.
- EVIDENCE: `u3_end_plan.md:73,75`; `inputs/u3/wp17run.sh:17-39` (modes build/test/mysql only);
  `a8806fc13:internal/deepdoc/native/croptest/crop_test.go:17`.
- SCOPE: B2/B4 inputs and pass checks. Use `./...` for B2. For B4, produce the list inside the builder with the same
  CGO and tags. Require rc 0 or the ruled red set, plus a final `ok`/`FAIL` line for every listed package.

### F10 — B5 help matrix · CHANGE (Codex: CHANGE for --chatter; agent adds the rest)
- UNIT: B5
- VERDICT: CHANGE
- REASON:
  - The matrix omits `--chatter`, a registered mode.
  - No step wraps the commands in `timeout`. If a mode ignores `--help` after the conf parse, the server keeps
    running, even under `--network none`.
  - The plan never defines "the expected help exit code".
  - There is no negative control showing that a rejected flag surfaces when `--help` is appended. A removed flag such
    as `--init-superuser` would serve.
- EVIDENCE: `a8806fc13:cmd/ragflow_server.go:98` (`modes := {"admin","api","ingestor","syncer","chatter","migrate"}`);
  `u3_end_plan.md:76`.
- SCOPE: B5 only. Add `--chatter`, put a `timeout` on every run, state the expected rc, and add one negative control.

### F11 — Coverage: R36 · CHANGE (Codex: CHANGE; agent concurs)
- UNIT: C1 / §3
- VERDICT: CHANGE
- REASON: R36 assigns a U3 *check*: every other web addition between HEAD and `753c8f94e^`, compared against its Go
  counterpart. That is not rebase-doc text, and A2 filters by non-markdown TARGET, so no unit owns the comparison. §3
  has no row for it, so it can be skipped while coverage reads complete. C1 also has no per-R-item checklist: an R row
  left out of the text would not be detected.
- EVIDENCE: `inputs/u3/u14_lsection_items.md` R36 (UNIT line); `inputs/u3/c46_web_design_draft.md:92-97`;
  `u3_end_plan.md:67,78,86-118`.
- SCOPE: assign the R36 comparison to a Phase A unit (A2 is natural) and add a §3 row. Any code it finds goes through
  Phase A. C1's output adds an R01-R43 disposition list: written in the text with its anchor, U14, U4, or EXCLUDED (R37).

### F12 — NITs
- A3: `merge_state` from `inputs/hunks.tsv` labels conflicts by the U1 trial merge. If U2's rerun of `hunks.py`
  differed (PLAN §7 U2), the label is the trial merge's. Only the label is affected, not the explanation; name the
  source in the TSV header.
- A1: a source-shape fallback pin over `InitQueryBuilder`'s literal does not see a runtime override. That is acceptable
  under 08e as stated, but record which form landed.

## Verified clean
- Q1: every gate row 1-17 has a unit or a named deferral in §3, and the assignments follow PLAN §8:
  - 6a/6b go to U13;
  - 11 is a recorded removal;
  - 12-14 go to the diff review;
  - 2a is subsumed by 2b.
- Q1: C1's amended L-sections equal the PLAN:345 list plus L34 and L58. L5/L13/L21/L28 stay U14, with the L5 condition
  carried. R18, R31 and R32 are in C1 as ruled.
- A1 design: the child re-exec gets a fresh `sync.Once`, and the parent never touches `globalQueryBuilder`.
- Q3: `-exec` and other trailing args do reach `go test` through `wp17run.sh test` → `go-lab-test.sh` → `build.sh --test`.
  Only the follow-on native run escapes them (F1).
- A4: `-w` at the package dir matches the relative `testdata/` golden reads. The validator worker gets
  `Env PATH=/usr/bin:/bin`, so the app image's PYTHONPATH cannot pull in the live `/sidecar`.
- B1/B5: the build root `build-wp17/bin` is separate from the live lab's `build/bin` mount (`compose.go-app.yml:31,111,155`).
- Index danger: no unit runs `merge --abort`, `reset`, `checkout`, `restore`, `stash` or `add -A`. Snapshots use
  `commit-tree`/`update-ref` only. The remaining re-freeze issue is in F3(c).

## Verdict
REVISE: 3 BLOCKER (F1 B3 criterion, F2 A5 contradicts ruling 4a/4d, F3 freeze/run-tree binding), 8 CHANGE (F4-F11), NITs (F12).
Every fix is local to the named unit row or §0/§3; none reopens the lead rulings.
