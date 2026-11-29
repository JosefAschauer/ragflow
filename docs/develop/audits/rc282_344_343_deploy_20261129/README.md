# Deploy 2026-11-29: Go binary `32d0999d` (RC-282, RC-344, RC-343)

- Source: `spike/go-qdrant-rc1` at `84008af15` (merges `20e75a456` RC-282, `3d8004663` RC-283 tests,
  `125e4ab06` RC-344, `040580447` RC-343).
- Build: offline `build.sh --go` in `ragflow-go-lab-builder:local`, mounts at `build-u2adm`, output
  `build-u2adm/bin-rc282-344-343/ragflow_server`. Linker: Ubuntu LLD 20.1.8. sha256 prefix `32d0999dda607e75`.
- Help: `--api`, `--ingestor` and `--admin` each print their usage (through `--entrypoint` in `ragflow-go-lab-app:local`).
- Gates on the merged tree: `go-lab-test.sh ./internal/deepdoc/... ./internal/service/ ./internal/service/document/`
  → 17 packages ok. The `cgo && manual` exact goldens were not run.
- Preflight: 0 active `ingestion_task` rows. `task` rows with progress < 1: only 3 idle `visual_graph_due` markers.
- Swap at 21:08Z:
  - stopped api, ingestor and admin;
  - backed up the old binary `0d929eb4` to `ragflow-go-lab/backups/ragflow_server.pre-rc282-344-343-20261129T210815Z`;
  - wrote `.new` and ran `mv -f`;
  - ran `compose.go-app.yml up -d --no-deps --pull never --force-recreate`.
  
  Result: all 3 containers run `32d0999d` (sha256 checked inside each), RestartCount 0.
- Smoke (`smoke.py`, result `smoke/result.txt`): 17/17 PASS.
  - Retrieval on Psychology, music and TCM: 30 chunks each.
  - RC-282 legacy stream turn on the chat stub: the closing frame has `final:true`, the answer and `chat_id`; the deltas
    have `final:false`.
  - RC-343: a throwaway upstream dataset parses a one-line PDF through the deployed ingestor in 3 s, and the chunk keeps
    `pre- and post-`.
  - The throwaway chat and dataset were deleted.
  - The first run failed one check because of a script bug: it polled a `run` key that the Go document list does not
    have (it reports `ingestion_status`). The script was fixed and re-run.
- Logs since 21:08Z (`logs_*.txt`): no `byte drift`, `traceback`, `panic` or error lines.
- Not exercised: RC-344 on a real Thai/Lao/Khmer/Myanmar PDF (unit pins only).
- Rollback: copy the backup binary over `build/bin/ragflow_server` (`.new` + `mv`), then recreate the 3 services.
