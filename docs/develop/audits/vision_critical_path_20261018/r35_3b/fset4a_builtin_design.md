# 3b slice F-SET-4a: fork-profile embedding availability uses the fork's resolver (design, 2026-10-28)

From `fset4_enumeration.md` amendment 2 (review F15, High, lab defect). Prerequisite of F-SET-4 (advisor, 2026-10-28):
after this slice no lab-reachable path makes `model_changed` true until a second embedding instance exists.

## Hard facts (verified this session, main `d711c1ddb`)

- Fork `api/utils/api_utils.py:654-700` `verify_embedding_availability(embd_id, tenant_id)` = `resolve_model_config(
  tenant_id, EMBEDDING, embd_id)`; a `LookupError` answers `(False, str(e))`, which `update_dataset` /
  `create_dataset` return as code 102 with that text (`dataset_api.py:315-321`).
- Go fork routes call `DatasetService.verifyEmbeddingAvailability` (`service/dataset/embedding.go:284-290`):
  `ModelFactory.ResolveInfo`, whose `@Builtin` branch always succeeds (`GetBuiltinEmbeddingModel`,
  `entity/models/builtin.go:172`; `model_factory.go:781-810`), and whose error texts are Go's, not the fork's.
- `internal/forkquery/route/models.go:451-462` `resolver.resolveModelConfig` is a port of `resolve_model_config`
  (by id, provider instance without the TEI branch — the lab has no `tei-` profile, legacy name), returning the
  fork's `LookupError` texts as `*pyExc` (`answers.go:65-85`); pinned by the retrieval goldens' model-resolution cases.
  It needs a `route.Store` (`DBStore{DB}`) and a `route.Catalog` (`forkrun.LoadFactoryCatalog`, as
  `server/api/fork_retrieval.go:74`).
- `service/dataset` → `forkquery/route` adds no import cycle (route imports common, dao, entity, forkquery,
  forkquery/worker, ingestion/forkrun, pyvalue; `service` already imports route in `chat_fork.go`).

## Impact checked (writers the check reaches)

Callers of `verifyEmbeddingAvailability` (grep): `fork_routes.go:202` (fork create), `fork_routes.go:522` (fork
update), `crud.go:145` (non-fork create), `update.go:271` (non-fork update). Only the two fork-route sites change;
both are fork-profile only (`ForkSettingsMode`). The non-fork sites keep Go's resolver.

## Design

1. `route.EmbeddingAvailability(ctx, store, catalog, tenantID, ref) (ok bool, message string, err error)`
   (exported, in `models.go`): runs `resolveModelConfig(tenantID, "embedding", ref)`; a `LookupError` → `(false,
   its str)`; another error → `err` (the fork lets it propagate: the route's `except Exception` answers 102
   "Internal server error"); success → `(true, "")`.
