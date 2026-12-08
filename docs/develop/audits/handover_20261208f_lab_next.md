# Handover 2026-12-08f (lab session): WP17 U3 layer 5 rounds 1-2 done; next is R3-7, then round 3

## State
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (branch `wp17/merge-v110`, HEAD `72032afa8`,
  `MERGE_HEAD` `43ee1ef65`). The working tree equals the index, and the index is layer 5 round 2's result (tree
  `fdab4acb0`).
- **Current snapshot: `refs/wp17/u3-l5r2` = `96aef0d42`** (tree `fdab4acb0`; parents `72032afa8`, `v1.1.0`). Earlier
  ones: `u2-snapshot`, `u3-l1`, `u3-l2`, `u3-l3pre`, `u3-l3`, `u3-l4a`, `u3-l4b-pre`, `u3-l4b-unit`, `u3-l4`
  (`1d6344cd9`).
- **Red by design until round 3a:**
  - `ingestion/knowledge_compile`: `vectorless_store_test.go:84`, D1-KC;
  - `server/api`: F-1 at `server.go:217` and `fork_retrieval_kind_test.go:395,401`.
  - Keep both enumerable with the read-only overlay `u3-work/l5/r2/probe/` (mount in `r2/probe_mounts.txt`).
- **Index danger, unchanged:** never run `merge --abort`, `reset`, `checkout`, `restore`, `stash` or `add -A` in the
  worktree. To recover: `git read-tree <snapshot>`.
- **Environment:** plan §8 "U3 environment" and `inputs/u3/wp17run.sh` (`build` | `test` | `mysql`).
- **Mutant runner:** `u3-work/mutate.sh` with `MUT_ROOT=/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l5`; its
  default is `l4`.
- **The main checkout is not the merge HEAD.** Read HEAD as `git -C /home/jo/rf/ragflow_go-wp17 show
  72032afa8:<path>`.
- **CodeGraph:** run `codegraph sync /home/jo/rf/ragflow_go-wp17` before R3-7 and before each sub-round's impact
  checks. `init` does not rebuild an existing index.
- **Records** (`inputs/u3/`):
  - `report_layer5_r1.md` and **`report_layer5_r2.md`**, whose "Lead rulings" are binding (the r2 rulings supersede
    parts of r1, as marked there);
  - the earlier layer reports and `brief_u3.md`. Its scratchpad paths and recovery point are stale; the r1/r2 briefs
    in `u3-work/l5/` show the overrides.
- **Subagents cannot write report files.** Their report is their reply text; the lead saves it into `inputs/u3/`.

## Next, in order
1. **R3-7, a read-only unit** (an `explorer` or `implementer` in read-only mode; `report_layer5_r2.md` "Lead
   rulings", R3-7). It has two parts:
   - lost production callers of every PLAN-kept capability's symbols, HEAD against the tree;
   - a line-read of the pattern-only sweep rows, production files first.

   The lead rules on its list. Its rows join round 3.
2. **Round 3 as sequential sub-rounds, with a lead snapshot between each** (fresh implementer when one's context is
   spent):
   - **3a, wiring:**
     - F-1 is a behaviour item. Agent tools must get the lab's wrapped fork-retrieval adapter, not the tag's plain
       bootstrap one; pin it with a mutant that keeps the tag's registration.
     - C46: all four of HEAD's route groups, `server/api` wiring, and a pin on the real router.
     - D1-H: the handler's `RecordPageEdit`.
     - D1-KC.
   - **3b, `ingestion/service`:**
     - C17, conditional on reading `fork_redelivery` coverage first; otherwise stop and report.
     - The DR cells: the new "fork mode on, no profile → delete" lab cell; "profile unreadable" with a real read
       error. Read `nil_database_guard_test.go` before ruling on the nil-DB panic.
     - DZ-a/b, DL ×2, C20, R3-4.
     - R3-5: trace first.
     - Q-TT `forkmodetest.Off` in the two tag tests.
   - **3c, handler, agent and admin:** C1/P-M1, C23 (source shape), RV-4 (a), R3-2, R3-3, R3-6, Q-TN (the tag test
     takes U+2018).
   - **3d:** D3b (`deprecatedHTML4Excel`, its migration comment, the CSV and XLSX pins, a log-capture cell) and the
     `ingestion/task` wiki-vectorless fixture.
   - **3e, BG-PY last:** reword the 14 comments and leave the guard byte-identical.
   - **`tools/buildguard` is in every sub-round's gate.**
3. **Layer 6, then the rest:**
   - Layer 6, as in handover 08e, plus the C5 readiness pins (Q-C5).
   - Layer 7 (web), plus three web rows that look like lost fork UI: `setting/index.tsx` fork-profile route,
     `document-viewer/index.tsx`, `dataset-action-cell.tsx` (`report_layer5_r2.md` non-Go rows), and the web
     `task_page_size` type fields.
   - The rest of U3 and the diff review, as in handover 08e "Next" 4-5, with these additions:
     - **a sidecar-backed run** of the RV-4 (b) real-validator cell and layer 4's two skipped fork-validator tests,
       as a `-c` test binary in the lab app image (memory `reference_go_lab_test_from_worktree`). Until it runs, the
       RV-4 (b) cell has no mutant and has never been green or red;
     - **astra questions:** `fork_document.go:298` (C17), and the done-gate's event lock if R3-5's trace puts it
       inside the gate's transaction.
   - Every `dropped_lines.py` row must be explained (PLAN §7 U3). The fixed script copy is
     `u3-work/l5/r2/dropped_lines.py`; the record copy `inputs/dropped_lines.py` gets the fix with the rest-of-U3
     item.

## Done this session
- **RC-564: lab class A (provisional) → C** (register `29b7fa336`). Reasons: no census row (RC-123 precedent); the
  read runs inside the metadata lock; lab Qdrant writes with `wait=true`. The entry names the triggers and the fix
  unit.
- **Layer 5 round 1** (enumeration) and **round 2** (compile fixes, staged), each with its lead check and rulings.
- **Lead re-run:** the no-tag compile only (159 `ok`). Gate A's tagged compiles and the unit runs are
  implementer-run.

## For U14 (new in layer 5)
- The tag's `TestCreateUserNickname` carries the lab's U+2018 tenant suffix (Q-TN).
- The tag's two upstream tests run with `forkmodetest.Off` (Q-TT).
- In ee, the kept `registerWikiPageVersionRoutesEE` could collide with the restored dataset commit group; CE cannot
  show it.

## Binding carried forward
- Everything in handover 08e's "Binding carried forward" and "For U14".
- **Lead process:**
  - enumerate before fixing;
  - one sub-round per import cluster;
  - the lead re-runs the gate, takes a snapshot, saves the report with the rulings, and commits the docs;
  - verify a "no caller" or "not present" claim without a truncating `head`.
