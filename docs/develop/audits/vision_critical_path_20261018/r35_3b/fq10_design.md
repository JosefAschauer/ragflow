# 3b slice F-Q-10: `/retrieval` tenants in the fork's order (design, 2026-10-27)

Enumeration row `revendor_r34_enumeration.md:346` (inv-180 F-Q-10); defect `fork_defects_for_production.md:333`.

## Hard facts (verified this session)

- Fork `api/apps/restful_apis/chunk_api.py` at `9b5b74784`: `kbs = KnowledgebaseService.get_by_ids(kb_ids)` (~:442)
  and `tenant_ids = list(dict.fromkeys(kb.tenant_id for kb in kbs))` (:550, comment "request order, not hash
  order"). `get_by_ids` is `WHERE id IN (...)` without ORDER BY (`api/db/services/common_service.py:322-333`); the
  lab harness records it in primary-key order, as lab MySQL 8.4.5 and production MySQL answer it (EXPLAIN range on
  PRIMARY; `vision_sidecar/harness/gen_retrieval_goldens.py:853-856`, `fx_get_by_ids` sorts the ids). So the
  fork's tenant order is **first appearance over the datasets in id order**, not request order and not sorted.
- Go `internal/forkquery/route/route.go`: rows sorted by id (:346, "get_by_ids answers one row per id in
  primary-key order"), then `tenantIDs = distinctSorted(tenantIDs)` (:500; `store.go:279-290` dedups **and sorts**).
- Sidecar worker `vision_sidecar/canonical_query.py` `read_request` (:243-244) refuses a frame whose `tenant_ids`
  is not `sorted(set(tenants))` (`BoundaryError("tenant_order")`); `read_kbs` (:320-321) checks the tenant set
  equals the kbs' tenants. The worker passes the list on unchanged (:378, :635, :652).
- Pins that encode the sort: Go `golden_test.go:835-836` (`frame.TenantIDs == distinctSorted(tenants)`, `tenants`
  built in request order at :809-817); sidecar `test_canonical_query.py:298` (`[TB, TA]` → `tenant_order`).
- The sidecar is bind-mounted live into the lab app containers: no RUNNING ingestion before editing; the worker
  re-reads the module only on restart (r35 notes).

## Impact checked

- `codegraph callers distinctSorted`: `route.go:500` (tenants), `:904` (`DocumentsInDatasets` ids, a set → keep
  sorted), `models.go:488, :492` (instance/provider id sets → keep sorted), `golden_test.go:835`. Only :500 changes.
- Consumers of `frame.TenantIDs` in the worker: `read_request`, the binding (:378, tenant membership at :526),
  `settings.retriever.retrieval(...)` (:635) and `retrieval_by_children` (:652). Order reaches the fork's search,
  whose multi-tenant merge breaks score ties by tenant order (`revendor_r34_core_copies.md:135`, case "T2 with equal
  scores across tenants").

## Design

1. Go `route.go:496-500`: tenants are distinct in the id-sorted row order (`distinctInOrder`, a private helper
   beside `distinctSorted`); the comment states the fork's rule (first appearance over the datasets in
   primary-key order).
2. Sidecar `read_request`: refuse only duplicates (`len(set(tenants)) != len(tenants)` → `tenant_ids`); the order
   is the fork's, so it is not re-checked. Remove `BoundaryError("tenant_order")`. `read_kbs` keeps the set check.
3. Pins: Go golden expectation = distinct tenants over the request's datasets **sorted by id**; sidecar test row
   :298 becomes "duplicate tenants → `tenant_ids`" plus an accepted `[TB, TA]` frame whose kbs are in id order with
   TB's kb first.
4. A Go route cell where id order and tenant sort disagree (KB1 of tenant B, KB2 of tenant A → `[B, A]`), and the
   reverse request order of the same datasets gives the same `[B, A]`.

## Shape table

| # | request datasets (id: tenant) | expected `tenant_ids` |
|---|---|---|
| F1 | [KB1: B, KB2: A] | [B, A] |
| F2 | [KB2: A, KB1: B] (request order reversed) | [B, A] |
| F3 | [KB1: A, KB2: A] | [A] |
| F4 | [KB1: A, KB2: B] | [A, B] |
| S1 | worker frame `[B, A]`, kbs B's first | accepted |
| S2 | worker frame `[A, A]` | `tenant_ids` refusal |
| S3 | worker frame `[A]`, kbs of A and B | `tenant_ids` refusal (set check, unchanged) |

Mutants: Go keeps the sort (F1, F2 fail); Go uses request order (F2 fails); worker keeps the sorted check (S1
fails); worker drops the duplicate check (S2 fails).

## Verification

Go: `bash docker/go-lab-test.sh -count=1 ./internal/forkquery/...` (build-rc2). Sidecar: named files only, never a
host pytest over `vision_sidecar/` — `python3 -B -m pytest vision_sidecar/test_canonical_query.py` on the host if the
offline boundary checks allow it, else the lab-image unittest run per `vision_sidecar/README.md`; then
`python3 -B vision_sidecar/vendor_tool.py verify`. Goldens: `q1_retrieval_goldens.json` unchanged (the frame
order already equals the fork's in every recorded case, since no recorded case has id order ≠ tenant sort — to be
confirmed by the run). Register: none (lab parity).

## Amendments after review r1 (`review_fq10_design_r1.md`, gpt-6-astra, SHIP WITH FIXES; all verified)

1. (F1, High) The delegation registry refuses tenant ids that are not strictly ascending
   (`internal/forkquery/registry.go:184-186`, doc `:43-45`, pin `gateway_test.go:1858`), and `route.go:616`
   registers the same slice it sends. Decision: relax the registry to "valid and distinct" (the registry checks
   membership only; answer mode `service/chat_fork.go:166-181` keeps sorting and stays valid), update its doc
   comment and the "unsorted tenants" pin; add a route cell that runs the real registry.
2. (F2) `vision_sidecar/QUERY.md:53` states the contract: "distinct, first appearance over the kbs in id order".
3. (F3, F4) The worker checks the exact rule instead of dropping the check:
   `tenants == list(dict.fromkeys(kb tenant over kbs sorted by id))`, keeping `BoundaryError("tenant_order")`
   (it already sorts kbs by id, `canonical_query.py:344`). Row `test_canonical_query.py:298` stays a
   `tenant_order` refusal; S1 is defined by id order.
4. (F5) No recorded golden distinguishes the rules (every multi-tenant case uses {KB1/A, KB2/B}). Add a tenant-A text
   KB whose id sorts above `c0ffee02` and one tie-score golden case over it (fork-generated); it also serves S1 and
   the Go route cell.
5. (F6) S3 becomes `[A, B]` with only A's kbs (existing row :299).
6. (F7) Cells added: `[KB1:B, KB2:A, KB3:B]` → `[B, A]` (kills an adjacent-only dedup); a request with a duplicated
   dataset id; answer mode still registers.
7. (F8) The fork's inv-180 comment ("request order") and `revendor_r34_enumeration.md:346`,
   `revendor_r34_core_copies.md:135, :155` are wrong: production uses PK order (no ORDER BY). Register entry
   (stated contract vs behaviour; production decides between request order and a corrected comment); fix the two
   lab notes. core_copies:155 is also wrong that the Go runner does not check order (`golden_test.go:835` does).
8. (F9) "PK order" is the observed plan, not an SQL guarantee; ids are lowercase hex, so byte order and the
   collation agree. Recorded.

Status: implementation deferred to its own session (TIER complex: Go route + registry + worker + fork-generated
golden + register entry).