2. `DatasetService` gets the fork catalog on the fork profile (a setter called where the fork retrieval route is
   built, or a lazily loaded catalog from the sidecar dir; the design picks the setter beside `SetForkRetrieval`).
   The two fork-route sites call `EmbeddingAvailability` with the requester's tenant; `ok=false` → `forkRefusal(102,
   message)`; `err` → `forkRefusal(102, "Internal server error")`.
3. Unchanged in this slice: the `tenant_embd_id` resolution (`ResolveInfo(...).ID`; F2 shows it equals the fork for
   every stored lab shape; F10's error swallowing is recorded for F-SET-4).

## Shape table

| # | request `embd_id` (fork profile) | expected |
|---|---|---|
| B1 | `bge-m3@Builtin` on update of a dataset with chunks | 102, the fork's LookupError text; row unchanged |
| B2 | same on create | 102, same text; no row |
| B3 | the dataset's own `jinaai/jina-embeddings-v4@jina-runtime@HuggingFace` | accepted (unchanged) |
| B4 | the tenant_model id of that model | accepted |
| B5 | `unknown@NoSuchProvider` | 102, fork text |
| B6 | store read error inside the resolver | 102 "Internal server error" |
| N1 | non-fork create/update with `x@Builtin` | Go's behaviour (unchanged) |

Texts for B1/B5 are taken from the route resolver's own goldens or computed by the vendored resolver in the lab image
(`gen_retrieval_goldens.py` world), not hand-written. Mutants: keep `ResolveInfo` (B1, B2 pass the guard → fail);
swallow `err` as ok (B6).

Verification: `go-lab-test.sh ./internal/service/dataset/... ./internal/forkquery/route/...`, all-unit. Deploy with
the next binary.

## Amendments after review r1 (`review_fset4a_design_r1.md`, gpt-6.1-sol; findings 1 and 3 re-checked by the main agent)

1. (F1, High) The `tenant_embd_id` step moves into this slice; otherwise the ported availability admits
   `jinaai/jina-embeddings-v4@HuggingFace` on a tenant whose only HuggingFace instance is `jina-runtime` (the fork's
   `_resolve_instance_for_model` falls back to the sole active instance for a missing `default`,
   `tenant_model_service.py:495-515`; Go's `ResolveInfo` refuses, `model_factory.go:840-849`), and update writes
   `tenant_embd_id = NULL` where the fork writes `371717c0…` — a new `model_changed` path. Port:
   `TenantModelService.get_by_id(embd_id)` found → the ref itself; else `resolve_model_id`
   (`tenant_model_service.py:681-705`: TEI branch omitted as elsewhere, "Provider name is required …", provider,
   `_resolve_instance_for_model`, model by type and name, else "Model {ref} not found for type embedding."), as
   `route.EmbeddingModelID`. On both fork routes. A `LookupError` here is not caught by `update_dataset` /
   `create_dataset`: it reaches the route's `except Exception` → 102 "Internal server error" (to be confirmed for
   create by the r2 check).
2. (F2) Lab refusal classes of the resolver: `RefuseModelConfig` and `RefuseLegacyModel` (configs the fork accepts
   that the retrieval worker cannot serve: https base_url, a string `max_tokens`, a non-string profile, a legacy
   `tenant_llm` row) mean **available** here (ok = true), except a column that is not UTF-8 (the fork's driver raises
   reading the row → "Internal server error"); `RefuseModelExtra` (the fork raises decoding a stored extra) →
   "Internal server error".
3. (F3) `verify_embedding_availability` catches its own errors (`api_utils.py:690-699`): `OperationalError` →
   "Database operation failed", any other exception → "Internal server error"; both 102. B6 becomes "Database
   operation failed" for a store read error.
4. (F4) The catalog is loaded from `fork_sidecar.dir` whenever the fork profile is on, independent of the query
   route; a missing catalog is a start-up failure of the fork profile, not a nil at request time.
5. (F5) Correction: the retrieval goldens pin the resolver for rerank and chat refs, not embedding refs; the port
   also omits the TEI branch of `get_model_config_by_type_and_name` (`:96-112`). Neither production nor the lab sets
   `COMPOSE_PROFILES`/`TEI_*` (review, read-only). The B-row texts are generated by the vendored resolver in the lab
   image, not hand-written; comments updated.
6. (F6) Rows added:

| # | case | expected |
|---|---|---|
| B6 | store read error | 102 "Database operation failed" |
| B7 | `jinaai/jina-embeddings-v4@HuggingFace` (instance fallback), create and update | accepted; `tenant_embd_id` = the sole active instance's model id; update of a dataset with chunks writes the same id as before |
| B8 | a team member's request with the owner's `@jina-runtime@` ref | 102 "Instance jina-runtime not found for model …" (requester's tenant) |
| B9 | the model disabled / unsupported | 102 "Model … is disabled." / "… cannot be used as embedding model." |
| B10 | an instance with an https base_url (RefuseModelConfig class) | accepted |
| B11 | `resolve_model_id` LookupError | 102 "Internal server error", row unchanged |

Texts known now (vendored resolver, review): B1 "Tenant Model with name bge-m3@Builtin and type embedding not
found", B5 "Tenant Model with name unknown@NoSuchProvider and type embedding not found".

## Amendments after review r2 (`review_fset4a_design_r2.md`, gpt-6.1-sol, SHIP WITH FIXES; last round)

1. (F1) Create is not update. The fork's `create_dataset` stores `tenant_embd_id` through the non-strict
   `ensure_tenant_model_id_for_params` (`dataset_api_service.py:462`, `tenant_utils.py:32-58`: the ref when it is a
   tenant_model id, else a legacy `tenant_llm` id, else the sentinel `0`) and the create route answers a
   `LookupError` with **101** `str(e)` (`dataset_api.py:168-169`). **Assumption (reversible, operator to confirm):
   option (b), a recorded deviation**: Go's create keeps storing the resolved tenant_model id (today's behaviour),
   because a stored `0` would make a later update with another spelling of the same model `model_changed = true`;
   create gets only the ported availability check (B1/B2, B5) and its 101/`str(e)` mapping. The id resolution and the
   102 "Internal server error" mapping (amendment 1, B11) apply to **update only**. Whether the fork's `0` sentinel is
   a production defect is left open (not registered).
2. (F2) `RefuseModelConfig` is split: the serving-limit sites (https base_url, string `max_tokens`, non-string
   profile/runtime name) → available; the decode sites (lone-surrogate escape, nesting > 256, non-UTF-8 column) get a
   distinct error, answered "Internal server error", recorded as an unreachable gap (one cell each). The shared
   `providerInstance` decoding is not changed (retrieval uses it).
3. (F3) B8 and B9 expect 102 "Tenant Model with name {ref} and type embedding not found" (`resolve_model_config`
   falls through to the legacy lookup).
4. (F4) Pre-existing, recorded: the fork recomputes `tenant_embd_id` for an empty `embd_id` on update; Go keeps the
   stored one (no effect on lab data). Also pre-existing: a fork create without `embd_id` stores `tenant_embd_id`
   NULL, Go stores the tenant's id.

Remaining risk (r2): F1 pre-existing in code (Go create already stores `ResolveInfo().ID`); F2 would have been a
regression as written in r1, unreachable on lab data; F3 text only; F4 pre-existing.

## Record (2026-10-28, worktree `/home/jo/rf/ragflow_go-fset4a`)

- `internal/forkquery/route/embedding.go`: `EmbeddingAvailability` (the ported `resolve_model_config` with the
  r1/r2 class mapping), `EmbeddingModelID` (`get_by_id`, else `resolve_model_id`), `EmbeddingModelIDFailure`.
  `models.go`: `instanceForModel` (`_resolve_instance_for_model`, now shared by `providerInstance`); decode sites
  return `refusedDecode()` (same refusal code and message for retrieval, `labError.decode` set).
- `service/dataset/fork_routes.go`: create and update call `forkEmbeddingAvailability` and `route.EmbeddingModelID`
  (create: the resolved id, option b); `SetForkModels`; without it a named refusal `fork_models`.
  `server/api/fork_models.go` loads the catalog from `fork_sidecar.dir` whenever the fork profile and the sidecar
  are configured.
- Pins: `route/embedding_test.go` (B1, B3-B10, RefuseModelExtra, decode gap, B6; `EmbeddingModelID` texts and
  failure mapping), `service/dataset/fork_embedding_test.go` (update B1 row unchanged, update B7 stores tm-1, create
  B2 no row and B7 tm-1, no fork models). B9 has two cells: with the golden world's legacy row of the same name the
  fork also answers available; without legacy rows (the lab) the fall-through text.
- Mutants (all killed): m1 the old Go availability (3 dataset cells), m2 no instance fallback (ModelID + 2 dataset
  cells), m3 serving limits refused (B10), m4 decode flag ignored (decode cell), m5 store error as internal (B6).
- `go-lab-test.sh` all-unit EXIT 0, 147 ok.
- Diff review r1 (`review_fset4a_diff_r1.md`, gpt-6.1-sol, SHIP WITH FIXES, five Low; applied): (F1, recorded
  deviation) on create an `EmbeddingModelID` failure answers like update (102 "Internal server error" / "Database
  operation failed"); it is reachable only through a legacy `tenant_llm` row (the lab has none), with which the fork
  creates the dataset and stores the legacy id — legacy rows are not served by the lab (D24 create deviation).
  (F2) Without the catalog the refusal is at request time, not start-up (the fork routes' validator needs the same
  `fork_sidecar.python` and `.dir`, so only tests reach it); the text names both keys. (F3) B3/B7 availability
  cells drop the golden world's legacy rows (otherwise the legacy fall-through answers available). (F4) Cells for
  the other decode sites (depth in an instance extra, depth and non-UTF-8 in `api_key`; mutants m6/m7 killed).
  (F5) The wiring call moved above the retrieval comment. Also `gofmt` of `forkindex/toc_test.go` (slice 5).
