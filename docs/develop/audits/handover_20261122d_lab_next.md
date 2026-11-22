# Lab handover 2026-11-22 (d) → next lab session

Supersedes `handover_20261122c_lab_next.md`. Runtime: api, ingestor and admin run Go `809bdef7` (rollback:
`ragflow-go-lab/backups/ragflow_server.pre-rc233-20261122T201232`, `ff186c5e`). The web runs `dist-554587c6a`
(unchanged). This session is the only writer of the production bug register.

## Since (c)

- **RC-233/237 vendor: DONE and deployed** (merge `f946f8111`; record `audits/rc233_vendor_20261122/README.md`).
  - Fork `1a9bd5660` (invariant 254) vendored; Go `Select` zero reason byte-equal to U2; wp9 golden regenerated.
  - Live: R3/R2 Auto on Psychology answer the new text; retrieval 3/3; logs clean.
  - Prod deployed invariant 254 on ragflow_test the same day (audit `54b28cde6`).
- Register: RC-233 and RC-237 closed on both sides; R-10 lab reach recorded under RC-237; new RC-244 (candidate,
  prod + lab) and RC-245 (prod only, fixed).
- The worktree `ragflow_go-rc233` and branch `lab/rc233-vendor` are removed.

## Next units (all wait on prod)

1. **RC-239:** port prod's fix when prod sends it (`DatasetChunkMethodBlock`).
2. **RC-240 prod half, RC-241, RC-242, RC-243, RC-244:** prod's queue. Vendor each fix when prod reports it.
3. **R-10 (RC-237 residual):** reaches the lab through `fork_eval_copy._available_symbol_maps`; follow prod's design
   if prod takes it up (the copy is AST-digest-pinned, so a fork change there needs a copy update).
4. RC-232b and RC-236 stay parked.

## Observation (carried)

31 `artifact_enrichment` rows at progress -1 in TCM KB `415b04a6…` are by design ("lane: capped", default
`enrichment_vlm_call_cap` 0). Raising the cap starts paid VLM calls and needs the operator's OK (D6). Details in
handover (b).
