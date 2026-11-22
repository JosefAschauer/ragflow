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

1. **RC-230:** when prod commits U1-U3, vendor `dialog_service.py` and `vision_toggles.py` (`vendor_tool.py`), and
   re-run the vendored copies of the moved tests in the lab image:
   - `test_rc232a_quote_off_grounded.py`;
   - `test_dialog_service_final_answer.py`;
   - `test_evidence_unit_stage2_inv231.py`;
   - the RC-209 files;
   - prod's new `test_rc230_revision_stream.py`.

   Then recreate api, ingestor and admin, because the manifest changes.
2. **RC-237 (a):** unchanged from handover (a), unit 1.
3. **RC-239:** port prod's fix when prod sends it (`DatasetChunkMethodBlock`).
4. **RC-240 prod half, RC-241, RC-242, RC-243:** prod's queue. Vendor each fix when prod reports it.
5. RC-232b and RC-236 stay parked.

## Observation (carried)

31 `artifact_enrichment` task rows sit at progress -1. They are not running, and their cause was not checked.
