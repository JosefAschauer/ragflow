# Handover 2026-12-17a (lab session): RC-788 settled for the lab (D)

This replaces 16h. The next free register number is still **RC-792**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `daily_budget.py` before every launch. On 2026-12-17 it reported weekly 75 % with +6.8 headroom.

## Done this session (register only; each commit stages the register alone)

- The operator picked "trace RC-788".
- `0aa560d514`: RC-788 lab UNSETTLED → D.
  - No lab process runs the vendored `collect`/`handle_task`: Go modes only, a `docker top` listing, the
    `__main__`-only loop, and the guarded `_import_executor` sites.
  - No Go consumer acks after a failed terminal write.
- `23a84a0a3c`: added evidence after the advisor review:
  - the syncer, knowledge-compile, admin-test and gate reads;
  - the enrichment sweep bound;
  - the default-ack branch.

  Neither commit changed the class.
- Tally: C 170, D 113, UNSETTLED 2 (RC-97, RC-328), all records 469.
- Prod received the twin result by SendMessage (to "Ragflow Prod fixes"), including that the Go stale-enrichment
  sweep may help unit B4. The follow-up commit changed no relayed fact, so prod got no second message.
- Recorded in the entry, not numbered:
  - the knowledge-compile terminal log write after `Ack` that only warns (display-only);
  - the admin pull endpoint with `AckPolicy=ACK`, an explicit operator drain.

## Open lab traces (each named "Not traced" in its entry)

- **RC-787 D provisional:**
  - whether lab compilation, structure, wiki and skill builds, or KB-level tasks the sidecar schedules, run
    outside `ingestion_task`;
  - whether the Go visual-graph auto-start publishes before its pointer.

  The RC-788 reads now show that knowledge compile runs on its own scheduler rows (`knowledge_compile/consumer.go`),
  not on `ingestion_task`. Start there.
- **RC-777:** whether lab KB-level and memory tasks are `ingestion_task` rows that `ingestionTasks` selects. Memory
  uses `memory_task` plus `task` (`dao/memory_task.go`), not `ingestion_task`.
- **RC-783 lab-only difference, not classified:** the Go debug run executes the latest *published* canvas
  version. Do unpublished edits reach a debug run?
- **RC-779 and RC-791:** `resolveAPITokenIdentity` never checks `is_active` (a security question for the operator).

## Next (ask the operator)

1. Remove the 9 merged worktrees: `-p-parsers`, `-prc267u0`, `-r1`, `-rc507`, `-rc650x6`, `-rc710`, `-u0`,
   `-u14t`, `-u8`. Keep the unmerged `-prc267` and `_rc19_detector`.
2. Settle another open trace (RC-787 is the natural next one).
3. Any new prod relay. Prod units B1 to B5 are in planning.

## Carried

- Unchanged from 16h and 16g:
  - RC-68's deferred live checks at P-SYNC;
  - RC-748 and RC-749's prod classes;
  - RC-771's lab residual;
  - the optional U7d D3 mutant;
  - RC-775's trigger items;
  - RC-767's measurement (needs the operator's OK).
- The operator's `AGENTS.md` change stays unstaged.
