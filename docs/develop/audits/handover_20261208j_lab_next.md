# Handover 2026-12-08j (lab session): WP17 U3 layer 5 round 3c staged; next is round 3d

## State
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (branch `wp17/merge-v110`, HEAD `72032afa8`,
  `MERGE_HEAD` `43ee1ef65`). The working tree equals the index, which is tree `df1d2922e`.
- **Current snapshot: `refs/wp17/u3-l5r3c` = `ea5dcfec0`** (parents `72032afa8`, `v1.1.0`). Previous: `u3-l5r3b` =
  `47846d666`.
- **Index danger, unchanged:** never run `merge --abort`, `reset`, `checkout`, `restore`, `stash` or `add -A` in the
  worktree. To recover: `git read-tree <snapshot>`.
- **Known red after 3c (owned elsewhere):**
  - `cmd/fork_abstain_test.go:41`: the tag's `HelpFlag *bool`; layer 6. `./cmd/...` stays in every compile gate as a
    known FAIL.
  - `ingestion/task` wiki-vectorless fixture (3d).
  - `tools/buildguard`: 14 rows (3e). Its package path is `./tools/buildguard/`, not under `internal/`.
  - `handler`, `admin`, `agent/retrievalbridge` are green now.
- **Environment:** as in 08h/08i. Plan §8 "U3 environment"; runner `inputs/u3/wp17run.sh`; mutant runner
  `u3-work/mutate.sh` with `MUT_ROOT=.../u3-work/l5/<round>`; HEAD reads via `git -C /home/jo/rf/ragflow_go-wp17 show
  72032afa8:<path>`.
- **CodeGraph:** run `codegraph sync /home/jo/rf/ragflow_go-wp17` before each sub-round. It misses interface dispatch,
  func fields and method values; back those with a literal grep (the implementer has no Serena). Never cut an
  enumeration with `head`.
- **Brief template:** `u3-work/l5/r3c/brief.md` (lead baseline run first, per-item facts, settled read-first
  decisions, production mutants for never-green tests). Subagents cannot write report files: the lead saves their
  reply into `inputs/u3/`.

## Next, in order
1. **3d:** D3b, after resolving Q-HL first (`report_layer5_r3_7.md` rulings, Q-HL reopened in `dedffb5e0`), and the
   `ingestion/task` wiki-vectorless fixture. D3b content: `report_layer5_r2.md` ruling Q-D3b-2 (`deprecatedHTML4Excel`,
   its migration comment, the CSV and XLSX pins, a log-capture cell; `common/parser_config.go` default stays dropped).
   Snapshot afterwards.
2. **3e:** BG-PY: reword the 14 comments, guard byte-identical.
3. **Layer 6 and the rest,** as in 08f item 3, plus the 08g/08h/08i additions. Unchanged items:
   - `HelpFlag`;
   - the chatter retrieval adapter;
   - U3-end: binary `--help` and `ld.lld` in the app image;
   - U3-end: the API smoke with one agent-tool retrieval of a fork dataset (`f1-c`; also 3b's Q-TT (ii));
   - rest-of-U3 sidecar-backed run: **RV-4 (b)** `TestIntegrationForkPatchRefusesAChunkMethodOutsideTheForkSet`
     (written in 3c, never run, no mutant yet) plus layer 4's two fork-validator tests;
   - U14: the router comment and the `ee` route collision; the 3b tag-file records; **from 3c:**
     `TestCreateUserNickname` carries the U+2018 suffix; C23 consequence (a fork channel turn past C37 is refused by
     name).

## Done this session
- Round 3c briefed (advisor pass), implemented by a fresh implementer, lead-checked (tree, production diff, unit
  re-run of the three packages, mutant `lead-c23-nonstream`), snapshotted and ruled. RV-4 (a) closed as covered.
  Record: `inputs/u3/report_layer5_r3c.md`. Ledger checkpoint and this handover in one docs commit.

## Binding carried forward
- Everything in 08h "Binding carried forward", the 3a, 3b and 3c rulings.
