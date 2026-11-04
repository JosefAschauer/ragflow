# Handover R62: P3 runbook written, not reviewed, not run (written 2026-11-04)

Supersedes R61 for the next step. State: P2 + P2b are deployed (R61). Nothing for P3 has touched the lab: no dataset,
no token, no config change, and no stub run.

## Finding that changed P3
`vlm_dry_run` cannot be reached on the deployed path. No Go builder sets `EnrichRequest.VLMDryRun`
(`forkrun/enrich.go:160-164`). A stub run at cap 0 gives the candidate count in the capped row's message instead.
Details and the amendment to P3 and P5 step 4 are in `artifact_enrichment/p3_a2_stub.md`.

## Next
1. Review `artifact_enrichment/p3_a2_stub.md` and `artifact_enrichment/p3_a2/p3_a2_stub.sh` with
   `codex-code-reviewer`, TIER regular, citing the hard facts there. Verify each finding, then fix.
   Points to check:
   - the stub summary field name used in `run0` (`requests`/`count` is a guess);
   - the transcript keys `kind`/`hit` in `run1`;
   - whether `CTL` (`curl` from the ingestor container) reaches `chat-stub:18090`;
   - the `sed` that inserts the cap under `chat_model: stub` (check the indentation in the live yaml);
   - whether `--force-recreate --no-deps ingestor` with `compose.go-app.yml` recreates the right project.
2. Run `S=<scratch> PDF=/tmp/claude-1000/-home-jo-rf-ragflow-go/6babb278-3d6f-4c1f-908d-27d4946c1d53/scratchpad/a1/stux_p138-161.pdf
   bash p3_a2_stub.sh setup|run0|raise|run1|revert|cleanup`, in that order. Always run `revert` and `cleanup`, even after
   a failure. Copy the PDF into the audit dir first if the scratch dir may disappear.
3. Ledger entry, register sweep. Then P4 (operator OK for at most 10 paid calls).

Still open from R61: tell the prod session which files the RC-49 port touches and answer its re-vendor and RC-35 B
question; check whether production can store RC-106's literal `\n`; fix `a1_accept.sh` for `api_token.user_id`.
Separate decision for the operator: remove `vlm_dry_run` from the contract (unused surface) or give it a trigger.
