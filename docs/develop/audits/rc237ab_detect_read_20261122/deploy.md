# RC-237 (b) lab deploy (2026-11-22)

## Change

- Branch `lab/rc237ab` (`e772073cc`, `80a472521`), merged as `78b04158f` into `spike/go-qdrant-rc1`.
- Design r2 `design.md` (sol design r1 `review_sol_r1.md`), sol diff r1 `review_sol_diff_r1.md` (SHIP WITH FIXES,
  both applied), `verification.md` (pins, 11 mutants killed).
- RC-237 (a) is not in this deploy: its text waits on prod's commit (vendor route).

## Deploy

- Preflight at 09:48:19Z: 0 active `ingestion_task` rows. `task` rows: 31 `artifact_enrichment` at progress -1
  (failed, not running) and the 3 idle `visual_graph_due` markers.
- Binary:
  - sha256 `ff186c5e5089b075`, built from `78b04158f` with `build.sh --go` in the offline builder (root
    `build-u2adm`, office_oxide 0.1.16), linker Ubuntu LLD 20.1.8.
  - `--api`, `--ingestor` and `--admin --help` print usage inside `ragflow-go-lab-app:local`.
- Install:
  - The previous binary is backed up as `ragflow-go-lab/backups/ragflow_server.pre-rc237ab-20261122T094827`
    (`a47e41ef`).
  - The new binary was written and renamed into `build/bin`.
  - api, ingestor and admin were recreated with `--no-deps --pull never --force-recreate` (09:48:39Z).
  - Inside all three containers the binary hashes to `ff186c5e`, with 0 restarts.
- Web: unchanged (`dist-5262982b4`). The diff's web change is two comments only.

## Live checks

- **Coverage smoke** (`smoke_coverage.py`, output `deploy/smoke_out.txt`): 2/2 PASS.
  - R3 Auto on the music dataset settles on `{"status": "none", "symbol_map": "music"}`: no read-error answer on a
    healthy read.
  - R2 with an unknown map still answers 102 "Unknown symbol_map …"; no job started.
  - Limit: no read failure was induced live. The ReadFailure and ConfigUnreadable answers are verified by the pins
    only.
- **Retrieval smoke** (`deploy/retrieval_smoke.txt`): 3/3, 30 chunks each (Psychology 9.9 s, music 1.7 s, TCM 6.9 s).
- **Logs** since 09:48:30Z: api 75 lines, ingestor 53, admin 38; 0 byte drift, traceback or panic lines, 0 error lines.

## Rollback

Restore the backup into `build/bin` (write and rename), then recreate api, ingestor and admin.
