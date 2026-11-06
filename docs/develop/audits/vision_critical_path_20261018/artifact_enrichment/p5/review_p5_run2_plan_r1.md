# Review r1: P5 run 2 plan (`p5_run2_plan.md`)

Reviewer: codex gpt-6.1-sol (profile: default), TIER regular, round 1 of 2; every finding re-verified against the
code by the Claude reviewer agent; findings 3-4 added by it. Read-only: no lab contact, tree unchanged.

## Impact checked

| Symbol | Tool | Callers / writers / readers |
|---|---|---|
| `dao.Due`, `completedAfter` | codegraph callers, read | sweep `dataset` (fork_visual_graph.go:257); `ArmBuild` evidence check (visual_graph_ledger.go:325) |
| `dao.ArmBuild`, `EndBuild` | codegraph callers | sweep build path only (`vgArmEnd`/snapshot); success published only on an unchanged purge token (visual_graph_ledger.go:374-381) |
| `startForkVisualGraphSweep` | read | `Ingestor.start` (ingestion_service.go:294); returns at once when the flag is off (fork_visual_graph.go:104) |
| `visualGraphGateSQL` | read | `visualGraphGateRows` -> `pass`, build re-check |
| `BumpPurgeTokenUnderFence` | codegraph callers | `EnginePurger.PurgeDocument` (purge.go:109), dataset delete (crud.go:525); not flag-gated |
| `PurgeDocument` | grep (method values) | `Guard.Purge` (purge.go:486; API re-parse document_parse.go:471, deletes, user delete, connector, doc update), runner prior-run purge (runner.go:309), purge sweep (fork_document.go:387) |
| `PrepareForkReparseWith`, `admitGuarded`, `AdmitDocumentsWith` | codegraph callers, read | `DocumentService.Ingest` (document_ingest.go:142) before any clear; refusal releases the guard (document_reparse.go:43-47) |
| `DatasetParserConfigBlock`, `mergeParserConfig` | read | dataset update -> `UpdateForkDataset`; S6 markers `markDatasetEnrichmentDue` (fork_vision_settings.go:482), propagation (:504), VG due mark only on visual_graph_* change (fork_routes.go:518) |
| `MarkEnrichmentDue`, `ResolveMarker`, capped sweep | read | dataset update, document update; capped rows re-published only when `CapUsed < cap` (enrichment.go:593) |

## Findings

1. UNIT: step 4, refusal rollback. VERDICT: defect, Medium, VERIFIED.
   REASON: reverting the dataset update through the API does not restore the pre-update ledger: the revert changes
   the enrichment model back and so writes 55 fresh S6 markers in the same transaction; propagation into
   `fork_document_config` is not covered by the profile diff.
   EVIDENCE: plan:58; fork_vision_settings.go:471, 482-490 (markers on any enrichment-key change), :504
   (propagation to unparsed documents); run.md:42 (run 1 deleted its 55 markers by hand).
   SCOPE: the plan's rollback text: delete the S6 markers (none before), check `fork_document_config` of documents
   with `chunk_num` 0 / progress <= 0, before the ingestor starts.

2. UNIT: step 2 (flag on after step 5) with retained P5 step 5. VERDICT: defect, Medium, VERIFIED.
   REASON: the gold-set comparison runs before the post-P5 graph exists, against a `pre_r2` baseline that includes
   TCM's VG neighbours; the purges detach the old graph and retrieval still selects VG for TCM, so step 5 measures
   granularity change and VG loss together, and the final state (after the build) gets only a smoke.
   EVIDENCE: plan:41-43, 48; tcm_grouping_plan.md step 5; qdrant/visual_graph.go:31 (detach);
   forkquery/route/datasets.go:83 (VG selection on `visual_graph_enabled`, independent of the sweep flag).
   SCOPE: plan ordering: repeat the gold-set comparison after the post-P5 build succeeds (keep the early one if wanted).

3. UNIT: step 4, admission probe. VERDICT: defect, Medium, VERIFIED (except the last sentence, SUSPECTED).
   REASON: the first admitted batch commits P5 irreversibly through the API (its purge runs synchronously in the API
   request, `Guard.Purge`), so the probe only protects the first request; and "the admitted documents are already
   re-parsing" is wrong under the retained step 2, which keeps the ingestor stopped through the batches, so they sit
   purged and SCHEDULED while the refusal is investigated.
   EVIDENCE: plan:58-60; document_parse.go:448-471 (admission then purge in the API); document_ingest.go:142;
   tcm_grouping_plan.md step 2 ("stop ... re-parse ... start the ingestor"). SUSPECTED: a dataset-level fix while
   those tasks are SCHEDULED is refused by `refuseActiveForkRuns` (fork_vision_settings.go:229-235, 248) when the
   update is a vision change; not traced for the two P5 keys.
   SCOPE: plan text: state the ingestor decision after a partial admission (start it, or hold with TCM partially
   purged), and that only document-level or code fixes remain once a batch is admitted. Optional: probe admission
   first on a throwaway dataset with TCM's profile and copies of `1d68adfb…`, one PDF and one EPUB.

4. UNIT: step 2 vs the retained revert checklist. VERDICT: defect, Low, VERIFIED (document level).
   REASON: the checklist at the end of P5 step 4 recreates api + ingestor "with the old config"; if that is the
   A0 `service_conf` backup (taken with `visual_graph_sweep: true`), the sweep turns on before step 5, contrary to
   step 2; a backup restore during a partial P5 does the same.
   EVIDENCE: tcm_grouping_plan.md:42-44; plan:40, 45, 48.
   SCOPE: plan text: the restored config keeps `visual_graph_sweep: false` until the planned flag-on.

## Verified clean

- A purge during a running build: the token bump makes `EndBuild` write `superseded` (visual_graph_ledger.go:374-381);
  the build is not interrupted early, it only fails to publish.
- A COMPLETED re-parse makes TCM due (`Due` -> `completedAfter(BuiltThroughMs)`, :244-257); each purge also leaves a
  due marker (:182-185). New evidence resets `ArmBuild`'s retry count, so no build-row reset is needed.
- Gate: enriching = `0 <= progress < 1`, backfilling = any S6 marker (fork_visual_graph.go:188-194). Capped rows end
  at -1 and are re-published only when `CapUsed < cap` (enrichment.go:509, 593), so at cap 0 they never hold the
  gate. (The plan's cite enrichment.go:509 is the sweep selector, not the writer; the claim holds.)
- Flag off: no sweep goroutine (fork_visual_graph.go:104); token bump and detach are unconditional in
  `PurgeDocument` (purge.go:109, 127-131); config comment ingestor_config.go:65-68.
- Admission refusal is all-or-nothing per request, all datasets and documents of the request under one 60 s
  deadline, before any purge (document_reparse.go:43-47, 72-102). Purge or enqueue failures after admission are not
  transactional across the batch.
- Step 3: a body without `parent_child` and `enable_children` skips the RC-119 branch (dataset.go:259-276) and the
  deep merge keeps the stored keys (parser_config.go:278-285); the two-key profile diff is sufficient for the
  dataset-level claim. A body of only the two changed keys would be the minimal form.
- The P5 update changes no `visual_graph_*` key, so it writes no VG due marker (fork_routes.go:518).

## Verdict

OK WITH FIXES (findings 1-4 are plan-text fixes; no code change needed).
