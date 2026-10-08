# Gate SV — re-vendor inv-171 and write text sparse vectors at ingest (plan v1, 2026-10-08)

Operator decision (2026-10-08): re-vendor production commit `d0cfeec38` (fork invariant 171, production's fix of F-Q-3:
"every refactored-executor writer attaches the text sparse vector"), under L1's per-commit rule. Production applied it
the same day and is parsing a document with it.

## Outcome
Lab ingestion writes the same text sparse vectors production now writes: every text point of a lab-parsed document
carries `sparse` = the fork's `sparse_source_text(row)` encoded by the global token sparse model in the 2**32 space,
identical to what the fixed production executor writes for the same rows; the TOC point's re-encoded sparse vector is
admitted; the query worker (Q1) then ranks lab-ingested datasets with the sparse leg, as production does.

## Facts
- `d0cfeec38` touches 9 code files (`rag/svr/task_executor_refactor/{chunk_post_processor,dataflow_service,
  dataset_structure_merger,embedding_service,embedding_utils,raptor_service,task_handler}.py`,
  `rag/utils/{sparse_vector,text_sparse_migration}.py`) and 3 fork docs; one helper
  `EmbeddingUtils.attach_sparse_vectors(docs)` is called at every refactored writer, incl. the TOC row (which overwrites
  the sparse vector its deepcopy inherited).
- The attach is active only when `settings.DOC_ENGINE_QDRANT` and `settings.QDRANT.sparse_model in {token, builtin}`
  (`rag/utils/sparse_vector.py:84-93`). Lab index mode keeps `QDRANT` empty, flips `DOC_ENGINE_QDRANT` only around the
  vision step and refuses a sparse config (`canonical_index.py:511-523`), so after a byte re-vendor alone lab text points
  would still carry no sparse vector.
- Text-path readers of `DOC_ENGINE_QDRANT` besides the sparse model: `task_executor.py:451` (vision runtime) and
  document-level vision operations in `document_service.py` (`:98-239, 792`) — to be inventoried exactly in SV-a.
- Gateway: ordinary text upserts are not checked per vector (`forkindex/gateway.go:711-741`); the TOC point must equal
  its source row in every vector (L28, `toc.go`), which the fixed fork no longer satisfies for `sparse`.

## Design
1. SV-a (research, measured): run the vendored refactored index path offline (index mode's existing test harness) with
   `DOC_ENGINE_QDRANT=True` + production's `QDRANT` triple for the whole call, and record every behaviour change versus
   today beyond the attached `q_sparse_vec` (any other branch the flag opens). Expected: none; anything found is
   decided in v2.
2. SV-b re-vendor: the 9 code files from committed blobs (`git --no-optional-locks show d0cfeec38:<path>`) by the vendor
   tool's verified update action; manifest `source_head` → `d0cfeec38`; the inv-170 procedure (record
   `revendor_inv171_map.md`); the fork docs are not vendored.
3. SV-c index mode: the text sparse config for the whole index call — `settings.DOC_ENGINE_QDRANT = True` and
   `settings.QDRANT = {sparse_model: token, sparse_vocab_size: 2**32, text_index_tokenizer: multilingual}` from a lab
   setting pinned to production's `service_conf.yaml:51-53` (the same setting the query worker uses); the
   `qdrant_sparse_config` refusal and the vision-only flip are removed (one path). Index-mode tests updated.
4. SV-d gateway TOC rule (L28 amended): the TOC point equals its source row in every field and vector **except**
   `sparse`, which must equal the token-sparse encoding of the TOC row's `sparse_source_text` — computed in Go by a
   port of the token sparse encoder (pure hashing; pinned by a shared golden of rows → indices/values generated from
   the vendored encoder), or admitted by shape with the recompute deferred (decided in review).
5. SV-e lifecycle: none new (sparse is part of the text point; purge/rerun/delete unchanged).

## Acceptance
1. Unit/sidecar: vendor test with the new manifest; index-mode tests (sparse attached on every refactored writer the lab
   runs: chunks, TOC); the TOC gateway rule incl. the sparse golden; every pin mutation-checked.
2. Oracle A (exact): the D6 text self-consistency replay (O1/O2 recordings re-recorded with the fixed fork) — lab
   points equal the fork's, now including `sparse`.
3. Oracle B (production, read-only): the document production is parsing now with `d0cfeec38`, once done: parse the same
   file in the lab with the production dataset's config and compare text points' `sparse` vectors (and dense by
   tolerance) with production's, point by point (ids equal by construction).
4. Q1 query worker: hybrid queries on a lab-ingested dataset now return sparse-leg candidates (wire shape S2 unchanged).
5. Review: gpt-6.1-sol on this plan and each slice diff.

## Invariants
L1 exception recorded for `d0cfeec38` (as for inv-170). L13/L25 amended (text sparse config for the whole index call).
L28 amended (TOC sparse vector). F-Q-3 marked fixed in production and in the lab.
