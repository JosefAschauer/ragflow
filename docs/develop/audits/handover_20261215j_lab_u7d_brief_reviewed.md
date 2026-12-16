# Handover 2026-12-15j (lab session): U7d brief written, Terra r1 folded, dry run clean; implementer next

This replaces 15i. The next free register number is **RC-772**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `python3 ~/.claude/tools/daily_budget.py` before every fan-out. At 15j: day 3, weekly 64 % against an allowance
of 66.7 (headroom **+1.2**, stop line 65.2). The U7d implementer is a long Sonnet run. Check the budget first. If it
says STOP, do not launch: write that down and tell the operator.

## Done this session

- **U7d brief** `audits/rc649_u7d_implementer_brief.md` (design B4, M6: `doc_deleted` in the row-delete tx,
  `enqueueDeletedBestEffort` on the three exits after the first sweep, pre-S exits nothing, nil engine now enqueues).
  - Inputs (explorer sweeps, not reviewed; column-7 predictions not binding):
    - `audits/rc649_u7d_remap_sweep_20261215.md`;
    - `audits/rc649_u7d_third_party_waiters_20261215.md`. These are the RC-767-shape waiters. The non-fork
      `ApplyDatasetParserConfig` kb→document order is the **known** L18 exception, not new.
  - Gate `scripted_steps_20261212/u7d_gate.sh`: the `it di` key carries the lab qdrant-go env from `x7_gate.sh`.
    Anchors `u7d_anchors.txt`: 26/26.
  - **Terra r1: REWORK, folded** (`audits/rc649_u7d_brief_review_terra_r1.md`, record in the brief).
    - F1 BLOCKER: `cleanup_file_key_test.go:49` is added to `ALLOW` and the re-maps.
    - F3 MAJOR: D10m now counts the GRANTED X locks on `document` and `knowledgebase` (U7b P7 query).
    - F5: the dataset-log half of D3 is its own GUARD cell, D3l.
    - The other findings are text.
    - No round 2 (prose).
  - **Dry run** at `d918ad8d5a` (`build-wp17/u7d-dryrun/dryrun.out`): go ok; du 13/13, kcu 1/1, di 5/5 cited PASS.
    Only 3 SKIPs remain (fork validator goldens; none a cell or a cited test).
  - The dry run predates the fold. The fold changed only `ALLOW` and `CELLS[kcu]`, and both are checked only under
    `CHECK_NAMES=1` or on touched files. A re-run is not needed.
- **Register (prod relays, session 83/84):**
  - RC-768: dataflow template `ParserParam` failure (prod C).
  - RC-769: KB-level raptor queue with no consumer (prod B).
  - RC-770: the K4 debug run reads a bucket the body chooses (prod B, not exercised).
  - RC-771: `memory_ids` without a tenant predicate, read and write. Prod B, confirmed by read: DSL save does not
    validate it.
  - Lab reach is **open** for all four. Numbers sent to the prod session.
- Commits (main tree): `49d27456b3`, `d3ae2796cd`, `e84404062f`, `ad36ebe90b`, `4b300b25ed`, plus this handover.

## Next

1. **Launch the U7d implementer** (agent `implementer`, Sonnet, `/home/jo/rf/ragflow_go-u7`, base `d918ad8d5a`) with
   the brief as written. Then:
   - lead re-check: gate on the commit, and Serena `find_referencing_symbols` on the step-1 symbols;
   - diff review: Sol or Terra r1. A strong-reviewer pass is justified only if the diff touches the tx/lock order
     beyond the brief.
2. Then U7e2 (P7b only), the U7 deploy checklist (with RC-767's hold measurement), T6 at the U7 merge, and RC-383.
3. Lab reach checks for RC-768..771 (class each; a deep Go-twin check only on census-used go-live routes).

## Carried

- RC-68's deferred live checks run at the P-SYNC syncer deploy.
- RC-748/749: their prod classes are still to come.
- Merged worktrees that can be removed: the 14u list and `-rc68r1`.
- MEMORY.md is about 19.6 KB; compacting it is due.

## Housekeeping

- The operator's `AGENTS.md` change stays unstaged.
- `rc649/u7` is unchanged this session (`d918ad8d5a`).
- Next session: opus/medium was enough for this lead work.
