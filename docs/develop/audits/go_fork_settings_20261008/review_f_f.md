# Review of Gate F-f (vision write-time rules) — uncommitted diff on b18cd988f (2026-10-11)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified against the code by the codex-code-reviewer agent
(Claude); two findings (4, 8) added by the verifier. Codex output:
`/tmp/claude-1000/-home-jo-rf-ragflow-go/7640e619-4c36-492c-8672-7660fe70647e/scratchpad/codex-ff/codex_ff_7640e619.out`
(exit 0, read-only sandbox, no edits).

Scope: working-tree diff incl. untracked files (`scratchpad/ff/ff.diff`, 2925 lines). Record: `f_f_report.md`.
Contract: `gate_f_plan_v2.md` §F5 + v2.1 (Fence, F5 partial) + v2.2 (store steps, Fence N2/N6) + v2.3 (V22-6,
V22-8); rebase prompt L18, L26, L31, L32; fork `dataset_api_service.py` `update_dataset`,
`_propagate_vision_settings_to_unparsed_documents`, `document_api.py` `_run_sync`.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | internal/service/document/document_ingest.go:135, document_parse.go:111-116 | A re-parse with `delete=true` admits the documents (`PrepareForkReparse` → `AdmitDocuments`, which reads the stored `fork_document_config`, admit.go:191) before the ingest's `enable_vision_rag` is written (after the clear), so L32's "purge only after this run's plan admitted the document" judges a config the run will not use. Scenario: a document opted out (`false`) is re-parsed with `delete=true, enable_vision_rag=true` while its vision model cannot resolve: admission skips the vision checks, the prior output is purged, the run then fails. The record also misstates the fork's order: `_run_sync` writes the toggle in `update_by_id` *before* `_delete_document_indexes_for_reparse` (document_api.py:1627-1636), not after the clear. | Overlay the request's toggle on the document config admission judges; write it after admission passes and before the clear (the fork's update-then-delete order), so a refused admission changes no document; correct the report/ledger wording; pin that admission sees the toggled config. | VERIFIED |
| 2 | Low | internal/service/dataset/fork_vision_settings.go:197-204 | The store steps (drop, sparse wipe, quantization) run before pass 2 re-answers the update's ordinary refusals (name uniqueness, embedding availability, re-verify, `fork_vision_settings_concurrent`, propagation), so state that changed after pass 1 refuses the update after an irreversible step. Scenario: rename + `vision_sparse_mode` change; another dataset takes the name between pass 1 and pass 2: the dataset's sparse vectors are wiped, the update answers "name already exists", config and record still say the old sparse mode; nothing in the run compares the collection's real state (no consumer of `InspectVisionCollection` in forkrun), so retrieval silently loses the sparse signal until the user happens to retry the same change. This is the window plan v2.2 accepts verbatim ("The window between a store step and the config transaction (the fork has it too) is recorded; … a retry completes it") and deviation 7 records; pass 1 answered every refusal on the state it saw. Contract-conformant; listed for the consequence, not as a blocker. | Optional narrowing: re-run pass 1 under the lock (on the held context) immediately before the steps. Do not move the Qdrant calls into pass 2's `FOR UPDATE` transaction (row locks held across network I/O). Make the refusal text after a completed step say the step ran and the change must be retried. | VERIFIED (accepted by plan v2.2) |
| 3 | Medium | internal/forksettings/vision.go:57 (with fork_vision_settings.go:113, :284) | The record is computed from the dataset config alone, but the run computes its settings from `effective_vision_config`, where a dataset key that is `null` does not win (canonical_plan.py:314-316). Scenario: `{"parser_config":{"ext":{"vision_quantization":null}}}` (ext is flattened without re-validation, v2.1) on an int8 vision dataset with chunks: the route quantizes the collection to `none` and records `none`; parsed documents keep `int8` in their snapshots, so their next run asks for `int8` and fails `VisionSettingsMismatch`. The route admitted a change the run then refuses by name. | Refuse (or normalise) a `null` for a recorded vision key on a vision dataset, or compute the admission on the same effective config the run uses; pin the null case. | VERIFIED |
| 4 | Medium | internal/service/dataset/fork_vision_settings.go:255 | The empty-collection drop is decided on `kb.ChunkNum == 0`, but the counter that keeps it non-zero is written best-effort: `docStateUpdater.apply` logs a failed `ApplyDocCounts` and the task still completes (doc_state.go:46-48, :78-80; fork_document.go:224). Scenario: a vision document completes, its counts write fails, the task is COMPLETED with chunk_num 0; the next vision-setting change (no active task, chunk count 0, record differs) drops the per-dataset collection with that document's vision points. | Decide the drop on the collection's content under the lock (count the dataset's points in the per-dataset collection = 0), keeping chunk_num as the fork guard's input only; pin with chunk_num 0 and points present. | VERIFIED (code path); failure needs a counts-write error |
| 5 | Low | internal/service/document/document_ingest.go:109-121 | `run=1, delete=false` skips COMPLETED documents (upstream Go) and returns success without writing the accepted `enable_vision_rag`; the fork writes the toggle for every document the loop reaches. Deviation 10 records only the active-task skip. | Write the toggle for skipped completed documents, or record the deviation alongside deviation 10. | VERIFIED |
| 6 | Low | internal/ingestion/forkrun/sidecar.go:179-194 | A stale vision run (read generation G before a committed change) meets `earlySettingsCheck`'s `VisionSettingsMismatch` before the tenant lock and never reaches the fence, so it fails with the mismatch text instead of the contracted `ErrSettingsChanged` "…re-run". No write escapes; only the named failure differs. `TestIndexFencesASettingsChange` uses text-only attempts. | Compare the generation also before `earlySettingsCheck` (still re-checked under the lock), or map the mismatch to `ErrSettingsChanged` when the generation moved; add a vision-attempt fence case. | VERIFIED |
| 7 | Low | internal/service/dataset/fork_vision_settings_integration_test.go:129-133 | The sparse-wipe case runs on an empty collection with no legacy collection, and asserts only the record: a `DeleteSparseVectorsByDataset` that deletes nothing, or a wipe that hits another dataset's points, passes. The real-Qdrant legacy wipe path is never exercised. | Insert points with sparse vectors for this and another dataset (per-dataset and legacy collections), assert removal for this dataset only. | VERIFIED |
| 8 | Low | internal/service/dataset/fork_vision_settings.go:278-279 with deviation 1 | Because the F13 rewrite of `tenant_vision_retrieval_id` counts as a vision change, a `parser_config`-bearing save (the fork settings page echoes the whole config on every save; a request without `parser_config` sets `next = stored` and is unaffected) of an imported vision dataset with chunks, an existing per-dataset collection and no record answers `fork_vision_settings_unrecorded`, and nothing writes the record for it later (the gateway refuses unrecorded collections), so every settings-page save of such a dataset is refused. Whether any lab dataset is in this state is not counted (report: "not counted here"). | Count the state in the lab dump before deploy; if present, exclude a rewrite-only change from the record rule (no store step, no record change) or give the state a healing path. | SUSPECTED (depends on lab data) |

## Verified clean

- Lock identity: the route's key is `forkrun.IndexLockKey(forkrun.TenantCollection(kb.TenantID))` =
  `forkindex_ragflow_<tenant>`, the key `newForkRunner`'s `CollectionLock` builds for `attempt.Collection` (runner.go
  uses `TenantCollection(scope.TenantID)` for every range); Kvrocks owner tokens are per-lock UUIDs (redis.go:910), so
  the route never releases an index call's lock. Try-acquire uses `SettingsLockWait` (5 s), not `IndexBudget`.
- Refusals before side effects in the uncontended path: pass 1 is one transaction that rolls back on `forkVisionPending`;
  syncer publish and pagerank run only after a committed pass; V22-8 runs before the lock and again under it.
- Store steps: `CollectionExists` is called before each per-dataset and legacy step; absent = done; quantization only on
  the per-dataset collection (fork parity, dataset_api_service.py:705-716); `DropVisionCollection` and
  `SetVisionQuantization` are idempotent (vision.go:163-197); any failure returns before pass 2.
- Locked re-plan: pass 2 recomputes the decision on the `FOR UPDATE` profile and knowledgebase rows and compares change
  and chunk-count zero-ness; record and generation written in the same transaction.
- Fence: the generation comes from the same `Profile` row read that supplies `kb_parser_config` (runner.go:205), the
  document config is read after it (:225), so any commit between the two reads leaves the run on the old generation;
  compared right after the tenant lock, before `newGateway`, for text-only and vision attempts; a nil reader fails
  closed; a missing profile is an error. No other `IndexAttempt` constructor exists outside tests.
- L18 order: Kvrocks lock before any row lock; the index side also takes Kvrocks first; no writer waits on Kvrocks
  while holding a row lock.
- Propagation: change-only rule against the pre-update config, `chunk_num` / `progress > 0` skip as the fork; with
  V22-8 the Go progress convention selects the same documents.
- Schema start check: `requireForkSettingsBackfill` refuses a profile table without the column; no marker bump is right
  (no backfill).
- `enable_vision_rag` non-boolean (incl. null) answers 101 before any document read; the handler keeps it raw (pinned).
- Two passes on one request: `work := forksettings.CopyConfig(req)` per pass and `ApplyDatasetExt` only reads `ext`
  (deep-copies its values into `work`, dataset.go:24-31), so pass 2 sees the same request as pass 1.
- Not verified: whether `CountActiveByDatasetID` counts the latest task per document or any active row (either is the
  safe direction for V22-8).

## Tests touched

Not run by this review (read-only). The implementer reports the unit tier green and 40/40 mutants killed; the pins above
do not cover findings 1-4 (admission with the toggle, a refusal after the steps, a null vision key, chunk_num 0 with
points present).

Note: during the review `tools/golabinfra/{main.go,main_test.go,topology.json}` and
`docs/develop/go_lab_infrastructure_2026-10-02.md` became modified (mtimes 07:50-07:51); Codex ran read-only and
reported no edits, so these come from another session and are outside this diff.

## Verdict

SHIP WITH FIXES — fix 1, 3 and 4 before commit (1 breaks L32; 3 admits a change the run then refuses; 4 can drop a
completed document's vision points); 2 and 5-8 may be recorded or fixed in the same round (count the lab state for 8
before deploy). Codex's own verdict was DO NOT SHIP, resting on its items 1-3 rated High; the verifier rates 2 Low
(the window plan v2.2 accepts) and 3 Medium (needs a `null` through the unvalidated `ext` path).
