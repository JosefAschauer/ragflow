# Review: fq10_design.md (r1)

Reviewer: codex gpt-6-astra (profile: default), findings checked against the code and extended in-model
(F3, F5, F6, F7 are from the in-model pass). Codex left the tree unchanged: `git status` matched the start state and
no new `.pyc` under vision_sidecar/.

## Impact checked

- `distinctSorted` (codegraph callers/impact): route.go:500 (tenants), route.go:904, models.go:488/:492,
  golden_test.go:835 (`assertFrame`). Only :500 changes; the others are id sets.
- `Shell.serve` -> `retrieve` -> `Delegations.Register` (route.go:616) -> `Registry.build` (registry.go:184-186):
  the registry **independently requires strictly ascending tenants**. The design does not mention it.
- Other `Delegation.TenantIDs` writers: `service/chat_fork.go:166-181` (answer mode, `sort.Strings`), tests
  gateway_test.go:323/1307/1323/1851-1881/1992, chat_fork_test.go:872/885. Readers in the registry:
  registry.go:231-250 (collection names, order-insensitive).
- Worker readers (literal grep + reads): `read_request` canonical_query.py:237-245, `read_kbs` :292-321 (shared with
  answer mode), `Binding.tenant_ids` :378 (membership at :526), `retrieval(...)` :635, `retrieval_by_children` :652;
  answer mode `bound` canonical_answer.py:390-397 (its own sorted check), `AnswerBinding` :379-384.
- Vendored fork: `rag/nlp/search.py:755` builds index names in tenant order; `rag/utils/qdrant_conn.py:1634/1653/1659`
  sorts hits with the stable `sorted(..., key=_score)`, so equal scores keep tenant (collection) order. Order matters
  only for ties and for which tenant's parent `retrieval_by_children` hits first.
