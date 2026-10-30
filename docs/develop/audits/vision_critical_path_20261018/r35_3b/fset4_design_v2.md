# 3b slice F-SET-4 v2: the fork's embedding check on the fork profile (design, 2026-10-30)

Replaces `fset4_design.md` (review r1 `review_fset4_design_r1.md`, DO NOT SHIP). Inputs: `fset4_enumeration.md` and
its review, the r1 findings F1-F16, and the sampler measurement (`fset4_design.md` § "Measurement for v2"). TIER
complex. Prerequisite F-SET-4a is deployed (`73002f919`: `forkEmbeddingAvailability`, `route.EmbeddingModelID`).

## Hard facts (verified 2026-10-30)

- Fork (read-only, `/home/jo/rf/ragflow_p1`): guard `dataset_api_service.py:801-822` (`model_changed` = `req["embd_id"]
  != kb.embd_id and str(req.get("tenant_embd_id")) != str(kb.tenant_embd_id)`; `kb.chunk_num` truthy; `check_embedding`
  with `{"embd_id"}` only, so `check_num` is 5; `compatible is not True` → "Cannot change the embedding model of a
  dataset with {n} chunk(s): {reason} Re-parse …", `reason` = the dict's `message` or the string). `check_embedding`
  `:1797-2019`. Route `dataset_api.py:1454-1470`: `not req or not req.get("embd_id")` → 102 "`embd_id` is required."
  first; `True` → 0 with data; `"not_effective"` → `get_json_result(code=10, message, data)`; else 102 with the
  message; any exception → 102 "Internal server error".
- Order inside `check_embedding`: `accessible` → "no authorization"; `get_by_id` → "Invalid Dataset ID"; `embd_id`
  required; `verify_embedding_availability(embd_id, requester)`; `resolve_model_config(kb.tenant_id, EMBEDDING,
  embd_id)` (owner tenant; LookupError → 102 "Internal server error", r1 F6); `LLMBundle`; `n = int(check_num)`;
  sampler; per-sample loop; verdict.
- Go's Qdrant `DocEngine` (`internal/engine/qdrant/docengine.go`) already mirrors `qdrant_conn.py`: `Search`
  (`:349-416`) is the scroll branch (exact total = number of scrolled points, offset/limit window over scroll order)
  but admits only a `doc_id` filter, which is why the lab check route answers 500 today; `GetChunk` (`:495-530`)
  is `get` (payload + `q_<dim>_vec` from the dense vector; a missing collection or another dataset's point reads as
  absent).
- The query worker (`canonical_query.py` `Worker.handle`, `:657`) accepts only `retrieve` frames
  (`BoundaryError("frame_type")` ends the worker); Go's pool validates every answer with `route.CheckResult`
  (`route/frame.go:50`, `DisallowUnknownFields`) and kills the worker on a rejected frame (`pool.go:285`). The pool
  is built in `server/api/fork_retrieval.go:112-129` and today reaches only the retrieval route.
- The worker's embedding key is `/run/secrets/model-api-key` (`canonical_index.MODEL_KEY_FILE`; no mount = empty
  key). The lab API container mounts no `model-api-key`, so the lab's embedding runtime is keyless.
- The API server's `WriteTimeout` is 180 s (`server/api/server.go:432`); only the fork retrieval route lifts it
  (`route/handler.go:35-61`, `SetWriteDeadline`).
- Measurement (2026-10-28): one filter-only scroll over TCM (41,750 points, payload, no vector) is 164 pages,
  3.4-4.4 s, and 550 MiB of parsed payloads in Python.

## Decision: Go samples, the worker judges

The stored vectors come from the fork's runtime client, so the encode must run in the worker (Option A of
2026-10-28 holds). The sampler does not: it is plain store reads that Go's Qdrant engine already mirrors. v2 splits
`check_embedding` at the sample list:

- **Go** runs every step up to and including the sampler, in the fork's order, and builds the fork's sample dicts.
- **The worker** runs a digest-pinned copy of the per-sample loop and the verdict (from `results, eff_sims = [], []`
  to the end), with `emb_mdl = LLMBundle(kb.tenant_id, model)`, and returns the fork's `(status, result)` pair.

