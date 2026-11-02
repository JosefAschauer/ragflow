# Handover: artifact enrichment deployed, acceptance next (written 2026-11-02)

Supersedes `handover_r51_enrichment_merge.md` (its standing constraints still apply).

## Hard facts (verified 2026-11-02)

- Merge `7a03d8884` of `feat/lab-enrichment` (S1–S6) on `spike/go-qdrant-rc1`, deployed 00:26 UTC: binary
  `9f894dacc39d…` in `ragflow-go-lab/build/bin` (previous `ragflow_server.3dd3e.bak`), backup
  `ragflow-go-lab/backups/ragflow_go_20261102_pre_enrichment.sql.gz`, `--migrate` added `fork_enrichment_decision` and
  `document.artifact_enrichment_version`; smoke TCM/Psychology/music 200 × 30 chunks; log scan 0. Ledger entry in
  `go_migration_execution.md`.
- S6 (`artifact_enrichment/s6_backfill_marker_design.md`, `s6_mutation_log.md`): dataset or document config changes
  of `artifact_enrichment_enabled` / `_vlm_model` / `artifact_heading_prefix_enabled` write a per-document marker;
  the ingestor marker pass (own goroutine, 30 s, 100 per pass) plans it and queues the enrichment row. **A dataset
  update that changes an enrichment key now plans every document of the dataset** (one plan each, sequential).
- The VLM call cap counts real model calls only (S6 §4). `enrichment_vlm_call_cap` default as in `design.md` Q6.

## Not verified

- The S4–S6 SQL on MySQL (marker upsert `ON DUPLICATE KEY UPDATE`, `NOT EXISTS` selection, keyset paging, row SQL):
  A1 is the first run. Watch the ingestor log for `fork enrichment` / `marker` warnings.
- Any real `fork-enrich.v1` run; plan cost of a dataset-wide marker set.
- `rebase-invariant-verifier` was not run (ragflow_p1-only agent).

## Next

1. A1 (`design.md` §5, as amended): throwaway fork-profile dataset, enrichment on, no VLM, vision off; one TCM PDF
   with figures/tables and one EPUB; parse; expect enrichment rows 1, groups, stamps; then toggle a key at dataset
   level and see the marker → row path (MySQL check of the S6 SQL). Scan sidecar stderr for `canonical: <code>`.
   Vision-on variant on a second throwaway dataset.
2. A2: VLM sample under cap (`vlm_dry_run` first, stub `adjudication`, cloud only with operator OK).
3. A3: TCM estimate via `vlm_dry_run`; operator approves calls/tokens/cap; then the dataset update with the model
   is the backfill (the marker pass queues every TCM document). Stop rule as §5.
4. Register work (unchanged from r51 step 4): codex review of RC-46..52 solutions; RC-49 EPUB image-drop lab fix
   before any EPUB re-parse that should carry images; RC-52 vs the Go instance-update route.
5. At the next re-vendor: fork `4bc50dfe7` (call cap) collapses the lab wrapper; a version-constant bump needs a
   re-parse or a dataset key round-trip (S6 F8, rebase prompt checklist).
6. Then visual graph.
