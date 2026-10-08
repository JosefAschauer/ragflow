# Review: Gate Q1 slice Q1-c, the delegation-bound read gateway (`d75e37fde`)

Reviewer: codex gpt-6.1-sol (profile: default). Read-only `codex exec -s read-only`, exit 0, tree left untouched.
Claude checked every finding below against the cited code and added findings 4-6. Where the severities differ,
both are given.

Scope: `git show d75e37fde`: the new `internal/forkquery` (`registry.go`, `gateway.go`, `shapes.go`,
`gateway_test.go`, `testdata/`) and the export rename in `internal/ingestion/forkindex`. Checked against plan v2,
v2.1 and v2.2 (Q1-4 gateway, R5, R8, R12), `q1a/inventory.md` (S1-S23, §(b)), `q1a/continuation.md`,
`vision_sidecar/QUERY.md`, the vendored `rag/nlp/search.py` and `rag/utils/qdrant_conn.py`,
`vendor/api/apps/restful_apis/chunk_api.py`, `vision_sidecar/canonical_query.py`, `internal/dao/kb.go`, and the
rebase rules L15 and L29.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | `internal/forkquery/shapes.go:18`, `:83-89` (used at `:450`, `:475`, `:510`, `:540`, `:559`, `:571`, `:582`, `:616`) | `maxLimit = 16384` refuses query limits that the route and the worker accept. The fork's route only requires `knn_top_k > 0` and `knn_num_candidates >= knn_top_k` (`chunk_api.py:497-507`), and so does the worker's frame validation (`canonical_query.py:301-304`). `Dealer.search` passes `knn_top_k` into the hybrid and dense query limits (`search.py:1545-1547`, inventory S2/S14 `limit` = knn_top_k). A request with `knn_top_k: 20000` passes the route and the worker, then the gateway refuses mid-computation (`limit`), and the request fails where the fork answers. The defect is the disagreement between the worker and the gateway, not the number. `TestRefusals` "limit over the bound" (`gateway_test.go:627`) pins the cap instead of parity. Related, not separately graded: `forward` turns a Qdrant answer over 64 MiB into a 502 (`gateway.go:242-245`), which is an ordinary error under the worker contract, so a very large `knn_top_k` with full payloads fails in the fork's error path rather than as a named boundary. | Do one of these. (a) Drop the cap to an overflow-only sanity bound such as int32. (b) Keep it and refuse the same bound up front in the worker's frame validation as a named boundary (`knn_top_k`), and state it in QUERY.md. A value the worker accepted must never be refused mid-computation. Re-point the test at whichever rule is chosen. | VERIFIED (code: route, worker, gateway) |
| 2 | Medium (Codex: High) | `internal/forkquery/gateway.go:351-357`, `:378-396`; `registry.go:96` | The continuation state keeps every paginated chain's full canonical first body as a map key (`chainKey`), with no limit per delegation. `useOffset` deletes the consumed offset but never the chain entry, and the state lives until `Release` or until the next `Register` drops entries more than 1 h past their deadline. A misbehaving or compromised worker can send admitted S21 hydration scrolls whose `id` list holds enough real ids to paginate (more than 256 matches in delegated datasets) plus distinct padding (`stringList` accepts any non-empty string). Each such request stores another body of up to 64 MiB (`maxRequestBytes`; in practice Qdrant's own request limit is lower) in the Go API process. Codex rated this High. Claude rates it Medium because one delegation's lifetime and `Release` bound it, and an honest worker opens one chain per site. | Key chains by SHA-256 of the canonical first body. Delete the chain when its pending set empties. Cap the number of distinct chains per delegation (for example 64, refused as `continuation`). Add a test for the cap. | VERIFIED (code) |
| 3 | Low (Codex: Medium) | `internal/forkquery/gateway.go:323-345`, `:378-396` | An offset from an earlier run of the same chain stays admissible after the chain restarts. `addOffset` adds to a set, and a first-page request (no `offset`) never clears it. Example: page 1 returns A; the worker restarts at page 1 (the fork's `_retry`, continuation.md rule 3) and gets B; A is still accepted. continuation.md rule 2 asks for "the `next_page_offset` the gateway itself returned on the previous page of that chain". No scope is crossed: A was issued for the same collection and filter, and every page's points are checked (`serveChecked`). | When a first page (no `offset`) is admitted, reset `e.chains[chain]` before forwarding, so a chain holds only its latest offset. Test: first page → A; first page again with the fake returning B; sending A → `continuation`. | VERIFIED (code) |
| 4 | Low | `internal/forkquery/registry.go:268-271` (deviation 6) | `Recheck` uses `KnowledgebaseDAO.Accessible`, which returns `ok && err == nil` (`internal/dao/kb.go:345-348`). A MySQL error at release is therefore reported as `ErrAccessRevoked`. L29 says the access lookups "return database errors as errors, not as a denial", and the private `accessible` (`kb.go:351`) already keeps them apart. Inside the same function, the document recheck returns its DB error wrapped (`registry.go:282-284`), so one function classifies the same kind of failure two ways. This fails closed, so nothing is exposed, but the route shell (Q1-d) would answer a revocation where the cause is a backend failure. | Export the `(bool, error)` form (or add `AccessibleErr`) and return `fmt.Errorf("forkquery: access recheck: %w", err)` on a DB error. Pin it with a closed-DB test. | VERIFIED (code) |
| 5 | Low | `internal/forkquery/gateway.go:226-247` (callers `:209`, `:267`, `:421`) | `forward` uses only the inbound request context and the injected `*http.Client`. `lookup` checks the delegation deadline at admission only (`registry.go:213`), so a slow Qdrant call outlives the delegation, and nothing in this package bounds it. | Derive `ctx, cancel := context.WithDeadline(r.Context(), e.Deadline)` for the forward, or record in the package doc that Q1-d must pass a client with a timeout and serve with read and write timeouts. | VERIFIED (code) |
| 6 | Info (documented deviation, not a defect) | `internal/forkquery/shapes.go:167-175`, used by `checkScroll` `:631` | Scrolls admit only `with_vector: false`, while continuation.md rule 1 says the gateway "must not hard-code `false`". For Q1 this is sound: on Qdrant, `need_vectors` is `_requested_vector_field(select_fields) is not None` (`qdrant_conn.py:1367-1368`), `q_<n>_vec` enters `src` only for OceanBase/SereneDB (`search.py:1535-1536`), and `retrieval_vector_field`, which `_fetch_text_chunks_by_ids` passes as `vector_column` (`search.py:2337-2342`), is never assigned anything but `None` (`search.py:1475`). No Q1 scroll site can request vectors. | Amend continuation.md rule 1 (or record the deviation in the Q1 ledger) instead of widening the code. | VERIFIED (code) |

## Declared deviations

1. **Vision leaf `kb_id` ⊆ delegated datasets: sound.** `_vision_collection_names(tenant_ids, kb_ids)` builds
   every tenant × dataset name plus the legacy names and passes the request's full `kb_ids` to each
   (`search.py:214-230`, `:538-548`, `:598-607`). The leaf filter `kb_id ⊆ e.kbs` scopes points whichever admitted
   collection they come from. A per-dataset collection holds one dataset, and the legacy one is filtered.
2. **Vision names from a request-level flag: sound.** This is the fork's own probe set
   (`registry.go:185-193` = `search.py:220-230`). A name that does not exist answers `exists: false`, as in the fork.
   `idPattern` forbids `_`, so the names cannot be confused with each other.
3. **`doc_id` not on every leaf: sound.** S21 (`search.py:884-895`) filters on `id` + `kb_id` only. Every scroll
   page is point-checked for `kb_id` and, under a restriction, `doc_id` (`gateway.go:346-348`, `shapes.go:703-731`).
   `docRequiredWhenRestricted` keeps `doc_id` mandatory on the search leaves (S10, S14, S19/S20/S23), and S16
   requires it.
4. **Bounds: needs change for the query-limit cap (finding 1). The rest are sound.** Retrieve with exactly one id
   matches `retrieval_by_children`, which calls `dataStore.get(id, …)` once per parent (`search.py:2907-2908`;
   `qdrant_conn.py:1171`, `ids=[...]` of one). The optional hybrid/dense `score_threshold` and the independent
   per-stage limits of the 3-stage cascade match the connector's construction. Scroll `with_vector: false` is
   finding 6.
5. **Objects stricter under a document restriction: sound.** Bucket = dataset id ∈ delegated, an inventory row for
   (kb_id, bucket, key), and `doc_id ∈` the documents under a restriction (`gateway.go:519-536`). Every rerank image
   belongs to a candidate that already passed the document scope.
6. **Recheck maps DB errors to `ErrAccessRevoked`: needs change** (finding 4).
7. **Unknown-token refusals not in a ledger: sound.** The worker's transport raises `GatewayRefused`
   (BaseException) on any 403 that carries `X-Lab-Refusal` (`canonical_query.py:55`, `:410-413`), which becomes the
   `{"ok": false, "refused": true}` frame (`:638`). Go fails the request by that frame, and no live delegation exists
   whose ledger could hold the refusal.
8. **`/documents/exists` answers any id: sound.** This is `DocumentService.get_by_ids(...).dicts()` semantics, which
   QUERY.md and review F23 require (the Dealer caches these booleans across requests). The ids are 32-hex uuids, and
   the endpoint answers only existence.

## Recheck semantics

`Recheck` checks, in order: the token is known, the deadline has not passed, `Accessible(dataset, user)` holds for
every delegated dataset (L29's rule), and every delegated document still exists in a delegated dataset. This
matches plan v2.1 R8. Apart from finding 4, two preconditions belong to Q1-d, the route shell:

- **Document membership.** If a request's `document_ids` name a document outside the delegated datasets, the fork
  answers empty, but `Recheck` answers `ErrDocumentGone`. Q1-d must therefore validate membership before
  `Register`, or map that case to the fork's answer.
- **Order of calls.** `Refused(token)` must be read before `Release(token)`, because `Release` drops the ledger
  (`registry.go:230-250`).

## Verified clean

- **Filter parsing.** I found no bypass. `StrictJSON` rejects duplicate keys, including escaped duplicates such as
  `kb_id`, because keys are compared after decoding. It also rejects trailing data and keeps numbers exact.
  `StrictObject` allowlists every envelope exactly and refuses case variants. Inside a filter:
  - `must` must be non-empty, and each clause must be either `{key, match:{any}}` or `{is_empty:{key}}`.
  - `should`, `min_should`, nested filters, `has_id`, `match.value`/`except`/`text`, `range` inside `must`, and
    `lookup_from` are all refused by the allowlists.
  - `must_not` must hold exactly the spec's clauses, counted exactly.
  - Match keys and is_empty keys are compared as exact sets. A duplicate key inside `must` is refused.
  - Scope values must be non-empty strings, so numeric or null ids are refused. `lt` is compared numerically
    (`1.0` = `1`). Limits must be integer `json.Number` values.
  - The hybrid prefetch filters must be deep-equal and each one is checked. The filter must sit on the innermost
    leaf of S19/S23, and a top-level filter on MaxSim is refused.
- **Forwarding.** `forward` sends the exact request bytes and only `Content-Type`. The `X-Lab-Token` is never
  forwarded, and only `Content-Type` is copied back. Responses are capped at 64 MiB. A non-200 Qdrant answer passes
  through without the refusal header, so the worker treats it as an ordinary error, as QUERY.md specifies. `PUT
  …/index` is never forwarded; it is answered from the live `payload_schema`, and `testdata/text_collection_info.json`
  shows the live params are exactly the four keys compared.
- **Registry.** The `entries` map is guarded by `r.mu` and per-delegation mutable state (`refusals`, `chains`) by
  `e.mu`. Scope maps are built once in `build` and copied from the caller's slices. Tokens are 32 random bytes in
  base64url, which fits QUERY.md's token charset. The refusal ledger is capped at 256 entries, and a ledger that is
  non-empty still fails the request.
- **forkindex rename.** It is mechanical: `strictJSON` → `StrictJSON` and `object` → `StrictObject`, with every
  caller in `gateway.go`, `state.go`, `toc.go`, `toc_test.go` and `visiongateway.go` updated. No old name remains.
  `pyJSON.object` in `visionunits.go:648` is an unrelated method. There is no behaviour change.
- **Fork shapes.** S1 and S2/S10/S13/S15 (S7 is only reached through refused `keyword`), S14, S16-S23 and the
  P1/P2 continuations are admitted as recorded. Under a document restriction, the S17 parents, S21 sources and
  S18/S22 group members all belong to the restricted documents, so the response checks do not refuse a legitimate
  fork answer. The empty-question filter-only branch (`search.py:1477-1484`) is unreachable, because the worker
  refuses an empty `question` (`canonical_query.py:290-291`). The visual-graph neighbour fetch and
  `retrieve_vision_vectors` are not admitted, as the inventory requires ("do not admit").
- **AGENTS.md and rebase rules.** Tests are untagged unit tests (SQLite in memory + `httptest`, no external
  service). Nothing imports or mounts `ragflow_p1`. The gateway forwards no mutation, so Go remains the single
  applier (L15). Per plan v2.2, Q1's invariant L30 and the ledger entry belong to Q1-e, not this slice.

## Tests touched

`internal/forkquery/gateway_test.go` (new):
- `TestRecordedRequestsAreAdmitted` replays 21 recorded branches byte for byte and checks the shape classification.
- `TestRefusals` covers 61 refusal cases.
- Also: tokens, refusal codes, PUT index, continuation, scroll/retrieve scoping, exists, objects, two-user
  isolation, vision names, `Register` validation, `Recheck`.

`internal/ingestion/forkindex/toc_test.go` only follows the rename.

Missing pins: finding 2 (chain cap), finding 3 (a stale offset after a restart), finding 4 (a DB error in
`Recheck`). The limit test at `:627` pins the cap that finding 1 disputes.

I did not re-run the tests. Codex could not run them either (the sandbox denied build-cache writes). The
implementer reports `build.sh` with 37 packages ok and 28/28 mutations caught.

## Verdict

**SHIP WITH FIXES.** Finding 1 must be fixed for parity: a request the fork answers must not fail
mid-computation. Finding 2 is a cheap memory bound. Finding 4 is a one-function classification fix under L29.
Findings 3 and 5 are low and can ride along. Finding 6 is a documentation correction. Codex's verdict is also SHIP
WITH FIXES.
