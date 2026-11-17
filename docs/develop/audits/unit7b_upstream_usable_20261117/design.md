# Unit 7b design: upstream datasets usable in fork mode (2026-11-17)

Design only, no code. Branch `lab/u7b-upstream-usable` (enumeration read at `4ce1fc869`; this revision folds the
coordinator decisions into the body). Input: `enumeration.md` in this directory. Section references (§E0 …) point
at it.

## 0. Outcome in short

- **Embedding seam.** A fork-owned runtime branch inside the HuggingFace driver's `Embed`, in its own file. It is
  selected by the Python predicate's inputs. It posts the runtime's `/embed` contract over its own SSRF-guarded
  client, which exempts only the operator's runtime-endpoint allow-list (§1.5). It sends the key only when one is
  set, maps `Query` to `mode`, and checks vector count and length. When the predicate is false, the hosted router
  path is byte-for-byte unchanged.
- **`/api/v1/retrieval`.** A kind dispatch in front of the fork route.
  - All ids existing, accessible and unprofiled: upstream `AuthMiddleware` + `SearchDatasets`.
  - Everything else: the fork route, unchanged.
- **Blocking prerequisites found.**
  - The SSRF transport refuses `model-egress` (§E0.1); the seam fixes it with the allow-list
    `fork_sidecar.embedding_runtime_endpoints` (§1.5), lab value `model-egress:18080`.
  - The paused ingestor is an operational precondition of the P1 re-run (§E4).
  - Nothing else blocks a txt/pdf naive parse by reading. The parse itself is unverified until P1.

## 1. Embedding seam

### 1.1 Choice

Recommended: **extend `HuggingFaceModel.Embed` with a fork-owned branch.**
- A new file `internal/entity/models/huggingface_runtime.go` holds the predicate, the request, the response check
  and its own HTTP client.
- `huggingface.go:123` gains one guarded call at the top of `Embed`, before `APIConfigCheck`:
  `root, use, err := jinaRuntimeRoot(...); if err != nil { return nil, err }; if use { return h.embedRuntime(root, ...) }`.
  The predicate's error ("runtime URL cannot be empty") is returned as is, never sent (pin E7).

Reasons:
- Model refs stay `…@HuggingFace`, as the fork writes them and as the 27 fork datasets and the lab rows store them
  (§E0.4). No catalog, factory class or create-form change is needed.
- One driver serves both meanings of "HuggingFace": the fork's (TEI or runtime) and upstream's (hosted router). The
  predicate picks between them exactly as `HuggingFaceEmbed.__init__` does (`embedding_model.py:1371-1380`).
- The other options cost more:
  - A separate driver needs a class switch in `factory.go:87` plus a selection rule in `resolveTenantModel` and in
    `CheckConnection` (`model_service.go:1334`), which is three places to keep in step.
  - The Builtin TEI driver ignores `base_url` and the model name and has no mode (`builtin.go`).
- All the fork-specific logic sits in a fork-owned file. The one-line hook goes into the rebase prompt
  (`docs/develop/go_lab_rebase_prompt.md`) in the same commit.

### 1.2 Predicate (same inputs as `should_use_remote_huggingface_runtime`)

`jinaRuntimeRoot(modelName string, cfg *APIConfig) (root string, use bool, err error)`:
- `name` = `modelName` cut at the first `___`, as in `embedding_model.py:1367` and
  `huggingface_retrieval_runtime.py:126`.
- `root` = `strings.TrimRight(strings.TrimSpace(*cfg.BaseURL), "/")`, using **only `APIConfig.BaseURL`**, which is
  the instance-supplied URL (§E2). The catalog default in the driver's map never counts.
- `profile` = `strings.ToLower(strings.TrimSpace(*cfg.Profile))`.
- `use` is true when `profile == "jina_v4_retrieval"`, or when `root != ""` and
  `strings.ToLower(strings.TrimSpace(name))` is in {`jinaai/jina-embeddings-v4`,
  `jinaai/jina-embeddings-v4-vllm-retrieval`} (`retrieval_runtime_profile.py:22-38`).
- `use` with `root == ""` returns the error "HuggingFace runtime URL cannot be empty when using the Jina retrieval
  profile." (`huggingface_retrieval_runtime.py:128-129`).
- **Fork-mode gate:** `use` additionally requires a new accessor, `forkmode.On()`, which is true only when the mode was
  decided "on" (`mode.Load() == on`).
  - `forkmode.Enabled()` is not used here: it answers true while the mode is unset (`forkmode.go:35-41`), which is
    right for fork-table reads but would send a process or test that never ran `initForkMode` into the runtime branch.
  - `internal/forkmode` imports only `sync/atomic` (`forkmode.go:17`), so `internal/entity/models` can import it
    without a cycle.
  - Off fork mode, and while the mode is unset, the driver is upstream's, byte for byte.

**The name is `runtime_model_name`, not `llm_name` (settled by reading).**
- Python's embedding constructor receives `runtime_model_name` (`tenant_llm_service.py:279, 284-290`, through
  `effective_runtime_model_name` :88-90: `runtime_model_name` or `llm_name`).
- `config_dict` fills it from model `extra.runtime_model_name`, else instance `extra.runtime_model_name`, else
  `llm_name` (`vendor/api/db/joint_services/tenant_model_service.py:598, 669`).
- So it is both a predicate input (the model-name test) and the payload `model`. Go carries both or neither; this
  design carries both.

Carrying `profile` and `runtime_model_name`:
- Add `Profile *string` and `RuntimeModelName *string` to `APIConfig` (`types.go:309`). Only the runtime branch
  reads them.
