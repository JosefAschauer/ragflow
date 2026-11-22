# Lab handover 2026-11-22 (b) → next lab session

Supersedes `handover_20261122a_lab_next.md`. Its runtime and State sections still hold: api, ingestor and admin run
Go `ff186c5e`, and the web runs `dist-5262982b4`. This session is the only writer of the production bug register.

## Since (a)

- **RC-230:**
  - The operator approved U1-U3 (prod message, fork `0720e6576`). D-1 is (a), so `openai_api.py` stays unchanged.
  - The lab review r1 found nothing against the design and was sent to prod.
  - The register is updated in lab commit `8461cbcae`.
  - Prod implements in its next session.
- **RC-243 reaches the lab** (confirmed in code, not reproduced live). The Go relay's silence clock is fed only by
  `alive` frames and events. The vendored `LLMBundle.async_chat` reports liveness once per call, so a heartbeat on
  the producer side reaches the lab through the vendor with no Go change. Details are in the register entry.

## Next units (all wait on prod)

1. **RC-230: DONE 2026-11-22.** Fork `ef1a26db7` vendored and deployed at 12:20Z (merge `2be75b00c`). The Go
   build is unchanged at `ff186c5e`; the manifest sha256 is `3b364f71245b…` (1369 files).
   - Record: `audits/rc230_vendor_20261122/README.md`. sol r1 SHIP WITH FIXES, with no code fix.
   - Register: RC-230 is closed in the lab.
   - The lab worktree `/home/jo/rf/ragflow_go-rc230` (branch `lab/rc230-vendor`) is merged and can be removed.
2. **RC-237 (a):** unchanged from handover (a), unit 1. Prod's enumeration r1 is done (`ebc178203`); its design
   (D-2..D-8) comes to the lab before any code.
   - When it arrives, review it. Also fix the lab coverage hook to the rule the design sets for prod finding 4: a GET
     code-100 answer must not stop the poll. Details are in the register, RC-237, "Prod finding 4".
3. **RC-239:** port prod's fix when prod sends it (`DatasetChunkMethodBlock`).
4. **RC-240 prod half, RC-241, RC-242, RC-243:** prod's queue. Vendor each fix when prod reports it.
5. RC-232b and RC-236 stay parked.

## Observation (carried)

31 `artifact_enrichment` task rows sit at progress -1, all in TCM KB `415b04a6…` (created 11-07, last update 11-18).
Checked 2026-11-22: this is by design, not a defect. Every row's message is `lane: capped (calls 0, …; candidates N,
cap 0)`.
- `fork_sidecar.enrichment_vlm_call_cap` is unset in the lab conf, so the default 0 applies
  (`internal/server/config/fork_sidecar_config.go:30-34`).
- A document with unsettled residual-VLM candidates therefore ends "lane: capped".
- The sweep requeues these rows only when the configured cap rises above the cap they ran with (`cappedBelow`,
  `internal/ingestion/forkrun/enrichment.go:686`).
- Raising the cap starts paid VLM calls, so it needs the operator's OK (D6).

The other 32 rows are at progress 1.