Consequences: the worker reads nothing from the store (no gateway delegation, no new gateway shape: r1 F2, F11 and
W1-W2 fall away); the check holds a query worker only for the encodes (n calls, default 5), not for 1 + n full
scrolls (F4 memory, F12 occupancy); the Python copy is about 50 lines plus four helpers instead of the whole
function.

Rejected: running the whole copied body in the worker (r1 design). It needs the new gateway shape and an exclusive
delegation, holds the only query worker for 1 + n scrolls (about 20-30 s and ≥ 0.5 GiB per scroll on TCM), and
gains nothing in parity: Go's engine is already the reviewed mirror of the same `qdrant_conn` reads.

## Design

### 1. Go sampler (`service/dataset`, fork profile only)

`forkEmbeddingSample(ctx, kb, n)` mirrors `sample_random_chunks_with_vectors(conn, kb.tenant_id, kb.id, n)`:

1. Collection `ragflow_<kb.tenant_id>`; absent → `[]` (the fork's `not_found` branch).
2. **One** scroll with the fork's filter (`kb_id` match-any `[kb.id]`, `must_not available_int < 1`, so a missing
   `available_int` counts as available, enumeration E6) and the projection `doc_id` only. `total` = number of points.
   The fork scrolls 1 + n times and picks `hits[off]` each time; with no write in between every scroll returns the
   same order (Qdrant scroll order is the storage-id order), so one scroll and `ids[off]` select the same chunks.
   Concurrent writes between the fork's scrolls are the fork's own TOCTOU; recorded, not reproduced.
3. `total <= 0` → `[]`. `n = min(n, total)`; `limit = min(total, 1000)`; `n < 0` or `n > limit` → the fork's
   `random.sample` ValueError (§4, 102 "Internal server error"). Offsets = `n` distinct values of `[0, limit)`,
   uniformly drawn (`rand.Perm(limit)[:n]`), sorted. Unseeded, as the fork.
4. Per offset: `GetChunk(collection, id, [kb.id])` → `full_doc` (nil → `{}`); the sample dict exactly as the fork
   builds it: `chunk_id`, `kb_id`, `doc_id`, `doc_name` (= `docnm_kwd`), `vector_field` (first key ending `_vec`, or
   null), `vector_dim`, `vector` (floats; the GaussDB branch does not apply), `page_num_int`, `position_int`,
   `top_int`, `content_with_weight` (or `""`), `question_kwd` (or `[]`). Key order of `full_doc` decides
   `_guess_vec_field` in the fork; `GetChunk` adds exactly one `q_<dim>_vec` key and a text point carries no other
   `_vec` key, so the choice is unique (pinned, §7 E9).

Engine change: `DocEngine` gets one new method for step 2 (`ScrollAvailableIDs(ctx, collection, kbID)`: the fork's
filter, `doc_id` projection, the existing `scrollChunks` loop and its duplicate/non-advancing checks). `Search`
keeps refusing the filter (its Gate Q1 backstop stays). The upstream `CheckEmbedding`/`sampleRandomChunksWithVectors`
path is not used on the fork profile and is not changed.

### 2. Worker operation `embedding_check` (`canonical_query.py`, `QUERY.md`)

Frame (Go → worker): `{"type": "embedding_check", "request_id", "kb": {"id", "tenant_id"}, "model": <embedding
config in models.embedding's shape, credential-free>, "samples": [<§1 sample dicts>]}`.

- `Worker.handle` dispatches on `type` (`retrieve` | `embedding_check`); any other type stays a protocol error
  (r1 F1). The check frame has its own validator (r1 F8): `kb` = exactly `{id, tenant_id}` (identifiers), `model`
  through `_model_config(..., "embedding", "embedding_model_config")` and the endpoint allow-list
  (`model_endpoint`), `samples` = a list of at most 1000 dicts with exactly the §1 keys and JSON types, `vector`
  a list of finite numbers. No `token`, no delegation: the binding carries the tenant only, and every store or
  gateway access is denied (the worker has no delegated read to make).
- `emb_mdl = LLMBundle(kb.tenant_id, dict(model, api_key=self.keys["model"], model_type="embedding"))`, as
  `retrieve` (r1 F5 key injection).