- `resolveTenantModel` (`model_factory.go:815-828`) fills both with Python's two different fallback rules
  (`joint_services/tenant_model_service.py:598-599, 669-670`). That means adding both fields to `modelInstanceExtra`
  and decoding them from `modelEntity.Extra`.
  - `runtime_model_name` (`or` chain): the first non-empty string of model extra, then instance extra. When neither
    has one, the field stays nil and the driver falls back to `modelName`. A missing key, `null` or `""` all fall
    through.
  - `profile` (`model_extra.get("profile", instance)`, a key-presence rule): when the model extra **has** the key, its
    value wins, even `null` or `""`, which then means "no profile". Only when the key is absent does the instance
    extra's `profile` count.
  - A value that is present but not a string makes `resolveTenantModel` return an error naming the key, and nothing
    is sent. This covers a truthy non-string `runtime_model_name` at either level and a non-string, non-null
    `profile` that wins the key-presence rule. Python raises on these too: `normalize_profile_name` calls `.strip()`
    and the client calls `.split("___")` (`retrieval_runtime_profile.py:29-30`, `huggingface_retrieval_runtime.py:124`).
    A falsy non-string for `runtime_model_name` (`0`, `false`, `[]`) falls through, as Python's `or` does.
- In the runtime branch, `name` = `RuntimeModelName` when set, else the `modelName` argument. The `___` cut follows,
  as above.
- Upstream drivers keep receiving `target.ModelName` unchanged. Python passes `runtime_model_name` to every factory,
  but adopting that for all drivers would change upstream behaviour and is not needed here.
- The other `APIConfig` writers (`CheckConnection` :1347, `taskDriverConfig` :1794, the builtin target :774) leave
  both nil. With both nil, only the base_url + `modelName` branch applies.
- Writers the new refusal ("profile without URL") reaches: only `resolveTenantModel` configs whose row sets
  `profile`. None of the lab rows sets `profile` or `runtime_model_name` (§E0.4).
- Dimension for E6-type rows: `want` (§1.3) looks up the catalog by the effective `name`. A profile row with an
  unknown name falls to rule 3 (uniform length).

Stated divergence D1: Python's `HuggingFaceEmbed` defaults `base_url` to `http://127.0.0.1:8080`, so in Python any
jina-v4 HuggingFace row without `api_base` goes to a local runtime. Go keeps the hosted router for an empty
instance URL, because the app containers have no runtime on loopback. The brief requires the hosted router to stay
unchanged when the predicate is false.

### 1.3 Request and response

- **URL and method.** `POST root + "/embed"`, `Content-Type: application/json`. Timeout 120 s, Python's
  `DEFAULT_TIMEOUT_SECONDS` (:35).
- **Body.**
  - `{"model": name, "inputs": texts, "mode": m, "task": "retrieval"}`;
  - `name` in the payload is the effective name cut at the first `___` and otherwise **raw**, with no trim and no case
    folding, as `HuggingFaceRetrievalRuntimeClient.__init__` sends it (:124). Only the predicate's set test
    normalises;
  - `inputs` is always a JSON list, as in `_embed_payload` (:145-151);
  - `m` = `"query"` when `request.Query`, else `"passage"`, matching `encode_queries` → `encode_text_query` and
    `encode` (`embedding_model.py:1382-1392`);
  - no `dimensions` field (the runtime would drop it silently, `extra="ignore"`).
- **Auth.** `Authorization: Bearer <key>` only when the key is neither `""` nor `"x"`, compared exactly as Python
  does (`key and key != "x"`, :132). No `APIConfigCheck` on this branch.
- **Client.** The runtime branch's own `runtimeClient`, whose transport is SSRF-guarded except for the operator's
  allow-list (§1.5). The hosted path keeps `GetSSRFHTTPClient()`.
  - Options weighed (coordinator decision 2 chose option 3):
    1. The scheme-safe client (`GetSchemeSafeHTTPClient`, as `vllm.go:42`, `ollama.go:43`). Rejected: `base_url` is
       tenant-editable, so any tenant could send a jina-v4 model name to any private host in fork mode, and
       `APIStatusError` would reflect the body.
    2. Strict client plus `ALLOW_ANY_HOST=1` for the lab app containers: no code, but it disables the
       private-address check for every driver and connector (`allow_private_host.go:35-42`; database and IMAP
       hosts included). Rejected as wider than option 1.
    3. **Chosen:** the strict guard plus an operator allow-list of runtime endpoints (§1.5).
- **Refusals before sending.** `request.Images` or `request.Urls` non-empty: `/embed` is text-only.
- **Empty `Texts`.** Return an empty result without a request, as the hosted Go path does. Stated divergence D4:
  Python would post and then raise on the `(1, 0)` shape (:158-163). No Go caller sends an empty batch through the
  wrapper.
- **Nil config fields.** A nil `APIConfig`, `BaseURL`, `ApiKey`, `Profile` or `RuntimeModelName` reads as `""`; for
  example, `taskDriverConfig` leaves `BaseURL` nil. With an empty root and no profile, the predicate is false.
- **Refusals on the answer.**
  - non-200 → `*APIStatusError{Status, Body}`, the shape of `doRequest`, so a 400 "Model mismatch" names itself;
  - `data` missing or not a list of lists of numbers → error;
  - `len(data) != len(texts)` → error, as in `encode_texts` :163;
  - any vector whose length differs from `want` → error, where `want` is the first of:
    1. `embeddingConfig.Dimension` when > 0 (only the provider embed API sets it, row 10);
    2. the catalog `max_dimension` through `GetModelByNameOrAlias(name)`, which is 2048 for jina-v4
       (`all_models.json:13362`);
    3. else the first vector's length (ragged answers refused).
- **Success.**
  - `EmbeddingData{Index: i, Embedding: data[i]}`;
  - `recordResponseUsage(modelUsage, "", &TokenUsage{PromptTokens, TotalTokens})` from `usage`, as `openai.go:238`
    does. The total follows `usage_tokens` (:56-62) branch for branch:
    - when `usage` is a JSON object: its `total_tokens` if non-zero, else its `prompt_tokens`, else 0. The top-level
      `prompt_eval_count` is **not** read in this branch, so `{"usage":{}, "prompt_eval_count":7}` gives 0;
    - otherwise (absent or not an object): the top-level `prompt_eval_count`, else 0.

Dataset dimension: the driver does not know the dataset, because no caller passes a dimension (§E0.3). The
dataset-level check already exists below the driver:
- `ChunkStore` refuses a write at another size into a non-empty collection (`ErrStoreSize`, `chunkstore.go:143-144`)
  and a batch of mixed sizes (:361-362);
