# Review: slice F-Q-10 diff (r1)

Reviewer: codex gpt-6-astra (profile: default), scope `git diff 2b9702da9 76cf71c14` in `/home/jo/rf/ragflow_go-fq10`
(branch `slice/fq10`). Every finding below was checked against the code in-model; F2 and F3 are from the in-model pass.
Codex left the tracked tree unchanged (`git status --short`: only untracked `.codegraph/` and a new untracked
`.serena/` created at 08:04 during the Codex run by its Serena tooling; no `.pyc`/`__pycache__` under
`vision_sidecar/`). Codex ran `python3 -B -m unittest test_canonical_query.RequestTests` on the host (3 tests OK)
and an in-memory `read_request` probe; no pytest, no Go build.

## Impact checked

- `distinctInOrder` (codegraph callers): `assertFrame` (golden_test.go), `distinctSorted` (store.go:293). CodeGraph
  **misses the production caller** `Shell.serve` at route.go:502 and reports `checkScope` at route.go:854 where the
  call is at :906: the worktree index is stale for route.go (pre-commit lines). Grep confirms the full set:
  route.go:502, store.go:293, golden_test.go:826. Re-run `codegraph init`/sync on the worktree before the next round.
- `distinctSorted`: route.go:906 (`DocumentsInDatasets` ids), models.go:488/:492 (instance/provider id sets). All set
  lookups; output unchanged (dedup then sort).
- `Registry.build` (codegraph impact): `Registry.Register` <- interfaces `route/frame.go:70` (Delegations) and
  `forkanswer/laberror.go:167`; test `newEnv`. Writers of `forkquery.Delegation{...}` (grep, non-test): route.go:618
  (retrieval, now first-appearance over id-sorted rows) and service/chat_fork.go:180 (answer mode, `sort.Strings`,
  :166-174). Readers of `TenantIDs` in the registry: registry.go:178 (non-empty), :185 (valid + distinct, new),
  :232 (derived collection names, order-insensitive maps), :252 (copy). No gateway check reads the order.
- Retrieve frame `tenant_ids`: written at route.go:624 (same slice as the delegation). Worker readers:
  `read_request` (canonical_query.py:237-245, the only order check), `read_kbs` (set checks, shared with answer mode),
  `Binding` membership, `retrieval(...)` and `retrieval_by_children` (passed on). Answer mode does not call
  `read_request`; `canonical_answer.bound` (:394) keeps its own sorted check and the answer frame stays sorted
  (ANSWER.md:55) - consistent with chat_fork.go.
- Test writers of frames/delegations: test_canonical_query.py `retrieve()` (:167, now fork order), explicit overrides
  in `test_refusals`; gateway_test.go `TestRegisterValidates`; route_test.go `TestTenantOrderIsTheForks` (spy over the
  **real** registry, route_test.go:32-45, :81); w2a_step0.py:221 (answer mode via `ca.bound`, sorted, unaffected).
- Harness / other assertions (grep, literals): no executable sorted-tenant assertion for retrieval remains in
  `test_q1e*.py`, `internal/forkquery/labdata`, `internal/forkquery/testdata`, `docker/`, `cmd/`, `tools/`.
  Remaining prose: QUERY.md:75 (F1), gen_retrieval_goldens.py:506-507 (F2), revendor_r34_enumeration.md:346 (F3).
- Fork (read-only, 5f8f78522): chunk_api.py:442 `kbs = get_by_ids(kb_ids)` -> :552; dialog_service.py:1251 and :5054
  via `get_models` (:557 `get_by_ids(dialog.kb_ids)`), :4716 (`async_ask`, `get_by_ids(kb_ids)`), :4840 (`get_by_ids`);
  `common_service.py:322-333` no ORDER BY.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | vision_sidecar/QUERY.md:75-76 | The retrieve contract's field rules still say "`tenant_ids` sorted (the fork's `set()` order is hash-dependent, F-Q-10)", contradicting the updated example at :53 and the worker's new exact rule. A frame built from :75 for `[KBA2/A, KB2/B]` sends `[A, B]` and `read_request` refuses it as `tenant_order` (Codex reproduced the refusal). The same bullet says `retrieval_by_children` looks parents up "in the first tenant's collection", while the golden "team + children (F-Q-10)" records a lookup in every tenant collection (pre-existing, same bullet). | Rewrite the bullet: distinct, first appearance over the kbs in id order (the fork's `dict.fromkeys` over `get_by_ids` rows), checked exactly (`tenant_order`); order decides equal-score ties across tenant collections; drop the "first tenant's collection" clause. | VERIFIED |
