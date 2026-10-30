# Review: fset4_design_v2.md (round 2, Grok grok-4.7, TIER complex, 2026-10-30)

Verdict SHIP WITH FIXES; findings 1-5 verified and applied; remaining risk recorded in the design.

I'll review the v2 design against the round-1 findings and the current code, starting with impact on the symbols the design changes and a full read of the amended design.The amendment commit only touches the design and the round-1 review. Next I’ll diff those edits and check the symbols they change against the fork and the Go code.SHIP WITH FIXES. The Go-samples / worker-judges split still holds, and the round-1 amendments fix findings 1–7. One new pin contradicts the sampler the amendment just specified: a raw `check_num` above 2^53 is not an internal error on every dataset.

## Impact checked

File-scoped `codegraph callers` / `impact`. A bare `codegraph impact DocEngine.Search` hits every `Search` in the repo; the rows below are the file-scoped ones.

- `DocEngine.Search` (`internal/engine/qdrant/docengine.go:351`). Direct callers: the interface at `internal/engine/engine.go:54`, and the qdrant tests (`docengine_test.go:261`, `:325`, `:364`, `:870`, `docengine_fork_test.go:14`, `docengine_integration_test.go:23`). Through the interface the method is on the ingestion, retrieval, chunk, graph, memory, and wiki paths. v2 leaves the Gate Q1 refusal in place (`docengine.go:365-367`). `scrollChunks` (`docengine.go:421`) has one caller today, `Search` at `:395`. A second caller is safe only while the duplicate and non-advancing checks (`:432-447`) stay. `parseChunkCondition` rejects `available_int` without `doc_id` (`:232-234`), so `ScrollAvailableIDs` cannot be a `Search` call.
- `GetChunk` (`docengine.go:495`). Callers: `engine.go:55`, `TestGetChunkReturnsPayloadVectorAliasAndID` (`docengine_test.go:382`), `TestMetadataAndReadsNeverConsultTextFence` (`:870`), `getchunk_missing_test.go:40` and `:64`, `TestDocEngineQdrantLive` (`docengine_integration_test.go:23`). v2 calls it unchanged. The `"c1"` test fetches by the external id.
- `CheckResult` (`internal/forkquery/route/frame.go:50`). Callers: `worker/pool.go:285` inside `Call` (`:274`), the install at `internal/server/api/fork_retrieval.go:126`, and `TestRerankFallbackGoldenFrame` (`internal/forkquery/route/rerank_fallback_test.go:34`). `decodeResult` (`frame.go:55`) is `WorkerResult` only.
- `Worker.handle` (`vision_sidecar/canonical_query.py:657`). One caller: `main` at `:794`. A `BoundaryError` that escapes `handle` becomes a `fatal` frame and the process exits (`:797-804`). Unknown `type` is raised before the `try` that turns a `BoundaryError` into a boundary answer (`:662-675`).
- `updateForkDatasetPass` (`internal/service/dataset/fork_routes.go:432`). Three call sites: `UpdateForkDataset` at `:418`, `updateForkDatasetVision` at `fork_vision_settings.go:262` (no lock held) and `:275` (held, after the store steps). A verdict argument has to reach all three.
- `UpdateForkDataset` (`fork_routes.go:406`). Production caller: `DatasetsHandler.UpdateDataset` (`internal/handler/dataset.go:447`) through `forkDatasetRoutes` (`dataset.go:52`). The rest are tests.
- `CheckEmbedding` (`handler/dataset.go:930`). `router.go:365` `POST /:dataset_id/embedding/check`, registered from `Setup` (`router.go:149`).

## Claims

**(a)** Holds with the amended projection. The fork's filter-only search scrolls once and slices (`vision_sidecar/vendor/rag/utils/qdrant_conn.py:1636-1666`). `available_int: 1` is `must_not` range `lt 1` (`:611-615`), and a missing flag counts as available (`_match_field_condition`, `:484-493`). An empty `OrderByExpr` is left in scroll order (`_sort_hits`, `:544-545`). `get_total` is the length of that list (`:1663`, `:1925-1927`). `get_doc_ids` is `hit["_id"]` (`:1933-1934`), and `_id` is the payload `id` when present (`:200-204`). With no writes, one scroll plus `ids[off]` is the same sequence as the fork's 1+n searches. `ScrollPoints` asks Qdrant for `id`, `kb_id`, and `doc_id`, then deletes any key absent from `PayloadFields` (`internal/engine/qdrant/storage.go:96-131`). Passing `id` and `doc_id` leaves the payload id for `externalPointID` (`docengine.go:451-456`). `Search` still refuses a filter without `doc_id`.

