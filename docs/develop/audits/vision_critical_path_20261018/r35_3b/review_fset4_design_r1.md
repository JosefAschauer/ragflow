# Review: fset4_design.md (r1)

Reviewer: codex gpt-6-astra (profile: default), findings checked against the code and extended in-model
(F1 is Codex's and in-model; F3, F4, F5's key scope, F6, F8, F10, F11, F12, F13, F14, F15, F16 are from the
in-model pass; F7, F9 and F5's api_key part are Codex's). Codex left the tree unchanged: `git status` matched the
start state (an unrelated `review_fset4a_design_r1.md` from another session appeared) and the `.pyc` count under
vision_sidecar/ was 22 before and after. The fork checkout is at `6d9a2cb72`; `git diff 5f8f78522 HEAD` is empty for
dataset_api_service.py, dataset_api.py, api_utils.py and qdrant_conn.py, so the brief's line numbers hold.

## Impact checked

- `UpdateForkDataset` (codegraph callers): `handler/dataset.go:426` (`UpdateDataset`, via the `forkDatasetRoutes`
  interface `:52`), test fake `fork_settings_test.go:41`.
- `updateForkDatasetPass` (codegraph callers + read): three call sites: `fork_routes.go:379` (first pass),
  `fork_vision_settings.go:262` (again under the tenant index lock), `:275` (with `held`, after the store steps
  `:268-273`). A verdict parameter must reach all three.
- `updateForkDatasetVision`: one caller, `UpdateForkDataset` (`fork_routes.go:381`).
- `CheckEmbedding` handler `handler/dataset.go:930`: method value at `router.go:363`
  (`datasets.POST("/:dataset_id/embedding/check", r.datasetsHandler.CheckEmbedding)`), `router.go:149` (Setup);
  service `service/dataset/embedding.go:40`: one caller, `handler/dataset.go:960`.
- `Registry.Register` (`registry.go:149`): `route/route.go:618` (retrieval), `service/chat_fork.go:180` (answer
  mode), `forkanswer/laberror.go:167` and `route/frame.go:70` (interface wrappers), tests `gateway_test.go:211`. A new
  `Delegation` field reaches both production writers; both must leave it false.
- Gateway shape checks: `checkScroll` (`shapes.go:790`) ← `serveScroll` (`gateway.go:427`) ← `serveQdrant`;
  `checkRetrieve` (`shapes.go:903`) ← `serveQdrant` (`gateway.go:144`, `POST /points`, every delegation kind, answer
  checked by `checkPoints`). `readEnvelope` and `checkMustNot` are shared by every shape.
- Query pool answer validation: `fork_retrieval.go:126` installs `route.CheckResult` (`route/frame.go:50`,
  `DisallowUnknownFields` on `WorkerResult` `:159-168`) as the pool's `CheckAnswer`; `pool.go:274-277` kills the worker on
  rejection. Worker dispatch: `canonical_query.py` `Worker.handle` raises `BoundaryError("frame_type")` for any frame
  type but `retrieve` (the worker exits).
- Fork (read-only): `update_dataset` `dataset_api_service.py:684-863` (guard `:801-822`), `check_embedding`
  `:1797-2019`, routes `dataset_api.py:313-325` and `:1454-1470`, `resolve_model_config` / `resolve_model_id`
  `tenant_model_service.py:518`, `:681`. Vendored `qdrant_conn.py`: `_build_filter :578`, `_iter_scroll_points :807`,
  `index_exist :1284`, `get :1300`, `search :1471-1680`, `_match_field_condition :478`.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | fset4_design.md:31-39; canonical_query.py `Worker.handle`; route/frame.go:50-65,159-168; fork_retrieval.go:126; pool.go:274-277 | The new frame and result are incompatible with both ends of the existing query protocol: the worker answers a frame whose type is not `retrieve` with `BoundaryError("frame_type")` and exits, and the pool's `CheckAnswer` (`route.CheckResult`, `DisallowUnknownFields`) rejects a result carrying `status`/`data`/`message` and kills the worker. As written, every check ends in `ErrProtocol` and a worker restart. | Specify the worker dispatch by frame type, an operation-aware result decoder (a second result struct, or a check keyed on the request type) for `CheckAnswer`, the QUERY.md frames, and how Go maps `ok:false` with `error` (fork: 102 "Internal server error", both routes), `refused`/`boundary` (lab refusals, named). | VERIFIED |
