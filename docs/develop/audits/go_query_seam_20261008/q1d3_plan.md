# Gate Q1 — slice Q1-d3 plan: wire the fork's retrieval into the API server (2026-10-09)

Applies inside the approved Gate Q1 plan (`gate_q1_plan_v2.md` + `v2_1` + `v2_2`). Q1-d1 (route shell, `3a8b7d361`,
fixes `fe228c526`, `f90486e58`) and Q1-d2 part 1 (worker pool, gateway generations, endpoint allow list,
`2a7f12873`) are committed. This slice decides what those plans left open at the server boundary and wires it.

## 1. Configuration (`fork_sidecar.query`, explicit opt-in)

```yaml
fork_sidecar:
  python: /lab-python/bin/python
  dir: /sidecar
  env: []
  query:
    workers: 1                 # 0 or absent: the fork route is not served (upstream's /retrieval stays)
    queue: 4                   # requests waiting beyond the busy workers (ErrBusy past it)
    startup_budget: 120s       # start frame to ready (measured ~22 s)
    timeout: 600s              # one request: queue wait + computation (plan v2.1 R14)
    max_rss_mib: 3072          # measured 1.5-1.8 GiB per worker
    endpoints: ["model-egress:18080"] # model host:port the worker may reach (start frame allow list); the lab's
                                      # HuggingFace/jina-runtime instance base_url
    max_content_length: 1000000000    # production's MAX_CONTENT_LENGTH (ragflow_test env)
```

Parsed in `internal/server/config/fork_sidecar_config.go`; invalid values fail API start-up (no silent default).
The gateway's own `127.0.0.1:<port>` is added to the allow list by the server, never configured.

## 2. Composition (API mode only, `cmd/ragflow_server.go`)

When `query.workers > 0` and the sidecar is enabled: `forkquery.NewRegistry(dao.DB)`; `forkquery.NewGateway(reg,
qdrant.Endpoint(), &http.Client{}, objects)` (objects = `storage.GetStorageFactory().GetStorage().Get`; every
outbound call is bounded by the delegation deadline since `2a7f12873`); an `http.Server` on `127.0.0.1:0` with
`ReadHeaderTimeout` 10 s, `ReadTimeout`/`WriteTimeout` = `query.timeout`, `IdleTimeout` 60 s (review_q1c_fix item 2,
belt and braces); `worker.NewPool` (`-B /sidecar/canonical_query.py`, the sidecar env, the start frame with the
gateway URL, the allow list = gateway + `query.endpoints`, `worker.ProductionQdrant`) started at API start; the
catalog `forkrun.LoadFactoryCatalog(dir, manifest)` as the ingestor loads it; `route.Shell{Store: DBStore{dao.DB},
Worker: PoolWorker{pool}, Delegations: reg, Catalog, Endpoints: query.endpoints, Timeout: query.timeout}`.
Shutdown stops the pool and the gateway server. The admin and ingestor modes start nothing of this.

## 3. `POST /api/v1/retrieval` (the fork's route)

- Registered **outside** upstream's `AuthMiddleware` when the fork route is served (otherwise upstream's
  `SearchDatasets` keeps the path, unchanged). The handler reads the method, `Content-Type` and the raw body (at most
  `max_content_length` bytes; beyond: the fork's 413 answer) and answers `Shell.Serve`'s status and bytes verbatim
  (`Content-Type: application/json`).
- Authentication = the fork's `login_required` with its default auth types (`DEFAULT_AUTH_TYPES = (JWT, API)`,
  `api/apps/__init__.py:101-235`), ported as `route.Authenticate`: `Authorization` absent → the session fallback;
  `bearer ` prefix (case-insensitive, first 7 chars) → `split(maxsplit=1)` (Python whitespace) else the raw header;
  JWT: upstream's `utility.ExtractAccessToken` with the same secret (`server.GetSecretKey`) — verified equal to
  `itsdangerous.URLSafeTimedSerializer.loads` by a golden (token minted by the vendored `Serializer`, decoded by Go),
  then non-empty after strip, length ≥ 32 after strip, `UserService.query(access_token=…, status=VALID)`, non-empty
  stored access token; on JWT failure: `APIToken.query(token=…)` → `UserService.query(id=tenant_id, status=VALID)`,
  non-empty stored access token. Beta tokens are not among the route's auth types (not served, as in the fork).
- Session fallback: the fork reads Quart's signed session cookie (`_user_id`), which only the fork's OAuth/OIDC
  callbacks set. The lab never issues that cookie; a request carrying one is answered as unauthenticated and logged
  (named deviation `session_cookie`, deferred list).
- Upstream's superuser 403 and license 503 do not apply on this route: they are upstream platform policies the
  fork's `_load_user` does not have (L1: the fork's route behaviour). Recorded.
- `tenant_id` = the user's id (`add_tenant_id_to_kwargs`); `Request.UserID` is that id.

## 4. Fork-profile datasets on the other retrieval routes (plan v2 Q1-1, refusals)

Each of upstream's routes that retrieves from datasets refuses by name (`fork_profile_route`: "fork-profile datasets
are retrieved through POST /api/v1/retrieval") when any requested dataset carries a fork profile, before any engine
read: `POST /api/v1/datasets/search`, `POST /api/v1/datasets/:id/search`, `POST /api/v1/searchbots/retrieval_test`,
the chunk `RetrievalTest` route, `POST /api/v1/dify/retrieval` (GET too). One shared predicate
(`dao.ForkProfileDAO`-backed `AnyForkProfile(ctx, ids)`), a DB error fails the request. Chat completions over a
fork-profile chat (`/chat/completions`, `/openai/:chat_id/chat/completions`, chat session completions) are refused the
same way until Q2 (`fork_profile_chat`). Inventory of every call site of the engine's search entry points first
(codegraph callers of the retrieval service), so none is missed; the inventory goes into the slice's review file.

## 5. Networks and secrets (L14)

The API container joins `ragflow-go-lab_model-egress` (the Jina runtime at `model-egress:18080`, the lab instance's base_url) — the worker is its
child. The admin service shares the API's network namespace (`network_mode: service:api`) and so gains the same reach;
L14 is amended to record it (separating them needs a compose change to admin's networking, out of scope). No secret
is mounted (the lab's Jina takes none; no rerank key → a keyed reranker is refused by the worker as
`rerank_model_key`). The rerank stub network joins with Q1-e. L14 probes from the API container (existing
`harness/egress_probe.py`): `model-egress:18080` reachable, the internet and production hosts not.

## 6. Verification

- Unit: config parsing (each invalid value), `Authenticate` (each branch, JWT golden from the vendored
  `Serializer`), the handler (body limit, verbatim answer, outside the middleware), each refusal route, route
  registration in both modes; mutation-checked.
- Integration (`integration` tag, throwaway MySQL as in d1): the handler end to end with a fake pool on a seeded
  golden world.
- Live (lab stack, no cloud model): build with `builder-build.sh` (LLD 20), `--help` per mode, redeploy api/admin
  only (no RUNNING ingestion), worker ready line in the API log, L14 probes, then one retrieval per lab fork-profile
  dataset kind (text, vision) from a container on the lab network; the answers' chunk ids are checked against the
  lab Qdrant (scroll) and the request against the fork route's validations. Rerank and the production comparison are
  Q1-e.

## 7. Invariant

L30 (Q1) gets its text with Q1-e: route shell + worker pool + gateway + this wiring, refusals named, auth = the fork's
`login_required` minus the session fallback.
