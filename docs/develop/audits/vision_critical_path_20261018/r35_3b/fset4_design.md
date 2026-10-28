# 3b slice F-SET-4: the fork's embedding check on the fork profile (design, 2026-10-28)

From `fset4_enumeration.md` with its review r1 amendments (`review_fset4_enum_r1.md`). Prerequisite: F-SET-4a
(`fset4a_builtin_design.md`: fork-profile availability through the fork's resolver, and the fork catalog wired into
`DatasetService`). TIER complex. Option A (advisor, 2026-10-28): the lab's vectors come from the fork's runtime
client (`/embed`, `mode: passage`, `task: retrieval`); Go's HuggingFace client cannot reproduce them (enumeration
§2, review item 4), so the check runs the fork's code in the sidecar.

## Hard facts (verified this session)

- Fork guard `dataset_api_service.py:800-824` (`model_changed` = both `embd_id` and `str(tenant_embd_id)` differ,
  `kb.chunk_num` counter, refusal text, 102) before every store step; `check_embedding` `:1797-2020`; check route
  `dataset_api.py:1450-1470` (0 / `get_json_result(code=10, …, data)` / 102).
- The fork module cannot be imported in the worker (`api.apps` builds the app); route code runs in the sidecar as
  reviewed copies whose digests are pinned (the answer worker's `RouteCopyDriftTests` pattern).
- The query worker builds an embedding model from a Go-supplied config (`canonical_query.py:620-625`,
  `LLMBundle(kb.tenant_id, dict(models["embedding"], api_key=…))`) and denies the fork's own model lookups
  (`DENIED_LOOKUPS`, `:48-51`).
- Gateway shapes (`internal/forkquery/shapes.go`): S17 by-id text retrieve with the dense vector exists; no
  filter-only `{kb_id, available_int}` scroll. The registry scopes reads by delegation (datasets, tenants, flags).
- Lab check route today: 500 on Qdrant (probe 2026-10-28). UI: the select calls the check route on every model
  change and reverts on `code != 0`; the PUT guard is reachable through the API only until the frontend gate lands
  (review F7).
- Go's update pass runs up to three times on the vision path (review F1); TCM's sample costs about 980 scroll pages
  (review F5, estimate).

## Design

### Worker (query worker, `canonical_query.py`, `QUERY.md`)

1. New request frame `{"type": "embedding_check", "request_id", "token", "kb": <kb row as in retrieve>,
   "model": <owner-tenant resolved embedding config of the candidate, as models.embedding>, "embd_id": "<ref>",
   "check_num": <int>}`. Go has already run the fork's access, `get_by_id`, `embd_id`-required and availability
   steps (F-SET-4a resolver) and answers their refusals itself, in the fork's order.
2. A reviewed copy of `check_embedding`'s nested helpers (`_guess_vec_field` … `_clean`) and its body after those
   steps (from `n = int(req.get("check_num", 5))`: sampler call, per-sample loop, summary and verdict), digest-pinned; `settings.docStoreConn` is the worker's gateway connection (as
   retrieval), `emb_mdl = LLMBundle(kb.tenant_id, model)`. Result frame `{"type": "result", "request_id", "ok":
   true, "status": true | "not_effective" | false, "data": …, "message": …}`; an exception escaping the copy is the
   ordinary error frame.

### Gateway / registry

3. `Delegation.EmbeddingSample bool`: admits, for the one delegated dataset only, the sampler's scroll on the owner's
   text collection (`must kb_id` match-any, `must_not available_int < 1`, limit 256, payload, no vector, offset
   continuation; review item 5) and S17. No other delegation admits the new shape.

### Go

4. `DatasetService.forkEmbeddingCheck(ctx, kb, requesterTenant, embdID, checkNum)` (fork profile only): registers
   the delegation (owner tenant, the dataset, `EmbeddingSample`), sends the frame through the query pool, maps the
   result to the fork route's answer.
5. Check route (`handler/dataset.go:930`): on the fork profile, `forkEmbeddingCheck` with the fork route's
   pre-steps and answers (0 with data, code 10 with message and data, 102 with the message); the non-fork path is
   unchanged.