- The copy (`vision_sidecar/fork_embedding_check.py`, digest-pinned like the answer worker's route copies,
  `RouteCopyDriftTests` pattern): `_to_1d`, `_cos_sim`, `_clean` and the body from `results, eff_sims = [], []` to
  the end of `check_embedding`, unchanged except that it is a function of `(dataset_id, embd_id, emb_mdl,
  samples)`. Its namespace (r1 F7): `re` and `logging` (stdlib), `numpy as np`, `RetCode` from
  `common.constants`, nothing else; `_guess_vec_field`/`_as_float_vec` stay on the Go side (§1). The provenance
  header names the source lines and the one structural deviation (function boundary).
- Result frame: `{"type": "result", "request_id", "ok": true, "check": {"status": true | "not_effective" | false,
  "result": <the fork's second element: data dict, the not_effective dict, or the message string>}}`. An exception
  escaping the copy (the encoder, numpy) is the ordinary `ok: false, error` frame; the copy itself catches the
  encoder's exceptions as the fork does (`"Embedding failure. …"`, r1 F4/E4).
- `route.CheckResult` becomes operation-aware: a second strict struct for the check answer (`check` instead of
  `ranks`); the pool's `CheckAnswer` accepts a frame that matches either and nothing else (r1 F1).

### 3. Go check service (`DatasetService.forkEmbeddingCheck`)

Inputs: dataset id, requester tenant, `embd_id` (string), raw `check_num` (JSON value or absent). Steps, in the
fork's order, each answering as the fork:

1. `accessible(dataset_id, requester)` → 102 "no authorization"; `get_by_id` → 102 "Invalid Dataset ID".
2. `embd_id` empty → 102 "`embd_id` is required." (the service's own check; the route's comes first, §4).
3. `forkEmbeddingAvailability(requester, embd_id)` (F-SET-4a) → its refusal text.
4. Owner resolution: `resolveModelConfig(kb.tenant_id, EMBEDDING, embd_id)` (F-SET-4a resolver); a LookupError →
   102 "Internal server error" without a frame (r1 F6).
5. Lab admission of the candidate (r1 F5): its endpoint must be in `fork_sidecar.query` endpoints and its instance
   key must equal the worker's key (the same file, read by Go; absent = empty); else 102 with a named lab refusal
   (`… (lab refusal fork_embedding_check_model)`). In the lab today: keyless jina runtime endpoints pass.
6. `n = pyInt(check_num)` (absent → 5), the port of Python's `int()` for JSON values (r1 F10): integer → itself;
   float → truncated toward zero; `true`/`false` → 1/0; string → `int(str)` (surrounding whitespace, one sign,
   decimal digits with single `_` between digits; anything else ValueError); `null`, list, object → TypeError.
   An error → 102 "Internal server error" (the route's except). Runs before the sampler, as in the fork.
7. Sampler (§1). Then the frame (§2) even for an empty sample list, so "No embedded chunks are available to
   compare." comes from the copied verdict (E3, E5).
8. Map the worker's `(status, result)`: `true` → 0 with data; `"not_effective"` → code `result["code"]` (10),
   `result["message"]`, `result["data"]`; `false` → 102 with the string. `ok: false` with `error` → 102 "Internal
   server error"; `refused`/`boundary` → 102 with a named lab refusal; transport errors (deadline, crash,
   `ErrBusy`) → 102 "Internal server error" plus the lab log line.

Pool and admission (r1 F12): the check uses the existing query pool (one request per worker, queue 4). A check is
n encodes (default 5; the measured TCM sampler cost stays in Go), so it occupies a worker for seconds, like a
retrieval. `ErrBusy` answers as in step 8. No separate pool.

Deadline (r1 F4): the check's context deadline is `fork_sidecar.query` timeout (as retrieval); both routes that run
it lift the API write deadline to that deadline plus `route.WriteMargin` with `http.NewResponseController`, as
`route/handler.go` does. Upper bound on cost: `n ≤ 1000` (the fork's own `random.sample` bound once `total > 1000`;
for smaller datasets `n ≤ total`), at most 1000 by-id reads and 1000 encodes; no lab cap is added (the fork has
none), and a run past the deadline is a transport error (step 8).

### 4. Check route (`handler/dataset.go` `CheckEmbedding`)

