# Lab handover 2026-11-23 (a) → next lab session

Supersedes `handover_20261122e_lab_next.md`. Runtime: api, ingestor and admin run Go `11955eef` (unchanged since
RC-239) with the sidecar tree of merge `548b47c79` (manifest `a936171684021883`). The web runs `dist-554587c6a`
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
- **RC-242 vendored and deployed in the lab** (merge `548b47c79`; record `audits/rc242_vendor_20261123/README.md`).
  - Fork `e71a89ee4` (invariant 257): 9 files (3 source, 5 test stubs, 1 new pin file); `test_vendor.py`
    `RC242_COMMIT`. No lab runtime reach (Go refuses TTS on fork chats; agents are Go-owned).
  - forktest +20 pins, failure set unchanged; sidecar suite counts equal to RC-241's; sol r1 SHIP. The RC-241 stub
    turns are unchanged after the deploy.
  - sol r1 F1 filed as **RC-250** (lab only: Go refuses on its own dialog snapshot, the sidecar re-reads the dialog).
  - Worktree `ragflow_go-rc242` and branch `lab/rc242-vendor` removed.

## Next units (all wait on prod)

1. **RC-243, RC-244:** prod's queue. RC-242's prod restart awaits the operator's OK. Vendor each fix when prod reports it; the
   RC-241 record is the template for a pure-vendor port.
2. RC-241 is deployed in prod too (`ragflow_test` restart 2026-11-23 08:05:56Z, prod audit `5c2025f71`). RC-242's
   vendor scope is announced in the register (prod's full gate was running on 2026-11-23).
3. **RC-250** (lab only, Low): needs a small design at the Go/sidecar boundary (pass Go's refusal decision, or have
   the sidecar refuse TTS itself); not started.
4. **RC-246, RC-247, RC-248, RC-249:** candidates (RC-249: the chat stream's flush merge drops a delta's audio; lab
   web has the same code at `run-stream.ts:97`); follow prod's decision or design. RC-247 needs a design that covers the
   lab's Go ingest path (`forkrun` `PlanConfigs`) and the profile fallback for documents without a
   `fork_document_config` row.
5. **R-10 (RC-237 residual):** follow prod's design if prod takes it up.
6. RC-232b and RC-236 stay parked.

## Notes (carried)

- The next vendor of `dataset_api_service.py`: see handover (e), "Notes for the next vendor".
- 31 `artifact_enrichment` rows at progress -1 in TCM KB `415b04a6…` are by design ("lane: capped"); raising
  `enrichment_vlm_call_cap` starts paid VLM calls and needs the operator's OK (D6).
