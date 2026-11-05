# P5 run 1 (2026-11-05): stopped at the re-parse admission, lab restored

Operator go 2026-11-05 ("All yes"). Plan `../tcm_grouping_plan.md` P5. Lab binary `b1c433c1…`, vendor fork
`22bb64331` (r36), not the plan's `9f894dacc39d…`. Timeline: `timeline.txt`.

## Outcome

Steps 1 (A0) and the first half of step 2 ran; the re-parse was refused at admission before any purge. The dataset
update was reverted and its 55 markers deleted; the lab is in its pre-P5 state (profile equal to
`profile_before.json`, 0 enrichment rows, 0 active tasks, `chat_model: stub`, no cap, ingestor up, log scan 0).

## What ran

- A0 preflight: 0 active ingestion tasks, 0 enrichment rows, 0 decisions, stub and no cap read inside the api and
  ingestor containers, no `chat-cloud-egress` forwarder.
- Baseline: `baseline/run_retrieval.sh pre`: 13 reranked TCM retrievals (the 3 TCM gold-set questions from
  `ragflow_data/evaluation/eval_citation_feedback.jsonl` plus the w2a TCM cases), 13/13 code 0, 30 chunks each; raw
  responses in `baseline/pre/`, gold citations (6 correct, 8 wrong) in `baseline/gold_citations.jsonl`. The Go lab has
  no gold-set evaluation route, so the comparison is by document name and page.
- Backups, ingestor stopped, one quiescent point (09:23 UTC), in `/home/jo/rf/ragflow-go-lab/backups/`:
  `ragflow_go_20261105_pre_p5.sql.gz`; `service_conf.go-lab.yaml.20261105_pre_p5`; `qdrant_20261105_pre_p5/` with
  the tenant text (4.55 GB), doc-meta (1.1 MB) and TCM vision (10.5 GB) collection snapshots, downloaded, sha256 equal
  to Qdrant's; `minio_20261105_pre_p5/ragflow-go/415b04a6…/` (75,290 files, 7,640,587,656 B, equal to the source).
  The tenant-wide legacy vision collection does not exist in the lab. The snapshots also remain inside qdrant-go.
- Step 2: the dataset update (`update_response.json`, code 0) changed exactly `chunk_token_num` 512 → 0 and
  `artifact_enrichment_vlm_model` 62812a38… → 2c389cc2… (`children_delimiter` was already ""); 55 markers written.
  No TCM document had `chunk_num` 0, so no key was propagated into `fork_document_config`.
- Re-parse batch 1 of 6 (10 documents, `delete: true`): refused, code 102 (`ingest_p5batch_00.json`). Nothing
  changed: 55 documents, 41,750 chunks, 355,876 TCM text points, no task.

## Blockers

1. **`stage not admitted: visual_graph`** for every TCM document: the TCM profile has `visual_graph_enabled` true and
   the lab does not run the visual-graph settle-time follow-up yet. Decision D25 (`../../decisions.md`) lists this
   refusal and rejects admitting the parse by skipping the follow-up as a standing state. The P5 plan did not check
   admission in A0.
2. **`request not admissible: source_name`** for `1d68adfb…` (WebDAV source; its name is the WebDAV path, with `/`).
   The lab's `canonical.check_source_name` refuses `/`; production parsed the document. One of 55 documents.

## Rollback done

Dataset update reverted through the same API (`revert_response.json`), profile compared key by key with
`profile_before.json`: no difference. The 55 `artifact_enrichment_backfill` markers deleted (none existed before
P5). Ingestor started 09:2x UTC; after 2 minutes 0 enrichment rows, 0 active tasks, 0 `byte drift|traceback|panic`.
