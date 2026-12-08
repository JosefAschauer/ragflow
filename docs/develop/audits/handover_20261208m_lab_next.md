# Handover 2026-12-08m (lab session): WP17 U3 layer 6 staged; next is layer 7 (web)

## State
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (branch `wp17/merge-v110`, HEAD `72032afa8`,
  `MERGE_HEAD` `43ee1ef65`). The working tree equals the index, which is tree `bdfb96c07`.
- **Current snapshot: `refs/wp17/u3-l6r4` = `4b03a468e`** (parents `72032afa8`, `v1.1.0`). It supersedes `u3-l6` =
  `4831542d0` (tree `f0db0968d`, before the G1-c pin). Previous layer: `u3-l5r3e` = `5083d9d7a`.
- **Index danger, unchanged:** never run `merge --abort`, `reset`, `checkout`, `restore`, `stash` or `add -A` in the
  worktree. Stage by path. To recover: `git read-tree <snapshot>`.
  - Snapshot recipe: `git commit-tree <tree> -p 72032afa8 -p 43ee1ef65 -m ...`, then `git update-ref
    refs/wp17/<name> <sha> ""`.
- **Known red:** none in the Go compile or unit gates. `deepdoc/native` under the `integration`/`manual` tags still
  fails on the gitignored fixtures (read per-package lines).
- **Environment:** as in 08l.
  - Runner: `inputs/u3/wp17run.sh`.
  - Layer 6 work dir: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l6/` (`brief.md` is the brief template now;
    `lead/` holds the baseline, notes and gate re-runs).
  - Mutant runner: `u3-work/mutate.sh` with `MUT_ROOT=.../u3-work/<layer>`.
- **CodeGraph:** run `codegraph sync /home/jo/rf/ragflow_go-wp17` before each round. It misses interface dispatch,
  func fields and method values; back those with a literal grep. Never cut an enumeration with `head`.
- **Reviewer:** agy Neon (default). This session's settings, with the scratchpad path to update:
  `/tmp/claude-1000/s/347646448452/scratchpad/neon/settings.json`. Records: `review_l6_neon_r{1,2}.md`.
  - The working setup: default mode, the allowlist, `--add-dir` for the worktree and the scratchpad,
    `--output-format stream-json`; the review is `.result.response` of the last line.

## Next, in order
1. **Layer 7 (web)**, as in handover 08e item 3 and 08f item 3:
   - stage the lock from `/home/jo/rf/ragflow-go-lab/web/deps-e0aeecf4/package-lock.json`; jest uses that directory's
     `node_modules`;
   - C28, C29, C43, C44 (types: `IParserConfig` `html4excel`/`task_page_size`, `parser-config-utils.ts`), and the web
     half of C46 (wiki-history UI);
   - the layer-7 U3 items (`report_u2_done.md` "U3 items", Layer 7);
   - three rows that look like lost fork UI (`report_layer5_r2.md` non-Go rows): `setting/index.tsx` (fork-profile
     route), `document-viewer/index.tsx`, `dataset-action-cell.tsx`;
   - the web `task_page_size` type fields.
   Enumerate first (round 1), as layers 4-6 did.
2. **The rest of U3** (08e item 4, 08f item 3, 08g, 08h additions, 08l "Next" item 1 minus what layer 6 closed, plus
   layer 6's carries; 08l item 2 is closed: RC-565 and the auth ruling):
   - the full unit tier, every tagged tier, and the MySQL tier;
   - web: oxfmt, jest, tsc (baseline 66), lint;
   - U3-end, in the app image:
     - the binary `--help` per mode and `ld.lld`, plus each compose command;
     - the API smoke: one agent-tool retrieval of a fork dataset (`f1-c`; also 3b's Q-TT (ii)), and the real admin
       listing api and ingestor (the heartbeat wire);
   - the sidecar-backed run of RV-4 (b) and layer 4's two fork-validator tests;
   - the C45-init pin; `dropped_lines.py` with the `splitlines` fix (every row explained);
   - the `go_lab_rebase_prompt.md` updates, including the stale `--init-superuser` lines (`:2480`, `:2511`) and the
     removed `enrichment_verdicts.go` (`:3821`);
   - the partial-failure batch status check (08g);
   - the bot-history store move citation;
   - U14 records: layer 6's "For U14", the router comment, the `ee` route collision, the 3b tag-file records,
     `TestCreateUserNickname` U+2018, the C23 consequence;
   - the merge commit.
3. **The diff review** (Neon on `git show --remerge-diff`, plus one astra pass on the lock and transaction files). It
   carries **layer 6's Neon r2 gaps** (`report_layer6.md` rulings) and the named questions from 08e.

## Done this session
- **Layer 6:**
  - lead baseline, then the brief and the advisor pass;
  - an implementer in three rounds (items; the heartbeat rework; the Neon r1 fixes);
  - the lead gate re-run, Neon r1 and r2, then the snapshot;
  - round 4 (the G1-c pin, found by the final advisor pass), with all-tag compiles on the final tree, then snapshot
    `u3-l6r4`. The G1-c pin and the Neon r2 Low gaps go to the U3 diff review (the review cap was reached). The
    operator may instead ask for a third round.
- **Rulings:** chatter needs no adapter; the repo-level dropped-line rows are explained; `--port` is G1-d; 3e (b) is
  no defect.
- **Register:**
  - `0ff6950f1`: RC-565.
  - `cbb5003fc`: prod Phase B LIVE on RC-488 (with the F-11 correction).
  - `c965b9029`: RC-566..568 (prod R3 relay; Go-twin check).
  - `8e1c04e9c`: RC-484 P9 extension and RC-566 M0 counts.
  - Every relay was acked to prod.
- **Record:** `inputs/u3/report_layer6.md`. The ledger checkpoint and this handover are in one docs commit.

## Binding carried forward
- Everything in 08l "Binding carried forward", plus the layer 6 rulings.
- **Open with prod:** RC-484 P9 awaits prod's verified facts (dataflow rows' `chunk_ids`, the `info` write above
  `document_api.py:1640`).
