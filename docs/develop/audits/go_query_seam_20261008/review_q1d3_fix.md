# Review: Q1-d3 fix round (`review_q1d3_impl.md` findings 1-4, in commit 4cfee9aa2)

Reviewer: codex gpt-6.1-sol (profile: default). Read-only `codex exec -s read-only`, exit 0, three findings, log
`/tmp/ragflow-go-codex-review-q1d3fix-7640e619.out`; `git status --short` was identical before and after the run.
Claude checked every Codex claim against the code (all three VERIFIED; #1 and #2 re-rated Medium -> Low), probed
production read-only (unauthenticated `docker exec ragflow_test curl` to `127.0.0.1:9380`, 2026-10-09), replayed the
auth goldens in the lab runtime (`ragflow-go-app-api-1` `/lab-python`, CPython 3.13.11, itsdangerous 2.2.0), and added
findings 3 and 5.

Scope: the fix-round hunks of 4cfee9aa2 in `internal/agent/tool/{dataset_navigation.go,dataset_navigation_test.go,
retrieval_fork_test.go,retrieval_nlp.go,retrieval_nlp_test.go}`, `internal/forkquery/route/{auth.go,auth_test.go,
testdata/q1_deviations.json}`, `internal/router/{router.go,fork_retrieval_test.go}`,
`vision_sidecar/harness/gen_auth_goldens.py`, `vision_sidecar/testdata/q1_auth_goldens.json`,
`docs/develop/go_lab_rebase_prompt.md` (L30), plus the parity gap the implementer reported (`internal/handler/error.go`).
None of these files changed between 4cfee9aa2 and HEAD (780bf8385). `internal/forkquery/labdata/` ignored.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | `internal/agent/tool/dataset_navigation.go:154,167-173` with `internal/agent/tool/canvas_ctx.go:41-49` and `internal/agent/tool/retrieval_nlp.go:425` | The up-front guard sees the dataset entries untrimmed (`canvasDatasetIDs` drops only `""`; `mergeDefaults` copies `defaults.DatasetIDs` as is), while the content recall's adapter trims them (`compactStrings`) before resolving. An entry `" <fork-kb-id>"` or `" <fork name>"` (tool-call JSON `dataset_ids`, which `InvokableRun` parses although `Info` does not advertise it, or a canvas node default) misses `AnyForkProfile` and `GetByName` (a leading space never matches; a trailing one only under a PAD SPACE collation), so `ns.Search` -> `encodeNavQuery` embeds the topic with the tenant's model (`datasetnav.go:477-488` embeds before any kb lookup), and only then the adapter resolves the trimmed id and refuses. The refusal still reaches the caller (the `errors.Is` backstop at `:255`); the defect is one outbound model call before it, the residue of review_q1d3_impl finding 1 that L30 ("before any model call") says is closed. | Normalise once: `datasetIDs := compactStrings(canvasDatasetIDs(ctx, args.DatasetIDs))` before the guard (the nav loop and the recall then use the same ids), and resolve as finding 2's fix describes. Pin: `TestDatasetNavigationIsRefusedBeforeTheNavSearch` gains `" <id>"` and `" FORK"` cases. | FIXED (`TestDatasetNavigationIsRefusedBeforeTheNavSearch`: `" kb-fork"`, `"kb-fork "`, `" FORK"`; fix round 2). Was: VERIFIED (code path read end to end; Codex reproduced the resolution mismatch on in-memory SQL). Codex: Medium; Claude: Low (needs a padded entry; the named refusal still arrives). |
| 2 | Low | `internal/agent/tool/dataset_navigation.go:327-343` (`datasetIDsAndNamedIDs`) vs `internal/agent/tool/retrieval_nlp.go:433-452` (`resolveDatasets`) | The guard resolves every entry by name too, while the adapter resolves by name only an entry that `GetByIDs` (valid status) did not match. Its docstring claims "as NLPRetrievalAdapter.resolveDatasets accepts", which is not so. Scenario: ordinary dataset A with id `X`; a fork dataset B in the same tenant named `X` (names are user-chosen). Navigating A by id is refused with `ErrForkRetrieval`, though neither the nav search (kb `X` = A) nor the recall (A by id) touches B. Fail-closed, no data exposure; a false refusal on a pathological name. | Factor the adapter's resolution (trim, `GetByIDs` first, `GetByName` only for unresolved entries, same tenant) into one helper used by both, and guard over the trimmed entries plus the resolved ids (the raw ids keep refusing a fork id whose dataset is not `status = '1'`, as now). Pin: a non-fork id whose string is the name of a fork dataset in the tenant is not refused. | FIXED (`TestDatasetNavigationResolvesIDsBeforeNames`; fix round 2). Was: VERIFIED (both DAO queries read: `kb.go:148-162`; Codex reproduced on in-memory SQL). Codex: Medium; Claude: Low. |
| 3 | Low | `internal/router/router.go:773` (`Router.noRoute`); same family `internal/handler/error.go:47,60-61` (`datasetRetrievalPath`) | The NoRoute hand-off compares the raw `URL.Path` with `/api/v1/retrieval`, but production routes the slash variants to the same rule: `TRACE //api/v1//retrieval`, `FOO /api/v1//retrieval`, `TRACE /api/v1/retrieval/`, `TRACE /api/v1/retrieval//` all answer HTTP 200 `{"code":100,"data":null,"message":"<MethodNotAllowed '405: Method Not Allowed'>"}\n` (probed; `TRACE /api/v1/retrievalx` is the 404, so this is not a catch-all). The lab answers them `HandleNoRoute`'s 404. It is also inconsistent inside the lab: `GET //api/v1//retrieval` reaches the fork handler (gin's `RemoveExtraSlash` cleans the routing path, `cmd/ragflow_server.go:1217`) while `TRACE` on the same path does not (gin leaves `URL.Path` unchanged). The dataset rule has the same gap: `TRACE /api/v1/datasets/abc//retrieval` and `GET /api/v1/datasets/abc/retrieval/` answer the parity body in production (probed), the anchored regex misses both. | Match the path as production's routing does: collapse repeated slashes and allow trailing slashes before comparing (one helper, e.g. `^/+api/+v1/+retrieval/*$` and `^/+api/+v1/+datasets/+[^/]+/+retrieval/*$`), used by `noRoute` and `HandleNoRoute`. Pin `TRACE //api/v1//retrieval` and `TRACE /api/v1/retrieval/` in `TestRouterAnswersUnregisteredMethodsOnTheForkRoute`. Related, outside the fix-round diff, SUSPECTED (not run): a registered method with a trailing slash (`GET /api/v1/retrieval/`) gets gin's `RedirectTrailingSlash` 301/307 in the lab where production answers the parity body (probed for GET); at minimum it needs a `routes` row in `q1_deviations.json` (route deviations must be recorded), better aligned by the same change, after a router test confirms gin's answer. | FIXED (`TestRouterAnswersUnregisteredMethodsOnTheForkRoute`, `TestRouterServesForkRetrievalForEveryMethodOutsideAuth`, `TestRouterDatasetRetrievalParity`, `TestHandleNoRouteMatchesPythonMethodNotAllowed`; the suspected redirect confirmed and fixed; merged-slash POST recorded as a `routes` row; fix round 2). Was: VERIFIED (code + production probes; the running lab container predates 4cfee9aa2, so the lab side is from code, gin v1.12.0 `handleHTTPRequest`/`serveError`). Claude. |
| 4 | Low | `internal/handler/error.go:57-63` (`HandleNoRoute` parity branch, via `common.ResponseWithCodeData`, `internal/common/http.go:732-737`) | The MethodNotAllowed parity answer writes `"data":false` and no trailing newline; production writes `{"code":100,"data":null,"message":"<MethodNotAllowed '405: Method Not Allowed'>"}\n` (82 bytes). Observation only, not part of the fix contract (header parity on these routes is not claimed): gin sends `application/json; charset=utf-8`, production `application/json`. Probed 2026-10-09 for `GET`/`TRACE`/`PUT /api/v1/datasets/abc/retrieval` (rule added by Q1-d3) and for the older rows `GET /api/v1/auth/login/`, `PATCH /api/v1/chats/x/sessions/`, `POST /api/v1/chats//sessions`: all `data:null` + `\n`. `TestRouterDatasetRetrievalParity` (`fork_retrieval_test.go:182-206`) and `internal/handler/error_test.go:30,50` check only `code` and `message`, so they pass with the wrong bytes; L30 (`go_lab_rebase_prompt.md:1183-1184`) and the `q1_deviations.json` row at line 9 state these paths answer the fork's code 100 body. (The implementer reported this; confirmed.) | One writer for Werkzeug's MethodNotAllowed body: status 200, exactly the bytes above with `\n` (the route package already renders the same answer for `/api/v1/retrieval`, `route.go:97`; reuse it rather than a second literal). Use it in all four `HandleNoRoute` rows; make both tests compare the body byte-for-byte (as `TestRouterAnswersUnregisteredMethodsOnTheForkRoute` already does). | FIXED (`TestHandleNoRouteMatchesPythonMethodNotAllowed`, `TestRouterDatasetRetrievalParity`: exact bytes and `application/json`; fix round 2). Was: VERIFIED (code + production probes; Codex independently: data default `None` in the fork's `get_json_result`, Quart `jsonify` appends `\n`). |
| 5 | Low | `docs/develop/go_lab_rebase_prompt.md:1166-1171` (L30 guard holders) | The fix made `DatasetNavigationByTree` a guard holder (`forkGuard` set by `NewDatasetNavigationByTreeWithDefaults`), but L30's list of types that hold the `dao.ForkGuard` field and its rebase rule ("the guard fields set by the constructors") do not name it; only line 1179 mentions that the tool "answers the refusal as its error". A rebase that rewrites the tool has no instruction to keep the up-front check (the pin would catch it, the prose would not). | Add `DatasetNavigationByTree.InvokableRun` (before the nav search, over the resolved dataset ids) to the holder list. | FIXED (L30 updated; doc, no test; fix round 2). Was: VERIFIED (doc read). Claude. |

## Questions settled

1. **Nav guard placement.** For trimmed ids and names, the guard runs before every model or embedder call: after the
   tenant/dataset check and before the nav loop (`ns.Search` embeds), the content recall and the cluster walk
   (`ListClusters`/`ListChildren` make no model call). The no-nav-service path returns its "not initialized" JSON before
   any model call; tenant-less or dataset-less calls return before the guard and make none. A nil guard is an error.
   `GetByName` is tenant-scoped, `status = '1'`, case-insensitive, `First` (primary-key order) in both the guard and the
   adapter, so an ambiguous name resolves to the same dataset on both paths; a foreign tenant's name resolves on neither;
   a foreign tenant's fork id is refused by both (the adapter's `GetByIDs` has no tenant condition). Gaps: findings 1-2.
