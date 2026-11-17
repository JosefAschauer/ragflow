# Unit 7b design: upstream datasets usable in fork mode (2026-11-17)

Design only, no code. Branch `lab/u7b-upstream-usable` at `4ce1fc869`. Input: `enumeration.md` in this directory.
Section references (§E0 …) point at it.

## 0. Outcome in short

- **Embedding seam.** A fork-owned runtime branch inside the HuggingFace driver's `Embed`, in its own file. It is
  selected by the Python predicate's inputs. It posts the runtime's `/embed` contract over the scheme-safe HTTP
  client, sends the key only when one is set, maps `Query` to `mode`, and checks vector count and length. When the
  predicate is false, the hosted router path is byte-for-byte unchanged.
- **`/api/v1/retrieval`.** A kind dispatch in front of the fork route.
  - All ids existing, accessible and unprofiled: upstream `AuthMiddleware` + `SearchDatasets`.
  - Everything else: the fork route, unchanged.
- **Blocking prerequisites found.**
  - The SSRF transport refuses `model-egress` (§E0.1); the seam fixes it by using the scheme-safe client.
  - The paused ingestor is an operational precondition of the P1 re-run (§E4).
  - Nothing else blocks a txt/pdf naive parse by reading. The parse itself is unverified until P1.

## 1. Embedding seam

### 1.1 Choice

Recommended: **extend `HuggingFaceModel.Embed` with a fork-owned branch.**
- A new file `internal/entity/models/huggingface_runtime.go` holds the predicate, the request, the response check
  and its own HTTP client.
- `huggingface.go:123` gains one guarded call at the top of `Embed`, before `APIConfigCheck`:
  `if root, ok, err := jinaRuntimeRoot(...); err != nil || ok { return h.embedRuntime(...) }`.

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

Carrying `profile`:
- Add `Profile *string` to `APIConfig` (`types.go:309`).
- `resolveTenantModel` (`model_factory.go:815-828`) fills it from model `extra.profile`, else instance
  `extra.profile`, the order in `tenant_model_service.py:599, 670`. That means adding `Profile` to
  `modelInstanceExtra` and decoding `profile` from `modelEntity.Extra`.
- The other `APIConfig` writers (`CheckConnection` :1347, `taskDriverConfig` :1794, the builtin target :774) leave
  it nil. With a nil profile, only the base_url + model branch applies.
- Writers the new refusal ("profile without URL") reaches: only `resolveTenantModel` configs whose row sets
  `profile`. None of the lab rows does (§E0.4).

Stated divergence D1: Python's `HuggingFaceEmbed` defaults `base_url` to `http://127.0.0.1:8080`, so in Python any
jina-v4 HuggingFace row without `api_base` goes to a local runtime. Go keeps the hosted router for an empty
instance URL, because the app containers have no runtime on loopback. The brief requires the hosted router to stay
unchanged when the predicate is false.

### 1.3 Request and response

- **URL and method.** `POST root + "/embed"`, `Content-Type: application/json`. Timeout 120 s, Python's
  `DEFAULT_TIMEOUT_SECONDS` (:35).
- **Body.**
  - `{"model": name, "inputs": texts, "mode": m, "task": "retrieval"}`;
  - `inputs` is always a JSON list, as in `_embed_payload` (:145-151);
  - `m` = `"query"` when `request.Query`, else `"passage"`, matching `encode_queries` → `encode_text_query` and
    `encode` (`embedding_model.py:1382-1392`);
  - no `dimensions` field (the runtime would drop it silently, `extra="ignore"`).
- **Auth.** `Authorization: Bearer <key>` only when the key is neither `""` nor `"x"`, compared exactly as Python
  does (`key and key != "x"`, :132). No `APIConfigCheck` on this branch.
- **Client.** A `runtimeClient` built from `common.GetSchemeSafeHTTPClient()`, as the self-hosted drivers use. That
  removes the SSRF refusal (§E0.1). The hosted path keeps `GetSSRFHTTPClient()`.
- **Refusals before sending.** `request.Images` or `request.Urls` non-empty: `/embed` is text-only.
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
    does.

Dataset dimension: the driver does not know the dataset, because no caller passes a dimension (§E0.3). The
dataset-level check already exists below the driver:
- `ChunkStore` refuses a write at another size into a non-empty collection (`ErrStoreSize`, `chunkstore.go:143-144`)
  and a batch of mixed sizes (:361-362);
