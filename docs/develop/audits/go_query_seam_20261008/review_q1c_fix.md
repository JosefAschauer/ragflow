# Review: Q1-c review fixes (`dffeeac35`)

Reviewer: codex gpt-6.1-sol (profile: default). Read-only `codex exec -s read-only`, exit 0, no files written
(the untracked `internal/forkquery/route/` that appeared during the run is the caller's concurrent Q1-d work; its
files carry mtimes after Codex finished, and the Codex log holds no `apply_patch`). Claude checked every claim below
against the code and added the Info item.

Scope: `git show dffeeac35`: `internal/forkquery/{gateway.go,registry.go,shapes.go,gateway_test.go}`,
`internal/dao/{kb.go,kb_test.go}`, `q1a/continuation.md`. Checked against `review_q1c.md` findings 1-6,
`q1a/continuation.md`, the vendored `rag/utils/qdrant_conn.py` (`_iter_scroll_points` `:758-788`, search scroll
`:1493`) and `rag/nlp/search.py`, and `vision_sidecar/canonical_query.py:360` (one request at a time per worker).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | `internal/forkquery/gateway.go:353` (`remember` -> `addOffset`), with `:333-341` (`useOffset` / `restartChain` before the forward) and `:400-435` | A response that was in flight when its chain restarted still registers its `next_page_offset`, so finding 3 is fixed for sequential requests only. Interleaving: page 1 returns A; continuation A consumes A (`useOffset` deletes the emptied chain) and waits on Qdrant; a first page of the same chain runs `restartChain` and gets A' back; the old continuation's answer then adds C. The chain holds {A', C}, and C (an offset of the earlier run) is admitted, which rule 2 of `continuation.md:81-83` now explicitly forbids. Reach: the honest worker is sequential (`canonical_query.py:360`, `_scroll_points` exhausts before returning), so only a client-side timeout followed by `_retry` gets there, and only when Qdrant answered before Go noticed the closed connection (`forward` runs on `r.Context()`, `:229`; a cancelled forward never reaches `after`). No scope is crossed: every page is still point-checked (`serveChecked`, `:272-300`). Side effect: the stale C stays pending after the honest run ends and holds one of the 64 chain slots until `Release`. | Stamp each chain with a generation: `restartChain` and `useOffset` return the current generation, the request carries it to `remember`, and `addOffset` drops the offset when the chain's generation moved on. Pin with a test that holds a continuation in the fake (`delay`), restarts the chain, releases the continuation, and expects its offset to be refused. Can ride with Q1-d. | VERIFIED (code read; interleaving not run) |
| 2 | Info (residual of review finding 5, not a defect of this fix) | `internal/forkquery/gateway.go:576` (`g.objects(r.Context(), …)`), `:562`, `:524`; `registry.go:277`, `:294` | Finding 5 named `forward`, and that is fixed. The other outbound calls (the object read and the inventory / existence DB queries) still run on the inbound context only, so a slow MinIO read can outlive the delegation. The object is already scope-checked, so nothing is exposed. | Q1-d serves the gateway with read/write timeouts, or `serveObject` derives the same deadline context as `forward`. Record it in the Q1-d plan. | VERIFIED (code) |

## Review findings 1-6: fixed?

| Q1-c finding | Fixed | Evidence | Pinned by |
|---|---|---|---|
| 1 limit cap | Yes. `maxLimit` is gone; `limitValue` parses `uint64` (`shapes.go:73-82`), `checkLimit` refuses only non-integers, negatives, values over u64 and 0 (`:90-97`). Hybrid leg equality compares `uint64` exactly (`:481-488`); cascade, dense, MaxSim and vision-sparse limits are checked independently (`:517`, `:547`, `:566`, `:578`, `:589`, `:623`); no arithmetic or float conversion of a limit exists in the package. The comment's Qdrant claim was re-observed on the lab `qdrant-go` (1.19.0, scroll on a missing collection): `2^64` and `-1` -> "expected usize", `0` -> "must be 1 or larger", `2^64-1` parses (answer: collection not found). | `TestLargeLimitsAreAdmitted` (20000, 2^32, 2^64-1 on hybrid, dense, vision sparse; forwarded byte-equal); `TestRefusals` "limit over Qdrant's usize", "negative limit", "zero limit" |
| 2 chain memory | Yes. `chainKey` is SHA-256 over collection, NUL, canonical first body (`gateway.go:367-378`); `useOffset` deletes an emptied chain (`:415-427`); `addOffset` refuses a new chain past `maxChains = 64` (`:400-411`, `registry.go:76-80`), surfaced as `continuation` through `serveChecked`'s new `after` return (`gateway.go:291-296`). | `TestScrollChainsAreBounded` (32-byte keys with a 20000-id body, the 65th chain refused and ledgered, consumption frees a slot, a restart takes no extra slot) |
| 3 stale offset after restart | Yes for sequential requests (`gateway.go:339-341`, `restartChain` `:428-435`); the overlapping case is finding 1 above. | `TestScrollRestartForgetsEarlierOffsets` |
| 4 Recheck DB errors | Yes. `Recheck` calls `AccessibleE` and returns `fmt.Errorf("forkquery: access recheck: %w", err)` on an error, `ErrAccessRevoked` only on an error-free denial (`registry.go:276-283`); the document recheck keeps its wrapped error and `ErrDocumentGone` (`:293-306`). The only consumer of `Recheck` is the uncommitted Q1-d interface (`internal/forkquery/route/frame.go:21`), so no committed code switches on the old classification. | `TestRecheckReturnsDatabaseErrors` (closed DB: an error, not `ErrAccessRevoked`); `TestKnowledgebaseDAO_AccessibleEReturnsDatabaseErrors` |
| 5 forward unbounded | Yes. `forward` runs under `context.WithTimeout(ctx, e.Deadline.Sub(g.reg.now()))` (`gateway.go:228-230`); all three call sites pass the delegation (`:210` `relay`, `:272` `serveChecked`, `:460` `answerIndex`). The registry clock is `time.Now` in production (`registry.go:118`), the same clock `lookup` checks (`:215-220`); a zero or negative remainder cancels at once and answers 502. The timeout also covers the body read. Residual: Info item 2. | `TestForwardEndsAtTheDelegationDeadline` |
| 6 `with_vector` doc | Yes. `continuation.md:70-80` now states `with_vector: false` for first pages and continuations, with the code reasons (`qdrant_conn.py:1367-1368`, `search.py:1475`, `:1535-1536`, `:1086`). | documentation |

## New behaviours checked

- **Large integer offsets and retrieve ids.** `offsetKey` (`gateway.go:381-396`) and `checkRetrieve` (`shapes.go:692-695`) now
  admit any u64, which is Qdrant's numeric point-id type; sparse indices keep the `MaxUint32` bound (`shapes.go:135`);
  the scroll limit stays exactly 256 (`:641`). Responses are decoded with `UseNumber` (`gateway.go:254-263`), so an
  integer `next_page_offset` keeps its exact text, the Python client sends an `int` back unchanged, and
  `json.Marshal(json.Number)` reproduces the same key. `ParseUint` refuses signs, so `+5` and `-0` cannot alias.
- **Chain cap counted after the upstream answer.** The 65th first page has already passed `checkScroll`, so the cost of
  refusing after the read is one Qdrant scroll whose answer is discarded plus a ledgered `continuation`. A worker can
  send unlimited first pages anyway; the cap bounds stored state, not upstream load. The honest worker never holds
  more than one pending chain: query-path scrolls run through `_scroll_points` (`qdrant_conn.py:787-788`, `:1493`),
  which exhausts the chain before returning, and the early-exit `_iter_scroll_points` callers are `update`/`delete`
  (`:1605`, `:1714`, `:1727`), which the gateway never admits. `search.py` awaits every scroll sequentially; no
  `gather` or task fan-out exists on the path.
- **Deletion and restart vs `continuation.md`.** Rule 1 (continuation = first body + `offset`) holds by construction:
  the chain key is computed from the request minus `offset` (`gateway.go:313-327`, `:367-378`). Rule 2 holds sequentially, with
  finding 1 for overlaps. Rule 3 (a retry restarts at page 1) is what `restartChain` implements. A chain whose last
  offset was consumed is deleted, and the next page's answer re-creates it, counted against the cap only while
  64 other chains are pending.
- **`dao.AccessibleE`.** The three former private callers (`kb.go:346`, `:547`, `:565`) use it; no
  `KnowledgebaseDAO.accessible` reference remains (`grep`); `Accessible` still returns `ok && err == nil`, so its
  ~60 callers are unchanged. A missing or invalid KB stays a denial (`IsNotFoundErr`, `kb.go:354-358`).

## Tests touched

- `internal/forkquery/gateway_test.go`: `TestLargeLimitsAreAdmitted`, `TestScrollRestartForgetsEarlierOffsets`,
  `TestScrollChainsAreBounded`, `TestForwardEndsAtTheDelegationDeadline`, `TestRecheckReturnsDatabaseErrors`; the
  `TestRefusals` limit cases re-pointed at usize parity; `fakeQdrant` gains `next` and `delay`.
- `internal/dao/kb_test.go`: `TestKnowledgebaseDAO_AccessibleEReturnsDatabaseErrors`.
- All untagged unit tests (in-memory SQLite, `httptest`), correct for the unit tier.
- Missing pin: the overlap in finding 1.

Not re-run here: this worktree has no `internal/binding/cpp/cmake-build-release/librag_tokenizer_c_api.a` and no
`~/ragflow-native-libs`, so `build.sh --test` stops at the native-library check and test binaries do not link (Codex's
sandbox could not write the build cache either). `go build` and `go vet` (which type-checks the test files) pass for
`./internal/forkquery/` and `./internal/dao/`. "15 packages ok, -race clean, 10/10 fix mutations caught" is the
implementer's claim, not re-observed.

## Verdict

**SHIP.** All six Q1-c findings are fixed and pinned. Finding 1 is a Low that needs an overlap only a client-side
timeout produces, crosses no scope, and can ride with Q1-d; item 2 is a note for the Q1-d plan. Codex: SHIP WITH
FIXES (the same Low).
