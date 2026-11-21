# RC-237 (c) lab deploy (2026-11-21)

## Change

- Branch `lab/rc237c-maps-detach`, merged as `626bbd9e8` into `spike/go-qdrant-rc1`.
- Design r2, sol design review r1 and the astra diff review are in `design.md`, `review_r1.md` and `verification.md`.

## Deploy

- Preflight at 21:31Z: 0 active `ingestion_task` rows. The only `task` rows are the 3 idle `visual_graph_due`
  markers (progress 0).
- Binary:
  - sha256 `a47e41ef4668ab68`, built from `626bbd9e8` with `build.sh --go` in the offline builder (root
    `build-u2adm`, office_oxide 0.1.16), linker Ubuntu LLD 20.1.8.
  - `--api`, `--ingestor` and `--admin --help` print usage inside `ragflow-go-lab-app:local` (exit 1 by design).
- Install:
  - The previous binary is backed up as `ragflow-go-lab/backups/ragflow_server.pre-rc237c-20261121T213135`
    (`4a5988ea`).
  - The new binary was written and renamed into `build/bin`.
  - api, ingestor and admin were recreated with `--no-deps --pull never --force-recreate`.
  - Inside all three containers the binary hashes to `a47e41ef`, with 0 restarts.
- Web: unchanged (`dist-cb322b026`).

## Live checks

- **R2 smoke** (`smoke_r2.py`, output `smoke/smoke_out.txt`): 3/3 PASS, run on the music dataset with an unknown map,
  so no job was started.
  - The first POST after the recreate answered "Unknown symbol_map …" in 9 ms. The maps therefore arrived through
    `Await`; the answer was not not-ready.
  - The second POST answered in 3 ms.
  - A POST from a client set to abort at 200 ms was answered before the abort (3 ms). The next POST was answered
    normally.
  - Limit: the probe worker was already ready and `symbol_maps` answers in milliseconds. This smoke therefore did not
    catch a request ending mid-exchange. That cell is proven only by the unit pins H1 and P3, with mutant M1.
- **Retrieval smoke** (`deploy/retrieval_smoke.txt`): 3/3, 30 chunks each (Psychology 9.2 s, music 1.2 s, TCM 7.0 s).
- **Logs** since 21:31:30Z:
  - api: 70 lines; ingestor: 53; admin: 39.
  - 0 byte drift, traceback or panic lines, and 0 error lines.

## Rollback

Restore the backup into `build/bin` (write and rename), then recreate api, ingestor and admin.
