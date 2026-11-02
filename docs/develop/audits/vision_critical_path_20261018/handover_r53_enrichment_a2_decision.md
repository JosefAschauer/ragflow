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

## Operator decisions needed

1. **TCM grouping (RC-57).** As configured, A2 on TCM documents and the A3 backfill form no group and make no VLM
   call. Either:
   a. switch the TCM copy to element grouping (`chunk_token_num` 0, child delimiter "") and re-parse every TCM
      document (chunk boundaries change to element/paragraph level). The re-parse includes the EPUBs, so **RC-49
      (EPUB image drops) must be fixed in the lab first**. Docling's OCR auto-detection may refuse atlas-like ranges
      (`OCR_REVIEW_REQUIRED`): set an OCR language;
   b. keep TCM at 512 and run A2 only on a throwaway Docling/0 dataset, accepting enrichment as a no-op on TCM (as in
      production).
2. **VLM model in the lab.** Register the production VLM (`Qwen2.5-VL-3B-Instruct-AWQ`) or another image2text model
   with a reachable endpoint for the tenant that runs A2, and point the dataset at its lab id; otherwise every lane run
   ends `unresolvable_model`.
3. **Q4 lease.** Enrichment of a vision-on document embeds ordinary-group text on the shared jina runtime without the
   vision runtime lease; index mode holds that lease for a whole vision range, its text embedding included
   (`forkrun/sidecar.go` ~157-200). Add the lease to `Enrich` for vision-on documents (index-mode parity; a small
   slice) or amend Q4 to scope the lease to vision encodes.

## Next

1. The decisions above.
2. A2 on a Docling/0 throwaway with the A1 PDF (34 deterministic groups; the dry run shows the candidate count):
   `vlm_dry_run` first, stub `adjudication`, cloud only with operator OK.
3. Lab gap from A1: carry the fork's `progress(-1, msg)` message into the range failure (`ProgressRecorder` keeps
   only a flag; `caller.go` keeps the last stderr line) so the user sees e.g. the OCR-language refusal. Own slice.
4. Register: codex review (TIER regular) of the RC-46..52 **and RC-57** solutions; RC-49 lab fix before any EPUB
   re-parse that should carry images; RC-52 vs the Go instance-update route.
5. Unchanged from r52: re-vendor notes; then visual graph.