2. **pySplit / goldens.** The fork's `_load_user` calls `authorization.split(maxsplit=1)` (`vision_sidecar/vendor/api/apps/__init__.py:164`, identical in production's `api/apps/__init__.py:164`, read-only), so keeping the remainder's trailing whitespace is the correct port. `pySplit` matches CPython's `split_whitespace`: transcribed and compared against
   `str.split(maxsplit=m)` for m in {-1,0,1,2} over every string of length <= 6 from `{a, ' ', \xa0, \x85, \x1c, \t}`
   (223,948 cases, all equal); `pySpace` covers exactly the latin-1 `isspace` set (`\t-\r`, `\x1c-\x20`, `\x85`, `\xa0`).
   The four new goldens replay correctly in the lab runtime (itsdangerous 2.2.0): `<jwt>\xa0\xa0` and `<jwt>\x85`
   decode, `<jwt> \xa0\xa0` and `<jwt>\x85 \xa0` raise `BadTimeSignature`. Reason: `want_bytes` makes the suffix UTF-8
   (2 bytes per char), `base64_decode` pads on the byte length (27+4=31 -> one `=`, 27+2=29 -> `===`, which completes
   the quad; 27+5=32 -> no pad -> `Incorrect padding` -> `verify_signature` False -> `BadTimeSignature`). Go's
   `textproto` trims only SP/HTAB and `httpguts` admits obs-text, so the suffix reaches `Authenticate` as the fork sees it.
   The implementer's note is right.
