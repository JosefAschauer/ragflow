# Handover 2026-12-08k (lab session): WP17 U3 layer 5 round 3d staged; next is round 3e

## State
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (branch `wp17/merge-v110`, HEAD `72032afa8`,
  `MERGE_HEAD` `43ee1ef65`). The working tree equals the index, which is tree `ff6a7d605`.
- **Current snapshot: `refs/wp17/u3-l5r3d` = `6e39f64a6`** (parents `72032afa8`, `v1.1.0`). Previous: `u3-l5r3c` =
  `ea5dcfec0`.
- **Index danger, unchanged:** never run `merge --abort`, `reset`, `checkout`, `restore`, `stash` or `add -A` in the
  worktree. To recover: `git read-tree <snapshot>`.
- **Known red after 3d (owned elsewhere):**
  - `cmd/fork_abstain_test.go:41`: the tag's `HelpFlag *bool`; layer 6. `./cmd/...` stays in every compile gate as a
    known FAIL.
  - `tools/buildguard`: 14 rows (3e). Its package path is `./tools/buildguard/`. Row list:
    `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l5/r3d/bg_after.txt`.
  - `ingestion/task` and `parser/parser` are green now.
- **Environment:** as in 08h. Plan §8 "U3 environment"; runner `inputs/u3/wp17run.sh`; mutant runner
  `u3-work/mutate.sh` with `MUT_ROOT=.../u3-work/l5/<round>`. Its summary filter misses `_test.go:NN:` lines, so read
  `mut/<id>/run.log`. HEAD reads via `git -C /home/jo/rf/ragflow_go-wp17 show 72032afa8:<path>`.
- **CodeGraph:** run `codegraph sync /home/jo/rf/ragflow_go-wp17` before each sub-round. It misses interface dispatch,
  func fields and method values; back those with a literal grep (the implementer has no Serena). Never cut an
  enumeration with `head`.
- **Brief template:** `u3-work/l5/r3d/brief.md`. It has a lead baseline run first, per-item facts, decisions the lead
  settles before launch, and production mutants for tests that were never green. Subagents cannot write report
  files: the lead saves their reply into `inputs/u3/`.

## Next, in order
1. **3e: BG-PY.** Reword the 14 comments to state the behaviour or contract (ruling Q-BG in `report_layer5_r1.md`).
   - The guard file stays byte-identical.
   - Comment-only edits; gofmt.
   - Gate: buildguard green, plus the no-tag compile.
   - Snapshot afterwards.
2. **Layer 6 and the rest,** as in 08f item 3, plus the 08g/08h/08i/08j additions. Unchanged items:
   - `HelpFlag`;
   - the chatter retrieval adapter;
   - U3-end: binary `--help` and `ld.lld` in the app image;
   - U3-end: the API smoke with one agent-tool retrieval of a fork dataset (`f1-c`; also 3b's Q-TT (ii));
   - the rest-of-U3 sidecar-backed run: RV-4 (b) `TestIntegrationForkPatchRefusesAChunkMethodOutsideTheForkSet`
     (never run) plus layer 4's two fork-validator tests;
   - U14: the router comment and the `ee` route collision; the 3b tag-file records; `TestCreateUserNickname` U+2018;
     the C23 consequence.

## Done this session
- **Round 3d:**
  - Q-HL resolved by the lead before launch (take upstream; call-path evidence in the rulings).
  - Briefed with an advisor pass and implemented by a fresh implementer.
  - Lead-checked: tree, production diff, unit re-run of three packages, mutant `lead-d3b-xlsx`.
  - Snapshotted and ruled.
- **Record:** `inputs/u3/report_layer5_r3d.md`. The ledger checkpoint and this handover are in one docs commit.

## Binding carried forward
- Everything in 08h "Binding carried forward", plus the 3a, 3b, 3c and 3d rulings.
