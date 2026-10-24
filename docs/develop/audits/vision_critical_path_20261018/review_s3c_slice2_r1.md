# Review r1: S3c slice 2 (commit 1b70d4c14, gateway A6 and A5)

Reviewer: codex gpt-6-astra (profile: default), findings verified in-model against the committed source
(`git show 1b70d4c14:<path>`). Scope: `git show 1b70d4c14` only; slice 1 (112055ef4), ae24e1ded and the
working-tree edits under internal/service are out of scope.

## Impact checked

| Symbol | Tool | Callers / writers / readers |
|---|---|---|
| `Gateway.serveObject` (gateway.go:695) | `codegraph callers` | `ServeHTTP` (gateway.go:112) only |
| `Gateway.serveQdrant` (forkquery/gateway.go:143) | `codegraph callers` | `ServeHTTP` only (the same-named forkindex method is a different gateway) |
| `Gateway.serveNeighbours` (gateway.go:364) | `codegraph callers` | `serveQdrant` only |
| `checkNeighbourFetch` (shapes.go:928) | `codegraph callers` | `serveQdrant` only (plus the S3b classifier overlay, test-only) |
| `Delegation.VisualGraph` | Codex: Serena references + source; in-model: literal sweep | writers route.go:616 (`visualGraph := vision && visualGraphEnabled`), chat_fork.go:181 (`route.DelegationFlags`); readers registry.go:179 (`VisualGraph && !Vision` rejected), shapes.go:814 (S24 gate, kept); the removed S25 gate was the only other reader |
| `Registry.Admitted` (`object_missing`, moved `object`) | `codegraph callers` | `forkanswer.Delegations` interface (laberror.go:169) → chat_fork_stream.go:51 turn log only; nothing gates on counter names. Query mode (route.go:631) reads only `Refused`, so a query-mode miss is silent, as the design states |
| worker `get_object` (vendored, unchanged) | read | canonical_query.py:448-454: any non-200 → `RuntimeError`; 404 is an ordinary error, no `GatewayRefused` |

Vision collections exist in a delegation only when `Vision` is set (registry build), so the A6 gate drop cannot
reach a text-only delegation.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | internal/forkquery/route/route.go:587-589 | Comment still says `visualGraph` "admits the visual-graph expansion's reads (S24, S25)"; after this commit it admits only S24, and S25 (by-id vision read) needs only `Vision`. | "admits the visual-graph relation scroll (S24) only when …; the by-id vision read (S25) needs only the vision branch". | VERIFIED |
| 2 | Low | internal/forkquery/route/visual_graph_test.go:9-11 | Test doc says "The route admits the visual-graph expansion's reads (S24, S25) only for a vision request whose datasets have visual_graph_enabled"; the S25 half is now false (the test only checks flag propagation, so it still passes). | Restrict the sentence to S24. | VERIFIED |
| 3 | Low | internal/forkquery/gateway.go:51-52, internal/forkquery/shapes.go:36-37 | `RefusalNeighbour` doc ("a visual-graph neighbour fetched by id (S25)") and the shape-id doc ("S24/S25 are the visual-graph neighbour expansion's reads") still describe S25 as visual-graph only, while the commit's own serveQdrant/serveNeighbours/checkNeighbourFetch comments now say S25 also serves the answer path's group members. | Add "and the answer path's group members" to both. | VERIFIED |
| 4 | Low | internal/forkquery/registry.go:110-111 | `admitted` is documented as "the requests the gateway admitted to the backend per shape name"; `object_missing` is counted for a request that reaches no backend read (only the inventory count). Design §2.4 chose the counter deliberately; only the doc is inexact. Log-only reader, no behaviour effect. | One clause: "… and `object_missing`, an inventory miss answered 404". | VERIFIED |

No runtime defect found.

## Verified clean

- **No storage read for an uninventoried key**: gateway.go:717-724 returns 404 before `admit("object")` and
  `g.objects` (:736-737). P29/P30 assert zero reads via the reader-wrapping atomic counter.
- **Disclosure of the 404 / object_scope split**: the bucket must be in `e.kbs` (delegated datasets) before
  either count (:705-708); the unrestricted count is keyed `kb_id = bucket = bucket`, so a key inventoried only
  in another (even delegated) dataset answers 404 for the requested bucket (P30), never revealing the other row.
  Under a document restriction, 404 vs 403 reveals only inventory membership inside a dataset the user is
  delegated for, as §2.4 accepts.
- **GORM chain reuse**: `inventory()` builds a fresh `WithContext(ctx).Model(...).Where(...)` chain per call;
  the restricted count appends `doc_id IN ?` to the second chain only. `count` is overwritten by the second Count.
- **Deadline context**: both counts and the storage read use the same `g.bounded` ctx (:710-713, :727, :737).
- **A6 widening**: no widening for non-vision delegations (no vision collection). For vision delegations
  without the visual graph (query mode with Vision, answer mode), the by-id read gets exactly the scoping
  VisualGraph delegations already had: `checkNeighbourFetch` (payload only, boolean `with_vector`, no filter),
  `checkPoints` refusal on a foreign kb, and the `e.docs` filter under route.go's `Documents` restriction
  (chat_fork.go registers `Documents: nil`). P26 pins the foreign-kb refusal without the visual graph.
- **A4 stays refused**: `with_vector: ["vision_late"]` → `with_vector` refusal before forwarding, both flag
  values (P28), consistent with the operator decision.
- **Test counters**: `inventoryQueries` is a GORM `Query().Before("gorm:query")` callback on the per-env
  in-memory DB; `Count` runs the Query callback chain with `Statement.Model` = `*ForkObjectInventory`; seeding
  uses Create callbacks and is not counted; subtests measure deltas on fresh tokens, so `Admitted`/`Refused`
  equality is per subtest. P32's "no inventory query" holds because the bucket check precedes both counts.
  P33's 502 comes from the env reader's `io.EOF` for an inventoried key absent from `v.objects`.
- **Worker contract**: QUERY.md:142-144 matches canonical_query.py:448-454 (404 → `RuntimeError`, ordinary error).
- **S3b classifier overlay** mirrors the removed gate exactly (zz_s3b_classify_test.go:103-106).
- Codex left the tree unchanged (sandbox read-only; `git status` shows only the invoker's internal/service edits).

## Tests touched

gateway_test.go: env counters (`objectReads`, `inventoryQueries`); `TestObjectsComeFromTheDelegatedInventory`
(two rows moved to P29/P30); new `TestObjectMissesAnswerNotFound` (P29-P33); `TestVisualGraphNeedsTheDelegationFlag`
flipped (P25/P26); new `TestVisionVectorReadStaysRefused` (P28). Not re-run by this review; the invoker observed
`ok` for forkquery, labdata, route, worker and 9/9 mutants killed (s3c_impl.md).

## Verdict

SHIP WITH FIXES: comment and doc corrections only (findings 1-4, all Low); no runtime defect.