- search requires the dense column to match the query vector (`chunkstore_search.go:110`).

The driver check above guarantees that what reaches those layers is the model's declared 2048. The fork's
collections are 2048-d.

**Deviation from the brief, which the caller must accept:** the brief asks to check the returned length against
the *dataset's* dimension. This design checks the *model's* declared dimension in the driver and relies on the
store for the dataset.
- `chunkstore_search.go:110` compares the dense column name with the query vector's own length, not with the
  collection's size. A wrong-size query is therefore caught by Qdrant's own vector-size error, not by a named check
  (by reading; not exercised).
- On a dataset's first insert there is no dataset dimension yet: the collection takes the first vectors' size
  (`chunkstore.go:133-150`).
- A per-dataset check would need the dataset id threaded into the driver, or a size lookup in each of the nine
  dataset-scoped callers (§E1 rows 1-9). That is more surface than this unit's goal needs.

Stated divergence D2: Python also accepts `embeddings`/`embedding` keys and a 1-D answer (:156-162). Go accepts
`data` only: the measured runtime answers `data` (§E0.2), and the golden pins that one shape.

### 1.4 What stays unchanged (by construction, pinned in §4)

- When the predicate is false, `Embed` runs today's code: key check, `<base>/hf-inference/models/<model>`,
  `{inputs}`, `data[].embedding`.
- `ChatWithMessages`, `ChatStreamlyWithSender`, `ListModels` and `CheckConnection` are untouched.
  - Consequence (pre-existing, not in scope): `CheckConnection` on a runtime instance still fails, because it lists
    `GET <base>/models` with a key.

### 1.5 Runtime endpoint allow-list (coordinator decision 2)

- **Key.** `fork_sidecar.embedding_runtime_endpoints`: a list of `host:port` strings. The lab value is
  `["model-egress:18080"]`, set in `/home/jo/rf/config_go/service_conf.go-lab.yaml`. That file is a single-file bind
  mount, so the app containers must be recreated after the edit, not restarted. An absent key or `[]` exempts nothing.
- **Why `host:port` and not `host`.**
  - The tenant controls the port and path prefix of `base_url`, and error bodies are reflected (`APIStatusError`).
  - `model-egress` listens only on `:18080` today, where `jina-egress` forwards to `jina-hf-runtime:8080`
    (`docker/compose.go-egress.yml:59-86`).
  - A host-only entry would also exempt any port added to that alias later. An exact pair binds the exemption to one
    endpoint.
- **Parse.** `parseForkSidecarConfig` (`internal/server/config/fork_sidecar_config.go:361`) fills
  `ForkSidecarConfig.EmbeddingRuntimeEndpoints []string`. Each entry is canonicalised:
  - `TrimSpace`, then `net.SplitHostPort`;
  - the host is lowercased with one trailing `.` removed;
  - a host with an IPv6 zone (`%`) is refused, because zone names are case-sensitive and lowercasing would merge
    them. The URL key in the transport refuses a zoned host the same way, by sending it to the strict check;
  - the port must be decimal in 1-65535 and is re-rendered with `strconv.Itoa`, so `018080` becomes `18080`;
  - the result is `net.JoinHostPort(host, port)`.
  - The value is type-checked from `sub.Get`, not read with `GetStringSlice`, because that would turn a scalar into a
    one-entry list.
  An entry without a port, with an empty host, with a zone or with a bad port fails config parsing with an error
  naming the key
  and the entry. A non-list value fails the same way. The process then does not start.
- **Install.** `initForkMode()` (`cmd/fork_mode.go:14`) gains
  `models.SetRuntimeEndpoints(server.GetConfig().GetForkSidecarConfig().EmbeddingRuntimeEndpoints)`.
  - It runs once in every server mode, before `dao.InitDB` (`cmd/ragflow_server.go:670`), so api, admin and ingestor
    all carry the list.
  - `internal/server/config` imports `internal/common`, so the driver package does not read config. The list is
    injected at start.
- **Storage.** A package-level `atomic.Pointer[map[string]struct{}]` in `huggingface_runtime.go`.
  - Unset (nil) means empty, which means no exemption. This deliberately fails closed, the opposite of
    `forkmode.Enabled()`'s unset default.
  - `SetRuntimeEndpoints` returns a restore func for tests. It is not parallel-safe, like `forkmode.Set`.
- **Transport.** `runtimeClient` is an `http.Client` built once with `Timeout` 120 s and `CheckRedirect` (below). Its
  transport is `NewProviderLoggingTransport(&runtimeEndpointTransport{base})`, where `base` is a clone of
  `http.DefaultTransport` with the SSRF client's timeouts (`http.go:100-121`).
  `runtimeEndpointTransport.RoundTrip(req)`:
  1. key = `net.JoinHostPort(lower(trimdot(req.URL.Hostname())), port)`, where `port` is `req.URL.Port()`, or else
     `80` for http and `443` for https;
  2. key in the set → `common.AssertURLSchemeSafe(req.URL.String())`;
  3. otherwise → `common.AssertURLSafe(req.URL.String())`, the same strict check the hosted path uses, which honours
     `ALLOW_ANY_HOST` as it does today;
  4. on error, return it without sending; else `base.RoundTrip(req)`.
- **Redirects.** `CheckRedirect` refuses every redirect with the error "embedding runtime redirect refused". The
  runtime never redirects, and Python's runtime client follows none in practice (`requests.post` to `/embed`). Even
  without that rule, Go's client calls `RoundTrip` per hop, so a hop to a non-listed private host would still fail
  step 3.
- **Match semantics.**
  - Matching is exact on the canonical key. There is no prefix, suffix or wildcard matching, and no matching by
    resolved address.
  - A hostname entry matches only URLs that spell that name, after case folding and removing a trailing dot. So
    `http://Model-Egress.:18080` matches `model-egress:18080`.
  - An IP-literal entry such as `172.23.0.3:18080` matches only URLs that spell that literal, and the name
    `model-egress` does not match it. IPv6 literals go through `JoinHostPort`, so they are bracketed.
  - The DNS answer for a listed name is trusted configuration, as for the fork's other model endpoints. There is no
    connection pinning on this branch. That is a stated limit: whoever controls DNS for a listed name already controls
    the lab network.
