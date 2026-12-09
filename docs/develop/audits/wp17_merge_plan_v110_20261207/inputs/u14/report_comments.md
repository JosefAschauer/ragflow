# U14-C record (2026-12-09): code comments only

Commits on `wp17/merge-v110` (parent `c2aabebc2`), 5 files, +18 -26:
- `b69712df5`, the comment edits;
- `3bc93af1a`, which narrows the `removeChunkImage` sentence to its `AddChunk`/`UpdateChunk` callers. That is what
  R09 establishes; the version-cleanup user's locking was not checked.

## Proof
- Comment-only over `c2aabebc2..3bc93af1a`:
  - 0 changed lines that are not `//` comment lines;
  - 0 `//go:` or `//nolint` directive lines;
  - saved in `build-wp17/u14-work/c/comment_only_proof.txt`.
- After `3bc93af1a`, the chunk tier and `build --go` were re-run: `unit_c2.log` and `build_c2.log` are green, and the
  linker is LLD 20.1.8.
- Unit tier through `inputs/u3/wp17run.sh test`, which puts Go 1.27.4 on PATH (the image's 1.27.1 fails `go.mod`):
  - `ok` for common, ingestion/service, server/config, service/chunk and service;
  - log: `build-wp17/u14-work/c/unit_c.log`.
- `wp17run.sh build --go`: EXIT 0, both binaries built, linker "Ubuntu LLD 20.1.8" (`build_c.log`).
  - The last `user_delete.go` comment edit landed while the unit run was going on; the build compiled the final tree.
  - No mode changed, so there was no help probe.

## Items
| Row | File | Change |
| --- | --- | --- |
| 61 (C6/W14) | `internal/service/chunk/chunk.go:2709-2712` | `removeChunkImage` locks `bucket/objectKey`, not `storeChunkImage`'s `bucket/chunkID`. The exclusion comes from the callers' chunk edit lock (R09). Same line count. The "version cleanup uses it" clause is kept: no CE caller, but an ee file in package `chunk` may call it. |
| 62 | `internal/server/config/ingestor_config.go:230-231`, `:263-264` | "This tree's parser registers no `--deepdoc-inference-*` flag, so argValue is nil here". Upstream `92e93c40d` removed the CE registrations and their validation. These comments are the tag's own text (`v1.1.0:…:218,:251`). |
| 62 (W8 correction) | `internal/common/environments.go:372,377,382,403` (pre-edit) | The "is itself overridden by the --X CLI flag" clause is dropped for the four flags R16 lists as removed. **W8's premise was a path error:** it grepped `internal/server/config/environments.go`, but the claims are in `internal/common/environments.go`. The handover-09f path was wrong. Kept as one decision with `ingestor_config.go`. `--ingestor-tier` (pre-edit `:385`, now `:382`) is left alone: it is not one of R16's nine, and CE registers no such flag, so the ee parser may register it. |
| 63 | `internal/ingestion/service/ingestion_service.go:732-735` | The duplicated claim paragraph is deleted. The first copy is kept, because it carries the fork-lease sentence. |
| 64 | `internal/service/user_delete.go:146-152` | DeleteTx: "Past preStage it performs DB mutations only". Pass `dao.DB`, as the CE caller `admin Service.DeleteUser` (`internal/admin/service.go:328`) does. An outer transaction is not supported (`res_G3.md:179`). |

## Not done, noted
- `ingestor_config.go:202-208`, `:239-245`: the doc comments still list "CLI flag" as a precedence layer. They are
  accurate if an ee flag sets `argValue`, so they are left alone.
- `--ingestor-tier` mentions: `common/environments.go:385`, `ingestion_service.go:78`, `common/task.go:51`. No CE
  registration exists, and whether ee registers it is unknown. This is a U14-D candidate only if the cite check or
  ee facts settle it.
