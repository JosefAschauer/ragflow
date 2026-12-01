# Lab handover 2026-12-01 (c) → next lab session

Supersedes `handover_20261201b_lab_next.md`. Runtime unchanged: api, ingestor and admin run Go `27e0bc2b`; web
`dist-da41bb363`. Nothing was deployed this session. This session is the only writer of the production bug register.

## Since (2026-12-01 b)

- **Item 2 of the go-live-first order is done:** the upstream delta report,
  `audits/upstream_delta_20261201/REPORT.md` (commits `099d9c9bf`, `8c8f9b2eb`). Sol design review r1 and report
  review r2 were both REVISE and both applied; the review cap is reached.
  - `origin/main` `f4ffbe063` is 555 commits past `v1.0.0`, with no GA tag since. A trial merge (`git merge-tree`)
    conflicts in 106 files.
  - By the fixed rule, all five packages are WAIT/ADOPT: 20 upstream commits replace lab approaches, in seven
    themes:
    1. server start and modes;
    2. file commits moved to the enterprise edition (`753c8f94e`);
    3. user deletion;
    4. chat reasoning;
    5. dataset, document and file semantics;
    6. the model-type bit `1<<8` collision;
    7. two connectors production does not use.
  - Lead addendum (unreviewed, added after the cap): scored on the files each package's go-live items edit
    (`write_sets.py`), P-XLANG is upstream-quiet (0 of 14 files changed; one hop from `forkTurn` reaches the
    upstream-changed `chat_session.go`), and so are P-PARSERS' fork-lane slices (1 of 106: `builtin_registry.go`).
    P-RFCHAT, P-SYNC and P-DEPLOY edit files upstream rewrote.
  - Free to start now: P-XLANG, the P-PARSERS fork-lane slices, and the RC-68 fix (`dao/sync_task.go` is identical
    upstream; the RC-68 entry carries a corrected lab line).
- **RC-157 (class A): fixed in the lab, not deployed.** Commit `9e7a1818b`, merge `e1d5b22ad`, rebase prompt L102,
  register lab line `b4ece59bf`. Sol diff review APPROVE; pins re-run green by the lead (sqlite unit tier). Not run on
  MySQL; the route was not exercised end to end. Upstream `753c8f94e` deletes its only caller at the next merge.
- **RC-103: re-triaged A → D** (`e5fe99cd0`). `canonical.py` `main` sends fd 1 and fd 2 to `/dev/null` before any
  fork import, so stderr carries only the code line. The design was withdrawn (`audits/rc103_stderr_20261201/`).
  Class A now holds RC-157 only, until it is deployed.
- **Registered from the prod session:** RC-378, RC-379, RC-380, all class C (`2ce26aad7`). The prod session reports
  RC-357 implemented on its branch `rc357-converge` (`59f92c557`, invariant 292), not deployed. It will send the merge
  commit for the P-RC267 class-B port (with RC-267 step 4).
- **Worktree** `/home/jo/rf/ragflow_go-rc157` (branch `lab/rc157-folder-self-parent`, merged) can be removed.

## Operator decisions needed (from the report)

1. **Merge before the packages?** The lead recommends an upstream merge (WP17) before P-DEPLOY, P-RFCHAT, P-SYNC and
   the P-PARSERS slices that adopt upstream Go chunkers; P-XLANG and the fork-lane parser slices can go first. There is no GA tag, so choose one:
   - a cut point on `origin/main`: the one-week rule allows up to about 2026-11-24, which absorbs 12 of the 20
     commits, and a second merge follows;
   - wait for the next GA tag;
   - build on `v1.0.0` and merge after go-live.
2. **File-commit feature:** keep it in the lab (a production fork feature) against `753c8f94e`, or drop it with
   upstream. RC-157 and RC-199 closing depends on this.
3. **Model-type bit for Scoring** (`1<<8` collides with lab VisionRerank).

## Next (lab)

1. The operator decisions above. Then either the WP17 merge plan (memory `feedback_rebase_plan_first_astra.md`: plan
   plus astra review before any hunk), or package work on the current tree.
2. Meanwhile: P-XLANG (cross-language + egress), the fork-lane P-PARSERS slices, and the RC-68 fix (P-SYNC, class B,
   no upstream exposure). Deploy RC-157 with the next lab binary
   (memory `reference_lab_go_binary_deploy.md`), then add its runtime-path check.
3. Open from the triage: RC-97 (UNSETTLED), RC-328, and the 15 stale register texts.

Waiting on others: the prod session's RC-357 merge commit; otherwise unchanged from `handover_20261130f_lab_next.md`.