- Tokens and request ids are random (read: route.go:819-825 `crypto/rand`, registry.go:154-157); no cache key or hash derives from the tenant order.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | internal/forkquery/registry.go:184-186 (via route.go:616) | `Registry.build` refuses any delegation whose TenantIDs are not strictly ascending; the route registers the same slice it puts in the frame. With design step 1 alone, every F1/F2 request (`[B,A]`) fails at Register (`FailDelegation`) and never reaches the worker. | Either relax the registry to "valid and distinct" (update the doc comment at registry.go:43-45 and the `"unsorted tenants"` pin at gateway_test.go:1858, which becomes a duplicate-tenant pin) or register a sorted copy and put the ordered slice only in the frame. Add an F1 route cell that runs the **real** registry. | VERIFIED |
| 2 | Medium | vision_sidecar/QUERY.md:53 | The documented retrieve contract says `tenant_ids` is "sorted, distinct". The design does not update it. | Restate it as "distinct, first appearance over the kbs in id order". | VERIFIED |
| 3 | Medium | fq10_design.md step 2 / canonical_query.py:243-244 | Dropping the order check leaves the worker accepting **any** permutation, but the worker can check the exact rule: it already sorts the frame kbs by id (:344, `check_vision_models`) and its `kb_get_by_ids` adapter answers in id order (:486-494). `tenants == list(dict.fromkeys(kb["tenant_id"] for kb in sorted(kbs, key=id)))` keeps a `tenant_order` refusal, also refuses duplicates, and catches a Go regression (sorted or request order) at the boundary, not only in one Go unit cell. | Replace the sorted check with the exact derivation and keep the `tenant_order` code. | RECOMMENDATION (code facts VERIFIED) |
| 4 | Medium | fq10_design.md S1, test_canonical_query.py:298 | The frame's kbs are in **request** order (golden_test.go:810-835 asserts `gotIDs == ids` in request order), so "kbs B's first" says nothing about the fork's order, which follows kb **ids**. The existing row :298 (`[TB,TA]` with kbs `[KB2,KB1]`) is a frame the fork never produces (KB1/A < KB2/B, so the fork gives `[A,B]`), yet the design would accept it. A valid S1 needs a B dataset whose id sorts **before** an A dataset (for example KB2/B with KBV/A `c0ffee0a`), and row :298 should stay a refusal (with F3) or be dropped. | Define S1 by id order, and add S1': `[TB,TA]` with `[KB2,KB1]` gives `tenant_order` (with F3). | VERIFIED |
| 5 | Medium | vision_sidecar/harness/gen_retrieval_goldens.py:1455-1468, q1_retrieval_goldens.json | The goldens do not change (confirmed: every multi-tenant success case uses {KB1/A, KB2/B}, where id order = sort = `[A,B]`). For the same reason no fork-run golden distinguishes the new rule from the old one: the only end-to-end proof of F-Q-10 (the tie case) cannot tell sorted from id-first. The new behaviour would rest on Go unit cells and the fake-worker runner alone. | Add a golden case with tied scores where id order and tenant sort disagree (one new tenant-A **text** KB with an id sorting above `c0ffee02`; the same fixture serves S1 (F4), this golden and the Go route cell), regenerate, and run it through the worker and the Go golden runner. Otherwise record the gap. | VERIFIED |
| 6 | Low | fq10_design.md S3 | `[A]` with kbs of A and B raises `kb_tenant` at canonical_query.py:303 (the per-kb membership check) before the set check at :320. The `tenant_ids` set-check shape is `[A,B]` with only A's kbs (the existing row test_canonical_query.py:299). | Fix the S3 row. | VERIFIED (Codex ran `read_kbs`; I read :303/:320) |
| 7 | Low | fq10_design.md shape table | The shape table is missing (a) interleaved tenants over three datasets `[KB1:B, KB2:A, KB3:B]` -> `[B,A]`, which kills an adjacent-only dedup mutant (Codex counterexample); (b) a request with a duplicated dataset id (route.go:324-337 keeps duplicates in `kbIDs`, and the rows hold one per id); (c) the answer-mode path (chat_fork.go sorted) still registering after the registry change. | Add the cells and the adjacent-dedup mutant. | VERIFIED |
| 8 | Low | fork chunk_api.py:552 and dialog_service.py:1251/4716/4840/5054; revendor_r34_enumeration.md:346; revendor_r34_core_copies.md:135,155 | The fork's inv-180 comment ("request order, not hash order") and the lab notes ("request order") are wrong: `kbs` comes from `get_by_ids` with no ORDER BY, so production's order is id order. The fork's own T2 tie case uses KB1-before-KB2, which cannot show the difference. core_copies:155 says "the Go golden runner does not check tenant order", but golden_test.go:835 checks it. The design's "Register: none" skips a stated-vs-actual mismatch in production. | Add an entry to production_bug_register.md (the inv-180 contract is unmet; production should decide between request order, which needs ORDER BY FIELD or a re-sort, and a corrected comment). Correct the two lab notes. | VERIFIED |
| 9 | Low | route.go:346, canonical_query.py:491 | "Primary-key order" is an observed plan (range on PRIMARY), not guaranteed by SQL. Go and the adapter sort by byte order, while idPattern (registry.go:76) admits `[A-Za-z0-9-]`, so a mixed-case id would sort differently under a `_ci` collation. Real ids are lowercase uuid hex. Pre-existing; the design now relies on it more. | Note it in the design; no code. | SUSPECTED (collation not probed) |

## Verified clean

- Fork rule: `accessible` per id, then `kbs = get_by_ids(kb_ids)`. `validate_dataset_embedding_models` only reads kbs.
  Filtering touches doc_ids, not kbs. `tenant_ids = dict.fromkeys(...)` over kbs. Peewee caches the iterated select.
  So the fork's order is first appearance over the datasets in PK order. The design is right.
- Answer mode is unaffected. The vendored dialog_service computes its own tenant_ids through `kb_get_by_ids` (id
  order), and the frame's sorted tenant_ids serve only binding membership. `bound`'s sorted check and chat_fork's sort
  can stay, as long as the registry still accepts sorted (any fix to F1 does).
- No other invariant reads the order: tokens and request ids are random, binding/:526 is membership, and read_kbs is
  set-based.
- The other `distinctSorted` callers stay sorted.

## Tests touched (by the design)

golden_test.go:835-836, test_canonical_query.py:298, plus (from F1) gateway_test.go:1858 and a new route cell with the
real registry. With F5: a new golden case in gen_retrieval_goldens.py and q1_retrieval_goldens.json.

## Verdict

SHIP WITH FIXES. F1 must be in the design before code is written, or the change fails every reordered request. F2, F4 and F5
should go in this round. F3 is recommended (a free runtime guard), not a defect.
