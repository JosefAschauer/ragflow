# Handover R66: P5 blocked on the visual-graph refusal; next the D25 VG follow-up slice (written 2026-11-05)

Supersedes R65. The lab is in its pre-P5 state (run record `artifact_enrichment/p5/run.md`): lab binary `b1c433c1…`,
vendor fork `22bb64331`, `chat_model: stub`, no cap, TCM profile equal to `p5/profile_before.json`, 0 enrichment rows.

## Next
1. **VG follow-up slice** (operator 2026-11-05, decision D25): run the fork's settle-time visual-graph build as a
   lab follow-up (sidecar runs fork code, Go the only applier), modelled on the enrichment follow-up (S1-S6), and fix
   the `source_name` refusal of WebDAV path names (doc `1d68adfb…`). Order: enumeration
   `artifact_enrichment/p5/vg_followup_enumeration.md` → codex review (TIER complex) → design → review →
   implement → review → deploy. Facts: 314,126 of 355,876 TCM text points carry `visual_graph_kwd`; the re-parse
   purge deletes them.
2. **P5 again from A0** after the slice is deployed: new backups (the `*_pre_p5` set then describes a stale state),
   re-run `p5/baseline/run_retrieval.sh`, add an admission check to A0 (a dry admission of all 55 documents) before
   the dataset update. Re-parse in batches; a refused batch changes nothing.

## Carried over
- Qdrant snapshots `*-2026-11-05-02-29-*` (r36) and `*-2026-11-05-09-23-*` (P5) inside qdrant-go: the operator agreed
  to delete them after P5; the P5 ones also exist downloaded in `ragflow-go-lab/backups/qdrant_20261105_pre_p5/`.
- Everything under "Open from r36" and "Still open" in `handover_r65_after_r36.md`.
