Reviewer: codex gpt-6-astra (profile: default)
Scope: git -C /home/jo/rf/ragflow_go-u7b diff 04005b342 fe4044baf -- '*.go' vision_sidecar/test_hf_runtime_embed_golden.py vision_sidecar/testdata/hf_runtime_embed_golden.json (2780-line patch, 19 files)
Raw Codex output: /tmp/ragflow-go-codex-review.out (rc=0; tree left clean, only untracked .codegraph/ .serena/)

## Impact checked (CodeGraph CLI callers, plus grep for method values)
- jinaRuntimeRoot <- HuggingFaceModel.Embed (huggingface.go:125), TestHFRuntimeGoldenPredicate
- HuggingFaceModel.Embed: reached via the ModelDriver interface (dynamic dispatch); runtime branch runs before APIConfigCheck
- runtimeClient (huggingface_runtime.go:318) used only by embedRuntime (:120); hosted path still uses its own client (unchanged)
- runtimeEndpointTransport.RoundTrip: only via newRuntimeClient -> runtimeClient
- SetRuntimeEndpoints <- initForkMode (cmd/fork_mode.go:19) + tests
- initForkMode <- main (cmd/ragflow_server.go:670) in every server mode + tests
- resolveTenantModel <- ModelFactory.resolveModel (model_factory.go:861)
- route.Handler.Upstream <- retrievalByKind closure only (fork_retrieval.go:252)
- retrievalByKind, upstreamRetrievalIdentity <- startServer (server.go:410) + kind test
- startForkRetrieval <- startServer (server.go:218); return type changed gin.HandlerFunc -> *route.Handler, sole caller adapted
- r.forkRetrieval reached from router.go:205-206 (apiNoAuth any-method) and router.go:784 (NoRoute fallback); AuthMiddleware's c.Next() inside retrievalByKind runs no extra handler on either chain

## Findings
1. UNIT 7b-A | VERDICT FAIL | Low-Medium | internal/entity/models/huggingface_runtime.go:144-145
   REASON: json.Unmarshal into [][]float64 turns a null coordinate into 0 without error, so "data not a list of lists of numbers -> error" (design §1.3, design.md:141) is not enforced for nulls.
   EVIDENCE: encoding/json documents null-into-primitive as a no-op; count (:148) and length (:162-165) checks pass; huggingface_runtime_test.go malformed-data cases cover missing/string, not null. Python np.asarray(..., float32) would give NaN, so neither side matches the other either.
   SCOPE: embedRuntime decoding (decode to [][]*float64 or json.RawMessage per element and refuse null) + one pin.
   Status: VERIFIED (code read; not executed).

2. UNIT 7b-B | VERDICT RISK | Low | internal/forkquery/route/handler.go:101 vs internal/handler/dataset.go:1306
   REASON: Upstream classifies on decodeBody (Python-dict semantics: case-sensitive keys), but the upstream handler binds with gin ShouldBindJSON (sonic ConfigStd / encoding/json semantics: case-insensitive key match, last key wins), so the two can read different dataset_ids from one body.
   Scenario: {"dataset_ids":["<upstream kb>"],"DATASET_IDS":["<profile kb>"]} -> Upstream=true (sees the upstream kb only), SearchDatasets retrieves the profile kb through upstream retrieval instead of the fork route. Not an authz bypass: SearchDatasets re-checks each id (service/dataset/search.go:127-131). Effect is only a crafted-request break of "profile datasets always go to the fork".
   SCOPE: Upstream (also refuse when the decoded payload has any other key equal to "dataset_ids" under case folding), or bind upstream from the classified ids. One pin.
   Status: SUSPECTED (by reading; build uses tag sonic, build.sh:33; not executed).

## Verified clean
- SSRF key vs dial: key and dial both derive from the parsed URL (Hostname/Port); userinfo, brackets, zones (refused -> strict), default ports, trailing dot (same name), percent-escapes (url.Parse decodes once; %XX for ASCII rejected) agree. Unicode: ToLower(U+212A)=k and IDNA maps it to k as well, so no divergent host.
- Redirects refused by CheckRedirect; per-hop RoundTrip would still re-check. Pool keys are per scheme+addr, so no cross-key reuse. Unset/empty list exempts nothing. Hosted client untouched.
- Wire contract: body keys/values, "Bearer " rule (key != "" && key != "x"), data-only parse (accepted divergence D2), usage branch (usage object -> total||prompt||0; else prompt_eval_count) match the vendored client for all 6 golden cases; both tests compare decoded JSON against fixture values (not a tautology).
- Upstream: no write; body restored on success, over-limit (prefix + rest) and read-error (prefix + error) paths; Content-Length > max left unread; deadline set before reading; unauthenticated callers never read body or touch the store; fork path unchanged when Upstream=false.

## Remaining risk
- [pre-existing] Strict check validates DNS separately from dialing (rebinding) and ProxyFromEnvironment can route elsewhere; same as the hosted SSRF client.
- [regression, low] Finding 1 until fixed. Finding 2 (crafted-request routing only).
- [pre-existing] Python golden runs only in the lab-image unittest suite (skipUnless LAB_RUNTIME).
- [pre-existing] Read deadline on the conn cancels the request context when it expires during the handler (net/http backgroundRead); Upstream extends it to 600 s for the upstream path, and the server's 180 s WriteTimeout still bounds the response, so no new cut.

## Verdict
SHIP WITH FIXES (finding 1; finding 2 optional but cheap).