On the fork profile (dataset's `fork_profile`), the handler reads the raw body itself (r1 F9): unparsable JSON →
102 "Internal server error"; not an object → 102 "Internal server error" (the fork's `req.get` AttributeError);
`not req` or a falsy `embd_id` (Python truthiness of the JSON value) → 102 "`embd_id` is required."; a truthy
non-string `embd_id` → 102 "Internal server error" (lab: the fork would hand the value to
`verify_embedding_availability`; recorded as a lab gap with a cell). Then `forkEmbeddingCheck`. The non-fork path
is unchanged.

### 5. PUT guard (`updateForkDatasetPass` / `UpdateForkDataset`)

1. In the `embd_id` block, after `tenantEmbdID` is resolved (already the fork's `get_by_id` → `resolve_model_id`
   via `route.EmbeddingModelID`, r1 F3; its LookupError already answers 102 "Internal server error"), compute
   `modelChanged = embdID != kb.EmbdID && pyStr(tenantEmbdID) != pyStr(kb.TenantEmbdID)` (`pyStr(nil)` = "None").
2. `modelChanged && kb.ChunkNum > 0` and the pass carries no verdict → the pass rolls back and returns
   `*forkEmbeddingPending{embdID, tenantEmbdID}` (the `forkVisionPending` precedent). The pagerank refusal and every
   later step have not run yet; every earlier refusal has answered (fork order: vision guards, name, availability,
   guard, pagerank).
3. `UpdateForkDataset` runs `forkEmbeddingCheck(dataset, requester, embdID, absent)` **once**, outside any
   transaction and before any vision store step (r1 F1 of the enumeration review: the vision path runs the pass up
   to three times). A verdict other than `true` answers 102 with the fork's text built from the reason (§3 step 8's
   message, or the not_effective dict's `message`); a transport or `ok: false` error answers 102 "Internal server
   error" (the fork's `thread_pool_exec` re-raises into the route's except).
4. With a passing verdict the update re-runs with `verdict{embdID, tenantEmbdID}` passed to every
   `updateForkDatasetPass` call, including the vision path's three. A pass whose recomputed pair differs from the
   verdict's (the rows changed in between) returns `*forkEmbeddingPending` again; the caller checks at most twice,
   then answers 102 "Database operation failed" (r1 F15: the verdict is keyed, Go computes no verdict itself).
5. `kb.ChunkNum` is the counter (as the fork); a dataset with a counter and no points answers "No embedded chunks
   are available to compare." inside the fork text (enumeration fact, fork behavior).

### 6. Settings golden (r1 F13)

`harness/gen_fork_settings_golden.py` gains guard cases with a stub `check_embedding`: a string reason, a
not_effective dict reason, and a changed model with `chunk_num` 0 (no check), plus one case where the guard refuses
before the pagerank refusal. Regenerated; the Go golden test reads the new cases.

## Shape table

| # | case | expected | pin |
|---|---|---|---|
| E1 | compatible model (stub encoder reproduces the stored vectors) | 0, data, `avg_cos_sim ≥ 0.9` | fork-generated check golden (copied body vs the fork's function on the same samples) |
| E2 | incompatible | code 10, fork message, data | golden |
| E3 | no available chunks (`total` 0) | 102 "No embedded chunks are available to compare." | Go unit + golden |
| E4a | dimension mismatch | 102 "Embedding failure. The dimension (…) … original (…)" | golden |
| E4b | encoder raises | 102 "Embedding failure. {e}" | golden |
| E5 | missing collection | as E3 | Go unit (engine fake 404) |
| E6 | `available_int` missing on a point | counted and sampled | engine unit (filter body) + Qdrant integration |
| E7 | all samples `no_text` / `no_stored_vector` | 102 "No embedded chunks …", per-sample reasons not returned | golden |
| E8 | `match_mode` = last valid sample's; `round(mean, 6) ≥ 0.9` over unrounded sims | as the fork | golden (a case at the 0.9 edge) |
| E9 | sample dict from `GetChunk` | the fork's keys, `vector_field` `q_<dim>_vec`, absent point → `{}` → `no_text`/`no_stored_vector` | Go unit |
| S1 | one scroll, offsets sorted, `n = min(n, total)`, `limit = min(total, 1000)` | ids at the offsets | Go unit (injected rand) |
| S2 | `n < 0`; `n > 1000` with `total > 1000` | 102 "Internal server error" | Go unit |
| N1 | `check_num` 3, "3", " 3 ", "1_0", 2.7, -2.7, true, absent | 3, 3, 3, 10, 2, -2 (→ S2), 1, 5 | Go unit (pyInt) |
| N2 | `check_num` "x", "2.5", "1__0", null, [], {} | 102 "Internal server error" | Go unit |
| R1 | empty body, `{}`, `{"embd_id": ""}`, `{"embd_id": null}` | 102 "`embd_id` is required." | handler unit |
| R2 | invalid JSON; JSON list body | 102 "Internal server error" | handler unit |
| R3 | `{"embd_id": 5}` | 102 "Internal server error" (lab gap) | handler unit |
| R4 | no access; unknown dataset | "no authorization"; "Invalid Dataset ID" | service unit |
| R5 | availability refusal | F-SET-4a text | service unit |
| R6 | owner cannot resolve the candidate | 102 "Internal server error", no frame | service unit (frame counter) |
| R7 | candidate endpoint not allow-listed, or instance key ≠ worker key | 102 named lab refusal, no frame | service unit |
| P1 | worker `ok:false error`, `refused`, `boundary`, deadline, `ErrBusy` | 102 "Internal server error" / named lab refusal | service unit (fake pool) |
| P2 | check answer frame with unknown key, or `ranks` and `check` together | `CheckResult` rejects | route unit |
| P3 | `embedding_check` frame with extra/missing keys, non-finite vector | `boundary` answer, worker stays | worker unit (lab image) |
| P4 | unknown frame type | protocol error, worker exits | worker unit |
| G1 | PUT, model unchanged (either half equal) | no check | Go unit |
| G2 | PUT, changed, `chunk_num` 0 | no check, written | Go unit |
| G3 | PUT, changed, `chunk_num` > 0, verdict true | written | Go unit (fake check) |
| G4 | PUT, changed, `chunk_num` > 0, verdict string / not_effective | 102 fork text, row unchanged | Go unit + settings golden (§6) |
| G5 | PUT on the vision path with a model change | check once, before the store steps | Go unit (call counter) |
| G6 | `resolve_model_id` LookupError | 102 "Internal server error" | Go unit (exists from F-SET-4a; re-asserted) |
| G7 | vision + embedding change, check passes, vision path refuses later | vision refusal, row unchanged | Go unit |
| G8 | rows change between check and pass (pair differs) | re-check once, then "Database operation failed" | Go unit |
| G9 | guard before the pagerank refusal | guard text | settings golden |
| W1 | worker encodes through the copied path in the lab image (cl100k via `TIKTOKEN_CACHE_DIR`) | encodes | worker unit in the lab image (r1 F16) |

The check golden runs the fork's real `check_embedding` (reviewed copy of the module in the harness, its sampler
replaced by the fixture samples) and the copied body on the same samples with the same stub encoder, and pins both
`(status, result)` pairs equal.

## r1 findings → v2

F1 §2 dispatch, own validator, operation-aware `CheckResult`, §3 step 8 error mapping. F2 gone (no store access in
the worker). F3 already in F-SET-4a (`route.EmbeddingModelID`), §5.1. F4 §3 deadline, §1 one scroll in Go. F5 §2
key injection, §3 step 5. F6 §3 step 4, R6. F7 §2 namespace. F8 §2 own validator (no `tag_kb_ids`/`KB_FIELDS`).
F9 §4, R1-R3. F10 §3 step 6, N1-N2, S2. F11 gone (no gateway shape). F12 §3 pool paragraph. F13 §6. F14 E4a/E4b,
E7, R4-R6, G7; the fake-Qdrant question is gone (the golden feeds samples directly). F15 §5.4, G8. F16 W1.

## Acceptance (operator OK needed: lab data)

On a throwaway dataset with chunks: a second jina-v4 tenant_model on the same runtime (pass, 0) and a model with
another dimension on an allow-listed keyless endpoint (102 "Embedding failure. The dimension …"), through the check
route and the PUT; one check on TCM (read-only route; check duration and API RSS logged). Real encodes through the
runtime (allowed in the lab).

## Deploy

Sidecar + binary together (new frame type), 0 RUNNING ingestion, `vision_tool verify`, api recreate, smoke one
retrieval per test dataset, log scan.