| 2 | Low | vision_sidecar/harness/gen_retrieval_goldens.py:506-507 | Stale comment: "equal scores across tenant collections are ordered by the fork's set() order of tenants (F-Q-10)"; the docstring at :47-49 was corrected in this diff, this comment was not. | "...ordered by the fork's tenant order (first appearance over the datasets in id order, F-Q-10)". | VERIFIED |
| 3 | Low | docs/develop/audits/vision_critical_path_20261018/revendor_r34_enumeration.md:346 | The row's Go column still names the pre-slice state as current (`route.go:496-500` `distinctSorted`; "worker enforces sorted order `canonical_query.py:240-242`"), while its note says the port is done. A later re-vendor reading the Go column re-derives the wrong state. | Point the Go column at route.go:500-502 `distinctInOrder` and canonical_query.py:243-245 (exact rule), or mark the old refs as "before F-Q-10". | VERIFIED |

No runtime defect found.

## Verified clean

- **Go order equals the fork's.** route.go:339-346 sorts the `get_by_ids` rows by id; :496-502 takes first appearance
  over them. Fork: `dict.fromkeys` over `get_by_ids` rows in PK order (fixture `fx_get_by_ids` and the worker's
  `kb_get_by_ids` adapter, canonical_query.py:486-494, both sort the ids). Equal for any request order and for
  duplicated request ids (`kbIDs` keeps duplicates, rows hold one per id).
- **The worker's exact rule cannot refuse a frame Go legitimately sends.** Frame kbs are built from `byID[id]`
  (route.go:597-616) with exact id match, so the frame kb ids are the row ids; a collation-only match (case, accents,
  PAD SPACE) is refused before Register (`RefuseDatasetIDSpelling`, :600-609); a vanished row fails `FailStore`.
  Duplicates are skipped (`seen`). So `sorted(frame kbs, key=id)` is Go's sorted rows, and Python str order equals Go
  byte order for the registry's ASCII `idPattern` (registry.go:77). Codex probed all 6 permutations of a
  three-dataset request: all accepted. Mixed-case ids under a `_ci` collation could still order differently from MySQL
  (pre-existing, recorded as design r1 F9; fork ids are lowercase hex).
- **Check order change in `read_request`.** The order check moved after `read_kbs`; some malformed frames now report
  `kb_tenant`/`tenant_ids` instead of `tenant_order`. Go maps any `result.Boundary` to `FailBoundary`
  (route.go:657), so no caller depends on the code. `[TA, TA]` still reaches `tenant_order` (read_kbs set check
  passes, dict.fromkeys gives `[TA]`).
- **Registry relaxation.** Valid + distinct is checked with a map (registry.go:184-190); membership and the
  exact-tenants check (:207-209) are unchanged. Answer mode's sorted list stays valid.
- **Mutant m5 is equivalent for accept/refuse.** Without the duplicate check a repeated tenant adds
  `"ragflow_"+tenant` twice in the loop at registry.go:232-235 and `add` returns "derived collection names collide";
  nothing between :190 and :232 can return success first, and `len(owners) != len(tenants)` counts the map. Only the
  error text differs; Register's error maps to `FailDelegation` (route.go:620-622) and the tests check `err != nil`.
- **The new goldens distinguish the rules.** KB2 `c0ffee02...` (TB `b2...`) sorts before KBA2 `c0ffee0f...`
  (TA `a1...`), so id order gives `[TB, TA]`, the tenant sort `[TA, TB]`, request order `[TA, TB]` for case 1 and
  `[TB, TA]` for case 2. Both cases answer `b1` (TB) before `a2c1` (TA) at 0.9, and the fake scores each
  collection's top hit 0.9 (gen_retrieval_goldens.py:508-509), so the tie is broken by collection (tenant) order. The
  Go runner asserts `frame.TenantIDs` exactly (golden_test.go:812-844); both cases are in `throughWorker`.
- **Golden regeneration.** Structural diff old vs new: 240 -> 242 cases, case order preserved, the only changed
  existing case is the note of "T2 with equal scores across tenants (F-Q-10)"; top-level changes only `id_map`
  (KBA2, D4) and `world.datasets/documents`.
- **RC-35** (production_bug_register.md:1177-1202) is accurate: all five fork sites derive from `get_by_ids` with no
  ORDER BY (checked each, incl. `get_models` for :1251/:5054); the example (`c0ffee02` B, `c0ffee0f` A) is right; it
  qualifies PK order as the observed plan. Its evidence line says the goldens were generated with `get_by_ids`
  answering in PK order, i.e. they prove the fork code's result given PK rows, not MySQL's row order - stated, not
  overstated.
- `TestTenantOrderIsTheForks` runs the real registry through the spy and covers F1-F4, F7a, F7b.

## Tests touched

gateway_test.go `TestRegisterValidates` ("duplicate tenant" row, accepted unsorted), route_test.go
`TestTenantOrderIsTheForks` (new), golden_test.go `assertFrame` + `throughWorker` (2 cases), test_canonical_query.py
`retrieve()`, `test_valid_text_and_vision`, `test_refusals` (2 rows), `test_t2_tenant_order_follows_the_dataset_ids`
(new), q1_retrieval_goldens.json (2 cases).

## Verdict

SHIP WITH FIXES. F1 is the only contract-level fix (the wire doc contradicts the enforced rule); F2 and F3 are prose.
No code change needed; no re-review round needed for doc-only fixes beyond a diff check.