- **What stays unchanged.**
  - `AssertURLSafe`, `strictSSRFTransport`, `GetSSRFHTTPClient` and every other driver.
  - Only the runtime branch reads the list. A listed endpoint used as the hosted-path `base_url` (a non-jina model,
    predicate false) is still refused as non-public.
- **Reach of the new refusal.**
  - Today nothing passes on this branch: the key check and the SSRF refusal stop every runtime-shaped row (§E0.1), so
    no caller loses a working path.
  - The new config parse error reaches only configs that set the key. Today that is none, and after this unit it is
    the lab file.
- Stated divergence D3: Python's runtime client has no SSRF guard. Go is stricter on this branch, and the lab rows'
  `model-egress:18080` is on the list.

## 2. Cross-boundary golden

- **File.** `vision_sidecar/testdata/hf_runtime_embed_golden.json`. A new testdata file, not under `vendor/`, so
  the manifest does not change.
- **Equality.** On **decoded JSON values**, never raw bytes. Go `json.Marshal` emits compact UTF-8 with `<>&`
  escaped; `requests(json=)` emits `", "`/`": "` separators with `\uXXXX` escapes.

```json
{
  "model": "jinaai/jina-embeddings-v4",
  "dimension": 2048,
  "predicate": [
    {"profile": null, "model": "jinaai/jina-embeddings-v4", "base_url": "http://rt:18080", "use": true},
    {"profile": null, "model": " JinaAI/Jina-Embeddings-V4 ", "base_url": "http://rt:18080/", "use": true},
    {"profile": null, "model": "jinaai/jina-embeddings-v4-vllm-retrieval", "base_url": "http://rt:18080", "use": true},
    {"profile": null, "model": "BAAI/bge-m3", "base_url": "http://rt:18080", "use": false},
    {"profile": null, "model": "jinaai/jina-embeddings-v4", "base_url": "", "use": false},
    {"profile": "Jina_V4_Retrieval", "model": "BAAI/bge-m3", "base_url": "http://rt:18080", "use": true}
  ],
  "cases": [
    {"name": "passage", "query": false, "key": "",
     "texts": ["alpha", "Ünïcode <b>&"],
     "request": {"model": "jinaai/jina-embeddings-v4", "inputs": ["alpha", "Ünïcode <b>&"], "mode": "passage", "task": "retrieval"},
     "authorization": null,
     "response": {"model": "jinaai/jina-embeddings-v4", "data": ["<2048 floats>", "<2048 floats>"], "usage": {"prompt_tokens": 3, "total_tokens": 3}}},
    {"name": "query", "query": true, "key": "k1",
     "texts": ["one question"],
     "request": {"model": "jinaai/jina-embeddings-v4", "inputs": ["one question"], "mode": "query", "task": "retrieval"},
     "authorization": "Bearer k1",
     "response": {"model": "jinaai/jina-embeddings-v4", "data": ["<2048 floats>"], "usage": {"prompt_tokens": 2, "total_tokens": 2}}},
    {"name": "key_x", "query": false, "key": "x", "texts": ["t"], "authorization": null, "...": "..."},
    {"name": "raw_name", "model": " JinaAI/Jina-Embeddings-V4 ___HuggingFace", "query": false, "key": "", "texts": ["t"],
     "request": {"model": " JinaAI/Jina-Embeddings-V4 ", "inputs": ["t"], "mode": "passage", "task": "retrieval"}, "...": "..."}
  ]
}
```

- **Vector values.** Literal 2048-element lists of values exact in binary (multiples of 0.5), so float parsing
  cannot differ.
- **Python's base_url default.** The `base_url: ""` predicate cell is evaluated on
  `should_use_remote_huggingface_runtime` directly, where an empty `base_url` is false. It does not go through
  `HuggingFaceEmbed`, whose default would make it true (D1).
- **Go test.** `internal/entity/models/huggingface_runtime_test.go` (unit tier).
  - For every predicate cell it calls `jinaRuntimeRoot`.
  - For every case, an `httptest.Server` on 127.0.0.1 captures the body and `Authorization` and answers the
    fixture `response`.
  - It asserts:
    - the decoded body equals `request`;
    - the header equals `authorization` (absent when null);
    - `Embed` returns `response.data` in order;
    - the usage holds `total_tokens`.
- **Go test mechanics.**
  - The runtime branch's client refuses loopback unless it is listed. Tests put the `httptest` listener's
    `127.0.0.1:<port>` on the list with `SetRuntimeEndpoints` (restore with `t.Cleanup`). The fork-mode gate is set
    with forkmode's test setter, as the unit 7 tests do. Neither setter is parallel-safe, so these tests do not call
    `t.Parallel()`.
  - E4 (hosted path) and T2 (hosted path refused) use `common.LookupHost` (`http.go:469-470`, "Tests override it"):
    - for E4 a public test address, with the transport dialing the `httptest` listener;
    - for T2 the real loopback, with `ALLOW_ANY_HOST` unset through `t.Setenv`.
  - No HuggingFace driver test exists yet (`ls internal/entity/models | grep -i hugging`: only `huggingface.go`).
- **Python test.** `vision_sidecar/test_hf_runtime_embed_golden.py`, a `unittest.TestCase`: the lab suite runs
  `python -B -m unittest -v <module>` once per module (`vision_sidecar/README.md:166-186`). pytest `monkeypatch` is
  not available there.
  - Vendor imports go through `from lab_imports import activate; activate(resource_base="/lab-assets")`, as
    `test_canonical_probe.py:292-294` does, then `from rag.llm import huggingface_retrieval_runtime`.
  - For every predicate cell it calls `should_use_remote_huggingface_runtime(profile, model_name=, base_url=)`.
  - For every case it builds `HuggingFaceRetrievalRuntimeClient(key=, model_name=, base_url="http://rt:18080")`.
  - It replaces `huggingface_retrieval_runtime.requests.post` with `unittest.mock.patch.object` to capture `json=`
    and `headers=`, returning a mock whose `.json()` is the fixture response.
  - It asserts:
    - `json` equals `request`;
    - the header equals `authorization`;
    - `encode_texts(texts, mode=…)` (passage) or `encode_text_query` (query) returns the vectors and the token
      count.
  - The import pattern is that of `vendor/test/unit_test/rag/llm/test_vision_runtime_providers.py:1-13`. It needs
    numpy, PIL and requests, so it runs in the **lab-image unittest suite** (`vision_sidecar/README.md`
    "Lab-runtime test suite"), not in a host pytest over the directory.
  - That suite runs `/sidecar` as mounted from the **main checkout**, so the module runs only after the merge. The
    README module list and count (`README.md:189`, "The modules (40)") gain `test_hf_runtime_embed_golden` (41) in
    the same commit.
  - The Python side of the golden counts as enforced only once that module's lab-suite log is recorded in the
    merge's ledger entry.
