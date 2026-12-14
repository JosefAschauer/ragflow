# RC-650 X8 diff review, Terra r1 (2026-12-14)

Reviewer: codex gpt-6.1-terra (profile: default), reasoning high, Codex 0.177.4, read-only sandbox; prompt
inline; findings verified by the claude reviewer agent. Scope: `git -C /home/jo/rf/ragflow_go-rc650x8 diff
e61a9f420c 0ccb79cd7f` (8 files, +1203/-36). Tree unchanged after the run (`git status --short`: only the
pre-existing untracked `.codegraph/`, `.serena/`). No tests run (lead gate and 14/14 mutants taken as given).
Serena not activated. Codex verdict: SHIP, no findings.

## Impact checked (`codegraph callers`, in /home/jo/rf/ragflow_go-rc650x8)

| Symbol | Callers |
|---|---|
| `DatasetService.deleteDataset` (`dataset/crud.go:580`) | production: one call, `crud.go:555` (the dataset delete loop, unchanged); tests (CodeGraph lists 24, 20 shown) in `service/dataset` (`crud_vision_delete_test.go`, `crud_delete_fork_task_test.go`, `crud_delete_projection_test.go`, `crud_delete_test.go`, `crud_store_drop_test.go:113 deleteWithStoreDrop`, X8 pins) |
| `DatasetService.dropCompileStoreAfterDelete` (`crud.go:885`) | index stale for the renamed symbol ("not found"); one call site `crud.go:846`, inside `deleteDataset` (read) |
| `userDeletionData.preStageExternal` (`user_delete.go:247`) | `preStage` (call `user_delete.go:239`) only |
| `userDeletionData.deleteExternalData` (`user_delete.go:464`) | `CleanupUserExternal` (call `user_delete.go:295`); tests `user_delete_toctou_test.go:107,135,159` |
| `sameEngine` (service, `user_delete.go:63`) | `preStageExternal` (`:269`), `deleteExternalData` (`:609`). A separate same-named func in `service/document/document.go:93` (callers `documentRowStores`, X7 P714c) is untouched |
| `userDeletionData.dropDatasetStoresAfterDelete` (`user_delete.go:705`) | `CleanupUserExternal` (call `:301`) |
| `engine.CompileStore` | the three `compileStoreOf` package vars (service, service/dataset, service/document); qdrant engine construction in production is only `newForkQdrantRouter` (`fork_qdrant_router.go:62-63`), so every `GetType()=="qdrant"` engine is the router |

Line numbers above are from the source at 0ccb79cd7f; the worktree CodeGraph index predates the diff (it reports
pre-diff lines and misses the renamed/new symbols), so call sites were read directly. No caller outside the
cell table is affected.

## Findings

| # | UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| - | - | none | No defect found by Codex or by the verification pass | - | - |

Killed Codex findings: none raised. Codex's one observation (an upstream qdrant dataset gets a second doc-id
`DeleteChunks` on the same `chunks_` collection in `deleteExternalData`, which can fail the cleanup pass) is the
cell-table design, not a defect: the second call finds 0 points (`chunkstore_update.go:38-43`) and its error
handling matches the existing loop.

## Q1 (no tenant-collection reach)

Holds. Every new call passes `"ragflow_"+tenantID` and a non-empty dataset id; `compileStoreView.DropChunkStore`
/ `DeleteChunks` (`compile_store.go:60-72`) go to `r.store` when `onStore` holds (`TextCollection("ragflow_<t>")`
is true, `qdrant/docengine.go:108`), and `ChunkStore` resolves `DatasetCollection(base, ds)` = the dataset's
`chunks_` collection (`chunkstore.go:219-235`, `chunkstore_update.go:19-49`); a missing collection is success
(0, nil). The `onStore` fallback to the router needs an empty dataset id, which no new site passes (`kb.ID`,
`dataset.ID`, `kbID` map key of `documentsByDataset`). The bounded `DocEngine.DropChunkStore` (deletes `kb_id`
points from the tenant collection, `docengine.go:669`) is reached only through the router's own call, which in
`preStageExternal` predates X8 (`user_delete.go:265`).

## Q2 (sameEngine)

Correct. Router -> `&compileStoreView{}`, a distinct pointer: unequal, view used. Already a view -> returned as is:
equal, skipped. Non-router -> returned unchanged: comparable dynamic type -> `a == b` true; uncomparable ->
`Comparable()` false -> true. Nil interface -> `reflect.ValueOf(nil)` is the zero Value, `Comparable()` returns
false for `Invalid`, no panic (and both sites are already behind `docEngine != nil` / a prior `GetType()` call).
Only a typed-nil `*forkQdrantRouter` would yield a view with `r == nil` and panic in the view; no production path
builds one.

## Q3 (deleteExternalData loop, TSV)

Batching (1000, `min`) and the wrapped-return error handling mirror the existing doc-id loop below it
(`user_delete.go:609-628`). The checker numbers sites per `file::func::form` in source position order
(`engine/compile_sites_test.go:164-169`): `deleteExternalData` `DeleteChunks` ::1 is the kb_id dataset loop
(`:588`, unreachable-on-fork), ::2 the new view call (`:612`, compile), ::3 the router doc-id call (`:625`,
both); `preStageExternal` `DropChunkStore` ::1 router (`:265`, both), ::2 view (`:270`, compile). All rows
match (`compile_sites.tsv:170-178`, crud rows `:101-104`).

## Q4 (non-qdrant / upstream behaviour)

Non-qdrant engines: every new call is behind `GetType()=="qdrant"` (crud `:689`, user_delete `:265`, `:608`); no
change. Upstream datasets on qdrant: `deleteDataset` drops the same `chunks_` collection as before via the view
(previously via the router's upstream surface); `preStageExternal` drops it twice and `deleteExternalData`
deletes its doc rows twice, both idempotent. Fork datasets on qdrant newly lose their `chunks_` collection
pre-commit in `deleteDataset`: a failed drop now fails a fork dataset delete before the row transaction (by
design, rows intact, repeatable).

## Verified clean / notes (not defects)

- Two package-local `sameEngine` funcs now exist (`service/user_delete.go:63`, `service/document/document.go:93`);
  separate packages, not a defect.
- CodeGraph index in the worktree is stale for the renamed `dropCompileStoreAfterDelete` and the new service
  `sameEngine`; call sites read directly.

## Verdict

SHIP (no findings).
