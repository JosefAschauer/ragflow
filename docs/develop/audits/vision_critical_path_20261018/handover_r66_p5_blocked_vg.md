# Handover R66: P5 blocked on the visual-graph refusal; next the D25 VG follow-up slice (written 2026-11-05)

Supersedes R65. The lab is in its pre-P5 state (run record `artifact_enrichment/p5/run.md`): lab binary `b1c433c1…`,
vendor fork `22bb64331`, `chat_model: stub`, no cap, TCM profile equal to `p5/profile_before.json`, 0 enrichment rows.

## Status 2026-11-05 (later)
- **Design done to the review cap:** `artifact_enrichment/p5/vg_followup_design.md`.
  - v1 `cfe7a0ef0`.
  - v2 `9dbccf0ba`, after r1 NEEDS FIXES (`review_vg_design_r1.md`).
  - v3 `58b0c03ad`, after r2 NEEDS FIXES (`review_vg_design_r2.md`; the §6 amendments R2-1 to R2-5 are **unreviewed**).
  - Register RC-116 and RC-117 (`7a4ce93a1`).
- v4 (§7), after the operator-authorised r3 NEEDS FIXES (`review_vg_design_r3.md`); the §7 amendments are **unreviewed**.
- **Waiting on the operator.** Accept v4 with recorded gaps, or run a fourth round on §7 only. Then answer §5:
  - no manual control surface in this slice;
  - the deploy starts a 16 h TCM build automatically, or the sweep stays behind a flag;
  - livelock recorded.
- **Operator answers to §5 (2026-11-05):**
  1. No manual control surface in this slice; it can come later.
  2. The sweep stays behind a flag, off by default. The test starts with a re-parse of one document. The build is
     dataset-wide, so first a one-document throwaway dataset, then one TCM document (16 h build).
     The order of these two steps is my assumption; the operator has not confirmed it.
  3. Livelock accepted: a re-parse during a build aborts it and a fresh build follows.
- **Round 4** (operator-authorised) NEEDS FIXES (`review_vg_design_r4.md`). It is folded as v5 §8, which is
  unreviewed. **Resume from `handover_r67_vg_implement.md`.**
- **After that:** the implementer worktree (`/home/jo/rf/ragflow_go-vg`, plus `codegraph init`), then the diff
  review and the deploy.

## Next
1. **VG follow-up slice** (operator 2026-11-05, decision D25): run the fork's settle-time visual-graph build as a
   lab follow-up (sidecar runs fork code, Go the only applier), modelled on the enrichment follow-up (S1-S6), and fix
   the `source_name` refusal of WebDAV path names (doc `1d68adfb…`). Order: enumeration
   `artifact_enrichment/p5/vg_followup_enumeration.md` → codex review (TIER complex) → design → review →
   implement → review → deploy. Facts: 314,126 of 355,876 TCM text points carry `visual_graph_kwd`, none with a `doc_id`
   (only `source_id`), so the re-parse purge leaves them stale; the fork builds the graph dataset-wide (16.5 h for
   TCM in production, no LLM calls). **Enumeration v2 done** (`e6af8cc86`), codex review r1 NEEDS FIXES (folded),
   r2 READY WITH RECORDED GAPS (`120ae3ab9`, cap reached); operator 2026-11-05 accepted the enumeration with the
   recorded gaps N2, N4, N5. **Next: the design** (one-page states/variants first, codex TIER complex). Design requirements from the enumeration and reviews:
   - D27 (operator): every purge detaches the document from rows owned via `source_id`/`source_doc_ids`/
     `doc_ids_kwd` (solely owned rows deleted, shared rows drop the owner). Single place: `EnginePurger.PurgeDocument`
     (`purge.go:66`), which every lab purge path reaches; this also fixes dataset delete's VG orphans
     (`crud.go:899-912`). Needs a new Qdrant engine primitive (the DocEngine accepts only kb_id/doc_id/id/available_int).
   - A durable "graph due" flag per dataset (RC-113), set on settle and on purge, cleared only by a build started
     after it.
   - A publication fence against republishing purged documents (RC-114, review r2 N1), with a pin.
   - Its own lock: no 16 h hold of the tenant `CollectionLock` (enrich.go:278-310 holds it across the sidecar call).
   - The importer rollback guard `assertNoLabWork` must see a dataset-level VG ledger row (F7).
   - `source_name`: drop the lab's `/` refusal and keep the full name (production parity, `naive.py:1284`); Docling
     writes `Path(name).name` only (`docling_parser.py:1361-1372`). Re-point the "sample refused stage" Go tests.
   - Gaps recorded by r2 (pre-existing, low): N2 (GraphRAG/nav owner rows absent from the table, none in the lab),
     N4 (`chunk_reparse_test.go:172,234`), N5 (`clearParseResults` is also the delete-only clear).
2. **P5 again from A0** after the slice is deployed: new backups (the `*_pre_p5` set then describes a stale state),
   re-run `p5/baseline/run_retrieval.sh`, add an admission check to A0 (a dry admission of all 55 documents) before
   the dataset update. Re-parse in batches; a refused batch changes nothing.

## From the prod session (2026-11-05)
- Evidence-unit RFC (fork `docs/develop/rfc_section_evidence_unit.md`, `fb44e9f4d`) is NOT final: do not port. Codex
  r1-r3 REWORK, review cap reached; r3 corrections listed in its §14, not applied; the operator decides
  accept-with-gaps or r4.
- Register entries RC-109, RC-110 (`4021b9eda`) and RC-111 (`86b3ebf2e`) were committed by the prod session on this
  branch; `git diff` the register before editing it.

## Carried over
- Qdrant snapshots `*-2026-11-05-02-29-*` (r36) and `*-2026-11-05-09-23-*` (P5) inside qdrant-go: the operator agreed
  to delete them after P5; the P5 ones also exist downloaded in `ragflow-go-lab/backups/qdrant_20261105_pre_p5/`.
- Everything under "Open from r36" and "Still open" in `handover_r65_after_r36.md`.
