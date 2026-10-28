# Review: fset4a_builtin_design.md (r1)

Reviewer: codex gpt-6.1-sol (profile: default), findings checked against the code and extended in-model. Codex found
2 (its 1), 3, 4 and the create/update half of 1 (its 2); in-model: the `model_changed` regression in 1, 5, 6. Codex
left the tree unchanged: `git status --short` matched the start state apart from this file, `.pyc` count under
vision_sidecar/ unchanged (22 before and after).

## Impact checked

- `DatasetService.verifyEmbeddingAvailability` (codegraph callers): `CreateForkDataset` (fork_routes.go:202),
  `updateForkDatasetPass` (fork_routes.go:522; itself called by `UpdateForkDataset` :379 and
  `updateForkDatasetVision` fork_vision_settings.go:242/:262/:275), `CreateDataset` (crud.go:145; refuses at :25 on the
  qdrant engine, so unreachable in fork mode), `UpdateDataset` (update.go:271; the handler routes fork mode away at
  handler/dataset.go:442). Only the two fork sites change.
- `resolver.resolveModelConfig` (codegraph callers): one caller, `Shell.serve` route.go:520, with `typeRerank` only.
  The KB embedding path is `kbEmbedding` (byID / providerInstance), not `resolveModelConfig`.
- `CreateForkDataset`: handler/dataset.go:242, create_test.go:568; `UpdateForkDataset`: handler/dataset.go:426.
- Writers after the check: create writes `embd_id` + `tenant_embd_id = ResolveInfo().ID` (fork_routes.go:206-212);
  update writes `embd_id` + `tenant_embd_id` with the `ResolveInfo` error swallowed (fork_routes.go:525-531).
- Catalog: built only in `startForkRetrieval` (fork_retrieval.go:74) behind `query.Enabled()` (:58);
  `ForkSettingsMode` is `docEngine == qdrant` (fork_routes.go:35-37), independent of the query flag.
- Lab data (read-only SELECTs, lab MySQL): tenant b6d5 has one HuggingFace instance `jina-runtime` (no `default`),
  tenant 18ae has `default`; embedding tenant_models 371717c0 (jina-runtime) and 2c388462 (default); every embedding
  instance base_url is `http://model-egress:18080`; tenant 18ae also has an https instance (OpenRouter); tenant_llm 0
  rows; no stored `@Builtin` embd_id.
- TEI: `COMPOSE_PROFILES` / `TEI_*` absent from the container env of production `ragflow_test` and lab
  `ragflow-go-app-api-1` (docker inspect).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | fset4a_builtin_design.md design step 3; service/dataset/fork_routes.go:525-531, :206-212; model_factory.go:840-849 | Step 3 keeps Go's `tenant_embd_id` resolution, but the ported check now **accepts** a ref Go's `ResolveInfo` cannot resolve: `jinaai/jina-embeddings-v4@HuggingFace` (instance `default`) on tenant b6d5, which has only `jina-runtime`. The fork falls back to the sole active instance (`_resolve_instance_for_model`, tenant_model_service.py:495-515; ported in models.go `providerInstance`), Go does not (`instance "default" not found`). Update then writes `embd_id=…@HuggingFace`, `tenant_embd_id=NULL` on a dataset with chunks (the ResolveInfo error is swallowed), where the fork writes `371717c0…` (`resolve_model_id`, :681-704) and `model_changed` is false. In Go both halves of the AND differ, so this slice **opens** a lab-reachable `model_changed = true` path, contradicting its own prerequisite (design :3-4). Today availability refuses that ref (ResolveInfo), so it is a regression of this slice. Create keeps answering 102 with Go's text where the fork creates the dataset (pre-existing). | Bring the `tenant_embd_id` step into this slice on the update route: `TenantModelService.get_by_id(embd_id)` else a route port of `resolve_model_id` (its LookupError is not caught by `update_dataset`; the route answers 102 "Internal server error", F10). Simplest: `EmbeddingAvailability` also returns what the fork's `resolve_model_id` would give. Add the shape row (B7: 2-part ref, sole active instance) for update and create. On create, either use the same id (the fork's create stores `ensure_tenant_model_id_for_params`'s value, recorded in the F-e report) or state the remaining Go-text refusal. | VERIFIED (code + lab SELECTs; no PUT sent) |
