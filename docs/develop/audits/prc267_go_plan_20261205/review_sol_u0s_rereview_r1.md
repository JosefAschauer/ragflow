# Review: U0-S CHANGED rows PLAN re-review (r1, TIER regular)

Reviewer: codex gpt-6.2-sol (profile: default), findings verified and extended in-model.
Scope: `git diff -- docs/` on `prc267/go` (PLAN.md D7, u4_design.md §2 row + Q4) and the untracked
`u0s_changed_rows_rereview.md`. Read-only; this file is the only write.

## Impact checked

- `forkrun.DropDatasetVision` (`internal/ingestion/forkrun/purge.go:293`), CodeGraph `callers` + `git grep` literal sweep
  (no method values): production callers `deleteDataset` (`internal/service/dataset/crud.go:602`, before the row
  transaction, guard held) and `deleteExternalData` (`internal/admin/user_delete.go:455` owned tenant, `:471` other
  tenants), the latter called at `user_delete.go:154` before the user row transaction (`:160-170`). Tests only otherwise.
  Every path returns the error and stops the delete.
- `Client.DropDatasetVision` (`internal/engine/qdrant/vision_lifecycle.go:198`): only caller is the `VisionLifecycle`
  interface method (`purge.go:28`) via `forkrun.DropDatasetVision`; it drops the per-dataset collection then calls
  `DeleteLegacyDatasetPoints` (`:202`).
- `Client.DeleteLegacyDatasetPoints` (`vision_lifecycle.go:112`): only caller `Client.DropDatasetVision`; returns
  `CollectionExists` errors and `deleteMatching` errors (delete non-2xx, readback failure, "points remain", `:67-91`).
- `Client.CollectionExists` (`internal/engine/qdrant/vision.go:39`): transport error (`connector.go:104-107`), non-2xx
  `StatusError` (`connector.go:120-121`), envelope status != ok, missing `exists` flag (`vision.go:47-49`) are all errors.
  Many readers (35 call sites); unchanged by this diff, no new contract.
- Fork (git show/diff, read-only): `de13f98db:api/apps/services/dataset_api_service.py:575-609` (drop body), `:701`
  (call after `delete_dataset_rows` at `:689`), `:720-727` (response).
- U0 vendor (`/home/jo/rf/ragflow_go-u0/vision_sidecar/vendor/rag/svr/task_executor_refactor/`): `task_handler.py:920`
  probe, `:921-923` GC, `:928-931` member stamps; `artifact_enrichment.py:1870-1877` probe (names `:1876`, strict call
  `:1877`), `:1915-1919` GC presence branch, `:1975` member-stamp `present[text_index]`.

## Findings

### F1
- UNIT: PLAN D7 (new bullet) + rereview §2 R3/R20 row
- VERDICT: correct the claim, decision unchanged. Low. VERIFIED.
- REASON: "reports a failure" overstates prod. `_delete_datasets_sync` appends the message, but when any dataset row
  was deleted it returns `True, {"success_count", "errors": errors[:5]}`; a legacy-points failure can be truncated
  away and the call still reports success. This only strengthens "Go stays the stricter of the two".