- search requires the dense column to match the query vector (`chunkstore_search.go:110`).

The driver check above guarantees that what reaches those layers is the model's declared 2048. The fork's
collections are 2048-d.

Stated divergence D2: Python also accepts `embeddings`/`embedding` keys and a 1-D answer (:156-162). Go accepts
`data` only: the measured runtime answers `data` (§E0.2), and the golden pins that one shape.

### 1.4 What stays unchanged (by construction, pinned in §4)

- When the predicate is false, `Embed` runs today's code: key check, `<base>/hf-inference/models/<model>`,
  `{inputs}`, `data[].embedding`.
- `ChatWithMessages`, `ChatStreamlyWithSender`, `ListModels` and `CheckConnection` are untouched.
  - Consequence (pre-existing, not in scope): `CheckConnection` on a runtime instance still fails, because it lists
    `GET <base>/models` with a key.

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
    {"name": "key_x", "query": false, "key": "x", "texts": ["t"], "authorization": null, "...": "..."}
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
- **Python test.** `vision_sidecar/test_hf_runtime_embed_golden.py`.
  - For every predicate cell it calls `should_use_remote_huggingface_runtime(profile, model_name=, base_url=)`.
  - For every case it builds `HuggingFaceRetrievalRuntimeClient(key=, model_name=, base_url="http://rt:18080")`.
  - It monkeypatches `huggingface_retrieval_runtime.requests.post` to capture `json=` and `headers=`, returning the
    fixture.
  - It asserts:
    - `json` equals `request`;
    - the header equals `authorization`;
    - `encode_texts(texts, mode=…)` (passage) or `encode_text_query` (query) returns the vectors and the token
      count.
  - The import pattern is that of `vendor/test/unit_test/rag/llm/test_vision_runtime_providers.py:1-13`. It needs
    numpy, PIL and requests, so it runs in the **lab-image unittest suite** (`vision_sidecar/README.md`
    "Lab-runtime test suite"), not in a host pytest over the directory.
- **Sidecar bind mount.** `vision_sidecar/` is bind-mounted live into the lab app containers: check that no
  ingestion task is RUNNING before writing the two files in the main checkout.

## 3. Kind dispatch for the fork's `/api/v1/retrieval`

### 3.1 Where

- `internal/forkquery/route/handler.go`: a new method, below.
- `internal/server/api/fork_retrieval.go`:
  - `startForkRetrieval` returns the `*route.Handler` instead of `gin.WrapH(routeHandler)` (:225-239).
  - A new `retrievalByKind(fork *route.Handler, auth, upstream gin.HandlerFunc) gin.HandlerFunc`.
- `internal/server/api/server.go:407`: `r.SetForkRetrieval(retrievalByKind(forkRoute, authHandler.AuthMiddleware(),
  datasetsHandler.SearchDatasets))`, or nil when `forkRoute` is nil. Both handlers exist by then (:261, :265).
- `router.go` is unchanged. Both registrations (`:205-206` any-method, `noRoute` :783-785) already call
  `r.forkRetrieval`, so both get the dispatch.

`func (h *Handler) Upstream(r *http.Request) bool`: true only when every step passes; false sends the request to
the fork route.
1. `r.Method == POST`.
2. `Authenticate(r.Context(), h.Auth, h.Secret, Authorization)` returns a user, the fork's own login. If not, the
   fork answers its unauthenticated envelope exactly as today, and nothing is read. This prevents a profile oracle
   for anonymous callers.
3. Read at most `MaxContentLength+1` bytes, then **always restore** `r.Body`:
   - normally `io.NopCloser(bytes.NewReader(body))`;
   - over the limit or on a read error, `io.MultiReader(peeked, r.Body)`, so the fork's `readBody` answers
     `BodyTooLarge` or its error as today (`handler.go:48-58, 69-81`).
4. `decodeBody(Content-Type, body)` succeeds (`route.go:111`, the same decoder the shell uses).
5. `dataset_ids` is a non-empty list whose items are all strings.
6. For every distinct id, `h.Shell.Store.Accessible(id, user)` is true (`store.go:86`, the check at `route.go:434`).
   An inaccessible or unknown id goes to the fork route, which answers "You don't own the dataset …" as today. That
   keeps the answer for "exists but not mine" the same as for "does not exist".
