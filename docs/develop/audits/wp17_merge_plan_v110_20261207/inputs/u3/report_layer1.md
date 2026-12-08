# U3 layer 1 report (implementer; saved by the lead, with the lead check)

**Packages:** `entity`, `entity/models`, `common`, `utility` (+ `modelcontext`, `sqllex`), `storage`, `server`,
`server/config`. `server/config` and `server` were added because U2 layer 1 resolved files there.

## Work list
- **Lead-found break, `huggingface_runtime_test.go:68`: undefined `findRepoRoot`. Done.**
  - The tag's `2c15dfcda` replaced `findRepoRoot` with `utility.ConfDir()`.
  - The lab test now reads its golden by relative path (`../../../vision_sidecar/testdata/hf_runtime_embed_golden.json`),
    as the other lab golden readers do.
  - Overlay mutant (golden replaced by `not json`): `TestHFRuntimeGoldenPredicate` and `TestHFRuntimeGoldenCases` fail
    at `:213`/`:235`. The real golden: both PASS.
- **C35, layer-1 half: done.** The `ModelTypeScoring` comment says `1 << 10`. The `model_migration.go` literals and the
  D2 pin belong to layer 2.
- **C46 D3b, `common/parser_config.go` `html4excel` default.** The implementer restored it. **The lead dropped it
  again** (ruling below), so the file equals the U2 index.
- **C46 heartbeat starter: moved to layer 6.** It becomes an untagged lab file in `server/bootstrap` with its own client
  (the merged `service/admin_client.go` has no `AdminServiceClient` variable), plus 4 call sites
  (`server/api/server.go:379`, `ingestion/ingestor/server.go:209`, `syncer/server.go:133`,
  `server/chatter/server.go:54`) and a pin. The lead agrees.
- **`server/bootstrap`:** does not build until layer 2's C46 `dao/file_commit.go` (`service/file/file_commit.go:48`
  `dao.FileCommitDAO`). Re-checked after layer 2 and in layer 6.
- **Helpers present for later layers:**
  - `common.SplitCombinedMetadataValues` (`metadata_utils.go:597`, C13);
  - `storage.RemoveBlob` (`remove.go:33`, C14);
  - `common.VectorColumnName` (`vector_column.go:29`, C31).
- **C15:** nothing to change in `storage`. The broken callers are in layer 4.

## Lead ruling
- **D3b `html4excel` in `common.GetParserConfig`: drop it.**
  - The function has no caller at HEAD, at the tag or in the index (`git grep`, `codegraph callers`).
  - HEAD had already retired html4excel: the parser only warns (`deprecatedHTML4Excel`, pinned by
    `TestCSVParserHTML4ExcelIsIgnored`), and the migration deletes the option.
  - A line in an upstream file that has no effect is a divergence with no purpose (AGENTS.md: legacy is liability).
  - D3b's Go half is the warning plus the forksettings defaults (`forksettings/parser_config.go:69`, lab file).

## Lead check (2026-12-08)
- `git diff --cached refs/wp17/u2-snapshot`: 2 files (`huggingface_runtime_test.go`, `entity/types.go`), as reported.
  `git diff` is empty.
- `wp17run.sh test` of the layer set: every package `ok` except `common`, which fails only
  `TestNoInlineVectorColumnVocabulary`. That is C31, at the `engine/qdrant` sites: layer 2.
- **Snapshot:** `refs/wp17/u3-l1` = `f493baa6c`, made with `write-tree` + `commit-tree` (parents `72032afa8` and
  `v1.1.0`).

## Finding outside scope (known)
`build.sh --test` always runs `internal/deepdoc/native` (+ `croptest`). Under `integration`/`manual` it fails on missing
gitignored fixtures, and the `integration` run panics at `dla.go:110`, so the rc is 1 whatever the named packages do.
Read the per-package `ok`/`FAIL` lines instead. This was already known (`reference_go_lab_test_from_worktree`).
