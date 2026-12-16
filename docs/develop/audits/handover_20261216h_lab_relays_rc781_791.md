# Handover 2026-12-16h (lab session): prod relays RC-781..RC-791

This replaces 16g. The next free register number is **RC-792**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `daily_budget.py` before every launch.

## Done this session (register only; every commit stages the register alone)

- `3de257df38`, `4dbf8bfefa`: RC-781 corrections (triggers T1 to T3, victims that are queued but not collected);
  prod FIXED, not live (`8fe2b1bb2e`).
- `127ad30d0b`: RC-783 and RC-784 FIXED in prod, not live (`995ced6568`). Lab twin checks keep D.
- `96916c80a9`: RC-782 correction (only a JSON `null` dsl triggers it; it reaches every dataflow type). FIXED in
  prod, not live (`579138c5c9`). The lab twin check keeps D.
- `d825493855`: RC-777, RC-779 and RC-780 corrections (prod enumeration r1 at `2eacb806f8`). Lab classes stand.
  New: RC-785 (N1) and RC-786 (N2), both prod C and lab D. A failure-path variant is attached to RC-321.
- `dbae85ac81`: RC-787. The dataset delete never cancels or waits for KB-level tasks. Prod C, lab D provisional.
- `49e5fb2399`: RC-788 (settle-then-ack; prod B, lab UNSETTLED), RC-789 (index pause; prod C, lab D), RC-790
  (delete replay and SDK partials; prod C, lab C) and RC-791 (Go create without a tenant lock; lab C). RC-787
  records prod's B2 r1 barrier.
- Tally: C 170, D 112, UNSETTLED 3, all records 469.
- Prod has every number and every lab twin result.

## Open lab traces (each named "Not traced" in its entry)

- **RC-788 UNSETTLED:** which lab consumer runs the vendored `task_executor.py` `collect`/`handle_task` (for
  example for artifact-enrichment `task` rows), and whether the Go ingestor acks after a failed terminal write.
- **RC-787 D provisional:**
  - whether lab compilation, structure, wiki and skill builds, or KB-level tasks the sidecar schedules, run
    outside `ingestion_task`;
  - whether the Go visual-graph auto-start publishes before its pointer.
- **RC-777:** whether lab KB-level and memory tasks are `ingestion_task` rows that `ingestionTasks` selects.
- **RC-783 lab-only difference, not classified:** the Go debug run executes the latest *published* canvas
  version, not the canvas row's `dsl`. Do unpublished edits reach a debug run?
- **RC-779 and RC-791:** the Go API-key and beta auth (`resolveAPITokenIdentity`) never checks `is_active`. Prod
  passes the matching prod gap to the operator as a security question.

## Next (ask the operator)

1. Remove the 9 more merged worktrees: `-p-parsers`, `-prc267u0`, `-r1`, `-rc507`, `-rc650x6`, `-rc710`, `-u0`,
   `-u14t`, `-u8`. Unmerged and kept: `-prc267` and `_rc19_detector`.
2. Settle one of the open lab traces above (RC-788 first: it is UNSETTLED).
3. Any new prod relay. Prod units B1 to B5 are in planning, and status updates will follow.

## Carried

- Unchanged from 16g: RC-68's deferred live checks at P-SYNC, RC-748 and RC-749's prod classes, RC-771's lab
  residual, the optional U7d D3 mutant, RC-775's trigger items, and RC-767's measurement (needs the operator's OK).
- The operator's `AGENTS.md` change stays unstaged.