7. `h.Shell.Store.KnowledgebasesByIDs(distinct)` returns one row per distinct id and no row has `Profile`
   (`store.go:104-137`, a LEFT JOIN of `fork_dataset_profile`). A store error goes to the fork route.

`retrievalByKind`:
- if `fork.Upstream(c.Request)`: `auth(c)`; if `c.IsAborted()`, return; else `upstream(c)`;
- else `gin.WrapH(fork)(c)`.

`AuthMiddleware` ends in `c.Next()`. The dispatcher is the last (only) handler of both chains, so `Next` runs
nothing further. A pin covers it.

### 3.2 Cells

| Selection | Today | After |
| --- | --- | --- |
| All upstream (`ForkNone`), accessible | refused `fork_profile` | upstream `SearchDatasets` under upstream auth and envelopes (`search_id`, metadata filter etc. as upstream) |
| All fork (`ForkAll`) | fork route | unchanged |
| Mixed (`ForkSome`) | fork route answers `fork_profile` | unchanged (the existing mixed refusal at this site) |
| Unknown or inaccessible id, unauthenticated, non-POST, bad body, bad `dataset_ids` | fork route | unchanged |

Upstream auth runs in addition to the fork's login (step 2). A token the fork accepts but upstream refuses, such as
a superuser (`auth.go:200-203`) or the billing gate, gets upstream's refusal. That is what upstream's own
`/retrieval` answers.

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
| E9 | profile carried from model extra, else instance extra | `APIConfig.Profile` set in that order | swap the order / not read | U (`model_factory` test) |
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
| S6 | `Images` non-empty | refused, no request sent | drop the guard | U |
| S7 | `usage` 3/3 | usage recorded | drop `recordResponseUsage` | U |
| T1 | runtime on 127.0.0.1 (`httptest`), `ALLOW_ANY_HOST` unset | succeeds | use `GetSSRFHTTPClient` on the branch | U |
| T2 | hosted path to 127.0.0.1 | still refused as non-public | switch the hosted client too | U |
| W1 | `EmbeddingModel.Embed` over the driver, 20 texts | two driver calls (batch 16), indexes 0..19 | — (existing wrapper; one integration-of-units check) | U |
| D1 | POST, authed, all ids upstream and accessible | `auth` then `SearchDatasets` with the original body bytes | always fork | U |
| D2 | all ids fork | fork route, body bytes identical; existing Gate Q1 route tests and goldens unchanged | always upstream | U |
| D3 | mixed | fork `fork_profile` answer | upstream when any id is unprofiled | U |
| D4 | an unknown id with upstream ids | fork route | drop the row-count check | U |
| D5 | an inaccessible upstream id | fork route "You don't own …" | drop `Accessible` | U |
| D6 | no or invalid Authorization | fork unauthenticated envelope; store not read | classify before login | U |
| D7 | GET | fork MethodNotAllowed | dispatch any method | U |
| D8 | body over `MaxContentLength` (declared and chunked) | fork `BodyTooLarge` | restore only the peeked bytes | U |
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
   - the build links with LLD 20 (check the selected linker), and `--help` runs for each mode.
1. Deploy the binary and recreate api, admin and ingestor. `manifest.json` is unchanged, so this is not a vendor
   recreate. Confirm the sha and 0 restarts.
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

- **Q1.** `runtime_model_name` (model extra, then instance extra) is not carried by Go; the name sent is
  `model_name`.
  - No lab row sets it (§E0.4), and a mismatch is a loud 400 from the runtime.
  - Carry it now with `profile`, or leave it?
- **Q2.** On `/api/v1/retrieval`, mixed sets keep the fork route's `fork_profile` wording. The upstream entries say
  `fork_profile_mixed` (`ErrForkMixedRetrieval`). Unify the wording, which changes a Gate Q1 answer, or keep it?
- **Q3.** Add-chunk on a fork dataset now spends one runtime encode before the bounded engine refuses the insert
  (§E1 row 3). Is an early refusal wanted? It is a separate unit if so.
- **Q4.** `CheckConnection`/`ListModels` on a runtime-backed HuggingFace instance still fails (§1.4). This is a lab
  gap, out of this unit's scope; it could go to the bug register if it is wanted.
