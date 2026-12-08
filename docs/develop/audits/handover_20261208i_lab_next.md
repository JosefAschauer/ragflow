# Handover 2026-12-08i (lab session): WP17 U3 layer 5 round 3b staged; next is round 3c

## State
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (branch `wp17/merge-v110`, HEAD `72032afa8`,
  `MERGE_HEAD` `43ee1ef65`). The working tree equals the index, which is tree `8f4b32441`.
- **Current snapshot: `refs/wp17/u3-l5r3b` = `47846d666`** (parents `72032afa8`, `v1.1.0`). Previous: `u3-l5r3a` =
  `c5e410839`.
- **Index danger, unchanged:** never run `merge --abort`, `reset`, `checkout`, `restore`, `stash` or `add -A` in the
  worktree. To recover: `git read-tree <snapshot>`.
- **Known red after 3b (owned elsewhere):**
  - `cmd/fork_abstain_test.go:41`: the tag's `HelpFlag *bool`; layer 6. `./cmd/...` stays in every compile gate as a
    known FAIL.
  - `handler`: Dify ×2 (R3-2) and P-M1 (C1); `admin` (Q-TN); `agent/retrievalbridge` (R3-3). All four are 3c.
  - `ingestion/task` wiki-vectorless fixture (3d).
  - `tools/buildguard`: 14 rows (3e).
  - `ingestion/service`, `agent/tool` and `server/bootstrap` are green now.
- **Environment:** as in 08h. Plan §8 "U3 environment"; runner `inputs/u3/wp17run.sh`; mutant runner
  `u3-work/mutate.sh` with `MUT_ROOT=.../u3-work/l5/<round>`; HEAD reads via `git -C /home/jo/rf/ragflow_go-wp17 show
  72032afa8:<path>`.
- **CodeGraph:** run `codegraph sync /home/jo/rf/ragflow_go-wp17` before each sub-round. It misses interface dispatch,
  func fields and method values; back those with a literal grep, because the implementer has no Serena. Never cut an
  enumeration with `head`.
- **Brief template:** `u3-work/l5/r3b/brief.md`. Lead facts go per item; read-first decisions are settled by the lead
  in the brief, not left to the implementer. A test that was never green gets a mutant in the production code it
  covers. Subagents cannot write report files: the lead saves their reply into `inputs/u3/`.

## Next, in order
1. **3c: C1/P-M1, C23, RV-4 (a), R3-2, R3-3, R3-6, Q-TN.** Rulings are in `report_layer5_r1.md` (Q-C23, Q-RV4, C1
   row) and `report_layer5_r2.md` (R3-2, R3-3, R3-6, Q-TN). Hard facts: `report_layer5_r2.md` "Part B.1". Snapshot
   afterwards.
2. **3d:** D3b, after resolving Q-HL first (`report_layer5_r3_7.md` rulings), and the `ingestion/task` fixture.
3. **3e:** BG-PY: reword the 14 comments, guard byte-identical.
4. **Layer 6 and the rest,** as in 08f item 3, plus the 08g and 08h additions. Unchanged items:
   - `HelpFlag`;
   - the chatter retrieval adapter;
   - U3-end: binary `--help` and `ld.lld` in the app image;
   - U3-end: the API smoke with one agent-tool retrieval of a fork dataset (`f1-c`); it also covers 3b's Q-TT (ii)
     bootstrap wiring;
   - U14: the router comment and the `ee` route collision.
   - **New for U14 from 3b:** `doc_state_test.go`, `retrieval_batch_test.go` and `bootstrap/retrieval_test.go` (tag
     files) carry lab cells or `forkmodetest.Off`. The C17 consequence in ee is in the 3b rulings.

## Done this session
- **Round 3b was implemented by a fresh implementer.** The items were Q-TT, DR, R3-4, R3-5, DZ-a/b, DL ×2, C20 and
  C17; the only production change is C17.
- **The lead checked it:** tree and diff verified, the three packages' unit tier re-run (all ok), and one C20 mutant
  re-run (red on its own cell).
- **The lead then took the snapshot and ruled.** Record: `inputs/u3/report_layer5_r3b.md`. The ledger checkpoint and
  this handover are in one docs commit.

## Binding carried forward
- Everything in 08h "Binding carried forward", the 3a rulings and the 3b rulings.