| 2 | High | fset4_design.md:36-37; canonical_query.py `configure` | "`settings.docStoreConn` is the worker's gateway connection (as retrieval)" is false: query mode sets `settings.docStoreConn = Closed()` ("anything that does is outside the boundary"); retrieval reads the gateway through `settings.retriever = Dealer(conn)`. The copied line `sample_random_chunks_with_vectors(settings.docStoreConn, …)` would raise `SideEffectDenied` on the first search; making `docStoreConn` global opens it to every retrieval-core read. | Pass the worker's `conn` as the helper's existing `docStoreConn` argument, keep `Closed()`, and record that one-line deviation in the reviewed copy's provenance. | VERIFIED |
| 3 | High | fset4_design.md:55-57; fork dataset_api_service.py:807-811; tenant_model_service.py:681-706; forkquery/route/models.go:451 | The design resolves `tenant_embd_id` with "the F-SET-4a resolver" (`resolveModelConfig`, a port of `resolve_model_config`), but the fork's fallback is `resolve_model_id`: no by-id step, no `get_model_config_by_type_and_name` fallback, `LookupError("Provider name is required …")` for a bare name, `None` for TEI. Go has no port of it (models.go has none). Both halves of `model_changed` are ANDed, so a different id flips the guard. The fork's raise escapes `update_dataset` to the route's `except Exception` → 102 **"Internal server error"**, not the LookupError text; G6 says only "102, not NULL". | Name a `resolve_model_id` port (provider instance → tenant_model row id, the fork's texts), state that its LookupError answers 102 "Internal server error", and pin G6 with that text. | VERIFIED |
| 4 | High | fset4_design.md:49-61; internal/server/api/server.go:416-427; route/handler.go:35-61; web/src/utils/request.ts:98 | Neither the check route nor the PUT has a stated deadline, and the ceiling is the API server's `WriteTimeout: 180s` (whole request), not the query pool's 600 s: only the fork retrieval route lifts it (`SetWriteDeadline`). Go's WriteTimeout does not cancel the request context, so after 180 s the client gets a closed connection with no response (the failure server.go:417-426 describes) while the worker keeps scrolling up to 600 s. Each check is 1 + n **full** scrolls of the dataset with full payloads (`search` with no expressions = `_scroll_points` over every point, then a slice); TCM is about 980 pages at the default n = 5 (estimate, unmeasured), and the public route's `check_num` is unbounded (n up to 1000 → 1001 full scrolls). | Name the call's deadline, lift or bound the write deadline on both routes as route/handler.go does, give the frontend's 300 s, and measure one TCM check (pages, seconds, worker RSS against the 3 GiB `MaxRSSBytes`: `_scroll_points` materialises the whole dataset per call) before acceptance. | VERIFIED (ceilings); SUSPECTED (TCM duration and RSS, not measured) |
| 5 | Medium | fset4_design.md:32,37; canonical_query.py `read_request` / `_model_config`, `Worker.retrieve`; tenant_llm_service.py:277 | `LLMBundle(kb.tenant_id, model)` with the credential-free frame config raises `KeyError: 'api_key'` in `model_instance` (Codex reproduced it); retrieval adds `api_key=self.keys["model"], model_type="embedding"`. Deeper: the worker holds **one** embedding/vision key and admits only allow-listed endpoints, while the fork encodes with the candidate's own provider instance and key. A candidate on another endpoint is a `model_endpoint` BoundaryError; one on the same endpoint with a different key gets the wrong key and answers "Embedding failure. …", a fork-shaped refusal the fork would not give. | Inject the key as retrieval does; state that only candidates on allow-listed endpoints sharing the mounted key are checkable, and that any other candidate is a named lab refusal decided in Go before the frame. Pick the acceptance's "other dimension" model accordingly. | VERIFIED |
| 6 | Medium | fset4_design.md:31-34; fork dataset_api_service.py:1943-1948 | The frame carries the owner-tenant resolved config, but the design has no path for its failure: the fork's `resolve_model_config(kb.tenant_id, …)` runs after the requester-tenant availability check, and when the owner does not have the requester's model it raises LookupError → 102 "Internal server error" on the check route and the PUT (thread_pool_exec re-raises). | Add that branch (Go answers 102 "Internal server error" without a frame) and a shape cell. | VERIFIED |
| 7 | Medium | fset4_design.md:35-37; fork dataset_api_service.py:1807-1814 | The copy boundary ("nested helpers … and its body from `n = …`") excludes the function-local imports the helpers and body use: `random`, `numpy as np`, `OrderByExpr`, `rag.nlp.search` (`search.index_name`), `RetCode`, `LLMBundle`. `canonical_query.py` has `logging`/`re` at module level but none of the others as module bindings (`search` lives in `self.modules`). | Name the copy's namespace (which module objects are bound and from where) and pin it with the digest. | VERIFIED |
| 8 | Medium | fset4_design.md:31 ("kb row as in retrieve"); canonical_query.py `read_kbs` | Reusing the retrieve kb-row validator refuses datasets the fork checks: `read_kbs` raises `tag_kb_ids` for any dataset whose parser_config has truthy `tag_kb_ids` (a retrieval-only restriction: rank_feature), and needs the full `KB_FIELDS` set. | Give the check frame its own row validator (id, tenant_id, status, embd_id at most) or state the tag-KB refusal as a recorded lab gap. | VERIFIED |
| 9 | Medium | fset4_design.md:33,52-53; fork dataset_api.py:1457-1459; handler/dataset.go:949-957 | The pre-step order is incomplete: the fork route answers "`embd_id` is required." for an empty/falsy body **before** any access check, and an unparsable JSON body is 102 "Internal server error" (the route's `except`). The Go handler today answers `ShouldBindJSON`'s own error text (an empty body gives "EOF"; a non-string `embd_id` gives a Go unmarshal message where the fork proceeds with the value). | List the route's steps separately from the service's (`accessible` → "no authorization", `get_by_id`, required, availability, owner resolution) and add cells for the empty body, invalid JSON and a non-string `embd_id`. | VERIFIED |
| 10 | Medium | fset4_design.md:33 (`"check_num": <int>`); fork dataset_api_service.py:1877-1878,1950 | `check_num` is the raw request value through `int(...)`: `"3"` → 3, `2.7` → 2, `true` → 1, `"x"` / `"2.5"` → ValueError, n < 0 → `random.sample` ValueError, n > 1000 with total > 1000 → ValueError (each 102 "Internal server error"); 0 → "No embedded chunks …". A Go-side `<int>` cannot reproduce these and the shape table has no cell. | Send the raw JSON value to the worker and let the copied `int(...)` run inside it (an exception is the error frame → 102 "Internal server error"), or port `int()` exactly; add the cells. Note the cost (F4) of large n. | VERIFIED |
| 11 | Medium | fset4_design.md:43-45; shapes.go:790-830,903-925; gateway.go:205-230 | Least privilege is stated in one direction only. (a) An `EmbeddingSample` delegation still admits every existing text shape on that dataset (hybrid/dense queries, S16, S21, S29/S30) through the kb-scoped checks; the sampler sends only `exists`, the new scroll and S17. (b) The new leaf (`kb_id` match-any + `available_int`, no `emptyRequired`) is laxer than every text scroll leaf and today falls to the `default:` branch (`documentScrollLeaf`, refused: needs `doc_id`); its gate must sit before `default:`. (c) S17 is admitted for every delegation already (answer kb-checked), so "admits S17" is no gate. | Make the check delegation exclusive: it admits only `GET /exists`, the new scroll and S17, and every other shape is refused under it (cell W3); keep W1/W2. | VERIFIED |
| 12 | Medium | fset4_design.md:49-51; worker/pool.go:302-345; config defaultForkQueryQueue = 4 | A multi-minute check holds one query worker (one request per worker) and the UI calls the check route on every select change, so checks queue behind or ahead of retrievals and answer-mode reads that share the pool; past the queue (4) callers get `ErrBusy`. The lab's query worker count was not found in the checked-in config. | State which pool the check uses, its admission (a separate pool or a concurrency cap for checks), and the `ErrBusy` answer. | SUSPECTED (worker count not found) |
| 13 | Low | fset4_design.md shape table G4; vision_sidecar/testdata/fork_settings_golden.json; harness/gen_fork_settings_golden.py | "settings golden for the text" does not exist: the golden's only `emb@F` is a dataset-row fixture, and the generator has no embedding-guard case. The fork's order (vision guards → name → availability → guard → pagerank) is pinned nowhere. | Add a generator case for the guard block (refusal text with a dict reason and a string reason, the guard before the pagerank refusal) and regenerate. | VERIFIED |
| 14 | Low | fset4_design.md shape table E1-E6 | The table merges cases and leaves cells out: E4 conflates the dimension assert with an encoder exception (both caught, but the messages differ); missing are "no authorization", an availability refusal, owner resolution failure (F6), samples that exist but are all `no_text` / `no_stored_vector` (same 102 text as E3, different `results`), a gateway refusal mid-check, and vision + embedding change together where the vision path is refused after a passing check. The "retrieval generator's fake Qdrant" must serve `collection_exists`, the must_not range filter and offset continuation for E5/E6; not read. | Split E4, add the cells, and confirm the fake Qdrant's coverage or extend it. | SUSPECTED (fake Qdrant not read) |
| 15 | Low | fset4_design.md:58-64 | The verdict carried into the re-run is not keyed. A re-run that recomputes `model_changed` on fresh rows could apply a verdict computed for another `embd_id` / `chunk_num` state, and step 7 reads as if Go recomputes the verdict that the copied body already returns. | Key the verdict on (embd_id, resolved tenant_embd_id) and refuse a mismatch; let the worker's `status` be the only verdict (Go does no arithmetic). | VERIFIED (design text) |
| 16 | Low | llm_service.py:196 (`encode` → `num_tokens_from_string`); token_utils.py:27-61; README.md:82-87 | Retrieval calls `encode_queries`, which does not tokenize, so query mode has never loaded the cl100k table; `encode` does, through `TIKTOKEN_CACHE_DIR` = the asset root. Index mode loads it the same way, so it likely works, but an unprovisioned cache in the query worker's process would answer every check "Embedding failure. …". | Have one acceptance (or a worker unit test in the lab image) encode through the copied path before relying on the goldens. | SUSPECTED |

## Verified clean

- The new scroll exactly as the sampler sends it: `search(condition={"kb_id", "available_int": 1}, knowledgebase_ids=[kb])`
  → `_build_filter` turns `kb_id` into match-any `[kb]` and `available_int: 1` into `must_not range lt 1`; scroll body
  `limit 256`, `with_payload: true`, `with_vector: false` (no `_vec` in `select_fields`), `offset` continuation,
  which matches `checkScroll`'s envelope and the scroll-chain bookkeeping (the 1 + n scrolls share one chain key and
  restart a run each). `index_exist` sends `GET /collections/<c>/exists`, an admitted route for a derived text
  collection; a missing collection gives an empty response → `total 0` → "No embedded chunks …" (E5 holds).