- EVIDENCE: `de13f98db:api/apps/services/dataset_api_service.py:720-727`; PLAN.md D7 new bullet.
- SCOPE: wording of the prod comparison in PLAN D7 and the rereview row (e.g. "appends it to the returned errors, a
  partial success capped at five").

### F2
- UNIT: u4_design §2 new probe row + rereview §1
- VERDICT: wrong coordinate. Low. VERIFIED.
- REASON: `artifact_enrichment.py:1874` is a docstring line; the names tuple is `:1876`, the strict call `:1877`. The
  rereview's "`:1870-1875` (probe; names at `:1874`)" has the same error, and its GC span "`:1915-1918`" stops before
  the `continue` at `:1919`.
- EVIDENCE: `grep -n` on the U0 vendor: `1870:def probe_group_gc_indexes`, `1876: names = (...)`,
  `1877: return {... index_exist_strict ...}`, `1918: if not present[index_nm]:`.
- SCOPE: coordinates in u4_design.md §2 row and u0s_changed_rows_rereview.md §1.

### F3
- UNIT: u4_design §2 GC row
- VERDICT: ambiguous coordinate. Low. VERIFIED.
- REASON: "`gc_stale_member_stamps` (`:930`)" follows `artifact_enrichment.py:1917` in the same cell and so reads as
  `artifact_enrichment.py:930`; the `present=gc_present` argument is `task_handler.py:930`.
- EVIDENCE: U0 vendor `task_handler.py:930` `present=gc_present,`.
- SCOPE: that coordinate in u4_design.md §2.

### F4
- UNIT: u0s_changed_rows_rereview.md §1 first bullet
- VERDICT: fact overclaim (record only; no plan decision depends on it). Low. VERIFIED.
- REASON: "Fork diff, `dataset_api_service.py` ... only the legacy shared-collection block ... changed" is false for the
  file: the same `55f918263..de13f98db` diff (48+/8-) also adds `_compiled_index_for_delete` and switches
  `delete_skills`, `delete_skill`, `delete_nav`, `delete_nav_node`, `generate_nav`, `clear_wiki` to it (8da920188).
  True only within `_drop_dataset_vision_collections`. None of those sites is a PLAN/u4 slot row (slot_recheck R3 cites
  only the drop body), so no decision changes.
- EVIDENCE: `git -C /home/jo/rf/ragflow_p1 diff 55f918263 de13f98db -- api/apps/services/dataset_api_service.py`
  hunks `@@ -2538`, `@@ -3989`, `@@ -4081`, `@@ -4450`, `@@ -4484`, `@@ -4746`, `@@ -5965`.
- SCOPE: that bullet ("only ... within `_drop_dataset_vision_collections`").

## Verified clean

- Q1: D1-D7 unchanged. Go's legacy delete fails the dataset delete and the user delete before their row transactions
  on a probe error, a delete error or residual points, on every production caller of `DropDatasetVision`
  (crud.go:602; user_delete.go:455, :471). Prod at `de13f98db` probes strictly after the row delete and appends.
  Go is the stricter one. The generation list-and-drop branch already appended its errors at the pin, so the R20
  parenthesis change ("prod reports it and leaves the collection to the sweep") is accurate.
- Not a regression: Go skips the legacy delete for datasets without a fork profile or without a vision store
  (`purge.go:293-301`) where prod gates only on `DOC_ENGINE_QDRANT`; unchanged by inv 318 and outside this diff.
- Q2: `vision.go:39` and the three error classes are accurate; `8da920188` is the commit of the strict probe.
- Q3: the split row is needed: the probe is a separate consumer of `vision_stamp` (`task_handler.py:920`) and gates the
  vision GC; `gc_stale_member_stamps` reads only `present[text_index]` (`artifact_enrichment.py:1975`), so no third
  generation row. Q4's probe-journal cell plus the both-calls mutant is sufficient: the existing Q4 assertion
  (`touched - {"ragflow_tenant"} == {named}`, prc267 HEAD `test_canonical_enrich.py` ~:1805) still holds when the vision
  GC is skipped, because the GROUP insert names gN; only the probe journal catches it. Probe-only and GC-only mutants
  both raise `KeyError` at `present[index_nm]` (`:1918`). Codex reproduced the three cases with the U0 functions and a
  store double (control probes and searches g7; both-calls g8 skips the vision search; probe-only raises KeyError).
- The rebase precondition is consistent with U0-X: the enrich double gains `index_exist_strict` (u0x_record.md:276).

## Tests touched

None (docs-only diff).

## Verdict

APPROVE WITH CHANGES (F1-F4 are text corrections; no plan decision changes).
