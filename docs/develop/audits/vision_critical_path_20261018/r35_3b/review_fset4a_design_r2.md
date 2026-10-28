# Review: fset4a_builtin_design.md, amendments after r1 (r2, final round)

Reviewer: codex gpt-6.1-sol (profile: default), every finding re-checked against the code in-model; finding 4 and the
remaining-risk items are in-model. Codex ran read-only (`-s read-only`); `git status --short` matched the start state
apart from this file, `.pyc` count under vision_sidecar/ unchanged (22 before and after). Fork checked at ragflow_p1
HEAD `6d9a2cb72`; `git diff 5f8f78522 HEAD -- api/` is empty, so the 5f8f78522 line numbers hold.

## Impact checked

- CodeGraph (Codex, CLI impact/callers/callees; project initialized): `verifyEmbeddingAvailability` -> fork create
  (`CreateForkDataset`, fork_routes.go:202), fork update (`updateForkDatasetPass`, :522; reached from
  `UpdateForkDataset` and the three `updateForkDatasetVision` passes), non-fork create/update (unchanged).
  `resolveModelConfig` -> one caller today (retrieval rerank). `providerInstance` -> also `kbEmbedding` and the vision
  selection, so a change inside the shared resolver reaches retrieval; the amendments add a caller and change no
  resolver body.
- Writers after the check: create `embd_id` + `tenant_embd_id` (fork_routes.go:200-212), update `embd_id` +
  `tenant_embd_id` (:514-531).
- Fork chain read in full: `create` route (dataset_api.py:160-174), `create_dataset` (dataset_api_service.py:433-487),
  `ensure_tenant_model_id_for_params` (tenant_utils.py:32-66), `TenantLLMService.get_api_key` (tenant_llm_service.py:95-121);
  `update` route (dataset_api.py:314-325), `update_dataset` (dataset_api_service.py:801-822); `resolve_model_config`,
  `get_model_config_by_id`, `get_model_config_from_provider_instance`, `get_model_config_by_type_and_name`,
  `_resolve_instance_for_model`, `resolve_model_id` (joint_services/tenant_model_service.py:84-175, :495-705).
- Lab data (read-only SELECT, `ragflow_go` DB): every knowledgebase row has `tenant_embd_id` = a tenant_model id
  (371717c0 for b6d5, 2c388462 for 18ae); none is `0` or NULL; `tenant_llm` has 0 rows.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | fset4a_builtin_design.md:62-72 (amendment 1, :70 "On both fork routes"), :92 B7 create half, :96 B11 | The fork's create does not use `resolve_model_id`: `create_dataset` calls `ensure_tenant_model_id_for_params` (dataset_api_service.py:462) before `create_with_name` and before the availability check; non-strict, it stores the ref when `TenantModelService.get_by_id` hits, else the legacy `tenant_llm` id from `get_api_key`, else the sentinel `0` (tenant_utils.py:36-58), and never raises a LookupError. On the lab (`tenant_llm` empty) the fork creates a dataset from `…@HuggingFace` or `…@jina-runtime@HuggingFace` with `tenant_embd_id = "0"`, not the UUID. The amendment's create expectation (B7 "tenant_embd_id = the sole active instance's model id") and B11's "Internal server error" are update-only. Also the create route catches `LookupError` itself: 101 with `str(e)` (dataset_api.py:168-169), not 102 "Internal server error". | Decide create explicitly and record it. (a) Fork parity: port `ensure_tenant_model_id_for_params` (ref / legacy id / `"0"`), and restate the slice's prerequisite: a dataset created that way and later updated with another spelling of the same model gives `model_changed = true` in the fork (`"0" != 371717c0`), so the "no lab path" claim no longer holds once F-SET-4 lands. (b) Keep `EmbeddingModelID` on create as a recorded deviation (UUID where the fork stores `0`), in favour of the prerequisite; then drop the "Internal server error" claim for create (unreachable there in the fork; a refusal Go adds would need its own text and justification). Either way B7 and B11 split into create and update cells. | VERIFIED (code; Codex probe of the extracted functions: create `0`, update the model id) |
