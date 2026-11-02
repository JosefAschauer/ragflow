# Handover: enrichment A1 run, operator decisions before A2/A3 (written 2026-11-02)

Supersedes `handover_r52_enrichment_acceptance.md` (its hard facts still apply).

## Hard facts (verified 2026-11-02)

- A1 ran on the deployed binary `9f894dacc39d…`: `artifact_enrichment/acceptance/acceptance.md` (script
  `a1_accept.sh`, evidence `run_*`). Every check passed on the Docling run except the vision-on criterion "no Jina
  encode in the enrichment window" (65 text encodes, 0 image encodes; decision 3 below). The S4–S6 SQL ran on MySQL
  (marker upsert/re-arm, `NOT EXISTS` selection, pass delete, row create, purge widening). All throwaway datasets and
  the temporary token are deleted.
- Grouping happens only for PDFs parsed with **Docling** at **`chunk_token_num` 0** with no child delimiter (fork
  P1 gate + Docling-only ordinals). EPUB and DeepDOC documents are always ungrouped (stamped, 0 groups).
- Lab TCM copy: `chunk_token_num` 512, Docling, OCR auto, enrichment on, heading prefix off, `vision_quantization`
  "none", `vision_adaptive_scope` true. Production TCM/Psychology/music are the same and all 263 of their enrichment
  tasks ended "0 chunks … 0 groups" (read-only probe) → **RC-57** in the register (solution is an unreviewed draft).
- The TCM VLM id `62812a38…` is in no lab model table; in production it is `Qwen/Qwen2.5-VL-3B-Instruct-AWQ`
  (image2text). `ingest-check` has no image2text model.
- A dataset update that changes an enrichment key is subject to the lab refusal `fork_vision_settings_null` unless
  `vision_quantization`/`vision_adaptive_scope` are set (TCM has both).

## Operator decisions (2026-11-02, taken)

1. TCM copy → element grouping (full re-parse). 2. Enrichment VLM = the TCM chat model `2c389cc2…`
(`qwen/qwen3-vl-235b-a22b-instruct@def`, OpenRouter); production's own VLM is down/mismatched (RC-58). 3. Text in
enrichment is by design: Q4 amended (lease scoped to image encodes), A1 passed under the amended criterion.

## Next: execute `artifact_enrichment/tcm_grouping_plan.md`

Plan reviewed by codex r1 (gpt-6-astra, F1–F9) and r2 (gpt-6.1-sol, #1–#5), all fixes applied (`6f050647f`); review
cap reached. Order: P1 (range failure carries the fork's message, canonical + index mode) → P2 (RC-49 EPUB images,
register review first with RC-46..52/57/58) → P3 (A2 stub on a Joe-tenant throwaway) → P4 (cloud egress via the
`chat-cloud-egress` procedure, A2 cloud ≤ 10 calls with operator OK, revert checklist) → P5 (operator go on the
~30–35 h estimate; ingestor stopped for the switch; cap 0 is the only "no VLM" state). Then visual graph.
Every session end: register sweep (memory `feedback_register_sweep_each_session.md`).
