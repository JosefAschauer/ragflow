# Lab handover 2026-11-23 (a) → next lab session

Supersedes `handover_20261122e_lab_next.md`. Runtime: api, ingestor and admin run Go `11955eef` (unchanged since
RC-239) with the sidecar tree of merge `c0efb9fd1` (manifest `b45aea1c1231e603`). The web runs `dist-554587c6a`
(unchanged). This session is the only writer of the production bug register.

## Since (e)

- Register: RC-239 deployed in prod (`ragflow_test` restart 2026-11-23, prod record `bb78202ed`); RC-240 deployed in
  prod (it was in the 2026-11-22 gate build; prod audit `d1e0a8181`).
- **RC-241 vendored and deployed in the lab** (merge `c0efb9fd1`; record `audits/rc241_vendor_20261123/README.md`).
  - Fork `c6a22f151` (invariant 256): 4 files, all fork blobs; `test_vendor.py` `RC241_COMMIT`.
  - forktest +21 pins, failure set unchanged; sidecar suite counts equal to RC-239's; sol r1 SHIP, no findings.
  - Live (stub chat `966f337e`): a stored string `"false"` rendered `claim_anchor_mode=True` before and `False` after.
  - Prod: fixed in code, the `ragflow_test` restart awaits the operator's OK; the lab runs it ahead of prod.
- The worktree `ragflow_go-rc241` and branch `lab/rc241-vendor` are removed.

## Next units (all wait on prod)

1. **RC-242, RC-243, RC-244:** prod's queue (prod continues with RC-242). Vendor each fix when prod reports it; the
   RC-241 record is the template for a pure-vendor port.
2. RC-241 is deployed in prod too (`ragflow_test` restart 2026-11-23 08:05:56Z, prod audit `5c2025f71`). RC-242's
   vendor scope is announced in the register (prod's full gate was running on 2026-11-23).
3. **RC-246, RC-247, RC-248, RC-249:** candidates (RC-249: the chat stream's flush merge drops a delta's audio; lab
   web has the same code at `run-stream.ts:97`); follow prod's decision or design. RC-247 needs a design that covers the
   lab's Go ingest path (`forkrun` `PlanConfigs`) and the profile fallback for documents without a
   `fork_document_config` row.
4. **R-10 (RC-237 residual):** follow prod's design if prod takes it up.
5. RC-232b and RC-236 stay parked.

## Notes (carried)

- The next vendor of `dataset_api_service.py`: see handover (e), "Notes for the next vendor".
- 31 `artifact_enrichment` rows at progress -1 in TCM KB `415b04a6…` are by design ("lane: capped"); raising
  `enrichment_vlm_call_cap` starts paid VLM calls and needs the operator's OK (D6).
