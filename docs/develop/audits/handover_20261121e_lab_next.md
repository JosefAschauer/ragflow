# Lab handover 2026-11-21 (e) → next lab session

Supersedes `handover_20261121d_lab_next.md`. The State section of `handover_20261121b_lab_next.md` still holds for the
services and tools. This session is the only writer of the production bug register.

## Lab runtime (changed)

- api, ingestor and admin run Go `4a5988ea` (built from `cb322b026`). Rollback:
  `backups/ragflow_server.pre-rc233-20261121T194612` (`81d4eca3`).
- Web runs `dist-cb322b026`. Rollback: `dist-7a704da19`.

## Since (d)

- **RC-231 (lab half):** the 25 `corpusGaps*` keys are translated in zh (`26c12d58b`; sol r1 SHIP WITH FIXES,
  applied).
  - The ratchet is down to 62: 58 fork-form keys plus 4 `artifactGrouping*` keys. Prod's zh pass covers all 62 plus
    the 13 `parserLabel.*` keys (prod ack).
  - These translations shipped with `dist-cb322b026`.
- **Operator rulings 2026-11-21** (recorded in the register):
  - RC-232b and RC-236 are PARKED (C5).
  - RC-230 and RC-231 ownership is confirmed.
  - RC-233 is approved as designed, with RC-237 (a) and (b) on prod's side.
- **RC-233 lab side: DEPLOYED.** Commit `f1cf072c8`, merge `cb322b026`, record
  `audits/rc233_auto_view_20261121/deploy.md` (live smoke 9/9).
  - Prod has been told. Prod implements its own side: the accessible check, the web changes, and RC-237 (a)/(b).
- **Register:**
  - RC-237 (b) gains the R3 polling consequence (sol F1). It was sent to prod with the suggestion of a transient
    answer.
  - RC-238 is withdrawn. It was a probe error: the probe read `parser_config`, while a fork dataset exposes
    `fork_parser_config`. The RC-233 throwaway smoke then ran in the design's form, 11/11.
  - RC-239 is filed (prod + lab, Low, candidate; from prod): a chunk-method switch alone resets `symbol_domain`,
    because it is not among the carried-over vision keys.
- Worktree `ragflow_go-rc233` was removed (merged).

## Next units

1. **RC-239:** port prod's fix when prod sends it. The lab spot is `DatasetChunkMethodBlock`.
2. **RC-237 (c), lab only:** R2's request-bound `Maps.Get` can kill the probe worker. `RefreshAsync` now exists; R2
   could reuse it (design sketch needed first).
3. **RC-231:** port prod's zh values when prod messages; shrink the ratchet to 0.
4. **RC-230:** review prod's design when it arrives, then vendor it.
5. RC-232b and RC-236 are parked; nothing to do.
