# Handover 2026-12-17b (lab session): RC-787 traced (lab C); RC-792..794 numbered

This replaces 17a. The next free register number is **RC-795**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `daily_budget.py` before every launch. On 2026-12-17 it reported weekly 76 % with +22.5 headroom.

## Done this session (register only, commit `2c8ddb554d`)

- The operator picked "trace RC-787".
  - Lab D provisional → **C**. The advisor's check found that the entry's tripwire had fired: knowledge compile runs
    on its own scheduler rows, and `deleteDataset` neither cancels nor waits for a claim.
  - An in-flight batch can still record wiki page commits after the bucket removal (MinIO `Put` recreates the
    bucket; the `file_commit` rows stay).
  - There is also an admit→create TOCTOU window for an orphan `chunks_` collection (inferred, untested).
  - Model calls run before the first knowledgebase-row read.
  - Chunk writes are refused once the row is gone (`AdmitCreate`).
  - Neither skill indexing (per space) nor the sidecar (schedules nothing) is affected. The visual graph is fenced by
    token, so it has no twin either.
- New **RC-792** (lab Go only, C): the dataset delete leaves the `knowledge_compile_docs*` and `file_commit` rows. The
  live lab has 7 and 15 orphans. Prod's `file_commit` twin: not read.
- Prod relay (unit B plan r3, `1261ed985e`) numbered:
  - **RC-793** (N1, a visual_graph index pause or wipe raises ValueError): prod B, lab D;
  - **RC-794** (N2, a redelivered row at progress 1 runs again): prod B, lab D. The Go memory-task twin was not read.
- Tally: C 172, D 114, UNSETTLED 2, all records 472.
- Prod got the numbers, the RC-787 result and the visual-graph token-fence note by SendMessage (to "Ragflow Prod
  fixes"). Prod was asked to report its `file_commit` twin for RC-792.
- The writer enumeration from this trace is in the RC-787 entry. The scratch table was not kept.
- The RC-787 trace is lead-read and unreviewed. A Sol review of the RC-787/792 entry text is optional.

## Open lab traces (unchanged from 17a unless noted)

- **RC-777:** whether lab KB-level and memory tasks are `ingestion_task` rows that `ingestionTasks` selects. The
  RC-787 reads answer the knowledge-compile half: it runs on its own scheduler rows. Memory still needs a trace.
- **RC-783:** does a Go debug run see unpublished canvas edits?
- **RC-779 and RC-791:** `resolveAPITokenIdentity` never checks `is_active` (a security question for the operator).

## Next (ask the operator)

1. Remove the 9 merged worktrees: `-p-parsers`, `-prc267u0`, `-r1`, `-rc507`, `-rc650x6`, `-rc710`, `-u0`, `-u14t`,
   `-u8`. Keep `-prc267` and `_rc19_detector`.
2. Another open trace (RC-777's memory half is the natural next one).
3. Any new prod relay (prod's next step is the B4 enumeration).

## Carried

- Unchanged from 17a:
  - RC-68's deferred live checks at P-SYNC;
  - RC-748 and RC-749's prod classes;
  - RC-771's lab residual;
  - the optional U7d D3 mutant;
  - RC-775's trigger items;
  - RC-767's measurement (needs the operator's OK).
- The operator's `AGENTS.md` change stays unstaged.
