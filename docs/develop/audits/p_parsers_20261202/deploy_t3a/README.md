# P-PARSERS T3a deploy (2026-12-04, lab, `image_model: stub`)

Unit: T3a, `fork_sidecar.image_model` for figure descriptions (`T3A_DESIGN.md` 2.5, merge `b7e6827b4`; build report
`t3a_build_report.md`). Stub only: no key read, no cloud call. The cloud window (design 3.2) still waits for the
operator's Q-B/Q-D (and Q-E for Phase 8).

AUTH: handover `handover_20261204k_lab_next.md` "Next" item 1 (lab deploy of a merged, reviewed unit; the operator's
standing autonomy rule covers lab merge and deploy).

## Build
- `bash build.sh --go` in the offline builder (source: main checkout at `20292719d`; it differs from `b7e6827b4` only
  in the handover doc) into `build-u2adm/bin-p-parsers-t3a`.
- `ragflow_server` sha256 `b393a3621708796488cc079c16a8a5e89cf8262678ab6ed236e33c2534220d2d`. Linker: Ubuntu LLD 20.1.8.
- `--api`, `--ingestor` and `--admin --help` each print their usage (app image, `--entrypoint`, no network).

## Window (17:13:00 to 17:13:28Z; the second recreate was at 17:13:28Z)
- Preflight 17:13:00Z: `ingestion_task` with status CREATED, SCHEDULED, RUNNING or STOPPING: 0. Open `task` rows: 31
  `artifact_enrichment` at -1 (lane-capped) and 3 `visual_graph_due` at 0; none running.
- `cp -p chat-model-api-key image-model-api-key` in `/home/jo/rf/config_go/secrets` gives `640 jo:jo`, 73 bytes. The
  key was never printed.
- Backups (`/home/jo/rf/ragflow-go-lab/backups/`): `ragflow_server.pre-p-parsers-t3a-20261204T171300Z` (the previous
  binary is `20682f60`) and `service_conf.go-lab.yaml.pre-t3a-20261204T171300Z`.
- Stopped api, ingestor and admin. The binary was swapped in with `.new` + `mv -f`. The live conf got the template's
  `image_model: stub` block below `chat_model: stub` (the diff against the backup is exactly those 5 lines).
- Order slip: the first `up -d --force-recreate` ran before the conf edit landed, so the containers briefly ran the
  new binary without the `image_model` conf line. That is the same behaviour, because the binary defaults to stub. Nothing was parsed
  in between. A second force-recreate followed the edit; every check below is from after it.

## Probes (design 2.5)
1. `docker compose config` shows the ingestor bind `/home/jo/rf/config_go/secrets/image-model-api-key` →
   `/run/secrets/image-model-api-key`. It shows no chat-key mount.
2. In api, ingestor and admin, the conf md5 is `e94f2487`, the same as the host file. The binary is `b393a3621708…`,
   with 0 restarts. The ingestor process runs as `0:1000` with `CapEff` 0. `test -r /run/secrets/image-model-api-key`
   as `0:1000` succeeds (as `0:0` it fails: without capabilities root has no DAC override; the group grants the read).
   `/run/secrets/chat-model-api-key`: absent in the API and not readable in the ingestor. The ingestor's startup
   config line shows `"image_model":"stub"`.
3. Help: see Build. The logs from the second recreate (17:13:28Z) through cleanup (`logs_*.txt`, re-pulled after
   the cleanup) have 0 hits for `byte drift|traceback|panic|stack overflow` and 0 tab-separated `error` lines. Positive
   control: 96, 59 and 40 `info` lines (api, ingestor, admin), and the ingestor's tokenizer `warn` line was found.
   The scan used `rtk proxy grep`. Sidecar `canonical.py`, `canonical_bootstrap.py` and `manifest.json` md5s
   (`a8a4d214`, `aa59fb2e`, `3fd4c018`) match the repo in all three containers. Credential fields are logged as
   `<redacted>`.
4. Regression:
   - Retrieval smoke (`smoke_retrieval.txt`, script `smoke_retrieval.py`): Psychology, music and TCM each returned
     http 200 with 30 chunks.
   - Throwaway figure document (log lines for the document and dataset run 17:15:10 to 17:17:25Z): the T1 fixture `oracle_t1/t1-figures.pdf` under the T1 oracle user
     `t1-oracle@lab.invalid`, on a fork-profile dataset `t3apost` with `image_context_size` 0 and `auto_keywords`
     0. The instances came from `t1_lab.py bootstrap`. Tenant chat and image defaults were set by SQL to the
     stub-backed OpenRouter row `57f34e56…` (`t1-vlm@vlm-o1@OpenRouter`). The stub run `t3a-post-lab` had a default
     reply `DESC-DEFAULT`.
     - COMPLETED, 3 chunks, in 120 s. The stub got 2 batch requests, 2 hits, both 200.
     - The lab Qdrant scroll (`t3apost.points.txt`) shows one text point and two `table` points. Both table points
       carry `DESC-DEFAULT.` before their captions, the same shape as the T2 post-deploy parse.
     - Cleanup: the dataset was deleted, the instances and providers were torn down, and the defaults were reset to
       empty/NULL. The oracle user has 0 datasets. Open `task` rows are unchanged (31 + 3); active `ingestion_task`
       rows: 0.

## Not verified
- M7 (no unit pin that `newForkRunner` wires `ImageMode: sidecar.ImageModel`) is still open. The stub parse cannot
  tell this apart: stub is both the configured mode and the default. The check stays with the cloud window, where the
  first figure document's image slot must show mode cloud.
- Cloud mode, and the image key being read, are not exercised.
- Logs of the first, superseded recreate were not kept, and the second recreate discarded those containers. Nothing
  was parsed in that interval.
