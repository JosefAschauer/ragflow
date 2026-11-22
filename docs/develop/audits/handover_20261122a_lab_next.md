# Lab handover 2026-11-22 (a) → next lab session

Supersedes `handover_20261121f_lab_next.md`. The State section of `handover_20261121b_lab_next.md` still holds for the
services and tools. This session is the only writer of the production bug register.

## Lab runtime (changed)

- api, ingestor and admin run Go `ff186c5e` (built from `78b04158f`). Rollback:
  `ragflow-go-lab/backups/ragflow_server.pre-rc237ab-20261122T094827` (`a47e41ef`).
- Web is unchanged: `dist-5262982b4`. Rollback: `dist-cb322b026`.

## Since (f)

- **RC-237 (b) lab side: DEPLOYED.** Record `audits/rc237ab_detect_read_20261122/`: design r2, sol design and diff
  reviews (both SHIP WITH FIXES, applied), verification (S1-S4, H1-H5, J1; 11 mutants killed), deploy.
  - Coverage Auto on a detection read error:
    - R2 refuses `symbols.ReadFailure`.
    - R3 answers it with `auto_ready:false`, so the web keeps polling.
  - A stored `parser_config` that cannot be parsed as a JSON object is permanent: `symbols.ConfigUnreadable`, with no
    `auto_ready`.
  - The eval runner keeps Detect's domains on a read error, as the fork does.
  - Live: coverage smoke 2/2 and retrieval smoke 3/3, logs clean. The read-failure answers are pin-verified only.
- **Sent to prod** (Ragflow Prod fixes session, 2026-11-22):
  - the lab's commit and the two texts, proposed as shared wording;
  - the note that prod's `get_by_id` swallows KB read errors;
  - a request for prod's (a)/(b) commit.
  - Open operator question: should the lab set the shared wording, or adopt prod's? If prod picks other texts, change
    the two constants in `internal/forkeval/symbols/symbols.go` and the pins that compare them.
- Worktree `ragflow_go-rc237ab` was removed after its merge.

## Next units

0. **RC-230: review prod's design r1** (arrived 2026-11-22, after this handover was first written).
   - File: ragflow_p1 `docs/develop/audits/prodbug_round4_20261025/design_RC230.md`, fork `1ddafe1b7`. Design only;
     operator OK on U1-U3 and D-1 is pending.
   - Register: RC-230 status updated. RC-241, RC-242 and RC-243 filed from prod's sol r1 (commit `9180a86fb`).
   - The review checks lab reach:
     - the vendored `dialog_service.py` and `vision_toggles.py` that U1-U3 touch;
     - whether RC-243's liveness gap exists in the lab's Go chat relay.
   - Report the result to prod by SendMessage.
1. **RC-237 (a), lab side:** when prod commits its fix, vendor it (`vendor_tool.py`), regenerate the wp9 goldens
   (`vision_sidecar/harness/wp9_store_goldens.py`), and change the Go `Select` text. The zero-candidate Select cells
   pin it. If prod also changes the domains Detect answers on a read failure, the same vendor route carries that.
2. **RC-239:** port prod's fix when prod sends it. The lab spot is `DatasetChunkMethodBlock`.
3. **RC-230:** review prod's design when it arrives, then vendor it.
4. **RC-240 prod half:** prod's own work. Update the register when prod reports.
5. RC-232b and RC-236 are parked; nothing to do.

## Observation (not a register entry)

The preflight saw 31 `artifact_enrichment` task rows at progress -1 (failed). They are not running. Their age and
cause were not checked this session.