| 2 | Medium | design step 1; forkquery/route/models.go:155-186 (`buildConfig`), :274 (`legacyByID`), :441 (`byTypeAndName`), :90-94, :117 | The route resolver returns lab refusals (`*labError`) where the fork constructs a config and `verify_embedding_availability` answers `(True, None)`: `RefuseModelConfig` for a non-`http` base_url (`modelEndpoint`, route.go:733-751), a non-integer max_tokens (Codex probe: the extracted fork resolver answers `(True, None)` for `max_tokens: "8192"`, since it passes `model_extra.get("max_tokens")` through), a non-string runtime_model_name/profile; `RefuseLegacyModel` when a tenant_llm row exists. The design's "another error → 102 Internal server error" turns those into refusals the fork never sends. Not reachable on today's lab data (every embedding instance is `http://model-egress:18080`, tenant_llm empty), but tenant 18ae already has an https instance (OpenRouter): an embedding model there becomes unselectable on the fork routes, while today's Go path accepts it. | Name the mapping in step 1: `RefuseModelConfig`/`RefuseLegacyModel` = the fork accepts → `ok=true` (the lab's serving limits belong to retrieval, not to the settings write) except the non-UTF-8 column case (a fork read failure); `RefuseModelExtra` = the fork raises a non-LookupError → "Internal server error". Add one cell per class. | VERIFIED |
| 3 | Medium | design step 1/2 and B6; fork api/utils/api_utils.py:690-699 | The fork does not let a non-LookupError propagate: `verify_embedding_availability` catches `OperationalError` → `(False, "Database operation failed")` and any other `Exception` → `(False, "Internal server error")`, and both routes answer 102 with that text (dataset_api_service.py:476-478, :804-806). The route's own `except` blocks are not reached from this call. B6 ("store read error") is an `OperationalError` in the fork (connection loss, lock wait timeout), so its expected text is "Database operation failed", not "Internal server error". | Correct the rationale; map a store/driver error to "Database operation failed" and other resolver errors to "Internal server error"; fix B6 and add a cell for the second class (e.g. a `RefuseModelExtra` row, finding 2). | VERIFIED |
| 4 | Low | design step 2; server/api/fork_retrieval.go:58, :74; service/dataset/fork_routes.go:35-37; server/api/server.go:112, :200, :377 | The catalog exists only when `fork_sidecar.query` is enabled (`startForkRetrieval` returns before `LoadFactoryCatalog`), while the fork profile is on whenever the engine is qdrant. A setter "beside `SetForkRetrieval`" (a Router method at server.go:377; the dataset service is built at :112) leaves the catalog nil in that configuration, and the design does not say what nil means. Effect is small: `splitModelNameAndFactory` already handles nil (every factory unknown), which changes only the legacy tenant_llm lookups; the LookupError texts use the original ref, and `MaxTokens` does not affect the verdict. | State the nil contract (nil-tolerant, with the legacy-lookup consequence recorded) or load the catalog from `fork_sidecar.dir` whenever the sidecar is configured, independent of the query flag. | VERIFIED |
| 5 | Low | design "Hard facts" bullet 3; forkquery/route/route.go:520; models.go:420-422; vision_sidecar/testdata/q1_retrieval_goldens.json | "Pinned by the retrieval goldens' model-resolution cases" does not hold for embedding refs: `resolveModelConfig` has one caller, with `typeRerank`; `byTypeAndName` is documented for rerank/vision_retrieval; the goldens hold only `type rerank` / `type chat` `Tenant Model with name …` texts and the KB embedding path goes through `kbEmbedding`. The port also omits the TEI branch of `get_model_config_by_type_and_name` (tenant_model_service.py:96-112), not only of the provider-instance step. The embedding arm of the fork's by_type_and_name is the same `else` arm as rerank, so the port is faithful with TEI off, but unpinned. | Correct the hard fact; generate B1/B5 (and finding 1's B7) with the vendored resolver in the lab image, as the design already allows; extend the `providerInstance` / `byTypeAndName` comments to say both TEI branches are omitted and why (no `tei-` profile in lab or production). | VERIFIED |
| 6 | Low | design shape table | Rows that change behaviour or text are missing: the fallback shape (finding 1); a team member updating the owner's dataset with the owner's `…@jina-runtime@HuggingFace` (requester tenant 18ae has no `jina-runtime` instance → fork LookupError "Instance jina-runtime not found for model …", Go today a different text); disabled/unsupported tenant_model status (`TenantModel id=… is disabled.` / `Model … is disabled.`); a refusal-class config (finding 2). | Add one row per shape, texts generated as above. | VERIFIED (code) |

