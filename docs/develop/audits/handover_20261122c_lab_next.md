# Lab handover 2026-11-22 (c) → next lab session

Supersedes `handover_20261122b_lab_next.md`. Runtime: api, ingestor and admin run Go `ff186c5e` (unchanged). The web
runs `dist-554587c6a` (rollback: `dist-5262982b4`). This session is the only writer of the production bug register.

## Since (b)

- **RC-237 prod finding 4: FIXED and deployed in the lab** (merge `554587c6a`; register `18e4bda06`).
  - Record: `audits/rc237_hook_20261122/README.md`. sol r1 SHIP WITH FIXES (applied), sol r2 SHIP.
  - Prod's design r2 (`ragflow_p1 docs/develop/audits/prodbug_round4_20261025/design_RC233_237.md`, operator-ruled,
    prod `8765e3c64`) confirmed C-2 and added the error-state poll term (F6b, N3); both are in the lab.
  - Prod acknowledged. It ports the lab hook, including the unknown-code rule and all 4 P5f cells.
  - sol r2 residuals F1, F2 and F4 are recorded in prod as R-7..R-9, open for the operator, not fixed on either side.
- The worktree `ragflow_go-rc237` and branch `lab/rc237-hook` are removed.

## Next units (all wait on prod)

1. **RC-237 (a)/(b) + RC-233 vendor:** when prod sends the invariant-254 commit id (not started as of 2026-11-22):
   - vendor U1/U2/U4 (`coverage_api.py`, `vision_pipeline.py`, `corpus_coverage…`; see the design's "Lab" lines);
   - make Go `symbols.Select`'s zero-candidate reason match the U2 text byte for byte and regenerate the wp9 golden:
     `No symbol map resolves for this dataset. Set the dataset's parser_config.symbol_domain or apply a 'domain' meta
     field. Available maps: {sorted(available)}` (`{sorted(available)}` = Python repr of the sorted list);
   - X-2 (non-dict `parser_config` → permanent ConfigUnreadable, Auto path only) needs no lab change.
2. **RC-239:** port prod's fix when prod sends it (`DatasetChunkMethodBlock`).
3. **RC-240 prod half, RC-241, RC-242, RC-243:** prod's queue. Vendor each fix when prod reports it.
4. RC-232b and RC-236 stay parked.

## Observation (carried)

31 `artifact_enrichment` rows at progress -1 in TCM KB `415b04a6…` are by design ("lane: capped", default
`enrichment_vlm_call_cap` 0). Raising the cap starts paid VLM calls and needs the operator's OK (D6). Details in
handover (b).