**(b)** Holds for the sample dict. `get` (`qdrant_conn.py:1300-1331`) puts the dense vector on `q_<size>_vec` (`sparse_vector.py:176-177`) and then sets `id`. It also sets `_score` (`:358-362`). `GetChunk` (`docengine.go:525-528`) adds the same alias and `id`, and does not add `_score`. The sample dict never copies `_score`. The alias is applied at read time; this client does not store another `_vec` payload key, so `_guess_vec_field` has one choice. `db_type()` returns `"qdrant"` (`:1059-1060`), so the GaussDB branch does not run. `get` does not filter on `dataset_ids`. After a kb-scoped scroll, `GetChunk`'s kb check (`:521-522`) matches the point the fork would return.

**(c)** The fork order is `dataset_api_service.py:1927-1951`: empty dataset id, `accessible`, `get_by_id`, falsy `embd_id`, availability, `resolve_model_config(kb.tenant_id, …)` with `LookupError` uncaught, `LLMBundle`, `int(check_num)` default 5, then the sampler. The sampler returns `[]` before `random.sample` when `total <= 0`, then `n = min(n, total)` and `sorted(random.sample(range(min(total, 1000)), n))` (`:1874-1878`). The route (`dataset_api.py:1459-1470`) matches the amended §4: falsy bodies and falsy `embd_id` are `` `embd_id` is required. ``, a truthy non-object raises `AttributeError` into 102 `"Internal server error"`, `True` is code 0, `"not_effective"` uses `result["code"]` (`RetCode.NOT_EFFECTIVE` is 10), and any other return is 102 with the message. `verify_embedding_availability` catches a non-string and returns `(False, "Internal server error")` (`api_utils.py:697-699`), so R3's client text matches the fork. §3 puts lab admission before `pyInt`. The empty-id string `Lack of "Dataset ID"` is absent from §3; the Go handler already answers `"dataset_id is required"` (`dataset.go:938-940`) before a profile branch.

**(d)** Holds for the lab's rows. The fork is `req["embd_id"] != kb.embd_id and str(req.get("tenant_embd_id")) != str(getattr(kb, "tenant_embd_id", None))` and `if model_changed and kb.chunk_num` (`dataset_api_service.py:816-822`). A returned non-true pair is wrapped; a raise is not, because `thread_pool_exec` (`misc_utils.py:245-260`) propagates and the update route's `except Exception` answers 102 `"Internal server error"` (`dataset_api.py:320-325`). `OperationalError` is `"Database operation failed"` (`:320-322`). Go stores `TenantEmbdID *string` and `ChunkNum int64` (`internal/entity/dataset.go:149`, `:154`). `pyStr(nil) == "None"` matches `str(None)`. `ChunkNum > 0` matches truthiness for this counter. `route.EmbeddingModelID` (`internal/forkquery/route/embedding.go:55-86`) is get-by-id else `resolve_model_id`, and its `LookupError` becomes `"Internal server error"` (`:92-96`). The pass calls it with the requester (`fork_routes.go:567`), which is the update's `tenant_id`. The check resolves the owner. That split is the fork's. The TEI `return None` is still absent (`embedding.go:51-54`).

**(e)** Holds. The copied region (`dataset_api_service.py:1954-2018`) uses the sample dict, `emb_mdl.encode`, `numpy`, `re` via `_clean`, `logging`, and `RetCode`. `LLMBundle.encode` (`llm_service.py:168-220`) does not call `increase_usage`, `current()`, `settings.docStoreConn`, or `resolve_model_config`. The constructor calls `model_instance` (`tenant_llm_service.py:273-292`), which reads the config dict; query mode unwraps its DB decorator and stubs Langfuse (`canonical_index.py:524-528`, installed at `canonical_query.py:519`). `JinaMultiVecEmbed.encode` is an HTTP POST (`embedding_model.py:664-684`). With no binding, `current()` raises `SideEffectDenied("query_unbound")` (`canonical_query.py:386-389`). `settings.docStoreConn` stays `Closed()` (`:569`). `resolve_model_config` stays in `DENIED_LOOKUPS` (`:50-51`).