3. **NoRoute hand-off.** Exact decoded `URL.Path` only, OPTIONS excluded, nil fork handler -> `HandleNoRoute` unchanged,
   no other NoRoute answer touched; gin presets 404 before NoRoute handlers and `route.Handler` calls `WriteHeader(200)`
   itself (`handler.go:85`), so the status is right; for the exact path the bytes equal production's (re-probed TRACE).
   Gap: slash variants, finding 3.
4. **Constructor removal.** No non-test constructor or struct literal builds `NLPRetrievalAdapter` or
   `DatasetNavigationByTree` without the guard (grep of non-test `NLPRetrievalAdapter{` / `DatasetNavigationByTree{`:
   only the two constructors, both set it; `SetForkGuard` is for tests).
5. **`data:null` vs `data:false`.** Confirmed and wider than reported: finding 4.

## Codex claims

| Codex # | Claim | Verdict |
|---|---|---|
| 1 (Medium) | Padded entries miss the up-front guard; nav search embeds before the adapter's refusal | VERIFIED, re-rated Low (finding 1) |
| 2 (Medium) | Unconditional name lookup refuses a plain dataset whose id is a fork dataset's name | VERIFIED, re-rated Low (finding 2) |
| 3 (Low) | Dataset-retrieval parity body has `data:false` and no newline | VERIFIED (finding 4; widened to the other parity rows and the Content-Type) |

