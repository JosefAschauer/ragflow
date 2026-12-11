# U9 implementation report

The implementer subagent cannot write `.md` report files, so the lead wrote this from its hand-back on 2026-12-11.
Evidence files are in this directory. Lines tagged "Lead-verified" were re-checked by the lead in the worktree.

## Commits (`lab/u9-preview`, base `1f9da99bb4`)

U9-C `4141be2aff`, U9-T `c88b5cb9fe`, U9-H `f28183c3f3`, U9-W `004f7f3249`, U9-V `9465ee86cc`, U9-V follow-up
`bdedc1053d`. The diff has 78 files, +9645/-21.

## Cite check (`cite_check.txt`)

All three cites hold:
- `task/pipeline_executor.go:1441-1443` holds. It also returns when `deps.DB` is nil, so P-T2 uses SQLite with a
  seeded `IngestionTask{PipelineLogID}`.
- The log sheet `:13` and `:64-84` hold, as do the 7 deleted `constant.ts`/`interface.ts` fields.
- `component/parser.go:161` holds.

## U9-0 (`detect_format.md`)

PASS; `detectFormat` is unchanged. Parser output gives `json`; TokenChunker and Tokenizer outputs give `chunks`.

## Go

- **Packages:** all eight are ok.
- **Integration page cap:** `--- PASS: TestExecute_DebugViaEntry_HonorsPagesCap_Integration`. The capped text
  length is 102 against 1551 uncapped. The run exits 1 because of unrelated native deepdoc packages that lack
  testdata.
- **Fixture:** `03_multipage.pdf` is a copy of `internal/ingestion/forkrun/testdata/thirty-pages.pdf`, md5
  `473fcf510ac239fb888149736d7b9609`. It is gitignored and not staged. Lead-verified: `git check-ignore`.
- **`./...`:** exit 0, 189 ok packages, 0 FAIL lines. The first run failed `tools/buildguard`: a restored test comment
  cited the Python tree, and the comment was rewritten.
- **Build:** exit 0, binary `build-wp17/bin-u9/ragflow_server`.
  - sha256 `b781929fb5088bf318cc6e024fea9e596974bf1258afc14d72d0e7457ec4141b`. Lead-verified.
  - Linker: LLD 20.1.8.
  - Help: `--api`, `--admin`, `--ingestor` and `--syncer` each exit 0.

## Pins × mutants (`u9_pin_mutant_table.md`, `u9_go_mutants.txt`, `u9w_mutants.txt`)

- **Go M1-M31:** all killed.
  - M9 first survived because the P-S2 dataflow fixture held a Parser. The fixture is now component-free, and M8-M10
    re-ran killed.
- **M32 (revert S6):** survives the unit tier, because the unit `Execute` tests inject `WithRunPipelineFunc`. Only the
  integration page-cap test kills it. **Gap:** there is no unit-tier pin for S6.
- **M33/M34 (revert the S1/S11 embeds):** the build fails, so these are compile-killed.
- **P-T6:** the declared exception; it has no U9 mutant.
- **Web:** all six mutants killed.

## Web

- **Scoped jest:** 84 suites, 738 tests. 15 fail, all on the known-red list.
- **Full suite:** 2606 tests, 32 fail. The red set equals `inputs/u3/web_known_red_tag_v110.txt`.
- **tsc:** 69 errors at base and 69 after, with identical sorted sets.
- **Lint:** oxfmt and oxlint both exit 0.

## Stub no-diff (`u9v_stub_nodiff.txt`)

The six `stub.go` files, `web/src/ee-stub` and both `empty_scope_stub_test.go` files have an empty diff against the
base. Lead-verified with `git diff --stat 1f9da99bb4 HEAD`.

## Impact checked (`impact.txt`)

- Every seam's callers equal the S-rows.
- The kept stub calls are as designed.
- `NewPipelineExecutor` has a second production caller, the handler factory.
- No keyed `PipelineResult{` literal exists.
- No test asserts the `GlobalMetadataKeys` list.
- The shared files changed are the 7 Go seam files and the 3 web import lines. Lead-verified: 22 insertions and 21
  deletions over these 10 files, all one-line swaps plus the `GlobalMetadataKeys` entry.

## L-sections

Only L108 names a changed path (`task/pipeline_executor.go:967`, a U14-V cite). The cite still holds, because the
S-swaps replace lines one for one.

## Deviations from the design

1. **G3:** `BuildDebugResultDSL` is built on HEAD's `buildPipelineLogDSL` plus the outputs wrapper, not the old
   duplicated body.
2. **Page-cap test:** gains one `t.Logf` of the lengths, as evidence.
3. **`TestGetAgentLogs_MergesSeparateResultPayload`:** its canvas is now `dataflow_canvas`, because HEAD merges only
   for pipeline canvases.
4. **"debug parse" case:** it is now `TestFeatureDisabledResponses_DebugParse`.
5. **`TestParseAgentLogs`:** the Python cite was removed from its comment, because buildguard rejects it.
6. **W6 `debugRunLimits`:** restored in 6 languages (az, en, ko, tr, uz, zh), every line `fc356f03d` removed. The
   design listed 4.
7. **W2:** exported as `PipelinePreview`, so W3 is a path-only swap.
8. **W1 log sheet:** navigates through `pipelinePreviewResultUrl` and drops the `isParsing` prop, which only fed
   cancel.
9. **W4:** reuses HEAD's `PipelineResultView` with `documentExtension`.
10. **P-S1:** a recovered panic whose stack is in `internal/engine/kvrocks` counts as "passed the gate", because the
    unit tier has no Kvrocks client.
11. **P-S2:** the dataflow fixture is component-free.
12. **P-C3:** the stub files were mutated in place, then restored with an md5 check. The no-diff proof covers them.

## Open risks

- The §7 runtime probe (lead) is the only proof of the default factory and the `--api` path.
- S6 has no unit-tier pin.
- The agent page now statically imports the result view stack (W8 helper in W4's file), which can grow the bundle.
- Fork mode is UNVERIFIED by design.
- RC-646 is pre-existing; P-S1 pins only the gate.