- **Sidecar bind mount.** `vision_sidecar/` is bind-mounted live into the lab app containers: check that no
  ingestion task is RUNNING before writing the two files in the main checkout.

## 3. Kind dispatch for the fork's `/api/v1/retrieval`

### 3.1 Where

- `internal/forkquery/route/handler.go`: a new method, below.
- `internal/server/api/fork_retrieval.go`:
  - `startForkRetrieval` returns the `*route.Handler` instead of `gin.WrapH(routeHandler)` (:225-239).
  - A new `retrievalByKind(fork *route.Handler, auth, upstream gin.HandlerFunc) gin.HandlerFunc`.
- `internal/server/api/server.go:407`: `r.SetForkRetrieval(retrievalByKind(forkRoute, identify,
  authHandler.AuthMiddleware(), datasetsHandler.SearchDatasets))`, or nil when `forkRoute` is nil. Here `identify`
  wraps `userService.ResolveAccessToken`/`ResolveAPIToken`. All of them exist by then (:261, :265).
- `router.go` is unchanged. Both registrations (`:205-206` any-method, `noRoute` :783-785) already call
  `r.forkRetrieval`, so both get the dispatch.

`func (h *Handler) Upstream(w http.ResponseWriter, r *http.Request, identify func(context.Context, string) string) bool`:
true only when every step passes; false sends the request to the fork route. It never writes a response.
1. `r.Method == POST`.
2. `userID := identify(ctx, Authorization)` is not `""`. `identify` is **upstream's** identity resolution, the same calls
   `AuthMiddleware` makes (`handler/auth.go:170-178`): `userService.ResolveAccessToken`, else
   `ResolveAPIToken`. Any error means `""`, and nothing is written.
   - The fork's own `Authenticate` is not used here. It decodes only itsdangerous tokens and resolves API tokens by
     `api_token.tenant_id` (`route/auth.go:50-86`). Under it, a Go session token or a team member's API token could
     never reach upstream.
   - An unresolved caller goes to the fork route, which answers its unauthenticated envelope as today, and the
     dispatcher reads nothing. So there is still no profile oracle for anonymous callers.
   - The billing and superuser gates are not judged here; `AuthMiddleware` applies them on the upstream branch (D10).
3. Read the body under the fork's own budget, then **always restore** `r.Body`:
   - first `http.NewResponseController(w).SetReadDeadline(h.Shell.now()().Add(BodyTimeout))`, the same clock and
     deadline `ServeHTTP` sets (`handler.go:33-37`). gin's `responseWriter` implements `Unwrap`, so the controller
     reaches the connection. Without it, the pre-read would run under the server's 60 s `ReadTimeout`
     (`server.go:451`), and a slow body the fork accepts today would fail;
   - `r.ContentLength > MaxContentLength` → false without reading. The fork's `readBody` refuses it unread as today;
   - read at most `MaxContentLength+1` bytes;
   - restore on success: `io.NopCloser(bytes.NewReader(body))`, and the fork reads the same bytes;
   - restore over the limit: `io.MultiReader(bytes.NewReader(peeked), r.Body)`, and the fork's limit read sees
     `limit+1` bytes and answers `BodyTooLarge`;
   - restore on a read error: the peeked bytes followed by a reader that returns the recorded error, so the fork's
     `readBody` sees the same error whether or not the underlying error is sticky.
   - Over the limit and on a read error, the result is false. On success the body is restored and the steps continue
     with 4.
4. `decodeBody(Content-Type, body)` succeeds (`route.go:111`, the same decoder the shell uses).
5. `dataset_ids` is a non-empty list whose items are all strings.
6. For every distinct id, `h.Shell.Store.Accessible(id, userID)` is true (`store.go:86`, the check at
   `route.go:434`).
   An inaccessible or unknown id goes to the fork route, which answers "You don't own the dataset …" as today. That
   keeps the answer for "exists but not mine" the same as for "does not exist".
7. `h.Shell.Store.KnowledgebasesByIDs(distinct)` returns one row per distinct id and no row has `Profile`
   (`store.go:104-137`, a LEFT JOIN of `fork_dataset_profile`). A store error goes to the fork route.

`retrievalByKind(fork *route.Handler, identify func(ctx context.Context, authorization string) string, auth, upstream gin.HandlerFunc)`:
- `identify` is the named function `upstreamRetrievalIdentity(userService)` in `fork_retrieval.go`, and `server.go`
  only passes it. It returns `identity.User.ID`, or `""` on any error, and never writes; the resolvers are read-only
  (`user.go:514-543, 758-805`).
- `Upstream`'s third argument is therefore the `identify` func, not a resolved id. `Upstream` calls it only after
  step 1, so a non-POST request costs no token lookup.
- if `fork.Upstream(c.Writer, c.Request, identify)`: `auth(c)`; if `c.IsAborted()`, return; else `upstream(c)`;
- else `gin.WrapH(fork)(c)`. The fork request carries nothing from `identify`: the fork re-authenticates with its
  own `Authenticate`, as today.
- Stated effect: a caller whose token upstream resolves but the fork does not, with fork-profiled ids, now has its
  body pre-read before the fork answers its unauthenticated envelope. The answer is the same; the connection is held
  for the body read (bounded by `BodyTimeout`) instead of being answered unread.

