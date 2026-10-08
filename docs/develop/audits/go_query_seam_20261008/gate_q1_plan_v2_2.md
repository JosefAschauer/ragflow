# Gate Q1 — plan v2.2: amendments after the round-3 verification (2026-10-08)

Applies on top of `gate_q1_plan_v2.md` + `gate_q1_plan_v2_1.md`; review `review_gate_q1_plan_v2_1.md` (SHIP WITH
FIXES; Q-N1–Q-N5, R3/R11 partial, R2 pending a commit). Each item replaces the v2.1 text it names.

## R2 — committed
`KnowledgebaseDAO.Accessible` and the two lookups follow the fork's rule in `eb8371ff0` (L29 in the rebase prompt;
26 packages ok; three mutations fail). Q1's invariant is renumbered **L30**; Gate F's becomes **L31**.

## `meta_data_filter` — one table (Q-N1, Q-N2; replaces v2.1 "meta_data_filter")
Evaluated in the Go shell at the fork's position (`chunk_api.py:445-466`: only when `metadata_condition` is absent
from the request fields). Goldens per row.

| `meta_data_filter` | fork (`metadata_utils.py:220-273`) | lab |
|---|---|---|
| absent, `null`, `{}` (falsy) | no filter (route's `elif not doc_ids` → unrestricted) | same |
| `{"method": "disabled"}` | returns the caller's scope unchanged (unrestricted when no `document_ids`); production dialogs store this | same (mirrored; **not** a defect) |
| `manual` | filters through the doc-meta store | refused by name (doc-meta store not in Q1; 0 production dialogs) |
| `auto`, `semi_auto` | needs a chat model | refused by name (Q3) |
| unknown or missing `method` in a truthy dict | falls through, returns `[]`; the route then retrieves with `doc_id` match-any `[]` → empty answer | refused by name (F-Q-11: a silent empty answer is a defect, not a working function) |

## Usage accounting (Q-N3; replaces v2.1 "Q1-3 Delegation — usage accounting")
The fork records usage only in `encode_visual_query`, `score_visual_query_images` and `score_multimodal` (and
`describe*`), only when the model config carries a legacy `tenant_llm` integer `id` and, for the visual encode, the
factory is not `Builtin` (`llm_service.py:224-236, 297-332`); text `encode_queries` and text `similarity` record
nothing. Provider-instance configs carry no `id` ("upstream dropped per-row counters", `llm_service.py:226-227`). The
lab resolves only provider-instance refs (legacy refs are refused by name since Gate V), so the fork itself would
record nothing for every config Q1 admits; the lab mirrors that: no usage writes in Q1, pinned by a test that a
delegated config has no `id` and that the three counting call sites are the only ones (vendored source pin). If
legacy refs are admitted later, Go becomes the single writer for exactly those call sites.

## Goldens — auth fixture (Q-N4; extends v2.1 "Goldens")
The Quart test-client generator replaces the vendored app's request loader (`api/apps/__init__.py:151-230`, the
`login_required` user lookup) with a fixture that sets the current user and tenant without MySQL, recorded as a
generator adapter; the route body and every decorator above it otherwise run unchanged. A golden for the
unauthenticated case is produced by the fixture returning no user.

## Fork defects (Q-N5)
F-Q-4, F-Q-8, F-Q-9, F-Q-10 and F-Q-11 are entered in `../fork_defects_for_production.md` with this revision.

## Verdict sought
Slices Q1-a2 and Q1-b may start on this text; Q1-d (Go shell) depends on the table above and the goldens.

## Corrections from the Q1-a2 review (2026-10-08)
- Error mapping: `index_not_found_exception` is caught by the route's own `"not_found"` branch first and answers
  code 102 (`chunk_api.py:599`); the goldens are authoritative over the v2.1 mapping text.
- Order: `kb_ids` keep the request's order; everything built from the dataset rows (e.g. the "Datasets use different
  embedding models: [...]" message, tenant ids) follows the rows' order, which the goldens pin as primary-key order
  (lab MySQL 8.4.5 EXPLAIN: range scan on PRIMARY; production's order not observed).
- Refused fields: the goldens record the fork's answer; Q1-d asserts them through an explicit deviation table (lab
  refusal at the fork's position), not pair-equality.
