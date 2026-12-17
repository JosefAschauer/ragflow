# Handover 2026-12-17c (lab session): RC-777 traced (lab C); B4 relay registered

This replaces 17b. The next free register number is **RC-796**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `daily_budget.py` (with `python3`; the file is not executable) before every launch. On 2026-12-17 (17c end) it
reported weekly 78 % with +20.5 headroom, exit 0.

## Done this session (register only, commits `bc4e5ebd65` and the follow-up fix commit after it)

- The operator picked "trace RC-777's memory half".
  - **RC-777 lab D → C.** The KB-level half fired the entry's own condition:
    - lab knowledge compile runs on scheduler rows, not `ingestion_task`;
    - the Go user delete removes those rows but neither cancels nor waits for a live claim.

    This is RC-787's shape on the user-delete route, and the fix shape is shared: cancel the claim under the
    scheduler lock, then refuse or wait.
  - The memory half is closed.
    - Memory tasks are not `ingestion_task` rows either.
    - On qdrant, both router surfaces refuse every memory store create and insert.
    - The delete refuses, before any change, a user who owns memories (L17).
    - The lab has 0 memories.
- Prod relays registered:
  - B4 enumeration r1 (`2e6d259133`): RC-794 merged into RC-334 (stub counted DONE, like RC-238). RC-334 now holds
    prod B, variants (a)-(e) and the Go reads, including memory `Claim` and a duplicate RUNNING message.
  - RC-788 is latent in prod data (pre-fix leftovers); two more swallowing writers are attached.
  - New **RC-795** (prod latent, lab D): a successful dataflow run with no chunks gets no terminal write.
  - RC-792 prod twin: B (B1 residual R12). RC-793 confirmed in `ragflow_test`.
- Tally: DONE 172, C 173, D 113, all records 473.
- Prod got the numbers and the RC-777 result by SendMessage (no reply owed). Prod's memory notice: an append to
  `reference_agy_neon_headless_review.md`; no rule changed.
- The RC-777 trace is lead-read and has no Codex review. The advisor checked it, and its follow-ups are folded in:
  - header lines for RC-777 and RC-792;
  - the user-route bucket recreate marked INFERRED (`RecordPageEdit` re-reads no KB row);
  - RC-795's lab D rests on the unreached ack site;
  - an RC-787 pointer to RC-777.

  A Sol review of the RC-777 and RC-334 entry text is optional.

## Open lab traces

- **RC-783:** does a Go debug run see unpublished canvas edits?
- **RC-779 and RC-791:** `resolveAPITokenIdentity` never checks `is_active` (a security question for the operator).
- **RC-334 (e), lab residual:** two ingestor processes on a non-fork dataset (the claim is in-process). Not traced;
  the lab runs one ingestor.

## Next (ask the operator)

1. Remove the 9 merged worktrees: `-p-parsers`, `-prc267u0`, `-r1`, `-rc507`, `-rc650x6`, `-rc710`, `-u0`, `-u14t`,
   `-u8`. Keep `-prc267` and `_rc19_detector`.
2. Another open trace (RC-783 is the natural next one).
3. Design the shared RC-787/RC-777/RC-792 compile-claim fix (a go-live delete unit), if the operator wants it now.
4. Any new prod relay.

## Carried

- Unchanged from 17b:
  - RC-68's deferred live checks at P-SYNC;
  - RC-748 and RC-749's prod classes;
  - RC-771's lab residual;
  - the optional U7d D3 mutant;
  - RC-775's trigger items;
  - RC-767's measurement (needs the operator's OK).
- The operator's `AGENTS.md` change stays unstaged.