Step 7's row-count check is live only for ids that differ only in case. `Accessible` already sends unknown ids to the
fork, and MySQL's collation then returns one row for two spellings. The pin (D4) therefore uses a stub `Store`
(`route.Store` is an interface, `store.go:37`) that returns fewer rows.

`AuthMiddleware` ends in `c.Next()` (`handler/auth.go:218`; it sets `user`/`user_id` at :223-224). The dispatcher
is the last (only) handler of both chains, so `Next` runs nothing further. A pin covers it.

### 3.2 Cells

| Selection | Today | After |
| --- | --- | --- |
| All upstream (`ForkNone`), accessible | refused `fork_profile` | upstream `SearchDatasets` under upstream auth and envelopes (`search_id`, metadata filter etc. as upstream) |
| All fork (`ForkAll`) | fork route | unchanged |
| Mixed (`ForkSome`) | fork route answers `fork_profile` | unchanged (the existing mixed refusal at this site) |
| Unknown or inaccessible id, unauthenticated, non-POST, bad body, bad `dataset_ids` | fork route | unchanged |

On the upstream branch, the identity and gates are upstream's own. A superuser (`auth.go:200-203`) or a caller that
fails the billing gate gets upstream's refusal, which is what upstream's own `/retrieval` answers. A token that
upstream resolves but the fork does not (for example a session token) now reaches upstream for an all-upstream
selection. Today that request gets the fork's unauthenticated envelope. Every fork-bound cell is unchanged.

## 4. Pin table

One pin per input-shape cell. "Mutant" is the code change the pin must fail on (mutation-test each pin before
merge). Tier U = unit (`bash build.sh --test ./internal/entity/models/... ./internal/forkquery/route/...
./internal/server/api/...`); Y = Python, lab-image unittest suite; L = live lab check (§5).

