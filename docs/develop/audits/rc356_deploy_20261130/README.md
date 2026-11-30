# Deploy 2026-11-30: Go binary `27e0bc2b` (RC-356)

Rollback to `518a61da`: `backups/ragflow_server.pre-rc356-20261130T203156Z` (see the last line).

- Source: `spike/go-qdrant-rc1` merge `374c19669` of `lab/rc356-stored-final` (`b1699cd1c` fix, `782b08907` code r2
  folds). Built from the main checkout at `374c19669`; `git diff 782b08907 374c19669 -- internal cmd` is empty.
- Build: offline `bash build.sh --go` in `ragflow-go-lab-builder:local` with the `build-u2adm` mounts, output
  `build-u2adm/bin-rc356/ragflow_server`, sha256 `27e0bc2b1ffc5e7c9a1ee4a03b58e289a26017d7a819b38adac89c7fa1206732`,
  linker LLD 20.1.8. `--api`, `--ingestor`, `--admin` help: exit 1 with usage (through `--entrypoint`).
- Change: the retrieval stream final (decorated, citation markers inserted) is `AnswerIsAuthoritative`, so the stream
  session writer stores it instead of the deltas (fork `structure_answer`: a non-empty final replaces the turn). Solo
  stays on the deltas (the fork's solo stream has no final). Found while pinning and fixed: an authoritative empty final
  stored `""` and blanked the legacy closing frame's streamed fallback.
- Gates on `782b08907`: `docker/go-lab-test.sh ./internal/service/... ./internal/handler/... ./internal/server/...
  ./internal/channels/...` rc 0 (20 packages `ok`). Mutants M1-M6 (overlay copies, final pin set) all killed; table in
  `../rc356_stored_citations_20261130/design.md`.
- Reviews (sol): design r1 FIX-THEN-SHIP (solo rule, legacy think form, test sites, pin gaps; folded in design r2);
  code r2 FIX-THEN-SHIP (F2 final-only cell and F4 fixture folded; F1 kept by the RC-350 decision, F3 covered at the
  producer). Review cap reached. Files `review_design_r1_sol.md`, `review_code_r2_sol.md`.
- Preflight: 0 active `ingestion_task` rows (COMPLETED 160, FAILED 14, STOPPED 4); `task` rows with progress < 1:
  31 `artifact_enrichment` + 3 `visual_graph_due` (by design).
- Swap at `swap_time.txt` (20261130T203156Z): stopped api, ingestor, admin; backed up `518a61da`; `.new` + `mv -f`;
  `compose.go-app.yml up -d --no-deps --pull never --force-recreate`. All 3 containers run `27e0bc2b` (sha256 inside),
  RestartCount 0, API ping 200.
- Acceptance (`../rc356_stored_citations_20261130/probe.py`, `after_{plain,think,channel}/`): FAILS 0 in each cell;
  the reloaded session stores the final, `[ID:0]` included, in the fork form `<think>T</think>\n\nS [ID:0]` for both
  think cells. Before (`run1/`, `before_think/`, `before_channel/` on `518a61da`): FAILS 2 each.
- Retrieval smoke: Psychology, music, TCM 30 chunks each. Logs since the swap (`logs_*.txt`, api 200 lines, ingestor
  104, admin 38): no `byte drift`, traceback, panic or error lines.
- Not exercised at runtime: the legacy route, the agentic and tool paths, a chat channel (unit pins only).
- Rollback: copy `backups/ragflow_server.pre-rc356-20261130T203156Z` over `build/bin/ragflow_server` (`.new` +
  `mv -f`), then recreate the 3 services.
