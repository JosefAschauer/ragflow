# Handover R59: D15 deployed, next P2b (written 2026-11-03)

State: upstream v1.0.0-rc3 (D15) has been merged into main (`c71bb283b`) and deployed since 2026-11-03 19:49 UTC
(ledger checkpoint "D15", rebase prompt L38). The shared build root `build/` now links ORT patch2. The worktree
`/home/jo/rf/ragflow_go-rc3` and the branch `lab/d15-rc3` are no longer needed and can be removed when convenient.

Next: Part 2 of `handover_r54_rc3_then_p2b.md` (P2b, then the P2 merge and deploy). Its premise that rc3 changes
nothing under `vision_sidecar/` is no longer exact. D15 changed `canonical_answer.py`, `test_canonical_answer.py`,
`ANSWER.md` and `testdata/answer_tenant_defaults.json`, but none of them overlaps P2's files (checked against
`lab/p2-epub-images`).

Open items from D15 (none blocks P2b):
- The end-to-end runs of `TestManualPlanThroughTheRealSidecar` (L20) and of a Gate D6 recording are UNVERIFIED.
  They need the sidecar container, because the lab Python only starts in the app image.
- The e2e tier does not compile: rc3's own `internal/ingestion/task/pipeline_e2e_test.go` (an upstream defect).
- The §9 parse-free token-count probe was not run separately. The only evidence is the ingestor log, which reports
  `cl100k_base` available.
- Lab follow-ups listed in L38: `resolveDocumentParser` vs the fork's `get_parser` for uploads into fork datasets,
  the apply slice's unmeasured lock duration and missing `parser_id` MySQL pin, and moving the four
  `arch_test`-whitelisted fork files onto `ingestion.Deps`.
- After any upstream merge, typecheck the tagged tiers (`build.sh --test-{integration-go,manual,e2e} -run '^$'
  ./...`). Check the config-key renames, and check that the deploy binary is newer than the last code commit.