| # | Cell | Expected | Mutant | Tier |
| --- | --- | --- | --- | --- |
| E1 | base_url + `jinaai/jina-embeddings-v4` | runtime `/embed` | drop the model test | U+Y (golden predicate) |
| E2 | name with case/space, base_url with trailing `/` | runtime, URL `…:18080/embed` | drop `ToLower`/`TrimSpace`/`TrimRight` | U+Y |
| E3 | `…-v4-vllm-retrieval` | runtime | drop the set entry | U+Y |
| E4 | base_url + other model | hosted path: key required; with a key, POST `<base>/hf-inference/models/<m>` `{inputs}` | predicate always true | U+Y |
| E5 | empty instance base_url + jina-v4 | hosted path ("api key is required" with empty key) | read the driver map instead of `APIConfig.BaseURL` | U+Y |
| E6 | profile `jina_v4_retrieval`, other model, base_url | runtime | drop the profile branch | U+Y |
| E7 | profile set, empty base_url | error "runtime URL cannot be empty" | fall through to hosted | U |
| E8 | model `jinaai/jina-embeddings-v4___HuggingFace` | `model` sent without suffix | no `___` cut | U |
| E9a | `profile` / `runtime_model_name` only in instance extra | both carried from the instance | instance not read | U (`model_factory` test) |
| E9b | both in model extra and instance extra (different values) | model extra wins for both | swap the order | U |
| E9c | model extra `"profile": ""` (or `null`), instance `jina_v4_retrieval` | no profile (key-presence rule) | `or` chain for `profile` | U |
| E9d | model extra `"runtime_model_name": ""`, instance `X` | `X` (`or` chain) | key-presence rule for `runtime_model_name` | U |
| E10 | `RuntimeModelName` = `jinaai/jina-embeddings-v4`, row `model_name` another name, base_url set | runtime, `model` = runtime name | test or send `modelName` instead | U only (the Python predicate takes the already-resolved name; config resolution is pinned by E9) |
| E11 | fork mode off, and fork mode unset, base_url + jina-v4 | hosted path in both | gate on `forkmode.Enabled()` (unset) / drop the gate (off) | U |
| E12 | runtime name `" JinaAI/Jina-Embeddings-V4 "` | predicate true; payload `model` sent raw, unchanged | normalise the payload name | U+Y (golden case `raw_name`) |
| E13a | nil `APIConfig` | no panic; predicate false → hosted path (key error) | dereference without nil check | U |
| E13b | nil `BaseURL`, jina-v4 name, no profile | no panic; predicate false → hosted path | dereference without nil check | U |
| E13c | nil `ApiKey`, listed runtime URL, jina-v4 name | runtime request sent, no `Authorization` header | treat nil key as an error / dereference | U |
| E14 | model extra `"profile": 123`; model extra `"runtime_model_name": 5` (two cells) | error naming the key, no request | non-string silently ignored | U |
| R1 | `Query=false` | `mode: passage` (golden `passage`) | constant `query` | U+Y |
| R2 | `Query=true` | `mode: query` (golden `query`) | constant `passage` | U+Y |
| R3 | one text | `inputs` is a one-element list | send a bare string | U+Y |
| A1 | key `""` | no `Authorization`, no key error | keep `APIConfigCheck` on the branch | U+Y |
| A2 | key `"x"` | no `Authorization` | test only emptiness | U+Y |
| A3 | key `k1` | `Bearer k1` | header dropped | U+Y |
| S1 | `len(data) != len(texts)` | error | drop the count check | U |
| S2 | vectors of 1024 for jina-v4 | error naming 2048 | drop the length check | U |
| S3 | ragged vectors | error | check only the first vector | U |
| S4 | `Dimension=1024`, runtime returns 2048 | error | ignore `embeddingConfig.Dimension` | U |
| S5 | 400 `Model mismatch` body | `*APIStatusError` with status 400 and body | ignore status | U |
| S6 | `Images` non-empty; `Urls` non-empty (two cells) | refused, no request sent | drop either guard | U |
| S7 | `usage` 3/3; `usage` with only `prompt_tokens`; no `usage` and `prompt_eval_count` 7; `usage:{}` and `prompt_eval_count` 7 (four cells) | 3 / prompt / 7 / **0** | drop `recordResponseUsage` / no fallback / read `prompt_eval_count` when `usage` is an object | U+Y (golden cases for the last two) |
| S8 | `data` missing; `data` a string; `data` `[["a"]]` (three cells) | error, no vectors returned | accept any JSON | U |
| S9 | empty `Texts` | empty result, no request reaches the server | post anyway | U |
| T1 | runtime on listed `127.0.0.1:<port>` (`httptest`), `ALLOW_ANY_HOST` unset | succeeds | use `GetSSRFHTTPClient` on the branch | U |
| T2 | hosted path (non-jina model) to the same listed `127.0.0.1:<port>` | still refused as non-public | hosted path consults the list | U |
| T3 | runtime on `127.0.0.1:<port>`, list holds another endpoint | refused as non-public, no request reaches the server | exemption by host class instead of exact key | U |
| T4 | runtime on `127.0.0.1:<port>`, list unset (never set) | refused | unset treated as allow-all | U |
| T5 | listed `127.0.0.1:<p1>`, URL `127.0.0.1:<p2>` (same host, other port) | refused | match on host only | U |
| T6 | `http://LOCALHOST.:<port>` against entry `localhost:<port>` (with `LookupHost` → 127.0.0.1) | succeeds | no case fold / no trailing-dot trim | U |
| T7 | listed endpoint answers 302 to another `httptest` server | error "redirect refused"; the second server sees no request | follow redirects | U |
| T8 | key function: `https://H.` without port → `h:443`; `http://h` → `h:80`; `http://[FE80::1%eth0]:1` → no key (strict path) | as stated | default port not applied / zone accepted | U (on the unexported key function: no unit test can bind :443) |
| C1 | config: key absent / `[]` / `["Model-Egress.:18080"]` / `["model-egress"]` / `["h:0"]` / `"h:1"` (scalar) / `["h:018080"]` / `["[fe80::1%eth0]:1"]` | empty / empty / `model-egress:18080` / error / error / error / `h:18080` / error | drop canonicalisation, the port requirement, the type check or the zone refusal | U (`fork_sidecar_config_test.go`) |
| C2 | `initForkMode` installs the parsed list | `SetRuntimeEndpoints` called with the config value in every mode | install not wired | U (`cmd/fork_mode_test.go`) |
| W1 | `EmbeddingModel.Embed` over the driver, 20 texts | two driver calls (batch 16), indexes 0..19 | — (existing wrapper; one integration-of-units check) | U |
| D1 | POST, owner API token, all ids upstream and accessible | `auth` then `SearchDatasets` with the original body bytes | always fork | U |
| D1b | same with a Go session (access) token | upstream | `upstreamRetrievalIdentity` uses the fork's `Authenticate` | U (the real `upstreamRetrievalIdentity` over a real `UserService`: SQLite + miniredis for the secret; never a stub `identify`) |
| D1c | same with a team member's API token (`user_id` ≠ `tenant_id`) on a dataset the member can access | upstream, access checked for the member | resolve by `tenant_id` | U (as D1b) |
| D15 | Go session token (upstream resolves it, the fork does not), all ids fork-profiled | fork unauthenticated envelope, as today | pass the upstream user id into the fork request | U (as D1b) |
| D13 | body arrives slowly (in-limit, valid) | read deadline extended to `BodyTimeout` before the pre-read (assert the deadline set through the response controller; fork and upstream both receive the full body) | no deadline before the pre-read | U |
| D14 | read error mid-body (reader returns a non-sticky error once) | fork answers its read-error envelope (as today) | `MultiReader(peeked, r.Body)` replay | U |
| D2 | all ids fork | fork route, body bytes identical; existing Gate Q1 route tests and goldens unchanged | always upstream | U |
| D3 | mixed | fork `fork_profile` answer | upstream when any id is unprofiled | U |
| D4 | stub `Store`: all ids accessible, `KnowledgebasesByIDs` returns fewer rows than distinct ids (case-twin ids) | fork route | drop the row-count check | U (stub store) |
| D4b | an unknown id with upstream ids (real store) | fork route | — (behaviour cell: without `Accessible` the row count still catches it; D5 kills the `Accessible` mutant) | U |
| D5 | an inaccessible upstream id | fork route "You don't own …" | drop `Accessible` | U |
| D6 | no or invalid Authorization | fork unauthenticated envelope; store not read, body not read | classify before identity | U |
| D7 | GET | fork MethodNotAllowed | dispatch any method | U |
| D8a | body within the limit, fork-bound (fork ids) | fork receives the identical bytes (byte-for-byte assertion) | restore a truncated or re-encoded body | U |
| D8b | declared `Content-Length` over the limit | fork `BodyTooLarge`; dispatcher read 0 bytes | read before the `ContentLength` check | U |
| D8c | chunked body over the limit | fork `BodyTooLarge` | — (behaviour cell; the replay keeps the limit+1 bytes) | U |
| D9 | `dataset_ids` missing / `[]` / string / `[1]`; undecodable body | fork's existing answers | treat as upstream | U |
| D10 | upstream auth aborts (superuser) | `SearchDatasets` not called; upstream 403 | drop `IsAborted` | U |
| D11 | duplicate upstream id | upstream | compare raw length, not distinct | U |
| D12 | `/api/v1/retrieval/` and the `noRoute` path | both reach the dispatcher | wire only `registerAnyMethod` | U (router test with the composed handler) |
| L1 | live: upstream dataset add-chunk, `/datasets/:id/search`, `/api/v1/retrieval`, parse | §5 | — | L |

Tier note: the runtime is reachable only on the lab networks (`model-egress` → `172.23.0.3` from the app
containers, §E0.1). Unit tests use `httptest`. A live check needs the deployed binary in `ragflow-go-app-api-1`
and `-ingestor-1`, or a one-off container on the same network.

## 5. P1 re-run after deploy

0. Preconditions:
   - operator OK to resume the ingestor or to run the P1 parse ahead of the enrichment backlog (ledger:
     ingestor paused; enrichment children hold workers);
   - no ingestion task RUNNING before the sidecar test files land;
   - DB backup;
   - the build links with LLD 20 (check the selected linker), and `--help` runs for each mode;
   - `fork_sidecar.embedding_runtime_endpoints: ["model-egress:18080"]` added to
     `/home/jo/rf/config_go/service_conf.go-lab.yaml` (back up the file first).
