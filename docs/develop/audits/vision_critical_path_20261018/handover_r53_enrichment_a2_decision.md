# Handover: enrichment A1 passed, operator decision before A2/A3 (written 2026-11-02)

Supersedes `handover_r52_enrichment_acceptance.md` (its hard facts still apply).

## Hard facts (verified 2026-11-02)

- A1 passed on the deployed binary `9f894dacc39d…`: `artifact_enrichment/acceptance/acceptance.md` (script
  `a1_accept.sh`, evidence `run_*`). The S4–S6 SQL ran on MySQL (marker upsert/re-arm, `NOT EXISTS` selection, pass
  delete, row create, purge widening). All throwaway datasets and the temporary token are deleted.
- Grouping happens only for PDFs parsed with **Docling** at **`chunk_token_num` 0** with no child delimiter (fork
  P1 gate + Docling-only ordinals). EPUB and DeepDOC documents are always ungrouped (stamped, 0 groups).
- Lab TCM copy: `chunk_token_num` 512, Docling, OCR auto, enrichment on with VLM `62812a38…`, heading prefix off,
  `vision_quantization` "none", `vision_adaptive_scope` true. Production TCM/Psychology/music are the same and all 263
  of their enrichment tasks ended "0 chunks … 0 groups" (read-only probe) → **RC-57** in the register.
- A dataset update that changes an enrichment key is subject to the lab refusal `fork_vision_settings_null` unless
  `vision_quantization`/`vision_adaptive_scope` are set (TCM has both).

## Operator decision needed before A2/A3

As configured, A2 on TCM documents and the A3 backfill make **no VLM call and form no group** (RC-57). Options:
1. Switch the TCM copy to element grouping (`chunk_token_num` 0, child delimiter "") and re-parse every TCM
   document (chunk boundaries change: retrieval granularity becomes element/paragraph level; a full TCM re-parse of
   the lab copy). Then A2/A3 as designed. Docling's OCR auto-detection may refuse atlas-like ranges
   (`OCR_REVIEW_REQUIRED`); set an OCR language per document or dataset.
2. Keep TCM at 512 and run A2 only on a throwaway Docling/0 dataset (the A1 PDF has candidates), accepting that
   enrichment stays a no-op on TCM (as in production).

## Next

1. Operator: the decision above (and whether the production RC-57 fix — warning in the UI and a cause in the task
   message — is wanted in the lab first).
2. A2 on a Docling/0 throwaway with the A1 PDF: `vlm_dry_run` first, stub `adjudication`, cloud only with operator OK.
3. Lab gap from A1: carry the fork's `progress(-1, msg)` message into the range failure (`ProgressRecorder` keeps
   only a flag; `caller.go` keeps the last stderr line) so the user sees e.g. the OCR-language refusal. Own slice.
4. Open design question (A1 vision variant): ordinary-group text encodes on the shared jina runtime run without the
   vision runtime lease (Q4 only reasoned about vision encodes). Not observed to conflict.
5. Unchanged from r52: register review of RC-46..52 solutions; RC-49 before EPUB re-parses with images; re-vendor
   notes; then visual graph.
