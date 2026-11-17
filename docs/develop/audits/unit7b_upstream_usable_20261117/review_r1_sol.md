Reviewer: codex gpt-6.1-sol (profile: default)

Scope: /home/jo/rf/ragflow_go-u7b/docs/develop/audits/unit7b_upstream_usable_20261117/design.md (coordinator decisions override) and enumeration.md at d758eca2c. Codex output in full: /tmp/claude-1000/-home-jo-rf-ragflow-go/14ccc3de-b7f1-4ea2-bcd9-5b05134ada93/scratchpad/codex_u7b_r1.out (final answer from line 13038; Codex verdict DO NOT SHIP). Each finding below is tagged [codex], [agent] or [both], and was checked against the code. Tree after the run: tracked files clean; a new untracked `.serena/` appeared next to `.codegraph/` (left in place).

## Impact checked
- CodeGraph is initialised in the worktree. Codex used the CLI (impact, callers, callees, explore) on: HuggingFaceModel.Embed, EmbeddingModel.Embed, APIConfig, resolveTenantModel, decodeModelInstanceExtra, GetSSRFHTTPClient, strictSSRFTransport.RoundTrip, AssertURLSafe, GetSchemeSafeHTTPClient, route.Handler.ServeHTTP, startForkRetrieval, Router.SetForkRetrieval, noRoute, DatasetsHandler.SearchDatasets, AuthHandler.AuthMiddleware, route.Authenticate, Accessible, KnowledgebasesByIDs.
- Serena find_referencing_symbols was unavailable: "No symbol matching 'EmbeddingModel/Embed'", the same failure the enumeration records. That is a gap. The method-value and callback check therefore rests on CodeGraph plus a literal `.Embed(` grep (mine and Codex's).
- Embed callers: grep found 17 wrapper call expressions in internal/ and cmd/ outside entity/models, plus builtin.go:159 and the wrapper hop embed_limit.go:145. That matches enumeration rows 1-16. I re-read the Query flags at nav_embedder.go:44-83, embedder.go:235, retrieval.go:1055, graph/search.go:104, graph/retrieval.go:204, memory.go:1563 and skill_search.go:672.
- SSRF: there is no CheckRedirect anywhere in internal/common/http.go. ssrfHttpClient and the AssertURLSafe var are process-wide singletons with callers outside the model drivers.

## Findings

F1 [both] UNIT: embedding transport (SSRF allow-list). VERDICT: BLOCKER.
REASON: Coordinator decision 2 asks for three things: the config key, where it is read, and how the transport consults it. The design specifies none of them. Its body still prescribes the decision that was dropped: §0 line 16 ("uses the scheme-safe client"), §1.3 lines 102-115, §2 lines 212-213 ("the runtime branch's client allows loopback, so httptest works directly"), and pin T1 line 321, whose mutant "use GetSSRFHTTPClient on the branch" is now close to the intended design. An implementer reading top-down builds the rejected option. Gaps that must be closed, each from code read:
 (a) Where the check sits. The allow-list must live in a new transport and client used only by the runtime branch, wrapping a cloned transport. If it is added to `assertURLSafe`, to `AllowConfiguredPrivateHost`, or to the shared `ssrfHttpClient`, every strict driver and every connector reaches `model-egress` (http.go:101-122, 533-554; allow_private_host.go:35-42).
 (b) Per-hop checks. No CheckRedirect is set, so http.Client follows up to 10 redirects and each hop passes RoundTrip again. Checking inside RoundTrip covers redirects. A one-time check in embedRuntime would not. State this choice and pin it with a redirect from an allowed host to a private host that is not allowed.
 (c) Match scope. The tenant controls the scheme, port and path of base_url. A host-only entry opens every port on the allowed host. Specify the entry form (host:port, so `model-egress:18080` in the lab), case folding and trailing-dot normalisation, how IP literals are treated, and how bad entries are handled.
 (d) DNS. strictSSRFTransport validates the address returned by LookupHost and then discards it. The base transport resolves the name again (http.go:460-465), so rebinding is a pre-existing TOCTOU, not something this unit introduces. For an allowed name the design must say whether any address the name resolves to is accepted (acceptable, since the operator controls that DNS). For every other host the strict check must stay unchanged. Optionally dial the pinned address (ResolveHostPin exists).
 (e) Unspecified behaviour: how ALLOW_ANY_HOST interacts with the list (keep its current meaning), what an empty list does, and which processes read the key. The api runs verify (row 11) and retrieval; the ingestor runs rows 1-2. Lab compose must set it for both.
 (f) Missing pins. Decision 2 requires three: an allowed host passes, another private host is refused, and the hosted path ignores the list (hosted to `model-egress` is still refused). Add the redirect pin from (b). T1 must allow-list 127.0.0.1 explicitly, or override LookupHost with an allowed name.
EVIDENCE: design.md:16, 102-115, 212-213, 321, 384-391; internal/common/http.go:101-122, 446-465, 533-554; allow_private_host.go:35-42.
SCOPE: design §0, §1.3, §2 mechanics and §4 (T1 plus the new pins); a runtime-only client and transport in internal/entity/models or internal/common; one config key; lab compose env for api and ingestor.

F2 [codex; severity changed by agent] UNIT: /retrieval dispatch, authentication. VERDICT: MAJOR (Codex: BLOCKER).
REASON: Step 2 requires the fork's `Authenticate` before any upstream classification.
- Session tokens. The fork decodes only itsdangerous tokens (SHA1-derived HMAC, auth.go:170-200) and then tries API tokens. Upstream's AuthMiddleware accepts session tokens only in the 5-part context format (token.go:57-70, user.go:521-542). A valid Go session token therefore always gets the fork's unauthenticated envelope and never reaches upstream SearchDatasets.
- API tokens. The fork resolves the user as `api_token.tenant_id` (auth.go:70-86), while upstream uses `api_token.user_id` (user.go:786-800). For a team member's token, Accessible is checked as the tenant owner, not as the caller.
- No access leak follows, because upstream re-checks permission (search.go:122-129). The cost is availability: only callers whose token user equals the tenant owner can use upstream datasets on /retrieval.
- Why I downgraded from BLOCKER: the SDK route with an owner API token works, and session callers get the same answer as today, so nothing regresses. If acceptance includes session or member tokens, it is a BLOCKER.
- Fix: classify using upstream's identity resolution without writing a response (ResolveAccessToken, then ResolveAPIToken), and fall back to the fork route when it fails. That keeps the "no profile oracle for anonymous callers" property and leaves fork-bound Gate Q1 answers unchanged.
EVIDENCE: design.md:254-256, 285-287; internal/forkquery/route/auth.go:50-86, 170-200; internal/common/token.go:57-70; internal/service/user.go:521-542, 786-800; internal/handler/auth.go:160-178.
SCOPE: route.Handler.Upstream classification identity, retrievalByKind, pins D1/D6/D10 plus new cells (session token, member API token).

F3 [codex; second half SUSPECTED] UNIT: /retrieval body pre-read. VERDICT: MAJOR.
REASON: ServeHTTP sets a 600 s read deadline (BodyTimeout) before it reads the body (handler.go:16, 33-36). The classifier's peek runs earlier, under the server's ReadTimeout of 60 s (server.go:450-451). A slow but valid body that the fork accepts today now fails at 60 s, and its Gate Q1 answer changes. Upstream() must set the same read deadline before peeking. It should also short-circuit on `ContentLength > MaxContentLength` without reading, as readBody does.
SUSPECTED (Codex): on a read error, `io.MultiReader(peeked, r.Body)` replays the bytes. Whether the error reappears depends on how sticky the underlying body's error is. MaxBytesReader is sticky; for a broken connection it is not established. Safer: on a read error, hand the fork a reader that returns the peeked bytes and then the recorded error.
EVIDENCE: design.md:257-260; internal/forkquery/route/handler.go:16, 33-58, 69-81; internal/server/api/server.go:450-451; internal/router/request_body_limit.go:39.
SCOPE: route.Handler.Upstream body and deadline handling; pins D8 and a slow-body cell.

F4 [agent] UNIT: predicate inputs (profile / runtime_model_name). VERDICT: MINOR.
REASON: Python fills the two fields with different fallback rules. `runtime_model_name` uses `or`, so falsy values fall through. `profile` uses `model_extra.get("profile", extra_fields.get("profile"))`, so a key that is present but null or "" in model extra does NOT fall back to the instance value. The design says "model extra, else instance extra" for both. Example: a non-jina row whose model extra has `"profile": ""` and whose instance has `jina_v4_retrieval`. Python goes to TEI or hosted; the design sends it to the runtime. The design also cites `tenant_model_service.py:598, 669` without a directory. The cited lines exist in vision_sidecar/vendor/api/db/joint_services/tenant_model_service.py:598-599 and 669-670. services/tenant_model_service.py is a different 87-line file.
EVIDENCE: design.md:62-64, 71-73; vision_sidecar/vendor/api/db/joint_services/tenant_model_service.py:598-599, 669-670.
SCOPE: the resolveTenantModel decode spec, pin E9 (add the key-present-null cell), and the citations.

F5 [agent] UNIT: fork-mode gate. VERDICT: MINOR.
REASON: `forkmode.Enabled()` answers true while the mode is unset (forkmode.go:35-41, "fails closed" for fork-table reads). Used as the driver gate, that default fails open into the runtime branch. Any process or unit test that never calls initForkMode (cmd/ragflow_server.go:670 is the only caller) takes the runtime branch for jina-v4 plus base_url. That contradicts "off fork mode, upstream byte for byte" for the unset state. Either state it, or gate on an explicit "on" (that needs a new accessor). Pin E11 must also cover the unset state.
EVIDENCE: internal/forkmode/forkmode.go:35-41; cmd/fork_mode.go:14-16; design.md:55-58.
SCOPE: gate wording and accessor, pin E11.

F6 [both] UNIT: pin table. VERDICT: MINOR.
REASON:
- D4: an unknown id already fails `Accessible`, a status-valid lookup (dao/kb.go:380-387), before the row-count check. The mutant "drop the row-count check" survives. The check's only live cell is a collation-variant pair ("abc" and "ABC" both sent; MySQL returns one row). Classify treats that pair the same way (dao/fork_profile.go:457-485). Tier-U SQLite, being case-sensitive, cannot produce it, so the pin needs a stub store returning fewer rows.
- D8: restoring only the peeked limit+1 bytes still produces BodyTooLarge, and a declared over-length body hits the ContentLength check first. The mutant survives both variants. A bite needs a body ≤ limit whose restored stream differs, for example asserting byte identity at the fork.
- Missing cells:
  - the `Urls` refusal;
  - `data` missing, non-list or non-numeric;
  - a model name with odd case or spaces is sent RAW (Python sends `model_name.split("___")[0]` untrimmed; mutant: send the normalised name);
  - empty `Texts` on the runtime branch (behaviour unspecified; the hosted path returns [] before the request);
  - nil `APIConfig`, `BaseURL` or `ApiKey` (taskDriverConfig leaves BaseURL nil; the predicate must not dereference it);
  - the F1 and F2 cells.
- E10 claims a "Y" golden cell, but the golden predicate schema has no runtime_model_name field, and `should_use_remote_huggingface_runtime` takes no such input (it is resolved in tenant_llm_service.py:88-91, 207). Mark it U, or define a config-level golden.
EVIDENCE: design.md:295-336; internal/dao/kb.go:380-387; internal/dao/fork_profile.go:457-485; internal/forkquery/route/handler.go:69-81; huggingface_retrieval_runtime.py:124.
SCOPE: §4 pin rows and the golden schema only.

F7 [agent] UNIT: cross-boundary golden, Python half. VERDICT: MINOR.
REASON: The lab suite runs `test_*.py` from `/sidecar`, which `--volumes-from ragflow-go-app-ingestor-1` provides: the main checkout's live mount, not this worktree. The new module therefore runs only after merge, and only when the suite is run by hand. The README's module list and count ("The modules (40)", which is used to count modules run against modules listed) must gain `test_hf_runtime_embed_golden`. Without that, the Python side is not provably exercised. Gating on "both sides" needs the lab-suite log for that module recorded at merge.
EVIDENCE: vision_sidecar/README.md:166-190; design.md:218-236.
SCOPE: design §2 Python test paragraph, README module list.

F8 [agent] UNIT: Embed hook pseudo-code. VERDICT: MINOR.
REASON: `if root, ok, err := jinaRuntimeRoot(...); err != nil || ok { return h.embedRuntime(...) }` calls embedRuntime when a predicate error occurs. The predicate's error (profile set, URL empty) must be returned as is (pin E7).
EVIDENCE: design.md:27-28.
SCOPE: the hook line.

Killed on verification:
- id/collation divergence from Classify: same outcome, folded into F6/D4.
- "CheckConnection reaches the runtime": the design already covers it at lines 78-81; not established.

## Answers to the questions
1. Wire contract. Inputs as a list, runtime_model_name, the `___` cut, the passage/query mapping, task "retrieval", the `key and key != "x"` auth rule, the 120 s timeout and the `data` parsing all match the Python client (huggingface_retrieval_runtime.py:39-49, 115-163) and HuggingFaceEmbed (embedding_model.py:1363-1395). The intended divergences D1 and D2, plus the stricter 2048 length check, are stated. Exceptions: the profile fallback (F4), the raw-name and empty-texts cells (F6), and the predicate-error hook (F8). The hosted path is unchanged when the predicate is false. Off fork mode it is unchanged only after initForkMode has run (F5).
2. Caller enumeration. Complete: 17 wrapper call expressions plus the Builtin self-probe. Query flags are correct at every row. No missed caller (Serena gap noted under Impact checked).
3. SSRF. Not specified (F1).
4. Dispatch. The mixed, unknown and inaccessible cells, the distinct-id count, the method check, both router entries (registerAnyMethod and noRoute), the c.Next and IsAborted handling, and the Gate Q1 answers for fork-bound requests are accounted for. search_id cannot widen dataset_ids (search.go:170-231), and SearchDatasets re-runs Scope (search.go:146-156), so a profile created between the classifier and the service is still sent to the fork. Defects: auth identity (F2), deadline and body (F3).
5. Pins and golden. Incomplete (F6). The golden is specified for both sides with decoded-JSON equality, but the Python half only runs in the hand-run lab suite after merge (F7).

## Verified clean
- Enumeration rows 1-16 and their Query flags; embed_limit.go:145 is the only driver hop.
- The runtime has no over-limit refusal on /embed (jina_runtime_lab/server.py:280, "No truncation"). The wrapper trims to the instance MaxTokens before calling, so its IsOverLimitError ladder is never reached. A non-200 maps to APIStatusError as designed.
- The forkmode import has no cycle (forkmode imports only sync/atomic).
- AuthMiddleware ends in c.Next() and sets user and user_id (auth.go:218-224). When the dispatcher is the last handler, Next runs nothing further.
- Classify semantics as the enumeration describes them (dao/fork_profile.go:457-485).

## Tests touched
None (plan review only).

## Verdict
DO NOT SHIP as written (F1 BLOCKER). Once F1 is specified, F2 and F3 are fixed, and the pin table is corrected, the plan is SHIP WITH FIXES.
