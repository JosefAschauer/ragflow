# RC-237 prod finding 4, lab hook: transient coverage GET errors keep polling (2026-11-22)

Spec: prod design `ragflow_p1 docs/develop/audits/prodbug_round4_20261025/design_RC233_237.md` r2, operator-ruled
2026-11-22 (prod `8765e3c64`): U5, C-2 and binding note N3. Register: RC-237, "Prod finding 4".

## Change (`web/src/pages/dataset/corpus-gaps/use-corpus-coverage.ts`)

- `queryFn`: code 0 and code 102 (refusal) are answers; 102 maps to `status:none`. Any other result throws a
  `CoverageReadError`, so the query keeps its last answer and, through it, the poll (C-2).
- The error is tagged transient for body code 100, code 1999 (request.ts errorHandler's failed fetch, also a non-JSON
  error body) or HTTP 5xx (an HTTP error resolves as the bare Response). Anything else (4xx, a 2xx with an unknown
  code) is permanent (N3).
- `refetchInterval` also polls when `q.state.status === 'error'` and the error is transient (sol F6b), so a failed
  read polls with nothing cached.
- `retry: false`: request.ts toasts each failed read, and the poll already retries.

## Commits

`3d6a09e48`, `164cef3b9` (sol r1 fixes), `48eb407ae` (design U5 error term), `416bf21e5` (sol r2 F3 pin); merge
`554587c6a` into `spike/go-qdrant-rc1`.

## Pins (`web/src/pages/dataset/corpus-gaps/__tests__/corpus-gaps.test.tsx`)

- P5b code 100 while running; P5c code 1999 while running; P5d 102 ends the poll; P5e no retry under the app's
  `retry: 2`; W4b `auto_ready:false`, then code 100, then recovery.
- P5f: code-100 first read with nothing cached polls; a failed refetch after a start with `status:none` cached polls;
  5xx polls, 4xx does not; a 2xx with an unknown code does not poll.
- Mutants killed: the pre-fix hook (P5b, P5c, W4b); no `retry: false` (P5e); no error term (all three P5f transient
  cells); every failure transient (4xx cell); every coded failure transient (unknown-code cell).

## Checks

- Corpus-gaps + coverage-service suites: 33/33. Full web Jest on the merge: 231 suites, 1811 tests.
- oxfmt and oxlint clean; tsc 61, the baseline, none in touched files.

## Review (sol, 2 rounds)

- r1: SHIP WITH FIXES (Low: tripled toast through retry, Auto pin gap). Applied.
- r2: SHIP. F3 (unknown-code pin) applied. Recorded, not fixed:
  - F1 (pre-existing request.ts merge, new reach): a non-JSON 4xx or an empty 2xx comes back as code 1999 and polls.
    Lab reach close to none: the Go 404 is JSON, and nginx's own HTML errors on /api are 502/504 (transient anyway).
  - F2 (spec, pre-existing C-2): a cached `running`/`auto_ready:false` answer keeps polling after a permanent 4xx.
  - F4 (new reach): with nothing cached, a 5xx or failed fetch now repeats request.ts's `notification.error` every
    3 s. It sits with the X-3 ruling (per-poll toast kept).

## Lab deploy (2026-11-22)

- Web only; Go unchanged (`ff186c5e`). `vite build --mode production` with the `deps-dd5208c0` link →
  `ragflow-go-lab/web/dist-554587c6a`. `current` → `dist-554587c6a` (rollback: `dist-5262982b4`);
  `ragflow-go-web-web-1` recreated.
- `/` 200, `/api/v1/system/version` 200, a missing `/assets/` file 404; the served index md5 equals the dist's
  (`587b01d5`); the served hook chunk carries the new code; the web log has 0 error lines.
- Not verified live: a transient DB error during a real poll (it cannot be provoked without fault injection). The
  behaviour is proven by the pins and the sol r2 probe through the real request layer.