**(f)** Holds with the amendment. `Worker.encode` (`canonical_query.py:702-714`) always writes `rerank_fallback`, including `[]` on the failure path. A strict check struct that requires that field, requires it empty, and disallows unknown fields rejects a missing or non-empty fallback and a frame that also has `ranks`. `decodeResult` stays `WorkerResult` (`frame.go:55-65`). An `ok: false` frame that has neither `ranks` nor `check` already matches `WorkerResult` (`ranks` and `rerank_fallback` are `omitempty`). Accepting either struct does not let a check success through the retrieval struct, because `check` is an unknown field there. `TestRerankFallbackGoldenFrame` must keep passing through the retrieval struct.

**(g)** Holds with the amendment. `ReadTimeout` is 60s and `WriteTimeout` is 180s (`internal/server/api/server.go:421`, `:432`). The query budget defaults to 600s (`fork_sidecar_config.go:102`). Retrieval sets the read deadline to `now+BodyTimeout` (600s) and the write deadline to `now+BodyTimeout+WriteMargin`, then tightens the write deadline to the request deadline plus `WriteMargin` (`route/handler.go:15-17`, `:35-37`, `:60-61`). It does not tighten the read deadline. §3 cites those lines. Gin 1.12's `responseWriter.Unwrap` returns the underlying writer (`response_writer.go:57`). Nothing in `router.go` replaces `c.Writer`, so `http.NewResponseController` on `CheckEmbedding` and `UpdateDataset` reaches the connection.

## Findings

| # | Severity | File:line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | fset4_design_v2.md:71, N1; fork `dataset_api_service.py:1874-1878` | §1.3 clamps with `n = min(n, total)` before `random.sample`. N1 says raw `9007199254740993` goes to S2. That integer becomes `total`. It is 102 only when `total > 1000`. When `0 < total <= 1000` the sampler takes the whole window. When `total <= 0` it returns `[]` and the verdict is "No embedded chunks…". | Make the N1 arrow conditional, the way `-2` is `S2/S3`. Pin `total <= 1000` as a full window. | VERIFIED |
| 2 | Low | fset4_design_v2.md:157-159, R1; `dataset_api.py:1459-1460` | §4 lists `{}` as a falsy `embd_id`. `not {}` is true, so `{"embd_id": {}}` is `` `embd_id` is required. `` R1 lists `[]` and omits `{}`. | Add `{"embd_id": {}}` to R1. | VERIFIED |
| 3 | Low | fset4_design_v2.md:64-65, :73; `docengine.go:518`; `connector.go:504-514` | The new fallback "payload `id`, else the storage id" is then passed to `GetChunk`. `sameExternalID` is false when the payload id is missing, so `GetChunk` returns `ErrScope`. Points this client writes carry a payload id, which is the path E9 pins. | Say a missing payload id is `ErrScope` (102 on the check), or do not describe that fallback as a successful fetch. | VERIFIED |
| 4 | Low | fset4_design_v2.md:91-93, P3; fork `:1906-1919` | The worker validator says "JSON types" and names null only for `vector_field`. The fork's `.get()` leaves `doc_id`, `doc_name`, `page_num_int`, `position_int`, and `top_int` as JSON null. A validator that requires strings there answers `boundary` and the client gets the named lab refusal. P3 does not pin a null field. | Allow null on those five keys and pin one such sample. | VERIFIED |
| 5 | Low | fset4_design_v2.md:114-117; `worker/frame.go:13` | The 16 MiB refusal itself is specified (R8). "Reachable only with a large `check_num`" counts a 2048-dim vector at about 20 bytes per float (about 400 samples) and leaves out `content_with_weight`, which is in every sample dict. | Say any encoded frame over 16 MiB, including a few large texts at small `n`. | VERIFIED |

## Round-1 amendments

