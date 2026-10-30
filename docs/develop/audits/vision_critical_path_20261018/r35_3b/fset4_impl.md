# 3b slice F-SET-4 v2: implementation record (2026-10-30)

Design: `fset4_design_v2.md` (final, `d55f3ae67`), reviews `review_fset4_design_v2_r1.md`, `_r2.md`. Worktree
`/home/jo/rf/ragflow_go-fset4`, branch `lab/fset4`. Nothing deployed, no lab data touched, no live model call.

## Impact (before any edit)

`codegraph callers` in the worktree:

- `DocEngine.Search` (engine interface, 13 definitions): not changed; the new `ScrollAvailableIDs` is a method of
  `*qdrant.DocEngine` only, reached by type assertion (the `forkVisionStoreOf` precedent).
- `scrollChunks` (`docengine.go:421`): one caller (`Search`); the new method is its second caller, the loop unchanged.
- `GetChunk`: called unchanged.
- `CheckResult` (`route/frame.go:50`): `worker/pool.go:274` `Call` through `Config.CheckAnswer`, installed as a
  method value at `server/api/fork_retrieval.go:126`, and `TestRerankFallbackGoldenFrame`.
- `updateForkDatasetPass` (`fork_routes.go:432`): `UpdateForkDataset` (`:418`), `updateForkDatasetVision`
  (`fork_vision_settings.go:262`, `:275`); no test calls it directly (grep of `_test.go`).
- `UpdateForkDataset`: `DatasetsHandler.UpdateDataset` through the `forkDatasetRoutes` interface; the handler test fake
  `fakeForkDatasetRoutes` (`handler/fork_settings_test.go:27`) implements that interface and gains the new method.
- `CheckEmbedding` (handler): `router.go:365` `POST /:dataset_id/embedding/check`. The upstream
  `DatasetService.CheckEmbedding` (`service/dataset/embedding.go:40`) is unchanged.
- `forkEmbeddingAvailability`: `CreateForkDataset`, `updateForkDatasetPass`; the check service is a third caller of
  `route.EmbeddingAvailability` through it.
- `Worker.handle` (`canonical_query.py:657`): one caller, `main` (`:794`).

Writers the PUT guard can fail: the guard sits in `updateForkDatasetPass`, which is the only writer of the knowledgebase
row and the fork config on the fork PUT; its three call sites all receive the verdict.

## Shape table: cell -> pin

(filled in as the pins land; see below)