6. PUT guard: `updateForkDatasetPass` computes `model_changed` exactly as the fork (both halves; `tenant_embd_id`
   resolved as the fork: `TenantModelService.get_by_id(embd_id)` first, else the F-SET-4a resolver; a resolver
   `LookupError` is the fork's raise → 102, not NULL — review F10) after the name-duplicate check and the embedding
   resolution. When `model_changed && kb.chunk_num > 0` and the request carries no verdict, the pass rolls back and
   returns `*forkEmbeddingPending` (the `forkVisionPending` precedent). `UpdateForkDataset` runs the check **once**,
   outside any transaction and before any vision store step, then re-runs the update with the verdict; a refusing
   verdict answers the fork's text ("Cannot change the embedding model of a dataset with {n} chunk(s): {reason} …").
   The vision path receives the verdict and never samples again (review F1).
7. Verdict arithmetic as the fork: `round(mean, 6) >= 0.9` over unrounded sims (review F3); encoder exceptions are
   the fork's "Embedding failure. …" 102 (F4); `match_mode` is the last valid sample's (F11).
8. TOCTOU between the check and the write is the fork's own (it holds no lock); recorded, not closed.

## Shape table

| # | case | expected | pin |
|---|---|---|---|
| E1 | check route, compatible model (stub encoder reproduces the stored vectors) | 0, summary avg ≥ 0.9 | fork-generated golden |
| E2 | check route, incompatible | code 10, fork message, data | golden |
| E3 | no available chunks | 102 "No embedded chunks are available to compare." | golden |
| E4 | dimension mismatch / encoder raises | 102 "Embedding failure. …" | golden |
| E5 | missing collection | "No embedded chunks…" (empty sample) | golden |
| E6 | `available_int` missing on a point | counts as available | golden |
| G1 | PUT, model unchanged (either half equal) | no check | Go unit |
| G2 | PUT, changed, chunk_num 0 | no check, written | Go unit |
| G3 | PUT, changed, chunk_num > 0, verdict true | written | Go unit (fake check) |
| G4 | PUT, changed, chunk_num > 0, verdict refused | 102 fork text, row unchanged | Go unit + settings golden for the text |
| G5 | PUT on the vision path with a model change | check once, before the store steps | Go unit (call counter) |
| G6 | resolver LookupError on `tenant_embd_id` | 102, not NULL | Go unit |
| W1 | new scroll shape outside an `EmbeddingSample` delegation | refused | gateway unit |
| W2 | `EmbeddingSample` delegation, another dataset | refused | gateway unit |

Goldens: `total ≤ check_num` makes the sample deterministic (all offsets). The fork-generated golden runs the copied
body against the retrieval generator's fake Qdrant with a fixture flag that sets a point's dense vector to the stub
encoder's output for its own text (E1) and one that does not (E2).

## Acceptance (operator OK needed: lab data)

A second jina-v4 tenant_model on the same runtime (pass) and a model with another dimension (refusal) on a throwaway
dataset; check route and PUT both. Real encodes through the runtime (allowed in the lab).

## Deploy

Sidecar + binary together (new frame type in the query pool), 0 RUNNING, api recreate.

## Status after review r1 (`review_fset4_design_r1.md`, gpt-6-astra: DO NOT SHIP, 4 High / 8 Medium / 4 Low)

Not amended in place: a v2 design is needed. Inputs for v2:
- F1: the query worker and `route.CheckResult` accept only `retrieve`; a new operation needs worker dispatch, its own
  result decoder in the pool, QUERY.md frames and the error mapping.
- F2: `settings.docStoreConn` is closed in query mode; the copied sampler takes the Dealer's `conn` (recorded
  one-line deviation).
- F3: the `tenant_embd_id` fallback is `resolve_model_id` → handled by F-SET-4a amendment 1 (`route.EmbeddingModelID`;
  its LookupError answers 102 "Internal server error").
- F4: the check can outlive the API's 180 s `WriteTimeout` (`server.go:427`, not a context cancel) and the frontend's
  300 s; **measure first**: the fork sampler's duration and the worker's RSS on the TCM dataset (41,750 chunks) in the
  lab, read-only, before choosing a cap on `check_num`, a time budget or another sampler path.
- F5-F12 (model key/endpoint per candidate instance, owner-tenant resolve failure, imports of the copy, `tag_kb_ids`
  over-refusal, check-route pre-steps and JSON errors, raw `check_num`, gateway gating before `checkScroll`'s default
  branch, pool occupancy), F13-F16 (no settings-golden guard case yet, table gaps, verdict keyed by the model pair,
  cl100k load in query mode).

## Measurement for v2 (2026-10-28, read-only, operator-approved under D24)

Probe `r35_3b/fset4_sampler_probe.py` (stdlib, inside `ragflow-go-app-api-1`, direct REST to `qdrant-go`): the fork
sampler's filter-only scroll (`must kb_id`, `must_not available_int < 1`, limit 256, payload, no vector) over TCM
`415b04a6…` (tenant `18ae…`, chunk_num 41,750, the lab's largest dataset): **164 pages, 41,750 points, 4.35 s / 3.37 s**
(two runs), **RSS 22 → 550 MiB** holding the parsed payloads. A check is 1 + n (default 5) such scrolls: about 20-30 s
of raw reads before the gateway's per-page validation and `_point_to_hit`, under the 180 s write timeout; the payload
memory (≥ 0.5 GiB per scroll, more with the hit dicts) on top of the query worker's import footprint is the binding
constraint (`fork_sidecar.query`: 1 worker, `max_rss_mib` 3072, queue 4), and a check holds the only query worker for
its duration.

Option for v2 suggested by the measurement: Go samples natively (the count, the fork's `random.sample` offsets over
`min(total, 1000)`, one scroll in Qdrant's id order instead of 1 + n, the by-id read with the dense vector — the same
chunk selection, since each fork scroll returns the same id order) and the worker only encodes `[title, txt_in]`
with the fork's `LLMBundle` (a small `encode` operation); the verdict arithmetic stays the fork's copied code on the
worker side or is pinned against it. To be weighed against running the copied body in the worker with a
dedicated pool.
