# Units 2-4 evidence (2026-11-06 UTC)

- Unit 2, 16:55:52: TCM PUT with only `visual_graph_enabled` changed (raw diff against the stored profile: one line).
  Code 0; profile `false`; one `visual_graph_due` marker (revision 58a24b99…); no ingestion task, no enrichment row.
- Unit 3: throwaway `bf91081b99754762bc13ce6e060803f0` (tenant ingest-check), Docling, vision jina-v4 int8, NOLLM, enrichment false, VG on,
  align_k 8, text_vision_budget 2000. Document `e425e5e4d10e4c81adf4dd21f7a3419a` (Stux pp. 138-161, 24 pages): parse 16:56:37 to 17:00:41
  COMPLETED, 132 chunks, 31 vision points. The id sorts after TCM's, so the TCM toggle was needed.
- Unit 4: monitor started 17:00:57; `visual_graph_sweep: true` added; ingestor recreated with `--timeout 180`,
  config logged at 17:01:09 with the flag true.
  - TCM: marker deleted, no TCM build row (`task` holds only the throwaway's `visual_graph` row).
  - Throwaway: armed at snapshot 1793984469769; "fork visual-graph build ended" `success` at 17:02:14; row
    `retry_count` 0, `progress` 1, `built_through_ms` = snapshot.
  - `vg1` rows: 274 (relation 175, entity 99).
  - `jina-hf-runtime` (`jina_hf_runtime_1700_1703.txt`, timestamps): build window 17:01:09-17:02:15 has 0
    "Encoding images", 397 "Encoding texts", 128 requests (123 /pooling, 5 /embed), all from the lab egress
    172.18.0.16. The 18 image encodes in the file end at 17:00:30, inside the parse.
  - Monitor: build lease `forkvg_<kb>` seen at 17:01:30 and 17:02:02 with the build owner; the tenant index lock
    was never sampled held. The hold was shorter than the 30 s resolution, so no bound is claimed (r1 F1).
  - Retrieval on the throwaway: HTTP 200, code 0, 30 chunks.
  - Log scan, ingestor (15 min) and api (3 min): 0 `byte drift|traceback|panic`, 0 error lines.