- S17: `get` sends one id, `with_payload: true`, `with_vector: ["dense"]`, exactly `checkRetrieve`; the answer is
  kb-checked by `checkPoints`. `get` ignores `dataset_ids`, so the kb check on the answer is the only scope.
- E6: the in-memory post-filter `_match_field_condition` treats a missing `available_int` as 1, so a missing field
  counts as available on both the store and the in-memory side.
- Determinism: with `total ≤ n` the sample is all offsets, sorted; scroll order is the store's; `match_mode` is the
  last valid sample's. `random` is the stdlib module (no audit event); unseeded sampling only for `total > n`.
- No usage accounting: the frame config has no `id` (`_model_config` refuses one) and `LLMBundle.encode` writes no
  usage anyway.
- Refusal precedence: in Go the vision guards (`planForkDatasetConfig` / `decideForkVision` inside `UpdateConfig`)
  and the name check precede the `embd_id` block, and the pagerank refusal follows it, as in the fork `:746-826`; an
  immediate pending return at the embedding block sits where the fork's `:818` is and runs before
  `updateForkDatasetVision`'s store steps. Go's lab-only refusals (owner-only permission before the block, connector links after
  it) have no fork counterpart and are not fork precedence.

## Tests touched (by the design)

New: worker unit cells for the check frame, a fork-generated check golden (E1-E6 and F14's cells), a
gen_fork_settings_golden.py guard case (F13), gateway cells W1-W3, Go unit cells G1-G6 (plus the pass/vision call
counter), the pool's result validator cells (F1). Changed: route/frame.go `CheckResult` tests, QUERY.md.

## Verdict

DO NOT SHIP (design). F1-F4 are design-level: the protocol does not carry the new operation, the store connection
is wired to a denied object, the `tenant_embd_id` resolver is the wrong fork function, and the request outlives
the API server's write ceiling. F5-F11 belong in the same revision; F12-F16 can be recorded or settled in the
acceptance plan.
