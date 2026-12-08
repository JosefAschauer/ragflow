# Handover 2026-12-08h (lab session): WP17 U3 layer 5 round 3a staged; next is round 3b

## State
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (branch `wp17/merge-v110`, HEAD `72032afa8`,
  `MERGE_HEAD` `43ee1ef65`). The working tree equals the index, which is tree `f7dd760d8`.
- **Current snapshot: `refs/wp17/u3-l5r3a` = `c5e410839`** (parents `72032afa8`, `v1.1.0`). Previous: `u3-l5r2` =
  `96aef0d42`.
- **Index danger, unchanged:** never run `merge --abort`, `reset`, `checkout`, `restore`, `stash` or `add -A` in the
  worktree. To recover: `git read-tree <snapshot>`.
- **Known red after 3a (owned elsewhere):**
  - `cmd/fork_abstain_test.go:41`: tag `HelpFlag *bool`; layer 6. `./cmd/...` is in every later compile gate as a
    known FAIL.
  - `handler`: Dify ×2 (3c, R3-2) and P-M1 (3c, C1).
  - `ingestion/task` wiki-vectorless fixture (3d).
  - `tools/buildguard`: 14 rows (3e).
  - `ingestion/service` (3b).
  - `server/bootstrap` `TestWorkflowRetrievalUsesSharedDatasetEmbedding` (3b, Q-TT).
  - `admin`, `agent/retrievalbridge`, `agent/tool` (3c and 3b, as in `report_layer5_r2.md`).
- The `knowledge_compile` probe overlay (`u3-work/l5/r2/probe/`) is no longer needed.
- **Environment:**
  - Plan §8 "U3 environment".
  - Runner: `inputs/u3/wp17run.sh`.
  - Mutant runner: `u3-work/mutate.sh` with `MUT_ROOT=.../u3-work/l5/<round>`.
- **HEAD reads:** run `git -C /home/jo/rf/ragflow_go-wp17 show 72032afa8:<path>`. The main checkout's production Go
  equals HEAD.
- **CodeGraph:**
  - Run `codegraph sync /home/jo/rf/ragflow_go-wp17` before each sub-round.
  - It misses interface dispatch and method values. Back each such check with a literal grep, because the implementer
    has no Serena.
  - Never cut an enumeration with `head`.
- **Brief template:** `u3-work/l5/r3a/brief.md` (hard facts, per-item facts, delta gate, staging per item). Subagents
  cannot write report files: the lead saves their reply into `inputs/u3/`.

## Next, in order
1. **3b, `ingestion/service`.** The rulings are in `report_layer5_r2.md` (and r1 Q-C17); hard facts come from
   `report_layer5_r2.md` "Part B.1" and `r2/notes.md`.
   - **C17 (conditional):** read the `fork_redelivery` coverage first.
   - **DR cells:** read `nil_database_guard_test.go` first.
   - **DZ-a/b, DL ×2, C20, R3-4.** R3-4 sets the owner on the test's own kb.
   - **R3-5:** run the statement trace first.
   - **Q-TT `forkmodetest.Off`:** covers the two tag tests, plus `server/bootstrap`
     `TestWorkflowRetrievalUsesSharedDatasetEmbedding`. Read what that test pins first.
   - Snapshot after the sub-round.
2. **3c, then 3d, then 3e, as in handover 08g.**
   - **3c:** C1/P-M1, C23, RV-4 (a), R3-2, R3-3, R3-6, Q-TN.
   - **3d:** D3b, after resolving Q-HL first, and the `ingestion/task` fixture.
   - **3e:** BG-PY.
   - **`tools/buildguard` and `./cmd/...` (known FAIL) are in every gate.**
3. **Layer 6 and the rest**, as in handover 08f "Next" item 3 and the 08g additions. New from 3a
   (`report_layer5_r3a.md` rulings):
   - `cmd/fork_abstain_test.go` `HelpFlag`.
   - Chatter mode registers no retrieval adapter: check, then rule.
   - **U3-end checks:**
     - the binary `--help` and `ld.lld` check in the app image (the host glibc is too old);
     - the API smoke includes one agent-tool retrieval of a fork dataset (the `f1-c` gap).
   - **U14 record:**
     - the router comment above `registerWikiPageVersionRoutesEE` diverges from the tag;
     - the `ee` route collision cannot be shown in CE.

## Done this session
- **Round 3a (C46, F-1, D1-H, D1-KC)** was implemented by a fresh implementer.
  - The lead verified the tree and diff, re-ran the no-tag compile and the five pins, and read the F-1/D1-H
    production diff and a mutant log.
  - The lead took the snapshot and ruled.
- Record: `inputs/u3/report_layer5_r3a.md`. The ledger checkpoint and this handover are in one docs commit.

## Binding carried forward
- Everything in 08g "Binding carried forward", and the 3a rulings.