| 2 | Low | design:73-77 (amendment 2); route/models.go:109-120, :336-341, :353-358, :234-241 | `RefuseModelConfig` is not one fork outcome: besides the serving limits (https base_url, string `max_tokens`, non-string profile/runtime name: the fork accepts) it is also returned for a lone-surrogate escape and for nesting past `maxJSONDepth` (256) in a stored extra, which CPython decodes. The fork then accepts (dict), raises AttributeError at `.get` (non-dict scalar, e.g. `"\ud800"` -> "Internal server error"), or reaches a later check the Go port skipped: `providerInstance` decodes the instance extra before the model status check (:336-350), so `{"x":"\ud800"}` on a disabled model is `RefuseModelConfig` in Go (mapped to ok) and a LookupError -> "Tenant Model with name … not found" in the fork. The non-UTF-8 exception the amendment names also shares the same token (`storedKey` :89-90, `loadsError` :116-117), so the mapping as written cannot be implemented from the returned error. Unreachable on lab data. | Map only the serving-limit sites to ok; give the decode sites (lone surrogate, depth, non-UTF-8) a distinct error so the availability caller can tell them apart, and record them as a known unreachable gap with one test cell each (stays inside this slice). Following the fork exactly (decoding with `SurrogatePass`, as `storedKey` does) would change `loadsColumn`/`providerInstance`, which `kbEmbedding` and the vision selection share, where `SurrogateRefuse` protects the worker: a retrieval-path change outside this slice. | VERIFIED (code; Codex probes for the two surrogate shapes) |
| 3 | Low | design:93-94 (B8, B9) | B8 and B9 expect intermediate LookupError texts that `verify_embedding_availability` never returns: `resolve_model_config` catches the provider-instance LookupError ("Instance … not found", "Model … is disabled.", "… cannot be used as embedding model.") and falls to `get_model_config_by_type_and_name`, which with no legacy row raises "Tenant Model with name {ref} and type embedding not found" (tenant_model_service.py:518-525, :140-146). By id (`TenantModel id=… is disabled.`) the same fallthrough applies (the id has no provider, then the legacy name lookup). The Go port falls through the same way (models.go:451-461), so the implementation is right and only the rows are wrong. | B8, B9 (and a by-id disabled cell): 102 "Tenant Model with name {ref} and type embedding not found", generated by the vendored resolver. | VERIFIED (code; Codex probes) |
| 4 | Low | design:62-72 (amendment 1); fork_routes.go:516-529 | The fork's update recomputes `tenant_embd_id` also when `embd_id` is sent empty (`req["embd_id"] = kb.embd_id`, then `get_by_id` / `resolve_model_id`, dataset_api_service.py:802-811); Go keeps `kb.TenantEmbdID` on that branch (:517-528). Same result on every stored lab row (each `embd_id` resolves to its stored `tenant_embd_id`), but a `resolve_model_id` LookupError there is 102 "Internal server error" in the fork and an accept in Go. | State that `EmbeddingModelID` also runs on the empty-`embd_id` branch, or record the deviation. | VERIFIED (code + lab SELECT) |

## Verified clean

- Open item of amendment 1, update half: confirmed. `update_dataset` calls `resolve_model_id` after a successful
  availability check and does not catch its LookupError; the update route has `except OperationalError` ("Database
  operation failed") and `except Exception` -> 102 "Internal server error" (dataset_api.py:320-325), both before any
  store step (the refusal line at dataset_api_service.py:826). Create half: refuted (finding 1).
- Amendment 1 update fix resolves r1 finding 1: `…@HuggingFace` on b6d5 -> `resolve_model_id` falls back to the sole
  active `jina-runtime` -> 371717c0, equal to every stored b6d5 row, so `model_changed` stays false (B7 update right).
- On lab data (`tenant_llm` empty) `resolve_model_id` cannot fail after availability accepted: an accept needs a
  tenant_model id hit (the `get_by_id` branch) or a provider-instance hit, which uses the same provider/instance/model
  lookups. B11 is reachable only with a legacy row (`RefuseLegacyModel` -> ok, then "Provider name is required …" or
  "Provider … not found …") or a race; the cell needs a constructed `tenant_llm` row.
- Amendment 2, other classes: `RefuseLegacyModel` = the fork builds the legacy config and accepts
  (`_get_legacy_model_config_by_id` :45-81; `get_api_key` filters by type, so the type check at :160-171 cannot fire);
  `RefuseModelExtra` (invalid JSON, integer past the digit limit, non-dict extra) = the fork raises a non-LookupError
  -> "Internal server error"; the model-extra JSONDecodeError the fork swallows on the provider-instance path is
  already `{}` in Go (models.go:351-356).
- Amendment 3 resolves r1 finding 3; B6 = "Database operation failed" for an OperationalError-class store error.
- Amendment 4 resolves r1 finding 4 (catalog independent of the query flag). Unit tests that build a fork-profile
  DatasetService will need a catalog fixture.
- Amendment 5 resolves r1 finding 5.
- B10 (https base_url, otherwise valid) accepted: right; the fork only reads `extra_fields.get("base_url", "")`.

## Remaining risk

| Item | Regression or pre-existing |
|---|---|
| Finding 1: create's `tenant_embd_id` differs from the fork (fork `0`, Go UUID) unless option (a) is taken; option (a) instead opens the `model_changed` path the slice's prerequisite excludes. Operator/main-agent decision. | Pre-existing (Go create writes `ResolveInfo().ID` today); the amendment's "fork behaviour" claim for create is new and wrong. |
| Finding 2: decode-site cells (surrogate, depth, non-UTF-8) mapped by token; unreachable on lab data. | Regression of this slice if implemented as written (today the Go path never reaches these sites); unreachable. |
| Finding 3: wrong row texts only; implementation unaffected. | Design defect, no code effect. |
| Finding 4: empty-`embd_id` update branch. | Pre-existing; no effect on lab data. |
| Fork create with no `embd_id` stores `tenant_embd_id` NULL (`ensure_…` skips a missing key, `create_with_name` adds none); Go stores the tenant's `TenantEmbdID` (fork_routes.go:200). Outside the checked amendments. | Pre-existing; Go's value is the one the prerequisite needs. |

## Verdict

SHIP WITH FIXES (Codex: SHIP WITH FIXES). Amendments 3-5 resolve r1 findings 3-5; amendment 1 resolves the update
regression (r1 finding 1) but its create half needs the explicit decision in finding 1; amendment 2 needs the
decode-site split (finding 2); B8/B9 texts need correcting (finding 3). No further review round is needed for these
edits; the create decision goes to the operator if option (a) is preferred.
