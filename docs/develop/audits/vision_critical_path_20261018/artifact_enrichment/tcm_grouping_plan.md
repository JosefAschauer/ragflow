# Plan: TCM copy to element grouping with the TCM chat model as enrichment VLM (2026-11-02)

Operator decisions 2026-11-02 (after A1, `acceptance/acceptance.md`): (1) the lab TCM copy moves to element grouping;
(2) the enrichment VLM is the model production TCM uses for chat, a cloud model; (3) text encodes in enrichment are by
design (Q4 amended in `design.md`: lease scoped to image encodes).

## Hard facts (verified this session)

- Lab binary `9f894dacc39d…` deployed; `vision_sidecar/` is bind-mounted live into the lab app containers.
- Grouping happens only for PDFs parsed with Docling at `chunk_token_num` 0 and no child delimiter
  (`enrichment_ungrouped_by_config`; Docling-only ordinals). EPUB/DeepDOC/other: stamped, 0 groups.
- Lab TCM copy (`fork_dataset_profile` `415b04a6…`): 34 PDFs (19,998 pages by pypdf), 21 EPUBs; `chunk_token_num` 512,
  `children_delimiter` "", Docling, OCR `auto`, `enable_vision_rag` true (`jina-embeddings-v4@default@HuggingFace`),
  `vision_adaptive_scope` true, `vision_quantization` "none", enrichment on, VLM `62812a38…` (absent in the lab; prod:
  dead `qwen-vl-server`, RC-58), heading prefix off.
- Production TCM chat model = `qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible`, `tenant_model`
  `2c389cc2a7a111f19b903bcfa63b3c9b`, type 9 (chat|image2text), OpenRouter. The lab has the same id and row.
- Lab ingestor: `max_concurrent_workers: 2`, `fork_sidecar.chat_model: stub`, `enrichment_vlm_call_cap` unset (0).
  Networks: `chat-stub`, `model-egress`, `qdrant-go-private` only — no route to openrouter.ai. Cloud mode needs a chat
  key file (`runner.go` `requireChatKey`) and the endpoint on the sidecar allowlist.
- A1 Docling timing: 24 pages ≈ 5 min (vision off) → ~10–13 s/page CPU; with 2 workers the TCM PDFs take ~30–35 h,
  before vision encodes. Docling OCR auto-detection refuses low-text ranges (`OCR_REVIEW_REQUIRED`); in the lab the
  reason is lost (bare `parser_failure`).
- Dataset updates that change an enrichment key write one marker per document (55) and need `vision_quantization` /
  `vision_adaptive_scope` set (TCM has both). The marker pass leaves a document alone while its ingestion task is
  non-terminal (queued or running).
- Host: 16 cores, 62 GB RAM (28 GB available), RTX 3090 shared with the jina runtime and the reranker. MemPalace
  hallway runs can OOM lab workers (memory `feedback_host_oom_before_window`).

## Impact checked

To be run per slice (CodeGraph impact/callers, Serena for callbacks) in each slice's own enumeration; this plan
changes no code itself. Code-touching slices: P1 (failure message: `ProgressRecorder`, `visioncanonical.runProcess`,
the range-failure writers), P2 (RC-49: vendored `epub_parser.py`, `naive.py` EPUB branch,
`tokenize_chunks_with_images`), P4 (compose/config only).

## Steps

P0 Docs (this commit): Q4 amendment; RC-58; this plan. Codex review of the plan (TIER complex).

P1 Lab slice "range failure carries the fork's message" (enumeration → review → design → implement → review): a
fork `progress(-1, msg)` in index mode ends the range with that message in the document's `progress_msg` and the log
(today: a flag, then `parser_failure`). Needed before P5 so OCR refusals are diagnosable without offline repros.

P2 RC-49 lab fix (EPUB image drops; register solution reviewed first, TIER regular, with RC-46..52/57): own worktree,
vendored-change record (manifest `lab_change`, L1), pins per the entry, mutation checks. Needed before P5 because
the re-parse includes the 21 EPUBs.

P3 A2 on a throwaway Docling/0 dataset with the A1 PDF and `artifact_enrichment_vlm_model` = `2c389cc2…`:
`vlm_dry_run` (candidate count), then stub `adjudication` (lane path, decisions table, stamps), all without network.

P4 Ingestor cloud path for the VLM (infra, no code): an ingestor egress to openrouter.ai on the pattern of the
API's answer-chat egress, the chat key file mounted read-only, the endpoint on the sidecar allowlist; lab restart.
Then A2 cloud with `enrichment_vlm_call_cap: 10` on the throwaway PDF (operator OK for the paid calls): calls ≤ 10,
`stats`, tokens per call from the provider usage. `chat_model: cloud` also switches the TOC slot to cloud for every
document with TOC extraction; TCM has `toc_extraction` false, `auto_keywords`/`auto_questions` 0 (read 2026-11-02;
`use_raptor`/`use_graphrag` true are not parse-time gates, operator 2026-10-30), so the VLM lane is the only paid
call of P5. A throwaway or other dataset with TOC on would also call the cloud while `chat_model: cloud` is set.

P5 TCM switch and re-parse (operator go on the estimate below):
1. A0: no ingestion RUNNING; MySQL backup (`ragflow-go-lab/backups/…sql.gz`); Qdrant snapshot of the tenant text
   collection and the TCM vision collection (`qdrant-go` snapshot API); record per-document chunk counts.
2. One dataset update: `chunk_token_num` 0, `children_delimiter` "", `artifact_enrichment_vlm_model` `2c389cc2…`
   (55 markers). Immediately (within the 30 s pass) re-parse all 55 documents with `delete: true` so every ingestion
   task is non-terminal before the pass: the markers then wait, and after each parse the pass finds `stored ==
   expected` and deletes them (no plan of the old chunks).
3. Run with `enrichment_vlm_call_cap` 0 (or stub): enrichment rows end `lane: capped` with the deterministic groups
   written and no stamp, no VLM call. OCR refusals (P1 shows them) get a per-document explicit OCR language, then a
   re-parse of that document.
4. A3: `vlm_dry_run` over all TCM documents → Σ candidates − settled decisions → calls × measured tokens per call →
   per-document table in the audit directory. Operator approves calls, tokens and the per-run cap; raise the cap with
   `chat_model: cloud` → the sweep re-publishes the capped rows (Q8 cap-raise rule). Stop rule: any `lane_failed`
   beyond the first document stops the run.
5. Smoke one retrieval per test dataset; log scan; TCM retrieval comparison before/after on the gold set (granularity
   changes from 512-token windows to elements: expect different citations).

## Estimate for the operator (P5)

~30–35 h wall for the 34 PDFs at 2 workers (A1 rate, Docling CPU), plus EPUBs (minutes each) and vision encodes for
region scope (GPU, overlapping). Chunk and point counts grow (atomic chunks), plus group points. VLM calls: unknown
until A3's dry run; at cap 0 none.

## Risks

- R1 Chat key / egress on the ingestor widens what the sidecar can reach: allowlist exactly openrouter.ai:443 for the
  ingestor; TOC extraction then goes to the cloud too (cost) unless `toc_extraction` is off.
- R2 Re-parse loses the current 512-chunk index used by retrieval tests until done: snapshot first (step 1); queries
  during the window see partial results.
- R3 OCR refusals on atlas-like PDFs (A1: 1 of 2 ranges): handled per document after P1.
- R4 Host memory: no MemPalace hallway run during P5.
- R5 Retrieval quality shift from element granularity: measure with the gold set (step 5) before calling it done.
