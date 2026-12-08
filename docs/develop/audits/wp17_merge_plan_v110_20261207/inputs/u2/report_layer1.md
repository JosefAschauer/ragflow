# U2 layer 1 report (implementer, 2026-12-08; the lead saved it from the agent's reply)

**Result:** 16 of 17 paths are resolved and staged, and `git rerere` recorded them.
`internal/server/config_getallconfigs_test.go` was stopped. The lead ruled it (c), the res imports (see
`overrides.md`, G1 row); the next round resolves it. Nothing was committed, aborted, stashed or reset.

## Per-file resolutions
| File | Resolution | Row | Notes |
|---|---|---|---|
| `common/metadata_utils.go` | hunks 1-5 keep-lab: the L7 comments, the `items []any` normalisation, `dedupePythonStr`/`StructuralMetadataKeys`/`DocumentAttributes`; the tag helpers are dropped | res_G3 110-114 | The orphaned clean-merged `"fmt"` import is removed: a res gap and the only edit outside the markers. Nothing references the dropped helpers except a doc comment in `dedupe_meta_strings_test.go`. |
| `common/metadata_utils_test.go` | the tag's `_MixedList`, plus the lab's `TestPythonStr`; `_MixedListKeepsNonStrings` dropped | res_G3 115 | The expectation was traced by hand against the lab code. |
| `common/status_message.go` | union, with `ForkAbstain`/`RepairLinkedFiles` before `Unknown` | res_G1 99 | |
| `entity/document.go` | `ArtifactEnrichmentVersion` + `RestoredVersion` + `RestoredFromParse` | res_G1 138 | |
| `entity/file_commit.go` | modify/delete: kept HEAD | override D1 | Byte-identical to HEAD (`c09731dc7`). |
| `entity/types.go` | comment: 128 vision_retrieval, 256 vision_rerank, 512 decision, 1024 scoring | override D2 | Under `iota`, Scoring is already 1<<10. `HumanReadable` gives `vlm`. |
| `server/bootstrap/args.go` | 1 take-tag, with the Mode comment extended by fork-abstain/repair-linked-files; 2 the lab's fork fields, then `DeepdocDevice`/`IngestorTier` | res_G1 92-93 | `AdminHost`/`AdminPort` are dropped. Their only HEAD reader was the deleted `TestParseArgsAdminHost`. |
| `server/config.go` | `case "qdrant"` + `case "opengauss"` | res_G1 156 | |
| `server/config/doc_engine_config.go` | the tag's struct + Qdrant; all three parsers, then `parseForkSidecarConfig` | res_G1 157-158 | |
| `server/config/environments.go` | union of the engines | res_G1 159 | |
| `server/config/ingestor_config.go` | `visual_graph_sweep`, then `host`/`port` | res_G1 160 | |
| `storage/gcs_test.go` | the lab's P-GCS test, plus the tag's two `RemoveBucket` tests | res_G1 187 | The inferred part is confirmed in the merged `gcs.go`. |
| `storage/s3base.go` | the lab's `ObjectSize`/`headObjectContentLength`, plus the tag's comment | res_G1 184 | |
| `storage/storage_common.go` | the tag's imports minus `common`/`zap` | res_G1 185 | |
| `storage/storage_common_test.go` | the `TestMoveWithRollback_*` tests dropped; the bucket-404 test kept | res_G1 186 | |
| `utility/metadata.go` | `encoding/json` + `common`; `reflect` dropped | res_G3 123 | |

## Res claims found wrong
- **The D6 override's premise:** see `overrides.md`, where it is corrected.
- **res_G3 row 113:** it missed the orphaned `fmt` import.

## Clean-merged defects for U3
- `cmd/fork_abstain_test.go:41,43` compares `args.HelpFlag`, now a `*bool`, with a bool.
- `cmd/ragflow_server.go:898,959` use `arguments.EnablePProf` as a bool.
- `cmd/ragflow_server.go` still declares and documents `--admin-host` (`:137`, `:165`, the help texts), but `ServerArgs`
  has no `AdminHost` field any more.
- In `entity/types.go`, the `ModelTypeScoring` comment still says `1 << 8` (C35).
- `gcs.go` has no `ObjExist`, so its callers in `chunk.go` and `file_folder.go` break (C15).

## Checks
- `gofmt -l -e` on the 15 Go files: clean. This checks parsing only; nothing builds until U3.
- The layer check:
  - `--diff-filter=U` shows only the stopped file;
  - the marker grep found nothing in the 16 files;
  - `git diff --cached --check` is clean.
- `git rerere`: "Recorded resolution" for all 15 content files.
- Impact: `codegraph callers` at HEAD for `ParseDocEngineConfig`, `GetEnvironments`, `ParseIngestorConfig`,
  `GetAllConfigs`, `SplitCombinedMetadataValues`, `ServerArgs` and `ObjectSize`. Only side picks and unions changed.
- The scratch resolver and its specs are in the session scratchpad, which is not durable.
