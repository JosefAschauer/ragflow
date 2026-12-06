# PLAN re-review of the three U0-S CHANGED rows (2026-12-06)

PLAN §3 U0 exit check: a changed slot row returns the plan to review before U1. U0-S (`u0_revendor_20261206/slot_recheck.md`
on `u0/revendor`, DESIGN §5.1) found 3 CHANGED rows between the plan's pin `55f918263` and the U0 target `de13f98db`:
R3, R20 (PLAN §1 / D7, dataset delete) and U6 (`u4_design.md` §2, the remint GC). This file records the lead's
reading, the text changes, and the review.

## 1. Facts checked in this session

- **Fork diff, `dataset_api_service.py`** (`git diff 55f918263 de13f98db`): inside `_drop_dataset_vision_collections`
  only the legacy shared-collection block changed (`index_exist` → `index_exist_strict`; the `except` now appends
  "Vision points of dataset … were not removed (…)"; `8da920188`, inv 318). The error reaches the caller's list;
  with any row deleted the answer is still a success with at most five errors (`:720-727`). The same commit adds
  `_compiled_index_for_delete` and moves six compiled-index delete sites to it (`delete_skills`, `delete_skill`,
  `delete_nav`, `delete_nav_node`, `generate_nav`, `clear_wiki`); none of them is a slot row. The generation list-and-drop branch
  has no hunk: it already appended its errors at `55f918263` and still names the sweep. The function still runs
  after the row delete (`:701`).
- **Go legacy delete** (`prc267/go`): `deleteDataset` calls `forkrun.DropDatasetVision` (`crud.go`, before the row
  transaction) → `Client.DropDatasetVision` → `DeleteLegacyDatasetPoints` (`vision_lifecycle.go`), whose
  `CollectionExists` (`vision.go:39`) returns a transport error, a non-2xx (`StatusError`, `connector.go:120`) and a
  missing `exists` flag as errors. Any error fails the delete with the rows intact.
- **Fork diff, remint GC** (`task_handler.py`, `e59340677`, inv 318): `gc_present =
  probe_group_gc_indexes(..., vision_generation=vision_stamp)` before the first GROUP delete; both GC calls take
  `present=gc_present`. U0 vendor coordinates: `task_handler.py:920-923,930`; `artifact_enrichment.py:1870-1875`
  (probe; names at `:1876`, strict call `:1877`), `:1915-1919` (`present[index_nm]` lookup, `continue` on
  `False`).
- `probe_group_gc_indexes` and `gc_stale_group_points` build the names from the same `vision_generation`. A
  probe-only generation change raises `KeyError` at `present[index_nm]`. A change of `vision_stamp` for the whole
  block makes the probe answer `False` for an absent collection, and the vision GC is skipped with no error and
  no search.
- `trace_lock_and_prod_bump.md:72` ("vision collections are dropped only by `_drop_dataset_vision_collections` …
  and by the sweep") still holds at `de13f98db`.
- `u0/revendor` has no commit touching this directory since the merge base `b20d77cfc`.

## 2. Reading and changes

| Row | Decision changed? | Text change |
|---|---|---|
| R3 / R20 (D7) | no: Go's legacy delete is stricter than prod's (it fails the delete before the commit; prod reports after) | D7: the sweep parenthesis now says prod reports the drop error too; a new bullet records the legacy-delete comparison |
| U6 (u4 §2) | no: the GC still names the task's generation | the row is split: the strict probe is its own generation-consuming row (it gates the vision GC), the GC row gains `present=`; Q4 gains the probe cell and its mutant |

Binding on the `prc267/go` rebase onto U0 (in addition to handover 06n item 3): the enrich double's
`index_exist_strict` journals the asked name; Q4's probe cell and the both-calls mutant.

## 3. Review

sol r1 (`review_sol_u0s_rereview_r1.md`): **APPROVE WITH CHANGES**; no decision of D1-D7 changes. F1-F4 (all Low,
text) verified against the code and applied:
- F1: prod's error goes into a list and can be cut off behind a success answer;
- F2: the probe coordinates are `:1876-1877`, the span runs to `:1919`;
- F3: `:930` is `task_handler.py`;
- F4: the other `8da920188` delete sites are named.

Impact (reviewer): `forkrun.DropDatasetVision` has three callers, dataset delete (`crud.go:602`) and user delete
(`user_delete.go:455,471`). All three run before their row transaction, and an error stops the delete.

Recorded, not a regression: Go skips the legacy delete for a dataset without a fork profile or vision store
(`purge.go:293-301`), while prod gates only on `DOC_ENGINE_QDRANT`.

The PLAN's U0 exit check is closed for these rows. U1 can start, subject to the rebase conditions above.
