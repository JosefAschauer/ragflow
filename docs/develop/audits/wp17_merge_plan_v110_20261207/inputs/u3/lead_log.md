# U3 lead log (2026-12-08)

## Environment
PLAN §8 "U3 environment" covers the `build-wp17` root, the cached Go 1.27.4 toolchain, the module seeding and the
runner `wp17run.sh`. Results:
- `wp17run.sh build --cpp`: rc 0.
- `wp17run.sh build --go`: the first compile error is
  `internal/service/file/file_commit.go:48:21: undefined: dao.FileCommitDAO` (C46: `dao/file_commit.go`).

## C10: `user_delete.go` h5 (the document-object probe). Ruled: the drop stands
- **HEAD:** `admin/user_delete.go:390` ran `ObjectExists` per document before `Remove`.
  `TestDeleteUserStopsOnStorageCheckError` (`admin/user_delete_test.go:352`) asserts that a probe error keeps the user
  row. That held only because HEAD ran `deleteExternalData` **before** the row commit.
- **Merged (DX-u, PLAN §1):** `deleteExternalData` runs post-commit inside `CleanupUserExternal`. The staged comment at
  `service/user_delete.go:440-441` says so: "the user row is already committed … reported as a warning". DX-u takes
  the tag's own reversal (`TestDeleteUserKeepsUserWhenDatasetBucketRemovalFails`, astra A3b). A probe at h5 therefore
  cannot keep the user row any more.
- **Post-commit, the probe adds nothing L104 allows.** `Remove` of a possibly-absent object is unconditional (every
  backend's `Remove` is nil on a missing object or bucket), and a real `Remove` error is still returned (`:485-486`).
  The only loss is the "already missing" warning log.
- **Verdict:** the h5 drop stands. `TestDeleteUserStopsOnStorageCheckError` is obsolete under DX-u, not under h5;
  delete it in the C24 move.
- **Recorded behaviour change for U14 (add to §8 "U2 done"):** a storage outage during a user delete no longer keeps the
  user row. Post-commit cleanup reports the failure. Fork documents are still refused before the commit, through
  `guardForkDocuments`, which requires both an engine and storage.
- C10's other half, `file_delete.go`, kept the lab form at layer 4b. C10 is closed.

## Web lockfile: the U2 regeneration dropped the peer deps (layer-7 item)
- **The staged `web/package-lock.json`** (md5 `c0f3a751…`, U2 layer 7) fails `npm ci --legacy-peer-deps=false` with
  EUSAGE: "Missing: yjs@13.6.33, monaco-editor@0.58.0, redux@5.0.1, eslint@10.16.0 …". The host's npm config has
  `legacy-peer-deps=true`, so the U2 `--package-lock-only` run pruned the peer deps.
- **U2's "126 tag-lock extraneous incl. eslint" was this artifact, not drift in the tag's lock.**
- **Regenerated** in `scratchpad/lockregen/web`: the tag's lock plus the staged `package.json`, then
  `npm install --package-lock-only --legacy-peer-deps=false`. md5 `e0aeecf4…`.
  - Against the tag's lock: 147 entries removed (the `esbuild-jest` subtree), 0 added, 0 version changes.
  - Against the U2 lock: 126 added (the peers), 0 removed.
- **Complete install:** `/home/jo/rf/ragflow-go-lab/web/deps-e0aeecf4/node_modules` (`npm ci --legacy-peer-deps=false`,
  rc 0).
- **Layer 7 stages this lock** in place of the U2 one. The durable copy is `/home/jo/rf/ragflow-go-lab/web/deps-e0aeecf4/package-lock.json`.