1. Deploy the binary and recreate api, admin and ingestor. The recreate is required because the config file is a
   single-file bind mount; `manifest.json` is unchanged, so this is not a vendor recreate.
   - Confirm the sha and 0 restarts.
   - Confirm that the md5 of the config inside a container equals the host file.
2. Before snapshot of the 14 fork collections (point count and config hash), as in `p1_20261117/snapshot_before.tsv`.
   Use the qdrant-go container IP, never `localhost:6333`.
3. Add-chunk on the P1 upstream dataset (tenant `18ae692a…`, `default@HuggingFace`) → success. Its new collection
   holds `q_2048_vec`.
4. `POST /api/v1/datasets/:id/search` → returns the chunk.
5. `POST /api/v1/retrieval`:
   - with the upstream dataset → upstream envelope with the chunk;
   - with a fork dataset → answered as before;
   - mixed → `fork_profile`;
   - unauthenticated → the fork envelope.
6. Parse the queued txt document (`30f9d8d2…`) and one PDF with the naive parser → chunks > 0, and step 4 finds
   them. This closes the §E4 unverified rows.
7. After snapshot: the 14 fork collections unchanged except the stated confounds.
8. Scan the API and ingestor logs for `byte drift|traceback|panic`. Smoke one retrieval per test dataset.

## 6. Open questions (not settled by evidence)

- **Q1 (settled, see §1.2).** `runtime_model_name` is the name Python's constructor receives, so it is carried with
  `profile`.
- **Q1b (settled, coordinator decision 2).** Runtime endpoint allow-list, §1.5.
- **Q2 (settled, coordinator decision 3).** Mixed sets on `/api/v1/retrieval` keep the fork route's `fork_profile`
  wording. The upstream entries keep `fork_profile_mixed` (`ErrForkMixedRetrieval`). The Gate Q1 answer is unchanged.
- **Q3 (settled, coordinator decision 4).** No early refusal: add-chunk on a fork dataset spends one runtime encode
  before the bounded engine refuses the insert (§E1 row 3).
- **Q4.** `CheckConnection`/`ListModels` on a runtime-backed HuggingFace instance still fails (§1.4). This is a lab
  gap, out of this unit's scope; it could go to the bug register if it is wanted.

## Review r1 (sol, 2026-11-17) folded

Report: `review_r1_sol.md` (this directory).
That review read the design before §1.5 existed. The coordinator checked every finding against the code.

| Finding | Verdict | Folded in |
| --- | --- | --- |
| F1 SSRF allow-list unspecified | accepted | §1.5 (written before the review returned); pins T1-T8, C1-C2 |
| F2 fork identity on the dispatch (session and member tokens never reach upstream) | accepted | §3.1 step 2 now uses upstream identity resolution; D1b, D1c |
| F3 pre-read under the 60 s ReadTimeout; error replay | accepted | §3.1 step 3; D13, D14 |
| F4 `profile` key-presence vs `runtime_model_name` `or` chain; citation path | accepted | §1.2; E9a-d |
| F5 `forkmode.Enabled()` true while unset | accepted | `forkmode.On()`; E11 |
| F6 D4/D8 mutants survive; missing cells | accepted | D4 stub store, D8a-c, S6, S8, S9, E12, E13; E10 unit-only |
| F7 Python module runs only post-merge from the main checkout | accepted | §2 Python test; README list 40→41 |
| F8 hook sent the predicate error into the runtime | accepted | §1.1 hook line |

## Review r2 (sol, final round, 2026-11-17) folded

Report: `review_r2_sol.md` (this directory). Verdict PASS WITH FIXES (Codex: REVISE). Every finding was checked against
the code and folded as text or pin edits:
- #1, usage fallback branch: §1.3, S7;
- #2, E13 split: E13a-c;
- #3, step 3 wording: §3.1;
- #4, D4b mutant: now a behaviour cell;
- #5, non-string extra: §1.2, E14;
- #6, `identify` as a named function, pinned over the real `UserService`: §3.1, D1b/D1c;
- #7, session token on fork ids: D15 and the stated effect in §3.1;
- #8, T8 on the key function;
- #9, IPv6 zone refused: §1.5, C1, T8;
- #10, port re-rendered: §1.5, C1;
- #11, deadline clock: §3.1.

Remaining risk (binding on implementation; no third round):
- Not observed: every pin's bite is reasoned, not run. The implementer must mutation-test each pin.
- Pre-existing:
  - The strict transport checks DNS separately from the dial, including proxy-side resolution. This is accepted for
    listed names (§1.5).
  - `CheckConnection`/`ListModels` on a runtime instance (Q4).
  - The Python half of the golden is enforced only after merge, through the hand-run lab suite (F7).
- Accepted effect: a session-token caller with fork ids is held through the body pre-read (§3.1).

## Coordinator decisions (2026-11-17, before review; folded into §0, §1.3, §1.5, §2, §4, §5 and §6)

1. **Dimension check:** check the model's declared 2048. The dataset's own dimension stays with Qdrant's
   collection-size refusal (the driver does not know the dataset). Accepted as designed.
2. **SSRF:** use the narrower option, a runtime host allow-list, not the vLLM/Ollama client.
   - `base_url` comes from tenant-editable instance settings. The wider client would let any tenant send a jina-v4
     model name to any private host in fork mode.
   - The runtime branch therefore keeps the default SSRF-guarded transport, except for hosts on an explicit allow-list.
   - The allow-list is a server config key the operator sets: lab = `model-egress`. An empty list allows no private
     host. §1.5 narrows the entries to `host:port` (lab `model-egress:18080`) because the tenant controls the port.
   - The design must name the key, where it is read, and how the transport's check consults it.
   - Pins: an allowed host passes; another private host is refused; the hosted router is unchanged.
3. **Mixed `/retrieval` wording:** keep `fork_profile`; the Gate Q1 answer is unchanged.
4. **Add-chunk on a fork dataset:** no early refusal. One wasted encode before the existing refusal is harmless, and
   leaving it avoids touching another site.
