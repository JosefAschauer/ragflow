# Lab handover 2026-11-22 (e) → next lab session

Supersedes `handover_20261122d_lab_next.md`. Runtime: api, ingestor and admin run Go `11955eef` (rollback:
`ragflow-go-lab/backups/ragflow_server.pre-rc239-20261122T221626`, `809bdef7`). The web runs `dist-554587c6a`
(unchanged). This session is the only writer of the production bug register.

## Since (d)

- **RC-239 port: DONE and deployed** (merge `774f04996`; record `audits/rc239_port_20261122/README.md`).
  - Go `methodIndependentForkKeys` (the fork's 25 `METHOD_INDEPENDENT_FORK_KEYS`) carried in
    `DatasetChunkMethodBlock`. Golden: 4 new RC-239 cells; 9 existing cells gain carried keys only. 3 mutants killed.
  - Vendor: only the two `540a3fffb` hunks applied on the RC-119 lab bytes of `dataset_api_service.py` (the fork
    blob also carries `c05eedf06`, whose `release_document_file` is not vendored); prod's pin file vendored whole.
  - Live: a throwaway dataset keeps `symbol_domain`, `visual_graph_enabled: false`, `vision_autocrop: false` through
    a `{"chunk_method": "book"}` update (API and profile row), no due marker; retrieval 3/3; logs clean.
  - The lab runs RC-239 ahead of prod's runtime (prod's `ragflow_test` restart awaits the operator's OK).
- Register: RC-239 updated (prod fixed in code, lab deployed); new candidates RC-246 (C1, upstream-owned keys reset
  on a switch; operator decision), RC-247 (C2, six vision ingestion keys never reach uploaded documents; lab reach
  confirmed in code), RC-248 (C4, the upstream HTTP switch tests are red against the fork; lab not checked).
- The worktree `ragflow_go-rc239` and branch `lab/rc239-port` are removed.

## Next units (all wait on prod)

1. **RC-240 prod half, RC-241, RC-242, RC-243, RC-244:** prod's queue (prod continues with RC-241). Vendor each
   fix when prod reports it.
2. **RC-246, RC-247, RC-248:** candidates; follow prod's decision or design. RC-247 needs a design that covers the
   lab's Go ingest path (`forkrun` `PlanConfigs`) and the profile fallback for documents without a
   `fork_document_config` row.
3. **R-10 (RC-237 residual):** reaches the lab through `fork_eval_copy._available_symbol_maps`; follow prod's design
   if prod takes it up (the copy is AST-digest-pinned, so a fork change there needs a copy update).
4. RC-232b and RC-236 stay parked.

## Notes for the next vendor of `dataset_api_service.py`

- The vendored file is a lab change on fork base `22bb64331` (register `RC-119`, `RC-239`). When prod's
  `release_document_file` (`c05eedf06`, RC-146/147) is vendored with `file_service.py`, the file can move to a fork
  blob again: re-record the lab change, or retire it if prod has taken RC-119.
- forktest under this file's `tests_required` has 18 environmental failures (`KeyError 'hosts'` ×17, a missing `web/`
  file ×1) and 2 files that fail collection; see the RC-239 record.

## Observation (carried)

31 `artifact_enrichment` rows at progress -1 in TCM KB `415b04a6…` are by design ("lane: capped", default
`enrichment_vlm_call_cap` 0). Raising the cap starts paid VLM calls and needs the operator's OK (D6). Details in
handover (b).
