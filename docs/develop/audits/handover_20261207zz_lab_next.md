# Lab handover 2026-12-07zz → next lab session

This file supersedes `handover_20261207z_lab_next.md`. The following stay binding in full:
- 07w's binding line and the process notes of 07w, 07x, 07y and 07z;
- 07w "Next" items 3 and 4;
- 07y's D5 additions and the two that 07z added.

This file replaces 07z "Done" and "Next".

## Done this session (WP17 step 1, 07w item 2; `audits/upstream_delta_v110_20261207/`)

### Commits

- `7317c85e7`, part 1: the 24 explorer `yes` rows were verified. 7 stayed `yes` and 17 went to `no`.
  - The DESIGN entry is "Explorer `yes` verification".
  - New readings used: "superseded at the tag" and "relocation whose callers the commit updates".
- `ba142e07e`, part 2: R-del, with condition 2 read at face value. The operational form is now in DESIGN.
  - 5 new `yes` rows, cause `rule`:
    - `7c032b97e` U4, the heartbeat sender. The old manual line called it post-v1.0.0 code, which was wrong.
    - `fc356f03d` U1 and U5, pipeline preview.
    - `18a0b0b4f` U4 and U5, the Timeline kind.
  - No "R-del pending" line remains.
- `efb705198`, part 3: the 20 overlap-changed rows all have records.
  - The rename gap in `d3_labconflict.py`: the rename commits were merged by hand, all re-seat or drift.
  - `98cda4cdd` stays `no`: nothing invokes the launcher.
- `22418f869`, part 4, the advisor's close checks:
  - Uncapped re-runs back the `551ef9272`, `8e3e549a3` and `03c422f7a` lines (`03c422f7a`'s `cancel_task`
    callers are only vendored `api.apps`, which no canonical mode imports).
  - New `rdel_classes.tsv` (65 keys) and `d3_rdel_check.py`. The check exits 1 on a coverage gap or on a
    disagreement with `merged.tsv`.
  - DESIGN counts corrected: 4 renames and 7 pure deletes.
- `35ffd7236`, register: RC-558 and RC-559 (both D), relayed by prod from C3-F5 Phase B. The reply was sent to
  prod.

### Counts and checks

- **23 `yes`**: P-DEPLOY 6, P-PARSERS 6, P-RFCHAT 14, P-SYNC 2, P-XLANG 2. All five packages are still
  **WAIT/ADOPT**.
- Checks, all exit 0:
  - the `out_*.jsonl` assert;
  - `d3_overrides.py`;
  - `merge.py`: 738/738, 169 overrides;
  - `rescore_diff.py … d3_causes.tsv`: 24 flips, all caused;
  - `d3_sweep_check.py`;
  - `d3_adjacency_check.py`: 22 rows, 0 failing;
  - `d3_rdel_check.py`.

## Next (lab)

1. **Close 07w item 2. It is open on two limits recorded in DESIGN; both are binding.**
   - **(a) The 21 `new-hook-unverified` keys in `rdel_classes.tsv`.**
     - For each commit, check whether it deletes lines from non-stub, non-test Go files that are present at
       `db1cd5929`. The stub script detects only a same-name move, and it missed `18a0b0b4f`'s inline move.
     - A pure-insertion commit becomes class `new-hook`.
     - For the rest, read the hunks and apply the three-item R-del test (DESIGN "Operational form").
     - Stub bodies not read yet include `505623d4e`, `5d67f79a2`, `80f3d4759`, `2a1273a3e` and `d913e2dab`.
     - Update `rdel_classes.tsv`, then rerun `d3_rdel_check.py` and the gates.
   - **(b) Post-rename commits on renamed lab-modified paths.**
     - The paths: `internal/service/user_delete.go` (from `admin/user_delete.go`, `ef2e601d7`),
       `internal/service/datasetartifact/service.go` (`72ea8b06d`), `internal/admin/server.go` and
       `internal/syncer/server.go` (both `682b80f7d`).
     - For each, run `git log <rename>..43ee1ef65 -- <new path>`. Then merge HEAD's old-path file against each
       commit's parent and its result (`git merge-file --diff3`), and adjudicate the lab blocks as in the sweep.
     - Start with `user_delete.go` and `datasetartifact/service.go`. Example of the gap: `deb00e3c6` U3 shows 0 blocks
       and an empty overlap, although it is an R2 `yes`.
     - Consider teaching `d3_labconflict.py` to follow renames (`git log --follow` or `-M` name-status) instead of
       hand merges.
2. **07w item 3, unchanged.** The 185 non-`replaces` changes in `rescore_diff.tsv` (112 `lab_conflict`, 73 `kind`)
   still need causes, by check or by rule.
3. **07w item 4, D5 `REPORT.md`.** On top of the 07w, 07y and 07z D5 list, it now also names:
   - every capability that leaves CE: file commits (wiki page history), Feishu Wiki, DingTalk AI Table, the
     heartbeat sender, pipeline preview and the Timeline kind;
   - the evaluation-row cleanup that CE user delete drops (`8e3e549a3`);
   - the lab's launcher migrate step lost with `launch_backend_service.sh` (`98cda4cdd`);
   - the R-del candidate-set limit (only commits that add or delete files);
   - the superseded-at-tag reading.

   Then one Neon round, then WP17 step 2 (astra on the merge plan).

## Process notes

- **Advisor: 3 calls** (start, mid on the R-del rule, close).
  - The mid call set the face-value reading of R-del condition 2. Authorship and prod usage are not part of it
    (memory `project_go_lab_scope_upstream_plus_new`).
  - The close call found truncated greps (`head -N`), a stub script that sees only same-name moves, wrong counts,
    and the post-rename gap. All were fixed or recorded as open item 1.
- **Lesson for the next session: never cap a grep that backs a `yes` → `no` line.** Three of them were re-run
  uncapped here.
- Hand merges: `git show HEAD:<old> > o; git show <sha>^:<old> > b; git show <sha>:<new> > t;
  git merge-file -p --diff3 o b t`.
- Gate order is unchanged from 07z, with `python3 -B d3_rdel_check.py .` added and `d3_sites.py` rerun after any
  manual key change.
- The RTK trap from 07u (summarized `git log` counts) is still not written to `feedback_shell_wait_traps.md`. This
  session also saw RTK summarize `head` and `cat` of TSVs; use `rtk proxy` for evidence reads.
- `AGENTS.md` in the working tree is not ours, so stage named paths only.
- Register sweep: this session was audit work, and its only fork-side findings are the two prod relays (RC-558 and
  RC-559, registered).