## Verified clean

- B1/B5 refusals hold with TEI off and tenant_llm empty, on both sides. Fork chain: `get_model_config_by_id`
  (TenantModel absent → legacy `TenantLLMService.get_by_id` absent → LookupError) → provider instance ("Provider
  Builtin not found …") → `get_model_config_by_type_and_name` embedding `else` arm: the plain strings
  `Tenant Model with name bge-m3@Builtin and type embedding not found` and `Tenant Model with name
  unknown@NoSuchProvider and type embedding not found` (no `LookupError(...)` wrapper), answered as 102 by both
  routes. The Go port gives the same strings; `DBStore.LegacyModel` binds the id (`id = ?`) and maps
  `ErrRecordNotFound` to nil (store.go:218-221), so a non-numeric ref is B1, not B6.
- TEI: no `COMPOSE_PROFILES`/`TEI_*` in production `ragflow_test` or lab `ragflow-go-app-api-1`; even with a `tei-`
  profile the fork accepts only `pure == TEI_MODEL` (default `Qwen/Qwen3-Embedding-0.6B` in ragflow_p1 docker/.env).
  F15 is lab-only; no production bug-register entry. Go's `ResolveInfo` keeps its own TEI branch
  (model_factory.go:776-796) for the non-fork sites.
- The vendored `verify_embedding_availability` and resolver (api_utils.py:654-700, tenant_model_service.py:84-160,
  :518-620) are byte-identical to ragflow_p1 at 5f8f78522.
- The route port of `providerInstance` includes the sole-active-instance fallback, so B3 (`…@jina-runtime@HuggingFace`,
  http base_url) and B4 (`371717c0…` by id) resolve; requester tenant on both routes as in the fork.
- No import cycle: `go list -deps ./internal/forkquery/route` contains no `internal/service/...` package.
- Non-fork sites are unreachable in fork mode (crud.go:25 refuses, handler/dataset.go:442 routes away), so N1 is
  reachable only on non-qdrant engines.
- Fork order is kept: create checks embedding after create_with_name and before the vision selection
  (dataset_api_service.py:473-485 vs fork_routes.go:200-219); update after name and vision checks. On the vision path the
  check first runs in the unlocked pass (fork_routes.go:379), before any store step.

## Tests touched

None (design review). Probes: read-only lab MySQL SELECTs, `docker inspect` env reads, Codex `python3 -B` probes on
extracted fork functions.

## Verdict

SHIP WITH FIXES (Codex: DO NOT SHIP; the gap is finding 1). The design is not implementable as written: 1 moves the
`tenant_embd_id` step (update, and the create refusal text) into this slice or the slice's prerequisite claim falls; 2
and 3 fix step 1's error mapping and B6; 4-6 are amendments. A short re-review of the amended steps 1-3 and the table
is advised before code.