| r1 | Result |
|---|---|
| 1 Projection `id` + external id, E9 `"c1"` | Fixed. `ScrollPoints` keeps a requested `id`. Finding 3 is the leftover fallback. |
| 2 Falsy body versus truthy non-object | Fixed in §4 and R1/R2. Finding 2 is the missing `{}` cell. |
| 3 `total <= 0` before `n`; `false`, `0`, raw big integer | §1.3, S2, and S3 match the fork. N1's big-integer arrow does not (finding 1). |
| 4 PUT returned versus raised; `chunk_num` | Fixed, and it matches the fork better than r1's "propagate unchanged": a returned non-true pair is wrapped (`:819-822`), a raise is 102 `"Internal server error"` (`dataset_api.py:323-325`), lab refusals stay unwrapped by design. `chunkNum` comes from the locked row. G10–G12 cover it. |
| 5 Read deadline as well as write | Fixed. Matches `handler.go:35-61`, including the later write tighten and the read deadline left at `BodyTimeout`. |
| 6 16 MiB named lab refusal, no pool call | Fixed (R8). Finding 5 is the "only a large `check_num`" sentence. |
| 7 `rerank_fallback` on the check answer | Fixed. `Worker.encode` always adds it. P5 matches. `decodeResult` stays ranks-only. |
| 8 TEI `return None` | Still absent from `EmbeddingModelID`. Recording it is right. Acceptance stays on jina. |
| 9 No binding | The text now matches `Binding` / `current()`. `encode` does not need one. |

## Original F1–F16

Still answered. F1's protocol half is closed by the check struct plus `rerank_fallback`. F4's full-payload scroll is gone, and both deadlines are now specified. F6's PUT half is the returned-versus-raised split. F9's body classes match the route. F10's `pyInt` rules match `int()`, and S2 is now conditional in §1.3. F2, F3 (jina), F5, F7, F8, F11, F12, F13, F14's listed cells, F15, and F16 are unchanged and still match the code.

## Shape table

Present and accurate: E1–E9 (including `"c1"`), S1–S3, N2, R1 for the listed falsy bodies, R2–R8, P1–P5, G1–G12, D1, W1. Gaps: N1's unconditional `→ S2` for `9007199254740993`; R1 missing `embd_id: {}`; no check-route cell for a non-404 scroll error (PUT prose in §5.3 says 102 `"Internal server error"`); P3 does not include a null sample field.

## Remaining risk

| Risk | Kind |
|---|---|
| N1's arrow, if implemented as the HTTP outcome, 500s a large `check_num` on a dataset of at most 1000 chunks. §1.3 samples that window. | Regression (this amendment) |
| `{"embd_id": {}}` left out of R1. §4 already has the right answer. | Regression (this amendment) |
| Storage-id fallback versus `GetChunk`'s `ErrScope` when payload `id` is absent. Lab points written by this client have a payload id. | Regression (wording). The behavior for real points is the F1 fix. |
| Sample-field nulls rejected by a strict validator become a lab boundary refusal. | Pre-existing |
| `content_with_weight` can cross 16 MiB without a large `check_num`. The named refusal still applies. | Pre-existing hole in the new sentence; the refusal is specified |
| Lab admission runs before `pyInt`. An invalid `check_num` and a disallowed endpoint answer the lab refusal. The fork raises from `int()` first. | Pre-existing |
| `JinaMultiVecEmbed` ignores `base_url` and posts to `https://api.jina.ai/v1/embeddings` (`embedding_model.py:648-649`). Acceptance has to use the same factory retrieval already uses. Factory `"Jina"` will not hit the allow-listed runtime. | Pre-existing, shared with retrieval |
| `pyInt` of a JSON float that does not fit in a Go integer is unspecified. Python `int(1e20)` then `min(n, total)` succeeds. | Pre-existing |
| Empty `dataset_id` answers `"dataset_id is required"` in the current handler. The fork service string is `Lack of "Dataset ID"`. The route param makes this unreachable in practice. | Pre-existing |
| `scrollChunks` fails the whole check on a duplicate storage id. The fork keeps the point. | Pre-existing, because the design reuses that loop |
| `EmbeddingModelID` has no TEI `return None`. A builtin TEI ref is 102 where the fork stores `None`. | Pre-existing, recorded (r1 finding 8) |