## Verified clean

- Fix 1 pin `TestDatasetNavigationIsRefusedBeforeTheNavSearch` (`retrieval_fork_test.go:134-155`, body read) exercises both a failing nav fake and the real
  `nlp.NavService` with a failing embedder, by id and by name; `emptyNavService` and the old test are gone (grep).
- Fix 2: `TestPySplit` row corrected; `TestAuthenticate` sends the suffix as raw bytes (`"\xa0"` in a Go literal is the
  byte, so `latin1` sees what the wire carries); `TestAuthenticateGoldenBearerHeaders` skips tokens with a leading
  space (which `split` would drop) or code points > 0xff, and asserts the API-token attempt for every undecodable golden.
- Fix 3: `q1_deviations.json` OPTIONS row (`:260-265`) names the NoRoute dispatch and the TRACE/CONNECT/extension answer; production OPTIONS answers 200 empty (CORS), the lab
  404, as the row records.
- Fix 4: `NewNLPRetrievalAdapterFromDeps` is the only constructor and sets the guard; `TestNLPRetrievalAdapter_NilService`
  builds the zero value.
- L30: the pin names it lists exist; the stale names do not.

## Tests touched

- Run (offline builder, `build.sh --test ... -count=1`): `./internal/agent/tool/`, `./internal/forkquery/route/`,
  `./internal/router/` all `ok` (log `/tmp/claude-1000/-home-jo-rf-ragflow-go/7640e619-4c36-492c-8672-7660fe70647e/scratchpad/test-q1d3fix.log`).
- Gaps: no padded-entry or id-equals-name case (findings 1-2); no slash-variant case (finding 3); parity bodies checked
  by `code`/`message` only (finding 4).
- The lab API container (`ragflow-go-app-api-1`) runs a binary older than 4cfee9aa2 (it answers `TRACE /api/v1/retrieval`
  and `GET /api/v1/datasets/abc/retrieval` with the 404), so no lab-side live check of the fix round was possible.

## Verdict

SHIP WITH FIXES. The four fixes are correct for their stated cases and the auth goldens are right. All five findings
are Low: 1 and 2 are the same resolution helper (one model call before the refusal on a padded entry; a false refusal
on a pathological name), 3 and 4 are byte-parity gaps on refusal/405 paths, 5 is a doc line. Codex's verdict was also
SHIP WITH FIXES.
