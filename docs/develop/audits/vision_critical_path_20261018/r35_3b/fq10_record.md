# 3b slice F-Q-10: `/retrieval` tenants in the fork's order (record, 2026-10-28)

Design `fq10_design.md` with the r1 amendments (`review_fq10_design_r1.md`, gpt-6-astra). Worktree
`/home/jo/rf/ragflow_go-fq10`, branch `slice/fq10` (not live-mounted).

## Hard facts (verified this session)

- Fork `5f8f78522` (read-only): `chunk_api.py:552` and `dialog_service.py:1251, 4716, 4840, 5054` all compute
  `list(dict.fromkeys(kb.tenant_id for kb in kbs))` over `KnowledgebaseService.get_by_ids(...)` (`WHERE id IN (...)`,
  no ORDER BY, `common_service.py:322-333`). The comment "request order" is wrong: register RC-35.
- The fork-generated golden confirms the rule: with KB2 (tenant B, `c0ffee02…`) and the new KBA2 (tenant A,
  `c0ffee0f…`) at equal scores, the vendored route answers tenant B's hit (`b1`) before tenant A's (`a2c1`) for both
  request orders.

## Impact checked

- `distinctSorted` callers (codegraph): `route.go:500` (changed), `route.go:904`, `models.go:488, :492` (id sets,
  still sorted; `distinctSorted` now sorts `distinctInOrder`'s output). The test caller `golden_test.go:835` now
  derives the fork's order.
- `Delegation.TenantIDs` writers: the retrieval route (`route.go:616`, now the fork's order) and answer mode
  (`service/chat_fork.go:166-181`, still sorted, which the relaxed registry accepts); the registry reads it for
  membership and derived collection names only.
- Worker: `read_request` is the only reader of the retrieve frame's order; answer mode's `bound`
  (`canonical_answer.py`) keeps its own sorted check and is unchanged. `read_kbs` (shared) is unchanged.

## Change

- Go `route.go`: `tenantIDs = distinctInOrder(tenantIDs)` over the id-sorted rows; `store.go`: `distinctInOrder`
  (first appearance), `distinctSorted` reuses it.
- Go `registry.go`: tenant ids must be valid and distinct (any order); doc comment of `Delegation.TenantIDs`.
- Worker `canonical_query.py` `read_request`: after `read_kbs`, `tenant_ids` must equal
  `dict.fromkeys(kb tenant over the kbs sorted by id)`, else `tenant_order` (also refuses duplicates).
  `QUERY.md` states the rule.
- Goldens: generator and fake gateway gain KBA2 / D4 and flag `tenant_a2` (one text point `a2c1`, added only for the
  flag, so no other case changes); two cases "T2 equal scores, tenant B's dataset id first (F-Q-10)" and "…, request
  order reversed" (tie scores). Regenerated: 242 cases (240 + 2), the only other change is the old tie case's note;
  `world.datasets/documents` and `id_map` gain KBA2/D4. Stale "request order" notes in the generator docstring fixed.
- Lab notes corrected: `revendor_r34_enumeration.md:346`, `revendor_r34_core_copies.md:135, :155`.

## Shape table and pins

| # | shape | expected | pin |
|---|---|---|---|
| F1 | [KBA2:A, KB2:B] | [B, A] | `TestTenantOrderIsTheForks`, golden "…dataset id first" (Go runner, real registry; worker replay) |
| F2 | [KB2:B, KBA2:A] | [B, A] | same, "request order reversed" |
| F3 | [KBA2:A, KB1:A] | [A] | `TestTenantOrderIsTheForks/one tenant` |
| F4 | [KB2:B, KB1:A] | [A, B] | `…/id order equals the sort`, goldens "T2 order reversed" |
| F7a | [KBA2:A, KB2:B, KB1:A] | [A, B] | `…/interleaved tenants` |
| F7b | [KB2, KBA2, KB2] | [B, A] | `…/duplicated dataset id` |
| F7c | answer mode registers sorted tenants | accepted | existing chat_fork tests (unchanged, green) |
| R1 | registry [TB, TA] | registered | `TestRegisterValidates` |
| R2 | registry [TA, TB, TA] | refused | `TestRegisterValidates` "duplicate tenant" |
| S1 | worker [TB, TA], kbs KBA2+KB2 in either order | accepted | `RequestTests.test_valid_text_and_vision` |
| S1' | worker [TB, TA], kbs KB2+KB1 | `tenant_order` | `test_refusals` |
| S1'' | worker [TA, TB], kbs KB2+KBA2 | `tenant_order` | `test_refusals` |
| S2 | worker [TA, TA] | `tenant_order` | `test_refusals` |
| S3 | worker [TA, TB], only A's kb | `tenant_ids` | `test_refusals` (unchanged) |

Mutants (`scratchpad/mut/`, mounted over the worktree file):

| mutant | killed by |
|---|---|
| m1 Go keeps the sort | goldens F1/F2, `TestTenantOrderIsTheForks` F1/F2 |
| m2 Go uses request order | golden "T2 order reversed", F1, F4 |
| m3 adjacent-only dedup | `…/interleaved tenants` |
| m4 registry keeps the ascending check | `TestRegisterValidates`, goldens, F1 |
| m5 registry drops the duplicate check | **equivalent**: a repeated tenant derives its collection names twice and `registry.go:232` refuses it ("derived collection names collide"); the explicit check stays for a truthful error |
| p1 worker keeps the sorted check | S1, `test_refusals`, worker golden replay |
| p2 worker drops the check | `test_refusals` (3 rows) |
| p3 worker derives over the frame order | S1, `test_refusals`, worker golden replay, `test_t2_two_tenants` |

## Evidence

- `GO_LAB_BUILD=…/build-rc2 bash docker/go-lab-test.sh -count=1 ./internal/forkquery/...`: forkquery, labdata, route,
  worker ok.
- `suite_run.sh <worktree> test_canonical_query test_retrieval_goldens`: Ran 74, OK (skipped=1).
- `pyright --project vision_sidecar/pyrightconfig.lab.json` (worktree, `.runtime` linked for the run): 0 errors.
- `python3 -B vision_sidecar/vendor_tool.py verify`: verified true, 1,297 files; no `.pyc` in the tree.
- No vendored file changed.
