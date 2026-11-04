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

Review r1 (codex gpt-6-astra, 2026-11-02, findings F1–F9 verified; `review_tcm_grouping_plan_r1.md`) and r2 (codex
gpt-6.1-sol, SHIP WITH FIXES, #1–#5 verified; `review_tcm_grouping_plan_r2.md`): amended below. Review cap reached.

**Revert checklist (used at the end of P4 and at the end of P5 step 4, r2 #5):** `chat_model: stub`, cap unset (0),
forwarder `chat-cloud-egress` down, ingestor removed from `ragflow-go-lab_cloud-chat`, `extra_hosts` mapping and the
key mount removed, api + ingestor **recreated** with the old config (not just restarted), live config read back.

**The cap is the only stop (r2 #1):** `Runner.Enrich` passes `enrichment_vlm_call_cap` in stub mode too
(`enrich.go:127-136`), so stub with a positive cap adjudicates with scripted decisions and stamps. Every "no VLM"
state in this plan is cap 0.

P0 Docs: Q4 amendment; RC-58; this plan; codex review r1 (SHIP WITH FIXES for the plan; P5 as first written: do
not execute).

P1 Lab slice "a range failure carries the fork's message" (enumeration → review → design → implement → review): a
fork `progress(-1, msg)` ends the range with that message in the document's `progress_msg` and the log, in **both**
modes: canonical mode (Docling chunking, where OCR refusals happen: `canonical.py` `progress` ~304-307, run by
`canonicalRange` before `indexRange`, `runner.go` ~323) and index mode (`ProgressRecorder`, `canonical_index.py`
~415-428), carried through `visioncanonical.runProcess` (`caller.go`) to the range-failure writer. Verified end to
end into `progress_msg` (F4). Needed before P5 so OCR refusals are diagnosable without offline repros.

P2 RC-49 lab fix (EPUB image drops; register solution reviewed first, TIER regular, with RC-46..52/57/58): own
worktree, vendored-change record (manifest `lab_change`, L1), pins per the entry, mutation checks. Needed before P5
because the re-parse includes the 21 EPUBs.

P3 A2 stub on a throwaway Docling/0 dataset (tenant of the VLM: Joe `18ae…`, since `2c389cc2…` is that tenant's
model; created and deleted by the script) with the A1 PDF and `artifact_enrichment_vlm_model` = `2c389cc2…`:
`vlm_dry_run` (candidate count); then stub `adjudication` with `enrichment_vlm_call_cap` = the dry-run candidate
count (pinned before the run; lane path, decisions table, stamps), no network. Delete the throwaway afterwards (F5,
F6: its decisions must not be reused by P4 and its rows must not be re-published by a later cap raise).

P4 Ingestor cloud path for the VLM (infra, no code), following the reviewed lab procedure `chat-cloud-egress`
(`docker/compose.go-egress.yml` profile `cloud-chat`, static forwarder 172.31.250.2, L28; F8): `CHAT_CLOUD_HOST=
openrouter.ai`, ingestor `extra_hosts openrouter.ai:172.31.250.2`, key at `/run/secrets/chat-model-api-key`
(`runner.go` ~199), the L14 probes; the sidecar allowlist is derived per run from the model slots (no allowlist
config). Then A2 cloud on a **fresh** throwaway (new document, so no decision is reused; require `reused == 0` and
real provider calls, F5) with `chat_model: cloud`, `enrichment_vlm_call_cap: 10` (operator OK for ≤ 10 paid calls):
`stats`, tokens per call from the provider usage. **P4 ends with the revert checklist (F1)** and the throwaway
deleted. `chat_model: cloud` also routes every TOC slot to the cloud; TCM has `toc_extraction` false and
`auto_keywords`/`auto_questions` 0 (read 2026-11-02; `use_raptor`/`use_graphrag` true are not parse-time gates,
operator 2026-10-30).

P5 TCM switch and re-parse (operator go on the estimate below):
1. A0 (F1, F3, F9):
   - live config: `chat_model: stub`, cap 0, no cloud forwarder; **no** ingestion task in CREATED, SCHEDULED, RUNNING
     or STOPPING and no live enrichment row (`0 <= progress < 1`) **anywhere in the lab** (step 2 stops the shared
     ingestor; the TCM update is refused while a TCM task is active; r2 #4);
   - document overrides: all 55 TCM documents carry `chunk_token_num` (512) and `children_delimiter` in
     `fork_document_config` (read 2026-11-02), none carries an enrichment key. For PDFs the dataset's grouping mode
     overrides them (`grouping_effective_parser_config`, applied in the parse `chunk_builder.py:99`, plan mode and
     enrichment); EPUBs stay ungrouped anyway. No document update needed;
   - backups, all taken at one quiescent point (ingestor stopped, no active task; r2 #3): MySQL dump; Qdrant
     snapshots of the tenant text collection, the tenant doc-meta collection `ragflow_doc_meta_18ae692a…` (the purge
     deletes each document's metadata incl. the parse outline, `purge.go:117-124`) and the TCM vision collection,
     **downloaded**
     into `ragflow-go-lab/backups/` (qdrant-go has no `snapshots_path`; snapshots otherwise stay in the container
     layer); a copy of the TCM MinIO prefix (the purge deletes chunk images and objects). The tenant text collection
     and doc-meta collections are shared with other lab datasets, so a restore rolls them back too: rollback =
     restore MySQL, the three collections and the MinIO prefix together into a stopped lab, or re-parse back with the
     old config (documented in the run record);
   - baseline: the TCM gold-set retrieval run on the old index, saved before anything is purged.
2. Switch without a marker race (F2): stop `ragflow-go-app-ingestor-1` (the marker pass runs there); one dataset
   update through the API (`chunk_token_num` 0, `children_delimiter` "", `artifact_enrichment_vlm_model`
   `2c389cc2…`); check 55 `artifact_enrichment_backfill` markers; re-parse with `delete: true` in batches small
   enough for one 60 s admission budget each (`admit.go:21`); check 55 ingestion tasks SCHEDULED (the API publishes
   to the durable NATS work queue and marks them itself, `ingestion_task_service.go:711-716`; any CREATED or FAILED
   row is a recovery case, CREATED leftovers are republished at ingestor start); start the ingestor.
   The markers then wait while their task is non-terminal; after each parse the pass deletes them (`stored ==
   expected` for a stamped row, or `Create` finds the live/terminal capped row of the same id and leaves it).
3. Run with stub **and** cap 0: rows with candidates end `lane: capped` with the deterministic groups written and no
   stamp; documents without candidates are stamped. No VLM call. OCR refusals (visible after P1) get a per-document
   explicit OCR language, then a re-parse of that document.
4. A3 (F6, F7): `vlm_dry_run` over all TCM documents → Σ candidates − settled decisions → calls × tokens per call
   (P4) → per-document table in the audit directory. Before any raise: list every capped row in the lab (the sweep's
   cap-raise has no dataset filter) and every row per `lane.cause`; non-TCM capped rows are deleted or counted.
   `lane: error` (e.g. unreadable crop), `unresolvable_model` and `exhausted` rows are never re-published: each gets
   its recovery (re-parse or model change) listed. Operator approves calls, tokens and the per-run cap; then P4's
   cloud setup, the raised cap, restart → the sweep re-publishes the capped rows (≤ 100 per pass). Stop action: cap 0
   + ingestor restart (stub optional on top; queued rows end capped again, r2 #1); stop rule: any `lane_failed`
   beyond the first document. At the end of the run: the revert checklist.
5. Smoke one retrieval per test dataset; log scan; TCM gold-set comparison against the A0 baseline (granularity
   changes from 512-token windows to elements: expect different citations).
6. Psychology flag + re-parse (operator 2026-11-04, `p2b_crowding_design.md` §6 Q2): set `vision_adaptive_scope` on
   Psychology and re-parse it, so its captionless EPUB images get shape A. Plan the step before running it, with the
   same A0 discipline: quiescent lab, backups (MySQL, the tenant text and doc-meta collections, the Psychology vision
   collection, its MinIO prefix), and a gold-set baseline. Then smoke and run the log scan.

## Estimate for the operator (P5)

~30–35 h wall for the 34 PDFs at 2 workers (A1 rate, Docling CPU), plus EPUBs (minutes each) and vision encodes for
region scope (GPU, overlapping). Chunk and point counts grow (atomic chunks), plus group points. VLM calls: unknown
until A3's dry run; at cap 0 none. While TCM tasks are active every TCM vision-path dataset update is refused
(settings frozen for the whole run; no settings-generation fence can fire mid-run).

## Risks

- R1 Cloud egress on the ingestor: only during P4 and A3's raise, reverted after each (F1); every TOC slot goes to the
  cloud while it is set.
- R2 The re-parse purges the 512-chunk index used by retrieval tests until done: A0 backups and baseline; queries
  during the window see partial results; rollback per A0.
- R3 OCR refusals on atlas-like PDFs (A1: 1 of 2 ranges): handled per document after P1.
- R4 Host memory: no MemPalace hallway run during P5.
- R5 Retrieval quality shift from element granularity: measured against the A0 baseline before calling it done.
