# Handover 2026-12-11o (lab session): U3 implementer brief written; implementer not spawned (budget)

Supersedes 11n. 11n's "State" still holds; its register facts are unchanged. Next free register number: **RC-696** (RC-678 to RC-695 registered after 11o from prod relay sessions 47-49; the U3
implementer spawn is still pending, and a relay wake is armed for after the 5h reset).

## Update 2026-12-12 (session 3723c8f2)

- Budget: the 5h and weekly windows reset (both about 0 %). Nothing blocks "Next" step 1 any more: spawn the U3a
  implementer now.
- Registered from prod relays 47-49: RC-678 to RC-695 (lab commits `c7c6012743`, `54034a9c63`, `3f890efe40`). Next
  free: RC-696.
- Prod RC-647 / manual-add (inv 328/329): the operator chose "Fable fold-in + Grok" (prod session 51), which
  supersedes decision (a). Recorded in the register. Prod's work; nothing for the lab beyond registering relays.
- The working tree is clean except the pre-existing `AGENTS.md` modification and the untracked `.codegraph/` and
  `.serena/`.

## Budget

At the end of this session the 5h window was about 87 % and weekly about 88 % (weekly resets about 7.5 h after 11o).
The implementer was therefore not spawned here. Reviewer rule and the Fable LIMIT RULE are as in 11n.

## Done in 11o

- Checked on the merged tree: U2 is in (`foldInflightToHead` at `scheduler.go:225`, `reclaimOne` gone), and the U3
  design §2.3 (design lines 442-546) is complete: N=3 (A3), re-arm rule OQ8 (b), and pins T1-T25.
- Wrote `docs/develop/audits/rc649_u3_implementer_brief.md`.
  - It splits U3 into **U3a** (schema, migration, scheduler, retry endpoint; T1-T14, T20, T23-T25, O13b) and **U3b**
    (consumer exits; T15-T19).
  - **U3c** (status and web, T21-T22) gets its own brief later, with the web bundle-load gate.
- The brief makes one stated assumption that the design did not fix: the retry endpoint's route and gate (`POST
  …/compilation/retry`, the gate copied from the nearest dataset-write route). The U3 diff review must check it.
- RC-672 is recorded in the brief as a gap U3 does not close. Its trace (the wiki contribution's fate for
  delete-then-complete in one batch) is a lead task before U4.

## Next

1. Spawn one `implementer` with the U3 brief, stage U3a first. Per the brief, the worktree must first be
   fast-forwarded to `spike/go-qdrant-rc1`, then `codegraph sync`. Then run U3b.
2. U3 diff review: `codex-code-reviewer`, with the lock/retry question and the retry-endpoint gate as the named
   questions. Per 11n's reviewer rule, Sol for this state-machine diff.
3. Then the RC-672 trace, then U4 (§2.4), U6, U5. U7 stays blocked.
4. Carried from 11n: design §4's queue check and `--migrate` before any lab deploy (U3 adds a fork-step column, so
   `--migrate` with the app stopped is mandatory). RC-673 waits on prod's RC-643 fix. Worktree cleanup is optional.
