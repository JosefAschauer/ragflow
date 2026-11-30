# Deploy 2026-11-30: Go binary `b2d3bc7c` (RC-353)

- Source: `spike/go-qdrant-rc1` merge `faec18cc0` of `lab/rc353-ask-citations` (`be7f1acb5` fix, `4671452c3` review-r1
  fix, test/evidence commits `22090f990`, `20ead6bf0`, `71b6ad5f1`). Binary built from the worktree at `71b6ad5f1`;
  `git diff 71b6ad5f1 faec18cc0 -- internal cmd` is empty, so the binary matches the merged tree.
- Build: `bash build.sh --go` with the `build-u2adm` mounts, output `build-u2adm/bin-rc353/ragflow_server`, sha256
  `b2d3bc7c00f27cacc8b6efba15f36a4cda72de1302a07636a5b1e26927459b17`, linker Ubuntu LLD 20.1.8, `--api --help` exits 1
  with usage (implementer report).
- Gates on the branch (implementer report, final pin set): `docker/go-lab-test.sh ./internal/service/...
  ./internal/handler/... ./internal/server/...` rc 0 (every package `ok`); manual-tier
  `TestInsertCitationsRealTokensMatchFork` PASS; 59 mutants, 58 killed by a test failure, 1 by the intended panic
  (`audits/rc353_ask_citations_20261130/impl/mutant_results.tsv`).
- Reviews: design sol r1 + r2 (`review_r1_sol.md`, `review_r2_sol.md`), code sol r1 (SHIP WITH FIXES, fixed in
  `4671452c3`) + r2 (SHIP) (`rc353_code_r1_review.md`, `rc353_code_r2_review.md`), all in
  `audits/rc353_ask_citations_20261130/`.
- Preflight: 0 active `ingestion_task` rows (COMPLETED 156, FAILED 14, STOPPED 4); `task` rows with progress < 1 are the
  31 `artifact_enrichment` + 3 `visual_graph_due` markers (by design).
- Swap at 14:20Z (`swap_time.txt`): stopped api, ingestor, admin; backed up the old binary `c95221909b7911f6` to
  `ragflow-go-lab/backups/ragflow_server.pre-rc353-20261130T142006Z`; `.new` + `mv -f`; `compose.go-app.yml up -d
  --no-deps --pull never --force-recreate`. All 3 containers run `b2d3bc7c` (sha256 checked inside each), RestartCount 0.
- Acceptance 1 (`audits/rc353_ask_citations_20261130/probe2.py`, result `post_b2d3bc7c/result.txt`): FAILS 0 (the same
  probe on the old binary, `baseline_c9522190/`, had 6 FAILs: no markers).
  - TCM Ask (fork-profile, token term): final `… from a plague. [ID:0]`, reference chunk 0 is the quoted kept chunk,
    `doc_aggs` = the cited doc only.
  - Upstream-kind throwaway dataset (one txt, real parse/encode): Ask and a stub chat turn both end `[ID:0]` on the
    quoted chunk, `doc_aggs` = its doc. Throwaways deleted.
- Acceptance 2: RC-350 smoke re-run (`rc350_smoke/result.txt`): FAILS 0 (retrieval on Psychology/music/TCM, native,
  legacy, OpenAI stream/non-stream, Ask fork-form final).
- Acceptance 3: logs since the swap (`logs_*.txt`; api 195 lines, ingestor 70, admin 39): no `byte drift`,
  `traceback`, `panic` or error lines; no `citation scoring unavailable`, resolver or hydration Warn.
- Not observed at runtime: whether the upstream-kind turns actually fetched vectors and blended (the hydrator logs at
  debug; a verbatim quote wins on the token term alone). The blend is covered by unit pins
  (`TestAskCitesByTheHydratedVector`, `TestChatCitationWeightsFollowTheChat`).
- Rollback: copy `backups/ragflow_server.pre-rc353-20261130T142006Z` over `build/bin/ragflow_server` (`.new` + `mv -f`),
  then recreate the 3 services.
